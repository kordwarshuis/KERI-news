"""Decide whether a text is about KERI, and which category / extra sections an item belongs to."""

from __future__ import annotations

import re

from .config import CATEGORIES, Matchers, first_match
from .model import Item
from .util import domain

BUSINESS = "business"


def keri_matches(text: str, m: Matchers) -> list[str]:
    """Return the terms that make *text* relevant to KERI; empty list means not relevant."""
    if not text:
        return []
    if first_match(m.exclude, text) and not first_match(m.strong, text):
        return []
    found = [hit.group(0) for pat in m.strong if (hit := pat.search(text))]
    if found:
        return _dedupe(found)
    if m.keri_word.search(text):
        ctx = first_match(m.context, text)
        if ctx:
            return ["KERI", ctx]
    return []


def is_relevant(text: str, m: Matchers) -> bool:
    return bool(keri_matches(text, m))


def classify(text: str, m: Matchers, default: str = "") -> str:
    """Pick the category whose keywords occur most often; ties and no hits fall back to *default*."""
    scores = {cat: sum(1 for pat in m.category_keywords.get(cat, []) if pat.search(text)) for cat in CATEGORIES}
    best = max(scores.values())
    if best == 0:
        return default or "organisational"
    leaders = [c for c, s in scores.items() if s == best]
    if default in leaders:
        return default
    return leaders[0]


def auto_sections(text: str, m: Matchers) -> list[str]:
    return [sec for sec, pats in m.auto_sections.items() if first_match(pats, text)]


def themes(text: str, m: Matchers) -> list[str]:
    return [name for name, pats in m.themes.items() if first_match(pats, text)]


def is_mainstream(outlet: str, outlet_url: str, m: Matchers) -> bool:
    """Match configured outlet names as whole words against the outlet name and the outlet's own domain only
    (never against aggregator redirect URLs, whose random tokens can contain short names like 'npr')."""
    hay = f"{outlet} {domain(outlet_url) if outlet_url else ''}".lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", hay) for name in m.mainstream)


def finalize(item: Item, m: Matchers, *, fixed_category: bool = False) -> Item:
    """Apply category classification and cross-posting rules in place."""
    text = item.text()
    if fixed_category and item.category:
        item.extra["category_by"] = "source"
    else:
        item.category = classify(text, m, item.category)
        item.extra["category_by"] = "keywords"
    for sec in auto_sections(text, m):
        if sec not in item.sections:
            item.sections.append(sec)
    if item.source_type not in m.business_skip:
        names = [c.name for c in m.companies if c.mentioned(text)]
        if names:
            item.extra["companies"] = _dedupe(item.extra.get("companies", []) + names)
        if (item.extra.get("companies") or first_match(m.business_topics, text)) and BUSINESS not in item.sections:
            item.sections.append(BUSINESS)
    return item


def _dedupe(values: list[str]) -> list[str]:
    seen, out = set(), []
    for v in values:
        key = v.lower()
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out
