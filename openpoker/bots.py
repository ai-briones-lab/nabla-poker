"""Simple poker bots so that a table is never empty.

They are not strong players: each one estimates its equity against random hands with a
quick Monte-Carlo simulation and compares it to the pot odds, with a personality that
shifts how loose and how aggressive it is.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from .engine.cards import equity_vs_random

NAMES = ["Ada", "Turing", "Hopper", "Linus", "Lovelace", "Dijkstra", "Knuth", "Shannon",
         "Babbage", "Ritchie", "Hamilton", "Neumann", "Curie", "Noether", "Gauss", "Euler"]


@dataclass
class Personality:
    looseness: float     # > 0 plays more hands
    aggression: float    # probability weight for betting/raising instead of calling
    bluff: float         # frequency of bets without the equity for it


PERSONALITIES = [
    Personality(0.00, 0.55, 0.06),   # solid
    Personality(0.06, 0.75, 0.12),   # loose aggressive
    Personality(-0.05, 0.40, 0.03),  # tight passive
    Personality(0.10, 0.35, 0.05),   # calling station
]


def decide(hole: list[str], board: list[str], legal: dict, pot: int, big_blind: int, opponents: int,
           personality: Personality, rng: random.Random | None = None) -> tuple[str, int | None]:
    """Pick an action. Returns (action, raise_to)."""
    rng = rng or random
    opponents = max(1, min(opponents, 5))
    equity = equity_vs_random(hole, board, opponents, samples=160, rng=rng)
    equity += personality.looseness * (0.5 if board else 1.0)
    to_call = legal["to_call"]
    pot_odds = to_call / (pot + to_call) if to_call else 0.0
    fair = 1.0 / (opponents + 1)

    def sized(fraction: float) -> tuple[str, int]:
        target = legal["min_to"] + int(fraction * (pot + to_call))
        target = max(legal["min_to"], min(legal["max_to"], target // max(big_blind // 2, 1) * max(big_blind // 2, 1)))
        return ("bet" if legal["is_bet"] else "raise"), target

    strong = equity > min(0.82, fair * 1.75 + 0.12)
    good = equity > fair * 1.25 + 0.04

    if legal["can_raise"]:
        if strong and rng.random() < 0.55 + personality.aggression * 0.4:
            return sized(rng.choice([0.5, 0.66, 0.75, 1.0]))
        if good and to_call == 0 and rng.random() < personality.aggression:
            return sized(rng.choice([0.33, 0.5, 0.66]))
        if to_call == 0 and rng.random() < personality.bluff:
            return sized(rng.choice([0.5, 0.66]))

    if to_call == 0:
        return "check", None
    # Call when the price is right; be more careful with big bets relative to the stack.
    margin = 0.02 if to_call <= 3 * big_blind else 0.08
    if equity > pot_odds + margin or (strong and equity > pot_odds):
        return "call", None
    return "fold", None
