"""No-limit Texas hold'em hand engine.

One `Hand` object plays exactly one hand. It is synchronous and free of I/O: the table
runtime feeds it actions and replays the `(event, snapshot)` pairs it produces to the
clients. Chips are integers, so pots always add up.
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .cards import best_five, describe_hand, equities, hand_rank, new_deck

STREETS = ("preflop", "flop", "turn", "river")
_OHH_STREET = {"preflop": "Preflop", "flop": "Flop", "turn": "Turn", "river": "River"}
_OHH_ACTION = {"fold": "Fold", "check": "Check", "call": "Call", "bet": "Bet", "raise": "Raise"}


class IllegalAction(Exception):
    pass


@dataclass
class HandPlayer:
    seat: int
    uid: int
    name: str
    stack: int
    start_stack: int = 0
    bet: int = 0        # chips committed on the current street
    total: int = 0      # chips committed in the whole hand
    folded: bool = False
    all_in: bool = False
    acted: bool = False  # has acted since the last full raise
    cards: list[str] = field(default_factory=list)
    shown: bool = False
    last: str | None = None
    win: int = 0
    hand_name: str | None = None
    best: list[str] | None = None
    equity: float | None = None

    def __post_init__(self):
        self.start_stack = self.stack


class Hand:
    def __init__(self, players: list[HandPlayer], button_seat: int, small_blind: int, big_blind: int,
                 hand_no: int = 0, table_name: str = "", table_size: int = 9,
                 deck: list[str] | None = None, rng: random.Random | None = None):
        if len(players) < 2:
            raise ValueError("A hand needs at least two players")
        self.players = sorted(players, key=lambda p: p.seat)
        self.by_seat = {p.seat: p for p in self.players}
        if button_seat not in self.by_seat:
            raise ValueError("The button must be on a player in the hand")
        self.button = button_seat
        self.sb, self.bb = small_blind, big_blind
        self.hand_no = hand_no
        self.table_name = table_name
        self.table_size = table_size
        self.rng = rng
        self.deck = deck if deck is not None else new_deck(rng)
        self.board: list[str] = []
        self.street = "preflop"
        self.current_bet = 0
        self.min_raise = big_blind
        self.to_act: int | None = None
        self.last_aggressor: int | None = None
        self.runout = False
        self.over = False
        self.showdown = False
        self.winners: list[dict] = []
        self.started_at = datetime.now(timezone.utc)
        self.events: list[tuple[dict, dict]] = []
        self._rounds: list[dict] = [{"id": 0, "street": "Preflop", "cards": [], "actions": []}]
        self._final_pots: list[dict] = []

        order = self._clockwise_from(button_seat)
        if len(self.players) == 2:
            self.sb_seat, self.bb_seat = button_seat, order[0].seat
        else:
            self.sb_seat, self.bb_seat = order[0].seat, order[1].seat

    # ------------------------------------------------------------------ helpers

    def _clockwise_from(self, seat: int) -> list[HandPlayer]:
        """Players in clockwise order starting with the one after `seat`."""
        after = [p for p in self.players if p.seat > seat]
        before = [p for p in self.players if p.seat <= seat]
        return after + before

    def _live(self) -> list[HandPlayer]:
        return [p for p in self.players if not p.folded]

    def _emit(self, kind: str, **data) -> None:
        self.events.append(({"k": kind, **data}, self.snapshot()))

    def _log(self, seat: int, action: str, amount: int = 0, all_in: bool = False, cards=None) -> None:
        actions = self._rounds[-1]["actions"]
        entry = {"action_id": len(actions), "player_id": self.by_seat[seat].uid, "action": action}
        if amount:
            entry["amount"] = amount
        if all_in:
            entry["is_allin"] = True
        if cards:
            entry["cards"] = list(cards)
        actions.append(entry)

    def drain(self) -> list[tuple[dict, dict]]:
        events, self.events = self.events, []
        return events

    # ------------------------------------------------------------------ state

    def pots(self) -> list[dict]:
        """Main and side pots built from the chips already collected from previous streets."""
        contrib = {p.seat: p.total - p.bet for p in self.players}
        levels = sorted({contrib[p.seat] for p in self._live() if contrib[p.seat] > 0})
        pots: list[dict] = []
        prev = 0
        for level in levels:
            amount = sum(min(c, level) - min(c, prev) for c in contrib.values())
            eligible = [p.seat for p in self._live() if contrib[p.seat] >= level]
            if pots and pots[-1]["eligible"] == eligible:
                pots[-1]["amount"] += amount
            elif amount:
                pots.append({"amount": amount, "eligible": eligible})
            prev = level
        leftover = sum(max(c - prev, 0) for c in contrib.values())
        if leftover:
            if pots:
                pots[-1]["amount"] += leftover
            else:
                pots.append({"amount": leftover, "eligible": [p.seat for p in self._live()]})
        return pots

    def snapshot(self) -> dict:
        return {
            "hand_no": self.hand_no,
            "street": self.street,
            "board": list(self.board),
            "button": self.button,
            "sb_seat": self.sb_seat,
            "bb_seat": self.bb_seat,
            "to_act": self.to_act,
            "current_bet": self.current_bet,
            "over": self.over,
            "runout": self.runout,
            "showdown": self.showdown,
            "pots": self.pots(),
            "total": sum(p.total for p in self.players),
            "winners": copy.deepcopy(self.winners),
            "players": {
                p.seat: {
                    "uid": p.uid, "name": p.name, "stack": p.stack, "bet": p.bet, "total": p.total,
                    "folded": p.folded, "all_in": p.all_in, "cards": list(p.cards), "shown": p.shown,
                    "last": p.last, "win": p.win, "hand_name": p.hand_name, "best": p.best,
                    "equity": p.equity,
                }
                for p in self.players
            },
        }

    def _target(self, p: HandPlayer) -> int:
        """The street bet `p` has to match. Nobody has to call more than opponents can win."""
        others = [q for q in self._live() if q is not p]
        if any(not q.all_in for q in others):
            return self.current_bet
        return min(self.current_bet, max((q.bet for q in others), default=0))

    def _needs_action(self, p: HandPlayer) -> bool:
        if p.folded or p.all_in:
            return False
        if p.bet < self._target(p):
            return True
        if p.acted:
            return False
        return any(not q.all_in for q in self._live() if q is not p)

    def legal(self, seat: int | None = None) -> dict | None:
        """Legal options for the player to act. Raise amounts are street totals ("raise to")."""
        if self.over or self.to_act is None:
            return None
        seat = self.to_act if seat is None else seat
        if seat != self.to_act:
            return None
        p = self.by_seat[seat]
        to_call = min(max(self._target(p) - p.bet, 0), p.stack)
        max_to = p.bet + p.stack
        others_can_act = any(not q.all_in for q in self._live() if q is not p)
        can_raise = (not p.acted) and others_can_act and p.stack > to_call
        min_to = min(self.current_bet + self.min_raise, max_to) if can_raise else None
        return {
            "seat": seat,
            "to_call": to_call,
            "can_check": to_call == 0,
            "can_raise": can_raise,
            "min_to": min_to,
            "max_to": max_to if can_raise else None,
            "is_bet": self.current_bet == 0,
        }

    # ------------------------------------------------------------------ flow

    def start(self) -> None:
        self._emit("start")
        for seat, kind, amount in ((self.sb_seat, "sb", self.sb), (self.bb_seat, "bb", self.bb)):
            p = self.by_seat[seat]
            paid = min(amount, p.stack)
            self._commit(p, paid)
            p.last = "allin" if p.all_in else kind
            self._log(seat, "Post SB" if kind == "sb" else "Post BB", paid, p.all_in)
            self._emit("post", seat=seat, amount=paid, blind=kind)
        self.current_bet = self.bb
        for p in self._clockwise_from(self.button):
            p.cards = [self.deck.pop(), self.deck.pop()]
            self._log(p.seat, "Dealt Cards", cards=p.cards)
        self._emit("deal")
        self._advance(self.bb_seat)

    def _commit(self, p: HandPlayer, amount: int) -> None:
        p.stack -= amount
        p.bet += amount
        p.total += amount
        if p.stack == 0:
            p.all_in = True

    def act(self, seat: int, action: str, amount: int | None = None) -> None:
        legal = self.legal(seat)
        if legal is None:
            raise IllegalAction("It is not your turn")
        p = self.by_seat[seat]

        if action == "fold":
            p.folded = True
            p.last = "fold"
            self._log(seat, "Fold")
            self._emit("action", seat=seat, act="fold", amount=0)
        elif action == "check":
            if not legal["can_check"]:
                raise IllegalAction("You cannot check, there is a bet to call")
            p.last = "check"
            self._log(seat, "Check")
            self._emit("action", seat=seat, act="check", amount=0)
        elif action == "call":
            if legal["can_check"]:
                raise IllegalAction("There is nothing to call")
            paid = legal["to_call"]
            self._commit(p, paid)
            p.last = "allin" if p.all_in else "call"
            self._log(seat, "Call", paid, p.all_in)
            self._emit("action", seat=seat, act="call", amount=paid, to=p.bet, all_in=p.all_in)
        elif action in ("bet", "raise"):
            if not legal["can_raise"]:
                raise IllegalAction("You cannot raise here")
            if amount is None:
                raise IllegalAction("A bet needs an amount")
            to = min(int(amount), legal["max_to"])
            if to < legal["min_to"]:
                raise IllegalAction(f"The minimum is {legal['min_to']}")
            kind = "bet" if legal["is_bet"] else "raise"
            raise_size = to - self.current_bet
            paid = to - p.bet
            self._commit(p, paid)
            if raise_size >= self.min_raise:
                # A full raise reopens the betting for everybody else.
                self.min_raise = raise_size
                for q in self.players:
                    q.acted = False
            self.current_bet = to
            self.last_aggressor = seat
            p.last = "allin" if p.all_in else kind
            self._log(seat, _OHH_ACTION[kind], paid, p.all_in)
            self._emit("action", seat=seat, act=kind, amount=paid, to=to, all_in=p.all_in)
        else:
            raise IllegalAction(f"Unknown action {action!r}")

        p.acted = True
        self._advance(seat)

    def forfeit(self, seat: int) -> None:
        """Fold a player regardless of whose turn it is (the player left the table)."""
        p = self.by_seat.get(seat)
        if self.over or p is None or p.folded:
            return
        if self.to_act == seat:
            self.act(seat, "fold")
            return
        p.folded = True
        p.last = "fold"
        self._log(seat, "Fold")
        self._emit("action", seat=seat, act="fold", amount=0)
        current = self.by_seat[self.to_act] if self.to_act is not None else None
        if len(self._live()) == 1 or current is None or not self._needs_action(current):
            self._advance(self.to_act if self.to_act is not None else seat)

    def _advance(self, after_seat: int) -> None:
        if len(self._live()) == 1:
            self.to_act = None
            self._finish_street()
            return
        for p in self._clockwise_from(after_seat):
            if self._needs_action(p):
                self.to_act = p.seat
                self._emit("turn", seat=p.seat)
                return
        self.to_act = None
        self._finish_street()

    def _refund_uncalled(self) -> None:
        ranked = sorted(self.players, key=lambda p: p.bet, reverse=True)
        top, second = ranked[0], ranked[1]
        extra = top.bet - second.bet
        if extra > 0 and not top.folded:
            top.bet -= extra
            top.total -= extra
            top.stack += extra
            top.all_in = False
            self._emit("refund", seat=top.seat, amount=extra)

    def _finish_street(self) -> None:
        while True:
            self._refund_uncalled()
            had_bets = any(p.bet for p in self.players)
            for p in self.players:
                p.bet = 0
                p.acted = False
                if p.last not in ("fold", "allin"):
                    p.last = None
            self.current_bet = 0
            self.min_raise = self.bb
            self.last_aggressor = None
            if had_bets:
                self._emit("collect")

            live = self._live()
            if len(live) == 1:
                self._award_uncontested(live[0])
                return
            if self.street == "river":
                self._showdown()
                return

            if sum(1 for p in live if not p.all_in) <= 1 and not self.runout:
                # Betting is over: table the hands and run the board out.
                self.runout = True
                for p in live:
                    p.shown = True
                self._set_equities()
                self._emit("reveal", seats=[p.seat for p in live])

            self.street = STREETS[STREETS.index(self.street) + 1]
            cards = [self.deck.pop() for _ in range(3 if self.street == "flop" else 1)]
            self.board.extend(cards)
            self._rounds.append({"id": len(self._rounds), "street": _OHH_STREET[self.street],
                                 "cards": cards, "actions": []})
            if self.runout:
                self._set_equities()
            self._emit("street", street=self.street, cards=cards)
            if self.runout:
                continue
            for p in self._clockwise_from(self.button):
                if self._needs_action(p):
                    self.to_act = p.seat
                    self._emit("turn", seat=p.seat)
                    return

    def _set_equities(self) -> None:
        live = self._live()
        for p, eq in zip(live, equities([p.cards for p in live], self.board, rng=self.rng)):
            p.equity = round(eq, 4)

    def _award_uncontested(self, winner: HandPlayer) -> None:
        amount = sum(p.total for p in self.players)
        winner.stack += amount
        winner.win = amount
        self.winners = [{"seat": winner.seat, "amount": amount, "pot": 0, "hand_name": None}]
        self._final_pots = [{"amount": amount, "wins": {winner.seat: amount}}]
        self._end()

    def _showdown(self) -> None:
        self.showdown = True
        self.street = "showdown"
        live = self._live()
        rank = {p.seat: hand_rank(p.cards + self.board) for p in live}
        order = self._clockwise_from(self.button)

        for i, pot in enumerate(self.pots()):
            best = min(rank[s] for s in pot["eligible"])
            winners = [p for p in order if p.seat in pot["eligible"] and rank[p.seat] == best]
            share, odd = divmod(pot["amount"], len(winners))
            wins = {}
            for j, p in enumerate(winners):
                # odd chips go to the first winners left of the button
                won = share + (1 if j < odd else 0)
                p.stack += won
                p.win += won
                wins[p.seat] = won
                self.winners.append({"seat": p.seat, "amount": won, "pot": i})
            self._final_pots.append({"amount": pot["amount"], "wins": wins})

        # Showdown order: the last aggressor first, otherwise the first player left of the button.
        if self.last_aggressor is not None and not self.by_seat[self.last_aggressor].folded:
            show_order = [self.by_seat[self.last_aggressor]] + self._clockwise_from(self.last_aggressor)
        else:
            show_order = order
        best_shown = None
        shows, mucks = [], []
        for p in show_order:
            if p.folded or p.seat in shows or p.seat in mucks:
                continue
            if p.shown or p.win or best_shown is None or rank[p.seat] <= best_shown:
                p.shown = True
                shows.append(p.seat)
                best_shown = rank[p.seat] if best_shown is None else min(best_shown, rank[p.seat])
            else:
                mucks.append(p.seat)

        self._rounds.append({"id": len(self._rounds), "street": "Showdown", "cards": [], "actions": []})
        for p in show_order:
            if p.seat in shows:
                p.hand_name = describe_hand(p.cards + self.board)
                p.equity = None
                if p.win:
                    p.best = best_five(p.cards + self.board)
                self._log(p.seat, "Shows Cards", cards=p.cards)
            elif p.seat in mucks:
                self._log(p.seat, "Mucks Cards")
        for w in self.winners:
            w["hand_name"] = self.by_seat[w["seat"]].hand_name
        self._emit("showdown", shows=shows, mucks=mucks)
        self._end()

    def _end(self) -> None:
        self.over = True
        self.to_act = None
        assert sum(p.stack for p in self.players) == sum(p.start_stack for p in self.players), \
            "chips were created or destroyed"
        self._emit("win", wins=copy.deepcopy(self.winners))

    # ------------------------------------------------------------------ export

    def to_ohh(self, site_name: str = "Nabla Poker") -> dict:
        """The finished hand in Open Hand History format (hh-specs.handhistory.org)."""
        pots = []
        for i, pot in enumerate(self._final_pots):
            pots.append({
                "number": i,
                "amount": pot["amount"],
                "rake": 0,
                "player_wins": [
                    {"player_id": self.by_seat[seat].uid, "win_amount": won, "contributed_rake": 0}
                    for seat, won in pot["wins"].items()
                ],
            })
        return {"ohh": {
            "spec_version": "1.4.6",
            "site_name": site_name,
            "network_name": site_name,
            "internal_version": "1.0",
            "tournament": False,
            "game_number": f"{self.started_at:%Y%m%d%H%M%S}-{self.hand_no}",
            "start_date_utc": f"{self.started_at:%Y-%m-%dT%H:%M:%SZ}",
            "table_name": self.table_name,
            "table_size": self.table_size,
            "game_type": "Holdem",
            "bet_limit": {"bet_type": "NL", "bet_cap": 0},
            "currency": "PLAY",
            "dealer_seat": self.button + 1,
            "small_blind_amount": self.sb,
            "big_blind_amount": self.bb,
            "ante_amount": 0,
            "hero_player_id": None,
            "flags": [],
            "players": [
                {"id": p.uid, "name": p.name, "seat": p.seat + 1,
                 "starting_stack": p.start_stack, "final_stack": p.stack}
                for p in self.players
            ],
            "rounds": self._rounds,
            "pots": pots,
        }}
