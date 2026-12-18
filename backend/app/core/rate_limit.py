"""
Thread-safe in-process sliding-window rate limiter and cross-OTP failure lockout tracker.

NOTE:
- For single-instance deployments this enforces immediate rate limiting and lockout.
- For multi-instance horizontal scaling, replace backing storage with Redis (same interface).
- Database columns (EmailVerification.failed_attempts, EmailVerification.locked_until) provide
  additional persistence across process restarts.
"""
import math
import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._failure_counts: dict[str, int] = {}
        self._lockouts: dict[str, float] = {}

    def _prune(self, bucket: deque[float], now: float, window_seconds: int) -> None:
        cutoff = now - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check_and_hit(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        """
        Record a request for `key`.
        Returns (allowed, retry_after_seconds).
        """
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets[key]
            self._prune(bucket, now, window_seconds)
            if len(bucket) >= max_requests:
                retry_after = max(1, math.ceil((bucket[0] + window_seconds) - now))
                return False, retry_after
            bucket.append(now)
            return True, 0

    def is_locked(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            until = self._lockouts.get(key)
            if until is None:
                return False, 0
            if now >= until:
                self._lockouts.pop(key, None)
                self._failure_counts.pop(key, None)
                return False, 0
            return True, max(1, math.ceil(until - now))

    def record_failure(self, key: str, max_attempts: int, lockout_seconds: int) -> tuple[bool, int]:
        """
        Increment failure count for `key`.
        Returns (is_now_locked, retry_after_seconds).
        """
        now = time.monotonic()
        with self._lock:
            until = self._lockouts.get(key)
            if until is not None and now < until:
                return True, max(1, math.ceil(until - now))
            count = self._failure_counts.get(key, 0) + 1
            self._failure_counts[key] = count
            if count >= max_attempts:
                self._lockouts[key] = now + lockout_seconds
                return True, max(1, lockout_seconds)
            return False, 0

    def clear_failures(self, key: str) -> None:
        with self._lock:
            self._failure_counts.pop(key, None)
            self._lockouts.pop(key, None)

    def reset_all(self) -> None:
        """Reset all in-memory limiter state (used by tests)."""
        with self._lock:
            self._buckets.clear()
            self._failure_counts.clear()
            self._lockouts.clear()


otp_limiter = SlidingWindowRateLimiter()
