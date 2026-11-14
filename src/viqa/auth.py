"""Login with two roles (T14a, D10): password hashing, users, login tokens and workspace owners.

Tables live in the sessions SQLite file. Passwords are hashed with scrypt from the standard library; only the
SHA-256 of a login token is stored, so a copied database cannot be used to log in.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Literal
from uuid import uuid4

Role = Literal["admin", "user"]
ROLES: tuple[Role, ...] = ("admin", "user")
Status = Literal["pending", "active"]
MAX_PENDING = 50
COOKIE = "viqa_auth"
MIN_PASSWORD = 8
MAX_PASSWORD = 200
USERNAME = re.compile(r"^[a-z0-9_.-]{3,32}$")
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


class AuthError(ValueError):
    """A request the user can fix (bad name, short password, last admin...); the message is shown as is."""


class TooManyPending(AuthError):
    """Too many accounts are waiting for approval."""


@dataclass(frozen=True)
class User:
    id: str
    username: str
    role: Role
    status: Status = "active"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# Checked when the user name is unknown, so a wrong name takes as long as a wrong password.
_DUMMY_HASH = hash_password("viqa-dummy-password", b"\0" * 16)


def check_username(username: str) -> str:
    name = username.strip().lower()
    if not USERNAME.fullmatch(name):
        raise AuthError("Tên đăng nhập gồm 3–32 ký tự: chữ thường không dấu, số, dấu chấm, gạch dưới, gạch ngang")
    return name


def check_password(password: str) -> str:
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AuthError(f"Mật khẩu cần từ {MIN_PASSWORD} đến {MAX_PASSWORD} ký tự")
    return password


def _now() -> datetime:
    return datetime.now(UTC)


def _token_sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthStore:
    """Users, login tokens and workspace owners on an existing SQLite connection (the sessions file)."""

    def __init__(self, connection: sqlite3.Connection, lock: Lock, ttl_hours: float = 12.0):
        self._connection = connection
        self._lock = lock
        self.ttl = timedelta(hours=ttl_hours)
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('pending', 'active'))
                );
                CREATE TABLE IF NOT EXISTS password_resets (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    requested_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_tokens (
                    token_sha TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspace_owners (
                    workspace_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL
                );
                """
            )
            columns = {row[1] for row in self._connection.execute("PRAGMA table_info(users)").fetchall()}
            if "status" not in columns:  # database from before T14d: every old account stays active
                self._connection.execute("ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'active' "
                                         "CHECK (status IN ('pending', 'active'))")

    # users
    def count(self, role: Role | None = None) -> int:
        with self._lock:
            if role is None:
                return int(self._connection.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            return int(self._connection.execute("SELECT COUNT(*) FROM users WHERE role = ?", (role,)).fetchone()[0])

    def _admins(self) -> int:
        """Admin count for callers that already hold the lock."""
        return int(self._connection.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0])

    def add_user(self, username: str, password: str, role: Role = "user", status: Status = "active",
                 max_pending: int | None = None) -> User:
        name, secret = check_username(username), check_password(password)
        if role not in ROLES:
            raise AuthError("Vai trò không hợp lệ")
        user = User(uuid4().hex, name, role, status)
        try:
            with self._lock, self._connection:
                if max_pending is not None and int(self._connection.execute(
                        "SELECT COUNT(*) FROM users WHERE status = 'pending'").fetchone()[0]) >= max_pending:
                    raise TooManyPending("Đang có quá nhiều yêu cầu chờ duyệt, vui lòng thử lại sau")
                self._connection.execute(
                    "INSERT INTO users(id, username, password_hash, role, created_at, status) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (user.id, name, hash_password(secret), role, _now().isoformat(), status),
                )
        except sqlite3.IntegrityError as exc:
            raise AuthError("Tên đăng nhập đã tồn tại") from exc
        return user

    def register(self, username: str, password: str) -> User:
        """Self-registration: always a plain user, waiting for an admin; the role is never an argument."""
        return self.add_user(username, password, "user", "pending", MAX_PENDING)

    def request_reset(self, username: str) -> None:
        """Record a password-reset request; unknown and pending accounts are ignored silently."""
        with self._lock, self._connection:
            row = self._connection.execute("SELECT id FROM users WHERE username = ? AND status = 'active'",
                                           (username.strip().lower(),)).fetchone()
            if row is not None:
                self._connection.execute(
                    "INSERT INTO password_resets(user_id, requested_at) VALUES (?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET requested_at = excluded.requested_at",
                    (row["id"], _now().isoformat()))

    def list_users(self) -> list[dict[str, str | None]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT u.id, u.username, u.role, u.created_at, u.status, r.requested_at AS reset_requested_at "
                "FROM users AS u LEFT JOIN password_resets AS r ON r.user_id = u.id ORDER BY u.username").fetchall()
        return [dict(row) for row in rows]

    def get_user(self, user_id: str) -> User:
        with self._lock:
            row = self._connection.execute("SELECT id, username, role, status FROM users WHERE id = ?",
                                           (user_id,)).fetchone()
        if row is None:
            raise KeyError(user_id)
        return User(row["id"], row["username"], row["role"], row["status"])

    def find_user(self, username: str) -> User:
        with self._lock:
            row = self._connection.execute("SELECT id, username, role, status FROM users WHERE username = ?",
                                           (username.strip().lower(),)).fetchone()
        if row is None:
            raise KeyError(username)
        return User(row["id"], row["username"], row["role"], row["status"])

    def update_user(self, user_id: str, role: Role | None = None, password: str | None = None,
                    status: Status | None = None) -> User:
        if role is not None and role not in ROLES:
            raise AuthError("Vai trò không hợp lệ")
        if status is not None and status != "active":
            raise AuthError("Chỉ có thể duyệt tài khoản chờ duyệt")
        with self._lock, self._connection:  # the last-admin check and the write share one lock and transaction
            row = self._connection.execute("SELECT role, status FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise KeyError(user_id)
            if status is not None and row["status"] != "pending":
                raise AuthError("Chỉ có thể duyệt tài khoản chờ duyệt")
            if role == "user" and row["role"] == "admin" and self._admins() <= 1:
                raise AuthError("Hệ thống cần ít nhất một quản trị viên")
            if role is not None:
                self._connection.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
            if status is not None:
                self._connection.execute("UPDATE users SET status = 'active' WHERE id = ?", (user_id,))
            if password is not None:
                self._connection.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
                self._connection.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                                         (hash_password(check_password(password)), user_id))
                self._connection.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))
        return self.get_user(user_id)

    def remove_user(self, user_id: str) -> None:
        with self._lock, self._connection:  # the last-admin check and the delete share one lock and transaction
            row = self._connection.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise KeyError(user_id)
            if row["role"] == "admin" and self._admins() <= 1:
                raise AuthError("Hệ thống cần ít nhất một quản trị viên")
            self._connection.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))
            self._connection.execute("DELETE FROM workspace_owners WHERE user_id = ?", (user_id,))
            self._connection.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
            self._connection.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # login
    def authenticate(self, username: str, password: str) -> User | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT id, username, role, status, password_hash FROM users WHERE username = ?",
                (username.strip().lower(),)).fetchone()
        if row is None:
            verify_password(password, _DUMMY_HASH)
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return User(row["id"], row["username"], row["role"], row["status"])

    def issue_token(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        created = _now()
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO auth_tokens(token_sha, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_token_sha(token), user.id, created.isoformat(), (created + self.ttl).isoformat()),
            )
        return token

    def user_for_token(self, token: str | None) -> User | None:
        if not token:
            return None
        sha = _token_sha(token)
        with self._lock, self._connection:
            row = self._connection.execute(
                """
                SELECT u.id, u.username, u.role, u.status, t.expires_at FROM auth_tokens AS t
                JOIN users AS u ON u.id = t.user_id WHERE t.token_sha = ? AND u.status = 'active'
                """, (sha,)).fetchone()
            if row is None:
                return None
            if datetime.fromisoformat(row["expires_at"]) <= _now():
                self._connection.execute("DELETE FROM auth_tokens WHERE token_sha = ?", (sha,))
                return None
        return User(row["id"], row["username"], row["role"], row["status"])

    def revoke(self, token: str | None) -> None:
        if token:
            with self._lock, self._connection:
                self._connection.execute("DELETE FROM auth_tokens WHERE token_sha = ?", (_token_sha(token),))

    # workspace owners
    def set_owner(self, workspace_id: str, user_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO workspace_owners(workspace_id, user_id) VALUES (?, ?) "
                "ON CONFLICT(workspace_id) DO UPDATE SET user_id = excluded.user_id", (workspace_id, user_id))

    def owner_of(self, workspace_id: str) -> str | None:
        with self._lock:
            row = self._connection.execute("SELECT user_id FROM workspace_owners WHERE workspace_id = ?",
                                           (workspace_id,)).fetchone()
        return None if row is None else str(row["user_id"])

    def drop_owner(self, workspace_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM workspace_owners WHERE workspace_id = ?", (workspace_id,))
