"""Hero pictures from Valve's public web image server, fetched once and kept in this app's own folder.

This is a plain web download (the same pictures Valve's own web pages show). Nothing is read from Dota's files and
nothing about the user is sent: the request names a hero and carries no token or cookie. One fixed host; the hero name
comes from our own list (heroid.HERO_IDS), never from text received from the game or a chat line. Every picture is
decoded and re-encoded by Pillow before it is stored, so what lands on disk is a small PNG that this app made.

Cached under ``%APPDATA%/DotaChatTranslator/hero_art/<hero>.png``. Used for display on this PC only. The downloads
run in short-lived worker threads (one picture each); a failed hero is not tried again for ``RETRY_SECONDS``.

Two ways to get a picture: (1) ``sync_all`` (1.2.23) runs once at every start in ONE background thread and fetches every
hero of our own list that is not saved yet (a new run costs nothing when they are all here); (2) ``get`` fetches the
hero GSI just named when it is still missing (the fallback). A hero newer than our list is learned only from GSI's exact
``npc_dota_hero_<name>`` form with a strict name pattern (at most ``MAX_LEARNED`` per run); it can never change the host
or the path of the request.
"""
from __future__ import annotations

import io
import logging
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image

from .heroid import HERO_IDS, base_hero

log = logging.getLogger(__name__)

HOST = "cdn.cloudflare.steamstatic.com"
URL = "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/{hero}.png"
MAX_DOWNLOAD_BYTES = 600_000        # the pictures are about 60 KB; anything bigger is not one
MAX_CACHED_BYTES = 200_000
MIN_SIDE, MAX_SIDE = 32, 1024       # of the downloaded picture
STORED_SIZE = (128, 72)             # 16:9, like the originals; the overlay scales it to the chat line
TIMEOUT_SECONDS = 8
RETRY_SECONDS = 600.0
MAX_AT_ONCE = 3
SWEEP_PAUSE = 0.4                   # seconds between two pictures of the start-up pass (gentle on the server)
SWEEP_BACKOFF = 3.0                 # after a failure wait this long before the second try (5x when throttled)
SWEEP_TRIES = 2                     # tries per hero
SWEEP_MAX_FAILURES = 3              # this many heroes failing in a row end the pass (offline, blocked): no 125 time-outs
STATUS_TTL = 4.0                    # seconds the folder count of status() is reused (the window asks once a second)
MAX_LEARNED = 24                    # heroes newer than our list that one run may learn from GSI
_PNG = b"\x89PNG\r\n\x1a\n"
_NAME = re.compile(r"[a-z][a-z0-9_]{1,39}")
MANUAL_MAX_BYTES = 2_000_000        # a picture the user saved by hand into our folder (read, shrunk, kept as our PNG)
_GSI_HERO = re.compile(r"npc_dota_hero_([a-z][a-z0-9_]{1,39})")   # exactly how GSI names a hero


def hero_file_name(hero: str) -> str | None:
    """'npc_dota_hero_nevermore' / 'nevermore' / 'pudge_persona1' -> 'nevermore' / 'pudge'; None for anything that is
    not one of the heroes in our own list (a new hero is skipped until the list knows it)."""
    name = base_hero(hero)
    return name if name in HERO_IDS and _NAME.fullmatch(name) else None


def learnable_name(hero) -> str | None:
    """A hero GSI names that our list does not know yet ('npc_dota_hero_ringmaster' -> 'ringmaster'), else None.
    Only the exact GSI form qualifies (lower case, our name pattern); persona suffixes are cut off. A bare or odd
    name is never learned, so nothing but a plain file name can come out."""
    if not isinstance(hero, str):
        return None
    found = _GSI_HERO.fullmatch(hero.strip())
    if found is None:
        return None
    name = re.sub(r"_persona\d*$", "", found.group(1))
    return name if _NAME.fullmatch(name) and name not in HERO_IDS else None


def normalise(raw: bytes, limit: int = MAX_DOWNLOAD_BYTES) -> bytes | None:
    """The downloaded bytes as a small PNG made here, or None when they are not a sane picture."""
    if not isinstance(raw, (bytes, bytearray)) or not raw.startswith(_PNG) or len(raw) > limit:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            width, height = picture.size
            if picture.format != "PNG" or not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
                return None
            picture.load()
            small = picture.convert("RGBA").resize(STORED_SIZE, Image.LANCZOS)
    except Exception:  # truncated, bomb-sized, not an image ...
        return None
    out = io.BytesIO()
    small.save(out, format="PNG", optimize=True)
    return out.getvalue()


def download(hero: str, get: Callable | None = None, report: Callable[[str], None] | None = None,
             extra: frozenset | tuple = (), note: Callable[[str], None] | None = None) -> bytes | None:
    """One hero picture from the fixed host, bytes as received (not yet checked), or None. Never raises.
    No redirects are followed, so the answer can only come from that host. ``report`` gets a short reason when it
    fails: 'unknown', 'offline', 'missing' (the server has no such picture: 404/410), 'limited' (429: too many
    requests), 'http' (any other answer than 200) or 'too_big'; ``note`` then also gets the plain detail ('HTTP 429').
    ``extra`` are heroes newer than our list that GSI named (already checked by ``learnable_name``)."""
    def fail(reason: str):
        if report is not None:
            report(reason)
        return None

    name = hero_file_name(hero)
    if name is None and isinstance(hero, str) and hero in extra and _NAME.fullmatch(hero):
        name = hero
    if name is None:
        return fail("unknown")
    if get is None:
        import requests
        get = requests.get
    try:
        with get(URL.format(hero=name), timeout=TIMEOUT_SECONDS, stream=True, allow_redirects=False,
                 headers={"User-Agent": "DotaChatTranslator"}) as response:
            if response.status_code != 200:
                code = response.status_code
                log.debug("hero picture: status %s", code)
                if note is not None:
                    note(f"HTTP {code}")
                return fail("missing" if code in (404, 410) else "limited" if code == 429 else "http")
            data = bytearray()
            for chunk in response.iter_content(32768):
                data += chunk
                if len(data) > MAX_DOWNLOAD_BYTES:
                    return fail("too_big")
            return bytes(data)
    except Exception as exc:
        log.debug("hero picture could not be downloaded: %s", type(exc).__name__)
        if note is not None:
            note(type(exc).__name__)
        return fail("offline")


@dataclass(frozen=True)
class ArtStatus:
    folder: str
    saved: int
    total: int
    last_ok: float | None
    last_error: tuple[float, str] | None
    downloading: int
    syncing: bool = False
    extra: int = 0              # pictures of heroes newer than our list (not counted in saved/total)
    detail: str = ""            # of the last failure: "invoker: HTTP 429"


_REASONS = ("offline", "http", "too_big", "invalid", "unknown", "missing", "limited")


def status_text(status: ArtStatus, tr: Callable[..., str], enabled: bool = True) -> str:
    """The lines under the switch: folder, how many pictures are saved, how the last download went.
    ``tr`` is the UI translation function (i18n.t)."""
    def clock(stamp: float) -> str:
        return time.strftime("%H:%M:%S", time.localtime(stamp))

    lines = [tr("art_folder", path=status.folder),
             tr("art_count", saved=status.saved, total=status.total)
             + (tr("art_extra", n=status.extra) if status.extra else "")]
    if not enabled:
        lines.append(tr("art_off"))
    elif status.downloading or status.syncing:
        lines.append(tr("art_downloading"))
    else:
        failed, ok = status.last_error, status.last_ok
        if failed is not None and (ok is None or failed[0] >= ok):
            why = tr("art_why_" + failed[1]) if failed[1] in _REASONS else failed[1]
            if status.detail:
                why = f"{why} ({status.detail})"
            lines.append(tr("art_last_failed", time=clock(failed[0]), why=why))
        elif ok is not None:
            lines.append(tr("art_last_ok", time=clock(ok)))
        else:
            lines.append(tr("art_none_yet"))
    return "\n".join(lines)


class HeroArt:
    def __init__(self, folder: Path, fetch: Callable[[str], bytes | None] | None = None,
                 clock: Callable[[], float] = time.monotonic, spawn: Callable | None = None):
        self.folder = Path(folder)
        self._fetch = fetch or self._default_fetch
        self._clock = clock
        self._spawn = spawn or self._start_thread
        self._lock = threading.Lock()
        self._memory: dict[str, bytes] = {}
        self._pending: set[str] = set()
        self._failed: dict[str, float] = {}
        self._learned: set[str] = set()         # heroes newer than our list, named by GSI in this run
        self._syncing = False
        self._session = None                    # one connection kept alive for the start-up pass (no cookies kept)
        self._why: dict[str, str] = {}          # hero -> reason of its last failed download
        self._detail = ""                       # "invoker: HTTP 429", of the last failure
        self._raw_detail = ""
        self._scan: tuple[float, int, int] | None = None   # (time, saved, extra) of the last folder count
        self._png_ok: dict[str, tuple] = {}     # file name -> ((mtime, size), looks like a PNG)
        self._reason = ""                       # why the download in progress failed (set by the default fetch)
        self.last_ok: float | None = None       # wall-clock time of the last stored picture
        self.last_error: tuple[float, str] | None = None  # (wall-clock time, reason) of the last failure

    def _note_reason(self, reason: str) -> None:
        self._reason = reason

    def _note_detail(self, text: str) -> None:
        self._raw_detail = text

    def _default_fetch(self, hero: str) -> bytes | None:
        self._raw_detail = ""
        return download(hero, get=self._get(), report=self._note_reason, extra=self._learned_names(),
                        note=self._note_detail)  # ``download`` is looked up at call time (tests replace it)

    def _get(self):
        """``requests.Session().get``: the connection is reused for the pictures of a pass. The session keeps no
        cookies at all (the request carries none, as documented)."""
        with self._lock:
            if self._session is None:
                import requests
                from http.cookiejar import DefaultCookiePolicy
                session = requests.Session()
                session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
                self._session = session
            return self._session.get

    @staticmethod
    def _looks_like_png(path: Path) -> bool:
        try:
            with open(path, "rb") as handle:
                return handle.read(8) == _PNG
        except OSError:
            return False

    def _learned_names(self) -> tuple:
        with self._lock:
            return tuple(self._learned)

    def _count(self) -> tuple[int, int]:
        """(pictures of heroes in our list, pictures of heroes newer than it) in the folder."""
        saved = extra = 0
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    if not entry.name.lower().endswith(".png"):
                        continue
                    stem = entry.name[:-4].lower()
                    if stem in HERO_IDS:
                        saved += 1
                    elif _NAME.fullmatch(stem) and self._png_ok_cached(entry):
                        extra += 1
        except OSError:
            pass
        return saved, extra

    def _png_ok_cached(self, entry) -> bool:
        """Whether the file starts like a PNG; looked at again only when its time or size changed."""
        try:
            info = entry.stat()
            stamp = (info.st_mtime_ns, info.st_size)
        except OSError:
            return False
        cached = self._png_ok.get(entry.name)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        ok = self._looks_like_png(entry.path)
        self._png_ok[entry.name] = (stamp, ok)
        return ok

    def missing(self) -> list[str]:
        """The heroes of our list that have no picture file yet, in alphabetical order (for the manual download)."""
        have = set()
        try:
            with os.scandir(self.folder) as entries:
                have = {e.name[:-4].lower() for e in entries if e.name.lower().endswith(".png")}
        except OSError:
            pass
        return sorted(hero for hero in HERO_IDS if hero not in have)

    def status(self) -> "ArtStatus":
        """For the settings card: the folder, how many pictures are saved, and how the last download went.
        ``saved``/``total`` count the heroes of our list; pictures of heroes newer than it are ``extra``. The folder
        is counted at most every ``STATUS_TTL`` seconds (the window asks once a second, on its own thread)."""
        now = self._clock()
        with self._lock:
            scan = self._scan
        if scan is None or not 0 <= now - scan[0] < STATUS_TTL:
            counted = self._count()
            scan = (now, *counted)
            with self._lock:
                self._scan = scan
        with self._lock:
            return ArtStatus(str(self.folder), scan[1], len(HERO_IDS), self.last_ok, self.last_error,
                             len(self._pending), self._syncing, scan[2], self._detail)

    @staticmethod
    def _start_thread(job: Callable[[], None]) -> None:
        threading.Thread(target=job, name="hero-art", daemon=True).start()

    def saved(self) -> list[tuple[str, tuple]]:
        """(hero, (time, size)) of every picture in the folder, for comparing a copied portrait with them."""
        found = []
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    stem = entry.name[:-4] if entry.name.endswith(".png") else ""
                    if _NAME.fullmatch(stem):
                        info = entry.stat()
                        found.append((stem, (info.st_mtime_ns, info.st_size)))
        except OSError:
            pass
        return found

    def picture(self, name: str) -> bytes | None:
        """The saved picture of a hero listed by ``saved()``; never downloads."""
        if not _NAME.fullmatch(name):
            return None
        with self._lock:
            have = self._memory.get(name)
        return have if have is not None else self._from_disk(name)

    def get(self, hero: str, *, download_missing: bool = True) -> bytes | None:
        """The picture when it is already here; otherwise None now (the next line gets it once it has arrived)."""
        name = hero_file_name(hero)
        if name is None:
            name = self._learn(hero)
            if name is None:
                return None
        with self._lock:
            have = self._memory.get(name)
        if have is not None:
            return have
        have = self._from_disk(name)
        if have is not None:
            with self._lock:
                self._memory[name] = have
            return have
        if download_missing:
            self._want(name)
        return None

    def _learn(self, hero) -> str | None:
        """A hero newer than our list, named by GSI in its exact form: remembered for this run (bounded)."""
        name = learnable_name(hero)
        if name is None:
            return None
        with self._lock:
            if name not in self._learned:
                if len(self._learned) >= MAX_LEARNED:
                    return None
                self._learned.add(name)
        return name

    def _path(self, name: str) -> Path:
        return self.folder / f"{name}.png"

    def _quick_ok(self, name: str) -> bool:
        """A file that is here, is not too big and starts like a PNG (cheap; no decoding)."""
        path = self._path(name)
        try:
            if not path.is_file() or not 0 < path.stat().st_size <= MAX_CACHED_BYTES:
                return False
        except OSError:
            return False
        return self._looks_like_png(path)

    def _from_disk(self, name: str) -> bytes | None:
        """The saved picture (checked); None when there is none. A picture the user put here by hand that is bigger
        than ours (the original saved from the browser) is made small like a download; anything unusable is removed."""
        path = self._path(name)
        try:
            if not path.is_file():
                return None
            size = path.stat().st_size
            if size > MANUAL_MAX_BYTES:
                raise ValueError("too big")
            data = path.read_bytes()
            if not data.startswith(_PNG):
                raise ValueError("not a png")
            if size <= MAX_CACHED_BYTES:
                with Image.open(io.BytesIO(data)) as picture:
                    picture.verify()
                return data
            small = normalise(data, MANUAL_MAX_BYTES)
            if small is None:
                raise ValueError("not a usable picture")
            self._store(name, small)
            log.info("hero picture %s was put here by hand: shrunk to our size", name)
            return small
        except Exception:
            log.debug("cached hero picture is not usable and is removed")
            try:
                path.unlink()
                self._scan = None
            except OSError:
                pass
            return None

    def _want(self, name: str) -> None:
        with self._lock:
            if name in self._pending or len(self._pending) >= MAX_AT_ONCE:
                return
            failed = self._failed.get(name)
            if failed is not None and self._clock() - failed < RETRY_SECONDS:
                return
            self._pending.add(name)
        try:
            self._spawn(lambda: self._job(name))
        except Exception:
            with self._lock:
                self._pending.discard(name)

    def _job(self, name: str, keep: bool = True) -> None:
        picture = None
        try:
            self._reason = ""
            raw = self._fetch(name)
            picture = normalise(raw) if raw else None
            if picture is None and raw:
                self._reason = "invalid"
            if picture is not None:
                try:
                    self._store(name, picture)
                except Exception:  # still used in this run; fetched again next time
                    log.debug("hero picture could not be saved", exc_info=True)
        except Exception:
            log.debug("hero picture failed", exc_info=True)
            picture = None
        finally:
            with self._lock:
                self._pending.discard(name)
                if picture is None:
                    self._failed[name] = self._clock()
                    self._why[name] = self._reason or "offline"
                    self.last_error = (time.time(), self._why[name])
                    self._detail = f"{name}: {self._raw_detail}" if self._raw_detail else name
                else:
                    self._failed.pop(name, None)
                    self._why.pop(name, None)
                    if keep:
                        self._memory[name] = picture
                    self.last_ok = time.time()

    # ---------- the start-up pass ----------
    def sync_all(self, enabled: Callable[[], bool] = lambda: True, sleep: Callable[[float], None] = time.sleep) -> bool:
        """Starts ONE background pass that fetches every hero of our list whose picture is not saved yet. Returns
        False when a pass is already running (or could not start). Nothing is fetched for a picture that is here, so
        a run with all of them present only reads the folder. ``enabled`` is asked before every picture (the switch
        may be turned off meanwhile). The pass ends early after ``SWEEP_MAX_FAILURES`` failures in a row."""
        with self._lock:
            if self._syncing:
                return False
            self._syncing = True
        try:
            self._spawn(lambda: self._sweep(enabled, sleep))
        except Exception:
            with self._lock:
                self._syncing = False
            return False
        return True

    def retry(self, enabled: Callable[[], bool] = lambda: True, sleep: Callable[[float], None] = time.sleep) -> bool:
        """The Retry button: forgets which downloads failed (so nothing waits for ``RETRY_SECONDS``) and starts a new
        pass. False when a pass is already running."""
        with self._lock:
            if self._syncing:
                return False
            self._failed.clear()
            self._why.clear()
            self.last_error = None
            self._detail = ""
            self._scan = None
        return self.sync_all(enabled=enabled, sleep=sleep)

    def _sweep(self, enabled: Callable[[], bool], sleep: Callable[[float], None]) -> None:
        fetched = failures = 0
        skipped: list[str] = []
        stopped = ""
        try:
            missing = [hero for hero in sorted(HERO_IDS) if not self._quick_ok(hero) and self._from_disk(hero) is None]
            self._scan = None
            for hero in missing:
                tries = 0
                while enabled():
                    with self._lock:
                        if hero in self._pending:  # the fallback is on it already
                            break
                        self._pending.add(hero)
                    tries += 1
                    self._job(hero, keep=False)
                    with self._lock:
                        done = hero not in self._failed
                        reason = self._why.get(hero, "")
                        detail = self._detail
                    if done:
                        fetched += 1
                        failures = 0
                        sleep(SWEEP_PAUSE)
                        break
                    if reason == "missing":  # the server has no picture of this hero: not a reason to stop
                        skipped.append(hero)
                        sleep(SWEEP_PAUSE)
                        break
                    if tries < SWEEP_TRIES:  # throttled or a hiccup: give the server time, then this hero again
                        if tries == 1 and not failures:
                            log.info("hero pictures: download failed (%s)", detail or reason)
                        sleep(SWEEP_BACKOFF * (5 if reason == "limited" else 1))
                        continue
                    failures += 1  # this hero failed twice; three heroes in a row end the pass
                    if failures >= SWEEP_MAX_FAILURES:
                        stopped = detail or reason
                    else:
                        sleep(SWEEP_PAUSE)
                    break
                if stopped:
                    break
            log.info("hero pictures: %d of %d missing fetched, %d not on the server%s", fetched, len(missing),
                     len(skipped), f"; stopped after repeated failures ({stopped})" if stopped else "")
        except Exception:
            log.debug("hero picture pass failed", exc_info=True)
        finally:
            with self._lock:
                self._syncing = False

    def _store(self, name: str, picture: bytes) -> None:
        """Written to a temporary file in the same folder and renamed, so a half-written file is never read."""
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.folder, prefix=".part-", suffix=".png")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(picture)
            os.replace(temp, self._path(name))
            self._scan = None
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise
