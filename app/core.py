"""Application engine connecting GSI, translation, overlay, voice and history.

Incoming game chat is received through GSI. The app does not read or write Dota
process memory and does not install keyboard hooks. Explicit outgoing chat
sending uses normal Windows keyboard events to paste the translated clipboard
text into Dota after checking that the game is still foreground. Screen capture
for optional hero portraits and speaker names and optional audio capture are
separate features."""
import itertools
import logging
import queue
import re
import secrets
import threading
import time
import unicodedata
from collections import Counter

from . import config as cfgmod
from . import dota
from .gsi import SLOT_COLORS, ChatMessage, GSIServer, normalize_chat_key
from .langdetect import LocalLanguageFilter
from .heroart import HeroArt
from .heroid import hero_display
from .history import History
from .i18n import t
from .ocr import WindowsOcr
from .overlay import GRAY, Overlay, Row
from .overlay_layouts import LAYOUT_FIELDS, inline_active, layout_snapshot, promote_to_custom
from .players import Players
from .portraits import PortraitCache
from .speakers import SpeakerReader
from .voice.sources import DOTA_EXE, app_name, valid_exe
from .voice.supervisor import VoiceSupervisor
from .translator import (provider_learned_operation_budget, provider_ready, translate_chat, translate_chat_batch,
                         translate_chat_google_only)
from .langcodes import normalize_source_language
from .workers import BoundedExecutor, MicroBatcher, OrderedResultBuffer

log = logging.getLogger(__name__)
ORANGE, CYAN = "#FFB74D", "#4FC3F7"
# When this many Gemini batches already wait behind the running ones, new lines go straight to the
# parallel Google path instead of queueing until they are too old to be useful.
GEMINI_OVERFLOW_BACKLOG = 2
# Language code of a result that is only a fallback (the original text, no translation was obtained).
TRANSLATION_FAILED_LANG = "?"
# The only compose modes that type into Dota's chat; anything else just puts the translation on the clipboard.
SEND_MODES = ("team", "all")
# How long a message of yours is waited for in Dota's chat events. One the app itself put into the chat comes
# back at once; a copied translation may be pasted (and only then sent) much later.
ECHO_SECONDS = 120.0
COPY_ECHO_SECONDS = 600.0
MAX_AWAITING_ECHO = 32


def effective_compose_mode(mode: str, compose_enabled: bool = True) -> str:
    """What a finished compose request is allowed to do.

    Typing into Dota exists only for the in-game box (hotkey) and only while "Write from the game" is on.
    Everything else - the Live chat "Translate & copy" button included - just copies to the clipboard.
    """
    return mode if (mode in SEND_MODES and compose_enabled) else "copy"


def _comparison_form(text: str) -> str:
    """Case, spacing, punctuation and emoticon glyphs removed: two lines with the same form say the same thing."""
    text = normalize_chat_key(unicodedata.normalize("NFKC", str(text)))
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("P"))
    return re.sub(r"\s+", " ", text).strip()


def same_after_translation(original: str, translated: str) -> bool:
    """True when the "translation" is just the original again (slang, names, already the target language)."""
    form = _comparison_form(original)
    return bool(form) and form == _comparison_form(translated)


class Engine:
    def __init__(self, root, cfg: dict):
        self.cfg = cfg
        self.events: queue.Queue = queue.Queue()  # → GUI: ("record", dict)
        self.history = History(cfgmod.HISTORY_PATH)
        self.overlay = Overlay(root, cfg["overlay"], cfg["overlay_enabled"])
        self._ensure_gsi_token()
        self.gsi = GSIServer(int(cfg["gsi_port"]), self.on_message, token=cfg["gsi_token"])
        # When the GSI cfg was (re)written, a running Dota must be restarted
        # (it reads these files only at launch). 0.0 = untouched this session.
        self.gsi_cfg_written_at = 0.0
        # Bounded workers plus a short gather window keep bursts finite. Gemini
        # can translate a small group in one API request; other providers keep
        # their existing single-message path and three-way parallelism.
        self._incoming_workers = BoundedExecutor(max_workers=3, max_pending=64, name="dct-translate")
        # Gemini batches get their own small pool. Two in flight keep one lost or slow call from stalling
        # every later line; the ordered buffer below restores GSI order, and the provider governor still
        # bounds the request rate. (Review R1: a single FIFO worker made one lost call a ~15 s outage.)
        gemini_workers = max(1, min(3, int(cfg.get("gemini_batch_workers", 2))))
        self._gemini_batch_workers = BoundedExecutor(
            max_workers=gemini_workers, max_pending=64, name="dct-gemini-batch")
        self.lang_votes: Counter = Counter()
        # your translated messages until Dota reports them: normalised text -> [{"draft", "at", "recorded"}]
        self.sent: dict[str, list[dict]] = {}
        self.stats = {"in": 0, "out": 0, "voice": 0, "skipped_local": 0}
        # Offline language detection (fastText / CLD3): skips lines already in the target language. It is only
        # consulted AFTER the user's "messages that are not translated" list (see on_message).
        self.langdetect = LocalLanguageFilter(lambda: self.cfg, cfgmod.resource_path("assets/lid.176.ftz"))
        self.portraits = PortraitCache()
        # Who spoke, when GSI only says which player: portraits from the user's own install, names read from
        # the game's chat line. It does not look where this app's overlay is drawn.
        self.speakers = SpeakerReader(self.portraits, WindowsOcr(), covered=self.overlay.covers,
                                      art=HeroArt(cfgmod.HERO_ART_DIR))
        self._init_voice()
        self.lock = threading.Lock()
        # A sequence that never completes (lost task, bug) is abandoned after the message deadline plus
        # a margin, so history/Live never freeze behind it.
        hole_seconds = max(1.0, float(cfg.get("incoming_max_wait_seconds", 10.0))) + 10.0
        self._incoming_order = OrderedResultBuffer(self._deliver_incoming, max_hole_seconds=hole_seconds)
        batch_size = max(1, min(8, int(cfg.get("incoming_batch_max_size", 8))))
        pending_limit = max(batch_size, min(256, int(cfg.get("incoming_max_pending", 64))))
        batch_window = max(0, min(1000, int(cfg.get("incoming_batch_window_ms", 120))))
        self._incoming_batcher = MicroBatcher(
            self._dispatch_incoming_batch,
            batch_window_ms=batch_window,
            max_batch=batch_size,
            max_pending=pending_limit,
        )
        self.dota_dir = dota.normalize(cfg.get("dota_dir")) or dota.find_dota_dir()
        from .ai import chatgpt_plan
        chatgpt_plan.SAVE_HOOK = self._save_chatgpt_session

    def _ensure_gsi_token(self):
        """Create the per-install secret that authenticates Dota's GSI payloads."""
        if not dota.is_valid_token(self.cfg.get("gsi_token")):
            self.cfg["gsi_token"] = secrets.token_urlsafe(24)
            cfgmod.save(self.cfg)

    def _save_chatgpt_session(self, creds_json: str):
        """The ChatGPT token rotates on renewal: save the new one (encrypted) without reconfiguring the translator."""
        from .ai import encrypt_key
        token = encrypt_key(creds_json)
        with cfgmod.LOCK:
            self.cfg.setdefault("ai_keys_enc", {})["chatgpt"] = token
            cfgmod.save(self.cfg)

    # ---------- ciclo de vida ----------
    def start(self):
        self.gsi.start()  # raises OSError if the port is in use
        if self.dota_dir and self.cfg.get("auto_install_gsi", True) and not self.gsi_installed():
            try:
                dota.install(self.dota_dir, int(self.cfg["gsi_port"]), self.cfg["gsi_token"])
                self.gsi_cfg_written_at = time.time()
                log.info("GSI integration installed in %s", self.dota_dir)
            except OSError:
                log.exception("could not install the GSI integration")
        self.apply()
        self.sync_voice()

    def sync_hero_art(self) -> bool:
        """Fetches the hero pictures that are not saved yet (one background pass; nothing when all are here or the
        switch is off). Called after start-up and when the switch is turned on; the on-demand fetch stays as fallback."""
        art = getattr(getattr(self, "speakers", None), "art", None)
        if art is None or not self.cfg.get("download_hero_art", True):
            return False
        try:
            return art.sync_all(enabled=lambda: bool(self.cfg.get("download_hero_art", True)))
        except Exception:
            log.debug("could not start the hero picture pass", exc_info=True)
            return False

    def retry_hero_art(self) -> str:
        """The Retry button: forgets the failed downloads and starts a new pass. Returns "started", "busy" (a pass is
        running), "off" (the switch is off or there is no picture store) or "error"."""
        art = getattr(getattr(self, "speakers", None), "art", None)
        if art is None or not self.cfg.get("download_hero_art", True):
            return "off"
        try:
            started = art.retry(enabled=lambda: bool(self.cfg.get("download_hero_art", True)))
        except Exception:
            log.debug("could not restart the hero picture pass", exc_info=True)
            return "error"
        return "started" if started else "busy"

    def missing_hero_art(self) -> list[str]:
        """The web addresses of the hero pictures that are not saved yet (for the manual download)."""
        from . import heroart
        art = getattr(getattr(self, "speakers", None), "art", None)
        if art is None:
            return []
        try:
            return [heroart.URL.format(hero=hero) for hero in art.missing()]
        except Exception:
            log.debug("could not list the missing hero pictures", exc_info=True)
            return []

    def shutdown(self):
        self.gsi.stop()
        self._incoming_batcher.stop(flush=False)
        self._incoming_workers.shutdown(wait=False)
        self._gemini_batch_workers.shutdown(wait=False)
        self._voice_sup.shutdown()

    # ---------- settings ----------
    def set(self, path: str, value):
        """Changes an option ('overlay.font_size'), saves it and applies it."""
        with cfgmod.LOCK:       # one change at a time, so what is applied is always what was saved last
            keys = self._change(path, value)
        if keys[0] in ("voice_enabled", "voice_model", "voice_use_gpu"):
            self.sync_voice(restart=keys[0] != "voice_enabled")
        if path == "download_hero_art" and value:  # turned on: fetch what is missing now, not at the next start
            self.sync_hero_art()

    def _change(self, path: str, value) -> list[str]:
        node = self.cfg
        keys = path.split(".")
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        if keys[0] == "overlay" and len(keys) == 2 and node.get("position_preset", "custom") != "custom" \
                and (keys[-1] in ("x_frac", "y_frac", "width_frac")
                     or (keys[-1] == "position_preset" and value == "custom")):
            promote_to_custom(node, self.overlay.effective_config())
        node[keys[-1]] = value
        if keys[0] == "overlay" and keys[-1] in LAYOUT_FIELDS:
            # Manual movement/width edits switch from a preset to a custom layout.
            if keys[-1] in ("x_frac", "y_frac", "width_frac"):
                node["position_preset"] = "custom"
            resolution = self.overlay.active_resolution_key
            if resolution:
                node.setdefault("layouts", {})[resolution] = layout_snapshot(node)
        cfgmod.save(self.cfg)
        self.apply()
        return keys

    def apply(self):
        from . import translator
        self.langdetect.prepare()  # (re)selects/loads the local detector in the background; cheap when unchanged
        from .ai import decrypt_key
        engine = self.cfg.get("translator_engine", "google")
        translator.configure(engine, decrypt_key((self.cfg.get("ai_keys_enc") or {}).get(engine, "")),
                             (self.cfg.get("ai_models") or {}).get(engine, ""),
                             (self.cfg.get("ai_base_urls") or {}).get(engine, ""),
                             rate_wait_seconds=self.cfg.get("provider_rate_wait_seconds", 1.5),
                             max_ops_per_minute=self.cfg.get("provider_max_ops_per_minute", 0),
                             prefetch=True)
        self.overlay.apply_cfg(self.cfg["overlay"])
        self.overlay.set_enabled(bool(self.cfg["overlay_enabled"]))

    def _speaker(self, msg: ChatMessage) -> bytes | None:
        """The speaker's portrait; also fills in the hero and name GSI did not send. Display only: neither is
        ever sent to a translator. The name (not the hero) is saved in the History while ``save_player_names`` is on."""
        if not (self.cfg.get("show_hero_icons", True) or self.cfg.get("read_speaker_names", False)):
            return None
        try:
            speaker = self.speakers.resolve(msg.match_id, msg.player_id, self.cfg, hero=msg.hero_name,
                                            name=msg.player_name,
                                            game=getattr(getattr(self, "gsi", None), "picture_game", 0))
        except Exception:
            log.exception("could not get the hero portrait")
            return None
        msg.hero_name, msg.player_name = speaker.hero, speaker.name
        self.players.saw(msg.match_id, msg.player_id, speaker.name)
        return speaker.icon

    # ---------- Dota / GSI ----------
    def gsi_installed(self) -> bool:
        return dota.is_installed(self.dota_dir, int(self.cfg["gsi_port"]), self.cfg["gsi_token"])

    def set_dota_dir(self, folder: str) -> bool:
        d = dota.normalize(folder)
        if not d:
            return False
        self.dota_dir = d
        self.set("dota_dir", str(d))
        return True

    def detect_dota_dir(self) -> bool:
        """The 'Detect' button: look for the Steam library that holds Dota 2 (dota.find_dota_dir) and use it."""
        folder = dota.find_dota_dir()
        return bool(folder) and self.set_dota_dir(str(folder))

    def install_gsi(self):
        dota.install(self.dota_dir, int(self.cfg["gsi_port"]), self.cfg["gsi_token"])
        self.gsi_cfg_written_at = time.time()
        self.set("auto_install_gsi", True)

    def uninstall_gsi(self):
        dota.uninstall(self.dota_dir)
        self.set("auto_install_gsi", False)

    # ---------- languages ----------
    def outgoing_lang(self) -> str:
        lang = self.cfg.get("outgoing_lang", "auto")
        if lang != "auto":
            return lang
        with self.lock:
            if self.lang_votes:
                return self.lang_votes.most_common(1)[0][0]
        return self.cfg.get("outgoing_fallback_lang", "ru")

    # ---------- incoming messages ----------
    def _adaptive_incoming_batch_window(self) -> int:
        """Gather a little longer only after Gemini has demonstrated quota pressure."""
        base = max(0, min(1000, int(self.cfg.get("incoming_batch_window_ms", 120))))
        if self.cfg.get("translator_engine", "google") != "gemini":
            return 0  # only Gemini batches; waiting would just add latency for the other engines
        budget = provider_learned_operation_budget("gemini")
        if budget is None or budget > 10:
            return base
        if budget <= 2:
            return max(base, 900)
        if budget <= 5:
            return max(base, 600)
        return max(base, 350)

    @property
    def _inline_ids(self) -> dict[int, int]:
        """Experimental inline mode: the overlay line each incoming sequence's translation belongs to."""
        return self.__dict__.setdefault("_inline_map", {})

    def _next_game_line(self) -> int:
        return next(self.__dict__.setdefault("_game_counter", itertools.count(1)))

    def _inline_on(self) -> bool:
        return inline_active(self.cfg.get("overlay") or {})

    def _note_game_line(self, msg: ChatMessage) -> int | None:
        """Experimental inline mode: tells the overlay about EVERY chat line of the game (each takes a row in the
        game's box, translated or not). Returns the id its translation is attached to, None when the mode is off."""
        if not self._inline_on():
            return None
        try:
            pid = msg.player_id
            known = isinstance(pid, int) and 0 <= pid < 10
            color = SLOT_COLORS[pid][1] if known else CYAN
            seat = t(SLOT_COLORS[pid][0]) if known else t("test")
            learned = ""
            try:  # a name read earlier (no screen is read here); its width is what the game draws
                learned = self.speakers.cached_name(msg.match_id, pid) if known else ""
            except Exception:
                log.debug("could not look up a learned name", exc_info=True)
            name = msg.player_name or learned or hero_display(msg.hero_name) or seat  # no display-only markers
            gid = self._next_game_line()
            # the game itself draws a tag only on team chat; all chat has none (measured on screenshots)
            tag = "" if msg.channel == "all" else self._channel_tag(msg.channel)
            self.overlay.note_game_line(gid, {"tag": tag, "name": name, "color": color, "text": msg.text})
            return gid
        except Exception:
            log.exception("could not note a chat line for the inline overlay")
            return None

    # ---------- players you muted here ----------
    @property
    def players(self) -> Players:
        return self.__dict__.setdefault("_players", Players())

    def _match_now(self) -> str:
        return getattr(getattr(self, "gsi", None), "match_id", "") or ""

    def set_muted(self, player_id: int, muted: bool) -> None:
        """The mute button of the Live page: that player's chat is not translated, listed or drawn (this match)."""
        self.players.mute(self._match_now(), player_id, bool(muted))
        log.info("player %d %s", player_id, "muted" if muted else "unmuted")

    def player_bar(self) -> list[dict]:
        """The ten players of this match for the Live page: muted, whether it is you, and the name if one was seen."""
        match = self._match_now()
        muted = set(self.players.muted(match))
        you = getattr(getattr(self, "gsi", None), "local_seat", None)
        return [{"muted": seat in muted, "you": seat == you, "name": self.players.name(match, seat)}
                for seat in range(len(SLOT_COLORS))]

    def on_message(self, msg: ChatMessage):
        key = normalize_chat_key(msg.text)
        self.players.saw(msg.match_id, msg.player_id, msg.player_name)
        muted = self.players.is_muted(msg.match_id, msg.player_id)
        # A player muted here is expected to be muted in Dota too: the game then draws no line for him.
        game_line = None if muted else self._note_game_line(msg)
        # Exact event de-duplication belongs to GSIServer (match + game time + sender + channel + text). Do not
        # suppress a player who legitimately repeats the same short message.
        if self._take_echo(key, msg):  # a message of yours: listed as sent now, and not translated back
            return
        if muted:  # nothing of it is looked at, sent to a translator, drawn or kept
            return
        # 1) The user's "messages that are not translated" list always wins. 2) Only then the local language check.
        if self._is_ignored(key) or not any(c.isalpha() for c in msg.text):
            return
        if self._skip_as_target_language(msg.text):
            return
        sequence = self._incoming_order.issue()
        try:
            if game_line is None:
                self.overlay.push_pending(sequence, self._pending_overlay_segments(msg))
            else:  # inline mode: nothing is drawn until the translation arrives, and then next to the game's line
                self._inline_ids[sequence] = game_line
            # When Gemini returns a rate-limit response, its learned budget also
            # lengthens the gather window so nearby chat lines share the next call.
            self._incoming_batcher.set_window_ms(self._adaptive_incoming_batch_window())
            entry = (sequence, msg, time.monotonic())
            accepted = self._incoming_batcher.push(entry)
            reason = "translation queue full"
        except Exception:
            # The sequence is already issued: it must be completed or later history rows would wait for it.
            log.exception("could not queue incoming chat for translation")
            accepted, reason = False, "translation could not be queued"
        if not accepted:
            log.warning("incoming chat not translated (%s); showing original chat", reason)
            self._complete_incoming(sequence, msg, ("?", self._target_lang(), msg.text, None), reason)

    def _is_ignored(self, key: str) -> bool:
        """``key`` is a normalised message (``normalize_chat_key``); the list entries use the same normaliser."""
        return key in {normalize_chat_key(s) for s in self.cfg.get("ignore_messages", [])}

    def _skip_as_target_language(self, text: str) -> bool:
        """Local detection: True when the line is already in the selected target language (no request needed)."""
        decision = self.langdetect.decide(text, self.cfg.get("incoming_target_lang") or "")
        if decision.skip:
            self.stats["skipped_local"] += 1
            log.debug("not translated (already %s, p=%.2f): %r", decision.lang, decision.prob, text[:60])
        return decision.skip

    def _target_lang(self) -> str:
        return self.cfg.get("incoming_target_lang") or "en"

    def _dispatch_incoming_batch(self, batch):
        """Hand a gathered batch to the right worker pool; never lose an entry.

        ``own`` holds the entries this call is still responsible for. Whatever goes wrong, every entry
        left in it is completed with the original text, so no pending overlay row or ordered-buffer
        sequence is left behind.
        """
        own = list(batch)
        try:
            self._route_incoming_batch(own)
        except Exception:
            log.exception("incoming-chat dispatch failed; showing original chat")
            for entry in list(own):
                self._fail_incoming_entry(entry, "translation dispatch failed", own)

    @staticmethod
    def _disown(own: list, entry):
        own[:] = [item for item in own if item is not entry]

    def _fail_incoming_entry(self, entry, reason: str, own: list):
        sequence, msg, _received_at = entry
        self._disown(own, entry)
        self._complete_incoming(sequence, msg, ("?", self._target_lang(), msg.text, None), reason)
        self._incoming_batcher.done(1)

    def _route_incoming_batch(self, own: list):
        max_age = max(1.0, float(self.cfg.get("incoming_max_wait_seconds", 10.0)))
        fresh = []
        for entry in list(own):
            if time.monotonic() - entry[2] > max_age:
                self._fail_incoming_entry(entry, "message too old to translate", own)
            else:
                fresh.append(entry)
        if not fresh:
            return

        engine = self.cfg.get("translator_engine", "google")
        google_only = False
        if engine == "gemini":
            if provider_ready("gemini") and self._gemini_batch_workers.backlog < GEMINI_OVERFLOW_BACKLOG:
                future = self._gemini_batch_workers.submit(self._process_incoming_batch, fresh)
                if future is None:
                    for entry in fresh:
                        self._fail_incoming_entry(entry, "translation worker queue full", own)
                    return
                for entry in fresh:
                    self._disown(own, entry)
                future.add_done_callback(lambda completed, entries=fresh:
                                         self._finish_incoming_batch(entries, completed))
                return
            # Gemini is paused/unavailable or its batch workers are backed up: translate line by line in
            # parallel instead of queueing behind them (the lines would be too old by the time they run).
            google_only = provider_ready("gemini")

        # Google, Claude, OpenAI-compatible providers and ChatGPT keep their independent requests with
        # the original three-way concurrency.
        for entry in fresh:
            sequence, msg, received_at = entry
            future = self._incoming_workers.submit(self._process_incoming_entry, (msg, received_at, google_only))
            if future is None:
                self._fail_incoming_entry(entry, "translation worker queue full", own)
            else:
                self._disown(own, entry)
                future.add_done_callback(
                    lambda completed, seq=sequence, message=msg:
                    self._finish_incoming(seq, message, completed)
                )

    def _finish_incoming(self, sequence: int, msg: ChatMessage, future):
        if future.cancelled():
            self._complete_incoming(sequence, msg, None, None)
            self._incoming_batcher.done(1)
            return
        try:
            result, error = future.result()
        except Exception:
            log.exception("unexpected incoming-chat worker failure")
            result = ("?", self.cfg["incoming_target_lang"], msg.text, None)
            error = "translation worker failed"
        self._complete_incoming(sequence, msg, result, error)
        self._incoming_batcher.done(1)

    def _finish_incoming_batch(self, entries, future):
        try:
            results = future.result()
            if len(results) != len(entries):
                raise RuntimeError("batch worker returned a mismatched result count")
        except Exception:
            log.exception("unexpected incoming-chat batch failure")
            target = self.cfg["incoming_target_lang"]
            results = [(("?", target, msg.text, None), "translation batch failed")
                       for _sequence, msg, _received_at in entries]
        for (sequence, msg, _received_at), (result, error) in zip(entries, results):
            self._complete_incoming(sequence, msg, result, error)
            self._incoming_batcher.done(1)

    def _complete_incoming(self, sequence: int, msg: ChatMessage, result, error):
        # Update the matching overlay row as soon as this individual result is
        # ready. A slow earlier line must not prevent later pending rows from
        # being replaced, while history remains committed in GSI order below.
        try:
            if self.players.is_muted(msg.match_id, msg.player_id):  # muted while it was being translated
                result = error = None
                self._inline_ids.pop(sequence, None)
                self.overlay.remove_pending(sequence)
            elif sequence in self._inline_ids:
                self._complete_inline(self._inline_ids.pop(sequence), sequence, msg, result, error)
            elif result is None:
                self.overlay.remove_pending(sequence)
                log.info("incoming line %s: overlay=removed reason=already-in-target-language chars=%d",
                         sequence, len(msg.text))
            else:
                detected, target, translated, icon = result
                # A fallback (error, offline, too late, queue full...) carries the original text only.
                failed = bool(error) or detected == TRANSLATION_FAILED_LANG
                unchanged = not failed and same_after_translation(msg.text, translated)
                # Reason only, never the chat text: what the overlay did with this line and why.
                log.info("incoming line %s: overlay=%s reason=%s detected=%s chars=%d", sequence,
                         "removed" if (unchanged and not self._overlay_shows_unchanged()) else "drawn",
                         f"failed ({error or 'no translation'})" if failed
                         else ("unchanged" if unchanged else "translated"), detected, len(msg.text))
                if unchanged and not self._overlay_shows_unchanged():
                    # Nothing to translate (slang, names, already the target language): History and Live chat
                    # still get the row; the overlay does not draw an "untranslated" line.
                    self.overlay.remove_pending(sequence)
                else:
                    preview = self._incoming_record_for_overlay(msg, detected, target, translated, icon)
                    segments = self._overlay_segments(preview)
                    if failed:
                        # Never let a fallback pass for a finished translation.
                        note, parts = t("overlay_not_translated"), getattr(segments, "parts", None)
                        segments = Row(segments + [(note, GRAY)], {**parts, "note": note} if parts else None)
                    self.overlay.complete_pending(sequence, segments, icon=icon)
        except Exception:
            # An overlay problem must never keep this sequence from completing.
            log.exception("could not update the overlay row for an incoming line")
        self._incoming_order.complete(sequence, (msg, result, error))

    def _complete_inline(self, game_line: int, sequence: int, msg: ChatMessage, result, error):
        """Inline mode: the translation goes after the game's own line; lines that need none stay as they are."""
        if result is None:
            log.info("incoming line %s: inline=none reason=already-in-target-language chars=%d", sequence,
                     len(msg.text))
            return
        detected, _target, translated, _icon = result
        failed = bool(error) or detected == TRANSLATION_FAILED_LANG
        unchanged = not failed and same_after_translation(msg.text, translated)
        log.info("incoming line %s: inline=%s reason=%s detected=%s chars=%d", sequence,
                 "none" if unchanged else "drawn",
                 f"failed ({error or 'no translation'})" if failed else ("unchanged" if unchanged else "translated"),
                 detected, len(msg.text))
        if unchanged:
            return
        # A fallback never passes for a finished translation.
        self.overlay.set_game_translation(game_line, t("overlay_not_translated").strip("()") if failed
                                          else translated, name=msg.player_name or None)

    def _overlay_shows_unchanged(self) -> bool:
        return bool((self.cfg.get("overlay") or {}).get("show_unchanged", False))

    def _deliver_incoming(self, completed):
        msg, result, error = completed
        if result is None or self.players.is_muted(msg.match_id, msg.player_id):
            return  # already in the target language, or its player has been muted
        detected, target, translated, icon = result
        with self.lock:
            self.stats["in"] += 1
        rec = self._record("in", msg.match_id, msg.channel, msg.player_id, detected, target, msg.text, translated,
                           icon=icon, player_name=msg.player_name or "")
        # Names/heroes are optional display metadata. Only the player NAME may be saved (History column
        # ``player_name``, switch ``save_player_names``); hero ids/names and the metadata confidence are
        # never persisted, and none of them is ever sent to a provider.
        if msg.player_name:
            rec["player_name"] = msg.player_name
        if msg.hero_name:
            rec["hero_name"] = msg.hero_name
        if msg.metadata_confidence == "fallback":
            rec["metadata_confidence"] = "fallback"
        if error:
            rec["error"] = error
        self._show(rec, overlay=False)

    def _process_incoming_batch(self, entries):
        max_age = max(1.0, float(self.cfg.get("incoming_max_wait_seconds", 10.0)))
        live_indices = [index for index, (_sequence, _msg, received_at) in enumerate(entries)
                        if time.monotonic() - received_at <= max_age]
        results = [(("?", self.cfg["incoming_target_lang"], msg.text, None),
                    "message too old to translate")
                   for _sequence, msg, _received_at in entries]
        if not live_indices:
            return results

        target = self.cfg["incoming_target_lang"]
        icons_by_index = {}
        # Newest first: only the newest line of the game's chat can still be on screen to be looked at.
        for index in reversed(live_indices):
            icons_by_index[index] = self._speaker(entries[index][1])
        # A worker may have waited behind an earlier slow request. Re-check
        # age immediately before sending chat text to a provider.
        still_live = [index for index, (_sequence, _msg, received_at) in enumerate(entries)
                      if index in live_indices and time.monotonic() - received_at <= max_age]
        live_indices = still_live
        messages = [entries[index][1] for index in live_indices]
        if not messages:
            return results

        # The provider gets the oldest line's deadline so it can size its attempts (and its single retry).
        deadline = min(entries[index][2] for index in live_indices) + max_age
        translated_rows = translate_chat_batch([msg.text for msg in messages], target, deadline=deadline)
        # A provider may time out after its HTTP client deadline. Never place a
        # stale translation into live chat after the configured message age.
        expired_after_request = {
            index for index in live_indices
            if time.monotonic() - entries[index][2] > max_age
        }
        if len(translated_rows) != len(messages):
            raise RuntimeError("translator returned a mismatched batch result count")

        for local_index, (msg, (translated, detected)) in enumerate(zip(messages, translated_rows)):
            original_index = live_indices[local_index]
            icon = icons_by_index.get(original_index)
            if original_index in expired_after_request:
                results[original_index] = (("?", target, msg.text, icon), "translation response arrived too late")
                continue
            if detected == TRANSLATION_FAILED_LANG:
                # Every provider failed for this row: the translator handed back the original text.
                results[original_index] = ((TRANSLATION_FAILED_LANG, target, msg.text, icon), "translation failed")
                continue
            same = detected.split("-")[0] == target.split("-")[0]
            if not same and detected not in ("?", "auto", "und"):
                with self.lock:
                    self.lang_votes[detected] += 1
            if same and self.cfg.get("skip_if_source_is_target", True):
                result = None
            else:
                result = (detected, target, translated, icon)
            results[original_index] = (result, None)
        return results

    def _process_incoming_entry(self, entry):
        msg, received_at, *options = entry
        google_only = bool(options and options[0])
        max_age = max(1.0, float(self.cfg.get("incoming_max_wait_seconds", 10.0)))
        if time.monotonic() - received_at > max_age:
            return ("?", self.cfg["incoming_target_lang"], msg.text, None), "message too old to translate"
        result, error = self._process_incoming(msg, google_only=google_only)
        if time.monotonic() - received_at > max_age:
            return ("?", self.cfg["incoming_target_lang"], msg.text, None), "translation response arrived too late"
        return result, error

    def _process_incoming(self, msg: ChatMessage, google_only: bool = False):
        """Returns ``(result, error)``. ``error`` is set when no translation could be obtained; the result then
        carries the original text (the overlay marks it, History/Live keep the row)."""
        # portrait first: the sooner, the more faithful to the moment of the message
        icon = self._speaker(msg)
        target = self.cfg["incoming_target_lang"]
        try:
            if google_only:
                translated, detected = translate_chat_google_only(msg.text, target)
            else:
                translated, detected = translate_chat(msg.text, target)
        except Exception:
            log.exception("translation error")
            return (TRANSLATION_FAILED_LANG, target, msg.text, icon), "translation failed"
        # A translation that came back is never a failure, whatever the provider says about the source language
        # ("?" would be read as the failure marker and the unchanged line drawn with "(not translated)").
        detected = normalize_source_language(detected)
        same = detected.split("-")[0] == target.split("-")[0]
        if not same and detected not in ("?", "auto", "und"):
            with self.lock:
                self.lang_votes[detected] += 1
        if same and self.cfg.get("skip_if_source_is_target", True):
            return None, None
        return (detected, target, translated, icon), None

    def _incoming_record_for_overlay(self, msg, detected, target, translated, icon):
        return {"direction": "in", "player_id": msg.player_id, "channel": msg.channel,
                "player_name": msg.player_name, "hero_name": msg.hero_name,
                "metadata_confidence": msg.metadata_confidence,
                "src_lang": detected, "tgt_lang": target, "original": msg.text,
                "translated": translated, "icon": icon}

    def _speaker_row(self, pid, player_name, hero_name, confidence) -> tuple[str, str, str]:
        """(colour, label of the classic look, name of the game-like look) of an incoming line."""
        known = isinstance(pid, int) and 0 <= pid < 10
        color = SLOT_COLORS[pid][1] if known else CYAN
        seat = t(SLOT_COLORS[pid][0]) if known else t("test")
        hero = hero_display(hero_name)
        label = player_name or seat
        if hero:
            label = f"{label} · {hero}"
        name = player_name or hero or seat  # the game-like look shows the hero as a portrait
        if confidence == "fallback":
            label, name = f"{label} · {t('metadata_fallback')}", f"{name} · {t('metadata_fallback')}"
        return color, label, name

    @staticmethod
    def _channel_tag(channel: str) -> str:
        return {"all": f"[{t('ch_all')}]", "team": f"[{t('ch_team')}]"}.get(channel, "")

    def _pending_overlay_segments(self, msg):
        color, label, name = self._speaker_row(msg.player_id, msg.player_name, msg.hero_name,
                                               msg.metadata_confidence)
        tag = self._channel_tag(msg.channel)
        return Row([(f"{tag} {label}: ".lstrip(), color), ("… ", GRAY), (msg.text, GRAY)],
                   {"tag": tag, "name": name, "color": color, "text": f"… {msg.text}", "pending": True})

    # ---------- your messages (typed in the interface) ----------
    def compose(self, text: str, lang: str | None = None, mode: str = "copy"):
        """Translates a message of yours. lang=None → default language (the team's if 'auto').
        mode: 'copy' (Live chat: copy only) | 'team' / 'all' (in-game box: send to that chat).
        Typing into Dota needs 'team'/'all' AND the "Write from the game" switch (``compose_enabled``); any other
        combination is reduced to 'copy' here, so the clipboard is the most a Live chat request can ever do.
        The result reaches the program as ("composed", (draft, mode)). A draft is NOT a sent message: nothing is
        written to History or shown in Live chat until the app presses Enter in Dota (``confirm_sent``) or Dota
        reports the line in its chat events (``on_message``)."""
        mode = effective_compose_mode(mode, bool(self.cfg.get("compose_enabled", True)))

        def run():
            target = lang or self.outgoing_lang()
            try:
                translated, detected = translate_chat(text, target)
            except Exception:
                log.exception("error translating your message")
                translated, detected = text, "?"
            draft = {"direction": "out", "channel": mode if mode in SEND_MODES else "", "match_id": self.gsi.match_id,
                     "src_lang": detected, "tgt_lang": target, "original": text, "translated": translated}
            self._await_echo(draft)  # before the program can send it: its echo must find the entry
            self.events.put(("composed", (draft, mode)))
        threading.Thread(target=run, daemon=True).start()

    def _forget_stale_echoes(self, now: float):
        """Call with ``self.lock`` held."""
        for key in list(self.sent):
            entries = [e for e in self.sent[key]
                       if now - e["at"] <= (ECHO_SECONDS if e["recorded"] else COPY_ECHO_SECONDS)]
            if entries:
                self.sent[key] = entries
            else:
                del self.sent[key]

    def _await_echo(self, draft: dict):
        """Remembers a translated message of yours until it is known to have been sent."""
        key = normalize_chat_key(draft["translated"])
        now = time.time()
        with self.lock:
            self._forget_stale_echoes(now)
            # the same text translated again replaces the earlier draft that was not sent
            entries = [e for e in self.sent.pop(key, []) if e["recorded"]]
            entries.append({"draft": draft, "at": now, "recorded": False})
            self.sent[key] = entries  # last in the dict = newest
            while sum(map(len, self.sent.values())) > MAX_AWAITING_ECHO:
                oldest = next(iter(self.sent))
                self.sent[oldest].pop(0)
                if not self.sent[oldest]:
                    del self.sent[oldest]

    def _take_echo(self, key: str, msg: ChatMessage) -> bool:
        """True when this chat line is a message of yours coming back from Dota. A draft that was not listed yet
        (you pasted it yourself) is listed now, because this is the proof that it was sent."""
        with self.lock:
            self._forget_stale_echoes(time.time())
            entries = self.sent.get(key)
            if not entries:
                return False
            entry = next((e for e in entries if e["recorded"]), None)
            if entry is None:
                # Someone else writing the same words must not make your unsent draft count as sent.
                seat = getattr(self.gsi, "local_seat", None)
                if seat is not None and msg.player_id is not None and msg.player_id != seat:
                    log.info("a chat line matches a translation of yours but another player wrote it")
                    return False
                entry = entries[0]
            entries.remove(entry)
            if not entries:
                del self.sent[key]
        if not entry["recorded"]:
            self._record_sent(entry["draft"], msg.channel, msg.match_id)
        return True

    def confirm_sent(self, draft: dict):
        """The app itself pressed Enter in Dota: the message is sent, with no need to wait for Dota to report it."""
        with self.lock:
            entry = next((e for entries in self.sent.values() for e in entries
                          if e["draft"] is draft and not e["recorded"]), None)
            if entry is None:
                return  # Dota reported it first: it is listed already
            entry["recorded"], entry["at"] = True, time.time()
        self._record_sent(draft, draft["channel"], draft["match_id"])

    def _record_sent(self, draft: dict, channel: str, match_id: str):
        with self.lock:
            self.stats["out"] += 1
        rec = self._record("out", match_id or draft["match_id"], channel or draft["channel"], None,
                           draft["src_lang"], draft["tgt_lang"], draft["original"], draft["translated"])
        self._show(rec, overlay=False)
        if draft["channel"] in SEND_MODES:  # written in the in-game box; a Live chat copy is never drawn
            self.show_sent_on_overlay(rec)

    def show_sent_on_overlay(self, rec: dict) -> bool:
        """Draw a message of yours on the overlay - only one that was really sent into Dota's chat (in-game box,
        team/all channel). Anything else (Live chat copy, a failed or unsent draft) is never drawn."""
        if not rec or rec.get("direction") != "out" or rec.get("channel") not in SEND_MODES:
            return False
        try:
            self.overlay.push(self._overlay_segments(rec), icon=rec.get("icon"))
        except Exception:
            log.exception("could not draw your message on the overlay")
            return False
        return True

    # ---------- voz ----------
    def voice_ready(self) -> bool:
        from .voice import engine
        return engine.ready(self.cfg.get("voice_model", "turbo"),
                            bool(self.cfg.get("voice_use_gpu", True)))

    def _init_voice(self):
        """Starts/stops/restarts the VoiceService one at a time (see app/voice/supervisor.py); ``self.voice`` is
        its current service (None when voice is off)."""
        self.voice_status = "stopped"
        # Developer debug: the program the voice feature listens to. Never saved; Dota 2 at every start.
        self.voice_source = DOTA_EXE
        self.voice_last: tuple | None = None  # the last phrase: ("heard", lang, text, "") or ("ignored", lang, text, reason)
        self._voice_sup = VoiceSupervisor(self._make_voice_service, lambda: bool(self.cfg.get("voice_enabled")),
                                          self.voice_ready, self._on_voice_status)

    @property
    def voice(self):
        """The running VoiceService, or None."""
        supervisor = getattr(self, "_voice_sup", None)
        return supervisor.service if supervisor else None

    def _make_voice_service(self, on_status):
        from .voice.service import VoiceService
        source = getattr(self, "voice_source", DOTA_EXE)  # fixed for this service: changing it starts a new one
        return VoiceService(lambda: {**self.cfg, "voice_process": source}, self.on_voice_text, on_status,
                            on_ignored=self._on_voice_ignored)

    def set_voice_source(self, exe: str) -> bool:
        """Listens to another program (developer debug). Returns False for something that is not a program name.
        Not saved anywhere."""
        if exe != DOTA_EXE and not valid_exe(exe):
            return False
        if exe.lower() == self.voice_source.lower():
            return True
        self.voice_source = exe
        log.debug("voice: another listen source was chosen")
        if self.cfg.get("voice_enabled"):
            self.sync_voice(restart=True)
        return True

    def sync_voice(self, restart: bool = False):
        """Starts, stops or restarts the voice service according to the settings (never blocks the interface; a
        restart waits for the old service to stop completely before the new one starts)."""
        self._voice_sup.sync(restart)

    def wait_voice_idle(self, timeout: float | None = None) -> bool:
        """Blocks until the voice service has finished stopping/starting (call from a worker thread, not the GUI)."""
        return self._voice_sup.wait_idle(timeout)

    def voice_info(self) -> tuple[str, str]:
        """(model key, "cpu" | "cuda") the voice service uses or is about to use."""
        from .voice import engine as veng
        key = self.cfg.get("voice_model", "turbo")
        device = getattr(self.voice, "device", "") or veng.device_for(key, bool(self.cfg.get("voice_use_gpu", True)))
        return key, device

    def voice_error(self) -> str:
        """Why the voice service could not start (empty when there is no error)."""
        return str(getattr(self.voice, "error", "") or "")

    def _on_voice_status(self, status: str):
        self.voice_status = status
        if status in ("loading", "stopped", "unavailable"):
            self.voice_last = None  # a new service / voice off: the last phrase of the old one is history
        self.events.put(("voice_status", status))

    def _on_voice_ignored(self, lang: str, probability: float, reason: str, heard: str):
        """A phrase was recognised but is not translated: the interface says so (otherwise it just vanishes)."""
        self.voice_last = ("ignored", lang, heard, reason)
        self.events.put(("voice_status", self.voice_status))

    def on_voice_text(self, text: str, lang: str, speakers: list[int]):
        """A voice-chat phrase already transcribed by Whisper."""
        self.voice_last = ("heard", lang, text, "")
        self.events.put(("voice_status", getattr(self, "voice_status", "stopped")))
        if self._is_ignored(normalize_chat_key(text)):
            return  # the "messages that are not translated" list applies to voice transcripts too
        if speakers and all(self.players.is_muted(self._match_now(), seat) for seat in speakers):
            return  # only muted players were talking
        base = (lang or "").split("-")[0].lower()
        skipped = base in {c.lower() for c in self.cfg.get("voice_skip_langs", [])}
        if skipped and not self.cfg.get("voice_show_skipped", False):
            log.info("voice in '%s' is not translated (language filter)", base)
            return
        pid = speakers[0] if speakers else None
        icon = None
        if pid is not None and self.cfg.get("show_hero_icons", True):
            try:
                reader = getattr(self, "speakers", None)   # a picture already kept, else the top bar
                icon = (reader.voice_picture(self.gsi.match_id, pid, self.cfg, getattr(self.gsi, "picture_game", 0))
                        if reader else self.portraits.get(self.gsi.match_id, pid, self.cfg.get("topbar")))
            except Exception:
                log.exception("could not get the hero portrait")
        target = self.cfg["incoming_target_lang"]
        same = (lang or "").split("-")[0] == target.split("-")[0]
        if skipped or (same and self.cfg.get("skip_if_source_is_target", True)):
            translated = text  # without calling the translator
        else:
            try:
                translated, _ = translate_chat(text, target)
            except Exception:
                log.exception("translation error")
                translated = text
        with self.lock:
            self.stats["voice"] += 1
        # Another program's voice chat is not Dota's: it is shown, but not kept in the history.
        other = getattr(self, "voice_source", DOTA_EXE)
        other = other if other.lower() != DOTA_EXE else ""
        rec = self._record("voice", self.gsi.match_id, "", pid, lang, target, text, translated, icon=icon,
                           save=not other)
        rec["speakers"] = list(speakers)
        if other:
            rec["voice_app"] = app_name(other)
        self._show(rec)

    # ---------- vista previa ----------
    def preview_overlay(self):
        self.overlay.preview()
        for channel, seat, hero, source, lang, text in (
                ("team", 0, "crystal_maiden", "preview_src_1", "ru", "preview_1"),
                ("all", 4, "pudge", "preview_src_2", "zh-CN", "preview_2")):
            key, color = SLOT_COLORS[seat]
            tag = self._channel_tag(channel)
            self.overlay.push(Row([(f"{tag} {t(key)}: ", color), (t(source), "#FFFFFF"),
                                   (f"{lang}: {t(text)}", GRAY)],
                                  {"tag": tag, "name": t(key), "color": color, "text": t(source),
                                   "original": t(text), "own_time": True}))

    # ---------- utilities ----------
    def _record(self, direction, match_id, channel, player_id, src, tgt, original, translated, save=True,
                icon: bytes | None = None, player_name: str = "") -> dict:
        kw = dict(match_id=match_id, direction=direction, channel=channel, player_id=player_id,
                  src_lang=src, tgt_lang=tgt, original=original, translated=translated, icon=icon)
        if save and self.cfg.get("save_history", True):
            try:
                # the name is stored only while its own switch is on (default on)
                stored = player_name if self.cfg.get("save_player_names", True) else ""
                return self.history.add(**kw, player_name=stored)
            except Exception:
                log.exception("could not save to the history")
        return {**kw, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def _overlay_segments(self, rec: dict):
        own_time = False
        if rec["direction"] == "out":
            tag, color = self._channel_tag(rec.get("channel")), ORANGE
            name = f"{t('you')} → {rec['tgt_lang']}"
            prefix = f"{name}: "
        elif rec["direction"] == "voice":
            pid = rec.get("player_id")
            known = isinstance(pid, int) and 0 <= pid < 10
            name = t(SLOT_COLORS[pid][0]) if known else t("voice")
            if rec.get("voice_app"):
                name = f"{t('voice')} · {rec['voice_app']}"
            extra = len(rec.get("speakers") or []) - 1
            if extra > 0:
                name += f" +{extra}"
            tag, color, prefix = "🎤", SLOT_COLORS[pid][1] if known else CYAN, f"🎤 {name}: "
            own_time = True  # not a line of the game's chat: it does not fade with one
        else:
            color, label, name = self._speaker_row(rec.get("player_id"), rec.get("player_name"),
                                                   rec.get("hero_name"), rec.get("metadata_confidence"))
            tag = self._channel_tag(rec.get("channel"))
            prefix = f"{tag} {label}: ".lstrip()
        segs = [(prefix, color), (rec["translated"], "#FFFFFF")]
        original = ""
        if self.cfg.get("show_original", True) and rec["translated"].strip().lower() != rec["original"].lower():
            original = rec["original"]
            segs.append((f"{rec['src_lang']}: {original}", GRAY))
        return Row(segs, {"tag": tag, "name": name, "color": color, "text": rec["translated"],
                          "original": original, "own_time": own_time})

    def _show(self, rec: dict, *, overlay: bool = True):
        self.events.put(("record", rec))
        if overlay:
            self.overlay.push(self._overlay_segments(rec), icon=rec.get("icon"))
