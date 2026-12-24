"""Podcast episodes (Apple Podcasts search) and IETF Internet-Drafts (Datatracker)."""

from __future__ import annotations

from .. import util
from ..model import Context, Item
from ..relevance import finalize, keri_matches

ITUNES = "https://itunes.apple.com/search"
DATATRACKER = "https://datatracker.ietf.org/api/v1/doc/document/"


def podcasts(ctx: Context) -> list[Item]:
    m = ctx.matchers
    items: dict[str, Item] = {}
    for term in ctx.config.get("podcasts", {}).get("itunes_terms", []):
        url = util.with_query(ITUNES, {"term": term, "entity": "podcastEpisode", "limit": 100, "media": "podcast"})
        for ep in util.fetch_json(url).get("results", []):
            date = ep.get("releaseDate")
            if not util.in_window(util.parse_date(date), ctx.item_start(), ctx.until):
                continue
            title = ep.get("trackName", "")
            show = ep.get("collectionName", "")
            desc = util.html_to_text(ep.get("description") or ep.get("shortDescription") or "")
            matched = keri_matches(f"{title}\n{show}\n{desc}", m)
            if not matched:
                continue
            key = util.item_id("podcast", ep.get("trackId") or title)
            items.setdefault(key, finalize(Item(
                id=key, title=util.one_line(title, 300), url=ep.get("trackViewUrl") or ep.get("episodeUrl", ""),
                date=date, source="Apple Podcasts", source_type="podcast", kind="episode", sections=["podcasts"],
                summary=util.one_line(desc, 360), outlet=show, matched=matched,
                extra={"audio": ep.get("episodeUrl"), "duration_min": round((ep.get("trackTimeMillis") or 0) / 60000)}),
                m))
    return list(items.values())


def ietf(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("ietf", {})
    since = ctx.item_start().strftime("%Y-%m-%dT%H:%M:%S")
    queries = [{"name__startswith": p} for p in cfg.get("name_prefixes", [])]
    queries += [{"abstract__icontains": t} for t in cfg.get("abstract_terms", [])]
    items: dict[str, Item] = {}
    for q in queries:
        url = util.with_query(DATATRACKER, {**q, "type": "draft", "time__gte": since, "format": "json", "limit": 100})
        for doc in util.fetch_json(url).get("objects", []):
            date = doc.get("time")
            if not util.in_window(util.parse_date(date), ctx.item_start(), ctx.until):
                continue
            if "abstract__icontains" in q and not keri_matches(f"{doc.get('title', '')}\n{doc.get('abstract', '')}",
                                                               ctx.matchers):
                continue
            name, rev = doc["name"], doc.get("rev", "")
            items.setdefault(name, Item(
                id=util.item_id("ietf", name, rev), title=f"{doc.get('title') or name} ({name}-{rev})",
                url=f"https://datatracker.ietf.org/doc/{name}/{rev}/", date=util.iso(util.parse_date(date)),
                source="IETF Datatracker", source_type="ietf", kind="draft", sections=["standards"], category="technical",
                summary=util.one_line(doc.get("abstract"), 360), extra={"name": name, "rev": rev}))
    return list(items.values())
