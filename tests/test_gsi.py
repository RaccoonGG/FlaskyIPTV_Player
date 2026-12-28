import http.client
import json
import unittest
import urllib.error
import urllib.request

from app.gsi import (GSIServer, MAX_PAYLOAD_BYTES, _event_time, _parse_event,
                     _read_gsi_roster, _recover_malformed_payload)


def event(text, game_time=10, player_id=2, channel_type=11):
    return {
        "event_type": "chat_message",
        "game_time": game_time,
        "player_id": player_id,
        "channel_type": channel_type,
        "message": text,
    }


class FakeClock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


class ParseEventTests(unittest.TestCase):
    def test_normalizes_chat_and_channel(self):
        msg = _parse_event(event("  hello\n team  "), "match-1")
        self.assertEqual(msg.text, "hello team")
        self.assertEqual(msg.channel, "all")
        self.assertEqual(msg.match_id, "match-1")
        self.assertEqual(msg.player_id, 2)

    def test_dedup_identity_keeps_identical_messages_from_different_players(self):
        first = _parse_event(event("same text", player_id=1), "match-1")
        second = _parse_event(event("same text", player_id=2), "match-1")
        self.assertNotEqual(first.dedup_key, second.dedup_key)
        self.assertEqual(first.dedup_key,
                         _parse_event(event("SAME TEXT", player_id=1), "match-1").dedup_key)

    def test_accepts_team_channel(self):
        self.assertEqual(_parse_event(event("push", channel_type=12), "").channel, "team")

    def test_unknown_channel_is_preserved_as_unknown(self):
        self.assertEqual(_parse_event(event("hello", channel_type=99), "").channel, "")

    def test_rejects_non_chat_empty_invalid_and_oversized_events(self):
        self.assertIsNone(_parse_event({**event("hi"), "event_type": "hero_kill"}, ""))
        self.assertIsNone(_parse_event(event("   "), ""))
        self.assertIsNone(_parse_event(event("x" * 4097), ""))
        self.assertIsNone(_parse_event({**event("hi"), "message": 42}, ""))

    def test_non_finite_game_times_are_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf"), "Infinity"):
            self.assertIsNone(_event_time({"game_time": value}))

    def test_recovers_exact_chat_events_from_malformed_gsi_json(self):
        raw = r'{"provider":{"name":"Dota 2"}, "events":[' \
              r'{"game_time":12,"event_type":"chat_message","player_id":3,' \
              r'"channel_type":11,"message":"hello \"world\""}, BROKEN]}'
        recovered = _recover_malformed_payload(raw)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered["events"][0]["message"], 'hello "world"')
        self.assertEqual(recovered["events"][0]["player_id"], 3)

    def test_does_not_recover_arbitrary_or_unrecognized_json(self):
        self.assertIsNone(_recover_malformed_payload('{"unrelated":true'))
        self.assertIsNone(_recover_malformed_payload(
            '{"provider":{}, "events":[{"event_type":"hero_kill"}]}'
        ))

    def test_dota_private_use_emoticons_are_not_translated_as_chat(self):
        self.assertIsNone(_parse_event(event("\ue000\ue001"), ""))

    def test_invalid_player_slot_does_not_break_message(self):
        msg = _parse_event(event("hello", player_id=99), "")
        self.assertIsNotNone(msg)
        self.assertIsNone(msg.player_id)




class GSIRosterTests(unittest.TestCase):
    def test_player_payload_maps_own_seat_from_team_and_team_slot(self):
        payload = {
            "player": {"name": "LocalPlayer", "team_name": "dire", "team_slot": 2, "player_slot": 7},
            "hero": {"name": "npc_dota_hero_axe"},
        }
        self.assertEqual(_read_gsi_roster(payload), {7: ("LocalPlayer", "axe", "direct")})

    def test_player_slot_is_used_when_team_metadata_is_missing(self):
        payload = {"player": {"name": "LocalPlayer", "player_slot": 3}, "hero": {"name": "npc_dota_hero_lina"}}
        self.assertEqual(_read_gsi_roster(payload), {3: ("LocalPlayer", "lina", "fallback")})

    def test_team_and_team_slot_take_precedence_over_conflicting_player_slot(self):
        # In player-mode payloads team_slot identifies the chat seat.
        # player_slot may represent a different player-slot numbering.
        payload = {"player": {"name": "LocalDire", "team_name": "dire",
                              "team_slot": 0, "player_slot": 0},
                   "hero": {"name": "npc_dota_hero_axe"}}
        self.assertEqual(_read_gsi_roster(payload), {5: ("LocalDire", "axe", "direct")})

    def test_spectator_payload_maps_roster_by_slot(self):
        payload = {
            "player": {"team2": {"player0": {"name": "RadiantOne"}, "player1": {"name": "RadiantTwo"}},
                       "team3": {"player5": {"name": "DireOne"}}},
            "hero": {"team2": {"player0": {"name": "npc_dota_hero_antimage"},
                                 "player1": {"name": "npc_dota_hero_crystal_maiden"}},
                     "team3": {"player5": {"name": "npc_dota_hero_axe"}}},
        }
        self.assertEqual(_read_gsi_roster(payload), {
            0: ("RadiantOne", "antimage", "direct"),
            1: ("RadiantTwo", "crystal_maiden", "direct"),
            5: ("DireOne", "axe", "direct"),
        })

    def test_invalid_or_untrusted_player_metadata_is_bounded(self):
        payload = {
            "player": {"player_slot": 2, "name": "  Player\nName " + "x" * 100},
            "hero": {"name": "C:\\unexpected"},
        }
        roster = _read_gsi_roster(payload)
        self.assertEqual(len(roster[2][0]), 64)
        self.assertNotIn("\n", roster[2][0])
        self.assertEqual(roster[2][1], "")
        self.assertEqual(roster[2][2], "fallback")

    def test_chat_message_receives_only_gsi_roster_metadata(self):
        gsi = GSIServer(0, lambda _message: None)
        payload = {
            "map": {"matchid": "gsi-meta-1"},
            "player": {"player_slot": 4, "name": "LocalPlayer"},
            "hero": {"name": "npc_dota_hero_juggernaut"},
            "events": [],
        }
        gsi.handle(payload)
        message = _parse_event(event("hello", player_id=4), gsi.match_id, gsi.roster)
        self.assertEqual(message.player_name, "LocalPlayer")
        self.assertEqual(message.hero_name, "juggernaut")
        self.assertEqual(message.metadata_confidence, "fallback")

    def test_direct_team_slot_mapping_is_not_marked_as_fallback(self):
        payload = {"player": {"team_name": "radiant", "team_slot": 1, "name": "Direct"},
                   "hero": {"name": "npc_dota_hero_lina"}}
        roster = _read_gsi_roster(payload)
        self.assertEqual(roster[1], ("Direct", "lina", "direct"))

    def test_fallback_confidence_is_attached_to_chat_message(self):
        roster = _read_gsi_roster({"player": {"player_slot": 4, "name": "Local"}})
        msg = _parse_event(event("hello", player_id=4), "m", roster)
        self.assertEqual(msg.metadata_confidence, "fallback")

    def test_match_change_clears_old_roster(self):
        gsi = GSIServer(0, lambda _message: None)
        gsi.handle({"map": {"matchid": "one"}, "player": {"player_slot": 0, "name": "Old"}, "events": []})
        self.assertIn(0, gsi.roster)
        gsi.handle({"map": {"matchid": "two"}, "events": []})
        self.assertNotIn(0, gsi.roster)


class GSIEventHandlingTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.clock = FakeClock()
        self.gsi = GSIServer(0, self.messages.append, clock=self.clock)

    def test_first_payload_primes_without_replaying_old_events(self):
        old = event("message from before app start", game_time=100)
        payload = {"map": {"matchid": "123"}, "events": [old]}
        self.assertEqual(self.gsi.handle(payload), 0)
        self.assertTrue(self.gsi.primed)
        self.assertEqual(self.gsi.handle(payload), 0)
        self.assertEqual(self.messages, [])

    def test_only_new_events_are_delivered(self):
        old = event("old", game_time=100)
        self.gsi.handle({"map": {"matchid": "123"}, "events": [old]})
        new = event("new", game_time=101)
        delivered = self.gsi.handle({"map": {"matchid": "123"}, "events": [old, new]})
        self.assertEqual(delivered, 1)
        self.assertEqual([m.text for m in self.messages], ["new"])

    def test_events_are_delivered_in_chronological_order(self):
        self.gsi.handle({"events": []})
        self.gsi.handle({"events": [event("later", 22), event("earlier", 21)]})
        self.assertEqual([m.text for m in self.messages], ["earlier", "later"])

    def test_match_change_primes_old_events_before_delivering_new_chat(self):
        first = event("same chat", game_time=50)
        self.gsi.handle({"map": {"matchid": "match-a"}, "events": []})
        self.gsi.handle({"map": {"matchid": "match-a"}, "events": [first]})
        # First payload observed for a new match is primed, not replayed.
        self.assertEqual(self.gsi.handle({"map": {"matchid": "match-b"}, "events": [first]}), 0)
        fresh = event("new match message", game_time=2)
        self.assertEqual(self.gsi.handle({"map": {"matchid": "match-b"}, "events": [first, fresh]}), 1)
        self.assertEqual([(m.match_id, m.text) for m in self.messages], [
            ("match-a", "same chat"), ("match-b", "new match message")
        ])

    def test_identical_repeated_message_at_new_game_time_is_delivered(self):
        self.gsi.handle({"events": []})
        self.gsi.handle({"events": [event("same", 8)]})
        self.gsi.handle({"events": [event("same", 9)]})
        self.assertEqual([m.text for m in self.messages], ["same", "same"])

    def test_channel_is_part_of_duplicate_identity(self):
        self.gsi.handle({"events": []})
        self.gsi.handle({"events": [event("same", 8, channel_type=11), event("same", 8, channel_type=12)]})
        self.assertEqual([m.channel for m in self.messages], ["all", "team"])

    def test_invalid_root_is_rejected(self):
        with self.assertRaises(ValueError):
            self.gsi.handle(["not", "an", "object"])

    def test_seen_cache_is_bounded_and_expires(self):
        for i in range(5100):
            self.gsi._remember(("m", i))
        self.assertLessEqual(len(self.gsi._seen), 5000)
        self.clock.value += 121
        self.gsi._remember(("m", "fresh"))
        self.assertEqual(len(self.gsi._seen), 1)

    def test_repeated_event_refreshes_its_expiry(self):
        key = ("match", 1)
        self.assertTrue(self.gsi._remember(key))
        self.clock.value += 100
        self.assertFalse(self.gsi._remember(key))
        self.clock.value += 100
        self.assertFalse(self.gsi._remember(key))


class GSIServerHTTPTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.server = GSIServer(0, self.messages.append)
        self.server.start()
        self.url = f"http://127.0.0.1:{self.server.bound_port}/"

    def tearDown(self):
        self.server.stop()

    def request(self, data=None, method="POST", path="/"):
        body = data if isinstance(data, bytes) else json.dumps(data or {}).encode("utf-8")
        req = urllib.request.Request(self.url.rstrip("/") + path, data=body if method != "GET" else None,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_server_binds_to_loopback_and_accepts_gsi_post(self):
        self.assertEqual(self.server._srv.server_address[0], "127.0.0.1")
        status, body = self.request({"map": {"matchid": "1"}, "events": []})
        self.assertEqual(status, 200)
        self.assertEqual(body, b"ok")

    def test_get_is_not_an_ingestion_endpoint(self):
        status, _ = self.request(method="GET")
        self.assertEqual(status, 405)

    def test_non_root_path_is_rejected(self):
        status, _ = self.request({"events": []}, path="/other")
        self.assertEqual(status, 404)

    def test_malformed_json_is_rejected(self):
        status, _ = self.request(b"{not-json")
        self.assertEqual(status, 400)

    def test_oversized_body_is_rejected_before_reading(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.bound_port, timeout=3)
        try:
            connection.putrequest("POST", "/")
            connection.putheader("Content-Length", str(MAX_PAYLOAD_BYTES + 1))
            connection.endheaders()  # The server can reject from the header alone.
            response = connection.getresponse()
            self.assertEqual(response.status, 413)
            response.read()
        finally:
            connection.close()

    def test_posted_chat_is_deduplicated(self):
        self.request({"map": {"matchid": "1"}, "events": []})  # prime
        payload = {"map": {"matchid": "1"}, "events": [event("live line", 7)]}
        self.request(payload)
        self.request(payload)
        self.assertEqual([m.text for m in self.messages], ["live line"])

    def test_server_recovers_chat_from_malformed_gsi_payload(self):
        self.request({"events": []})  # prime
        malformed = (
            b'{"provider":{"name":"Dota 2"},"events":[ '
            b'{"game_time":9,"event_type":"chat_message","player_id":4,'
            b'"channel_type":12,"message":"recovered line"}, broken ]}'
        )
        status, _ = self.request(malformed)
        self.assertEqual(status, 200)
        self.assertEqual([m.text for m in self.messages], ["recovered line"])


if __name__ == "__main__":
    unittest.main()
