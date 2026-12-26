import asyncio
import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
import websockets

from claude_player.brain import Brain, Budget, describe, describe_chat, make_legal
from claude_player.client import Player, active_humans, buy_in, pick_table

LEGAL_FACING_BET = {"to_call": 60, "can_check": False, "can_raise": True, "min_to": 120, "max_to": 900,
                    "is_bet": False}
LEGAL_CHECKED_TO = {"to_call": 0, "can_check": True, "can_raise": True, "min_to": 20, "max_to": 900,
                    "is_bet": True}
LEGAL_CALL_OR_FOLD = {"to_call": 500, "can_check": False, "can_raise": False, "min_to": None, "max_to": None,
                      "is_bet": False}


def test_answers_are_made_legal():
    assert make_legal("raise", 5000, LEGAL_FACING_BET) == ("raise", 900)
    assert make_legal("bet", 10, LEGAL_FACING_BET) == ("raise", 120)
    assert make_legal("check", 0, LEGAL_FACING_BET) == ("call", None)
    assert make_legal("fold", 0, LEGAL_FACING_BET) == ("fold", None)
    assert make_legal("fold", 0, LEGAL_CHECKED_TO) == ("check", None)
    assert make_legal("raise", 100, LEGAL_CHECKED_TO) == ("bet", 100)
    assert make_legal("raise", 900, LEGAL_CALL_OR_FOLD) == ("call", None)


def table(id, players, max_seats=6, bb=20):
    return {"id": id, "name": f"T{id}", "max_seats": max_seats, "bb": bb, "min_buy_in": 40 * bb,
            "max_buy_in": 200 * bb,
            "players": [{"name": n, "bot": n.startswith("Bot"), "stack": 1000} for n in players]}


def test_pick_table_follows_the_humans():
    assert pick_table([table(1, []), table(2, ["Bot Ada", "Bot Knuth"])], "Claude") is None
    assert pick_table([table(1, ["Claude"])], "Claude") is None
    assert pick_table([table(1, ["Ann"]), table(2, ["Ann", "Bob"])], "Claude")["id"] == 2
    assert pick_table([table(1, ["Ann", "Bob"], max_seats=2), table(2, ["Cy"])], "Claude")["id"] == 2
    assert pick_table([table(1, ["Ann", "Bob"]), table(2, ["Cy", "Claude"])], "Claude")["id"] == 2


def test_people_sitting_out_do_not_count_as_playing():
    def seat(uid, **changes):
        return {"uid": uid, "bot": False, "gone": False, "sitting_out": False, "in_hand": False, **changes}

    assert [s["uid"] for s in active_humans([seat(1), None, seat(2), seat(3, bot=True)], 1)] == [2]
    assert not active_humans([seat(1), seat(2, sitting_out=True), seat(4, gone=True)], 1)
    assert active_humans([seat(2, sitting_out=True, in_hand=True)], 1)
    assert not active_humans([seat(2, sitting_out=True, in_hand=True, folded=True)], 1)


def test_buy_in_is_100_big_blinds_within_limits():
    assert buy_in(table(1, []), 10_000) == 2000
    assert buy_in(table(1, []), 1500) == 1500
    assert buy_in(table(1, []), 700) == 0


def test_budget_adds_up_and_survives_a_restart(tmp_path):
    budget = Budget(tmp_path / "spend.json", 0.05)
    assert budget.add("claude-fable-5-2", 1000, 1000) == pytest.approx(0.048)
    assert not budget.exhausted()
    budget.add("claude-fable-5-2", 1000, 0)
    assert Budget(tmp_path / "spend.json", 0.05).exhausted()


class FakeAnthropic:
    """Stands in for the SDK client and records what it was asked."""

    def __init__(self, answer=None, delay=0.0):
        self.answer, self.delay, self.requests = answer, delay, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    async def create(self, **request):
        self.requests.append(request)
        await asyncio.sleep(self.delay)
        answer = self.answer or {"action": "call", "amount": 0, "say": ""}
        return SimpleNamespace(model=request["model"], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
                               content=[SimpleNamespace(type="text", text=json.dumps(answer))])


def state(legal=LEGAL_FACING_BET):
    return {
        "name": "T", "sb": 10, "bb": 20, "max_seats": 2, "turn_time": 25,
        "seats": [{"seat": 0, "name": "Claude", "stack": 900, "bet": 0, "bot": False, "in_hand": True,
                   "cards": ["7c", "2d"]},
                  {"seat": 1, "name": "Ann", "stack": 840, "bet": 60, "bot": False, "in_hand": True,
                   "cards": ["??", "??"]}],
        "me": {"seat": 0, "hint": None, "legal": legal},
        "hand": {"no": 3, "street": "preflop", "board": [], "button": 0, "sb_seat": 0, "bb_seat": 1, "total": 80},
    }


def test_the_model_sees_only_its_own_cards():
    text = describe(state(), ["Ann raise to 60"], ["Hand #2 (you held Ah Kd): Ann fold"], ["Ann: hi"])
    assert "Your cards: 7c 2d" in text and "??" not in text
    assert "call 60" in text and "between 120 and 900" in text
    assert "Hand #2" in text and "Ann: hi" in text


def test_decision_uses_the_model_answer(tmp_path):
    fake = FakeAnthropic({"action": "raise", "amount": 5000, "say": "  all in  "})
    brain = Brain(Budget(tmp_path / "s.json", 10), client=fake)
    assert asyncio.run(brain.decide(state(), [], [], [], 20)) == ("raise", 900, "all in")
    assert fake.requests[0]["model"] == "claude-fable-5-2"
    assert brain.budget.this_month() > 0


def test_slow_model_falls_back_in_time(tmp_path):
    brain = Brain(Budget(tmp_path / "s.json", 10), client=FakeAnthropic(delay=5))
    started = time.monotonic()
    action, amount, say = asyncio.run(brain.decide(state(), [], [], [], 2.0))
    assert time.monotonic() - started < 3.5
    assert action == "fold" and say == ""  # 7-2 offsuit facing a raise


def test_over_budget_switches_to_the_cheap_model(tmp_path):
    fake = FakeAnthropic()
    brain = Brain(Budget(tmp_path / "s.json", 0), client=fake)
    asyncio.run(brain.decide(state(), [], [], [], 20))
    assert fake.requests[0]["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in fake.requests[0]


# ---------------------------------------------------------------- against a real server

@pytest.fixture
def live_server(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def test_claude_joins_a_human_plays_and_leaves(live_server, tmp_path):
    def register(name):
        r = httpx.post(live_server + "/api/register", json={"username": name, "password": "secret1"})
        return f"op_session={r.cookies['op_session']}"

    register("Claude")
    ann_cookie = register("Ann")
    fake = FakeAnthropic({"action": "call", "amount": 0, "say": ""})
    player = Player(live_server, "Claude", "secret1", Brain(Budget(tmp_path / "s.json", 10), client=fake),
                    alone_grace=0.2)

    async def scenario():
        claude = asyncio.create_task(player.run())
        hands_seen, claude_sat, claude_left = set(), False, False
        async with websockets.connect(live_server.replace("http", "ws") + "/ws/table/3",
                                      additional_headers={"Cookie": ann_cookie}) as ws:
            await ws.send(json.dumps({"a": "sit", "seat": 0, "buy_in": 2000}))
            standing = False
            async with asyncio.timeout(30):
                async for raw in ws:
                    m = json.loads(raw)
                    if m["t"] == "chat" and m.get("system"):
                        claude_sat |= m["text"] == "Claude joined the table"
                        if m["text"] == "Claude left the table":
                            claude_left = True
                            break
                    if m["t"] != "state":
                        continue
                    s = m["s"]
                    if s["hand"] and s["hand"]["over"]:
                        hands_seen.add(s["hand"]["no"])
                    if len(hands_seen) >= 3 and not standing:
                        standing = True
                        await ws.send(json.dumps({"a": "stand"}))
                    elif s["me"]["legal"] and not standing:
                        legal = s["me"]["legal"]
                        await ws.send(json.dumps({"a": "act", "action": "check" if legal["can_check"] else "call"}))
        claude.cancel()
        return claude_sat, claude_left

    assert asyncio.run(scenario()) == (True, True)
    assert fake.requests, "Claude never asked the model"
    assert "Your cards:" in fake.requests[0]["messages"][0]["content"]
    me = httpx.post(live_server + "/api/login", json={"username": "Claude", "password": "secret1"}).json()["user"]
    assert me["on_tables"] == 0  # the stack came back to the bankroll


def test_chat_prompt_leaves_out_our_cards_in_the_hand_being_played():
    s = state()
    s["hand"]["over"] = False
    for seat in s["seats"]:
        seat.update(gone=False, sitting_out=False)
    text = describe_chat(s, ["Ann raise to 60"], [], ["you: hi"], ["Ann: what do you have?"])
    assert "7c" not in text and "2d" not in text
    assert "Ann raise to 60" in text and "Ann: what do you have?" in text


def test_claude_stays_away_until_whoever_sent_it_off_is_gone(tmp_path):
    player = Player("http://x", "Claude", "pw", None)
    player.dismissed[1] = {"Ann"}
    assert player.unwelcome(table(1, ["Ann", "Bob"])) and not player.unwelcome(table(2, ["Ann"]))
    assert not player.unwelcome(table(1, ["Bob"]))
    assert not player.unwelcome(table(1, ["Ann", "Bob"]))  # she came back: a fresh start


def test_claude_talks_to_a_human_sitting_out_and_leaves_when_asked(live_server, tmp_path):
    def register(name):
        r = httpx.post(live_server + "/api/register", json={"username": name, "password": "secret1"})
        return f"op_session={r.cookies['op_session']}"

    class Model(FakeAnthropic):
        async def create(self, **request):
            if "leave" in request["output_config"]["format"]["schema"]["properties"]:
                new = request["messages"][0]["content"].split("New, to answer now:")[1]
                answer = {"say": "Bye!" if "please go" in new else "Hello Ann", "leave": "please go" in new}
            else:
                answer = {"action": "call", "amount": 0, "say": ""}
            return await FakeAnthropic(answer).create(**request)

    register("Claude")
    ann_cookie = register("Ann")
    player = Player(live_server, "Claude", "secret1", Brain(Budget(tmp_path / "s.json", 10), client=Model()),
                    alone_grace=0.2, idle_retry=0.5)

    async def scenario():
        claude = asyncio.create_task(player.run())
        steps, asked_in = [], None
        async with websockets.connect(live_server.replace("http", "ws") + "/ws/table/3",
                                      additional_headers={"Cookie": ann_cookie}) as ws:
            async def send(**message):
                await ws.send(json.dumps(message))

            await send(a="sit", seat=0, buy_in=2000)
            async with asyncio.timeout(50):
                async for raw in ws:
                    m = json.loads(raw)
                    if m["t"] == "chat":
                        if m["text"] == "Claude joined the table":
                            steps.append("joined")
                            await send(a="sitout", value=True)
                        elif m.get("name") == "Claude":
                            steps.append(m["text"])
                            if m["text"] == "Hello Ann":
                                await send(a="sitout", value=False)
                        elif m["text"] == "Claude left the table":
                            steps.append("left")
                            break
                    if m["t"] != "state":
                        continue
                    s = m["s"]
                    claude_seat = next((x for x in s["seats"] if x and x["name"] == "Claude"), None)
                    if steps == ["joined"] and claude_seat and claude_seat["sitting_out"]:
                        steps.append("sits out")
                        await asyncio.sleep(6)  # far beyond alone_grace, and past a housekeeping round
                        await send(a="chat", text="hi Claude")
                    if s["me"]["legal"]:
                        if steps[-1] == "Hello Ann" and asked_in is None:
                            asked_in = s["hand"]["no"]
                            await send(a="chat", text="please go")
                        if steps[-1] == "Hello Ann":
                            continue  # keep the hand open until Claude has answered
                        await send(a="act", action="check" if s["me"]["legal"]["can_check"] else "call")
                    if steps[-1:] == ["Bye!"] and claude_seat and not claude_seat["gone"]:
                        assert s["hand"]["no"] == asked_in, "Claude stayed for another hand"
            await asyncio.sleep(2)  # Ann is still seated: Claude must not come back
            lobby = httpx.get(live_server + "/api/tables").json()["tables"]
        claude.cancel()
        return steps, [p["name"] for t in lobby for p in t["players"]]

    steps, seated = asyncio.run(scenario())
    assert steps == ["joined", "sits out", "Hello Ann", "Bye!", "left"]
    assert "Claude" not in seated
