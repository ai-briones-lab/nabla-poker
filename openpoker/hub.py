"""The hub owns the database connection and every live table."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import time

from . import config, history
from .table import Conn, Table, TableError

log = logging.getLogger("openpoker.hub")

DEFAULT_ROOMS = [
    # name, seats, small blind, big blind
    ("Rookie Lounge", 6, 5, 10),
    ("The Nabla Room", 9, 10, 20),
    ("Heads-Up Duel", 2, 10, 20),
    ("Midnight Express", 6, 25, 50),
    ("High Roller", 6, 100, 200),
]


class Hub:
    def __init__(self, conn: sqlite3.Connection):
        self.db = conn
        self.tables: dict[int, Table] = {}
        self.lobby: set[Conn] = set()
        self._bot_uid = 0
        self._lobby_dirty = False
        self._housekeeper: asyncio.Task | None = None

    def load(self) -> None:
        from .db import refund_orphan_stacks
        refunded = refund_orphan_stacks(self.db)
        if refunded:
            log.info("returned the table chips of %d players after a restart", refunded)
        if not self.db.execute("SELECT 1 FROM rooms").fetchone():
            for name, seats, sb, bb in DEFAULT_ROOMS:
                self.db.execute(
                    "INSERT INTO rooms (name, max_players, small_blind, big_blind, min_buy_in, max_buy_in) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (name, seats, sb, bb, 40 * bb, 200 * bb))
        for row in self.db.execute("SELECT * FROM rooms ORDER BY id"):
            self.tables[row["id"]] = Table(self, row)

    def start(self) -> None:
        self._housekeeper = asyncio.create_task(self._housekeeping())

    def shutdown(self) -> None:
        if self._housekeeper:
            self._housekeeper.cancel()
        for table in self.tables.values():
            table.close()

    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(20)
            for table in list(self.tables.values()):
                try:
                    table.housekeeping()
                except Exception:
                    log.exception("housekeeping failed for table %s", table.id)

    # ------------------------------------------------------------------ chips

    def bankroll(self, uid: int) -> int:
        row = self.db.execute("SELECT chips FROM users WHERE id = ?", (uid,)).fetchone()
        return row[0] if row else 0

    def is_admin(self, uid: int) -> bool:
        row = self.db.execute("SELECT is_admin FROM users WHERE id = ?", (uid,)).fetchone()
        return bool(row and row[0])

    def next_bot_uid(self) -> int:
        self._bot_uid -= 1
        return self._bot_uid

    def move_chips(self, uid: int, table_id: int, amount: int) -> None:
        """Bankroll -> table."""
        if amount <= 0:
            raise TableError("Invalid amount")
        with self.db:
            cur = self.db.execute("UPDATE users SET chips = chips - ? WHERE id = ? AND chips >= ?",
                                  (amount, uid, amount))
            if cur.rowcount != 1:
                raise TableError("You do not have enough nabla dollars")
            self.db.execute(
                "INSERT INTO table_stacks (room_id, user_id, stack) VALUES (?, ?, ?) "
                "ON CONFLICT (room_id, user_id) DO UPDATE SET stack = stack + excluded.stack",
                (table_id, uid, amount))

    def return_chips(self, uid: int, table_id: int, amount: int) -> None:
        """Table -> bankroll."""
        with self.db:
            self.db.execute("UPDATE users SET chips = chips + ? WHERE id = ?", (amount, uid))
            self.db.execute("DELETE FROM table_stacks WHERE room_id = ? AND user_id = ?", (table_id, uid))

    def refill(self, uid: int) -> int:
        """Free chips for players who are (nearly) broke."""
        row = self.db.execute("SELECT chips, last_refill FROM users WHERE id = ?", (uid,)).fetchone()
        on_tables = self.db.execute("SELECT COALESCE(SUM(stack), 0) FROM table_stacks WHERE user_id = ?",
                                    (uid,)).fetchone()[0]
        if row["chips"] + on_tables >= config.REFILL_BELOW:
            raise TableError(f"Refills are for players with fewer than ∇{config.REFILL_BELOW:,}")
        wait = row["last_refill"] + config.REFILL_COOLDOWN - int(time.time())
        if wait > 0:
            raise TableError(f"Next refill available in {wait // 60 + 1} min")
        self.db.execute("UPDATE users SET chips = ?, last_refill = ? WHERE id = ?",
                        (config.STARTING_CHIPS, int(time.time()), uid))
        return config.STARTING_CHIPS

    # ------------------------------------------------------------------ hands

    def hand_finished(self, table: Table, ohh: dict, user_ids: dict[str, int], bot_names: set[str]) -> None:
        with self.db:
            history.save_hand(self.db, ohh, room_id=table.id, user_ids=user_ids, bots=bot_names)
            self.db.execute("UPDATE rooms SET hands_played = ? WHERE id = ?", (table.hands_played, table.id))
            for s in table.seats:
                if s and not s.bot:
                    self.db.execute("UPDATE table_stacks SET stack = ? WHERE room_id = ? AND user_id = ?",
                                    (s.stack + s.pending_topup, table.id, s.uid))

    # ------------------------------------------------------------------ lobby

    def lobby_list(self) -> list[dict]:
        owners = {r["id"]: r["username"] for r in self.db.execute("SELECT id, username FROM users")}
        out = []
        for table in self.tables.values():
            entry = table.summary()
            entry["owner"] = owners.get(table.owner_id)
            out.append(entry)
        out.sort(key=lambda t: (-len(t["players"]), t["bb"], t["id"]))
        return out

    def lobby_changed(self) -> None:
        if self._lobby_dirty:
            return
        self._lobby_dirty = True
        try:
            asyncio.get_running_loop().call_later(0.25, self._lobby_flush)
        except RuntimeError:
            self._lobby_dirty = False

    def _lobby_flush(self) -> None:
        self._lobby_dirty = False
        if self.lobby:
            message = {"t": "tables", "tables": self.lobby_list()}
            for conn in self.lobby:
                conn.send(message)

    def create_table(self, owner_id: int, name: str, max_players: int, big_blind: int,
                     min_bb: int, max_bb: int, turn_time: int, allow_bots: bool) -> Table:
        name = " ".join(str(name).split())
        if not 3 <= len(name) <= 24:
            raise TableError("The table name must be 3 to 24 characters long")
        if not 2 <= max_players <= 9:
            raise TableError("A table has 2 to 9 seats")
        if big_blind < 2 or big_blind > 100_000 or big_blind % 2:
            raise TableError("The big blind must be an even number between 2 and 100,000")
        if not (10 <= min_bb <= max_bb <= 1000):
            raise TableError("Buy-in limits must be between 10 and 1000 big blinds")
        if not 8 <= turn_time <= 120:
            raise TableError("The turn timer must be between 8 and 120 seconds")
        owned = self.db.execute("SELECT COUNT(*) FROM rooms WHERE owner_id = ?", (owner_id,)).fetchone()[0]
        if owned >= config.MAX_TABLES_PER_USER and not self.is_admin(owner_id):
            raise TableError(f"You can own at most {config.MAX_TABLES_PER_USER} tables. Delete one first.")
        try:
            cur = self.db.execute(
                "INSERT INTO rooms (name, max_players, small_blind, big_blind, min_buy_in, max_buy_in, "
                "turn_time, allow_bots, owner_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, max_players, big_blind // 2, big_blind, min_bb * big_blind, max_bb * big_blind,
                 turn_time, int(allow_bots), owner_id))
        except sqlite3.IntegrityError:
            raise TableError("There is already a table with this name") from None
        row = self.db.execute("SELECT * FROM rooms WHERE id = ?", (cur.lastrowid,)).fetchone()
        table = self.tables[row["id"]] = Table(self, row)
        self.lobby_changed()
        return table

    def delete_table(self, uid: int, table_id: int) -> None:
        table = self.tables.get(table_id)
        if not table:
            raise TableError("Table not found")
        if table.owner_id != uid and not self.is_admin(uid):
            raise TableError("Only the owner can delete this table")
        if any(s.uid != uid for s in table.humans()):
            raise TableError("Other players are still seated at this table")
        table.close()
        del self.tables[table_id]
        self.db.execute("DELETE FROM rooms WHERE id = ?", (table_id,))
        self.lobby_changed()
