"""Paths, default configuration and persistence in %APPDATA%."""
import copy
import ctypes
import json
import threading
import locale
import os
import sys
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "DotaChatTranslator"
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_PATH = APP_DIR / "history.db"
LOG_PATH = APP_DIR / "app.log"
HERO_ART_DIR = APP_DIR / "hero_art"   # clean hero pictures (app/heroart.py)
USER_GLOSSARY_PATH = APP_DIR / "glossary.json"


def resource_path(rel: str) -> Path:
    """Path to a bundled resource (works with PyInstaller and in development)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def system_locale() -> str:
    """'es_ES', 'es_MX', 'en_US'... according to the Windows language."""
    try:
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return locale.windows_locale.get(lcid, "en_US")
    except Exception:
        return "en_US"


def system_lang() -> str:
    return system_locale().split("_")[0].lower()


def spanish_variant() -> str:
    """Spain Spanish if Windows is es_ES; otherwise Latin American."""
    return "es-ES" if system_locale() in ("es_ES", "ca_ES", "gl_ES", "eu_ES") else "es-419"


_sys = system_lang()

DEFAULTS = {
    "ui_lang": "es" if _sys == "es" else "en",
    "incoming_target_lang": spanish_variant() if _sys == "es" else (
        _sys if _sys in ("en", "pt", "ru", "de", "fr", "it", "pl", "tr", "uk") else "en"),
    "outgoing_lang": "auto",
    "outgoing_fallback_lang": "ru",
    # "google" (free, no account) or an AI provider with your own key: gemini, claude, openai, groq,
    # deepseek, mistral, xai, openrouter, custom (see app/ai). Google always remains as the fallback.
    "translator_engine": "google",
    "ai_keys_enc": {},    # {provider: key encrypted with DPAPI (only your Windows user can decrypt it)}
    "ai_models": {},      # {provider: model}; empty = choose automatically
    "ai_host_id": "",     # stable id of this installation (required by "Sign in with ChatGPT")
    "ai_base_urls": {},   # {provider: URL} (own/local server only)
    "skip_if_source_is_target": True,
    "show_original": True,
    "save_history": True,
    "save_player_names": True,   # History keeps the speaker's name (never sent to a provider)
    # Typing from the game: native Windows hotkeys (RegisterHotKey), no keyboard hook
    "compose_enabled": True,
    "compose_hotkey_team": "ctrl+enter",
    "compose_hotkey_all": "ctrl+shift+enter",
    "compose_autosend": True,        # False: opens Dota's chat and pastes, but does not press Enter
    "overlay_enabled": True,
    "show_hero_icons": True,
    "download_hero_art": True,      # clean hero pictures, downloaded once from Valve's web image server (app/heroart.py)
    # GSI only sends the player number (the hero comes from GSI when it is there). Nothing is read from Dota's files.
    # Names: see read_speaker_names.
    "read_speaker_names": False,   # experimental: read the coloured name from the chat line (Windows OCR)
    "topbar": {},  # fine settings for the portrait positions (see app/portraits.py)
    "overlay": {
        "x_frac": 0.01,
        "y_frac": 0.52,
        "width_frac": 0.38,
        "position_preset": "custom",
        # Per-Dota-client-resolution custom layouts (e.g. "1920x1080").
        "layouts": {},
        "max_lines": 8,
        "line_seconds": 12,
        "font_family": "Segoe UI",
        "font_size": 13,
        # Anchor the overlay to Dota's client window and hide it when another
        # application has focus. Both options can be disabled independently.
        "follow_dota_window": True,
        "hide_when_unfocused": True,
        # Lines still being translated. Default (1.2.13): a row is drawn only when its translation has arrived, so a
        # line that turns out to need none is never drawn. "show_pending" on = a grey placeholder with the original
        # text is drawn if the translation takes longer than "pending_show_delay_ms" (0 = at once).
        "show_pending": False,
        "pending_show_delay_ms": 1000,
        # Lines whose "translation" equals the original (slang, names, already your language) are hidden on the
        # overlay; History and Live chat keep them. Failed translations are always shown, marked.
        "show_unchanged": False,
        # "Looks like Dota": the game's typeface and line layout just above its chat (position, width and font
        # settings then do not apply). "dota_fade": a line goes when the game's own line does.
        "dota_style": False,
        "dota_fade": True,
        # Experimental (needs "dota_style"): the original lines stay as the game draws them and the translation is
        # drawn in brackets after each one, on the same row. dx/dy nudge it (1080-high units) when it is off.
        "dota_inline": False,
        "dota_inline_dx": 0,
        "dota_inline_dy": 0,
    },
    "ignore_messages": ["gg", "gg wp", "wp", "?", "??", "???", "ty", "np", "lol", "xd", "+", "-"],
    "voice_enabled": False,       # voice chat transcription (experimental, separate download)
    "voice_model": "turbo",       # Whisper model quality/size
    "voice_use_gpu": True,        # use NVIDIA acceleration when enabled and supported
    "voice_skip_langs": [],       # languages (ISO 639-1: "es", "en"...) that are NOT translated in voice chat
    "voice_show_skipped": False,  # still show their transcription, untranslated
    "check_updates": True,
    "skip_local_detection": True,        # offline check: do not send lines already in the target language
    "local_detector": "fasttext",        # "fasttext" (recommended, careful) | "cld3" (skips more, less reliable)
    "minimize_to_tray_on_close": True,   # X hides the window to the system tray instead of exiting
    "tray_hint_shown": False,            # the "still running in the tray" balloon is shown once
    "skip_version": "",
    "overlay_pending_defaults_migrated": False,   # set once the 1.2.13 placeholder defaults were applied (see load)
    "gsi_port": 53123,
    "gsi_token": "",             # shared secret for Dota's GSI "auth" section (generated on first run)
    "dota_dir": "",
    # Incoming chat uses a brief gather window for Gemini batch requests.
    # Other providers retain independent requests and the existing worker concurrency.
    "incoming_batch_window_ms": 120,
    "incoming_batch_max_size": 8,
    "incoming_max_pending": 64,
    "incoming_max_wait_seconds": 10.0,
    # Maximum time to wait for a provider request slot before using the Google fallback.
    # Per-provider minute limits are learned from real rate-limit responses, not guessed.
    "provider_rate_wait_seconds": 1.5,
    "provider_max_ops_per_minute": 0,   # optional ceiling you know from your own plan (0 = learn only from real 429s)
    "gemini_batch_workers": 2,          # concurrent Gemini batch requests (1-3); results are re-ordered
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def migrate_pending_defaults(saved: dict) -> bool:
    """v1.2.13: the grey "original text while translating" placeholder is off by default and its delay is 1 s.

    The whole configuration is saved to disk, so a 1.2.10-1.2.12 install still holds the old defaults (on, 600 ms)
    and would never see the new ones. Once, an install whose two values are exactly the old defaults (never touched)
    moves to the new defaults; if either value was changed the user's choice is kept. Returns True if it changed them.
    """
    changed = False
    if not saved.get("overlay_pending_defaults_migrated"):
        overlay = saved.get("overlay")
        if (isinstance(overlay, dict) and overlay.get("show_pending") is True
                and not isinstance(overlay.get("pending_show_delay_ms"), bool)
                and overlay.get("pending_show_delay_ms") == 600):
            overlay["show_pending"] = False
            overlay["pending_show_delay_ms"] = 1000
            changed = True
        saved["overlay_pending_defaults_migrated"] = True
    return changed


OLD_ACCENTS = {"gold": "ti5", "crimson": "ti11", "teal": "ti12"}    # 2.0.4: these three became International themes


def migrate_accent(saved: dict) -> bool:
    """A colour theme chosen before 2.0.4 moves to its successor. Returns True if it changed it."""
    webui = saved.get("webui")
    old = webui.get("accent") if isinstance(webui, dict) else None
    if not isinstance(old, str) or old not in OLD_ACCENTS:
        return False
    webui["accent"] = OLD_ACCENTS[old]
    return True


def load() -> dict:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    # v1.2.0: generic "Spanish" becomes a concrete variant (Spain / Latin America)
    for key in ("incoming_target_lang", "outgoing_lang", "outgoing_fallback_lang"):
        if saved.get(key) == "es":
            saved[key] = spanish_variant()
    # Preserve the previous per-model device behavior for existing configurations.
    # New installations default to GPU acceleration when a compatible NVIDIA driver exists.
    if "voice_use_gpu" not in saved:
        saved["voice_use_gpu"] = saved.get("voice_model", "turbo") == "turbo"
    # v1.2.0: Gemini key/model → multi-provider format
    if saved.get("gemini_key_enc"):
        saved.setdefault("ai_keys_enc", {}).setdefault("gemini", saved["gemini_key_enc"])
    if saved.get("gemini_model"):
        saved.setdefault("ai_models", {}).setdefault("gemini", saved["gemini_model"])
    saved.pop("voice_process", None)  # the listen source is never saved: it is Dota 2 at every start
    saved.pop("gemini_key_enc", None)
    saved.pop("gemini_model", None)
    migrate_pending_defaults(saved)
    migrate_accent(saved)
    return _merge(DEFAULTS, saved)


# Settings are changed and saved from several threads (the window, the translation workers, voice jobs). Hold LOCK while
# changing the settings and saving them, so a save never reads a half-changed dictionary and two saves never write the
# same temporary file at once.
LOCK = threading.RLock()


def save(cfg: dict):
    with LOCK:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_PATH)
