"""Security response headers and configurable sliding-window rate limiting middleware."""

from collections import defaultdict, deque
import threading
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings

AI_PREFIXES = (
    "/api/rag/",
    "/api/translations/",
)
AI_ACTION_SUFFIXES = (
    "/generate",
    "/translate",
    "/analyze",
    "/start",
)


def _classify_bucket(path: str) -> str:
    if path == "/api/auth/languages":
        return "general"
    if path.startswith("/api/auth/"):
        return "auth"
    if path.startswith(AI_PREFIXES) or any(path.endswith(sfx) for sfx in AI_ACTION_SUFFIXES):
        return "ai"
    return "general"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach standard browser hardening security headers on all HTTP responses."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(self), microphone=(self), display-capture=(self)",
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP sliding-window (60s) rate limiter for general, auth, and AI endpoints."""

    def __init__(self, app):
        super().__init__(app)
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        path = request.url.path
        if path == "/api/health" or path.startswith("/uploads"):
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        enforce_header = request.headers.get("X-Enforce-RateLimit") == "1"
        if client_host == "testclient" and not enforce_header:
            return await call_next(request)

        bucket = _classify_bucket(path)
        limit = {
            "auth": max(1, int(settings.RATE_LIMIT_AUTH_PER_MINUTE)),
            "ai": max(1, int(settings.RATE_LIMIT_AI_PER_MINUTE)),
            "general": max(1, int(settings.RATE_LIMIT_GENERAL_PER_MINUTE)),
        }[bucket]

        key = (bucket, client_host)
        now = time.monotonic()
        cutoff = now - 60.0

        with self._lock:
            window = self._hits[key]
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) >= limit:
                retry_after = max(1, int(round(60.0 - (now - window[0]))))
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Rate limit exceeded for {bucket} endpoints. Try again in {retry_after}s."
                    },
                    headers={"Retry-After": str(retry_after)},
                )
            window.append(now)

        return await call_next(request)
