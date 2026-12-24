"""RSS/Atom feeds (blogs, podcasts, YouTube) and the security & identity press scan."""

from __future__ import annotations

import feedparser

from .. import util
from ..model import Context, Item
from ..relevance import finalize, keri_matches, themes


def parse_feed(url: str):
    body, _ = util.fetch(url, headers={"Accept": "application/rss+xml, application/atom+xml, application/xml, */*"})
    feed = feedparser.parse(body)
    if feed.bozo and not feed.entries:
        raise ValueError(f"unreadable feed: {feed.get('bozo_exception')}")
    return feed


def entry_date(entry) -> str | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        if entry.get(key):
            return util.iso(util.parse_date(entry[key]))
    for key in ("published", "updated"):
        if entry.get(key):
            return util.iso(util.parse_date(entry[key]))
    return None


def entry_text(entry) -> str:
    parts = [entry.get("summary", "")]
    for content in entry.get("content", []) or []:
        parts.append(content.get("value", ""))
    return util.html_to_text(" ".join(parts))


def collect_one(feed_cfg: dict, ctx: Context) -> list[Item]:
    m = ctx.matchers
    feed = parse_feed(feed_cfg["url"])
    use_filter = feed_cfg.get("filter", "keri") != "none"
    start = ctx.item_start(feed_cfg["url"])
    items = []
    for entry in feed.entries:
        date = entry_date(entry)
        if not util.in_window(util.parse_date(date), start, ctx.until):
            continue
        title = util.one_line(entry.get("title", ""), 300)
        body = entry_text(entry)
        matched = keri_matches(f"{title}\n{body}", m)
        if use_filter and not matched:
            continue
        link = entry.get("link") or feed_cfg["url"]
        items.append(finalize(Item(
            id=util.item_id("url", util.normalize_url(link)), title=title, url=link, date=date,
            source=feed_cfg["name"], source_type="feed", kind=feed_cfg.get("kind", "post"),
            sections=list(feed_cfg.get("sections", [])), category=feed_cfg.get("category", ""),
            summary=util.one_line(body, 360), author=entry.get("author", ""), outlet=feed_cfg["name"],
            matched=matched, extra={"companies": [feed_cfg["company"]]} if feed_cfg.get("company") else {}), m))
    return items


def collect(ctx: Context) -> list[Item]:
    """Runs every configured feed; per-feed failures are reported, not fatal."""
    items, status = [], []
    for feed_cfg in ctx.config.get("feeds", []):
        try:
            got = collect_one(feed_cfg, ctx)
            items.extend(got)
            status.append({"name": feed_cfg["name"], "ok": True, "count": len(got)})
            ctx.report(feed_cfg["url"], True)
        except Exception as exc:  # noqa: BLE001 — one bad feed must not stop the run
            status.append({"name": feed_cfg["name"], "ok": False, "count": 0, "error": str(exc)[:300]})
            ctx.report(feed_cfg["url"], False)
    ctx.run.setdefault("source_details", {})["feeds"] = status
    return items


def collect_security(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("security", {})
    m = ctx.matchers
    items, context, status, scanned, mentions = [], [], [], 0, 0
    for feed_cfg in cfg.get("feeds", []):
        try:
            feed = parse_feed(feed_cfg["url"])
        except Exception as exc:  # noqa: BLE001
            status.append({"name": feed_cfg["name"], "ok": False, "count": 0, "error": str(exc)[:300]})
            ctx.report(feed_cfg["url"], False)
            continue
        # KERI mentions use the overlapping start (deduplicated later); the press statistics use the exact period.
        item_start, start = ctx.item_start(feed_cfg["url"]), ctx.start(feed_cfg["url"])
        count = 0
        for entry in feed.entries:
            date = util.parse_date(entry_date(entry))
            if not util.in_window(date, item_start, ctx.until):
                continue
            in_period = date >= start
            date = util.iso(date)
            scanned += in_period
            count += in_period
            title = util.one_line(entry.get("title", ""), 300)
            body = entry_text(entry)
            text = f"{title}\n{body}"
            link = entry.get("link", "")
            matched = keri_matches(text, m)
            hit_themes = themes(text, m)
            if matched:
                mentions += in_period
                items.append(finalize(Item(
                    id=util.item_id("url", util.normalize_url(link)), title=title, url=link, date=date,
                    source=feed_cfg["name"], source_type="feed", kind="article", sections=["security"],
                    summary=util.one_line(body, 360), outlet=feed_cfg["name"], matched=matched,
                    extra={"themes": hit_themes}), m))
            elif hit_themes and in_period:
                context.append({"title": title, "url": link, "date": date, "outlet": feed_cfg["name"],
                                "themes": hit_themes, "summary": util.one_line(body, 220)})
        status.append({"name": feed_cfg["name"], "ok": True, "count": count})
        ctx.report(feed_cfg["url"], True)
    context.sort(key=lambda c: (len(c["themes"]), c["date"] or ""), reverse=True)
    theme_counts: dict[str, int] = {}
    for c in context:
        for t in c["themes"]:
            theme_counts[t] = theme_counts.get(t, 0) + 1
    ctx.run["security_context"] = {
        "scanned": scanned, "mentions": mentions, "theme_counts": dict(sorted(theme_counts.items(), key=lambda kv: -kv[1])),
        "items": context[: cfg.get("max_context_items", 24)], "feeds": status,
    }
    return items
