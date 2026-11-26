"""Hand history storage and statistics.

Every hand is kept as an Open Hand History (OHH) JSON document together with one indexed
row per player holding the per-hand facts (position, VPIP, PFR, ...) that the statistics
are aggregated from. The same schema is used for the live database and for the read-only
study libraries in data/library (e.g. the Pluribus hands).
"""
from __future__ import annotations

import copy
import json
import sqlite3
from datetime import datetime

from .engine.cards import best_five, describe_hand, hand_class

HANDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS hands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_number TEXT,
    site_name TEXT,
    table_name TEXT,
    room_id INTEGER,
    date_time TEXT,
    table_size INTEGER,
    number_players INTEGER,
    small_blind REAL,
    big_blind REAL,
    flop INTEGER,
    showdown INTEGER,
    pot REAL,
    board TEXT,
    players TEXT,
    winners TEXT,
    hero_name TEXT,
    ohh_data TEXT
);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    user_id INTEGER,
    is_bot INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS players_hands (
    player_id INTEGER NOT NULL REFERENCES players(id),
    hand_id INTEGER NOT NULL REFERENCES hands(id),
    cards TEXT,
    hand_class TEXT,
    shown INTEGER,
    position INTEGER,
    position_name TEXT,
    profit REAL,
    profit_bb REAL,
    counted INTEGER,      -- 0 when the player never had a decision (big blind walk)
    vpip INTEGER,
    pfr INTEGER,
    limp INTEGER,
    three_bet_opp INTEGER,
    three_bet INTEGER,
    aggressive INTEGER,   -- postflop bets and raises
    passive INTEGER,      -- postflop calls
    saw_flop INTEGER,
    wtsd INTEGER,         -- went to showdown
    wsd INTEGER,          -- won money at showdown
    PRIMARY KEY (player_id, hand_id)
);
CREATE INDEX IF NOT EXISTS idx_players_hands_hand ON players_hands(hand_id);
CREATE INDEX IF NOT EXISTS idx_hands_date ON hands(date_time);
"""

POSITION_NAMES = {
    2: ["SB", "BB"],
    3: ["SB", "BB", "BTN"],
    4: ["SB", "BB", "CO", "BTN"],
    5: ["SB", "BB", "HJ", "CO", "BTN"],
    6: ["SB", "BB", "UTG", "HJ", "CO", "BTN"],
    7: ["SB", "BB", "UTG", "LJ", "HJ", "CO", "BTN"],
    8: ["SB", "BB", "UTG", "UTG+1", "LJ", "HJ", "CO", "BTN"],
    9: ["SB", "BB", "UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO", "BTN"],
}
POSITION_ORDER = ["UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO", "BTN", "SB", "BB"]
PAGE_SIZE = 40


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_hand(ohh_obj: dict) -> tuple[dict, dict[str, dict]]:
    """Extract the `hands` row and the per-player `players_hands` rows from an OHH document."""
    ohh = ohh_obj["ohh"]
    bb = _num(ohh["big_blind_amount"]) or 1.0
    id_to_name = {p["id"]: p["name"] for p in ohh["players"]}
    seat_of = {p["name"]: p["seat"] for p in ohh["players"]}

    def blank():
        return {"cards": None, "hand_class": None, "shown": 0, "position": 0, "position_name": None,
                "profit": 0.0, "profit_bb": 0.0, "counted": 1, "vpip": 0, "pfr": 0, "limp": 0,
                "three_bet_opp": 0, "three_bet": 0, "aggressive": 0, "passive": 0,
                "saw_flop": 0, "wtsd": 0, "wsd": 0}

    rows: dict[str, dict] = {}
    folded: set[str] = set()
    bb_player = None
    board: list[str] = []
    flop = showdown = False
    voluntary_preflop = False
    raises = 0

    for rnd in ohh["rounds"]:
        street = rnd["street"]
        if street != "Preflop":
            board.extend(rnd.get("cards") or [])
        if street == "Flop":
            flop = True
            for name in rows:
                if name not in folded:
                    rows[name]["saw_flop"] = 1
        if street == "Showdown":
            showdown = True
        for action in rnd["actions"]:
            name = id_to_name.get(action.get("player_id"))
            if name is None:
                continue
            row = rows.setdefault(name, blank())
            kind = action["action"]
            if action.get("cards"):
                row["cards"] = " ".join(action["cards"])
                if kind == "Shows Cards":
                    row["shown"] = 1
            if kind == "Fold":
                folded.add(name)
            if street == "Preflop":
                if kind == "Post BB":
                    bb_player = name
                if kind in ("Call", "Raise"):
                    row["vpip"] = 1
                    voluntary_preflop = True
                if kind in ("Call", "Raise", "Fold", "Check"):
                    if raises == 0 and kind == "Call":
                        row["limp"] = 1
                    elif raises == 1:
                        row["three_bet_opp"] = 1
                        if kind == "Raise":
                            row["three_bet"] = 1
                if kind == "Raise":
                    row["pfr"] = 1
                    raises += 1
            elif street != "Showdown":
                if kind in ("Bet", "Raise"):
                    row["aggressive"] += 1
                elif kind == "Call":
                    row["passive"] += 1

    # A hand that reaches the river with two or more players is a showdown even when the
    # source (e.g. the Pluribus logs) has no explicit showdown round.
    in_hand = [n for n in rows if n not in folded]
    if len(board) == 5 and len(in_hand) >= 2:
        showdown = True

    # Positions: 0 is the small blind, the last one is the button.
    dealer_seat = ohh["dealer_seat"]
    size = max(ohh.get("table_size") or 0, max(seat_of.values(), default=0), 1)
    names = sorted(rows, key=lambda n: (seat_of[n] - dealer_seat - 1) % size)
    if len(names) == 2:
        names.reverse()  # heads-up the button posts the small blind
    labels = POSITION_NAMES.get(len(names), [])

    winners = set()
    for pot in ohh.get("pots", []):
        for win in pot.get("player_wins", []):
            if _num(win.get("win_amount")) > 0:
                winners.add(id_to_name.get(win["player_id"]))

    for player in ohh["players"]:
        name = player["name"]
        if name not in rows:
            continue
        row = rows[name]
        final = player.get("final_stack")
        row["profit"] = _num(final if final is not None else player["starting_stack"]) - _num(player["starting_stack"])
        row["profit_bb"] = round(row["profit"] / bb, 4)
        index = names.index(name)
        row["position"] = index
        row["position_name"] = labels[index] if index < len(labels) else None
        if row["cards"]:
            row["hand_class"] = hand_class(row["cards"].split())
        if showdown and name in in_hand:
            row["wtsd"] = 1
            row["wsd"] = int(name in winners)
            if "Showdown" not in [r["street"] for r in ohh["rounds"]]:
                row["shown"] = 1
    if not voluntary_preflop and bb_player in rows:
        rows[bb_player]["counted"] = 0

    hero = id_to_name.get(ohh.get("hero_player_id"))
    started = datetime.strptime(ohh["start_date_utc"], "%Y-%m-%dT%H:%M:%SZ")
    hand = {
        "game_number": str(ohh["game_number"]),
        "site_name": ohh.get("site_name"),
        "table_name": ohh.get("table_name"),
        "date_time": started.strftime("%Y-%m-%d %H:%M:%S"),
        "table_size": ohh.get("table_size"),
        "number_players": len(rows),
        "small_blind": _num(ohh["small_blind_amount"]),
        "big_blind": bb,
        "flop": int(flop),
        "showdown": int(showdown),
        "pot": sum(_num(p.get("amount")) for p in ohh.get("pots", [])),
        "board": " ".join(board),
        "players": ", ".join(names),
        "winners": ", ".join(sorted(w for w in winners if w)),
        "hero_name": hero,
    }
    return hand, rows


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> int:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values())).lastrowid


def player_id(conn: sqlite3.Connection, name: str, user_id: int | None = None, is_bot: bool = False) -> int:
    row = conn.execute("SELECT id FROM players WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    return conn.execute("INSERT INTO players (name, user_id, is_bot) VALUES (?, ?, ?)",
                        (name, user_id, int(is_bot))).lastrowid


def save_hand(conn: sqlite3.Connection, ohh_obj: dict, room_id: int | None = None,
              user_ids: dict[str, int] | None = None, bots: set[str] | None = None) -> int:
    """Store one hand. Must be called inside a transaction when saving in bulk."""
    hand, rows = parse_hand(ohh_obj)
    hand["room_id"] = room_id
    hand["ohh_data"] = json.dumps(ohh_obj, separators=(",", ":"))
    hand_id = _insert(conn, "hands", hand)
    for name, row in rows.items():
        pid = player_id(conn, name, (user_ids or {}).get(name), name in (bots or ()))
        _insert(conn, "players_hands", {"player_id": pid, "hand_id": hand_id, **row})
    return hand_id


def ohh_for_viewer(ohh_obj: dict, viewer_uid: int) -> dict:
    """A copy of a live hand in which the viewer only sees their own and the shown hole cards."""
    out = copy.deepcopy(ohh_obj)
    out["ohh"]["hero_player_id"] = viewer_uid
    for rnd in out["ohh"]["rounds"]:
        for action in rnd["actions"]:
            if action["action"] == "Dealt Cards" and action["player_id"] != viewer_uid:
                action.pop("cards", None)
    return out


def showdown_summary(ohh_obj: dict) -> dict:
    """Hand names (and the winners' best five cards) for every player whose cards are visible."""
    ohh = ohh_obj["ohh"]
    board, cards, folded = [], {}, set()
    for rnd in ohh["rounds"]:
        if rnd["street"] != "Preflop":
            board.extend(rnd.get("cards") or [])
        for action in rnd["actions"]:
            if action.get("cards"):
                cards[action["player_id"]] = action["cards"]
            if action["action"] == "Fold":
                folded.add(action["player_id"])
    winners = {w["player_id"] for pot in ohh.get("pots", []) for w in pot.get("player_wins", [])
               if _num(w.get("win_amount")) > 0}
    out = {}
    if len(board) >= 3:
        for pid, hole in cards.items():
            if pid in folded or len(hole) != 2:
                continue
            entry = {"name": describe_hand(hole + board)}
            if pid in winners and len(board) == 5:
                entry["best"] = best_five(hole + board)
            out[str(pid)] = entry
    return out


# ---------------------------------------------------------------------------- queries

def list_hands(conn: sqlite3.Connection, page: int = 1, query: str | None = None,
               viewer_player: int | None = None, hero: str | None = None) -> dict:
    """A page of hands, newest first.

    With `viewer_player` only that player's hands are listed (live database), otherwise all
    hands are listed from the point of view of `hero` (study libraries).
    """
    where, args = [], []
    if viewer_player is not None:
        join = "JOIN players_hands ph ON ph.hand_id = h.id AND ph.player_id = ?"
        args.append(viewer_player)
    else:
        join = ("LEFT JOIN players_hands ph ON ph.hand_id = h.id AND ph.player_id = "
                "(SELECT id FROM players WHERE name = COALESCE(?, h.hero_name))")
        args.append(hero)
    if query:
        like = f"%{query.strip()}%"
        where.append("(h.players LIKE ? OR h.table_name LIKE ? OR ph.hand_class = ? OR ph.position_name = ?)")
        args += [like, like, query.strip(), query.strip().upper()]
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM hands h {join} {clause}", args).fetchone()[0]
    rows = conn.execute(
        f"""SELECT h.id, h.table_name, h.date_time, h.number_players, h.big_blind, h.pot, h.board,
                   h.showdown, h.winners, ph.cards, ph.position_name AS position, ph.profit, ph.profit_bb
            FROM hands h {join} {clause}
            ORDER BY h.date_time DESC, h.id DESC LIMIT ? OFFSET ?""",
        args + [PAGE_SIZE, (max(page, 1) - 1) * PAGE_SIZE],
    ).fetchall()
    return {"total": total, "page": page, "page_size": PAGE_SIZE, "hands": [dict(r) for r in rows]}


def get_hand(conn: sqlite3.Connection, hand_id: int) -> dict | None:
    row = conn.execute("SELECT ohh_data FROM hands WHERE id = ?", (hand_id,)).fetchone()
    return json.loads(row[0]) if row else None


def played_hand(conn: sqlite3.Connection, hand_id: int, player: int) -> bool:
    return conn.execute("SELECT 1 FROM players_hands WHERE hand_id = ? AND player_id = ?",
                        (hand_id, player)).fetchone() is not None


_AGG = """
    COUNT(*) AS hands,
    ROUND(100.0 * SUM(ph.vpip) / NULLIF(SUM(ph.counted), 0), 1) AS vpip,
    ROUND(100.0 * SUM(ph.pfr) / NULLIF(SUM(ph.counted), 0), 1) AS pfr,
    ROUND(100.0 * SUM(ph.three_bet) / NULLIF(SUM(ph.three_bet_opp), 0), 1) AS three_bet,
    ROUND(100.0 * SUM(ph.limp) / NULLIF(SUM(ph.counted), 0), 1) AS limp,
    ROUND(1.0 * SUM(ph.aggressive) / NULLIF(SUM(ph.passive), 0), 2) AS af,
    ROUND(100.0 * SUM(ph.wtsd) / NULLIF(SUM(ph.saw_flop), 0), 1) AS wtsd,
    ROUND(100.0 * SUM(ph.wsd) / NULLIF(SUM(ph.wtsd), 0), 1) AS wsd,
    ROUND(SUM(ph.profit), 2) AS profit,
    ROUND(SUM(ph.profit_bb), 1) AS profit_bb,
    ROUND(100.0 * AVG(ph.profit_bb), 1) AS bb100
"""
_SIZES = {"all": (2, 10), "hu": (2, 2), "short": (3, 6), "full": (7, 10)}


def _size_filter(size: str) -> tuple[str, list]:
    low, high = _SIZES.get(size, _SIZES["all"])
    return "h.number_players BETWEEN ? AND ?", [low, high]


def leaderboard(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        f"""SELECT p.name, p.is_bot, {_AGG}
            FROM players_hands ph JOIN players p ON p.id = ph.player_id
            GROUP BY ph.player_id ORDER BY hands DESC LIMIT 200"""
    ).fetchall()
    return [dict(r) for r in rows]


def player_stats(conn: sqlite3.Connection, name: str, size: str = "all", with_cards: bool = True) -> dict | None:
    """Everything the statistics page shows about one player."""
    player = conn.execute("SELECT id, is_bot FROM players WHERE name = ?", (name,)).fetchone()
    if not player:
        return None
    cond, args = _size_filter(size)
    base = f"FROM players_hands ph JOIN hands h ON h.id = ph.hand_id WHERE ph.player_id = ? AND {cond}"
    args = [player[0]] + args

    summary = dict(conn.execute(f"SELECT {_AGG} {base}", args).fetchone())
    positions = [dict(r) for r in conn.execute(
        f"SELECT ph.position_name AS position, {_AGG} {base} AND ph.position_name IS NOT NULL "
        "GROUP BY ph.position_name", args)]
    positions.sort(key=lambda r: POSITION_ORDER.index(r["position"]) if r["position"] in POSITION_ORDER else 99)

    profits = [r[0] for r in conn.execute(f"SELECT ph.profit_bb {base} ORDER BY h.date_time, h.id", args)]
    step = max(1, len(profits) // 400)
    timeline, running = [], 0.0
    for i, value in enumerate(profits, 1):
        running += value or 0
        if i % step == 0 or i == len(profits):
            timeline.append([i, round(running, 1)])

    matrix = None
    if with_cards:
        matrix = {r["hand_class"]: dict(r) for r in conn.execute(
            f"""SELECT ph.hand_class, COUNT(*) AS n, SUM(ph.vpip) AS vpip, SUM(ph.pfr) AS pfr,
                       ROUND(SUM(ph.profit_bb), 1) AS profit_bb
                {base} AND ph.hand_class IS NOT NULL GROUP BY ph.hand_class""", args)}

    return {"name": name, "is_bot": bool(player[1]), "summary": summary, "positions": positions,
            "timeline": timeline, "matrix": matrix}
