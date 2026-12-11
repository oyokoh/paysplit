
"""HTTP middleware: security headers, rate limiting, body-size cap.

Rate limiting is an in-memory fixed window per client IP.
For multiple application instances, use Redis-backed rate limiting.
"""

import time
from collections import defaultdict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"

        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data:; "
            "font-src 'self' data: https://cdn.jsdelivr.net; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
        )

        response.headers["Cache-Control"] = "no-store"

        if settings.is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )

        return response


class BodySizeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        length = request.headers.get("content-length")

        if length is not None:
            try:
                if int(length) > settings.max_request_body_bytes:
                    return JSONResponse(
                        {"detail": "Request body too large"},
                        status_code=413,
                    )
            except ValueError:
                pass

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        if path in (
            "/health",
            "/ready",
            "/docs",
            "/openapi.json",
            "/redoc",
        ):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"

        if path.startswith("/auth/") or path.startswith("/webhooks/"):
            limit = settings.auth_rate_limit_per_minute
            bucket = "auth"
        else:
            limit = settings.api_rate_limit_per_minute
            bucket = "api"

        now = time.time()
        key = (client_ip, bucket)

        window = [
            timestamp
            for timestamp in self._hits[key]
            if now - timestamp < 60
        ]

        if len(window) >= limit:
            return JSONResponse(
                {"detail": "Too many requests. Please slow down and retry."},
                status_code=429,
            )

        window.append(now)
        self._hits[key] = window

        return await call_next(request)
