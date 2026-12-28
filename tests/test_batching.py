import threading
from pathlib import Path
import sys
import time
import types
import ctypes
import queue
import unittest
from collections import deque
from unittest.mock import patch

# The app has optional provider SDK dependencies. These tests exercise the
# Gemini HTTP adapter with a mocked requests.Session and do not need the
# Anthropic SDK simply to import the provider registry.
try:
    import anthropic  # noqa: F401
except ModuleNotFoundError:
    optional_sdk = types.ModuleType("anthropic")
    optional_sdk.Anthropic = object
    sys.modules["anthropic"] = optional_sdk

from app.ai.gemini import Gemini
from app.ai.base import Provider
from app.ai.prompt import AIError, batch_system_prompt, batch_user_prompt, parse_batch_reply
from app.workers import MicroBatcher

# app.core imports the Windows registry helper at module load. Its tested
# methods do not use the registry, so Linux tests need only this import stub.
if "winreg" not in sys.modules:
    winreg_stub = types.ModuleType("winreg")
    winreg_stub.HKEY_CURRENT_USER = 0
    winreg_stub.HKEY_LOCAL_MACHINE = 1
    sys.modules["winreg"] = winreg_stub

if not hasattr(ctypes, "windll"):
    ctypes.windll = types.SimpleNamespace(user32=object())
from app.overlay import (Overlay, _dota_client_window, geometry_string, overlay_bounds,
                         overlay_should_be_visible)
from app import translator


class MicroBatcherTests(unittest.TestCase):
    def test_full_batch_dispatches_immediately_and_backpressure_counts_inflight(self):
        batches = []
        batcher = MicroBatcher(batches.append, batch_window_ms=10000, max_batch=2, max_pending=2)
        try:
            self.assertTrue(batcher.push("one"))
            self.assertTrue(batcher.push("two"))
            self.assertEqual(batches, [["one", "two"]])
            self.assertEqual(batcher.pending, 2)
            self.assertFalse(batcher.push("three"))
            batcher.done(2)
            self.assertTrue(batcher.push("three"))
            self.assertEqual(batcher.pending, 1)
        finally:
            batcher.stop()

    def test_timer_flushes_partial_batch(self):
        received = []
        ready = threading.Event()

        def collect(batch):
            received.extend(batch)
            ready.set()

        batcher = MicroBatcher(collect, batch_window_ms=20, max_batch=4, max_pending=4)
        try:
            self.assertTrue(batcher.push("message"))
            self.assertTrue(ready.wait(1))
            self.assertEqual(received, ["message"])
        finally:
            batcher.done(1)
            batcher.stop()

    def test_stop_discards_unflushed_items_and_rejects_new_work(self):
        batches = []
        batcher = MicroBatcher(batches.append, batch_window_ms=10000, max_batch=4, max_pending=4)
        self.assertTrue(batcher.push("pending"))
        self.assertEqual(batcher.stop(), ["pending"])
        self.assertFalse(batcher.push("after stop"))
        self.assertEqual(batches, [])

    def test_gather_window_can_be_adjusted_for_rate_pressure(self):
        batches = []
        ready = threading.Event()

        def collect(batch):
            batches.extend(batch)
            ready.set()

        batcher = MicroBatcher(collect, batch_window_ms=2000, max_batch=4, max_pending=4)
        try:
            self.assertEqual(batcher.window_ms, 2000)
            self.assertTrue(batcher.push("queued"))
            batcher.set_window_ms(0)
            self.assertEqual(batcher.window_ms, 0)
            self.assertTrue(ready.wait(1))
            self.assertEqual(batches, ["queued"])
        finally:
            batcher.done(1)
            batcher.stop()

    def test_gather_window_is_clamped(self):
        batcher = MicroBatcher(lambda _batch: None, batch_window_ms=100, max_batch=2, max_pending=2)
        try:
            batcher.set_window_ms(99999)
            self.assertEqual(batcher.window_ms, 2000)
            batcher.set_window_ms(-5)
            self.assertEqual(batcher.window_ms, 0)
        finally:
            batcher.stop()


class BatchPromptTests(unittest.TestCase):
    def test_batch_prompts_describe_json_object_and_preserve_long_message(self):
        message = "x" * 1200
        prompt = batch_user_prompt([message], ["prior chat"])
        self.assertIn(message, prompt)
        self.assertIn("context_only_do_not_translate", prompt)
        system = batch_system_prompt("en")
        self.assertIn("JSON array", system)
        self.assertIn("same integer 'i'", system)

    def test_parser_accepts_wrapped_json_and_ignores_invalid_rows(self):
        raw = 'Here is the result:\n[{"i":0,"source_language":"ru","translation":"go mid"},' \
              '{"i":1,"source_language":"zh","translation":"push"},' \
              '{"i":1,"source_language":"ru","translation":"duplicate"},' \
              '{"i":true,"source_language":"ru","translation":"bad index"}]'
        parsed = parse_batch_reply(raw)
        self.assertEqual(parsed, {0: ("go mid", "ru"), 1: ("push", "zh")})

    def test_parser_rejects_non_array_reply(self):
        with self.assertRaises(AIError):
            parse_batch_reply('{"translation":"one message only"}')

    def test_retry_after_header_is_respected_and_bounded(self):
        self.assertEqual(Provider.retry_after_seconds(type("R", (), {"headers": {"Retry-After": "12"}})()),
                         12.0)
        self.assertEqual(Provider.retry_after_seconds(type("R", (), {"headers": {"Retry-After": "9999"}})()),
                         300.0)
        self.assertEqual(Provider.retry_after_seconds(type("R", (), {"headers": {}})(), fallback=45), 45.0)


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class GeminiBatchTests(unittest.TestCase):
    def _response(self, text):
        return FakeResponse({"candidates": [{"content": {"parts": [{"text": text}]}}]})

    def test_batch_call_maps_by_explicit_index_and_returns_missing_as_empty(self):
        provider = Gemini()
        provider.configure("test-key", "gemini-test-model", "")
        response = self._response('[{"i":1,"source_language":"zh","translation":"push"},'
                                  '{"i":0,"source_language":"ru","translation":"go mid"}]')
        with patch.object(provider._session, "post", return_value=response) as post:
            result = provider.translate_batch(["на мид", "推"] , "en")
        self.assertEqual(result, [("go mid", "ru"), ("push", "zh")])
        request_body = post.call_args.kwargs["data"]
        self.assertIn('"responseSchema"', request_body)
        self.assertIn('\\"messages\\"', request_body)

    def test_missing_row_does_not_shift_neighbor_translation(self):
        provider = Gemini()
        provider.configure("test-key", "gemini-test-model", "")
        response = self._response('[{"i":1,"source_language":"zh","translation":"push"}]')
        with patch.object(provider._session, "post", return_value=response):
            result = provider.translate_batch(["first", "second"], "en")
        self.assertEqual(result, [("", "auto"), ("push", "zh")])

    def test_batch_429_applies_provider_cooldown(self):
        provider = Gemini()
        provider.configure("test-key", "gemini-test-model", "")
        response = FakeResponse({})
        response.status_code = 429
        with patch.object(provider._session, "post", return_value=response):
            with self.assertRaises(AIError):
                provider.translate_batch(["hello"], "en")
        self.assertFalse(provider.available)

    def test_batch_size_and_text_budget_are_enforced(self):
        provider = Gemini()
        provider.configure("test-key", "gemini-test-model", "")
        with self.assertRaises(ValueError):
            provider.translate_batch(["x"] * 9, "en")
        with self.assertRaises(ValueError):
            provider.translate_batch(["x" * 3001], "en")




class ProviderGovernorIntegrationTests(unittest.TestCase):
    def test_provider_calls_are_serialized_by_per_provider_governor(self):
        from app.translator import _provider_governor
        governor = _provider_governor("gemini")
        self.assertEqual(governor.learned_budget, None)
        self.assertEqual(governor.calls_last_window, 0)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        self.assertEqual(governor.calls_last_window, 1)

    def test_actual_provider_rate_limit_teaches_adaptive_budget(self):
        from app import translator as module

        engine = "unit-test-rate-provider"
        provider = types.SimpleNamespace(label="Test provider")
        try:
            with self.assertRaises(AIError):
                module._call_provider(engine, provider,
                                      lambda: (_ for _ in ()).throw(AIError("rate limit reached", rate_limited=True)))
            governor = module._provider_governor(engine)
            self.assertEqual(governor.learned_budget, 1)
            self.assertEqual(governor.calls_last_window, 1)
            self.assertFalse(governor.acquire(timeout=0))
        finally:
            with module._PROVIDER_GOVERNORS_LOCK:
                module._PROVIDER_GOVERNORS.pop(engine, None)

    def test_rate_limit_detection_uses_typed_signals_not_message_wording(self):
        from app.translator import _is_rate_limit_error
        # Real signals: the typed AIError flag or an HTTP 429 status.
        self.assertTrue(_is_rate_limit_error(AIError("any wording", rate_limited=True)))
        self.assertTrue(_is_rate_limit_error(types.SimpleNamespace(status_code=429)))
        self.assertTrue(_is_rate_limit_error(types.SimpleNamespace(response=types.SimpleNamespace(status_code=429))))
        # Wording alone (or a stray "429" inside an unrelated message) must not shrink the budget.
        for message in ("429", "rate_limit_exceeded", "too many requests", "timeout after 14290 ms",
                        "límite de tokens por mensaje", "invalid API key"):
            self.assertFalse(_is_rate_limit_error(AIError(message)), message)
            self.assertFalse(_is_rate_limit_error(RuntimeError(message)), message)

    def test_every_provider_429_path_sets_the_typed_flag(self):
        root = Path(__file__).resolve().parents[1] / "app" / "ai"
        checked = 0
        for name in ("gemini.py", "claude.py", "openai_compat.py", "chatgpt_plan.py"):
            source = (root / name).read_text(encoding="utf-8")
            for line in source.splitlines():
                lowered = line.lower()
                if "AIError(" in line and ("usage limit reached" in lowered or "rate limit reached" in lowered):
                    checked += 1
                    self.assertIn("rate_limited=True", line, f"{name}: {line.strip()}")
        self.assertGreaterEqual(checked, 4)   # claude, gemini, openai-compatible, chatgpt (rate limit)

    def test_reconfiguring_translator_resets_only_when_provider_settings_change(self):
        from app import translator as module
        from app.ai import PROVIDERS
        from app.translator import _provider_governor
        old_engine = module._ENGINE["name"]
        old_provider = PROVIDERS.get(old_engine)
        old_key = old_provider.key if old_provider else ""
        old_model = old_provider.model if old_provider else ""
        old_base = old_provider.base_url if old_provider else ""
        old_wait = module._PROVIDER_RATE_WAIT_SECONDS
        try:
            module.configure("gemini", "test-key", "test-model", "")
            governor = _provider_governor("gemini")
            governor.note_rate_limited()
            learned = governor.learned_budget
            self.assertIsNotNone(learned)

            # UI apply() may call configure repeatedly without changing the
            # selected provider. That must not erase its adaptive budget.
            module.configure("gemini", "test-key", "test-model", "")
            self.assertIs(_provider_governor("gemini"), governor)
            self.assertEqual(governor.learned_budget, learned)

            # A different credential creates a different quota context.
            module.configure("gemini", "another-key", "test-model", "")
            self.assertIsNot(_provider_governor("gemini"), governor)
            self.assertIsNone(_provider_governor("gemini").learned_budget)
        finally:
            module.configure(old_engine, old_key, old_model, old_base, rate_wait_seconds=old_wait)


class GSIMetadataPrivacyTests(unittest.TestCase):
    def test_only_chat_text_is_passed_to_translation_provider(self):
        from collections import Counter
        from app.core import Engine
        from app.gsi import ChatMessage

        engine = object.__new__(Engine)
        engine.cfg = {
            "incoming_max_wait_seconds": 10,
            "incoming_target_lang": "en",
            "show_hero_icons": False,
            "skip_if_source_is_target": False,
        }
        engine.lock = threading.Lock()
        engine.lang_votes = Counter()
        message = ChatMessage(text="need ward", player_id=2, player_name="LocalOnlyName",
                              hero_name="crystal_maiden", metadata_confidence="fallback")
        with patch("app.core.translate_chat_batch", return_value=[("need a ward", "ru")]) as translate:
            results = engine._process_incoming_batch([(1, message, time.monotonic())])

        self.assertEqual(translate.call_args.args[0], ["need ward"])
        self.assertEqual(results[0][0], ("ru", "en", "need a ward", None))
        self.assertNotIn("LocalOnlyName", repr(translate.call_args))
        self.assertNotIn("crystal_maiden", repr(translate.call_args))
        self.assertNotIn("fallback", repr(translate.call_args))

    def test_pending_overlay_marks_player_slot_fallback_as_estimate(self):
        from app.core import Engine
        from app.gsi import ChatMessage

        engine = object.__new__(Engine)
        message = ChatMessage(text="hello", player_id=3, player_name="Local",
                              metadata_confidence="fallback")
        translations = {"metadata_fallback": "slot estimate", "test": "Test",
                        "ch_all": "All", "ch_team": "Allies", "blue": "Blue"}
        with patch("app.core.t", side_effect=lambda key: translations.get(key, key)):
            segments = engine._pending_overlay_segments(message)
        self.assertIn("slot estimate", "".join(text for text, _color in segments))

    def test_history_schema_persists_only_the_player_name_not_hero_or_confidence(self):
        # v1.2.21 rule change: the player NAME is stored (switch ``save_player_names``); hero stays out.
        from app.history import COLUMNS
        self.assertIn("player_name", COLUMNS)
        self.assertNotIn("hero_name", COLUMNS)
        self.assertNotIn("metadata_confidence", COLUMNS)


    def test_gemini_batch_window_only_expands_after_learned_rate_pressure(self):
        # This method needs no live Windows APIs.
        from app.core import Engine

        engine = object.__new__(Engine)
        engine.cfg = {"translator_engine": "gemini", "incoming_batch_window_ms": 120}
        with patch("app.core.provider_learned_operation_budget", return_value=None):
            self.assertEqual(engine._adaptive_incoming_batch_window(), 120)
        with patch("app.core.provider_learned_operation_budget", return_value=9):
            self.assertEqual(engine._adaptive_incoming_batch_window(), 350)
        with patch("app.core.provider_learned_operation_budget", return_value=4):
            self.assertEqual(engine._adaptive_incoming_batch_window(), 600)
        with patch("app.core.provider_learned_operation_budget", return_value=1):
            self.assertEqual(engine._adaptive_incoming_batch_window(), 900)

class OverlayPendingRowTests(unittest.TestCase):
    class DummyWindow:
        def after(self, *_args):
            pass

    def _overlay(self):
        overlay = object.__new__(Overlay)
        overlay.cfg = {"max_lines": 8, "line_seconds": 12}
        overlay.q = queue.Queue()
        overlay.lines = []
        overlay.enabled = True
        overlay.win = self.DummyWindow()
        overlay._photo = lambda _icon: None
        overlay._redraw = lambda: None
        overlay._sync_window_state = lambda: None
        return overlay

    def test_translation_replaces_pending_row_in_place(self):
        overlay = self._overlay()
        overlay.q.put(("line", (21, [("Player: ", "#fff"), ("… hello", "#aaa")], None, True)))
        overlay.q.put(("complete", (21, [("Player: ", "#fff"), ("hello", "#fff")], None)))
        overlay._tick()
        self.assertEqual(len(overlay.lines), 1)
        self.assertEqual(overlay.lines[0]["id"], 21)
        self.assertFalse(overlay.lines[0]["pending"])
        self.assertEqual(overlay.lines[0]["segments"][-1][0], "hello")

    def test_remove_pending_does_not_remove_a_completed_or_other_row(self):
        overlay = self._overlay()
        overlay.q.put(("line", (1, [("first", "#fff")], None, True)))
        overlay.q.put(("line", (2, [("second", "#fff")], None, False)))
        overlay.q.put(("complete", (1, [("first translated", "#fff")], None)))
        overlay.q.put(("remove", 1))
        overlay._tick()
        self.assertEqual([row["id"] for row in overlay.lines], [1, 2])
        self.assertFalse(overlay.lines[0]["pending"])


class OverlayWindowTrackingTests(unittest.TestCase):
    def test_overlay_bounds_follow_window_client_rect(self):
        cfg = {"x_frac": 0.01, "y_frac": 0.52, "width_frac": 0.38}
        self.assertEqual(overlay_bounds((200, 100, 1600, 900), cfg), (216, 298, 608, 270))

    def test_overlay_bounds_are_clamped_to_small_game_window(self):
        cfg = {"x_frac": 0.9, "y_frac": 1.0, "width_frac": 0.7}
        x, y, width, height = overlay_bounds((50, 60, 800, 500), cfg)
        self.assertGreaterEqual(x, 50)
        self.assertLessEqual(x + width, 850)
        self.assertGreaterEqual(y, 60)
        self.assertLessEqual(y + height, 560)

    def test_geometry_keeps_negative_secondary_monitor_coordinates(self):
        self.assertEqual(geometry_string((-1920, 80, 720, 324)), "720x324-1920+80")

    def test_focus_policy_hides_normally_but_allows_settings_preview(self):
        self.assertFalse(overlay_should_be_visible(True, True, False))
        self.assertTrue(overlay_should_be_visible(True, True, False, preview_active=True))
        self.assertTrue(overlay_should_be_visible(True, True, True))
        self.assertFalse(overlay_should_be_visible(False, False, True, preview_active=True))


    def test_dota_client_window_reports_bounds_and_focus(self):
        import ctypes.wintypes as wt

        class FakeUser32:
            foreground = 321

            def FindWindowW(self, _class, _title):
                return 321

            def GetClientRect(self, _hwnd, pointer):
                rect = ctypes.cast(pointer, ctypes.POINTER(wt.RECT)).contents
                rect.left, rect.top, rect.right, rect.bottom = 0, 0, 1920, 1080
                return 1

            def ClientToScreen(self, _hwnd, pointer):
                point = ctypes.cast(pointer, ctypes.POINTER(wt.POINT)).contents
                point.x, point.y = -1920, 40
                return 1

            def GetForegroundWindow(self):
                return self.foreground

        api = FakeUser32()
        self.assertEqual(_dota_client_window(api), (321, (-1920, 40, 1920, 1080), True))
        api.foreground = 555
        self.assertEqual(_dota_client_window(api), (321, (-1920, 40, 1920, 1080), False))


class TranslatorBatchIntegrationTests(unittest.TestCase):
    class FakeGemini:
        label = "Fake Gemini"
        available = True

        def __init__(self, rows):
            self.rows = rows
            self.received = None

        def translate_batch(self, texts, target, context, deadline=None):
            self.received = (list(texts), target, list(context))
            return list(self.rows)

    def test_gemini_batch_results_are_normalized_and_context_is_kept_in_order(self):
        fake = self.FakeGemini([("  GO MID  ", "ru"), ("push rosh", "zh")])
        context = deque(["previous"], maxlen=6)
        cache = {}
        with patch.dict("app.ai.PROVIDERS", {"gemini": fake}), \
                patch.object(translator, "_ENGINE", {"name": "gemini"}), \
                patch.object(translator, "_CONTEXT", context), \
                patch.object(translator, "_AI_CACHE", cache):
            result = translator.translate_chat_batch(["на мид", "推"] , "en")
        self.assertEqual(result, [("GO MID", "ru"), ("push rosh", "zh")])
        self.assertEqual(fake.received, (["на мид", "推"], "en", ["previous"]))
        self.assertEqual(list(context), ["previous", "на мид", "推"])
        self.assertEqual(len(cache), 2)

    def test_partial_gemini_reply_falls_back_only_for_missing_line(self):
        fake = self.FakeGemini([("", "auto"), ("push rosh", "zh")])
        with patch.dict("app.ai.PROVIDERS", {"gemini": fake}), \
                patch.object(translator, "_ENGINE", {"name": "gemini"}), \
                patch.object(translator, "_CONTEXT", deque(maxlen=6)), \
                patch.object(translator, "_AI_CACHE", {}), \
                patch.object(translator, "_translate_chat_google", return_value=("go mid", "ru")) as fallback:
            result = translator.translate_chat_batch(["на мид", "推"], "en")
        self.assertEqual(result, [("go mid", "ru"), ("push rosh", "zh")])
        fallback.assert_called_once_with("на мид", "en")


if __name__ == "__main__":
    unittest.main()
