"""Orchestrates one update run: collect from all sources, merge, summarise, archive."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Callable

from . import __version__, archive, util
from .ai import AI, digest_listing
from .collectors import community, confluence, feeds, github, media, news
from .config import CATEGORIES, Config
from .model import Context, Item

SOURCES: list[tuple[str, str, Callable[[Context], list[Item]]]] = [
    ("github", "GitHub repositories", github.collect),
    ("confluence", "Confluence (Trust over IP wiki)", confluence.collect),
    ("kf_meetings", "KERI Foundation meeting schedule", community.kf_meetings),
    ("feeds", "Blogs, podcasts & video feeds", feeds.collect),
    ("security", "Security & identity press", feeds.collect_security),
    ("google_news", "Google News", news.google),
    ("bing_news", "Bing News", news.bing),
    ("hackernews", "Hacker News", news.hackernews),
    ("podcasts", "Apple Podcasts search", media.podcasts),
    ("ietf", "IETF Datatracker", media.ietf),
    ("youtube", "YouTube search (optional)", community.youtube),
    ("discord", "Discord activity (optional)", community.discord),
]


def compute_window(config: Config, state: dict, *, since: datetime | None = None, days: float | None = None,
                   now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or util.now_utc()
    w = config.get("window", {})
    if since is None and days is not None:
        since = now - timedelta(days=days)
    if since is None:
        last = util.parse_date(state.get("last_run_at"))
        since = last or now - timedelta(days=w.get("initial_days", 30))
        since = max(since, now - timedelta(days=w.get("max_days", 120)))
    return since, now


def source_contexts(config: Config, state: dict, keys: list[str], since: datetime, until: datetime,
                    explicit: bool = False, run: dict[str, Any] | None = None) -> dict[str, Context]:
    """One Context per source. Without an explicit start each source resumes from its own watermark (the end of its
    last successful run), so a source that failed is caught up instead of losing that period."""
    w = config.get("window", {})
    run = {} if run is None else run
    if explicit:
        return {k: Context(config, since, until, run) for k in keys}
    floor = until - timedelta(days=w.get("max_days", 120))
    lookback = timedelta(days=w.get("lookback_days", 7) if state.get("last_run_at") else 0)
    marks = state.get("watermarks", {})

    def mark(key: str) -> datetime | None:
        found = util.parse_date(marks.get(key))
        return max(found, floor) if found else None

    contexts = {}
    for key in keys:
        prefix = f"{key}|"
        parts = {k[len(prefix):]: mark(k) for k in marks if k.startswith(prefix)}
        contexts[key] = Context(config, min(mark(key) or since, since), until, run, lookback, parts)
    return contexts


def advance_watermarks(state: dict, status: list[dict], contexts: dict[str, Context], stamp: str) -> None:
    """Moves each source (and each part of it, e.g. one feed) forward only when it succeeded."""
    marks = state.setdefault("watermarks", {})
    for src in status:
        key, ctx = src["id"], contexts[src["id"]]
        if src["ok"] is False:
            marks.setdefault(key, util.iso(ctx.since))
            continue
        marks[key] = stamp
        prefix = f"{key}|"
        for gone in [k for k in marks if k.startswith(prefix) and k[len(prefix):] not in ctx.parts]:
            del marks[gone]
        for part, ok in ctx.parts.items():
            if ok:
                marks[prefix + part] = stamp
            else:
                marks.setdefault(prefix + part, util.iso(ctx.start(part)))


def run_sources(contexts: dict[str, Context], log=print) -> tuple[list[Item], list[dict]]:
    items: list[Item] = []
    status: list[dict] = []

    def run(entry):
        key, label, fn = entry
        start = time.monotonic()
        try:
            got = fn(contexts[key])
            return key, label, got, {"ok": True}, time.monotonic() - start
        except community.Skipped as exc:
            return key, label, [], {"ok": None, "error": str(exc)}, time.monotonic() - start
        except Exception as exc:  # noqa: BLE001 — a failing source is reported on the dashboard
            return key, label, [], {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}, time.monotonic() - start

    selected = [s for s in SOURCES if s[0] in contexts]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for key, label, got, res, secs in pool.map(run, selected):
            items.extend(got)
            status.append({"id": key, "name": label, "count": len(got), "seconds": round(secs, 1), **res})
            mark = {True: "ok", False: "FAILED", None: "skipped"}[res["ok"]]
            log(f"  {label:38} {mark:7} {len(got):4} items  {secs:5.1f}s  {res.get('error', '')}")
    return items, status


def merge(items: list[Item]) -> list[Item]:
    """Collapse duplicates (same id or same normalised URL) and union their sections and match terms."""
    by_key: dict[str, Item] = {}
    url_index: dict[str, str] = {}
    for item in items:
        url_key = util.normalize_url(item.url) if item.url else None
        key = item.id if item.id in by_key else url_index.get(url_key, item.id) if url_key else item.id
        if key in by_key:
            kept = by_key[key]
            kept.sections = list(dict.fromkeys(kept.sections + item.sections))
            kept.matched = list(dict.fromkeys(kept.matched + item.matched))
            if item.extra.get("companies"):
                kept.extra["companies"] = list(dict.fromkeys(kept.extra.get("companies", []) + item.extra["companies"]))
            kept.summary = kept.summary or item.summary
            kept.outlet = kept.outlet or item.outlet
            continue
        by_key[key] = item
        if url_key:
            url_index[url_key] = key
    for item in by_key.values():
        if {"mainstream", "news"} <= set(item.sections):
            item.sections.remove("news")
    return list(by_key.values())


def sort_key(item: Item):
    return item.date or "0000"


def collect(config: Config, *, since: datetime | None = None, days: float | None = None, only: list[str] | None = None,
            use_ai: bool = True, save: bool = True, log=print) -> dict[str, Any]:
    state = archive.load_state()
    explicit = since is not None or days is not None
    since, until = compute_window(config, state, since=since, days=days)
    run_id = until.strftime("%Y-%m-%dT%H%MZ")
    log(f"KERI News run {run_id}: {util.iso(since)} → {util.iso(until)}")
    keys = [key for key, _, _ in SOURCES if not only or key in only]
    shared: dict[str, Any] = {}
    contexts = source_contexts(config, state, keys, since, until, explicit, shared)
    for key, ctx in contexts.items():
        if ctx.since < since:
            log(f"  {key}: catching up from {util.iso(ctx.since)} (missed in an earlier run)")
    raw, status = run_sources(contexts, log)
    for src in status:
        if contexts[src["id"]].since < since:
            src["since"] = util.iso(contexts[src["id"]].since)
    seen = state.get("seen", {})
    items = [i for i in merge(raw) if i.id not in seen]
    items.sort(key=sort_key, reverse=True)
    valid = set(config.section_ids)
    for item in items:
        item.sections = [s for s in item.sections if s in valid] or ["news"]

    ai = AI(config.get("ai", {}), enabled=use_ai)
    guarded(ai, "classification", lambda: ai_classify(ai, items))
    guarded(ai, "meeting summaries", lambda: ai_meetings(ai, items, config))
    run: dict[str, Any] = {
        "schema": 1, "version": __version__, "run_id": run_id, "generated_at": util.iso(until),
        "trigger": os.environ.get("KERINEWS_TRIGGER", "local"),
        "window": {"since": util.iso(since), "until": util.iso(until)},
        "items": [i.to_dict() for i in items], "sources": status, **shared, "digest": None,
    }
    guarded(ai, "Discord topics", lambda: ai_discord(ai, run))
    guarded(ai, "digest", lambda: ai_digest(ai, run, items))
    run["ai"] = {"model": ai.model, "calls": ai.calls, "enabled": ai.enabled or bool(ai.calls), "error": ai.error}
    log(f"  AI: {ai.calls} calls" + (f" — {ai.error}" if ai.error else ""))
    log(f"  {len(items)} new items")

    if save:
        path = archive.save_run(run)
        state.setdefault("undo", {})[run_id] = archive.undo_point(state)
        stamp = util.iso(until)
        for item in items:
            seen[item.id] = stamp
        advance_watermarks(state, status, contexts, stamp)
        state.update({"last_run_at": stamp, "last_run_id": run_id, "runs": state.get("runs", 0) + 1, "seen": seen})
        archive.save_state(state)
        log(f"  saved {path}")
    return archive.strip_private(run)


def guarded(ai: AI, step: str, fn: Callable[[], None]) -> None:
    """AI output is optional: a failing step is recorded on the run instead of aborting it."""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        ai.error = f"AI {step} failed: {type(exc).__name__}: {exc}"[:300]


def ai_classify(ai: AI, items: list[Item]) -> None:
    pending = [i for i in items if i.extra.get("category_by") == "keywords"][:120]
    labels = ai.classify([f"{i.title} — {i.outlet or i.source} — {i.summary[:160]}" for i in pending])
    for idx, category in labels.items():
        pending[idx].category = category
        pending[idx].extra["category_by"] = "ai"


def ai_meetings(ai: AI, items: list[Item], config: Config) -> None:
    meetings = [i for i in items if i.kind == "meeting" and i.extra.get("_text")]
    for item in meetings[: int(config.get("ai", {}).get("max_meeting_summaries", 12))]:
        summary = ai.meeting(item.title, item.extra["_text"])
        if summary:
            item.extra["ai"] = summary


def ai_discord(ai: AI, run: dict[str, Any]) -> None:
    texts = (run.get("discord") or {}).get("_texts")
    if texts:
        run["discord"]["topics"] = ai.discord(texts)


def ai_digest(ai: AI, run: dict[str, Any], items: list[Item]) -> None:
    if not (items or run.get("github", {}).get("active_repos")):
        return
    listing, refs = digest_listing(run)
    digest = ai.digest(listing)
    if digest:
        for key in (*CATEGORIES, "watch"):
            for bullet in digest.get(key, []):
                bullet["links"] = [refs[r] for r in bullet.pop("refs", []) if r in refs][:4]
    run["digest"] = digest
