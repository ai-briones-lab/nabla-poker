"""Accounts and sessions: scrypt password hashes, random server-side session tokens."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time

from . import config

_N, _R, _P = 2 ** 14, 8, 1
USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-]{3,16}$")


class AuthError(Exception):
    pass


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def validate_credentials(username: str, password: str) -> None:
    if not USERNAME_RE.match(username):
        raise AuthError("Username must be 3-16 characters: letters, digits, _ or -")
    if len(password) < 6:
        raise AuthError("Password must be at least 6 characters")


def create_user(conn: sqlite3.Connection, username: str, password: str, email: str | None = None,
                chips: int | None = None, is_admin: bool = False) -> int:
    validate_credentials(username, password)
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise AuthError("Username already taken")
    cur = conn.execute(
        "INSERT INTO users (username, pw_hash, email, chips, is_admin) VALUES (?, ?, ?, ?, ?)",
        (username, hash_password(password), email or None,
         config.STARTING_CHIPS if chips is None else chips, int(is_admin)),
    )
    return cur.lastrowid


def check_login(conn: sqlite3.Connection, username: str, password: str) -> int:
    row = conn.execute("SELECT id, pw_hash FROM users WHERE username = ?", (username,)).fetchone()
    # Hash even when the user does not exist so that timing does not reveal valid usernames.
    stored = row["pw_hash"] if row else hash_password("x")
    if not verify_password(password, stored) or not row:
        raise AuthError("Wrong username or password")
    return row["id"]


def set_password(conn: sqlite3.Connection, user_id: int, password: str) -> None:
    if len(password) < 6:
        raise AuthError("Password must be at least 6 characters")
    conn.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (hash_password(password), user_id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def new_session(conn: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = int(time.time()) + config.SESSION_DAYS * 86400
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                 (_token_hash(token), user_id, expires))
    return token


def end_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def user_for_token(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (_token_hash(token), int(time.time())),
    ).fetchone()
