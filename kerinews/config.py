"""Configuration loading and the compiled text matchers derived from it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "sources.yaml"
CATEGORIES = ("technical", "programmatic", "organisational")


def compile_all(patterns: list[str] | None) -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in (patterns or [])]


def first_match(patterns: list[re.Pattern], text: str) -> str | None:
    for pat in patterns:
        m = pat.search(text)
        if m:
            return m.group(0)
    return None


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


@dataclass
class Config:
    data: dict[str, Any]
    path: Path = DEFAULT_CONFIG
    matchers: Matchers = field(init=False)

    def __post_init__(self) -> None:
        rel = self.data.get("relevance", {})
        self.matchers = Matchers(
            strong=compile_all(rel.get("strong")),
            keri_word=re.compile(rel.get("keri_word", r"(?-i:\bKERI\b)"), re.I),
            context=compile_all(rel.get("context")),
            exclude=compile_all([re.escape(x) for x in rel.get("exclude", [])]),
            auto_sections={k: compile_all(v) for k, v in (self.data.get("auto_sections") or {}).items()},
            category_keywords={k: compile_all(v.get("keywords")) for k, v in self.data.get("categories", {}).items()},
            themes={k: compile_all(v) for k, v in (self.data.get("security", {}).get("themes") or {}).items()},
            mainstream=[m.lower() for m in self.data.get("news", {}).get("mainstream_outlets", [])],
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
