"""News search: Google News RSS, Bing News RSS and Hacker News (Algolia)."""

from __future__ import annotations

import math
import re
import time
import urllib.parse

import feedparser

from .. import util
from ..config import compile_all, first_match
from ..model import Context, Item
from ..relevance import BUSINESS, finalize, is_mainstream, keri_matches

GOOGLE = "https://news.google.com/rss/search"
BING = "https://www.bing.com/news/search"
HN = "https://hn.algolia.com/api/v1/search_by_date"


def news_id(title: str) -> str:
    return util.item_id("news", re.sub(r"[^a-z0-9]+", " ", title.lower()).strip())


def make_item(ctx: Context, *, title: str, url: str, date: str | None, outlet: str, summary: str, query: dict,
              engine: str, outlet_url: str = "") -> Item | None:
    m = ctx.matchers
    text = f"{title}\n{summary}"
    matched = keri_matches(text, m)
    if query.get("require") and not first_match(compile_all(query["require"]), text):
        return None
    company = query.get("company")
    if company and not company.accepts(text, headline_only=engine == "Google News"):
        return None
    sections = list(query.get("sections", []))
    if matched or not sections:
        sections.append("mainstream" if is_mainstream(outlet, outlet_url, m) else "news")
    if not matched:
        if not query.get("trust"):
            return None
        matched = [f"company: {company.name}" if company else f'search: {query["q"]}']
    return finalize(Item(
        id=news_id(title), title=title, url=url, date=date, source=engine, source_type="news", kind="article",
        sections=sections, summary=summary, outlet=outlet, matched=matched,
        extra={"companies": [company.name]} if company else {}), m)


def queries(ctx: Context, engine: str) -> list[dict]:
    """The engine's configured queries plus one trusted query per company in the business section."""
    configured = ctx.config.get("news", {}).get(engine, {}).get("queries", [])
    companies = [{"q": c.search, "trust": True, "sections": [BUSINESS], "company": c}
                 for c in ctx.matchers.companies if c.search]
    return configured + companies


def google(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("news", {}).get("google", {})
    days = max(1, math.ceil((ctx.until - ctx.item_start()).total_seconds() / 86400))
    items = []
    for query in queries(ctx, "google"):
        url = util.with_query(GOOGLE, {"q": f'{query["q"]} when:{days}d', **cfg.get("params", {})})
        feed = feedparser.parse(util.fetch(url)[0])
        for entry in feed.entries:
            date = util.iso(util.parse_date(entry.get("published_parsed")))
            if not util.in_window(util.parse_date(date), ctx.item_start(), ctx.until):
                continue
            outlet = (entry.get("source") or {}).get("title", "")
            title = entry.get("title", "")
            if outlet and title.endswith(f" - {outlet}"):
                title = title[: -len(outlet) - 3]
            outlet_url = (entry.get("source") or {}).get("href", "")
            item = make_item(ctx, title=util.one_line(title, 300), url=entry.get("link", ""), date=date,
                             outlet=outlet or util.domain(outlet_url), summary="", query=query, engine="Google News",
                             outlet_url=outlet_url)
            if item:
                item.extra["outlet_url"] = outlet_url
                items.append(item)
        time.sleep(1)
    return items


def bing(ctx: Context) -> list[Item]:
    items = []
    for query in queries(ctx, "bing"):
        url = util.with_query(BING, {"q": query["q"], "format": "rss", "qft": "sortbydate=\"1\""})
        feed = feedparser.parse(util.fetch(url)[0])
        for entry in feed.entries:
            date = util.iso(util.parse_date(entry.get("published_parsed")))
            if not util.in_window(util.parse_date(date), ctx.item_start(), ctx.until):
                continue
            link = entry.get("link", "")
            real = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("url", [link])[0]
            outlet = entry.get("news_source") or util.domain(real)
            item = make_item(ctx, title=util.one_line(entry.get("title", ""), 300), url=real, date=date, outlet=outlet,
                             summary=util.one_line(entry.get("summary", ""), 360), query=query, engine="Bing News",
                             outlet_url=real)
            if item:
                items.append(item)
        time.sleep(1)
    return items


def hackernews(ctx: Context) -> list[Item]:
    m = ctx.matchers
    items = []
    for q in ctx.config.get("news", {}).get("hackernews", {}).get("queries", []):
        url = util.with_query(HN, {"query": q, "tags": "(story,comment)", "hitsPerPage": 50,
                                   "numericFilters": f"created_at_i>{int(ctx.item_start().timestamp())}"})
        for hit in util.fetch_json(url).get("hits", []):
            date = hit.get("created_at")
            if not util.in_window(util.parse_date(date), ctx.item_start(), ctx.until):
                continue
            is_story = "story" in hit.get("_tags", [])
            body = util.html_to_text(hit.get("story_text") or hit.get("comment_text") or "")
            title = hit.get("title") or f"Comment on “{hit.get('story_title') or 'HN thread'}”"
            text = f"{title}\n{body}\n{hit.get('url') or ''}"
            matched = keri_matches(text, m)
            if not matched:
                continue
            hn_url = f"https://news.ycombinator.com/item?id={hit['objectID']}"
            items.append(finalize(Item(
                id=util.item_id("hn", hit["objectID"]), title=util.one_line(title, 300),
                url=(hit.get("url") if is_story and hit.get("url") else hn_url), date=date, source="Hacker News",
                source_type="news", kind="discussion" if not is_story else "article", sections=["news"],
                summary=util.one_line(body, 300), author=hit.get("author", ""), outlet="Hacker News", matched=matched,
                extra={"hn_url": hn_url, "points": hit.get("points"), "comments": hit.get("num_comments")}), m))
    return items
