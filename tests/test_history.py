import sqlite3

from openpoker import auth, history
from openpoker.cli import import_nablapoker
from openpoker.db import connect
from openpoker.engine import Hand, HandPlayer


def played_hand():
    players = [HandPlayer(seat=i, uid=10 + i, name=n, stack=1000) for i, n in enumerate(["ann", "ben", "cat"])]
    h = Hand(players, 0, 5, 10)
    h.start()
    h.act(0, "raise", 30)      # button opens
    h.act(1, "raise", 90)      # small blind 3-bets
    h.act(2, "fold")
    h.act(0, "call")
    h.act(1, "bet", 100)
    h.act(0, "fold")
    return h


def test_parse_hand_statistics():
    hand, rows = history.parse_hand(played_hand().to_ohh())
    assert hand["number_players"] == 3 and hand["flop"] == 1 and hand["showdown"] == 0
    assert rows["ann"]["position_name"] == "BTN" and rows["ben"]["position_name"] == "SB"
    assert (rows["ann"]["vpip"], rows["ann"]["pfr"], rows["ann"]["three_bet"]) == (1, 1, 0)
    assert (rows["ben"]["three_bet_opp"], rows["ben"]["three_bet"], rows["ben"]["aggressive"]) == (1, 1, 1)
    assert (rows["cat"]["vpip"], rows["cat"]["three_bet_opp"], rows["cat"]["saw_flop"]) == (0, 0, 0)
    assert rows["ann"]["profit"] == -90 and rows["ben"]["profit"] == 100 and rows["cat"]["profit_bb"] == -1


def test_save_and_query(tmp_path):
    conn = connect(tmp_path / "h.db")
    ohh = played_hand().to_ohh()
    with conn:
        hand_id = history.save_hand(conn, ohh, user_ids={"ann": 10, "ben": 11, "cat": 12})
    ann = history.player_id(conn, "ann")
    listing = history.list_hands(conn, viewer_player=ann)
    assert listing["total"] == 1 and listing["hands"][0]["position"] == "BTN"
    assert history.list_hands(conn, query="ben", viewer_player=ann)["total"] == 1
    assert history.list_hands(conn, query="nobody", viewer_player=ann)["total"] == 0
    stats = history.player_stats(conn, "ben")
    assert stats["summary"]["hands"] == 1 and stats["summary"]["three_bet"] == 100.0
    assert stats["timeline"][-1] == [1, 10.0]
    hidden = history.ohh_for_viewer(history.get_hand(conn, hand_id), 10)
    dealt = [a for r in hidden["ohh"]["rounds"] for a in r["actions"] if a["action"] == "Dealt Cards"]
    assert [("cards" in a) for a in dealt] == [a["player_id"] == 10 for a in dealt]


def test_import_of_legacy_users_hashes_passwords(tmp_path):
    old_path = tmp_path / "old.db"
    old = sqlite3.connect(old_path)
    old.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, password TEXT, email TEXT, chips DECIMAL)")
    old.execute("INSERT INTO users (username, password, email, chips) VALUES ('andres', 'hunter22', 'a@b.c', 200)")
    old.commit()
    conn = connect(tmp_path / "new.db")
    import_nablapoker(conn, str(old_path))
    row = conn.execute("SELECT * FROM users").fetchone()
    assert row["pw_hash"].startswith("scrypt$") and "hunter22" not in row["pw_hash"]
    assert auth.check_login(conn, "andres", "hunter22") == row["id"]
