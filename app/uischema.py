"""What the settings page shows and what it may change: ONE table, read by the Python side (validation, config
paths) and, as the generated file app/webui/schema.js, by the page (controls, order, greying rules).

The label keys are those of app/i18n.py. Every config key is either listed here or in the documented
``NOT_IN_PAGE`` list (``tests/test_ui_parity.py``), so no option is forgotten.

No tkinter, no network, no process starts: pure data and small validators.
"""
from __future__ import annotations

import re
from typing import Any, Callable

from .i18n import LANGUAGES, UI_LANGS as UI_LANG_NAMES, lang_label

MASK = "••••••••"
ACCENTS = ("dota", "ti2", "ti3", "ti4", "ti5", "ti8", "ti9", "ti10", "ti11", "ti12", "ti13", "ti14", "ti15")
DENSITIES = ("compact", "comfortable")
UI_LANGS = ("en", "es")
LANG_CODE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,4})?$")
HOTKEY = re.compile(r"^[a-z0-9+_ -]{1,40}$")
PRESET_NAMES = ("custom", "top_left", "top_right", "middle_left", "middle_right", "bottom_left", "bottom_right")
PENDING_DELAYS_MS = (0, 300, 600, 1000, 2000)       # == app.overlay.PENDING_DELAY_CHOICES_MS (pinned by a test)
INLINE_NUDGE_MAX = 200                              # == app.overlay_layouts.INLINE_NUDGE_MAX (pinned by a test)
DETECTORS = ("fasttext", "cld3")
VOICE_MODELS = ("turbo", "small")                   # the two the 1.x window offers
ENGINES = ("google", "chatgpt", "gemini", "claude", "openai", "groq", "deepseek", "mistral", "xai", "openrouter",
           "custom")                                # == google + app.ai.ORDER (pinned by a test)
MAX_IGNORED = 500


# ----- validators (value as the page sends it -> value as the config stores it)
def _bool(value) -> bool:
    if not isinstance(value, bool):
        raise ValueError("expected true/false")
    return value


def _choice(options) -> Callable:
    def check(value):
        if isinstance(value, bool) or value not in options:
            raise ValueError("not an allowed value")
        return value
    return check


def _int(low: int, high: int, scale: int = 1) -> Callable:
    """A whole number in the page's unit; ``scale`` > 1 stores it divided (45 % -> 0.45)."""
    def check(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
            raise ValueError("expected a whole number")
        value = int(value)
        if not low <= value <= high:
            raise ValueError("out of range")
        return round(value / scale, 3) if scale != 1 else value
    return check


def _lang(value):
    if not isinstance(value, str) or not LANG_CODE.match(value):
        raise ValueError("not a language code")
    return value


def _lang_or_auto(value):
    return value if value == "auto" else _lang(value)


def _lang_list(value):
    if not isinstance(value, list) or len(value) > 60:
        raise ValueError("expected a short list")
    return [_lang(v).lower() for v in value]


def _text(limit: int) -> Callable:
    def check(value):
        if not isinstance(value, str) or len(value) > limit or "\x00" in value:
            raise ValueError("expected short text")
        return value
    return check


def _hotkey(value):
    if not isinstance(value, str):
        raise ValueError("expected text")
    value = value.strip().lower()
    if not HOTKEY.match(value):
        raise ValueError("not a key combination")
    return value


def _comma_list(value):
    """"gg, gg wp, ?" -> ["gg", "gg wp", "?"] (the 1.x window's 'messages that are not translated')."""
    if not isinstance(value, str) or len(value) > 20000 or "\x00" in value:
        raise ValueError("expected short text")
    items = [part.strip() for part in value.split(",") if part.strip()]
    if len(items) > MAX_IGNORED or any(len(item) > 200 for item in items):
        raise ValueError("too many or too long")
    return items


def _exe(value):
    from .voice.sources import valid_exe
    if not valid_exe(value):
        raise ValueError("not a program name")
    return value


# ----- the table
# kind: switch | select | range | text | list | chips | hotkey | program
# Fields: key (page key), path (config path; "" = handled in EngineBackend), label / note (i18n keys: the page's own
# strings first, then the classic ones), check (validator), and per kind: options, lo/hi/scale/unit/fmt.
# needs: another switch key that must be on for this one to do anything; off_when: greyed while that switch is on.
def S(key: str, path: str, kind: str, check: Callable, label: str, **extra) -> dict:
    return {"key": key, "path": path, "kind": kind, "check": check, "label": label, **extra}


LANG_OPTIONS = tuple(code for code, _name in LANGUAGES)
SETTINGS_LIST: list[dict] = [
    # --- General
    S("ui_lang", "ui_lang", "select", _choice(UI_LANGS), "ui_lang", options=[[c, n] for c, n in sorted(UI_LANG_NAMES, key=lambda item: item[0] != "en")],
      note="restart_note"),
    S("save_history", "save_history", "switch", _bool, "sw_history"),
    S("save_player_names", "save_player_names", "switch", _bool, "sw_save_names"),
    S("minimize_to_tray_on_close", "minimize_to_tray_on_close", "switch", _bool, "sw_tray_on_close"),
    S("density", "webui.density", "seg", _choice(DENSITIES), "density"),
    S("accent", "webui.accent", "swatch", _choice(ACCENTS), "accent"),
    S("native_titlebar", "webui.native_titlebar", "switch", _bool, "native_titlebar", note="native_titlebar_d"),
    # --- Translation
    S("translator_engine", "translator_engine", "engine", _choice(ENGINES), "engine"),
    S("incoming_target_lang", "incoming_target_lang", "select", _lang, "translate_to", options="languages"),
    S("outgoing_lang", "outgoing_lang", "select", _lang_or_auto, "send_in", options="languages_auto"),
    S("outgoing_fallback_lang", "outgoing_fallback_lang", "select", _lang, "fallback_lang", options="languages"),
    S("skip_if_source_is_target", "skip_if_source_is_target", "switch", _bool, "sw_skip_same"),
    S("show_original", "show_original", "switch", _bool, "sw_original"),
    S("ignore_messages", "ignore_messages", "list", _comma_list, "ignore_list"),
    S("skip_local_detection", "skip_local_detection", "switch", _bool, "sw_skip_local", note="ld_desc"),
    S("local_detector", "local_detector", "select", _choice(DETECTORS), "ld_detector",
      options=[["fasttext", "ld_fasttext"], ["cld3", "ld_cld3"]], needs="skip_local_detection", help_by="ld_help_"),
    S("compose_enabled", "compose_enabled", "switch", _bool, "sw_compose", note="compose_desc"),
    S("compose_hotkey_team", "compose_hotkey_team", "hotkey", _hotkey, "compose_hk_team", needs="compose_enabled"),
    S("compose_hotkey_all", "compose_hotkey_all", "hotkey", _hotkey, "compose_hk_all", needs="compose_enabled"),
    S("compose_autosend", "compose_autosend", "switch", _bool, "sw_autosend", needs="compose_enabled"),
    # --- Overlay
    S("overlay_enabled", "overlay_enabled", "switch", _bool, "sw_overlay"),
    S("follow_dota_window", "overlay.follow_dota_window", "switch", _bool, "ov_follow_dota"),
    S("hide_when_unfocused", "overlay.hide_when_unfocused", "switch", _bool, "ov_hide_unfocused"),
    S("position_preset", "overlay.position_preset", "select", _choice(PRESET_NAMES), "ov_preset",
      options=[[p, "ov_" + p] for p in PRESET_NAMES], note="ov_layout_scope", off_when="dota_style"),
    S("overlay_x", "overlay.x_frac", "range", _int(0, 90, 100), "ov_x", lo=0, hi=90, unit="%", scale=100, off_when="dota_style"),
    S("overlay_y", "overlay.y_frac", "range", _int(30, 100, 100), "ov_y", lo=30, hi=100, unit="%", scale=100, off_when="dota_style"),
    S("overlay_width", "overlay.width_frac", "range", _int(15, 70, 100), "ov_width", lo=15, hi=70, unit="%", scale=100, off_when="dota_style"),
    S("overlay_font", "overlay.font_size", "range", _int(9, 24), "ov_font", lo=9, hi=24, unit="", off_when="dota_style"),
    S("overlay_seconds", "overlay.line_seconds", "range", _int(4, 40), "ov_seconds", lo=4, hi=40, unit=" s"),
    S("overlay_lines", "overlay.max_lines", "range", _int(3, 15), "ov_lines", lo=3, hi=15, unit=""),
    S("show_hero_icons", "show_hero_icons", "switch", _bool, "sw_hero_icons"),
    S("show_pending", "overlay.show_pending", "switch", _bool, "ov_show_pending"),
    S("pending_delay_ms", "overlay.pending_show_delay_ms", "select", _choice(PENDING_DELAYS_MS), "ov_pending_delay",
      options=[[ms, "ov_delay_now" if ms == 0 else f"{ms / 1000:g} s"] for ms in PENDING_DELAYS_MS], needs="show_pending", numeric=True),
    S("show_unchanged", "overlay.show_unchanged", "switch", _bool, "ov_show_unchanged", note="ov_unchanged_note"),
    # --- Dota look
    S("dota_style", "overlay.dota_style", "switch", _bool, "sw_dota_style", note="dota_style_note"),
    S("dota_fade", "overlay.dota_fade", "switch", _bool, "sw_dota_fade", note="dota_fade_note", needs="dota_style"),
    S("dota_inline", "overlay.dota_inline", "switch", _bool, "sw_dota_inline", note="dota_inline_note", needs="dota_style"),
    S("inline_dx", "overlay.dota_inline_dx", "range", _int(-INLINE_NUDGE_MAX, INLINE_NUDGE_MAX), "lbl_inline_dx",
      lo=-INLINE_NUDGE_MAX, hi=INLINE_NUDGE_MAX, unit="", needs="dota_inline"),
    S("inline_dy", "overlay.dota_inline_dy", "range", _int(-INLINE_NUDGE_MAX, INLINE_NUDGE_MAX), "lbl_inline_dy",
      lo=-INLINE_NUDGE_MAX, hi=INLINE_NUDGE_MAX, unit="", needs="dota_inline"),
    S("read_speaker_names", "read_speaker_names", "switch", _bool, "sw_read_names", note="names_note"),
    S("download_hero_art", "download_hero_art", "switch", _bool, "sw_hero_art", note="hero_art_note"),
    # --- Voice
    S("voice_enabled", "voice_enabled", "switch", _bool, "sw_voice", note="voice_desc"),
    S("voice_model", "voice_model", "select", _choice(VOICE_MODELS), "voice_model",
      options=[["turbo", "voice_model_turbo"], ["small", "voice_model_small"]]),
    S("voice_use_gpu", "voice_use_gpu", "switch", _bool, "voice_use_gpu"),
    S("voice_skip_langs", "voice_skip_langs", "chips", _lang_list, "voice_skip_title", note="voice_skip_help"),
    S("voice_show_skipped", "voice_show_skipped", "switch", _bool, "sw_voice_show_skipped"),
    S("voice_source", "", "program", _exe, "voice_listen_to", note="voice_source_note"),
    # --- Advanced
    S("dota_folder", "", "path", _text(400), "dota_folder"),   # the folder box (written through the Engine, not by path)
    S("gsi_port", "gsi_port", "port", _int(1024, 65535), "gsi_port", note="restart_note"),
    S("check_updates", "check_updates", "switch", _bool, "sw_check_updates"),
]
SETTINGS_BY_KEY = {s["key"]: s for s in SETTINGS_LIST}

# Not a plain setting: written by their own actions (the page cannot set them directly).
SPECIAL_KEYS = {"api_key": "", "ai_model": "", "ai_base_url": ""}

# Layout: tab -> groups -> entries. An entry is a setting key, or {"panel": name} (a block with its own buttons).
TABS = ("general", "translation", "overlay", "look", "voice", "advanced")
LAYOUT: list[dict] = [
    {"tab": "general", "title": "sec_general", "items": ["ui_lang", "save_history", "save_player_names",
                                                         "minimize_to_tray_on_close", {"panel": "data_folder"}]},
    {"tab": "general", "title": "g_theme", "items": ["density", "accent", "native_titlebar"]},
    {"tab": "translation", "title": "sec_translation", "items": [
        "incoming_target_lang", "outgoing_lang", "outgoing_fallback_lang", "skip_if_source_is_target", "show_original",
        "ignore_messages", {"panel": "engine"}]},
    {"tab": "translation", "title": "sec_langdetect", "items": [
        "skip_local_detection", "local_detector", {"panel": "langdetect"}]},
    {"tab": "translation", "title": "sec_compose", "items": [
        "compose_enabled", "compose_hotkey_team", "compose_hotkey_all", "compose_autosend", {"panel": "hotkeys"}]},
    {"tab": "overlay", "title": "sec_overlay", "items": [
        "overlay_enabled", "follow_dota_window", "hide_when_unfocused", "position_preset", "overlay_x", "overlay_y",
        "overlay_width", "overlay_font", "overlay_seconds", "overlay_lines", "show_hero_icons", "show_pending",
        "pending_delay_ms", "show_unchanged", {"panel": "overlay_buttons"}]},
    {"tab": "look", "title": "sec_dota_look", "items": [
        "dota_style", "dota_fade", "dota_inline", "inline_dx", "inline_dy", "read_speaker_names", "download_hero_art",
        {"panel": "art"}]},
    {"tab": "voice", "title": "sec_voice", "items": [
        "voice_enabled", "voice_model", "voice_use_gpu", {"panel": "voice"}]},
    {"tab": "voice", "title": "voice_skip_title", "items": ["voice_skip_langs", "voice_show_skipped", {"panel": "voice_debug"}]},
    {"tab": "advanced", "title": "sec_dota", "items": [{"panel": "dota"}, "gsi_port"]},
    {"tab": "advanced", "title": "sec_updates", "items": ["check_updates", {"panel": "updates"}]},
]

# Config keys the 1.x window writes that the page deliberately does not expose, and why (the parity test needs
# every entry to be explained; "set by an action" means a button of the page does it, not a plain setting).
NOT_IN_PAGE = {
    "topbar": "1.x window layout (pixel row of the portraits); written by the portrait calibrator action",
    "skip_version": "written by the update dialog action",
    "ai_keys_enc": "written by the engine panel actions (key, sign-in, sign-out, OpenRouter connect); never readable",
    "ai_models": "engine panel text field (action ai_save)",
    "ai_base_urls": "engine panel text field (action ai_save)",
    "ai_host_id": "created by the ChatGPT sign-in action",
    "auto_install_gsi": "written by the engine when the integration is installed or removed",
    "voice_debug": "never saved: every start listens to Dota 2",
}


WEBUI_DEFAULTS = {"accent": "dota", "density": "compact", "native_titlebar": False}     # the page-only settings (stored under "webui")


def dig(cfg: dict, path: str, default=None):
    node: Any = cfg
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def page_value(spec: dict, stored):
    """A stored config value in the page's unit (0.45 -> 45 for a percentage slider, a list -> "a, b")."""
    if spec["kind"] == "range":
        scale = spec.get("scale") or 1
        return round(float(stored if stored is not None else spec["lo"] / scale) * scale)
    if spec["key"] == "ignore_messages":
        return ", ".join(stored or [])
    return list(stored) if isinstance(stored, list) else stored


def page_defaults(base: dict) -> dict:
    """What the page shows for a given config (``config.DEFAULTS`` for a new user)."""
    out: dict[str, Any] = {}
    for spec in SETTINGS_LIST:
        if spec["path"]:
            fallback = WEBUI_DEFAULTS.get(spec["path"].split(".", 1)[1]) if spec["path"].startswith("webui.") else None
            out[spec["key"]] = page_value(spec, dig(base, spec["path"], fallback))
    return out


def language_options() -> list[list[str]]:
    return [[code, lang_label(code)] for code, _name in LANGUAGES]


def voice_languages() -> list[list[str]]:
    """The voice filter's grid: one entry per base code (Whisper reports 'es', 'zh' without a variant)."""
    out, seen = [], set()
    for code, name in LANGUAGES:
        base = code.split("-")[0].lower()
        if base not in seen:
            seen.add(base)
            out.append([base, name.split(" (")[0]])        # without the "(region)" part
    return out


def public_schema() -> dict[str, Any]:
    """The table without the validators: what is written to app/webui/schema.js."""
    from . import config
    defaults = page_defaults(config.DEFAULTS)
    items = [{**{k: v for k, v in s.items() if k != "check"}, **({"default": defaults[s["key"]]} if s["key"] in defaults else {})}
             for s in SETTINGS_LIST]
    return {"tabs": list(TABS), "layout": LAYOUT, "settings": items, "languages": language_options(),
            "voiceLanguages": voice_languages(), "accents": list(ACCENTS), "engines": list(ENGINES),
            "voiceNeeds": voice_needs()}


def voice_needs() -> dict[str, str]:
    """The memory figures inside the 1.x window's "voice_requirements" text (GB, as that window prints them)."""
    from .voice.engine import MODEL_NEEDS
    return {f"{model}_{kind}": f"{MODEL_NEEDS[model][i]:g}" for model in ("turbo", "small")
            for i, kind in enumerate(("vram", "ram"))}
