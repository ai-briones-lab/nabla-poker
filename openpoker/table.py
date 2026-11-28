"""Live table runtime: seats, timers, bots and the pacing of what the clients see.

Everything here runs on the event loop without awaiting inside a state change, so no locks
are needed. The engine resolves an action instantly; the resulting events are queued and
presented one by one with small delays (`_present`) so that clients can animate them.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import deque
from dataclasses import dataclass

from . import bots
from .engine import Hand, HandPlayer, IllegalAction, describe_hand

log = logging.getLogger("openpoker.table")

# Seconds the clients get to animate an event before the next one is sent.
DELAYS = {"post": 0.15, "deal": 0.9, "action": 0.4, "refund": 0.15, "collect": 0.55,
          "reveal": 1.6, "street": 0.9, "showdown": 1.4, "win": 0.2}
RUNOUT_STREET_DELAY = 1.9
PAUSE_AFTER_SHOWDOWN = 5.0
PAUSE_AFTER_FOLD = 2.2
AWAY_TURN_TIME = 8
BOT_THINK = (0.9, 2.4)
START_DELAY = 1.5
AWAY_KICK_AFTER = 180


class TableError(Exception):
    pass


class Conn:
    """A websocket peer with an outgoing queue, so that game logic never awaits a send."""

    def __init__(self, uid: int | None, name: str | None):
        self.uid = uid
        self.name = name
        self.queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=400)

    def send(self, message: dict) -> None:
        try:
            self.queue.put_nowait(json.dumps(message, separators=(",", ":")))
        except asyncio.QueueFull:
            pass  # hopelessly slow client; it gets a fresh state on reconnect

    def close(self) -> None:
        try:
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


@dataclass
class Seat:
    uid: int
    name: str
    stack: int
    bot: bots.Personality | None = None
    sitting_out: bool = False
    leaving: bool = False
    pending_topup: int = 0
    timeouts: int = 0
    away_since: float | None = None


class Table:
    def __init__(self, hub, row):
        self.hub = hub
        self.id: int = row["id"]
        self.name: str = row["name"]
        self.sb: int = row["small_blind"]
        self.bb: int = row["big_blind"]
        self.max_seats: int = row["max_players"]
        self.min_buy_in: int = row["min_buy_in"]
        self.max_buy_in: int = row["max_buy_in"]
        self.turn_time: int = row["turn_time"]
        self.allow_bots = bool(row["allow_bots"])
        self.owner_id: int | None = row["owner_id"]
        self.hands_played: int = row["hands_played"]

        self.seats: list[Seat | None] = [None] * self.max_seats
        self.conns: set[Conn] = set()
        self.chat: deque[dict] = deque(maxlen=60)
        self.button: int | None = None
        self.hand: Hand | None = None
        self.hs: dict | None = None            # the hand snapshot clients currently see
        self.settled = False                   # results of the current hand applied to the seats
        self.display_final = False             # the final snapshot has been fully presented
        self.queue: deque[tuple[dict, dict]] = deque()
        self.deadline: float | None = None
        self.turn_total: float = 0
        self._presenter: asyncio.Task | None = None
        self._timer: asyncio.Task | None = None
        self._next: asyncio.Task | None = None
        self._last_chat: dict[int, float] = {}
        self.rng = random.Random()

    # ------------------------------------------------------------------ views

    def seat_of(self, uid: int | None) -> int | None:
        if uid is None:
            return None
        for i, s in enumerate(self.seats):
            if s and s.uid == uid:
                return i
        return None

    def humans(self) -> list[Seat]:
        return [s for s in self.seats if s and not s.bot]

    @property
    def playing(self) -> bool:
        return self.hand is not None and not self.hand.over

    @property
    def presenting(self) -> bool:
        return self._presenter is not None or bool(self.queue)

    def summary(self) -> dict:
        return {
            "id": self.id, "name": self.name, "sb": self.sb, "bb": self.bb,
            "max_seats": self.max_seats, "min_buy_in": self.min_buy_in, "max_buy_in": self.max_buy_in,
            "turn_time": self.turn_time, "allow_bots": self.allow_bots, "owner_id": self.owner_id,
            "hands_played": self.hands_played, "playing": self.playing,
            "players": [{"name": s.name, "stack": s.stack, "bot": bool(s.bot)} for s in self.seats if s],
            "watchers": len(self.conns),
        }

    def view(self, uid: int | None) -> dict:
        """The table as seen by one user: other players' hole cards are hidden."""
        hs = self.hs
        use_hand_stacks = hs is not None and not self.display_final
        my_seat = self.seat_of(uid)
        seats = []
        for i, s in enumerate(self.seats):
            hp = hs["players"].get(i) if hs else None
            if hp and s and s.uid != hp["uid"]:
                hp = None  # somebody new took the seat of a player who left during the hand
            if not s and not hp:
                seats.append(None)
                continue
            entry = {
                "seat": i,
                "uid": s.uid if s else hp["uid"],
                "name": s.name if s else hp["name"],
                "stack": hp["stack"] if hp and (use_hand_stacks or not s) else s.stack,
                "bot": bool(s.bot) if s else False,
                "sitting_out": s.sitting_out if s else False,
                "away": bool(s and s.away_since and not s.bot),
                "leaving": s.leaving if s else False,
                "gone": s is None,
                "in_hand": bool(hp),
            }
            if hp:
                mine = uid is not None and hp["uid"] == uid
                if not hp["cards"] or (hp["folded"] and not mine and not hp["shown"]):
                    cards = None
                elif mine or hp["shown"]:
                    cards = hp["cards"]
                else:
                    cards = ["??", "??"]
                entry.update(
                    bet=hp["bet"], folded=hp["folded"], all_in=hp["all_in"], cards=cards,
                    last=hp["last"], win=hp["win"] if hs["over"] else 0,
                    hand_name=hp["hand_name"] if hp["shown"] else None,
                    best=hp["best"] if hp["shown"] else None,
                    equity=hp["equity"] if hp["shown"] else None,
                )
            seats.append(entry)

        me = None
        if uid is not None:
            me = {"seat": my_seat, "bankroll": self.hub.bankroll(uid), "legal": None, "hint": None}
            if my_seat is not None:
                me["pending_topup"] = self.seats[my_seat].pending_topup
                hp = hs["players"].get(my_seat) if hs else None
                if hp and hp["uid"] == uid and hp["cards"] and not hp["folded"] and len(hs["board"]) >= 3:
                    me["hint"] = describe_hand(hp["cards"] + hs["board"])
                if self.playing and not self.presenting and self.hand.to_act == my_seat:
                    me["legal"] = self.hand.legal(my_seat)

        timer = None
        if self.deadline is not None and self.playing:
            timer = {"seat": self.hand.to_act, "total": int(self.turn_total * 1000),
                     "remaining": max(0, int((self.deadline - time.monotonic()) * 1000))}
        return {
            "id": self.id, "name": self.name, "sb": self.sb, "bb": self.bb, "max_seats": self.max_seats,
            "min_buy_in": self.min_buy_in, "max_buy_in": self.max_buy_in, "turn_time": self.turn_time,
            "allow_bots": self.allow_bots, "owner_id": self.owner_id,
            "seats": seats, "me": me, "timer": timer,
            "hand": None if hs is None else {
                "no": hs["hand_no"], "street": hs["street"], "board": hs["board"], "button": hs["button"],
                "sb_seat": hs["sb_seat"], "bb_seat": hs["bb_seat"], "pots": hs["pots"], "total": hs["total"],
                "current_bet": hs["current_bet"], "over": hs["over"], "runout": hs["runout"],
                "winners": hs["winners"] if hs["over"] else [],
                "to_act": hs["to_act"] if not self.presenting else None,
            },
        }

    def broadcast(self, event: dict | None = None) -> None:
        cache: dict[int | None, dict] = {}
        for conn in self.conns:
            if conn.uid not in cache:
                cache[conn.uid] = self.view(conn.uid)
            conn.send({"t": "state", "ev": event, "s": cache[conn.uid]})

    def send_to(self, uid: int, message: dict) -> None:
        for conn in self.conns:
            if conn.uid == uid:
                conn.send(message)

    # ------------------------------------------------------------------ connections

    def connect(self, conn: Conn) -> None:
        self.conns.add(conn)
        seat = self.seat_of(conn.uid)
        if seat is not None:
            self.seats[seat].away_since = None
        conn.send({"t": "hello", "s": self.view(conn.uid), "chat": list(self.chat)})
        if seat is not None:
            self.broadcast()
        self._maybe_start()
        self.hub.lobby_changed()

    def disconnect(self, conn: Conn) -> None:
        self.conns.discard(conn)
        seat = self.seat_of(conn.uid)
        if seat is not None and not any(c.uid == conn.uid for c in self.conns):
            self.seats[seat].away_since = time.monotonic()
            self.broadcast()
        self.hub.lobby_changed()

    def housekeeping(self) -> None:
        """Stand up players whose connection has been gone for too long."""
        now = time.monotonic()
        for s in list(self.seats):
            if s and not s.bot and s.away_since and now - s.away_since > AWAY_KICK_AFTER:
                self.stand(s.uid)

    # ------------------------------------------------------------------ seating

    def sit(self, uid: int, name: str, seat: int, buy_in: int) -> None:
        if self.seat_of(uid) is not None:
            raise TableError("You are already seated at this table")
        if not 0 <= seat < self.max_seats or self.seats[seat] is not None:
            raise TableError("That seat is taken")
        if not self.min_buy_in <= buy_in <= self.max_buy_in:
            raise TableError(f"The buy-in must be between {self.min_buy_in} and {self.max_buy_in}")
        self.hub.move_chips(uid, self.id, buy_in)
        self.seats[seat] = Seat(uid=uid, name=name, stack=buy_in)
        self._system(f"{name} joined the table")
        self.broadcast({"k": "sit", "seat": seat})
        self.hub.lobby_changed()
        self._maybe_start()

    def top_up(self, uid: int, amount: int) -> None:
        seat = self.seat_of(uid)
        if seat is None:
            raise TableError("You are not seated")
        s = self.seats[seat]
        if amount <= 0 or s.stack + s.pending_topup + amount > self.max_buy_in:
            raise TableError(f"You can have at most ∇{self.max_buy_in:,} on this table")
        self.hub.move_chips(uid, self.id, amount)
        in_hand = self.playing and seat in self.hand.by_seat and self.hand.by_seat[seat].uid == uid
        if in_hand:
            s.pending_topup += amount
        else:
            s.stack += amount
            s.sitting_out = False
        self.broadcast()
        self._maybe_start()

    def set_sitting_out(self, uid: int, value: bool) -> None:
        seat = self.seat_of(uid)
        if seat is None:
            raise TableError("You are not seated")
        s = self.seats[seat]
        if not value and s.stack + s.pending_topup <= 0:
            raise TableError("Top up before sitting back in")
        s.sitting_out = value
        s.timeouts = 0
        self.broadcast()
        self._maybe_start()

    def _live_in_hand(self, seat: int):
        """The seat's player in the hand being played, or None once he has no cards to play."""
        hp = self.hand.by_seat.get(seat) if self.playing else None
        return hp if hp and hp.uid == self.seats[seat].uid and not hp.folded else None

    def set_leaving(self, uid: int, value: bool) -> None:
        """Leave when the current hand ends, playing it to the end instead of folding it."""
        seat = self.seat_of(uid)
        if seat is None:
            return
        if value and not self._live_in_hand(seat):
            self.stand(uid)
            return
        self.seats[seat].leaving = value
        self.broadcast()

    def stand(self, uid: int) -> None:
        seat = self.seat_of(uid)
        if seat is None:
            return
        s = self.seats[seat]
        hp = self.hand.by_seat.get(seat) if self.playing else None
        if hp and hp.uid == uid and not hp.folded:
            if hp.all_in:
                # Still in for the pot: the seat is released when the hand ends.
                s.leaving = True
                self.broadcast()
                return
            before = self.hand.to_act
            self.hand.forfeit(seat)
            if self.hand.over or self.hand.to_act != before:
                self._cancel_timer()
        if hp and hp.uid == uid:
            s.stack = hp.stack  # a folded player's stack is final
        self._release(seat)
        self._pump()
        self.broadcast({"k": "stand", "seat": seat})

    def _release(self, seat: int) -> None:
        s = self.seats[seat]
        self.seats[seat] = None
        if not s.bot:
            self.hub.return_chips(s.uid, self.id, s.stack + s.pending_topup)
            self.send_to(s.uid, {"t": "left", "chips": s.stack + s.pending_topup})
        self._system(f"{s.name} left the table")
        self.hub.lobby_changed()

    def add_bot(self, uid: int, seat: int) -> None:
        if not self.allow_bots:
            raise TableError("Bots are not allowed at this table")
        if uid != self.owner_id and self.seat_of(uid) is None and not self.hub.is_admin(uid):
            raise TableError("Sit down first to invite a bot")
        if not 0 <= seat < self.max_seats or self.seats[seat] is not None:
            raise TableError("That seat is taken")
        taken = {s.name for s in self.seats if s}
        free = [n for n in bots.NAMES if f"Bot {n}" not in taken]
        name = f"Bot {self.rng.choice(free)}"
        stack = min(self.max_buy_in, max(self.min_buy_in, 100 * self.bb))
        self.seats[seat] = Seat(uid=self.hub.next_bot_uid(), name=name, stack=stack,
                                bot=self.rng.choice(bots.PERSONALITIES))
        self.broadcast({"k": "sit", "seat": seat})
        self.hub.lobby_changed()
        self._maybe_start()

    def remove_bot(self, uid: int, seat: int, keep: bool = False) -> None:
        """Remove a bot once it has no cards left to play; `keep` withdraws a pending removal.

        A removal never folds the bot's hand: that would hand the pot to whoever asked for it.
        """
        if uid != self.owner_id and self.seat_of(uid) is None and not self.hub.is_admin(uid):
            raise TableError("Sit down first to remove a bot")
        s = self.seats[seat] if 0 <= seat < self.max_seats else None
        if not s or not s.bot:
            raise TableError("There is no bot on that seat")
        self.set_leaving(s.uid, not keep)

    # ------------------------------------------------------------------ chat

    def _system(self, text: str) -> None:
        message = {"t": "chat", "system": True, "text": text, "ts": int(time.time())}
        self.chat.append(message)
        for conn in self.conns:
            conn.send(message)

    def say(self, uid: int, name: str, text: str) -> None:
        text = " ".join(str(text).split())[:200]
        now = time.monotonic()
        if not text or now - self._last_chat.get(uid, 0) < 0.4:
            return
        self._last_chat[uid] = now
        message = {"t": "chat", "name": name, "seat": self.seat_of(uid), "text": text, "ts": int(time.time())}
        self.chat.append(message)
        for conn in self.conns:
            conn.send(message)

    # ------------------------------------------------------------------ playing

    def act(self, uid: int, action: str, amount: int | None = None) -> None:
        seat = self.seat_of(uid)
        if seat is None or not self.playing or self.presenting or self.hand.to_act != seat:
            raise TableError("It is not your turn")
        try:
            self.hand.act(seat, action, amount)
        except IllegalAction as exc:
            raise TableError(str(exc)) from None
        self.seats[seat].timeouts = 0
        self._cancel_timer()
        self._pump()

    def show_cards(self, uid: int) -> None:
        seat = self.seat_of(uid)
        hp = self.hs["players"].get(seat) if self.hs and seat is not None else None
        if not hp or hp["uid"] != uid or not self.display_final or hp["shown"] or not hp["cards"]:
            return
        hp["shown"] = True
        if len(self.hs["board"]) >= 3:
            hp["hand_name"] = describe_hand(hp["cards"] + self.hs["board"])
        self.broadcast({"k": "show", "seat": seat})

    def _cancel_timer(self) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.deadline = None

    def _pump(self) -> None:
        """Queue what the engine produced and make sure it gets presented."""
        if not self.hand:
            return
        self.queue.extend(self.hand.drain())
        if self.hand.over and not self.settled:
            self._settle()
        if self.queue and self._presenter is None:
            self._presenter = asyncio.create_task(self._present())

    async def _present(self) -> None:
        try:
            while self.queue:
                event, snapshot = self.queue.popleft()
                self.hs = snapshot
                kind = event["k"]
                if kind in ("start", "turn"):
                    continue
                self.broadcast(event)
                delay = DELAYS.get(kind, 0.3)
                if kind == "street" and snapshot["runout"]:
                    delay = RUNOUT_STREET_DELAY
                await asyncio.sleep(delay)
        except Exception:
            log.exception("presenter failed on table %s", self.id)
            self.queue.clear()
        finally:
            self._presenter = None
        self._after_presentation()

    def _after_presentation(self) -> None:
        if self.hand is None:
            return
        if self.hand.over:
            self.display_final = True
            # Only now, so that a leaving player sees the end of the hand from his seat.
            self._release_leaving()
            self.broadcast()
            pause = PAUSE_AFTER_SHOWDOWN if self.hand.showdown or self.hand.runout else PAUSE_AFTER_FOLD
            self._schedule_next(pause)
        else:
            self._arm_turn()

    def _arm_turn(self) -> None:
        if self._timer and not self._timer.done():
            self.broadcast()
            return
        seat = self.hand.to_act
        s = self.seats[seat]
        hand_no = self.hand.hand_no
        if s is None:
            # cannot normally happen (leaving players are folded first); keep the game moving
            self._timer = asyncio.create_task(self._timeout(seat, hand_no, 0))
        elif s.bot:
            self.deadline = None
            self._timer = asyncio.create_task(self._bot_turn(seat, hand_no))
        else:
            self.turn_total = AWAY_TURN_TIME if s.away_since else self.turn_time
            self.deadline = time.monotonic() + self.turn_total
            self._timer = asyncio.create_task(self._timeout(seat, hand_no, self.turn_total + 0.8))
        self.broadcast()

    async def _timeout(self, seat: int, hand_no: int, delay: float) -> None:
        await asyncio.sleep(delay)
        self._timer = None
        self.deadline = None
        if not self.playing or self.hand.hand_no != hand_no or self.hand.to_act != seat:
            return
        legal = self.hand.legal(seat)
        self.hand.act(seat, "check" if legal["can_check"] else "fold")
        s = self.seats[seat]
        if s:
            s.timeouts += 1
            if s.timeouts >= 2 and not s.sitting_out:
                s.sitting_out = True
                self._system(f"{s.name} is sitting out")
        self._pump()

    async def _bot_turn(self, seat: int, hand_no: int) -> None:
        await asyncio.sleep(self.rng.uniform(*BOT_THINK))
        self._timer = None
        if not self.playing or self.hand.hand_no != hand_no or self.hand.to_act != seat:
            return
        hand = self.hand
        p = hand.by_seat[seat]
        legal = hand.legal(seat)
        opponents = sum(1 for q in hand.players if not q.folded) - 1
        try:
            action, amount = bots.decide(p.cards, hand.board, legal, sum(q.total for q in hand.players),
                                         self.bb, opponents, self.seats[seat].bot, self.rng)
            hand.act(seat, action, amount)
        except Exception:
            log.exception("bot failed, folding")
            hand.act(seat, "check" if legal["can_check"] else "fold")
        self._pump()

    def _settle(self) -> None:
        """Apply the result of the finished hand to the seats and store the hand."""
        self.settled = True
        hand = self.hand
        user_ids, bot_names = {}, set()
        for p in hand.players:
            s = self.seats[p.seat]
            if s and s.uid == p.uid:
                s.stack = p.stack
                if s.bot:
                    bot_names.add(p.name)
                else:
                    user_ids[p.name] = p.uid
            elif p.uid > 0:
                user_ids[p.name] = p.uid
            else:
                bot_names.add(p.name)
        self.hands_played += 1
        try:
            self.hub.hand_finished(self, hand.to_ohh(), user_ids, bot_names)
        except Exception:
            log.exception("could not store hand %s of table %s", hand.hand_no, self.id)
        self.hub.lobby_changed()

    def _release_leaving(self) -> None:
        for i, s in enumerate(self.seats):
            if s and s.leaving:
                self._release(i)

    def _schedule_next(self, delay: float) -> None:
        if self._next is None:
            self._next = asyncio.create_task(self._start_later(delay))

    async def _start_later(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            self._next = None
            self._start_hand()
        except Exception:
            self._next = None
            log.exception("could not start a hand on table %s", self.id)

    def _maybe_start(self) -> None:
        if not self.playing and not self.presenting:
            self._schedule_next(START_DELAY)

    def _start_hand(self) -> None:
        if self.playing or self.presenting:
            return
        self._release_leaving()
        for s in self.seats:
            if not s:
                continue
            if s.pending_topup:
                s.stack += s.pending_topup
                s.pending_topup = 0
            if s.stack <= 0:
                if s.bot:
                    s.stack = min(self.max_buy_in, max(self.min_buy_in, 100 * self.bb))
                else:
                    s.sitting_out = True
        ready = [i for i, s in enumerate(self.seats) if s and not s.sitting_out and s.stack > 0]
        humans_ready = any(not self.seats[i].bot for i in ready)
        if len(ready) < 2 or not (humans_ready or self.conns):
            had_hand = self.hs is not None
            self.hand = self.hs = None
            self.display_final = False
            if had_hand:
                self.broadcast()
            return

        if self.button is None:
            self.button = self.rng.choice(ready)
        else:
            self.button = next((i for i in ready if i > self.button), ready[0])
        players = [HandPlayer(seat=i, uid=self.seats[i].uid, name=self.seats[i].name, stack=self.seats[i].stack)
                   for i in ready]
        self.hand = Hand(players, self.button, self.sb, self.bb, hand_no=self.hands_played + 1,
                         table_name=self.name, table_size=self.max_seats)
        self.settled = False
        self.display_final = False
        self.hand.start()
        self._pump()
        self.hub.lobby_changed()

    def close(self) -> None:
        """Shut the table down, returning every stack to its owner."""
        for task in (self._presenter, self._timer, self._next):
            if task:
                task.cancel()
        for i, s in enumerate(self.seats):
            if s:
                self._release(i)
        for conn in list(self.conns):
            conn.send({"t": "closed"})
            conn.close()
