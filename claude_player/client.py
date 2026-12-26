"""The Claude player as a network client: it logs in, watches the lobby and plays over the same
HTTP and websocket API as the browser, so it has exactly what a human user has."""
from __future__ import annotations

import asyncio
import http.cookiejar
import json
import logging
import time
import urllib.error
import urllib.request
from collections import deque

import websockets

from .brain import Brain

log = logging.getLogger("claude_player")

SAFETY_MARGIN = 4.0     # seconds of the turn clock kept for the network and the fallback
EARLIER_HANDS = 12
CHAT_PAUSE = 1.0         # wait this long for more lines before answering the chat


def pick_table(tables: list[dict], me: str) -> dict | None:
    """The table to play at: one with a human, preferring where we already sit, then the busiest."""
    best = None
    for t in tables:
        names = [p["name"] for p in t["players"]]
        humans = sum(1 for p in t["players"] if not p["bot"] and p["name"] != me)
        if not humans or (me not in names and len(names) >= t["max_seats"]):
            continue
        rank = (me in names, humans, -t["id"])
        if best is None or rank > best[0]:
            best = (rank, t)
    return best[1] if best else None


def active_humans(seats: list[dict | None], my_uid: int | None) -> list[dict]:
    """The other people really playing: seated and dealt in, or still holding cards in this hand."""
    return [s for s in seats if s and not s["bot"] and not s["gone"] and s["uid"] != my_uid
            and (not s["sitting_out"] or (s["in_hand"] and not s.get("folded")))]


def buy_in(table: dict, bankroll: int, big_blinds: int = 100) -> int:
    """How much to bring: 100 big blinds when the table and the bankroll allow it; 0 if we cannot sit."""
    amount = min(max(table["min_buy_in"], big_blinds * table["bb"]), table["max_buy_in"], bankroll)
    return amount if amount >= table["min_buy_in"] else 0


class Player:
    def __init__(self, url: str, username: str, password: str, brain: Brain, alone_grace: float = 30.0,
                 idle_retry: float = 30.0, company_grace: float = 600.0):
        self.url = url.rstrip("/")
        self.ws_url = self.url.replace("http", "ws", 1)
        self.username, self.password, self.brain = username, password, brain
        self.alone_grace = alone_grace
        self.company_grace = company_grace      # the same with somebody sitting out, who may want to talk
        self.dismissed: dict[int, set[str]] = {}  # by table id: the players who asked us to leave
        self.idle_retry = idle_retry            # how long to stay away from a table where nobody plays
        self.idle_until: dict[int, float] = {}  # by table id; the lobby does not say who sits out
        self.jar = http.cookiejar.CookieJar()
        self.http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    # ------------------------------------------------------------------ HTTP

    def _api(self, path: str, data: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.url + path, data=None if data is None else json.dumps(data).encode(),
            headers={"Content-Type": "application/json"})
        try:
            return json.load(self.http.open(request, timeout=15))
        except urllib.error.HTTPError as exc:
            return {"error": json.load(exc).get("error", str(exc))}

    async def api(self, path: str, data: dict | None = None) -> dict:
        return await asyncio.to_thread(self._api, path, data)

    async def login(self) -> None:
        answer = await self.api("/api/login", {"username": self.username, "password": self.password})
        if "user" not in answer:
            raise RuntimeError(f"login failed: {answer.get('error')}")

    @property
    def cookie(self) -> str:
        return "; ".join(f"{c.name}={c.value}" for c in self.jar)

    async def bankroll(self) -> int:
        """Chips available to bring to a table, taking the free refill when the site offers it."""
        user = (await self.api("/api/me"))["user"]
        if user["can_refill"]:
            refilled = await self.api("/api/refill", {})
            if "user" in refilled:
                log.info("took the free refill")
                user = refilled["user"]
        return user["chips"]

    # ------------------------------------------------------------------ lobby

    def unwelcome(self, table: dict) -> bool:
        """Whether somebody who asked us to leave this table is still there."""
        if self.dismissed.get(table["id"], set()) & {p["name"] for p in table["players"]}:
            return True
        self.dismissed.pop(table["id"], None)
        return False

    async def find_table(self) -> int:
        async with websockets.connect(self.ws_url + "/ws/lobby") as ws:
            tables: list[dict] = []
            while True:
                try:
                    message = json.loads(await asyncio.wait_for(ws.recv(), self.idle_retry))
                    tables = message.get("tables", tables)
                except asyncio.TimeoutError:
                    pass  # look again: a refill may be available, or an idle table active again
                now = time.monotonic()
                table = pick_table([t for t in tables if self.idle_until.get(t["id"], 0) <= now
                                    and not self.unwelcome(t)], self.username)
                if not table:
                    continue
                seated = any(p["name"] == self.username for p in table["players"])
                if seated or buy_in(table, await self.bankroll()):
                    return table["id"]
                log.info("cannot afford '%s' right now", table["name"])

    # ------------------------------------------------------------------ table

    async def play(self, table_id: int) -> None:
        async with websockets.connect(f"{self.ws_url}/ws/table/{table_id}",
                                      additional_headers={"Cookie": self.cookie}) as ws:
            session = TableSession(self, ws)
            ticker = asyncio.create_task(session.keep_alive())
            try:
                async for raw in ws:
                    if await session.handle(json.loads(raw)):
                        return
            finally:
                ticker.cancel()
                for task in (session.thinking, session.talking):
                    if task:
                        task.cancel()

    async def run(self) -> None:
        while True:
            try:
                await self.login()
                table_id = await self.find_table()
                await self.play(table_id)
            except (OSError, websockets.WebSocketException, RuntimeError, asyncio.TimeoutError) as exc:
                log.warning("connection problem (%r), retrying", exc)
                await asyncio.sleep(5)


class TableSession:
    def __init__(self, player: Player, ws):
        self.player, self.ws = player, ws
        self.state: dict | None = None
        self.hand_log: list[str] = []
        self.hand_no: int | None = None
        self.my_cards = ""
        self.earlier: deque[str] = deque(maxlen=EARLIER_HANDS)
        self.chat: deque[str] = deque(maxlen=20)
        self.unanswered: list[dict] = []    # chat messages from the others
        self.last_chat = 0.0
        self.thinking: asyncio.Task | None = None
        self.talking: asyncio.Task | None = None
        self.decided = None            # the turn we already answered
        self.awaiting_ack = False
        self.sat = False
        self.rebuying = False
        self.alone_since: float | None = None
        self.last_toggle = 0.0

    async def send(self, **message) -> None:
        await self.ws.send(json.dumps(message))

    async def keep_alive(self) -> None:
        while True:
            await asyncio.sleep(5)
            await self.send(a="ping")
            if self.state:
                await self.housekeeping()

    def name(self, seat: int) -> str:
        entry = self.state["seats"][seat]
        return entry["name"] if entry else f"seat {seat}"

    def my_seat(self) -> dict | None:
        index = self.state["me"]["seat"]
        return None if index is None else self.state["seats"][index]

    # ------------------------------------------------------------------ messages

    async def handle(self, m: dict) -> bool:
        """Process one server message. True means we are done with this table."""
        kind = m["t"]
        if kind in ("left", "closed"):
            log.info("left the table%s", f" with {m['chips']}" if "chips" in m else "")
            return True
        if kind == "chat":
            if not m.get("system"):
                if m.get("name") == self.player.username:
                    self.chat.append(f"you: {m['text']}")
                else:
                    self.hear(m)
            return False
        if kind == "error":
            log.warning("server said: %s", m["msg"])
            if not self.state or not self.my_seat():
                return True  # could not sit down
            legal = self.state["me"]["legal"]
            if self.awaiting_ack and legal:
                self.awaiting_ack = False
                await self.send(a="act", action="check" if legal["can_check"] else "fold")
            return False
        if kind not in ("hello", "state"):
            return False

        self.state = m["s"]
        self.awaiting_ack = False
        if kind == "hello":
            self.chat.extend(f"{c.get('name')}: {c['text']}" for c in m.get("chat", [])[-4:] if not c.get("system"))
            if self.state["me"] is None:
                raise RuntimeError("the session is not logged in")
            if not self.my_seat():
                if not active_humans(self.state["seats"], None):
                    self.player.idle_until[self.state["id"]] = time.monotonic() + self.player.idle_retry
                    return True
                if not await self.sit_down():
                    return True
        if m.get("ev"):
            self.record(m["ev"])
        await self.housekeeping()
        if self.state["me"]["legal"]:
            self.start_thinking()
        return False

    async def sit_down(self) -> bool:
        s = self.state
        free = [i for i, seat in enumerate(s["seats"]) if seat is None]
        amount = buy_in(s, s["me"]["bankroll"])
        if not free or not amount:
            return False
        log.info("sitting down at '%s' (%s/%s) with %s", s["name"], s["sb"], s["bb"], amount)
        await self.send(a="sit", seat=free[0], buy_in=amount)
        return True

    async def housekeeping(self) -> None:
        """Rebuy when broke, sit out while no human is playing, and leave when that lasts."""
        s, mine = self.state, self.my_seat()
        if not mine:
            return
        hand = s["hand"]
        between_hands = hand is None or hand["over"] or not mine["in_hand"] or mine.get("folded")
        if active_humans(s["seats"], mine["uid"]):
            self.alone_since = None
        else:
            self.alone_since = self.alone_since or time.monotonic()
            company = any(x and not x["bot"] and not x["gone"] and x["uid"] != mine["uid"] for x in s["seats"])
            grace = self.player.company_grace if company else self.player.alone_grace
            if between_hands and time.monotonic() - max(self.alone_since, self.last_chat) > grace:
                log.info("nobody left to play with, standing up")
                self.alone_since = None
                await self.send(a="stand")
                return
            if not mine["sitting_out"]:
                await self.toggle_sitting_out(True)
            return

        if mine["stack"] > 0:
            self.rebuying = False
            if mine["sitting_out"]:
                await self.toggle_sitting_out(False)
        elif between_hands and not self.rebuying and not s["me"].get("pending_topup"):
            self.rebuying = True
            amount = buy_in(s, await self.player.bankroll())
            if amount:
                log.info("busted, bringing another %s", amount)
                await self.send(a="topup", amount=amount)
            else:
                log.info("busted and out of chips, standing up")
                await self.send(a="stand")

    async def toggle_sitting_out(self, value: bool) -> None:
        if time.monotonic() - self.last_toggle > 2:  # else at the next state or ping
            self.last_toggle = time.monotonic()
            await self.send(a="sitout", value=value)

    # ------------------------------------------------------------------ talking

    def hear(self, m: dict) -> None:
        self.unanswered.append(m)
        self.last_chat = time.monotonic()
        if self.state and self.my_seat() and not (self.talking and not self.talking.done()):
            self.talking = asyncio.create_task(self.talk())

    async def talk(self) -> None:
        """Answer the chat, one model call at a time however fast people write."""
        while self.unanswered:
            await asyncio.sleep(CHAT_PAUSE)
            heard, self.unanswered = self.unanswered, []
            askers = {m["name"] for m in heard if m.get("seat") is not None}
            new = [f"{m['name']}{'' if m['name'] in askers else ' (watching, not a player)'}: {m['text']}"
                   for m in heard]
            before = list(self.chat)
            self.chat.extend(new)
            try:
                say, leave = await self.player.brain.converse(
                    self.state, list(self.hand_log), list(self.earlier), before, new[-10:])
            except Exception as exc:
                log.warning("could not answer the chat (%r)", exc)
                continue
            if say:
                await self.send(a="chat", text=say)
            if leave and askers:
                log.info("asked to leave, standing up after the hand")
                self.player.dismissed[self.state["id"]] = askers
                await self.send(a="stand", after_hand=True)

    # ------------------------------------------------------------------ the hand as text

    def record(self, ev: dict) -> None:
        s, kind = self.state, ev["k"]
        hand = s["hand"]
        if hand and hand["no"] != self.hand_no:
            if self.hand_log:
                held = f" (you held {self.my_cards})" if self.my_cards else " (you were not in it)"
                self.earlier.append(f"Hand #{self.hand_no}{held}: " + "; ".join(self.hand_log))
            self.hand_no, self.hand_log, self.my_cards = hand["no"], [], ""
        add = self.hand_log.append
        if kind == "post":
            add(f"{self.name(ev['seat'])} posts {'small' if ev['blind'] == 'sb' else 'big'} blind {ev['amount']}")
        elif kind == "deal":
            mine = self.my_seat()
            self.my_cards = " ".join(mine["cards"]) if mine and mine.get("cards") else ""
        elif kind == "action":
            what = ev["act"]
            if what in ("bet", "raise"):
                what += f" to {ev['to']}"
            elif what == "call":
                what += f" {ev['amount']}"
            add(f"{self.name(ev['seat'])} {what}{' (all-in)' if ev.get('all_in') else ''}")
        elif kind == "street":
            add(f"{ev['street']} {' '.join(ev['cards'])} (pot {hand['total']})")
        elif kind in ("showdown", "reveal", "show"):
            for x in s["seats"]:
                if x and x.get("cards") and "??" not in x["cards"]:
                    line = f"{x['name']} shows {' '.join(x['cards'])}"
                    if line not in self.hand_log:
                        add(line)
        elif kind == "win":
            for w in ev["wins"]:
                add(f"{self.name(w['seat'])} wins {w['amount']}")

    # ------------------------------------------------------------------ deciding

    def turn_key(self) -> tuple:
        hand, mine = self.state["hand"], self.my_seat()
        return hand["no"], hand["street"], hand["current_bet"], mine["bet"]

    def start_thinking(self) -> None:
        key = self.turn_key()
        if key == self.decided or (self.thinking and not self.thinking.done()):
            return
        self.decided = key
        self.thinking = asyncio.create_task(self.think(key, self.state))

    async def think(self, key: tuple, state: dict) -> None:
        try:
            timer = state["timer"]
            left = timer["remaining"] / 1000 if timer else state["turn_time"]
            action, amount, say = await self.player.brain.decide(
                state, list(self.hand_log), list(self.earlier), list(self.chat), left - SAFETY_MARGIN)
            if not self.state["me"]["legal"] or self.turn_key() != key:
                return  # the clock ran out first
            log.info("hand #%s %s: %s %s", key[0], key[1], action, amount or "")
            self.awaiting_ack = True
            await self.send(a="act", action=action, amount=amount)
            if say:
                await self.send(a="chat", text=say)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("could not act")
