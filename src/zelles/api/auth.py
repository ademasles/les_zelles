"""Who calls the API: the server's key, a person's own key, or a browser session.

The server's key (``ZELLES_API_KEY``) signs in as the owner, an administrator. Each
person added with ``zelles users add`` has a key of their own and a role: a member
reads, uploads and reviews; an administrator also deletes documents. Sign-in is always
on: a server started with no server key and no user adds a first administrator,
``admin``, and prints their key once (see ``first_admin``).

A key is read from the ``X-API-Key`` header only, never from a URL, where server logs
and browser history would keep it. A browser opens a session with its key and gets a
cookie that lets it read (downloads, page images, progress events) without the key in
its links; writes always need the header. The cookie names its holder and its end and
is signed with the workspace's secret over the holder's current key, so a new key or a
revoked user ends their sessions at once.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import secrets
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request

from zelles.storage.users import OWNER, Role, User, UserError, Users, hash_key

SESSION_COOKIE = "zelles_session"
SESSION_S = 12 * 3600
SAFE_METHODS = frozenset({"GET", "HEAD"})
SECRET_FILE = "session.key"  # noqa: S105 - a file name, not a secret


@dataclass(frozen=True)
class Principal:
    """Who a request comes from."""

    name: str | None  # None on an open server, where no one signs in
    role: Role
    subject: str  # what a session names: "owner" or "u<id>"
    fingerprint: str  # the SHA-256 of their current key

    @property
    def admin(self) -> bool:
        return self.role == "admin"


OPEN = Principal(name=None, role="admin", subject="", fingerprint="")


def workspace_secret(data_dir: Path) -> bytes:
    """The secret that signs sessions: made once per workspace, readable by its owner only.

    It is not in backups: a restored workspace makes a new one, and its sessions start over.
    """
    path = data_dir / SECRET_FILE
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=data_dir, prefix=".session-")  # mode 0600
        tmp = Path(name)
        try:
            os.write(fd, secrets.token_hex(32).encode())
            os.close(fd)
            with contextlib.suppress(FileExistsError):  # another server made it first
                path.hardlink_to(tmp)  # never replaces a secret already there
        finally:
            tmp.unlink()
    return bytes.fromhex(path.read_text().strip())


def sign(secret: bytes, subject: str, expires: int, fingerprint: str) -> str:
    """A session token: who, until when, and a signature over both and their key."""
    mac = hmac.new(secret, f"{subject}.{expires}.{fingerprint}".encode(), hashlib.sha256)
    return f"{subject}.{expires}.{mac.hexdigest()}"


class Authenticator:
    def __init__(self, server_key: str | None, users: Users, secret: bytes) -> None:
        self.server_key = server_key
        self.users = users
        self.secret = secret
        self.owner = Principal(OWNER, "admin", OWNER, hash_key(server_key)) if server_key else None

    def is_open(self) -> bool:
        """No server key and no user ever added: every request is let in."""
        return self.server_key is None and not self.users.any_user()

    def principal(self, request: Request) -> Principal | None:
        """Who the request comes from, or None when it proves no one."""
        if self.is_open():
            return OPEN
        key = request.headers.get("x-api-key", "")
        if key:
            return self._by_key(key)
        token = request.cookies.get(SESSION_COOKIE, "")
        if token and request.method in SAFE_METHODS:
            return self._by_session(token, time.time())
        return None

    def session(self, who: Principal, now: float) -> str:
        return sign(self.secret, who.subject, int(now) + SESSION_S, who.fingerprint)

    def _by_key(self, key: str) -> Principal | None:
        if self.server_key is not None and secrets.compare_digest(
            key.encode(), self.server_key.encode()
        ):
            return self.owner
        user = self.users.by_key(key)
        return _principal(user) if user is not None else None

    def _by_session(self, token: str, now: float) -> Principal | None:
        subject, _, rest = token.partition(".")
        expires, _, _ = rest.partition(".")
        if not expires.isdigit() or int(expires) < now:
            return None
        who = self._holder(subject)
        if who is None:
            return None
        expected = sign(self.secret, subject, int(expires), who.fingerprint)
        return who if hmac.compare_digest(expected.encode(), token.encode()) else None

    def _holder(self, subject: str) -> Principal | None:
        if subject == OWNER:
            return self.owner
        if subject.startswith("u") and subject[1:].isdigit():
            user = self.users.by_id(int(subject[1:]))
            return _principal(user) if user is not None else None
        return None


FIRST_ADMIN = "admin"


def first_admin(auth: Authenticator) -> str | None:
    """Add the first administrator when no one could sign in, and return their key.

    None when the server already has its own key or a user. The key is shown this once:
    the caller prints it to the console, never to the log file. A lost key is replaced
    with ``zelles users key admin``.
    """
    if not auth.is_open():
        return None
    try:
        return auth.users.add(FIRST_ADMIN, "admin")
    except UserError:  # another worker of the same server added it first
        return None


def _principal(user: User) -> Principal:
    return Principal(user.name, user.role, f"u{user.id}", user.key_hash)
