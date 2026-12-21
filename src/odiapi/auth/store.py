"""SQLite user and session store. Standard library only: sqlite3, hashlib.scrypt, secrets, hmac."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from odiapi.config import get_setting

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
SESSION_TTL_S = 8 * 3600
MAX_FAILURES, FAILURE_WINDOW_S = 5, 300
DEFAULT_MIN_PASSWORD_LENGTH = 12


def min_password_length() -> int:
    try:
        return max(1, int(get_setting("ODI_MIN_PASSWORD_LENGTH", str(DEFAULT_MIN_PASSWORD_LENGTH))))
    except ValueError:
        return DEFAULT_MIN_PASSWORD_LENGTH


class AuthError(Exception):
    """Authentication failed or the request is not allowed (message is safe to show)."""


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(SCRYPT_N, SCRYPT_R, SCRYPT_P,
                                          base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64),
                                n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthStore:
    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self._path, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        with self._lock:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL, created_at REAL NOT NULL, disabled INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                    created_at REAL NOT NULL, expires_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS tour_progress (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id), version TEXT NOT NULL,
                    step_index INTEGER NOT NULL CHECK(step_index BETWEEN 0 AND 15),
                    language TEXT NOT NULL CHECK(language IN ('fa','en')), finished INTEGER NOT NULL);
            """)
        if self._path != ":memory:":
            try:
                Path(self._path).chmod(0o600)
            except OSError:
                pass

    # -- users --------------------------------------------------------------------------------------------------
    def create_user(self, username: str, password: str) -> None:
        username = username.strip()
        if not username or len(username) > 64 or not username.replace("_", "").replace(".", "").replace("-", "").isalnum():
            raise AuthError("username must be 1-64 characters: letters, digits, '.', '_' or '-'")
        if len(password) < min_password_length():
            raise AuthError(f"password must have at least {min_password_length()} characters")
        try:
            with self._lock:
                self._db.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                                 (username, hash_password(password), time.time()))
        except sqlite3.IntegrityError:
            raise AuthError("user already exists") from None

    def set_password(self, username: str, password: str) -> None:
        if len(password) < min_password_length():
            raise AuthError(f"password must have at least {min_password_length()} characters")
        with self._lock:
            cur = self._db.execute("UPDATE users SET password_hash = ? WHERE username = ?",
                                   (hash_password(password), username))
            if cur.rowcount == 0:
                raise AuthError("no such user")
            self._db.execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = ?)",
                             (username,))

    def list_users(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT username FROM users ORDER BY username")]

    def user_count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    # -- login / sessions ---------------------------------------------------------------------------------------
    def login(self, username: str, password: str, client: str = "") -> str:
        """Return a session token or raise AuthError. Same message for unknown user and wrong password."""
        throttle_key = f"{username.lower()}|{client}"
        now = time.time()
        recent = [t for t in self._failures.get(throttle_key, []) if now - t < FAILURE_WINDOW_S]
        if len(recent) >= MAX_FAILURES:
            raise AuthError("too many failed attempts, try again later")
        with self._lock:
            row = self._db.execute("SELECT id, password_hash, disabled FROM users WHERE username = ?",
                                   (username.strip(),)).fetchone()
        stored = row[1] if row else hash_password("x" * 12, salt=b"\0" * 16)  # constant work for unknown users
        ok = verify_password(password, stored) and row is not None and not row[2]
        if not ok:
            self._failures[throttle_key] = recent + [now]
            raise AuthError("invalid username or password")
        self._failures.pop(throttle_key, None)
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            self._db.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                             (_token_hash(token), row[0], now, now + SESSION_TTL_S))
        return token

    def user_for_token(self, token: str | None) -> str | None:
        if not token:
            return None
        with self._lock:
            row = self._db.execute(
                "SELECT u.username FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = ? AND s.expires_at > ? AND u.disabled = 0",
                (_token_hash(token), time.time())).fetchone()
        return row[0] if row else None

    def logout(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def tour_progress(self, username: str) -> dict:
        with self._lock:
            row = self._db.execute('SELECT p.version,p.step_index,p.language,p.finished FROM tour_progress p '
                                   'JOIN users u ON u.id=p.user_id WHERE u.username=?', (username,)).fetchone()
        return {'version': row[0], 'index': row[1], 'language': row[2], 'finished': bool(row[3])} if row else {
            'version': 'product-tour:v1', 'index': 0, 'language': 'fa', 'finished': False}

    def save_tour_progress(self, username: str, version: str, index: int, language: str, finished: bool) -> None:
        # This store contains only the closed progress vocabulary, never notes or source/object identifiers.
        if version != 'product-tour:v1' or type(index) is not int or not 0 <= index <= 15 or language not in ('fa','en'):
            raise AuthError('invalid tour progress')
        with self._lock:
            self._db.execute('INSERT INTO tour_progress(user_id,version,step_index,language,finished) '
                'SELECT id,?,?,?,? FROM users WHERE username=? '
                'ON CONFLICT(user_id) DO UPDATE SET version=excluded.version,step_index=excluded.step_index,'
                'language=excluded.language,finished=excluded.finished',
                (version, index, language, int(finished), username))
