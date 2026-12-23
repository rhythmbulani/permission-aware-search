"""Search only the passages a role is allowed to see.

Both kinds of search drop restricted passages before ranking anything, so
they can't appear in the results or take the place of an allowed page.
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import chromadb
import numpy as np
from rank_bm25 import BM25Okapi

from permission_aware_search.access import AccessRules
from permission_aware_search.index import COLLECTION, INDEX, Passage, fingerprint, group_flag

Method = Literal["keyword", "vector", "combined"]
CANDIDATES = 200  # passages taken from each kind of search
PASSAGES_PER_PAGE = 3  # the answer is often near the best passage, not in it
RRF_K = 60  # the usual constant for reciprocal rank fusion


@dataclass(frozen=True)
class Result:
    path: str
    title: str
    url: str
    heading: str
    text: str  # the best passage, shown to people
    context: str  # the best few passages, given to the LLM


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class Searcher:
    def __init__(self, rules: AccessRules, embedder, index: Path = INDEX):
        meta_path = index / "meta.json"
        if not meta_path.exists():
            raise RuntimeError("No finished index. Run: python -m permission_aware_search.index")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta["rules"] != fingerprint(rules):
            raise RuntimeError(
                "The access rules changed after the index was built. "
                "Run: python -m permission_aware_search.index"
            )
        with open(index / "passages.jsonl", encoding="utf-8") as f:
            self.passages = [Passage(**json.loads(line)) for line in f]
        client = chromadb.PersistentClient(path=str(index / "chroma"))
        self._collection = client.get_collection(COLLECTION, embedding_function=None)
        if not len(self.passages) == meta["passages"] == self._collection.count():
            raise RuntimeError("The index is incomplete. Build it again.")

        self._rules = rules
        self._embedder = embedder
        self._bm25 = BM25Okapi([tokenize(p.search_text) for p in self.passages])
        self._allowed = {
            role: [i for i, p in enumerate(self.passages) if not groups.isdisjoint(p.groups)]
            for role, groups in rules.roles.items()
        }

    def _keyword(self, question: str, role: str) -> list[int]:
        allowed = self._allowed[role]
        scores = np.array(self._bm25.get_batch_scores(tokenize(question), allowed))
        order = np.argsort(-scores, kind="stable")[:CANDIDATES]
        return [allowed[i] for i in order if scores[i] > 0]

    def _vector(self, question: str, role: str) -> list[int]:
        flags = [{group_flag(group): True} for group in sorted(self._rules.roles[role])]
        found = self._collection.query(
            query_embeddings=[self._embedder.query(question)],
            n_results=min(CANDIDATES, len(self._allowed[role])),
            where=flags[0] if len(flags) == 1 else {"$or": flags},
            include=[],
        )
        return [int(row) for row in found["ids"][0]]

    def search(
        self, question: str, role: str, limit: int = 5, method: Method = "combined"
    ) -> list[Result]:
        """Return up to `limit` different pages, best first."""
        if not self._allowed.get(role):
            return []
        rankings = []
        if method in ("keyword", "combined"):
            rankings.append(self._keyword(question, role))
        if method in ("vector", "combined"):
            rankings.append(self._vector(question, role))

        scores: dict[str, float] = defaultdict(float)
        best: dict[str, tuple[int, int]] = {}
        rows: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
        for ranking in rankings:
            # Rank pages by their best passage, so long pages gain nothing.
            first: dict[str, int] = {}
            for place, row in enumerate(ranking):
                path = self.passages[row].path
                first.setdefault(path, row)
                rows[path][row] += 1 / (RRF_K + place + 1)
            for rank, (path, row) in enumerate(first.items()):
                scores[path] += 1 / (RRF_K + rank + 1)
                best[path] = min(best.get(path, (rank, row)), (rank, row))
        top = sorted(scores, key=lambda path: (-scores[path], path))[:limit]

        results = []
        for path in top:
            passage = self.passages[best[path][1]]
            others = sorted(
                rows[path], key=lambda row: (row != best[path][1], -rows[path][row], row)
            )
            chosen = sorted(others[:PASSAGES_PER_PAGE])  # back in page order
            context = "\n\n".join(self.passages[row].text for row in chosen)
            results.append(
                Result(path, passage.title, passage.url, passage.heading, passage.text, context)
            )
        return results
