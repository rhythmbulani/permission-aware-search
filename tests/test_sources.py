from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from outage_detective.sources import load_sources

REPORTS = Path(__file__).parent.parent / "data" / "reports.csv"
HEADER = "id,company,title,url,incident_date,mechanism\n"


def test_list_has_20_reports_with_https_links_and_valid_dates():
    sources = load_sources(REPORTS)
    assert len(sources) == 20
    for source in sources:
        assert source.url.startswith("https://")
        if source.incident_date:
            date.fromisoformat(source.incident_date)


def test_every_mechanism_has_a_similar_report():
    counts = Counter(source.mechanism for source in load_sources(REPORTS))
    assert min(counts.values()) >= 2


def test_duplicate_url_is_rejected(tmp_path):
    path = tmp_path / "reports.csv"
    path.write_text(
        HEADER + "a,Acme,One,https://example.com/x,,m\nb,Acme,Two,https://example.com/x/,,m\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate"):
        load_sources(path)


def test_missing_title_is_rejected(tmp_path):
    path = tmp_path / "reports.csv"
    path.write_text(HEADER + "a,Acme,,https://example.com/x,,m\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no title"):
        load_sources(path)
