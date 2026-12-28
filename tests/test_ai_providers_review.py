"""Provider fixes from the review against the vendors' current documentation (2026-11-27)."""
import base64
import hashlib
import json
import sys
import threading
import time
import types
import unittest
from unittest import mock

import requests

try:
    import anthropic
except ModuleNotFoundError:  # the sandbox may not have the SDK; CI installs it
    anthropic = types.ModuleType("anthropic")
    anthropic.Anthropic = object
    sys.modules["anthropic"] = anthropic

from app.ai import chatgpt_plan, jwtcheck  # noqa: E402
from app.ai.base import Provider  # noqa: E402
from app.ai.gemini import Gemini  # noqa: E402
from app.ai.openai_compat import PRESETS, OpenAICompat  # noqa: E402
from app.ai.prompt import AIError  # noqa: E402

# ---- a throwaway 2048-bit RSA key, used only to sign test tokens at run time -------------------------------
TEST_N = int("c90894f47f5bf3fdc0ab6d4afe7388354f594a0a97bf5f387df6b9a0ad2b6f901fa38c646dde661543d6ba66b5da3088c3a66b048d86d3fec78914a86df7e31c151f1fde740fcadb993cc3aea349f6d2af35741752e0a46babcaf26b5dd688c3d93a24a7e3aac56fdc45c9146afab5c5e0ae67e72c3799481e57376c48fdc62d06b7fa1df84c4236a53d9512a5531d81ee7f3d05d4c98cf8e473596c70fb247a20959d967c9ab895097b07b5d80439e20f96e2c4f41f45da069eec84e34a07f369db6624ab9412a83260e02cb7ee904dc23e83f0f8d8459bfa69f10e77311539a31fb77adafed3d9dbb9bf9b872e43d08e440103043cdc220d69c581a9a60f4b", 16)
TEST_D = int("3a71103c73b9db986d2668c3606d5daf81bdc7548500d141aefcc6c1fb15a17d1875871ebb01e8534e416236f1aed86529db7b48fb8bb29d628c6b40fb9710a2dd510b06b45ed2ee3c01fa310eaf35ddd1a98c722b59baf2c222618eecdcad2da23cd0e32dc03b5d657fb411077892d74f95e406c447f57b8db6751a39adecaa2d8c5c57a9b4eb61a06b9c89468a35c066664cbae0d93c5cd059484220b427f0108a3aa3638d84f854268132fac80ce1cf9ae9a783275c95ecdc80ee85600abe7635c5a4fe580322f3a36099f36baee92b2f8de416d7acf19f6be0ac33fd0df03f6b64a752975098800abf94ce3f18be312e6af672395f4f02bf315356c840e1", 16)
OTHER_N = TEST_N ^ (1 << 100)  # a different modulus, same size: signatures cannot verify against it
SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
ISSUER, AUD, NONCE = "https://auth.openai.com", "oaiapp_test", "nonce-123"
NOW = 1_800_000_000


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign(claims: dict, *, kid="k1", alg="RS256", d=TEST_D, n=TEST_N) -> str:
    head = b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    body = b64(json.dumps(claims).encode())
    size = (n.bit_length() + 7) // 8
    tail = b"\x00" + SHA256_INFO + hashlib.sha256(f"{head}.{body}".encode()).digest()
    block = b"\x00\x01" + b"\xff" * (size - len(tail) - 2) + tail
    signature = pow(int.from_bytes(block, "big"), d, n).to_bytes(size, "big")
    return f"{head}.{body}.{b64(signature)}"


JWKS = {"keys": [{"kty": "RSA", "kid": "k1", "use": "sig", "alg": "RS256",
                  "n": b64(TEST_N.to_bytes(256, "big")), "e": b64((65537).to_bytes(3, "big"))}]}
CLAIMS = {"iss": ISSUER, "aud": [AUD], "sub": "user-1", "nonce": NONCE, "iat": NOW - 10, "exp": NOW + 3600,
          "email": "a@example.com"}


def verify(token, **overrides):
    args = dict(issuer=ISSUER, audience=AUD, nonce=NONCE, now=NOW)
    args.update(overrides)
    return jwtcheck.verify_id_token(token, JWKS, **args)


class IdTokenVerificationTests(unittest.TestCase):
    def test_a_valid_token_is_accepted(self):
        self.assertEqual(verify(sign(CLAIMS))["sub"], "user-1")
        self.assertEqual(verify(sign({**CLAIMS, "aud": AUD}))["sub"], "user-1")      # string audience

    def test_signature_is_checked(self):
        token = sign(CLAIMS)
        head, body, signature = token.split(".")
        forged_body = b64(json.dumps({**CLAIMS, "sub": "attacker"}).encode())
        for bad in (f"{head}.{forged_body}.{signature}",                              # altered payload
                    sign(CLAIMS, d=TEST_D ^ 1),                                       # signed with another key
                    f"{head}.{body}.{b64(b'x' * 256)}",                               # garbage signature
                    f"{head}.{body}.{b64(b'x' * 10)}",                                # wrong length
                    f"{head}.{body}."):                                               # empty signature
            with self.assertRaises(jwtcheck.InvalidToken, msg=bad[:40]):
                verify(bad)

    def test_algorithm_confusion_and_unknown_keys_are_rejected(self):
        for alg in ("none", "HS256", "RS512", "ES256"):
            with self.assertRaises(jwtcheck.InvalidToken, msg=alg):
                verify(sign(CLAIMS, alg=alg))
        with self.assertRaises(jwtcheck.InvalidToken):
            verify(sign(CLAIMS, kid="unknown"))
        with self.assertRaises(jwtcheck.InvalidToken):
            jwtcheck.verify_id_token(sign(CLAIMS), {"keys": []}, issuer=ISSUER, audience=AUD, now=NOW)
        for junk in ("", "a.b", "a.b.c.d", "....", "x" * 20000, None, 5):
            with self.assertRaises(jwtcheck.InvalidToken, msg=str(junk)[:20]):
                verify(junk)

    def test_weak_or_malformed_keys_are_refused(self):
        short = {"keys": [{**JWKS["keys"][0], "n": b64((2 ** 1024 + 1).to_bytes(129, "big"))}]}
        with self.assertRaises(jwtcheck.InvalidToken):
            jwtcheck.verify_id_token(sign(CLAIMS), short, issuer=ISSUER, audience=AUD, now=NOW)
        even = {"keys": [{**JWKS["keys"][0], "e": b64((65536).to_bytes(3, "big"))}]}
        with self.assertRaises(jwtcheck.InvalidToken):
            jwtcheck.verify_id_token(sign(CLAIMS), even, issuer=ISSUER, audience=AUD, now=NOW)

    def test_claims_are_checked(self):
        cases = {
            "issuer": {**CLAIMS, "iss": "https://evil.example"},
            "audience": {**CLAIMS, "aud": "someone-else"},
            "audience list": {**CLAIMS, "aud": ["a", "b"]},
            "nonce": {**CLAIMS, "nonce": "other"},
            "missing nonce": {k: v for k, v in CLAIMS.items() if k != "nonce"},
            "expired": {**CLAIMS, "exp": NOW - 3600},
            "missing exp": {k: v for k, v in CLAIMS.items() if k != "exp"},
            "string exp": {**CLAIMS, "exp": "9999999999"},
            "bool exp": {**CLAIMS, "exp": True},
            "future iat": {**CLAIMS, "iat": NOW + 3600},
            "future nbf": {**CLAIMS, "nbf": NOW + 3600},
        }
        for name, claims in cases.items():
            with self.assertRaises(jwtcheck.InvalidToken, msg=name):
                verify(sign(claims))

    def test_small_clock_skew_is_tolerated(self):
        self.assertTrue(verify(sign({**CLAIMS, "exp": NOW - 30})))
        self.assertTrue(verify(sign({**CLAIMS, "iat": NOW + 30})))

    def test_nonce_is_optional_only_when_not_requested(self):
        token = sign({k: v for k, v in CLAIMS.items() if k != "nonce"})
        self.assertTrue(verify(token, nonce=None))


class FakeLoopback:
    """Stands in for the browser round trip: reflects state/nonce back like OpenAI would."""
    last = None

    def __init__(self, path, ports=(0,), host_name="127.0.0.1"):
        self.redirect_uri = f"http://127.0.0.1:1455{path}"
        self.url = ""
        FakeLoopback.last = self

    def open(self, url):
        self.url = url

    def wait(self, cancel=None, timeout=300):
        from urllib.parse import parse_qs, urlsplit
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.url).query).items()}
        FakeLoopback.query = query
        return {"code": "auth-code", "state": query["state"], "client_id": "oaiapp_test"}


class ChatGptLoginTests(unittest.TestCase):
    def run_login(self, id_token_for, jwks=JWKS, scope="openid chatgpt.tokens.use.direct offline_access"):
        def token_response(*args, **kwargs):
            query = FakeLoopback.query
            response = mock.Mock(status_code=200)
            response.json.return_value = {"access_token": "at", "refresh_token": "rt", "expires_in": 3600,
                                          "scope": scope, "id_token": id_token_for(query["nonce"])}
            return response

        with mock.patch.object(chatgpt_plan, "LoopbackLogin", FakeLoopback), \
                mock.patch.object(chatgpt_plan.requests, "post", side_effect=token_response), \
                mock.patch.object(chatgpt_plan, "_fetch_jwks", return_value=jwks), \
                mock.patch.object(jwtcheck.time, "time", return_value=NOW):
            return chatgpt_plan.login("urn:uuid:test")

    def test_signed_token_with_matching_nonce_logs_in_and_authorization_follows_the_docs(self):
        creds = self.run_login(lambda nonce: sign({**CLAIMS, "nonce": nonce}))
        self.assertEqual(creds["client_id"], "oaiapp_test")
        self.assertEqual(creds["email"], "a@example.com")
        query = FakeLoopback.query
        self.assertEqual(query["client_id"], "dynamic_agent_client")
        self.assertEqual(query["ext_agent_host_id"], "urn:uuid:test")
        self.assertEqual(query["resource"], "https://api.openai.com/v1")
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertEqual(query["agent_name_hint"], chatgpt_plan.APP_NAME)
        self.assertEqual(set(query["scope"].split()),
                         {"openid", "profile", "email", "offline_access", "resource.invoke",
                          "chatgpt.tokens.use.direct"})
        self.assertTrue(FakeLoopback.last.redirect_uri.startswith("http://127.0.0.1:"))  # not localhost

    def test_forged_unsigned_or_wrong_key_tokens_are_refused(self):
        forged = lambda nonce: sign({**CLAIMS, "nonce": nonce}, d=TEST_D ^ 1)          # noqa: E731
        alg_none = lambda nonce: sign({**CLAIMS, "nonce": nonce}, alg="none")           # noqa: E731
        for factory in (forged, alg_none):
            with self.assertRaises(AIError) as ctx:
                self.run_login(factory)
            self.assertIn("identity token", str(ctx.exception))

    def test_expired_wrong_nonce_and_missing_scope_are_refused(self):
        with self.assertRaises(AIError):
            self.run_login(lambda nonce: sign({**CLAIMS, "nonce": nonce, "exp": NOW - 9999}))
        with self.assertRaises(AIError):
            self.run_login(lambda nonce: sign({**CLAIMS, "nonce": "replayed"}))
        with self.assertRaises(AIError) as ctx:
            self.run_login(lambda nonce: sign({**CLAIMS, "nonce": nonce}), scope="openid")
        self.assertIn("plan", str(ctx.exception).lower())

    def test_unreachable_key_set_fails_closed(self):
        with mock.patch.object(chatgpt_plan.requests, "get", side_effect=requests.ConnectionError("down")):
            with self.assertRaises(AIError) as ctx:
                chatgpt_plan._verified_id_claims(sign(CLAIMS), AUD, NONCE)
        self.assertIn("signing keys", str(ctx.exception))

    def test_jwks_location_comes_from_discovery_but_stays_on_the_issuer(self):
        calls = []

        def get(url, timeout=0):
            calls.append(url)
            response = mock.Mock()
            response.raise_for_status = lambda: None
            if url.endswith("openid-configuration"):
                response.json.return_value = {"jwks_uri": "https://evil.example/keys"}
            else:
                response.json.return_value = JWKS
            return response

        with mock.patch.object(chatgpt_plan.requests, "get", side_effect=get):
            self.assertEqual(chatgpt_plan._fetch_jwks(), JWKS)
        self.assertEqual(calls[-1], "https://auth.openai.com/.well-known/jwks.json")


class ChatGptErrorHandlingTests(unittest.TestCase):
    def provider(self):
        provider = chatgpt_plan.ChatGPTPlan()
        provider.creds = {"access_token": "at", "expires_at": time.time() + 3600, "refresh_token": "rt"}
        return provider

    def test_plan_usage_limit_pauses_but_does_not_teach_the_request_governor(self):
        provider = self.provider()
        with self.assertRaises(AIError) as ctx:
            provider._raise_code("subscription_sharing_usage_limit_exceeded", 429)
        self.assertFalse(ctx.exception.rate_limited)
        self.assertFalse(provider.available)
        self.assertIn("chatgpt.com/settings/usage", str(ctx.exception))

    def test_plain_429_is_a_real_rate_limit(self):
        provider = self.provider()
        with self.assertRaises(AIError) as ctx:
            provider._raise_code("", 429)
        self.assertTrue(ctx.exception.rate_limited)

    def test_documented_error_codes_have_distinct_recovery(self):
        for code, status in (("subscription_sharing_user_not_eligible", 403),
                             ("subscription_sharing_usage_unavailable", 503),
                             ("subscription_sharing_invalid_user", 401),
                             ("subscription_sharing_route_not_supported", 403)):
            provider = self.provider()
            with self.assertRaises(AIError):
                provider._raise_code(code, status)
            self.assertFalse(provider.available, code)

    def test_request_body_obeys_the_documented_responses_contract(self):
        provider = self.provider()
        provider._chosen = "gpt-test-mini"
        captured = {}

        def post(url, headers=None, data=None, stream=None, timeout=None):
            captured.update(url=url, body=json.loads(data), timeout=timeout)
            response = mock.Mock(status_code=200)
            response.iter_lines.return_value = iter([
                'data: {"type":"response.output_text.delta","delta":"{\\"source_language\\":\\"ru\\",\\"translation\\":\\"hi\\"}"}',
                'data: {"type":"response.completed"}'])
            return response

        with mock.patch.object(provider._session, "post", side_effect=post):
            self.assertEqual(provider.translate("привет", "en"), ("hi", "ru"))
        body = captured["body"]
        self.assertEqual(captured["url"], "https://api.openai.com/v1/responses")
        self.assertIs(body["store"], False)
        self.assertIs(body["stream"], True)
        self.assertIn("instructions", body)
        self.assertFalse([item for item in body["input"] if item.get("role") == "system"])
        for forbidden in ("background", "conversation", "max_output_tokens", "max_tool_calls", "metadata",
                          "moderation", "prompt", "prompt_cache_retention", "safety_identifier", "temperature",
                          "top_logprobs", "top_p", "truncation", "user", "previous_response_id"):
            self.assertNotIn(forbidden, body)
        self.assertLessEqual(sum(captured["timeout"]), 15)


class DeepSeekAndGroqTests(unittest.TestCase):
    def listing(self, ids):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"data": [{"id": i} for i in ids]}
        return response

    def test_deepseek_preset_follows_the_current_documentation(self):
        preset = PRESETS["deepseek"]
        self.assertEqual(preset["base"], "https://api.deepseek.com")
        self.assertEqual(preset["hint"], "deepseek-flash")
        self.assertEqual(preset["extra"], {"thinking": {"type": "disabled"}})

    def test_retired_deepseek_names_are_never_preferred(self):
        provider = OpenAICompat("deepseek")
        provider.configure("key", "", "")
        with mock.patch.object(provider._session, "get",
                               return_value=self.listing(["deepseek-chat", "deepseek-reasoner", "deepseek-v4-pro",
                                                          "deepseek-flash"])):
            self.assertEqual(provider.resolved_model(), "deepseek-flash")
        other = OpenAICompat("deepseek")
        other.configure("key", "", "")
        with mock.patch.object(other._session, "get",
                               return_value=self.listing(["deepseek-chat", "deepseek-v4-flash", "deepseek-v4-pro"])):
            self.assertEqual(other.resolved_model(), "deepseek-v4-flash")
        fallback = OpenAICompat("deepseek")
        fallback.configure("key", "", "")
        with mock.patch.object(fallback._session, "get", return_value=self.listing(["something-else"])):
            self.assertEqual(fallback.resolved_model(), "deepseek-flash")

    def chat_reply(self, status=200, text=""):
        response = mock.Mock(status_code=status, text=text, headers={})
        response.json.return_value = {"choices": [{"message": {
            "content": '{"source_language":"ru","translation":"hello"}'}}]}
        return response

    def test_deepseek_requests_switch_thinking_off_and_ask_for_json(self):
        provider = OpenAICompat("deepseek")
        provider.configure("key", "deepseek-flash", "")
        with mock.patch.object(provider._session, "post", return_value=self.chat_reply()) as post:
            self.assertEqual(provider.translate("привет", "en"), ("hello", "ru"))
        body = json.loads(post.call_args.kwargs["data"])
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertNotIn("reasoning_effort", body)
        self.assertIn("JSON", body["messages"][0]["content"])      # DeepSeek JSON mode requires the word
        self.assertTrue(post.call_args.args[0].startswith("https://api.deepseek.com/chat/completions"))

    def test_a_rejected_extra_field_is_dropped_and_remembered(self):
        provider = OpenAICompat("deepseek")
        provider.configure("key", "deepseek-flash", "")
        replies = [self.chat_reply(400, '{"error":{"message":"unknown field thinking"}}'), self.chat_reply(),
                   self.chat_reply()]
        with mock.patch.object(provider._session, "post", side_effect=replies) as post:
            provider.translate("x", "en")
            provider.translate("y", "en")
        first, second, third = (json.loads(c.kwargs["data"]) for c in post.call_args_list)
        self.assertIn("thinking", first)
        self.assertNotIn("thinking", second)
        self.assertNotIn("thinking", third)

    def test_payment_required_pauses_the_provider(self):
        provider = OpenAICompat("deepseek")
        provider.configure("key", "deepseek-flash", "")
        with mock.patch.object(provider._session, "post", return_value=self.chat_reply(402, "balance")):
            with self.assertRaises(AIError):
                provider.translate("x", "en")
        self.assertFalse(provider.available)

    def test_groq_prefers_gpt_oss_and_ignores_shut_down_models(self):
        provider = OpenAICompat("groq")
        provider.configure("key", "", "")
        with mock.patch.object(provider._session, "get", return_value=self.listing(
                ["llama-3.3-70b-versatile", "openai/gpt-oss-20b", "openai/gpt-oss-120b"])):
            self.assertEqual(provider.resolved_model(), "openai/gpt-oss-120b")
        other = OpenAICompat("groq")
        other.configure("key", "", "")
        with mock.patch.object(other._session, "get", return_value=self.listing(
                ["llama-3.3-70b-versatile", "openai/gpt-oss-20b"])):
            self.assertEqual(other.resolved_model(), "openai/gpt-oss-20b")
        self.assertFalse(any("llama-3" in pattern for pattern in PRESETS["groq"]["prefer"]))

    def test_groq_gpt_oss_gets_low_reasoning_effort(self):
        provider = OpenAICompat("groq")
        provider.configure("key", "openai/gpt-oss-120b", "")
        with mock.patch.object(provider._session, "post", return_value=self.chat_reply()) as post:
            provider.translate("x", "en")
        self.assertEqual(json.loads(post.call_args.kwargs["data"])["reasoning_effort"], "low")


class TransportFailurePolicyTests(unittest.TestCase):
    """One lost call must not switch a provider off for 30 s (it used to, for every provider)."""

    def check(self, provider, fail, succeed):
        with fail():
            with self.assertRaises(AIError):
                provider.translate("x", "en")
        self.assertTrue(provider.available)                    # first failure: tolerated
        with succeed():
            provider.translate("x", "en")
        self.assertEqual(provider._transport_failures, 0)      # a success resets the streak
        for _ in range(2):
            with fail():
                with self.assertRaises(AIError):
                    provider.translate("x", "en")
        self.assertFalse(provider.available)                   # two in a row: pause

    def test_openai_compatible(self):
        provider = OpenAICompat("groq")
        provider.configure("key", "openai/gpt-oss-120b", "")
        ok = mock.Mock(status_code=200, headers={}, text="")
        ok.json.return_value = {"choices": [{"message": {"content": '{"source_language":"ru","translation":"a"}'}}]}
        self.check(provider,
                   lambda: mock.patch.object(provider._session, "post", side_effect=requests.ReadTimeout("x")),
                   lambda: mock.patch.object(provider._session, "post", return_value=ok))

    def test_base_provider_policy_directly(self):
        provider = Provider()
        self.assertFalse(provider.transport_failed())
        provider.transport_ok()
        self.assertFalse(provider.transport_failed())
        self.assertTrue(provider.transport_failed())
        self.assertFalse(provider.available) if provider.needs_key and provider.key else None
        self.assertGreater(provider.cooldown_until, time.time())

    @unittest.skipUnless(hasattr(anthropic, "Timeout"), "needs the real anthropic SDK")
    def test_claude_connection_errors_use_the_policy_and_the_client_fails_fast(self):
        from app.ai.claude import Claude
        provider = Claude()
        provider.configure("key", "", "")
        client = provider._get_client()
        self.assertLessEqual(client.timeout.read, 10)
        self.assertLessEqual(client.timeout.connect, 3)
        raw = mock.Mock()
        raw.with_raw_response.create.side_effect = anthropic.APIConnectionError(request=mock.Mock())
        fake_client = mock.Mock(messages=raw, beta=mock.Mock(messages=raw))
        with mock.patch.object(provider, "_get_client", return_value=fake_client):
            for _ in range(2):
                self.assertTrue(provider.available)
                with self.assertRaises(AIError):
                    provider.translate("x", "en")
        self.assertFalse(provider.available)


class GeminiReviewTests(unittest.TestCase):
    def provider(self, model):
        provider = Gemini()
        provider.configure("key", model, "")
        return provider

    def response(self, status=200, text=""):
        response = mock.Mock(status_code=status, text=text, headers={})
        response.json.return_value = {"candidates": [{"content": {"parts": [{"text":
            '{"source_language":"ru","translation":"hi"}'}]}}]}
        return response

    def test_thinking_is_kept_minimal_for_the_model_families_that_think_by_default(self):
        self.assertEqual(Gemini._thinking_config("gemini-2.5-flash"), {"thinkingBudget": 0})
        self.assertEqual(Gemini._thinking_config("gemini-2.5-flash-lite"), {"thinkingBudget": 0})
        self.assertEqual(Gemini._thinking_config("gemini-3.5-flash-lite"), {"thinkingLevel": "MINIMAL"})
        self.assertEqual(Gemini._thinking_config("gemini-3-flash-preview"), {"thinkingLevel": "MINIMAL"})
        self.assertIsNone(Gemini._thinking_config("gemini-2.5-pro"))      # cannot disable thinking
        self.assertIsNone(Gemini._thinking_config("gemini-3-pro"))        # HIGH/LOW only
        self.assertIsNone(Gemini._thinking_config("something-else"))

    def test_request_carries_the_thinking_config(self):
        provider = self.provider("gemini-2.5-flash")
        with mock.patch.object(provider._session, "post", return_value=self.response()) as post:
            provider.translate("привет", "en")
        config = json.loads(post.call_args.kwargs["data"])["generationConfig"]
        self.assertEqual(config["thinkingConfig"], {"thinkingBudget": 0})
        self.assertNotIn("thinkingLevel", config["thinkingConfig"])         # never both: the API errors

    def test_model_that_rejects_thinking_config_is_retried_once_without_it_and_remembered(self):
        provider = self.provider("gemini-3.5-flash")
        bad = self.response(400, '{"error":{"message":"thinking_level is not supported for this model"}}')
        with mock.patch.object(provider._session, "post", side_effect=[bad, self.response(), self.response()]) as post:
            provider.translate("x", "en")
            provider.translate("y", "en")
        bodies = [json.loads(c.kwargs["data"])["generationConfig"] for c in post.call_args_list]
        self.assertIn("thinkingConfig", bodies[0])
        self.assertNotIn("thinkingConfig", bodies[1])
        self.assertNotIn("thinkingConfig", bodies[2])

    def test_rejected_api_key_pauses_instead_of_hammering_the_endpoint(self):
        for status, text in ((401, ""), (403, ""), (400, '{"error":{"status":"INVALID_ARGUMENT","details":'
                                                            '[{"reason":"API_KEY_INVALID"}]}}')):
            provider = self.provider("gemini-2.5-flash")
            with mock.patch.object(provider._session, "post", return_value=self.response(status, text)):
                with self.assertRaises(AIError):
                    provider.translate("x", "en")
            self.assertFalse(provider.available, status)

    def test_other_400_errors_do_not_pause_and_forget_the_auto_chosen_model(self):
        provider = Gemini()
        provider.configure("key", "", "")
        provider._chosen["key"] = "gemini-gone"
        with mock.patch.object(provider, "resolved_model", return_value="gemini-gone"), \
                mock.patch.object(provider._session, "post", return_value=self.response(400, "model not found")):
            with self.assertRaises(AIError):
                provider.translate("x", "en")
        self.assertTrue(provider.available)
        self.assertNotIn("key", provider._chosen)


if __name__ == "__main__":
    unittest.main()
