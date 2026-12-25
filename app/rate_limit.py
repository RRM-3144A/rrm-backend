"""In-memory sliding-window rate limiting middleware."""

import math
import threading
import time
from collections import deque

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

EXEMPT_PATHS = frozenset({"/health"})


class SlidingWindowRateLimiter:
    """Per-client sliding-window rate limiter (single-process)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._checks = 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._checks = 0

    def check(
        self, key: str, max_requests: int, window_seconds: int
    ) -> tuple[bool, int, int]:
        """Records a hit if within limit; returns (allowed, remaining, retry_after_s)."""
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            self._checks += 1
            if self._checks % 500 == 0 and len(self._hits) > 500:
                self._prune_stale(cutoff)

            timestamps = self._hits.get(key)
            if timestamps is None:
                timestamps = deque()
                self._hits[key] = timestamps

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= max_requests:
                retry_after = max(1, math.ceil(timestamps[0] + window_seconds - now))
                return False, 0, retry_after

            timestamps.append(now)
            return True, max(0, max_requests - len(timestamps)), 0

    def _prune_stale(self, cutoff: float) -> None:
        stale_keys = [
            key
            for key, timestamps in self._hits.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in stale_keys:
            del self._hits[key]


rate_limiter = SlidingWindowRateLimiter()


class RateLimitMiddleware:
    """ASGI middleware that rejects burst traffic with HTTP 429 Too Many Requests."""

    def __init__(self, app: ASGIApp, limiter: SlidingWindowRateLimiter | None = None) -> None:
        self.app = app
        self._limiter = limiter or rate_limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if (
            not settings.rate_limit_enabled
            or settings.rate_limit_requests <= 0
            or settings.rate_limit_window_seconds <= 0
            or scope["method"] == "OPTIONS"
            or scope["path"] in EXEMPT_PATHS
        ):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = client[0] if client else "unknown"
        limit = settings.rate_limit_requests
        window = settings.rate_limit_window_seconds

        allowed, remaining, retry_after = self._limiter.check(client_ip, limit, window)
        if not allowed:
            response = JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please try again later."},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
            await response(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(limit)
                headers["X-RateLimit-Remaining"] = str(remaining)
            await send(message)

        await self.app(scope, receive, send_with_headers)
