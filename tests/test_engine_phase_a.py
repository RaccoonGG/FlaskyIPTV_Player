"""Engine-level regression tests for review items B1 (echo key), B3 (preset jump), GSI token creation."""
import ctypes
import queue
import sys
import threading
import time
import types
import unittest
from unittest import mock

try:
    import anthropic  # noqa: F401
except ModuleNotFoundError:
    sdk = types.ModuleType("anthropic")
    sdk.Anthropic = object
    sys.modules["anthropic"] = sdk
if "winreg" not in sys.modules:
    winreg_stub = types.ModuleType("winreg")
    winreg_stub.HKEY_CURRENT_USER, winreg_stub.HKEY_LOCAL_MACHINE = 0, 1
    sys.modules["winreg"] = winreg_stub
if not hasattr(ctypes, "windll"):
    ctypes.windll = types.SimpleNamespace(user32=object())

from app import core, dota, heroart  # noqa: E402
from app.core import Engine  # noqa: E402
from app.gsi import ChatMessage, normalize_chat_key  # noqa: E402
from app.langdetect import Decision  # noqa: E402
from app.overlay_layouts import effective_layout, promote_to_custom  # noqa: E402

heroart.real_download = heroart.download
heroart.download = lambda hero, get=None, report=None, extra=(), note=None: None  # the suite never touches the network


def bare_engine(cfg=None):
    """An Engine without Tk/overlay/network: only what the method under test touches."""
    engine = Engine.__new__(Engine)
    engine.cfg = cfg if cfg is not None else {"ignore_messages": ["gg"], "incoming_target_lang": "es-ES"}
    engine.lock = threading.Lock()
    engine.sent = {}
    engine.stats = {"in": 0, "out": 0, "voice": 0, "skipped_local": 0}
    engine.events = queue.Queue()
    engine.overlay = mock.Mock()
    engine._incoming_order = mock.Mock()
    engine._incoming_order.issue.return_value = 0
    engine._incoming_batcher = mock.Mock()
    engine._incoming_batcher.push.return_value = True
    engine.gsi = types.SimpleNamespace(match_id="42")
    engine.lang_votes = {}
    engine.langdetect = mock.Mock()
    engine.langdetect.decide.return_value = Decision(False, "disabled")
    return engine


class NormalizeKeyTests(unittest.TestCase):
    def test_casefold_whitespace_and_emoticons_are_normalised(self):
        self.assertEqual(normalize_chat_key("  Straße  "), "strasse")
        self.assertEqual(normalize_chat_key("ΟΔΟΣ"), normalize_chat_key("οδοσ"))
        self.assertEqual(normalize_chat_key("hola   \n  mundo\ue0b8"), "hola mundo")
        self.assertEqual(normalize_chat_key("GG"), "gg")


class EchoSuppressionTests(unittest.TestCase):
    def run_compose(self, engine, translated):
        with mock.patch.object(core, "translate_chat", return_value=(translated, "es")), \
                mock.patch.object(Engine, "_record", return_value={"direction": "out", "translated": translated}), \
                mock.patch.object(Engine, "_show"):
            engine.compose("hola", "de", "team")
            engine.events.get(timeout=3)  # ("composed", ...)

    def incoming(self, engine, text):
        engine.on_message(ChatMessage(text=text, player_id=1, channel="team", match_id="42"))

    def test_echo_of_my_own_translation_is_suppressed_for_sharp_s(self):
        # Regression: compose() stored lower() while on_message() looked up casefold().
        engine = bare_engine()
        self.run_compose(engine, "Das ist die Straße")
        self.incoming(engine, "Das ist die Straße")
        engine._incoming_order.issue.assert_not_called()

    def test_echo_is_suppressed_for_greek_final_sigma_and_odd_whitespace(self):
        engine = bare_engine()
        self.run_compose(engine, "ΟΔΟΣ  μου\n")
        self.incoming(engine, "ΟΔΟΣ μου")
        engine._incoming_order.issue.assert_not_called()

    def test_echo_is_consumed_once_then_the_same_line_is_translated_normally(self):
        engine = bare_engine()
        self.run_compose(engine, "Straße")
        with mock.patch.object(Engine, "_record", return_value={}), mock.patch.object(Engine, "_show"):
            self.incoming(engine, "Straße")
        self.incoming(engine, "Straße")  # another player says the same thing later
        engine._incoming_order.issue.assert_called_once()

    def test_expired_echo_entries_are_not_suppressed(self):
        engine = bare_engine()
        self.run_compose(engine, "Straße")
        engine.sent[normalize_chat_key("Straße")][0]["at"] = time.time() - core.COPY_ECHO_SECONDS - 1
        with mock.patch.object(Engine, "_record") as record:
            self.incoming(engine, "Straße")
        record.assert_not_called()
        engine._incoming_order.issue.assert_called_once()

    def test_ignore_list_uses_the_same_normalisation(self):
        engine = bare_engine({"ignore_messages": ["Straße", " GG "], "incoming_target_lang": "es-ES"})
        self.incoming(engine, "STRASSE")
        self.incoming(engine, "gg")
        engine._incoming_order.issue.assert_not_called()


class PresetPromotionTests(unittest.TestCase):
    BASE = {"x_frac": 0.01, "y_frac": 0.52, "width_frac": 0.38, "position_preset": "custom", "layouts": {}}

    def engine(self):
        engine = bare_engine({"overlay": dict(self.BASE, layouts={})})
        engine.overlay.active_resolution_key = "1920x1080"
        engine.overlay.effective_config.side_effect = lambda: effective_layout(engine.cfg["overlay"], 1920, 1080)
        return engine

    def set(self, engine, path, value):
        with mock.patch.object(core.cfgmod, "save"), mock.patch.object(Engine, "apply"):
            engine.set(path, value)

    def effective(self, engine):
        return effective_layout(engine.cfg["overlay"], 1920, 1080)

    def test_nudging_one_slider_after_a_preset_keeps_the_other_coordinates(self):
        engine = self.engine()
        self.set(engine, "overlay.position_preset", "bottom_right")
        preset = self.effective(engine)
        # The GUI flips to custom first, then writes the edited coordinate.
        self.set(engine, "overlay.position_preset", "custom")
        self.set(engine, "overlay.x_frac", 0.55)
        after = self.effective(engine)
        self.assertEqual(after["position_preset"], "custom")
        self.assertAlmostEqual(after["x_frac"], 0.55)
        self.assertAlmostEqual(after["y_frac"], preset["y_frac"])          # was 0.52 before the fix
        self.assertAlmostEqual(after["width_frac"], preset["width_frac"])

    def test_editing_a_coordinate_directly_from_a_preset_also_promotes_it(self):
        engine = self.engine()
        self.set(engine, "overlay.position_preset", "top_left")
        preset = self.effective(engine)
        self.set(engine, "overlay.y_frac", 0.6)
        after = self.effective(engine)
        self.assertEqual(after["position_preset"], "custom")
        self.assertAlmostEqual(after["x_frac"], preset["x_frac"])
        self.assertAlmostEqual(after["y_frac"], 0.6)

    def test_plain_custom_edits_and_preset_to_preset_changes_are_untouched(self):
        engine = self.engine()
        self.set(engine, "overlay.x_frac", 0.2)
        self.assertEqual(engine.cfg["overlay"]["y_frac"], 0.52)
        self.set(engine, "overlay.position_preset", "top_right")
        self.set(engine, "overlay.position_preset", "bottom_left")
        self.assertEqual(self.effective(engine)["position_preset"], "bottom_left")
        self.assertEqual(engine.cfg["overlay"]["x_frac"], 0.2)  # stored custom layout kept for later

    def test_promote_to_custom_clamps_and_survives_garbage(self):
        cfg = {"x_frac": 0.3, "y_frac": 0.4, "width_frac": 0.5, "position_preset": "top_left"}
        promote_to_custom(cfg, {"x_frac": "nan", "y_frac": 7, "width_frac": None})
        self.assertEqual(cfg["position_preset"], "custom")
        self.assertEqual(cfg["x_frac"], 0.3)
        self.assertEqual(cfg["y_frac"], 1.0)
        self.assertEqual(cfg["width_frac"], 0.5)


class GsiTokenCreationTests(unittest.TestCase):
    def test_token_is_created_once_and_persisted(self):
        engine = bare_engine({"gsi_token": ""})
        with mock.patch.object(core.cfgmod, "save") as save:
            engine._ensure_gsi_token()
            first = engine.cfg["gsi_token"]
            engine._ensure_gsi_token()
        self.assertTrue(dota.is_valid_token(first))
        self.assertEqual(engine.cfg["gsi_token"], first)
        save.assert_called_once()

    def test_invalid_stored_tokens_are_replaced(self):
        for bad in (None, "short", 123, 'has"quote' + "a" * 20):
            engine = bare_engine({"gsi_token": bad})
            with mock.patch.object(core.cfgmod, "save"):
                engine._ensure_gsi_token()
            self.assertTrue(dota.is_valid_token(engine.cfg["gsi_token"]), bad)


if __name__ == "__main__":
    unittest.main()
