"""Zero-dependency HMAC-SHA256 Token Auth & Role Enforcement Middleware."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Optional

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

_ADMIN_ROLES = {"admin", "director", "superadmin"}
_PUBLIC_PATHS = {"/health", "/api/v1/config", "/api/v1/live/config"}
_ADMIN_ONLY_PREFIXES = ("/api/v1/knowledge/ingest", "/api/v1/plugins", "/api/v1/telemetry")


@dataclass(frozen=True)
class AuthUser:
    username: str
    role: str


def _b64_enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_dec(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def issue_access_token(
    username: str,
    role: str,
    secret_key: str,
    ttl_seconds: int = 28800,
) -> str:
    if not secret_key or len(secret_key) < 16:
        raise ValueError("AUTH_SECRET_KEY must be at least 16 characters.")
    payload = {
        "sub": username.strip(),
        "role": (role or "staff").strip().lower(),
        "exp": int(time.time()) + ttl_seconds,
    }
    body = _b64_enc(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = _b64_enc(hmac.new(secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_access_token(token: str, secret_key: str) -> Optional[AuthUser]:
    if not token or not secret_key or "." not in token:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = _b64_enc(hmac.new(secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64_dec(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        username = str(payload.get("sub", "")).strip()
        role = str(payload.get("role", "staff")).strip().lower()
        if not username:
            return None
        return AuthUser(username=username, role=role)
    except Exception:
        return None


def extract_token_from_request(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get("session_token", "").strip()


class CoreAuthMiddleware(BaseHTTPMiddleware):
    """Opt-in Bearer/Cookie token middleware that enforces verified roles on API routes."""

    def __init__(self, app, *, enabled: bool = False, secret_key: str = "") -> None:
        super().__init__(app)
        self.enabled = enabled
        self.secret_key = secret_key

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not self.enabled or not path.startswith("/api/v1/") or path in _PUBLIC_PATHS or request.method == "OPTIONS":
            return await call_next(request)

        token = extract_token_from_request(request)
        user = verify_access_token(token, self.secret_key)
        if user is None:
            return JSONResponse(
                {"detail": "Authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )

        if any(path.startswith(prefix) for prefix in _ADMIN_ONLY_PREFIXES) and user.role not in _ADMIN_ROLES:
            return JSONResponse({"detail": "Admin role required for this operation"}, status_code=403)

        request.state.auth_user = user
        return await call_next(request)
