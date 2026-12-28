"""Tests for narrowly scoped, documented provider quota header parsing."""
from datetime import datetime, timedelta, timezone
import unittest

from app.ai.base import Provider, parse_rate_limit_quota
from app.ai.rate import AdaptiveRequestGovernor


class ProviderQuotaHeaderTests(unittest.TestCase):
    def test_openai_request_headers_parse_compact_reset_duration(self):
        parsed = parse_rate_limit_quota({
            "x-ratelimit-remaining-requests": "7",
            "x-ratelimit-reset-requests": "1m2.5s",
        }, "openai")
        self.assertEqual(parsed[0], 7)
        self.assertAlmostEqual(parsed[1], 62.5, places=1)

    def test_anthropic_request_headers_parse_rfc3339_reset(self):
        reset = (datetime.now(timezone.utc) + timedelta(seconds=45)).isoformat()
        parsed = parse_rate_limit_quota({
            "anthropic-ratelimit-requests-remaining": "3",
            "anthropic-ratelimit-requests-reset": reset,
        }, "anthropic")
        self.assertEqual(parsed[0], 3)
        self.assertGreater(parsed[1], 40)
        self.assertLessEqual(parsed[1], 45)

    def test_header_names_are_case_insensitive(self):
        parsed = parse_rate_limit_quota({
            "X-RateLimit-Remaining-Requests": "2",
            "X-RateLimit-Reset-Requests": "2s",
        }, "openai")
        self.assertEqual(parsed[0], 2)

    def test_unknown_openai_compatible_vendor_is_not_assumed_to_match(self):
        headers = {"x-ratelimit-remaining-requests": "2", "x-ratelimit-reset-requests": "2s"}
        self.assertIsNone(parse_rate_limit_quota(headers, "groq"))
        self.assertIsNone(parse_rate_limit_quota(headers, "custom"))

    def test_missing_or_invalid_headers_are_ignored(self):
        self.assertIsNone(parse_rate_limit_quota({}, "openai"))
        self.assertIsNone(parse_rate_limit_quota({
            "x-ratelimit-remaining-requests": "unknown",
            "x-ratelimit-reset-requests": "2s",
        }, "openai"))
        self.assertIsNone(parse_rate_limit_quota({
            "x-ratelimit-remaining-requests": "2",
            "x-ratelimit-reset-requests": "tomorrow",
        }, "openai"))

    def test_translator_applies_provider_quota_observation_to_governor(self):
        import app.translator as translator

        engine = "quota-header-test"
        governor = AdaptiveRequestGovernor(max_concurrent=3)
        old_governors = translator._PROVIDER_GOVERNORS
        translator._PROVIDER_GOVERNORS = {engine: governor}

        class FakeProvider:
            label = "Fake official provider"

            def __init__(self):
                self.observation = None

            def take_quota_observation(self):
                value, self.observation = self.observation, None
                return value

        provider = FakeProvider()
        try:
            def operation():
                provider.observation = (2, 60.0)
                return "translated"

            self.assertEqual(translator._call_provider(engine, provider, operation), "translated")
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
            self.assertTrue(governor.acquire(timeout=0))
            governor.release()
            self.assertFalse(governor.acquire(timeout=0))
        finally:
            translator._PROVIDER_GOVERNORS = old_governors

    def test_provider_captures_and_consumes_one_quota_observation(self):
        provider = Provider()
        provider.capture_rate_limit_headers({
            "x-ratelimit-remaining-requests": "4",
            "x-ratelimit-reset-requests": "10s",
        }, "openai")
        observation = provider.take_quota_observation()
        self.assertEqual(observation[0], 4)
        self.assertAlmostEqual(observation[1], 10.0)
        self.assertIsNone(provider.take_quota_observation())


if __name__ == "__main__":
    unittest.main()
