"""HTTP API, websockets and static files."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import __version__, auth, config, db, history
from .hub import Hub
from .table import Conn, TableError

log = logging.getLogger("openpoker.server")
COOKIE = "op_session"


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        self.message, self.status = message, status


class RateLimiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        hits = self.hits[key]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            raise ApiError("Too many attempts, try again in a minute", 429)
        hits.append(now)


class Headers(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self' ws: wss:; frame-ancestors 'none'")
        return response


def create_app(db_path=None, library_dir=None, study_library=None) -> Starlette:
    conn = db.connect(db_path or config.DB_PATH)
    hub = Hub(conn)
    hub.load()
    libraries: dict[str, sqlite3.Connection] = {}
    library_dir = config.LIBRARY_DIR if library_dir is None else library_dir
    study_library = config.STUDY_LIBRARY if study_library is None else study_library
    auth_limit = RateLimiter(12, 60)

    def library(name: str) -> sqlite3.Connection:
        if name not in libraries:
            path = library_dir / f"{name}.db"
            if not study_library or not name.replace("-", "").replace("_", "").isalnum() or not path.exists():
                raise ApiError("Unknown dataset", 404)
            lib = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
            lib.row_factory = sqlite3.Row
            libraries[name] = lib
        return libraries[name]

    # ------------------------------------------------------------------ helpers

    def current_user(request) -> sqlite3.Row | None:
        return auth.user_for_token(conn, request.cookies.get(COOKIE))

    def require_user(request) -> sqlite3.Row:
        user = current_user(request)
        if not user:
            raise ApiError("Please log in first", 401)
        return user

    def public_user(user: sqlite3.Row | None) -> dict | None:
        if not user:
            return None
        on_tables = conn.execute("SELECT COALESCE(SUM(stack), 0) FROM table_stacks WHERE user_id = ?",
                                 (user["id"],)).fetchone()[0]
        return {"id": user["id"], "username": user["username"], "chips": user["chips"],
                "on_tables": on_tables, "is_admin": bool(user["is_admin"]),
                "can_refill": user["chips"] + on_tables < config.REFILL_BELOW}

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ApiError("Invalid request") from None
        if not isinstance(data, dict):
            raise ApiError("Invalid request")
        return data

    def integer(data: dict, key: str, default: int | None = None) -> int:
        value = data.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
            raise ApiError(f"'{key}' must be a whole number")
        return int(value)

    def api(handler):
        async def wrapped(request: Request):
            try:
                return await handler(request)
            except ApiError as exc:
                return JSONResponse({"error": exc.message}, status_code=exc.status)
            except (auth.AuthError, TableError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
        return wrapped

    def with_session(request: Request, user_id: int) -> JSONResponse:
        token = auth.new_session(conn, user_id)
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        response = JSONResponse({"user": public_user(user)})
        response.set_cookie(COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https", path="/")
        return response

    def client_ip(request) -> str:
        return request.client.host if request.client else "?"

    # ------------------------------------------------------------------ accounts

    @api
    async def me(request):
        return JSONResponse({
            "user": public_user(current_user(request)),
            "version": __version__,
            "open_registration": config.OPEN_REGISTRATION,
            "starting_chips": config.STARTING_CHIPS,
        })

    @api
    async def register(request):
        if not config.OPEN_REGISTRATION:
            raise ApiError("Registration is closed on this server", 403)
        auth_limit.check(client_ip(request))
        data = await body(request)
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        email = str(data.get("email", "")).strip()[:120] or None
        auth.validate_credentials(username, password)
        pw_hash = await run_in_threadpool(auth.hash_password, password)
        try:
            cur = conn.execute("INSERT INTO users (username, pw_hash, email, chips) VALUES (?, ?, ?, ?)",
                               (username, pw_hash, email, config.STARTING_CHIPS))
        except sqlite3.IntegrityError:
            raise ApiError("Username already taken") from None
        return with_session(request, cur.lastrowid)

    @api
    async def login(request):
        auth_limit.check(client_ip(request))
        data = await body(request)
        row = conn.execute("SELECT id, pw_hash FROM users WHERE username = ?",
                           (str(data.get("username", "")).strip(),)).fetchone()
        stored = row["pw_hash"] if row else "scrypt$16384$8$1$00$00"
        ok = await run_in_threadpool(auth.verify_password, str(data.get("password", "")), stored)
        if not row or not ok:
            raise ApiError("Wrong username or password", 401)
        return with_session(request, row["id"])

    @api
    async def logout(request):
        token = request.cookies.get(COOKIE)
        if token:
            auth.end_session(conn, token)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    @api
    async def change_password(request):
        user = require_user(request)
        auth_limit.check(client_ip(request))
        data = await body(request)
        if not await run_in_threadpool(auth.verify_password, str(data.get("current", "")), user["pw_hash"]):
            raise ApiError("The current password is wrong")
        new = str(data.get("new", ""))
        if len(new) < 6:
            raise ApiError("Password must be at least 6 characters")
        pw_hash = await run_in_threadpool(auth.hash_password, new)
        conn.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (pw_hash, user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        return with_session(request, user["id"])

    @api
    async def refill(request):
        user = require_user(request)
        hub.refill(user["id"])
        return JSONResponse({"user": public_user(require_user(request))})

    # ------------------------------------------------------------------ tables

    @api
    async def tables(request):
        return JSONResponse({"tables": hub.lobby_list()})

    @api
    async def create_table(request):
        user = require_user(request)
        data = await body(request)
        table = hub.create_table(
            owner_id=user["id"], name=data.get("name", ""),
            max_players=integer(data, "max_players", 6), big_blind=integer(data, "big_blind", 20),
            min_bb=integer(data, "min_bb", 40), max_bb=integer(data, "max_bb", 200),
            turn_time=integer(data, "turn_time", 25), allow_bots=bool(data.get("allow_bots", True)))
        return JSONResponse({"id": table.id})

    @api
    async def delete_table(request):
        user = require_user(request)
        hub.delete_table(user["id"], int(request.path_params["table_id"]))
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------------ history & statistics

    def dataset(request) -> tuple[str, sqlite3.Connection]:
        name = request.query_params.get("ds") or request.path_params.get("ds") or "live"
        return name, (conn if name == "live" else library(name))

    @api
    async def datasets(request):
        out = [{"id": "live", "name": "My hands", "live": True}]
        if study_library and library_dir.exists():
            for path in sorted(library_dir.glob("*.db")):
                lib = library(path.stem)
                hero = lib.execute("SELECT hero_name FROM hands WHERE hero_name IS NOT NULL "
                                   "GROUP BY hero_name ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
                out.append({"id": path.stem, "name": path.stem.replace("_", " "), "live": False,
                            "hero": hero[0] if hero else None,
                            "hands": lib.execute("SELECT COUNT(*) FROM hands").fetchone()[0]})
        return JSONResponse({"datasets": out})

    def own_player(user) -> int | None:
        row = conn.execute("SELECT id FROM players WHERE user_id = ?", (user["id"],)).fetchone()
        return row[0] if row else None

    @api
    async def hands(request):
        user = require_user(request)
        name, source = dataset(request)
        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except ValueError:
            page = 1
        query = request.query_params.get("q") or None
        if name == "live":
            player = own_player(user)
            if player is None:
                return JSONResponse({"total": 0, "page": 1, "page_size": history.PAGE_SIZE, "hands": []})
            result = history.list_hands(source, page, query, viewer_player=player)
        else:
            result = history.list_hands(source, page, query, hero=request.query_params.get("hero") or None)
        return JSONResponse(result)

    @api
    async def hand(request):
        user = require_user(request)
        name, source = dataset(request)
        hand_id = int(request.path_params["hand_id"])
        ohh = history.get_hand(source, hand_id)
        if name == "live":
            player = own_player(user)
            if ohh is None or player is None or not history.played_hand(source, hand_id, player):
                raise ApiError("Hand not found", 404)
            ohh = history.ohh_for_viewer(ohh, user["id"])
        elif ohh is None:
            raise ApiError("Hand not found", 404)
        ohh["showdown"] = history.showdown_summary(ohh)
        return JSONResponse(ohh)

    @api
    async def players(request):
        require_user(request)
        _, source = dataset(request)
        return JSONResponse({"players": history.leaderboard(source)})

    @api
    async def stats(request):
        user = require_user(request)
        name, source = dataset(request)
        player = request.query_params.get("name") or user["username"]
        # Hole cards of other people stay private on the live tables.
        with_cards = name != "live" or player.lower() == user["username"].lower()
        result = history.player_stats(source, player, request.query_params.get("size", "all"), with_cards)
        if result is None:
            raise ApiError("No hands recorded for this player yet", 404)
        return JSONResponse(result)

    # ------------------------------------------------------------------ websockets

    def same_origin(ws: WebSocket) -> bool:
        origin = ws.headers.get("origin")
        return not origin or urlparse(origin).netloc == ws.headers.get("host")

    async def pump_out(ws: WebSocket, peer: Conn) -> None:
        while True:
            message = await peer.queue.get()
            if message is None:
                await ws.close()
                return
            await ws.send_text(message)

    async def lobby_ws(ws: WebSocket):
        if not same_origin(ws):
            await ws.close(code=4403)
            return
        await ws.accept()
        peer = Conn(None, None)
        hub.lobby.add(peer)
        peer.send({"t": "tables", "tables": hub.lobby_list()})
        writer = asyncio.create_task(pump_out(ws, peer))
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.lobby.discard(peer)
            writer.cancel()

    async def table_ws(ws: WebSocket):
        if not same_origin(ws):
            await ws.close(code=4403)
            return
        table = hub.tables.get(int(ws.path_params["table_id"]))
        await ws.accept()
        if table is None:
            await ws.send_text(json.dumps({"t": "closed"}))
            await ws.close()
            return
        user = auth.user_for_token(conn, ws.cookies.get(COOKIE))
        peer = Conn(user["id"] if user else None, user["username"] if user else None)
        writer = asyncio.create_task(pump_out(ws, peer))
        table.connect(peer)
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                    if not isinstance(msg, dict):
                        continue
                    handle_table_message(table, peer, msg)
                except TableError as exc:
                    peer.send({"t": "error", "msg": str(exc)})
                except (ValueError, TypeError, KeyError):
                    peer.send({"t": "error", "msg": "Invalid request"})
        except WebSocketDisconnect:
            pass
        finally:
            table.disconnect(peer)
            writer.cancel()

    def handle_table_message(table, peer: Conn, msg: dict) -> None:
        kind = msg.get("a")
        if kind == "ping":
            peer.send({"t": "pong"})
            return
        if peer.uid is None:
            raise TableError("Log in to play")
        if kind == "act":
            amount = msg.get("amount")
            table.act(peer.uid, str(msg.get("action")), None if amount is None else int(amount))
        elif kind == "sit":
            table.sit(peer.uid, peer.name, int(msg["seat"]), int(msg["buy_in"]))
        elif kind == "stand":
            if "after_hand" in msg:
                table.set_leaving(peer.uid, bool(msg["after_hand"]))
            else:
                table.stand(peer.uid)
        elif kind == "topup":
            table.top_up(peer.uid, int(msg["amount"]))
        elif kind == "sitout":
            table.set_sitting_out(peer.uid, bool(msg.get("value")))
        elif kind == "chat":
            table.say(peer.uid, peer.name, msg.get("text", ""))
        elif kind == "show":
            table.show_cards(peer.uid)
        elif kind == "addbot":
            table.add_bot(peer.uid, int(msg["seat"]))
        elif kind == "kickbot":
            table.remove_bot(peer.uid, int(msg["seat"]), keep=msg.get("after_hand") is False)

    # ------------------------------------------------------------------ app

    @contextlib.asynccontextmanager
    async def lifespan(app):
        hub.start()
        yield
        hub.shutdown()
        conn.close()

    routes = [
        Route("/api/me", me),
        Route("/api/register", register, methods=["POST"]),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/password", change_password, methods=["POST"]),
        Route("/api/refill", refill, methods=["POST"]),
        Route("/api/tables", tables),
        Route("/api/tables", create_table, methods=["POST"]),
        Route("/api/tables/{table_id:int}", delete_table, methods=["DELETE"]),
        Route("/api/datasets", datasets),
        Route("/api/hands", hands),
        Route("/api/hands/{ds}/{hand_id:int}", hand),
        Route("/api/players", players),
        Route("/api/stats", stats),
        WebSocketRoute("/ws/lobby", lobby_ws),
        WebSocketRoute("/ws/table/{table_id:int}", table_ws),
        Mount("/", StaticFiles(directory=config.WEB_DIR, html=True)),
    ]
    app = Starlette(routes=routes, lifespan=lifespan, middleware=[Middleware(Headers)])
    app.state.hub = hub
    app.state.db = conn
    return app
