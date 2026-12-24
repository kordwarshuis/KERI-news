"""Configuration loading and the compiled text matchers derived from it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "sources.yaml"
CATEGORIES = ("technical", "organisational")


def compile_all(patterns: list[str] | None) -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in (patterns or [])]


def first_match(patterns: list[re.Pattern], text: str) -> str | None:
    for pat in patterns:
        m = pat.search(text)
        if m:
            return m.group(0)
    return None


@dataclass
class Company:
    name: str
    url: str
    match: re.Pattern
    search: str = ""
    context: list[re.Pattern] = field(default_factory=list)
    exclude: list[re.Pattern] = field(default_factory=list)
    unique: bool = False

    @classmethod
    def from_config(cls, c: dict[str, Any]) -> "Company":
        return cls(name=c["name"], url=c.get("url", ""), match=re.compile(c.get("match") or re.escape(c["name"]), re.I),
                   search=c.get("search", ""), context=compile_all(c.get("context")),
                   exclude=compile_all(c.get("exclude")), unique=bool(c.get("unique")))

    def mentioned(self, text: str) -> bool:
        return bool(self.match.search(text)) and not first_match(self.exclude, text)

    def accepts(self, text: str, *, headline_only: bool) -> bool:
        """Whether a news search result is about this company. Google returns headlines only, so for a unique name
        every Google result is kept; otherwise the name, plus a context term when configured, must be in the text."""
        if first_match(self.exclude, text):
            return False
        if self.unique and headline_only:
            return True
        return self.mentioned(text) and (not self.context or bool(first_match(self.context, text)))


@dataclass
class Matchers:
    strong: list[re.Pattern]
    keri_word: re.Pattern
    context: list[re.Pattern]
    exclude: list[re.Pattern]
    auto_sections: dict[str, list[re.Pattern]]
    category_keywords: dict[str, list[re.Pattern]]
    themes: dict[str, list[re.Pattern]]
    mainstream: list[str]
    companies: list[Company] = field(default_factory=list)
    business_topics: list[re.Pattern] = field(default_factory=list)
    business_skip: frozenset[str] = frozenset()


@dataclass
class Config:
    data: dict[str, Any]
    path: Path = DEFAULT_CONFIG
    matchers: Matchers = field(init=False)

    def __post_init__(self) -> None:
        rel = self.data.get("relevance", {})
        biz = self.data.get("business") or {}
        self.matchers = Matchers(
            strong=compile_all(rel.get("strong")),
            keri_word=re.compile(rel.get("keri_word", r"(?-i:\bKERI\b)"), re.I),
            context=compile_all(rel.get("context")),
            exclude=compile_all([re.escape(x) for x in rel.get("exclude", [])]),
            auto_sections={k: compile_all(v) for k, v in (self.data.get("auto_sections") or {}).items()},
            category_keywords={k: compile_all(v.get("keywords")) for k, v in self.data.get("categories", {}).items()},
            themes={k: compile_all(v) for k, v in (self.data.get("security", {}).get("themes") or {}).items()},
            mainstream=[m.lower() for m in self.data.get("news", {}).get("mainstream_outlets", [])],
            companies=[Company.from_config(c) for c in biz.get("companies") or []],
            business_topics=compile_all(biz.get("topics")),
            business_skip=frozenset(biz.get("skip_source_types") or []),
        )

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @property
    def section_ids(self) -> list[str]:
        return [s["id"] for s in self.data.get("sections", [])]


def load_config(path: str | Path | None = None) -> Config:
    p = Path(path) if path else DEFAULT_CONFIG
    with p.open(encoding="utf-8") as fh:
        return Config(yaml.safe_load(fh) or {}, p)
