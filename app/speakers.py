"""Who spoke: the name (when the game sends no nickname) behind a chat line's player number.

GSI gives the speaker's player number only. The name is read from the newest chat line by Windows' text
recognition: a small part of the Dota window, only while Dota is in front; the picture is dropped at once. The hero
is whatever GSI says (in a game you play, that is your own hero only). The icon is:

1. the picture downloaded once from Valve's web image server (app/heroart.py), when GSI names the hero.

For everyone else the top bar comes first: Dota lays it out by player number (colour), so it needs no colour check.

With downloaded pictures switched on:

2. the top-bar copy of the player's seat, when it clearly is one of those pictures (app/heromatch.py): the downloaded
   one is shown and the chat line is not copied;
3. otherwise (an event game with another top bar, no saved picture) the portrait in the newest chat line, when the
   name colour there is this player's (app/portraits.py), replaced by the downloaded picture when it clearly shows one;
4. otherwise the plain copy: the chat line's, else the top bar's.

Once a downloaded picture is recognised for certain and nobody's hero can change any more (after the horn), it is kept:
that player's picture is not copied or compared again in this game.

A plain copy is kept the same way once two copies of that player, made a few seconds apart, look the same and are in
colour: a top-bar copy only with the player's colour above it (so it really is their tile), a chat copy from a line in
their colour. A kept copy still lets the other source be compared with the downloaded pictures once.

With downloaded pictures off: the top-bar copy, else the chat line's.

When the tile cannot be copied (this app's overlay is drawn over it, or Dota is not in front), the last good top-bar
copy of this game is used if nothing better is there.

Nothing is read from Dota's files. Everything here is for display on this PC only.
"""
from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from PIL import Image

from . import heromatch, names, portraits
from .heroart import HeroArt

log = logging.getLogger(__name__)

MAX_NAME_TRIES = 4            # a name text recognition cannot read is not tried on every line ...
RETRY_SECONDS = 30.0          # ... but it is tried again now and then (a busier screen, a bigger chat line) ...
MAX_TOTAL_TRIES = 24          # ... up to this many times in all for one player of one match
UNKNOWN_MATCH_SECONDS = 1800.0  # without a match number (bot games, lobbies, demo) a name is kept this long
MAX_REMEMBERED = 200
KEEP_AFTER_SECONDS = 5.0      # two copies made closer together than this may both show the same passing thing


@dataclass
class Speaker:
    icon: bytes | None = None
    hero: str = ""   # internal hero name ("nevermore") as GSI sent it, see heroid.hero_display
    name: str = ""


@dataclass
class _Known:
    since: float = 0.0
    name: str = ""
    name_tries: int = 0
    last_try: float = 0.0
    hero: str = ""   # the hero GSI named for this seat when the name was learned (a new hero = another player)
    portrait: bytes | None = None             # copied from this player's own chat line
    art: bytes | None = None                  # the downloaded picture that this copy clearly shows
    matched: str = ""                         # the hero that the chat line's copy showed (picture choice only)
    clear: bool = False                       # ... recognised for certain, not just "still looks like it"
    top: str = ""                             # the hero that the top-bar copy showed
    sure: str = ""                            # recognised once: this downloaded picture is used without looking
    sure_art: bytes | None = None
    sure_game: int | None = None              # ... for this game only
    game: int | None = None                   # the game that ``held`` and ``seen`` belong to
    held: bytes | None = None                 # a plain copy kept for the rest of the game (two that look the same)
    held_kind: str = ""
    held_compared: int = -1                   # how many downloaded pictures there were when it was compared
    seen: dict = field(default_factory=dict)  # kind -> (fingerprint, time) of the latest colour copy
    saved: bytes | None = None                # the last good top-bar copy, for when the tile cannot be copied
    saved_rank: int = 0                       # ... how good: 2 the player's colour above it, 1 in colour
    saved_game: int | None = None
    top_note: str = ""                        # why the latest look at the top bar gave nothing
    reported: set = field(default_factory=set)  # reasons already logged, so that each one is logged once

    def forget_pictures(self) -> None:
        self.portrait, self.art, self.matched, self.clear, self.top = None, None, "", False, ""
        self.forget_sure()
        self.forget_held()
        self.forget_saved()

    def forget_sure(self) -> None:
        self.sure, self.sure_art, self.sure_game = "", None, None

    def forget_held(self) -> None:
        self.held, self.held_kind, self.held_compared, self.seen = None, "", -1, {}

    def forget_saved(self) -> None:
        self.saved, self.saved_rank, self.saved_game = None, 0, None


class SpeakerReader:
    def __init__(self, cache: portraits.PortraitCache, ocr, screen=portraits,
                 covered: Callable[[tuple], bool] | None = None, clock=time.monotonic, art: HeroArt | None = None,
                 matcher: heromatch.HeroMatcher | None = None):
        """``covered(box)`` says whether this app's own overlay is drawn over that part of the screen."""
        self.cache, self.ocr, self.screen, self.art = cache, ocr, screen, art
        self.covered = covered or (lambda _box: False)
        self.matcher = matcher or (heromatch.HeroMatcher(art) if art is not None else None)
        self._clock = clock
        self._lock = threading.Lock()
        self._known: dict[tuple[str, int], _Known] = {}

    def resolve(self, match_id: str, player_id: int | None, cfg: dict, hero: str = "", name: str = "",
                game: int | None = 0) -> Speaker:
        """``hero`` / ``name`` are what GSI said (empty when it did not). ``game`` identifies the game being played once
        nobody's hero can change any more, and is None until then (gsi.GSIServer.picture_game). Never raises."""
        result = Speaker(hero=hero, name=name)
        if not isinstance(player_id, int) or not 0 <= player_id < 10:
            return result
        icons = bool(cfg.get("show_hero_icons", True))
        want_name = bool(cfg.get("read_speaker_names", False))
        known = self._remembered(match_id or "", player_id)
        if hero:
            if known.hero and known.hero != hero:  # another hero in this seat: not the player we learned
                known.name, known.name_tries, known.last_try = "", 0, 0.0
                known.forget_pictures()
            known.hero = hero
        use_art = icons and self.art is not None and bool(cfg.get("download_hero_art", True))
        clean = None
        if hero and use_art:
            try:
                clean = self.art.get(hero, download_missing=True)  # downloaded already, or fetched for next time
            except Exception:
                log.warning("could not get the downloaded hero picture", exc_info=True)
        if game is None or known.sure_game != game:
            known.forget_sure()
        if known.game != game:
            known.forget_held()
            known.game = game
        if known.saved_game is not None and known.saved_game != game:
            known.forget_saved()
        known.top_note = ""
        if icons and use_art and not clean and known.held and not known.sure:
            self._compare_held(known, player_id, hero, game)
        kept = known.sure_art if use_art and not clean else None
        look = icons and not clean and not kept
        held = known.held if look else None
        crop = top_art = saved_art = saved = None
        verified = False
        # each source gets one comparison with the downloaded pictures, so a kept chat copy still tries the tile
        if look and (not held or (use_art and known.held_kind == heromatch.CHAT and known.saved is None)):
            crop, verified = self._top_bar(known, match_id, player_id, cfg, game)
            if crop is not None and use_art:
                top_art = self._top(known, player_id, crop, hero, game)
            if crop is None:                  # the tile cannot be copied now: the copy saved earlier
                saved = known.saved
                if saved is not None and use_art:
                    saved_art = self._top(known, player_id, saved, hero, None)
            if top_art or saved_art:
                known.top_note = ""           # the top bar was enough
        # the chat line is copied only for what the top bar did not give
        if held:                              # a kept top-bar copy: the chat line gets its one comparison
            missing = use_art and known.held_kind == heromatch.TOPBAR and known.portrait is None
        else:
            missing = top_art is None if use_art else crop is None
        missed, line = "", None
        try:
            missed, line = self._look(known, player_id, want_name=want_name and not name and not known.name
                                      and self._may_try(known), want_portrait=look and missing, use_art=use_art)
            if line is not None and known.clear:
                self._keep(known, player_id, known.matched, known.art, hero, game)
        except Exception:
            log.warning("could not identify the speaker", exc_info=True)
            missed = "the chat line could not be read"
        if icons and verified and top_art is None:
            self._observe(known, player_id, heromatch.TOPBAR, crop, game, use_art)
        if line is not None and not known.art:
            self._observe(known, player_id, heromatch.CHAT, known.portrait, game, use_art)
        if not result.name and want_name:
            result.name = known.name
        if icons:
            if use_art:
                result.icon = (clean or kept or top_art or known.art or saved_art or known.portrait or known.held
                               or crop or saved)
            else:
                result.icon = known.held or crop or known.portrait or saved
            if result.icon is None and self._report(known, player_id, missed or "nothing to copy", bool(hero)):
                known.reported.add(self._top_key(known.top_note))     # that line already says it
            elif known.top_note:
                self._note_top(known, player_id)
        return result

    def voice_picture(self, match_id: str, player_id: int | None, cfg: dict, game: int | None) -> bytes | None:
        """The picture for a voice line: a kept one, else the top bar (no chat line belongs to a voice)."""
        if not isinstance(player_id, int) or not 0 <= player_id < 10:
            return None
        kept = self.kept_picture(match_id, player_id, cfg, game)
        if kept is not None:
            return kept
        known = self._remembered(match_id or "", player_id)
        if known.saved_game is not None and known.saved_game != game:
            known.forget_saved()
        crop = self._top_bar(known, match_id, player_id, cfg, game)[0]
        return crop or known.saved

    def _top_bar(self, known: _Known, match_id: str, player_id: int, cfg: dict,
                 game: int | None) -> tuple[bytes | None, bool]:
        """(copy of this seat's tile made now or None, the player's colour is above it). A good copy is also saved
        for when the tile cannot be copied."""
        client = None
        try:
            client = self.screen.foreground_client()
            if client and self.covered(self.screen.tile_box(
                    player_id, client, {**self.screen.DEFAULT_TOPBAR, **(cfg.get("topbar") or {})})):
                known.top_note = "the overlay is drawn over the player's tile"
                return None, False
        except Exception:
            log.debug("could not tell whether the top bar is covered", exc_info=True)
        try:
            crop = self.cache.get(match_id, player_id, cfg.get("topbar"), fresh_only=True)
            if crop is None:
                known.top_note = ("the tile is blank or dark" if client else "Dota is not the window in front")
                return None, False
        except Exception:
            log.debug("could not copy the top bar", exc_info=True)
            known.top_note = "the screen could not be captured"
            return None, False
        verified = self._has_marker(player_id, client, cfg)
        colour = self._fingerprint(crop, heromatch.TOPBAR) is not None
        if not verified:
            known.top_note = "no strip in the player's colour above the tile"
        elif not colour:
            known.top_note = "the copy is grey (a dead hero?)"
        rank = 2 * verified + colour
        if known.saved is None or rank >= known.saved_rank:
            known.saved, known.saved_rank, known.saved_game = crop, rank, game
        return crop, verified

    def _has_marker(self, player_id: int, client, cfg: dict) -> bool:
        try:
            strip = self.screen.capture_marker(player_id, client, cfg.get("topbar")) if client else None
            return strip is not None and names.has_player_colour(strip, player_id)
        except Exception:
            log.debug("could not look at the colour above the tile", exc_info=True)
            return False

    @staticmethod
    def _fingerprint(copy: bytes | None, kind: str):
        try:
            with Image.open(io.BytesIO(copy)) as picture:
                return heromatch.fingerprint(picture, kind)
        except Exception:
            return None

    def _observe(self, known: _Known, player_id: int, kind: str, copy: bytes, game: int | None,
                 use_art: bool) -> None:
        """Keeps ``copy`` for the rest of the game once it looks like an earlier one of this player."""
        if game is None or known.held or known.sure:
            return
        found = self._fingerprint(copy, kind)
        if found is None:                     # grey or flat: it tells nothing
            return
        now = self._clock()
        before = known.seen.get(kind)
        if before is None or not heromatch.same_picture(before[0], found):
            known.seen[kind] = (found, now)
        elif now - before[1] >= KEEP_AFTER_SECONDS:
            known.held, known.held_kind = copy, kind
            known.held_compared = self._pictures() if use_art else -1
            log.info("hero picture for player %d kept (%s, two copies look the same)", player_id,
                     "chat line" if kind == heromatch.CHAT else "top bar")

    def _pictures(self) -> int:
        try:
            return len(self.art.saved())
        except Exception:
            return -1

    def _compare_held(self, known: _Known, player_id: int, hero: str, game: int | None) -> None:
        """A kept plain copy is compared again, in memory, only when there are other downloaded pictures."""
        count = self._pictures()
        if count == known.held_compared:
            return
        known.held_compared = count
        try:
            with Image.open(io.BytesIO(known.held)) as picture:
                matched, art, clear, _score = self._recognise(player_id, picture, known.held_kind, "")
        except Exception:
            log.debug("could not compare the kept copy", exc_info=True)
            return
        if clear:
            self._keep(known, player_id, matched, art, hero, game)

    def _top(self, known: _Known, player_id: int, crop: bytes, hero: str, game: int | None) -> bytes | None:
        """The downloaded picture of the hero that the top-bar copy clearly shows, or None."""
        try:
            with Image.open(io.BytesIO(crop)) as picture:
                known.top, art, clear, score = self._recognise(player_id, picture, heromatch.TOPBAR, known.top)
        except Exception:
            log.debug("could not use the top bar", exc_info=True)
            return None
        if hero and known.top != hero:  # GSI says who is in this seat: the tile read was not that hero
            known.top_note = known.top_note or "the copy does not show the hero GSI named"
            return None
        if art is None:
            known.top_note = known.top_note or (f"the copy matches no downloaded picture (best {score:.2f})"
                                                if self._pictures() else "no pictures are downloaded yet")
        if clear:
            self._keep(known, player_id, known.top, art, hero, game)
        return art

    @staticmethod
    def _top_key(note: str) -> str:
        return "top:" + note.split(" (best")[0]

    def _note_top(self, known: _Known, player_id: int) -> None:
        """Says once per player and reason why the top bar was not enough (never a name, a hero or chat text)."""
        key = self._top_key(known.top_note)
        if key not in known.reported:
            known.reported.add(key)
            log.info("top bar, player %d: %s", player_id, known.top_note)

    def _keep(self, known: _Known, player_id: int, matched: str, art: bytes | None, hero: str, game: int | None):
        """A picture recognised for certain while heroes are fixed: used from now on without looking again."""
        if game is None or not art or (hero and matched != hero):
            return
        if not known.sure:
            log.info("hero picture for player %d confirmed: not looked for again in this game", player_id)
        known.sure, known.sure_art, known.sure_game = matched, art, game

    def _report(self, known: _Known, player_id: int, reason: str, named: bool) -> bool:
        """Says once per player and reason why a line has no picture (never a name or chat text); True when said."""
        if reason in known.reported:
            return False
        known.reported.add(reason)
        try:
            client = self.screen.foreground_client()
        except Exception:
            client = None
        size = f"{client[2]}x{client[3]}" if client else "not in front"
        log.info("no hero picture for player %d: %s; chat line: %s; top bar: %s (Dota %s)", player_id,
                 "GSI named a hero with no saved picture" if named else "GSI did not name this player's hero",
                 reason, known.top_note or "nothing usable", size)
        return True

    def _recognise(self, player_id: int, picture, kind: str,
                   before: str) -> tuple[str, bytes | None, bool, float]:
        """(hero, its downloaded picture, certain, best score) that ``picture`` shows, else ("", None, False). ``before`` is what
        the same place showed last time; a copy that only still looks like it counts, but not for certain."""
        try:
            hero, score = self.matcher.identify(picture, kind)
            clear = bool(hero)
            if hero:
                if hero != before:
                    log.info("hero picture for player %d recognised among the saved pictures (%s, match %.2f)",
                             player_id, "chat line" if kind == heromatch.CHAT else "top bar", score)
            elif before and self.matcher.resembles(picture, kind, before):
                hero = before  # the same portrait, only fainter, greyed or partly covered
            return hero, self.art.picture(hero) if hero else None, clear, score
        except Exception:
            log.debug("could not compare the portrait with the saved pictures", exc_info=True)
            return "", None, False, 0.0

    def _may_try(self, known: _Known) -> bool:
        if known.name_tries < MAX_NAME_TRIES:
            return True
        return known.name_tries < MAX_TOTAL_TRIES and self._clock() - known.last_try >= RETRY_SECONDS

    def kept_picture(self, match_id: str, player_id: int | None, cfg: dict, game: int | None) -> bytes | None:
        """The picture already confirmed for this player in this game: the downloaded one (pictures on), else the kept
        copy. No screen is read."""
        if game is None:
            return None
        with self._lock:
            known = self._known.get((match_id or "", player_id))
            if known is None:
                return None
            if cfg.get("download_hero_art", True) and known.sure_game == game:
                return known.sure_art
            if not known.held or known.game != game:
                return None
            if cfg.get("download_hero_art", True):
                return known.portrait or known.held   # the same one that this player's chat lines show
            return known.held

    def cached_name(self, match_id: str, player_id: int | None) -> str:
        """The name already learned for this player of this match ("" if none): no screen is read."""
        if not isinstance(player_id, int):
            return ""
        key, now = (match_id or "", player_id), self._clock()
        with self._lock:
            known = self._known.get(key)
            if known is None or (key[0] in ("", "0") and now - known.since >= UNKNOWN_MATCH_SECONDS):
                return ""
            return known.name

    def _remembered(self, match_id: str, player_id: int) -> _Known:
        key, now = (match_id, player_id), self._clock()
        with self._lock:
            known = self._known.get(key)
            if known is not None and match_id in ("", "0") and now - known.since >= UNKNOWN_MATCH_SECONDS:
                known = None
            if known is None:
                if len(self._known) >= MAX_REMEMBERED:
                    self._known.clear()
                known = self._known[key] = _Known(since=now)
            return known

    def _look(self, known: _Known, player_id: int, *, want_name: bool, want_portrait: bool,
              use_art: bool = False):
        """Copies what is wanted from the newest chat line, if it is this player's. Returns ("" or why not, the
        portrait copied now or None)."""
        if not (want_name or want_portrait):
            return "", None
        client = self.screen.foreground_client()
        if not client:
            return "Dota is not the window in front", None
        scale = client[3] / 1080.0
        if self.covered(self.screen.name_strip_box(client)):  # our own overlay is drawn there
            return "the overlay is drawn over it", None
        if want_portrait and self.covered(self.screen.chat_portrait_box(client)):
            want_portrait = False
            if not want_name:
                return "the overlay is drawn over it", None
        portrait = strip = None
        if want_portrait:
            grabbed = self.screen.grab_chat_line(client)
            if grabbed:
                portrait, strip = grabbed
        else:
            grabbed = self.screen.grab(self.screen.name_strip_box(client))
            if grabbed:
                strip = grabbed[0]
        if strip is None:
            return "the screen could not be captured", None
        # the newest chat line must be this player's (by the colour of the name), or it is somebody else's
        if not names.belongs_to(names.colour_counts(strip, scale), player_id):
            return "the newest line is not this player's (or the chat is elsewhere)", None
        missed, copied = "", None
        if portrait is not None:
            if self.screen.looks_like_a_picture(portrait):
                first = known.portrait is None
                copied = portrait
                known.portrait = portraits.to_png(portrait)
                known.matched, known.art, known.clear = (
                    self._recognise(player_id, portrait, heromatch.CHAT, known.matched)[:3] if use_art
                    else ("", None, False))
                if first and not known.art:
                    log.info("hero picture for player %d copied from the game's chat line", player_id)
            else:
                missed = "no portrait found next to the name"
        if want_name:
            known.name_tries += 1
            known.last_try = self._clock()
            known.name = names.read_name(strip, player_id, self.ocr, scale)
        return missed, copied
