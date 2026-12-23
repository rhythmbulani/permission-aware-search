"""Split the handbook pages into passages and build the search index.

Run with: python -m permission_aware_search.index
This runs the handbook download first, so one command does everything.
"""

import hashlib
import json
import re
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import chromadb
import numpy as np
from fastembed import TextEmbedding

from permission_aware_search import handbook
from permission_aware_search.access import AccessRules, load_rules

MODEL = "BAAI/bge-small-en-v1.5"
MODELS = Path("data/models")
INDEX = Path("data/index")
CACHE = Path("data/processed/embeddings.npz")
COLLECTION = "passages"
MAX_CHARS = 1400  # stays under the model's 512-token limit for normal text
MIN_CHARS = 500

HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")


@dataclass(frozen=True)
class Passage:
    path: str
    title: str
    url: str
    groups: list[str]
    heading: str
    text: str

    @property
    def search_text(self) -> str:
        return f"{self.title}\n{self.heading}\n{self.text}"


class Embedder:
    def __init__(self, attempts: int = 6):
        for attempt in range(1, attempts + 1):
            try:
                # Try the saved copy first, so starting the app needs no network.
                self._model = TextEmbedding(
                    MODEL, cache_dir=str(MODELS), local_files_only=attempt == 1
                )
                return
            except ValueError:  # what fastembed raises when a download fails
                if attempt == attempts:
                    raise
                time.sleep(2**attempt)

    def documents(self, texts: list[str]) -> np.ndarray:
        return np.array(list(self._model.embed(texts, batch_size=16)), dtype=np.float32)

    def query(self, text: str) -> np.ndarray:
        return np.array(next(iter(self._model.query_embed(text))), dtype=np.float32)


def split_text(text: str) -> list[tuple[str, str]]:
    """Return (heading, passage) pairs, breaking at headings where possible."""
    passages: list[tuple[str, str]] = []
    lines: list[str] = []
    size = 0
    heading = start_heading = ""

    def flush() -> None:
        nonlocal lines, size
        if body := "\n".join(lines).strip():
            passages.append((start_heading, body))
        lines, size = [], 0

    for line in text.split("\n"):
        match = HEADING.match(line)
        if match:
            heading = match[1]
            if size >= MIN_CHARS:
                flush()
        while line or not match:
            if size and size + len(line) > MAX_CHARS:
                flush()
            if not lines:
                start_heading = heading
            piece = line
            if len(piece) > MAX_CHARS:
                piece = piece[:MAX_CHARS].rsplit(" ", 1)[0] or piece[:MAX_CHARS]
            lines.append(piece)
            size += len(piece) + 1
            line = line[len(piece) :].lstrip()
            if not line:
                break
    flush()
    return passages


def make_passages(pages: list[dict]) -> list[Passage]:
    return [
        Passage(page["path"], page["title"], page["url"], page["groups"], heading, text)
        for page in pages
        for heading, text in split_text(page["text"])
    ]


def fingerprint(rules: AccessRules) -> str:
    data = rules.model_dump(mode="json")
    for section in ("roles", "folders", "pages"):
        data[section] = {name: sorted(groups) for name, groups in data[section].items()}
    data["groups"] = sorted(data["groups"])
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def group_flag(group: str) -> str:
    return f"group:{group}"


def embed_all(texts: list[str], embedder, cache: Path) -> np.ndarray:
    """Embed each text, reusing saved vectors so rebuilds are quick."""
    keys = [hashlib.sha256(f"{MODEL}\n{text}".encode()).hexdigest() for text in texts]
    known: dict[str, np.ndarray] = {}
    if cache.exists():
        with np.load(cache) as saved:
            known = dict(zip(saved["keys"].tolist(), saved["vectors"], strict=True))
    new = list(
        {key: text for key, text in zip(keys, texts, strict=True) if key not in known}.items()
    )
    for start in range(0, len(new), 512):
        batch = new[start : start + 512]
        vectors = embedder.documents([text for _, text in batch])
        known.update(zip([key for key, _ in batch], vectors, strict=True))
        cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache.with_name("embeddings.tmp.npz")
        np.savez(temporary, keys=np.array(list(known)), vectors=np.stack(list(known.values())))
        temporary.replace(cache)
        print(f"Embedded {start + len(batch)} of {len(new)} new passages", flush=True)
    return np.stack([known[key] for key in keys])


def build(pages: list[dict], rules: AccessRules, embedder, index: Path, cache: Path) -> int:
    passages = make_passages(pages)
    vectors = embed_all([p.search_text for p in passages], embedder, cache)

    old = index.with_name(index.name + ".old")
    if old.exists():
        shutil.rmtree(old)
    if index.exists():
        # Move it first: Windows refuses while the app is using it, before anything is deleted.
        try:
            index.rename(old)
        except PermissionError:
            raise SystemExit("The app is using the index. Stop it, then run this again.") from None
        shutil.rmtree(old)
    index.mkdir(parents=True)
    client = chromadb.PersistentClient(path=str(index / "chroma"))
    collection = client.create_collection(
        COLLECTION,
        embedding_function=None,
        # Save the whole graph when the last passage is added. Otherwise Chroma re-adds
        # the unsaved ones at every start, and close rankings change from run to run.
        configuration={
            "hnsw": {
                "space": "cosine",
                "ef_construction": 200,
                "ef_search": 200,
                "num_threads": 1,
                "sync_threshold": max(2, len(passages)),
            }
        },
    )
    for start in range(0, len(passages), 1000):
        rows = range(start, min(start + 1000, len(passages)))
        collection.add(
            ids=[str(row) for row in rows],
            embeddings=vectors[rows.start : rows.stop],
            metadatas=[{group_flag(g): True for g in passages[row].groups} for row in rows],
        )
    lines = "".join(json.dumps(asdict(p), ensure_ascii=False) + "\n" for p in passages)
    handbook.write_whole(index / "passages.jsonl", lines.encode("utf-8"))
    # Written last: an index without this file is unfinished and won't load.
    meta = {"rules": fingerprint(rules), "model": MODEL, "passages": len(passages)}
    handbook.write_whole(index / "meta.json", json.dumps(meta, indent=2).encode())
    return len(passages)


def main() -> None:
    handbook.main()
    with open(handbook.PROCESSED / "pages.jsonl", encoding="utf-8") as f:
        pages = [json.loads(line) for line in f]
    count = build(pages, load_rules(), Embedder(), INDEX, CACHE)
    print(f"Indexed {count} passages from {len(pages)} pages")


if __name__ == "__main__":
    main()
