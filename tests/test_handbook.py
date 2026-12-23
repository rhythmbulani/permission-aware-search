import io
import json
import tarfile
from pathlib import Path

import pytest

from permission_aware_search import handbook
from permission_aware_search.access import load_rules

RULES = load_rules(Path(__file__).parent.parent / "config" / "access.yaml")
WORDS = "word " * 60


def make_archive(files, commit=handbook.COMMIT):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(f"handbook-{commit}-content-handbook/content/handbook/{path}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_page_has_title_link_text_and_groups():
    source = f'---\ntitle: "Our Mission"\n---\n## Why\n\n{WORDS}'
    page = handbook.read_page("company/Mission/_index.md", source, RULES)
    assert page.title == "Our Mission"
    assert page.url == "https://handbook.gitlab.com/handbook/company/mission/"
    assert page.groups == ["everyone"]
    assert page.text.startswith("## Why")


def test_missing_title_falls_back_to_heading():
    page = handbook.read_page("company/x.md", f"# Real heading\n\n{WORDS}", RULES)
    assert page.title == "Real heading"


@pytest.mark.parametrize(
    ("path", "text", "reason"),
    [
        ("marketing/plan.md", WORDS, "no access rule"),
        ("security/readmes/someone.md", WORDS, "staff README"),
        ("legal/testing-agreement-v2.md", WORDS, "superseded version"),
        ("legal/legacy/privacy-statement.md", WORDS, "superseded version"),
        ("company/short.md", "Too short.", "under 50 words"),
    ],
)
def test_pages_left_out(path, text, reason):
    assert handbook.read_page(path, text, RULES) == reason


def test_clean_text_drops_markup_but_keeps_content():
    body = (
        '{{% alert title="Note" %}}\nRead [the guide](/handbook/x/).\n{{% /alert %}}\n'
        "<!-- hidden -->\n<b>Bold</b> <project-name> ![logo](a.png)\n"
        "```yaml\nkey: <b>kept</b>  # [as](is)\n```\n"
    )
    text = handbook.clean_text(body)
    assert "Note" in text and "Read the guide." in text
    assert "{{" not in text and "hidden" not in text and "a.png" not in text
    assert "<project-name>" in text
    assert "key: <b>kept</b>  # [as](is)" in text


def test_archive_from_another_commit_is_rejected():
    with pytest.raises(ValueError, match="not from commit"):
        list(handbook.read_archive(make_archive({"company/x.md": WORDS}, commit="0" * 40)))


def test_running_twice_gives_the_same_pages(tmp_path, monkeypatch):
    archive = make_archive(
        {
            "company/a.md": WORDS,
            "company/copy.md": WORDS,
            "security/a.md": WORDS,  # same text, different audience: both are kept
        }
    )
    calls = []
    monkeypatch.setattr(handbook, "RAW", tmp_path / "raw")
    monkeypatch.setattr(handbook, "PROCESSED", tmp_path / "processed")
    monkeypatch.setattr(handbook, "load_rules", lambda: RULES)
    monkeypatch.setattr(handbook, "download", lambda: calls.append(1) or archive)

    handbook.main()
    first = (tmp_path / "processed" / "pages.jsonl").read_bytes()
    handbook.main()

    assert (tmp_path / "processed" / "pages.jsonl").read_bytes() == first
    paths = [json.loads(line)["path"] for line in first.splitlines()]
    assert paths == ["company/a.md", "security/a.md"]
    assert len(calls) == 1


def test_download_retries_then_succeeds(monkeypatch):
    results = [ConnectionResetError("reset"), io.BytesIO(b"ok")]

    def urlopen(url, timeout):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(handbook.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(handbook.time, "sleep", lambda seconds: None)
    assert handbook.download() == b"ok"
