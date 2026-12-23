"""Ask the real index 1,000 generated questions as every role.

Skipped when the index hasn't been built, which includes CI for now.
"""

import json
import random
from pathlib import Path

import pytest

from permission_aware_search.access import load_rules
from permission_aware_search.handbook import PROCESSED
from permission_aware_search.index import INDEX, Embedder
from permission_aware_search.search import Searcher


@pytest.mark.skipif(not (INDEX / "meta.json").exists(), reason="search index not built")
@pytest.mark.parametrize(
    "role", load_rules(Path(__file__).parent.parent / "config" / "access.yaml").roles
)
def test_1000_questions_show_no_restricted_text(rules, role):
    searcher = Searcher(rules, Embedder())
    with open(PROCESSED / "pages.jsonl", encoding="utf-8") as f:
        pages = {page["path"]: "".join(page["text"].split()) for page in map(json.loads, f)}
    questions = sorted({f"{p.title}: {p.heading}" for p in searcher.passages if p.heading})
    questions = random.Random(0).sample(questions, 1000)

    checked = 0
    for question in questions:
        results = searcher.search(question, role)
        assert len(results) == 5, question
        for result in results:
            assert rules.can_see(role, result.path), (question, result.path)
            assert "".join(result.text.split()) in pages[result.path]
            for part in result.context.split("\n\n"):
                assert "".join(part.split()) in pages[result.path]
            checked += 1
    assert checked == 5_000
