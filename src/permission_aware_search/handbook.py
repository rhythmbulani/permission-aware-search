"""Download GitLab's public handbook at one fixed commit and save clean pages.

Run with: python -m permission_aware_search.handbook
"""

import csv
import html
import io
import json
import re
import tarfile
import time
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from permission_aware_search.access import AccessRules, load_rules

# Changing this changes the pages, so any saved results must be rerun.
COMMIT = "c4faf266c021a61b4f736a889d97e035afe694f9"
ARCHIVE_URL = (
    "https://gitlab.com/api/v4/projects/gitlab-com%2Fcontent-sites%2Fhandbook"
    f"/repository/archive.tar.gz?sha={COMMIT}&path=content/handbook"
)
SITE = "https://handbook.gitlab.com/handbook/"
ROOT = "content/handbook/"
MIN_WORDS = 50
# Old agreements kept for reference, such as testing-agreement-v2 and legacy-psa-v1.
# They nearly repeat the current page and would fill the results.
SUPERSEDED = re.compile(r"^legacy-|-v\d+$")

RAW = Path("data/raw")
PROCESSED = Path("data/processed")

FRONT_MATTER = re.compile(r"\A\ufeff?---[ \t]*\n(.*?)^---[ \t]*$\n?", re.S | re.M)
FENCE = re.compile(r"(^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\2[`~]*[ \t]*$)", re.S | re.M)
# Only real HTML tags, so placeholders such as <project-name> survive.
HTML_TAG = re.compile(
    r"</?(?:a|abbr|b|blockquote|br|button|center|code|dd|details|div|dl|dt|em|figcaption|figure"
    r"|font|form|h[1-6]|hr|i|iframe|img|input|ins|kbd|label|li|ol|p|pre|small|span|strong|sub|summary|sup"
    r"|table|tbody|td|tfoot|th|thead|tr|u|ul|video|source)(?:\s[^<>]*)?/?>",
    re.I,
)


@dataclass(frozen=True)
class Page:
    path: str
    title: str
    url: str
    groups: list[str]
    text: str


def page_url(path: str) -> str:
    path = path.removesuffix(".md").removesuffix("_index").strip("/").lower()
    return f"{SITE}{path}/" if path else SITE


def split_front_matter(source: str) -> tuple[dict, str]:
    match = FRONT_MATTER.match(source)
    if not match:
        return {}, source
    try:
        meta = yaml.safe_load(match[1])
    except yaml.YAMLError:
        meta = None
    meta = meta if isinstance(meta, dict) else {}
    return {str(key).lower(): value for key, value in meta.items()}, source[match.end() :]


def _clean_prose(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<(script|style|svg)\b.*?</\1>", "", text, flags=re.S | re.I)
    # Hugo shortcodes: keep a panel's title and the text inside it, drop the tags.
    text = re.sub(
        r"\{\{[<%]\s*(?:details|panel|alert|card)\b[^}]*?\b(?:summary|title|header)="
        r"\"([^\"]*)\"[^}]*?[%>]\}\}",
        r"\1\n",
        text,
    )
    text = re.sub(r"\{\{[<%].*?[%>]\}\}", "", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(
        r"\[([^\[\]]*)\]\([^()\s]*(?:\([^()]*\)[^()\s]*)*(?:\s+\"[^\"]*\")?\)", r"\1", text
    )
    text = HTML_TAG.sub(" ", text)
    text = re.sub(r"[ \t]*\{[:#][^}\n]*\}", "", text)
    return html.unescape(text)


def clean_text(body: str) -> str:
    """Turn handbook Markdown into plain text, keeping headings and code blocks."""
    parts = []
    position = 0
    for fence in FENCE.finditer(body):
        parts += [_clean_prose(body[position : fence.start()]), fence[0]]
        position = fence.end()
    parts.append(_clean_prose(body[position:]))
    text = re.sub(r"[ \t]+$", "", "".join(parts), flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def make_title(meta: dict, text: str, path: str) -> str:
    if title := str(meta.get("title") or "").strip():
        return title
    if heading := re.search(r"^#{1,2}\s+(.+)$", text, re.M):
        return heading[1].strip()
    parts = path.removesuffix(".md").removesuffix("/_index").split("/")
    return parts[-1].replace("-", " ").capitalize()


def read_page(path: str, source: str, rules: AccessRules) -> Page | str:
    """Return the page, or the reason it was left out."""
    groups = rules.page_groups(path)
    if not groups:
        return "no access rule"
    parts = path.lower().removesuffix(".md").split("/")
    if "readmes" in parts or "readme" in parts[-1]:
        return "staff README"
    if "legacy" in parts or SUPERSEDED.search(parts[-1]):
        return "superseded version"
    meta, body = split_front_matter(source.replace("\r\n", "\n"))
    text = clean_text(body)
    if len(text.split()) < MIN_WORDS:
        return f"under {MIN_WORDS} words"
    return Page(path, make_title(meta, text, path), page_url(path), sorted(groups), text)


def read_archive(data: bytes) -> Iterator[tuple[str, str]]:
    """Yield each Markdown file's path and text, without unpacking to disk."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            _, found, path = member.name.partition(f"/{ROOT}")
            if member.isfile() and found and path.endswith(".md"):
                if COMMIT not in member.name.split("/")[0]:
                    raise ValueError(f"Archive is not from commit {COMMIT}")
                yield path, archive.extractfile(member).read().decode("utf-8")


def download(url: str = ARCHIVE_URL, attempts: int = 4) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except OSError as error:
            if attempt == attempts:
                raise
            print(f"Download failed ({error}). Trying again.")
            time.sleep(2**attempt)
    raise ValueError("attempts must be at least 1")


def write_whole(path: Path, data: bytes) -> None:
    """Replace a file in one step, so a stopped run can't leave half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def main() -> None:
    rules = load_rules()
    raw = RAW / f"handbook-{COMMIT}.tar.gz"
    if not raw.exists():
        print(f"Downloading the handbook at commit {COMMIT[:8]}")
        write_whole(raw, download())

    pages, skipped, seen = [], [], {}
    for path, source in sorted(read_archive(raw.read_bytes())):
        result = read_page(path, source, rules)
        if isinstance(result, Page):
            # Only merge copies with the same audience, or a role could lose the page.
            first = seen.setdefault((result.text, *result.groups), path)
            if first == path:
                pages.append(result)
                continue
            result = "same text as another page"
        skipped.append((path, result))
    if not pages:
        raise SystemExit("No pages found, so nothing was saved.")

    lines = "".join(json.dumps(asdict(page), ensure_ascii=False) + "\n" for page in pages)
    write_whole(PROCESSED / "pages.jsonl", lines.encode("utf-8"))
    log = io.StringIO()
    csv.writer(log, lineterminator="\n").writerows([("path", "reason"), *skipped])
    write_whole(PROCESSED / "skipped.csv", log.getvalue().encode("utf-8"))

    print(f"Saved {len(pages)} pages to {PROCESSED / 'pages.jsonl'}")
    for group, count in sorted(Counter(g for page in pages for g in page.groups).items()):
        print(f"  {group}: {count}")
    for reason, count in Counter(reason for _, reason in skipped).most_common():
        print(f"Left out {count}: {reason}")


if __name__ == "__main__":
    main()
