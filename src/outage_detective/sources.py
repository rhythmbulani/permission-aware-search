"""Load the hand-picked list of outage reports."""

import csv
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path("data/reports.csv")


@dataclass(frozen=True)
class Source:
    id: str
    company: str
    title: str
    url: str
    incident_date: str  # YYYY-MM-DD, or empty when the report does not say
    mechanism: str  # provisional; reviewed for every report in Session 5


def load_sources(path: Path = DEFAULT_PATH) -> list[Source]:
    """Read the report list, rejecting blank required fields and duplicates."""
    with open(path, encoding="utf-8", newline="") as f:
        sources = [Source(**row) for row in csv.DictReader(f)]

    seen: set[str] = set()
    for source in sources:
        for field in ("id", "company", "title", "url", "mechanism"):
            if not getattr(source, field):
                raise ValueError(f"Report {source.id or source.url!r} has no {field}")
        for key in (source.id, source.url.rstrip("/").lower()):
            if key in seen:
                raise ValueError(f"Duplicate report: {key}")
            seen.add(key)
    return sources
