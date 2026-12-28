"""Conversation log in SQLite (%APPDATA%/DotaChatTranslator/history.db)."""
import csv
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    match_id    TEXT,
    direction   TEXT NOT NULL,      -- 'in' received, 'out' sent by you, 'test' test
    channel     TEXT,               -- 'all' | 'team' | ''
    player_id   INTEGER,
    player_name TEXT,               -- display name of the speaker (v1.2.21; switch ``save_player_names``)
    src_lang    TEXT,
    tgt_lang    TEXT,
    original    TEXT NOT NULL,
    translated  TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_match ON messages(match_id);
"""

COLUMNS = ["id", "ts", "match_id", "direction", "channel", "player_id", "player_name", "src_lang", "tgt_lang",
           "original", "translated"]


def match_group_key(match_id) -> str:
    """Rows of the same match share a key; practice / no-match rows ("", "0", None) are one group."""
    text = "" if match_id is None else str(match_id).strip()
    return "" if text in ("", "0") else text


class MatchHeader(NamedTuple):
    """Marks where the rows of one match start; History and Live chat draw it as ``Match id: <id>``.

    ``match_id`` is the group key (``match_group_key``): ``""`` for practice / no-match rows.
    """
    match_id: str


def needs_match_header(previous_group: str | None, match_id) -> bool:
    """Does a row of ``match_id`` start a new match section after a row of group ``previous_group``?

    ``previous_group`` is ``None`` while nothing is shown yet, so the very first row always gets a header.
    """
    return previous_group is None or match_group_key(match_id) != previous_group


def oldest_first(rows: list[dict]) -> list[dict]:
    """``History.query`` returns the newest rows first (so ``LIMIT`` keeps the latest); the tables show them oldest first."""
    return list(reversed(rows))


def with_match_headers(rows: list[dict]) -> list:
    """The rows (oldest first) with one ``MatchHeader`` in front of every run of rows of the same match.

    The first row gets a header too. Rows keep their order and identity; a search that alternates between
    matches gets a header at each change. History draws a ``MatchHeader`` as a ``Match id: <id>`` row.
    """
    out: list = []
    previous = None
    for row in rows:
        if needs_match_header(previous, row.get("match_id")):
            previous = match_group_key(row.get("match_id"))
            out.append(MatchHeader(previous))
        out.append(row)
    return out


def history_view_accepts(rec: dict, match_filter: str | None, search: str) -> bool:
    """May a record that was just saved be appended to the History table as it is currently filtered?

    Not when it was not saved (history off: a refresh would not show it either) and not while a search is
    typed: a search is a snapshot until Refresh (SQLite's LIKE and Python fold case differently).
    """
    if rec.get("id") is None:
        return False
    if (search or "").strip():
        return False
    if match_filter is None:
        return True
    return str(rec.get("match_id") or "") == str(match_filter)  # History.add stores ``match_id or ""``


class History:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(messages)")}
        if "icon" not in cols:  # v1.0.0 migration → hero portrait (PNG)
            self.db.execute("ALTER TABLE messages ADD COLUMN icon BLOB")
            self.db.commit()
        if "player_name" not in cols:  # v1.2.21 migration → the speaker's name next to the colour
            self.db.execute("ALTER TABLE messages ADD COLUMN player_name TEXT")
            self.db.commit()
        self.lock = threading.Lock()

    def add(self, *, match_id: str, direction: str, channel: str, player_id, src_lang: str, tgt_lang: str,
            original: str, translated: str, icon: bytes | None = None, player_name: str = "") -> dict:
        rec = dict(ts=datetime.now().isoformat(timespec="seconds"), match_id=match_id or "", direction=direction,
                   channel=channel or "", player_id=player_id, player_name=player_name or "", src_lang=src_lang or "", tgt_lang=tgt_lang or "",
                   original=original, translated=translated, icon=icon)
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO messages (ts, match_id, direction, channel, player_id, player_name, src_lang, tgt_lang,"
                " original, translated, icon) VALUES (:ts, :match_id, :direction, :channel, :player_id, :player_name,"
                " :src_lang, :tgt_lang, :original, :translated, :icon)", rec)
            self.db.commit()
            rec["id"] = cur.lastrowid
        return rec

    def sessions(self) -> list[dict]:
        """Recorded matches, most recent first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT match_id, MIN(ts) AS start, COUNT(*) AS n FROM messages "
                "GROUP BY match_id ORDER BY start DESC").fetchall()
        return [dict(r) for r in rows]

    def query(self, match_id: str | None = None, search: str = "", limit: int = 2000) -> list[dict]:
        sql, args = "SELECT * FROM messages WHERE 1=1", []
        if match_id is not None:
            sql += " AND match_id = ?"
            args.append(match_id)
        if search:
            sql += " AND (original LIKE ? OR translated LIKE ? OR player_name LIKE ?)"
            args += [f"%{search}%", f"%{search}%", f"%{search}%"]
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def export_csv(self, path: str, rows: list[dict]):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel opens the accents correctly
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(reversed(rows))

    def clear(self):
        with self.lock:
            self.db.execute("DELETE FROM messages")
            self.db.commit()

    def close(self):
        """Close the database connection and release its file handle.

        Calling this more than once is safe. The application keeps the connection
        open while it is running; tests and other owners should close it when they
        are finished with the History instance.
        """
        with self.lock:
            self.db.close()
