import unittest

from app.ai.rate import AdaptiveRequestGovernor


class FakeClock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class AdaptiveRequestGovernorTests(unittest.TestCase):
    def test_no_provider_quota_is_guessed_before_real_rate_limit(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=2, clock=clock)
        self.assertIsNone(governor.learned_budget)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        self.assertEqual(governor.calls_last_window, 1)
        self.assertIsNone(governor.learned_budget)

    def test_rate_limit_halves_observed_rolling_call_rate(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=3, clock=clock)
        for _ in range(5):
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
        self.assertEqual(governor.note_rate_limited(), 3)
        self.assertEqual(governor.learned_budget, 3)

    def test_rate_budget_applies_backpressure_and_releases_worker_slot(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        governor.note_rate_limited()  # one observed call -> one call/minute
        self.assertFalse(governor.acquire(timeout=0))
        clock.advance(60.1)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()

    def test_budget_recovers_slowly_after_a_clean_minute(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        for _ in range(4):
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
        governor.note_rate_limited()
        initial = governor.learned_budget
        clock.advance(60.1)
        governor.note_success()
        self.assertEqual(governor.learned_budget, initial + 1)

    def test_provider_quota_remaining_is_consumed_until_reset(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        governor.observe_provider_quota(2, 60)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        self.assertFalse(governor.acquire(timeout=0))
        clock.advance(60.1)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()

    def test_zero_provider_quota_waits_for_reset_without_hanging(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        governor.observe_provider_quota(0, 5)
        self.assertFalse(governor.acquire(timeout=0))
        clock.advance(5.1)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()

    def test_invalid_provider_quota_observation_is_ignored(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        governor.observe_provider_quota(-1, 60)
        governor.observe_provider_quota(5, float("nan"))
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()

    def test_failed_acquire_does_not_leak_concurrency_slot(self):
        clock = FakeClock()
        governor = AdaptiveRequestGovernor(max_concurrent=1, clock=clock)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()
        governor.note_rate_limited()
        self.assertFalse(governor.acquire(timeout=0))
        clock.advance(60.1)
        self.assertTrue(governor.acquire(timeout=0))
        governor.release()


if __name__ == "__main__":
    unittest.main()
