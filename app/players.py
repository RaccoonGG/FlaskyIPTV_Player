"""The ten player numbers of the current match: who is muted in this app, and the names seen.

Dota keeps sending a muted player's chat through Game State Integration, so the app has its own mute button. A player
number means another person in the next match, so a mute belongs to one match. Everything here is kept in memory only
and is for this PC only: nothing is saved or sent anywhere, and nothing is read from the game.
"""
from __future__ import annotations

import threading

SEATS = 10
MAX_NAMES = 100


def is_seat(player_id) -> bool:
    return isinstance(player_id, int) and not isinstance(player_id, bool) and 0 <= player_id < SEATS


class Players:
    def __init__(self):
        self._lock = threading.Lock()
        self._match = ""                              # the match the mutes belong to ("" = not known yet)
        self._muted: set[int] = set()
        self._names: dict[tuple[str, int], str] = {}

    def _current(self, match_id: str) -> bool:
        """Do the mutes belong to this match? A mute set before the match number was known goes to that match."""
        if not self._match:
            self._match = match_id
        return self._match == match_id

    def mute(self, match_id: str, player_id: int, muted: bool) -> None:
        if not is_seat(player_id):
            raise ValueError("unknown player")
        match_id = match_id or ""
        with self._lock:
            if not self._current(match_id):           # another match: the old mutes were other people
                self._muted.clear()
                self._match = match_id
            if muted:
                self._muted.add(player_id)
            else:
                self._muted.discard(player_id)

    def is_muted(self, match_id: str, player_id) -> bool:
        with self._lock:
            return is_seat(player_id) and self._current(match_id or "") and player_id in self._muted

    def muted(self, match_id: str) -> list[int]:
        with self._lock:
            return sorted(self._muted) if self._current(match_id or "") else []

    def saw(self, match_id: str, player_id, name: str) -> None:
        if name and is_seat(player_id):
            with self._lock:
                if len(self._names) >= MAX_NAMES:
                    self._names.clear()
                self._names[(match_id or "", player_id)] = name

    def name(self, match_id: str, player_id: int) -> str:
        with self._lock:
            return self._names.get((match_id or "", player_id), "")
