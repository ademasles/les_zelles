"""Which requests the server answers, and the security headers on every response.

A web page a user visits can make their browser call a server on the local network: by
pointing its own domain name at the server's address (DNS rebinding), or by posting to it
from another site. ``SameSiteRequests`` refuses both: the ``Host`` header must be a name the
server is known by, and a request that says which site sent it (``Origin``) must come from
the server's own pages or from an allowed origin.

The web UI loads only its own script and stylesheet, so its content security policy allows
nothing from elsewhere. FastAPI's API docs load Swagger UI and ReDoc from a CDN with an
inline script: they get the other headers but no policy. API responses carry tender text
and pages, so browsers are asked not to keep them on disk.
"""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
_EVERY_RESPONSE = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_API_DOCS = ("/docs", "/redoc")
_API = "/api/"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def host_name(host: str) -> str:
    """The name in a ``Host`` header or URL authority: no port, no IPv6 brackets, lower case."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:].partition("]")[0]
    return host.rpartition(":")[0] if host.count(":") == 1 else host


class SameSiteRequests:
    """ASGI middleware: answers only requests addressed to this server, from its own pages.

    ``hosts`` are the names the server is reached by, beside this machine's own
    (``localhost``, ``127.0.0.1``, ``::1``); ``*.example.fr`` covers every name under a
    domain and ``*`` turns the check off. ``origins`` are the other sites allowed to call
    the API from a browser.
    """

    def __init__(
        self, app: ASGIApp, hosts: Iterable[str] = (), origins: Iterable[str] = ()
    ) -> None:
        self.app = app
        names = {host_name(host) for host in hosts}
        self.any_host = "*" in names
        self.suffixes = tuple(name[1:] for name in names if name.startswith("*."))
        self.hosts = LOCAL_HOSTS | {name for name in names if "*" not in name}
        self.origins = frozenset(origin.rstrip("/").lower() for origin in origins)

    def _known(self, name: str) -> bool:
        return self.any_host or name in self.hosts or (bool(name) and name.endswith(self.suffixes))

    def _same_site(self, origin: str, host: str) -> bool:
        origin = origin.rstrip("/").lower()
        if "*" in self.origins or origin in self.origins:
            return True
        return bool(host) and urlsplit(origin).netloc == host.strip().lower()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        refusal: JSONResponse | None = None
        if not self._known(host_name(host)):
            refusal = JSONResponse({"detail": "Unknown host name"}, status_code=400)
        else:
            origin = headers.get("origin")
            if origin is not None and not self._same_site(origin, host):
                refusal = JSONResponse({"detail": "Request from another site"}, status_code=403)
        if refusal is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await refusal(scope, receive, send)
        else:
            await send({"type": "websocket.close", "code": 1008})


class SecurityHeaders:
    """ASGI middleware: adds the headers a response does not set itself."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _EVERY_RESPONSE.items():
                    headers.setdefault(name, value)
                if not path.startswith(_API_DOCS):
                    headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
                if path.startswith(_API):
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_with_headers)
