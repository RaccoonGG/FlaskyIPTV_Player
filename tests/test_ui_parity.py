"""Parity between the classic window (removed in 2.0.0) and the window page (app/webui + app/uiapi.py).

What the classic window wrote and offered is pinned here as it was in 1.2.30, so the page cannot quietly lose a setting
or a button. docs/UI_PARITY.md is the readable form of the same table.

PA1  every config key the classic window wrote is on the page or explained
PA2  every config key that exists at all is on the page, explained, or is not a user setting
PA3  every classic button has a counterpart on the page
PA4  the lists the page copies from other modules are equal to the originals; generated files are current
"""
import ast
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ai, config, overlay_layouts, uischema  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "webui"


def source(*parts) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


PAGE_PATHS = {s["path"] for s in uischema.SETTINGS_LIST if s["path"]}

# Every config key the classic window wrote or named (taken from its source before it was removed).
CLASSIC_KEYS = {
    "ai_base_urls", "ai_host_id", "ai_keys_enc", "ai_models", "check_updates", "compose_autosend",
    "compose_enabled", "compose_hotkey_all", "compose_hotkey_team", "download_hero_art", "gsi_port",
    "ignore_messages", "incoming_target_lang", "local_detector", "minimize_to_tray_on_close",
    "outgoing_fallback_lang", "outgoing_lang", "overlay.dota_fade", "overlay.dota_inline", "overlay.dota_inline_dx",
    "overlay.dota_inline_dy", "overlay.dota_style", "overlay.follow_dota_window", "overlay.font_size",
    "overlay.hide_when_unfocused", "overlay.line_seconds", "overlay.max_lines", "overlay.pending_show_delay_ms",
    "overlay.position_preset", "overlay.show_pending", "overlay.show_unchanged", "overlay.width_frac",
    "overlay.x_frac", "overlay.y_frac", "overlay_enabled", "read_speaker_names", "save_history",
    "save_player_names", "show_hero_icons", "show_original", "skip_if_source_is_target", "skip_local_detection",
    "skip_version", "topbar", "translator_engine", "ui_lang", "voice_enabled", "voice_model", "voice_show_skipped",
    "voice_skip_langs", "voice_use_gpu",
}

# Keys of config.DEFAULTS that no window shows: internal state, tuning values edited only by hand in config.json.
NOT_A_USER_SETTING = {
    "dota_dir",                             # written by Engine.set_dota_dir (the page's folder box, Browse, Detect)
    "gsi_token", "tray_hint_shown", "overlay_pending_defaults_migrated",
    "overlay.layouts", "overlay.font_family",
    "incoming_batch_window_ms", "incoming_batch_max_size", "incoming_max_pending", "incoming_max_wait_seconds",
    "provider_rate_wait_seconds", "provider_max_ops_per_minute", "gemini_batch_workers",
}
# classic button / callback -> the page's action(s) that do the same
COUNTERPART = {
    "e.preview_overlay": ("preview",), "self._ai_login": ("ai_login",), "self._ai_logout": ("ai_logout",),
    "self._apply_hotkeys": ("hotkeys_apply",), "self._browse_dota": ("dota_browse",), "self._detect_dota": ("dota_detect",),
    "self._check_updates": ("update_check",), "self._choose_voice_source": ("voice_source",),
    "self._clear_live": ("live_clear",), "self._compose": ("send",), "self._reload_history": ("h_refresh",),
    "self._export": ("h_export",), "self._delete_all": ("h_clear",), "self._gsi_action": ("gsi_install", "gsi_uninstall"),
    "self._toggle_gsi": ("gsi_toggle",), "self._open_app_folder": ("data_folder", "art_folder", "voice_folder"),
    "self._open_key_page": ("ai_key_page",), "self._test_ai": ("test",),
    "self._retry_hero_art": ("art_retry",), "self._show_art_manual": ("art_manual",), "self._copy_missing_art": ("art_copy",),
    "self._refresh_voice_sources": ("voice_sources",), "self._voice_cancel_install": ("voice_cancel",),
    "self._voice_component_action": ("voice_component",), "self._voice_install": ("voice_missing",),
    "self.quit_now": ("quit",), "self._skip": ("update_skip",), "self._update": ("update_install",),
}

def leaf_keys(node: dict, prefix: str = ""):
    for key, value in node.items():
        if isinstance(value, dict) and value:
            yield from leaf_keys(value, f"{prefix}{key}.")
        else:
            yield prefix + key


class ConfigParityTests(unittest.TestCase):
    def test_every_setting_the_classic_window_had_is_on_the_page_or_explained(self):
        self.assertGreater(len(CLASSIC_KEYS), 25)
        self.assertEqual(sorted(CLASSIC_KEYS - PAGE_PATHS - set(uischema.NOT_IN_PAGE) - NOT_A_USER_SETTING), [])

    def test_every_config_key_is_accounted_for(self):
        leaves = set(leaf_keys(config.DEFAULTS))
        self.assertEqual(sorted(leaves - PAGE_PATHS - set(uischema.NOT_IN_PAGE) - NOT_A_USER_SETTING), [])
        self.assertEqual(NOT_A_USER_SETTING - leaves, set())                  # no stale entries
    def test_exclusions_are_explained_and_page_paths_are_real(self):
        for key, why in uischema.NOT_IN_PAGE.items():
            self.assertGreater(len(why), 20, key)
            self.assertNotIn(key, PAGE_PATHS)
        leaves = set(leaf_keys(config.DEFAULTS))
        self.assertEqual(sorted(PAGE_PATHS - leaves), ["webui.accent", "webui.density", "webui.native_titlebar"])   # the page-only ones

    def test_every_page_setting_is_placed_on_exactly_one_tab(self):
        placed = [item for group in uischema.LAYOUT for item in group["items"] if isinstance(item, str)]
        self.assertEqual(sorted(placed), sorted(set(placed)))
        missing = set(uischema.SETTINGS_BY_KEY) - set(placed)
        self.assertEqual(missing, {"translator_engine", "dota_folder", "voice_source", "density", "accent"} - set(placed))
        js = source("app", "webui", "ui.js")
        for key in missing:                                                   # those are drawn by a panel instead
            self.assertIn(key, js)

    def test_a_new_user_sees_the_classic_defaults(self):
        shown = uischema.page_defaults(config.DEFAULTS)
        self.assertEqual(shown["outgoing_lang"], "auto")
        self.assertEqual(shown["outgoing_fallback_lang"], "ru")               # Russian is preselected
        self.assertEqual((shown["overlay_y"], shown["overlay_width"], shown["overlay_font"]), (52, 38, 13))
        self.assertEqual(shown["compose_hotkey_team"], "ctrl+enter")


class ButtonParityTests(unittest.TestCase):
    def test_every_counterpart_is_something_the_page_really_offers(self):
        page = source("app", "webui", "ui.js") + source("app", "webui", "index.html")
        for classic, actions in COUNTERPART.items():
            for name in actions:
                with self.subTest(classic=classic, action=name):
                    self.assertTrue(f'data-act="{name}"' in page or f'action("{name}"' in page)


class CopiedListTests(unittest.TestCase):
    def test_engines_are_google_plus_every_ai_provider(self):
        self.assertEqual(list(uischema.ENGINES), ["google", *ai.ORDER])

    def test_layout_presets_and_nudge_range_equal_the_overlay_ones(self):
        self.assertEqual(set(uischema.PRESET_NAMES), {"custom", *overlay_layouts.PRESETS})
        self.assertEqual(uischema.INLINE_NUDGE_MAX, overlay_layouts.INLINE_NUDGE_MAX)

    def test_pending_delays_equal_the_overlay_ones(self):
        tree = ast.parse(source("app", "overlay.py"))       # read, not imported: overlay.py needs tkinter
        values = [ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
                  and any(ast.unparse(t) == "PENDING_DELAY_CHOICES_MS" for t in n.targets)]
        self.assertEqual([tuple(v) for v in values], [tuple(uischema.PENDING_DELAYS_MS)])

    def test_generated_data_files_are_current(self):
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import gen_webui_data
        finally:
            sys.path.pop(0)
        for name, text in gen_webui_data.render().items():
            self.assertEqual((WEB / name).read_text(encoding="utf-8"), text, name)

    def test_the_data_files_work_without_a_window_object(self):
        for name, variable in (("schema.js", "SCHEMA"), ("classic.js", "CLASSIC")):
            self.assertIn(f"\nglobalThis.{variable} = {{", source("app", "webui", name))


if __name__ == "__main__":
    unittest.main()
