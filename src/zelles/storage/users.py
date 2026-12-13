"""People who may use the server, each with a personal key.

A key is shown once, when it is made, and kept only as its SHA-256: it is 32 random bytes,
so a fast hash is enough, and a copy of the database gives no key away. A user is revoked,
never deleted, so the names on past reviews keep their meaning; a new key gives a revoked
user their access back.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from zelles.storage.db import UserRow

Role = Literal["member", "admin"]
ROLES: tuple[Role, ...] = get_args(Role)
OWNER = "owner"  # the name the server's own key, ZELLES_API_KEY, signs in as
KEY_PREFIX = "zk_"
_NAME = re.compile(r"^\w[\w .'-]{0,63}$")


class UserError(ValueError):
    """A user that cannot be added, found or changed: the message says why."""


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: Role
    key_hash: str


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


class Users:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def add(self, name: str, role: Role = "member") -> str:
        """Add a user and return their key, which is shown this once."""
        name = name.strip()
        if not _NAME.match(name) or name.casefold() == OWNER:
            raise UserError(
                f"{name!r} cannot be a user's name: up to 64 letters, digits, spaces, "
                f"dots, dashes and apostrophes, and not {OWNER!r}"
            )
        if role not in ROLES:
            raise UserError(f"the role is one of {', '.join(ROLES)}")
        key = new_key()
        with self.sessions.begin() as session:
            if _find(session, name) is not None:
                raise UserError(f"{name} is already a user: `zelles users key` gives a new key")
            session.add(UserRow(name=name, role=role, key_hash=hash_key(key)))
        return key

    def new_key(self, name: str) -> str:
        """Give a user a new key: the old one stops working, and a revoked user is back."""
        key = new_key()
        with self.sessions.begin() as session:
            row = _named(session, name)
            row.key_hash, row.revoked_at = hash_key(key), None
        return key

    def revoke(self, name: str) -> None:
        """Stop a user's key and sessions now. Their name stays on what they did."""
        with self.sessions.begin() as session:
            row = _named(session, name)
            row.revoked_at = row.revoked_at or datetime.now(UTC)

    def listing(self) -> list[dict[str, Any]]:
        with self.sessions() as session:
            rows = session.scalars(select(UserRow).order_by(UserRow.name)).all()
            return [
                {
                    "name": r.name,
                    "role": r.role,
                    "created_at": r.created_at,
                    "revoked_at": r.revoked_at,
                }
                for r in rows
            ]

    def by_key(self, key: str) -> User | None:
        """The active user whose key this is."""
        with self.sessions() as session:
            row = session.scalars(
                select(UserRow).where(
                    UserRow.key_hash == hash_key(key), UserRow.revoked_at.is_(None)
                )
            ).first()
            return _user(row) if row is not None else None

    def by_id(self, user_id: int) -> User | None:
        """The active user with this id."""
        with self.sessions() as session:
            row = session.get(UserRow, user_id)
            return _user(row) if row is not None and row.revoked_at is None else None

    def any_user(self) -> bool:
        """Whether a user was ever added: from then on every request needs a key, even
        once they are all revoked."""
        with self.sessions() as session:
            return session.scalars(select(UserRow.id).limit(1)).first() is not None


def _find(session: Session, name: str) -> UserRow | None:
    """The user of this name, whatever its case ("élodie" is "Élodie")."""
    wanted = name.strip().casefold()
    return next(
        (row for row in session.scalars(select(UserRow)) if row.name.casefold() == wanted), None
    )


def _named(session: Session, name: str) -> UserRow:
    row = _find(session, name)
    if row is None:
        raise UserError(f"no user named {name!r}: `zelles users list` gives them")
    return row


def _user(row: UserRow) -> User:
    return User(row.id, row.name, cast("Role", row.role), row.key_hash)
