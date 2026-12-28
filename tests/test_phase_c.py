"""Phase C (pipeline reliability): ordered buffer watchdog, dispatch safety, Gemini deadline/retry,
governor concurrency and ceiling, and Engine-level scenarios with fake providers."""
import os
import sys
import threading
from collections import Counter
import time
import types
import unittest
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_engine_phase_a import bare_engine  # also installs the platform stubs these modules need

from app import core, translator
from app.ai import gemini as gemini_module
from app.ai.gemini import Gemini
from app.ai.prompt import AIError
from app.ai.rate import AdaptiveRequestGovernor
from app.core import Engine
from app.gsi import ChatMessage
from app.workers import BoundedExecutor, MicroBatcher, OrderedResultBuffer


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def wait_for(predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


# --------------------------------------------------------------------------- C1
class OrderedBufferWatchdogTests(unittest.TestCase):
    def make(self, hole=5.0):
        clock = FakeClock()
        out = []
        return OrderedResultBuffer(out.append, max_hole_seconds=hole, clock=clock), out, clock

    def test_lost_head_is_abandoned_after_the_hole_time_and_order_continues(self):
        buf, out, clock = self.make()
        a, b, c = buf.issue(), buf.issue(), buf.issue()
        buf.complete(b, "B")
        buf.complete(c, "C")
        self.assertEqual(out, [])                      # still waiting for A
        clock.now += 4.9
        self.assertEqual(buf.sweep(), 0)
        clock.now += 0.2
        self.assertEqual(buf.sweep(), 1)
        self.assertEqual(out, ["B", "C"])
        self.assertEqual(buf.abandoned_count, 1)
        self.assertEqual(buf.pending, 0)

    def test_late_result_of_an_abandoned_sequence_is_delivered_not_lost(self):
        buf, out, clock = self.make()
        a, b = buf.issue(), buf.issue()
        buf.complete(b, "B")
        clock.now += 6
        buf.sweep()
        self.assertEqual(out, ["B"])
        self.assertTrue(buf.complete(a, "A-late"))
        self.assertEqual(out, ["B", "A-late"])
        self.assertFalse(buf.complete(a, "again"))      # but only once

    def test_an_idle_tail_is_not_a_hole(self):
        buf, out, clock = self.make()
        buf.issue()
        clock.now += 60
        self.assertEqual(buf.sweep(), 0)               # nothing is waiting behind it
        self.assertEqual(buf.pending, 1)

    def test_without_a_hole_limit_behaviour_is_unchanged(self):
        out = []
        buf = OrderedResultBuffer(out.append)
        a, b = buf.issue(), buf.issue()
        buf.complete(b, "B")
        self.assertEqual(buf.sweep(), 0)
        self.assertEqual(out, [])
        buf.complete(a, "A")
        self.assertEqual(out, ["A", "B"])

    def test_timer_releases_waiting_results_without_any_new_event(self):
        out = []
        buf = OrderedResultBuffer(out.append, max_hole_seconds=0.15)
        buf.issue()
        b = buf.issue()
        buf.complete(b, "B")
        self.assertTrue(wait_for(lambda: out == ["B"], timeout=3))

    def test_callbacks_run_outside_the_lock_so_issue_never_blocks_on_a_slow_callback(self):
        entered, release = threading.Event(), threading.Event()

        def slow(_item):
            entered.set()
            release.wait(3)

        buf = OrderedResultBuffer(slow)
        s = buf.issue()
        worker = threading.Thread(target=lambda: buf.complete(s, "x"), daemon=True)
        worker.start()
        self.assertTrue(entered.wait(2))
        started = time.monotonic()
        buf.issue()                                    # would deadlock/block if the lock were held
        self.assertLess(time.monotonic() - started, 0.5)
        release.set()
        worker.join(2)

    def test_callback_may_issue_and_complete_reentrantly(self):
        out = []
        holder = {}

        def callback(item):
            out.append(item)
            if item == "first":
                follow = holder["buf"].issue()
                holder["buf"].complete(follow, "second")

        buf = OrderedResultBuffer(callback)
        holder["buf"] = buf
        buf.complete(buf.issue(), "first")
        self.assertEqual(out, ["first", "second"])

    def test_order_is_preserved_under_concurrent_completion(self):
        out = []
        buf = OrderedResultBuffer(out.append)
        sequences = [buf.issue() for _ in range(200)]
        order = list(reversed(sequences))
        chunks = [order[i::8] for i in range(8)]
        threads = [threading.Thread(target=lambda chunk=chunk: [buf.complete(s, s) for s in chunk]) for chunk in chunks]
        [t.start() for t in threads]
        [t.join(5) for t in threads]
        self.assertEqual(out, sequences)

    def test_a_failing_callback_does_not_stop_later_results(self):
        out = []

        def callback(item):
            if item == "bad":
                raise RuntimeError("boom")
            out.append(item)

        buf = OrderedResultBuffer(callback)
        a, b = buf.issue(), buf.issue()
        buf.complete(a, "bad")
        buf.complete(b, "good")
        self.assertEqual(out, ["good"])

    def test_invalid_hole_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            OrderedResultBuffer(lambda _x: None, max_hole_seconds=0)


# --------------------------------------------------------------------------- C6 / executor
class BatcherAndExecutorTests(unittest.TestCase):
    def test_zero_window_dispatches_immediately_without_a_timer_thread(self):
        batches = []
        with mock.patch("app.workers.threading.Timer") as timer:
            batcher = MicroBatcher(batches.append, batch_window_ms=0, max_batch=8, max_pending=8)
            self.assertTrue(batcher.push("a"))
            self.assertTrue(batcher.push("b"))
        timer.assert_not_called()
        self.assertEqual(batches, [["a"], ["b"]])

    def test_positive_window_still_batches(self):
        batches = []
        batcher = MicroBatcher(batches.append, batch_window_ms=50, max_batch=8, max_pending=8)
        batcher.push("a")
        batcher.push("b")
        self.assertTrue(wait_for(lambda: batches == [["a", "b"]]))

    def test_executor_backlog_counts_only_waiting_tasks(self):
        gate, started = threading.Event(), threading.Event()
        pool = BoundedExecutor(max_workers=1, max_pending=4)
        try:
            pool.submit(lambda: (started.set(), gate.wait(3)))
            self.assertTrue(started.wait(1))
            self.assertEqual(pool.backlog, 0)
            pool.submit(lambda: None)
            pool.submit(lambda: None)
            self.assertEqual(pool.backlog, 2)
        finally:
            gate.set()
            pool.shutdown(wait=True)


# --------------------------------------------------------------------------- C3 (Gemini request layer)
class FakeHttp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self.payload = payload if payload is not None else {
            "candidates": [{"content": {"parts": [{"text": '[{"i":0,"source_language":"ru","translation":"ok"}]'}]}}]}
        self.text = ""
        self.headers = {}

    def json(self):
        return self.payload


class GeminiDeadlineRetryTests(unittest.TestCase):
    def provider(self):
        provider = Gemini()
        provider.configure("test-key", "gemini-test-model", "")
        return provider

    def test_attempt_timeouts_fit_inside_the_message_deadline(self):
        # The old 15 s batch read timeout outlived the 10 s message deadline (review R1).
        self.assertLess(gemini_module.BATCH_READ_TIMEOUT, 10)
        self.assertLess(gemini_module.CONNECT_TIMEOUT + gemini_module.BATCH_READ_TIMEOUT, 12)

    def test_transport_failure_is_retried_once_when_there_is_time(self):
        provider = self.provider()
        calls = []

        def post(*args, **kwargs):
            calls.append(kwargs["timeout"])
            if len(calls) == 1:
                raise requests.ReadTimeout("lost")
            return FakeHttp()

        with mock.patch.object(provider._session, "post", side_effect=post):
            result = provider.translate_batch(["привет"], "en", deadline=time.monotonic() + 10)
        self.assertEqual(result, [("ok", "ru")])
        self.assertEqual(len(calls), 2)
        self.assertEqual(provider._transport_failures, 0)
        self.assertTrue(provider.available)
        for connect, read in calls:
            self.assertLessEqual(connect + read, 10.0)

    def test_two_attempts_stay_within_the_deadline_even_when_every_wait_runs_to_its_timeout(self):
        provider = self.provider()
        clock = FakeClock()
        start = clock.now
        seen = []

        def post(*args, **kwargs):
            connect, read = kwargs["timeout"]
            seen.append((connect, read))
            clock.now += connect + read          # pessimistic: the whole timeout elapsed
            raise requests.ReadTimeout("lost")

        with mock.patch.object(gemini_module.time, "monotonic", clock), \
                mock.patch.object(provider._session, "post", side_effect=post):
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=start + 6)
        self.assertEqual(len(seen), 2)
        self.assertLessEqual(clock.now - start, 6.0 + 1.0)

    def test_http_answers_are_never_retried(self):
        for status in (429, 500, 503, 400):
            provider = self.provider()
            with mock.patch.object(provider._session, "post", return_value=FakeHttp(status)) as post:
                with self.assertRaises(AIError):
                    provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
            self.assertEqual(post.call_count, 1, status)

    def test_without_a_deadline_there_is_a_single_attempt(self):
        provider = self.provider()
        with mock.patch.object(provider._session, "post", side_effect=requests.ReadTimeout("x")) as post:
            with self.assertRaises(AIError):
                provider.translate(  "hola", "en")
        self.assertEqual(post.call_count, 1)

    def test_expired_deadline_sends_nothing_and_does_not_count_as_a_provider_failure(self):
        provider = self.provider()
        with mock.patch.object(provider._session, "post") as post:
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=time.monotonic() - 1)
        post.assert_not_called()
        self.assertEqual(provider._transport_failures, 0)
        self.assertTrue(provider.available)

    def test_one_lost_call_does_not_pause_gemini_but_consecutive_failures_do(self):
        provider = self.provider()
        with mock.patch.object(provider._session, "post", side_effect=requests.ReadTimeout("x")):
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
            self.assertTrue(provider.available)            # was paused for 30 s before
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
        self.assertFalse(provider.available)

    def test_success_resets_the_failure_streak(self):
        provider = self.provider()
        with mock.patch.object(provider._session, "post", side_effect=requests.ReadTimeout("x")):
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
        with mock.patch.object(provider._session, "post", return_value=FakeHttp()):
            provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
        with mock.patch.object(provider._session, "post", side_effect=requests.ReadTimeout("x")):
            with self.assertRaises(AIError):
                provider.translate_batch(["x"], "en", deadline=time.monotonic() + 10)
        self.assertTrue(provider.available)

    def test_prefetch_discovers_the_model_once(self):
        provider = Gemini()
        provider.configure("test-key", "", "")
        listing = FakeHttp(200, {"models": [{"name": "models/gemini-9-flash-lite",
                                             "supportedGenerationMethods": ["generateContent"]}]})
        with mock.patch.object(provider._session, "get", return_value=listing) as get:
            provider.prefetch()
            provider.prefetch()
            self.assertEqual(provider.resolved_model(), "gemini-9-flash-lite")
        self.assertEqual(get.call_count, 1)

    def test_prefetch_without_a_key_does_nothing(self):
        provider = Gemini()
        with mock.patch.object(provider._session, "get") as get:
            provider.prefetch()
        get.assert_not_called()


# --------------------------------------------------------------------------- C4 / C7 (governor)
class GovernorConcurrencyAndCeilingTests(unittest.TestCase):
    def setUp(self):
        translator._PROVIDER_GOVERNORS.clear()
        self.addCleanup(translator._PROVIDER_GOVERNORS.clear)
        self.old_wait = translator._PROVIDER_RATE_WAIT_SECONDS
        self.addCleanup(setattr, translator, "_PROVIDER_RATE_WAIT_SECONDS", self.old_wait)
        self.old_ceiling = translator._PROVIDER_CEILING
        self.addCleanup(setattr, translator, "_PROVIDER_CEILING", self.old_ceiling)

    def test_claude_and_openai_run_three_calls_in_parallel_without_google_fallback(self):
        # Reproduction of review R2: with max_concurrent=1 and a 1.5 s wait, two of three simultaneous
        # lines fell back to Google whenever the provider took longer than the wait.
        translator._PROVIDER_RATE_WAIT_SECONDS = 0.3
        for engine in ("gemini", "claude", "openai", "groq"):
            translator._PROVIDER_GOVERNORS.clear()
            outcomes = []

            def worker():
                try:
                    translator._call_provider(engine, types.SimpleNamespace(label="Fake"), lambda: time.sleep(0.8))
                    outcomes.append("AI")
                except AIError:
                    outcomes.append("FALLBACK")

            threads = [threading.Thread(target=worker) for _ in range(3)]
            [t.start() for t in threads]
            [t.join(5) for t in threads]
            self.assertEqual(sorted(outcomes), ["AI", "AI", "AI"], engine)

    def test_a_fourth_simultaneous_call_still_backs_off(self):
        governor = translator._provider_governor("claude")
        for _ in range(3):
            self.assertTrue(governor.acquire(timeout=0))
        self.assertFalse(governor.acquire(timeout=0.05))

    def test_user_ceiling_limits_operations_per_window(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=3, clock=clock)
        governor.set_ceiling(2)
        for _ in range(2):
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
        self.assertFalse(governor.acquire(timeout=0))      # third inside the same minute
        clock.now += 61
        self.assertTrue(governor.acquire(timeout=0))

    def test_effective_budget_is_the_lower_of_learned_and_ceiling(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=3, clock=clock)
        governor.set_ceiling(10)
        for _ in range(4):
            governor.acquire(timeout=0)
            governor.release()
        learned = governor.note_rate_limited()
        self.assertEqual(learned, 2)
        self.assertFalse(governor.acquire(timeout=0))      # learned 2 < ceiling 10
        governor.set_ceiling(1)
        self.assertEqual(governor.ceiling, 1)

    def test_ceiling_can_be_cleared_and_garbage_is_ignored(self):
        governor = AdaptiveRequestGovernor()
        governor.set_ceiling(5)
        governor.set_ceiling(0)
        self.assertIsNone(governor.ceiling)
        for bad in (None, "x", -3, float("nan") if False else "7x"):
            governor.set_ceiling(bad)
            self.assertIsNone(governor.ceiling)

    def test_out_of_order_quota_hints_keep_the_most_conservative_count(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(clock=clock)
        governor.observe_provider_quota(3, 30.0)
        governor.observe_provider_quota(9, 30.2)           # an older, higher answer arriving late
        for _ in range(3):
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
        self.assertFalse(governor.acquire(timeout=0))      # 9 must not have overwritten 3

    def test_a_new_quota_window_replaces_the_old_hint(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(clock=clock)
        governor.observe_provider_quota(0, 5.0)
        governor.observe_provider_quota(50, 60.0)          # different reset time = a different window
        self.assertTrue(governor.acquire(timeout=0))

    def test_configure_applies_the_ceiling_to_existing_governors_and_new_ones(self):
        governor = translator._provider_governor("gemini")
        translator.configure("google", "", "", "", max_ops_per_minute=7)
        self.assertEqual(governor.ceiling, 7)
        self.assertEqual(translator._provider_governor("claude").ceiling, 7)
        translator.configure("google", "", "", "", max_ops_per_minute=0)
        self.assertIsNone(translator._provider_governor("claude").ceiling)

    def test_configure_prefetch_is_opt_in_and_runs_off_the_calling_thread(self):
        from app.ai import PROVIDERS
        provider = PROVIDERS["gemini"]
        calls = []
        thread_names = []
        done = threading.Event()

        def fake_prefetch():
            calls.append(1)
            thread_names.append(threading.current_thread().name)
            done.set()

        with mock.patch.object(provider, "prefetch", side_effect=fake_prefetch):
            translator.configure("gemini", "key", "", "")                      # default: no network
            time.sleep(0.05)
            self.assertEqual(calls, [])
            translator.configure("gemini", "key", "", "", prefetch=True)
            self.assertTrue(done.wait(2))
        self.assertEqual(thread_names, ["dct-prefetch"])
        translator.configure("google", "", "", "")

    def test_provider_ready_reflects_cooldown_and_key(self):
        from app.ai import PROVIDERS
        self.addCleanup(setattr, PROVIDERS["gemini"], "cooldown_until", 0.0)
        translator.configure("gemini", "key", "", "")
        self.assertTrue(translator.provider_ready("gemini"))
        PROVIDERS["gemini"].pause(30)
        self.assertFalse(translator.provider_ready("gemini"))
        translator.configure("google", "", "", "")
        self.assertFalse(translator.provider_ready("gemini"))
        self.assertFalse(translator.provider_ready("nonexistent"))


# --------------------------------------------------------------------------- C1/C2/C3/C5/C6/C8 (Engine)
def make_engine(*, engine_name="google", hole=None, max_wait=10.0, gemini_workers=2):
    engine = bare_engine({"translator_engine": engine_name, "incoming_target_lang": "es-ES",
                          "incoming_max_wait_seconds": max_wait, "show_hero_icons": False,
                          "skip_if_source_is_target": True, "ignore_messages": [],
                          "incoming_batch_window_ms": 0})
    engine.delivered = []
    engine.lang_votes = Counter()
    engine._record = lambda direction, match, channel, pid, detected, target, original, translated, icon=None, player_name="": {
        "original": original, "translated": translated}
    engine._show = lambda rec, overlay=True: engine.delivered.append(rec)
    engine.overlay = mock.Mock()
    engine.portraits = mock.Mock()
    engine._incoming_workers = BoundedExecutor(max_workers=3, max_pending=64, name="t-in")
    engine._gemini_batch_workers = BoundedExecutor(max_workers=gemini_workers, max_pending=64, name="t-gem")
    engine._incoming_order = OrderedResultBuffer(engine._deliver_incoming, max_hole_seconds=hole)
    engine._incoming_batcher = MicroBatcher(engine._dispatch_incoming_batch, batch_window_ms=0,
                                            max_batch=8, max_pending=64)
    return engine


def say(engine, text, player=1):
    engine.on_message(ChatMessage(text=text, player_id=player, channel="all", match_id="42"))


def delivered_texts(engine):
    return [rec["translated"] for rec in engine.delivered]


class EnginePipelineTests(unittest.TestCase):
    def tearDown(self):
        for attr in ("_incoming_workers", "_gemini_batch_workers"):
            pool = getattr(self, "engine", None) and getattr(self.engine, attr, None)
            if pool:
                pool.shutdown(wait=False)

    def test_history_order_follows_gsi_order_even_when_translations_finish_out_of_order(self):
        self.engine = engine = make_engine()
        delays = {"uno": 0.30, "dos": 0.15, "tres": 0.0}

        def slow(text, target):
            time.sleep(delays[text])
            return f"T:{text}", "ru"

        with mock.patch.object(core, "translate_chat", side_effect=slow):
            for word in ("uno", "dos", "tres"):
                say(engine, word)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 3))
        self.assertEqual(delivered_texts(engine), ["T:uno", "T:dos", "T:tres"])
        # ...while the overlay row of the fast line was completed as soon as it was ready.
        self.assertEqual(engine.overlay.complete_pending.call_count, 3)

    def test_non_gemini_engines_use_no_gather_window(self):
        self.assertEqual(make_engine(engine_name="claude")._adaptive_incoming_batch_window(), 0)
        engine = make_engine(engine_name="gemini")
        engine.cfg["incoming_batch_window_ms"] = 120
        with mock.patch.object(core, "provider_learned_operation_budget", return_value=None):
            self.assertEqual(engine._adaptive_incoming_batch_window(), 120)

    def test_exception_while_queueing_completes_the_sequence_and_later_lines_still_arrive(self):
        self.engine = engine = make_engine()
        engine.overlay.push_pending.side_effect = [RuntimeError("tk is gone"), None]
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: (f"T:{text}", "ru")):
            say(engine, "primero")
            say(engine, "segundo")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["primero", "T:segundo"])   # first shown untranslated
        self.assertEqual(engine._incoming_order.pending, 0)

    def test_dispatch_failure_completes_every_entry_with_the_original_text(self):
        self.engine = engine = make_engine()
        with mock.patch.object(Engine, "_route_incoming_batch", side_effect=KeyError("incoming_target_lang")):
            say(engine, "uno")
            say(engine, "dos")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["uno", "dos"])
        self.assertEqual(engine._incoming_batcher.pending, 0)
        self.assertEqual(engine._incoming_order.pending, 0)
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: (f"T:{text}", "ru")):
            say(engine, "tres")                                   # the pipeline is not wedged afterwards
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 3))
        self.assertEqual(delivered_texts(engine)[-1], "T:tres")

    def test_partial_dispatch_failure_only_fails_the_entries_not_yet_handed_off(self):
        self.engine = engine = make_engine()
        original_submit = engine._incoming_workers.submit
        calls = []

        def flaky_submit(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("submit exploded")
            return original_submit(*args, **kwargs)

        engine._incoming_workers.submit = flaky_submit
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: (f"T:{text}", "ru")):
            batch = [(engine._incoming_order.issue(), ChatMessage(text=word, player_id=1, channel="all",
                                                                   match_id="42"), time.monotonic())
                     for word in ("a", "b", "c")]
            engine._incoming_batcher._outstanding = 3
            engine._dispatch_incoming_batch(batch)
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 3))
        self.assertEqual(delivered_texts(engine), ["T:a", "b", "c"])
        self.assertEqual(engine._incoming_batcher.pending, 0)

    def test_overlay_failure_does_not_block_history_delivery(self):
        self.engine = engine = make_engine()
        engine.overlay.complete_pending.side_effect = RuntimeError("overlay queue broken")
        with mock.patch.object(core, "translate_chat", side_effect=lambda text, target: (f"T:{text}", "ru")):
            say(engine, "uno")
            say(engine, "dos")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["T:uno", "T:dos"])

    def test_a_hung_translation_does_not_freeze_history_forever_and_its_late_result_is_kept(self):
        self.engine = engine = make_engine(hole=0.3)
        release = threading.Event()

        def translate(text, target):
            if text == "colgado":
                release.wait(5)
            return f"T:{text}", "ru"

        with mock.patch.object(core, "translate_chat", side_effect=translate):
            say(engine, "colgado")
            say(engine, "rapido")
            self.assertTrue(wait_for(lambda: delivered_texts(engine) == ["T:rapido"], timeout=4))
            release.set()
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["T:rapido", "T:colgado"])

    def test_same_language_lines_complete_without_history_rows(self):
        self.engine = engine = make_engine()
        with mock.patch.object(core, "translate_chat", return_value=("hola", "es")):
            say(engine, "hola")
            self.assertTrue(wait_for(lambda: engine.overlay.remove_pending.call_count == 1))
        self.assertEqual(engine.delivered, [])
        self.assertEqual(engine._incoming_order.pending, 0)


class EngineGeminiRoutingTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine(engine_name="gemini")
        self.addCleanup(self.engine._incoming_workers.shutdown, False)
        self.addCleanup(self.engine._gemini_batch_workers.shutdown, False)
        patcher = mock.patch.object(core, "provider_learned_operation_budget", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ready_gemini_uses_the_batch_path_and_passes_the_deadline(self):
        engine = self.engine
        engine.cfg["incoming_batch_window_ms"] = 60
        seen = {}

        def batch(texts, target, deadline=None):
            seen["texts"], seen["deadline"] = list(texts), deadline
            return [(f"G:{t}", "ru") for t in texts]

        before = time.monotonic()
        with mock.patch.object(core, "provider_ready", return_value=True), \
                mock.patch.object(core, "translate_chat_batch", side_effect=batch), \
                mock.patch.object(core, "translate_chat") as single:
            say(engine, "uno")
            say(engine, "dos")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["G:uno", "G:dos"])
        self.assertEqual(seen["texts"], ["uno", "dos"])                 # one request for the burst
        self.assertTrue(before + 9 <= seen["deadline"] <= time.monotonic() + 10.5)
        single.assert_not_called()

    def test_second_batch_worker_keeps_later_batches_flowing_when_one_call_is_slow(self):
        engine = self.engine
        gate = threading.Event()

        def batch(texts, target, deadline=None):
            if texts == ["lento"]:
                gate.wait(5)
            return [(f"G:{t}", "ru") for t in texts]

        with mock.patch.object(core, "provider_ready", return_value=True), \
                mock.patch.object(core, "translate_chat_batch", side_effect=batch):
            say(engine, "lento")
            time.sleep(0.1)
            say(engine, "rapido")
            self.assertTrue(wait_for(lambda: engine.overlay.complete_pending.call_count == 1, timeout=3))
            self.assertEqual(delivered_texts(engine), [])               # held back to keep GSI order...
            gate.set()
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 2))
        self.assertEqual(delivered_texts(engine), ["G:lento", "G:rapido"])  # ...and then released in order

    def test_paused_gemini_translates_line_by_line_in_parallel_instead_of_the_batch_worker(self):
        engine = self.engine
        with mock.patch.object(core, "provider_ready", return_value=False), \
                mock.patch.object(core, "translate_chat_batch") as batch, \
                mock.patch.object(core, "translate_chat", side_effect=lambda t, target: (f"S:{t}", "ru")):
            say(engine, "uno")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        batch.assert_not_called()
        self.assertEqual(delivered_texts(engine), ["S:uno"])

    def test_backed_up_gemini_workers_overflow_to_google_only(self):
        engine = self.engine
        with mock.patch.object(core, "provider_ready", return_value=True), \
                mock.patch.object(type(engine._gemini_batch_workers), "backlog",
                                  new_callable=mock.PropertyMock, return_value=core.GEMINI_OVERFLOW_BACKLOG), \
                mock.patch.object(core, "translate_chat_batch") as batch, \
                mock.patch.object(core, "translate_chat") as ai_single, \
                mock.patch.object(core, "translate_chat_google_only",
                                  side_effect=lambda t, target: (f"GG:{t}", "ru")) as google:
            say(engine, "uno")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        batch.assert_not_called()
        ai_single.assert_not_called()
        google.assert_called_once()
        self.assertEqual(delivered_texts(engine), ["GG:uno"])

    def test_batch_worker_queue_full_shows_the_original_text(self):
        engine = self.engine
        engine._gemini_batch_workers.submit = lambda *a, **k: None       # pool refuses new work
        with mock.patch.object(core, "provider_ready", return_value=True):
            say(engine, "uno")
            self.assertTrue(wait_for(lambda: len(engine.delivered) == 1))
        self.assertEqual(delivered_texts(engine), ["uno"])
        self.assertEqual(engine._incoming_batcher.pending, 0)


class TranslatorBatchDeadlineTests(unittest.TestCase):
    def test_deadline_reaches_the_provider(self):
        from app.ai import PROVIDERS
        PROVIDERS["gemini"].cooldown_until = 0.0
        translator.configure("gemini", "key", "gemini-x", "")
        self.addCleanup(translator.configure, "google", "", "", "")
        translator._AI_CACHE.clear()
        seen = {}

        def fake_batch(texts, target, context=None, deadline=None):
            seen["deadline"] = deadline
            return [(f"G:{t}", "ru") for t in texts]

        with mock.patch.object(PROVIDERS["gemini"], "translate_batch", side_effect=fake_batch):
            result = translator.translate_chat_batch(["uno"], "en", deadline=123.5)
        self.assertEqual(seen["deadline"], 123.5)
        self.assertEqual(result, [("G:uno", "ru")])

    def test_google_only_helper_never_touches_the_ai_provider(self):
        with mock.patch.object(translator, "_translate_chat_google", return_value=("hola  ", "en")) as google:
            self.assertEqual(translator.translate_chat_google_only("hello", "es"), ("hola", "en"))
        google.assert_called_once_with("hello", "es")


if __name__ == "__main__":
    unittest.main()
