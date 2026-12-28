"""Automatic updates from GitHub Releases.

Flujo:
  1. check_latest() queries GitHub's public API (no token, 60 requests/hour limit per IP).
  2. download() fetches the new .exe next to the current one and verifies its SHA-256 against SHA256SUMS.txt.
  3. install_and_restart() renames the running .exe to *.old.exe (Windows allows renaming an open
     executable, but not overwriting it), puts the new one in its place and launches it.
  4. cleanup_old() deletes the *.old.exe on the next start.
"""
import hashlib
import logging
import os
import re
import subprocess
import sys
from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .lazyreq import LazyRequests

from . import EXE_NAME, GITHUB_REPO, __version__

log = logging.getLogger(__name__)
requests = LazyRequests()  # the real module is imported on first use (app/lazyreq.py)

# DCT_UPDATE_API lets the updater be tested against a local server
API_URL = os.environ.get("DCT_UPDATE_API") or f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
HEADERS = {"User-Agent": "DotaChatTranslator-updater", "Accept": "application/vnd.github+json"}


@dataclass
class UpdateInfo:
    version: str
    notes: str
    page_url: str
    exe_url: str | None
    sha_url: str | None
    size: int = 0


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v.split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_exe() -> Path:
    return Path(sys.executable).resolve()


def launch_path(resolved: Path) -> Path:
    """The path the running program was started with, when it names the same file as ``resolved``.

    Windows files the notification-area ("show icon on the taskbar") choice under the executable's path STRING, so
    a restart through a different spelling of the same file (a junction, a mapped/SUBST drive, an 8.3 short name,
    other letter case) shows up as a second, hidden-by-default program. ``current_exe()`` is fully resolved, so the
    restart uses the original spelling instead; any doubt falls back to the resolved path.
    """
    try:
        started = Path(os.path.abspath(sys.executable))
        if started != resolved and os.path.samefile(started, resolved):
            return started
    except (OSError, ValueError):
        pass
    return resolved


def check_latest(timeout: float = 8) -> UpdateInfo | None:
    """Returns the latest release info if it is newer than the current version; otherwise None."""
    r = requests.get(API_URL, headers=HEADERS, timeout=timeout)
    if r.status_code == 404:  # there are no releases yet
        return None
    r.raise_for_status()
    data = r.json()
    if data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "")
    if not tag or not is_newer(tag):
        return None
    assets = {a.get("name"): a for a in data.get("assets") or []}
    exe = assets.get(EXE_NAME)
    sha = assets.get("SHA256SUMS.txt")
    return UpdateInfo(
        version=tag.lstrip("vV"),
        notes=(data.get("body") or "").strip(),
        page_url=data.get("html_url") or RELEASES_PAGE,
        exe_url=exe.get("browser_download_url") if exe else None,
        sha_url=sha.get("browser_download_url") if sha else None,
        size=int(exe.get("size") or 0) if exe else 0,
    )


def can_self_update(info: UpdateInfo) -> bool:
    """Only an HTTPS .exe with a published checksum is installed automatically."""
    if not (is_frozen() and info.exe_url and info.sha_url):
        return False
    if urlparse(info.exe_url).scheme != "https" or urlparse(info.sha_url).scheme != "https":
        return False
    folder = current_exe().parent
    probe = folder / ".dct_write_test"
    try:
        probe.write_text("x")
        probe.unlink()
        return True
    except OSError:
        return False


def _expected_sha(sha_url: str) -> str:
    """Fetch the release checksum; self-updates fail closed without one."""
    if not sha_url or urlparse(sha_url).scheme != "https":
        raise ValueError("The update does not include an HTTPS checksum; the download was rejected.")
    r = requests.get(sha_url, headers=HEADERS, timeout=10)
    if urlparse(getattr(r, "url", None) or sha_url).scheme != "https":
        raise ValueError("The checksum download was redirected away from HTTPS.")
    r.raise_for_status()
    for line in r.text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*").replace("\\", "/").split("/")[-1] == EXE_NAME:
            digest = parts[0].lower()
            if re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
            raise ValueError("The update's SHA-256 checksum is not in a valid format.")
    raise ValueError(f"SHA256SUMS.txt does not contain a checksum for {EXE_NAME}.")


def download(info: UpdateInfo, progress: Callable[[float], None] | None = None) -> Path:
    """Downloads the .exe to a temporary file, verifies SHA-256 and only then publishes it."""
    if not info.exe_url or urlparse(info.exe_url).scheme != "https":
        raise ValueError("The installer URL is not HTTPS.")
    expected = _expected_sha(info.sha_url or "")
    target = current_exe().with_name(current_exe().stem + ".new.exe")
    temporary = target.with_suffix(target.suffix + ".download")
    h = hashlib.sha256()
    try:
        with requests.get(info.exe_url, headers=HEADERS, stream=True, timeout=30) as r:
            if urlparse(getattr(r, "url", None) or info.exe_url).scheme != "https":
                raise ValueError("The installer download was redirected away from HTTPS.")
            r.raise_for_status()
            header_size = int(r.headers.get("Content-Length") or 0)
            total = header_size or int(info.size or 0)
            done = 0
            with open(temporary, "wb") as f:
                for chunk in r.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(min(done / total, 1.0))
            if header_size and done != header_size:
                raise ValueError(f"Incomplete download ({done} of {header_size} bytes).")
            if info.size and done != info.size:
                raise ValueError(f"Unexpected installer size ({done} of {info.size} bytes).")
        digest = h.hexdigest()
        if digest != expected:
            raise ValueError(f"SHA-256 mismatch (expected {expected[:12]}…, received {digest[:12]}…).")
        temporary.replace(target)
        log.info("update downloaded and verified at %s (sha256 %s)", target, digest)
        if progress:
            progress(1.0)
        return target
    except Exception:
        temporary.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise


def install_and_restart(new_exe: Path):
    """Replaces the running .exe with the new one and launches it. The caller must close the app afterwards."""
    exe = current_exe()
    launch = launch_path(exe)  # before the swap, while both spellings still name the running file
    old = exe.with_name(exe.stem + ".old.exe")
    old.unlink(missing_ok=True)
    exe.rename(old)
    try:
        new_exe.rename(exe)
    except OSError:
        old.rename(exe)  # undo
        raise
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # so the new .exe does not reuse this one's temporary folder
    subprocess.Popen([str(launch), "--after-update"], env=env, cwd=str(exe.parent), close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    log.info("update installed; restarting %s", launch)


def cleanup_old():
    """Deletes leftovers of a previous update (in the background: the old process may still be closing)."""
    if not is_frozen():
        return

    def run():
        import time
        leftovers = [current_exe().with_name(current_exe().stem + s) for s in (".old.exe", ".new.exe")]
        for _ in range(30):
            pending = []
            for p in leftovers:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pending.append(p)
            if not pending:
                return
            leftovers = pending
            time.sleep(1)

    import threading
    threading.Thread(target=run, daemon=True).start()
