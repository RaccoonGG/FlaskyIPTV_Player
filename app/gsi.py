"""Local Dota 2 Game State Integration receiver.

Only accepts Dota's JSON POST feed on loopback.  The first valid payload is
used to prime the event de-duplicator: GSI repeats recent events for a short
period, so replaying that first batch would otherwise translate old chat when
the app starts or reconnects.
"""
from collections import OrderedDict
import hmac
import json
import logging
import math
import re
import socket
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
MAX_PAYLOAD_BYTES = 4 * 1024 * 1024
MAX_MESSAGE_CHARS = 4096
SEEN_TTL_SECONDS = 120.0
SEEN_MAX_ITEMS = 5000
CONNECTION_TIMEOUT_SECONDS = 40.0
# One payload repeats ~30 s of events; a real one is far below these caps.
MAX_EVENTS_PER_PAYLOAD = 128
MAX_RECOVERED_EVENTS = 128
MAX_TOKEN_CHARS = 256

# Dota player colours (player_id 0-9), with i18n key and display colour.
SLOT_COLORS = [
    ("blue", "#3375FF"), ("teal", "#66FFBF"), ("purple", "#BF00BF"), ("yellow", "#F3F00B"),
    ("orange", "#FF6B00"), ("pink", "#FE86C2"), ("olive", "#A1B447"), ("light_blue", "#65D9F7"),
    ("green", "#008321"), ("brown", "#A46900"),
]
CHANNEL_TYPES = {11: "all", 12: "team"}
# map.game_state: before the horn heroes can still be picked or swapped; after it they are fixed
PICKING_STATES = frozenset("DOTA_GAMERULES_STATE_" + name for name in (
    "INIT", "WAIT_FOR_PLAYERS_TO_LOAD", "CUSTOM_GAME_SETUP", "HERO_SELECTION", "STRATEGY_TIME", "TEAM_SHOWCASE",
    "PLAYER_DRAFT", "WAIT_FOR_MAP_TO_LOAD", "PRE_GAME"))
PLAYING_STATES = frozenset(("DOTA_GAMERULES_STATE_GAME_IN_PROGRESS", "DOTA_GAMERULES_STATE_POST_GAME"))

# Conservative recovery for a malformed GSI body. Dota has been observed to
# concatenate/corrupt event objects; only recover the exact chat-event shape,
# and still JSON-decode the captured message string before using it.
_CHAT_EVENT_RECOVERY = re.compile(
    r'"game_time"\s*:\s*(-?\d+),\s*'
    r'"event_type"\s*:\s*"chat_message",\s*'
    r'"player_id"\s*:\s*(\d+),\s*'
    r'"channel_type"\s*:\s*(\d+),\s*'
    r'"message"\s*:\s*("(?:[^"\\]|\\.)*")'
)
# The auth token must be recovered from a malformed body too, otherwise the
# recovery path would be a way around authentication.
_AUTH_TOKEN_RECOVERY = re.compile(r'"auth"\s*:\s*\{\s*"token"\s*:\s*("(?:[^"\\]|\\.)*")')


@dataclass
class ChatMessage:
    text: str
    player_id: int | None = None
    channel: str = ""  # "all" | "team" | ""
    match_id: str = ""
    # Optional metadata available in player/spectator GSI payloads. Names are
    # display-only and are never included in translation-provider requests.
    player_name: str = ""
    hero_name: str = ""
    # "fallback" means the seat came from player_slot because team metadata
    # was unavailable; the UI must not present that mapping as confirmed.
    metadata_confidence: str = ""

    @property
    def dedup_key(self) -> tuple[str, int | None, str, str]:
        """Identity for short-window duplicate suppression above the GSI layer."""
        return self.match_id, self.player_id, self.channel, self.text.casefold()

    @property
    def color(self) -> str:
        if self.player_id is not None and 0 <= self.player_id < 10:
            return SLOT_COLORS[self.player_id][1]
        return "#FFFFFF"

    @property
    def color_key(self) -> str:
        if self.player_id is not None and 0 <= self.player_id < 10:
            return SLOT_COLORS[self.player_id][0]
        return ""


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        # Do not accept lossy conversions such as 11.5 -> 11.
        number = int(value)
        if str(value).strip() not in (str(number), f"{number}.0"):
            return None
        return number
    except (TypeError, ValueError, OverflowError):
        return None




def _safe_player_name(value) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = "".join(ch for ch in value if ch.isprintable() and ch not in "\r\n\t")
    return cleaned.strip()[:64]


def _hero_identifier(value) -> str:
    if not isinstance(value, str):
        return ""
    match = re.fullmatch(r"npc_dota_hero_([a-z0-9_]{2,40})", value.strip().lower())
    return match.group(1) if match else ""


def _player_seat(player: dict) -> tuple[int | None, str]:
    team_slot = _as_int(player.get("team_slot"))
    team_name = str(player.get("team_name") or "").lower()
    if team_slot is not None and 0 <= team_slot < 5:
        if team_name == "radiant":
            return team_slot, "direct"
        if team_name == "dire":
            return 5 + team_slot, "direct"
    player_slot = _as_int(player.get("player_slot"))
    if player_slot is not None and 0 <= player_slot <= 9:
        return player_slot, "fallback"
    return None, ""


def _read_gsi_roster(payload: dict) -> dict[int, tuple[str, str, str]]:
    """Read only the player/hero sections explicitly supplied by GSI.

    Player-mode payloads identify the local player. Spectator payloads may
    include team/player dictionaries for the whole lobby. Missing roster data
    is normal and never inferred from process memory or screen contents.
    """
    players = payload.get("player")
    heroes = payload.get("hero")
    if not isinstance(players, dict):
        return {}
    result: dict[int, tuple[str, str, str]] = {}

    seat, confidence = _player_seat(players)
    if seat is not None:
        hero_name = _hero_identifier(heroes.get("name") if isinstance(heroes, dict) else None)
        name = _safe_player_name(players.get("name"))
        if name or hero_name:
            result[seat] = (name, hero_name, confidence)
        return result

    # Spectator payload: player.team2.player0 ... player.team3.player9,
    # with a matching hero.teamX.playerY object.
    if not isinstance(heroes, dict):
        heroes = {}
    for team_key, team_players in players.items():
        if not re.fullmatch(r"team\d+", str(team_key)) or not isinstance(team_players, dict):
            continue
        team_heroes = heroes.get(team_key, {}) if isinstance(heroes, dict) else {}
        if not isinstance(team_heroes, dict):
            team_heroes = {}
        for player_key, player_info in team_players.items():
            match = re.fullmatch(r"player(\d+)", str(player_key))
            if not match or not isinstance(player_info, dict):
                continue
            slot = int(match.group(1))
            if not 0 <= slot <= 9:
                continue
            hero_info = team_heroes.get(player_key, {})
            hero_name = _hero_identifier(hero_info.get("name") if isinstance(hero_info, dict) else None)
            name = _safe_player_name(player_info.get("name"))
            if name or hero_name:
                result[slot] = (name, hero_name, "direct")
    return result


def _clean_message(text: str) -> str:
    # Dota emoticon glyphs use the Unicode Private Use Area; they are not
    # natural-language chat and should not be sent to translation providers.
    text = "".join(ch for ch in text if not 0xE000 <= ord(ch) <= 0xF8FF)
    text = text.replace("\x00", "").replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize_chat_key(text: str) -> str:
    """Canonical form of a chat line for echo suppression and ignore lists.

    Incoming lines and the lines we send must be normalised identically
    (emoticon glyphs, whitespace, ``casefold`` rather than ``lower``), or an
    echo of our own message in e.g. German or Greek is not recognised.
    """
    return _clean_message(str(text)).casefold()


def _parse_event(event: dict, match_id: str,
                 roster: dict[int, tuple[str, str, str]] | None = None) -> ChatMessage | None:
    """Convert one GSI event into a safe, normalized chat record."""
    if not isinstance(event, dict) or event.get("event_type") != "chat_message":
        return None

    raw_text = event.get("message")
    if not isinstance(raw_text, str) or len(raw_text) > MAX_MESSAGE_CHARS:
        return None
    text = _clean_message(raw_text)
    if not text:
        return None

    player_id = _as_int(event.get("player_id"))
    if player_id is not None and not 0 <= player_id <= 9:
        player_id = None

    channel_type = _as_int(event.get("channel_type"))
    channel = CHANNEL_TYPES.get(channel_type, "")
    player_name, hero_name, confidence = (roster or {}).get(player_id, ("", "", ""))
    return ChatMessage(text=text, player_id=player_id, channel=channel, match_id=match_id,
                       player_name=player_name, hero_name=hero_name, metadata_confidence=confidence)


def _event_time(event: dict) -> float | None:
    value = event.get("game_time")
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _recover_malformed_payload(raw: str) -> dict | None:
    """Recover only recognizable chat events from a malformed GSI JSON body.

    The result carries the ``auth`` token found in the same body (if any) so the
    caller applies exactly the same authentication as for a well-formed body.
    """
    if '"provider"' not in raw:
        return None
    events = []
    for match in _CHAT_EVENT_RECOVERY.finditer(raw):
        if len(events) >= MAX_RECOVERED_EVENTS:
            break
        try:
            message = json.loads(match.group(4))
        except (TypeError, ValueError):
            continue
        if not isinstance(message, str):
            continue
        events.append({
            "game_time": int(match.group(1)),
            "event_type": "chat_message",
            "player_id": int(match.group(2)),
            "channel_type": int(match.group(3)),
            "message": message,
        })
    if not events:
        return None
    payload: dict = {"events": events}
    token_match = _AUTH_TOKEN_RECOVERY.search(raw)
    if token_match:
        try:
            token = json.loads(token_match.group(1))
        except (TypeError, ValueError):
            token = None
        if isinstance(token, str) and len(token) <= MAX_TOKEN_CHARS:
            payload["auth"] = {"token": token}
    return payload


class _LoopbackHTTPServer(ThreadingHTTPServer):
    """Threading HTTP server that owns its port.

    ``http.server.HTTPServer`` enables ``SO_REUSEADDR``; on Windows that lets
    another socket bind the very same address and port, so a second app
    instance (or another local program) could share the GSI port. Reuse is
    disabled and, where Windows offers it, the port is bound exclusively.
    ``request_queue_size`` must be a class attribute: ``listen()`` runs inside
    ``__init__``, so assigning it to the instance afterwards has no effect.
    """

    request_queue_size = 16
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, address, handler, *, exclusive: bool = True):
        self.exclusive = bool(exclusive)
        super().__init__(address, handler)

    def server_bind(self):
        if self.exclusive and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class GSIServer:
    """Loopback-only GSI HTTP server with priming and bounded event de-duplication."""

    def __init__(self, port: int, on_message: Callable[[ChatMessage], None], *, clock=time.monotonic,
                 token: str = ""):
        self.port = int(port)
        self.on_message = on_message
        # Shared secret written into Dota's GSI cfg ("auth" section). Empty =
        # authentication disabled (offline replay, unit tests).
        self.token = str(token or "")
        self.rejected_auth = 0
        self.last_auth_reject_time = 0.0
        self.last_payload_time = 0.0
        self.last_map_time = 0.0  # Dota only supplies map data while in a match.
        self.match_id = ""
        self.roster: dict[int, tuple[str, str, str]] = {}
        self.local_seat: int | None = None  # your own player id, when GSI says it
        self.game_state = ""
        self.game_no = 0          # counts the games seen, also bot games that share a match number
        self.local_hero = ""      # your own hero once the game runs
        self.heroes_change = False  # ... and it has changed since: a mode where heroes are not fixed
        self._clock = clock
        self._seen: OrderedDict[tuple, float] = OrderedDict()
        self._seen_lock = threading.Lock()
        self._handle_lock = threading.Lock()  # serialize POSTs so event order is stable
        self._primed = False
        self._primed_match_id: str | None = None
        self._srv: ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        return time.time() - self.last_payload_time < CONNECTION_TIMEOUT_SECONDS

    @property
    def in_match(self) -> bool:
        return time.time() - self.last_map_time < CONNECTION_TIMEOUT_SECONDS

    @property
    def picture_game(self) -> int | None:
        """The number of the game being played while every player's hero is fixed, else None."""
        return self.game_no if self.game_state in PLAYING_STATES and not self.heroes_change else None

    def _new_game(self) -> None:
        self.game_no += 1
        self.local_hero, self.heroes_change = "", False

    def _note_local_hero(self, players: dict, heroes) -> None:
        if self.game_state not in PLAYING_STATES or not isinstance(heroes, dict) or _player_seat(players)[0] is None:
            return
        name = _hero_identifier(heroes.get("name"))
        if not name:
            return
        if self.local_hero and name != self.local_hero:
            self.heroes_change = True
        self.local_hero = name

    @property
    def primed(self) -> bool:
        return self._primed

    @property
    def bound_port(self) -> int:
        """Actual bound port (useful when port=0 is selected by the OS)."""
        return int(self._srv.server_address[1]) if self._srv else self.port

    @property
    def auth_mismatch(self) -> bool:
        """True while payloads are being refused for a missing/wrong token.

        Typical cause: the cfg was rewritten but the running Dota 2 still has
        the old one (Dota reads GSI cfg files only at launch).
        """
        return (self.last_auth_reject_time > self.last_payload_time
                and time.time() - self.last_auth_reject_time < CONNECTION_TIMEOUT_SECONDS)

    def host_allowed(self, host_header: str | None) -> bool:
        """Reject DNS-rebinding style requests: Host must be this loopback listener."""
        if not host_header:
            return True  # non-browser HTTP/1.0 client
        host = host_header.strip().lower()
        return host in {f"127.0.0.1:{self.port}", f"localhost:{self.port}", "127.0.0.1", "localhost"}

    def token_valid(self, payload: dict) -> bool:
        if not self.token:
            return True
        auth = payload.get("auth")
        supplied = auth.get("token") if isinstance(auth, dict) else None
        if not isinstance(supplied, str) or len(supplied) > MAX_TOKEN_CHARS:
            return False
        return hmac.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8"))

    def _event_key(self, event: dict, message: ChatMessage) -> tuple:
        game_time = _event_time(event)
        channel_type = _as_int(event.get("channel_type"))
        return (game_time, message.dedup_key, channel_type)

    def _remember(self, key: tuple) -> bool:
        """Return True only for a new event; keep the cache bounded by age and size."""
        now = self._clock()
        cutoff = now - SEEN_TTL_SECONDS
        with self._seen_lock:
            while self._seen:
                oldest_key, oldest_at = next(iter(self._seen.items()))
                if oldest_at > cutoff:
                    break
                self._seen.popitem(last=False)
            if key in self._seen:
                # Refresh the TTL while GSI repeats the same event.
                self._seen[key] = now
                self._seen.move_to_end(key)
                return False
            self._seen[key] = now
            while len(self._seen) > SEEN_MAX_ITEMS:
                self._seen.popitem(last=False)
            return True

    def handle(self, payload: dict) -> int:
        """Handle one decoded GSI payload and return the number of new chat lines."""
        if not isinstance(payload, dict):
            raise ValueError("GSI payload root must be a JSON object")

        with self._handle_lock:
            now = time.time()
            self.last_payload_time = now

            match_changed = False
            game_map = payload.get("map")
            if isinstance(game_map, dict) and game_map:
                self.last_map_time = now
                raw_match_id = game_map.get("matchid")
                if raw_match_id is not None:
                    candidate_match_id = str(raw_match_id).strip()
                    # Match IDs are compact identifiers. Bound their size so
                    # an invalid local payload cannot inflate every cache key.
                    candidate_match_id = candidate_match_id[:128]
                    if candidate_match_id and candidate_match_id != self.match_id:
                        self.match_id = candidate_match_id
                        match_changed = True
                        self.roster.clear()
                        self.local_seat = None
                        self._new_game()
                        with self._seen_lock:
                            self._seen.clear()
                state = game_map.get("game_state")
                if isinstance(state, str) and state and state[:64] != self.game_state:
                    if state in PICKING_STATES and self.game_state not in PICKING_STATES:
                        self._new_game()
                    self.game_state = state[:64]

            # Only consume the metadata Dota explicitly includes in its GSI
            # payload. It remains local and is not passed to translation APIs.
            self.roster.update(_read_gsi_roster(payload))
            players = payload.get("player")
            if isinstance(players, dict):       # player mode: your own seat (spectator payloads have no seat here)
                seat, confidence = _player_seat(players)
                if confidence == "direct":
                    self.local_seat = seat
                self._note_local_hero(players, payload.get("hero"))

            raw_events = payload.get("events")
            if not isinstance(raw_events, list):
                raw_events = []
            raw_events = raw_events[:MAX_EVENTS_PER_PAYLOAD]

            # GSI's event array may arrive newest-first. Stable sorting makes
            # messages read in game order while retaining order for ties.
            parsed = []
            for index, event in enumerate(raw_events):
                message = _parse_event(event, self.match_id, self.roster)
                if message is not None:
                    parsed.append((_event_time(event), index, event, message))
            parsed.sort(key=lambda item: (
                item[0] is None,
                item[0] if item[0] is not None else 0.0,
                item[1],
            ))

            # The first payload can contain events that happened before this
            # process started. Remember them but do not replay them to users.
            # Prime once at process start AND once when a new match is first
            # observed. GSI repeats recent events across payloads, so the first
            # payload for a match may contain chat sent before that match was
            # detected by this app. Remember it without replaying it.
            if not self._primed or match_changed or self._primed_match_id != self.match_id:
                for _game_time, _index, event, message in parsed:
                    self._remember(self._event_key(event, message))
                self._primed = True
                self._primed_match_id = self.match_id
                return 0

            delivered = 0
            for _game_time, _index, event, message in parsed:
                if not self._remember(self._event_key(event, message)):
                    continue
                try:
                    self.on_message(message)
                    delivered += 1
                except Exception:
                    # One failing callback must not discard the remaining events.
                    log.exception("GSI chat callback failed")
            return delivered

    def start(self):
        if self._srv is not None:
            return
        if not 0 <= self.port <= 65535:
            raise ValueError(f"invalid GSI port: {self.port}")

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, status: int, body: bytes = b""):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                if body:
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_POST(self):
                if self.path.split("?", 1)[0] != "/":
                    self._reply(404)
                    return
                # Dota never sends an Origin header; browsers always do on a
                # cross-origin POST, so this keeps web pages out.
                if self.headers.get("Origin") is not None:
                    self._reply(403)
                    return
                if not outer.host_allowed(self.headers.get("Host")):
                    self._reply(403)
                    return
                raw_length = self.headers.get("Content-Length")
                if raw_length is None:
                    self._reply(411)
                    return
                try:
                    length = int(raw_length)
                except (TypeError, ValueError):
                    self._reply(400)
                    return
                if length <= 0:
                    self._reply(400)
                    return
                if length > MAX_PAYLOAD_BYTES:
                    self._reply(413)
                    return
                try:
                    self.connection.settimeout(5.0)
                    body = self.rfile.read(length)
                    if len(body) != length:
                        self._reply(400)
                        return
                    raw = body.decode("utf-8")
                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        payload = _recover_malformed_payload(raw)
                        if payload is None:
                            self._reply(400)
                            return
                    if not isinstance(payload, dict):
                        self._reply(400)
                        return
                    if not outer.token_valid(payload):
                        outer.rejected_auth += 1
                        outer.last_auth_reject_time = time.time()
                        self._reply(401)
                        return
                    outer.handle(payload)
                except (UnicodeDecodeError, ValueError):
                    self._reply(400)
                    return
                except Exception:
                    log.exception("error processing GSI payload")
                    self._reply(500)
                    return
                self._reply(200, b"ok")

            def do_GET(self):
                self._reply(405)

            def do_PUT(self):
                self._reply(405)

            def do_DELETE(self):
                self._reply(405)

            def log_message(self, *_args):
                # Dota sends frequent heartbeat requests; keep logs useful.
                pass

        # Bind exclusively to loopback and to this port. After an update the
        # previous instance may still hold the port for a moment, so retry. The
        # last attempts drop SO_EXCLUSIVEADDRUSE (it can be refused while old
        # connections linger) but never allow sharing a port with a live listener.
        last_error = None
        for attempt in range(20):
            exclusive = attempt < 12
            try:
                self._srv = _LoopbackHTTPServer((HOST, self.port), Handler, exclusive=exclusive)
                self.port = int(self._srv.server_address[1])
                if not exclusive:
                    log.warning("GSI port bound without exclusive-use protection")
                break
            except OSError as exc:
                last_error = exc
                if attempt == 19:
                    raise
                time.sleep(0.5)
        if self._srv is None:
            raise last_error or OSError("could not start GSI server")

        self._server_thread = threading.Thread(
            target=self._srv.serve_forever,
            kwargs={"poll_interval": 0.25},
            name="dota-gsi-http",
            daemon=True,
        )
        self._server_thread.start()
        log.info("GSI listening on %s:%s", HOST, self.port)

    def stop(self):
        server, thread = self._srv, self._server_thread
        self._srv = None
        self._server_thread = None
        if server is not None:
            try:
                server.shutdown()
            finally:
                server.server_close()
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
