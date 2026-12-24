"""The normalised item every collector produces, plus per-run collection context."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .config import Config


@dataclass
class Item:
    id: str
    title: str
    url: str
    date: str | None            # ISO 8601 UTC
    source: str                 # human-readable source name
    source_type: str            # github | confluence | feed | news | podcast | ietf | meeting | discord | youtube
    kind: str                   # release | pr | repo | discussion | meeting | page | post | episode | article | video | draft | event
    sections: list[str]
    category: str = ""          # technical | programmatic | organisational
    summary: str = ""
    author: str = ""
    outlet: str = ""            # publication name for news items
    matched: list[str] = field(default_factory=list)  # why the item was considered relevant
    extra: dict[str, Any] = field(default_factory=dict)

    def text(self) -> str:
        return f"{self.title}\n{self.summary}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Context:
    """What a collector receives: config, window and a place to report extra structured data.

    `since` is where this source still has to start: the end of its last successful run, so a source that failed
    catches up later. Sources made of independent parts (one per feed) keep a start per part in `marks` and report
    each part's outcome with `report()`.
    """

    config: Config
    since: datetime
    until: datetime
    run: dict[str, Any] = field(default_factory=dict)
    lookback: timedelta = field(default_factory=timedelta)
    marks: dict[str, datetime] = field(default_factory=dict)
    parts: dict[str, bool] = field(default_factory=dict)

    def start(self, part: str | None = None) -> datetime:
        mark = self.marks.get(part) if part else None
        return min(mark, self.since) if mark else self.since

    def item_start(self, part: str | None = None) -> datetime:
        """Start for publish-date filtering of items. It overlaps the previous run so items that search engines and
        directories index late are not lost; the archive's seen-set drops the ones already reported."""
        return self.start(part) - self.lookback

    def report(self, part: str, ok: bool) -> None:
        self.parts[part] = ok

    @property
    def matchers(self):
        return self.config.matchers
