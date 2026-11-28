import json
import threading

from starlette.testclient import TestClient

import sqlite3
import time

import pytest

from conftest import User
from openpoker import bots


def test_register_login_logout(client, app):
    r = client.post("/api/register", json={"username": "alice", "password": "secret1"})
    assert r.json()["user"]["chips"] == 10000
    assert client.get("/api/me").json()["user"]["username"] == "alice"
    assert client.post("/api/register", json={"username": "ALICE", "password": "secret1"}).status_code == 400
    assert client.post("/api/register", json={"username": "x", "password": "secret1"}).status_code == 400
    client.post("/api/logout")
    assert client.get("/api/me").json()["user"] is None
    assert client.post("/api/login", json={"username": "alice", "password": "nope"}).status_code == 401
    assert client.post("/api/login", json={"username": "Alice", "password": "secret1"}).status_code == 200
    stored = app.state.db.execute("SELECT pw_hash FROM users").fetchone()[0]
    assert stored.startswith("scrypt$") and "secret1" not in stored


def test_api_requires_login(client):
    assert client.get("/api/hands").status_code == 401
    assert client.post("/api/tables", json={"name": "Nope"}).status_code == 401
    assert client.get("/api/tables").status_code == 200


def test_create_and_delete_table(client, app):
    alice = User(client, "alice")
    bob = User(client, "bob")
    r = alice.post("/api/tables", json={"name": "Friday Night", "max_players": 4, "big_blind": 20})
    table_id = r.json()["id"]
    assert alice.post("/api/tables", json={"name": "friday night"}).status_code == 400
    assert any(t["name"] == "Friday Night" for t in client.get("/api/tables").json()["tables"])
    assert bob.delete(f"/api/tables/{table_id}").status_code == 400
    assert alice.delete(f"/api/tables/{table_id}").status_code == 200


def recv_until(ws, predicate, limit=3000):
    for _ in range(limit):
        msg = json.loads(ws.receive_text())
        if predicate(msg):
            return msg
    raise AssertionError("expected message never arrived")


def play_passively(ws, hands):
    """Check or call every decision until we have played `hands` hands, buying back in when broke.

    Returns the last state.
    """
    done, last_no, state, rebought = 0, None, None, False
    while done < hands:
        msg = json.loads(ws.receive_text())
        if msg["t"] not in ("state", "hello"):
            continue
        state = msg["s"]
        hand = state["hand"]
        seat = state["me"]["seat"]
        mine = state["seats"][seat] if seat is not None else None
        if hand and hand["over"] and hand["no"] != last_no and mine and mine["in_hand"]:
            last_no = hand["no"]
            done += 1
        if mine and mine["sitting_out"] and not rebought:
            ws.send_text(json.dumps({"a": "topup", "amount": state["min_buy_in"]}))
        rebought = bool(mine and mine["sitting_out"])
        legal = state["me"] and state["me"]["legal"]
        if legal:
            ws.send_text(json.dumps({"a": "act", "action": "check" if legal["can_check"] else "call"}))
    return state


def test_play_hands_against_bots_and_history(client, app):
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["t"] == "hello" and hello["s"]["me"]["seat"] is None
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.min_buy_in}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 2}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 3}))
        state = play_passively(ws, 6)
        # other players' hole cards never reach the client unless they were shown
        for seat in state["seats"]:
            if seat and seat["in_hand"] and seat["uid"] < 0 and seat.get("cards"):
                assert seat["cards"] == ["??", "??"] or seat["hand_name"] or state["hand"]["runout"] \
                    or not seat["folded"]
        ws.send_text(json.dumps({"a": "stand"}))
        recv_until(ws, lambda m: m["t"] == "left")
    deadline = time.time() + 5
    while table.playing and time.time() < deadline:
        time.sleep(0.02)   # the bots finish the hand alice walked away from

    # chips are conserved between bankroll and tables
    me = alice.get("/api/me").json()["user"]
    assert me["on_tables"] == 0
    listing = alice.get("/api/hands?ds=live").json()
    assert listing["total"] >= 6
    profit = app.state.db.execute(
        "SELECT SUM(ph.profit) FROM players_hands ph JOIN players p ON p.id = ph.player_id "
        "WHERE p.name = 'alice'").fetchone()[0]
    assert me["chips"] == 10000 + profit

    hand_id = listing["hands"][0]["id"]
    ohh = alice.get(f"/api/hands/live/{hand_id}").json()["ohh"]
    assert ohh["hero_player_id"] == me["id"]
    for rnd in ohh["rounds"]:
        for action in rnd["actions"]:
            if action["action"] == "Dealt Cards" and action["player_id"] != me["id"]:
                assert "cards" not in action

    stats = alice.get("/api/stats?ds=live").json()
    assert stats["summary"]["hands"] >= 6 and stats["matrix"] is not None
    bot = next(p["name"] for p in alice.get("/api/players?ds=live").json()["players"] if p["is_bot"])
    assert alice.get(f"/api/stats?ds=live&name={bot}").json()["matrix"] is None

    # somebody who did not play the hand cannot read it
    bob = User(client, "bob")
    assert bob.get(f"/api/hands/live/{hand_id}").status_code == 404


def test_two_humans_and_chip_conservation(client, app):
    alice, bob = User(client, "alice"), User(client, "bob")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as wa, \
            bob.websocket_connect(f"/ws/table/{table_id}") as wb:
        wa.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.max_buy_in}))
        wb.send_text(json.dumps({"a": "sit", "seat": 1, "buy_in": table.max_buy_in}))
        wb.send_text(json.dumps({"a": "sit", "seat": 2, "buy_in": table.max_buy_in}))
        assert recv_until(wb, lambda m: m["t"] == "error")["msg"].startswith("You are already")
        # play until alice has acted in a few hands; bob auto-plays from his own socket
        import threading
        t = threading.Thread(target=play_passively, args=(wb, 3))
        t.start()
        play_passively(wa, 3)
        t.join(timeout=20)
        wa.send_text(json.dumps({"a": "stand"}))
        recv_until(wa, lambda m: m["t"] == "left")
        wb.send_text(json.dumps({"a": "stand"}))
        recv_until(wb, lambda m: m["t"] == "left")
    total = app.state.db.execute("SELECT SUM(chips) FROM users").fetchone()[0]
    assert total == 20000
    assert app.state.db.execute("SELECT COUNT(*) FROM table_stacks").fetchone()[0] == 0


def test_restart_returns_table_chips(tmp_path, fast):
    from openpoker.server import create_app
    app = create_app(db_path=tmp_path / "t.db", library_dir=tmp_path / "lib")
    with TestClient(app) as client:
        alice = User(client, "alice")
        table_id = client.get("/api/tables").json()["tables"][0]["id"]
        with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
            ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": 400}))
            recv_until(ws, lambda m: m["t"] == "state" and m["s"]["me"]["seat"] == 0)
            assert alice.get("/api/me").json()["user"]["chips"] == 9600
    # the lifespan shutdown closes the tables and hands the chips back
    app2 = create_app(db_path=tmp_path / "t.db", library_dir=tmp_path / "lib")
    assert app2.state.db.execute("SELECT chips FROM users").fetchone()[0] == 10000


def my_turn(ws):
    """Wait for our own turn, i.e. a moment where we hold live cards. Returns that state."""
    return recv_until(ws, lambda m: m["t"] in ("state", "hello") and m["s"]["me"] and m["s"]["me"]["legal"])["s"]


def test_leave_after_the_hand_plays_it_to_the_end(client, app):
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.min_buy_in}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 2}))
        hand_no = my_turn(ws)["hand"]["no"]
        ws.send_text(json.dumps({"a": "stand", "after_hand": True}))
        state = recv_until(ws, lambda m: m["t"] == "state" and m["s"]["seats"][0]["leaving"])["s"]
        assert state["me"]["seat"] == 0 and not state["seats"][0]["folded"]

        # she can change her mind, and ask again
        ws.send_text(json.dumps({"a": "stand", "after_hand": False}))
        recv_until(ws, lambda m: m["t"] == "state" and not m["s"]["seats"][0]["leaving"])
        ws.send_text(json.dumps({"a": "stand", "after_hand": True}))

        folded = False
        while True:
            msg = json.loads(ws.receive_text())
            if msg["t"] == "left":
                break
            if msg["t"] != "state":
                continue
            assert msg["s"]["hand"]["no"] == hand_no      # she is not dealt into another hand
            me = msg["s"]["seats"][0]
            folded = folded or bool(me and me.get("folded"))
            legal = msg["s"]["me"]["legal"]
            if legal:
                ws.send_text(json.dumps({"a": "act", "action": "check" if legal["can_check"] else "call"}))
        assert not folded
    assert table.seats[0] is None
    assert alice.get("/api/me").json()["user"]["on_tables"] == 0


def test_leave_after_the_hand_is_immediate_without_live_cards(client, app):
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.min_buy_in}))
        ws.send_text(json.dumps({"a": "stand", "after_hand": True}))
        assert recv_until(ws, lambda m: m["t"] == "left")["chips"] == table.min_buy_in


@pytest.mark.parametrize("request_", [{"a": "kickbot", "seat": 2}, {"a": "kickbot", "seat": 2, "after_hand": True}])
def test_removed_bot_finishes_its_hand(client, app, request_):
    """Removing a bot must never fold it: its chips in the pot would go to whoever removed it."""
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.min_buy_in}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 2}))
        state = my_turn(ws)
        hand_no = state["hand"]["no"]
        assert state["seats"][2]["in_hand"] and not state["seats"][2]["folded"]
        ws.send_text(json.dumps(request_))
        state = recv_until(ws, lambda m: m["t"] == "state" and m["s"]["seats"][2]["leaving"])["s"]
        assert not state["seats"][2]["folded"] and not state["seats"][2]["gone"]
        ws.send_text(json.dumps({"a": "act", "action": "check" if state["me"]["legal"]["can_check"] else "call"}))
        while True:
            msg = json.loads(ws.receive_text())
            if msg["t"] != "state":
                continue
            s = msg["s"]
            bot = s["seats"][2]
            if bot is None or bot["gone"]:
                assert not (bot and bot.get("folded"))
                assert s["hand"] is None or s["hand"]["over"] or s["hand"]["no"] != hand_no
                break
            assert s["hand"]["no"] == hand_no
            if s["me"]["legal"]:
                ws.send_text(json.dumps({"a": "act", "action": "check" if s["me"]["legal"]["can_check"] else "call"}))
    assert table.seats[2] is None


def test_removal_can_be_withdrawn_while_the_bot_plays(client, app):
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": 400}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 2}))
        my_turn(ws)
        ws.send_text(json.dumps({"a": "kickbot", "seat": 2}))
        recv_until(ws, lambda m: m["t"] == "state" and m["s"]["seats"][2]["leaving"])
        ws.send_text(json.dumps({"a": "kickbot", "seat": 2, "after_hand": False}))
        recv_until(ws, lambda m: m["t"] == "state" and not m["s"]["seats"][2]["leaving"])


def test_folded_bot_is_removed_at_once(client, app, monkeypatch):
    folder = bots.Personality(0, 0, 0)

    def decide(hole, board, legal, pot, big_blind, opponents, personality, rng=None):
        if personality is folder:
            return "fold", None
        return ("check" if legal["can_check"] else "call"), None

    monkeypatch.setattr(bots, "decide", decide)
    alice = User(client, "alice")
    table_id = client.get("/api/tables").json()["tables"][0]["id"]
    table = app.state.hub.tables[table_id]
    with alice.websocket_connect(f"/ws/table/{table_id}") as ws:
        ws.send_text(json.dumps({"a": "sit", "seat": 0, "buy_in": table.min_buy_in}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 2}))
        ws.send_text(json.dumps({"a": "addbot", "seat": 3}))
        recv_until(ws, lambda m: m["t"] == "state" and m["s"]["seats"][3])
        table.seats[2].bot = folder
        while True:
            s = my_turn(ws)
            if s["seats"][2].get("folded"):
                break
            ws.send_text(json.dumps({"a": "act", "action": "check" if s["me"]["legal"]["can_check"] else "call"}))
        ws.send_text(json.dumps({"a": "kickbot", "seat": 2}))
        s = recv_until(ws, lambda m: m["t"] == "state" and m["s"]["seats"][2]["gone"])["s"]
        assert s["hand"]["no"] and not s["hand"]["over"] and s["me"]["legal"]   # the hand goes on without it
    assert table.seats[2] is None


def test_study_library_can_be_switched_off(tmp_path, fast):
    from openpoker.server import create_app
    (tmp_path / "lib").mkdir()
    lib = sqlite3.connect(tmp_path / "lib" / "Pluribus.db")
    lib.execute("CREATE TABLE hands (hero_name TEXT)")
    lib.commit()
    lib.close()
    listed = {}
    for enabled in (True, False):
        app = create_app(db_path=tmp_path / f"{enabled}.db", library_dir=tmp_path / "lib", study_library=enabled)
        with TestClient(app) as client:
            alice = User(client, "alice")
            listed[enabled] = [d["id"] for d in alice.get("/api/datasets").json()["datasets"]]
            if not enabled:
                assert alice.get("/api/players?ds=Pluribus").status_code == 404
                assert alice.get("/api/hands?ds=Pluribus").status_code == 404
    assert listed == {True: ["live", "Pluribus"], False: ["live"]}
