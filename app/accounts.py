from __future__ import annotations

import hashlib
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from .db import (
    Migrations,
    atomic,
    connect,
    ensure_column,
    integrity_error_types,
    is_postgres,
)

ROLES = ("creator", "brand", "admin")
PBKDF2_ROUNDS = 240_000
SESSION_TTL = 14 * 24 * 60 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    role TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""

RECOVERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_recovery_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL,
    token_digest TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_account_recovery_digest
    ON account_recovery_tokens(token_digest);
CREATE INDEX IF NOT EXISTS idx_account_recovery_user
    ON account_recovery_tokens(user_id, purpose);
"""


def _session_key(token: str) -> str:
    """Sessions are stored as digests so a database read cannot resume a session."""
    return hashlib.sha256(token.encode()).hexdigest()


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS).hex()


def _upgrade_account_registration_v2(conn: Any) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS provider_identities ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "user_id INTEGER NOT NULL,"
        "provider TEXT NOT NULL,"
        "provider_subject TEXT NOT NULL,"
        "email TEXT NOT NULL DEFAULT '',"
        "profile_picture_url TEXT NOT NULL DEFAULT '',"
        "created_at INTEGER NOT NULL,"
        "UNIQUE(provider, provider_subject),"
        "UNIQUE(user_id, provider))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS login_events ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "user_id INTEGER,"
        "email TEXT NOT NULL DEFAULT '',"
        "provider TEXT NOT NULL,"
        "success INTEGER NOT NULL DEFAULT 0,"
        "ip_address TEXT NOT NULL DEFAULT '',"
        "user_agent TEXT NOT NULL DEFAULT '',"
        "failure_reason TEXT NOT NULL DEFAULT '',"
        "created_at INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_login_events_user"
        " ON login_events(user_id, created_at)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS moderation_notes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "user_id INTEGER NOT NULL,"
        "admin_id INTEGER NOT NULL,"
        "note TEXT NOT NULL,"
        "created_at INTEGER NOT NULL)"
    )
    columns = {
        "provider": "TEXT",
        "provider_subject": "TEXT",
        "profile_picture_url": "TEXT",
        "phone": "TEXT",
        "country": "TEXT",
        "state": "TEXT",
        "city": "TEXT",
        "last_login_at": "INTEGER",
        "account_status": "TEXT",
        "verification_status": "TEXT",
        "terms_accepted_at": "INTEGER",
        "privacy_accepted_at": "INTEGER",
        "last_failed_login_at": "INTEGER",
        "failed_login_count": "INTEGER",
    }
    for name, ddl in columns.items():
        ensure_column(conn, "users", name, ddl, commit=False)
    conn.execute(
        "UPDATE users SET provider='email' WHERE provider IS NULL OR provider=''"
    )
    conn.execute(
        "UPDATE users SET account_status='ACTIVE' WHERE account_status IS NULL OR account_status=''"
    )
    conn.execute(
        "UPDATE users SET verification_status='PENDING'"
        " WHERE verification_status IS NULL OR verification_status=''"
    )
    conn.execute(
        "UPDATE users SET failed_login_count=0 WHERE failed_login_count IS NULL"
    )


def _upgrade_account_recovery_v3(conn: Any) -> None:
    ensure_column(
        conn,
        "users",
        "email_verified",
        "INTEGER NOT NULL DEFAULT 1",
        commit=False,
    )
    conn.executescript(RECOVERY_SCHEMA)


class AccountStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = connect(self.path)
        Migrations(self._db, "accounts").run({
            1: SCHEMA,
            2: ("account_registration_fields_v2", _upgrade_account_registration_v2),
            3: ("account_email_verification_and_recovery_v3",
                _upgrade_account_recovery_v3),
        }, legacy_checksums={
            2: {
                hashlib.sha256(
                    b"account_email_verification_and_recovery_v2"
                ).hexdigest(),
            },
        })

    def create_user(self, email: str, password: str, role: str, name: str,
                    **fields: Any) -> Any:
        email = email.strip().lower()
        name = name.strip()
        if role not in ROLES:
            raise ValueError("Unknown role.")
        if email and ("@" not in email or len(email) > 254):
            raise ValueError("Enter a valid email address.")
        if role != "admin" and fields.get("provider", "email") == "email" and len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if not name:
            raise ValueError("Name is required.")
        salt = os.urandom(16)
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO users(email, password_hash, salt, role, name, created_at,"
                    " email_verified) VALUES(?,?,?,?,?,?,1)",
                    (email, _hash(password, salt), salt.hex(), role, name, int(time.time())),
                )
                user_id = cur.lastrowid
                allowed = {
                    "provider", "provider_subject", "profile_picture_url", "phone",
                    "country", "state", "city", "account_status",
                    "verification_status", "terms_accepted_at", "privacy_accepted_at",
                    "email_verified",
                }
                updates = {key: fields[key] for key in allowed if key in fields}
                if updates:
                    columns = ", ".join(f"{key}=?" for key in updates)
                    self._db.execute(
                        f"UPDATE users SET {columns} WHERE id=?",
                        (*updates.values(), user_id),
                    )
                self._db.commit()
            except integrity_error_types() as exc:
                self._db.rollback()
                raise ValueError("That email is already registered.") from exc
        return self.user(user_id)  # type: ignore[return-value]

    def user(self, user_id: int) -> Any | None:
        return self._db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()

    def by_email(self, email: str) -> Any | None:
        return self._db.execute(
            "SELECT * FROM users WHERE email=?", (email.strip().lower(),)
        ).fetchone()

    def admin_count(self) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) AS count FROM users WHERE role='admin'"
        ).fetchone()
        return int(row["count"] if row else 0)

    def authenticate(self, email: str, password: str) -> Any | None:
        row = self.by_email(email)
        if row is None:
            return None
        expected = row["password_hash"]
        actual = _hash(password, bytes.fromhex(row["salt"]))
        return row if secrets.compare_digest(expected, actual) else None

    def provider_identity(self, provider: str, provider_subject: str) -> Any | None:
        row = self._db.execute(
            "SELECT u.* FROM provider_identities pi JOIN users u ON u.id=pi.user_id"
            " WHERE pi.provider=? AND pi.provider_subject=?",
            (provider, provider_subject),
        ).fetchone()
        return row

    def link_provider(self, user_id: int, provider: str, provider_subject: str,
                      email: str = "", profile_picture_url: str = "") -> Any:
        now = int(time.time())
        with self._lock, atomic(self._db, immediate=True):
            self._db.execute(
                "INSERT INTO provider_identities(user_id, provider, provider_subject,"
                " email, profile_picture_url, created_at)"
                " VALUES(?,?,?,?,?,?)"
                " ON CONFLICT(user_id, provider) DO UPDATE SET"
                " provider_subject=excluded.provider_subject,"
                " email=excluded.email,"
                " profile_picture_url=excluded.profile_picture_url",
                (user_id, provider, provider_subject, email, profile_picture_url, now),
            )
            self._db.execute(
                "UPDATE users SET provider=?, provider_subject=?,"
                " profile_picture_url=? WHERE id=?",
                (provider, provider_subject, profile_picture_url, user_id),
            )
            self._db.commit()
        return self.user(user_id)

    def record_login(self, user_id: int, provider: str, ip_address: str = "",
                     user_agent: str = "", success: bool = True,
                     failure_reason: str = "") -> None:
        now = int(time.time())
        with self._lock:
            self._db.execute(
                "INSERT INTO login_events(user_id, email, provider, success,"
                " ip_address, user_agent, failure_reason, created_at)"
                " SELECT id, email, ?, ?, ?, ?, ?, ? FROM users WHERE id=?",
                (provider, 1 if success else 0, ip_address[:100], user_agent[:255],
                 failure_reason[:255], now, user_id),
            )
            if success:
                self._db.execute(
                    "UPDATE users SET last_login_at=?, failed_login_count=0,"
                    " last_failed_login_at=NULL WHERE id=?",
                    (now, user_id),
                )
            else:
                self._db.execute(
                    "UPDATE users SET failed_login_count=COALESCE(failed_login_count,0)+1,"
                    " last_failed_login_at=? WHERE id=?",
                    (now, user_id),
                )
            self._db.commit()

    def record_failed_login(self, email: str, provider: str, ip_address: str = "",
                            user_agent: str = "", failure_reason: str = "") -> None:
        row = self.by_email(email)
        now = int(time.time())
        with self._lock:
            self._db.execute(
                "INSERT INTO login_events(user_id, email, provider, success,"
                " ip_address, user_agent, failure_reason, created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (row["id"] if row else None, email.lower(), provider, 0,
                 ip_address[:100], user_agent[:255], failure_reason[:255], now),
            )
            if row:
                self._db.execute(
                    "UPDATE users SET failed_login_count=COALESCE(failed_login_count,0)+1,"
                    " last_failed_login_at=? WHERE id=?",
                    (now, row["id"]),
                )
            self._db.commit()

    def set_account_status(self, user_id: int, status: str) -> bool:
        if status not in ("ACTIVE", "SUSPENDED", "REJECTED"):
            raise ValueError("invalid account status")
        with self._lock:
            cur = self._db.execute(
                "UPDATE users SET account_status=? WHERE id=?", (status, user_id)
            )
            self._db.commit()
        return cur.rowcount == 1

    def set_verification_status(self, user_id: int, status: str) -> bool:
        if status not in ("PENDING", "VERIFIED", "REJECTED"):
            raise ValueError("invalid verification status")
        with self._lock:
            cur = self._db.execute(
                "UPDATE users SET verification_status=?, email_verified=? WHERE id=?",
                (status, 1 if status == "VERIFIED" else 0, user_id),
            )
            self._db.commit()
        return cur.rowcount == 1

    def add_moderation_note(self, user_id: int, admin_id: int, note: str) -> bool:
        note = note.strip()
        if not note:
            return False
        with self._lock:
            self._db.execute(
                "INSERT INTO moderation_notes(user_id, admin_id, note, created_at)"
                " VALUES(?,?,?,?)",
                (user_id, admin_id, note[:4000], int(time.time())),
            )
            self._db.commit()
        return True
    @staticmethod
    def _token_digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create_recovery_token(self, email: str, purpose: str,
                              ttl_seconds: int = 3600) -> tuple[Any | None, str | None]:
        if purpose not in ("verify", "reset"):
            raise ValueError("unknown recovery purpose")
        row = self.by_email(email)
        if row is None:
            return None, None
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._lock:
            self._db.execute(
                "UPDATE account_recovery_tokens SET used_at=?"
                " WHERE user_id=? AND purpose=? AND used_at IS NULL",
                (now, int(row["id"]), purpose),
            )
            self._db.execute(
                "INSERT INTO account_recovery_tokens"
                "(user_id,purpose,token_digest,expires_at,used_at,created_at)"
                " VALUES(?,?,?,?,NULL,?)",
                (int(row["id"]), purpose, self._token_digest(token),
                 now + ttl_seconds, now),
            )
            self._db.commit()
        return row, token

    def consume_recovery_token(self, token: str, purpose: str,
                               new_password: str | None = None) -> Any | None:
        if purpose not in ("verify", "reset"):
            raise ValueError("unknown recovery purpose")
        if purpose == "reset" and (
                new_password is None or len(new_password) < 8):
            raise ValueError("Password must be at least 8 characters.")
        digest = self._token_digest(token)
        now = int(time.time())
        with self._lock:
            row = self._db.execute(
                "SELECT r.*, u.email, u.role, u.name"
                " FROM account_recovery_tokens r"
                " JOIN users u ON u.id=r.user_id"
                " WHERE r.token_digest=? AND r.purpose=?"
                " AND r.used_at IS NULL AND r.expires_at>?",
                (digest, purpose, now),
            ).fetchone()
            if row is None:
                return None
            if purpose == "verify":
                self._db.execute(
                    "UPDATE users SET email_verified=1, verification_status='VERIFIED'"
                    " WHERE id=?",
                    (int(row["user_id"]),),
                )
            else:
                salt = os.urandom(16)
                self._db.execute(
                    "UPDATE users SET password_hash=?, salt=? WHERE id=?",
                    (_hash(new_password or "", salt), salt.hex(), int(row["user_id"])),
                )
            self._db.execute(
                "UPDATE account_recovery_tokens SET used_at=?"
                " WHERE id=?",
                (now, int(row["id"])),
            )
            self._db.commit()
            return self.user(int(row["user_id"]))

    def create_session(self, user_id: int, ttl: int = SESSION_TTL) -> str:
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._lock:
            self._db.execute(
                "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES(?,?,?,?)",
                (_session_key(token), user_id, now, now + ttl),
            )
            self._db.commit()
        return token

    def session_user(self, token: str | None) -> Any | None:
        if not token:
            return None
        row = self._db.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id"
            " WHERE s.token=? AND s.expires_at > ?",
            (_session_key(token), int(time.time())),
        ).fetchone()
        return row

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE token=?", (_session_key(token),))
            self._db.commit()

    def purge_sessions(self) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
            self._db.commit()
        return cur.rowcount

    def count_users(self) -> dict[str, int]:
        rows = self._db.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role").fetchall()
        return {row["role"]: row["n"] for row in rows}

    def list_users(self, limit: int = 100) -> list[Any]:
        return self._db.execute(
            "SELECT id, email, role, name, created_at FROM users ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def admin_users(self, role: str = "", provider: str = "",
                    verification_status: str = "", account_status: str = "",
                    q: str = "", date_from: str = "", date_to: str = "",
                    sort: str = "created_at_desc", limit: int = 50,
                    offset: int = 0) -> list[Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if role:
            clauses.append("role=?")
            params.append(role)
        if provider:
            clauses.append("provider=?")
            params.append(provider)
        if verification_status:
            clauses.append("verification_status=?")
            params.append(verification_status)
        if account_status:
            clauses.append("account_status=?")
            params.append(account_status)
        if q:
            clauses.append("(LOWER(name) LIKE ? OR LOWER(email) LIKE ? OR CAST(id AS TEXT) LIKE ?)")
            needle = f"%{q.lower()}%"
            params.extend((needle, needle, q))
        if date_from:
            clauses.append("created_at>=?")
            params.append(int(date_from))
        if date_to:
            clauses.append("created_at<=?")
            params.append(int(date_to))
        order = "created_at DESC"
        if sort == "name":
            order = "LOWER(name) ASC" if is_postgres() else "name COLLATE NOCASE ASC"
        elif sort == "last_login":
            order = "last_login_at DESC"
        elif sort == "created_at_asc":
            order = "created_at ASC"
        sql = "SELECT * FROM users"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
        params.extend((limit, offset))
        return self._db.execute(sql, tuple(params)).fetchall()

    def admin_count_filtered(self, role: str = "", provider: str = "",
                             verification_status: str = "", account_status: str = "",
                             q: str = "") -> int:
        clauses: list[str] = []
        params: list[Any] = []
        if role:
            clauses.append("role=?")
            params.append(role)
        if provider:
            clauses.append("provider=?")
            params.append(provider)
        if verification_status:
            clauses.append("verification_status=?")
            params.append(verification_status)
        if account_status:
            clauses.append("account_status=?")
            params.append(account_status)
        if q:
            clauses.append("(LOWER(name) LIKE ? OR LOWER(email) LIKE ? OR CAST(id AS TEXT) LIKE ?)")
            needle = f"%{q.lower()}%"
            params.extend((needle, needle, q))
        sql = "SELECT COUNT(*) AS count FROM users"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        row = self._db.execute(sql, tuple(params)).fetchone()
        return int(row["count"] if row else 0)

    def login_history(self, user_id: int, limit: int = 50) -> list[Any]:
        return self._db.execute(
            "SELECT * FROM login_events WHERE user_id=?"
            " ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()

    def moderation_notes_for(self, user_id: int) -> list[Any]:
        return self._db.execute(
            "SELECT * FROM moderation_notes WHERE user_id=?"
            " ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()

    def close(self) -> None:
        self._db.close()
