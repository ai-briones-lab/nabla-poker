import random

import pytest

from openpoker.engine import Hand, HandPlayer, IllegalAction, describe_hand, equities, hand_class


def make(stacks, button=0, sb=5, bb=10, deck=None, seed=1):
    players = [HandPlayer(seat=i, uid=100 + i, name=f"p{i}", stack=s) for i, s in enumerate(stacks)]
    hand = Hand(players, button, sb, bb, deck=deck, rng=random.Random(seed))
    hand.start()
    return hand


def rigged(holes, board):
    """A deck that deals `holes` in dealing order (left of the button first) then `board`."""
    cards = [c for hole in holes for c in hole] + board
    rest = [r + s for r in "23456789TJQKA" for s in "cdhs" if r + s not in cards]
    return (cards + rest)[::-1]


def test_blinds_and_first_to_act_three_handed():
    h = make([1000, 1000, 1000], button=0)
    assert (h.sb_seat, h.bb_seat, h.to_act) == (1, 2, 0)
    assert h.by_seat[1].bet == 5 and h.by_seat[2].bet == 10


def test_heads_up_button_is_small_blind_and_acts_first_preflop():
    h = make([1000, 1000], button=0)
    assert (h.sb_seat, h.bb_seat, h.to_act) == (0, 1, 0)
    h.act(0, "call")
    assert h.to_act == 1, "the big blind keeps the option"
    h.act(1, "check")
    assert h.street == "flop" and h.to_act == 1, "big blind acts first after the flop"


def test_everyone_folds_to_big_blind():
    h = make([1000, 1000, 1000], button=0)
    h.act(0, "fold")
    h.act(1, "fold")
    assert h.over
    assert [p.stack for p in h.players] == [1000, 995, 1005]
    assert not h.by_seat[2].shown, "an uncontested winner does not show"


def test_min_raise_rules():
    h = make([1000, 1000, 1000], button=0)
    assert h.legal()["min_to"] == 20
    with pytest.raises(IllegalAction):
        h.act(0, "raise", 15)
    h.act(0, "raise", 50)           # raise of 40
    assert h.legal()["min_to"] == 90
    with pytest.raises(IllegalAction):
        h.act(1, "check")


def test_short_all_in_does_not_reopen_betting():
    h = make([1000, 130, 1000], button=2)   # seat0 SB, seat1 BB, seat2 first to act
    h.act(2, "raise", 100)
    h.act(0, "call")
    h.act(1, "raise", 130)                   # all-in for 30 more: not a full raise
    legal = h.legal(2)
    assert legal["to_call"] == 30 and not legal["can_raise"]
    with pytest.raises(IllegalAction):
        h.act(2, "raise", 400)
    h.act(2, "call")
    h.act(0, "call")
    assert h.street == "flop"


def test_uncalled_bet_is_returned():
    h = make([1000, 1000], button=0)
    h.act(0, "raise", 300)
    h.act(1, "fold")
    assert h.over
    assert [p.stack for p in h.players] == [1010, 990]


def test_side_pots_and_showdown():
    # dealing order with button on seat 2: seat0, seat1, seat2
    deck = rigged([["Ah", "Ad"], ["Kh", "Kd"], ["Qh", "Qd"]], ["2c", "7d", "9s", "3h", "4c"])
    h = make([100, 300, 1000], button=2, deck=deck)   # seat0 SB(short), seat1 BB, seat2 BTN
    h.act(2, "raise", 1000)
    h.act(0, "call")
    h.act(1, "call")
    assert h.over and h.runout
    # main pot 300 to the aces, side pot 400 to the kings, 700 returned to the queens
    assert [p.stack for p in h.players] == [300, 400, 700]
    assert h.by_seat[0].hand_name == "Pair of Aces"
    kinds = [e["k"] for e, _ in h.events]
    assert kinds.count("street") == 3 and "reveal" in kinds


def test_split_pot_odd_chip_goes_left_of_button():
    deck = rigged([["Ah", "Kd"], ["As", "Kc"], ["2h", "3d"]], ["Qc", "Jd", "Ts", "8h", "8c"])
    h = make([1000, 1000, 1000], button=2, sb=5, bb=10, deck=deck)
    h.act(2, "call")
    h.act(0, "call")
    h.act(1, "check")
    for _ in range(3):
        h.act(0, "check"); h.act(1, "check"); h.act(2, "check")
    assert h.over
    # pot of 30 split between the two straights, the third player loses 10
    assert [p.stack for p in h.players] == [1005, 1005, 990]


def test_losing_hand_is_mucked_at_showdown():
    deck = rigged([["Ah", "Ad"], ["7h", "2d"]], ["Kc", "Jd", "9s", "4h", "3c"])
    h = make([1000, 1000], button=1, deck=deck)   # seat1 is button/SB, seat0 BB
    h.act(1, "call"); h.act(0, "check")
    for _ in range(3):
        h.act(0, "check"); h.act(1, "check")
    assert h.over and h.by_seat[0].shown and not h.by_seat[1].shown


def test_forfeit_out_of_turn_ends_hand():
    h = make([1000, 1000, 1000], button=0)
    h.act(0, "fold")
    h.forfeit(2)            # the big blind leaves while the small blind is thinking
    assert h.over and h.by_seat[1].stack == 1010


def test_short_big_blind_heads_up_needs_no_action():
    h = make([1000, 3], button=0)
    assert h.over, "the blinds put the short stack all-in, nothing left to decide"
    assert sum(p.stack for p in h.players) == 1003


def test_ohh_export_is_consistent():
    h = make([500, 500, 500], button=0)
    h.act(0, "raise", 30); h.act(1, "fold"); h.act(2, "call")
    h.act(2, "check"); h.act(0, "bet", 40); h.act(2, "fold")
    ohh = h.to_ohh()["ohh"]
    assert ohh["dealer_seat"] == 1
    assert [r["street"] for r in ohh["rounds"]] == ["Preflop", "Flop"]
    assert sum(p["final_stack"] for p in ohh["players"]) == 1500
    assert ohh["pots"][0]["amount"] == 65


@pytest.mark.parametrize("seed", range(300))
def test_random_playouts_conserve_chips(seed):
    rng = random.Random(seed)
    n = rng.randint(2, 9)
    stacks = [rng.choice([3, 8, 40, 150, 1000, 2500]) for _ in range(n)]
    h = make(stacks, button=rng.randrange(n), seed=seed)
    steps = 0
    while not h.over:
        steps += 1
        assert steps < 500, "hand does not terminate"
        legal = h.legal()
        options = ["fold"] * 1 + (["check"] * 4 if legal["can_check"] else ["call"] * 4)
        if legal["can_raise"]:
            options += ["raise"] * 2
        choice = rng.choice(options)
        if choice == "raise":
            h.act(h.to_act, "raise", rng.randint(legal["min_to"], legal["max_to"]))
        else:
            h.act(h.to_act, choice)
    assert sum(p.stack for p in h.players) == sum(stacks)
    assert all(p.stack >= 0 for p in h.players)
    assert sum(w["amount"] for w in h.winners) == sum(p["amount"] for p in h.to_ohh()["ohh"]["pots"])


def test_describe_hand_and_classes():
    assert describe_hand(["Ah", "Kh", "Qh", "Jh", "Th", "2c", "3d"]) == "Royal Flush"
    assert describe_hand(["Ah", "2d", "3c", "4s", "5h", "Kc", "Kd"]) == "Straight, Five high"
    assert describe_hand(["Ah", "Ad", "Kc", "Ks", "5h", "5c", "2d"]) == "Two Pair, Aces and Kings"
    assert describe_hand(["6h", "6d", "6c", "Ks", "Kh"]) == "Full House, Sixes full of Kings"
    assert hand_class(["Kd", "Ad"]) == "AKs" and hand_class(["9c", "Td"]) == "T9o"
    assert hand_class(["7c", "7d"]) == "77"


def test_equities_sum_to_one():
    eq = equities([["Ah", "Ad"], ["Kh", "Kd"]], ["2c", "7d", "9s"])
    assert abs(sum(eq) - 1) < 1e-9 and eq[0] > 0.85
    pre = equities([["Ah", "Ad"], ["Kh", "Kd"]], [], samples=1500, rng=random.Random(3))
    assert 0.75 < pre[0] < 0.88
