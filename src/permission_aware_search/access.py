"""Decide which roles can see which pages.

Everything here fails closed: a page or role the rules don't cover gets no
access, and a rules file with a mistake in it is rejected instead of guessed at.
"""

from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

DEFAULT_PATH = Path("config/access.yaml")


class _UniqueKeyLoader(yaml.SafeLoader):
    """Plain YAML keeps the last of two duplicate keys, which could open a page."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise ValueError(f"Duplicate key in access rules: {key}")
            seen.add(key)
        return super().construct_mapping(node, deep)


def _is_clean(path: str) -> bool:
    return (
        bool(path) and "\\" not in path and all(p not in ("", ".", "..") for p in path.split("/"))
    )


class AccessRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    groups: frozenset[str]
    roles: dict[str, frozenset[str]]
    folders: dict[str, frozenset[str]]
    pages: dict[str, frozenset[str]] = {}

    @model_validator(mode="after")
    def _check(self) -> Self:
        for section in (self.roles, self.folders, self.pages):
            for name, groups in section.items():
                if unknown := groups - self.groups:
                    raise ValueError(f"{name} uses unknown groups: {sorted(unknown)}")
        for path in (*self.folders, *self.pages):
            if not _is_clean(path):
                raise ValueError(f"Bad path in access rules: {path!r}")
        return self

    def page_groups(self, page: str) -> frozenset[str]:
        """Groups that can see a page. Empty means it is hidden from everyone."""
        if not _is_clean(page):
            return frozenset()
        if page in self.pages:
            return self.pages[page]
        folder = page
        while "/" in folder:
            folder = folder.rpartition("/")[0]
            if folder in self.folders:
                return self.folders[folder]
        return frozenset()

    def can_see(self, role: str, page: str) -> bool:
        return not self.page_groups(page).isdisjoint(self.roles.get(role, frozenset()))


def load_rules(path: Path = DEFAULT_PATH) -> AccessRules:
    with open(path, encoding="utf-8") as f:
        return AccessRules.model_validate(yaml.load(f, Loader=_UniqueKeyLoader))
