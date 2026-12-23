"""Keep one visitor, or a busy day, from using up the free Gemini allowance.

Counts are kept in memory, so they assume one running copy of the app and
start again when it restarts.
"""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from threading import Lock


class VisitorLimit:
    """Allow each visitor a number of requests in any 60 seconds."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic):
        self._per_minute = per_minute
        self._clock = clock
        self._seen: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, visitor: str) -> bool:
        with self._lock:
            now = self._clock()
            if len(self._seen) > 10_000:  # forget idle visitors
                for name in [n for n, times in self._seen.items() if now - times[-1] >= 60]:
                    del self._seen[name]
            times = self._seen[visitor]
            while times and now - times[0] >= 60:
                times.popleft()
            if len(times) >= self._per_minute:
                return False
            times.append(now)
            return True


class DailyLimit:
    """Allow a number of written answers a day, across all visitors (UTC days)."""

    def __init__(self, per_day: int, clock: Callable[[], float] = time.time):
        self._per_day = per_day
        self._clock = clock
        self._day = None
        self._used = 0
        self._lock = Lock()

    def allow(self) -> bool:
        with self._lock:
            day = int(self._clock() // 86_400)
            if day != self._day:
                self._day, self._used = day, 0
            if self._used >= self._per_day:
                return False
            self._used += 1
            return True
