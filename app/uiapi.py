"""The Python side of the window interface (app/webui).

``UiApi`` is the only object the web page can call (``window.pywebview.api``). It has exactly four public methods:
``get_state``, ``set``, ``action`` and ``poll``. Everything else is underscore-private, so the page can never reach the
engine, the file system or the network through it.

Rules kept here (pinned by tests/test_v1_2_27.py and tests/test_ui_parity.py):
- no network, no sockets, no process starts, no ``webview`` import: the launcher owns the window; folders, file
  dialogs, the clipboard, hotkeys and the program's exit are functions of a ``host`` object it hands in;
- ``set`` only accepts the keys of ``SETTINGS`` and validates every value (the table is app/uischema.py, the same
  one the page is drawn from); an API key is never sent back to the page (only a mask);
- the page can only copy a message: typing into Dota stays on the in-game hotkeys (``Engine.compose`` is always
  called with mode "copy");
- ``open_folder`` takes a name from a fixed list, never a path; the page never sends a path anywhere;
- the Dota folder is only handed to ``Engine.set_dota_dir`` (the one module that touches it), never opened here.

``host`` is app/program.py (all optional; a missing one makes its action answer
``{"ok": False, "error": "unavailable"}``):
``open_folder(name)``, ``copy(text)``, ``quit_app()``, ``pick_folder() -> str|None``, ``save_csv_path(name) -> str|None``,
``parse_hotkey(text)`` (raises ValueError), ``apply_hotkeys() -> list[str]`` (combinations Windows refused),
``dota_window_open() -> bool``, ``open_url(url)``, ``calibrate()``, ``update_check(manual) -> dict``,
``update_install() -> dict``, ``update_skip(version)``.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime
from typing import Any, Callable

from .uischema import (ACCENTS, DENSITIES, MASK, PENDING_DELAYS_MS, SETTINGS_LIST, WEBUI_DEFAULTS, _text,  # noqa: F401
                       dig as _dig, page_defaults, page_value, public_schema)

log = logging.getLogger("dct.uiapi")

FOLDERS = ("art", "data", "voice")
WINDOW_OPS = ("drag", "resize", "minimize", "maximize", "close")
VOICE_SOURCE_DEFAULT = "dota2.exe"
MAX_TEXT = 2000
MAX_EVENTS = 200
VOICE_INFO_SECONDS = 30.0          # how long the sizes of the voice components are remembered
HISTORY_DEFAULT = 2000        # what the 1.x window loads
HISTORY_MAX = 3000            # and how far its list grows
MAX_SEARCH = 100
MAX_ICON = 40000


def _url(value):
    if not isinstance(value, str) or len(value) > 300 or "\x00" in value:
        raise ValueError("expected a web address")
    value = value.strip()
    if value and not re.match(r"https?://", value, re.I):
        raise ValueError("expected a web address")
    return value


# page key -> (config path, validator). Special keys (see EngineBackend.set) have an empty path.
SETTINGS: dict[str, tuple[str, Callable[[Any], Any]]] = {s["key"]: (s["path"], s["check"]) for s in SETTINGS_LIST}
SETTINGS.update({"api_key": ("", _text(600)), "ai_model": ("", _text(200)), "ai_base_url": ("", _url)})
DEFAULT_PREFS = WEBUI_DEFAULTS


def classic_t(lang: str) -> Callable[..., str]:
    """The 1.x window's texts in ``lang`` (en/es), formatted like ``app.i18n.t`` (used for status lines)."""
    from . import i18n

    def tr(key: str, **kw) -> str:
        s = i18n.STRINGS.get(lang, {}).get(key) or i18n.STRINGS["en"].get(key) or key
        try:
            return s.format(**kw) if kw else s
        except (KeyError, IndexError, ValueError):
            return s
    return tr


def _short_path(path) -> str:
    parts = getattr(path, "parts", ())
    return str(path) if len(parts) <= 4 else "…\\" + "\\".join(parts[-3:])


class _AiLogin:
    """The browser sign-in (ChatGPT) / OpenRouter connect, on one worker thread. Same calls as the 1.x window."""

    def __init__(self):
        self.state = "idle"        # idle | waiting | ok | fail
        self.text = ""
        self.cancel: threading.Event | None = None


class EngineBackend:
    """Maps the page's flat settings and actions onto the real ``Engine``. ``run_on_ui(fn)`` runs ``fn`` on the
    thread that owns the overlay window (Tk); ``host`` provides what only the launcher can do (see module doc)."""

    def __init__(self, engine, *, run_on_ui: Callable[[Callable], Any] | None = None, host=None, version: str = "",
                 open_folder: Callable[[str], bool] | None = None, copy: Callable[[str], bool] | None = None,
                 quit_app: Callable[[], None] | None = None, spawn: Callable | None = None,
                 clock: Callable[[], float] = time.monotonic, events=None):
        self.engine = engine
        self.events = events                     # what ``drain`` reads; the program passes its own queue
        self.run_on_ui = run_on_ui or (lambda fn: fn())
        self.host = host
        self._legacy = {"open_folder": open_folder, "copy": copy, "quit_app": quit_app}
        self.version = version
        self._spawn = spawn or (lambda fn, name: threading.Thread(target=fn, name=name, daemon=True).start())
        self._ai = _AiLogin()
        self._jobs = None
        self._jobs_lock = threading.Lock()       # the page calls in from several threads: there must be one job runner
        self._clock = clock
        self._parts: tuple | None = None         # (stamp, expires, {component: info}), see _components()
        self._sources: list[str] = []
        self._hotkey_failed: list[str] | None = None

    # ----- helpers
    def _call(self, name: str, *args):
        fn = getattr(self.host, name, None) if self.host is not None else None
        fn = fn or self._legacy.get(name)
        if fn is None:
            raise LookupError(name)
        return fn(*args)

    def _lang(self) -> str:
        lang = self.engine.cfg.get("ui_lang", "en")
        return lang if lang in ("en", "es") else "en"

    def _tr(self, key: str, **kw) -> str:
        return classic_t(self._lang())(key, **kw)

    @property
    def jobs(self):
        with self._jobs_lock:
            if self._jobs is None:
                from .voice import engine as veng
                from .voicejobs import VoiceJobs
                self._jobs = VoiceJobs(self.engine, veng, lambda key, **kw: self._tr(key, **kw))
            return self._jobs

    def _components(self, veng, phase: str) -> dict:
        """What is installed, with sizes. Measuring a size reads every file in the folder, so the answer is kept for a
        while; it is measured again as soon as a voice job moves on or ends."""
        from .voicejobs import COMPONENTS
        stamp = (self.jobs.finished, phase)
        now = self._clock()
        if self._parts is None or self._parts[0] != stamp or now >= self._parts[1]:
            self._parts = (stamp, now + VOICE_INFO_SECONDS, {c: veng.component_info(c) for c in COMPONENTS})
        return self._parts[2]

    def _engine_id(self) -> str:
        return self.engine.cfg.get("translator_engine", "google")

    def _provider(self):
        from . import ai
        return ai.PROVIDERS.get(self._engine_id())

    def _overlay_effective(self) -> dict:
        overlay = getattr(self.engine, "overlay", None)
        try:
            return dict(overlay.effective_config()) if overlay is not None else {}
        except Exception:
            log.debug("no effective overlay layout", exc_info=True)
            return {}

    # ----- state
    def meta(self) -> dict:
        """Facts that do not change while the program runs (the page asks once)."""
        from . import ai, config as cfgmod, i18n
        engines = [{"id": "google", "label": self._tr("engine_google")}]
        caps = {}
        for pid in ai.ORDER:
            p = ai.PROVIDERS[pid]
            label = self._tr("engine_chatgpt_plan") if pid == "chatgpt" else (
                i18n.STRINGS[self._lang()].get(f"engine_label_{pid}") or i18n.STRINGS["en"].get(f"engine_label_{pid}") or p.label)
            hint = i18n.STRINGS[self._lang()].get(f"engine_hint_{pid}") or i18n.STRINGS["en"].get(f"engine_hint_{pid}") or p.model_hint
            engines.append({"id": pid, "label": label})
            caps[pid] = {"oauth": bool(p.oauth), "needs_key": bool(p.needs_key), "has_base_url": bool(p.has_base_url),
                         "key_page": bool(p.key_page), "hint": hint, "default_base_url": p.default_base_url}
        engines.sort(key=lambda e: (e["id"] == "chatgpt", ))   # the classic order: google, providers…, ChatGPT plan last
        try:
            from . import ocr
            ocr_ok = bool(ocr.installed())
        except Exception:
            ocr_ok = False
        try:
            window = self._call("window_info")
        except LookupError:                          # no window of our own (tests, the mock page)
            window = {"custom_titlebar": False, "maximized": False}
        return {"engines": engines, "ai": caps, "ocr": ocr_ok, "data_dir": str(cfgmod.APP_DIR),
                "art_dir": str(cfgmod.HERO_ART_DIR), "window": window}

    def settings(self) -> dict:
        cfg = self.engine.cfg
        eff = self._overlay_effective()
        out: dict[str, Any] = {}
        for spec in SETTINGS_LIST:
            key, path = spec["key"], spec["path"]
            if not path:
                continue
            default = DEFAULT_PREFS.get(path.split(".", 1)[1]) if path.startswith("webui.") else None
            value = _dig(cfg, path, default)
            if path in ("overlay.x_frac", "overlay.y_frac", "overlay.width_frac", "overlay.position_preset") and eff:
                value = eff.get(path.split(".", 1)[1], value)
            value = page_value(spec, value)
            if key == "pending_delay_ms":
                value = min(PENDING_DELAYS_MS, key=lambda ms: abs(ms - float(value if value is not None else 1000)))
            out[key] = value
        provider = self._provider()
        pid = self._engine_id()
        blob = (cfg.get("ai_keys_enc") or {}).get(pid, "")
        out["api_key"] = MASK if blob and not (provider and provider.oauth) else ""
        out["ai_model"] = (cfg.get("ai_models") or {}).get(pid, "")
        out["ai_base_url"] = (cfg.get("ai_base_urls") or {}).get(pid, "") or (provider.default_base_url if provider else "")
        out["dota_folder"] = str(getattr(self.engine, "dota_dir", "") or cfg.get("dota_dir") or "")
        source = str(getattr(self.engine, "voice_source", VOICE_SOURCE_DEFAULT) or VOICE_SOURCE_DEFAULT)
        out["voice_source"] = source
        return out

    def status(self) -> dict:
        eng, cfg, tr = self.engine, self.engine.cfg, self._tr
        enabled = bool(cfg.get("download_hero_art", True))
        art = {"saved": 0, "total": 0, "extra": 0, "running": False, "reason": ""}
        art_text = ""
        try:
            s = eng.speakers.art.status()
            art = {"saved": s.saved, "total": s.total, "extra": s.extra, "running": bool(s.syncing or s.downloading),
                   "reason": (s.last_error[1] if s.last_error else "") or ""}
            from . import heroart
            art_text = heroart.status_text(s, tr, enabled)
        except Exception:
            log.debug("no hero picture status", exc_info=True)
        dota_dir = getattr(eng, "dota_dir", None)
        try:
            gsi = bool(eng.gsi_installed()) if dota_dir else False
        except Exception:
            gsi = False
        return {"gsi": gsi, "version": self.version, "art": art, "art_text": art_text, "players": self._players(),
                "conn": self._connection(dota_dir, gsi), "dota_path": _short_path(dota_dir) if dota_dir else "",
                "stats": {k: int(v) for k, v in (getattr(eng, "stats", {}) or {}).items()},
                "ld": self._langdetect(), "voice": self._voice(), "ai": self._ai_state(),
                "hotkeys": self._hotkeys_state(), "sources": list(self._sources)}

    def _players(self) -> list[dict]:
        """The mute bar of the Live page: each player's colour, its name in your language, and his state."""
        from .gsi import SLOT_COLORS
        try:
            bar = self.engine.player_bar()
        except Exception:
            log.debug("no player bar", exc_info=True)
            return []
        return [{"color": color, "label": self._tr(key), "name": str(state.get("name") or ""),
                 "muted": bool(state.get("muted")), "you": bool(state.get("you"))}
                for (key, color), state in zip(SLOT_COLORS, bar)]

    def _act_mute(self, args):
        from .players import is_seat
        seat, muted = args.get("seat"), args.get("muted")
        if not is_seat(seat) or not isinstance(muted, bool):
            raise ValueError("bad player")
        self.engine.set_muted(seat, muted)
        return {"ok": True, "status": self.status()}

    def _connection(self, dota_dir, gsi: bool) -> dict:
        eng, tr = self.engine, self._tr
        g = getattr(eng, "gsi", None)
        if g is not None and getattr(g, "in_match", False):
            mid = getattr(g, "match_id", "")
            return {"text": tr("conn_ok"), "dot": "green", "status": tr("status_connected"),
                    "match": f"{tr('match')}: {tr('practice') if mid in ('', '0') else mid}"}
        try:
            dota_open = bool(g is not None and g.connected) or bool(self._call("dota_window_open"))
        except LookupError:
            dota_open = bool(g is not None and g.connected)
        except Exception:
            dota_open = False
        if g is not None and getattr(g, "auth_mismatch", False):
            text = tr("conn_auth_mismatch")
        elif g is not None and getattr(eng, "gsi_cfg_written_at", 0) and g.last_payload_time < eng.gsi_cfg_written_at:
            text = tr("conn_restart_dota")
        else:
            text = tr("conn_no_match") if dota_open else tr("conn_waiting")
        status = (tr("status_no_match") if dota_open else tr("status_waiting")) if gsi else tr("status_no_gsi")
        return {"text": text, "dot": "yellow" if gsi else "red", "status": status, "match": ""}

    def _langdetect(self) -> dict:
        try:
            _key, state, error = self.engine.langdetect.status
        except Exception:
            return {"text": ""}
        tr = self._tr
        text = tr("ld_status_unavailable", error=error) if state == "unavailable" else tr(f"ld_status_{state}")
        saved = tr("ld_saved", n=getattr(self.engine, "stats", {}).get("skipped_local", 0))
        return {"text": f"{text}   ·   {saved}", "bad": state == "unavailable"}

    def _voice(self) -> dict:
        eng, cfg, tr = self.engine, self.engine.cfg, self._tr
        try:
            from . import i18n
            from .voice import engine as veng
            from .voice.sources import DOTA_EXE, choice_label
            key, use_gpu = cfg.get("voice_model", "turbo"), bool(cfg.get("voice_use_gpu", True))
            missing = veng.missing_components(key, use_gpu)
            comps = []
            from .voicejobs import mb_label
            job = self.jobs.state()
            for c, info in self._components(veng, job["phase"]).items():
                tag = tr(f"voice_tag_{c}")
                if info.ready:
                    state = tr("voice_comp_ready", size=mb_label(info.size_mb))
                elif c == "cuda" and not info.available:
                    state = tr("voice_comp_no_driver")
                else:
                    state = tr({"engine": "voice_comp_missing_engine", "cuda": "voice_comp_missing_cuda"}.get(
                        c, "voice_comp_missing_model"))
                comps.append({"id": c, "name": tr(f"voice_comp_{c}"), "text": f"{tag} · {state}", "ready": bool(info.ready),
                              "available": bool(info.ready or info.available)})
            cpu_turbo = key == "turbo" and veng.device_for(key, use_gpu) == "cpu"
            source = getattr(eng, "voice_source", DOTA_EXE)
            other = choice_label(source) if isinstance(source, str) and source.lower() != DOTA_EXE else ""
            st = getattr(eng, "voice_status", "stopped")
            enabled = bool(cfg.get("voice_enabled"))
            color = "muted"
            if job["phase"] != "idle":
                text = job["text"]
            elif missing:
                text = tr("voice_st_missing", items=", ".join(tr(f"voice_comp_{c}") for c in missing))
                color = "yellow"
            elif not enabled:
                text = tr("voice_st_installed")
            else:
                st = "loading" if st == "stopped" else st
                err = eng.voice_error()
                if st == "error" and err:
                    text = tr("voice_st_error_detail", err=err)
                else:
                    text = tr(f"voice_st_{st}") if f"voice_st_{st}" in i18n.STRINGS["en"] else st
                    if other and st in ("listening", "waiting_dota"):
                        text = tr("voice_st_listening_other" if st == "listening" else "voice_st_waiting_other", app=other)
                if st in ("listening", "transcribing", "waiting_dota"):
                    model, device = eng.voice_info()
                    text += f" · {tr(f'voice_comp_{model}')} · {tr(f'voice_device_{device}')}"
                    last = getattr(eng, "voice_last", None)
                    if last:
                        kind, lang, phrase, reason = last
                        phrase = phrase if len(phrase) <= 120 else phrase[:117] + "..."
                        text += "\n" + (tr("voice_last_heard", lang=lang, text=phrase) if kind == "heard"
                                        else tr("voice_last_ignored", reason=reason, text=phrase or "-"))
                color = {"listening": "green", "transcribing": "green", "error": "red", "waiting_dota": "yellow"}.get(st, "muted")
            return {"text": text, "color": color, "components": comps, "missing": missing, "job": job,
                    "hint": tr("voice_hint_turbo_cpu") if cpu_turbo else "", "nvidia": bool(veng.nvidia_available()),
                    "ready": not missing}
        except Exception:
            log.debug("no voice status", exc_info=True)
            return {"text": "", "color": "muted", "components": [], "missing": [], "job": {"phase": "idle"}, "hint": "",
                    "nvidia": False, "ready": False}

    def _ai_session(self) -> dict:
        import json
        from . import ai
        try:
            return json.loads(ai.decrypt_key((self.engine.cfg.get("ai_keys_enc") or {}).get("chatgpt", "")) or "{}")
        except ValueError:
            return {}

    def _ai_state(self) -> dict:
        creds = self._ai_session() if self._engine_id() == "chatgpt" else {}
        logged = bool(creds.get("refresh_token") or creds.get("access_token"))
        email = creds.get("email", "")
        account = (self._tr("ai_logged_as", email=f" ({email})" if email else "") if logged else self._tr("ai_not_logged"))
        return {"logged": logged, "account": account, "login": self._ai.state, "text": self._ai.text}

    def _hotkeys_state(self) -> dict:
        cfg = self.engine.cfg
        if not cfg.get("compose_enabled", True) or self._hotkey_failed is None:
            return {"text": "", "ok": True}
        if self._hotkey_failed:
            return {"text": self._tr("compose_hk_failed", keys=", ".join(self._hotkey_failed)), "ok": False}
        return {"text": self._tr("compose_hk_ok"), "ok": True}

    # ----- changes
    def start_hotkeys(self) -> None:
        """Registers the in-game hotkeys once the program is up, so that the page can say if Windows refused one."""
        self._apply_hotkeys()

    def set(self, key: str, value):
        eng, cfg = self.engine, self.engine.cfg
        if key == "api_key":
            return self._set_key(value)
        if key in ("ai_model", "ai_base_url"):
            return self._set_ai_field(key, value)
        if key == "translator_engine":
            eng.set("translator_engine", value)
            if self._ai.state != "waiting":          # the last sign-in message belongs to the previous service
                self._ai.state, self._ai.text = "idle", ""
            return {"refresh": True}
        if key == "dota_folder":
            if not value or not eng.set_dota_dir(value):
                raise ValueError(self._tr("invalid_folder"))
            return None
        if key == "voice_source":
            if not eng.set_voice_source(value):
                raise ValueError("cannot listen to that program")
            return None
        if key == "dota_inline" and value and not cfg.get("overlay", {}).get("dota_style", False):
            raise ValueError("needs the game-like look")     # the classic switch is greyed out until then
        if key == "voice_enabled" and value:
            return self._voice_gate("voice_enabled", True)
        if key == "voice_model" and value != cfg.get("voice_model"):
            return self._voice_gate("voice_model", value)
        if key == "voice_use_gpu" and value:
            return self._voice_gate("voice_use_gpu", True)
        path = SETTINGS[key][0]
        eng.set(path, value)
        if key == "compose_enabled":
            self._apply_hotkeys()                    # off releases the keys at once, on takes them
            return {"refresh": True}
        if key in ("position_preset", "overlay_x", "overlay_y", "overlay_width", "dota_style"):
            return {"refresh": True}            # a preset moves x/y/width; a manual change makes the layout "custom"
        return None

    def _voice_gate(self, key: str, value):
        """Switching voice on / to another model / to the GPU needs components: ask instead of silently doing nothing."""
        from .voice import engine as veng
        cfg = self.engine.cfg
        model = value if key == "voice_model" else cfg.get("voice_model", "turbo")
        gpu = value if key == "voice_use_gpu" else bool(cfg.get("voice_use_gpu", True))

        def need(component, then, text):
            if self.jobs.busy():       # one job at a time: asking now would offer an install that cannot start
                return {"ok": False, "error": self._tr("voice_busy"), "refresh": True}
            return {"ok": False, "need": {"component": component, "then": then, "text": text}, "refresh": True}

        if key == "voice_use_gpu":
            if veng.nvidia_available() and not veng.component_ready("cuda"):
                return need("cuda", [key, True], self._tr("voice_gpu_needs_libs"))
        elif key == "voice_model":
            if not veng.component_ready(value):
                return need(value, [key, value], self._tr("voice_model_not_installed", name=self._tr(f"voice_comp_{value}")))
        else:
            missing = veng.missing_components(model, gpu)
            if missing:
                names = ", ".join(self._tr(f"voice_comp_{c}") for c in missing)
                return need(None, None, self._tr("voice_need_components", items=names))
        self.engine.set(key, value)
        return None

    def _set_key(self, value: str):
        if value == MASK:                       # the page echoes the mask back when nothing was typed
            return None
        provider = self._provider()
        pid = self._engine_id()
        if pid == "google":
            raise ValueError("this service has no key")
        if provider is not None and provider.oauth:
            raise ValueError("this service uses sign-in, not a key")
        value = value.strip()
        if "\u2022" in value:                        # something typed into the mask: never store that as a key
            raise ValueError("type the whole key")
        from .ai import encrypt_key
        self._store_secret(pid, encrypt_key(value))  # an empty value removes the key, as in the 1.x window
        return {"text": self._tr("ai_saved"), "refresh": True}

    def _store_secret(self, pid: str, secret: str) -> None:
        """One provider's encrypted key: changed and saved under the settings lock (another thread may be saving)."""
        from . import config as cfgmod
        with cfgmod.LOCK:
            self.engine.cfg.setdefault("ai_keys_enc", {})[pid] = secret
            self.engine.set("ai_keys_enc", self.engine.cfg["ai_keys_enc"])     # saves and reconfigures the translator

    def _apply_hotkeys(self) -> None:
        try:
            self._hotkey_failed = list(self._call("apply_hotkeys") or [])
        except LookupError:
            pass                                     # no program around the page (prototype)

    def _set_ai_field(self, key: str, value: str):
        pid = self._engine_id()
        provider = self._provider()
        if provider is None:
            raise ValueError("this service has no such field")
        cfg_key = "ai_models" if key == "ai_model" else "ai_base_urls"
        value = value.strip()
        if key == "ai_base_url" and not provider.has_base_url:
            value = ""
        from . import config as cfgmod
        with cfgmod.LOCK:
            if (self.engine.cfg.get(cfg_key) or {}).get(pid, "") != value:
                self.engine.cfg.setdefault(cfg_key, {})[pid] = value
                self.engine.set(cfg_key, self.engine.cfg[cfg_key])
        return {"text": self._tr("ai_saved")}

    # ----- actions
    def _unavailable(self) -> dict:
        return {"ok": False, "error": "unavailable"}

    def action(self, name: str, args: dict) -> dict:
        handler = getattr(self, "_act_" + name, None)
        if handler is None or not name.replace("_", "").isalnum():
            raise ValueError("unknown action")
        try:
            return handler(args)
        except LookupError:
            return self._unavailable()

    def _act_status(self, args):
        return {"ok": True, "status": self.status()}

    def _act_art_retry(self, args):
        return {"result": self.engine.retry_hero_art()}

    def _act_art_missing(self, args):
        urls = self.engine.missing_hero_art()
        return {"text": "\n".join(urls), "n": len(urls)}

    def _act_art_manual(self, args):
        from . import config as cfgmod, heroart
        return {"text": self._tr("art_manual_body", example=heroart.URL.format(hero="axe"), folder=cfgmod.HERO_ART_DIR),
                "title": self._tr("art_manual_title")}

    def _act_copy(self, args):
        text = args.get("text")
        if not isinstance(text, str) or len(text) > 50000:
            return {"ok": False}
        return {"ok": bool(self._call("copy", text))}

    def _act_open_folder(self, args):
        folder = args.get("which", "art")
        if folder not in FOLDERS:
            return {"ok": False}
        return {"ok": bool(self._call("open_folder", folder))}

    def _act_window(self, args):
        """The page's title bar: minimize, maximize, close, or a drag that Windows carries on."""
        op, edge = args.get("op"), args.get("edge", "")
        if op not in WINDOW_OPS or not isinstance(edge, str):
            return {"ok": False}
        return {"ok": bool(self._call("window_command", op, edge))}

    def _act_ui_ready(self, args):
        return {"ok": bool(self._call("page_ready"))}

    def _act_quit(self, args):
        self._call("quit_app")
        return {"ok": True}

    def _act_history(self, args):
        rows = self.history(args)
        icons: list[str] = []
        seen: dict[str, int] = {}
        for row in rows:        # the same few portraits repeat over thousands of lines: send each one once
            if row["icon"]:
                if row["icon"] not in seen:
                    seen[row["icon"]] = len(icons)
                    icons.append(row["icon"])
                row["icon"] = seen[row["icon"]]
        return {"rows": rows, "icons": icons}

    def _act_history_sessions(self, args):
        tr = self._tr
        try:
            sessions = self.engine.history.sessions()
        except Exception:
            return {"sessions": []}
        out = []
        for s in sessions:
            mid = s["match_id"]
            name = tr("practice") if mid in ("", "0") else mid
            out.append({"match": mid, "label": f"{str(s['start'])[:16].replace('T', ' ')} · {name} ({s['n']})"})
        return {"sessions": out}

    def _act_history_export(self, args):
        _limit, search, match = _history_args(args)
        path = self._call("save_csv_path", f"dota-chat-{datetime.now():%Y%m%d-%H%M}.csv")
        if not path:
            return {"ok": False, "cancelled": True}
        rows = self.engine.history.query(match, search, limit=HISTORY_EXPORT_MAX)   # the whole filtered view, not one page
        self.engine.history.export_csv(path, rows)
        return {"ok": True, "text": self._tr("exported", path=path)}

    def _act_history_clear(self, args):
        if args.get("confirm") is not True:
            return {"ok": False, "error": "needs confirmation"}
        self.engine.history.clear()
        return {"ok": True}

    def _act_gsi_install(self, args):
        eng = self.engine
        if not getattr(eng, "dota_dir", None):
            return {"ok": False, "error": self._tr("dota_not_found")}
        try:
            self.run_on_ui(eng.install_gsi)
        except OSError as exc:
            return {"ok": False, "error": str(exc), "dialog": True}
        return {"ok": True, "text": self._tr("installed_ok"), "dialog": True}

    def _act_gsi_uninstall(self, args):
        eng = self.engine
        if not getattr(eng, "dota_dir", None):
            return {"ok": False, "error": self._tr("dota_not_found")}
        try:
            self.run_on_ui(eng.uninstall_gsi)
        except OSError as exc:
            return {"ok": False, "error": str(exc), "dialog": True}
        return {"ok": True, "text": self._tr("uninstalled_ok"), "dialog": True}

    def _act_dota_detect(self, args):
        if self.engine.detect_dota_dir():
            return {"ok": True}
        return {"ok": False, "error": self._tr("dota_not_found")}

    def _act_dota_browse(self, args):
        folder = self._call("pick_folder")
        if not folder:
            return {"ok": False, "cancelled": True}
        if not self.engine.set_dota_dir(folder):
            return {"ok": False, "error": self._tr("invalid_folder")}
        return {"ok": True}

    def _act_preview_overlay(self, args):
        self.run_on_ui(self.engine.preview_overlay)
        return {"ok": True}

    def _act_calibrate(self, args):
        self._call("calibrate")
        return {"ok": True}

    def _act_send(self, args):
        text = args.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            return {"ok": False}
        self.engine.compose(text.strip(), mode="copy")      # the window only translates and copies; Dota is never typed into
        return {"ok": True}

    def _act_hotkeys_apply(self, args):
        values = {}
        for ck, label in (("compose_hotkey_team", "team"), ("compose_hotkey_all", "all")):
            typed = args.get(label)
            from .uischema import _hotkey
            try:
                combo = _hotkey(typed)
                self._call("parse_hotkey", combo)
            except ValueError as ex:
                return {"ok": False, "text": f"✗ {str(typed)[:40]}: {ex}"}
            values[ck] = combo
        for ck, combo in values.items():
            self.engine.set(ck, combo)
        self._hotkey_failed = list(self._call("apply_hotkeys") or [])
        return {"ok": not self._hotkey_failed, "text": self._hotkeys_state()["text"]}

    # --- engine panel
    def _act_test_provider(self, args):
        from . import ai
        pid = self._engine_id()
        tr = self._tr
        if pid not in ai.PROVIDERS:
            return {"ok": True, "text": "free service: nothing to test"}
        p = ai.PROVIDERS[pid]
        key = ai.decrypt_key((self.engine.cfg.get("ai_keys_enc") or {}).get(pid, ""))
        if p.oauth and '"refresh_token"' not in key and '"access_token"' not in key:
            return {"ok": False, "text": tr("ai_need_login")}
        if not key and p.needs_key:
            return {"ok": False, "text": tr("ai_no_key")}
        provider = ai.new_provider(pid)
        model = (self.engine.cfg.get("ai_models") or {}).get(pid, "")
        url = (self.engine.cfg.get("ai_base_urls") or {}).get(pid, "") if p.has_base_url else ""
        provider.configure(key, model, url)
        sample = tr("ai_sample")
        t0 = time.time()
        try:
            out, _src = provider.translate(sample, self.engine.cfg.get("incoming_target_lang", "en"))
        except Exception as exc:
            return {"ok": False, "text": tr("ai_fail", err=exc)}
        return {"ok": True, "text": tr("ai_ok", model=provider.resolved_model(), secs=f"{time.time() - t0:.1f}",
                                       sample=sample, out=out)}

    def _act_ai_key_page(self, args):
        p = self._provider()
        if p is None or not p.key_page:
            return {"ok": False}
        return {"ok": bool(self._call("open_url", p.key_page))}

    def _act_ai_key_reveal(self, args):
        """The saved key of the service in use, for the Show button. Sent only on that click, only to the page on
        this PC: it is never part of the settings or status the page reads, and never written to the log."""
        from . import ai
        pid = self._engine_id()
        provider = self._provider()
        blob = (self.engine.cfg.get("ai_keys_enc") or {}).get(pid, "")
        if provider is None or provider.oauth or not blob:      # sign-in tokens are never shown
            return {"ok": False}
        key = ai.decrypt_key(blob)
        if not key:                                             # saved by another Windows user or on another PC
            return {"ok": False, "error": self._tr("ai_key_unreadable")}
        return {"ok": True, "key": key, "provider": pid}

    def _act_ai_login(self, args):
        from . import ai
        from .ai import chatgpt_plan
        pid = self._engine_id()
        if pid not in ("chatgpt", "openrouter"):
            raise ValueError("this service has no sign-in")
        state = self._ai
        if state.state == "waiting":                 # the button acts as "Cancel" while waiting
            if state.cancel is not None:
                state.cancel.set()
            return {"ok": True}
        cancel = state.cancel = threading.Event()
        state.state, state.text = "waiting", self._tr("ai_login_wait")
        eng = self.engine
        if pid == "chatgpt" and not eng.cfg.get("ai_host_id"):
            eng.set("ai_host_id", chatgpt_plan.new_host_id())
        host_id, saved = eng.cfg.get("ai_host_id", ""), self._ai_session()

        def run():
            import json
            try:
                value = json.dumps(chatgpt_plan.login(host_id, saved, cancel)) if pid == "chatgpt" else ai.openrouter_login(cancel)
            except Exception as ex:
                state.state, state.text = ("idle", "") if cancel.is_set() else ("fail", self._tr("ai_login_fail", err=ex))
                return
            if cancel.is_set():
                state.state, state.text = "idle", ""
                return
            self._store_secret(pid, ai.encrypt_key(value))
            state.state = "ok"
            state.text = self._tr("ai_login_ok") if pid == "chatgpt" else self._tr("ai_connected_key")
        self._spawn(run, "ai-login")
        return {"ok": True}

    def _act_ai_logout(self, args):
        import json
        from . import ai
        from .ai import chatgpt_plan
        creds = self._ai_session()
        keep = {k: v for k, v in creds.items() if k == "client_id"}     # the app registration is reused
        self._store_secret("chatgpt", ai.encrypt_key(json.dumps(keep) if keep else ""))
        self._spawn(lambda: chatgpt_plan.revoke(creds), "ai-logout")
        self._ai.state, self._ai.text = "idle", ""
        return {"ok": True}

    # --- voice
    def _act_voice_install(self, args):
        component = args.get("component")
        then = None
        key = args.get("then_key")
        if key:
            if key not in ("voice_model", "voice_use_gpu"):
                raise ValueError("not allowed")
            then = (SETTINGS[key][0], SETTINGS[key][1](args.get("then_value")))
        return {"ok": bool(self.jobs.install(component, then))}

    def _act_voice_confirm(self, args):
        return {"ok": self.jobs.confirm(bool(args.get("accept")))}

    def _act_voice_cancel(self, args):
        return {"ok": self.jobs.cancel()}

    def _act_voice_uninstall(self, args):
        return {"ok": bool(self.jobs.uninstall(args.get("component")))}

    def _act_voice_sources(self, args):
        """The programs that make sound now, for the developer-debug 'Listen to' list (names only, never handles)."""
        import sys
        from .voice.sources import DOTA_EXE, build_choices
        programs, running = [], set()
        if sys.platform == "win32":
            try:
                from .voice import capture, sessions
                running = capture.running_exes()
                programs = sessions.list_audio_programs()
            except Exception:
                log.debug("could not list the programs with sound", exc_info=True)
        choices = build_choices(programs, running)
        self._sources = choices
        return {"choices": choices, "default": DOTA_EXE}

    def _act_voice_source(self, args):
        from .voice.sources import parse_choice
        exe = parse_choice(args.get("choice"))
        if exe is None or not self.engine.set_voice_source(exe):
            return {"ok": False}
        return {"ok": True, "exe": exe}

    # --- updates
    def _act_update_check(self, args):
        return self._call("update_check", bool(args.get("manual", True)))

    def _act_update_install(self, args):
        return self._call("update_install")

    def _act_update_skip(self, args):
        version = args.get("version")
        if not isinstance(version, str) or len(version) > 40:
            return {"ok": False}
        self._call("update_skip", version)
        return {"ok": True}

    # ----- history
    def history(self, args: dict) -> list[dict]:
        """Saved lines for the History page, oldest first; at most ``HISTORY_MAX``, optional text search / one match."""
        limit, search, match = _history_args(args)
        try:
            rows = self.engine.history.query(match, search, limit=limit)
        except Exception:
            log.debug("history query failed", exc_info=True)
            return []
        return [chat_line(r, self._tr) for r in reversed(rows)]

    # ----- chat feed
    def drain(self) -> list[dict]:
        """New lines and messages for the page. They come from ``events`` when the program gave one (it reads the
        engine's queue itself and passes lines on, plus "page" messages of its own), else from the engine's queue.
        Other event kinds are dropped here."""
        out = []
        events = self.events if self.events is not None else getattr(self.engine, "events", None)
        while events is not None and len(out) < MAX_EVENTS:   # a burst is handed over in pieces, nothing is dropped
            try:
                kind, payload = events.get_nowait()
            except Exception:
                break
            if kind == "record":
                out.append(chat_line(payload, self._tr, live=True))
            elif kind == "page":
                out.append(payload)
            elif kind == "composed":
                # Only the answer to the message box. The line follows as its own "record" once it was really sent.
                rec, mode = payload
                # With "write from the game" off, the 1.x window only copies, whatever the box asked for.
                copy = mode == "copy" or not self.engine.cfg.get("compose_enabled", True)
                out.append({"composed": True, "copy": copy, "translation": rec.get("translated", ""),
                            "tgt": rec.get("tgt_lang") or ""})
        return out


HISTORY_EXPORT_MAX = 100000


def _history_args(args: dict, cap: int = HISTORY_MAX) -> tuple[int, str, str | None]:
    limit = args.get("limit", HISTORY_DEFAULT)
    if isinstance(limit, bool) or not isinstance(limit, int):
        limit = HISTORY_DEFAULT
    search = args.get("search", "")
    search = search.strip()[:MAX_SEARCH] if isinstance(search, str) and "\x00" not in search else ""
    match = args.get("match")
    match = match if isinstance(match, str) and len(match) <= 40 and "\x00" not in match else None
    return max(1, min(cap, limit)), search, match


def _speaker_label(rec: dict, tr, live: bool) -> tuple[str, str]:
    """(who, colour) as the 1.x window writes it. The hero and the "slot estimate" note belong to the live list
    only: they are not stored, so a History row never has them."""
    from .gsi import SLOT_COLORS
    direction, pid = rec.get("direction"), rec.get("player_id")
    known = isinstance(pid, int) and 0 <= pid < len(SLOT_COLORS)
    if direction == "out":
        return tr("you"), "#e8643c"
    if direction == "test":
        return tr("test"), "#4fc3f7"
    if direction == "voice":
        who = tr(SLOT_COLORS[pid][0]) if known else tr("voice")
        if rec.get("voice_app"):
            who = f"{tr('voice')} · {rec['voice_app']}"
        extra = len(rec.get("speakers") or []) - 1
        return (f"{who} +{extra}" if extra > 0 else who), (SLOT_COLORS[pid][1] if known else "#4fc3f7")
    who = rec.get("player_name") or (tr(SLOT_COLORS[pid][0]) if known else "?")
    if live and known:
        if rec.get("hero_name"):
            from .heroid import hero_display
            who = f"{who} · {hero_display(rec['hero_name'])}"
        if rec.get("metadata_confidence") == "fallback":
            who = f"{who} · {tr('metadata_fallback')}"
    return who, (SLOT_COLORS[pid][1] if known else "#8b929c")


def chat_line(rec: dict, tr=None, *, live: bool = False) -> dict:
    """A record as the pages show it. The small portrait (already kept in History for the 1.x window) is sent as
    a data address. ``saved`` says the line is in History; a voice or typed line has no chat ``channel``."""
    direction = rec.get("direction")
    tr = tr or classic_t("en")
    name, color = _speaker_label(rec, tr, live)
    pid = rec.get("player_id")
    from .gsi import SLOT_COLORS
    slot = tr(SLOT_COLORS[pid][0]) if isinstance(pid, int) and 0 <= pid < len(SLOT_COLORS) and direction != "out" else ""
    channel = {"team": "allies", "allies": "allies", "all": "all"}.get(rec.get("channel"), "")
    ts = str(rec.get("ts") or "")
    icon = rec.get("icon")
    if isinstance(icon, (bytes, bytearray)) and 0 < len(icon) <= MAX_ICON:
        import base64
        icon = "data:image/png;base64," + base64.b64encode(bytes(icon)).decode("ascii")
    else:
        icon = ""
    mid = rec.get("match_id")
    return {"name": name, "color": color, "channel": channel, "text": rec.get("original", ""),
            "translation": rec.get("translated", ""), "lang": rec.get("src_lang") or "??",
            "tgt": rec.get("tgt_lang") or "", "time": ts[11:16] if len(ts) >= 16 else "",
            "date": ts[:10] if len(ts) >= 10 else "", "mine": direction == "out", "dir": direction or "in",
            "match": "" if mid in (None, "", "0") else str(mid), "icon": icon, "saved": rec.get("id") is not None,
            "slot": slot}


class UiApi:
    """What the page may call. Only ``get_state``, ``set``, ``action`` and ``poll`` are public."""

    def __init__(self, backend):
        self._backend = backend

    def get_state(self) -> dict:
        state = {"cfg": self._backend.settings(), "status": self._backend.status()}
        meta = getattr(self._backend, "meta", None)
        if meta is not None:
            state["meta"] = meta()
        return state

    def set(self, key, value) -> dict:
        if not isinstance(key, str) or key not in SETTINGS:
            return {"ok": False, "error": "unknown setting"}
        try:
            value = SETTINGS[key][1](value)
            extra = self._backend.set(key, value)
        except (ValueError, TypeError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("setting %s failed", key)
            return {"ok": False, "error": "failed"}
        out = {"ok": True}
        if isinstance(extra, dict):
            out.update(extra)
        return out

    def action(self, name, args=None) -> dict:
        if not isinstance(name, str) or not isinstance(args if args is not None else {}, dict):
            return {"ok": False, "error": "bad call"}
        try:
            return self._backend.action(name, args or {})
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("action %s failed", name)
            return {"ok": False, "error": "failed"}

    def poll(self) -> list:
        try:
            return self._backend.drain()
        except Exception:
            log.debug("poll failed", exc_info=True)
            return []
