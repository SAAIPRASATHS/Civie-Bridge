"""Thread-safe in-memory sliding-window rate limiter for API hardening."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from fastapi import Request

from app.core.config import Settings

_MAX_TRACKED_KEYS = 4096


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of checking one request against a sliding-window bucket."""

    allowed: bool
    bucket: str
    limit: int
    remaining: int
    reset_after_seconds: int


class SlidingWindowRateLimiter:
    """In-memory per-(bucket, client) sliding-window request limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def check(
        self,
        *,
        bucket: str,
        client_key: str,
        limit: int,
        window_seconds: int,
        now: float | None = None,
    ) -> RateLimitDecision:
        current = time.monotonic() if now is None else now
        cutoff = current - window_seconds
        key = (bucket, client_key)

        with self._lock:
            if len(self._hits) > _MAX_TRACKED_KEYS:
                self._prune_expired_locked(cutoff)

            timestamps = self._hits.get(key)
            if timestamps is None:
                timestamps = deque()
                self._hits[key] = timestamps

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + window_seconds) - current))
                return RateLimitDecision(
                    allowed=False,
                    bucket=bucket,
                    limit=limit,
                    remaining=0,
                    reset_after_seconds=retry_after,
                )

            timestamps.append(current)
            remaining = max(0, limit - len(timestamps))
            return RateLimitDecision(
                allowed=True,
                bucket=bucket,
                limit=limit,
                remaining=remaining,
                reset_after_seconds=window_seconds,
            )

    def reset(self) -> None:
        """Clear all recorded hits (intended for test isolation)."""
        with self._lock:
            self._hits.clear()

    def _prune_expired_locked(self, cutoff: float) -> None:
        stale = [
            key
            for key, timestamps in self._hits.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in stale:
            self._hits.pop(key, None)


def resolve_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    """Identify the caller IP safely, honoring forwarded headers only if trusted."""
    if trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for", "").strip()
        if forwarded_for:
            first_hop = forwarded_for.split(",", 1)[0].strip()
            if first_hop:
                return first_hop[:128]
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip[:128]

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def classify_rate_limit_bucket(method: str, path: str, cfg: Settings) -> tuple[str, int] | None:
    """Choose the rate-limit bucket and limit for ``(method, path)``."""
    upper_method = method.upper()
    if upper_method == "OPTIONS":
        return None
    if path in {"/", "/health"}:
        return None

    if upper_method == "POST" and path in {"/api/auth/login", "/api/auth/register"}:
        return ("auth", cfg.rate_limit_auth_requests)

    if upper_method == "POST" and (
        path == "/api/citizen/complaints"
        or path.startswith("/api/agents/")
        or path == "/api/v1/workflow/run"
    ):
        return ("ai", cfg.rate_limit_ai_requests)

    if path.startswith("/api/"):
        return ("api", cfg.rate_limit_api_requests)

    return None
