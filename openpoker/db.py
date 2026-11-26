"""SQLite access. One connection in WAL mode, used from the event loop thread only."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .history import HANDS_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash TEXT NOT NULL,
    email TEXT,
    chips INTEGER NOT NULL DEFAULT 0,
    is_admin INTEGER NOT NULL DEFAULT 0,
    last_refill INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    max_players INTEGER NOT NULL,
    small_blind INTEGER NOT NULL,
    big_blind INTEGER NOT NULL,
    min_buy_in INTEGER NOT NULL,
    max_buy_in INTEGER NOT NULL,
    turn_time INTEGER NOT NULL DEFAULT 25,
    allow_bots INTEGER NOT NULL DEFAULT 1,
    owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    hands_played INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Chips sitting on a table. Mirrored here after every hand so that a crash or restart
-- can hand them back to their owners.
CREATE TABLE IF NOT EXISTS table_stacks (
    room_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    stack INTEGER NOT NULL,
    PRIMARY KEY (room_id, user_id)
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    conn.executescript(HANDS_SCHEMA)
    return conn


def refund_orphan_stacks(conn: sqlite3.Connection) -> int:
    """Give chips left on tables by a previous run back to the players' bankrolls."""
    rows = conn.execute("SELECT user_id, SUM(stack) AS s FROM table_stacks GROUP BY user_id").fetchall()
    with conn:
        for row in rows:
            conn.execute("UPDATE users SET chips = chips + ? WHERE id = ?", (row["s"], row["user_id"]))
        conn.execute("DELETE FROM table_stacks")
    return len(rows)
