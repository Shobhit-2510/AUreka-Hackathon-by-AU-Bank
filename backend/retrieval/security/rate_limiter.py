"""In-memory bounded sliding-window rate limiter for abuse protection.

Swap for Redis / slowapi when running multiple backend replicas.
"""

from collections import OrderedDict, deque
from dataclasses import dataclass
import ipaddress
import math
import threading
import time

from fastapi import Request

MAX_TRACKED_RATE_KEYS = 10_000


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of evaluating a single request against a sliding window limit."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int = 0


def extract_client_ip(request: Request, *, trust_proxy_headers: bool = False) -> str:
    """Extract client IP safely; ignores X-Forwarded-For unless proxy headers are trusted."""
    if trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            candidate = forwarded_for.split(",", 1)[0].strip()
            try:
                ipaddress.ip_address(candidate)
                return candidate
            except ValueError:
                pass
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            try:
                ipaddress.ip_address(real_ip)
                return real_ip
            except ValueError:
                pass

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe bounded LRU sliding-window rate limiter."""

    def __init__(self, *, max_keys: int = MAX_TRACKED_RATE_KEYS, clock=time.monotonic) -> None:
        self._max_keys = max_keys
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str, *, limit: int, window_seconds: int = 60) -> RateLimitDecision:
        """Record a hit for `key` if under `limit`, or return retry-after seconds."""
        if limit <= 0:
            return RateLimitDecision(allowed=True, limit=limit, remaining=0)

        now = self._clock()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            else:
                self._buckets.move_to_end(key)

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, int(math.ceil(bucket[0] + window_seconds - now)))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            bucket.append(now)
            if len(self._buckets) > self._max_keys:
                self._buckets.popitem(last=False)

            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=max(0, limit - len(bucket)),
                retry_after_seconds=0,
            )
