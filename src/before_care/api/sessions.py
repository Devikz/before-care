"""Local password and session state. The database stores token digests."""

import hmac
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from time import time
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException

from before_care.api.audit import AuditEvent, AuditStore
from before_care.api.permissions import PERMISSIONS, UserRole, permit, require_current
from before_care.contracts import Contract, Identifier
from before_care.lifecycle import Actor

LOGIN = re.compile(r"^[a-z][a-z0-9_.-]{2,39}$", re.ASCII)
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$", re.ASCII)
COOKIE = "before_care_session"
SESSION_AGE = 8 * 60 * 60
IDLE_AGE = 20 * 60
ATTEMPT_WINDOW = 5 * 60
PASSWORD = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)
ROLES = frozenset(PERMISSIONS)

ACCOUNT_FIELDS = """
    actor_id TEXT PRIMARY KEY, login TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN (
        'specialist','clinician','reviewer','finance','management','administrator'
    )),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
"""
DDL = f"""
CREATE TABLE IF NOT EXISTS local_user ({ACCOUNT_FIELDS});
CREATE TABLE IF NOT EXISTS local_session (
    token_digest TEXT PRIMARY KEY, actor_id TEXT NOT NULL REFERENCES local_user(actor_id),
    created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, last_seen INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS local_session_expiry ON local_session(expires_at);
CREATE TABLE IF NOT EXISTS local_auth_attempt (
    login_digest TEXT NOT NULL, attempted_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS local_auth_window ON local_auth_attempt(attempted_at, login_digest);
"""


class InvalidCredentials(ValueError):
    pass


class LoginThrottled(ValueError):
    pass


class Account(Contract):
    actor_id: Identifier
    login: str
    role: UserRole
    active: bool


@dataclass(frozen=True)
class Session:
    actor: Actor
    token: str
    expires_at: int

    @property
    def csrf(self) -> str:
        return hmac.new(self.token.encode(), b"before-care-csrf-v1", "sha256").hexdigest()

    def matches_csrf(self, value: str | None) -> bool:
        return bool(
            value and len(value) == 64 and value.isascii() and hmac.compare_digest(self.csrf, value)
        )


def _digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _stamp(now: int | None) -> int:
    return int(time()) if now is None else now


class SessionStore:
    def __init__(self, database: Path) -> None:
        self.database = database
        self.dummy = PASSWORD.hash(token_urlsafe(32))
        with self._session() as connection:
            self._migrate_accounts(connection)
            connection.executescript(DDL)

    @staticmethod
    def _migrate_accounts(connection: sqlite3.Connection) -> None:
        fields = {row["name"] for row in connection.execute("PRAGMA table_info(local_user)")}
        if not fields or "active" in fields:
            return
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute("PRAGMA table_info(local_user)")
        if "active" not in {row["name"] for row in current}:
            connection.execute(f"CREATE TABLE local_user_updated ({ACCOUNT_FIELDS})")
            connection.execute(
                "INSERT INTO local_user_updated (actor_id, login, password_hash, role) "
                "SELECT actor_id, login, password_hash, role FROM local_user"
            )
            connection.execute("DROP TABLE local_user")
            connection.execute("ALTER TABLE local_user_updated RENAME TO local_user")
            connection.execute("DELETE FROM local_session")
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("Account migration failed referential checks")
        connection.commit()
        connection.execute("PRAGMA foreign_keys = ON")

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.database, timeout=5)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection

    def add_user(self, login: str, password: str, actor_id: str, role: UserRole) -> None:
        if not LOGIN.fullmatch(login) or not 16 <= len(password) <= 128 or role not in ROLES:
            raise ValueError("invalid local user data")
        actor = Actor(actor_id=actor_id, role=role)
        with self._session() as connection:
            connection.execute(
                "INSERT INTO local_user (actor_id, login, password_hash, role) VALUES (?, ?, ?, ?)",
                (actor.actor_id, login, PASSWORD.hash(password), actor.role),
            )

    def accounts(self, actor: Actor) -> tuple[Account, ...]:
        permit(actor, "administer")
        with self._session() as db:
            require_current(db, actor)
            rows = db.execute("SELECT actor_id, login, role, active FROM local_user ORDER BY login")
            return tuple(Account.model_validate(dict(row)) for row in rows)

    def register(self, actor: Actor, login: str, role: UserRole) -> Account:
        permit(actor, "administer")
        if not LOGIN.fullmatch(login) or role == "administrator":
            raise HTTPException(422, "Choose a valid login and employee role")
        account = Account(
            actor_id="EMP-" + uuid4().hex.upper(), login=login, role=role, active=False,
        )
        password_hash = PASSWORD.hash(token_urlsafe(32))
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            try:
                db.execute(
                    "INSERT INTO local_user VALUES (?, ?, ?, ?, 0)",
                    (account.actor_id, account.login, password_hash, role),
                )
            except sqlite3.IntegrityError as error:
                raise HTTPException(409, "The login is already registered") from error
            self._account_event(db, "account_created", actor, account.actor_id)
        return account

    def update_account(self, actor: Actor, actor_id: str, role: UserRole, active: bool) -> Account:
        permit(actor, "administer")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            require_current(db, actor)
            row = db.execute(
                "SELECT actor_id, login, role, active FROM local_user WHERE actor_id = ?",
                (actor_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Account unavailable")
            if row["role"] == "administrator" or role == "administrator":
                raise HTTPException(403, "Administrator identities require local operator access")
            if row["role"] == role and bool(row["active"]) == active:
                return Account.model_validate(dict(row))
            db.execute("UPDATE local_user SET role = ?, active = ? WHERE actor_id = ?",
                       (role, active, actor_id))
            db.execute("DELETE FROM local_session WHERE actor_id = ?", (actor_id,))
            if row["role"] != role:
                db.execute("DELETE FROM local_case_assignment WHERE actor_id = ?", (actor_id,))
                self._account_event(db, "account_role_changed", actor, actor_id, outcome=role)
            if bool(row["active"]) != active:
                self._account_event(db, "account_status_changed", actor, actor_id,
                                    outcome="enabled" if active else "disabled")
            return Account(actor_id=actor_id, login=row["login"], role=role, active=active)

    def provision(self, login: str, password: str) -> None:
        """Install a credential from the host account without exposing it through the app."""
        if not LOGIN.fullmatch(login) or not 16 <= len(password) <= 128:
            raise ValueError("Invalid login or password length")
        password_hash = PASSWORD.hash(password)
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT actor_id FROM local_user WHERE login = ?", (login,)).fetchone()
            if row is None:
                raise ValueError("Account unavailable")
            db.execute("UPDATE local_user SET password_hash = ?, active = 1 WHERE login = ?",
                       (password_hash, login))
            db.execute("DELETE FROM local_session WHERE actor_id = ?", (row["actor_id"],))
            self._account_event(db, "account_provisioned", Actor(
                actor_id="LOCAL-OPERATOR", role="system",
            ), row["actor_id"])

    @staticmethod
    def _account_event(
        db: sqlite3.Connection, kind: str, actor: Actor, target: str, *, outcome: str = "completed",
    ) -> None:
        AuditStore.append_to(db, AuditEvent(
            kind=kind, actor_id=actor.actor_id, role=actor.role, object_id=target, outcome=outcome,
            recorded_epoch=int(time()),
        ))

    def authenticate(
        self, login: str, password: str, old_token: str | None, *, now: int | None = None
    ) -> Session:
        stamp = _stamp(now)
        login = login.casefold()
        account = _digest(login)
        with self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM local_auth_attempt WHERE attempted_at < ?", (stamp - ATTEMPT_WINDOW,)
            )
            total, subject = connection.execute(
                "SELECT count(*), coalesce(sum(login_digest = ?), 0) FROM local_auth_attempt",
                (account,),
            ).fetchone()
            if total >= 20 or subject >= 5:
                raise LoginThrottled("Try again later")
            connection.execute("INSERT INTO local_auth_attempt VALUES (?, ?)", (account, stamp))
            user = connection.execute(
                "SELECT * FROM local_user WHERE login = ?", (login,)
            ).fetchone()
        stored = self.dummy if user is None else user["password_hash"]
        valid: bool
        try:
            valid = PASSWORD.verify(stored, password)
        except (VerificationError, InvalidHashError):
            valid = False
        if user is None or not valid or not user["active"]:
            raise InvalidCredentials("Invalid local credentials")
        actor = Actor(actor_id=user["actor_id"], role=user["role"])
        session = Session(actor, token_urlsafe(32), stamp + SESSION_AGE)
        with self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM local_user WHERE actor_id = ? AND role = ? "
                "AND password_hash = ? AND active = 1",
                (actor.actor_id, actor.role, stored),
            ).fetchone() is None:
                raise InvalidCredentials("Invalid local credentials")
            connection.execute(
                "DELETE FROM local_session WHERE expires_at <= ? OR last_seen <= ?",
                (stamp, stamp - IDLE_AGE),
            )
            if old_token and TOKEN.fullmatch(old_token):
                connection.execute(
                    "DELETE FROM local_session WHERE token_digest = ?", (_digest(old_token),)
                )
            connection.execute(
                "INSERT INTO local_session VALUES (?, ?, ?, ?, ?)",
                (_digest(session.token), actor.actor_id, stamp, session.expires_at, stamp),
            )
        return session

    def get(self, token: str | None, *, now: int | None = None) -> Session | None:
        if not token or not TOKEN.fullmatch(token):
            return None
        stamp = _stamp(now)
        with self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT s.actor_id, u.role, s.expires_at FROM local_session s "
                "JOIN local_user u USING(actor_id) WHERE token_digest = ? AND expires_at > ? "
                "AND last_seen > ? AND created_at <= ? AND u.active = 1",
                (_digest(token), stamp, stamp - IDLE_AGE, stamp),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE local_session SET last_seen = ? WHERE token_digest = ?",
                (stamp, _digest(token)),
            )
        return Session(Actor(actor_id=row["actor_id"], role=row["role"]), token, row["expires_at"])

    def revoke(self, session: Session) -> None:
        with self._session() as connection:
            connection.execute(
                "DELETE FROM local_session WHERE token_digest = ?", (_digest(session.token),)
            )
