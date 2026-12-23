"""Estimate how much of each free plan is left, for the web page.

None of these services tell the app what is left without an account key, which a
public site shouldn't hold. So the app counts what it uses itself. Everyone can
see the result, so it holds numbers and fixed text only.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock

from pydantic import BaseModel

from permission_aware_search.store import Store, StoreUnavailable

# Free monthly amounts, checked on 2026-12-23:
# https://vercel.com/docs/plans/hobby and https://upstash.com/pricing/redis
VERCEL_REQUESTS = 1_000_000
VERCEL_CPU_HOURS = 4
VERCEL_MEMORY_GB_HOURS = 360
VERCEL_MEMORY_GB = 2  # what a free function gets, and is counted at
UPSTASH_COMMANDS = 500_000

SAVE_SECONDS = 20  # save to the store at most this often, since saving uses commands too
FRESH_SECONDS = 10  # reuse a reading for this long, so reloading the page costs nothing
FIELDS = ("requests", "cpu_ms", "busy_ms", "commands")


class Amount(BaseModel):
    label: str
    used: float
    limit: float
    unit: str = ""


class Service(BaseModel):
    name: str
    period: str
    note: str
    amounts: list[Amount]


class UsageReply(BaseModel):
    services: list[Service]


class Usage:
    def __init__(
        self,
        answers,
        per_day: int,
        store: Store | None = None,
        on_vercel: bool = False,
        clock: Callable[[], float] = time.time,
        cpu: Callable[[], float] = time.process_time,
    ):
        self._answers = answers
        self._per_day = per_day
        self._store = store
        self._on_vercel = on_vercel
        self._clock = clock
        self._cpu = cpu
        self._cpu_saved = 0.0  # so the first save includes starting the app
        self._waiting = dict.fromkeys(FIELDS, 0)
        self._saved_at = clock()
        self._reading: tuple[float, UsageReply] | None = None
        self._lock = Lock()

    def record(self, seconds: float) -> None:
        """Count one finished request, and save the counts now and then."""
        if self._store is None:
            return
        with self._lock:
            self._waiting["requests"] += 1
            self._waiting["busy_ms"] += round(seconds * 1000)
            due = self._clock() - self._saved_at >= SAVE_SECONDS
        if due:
            try:
                self.save()
            except StoreUnavailable:
                pass  # kept for next time

    def save(self) -> dict[str, int]:
        """Add this copy's counts to the shared ones and return this month's totals."""
        if self._store is None:
            return dict.fromkeys(FIELDS, 0)
        key = f"usage:{datetime.fromtimestamp(self._clock(), UTC):%Y-%m}"
        with self._lock:
            self._saved_at = self._clock()
            cpu = self._cpu()
            self._waiting["cpu_ms"] += round((cpu - self._cpu_saved) * 1000)
            self._cpu_saved = cpu
            self._waiting["commands"] += self._store.take_command_count()
            adding, self._waiting = self._waiting, dict.fromkeys(FIELDS, 0)
        commands = [["HINCRBY", key, field, str(adding[field])] for field in FIELDS]
        try:
            totals = self._store.run(*commands, ["EXPIRE", key, str(40 * 86_400)])
            return {field: int(total) for field, total in zip(FIELDS, totals, strict=False)}
        except (StoreUnavailable, TypeError, ValueError):
            with self._lock:
                for field in FIELDS:
                    self._waiting[field] += adding[field]
            raise StoreUnavailable("Usage could not be saved") from None

    def read(self) -> UsageReply:
        now = self._clock()
        if self._reading and now - self._reading[0] < FRESH_SECONDS:
            return self._reading[1]
        services = [
            Service(
                name="Google Gemini",
                period="today",
                note="Counted by this app, which stops at its own daily limit. "
                "Google doesn't tell apps how much of its free plan is left.",
                amounts=[
                    Amount(label="Written answers", used=self._answers.used(), limit=self._per_day)
                ],
            )
        ]
        month = self.save()
        if self._on_vercel:
            busy_hours = month["busy_ms"] / 3_600_000
            services.append(
                Service(
                    name="Vercel hosting",
                    period="this month",
                    note="Estimated from this app's own counts.",
                    amounts=[
                        Amount(
                            label="Processor time",
                            used=round(month["cpu_ms"] / 3_600_000, 3),
                            limit=VERCEL_CPU_HOURS,
                            unit="hours",
                        ),
                        Amount(
                            label="Memory time",
                            used=round(busy_hours * VERCEL_MEMORY_GB, 3),
                            limit=VERCEL_MEMORY_GB_HOURS,
                            unit="GB-hours",
                        ),
                        Amount(label="Requests", used=month["requests"], limit=VERCEL_REQUESTS),
                    ],
                )
            )
        if self._store is not None:
            services.append(
                Service(
                    name="Upstash Redis",
                    period="this month",
                    note="Estimated from this app's own counts.",
                    amounts=[
                        Amount(label="Commands", used=month["commands"], limit=UPSTASH_COMMANDS)
                    ],
                )
            )
        reply = UsageReply(services=services)
        self._reading = (now, reply)
        return reply

    def refresh(self) -> None:
        """Read again next time, because an answer was just written."""
        self._reading = None
