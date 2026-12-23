import hashlib
from pathlib import Path

import fake_redis
import numpy as np
import pytest

from permission_aware_search import handbook
from permission_aware_search.access import load_rules
from permission_aware_search.index import build
from permission_aware_search.search import Searcher, tokenize

RULES = Path(__file__).parent.parent / "config" / "access.yaml"


class FakeEmbedder:
    """Places texts that share words near each other, with no model download."""

    def _vector(self, text):
        vector = np.full(64, 0.01, dtype=np.float32)
        for word in tokenize(text):
            vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 64] += 1
        return vector / np.linalg.norm(vector)

    def documents(self, texts):
        return np.stack([self._vector(text) for text in texts])

    def query(self, text):
        return self._vector(text)


@pytest.fixture(scope="session")
def rules():
    return load_rules(RULES)


@pytest.fixture(scope="session")
def pages(rules):
    """Pages in every group that all talk about the same things."""
    folders = ["company", "leadership", "security", "hiring", "people-group", "finance", "legal"]
    topics = ["salary bands", "laptop policy", "incident response", "travel budget"]
    result = []
    for folder in folders:
        for number, topic in enumerate(topics):
            path = f"{folder}/{topic.replace(' ', '-')}.md"
            text = (
                f"## About {topic}\n\nThe {topic} for {folder}. " + f"Rule {number} applies. " * 20
            )
            page = handbook.read_page(path, f"---\ntitle: {topic} {folder}\n---\n{text}", rules)
            result.append(vars(page))
    return result


@pytest.fixture(scope="session")
def index(tmp_path_factory, pages, rules):
    folder = tmp_path_factory.mktemp("search")
    build(pages, rules, FakeEmbedder(), folder / "index", folder / "cache.npz")
    return folder / "index"


@pytest.fixture(scope="session")
def searcher(rules, index):
    return Searcher(rules, FakeEmbedder(), index)


@pytest.fixture
def redis():
    server = fake_redis.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
