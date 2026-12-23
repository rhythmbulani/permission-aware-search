import json

import pytest

from permission_aware_search.access import AccessRules
from permission_aware_search.index import MAX_CHARS, build, embed_all, split_text
from permission_aware_search.search import Searcher

METHODS = ["keyword", "vector", "combined"]
QUESTIONS = ["salary bands", "travel budget for finance", "security incident response", "zzz"]


@pytest.mark.parametrize("method", METHODS)
def test_no_role_gets_a_restricted_page(searcher, rules, method):
    for role in rules.roles:
        for question in QUESTIONS:
            for result in searcher.search(question, role, limit=50, method=method):
                assert rules.can_see(role, result.path)


@pytest.mark.parametrize("method", METHODS)
def test_filtering_happens_before_ranking(searcher, method):
    # The best matches are all restricted, but the intern still gets a full list.
    results = searcher.search("salary bands hiring finance rule", "intern", method=method)
    assert len(results) == 5
    assert len({result.path for result in results}) == 5


@pytest.mark.parametrize("method", METHODS)
def test_allowed_role_finds_the_right_page(searcher, method):
    results = searcher.search("salary bands hiring", "hr-manager", method=method)
    assert results[0].path == "hiring/salary-bands.md"


def test_context_holds_the_best_passage_and_stays_on_the_page(searcher, pages):
    full = {page["path"]: page["text"] for page in pages}
    for result in searcher.search("travel budget", "finance-legal"):
        assert result.text in result.context
        assert all(part in full[result.path] for part in result.context.split("\n\n"))


def test_unknown_role_gets_nothing(searcher):
    assert searcher.search("salary bands", "ceo") == []


def test_same_question_gives_same_results(searcher):
    first = searcher.search("travel budget", "engineer")
    assert searcher.search("travel budget", "engineer") == first


def test_index_built_with_other_rules_is_refused(index, rules):
    changed = rules.model_dump()
    changed["folders"]["hiring"] = {"everyone"}
    with pytest.raises(RuntimeError, match="access rules changed"):
        Searcher(AccessRules.model_validate(changed), None, index)


def test_unfinished_index_is_refused(tmp_path, rules):
    with pytest.raises(RuntimeError, match="No finished index"):
        Searcher(rules, None, tmp_path)


def test_split_text_keeps_everything_and_respects_the_limit():
    text = f"# One\n\n{'alpha beta ' * 300}\n\n## Two\n\n{'gamma ' * 100}\n\n{'x' * 3000}"
    passages = split_text(text)
    assert "".join("".join(body for _, body in passages).split()) == "".join(text.split())
    assert max(len(body) for _, body in passages) <= MAX_CHARS
    assert {heading for heading, _ in passages} == {"One", "Two"}


def test_saved_embeddings_are_reused(tmp_path, searcher):
    calls = []

    class Counting:
        def documents(self, texts):
            calls.append(list(texts))
            return searcher._embedder.documents(texts)

    cache = tmp_path / "cache.npz"
    first = embed_all(["a", "b"], Counting(), cache)
    second = embed_all(["b", "c"], Counting(), cache)
    assert calls == [["a", "b"], ["c"]]
    assert (first[1] == second[0]).all()


def test_index_files_store_groups_for_every_passage(index):
    lines = (index / "passages.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines and all(json.loads(line)["groups"] for line in lines)


def test_whole_search_graph_is_saved(index):
    # If any of it is rebuilt at start-up, close results swap places between runs.
    assert list((index / "chroma").glob("*/index_metadata.pickle"))


def test_rebuild_is_refused_while_the_index_is_in_use(
    tmp_path, monkeypatch, pages, rules, searcher
):
    folder = tmp_path / "index"
    folder.mkdir()
    (folder / "meta.json").write_text("{}")

    def refuse(self, target):
        raise PermissionError

    monkeypatch.setattr(type(folder), "rename", refuse)
    with pytest.raises(SystemExit, match="Stop it"):
        build(pages, rules, searcher._embedder, folder, tmp_path / "cache.npz")
    assert (folder / "meta.json").exists()
