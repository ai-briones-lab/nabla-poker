"""Cards, hand evaluation and equity. Cards are two-char strings such as 'As' or 'Td'."""
from __future__ import annotations

import itertools
import random
import secrets
from collections import Counter

from phevaluator import evaluate_cards

RANKS = "23456789TJQKA"
SUITS = "cdhs"
FULL_DECK = tuple(r + s for r in RANKS for s in SUITS)

_RANK_NAME = {
    "2": "Two", "3": "Three", "4": "Four", "5": "Five", "6": "Six", "7": "Seven", "8": "Eight",
    "9": "Nine", "T": "Ten", "J": "Jack", "Q": "Queen", "K": "King", "A": "Ace",
}
_RANK_PLURAL = {**{k: v + "s" for k, v in _RANK_NAME.items()}, "6": "Sixes"}

_secure_rng = secrets.SystemRandom()


def new_deck(rng: random.Random | None = None) -> list[str]:
    """A shuffled deck. Uses the OS entropy source unless a seeded rng is given (tests)."""
    deck = list(FULL_DECK)
    (rng or _secure_rng).shuffle(deck)
    return deck


def hand_rank(cards: list[str]) -> int:
    """Strength of the best 5-card hand among 5-7 cards. Lower is better (1 = royal flush)."""
    return evaluate_cards(*cards)


def best_five(cards: list[str]) -> list[str]:
    """The five cards that make the best hand, used to highlight the winning combination."""
    if len(cards) <= 5:
        return list(cards)
    return list(min(itertools.combinations(cards, 5), key=lambda c: evaluate_cards(*c)))


def describe_hand(cards: list[str]) -> str:
    """Human readable name of the best hand, e.g. 'Two Pair, Aces and Kings'."""
    five = best_five(cards)
    idx = sorted((RANKS.index(c[0]) for c in five), reverse=True)
    counts = Counter(c[0] for c in five)
    # ranks ordered by multiplicity, then by rank
    groups = sorted(counts, key=lambda r: (counts[r], RANKS.index(r)), reverse=True)
    shape = sorted(counts.values(), reverse=True)
    flush = len({c[1] for c in five}) == 1
    wheel = idx == [12, 3, 2, 1, 0]
    straight = len(counts) == 5 and (idx[0] - idx[4] == 4 or wheel)
    high = RANKS[3] if wheel else RANKS[idx[0]]

    if straight and flush:
        return "Royal Flush" if high == "A" else f"Straight Flush, {_RANK_NAME[high]} high"
    if shape == [4, 1]:
        return f"Four of a Kind, {_RANK_PLURAL[groups[0]]}"
    if shape == [3, 2]:
        return f"Full House, {_RANK_PLURAL[groups[0]]} full of {_RANK_PLURAL[groups[1]]}"
    if flush:
        return f"Flush, {_RANK_NAME[high]} high"
    if straight:
        return f"Straight, {_RANK_NAME[high]} high"
    if shape == [3, 1, 1]:
        return f"Three of a Kind, {_RANK_PLURAL[groups[0]]}"
    if shape == [2, 2, 1]:
        return f"Two Pair, {_RANK_PLURAL[groups[0]]} and {_RANK_PLURAL[groups[1]]}"
    if shape == [2, 1, 1, 1]:
        return f"Pair of {_RANK_PLURAL[groups[0]]}"
    return f"{_RANK_NAME[high]} High"


def hand_class(cards: list[str]) -> str:
    """Starting hand class of two hole cards: 'AKs', 'T9o', 'QQ'."""
    a, b = sorted(cards, key=lambda c: RANKS.index(c[0]), reverse=True)
    if a[0] == b[0]:
        return a[0] + b[0]
    return a[0] + b[0] + ("s" if a[1] == b[1] else "o")


def equities(hands: list[list[str]], board: list[str], samples: int = 2500,
             rng: random.Random | None = None) -> list[float]:
    """Win probability (ties split) of each hand. Exact from the flop on, sampled preflop."""
    used = set(board)
    for h in hands:
        used.update(h)
    rest = [c for c in FULL_DECK if c not in used]
    need = 5 - len(board)
    if need == 0:
        runouts = [()]
    elif need <= 2:
        runouts = itertools.combinations(rest, need)
    else:
        rng = rng or random
        runouts = (rng.sample(rest, need) for _ in range(samples))

    score = [0.0] * len(hands)
    total = 0
    for extra in runouts:
        full = board + list(extra)
        ranks = [evaluate_cards(*h, *full) for h in hands]
        best = min(ranks)
        winners = [i for i, r in enumerate(ranks) if r == best]
        for i in winners:
            score[i] += 1 / len(winners)
        total += 1
    return [s / total for s in score]


def equity_vs_random(hole: list[str], board: list[str], opponents: int, samples: int = 300,
                     rng: random.Random | None = None) -> float:
    """Monte-Carlo equity of a hand against `opponents` random hands (used by the bots)."""
    rng = rng or random
    rest = [c for c in FULL_DECK if c not in hole and c not in board]
    need = 5 - len(board)
    score = 0.0
    for _ in range(samples):
        draw = rng.sample(rest, need + 2 * opponents)
        full = board + draw[:need]
        mine = evaluate_cards(*hole, *full)
        best_opp = min(
            evaluate_cards(draw[need + 2 * i], draw[need + 2 * i + 1], *full) for i in range(opponents)
        )
        if mine < best_opp:
            score += 1
        elif mine == best_opp:
            score += 0.5
    return score / samples
