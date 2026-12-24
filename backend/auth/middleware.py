"""
Default-deny access control for every HTTP route and WebSocket.

Anything not listed as public needs a session, so a newly added route is
protected without anyone remembering to do it.
"""

import logging
from typing import Optional
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from auth.service import (
    ADMIN_KEY_PRINCIPAL,
    LOCAL_PRINCIPAL,
    Principal,
    auth_service,
    is_admin_key,
)
from config import settings

logger = logging.getLogger(__name__)

PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
}
LOCAL_DOCS_PATHS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
ADMIN_PREFIX = "/api/admin/"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
WS_CLOSE_UNAUTHENTICATED = 4401


def requires_owner(method: str, path: str) -> bool:
    return (
        path.startswith(ADMIN_PREFIX)
        or path == "/api/users"
        or path.startswith("/api/users/")
        or (path == "/api/levels" and method not in SAFE_METHODS)
    )


def origin_allowed(conn: HTTPConnection) -> bool:
    """Browsers always send Origin on WebSocket and state-changing requests.
    Clients that omit it are not browsers, so cross-site attacks don't apply."""
    origin = conn.headers.get("origin")
    if origin is None:
        return True
    allowed = settings.cors_origins_list
    return (
        "*" in allowed
        or origin in allowed
        or urlsplit(origin).netloc == conn.headers.get("host")
    )


class AuthMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        rejection = await self._check(scope)
        if rejection is None:
            await self.app(scope, receive, send)
            return

        status, detail = rejection
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": WS_CLOSE_UNAUTHENTICATED})
        else:
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)

    async def _check(self, scope: Scope) -> Optional[tuple[int, str]]:
        conn = HTTPConnection(scope)
        path = scope["path"]
        method = scope.get("method", "WEBSOCKET")

        if method not in SAFE_METHODS and not origin_allowed(conn):
            return 403, "Origin not allowed."
        if (method, path) in PUBLIC_ROUTES:
            return None
        if not settings.is_deployed and path in LOCAL_DOCS_PATHS:
            return None

        try:
            principal = await self._identify(conn, path)
        except Exception as exc:
            logger.error("Session lookup failed: %s", exc)
            return 503, "Login service unavailable. Try again shortly."
        if principal is None:
            return 401, "Not logged in."
        if requires_owner(method, path) and not principal.is_owner:
            return 403, "Owner access required."

        scope.setdefault("state", {})["principal"] = principal
        return None

    @staticmethod
    async def _identify(conn: HTTPConnection, path: str) -> Optional[Principal]:
        if not settings.AUTH_ENABLED:
            return LOCAL_PRINCIPAL
        if path.startswith(ADMIN_PREFIX) and is_admin_key(conn.headers.get("x-admin-key")):
            return ADMIN_KEY_PRINCIPAL
        return await auth_service.resolve_session(
            conn.cookies.get(settings.session_cookie_name)
        )
