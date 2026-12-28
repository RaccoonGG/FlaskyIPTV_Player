"""Single-instance guard (a second launch shows the hidden/tray instance) and the Claude default model."""
import json
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    import anthropic
except ModuleNotFoundError:
    anthropic = types.ModuleType("anthropic")
    anthropic.Anthropic = object
    sys.modules["anthropic"] = anthropic

from app.single_instance import SingleInstance  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class FakeEvents:
    """Named auto-reset events, like the Windows kernel namespace (shared by the 'processes' in a test)."""

    def __init__(self):
        self.objects = {}        # name -> {"signaled": bool, "refs": int}
        self.handles = {}        # handle -> name
        self.next = 100
        self.lock = threading.Lock()

    def create(self, name):
        with self.lock:
            existed = name in self.objects
            obj = self.objects.setdefault(name, {"signaled": False, "refs": 0})
            obj["refs"] += 1
            self.next += 1
            self.handles[self.next] = name
            return self.next, existed

    def signal(self, handle):
        with self.lock:
            self.objects[self.handles[handle]]["signaled"] = True
            return True

    def wait(self, handle, milliseconds):
        end = time.monotonic() + milliseconds / 1000
        while time.monotonic() < end:
            with self.lock:
                if handle not in self.handles:
                    return False
                obj = self.objects.get(self.handles[handle])
                if obj and obj["signaled"]:
                    obj["signaled"] = False  # auto-reset
                    return True
            time.sleep(0.01)
        return False

    def close(self, handle):
        with self.lock:
            name = self.handles.pop(handle)
            obj = self.objects[name]
            obj["refs"] -= 1
            if obj["refs"] <= 0:
                del self.objects[name]   # the kernel destroys the object with its last handle

    @property
    def open_handles(self):
        return len(self.handles)


def instance(events, **kwargs):
    return SingleInstance("Local\\Test.Instance", api=events, sleep=kwargs.pop("sleep", lambda s: None), **kwargs)


class SingleInstanceTests(unittest.TestCase):
    def test_first_instance_wins_and_second_asks_it_to_show_its_window(self):
        events = FakeEvents()
        shown = threading.Event()
        first, second = instance(events), instance(events)
        self.assertTrue(first.acquire())
        first.listen(shown.set)
        self.assertFalse(second.acquire())
        self.assertTrue(shown.wait(3), "the running instance was not woken")
        first.release()
        self.assertEqual(events.open_handles, 0, "no handle may be left open")

    def test_every_extra_launch_shows_the_window_again(self):
        events = FakeEvents()
        count = []
        first = instance(events)
        first.acquire()
        first.listen(lambda: count.append(1))
        for _ in range(3):
            self.assertFalse(instance(events).acquire())
            deadline = time.monotonic() + 3
            while len(count) < _ + 1 and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(len(count), 3)
        first.release()

    def test_a_launch_before_the_listener_exists_is_not_lost(self):
        events = FakeEvents()
        shown = threading.Event()
        first = instance(events)
        first.acquire()
        self.assertFalse(instance(events).acquire())   # arrives while the window is still being built
        first.listen(shown.set)
        self.assertTrue(shown.wait(3))
        first.release()

    def test_after_retaking_the_name_a_second_launch_wakes_it_again(self):
        events = FakeEvents()
        shown = threading.Event()
        first = instance(events)
        self.assertTrue(first.acquire())
        first.listen(shown.set)
        first.release()                                  # an update is about to start ...
        self.assertTrue(first.retake())                  # ... and did not
        self.assertFalse(instance(events).acquire())
        self.assertTrue(shown.wait(3), "it stopped listening")
        first.release()
        self.assertEqual(events.open_handles, 0)

    def test_the_name_is_not_retaken_from_an_instance_that_has_it(self):
        events = FakeEvents()
        first = instance(events)
        first.acquire()
        first.release()
        other = instance(events)
        self.assertTrue(other.acquire())
        self.assertFalse(first.retake())
        other.release()
        self.assertEqual(events.open_handles, 0)

    def test_name_is_free_again_after_release(self):
        events = FakeEvents()
        first = instance(events)
        first.acquire()
        first.release()
        first.release()                                  # idempotent
        self.assertTrue(instance(events).acquire())

    def test_after_an_update_the_new_version_waits_for_the_old_one_instead_of_signalling_it(self):
        events = FakeEvents()
        old, new = instance(events), None
        old.acquire()
        shown = []
        old.listen(lambda: shown.append(1))
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                old.release()                           # the previous version finishes closing

        new = instance(events, sleep=sleep)
        self.assertTrue(new.acquire(wait_seconds=15))
        self.assertEqual(shown, [])                      # it was never woken up
        self.assertGreaterEqual(len(sleeps), 3)
        new.release()
        self.assertEqual(events.open_handles, 0)

    def test_waiting_gives_up_and_signals_when_the_other_instance_never_leaves(self):
        events = FakeEvents()
        old = instance(events)
        old.acquire()
        shown = threading.Event()
        old.listen(shown.set)
        clock = {"now": 0.0}

        def sleep(seconds):
            clock["now"] += seconds

        new = instance(events, sleep=sleep, clock=lambda: clock["now"])
        self.assertFalse(new.acquire(wait_seconds=1.0))
        self.assertTrue(shown.wait(3))
        old.release()
        self.assertEqual(events.open_handles, 0)

    def test_failures_fail_open_so_the_app_still_starts(self):
        class NoEvent:
            def create(self, name):
                return None, False

        class Exploding:
            def create(self, name):
                raise OSError("kernel32 unavailable")

        self.assertTrue(SingleInstance("x", api=NoEvent()).acquire())
        self.assertTrue(SingleInstance("x", api=Exploding()).acquire())

    def test_listener_survives_a_failing_callback(self):
        events = FakeEvents()
        calls = []

        def callback():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("window already destroyed")

        first = instance(events)
        first.acquire()
        first.listen(callback)
        instance(events).acquire()
        time.sleep(0.2)
        instance(events).acquire()
        deadline = time.monotonic() + 4
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        first.release()
        self.assertGreaterEqual(len(calls), 2)

    def test_listen_requires_having_acquired_the_name(self):
        events = FakeEvents()
        loser = instance(events)
        instance(events).acquire()
        self.assertFalse(loser.acquire())
        loser.listen(lambda: self.fail("a non-owner must not listen"))   # silently ignored
        loser.release()

    def test_release_from_inside_the_callback_does_not_deadlock(self):
        events = FakeEvents()
        first = instance(events)
        first.acquire()
        done = threading.Event()
        first.listen(lambda: (first.release(), done.set()))
        instance(events).acquire()
        self.assertTrue(done.wait(3))


class WiringTests(unittest.TestCase):
    def test_main_acquires_before_the_window_exists_and_waits_after_updates(self):
        source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertLess(source.index("guard.acquire("), source.index("from .webwindow import run"))
        self.assertIn('"--after-update" in sys.argv', source)
        self.assertIn("guard.release()", source)
        window = (ROOT / "app" / "webwindow.py").read_text(encoding="utf-8")
        self.assertIn('("tray", "open")', window)           # a second launch reuses the tray restore path


    def test_self_test_modes_do_not_take_the_instance_lock(self):
        source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertLess(source.index('"--voice-selftest" in sys.argv'), source.index("guard = SingleInstance()"))


class ClaudeDefaultModelTests(unittest.TestCase):
    def test_default_is_sonnet_5_5_with_low_effort_and_the_server_fallback(self):
        from app.ai import claude
        self.assertEqual(claude.DEFAULT_MODEL, "claude-sonnet-5-5")
        self.assertIn("claude-sonnet-5-5", claude.MODELS)
        self.assertIn("claude-sonnet-5-5", claude._SERVER_FALLBACK)
        self.assertTrue(claude.Claude.model_hint.startswith("claude-sonnet-5-5"))
        provider = claude.Claude()
        provider.configure("key", "", "")
        self.assertEqual(provider.resolved_model(), "claude-sonnet-5-5")

    def test_request_uses_the_default_model_effort_low_and_json_schema(self):
        from app.ai import claude
        provider = claude.Claude()
        provider.configure("key", "", "")
        captured = {}

        def create(**params):
            captured.update(params)
            raw = mock.Mock()
            raw.headers = {}
            raw.parse.return_value = mock.Mock(stop_reason="end_turn", content=[
                mock.Mock(type="text", text=json.dumps({"source_language": "ru", "translation": "hi"}))])
            return raw

        resource = mock.Mock()
        resource.with_raw_response.create.side_effect = create
        client = mock.Mock(messages=resource, beta=mock.Mock(messages=resource))
        with mock.patch.object(provider, "_get_client", return_value=client):
            self.assertEqual(provider.translate("привет", "en"), ("hi", "ru"))
        self.assertEqual(captured["model"], "claude-sonnet-5-5")
        self.assertEqual(captured["output_config"]["effort"], "low")
        self.assertEqual(captured["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(captured["fallbacks"], "default")       # Sonnet 5.5 keeps the server-side fallback

    def test_an_explicit_model_still_wins(self):
        from app.ai import claude
        provider = claude.Claude()
        provider.configure("key", "claude-haiku-5-5", "")
        self.assertEqual(provider.resolved_model(), "claude-haiku-5-5")


if __name__ == "__main__":
    unittest.main()
