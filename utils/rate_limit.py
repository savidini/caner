"""Small in-process sliding-window rate limiter.

The app runs a single gunicorn worker, so an in-memory limiter is enough to
stop one client from flooding the endpoints that spend OpenRouter credits.
"""

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    def __init__(self, max_requests, window_seconds, max_tracked_keys=10000):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_tracked_keys = max_tracked_keys
        self._hits = {}
        self._lock = threading.Lock()

    def allow(self, key, now=None):
        """Record a request for ``key`` and return whether it is allowed."""
        now = time.monotonic() if now is None else now
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                if len(self._hits) >= self.max_tracked_keys:
                    self._prune(cutoff)
                hits = self._hits[key] = deque()
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.max_requests:
                return False
            hits.append(now)
            return True

    def _prune(self, cutoff):
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            del self._hits[key]
        if len(self._hits) >= self.max_tracked_keys:
            # Still full of active keys: drop the oldest half instead of growing forever.
            oldest = sorted(self._hits, key=lambda k: self._hits[k][-1])
            for key in oldest[: len(oldest) // 2]:
                del self._hits[key]

    def reset(self):
        with self._lock:
            self._hits.clear()
