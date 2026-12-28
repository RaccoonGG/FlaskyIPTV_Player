"""Authentication and hardening of the local GSI receiver (review items S1-S3, B5)."""
import http.client
import json
import unittest
from unittest import mock

from app import gsi
from app.gsi import (GSIServer, MAX_EVENTS_PER_PAYLOAD, MAX_RECOVERED_EVENTS, _LoopbackHTTPServer,
                     _recover_malformed_payload)

TOKEN = "t0ken_ABCDEFGHIJKLMNOPQRSTUVWX-1234"


def chat(text, game_time=10, player_id=2, channel_type=11):
    return {"event_type": "chat_message", "game_time": game_time, "player_id": player_id,
            "channel_type": channel_type, "message": text}


class AuthenticatedReceiverTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.server = GSIServer(0, self.messages.append, token=TOKEN)
        self.server.start()
        self.port = self.server.bound_port

    def tearDown(self):
        self.server.stop()

    def post(self, body, headers=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            # putrequest/putheader so the tests control Host exactly.
            connection.putrequest("POST", "/", skip_host=True, skip_accept_encoding=True)
            merged = {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json",
                      "Content-Length": str(len(raw)), **(headers or {})}
            for key, value in merged.items():
                if value is not None:
                    connection.putheader(key, value)
            connection.endheaders(raw)
            response = connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def authed(self, payload):
        return {**payload, "auth": {"token": TOKEN}}

    def prime(self):
        self.assertEqual(self.post(self.authed({"provider": {"name": "Dota 2"}, "map": {"matchid": "1"}, "events": []})), 200)

    # ---- the S1 probe: browser-style forged POST ----
    def test_forged_post_without_token_is_rejected_and_never_delivered(self):
        self.prime()
        forged = {"provider": {"name": "Dota 2"}, "map": {"matchid": "1"}, "events": [chat("FAKE from browser")]}
        self.assertEqual(self.post(forged, {"Content-Type": "text/plain", "Host": "evil.example"}), 403)
        self.assertEqual(self.post(forged), 401)
        self.assertEqual(self.messages, [])

    def test_wrong_and_malformed_tokens_are_rejected(self):
        self.prime()
        base = {"provider": {"name": "Dota 2"}, "map": {"matchid": "1"}, "events": [chat("nope")]}
        for auth in ({"token": "wrong"}, {"token": 5}, {"token": None}, {}, "string", None,
                     {"token": TOKEN + "x"}, {"token": TOKEN[:-1]}, {"token": "x" * 10_000}):
            self.assertEqual(self.post({**base, "auth": auth}), 401, auth)
        self.assertEqual(self.messages, [])

    def test_valid_token_is_delivered(self):
        self.prime()
        payload = self.authed({"provider": {"name": "Dota 2"}, "map": {"matchid": "1"}, "events": [chat("hola", 11)]})
        self.assertEqual(self.post(payload), 200)
        self.assertEqual([m.text for m in self.messages], ["hola"])

    def test_requests_carrying_an_origin_header_are_refused_even_with_a_valid_token(self):
        payload = self.authed({"map": {"matchid": "1"}, "events": []})
        for origin in ("https://evil.example", "null", "http://127.0.0.1"):
            self.assertEqual(self.post(payload, {"Origin": origin}), 403, origin)

    def test_foreign_host_header_is_refused_dns_rebinding(self):
        payload = self.authed({"map": {"matchid": "1"}, "events": []})
        for host in ("evil.example", f"evil.example:{self.port}", f"127.0.0.1.evil.example:{self.port}",
                     "127.0.0.1:1"):
            self.assertEqual(self.post(payload, {"Host": host}), 403, host)
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            self.assertEqual(self.post(payload, {"Host": host}), 200, host)

    def test_rejected_payloads_do_not_count_as_a_connection_or_reach_the_engine(self):
        before = self.server.last_payload_time
        self.post({"map": {"matchid": "9"}, "events": []})
        self.assertEqual(self.server.last_payload_time, before)
        self.assertEqual(self.server.match_id, "")
        self.assertEqual(self.server.rejected_auth, 1)

    def test_auth_mismatch_flag_tells_the_ui_dota_has_an_old_cfg(self):
        self.assertFalse(self.server.auth_mismatch)
        self.post({"map": {"matchid": "1"}, "events": []})  # Dota with an old cfg: no token
        self.assertTrue(self.server.auth_mismatch)
        self.prime()  # after Dota restarts with the new cfg
        self.assertFalse(self.server.auth_mismatch)

    # ---- S3: the malformed-body recovery path must not bypass authentication ----
    def malformed(self, with_token):
        auth = f'"auth":{{"token":"{TOKEN}"}},' if with_token else ""
        return (('{"provider":{"name":"Dota 2"},' + auth + '"events":[ '
                 '{"game_time":9,"event_type":"chat_message","player_id":4,'
                 '"channel_type":12,"message":"recovered line"}, broken ]}').encode("utf-8"))

    def test_recovery_path_requires_the_token_too(self):
        self.prime()
        self.assertEqual(self.post(self.malformed(with_token=False)), 401)
        self.assertEqual(self.messages, [])
        self.assertEqual(self.post(self.malformed(with_token=True)), 200)
        self.assertEqual([m.text for m in self.messages], ["recovered line"])

    def test_recovery_extracts_token_and_caps_event_count(self):
        events = ",".join(
            f'{{"game_time":{i},"event_type":"chat_message","player_id":1,"channel_type":11,"message":"m{i}"}}'
            for i in range(MAX_RECOVERED_EVENTS + 40))
        raw = '{"provider":{"name":"Dota 2"},"auth":{"token":"abc"},"events":[' + events + ", broken"
        payload = _recover_malformed_payload(raw)
        self.assertEqual(len(payload["events"]), MAX_RECOVERED_EVENTS)
        self.assertEqual(payload["auth"], {"token": "abc"})
        self.assertNotIn("auth", _recover_malformed_payload(raw.replace('"auth":{"token":"abc"},', "")))

    # ---- caps ----
    def test_event_count_per_payload_is_capped(self):
        server = GSIServer(0, self.messages.append)
        server.handle({"map": {"matchid": "1"}, "events": []})
        events = [chat(f"line {i}", game_time=i) for i in range(MAX_EVENTS_PER_PAYLOAD + 50)]
        self.assertEqual(server.handle({"map": {"matchid": "1"}, "events": events}), MAX_EVENTS_PER_PAYLOAD)


class UnauthenticatedModeTests(unittest.TestCase):
    """Offline replay and unit tests construct the server without a token."""

    def test_empty_token_disables_authentication(self):
        server = GSIServer(0, lambda _m: None)
        self.assertTrue(server.token_valid({}))
        self.assertTrue(server.token_valid({"auth": {"token": "anything"}}))


class PortOwnershipTests(unittest.TestCase):
    def test_listener_does_not_share_ports_and_has_a_real_backlog(self):
        # B5: request_queue_size must be a class attribute (listen() runs in __init__).
        self.assertEqual(_LoopbackHTTPServer.request_queue_size, 16)
        # S2: HTTPServer enables SO_REUSEADDR, which on Windows allows port sharing.
        self.assertFalse(_LoopbackHTTPServer.allow_reuse_address)
        self.assertTrue(_LoopbackHTTPServer.daemon_threads)

    def test_second_receiver_cannot_take_a_port_that_is_in_use(self):
        first = GSIServer(0, lambda _m: None)
        first.start()
        try:
            second = GSIServer(first.bound_port, lambda _m: None)
            with mock.patch.object(gsi.time, "sleep"):
                with self.assertRaises(OSError):
                    second.start()
        finally:
            first.stop()

    def test_port_can_be_reused_after_the_first_receiver_stops(self):
        first = GSIServer(0, lambda _m: None)
        first.start()
        port = first.bound_port
        first.stop()
        again = GSIServer(port, lambda _m: None)
        try:
            with mock.patch.object(gsi.time, "sleep"):
                again.start()
            self.assertEqual(again.bound_port, port)
        finally:
            again.stop()

    def test_exclusive_flag_is_requested_only_where_windows_offers_it(self):
        with mock.patch.object(gsi.socket, "SO_EXCLUSIVEADDRUSE", 0x0F, create=True):
            server = _LoopbackHTTPServer.__new__(_LoopbackHTTPServer)
            server.exclusive = True
            server.socket = mock.Mock()
            with mock.patch.object(gsi.ThreadingHTTPServer, "server_bind"):
                server.server_bind()
            server.socket.setsockopt.assert_called_once_with(gsi.socket.SOL_SOCKET, 0x0F, 1)


if __name__ == "__main__":
    unittest.main()
