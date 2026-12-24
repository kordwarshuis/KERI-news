"""KERI Foundation community: meeting schedule repo, plus optional YouTube search and Discord activity."""

from __future__ import annotations

import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import yaml

from .. import util
from ..model import Context, Item
from ..relevance import finalize, keri_matches
from . import github as gh

FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})-.*\.md$")
FRONT = re.compile(r"^---\s*\n(.*?)\n---", re.S)


class Skipped(Exception):
    """Raised when an optional source is not configured."""


def meeting_start(fm: dict) -> datetime:
    tz = ZoneInfo(fm.get("timezone") or "UTC")
    hh, mm = (fm.get("start") or "00:00").split(":")
    day = datetime.fromisoformat(str(fm["date"]))
    return day.replace(hour=int(hh), minute=int(mm), tzinfo=tz).astimezone(timezone.utc)


def kf_meetings(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("kf_meetings", {})
    repo, path = cfg["repo"], cfg.get("path", "meetings")
    horizon = ctx.until + timedelta(days=cfg.get("upcoming_days", 35))
    files = []
    window_start = ctx.item_start()
    for year in sorted({window_start.year, ctx.until.year, horizon.year}):
        try:
            listing = gh.rest(f"/repos/{repo}/contents/{path}/{year}")
        except util.HttpError as exc:
            if exc.status == 404:
                continue
            raise
        for f in listing:
            mt = FILE.match(f["name"])
            if not mt:
                continue
            day = util.parse_date(mt.group(1))
            if window_start - timedelta(days=1) <= day <= horizon:
                files.append(f)
    items, upcoming = [], []
    series_category = cfg.get("series_category", {})
    for f in files:
        raw = util.fetch_text(f["download_url"])
        mt = FRONT.match(raw)
        if not mt:
            continue
        fm = yaml.safe_load(mt.group(1)) or {}
        start = meeting_start(fm)
        speakers = ", ".join(fm.get("speakers") or [])
        row = {
            "title": fm.get("title", f["name"]), "series": fm.get("series", ""), "date": util.iso(start),
            "status": fm.get("status", ""), "topic": fm.get("topic", ""), "speakers": speakers,
            "organisation": fm.get("organisation", ""), "join_url": fm.get("join_url", ""),
            "recording_url": fm.get("recording_url", ""), "notes": util.one_line(fm.get("notes", ""), 300),
            "source_url": f["html_url"],
        }
        if start > ctx.until:
            if row["status"] != "note":
                upcoming.append(row)
            continue
        if not util.in_window(start, window_start, ctx.until):
            continue
        detail = " · ".join(x for x in (row["topic"], speakers, row["organisation"]) if x)
        items.append(finalize(Item(
            id=util.item_id("kf-meeting", f["path"]),
            title=f"{row['title']}" + (f": {row['topic']}" if row["topic"] else ""),
            url=row["recording_url"] or fm.get("topic_url") or row["source_url"], date=row["date"],
            source="KERI Foundation meetings", source_type="meeting", kind="meeting",
            sections=list(cfg.get("sections", ["community", "meetings"])),
            category=series_category.get(row["series"], "organisational"),
            summary=" — ".join(x for x in (detail, row["notes"]) if x),
            extra={k: row[k] for k in ("series", "status", "recording_url", "source_url", "speakers")}), ctx.matchers,
            fixed_category=True))
    upcoming.sort(key=lambda r: r["date"])
    ctx.run["upcoming_meetings"] = upcoming
    return items


def youtube(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("youtube", {})
    key = os.environ.get(cfg.get("api_key_env", "YOUTUBE_API_KEY"))
    if not key:
        raise Skipped(f"set {cfg.get('api_key_env', 'YOUTUBE_API_KEY')} to enable")
    m = ctx.matchers
    items: dict[str, Item] = {}
    for q in cfg.get("queries", []):
        url = util.with_query("https://www.googleapis.com/youtube/v3/search", {
            "part": "snippet", "q": q, "type": "video", "order": "date", "maxResults": 50,
            "publishedAfter": util.iso(ctx.item_start()), "publishedBefore": util.iso(ctx.until), "key": key})
        for res in util.fetch_json(url).get("items", []):
            vid = (res.get("id") or {}).get("videoId")
            sn = res.get("snippet") or {}
            if not vid or vid in items:
                continue
            matched = keri_matches(f"{sn.get('title', '')}\n{sn.get('description', '')}\n{sn.get('channelTitle', '')}", m)
            if not matched:
                continue
            items[vid] = finalize(Item(
                id=util.item_id("url", f"https://www.youtube.com/watch?v={vid}"), title=util.one_line(sn.get("title"), 300),
                url=f"https://www.youtube.com/watch?v={vid}", date=sn.get("publishedAt"), source="YouTube",
                source_type="youtube", kind="video", sections=["videos"], summary=util.one_line(sn.get("description"), 300),
                outlet=sn.get("channelTitle", ""), matched=matched), m)
    return list(items.values())


DISCORD_API = "https://discord.com/api/v10"
DISCORD_EPOCH_MS = 1420070400000


def snowflake(dt: datetime) -> int:
    return (int(dt.timestamp() * 1000) - DISCORD_EPOCH_MS) << 22


def discord(ctx: Context) -> list[Item]:
    """Aggregate activity only: per-channel message counts and active-member counts; no message content is published."""
    cfg = ctx.config.get("discord", {})
    token = os.environ.get(cfg.get("token_env", "DISCORD_BOT_TOKEN"))
    guild = os.environ.get(cfg.get("guild_id_env", "DISCORD_GUILD_ID"))
    if not token or not guild:
        raise Skipped("set DISCORD_BOT_TOKEN and DISCORD_GUILD_ID to enable")
    headers = {"Authorization": f"Bot {token}"}
    channels = util.fetch_json(f"{DISCORD_API}/guilds/{guild}/channels", headers=dict(headers))
    wanted = set(map(str, cfg.get("channel_ids") or []))
    stats, texts = [], []
    for ch in channels:
        if ch.get("type") not in (0, 5) or (wanted and str(ch["id"]) not in wanted):
            continue
        after, count, authors = snowflake(ctx.since), 0, Counter()
        for _ in range(20):
            try:
                batch = util.fetch_json(util.with_query(f"{DISCORD_API}/channels/{ch['id']}/messages",
                                                        {"after": after, "limit": 100}), headers=dict(headers))
            except util.HttpError as exc:
                if exc.status in (401, 403):
                    break
                raise
            batch = [b for b in batch if util.in_window(util.parse_date(b.get("timestamp")), ctx.since, ctx.until)]
            if not batch:
                break
            for msg in batch:
                count += 1
                authors[(msg.get("author") or {}).get("id")] += 1
                if msg.get("content"):
                    texts.append(f"#{ch['name']}: {msg['content'][:400]}")
            after = max(int(b["id"]) for b in batch)
            if len(batch) < 100:
                break
        if count:
            stats.append({"channel": ch["name"], "messages": count, "members": len(authors)})
    stats.sort(key=lambda s: -s["messages"])
    ctx.run["discord"] = {"channels": stats, "messages": sum(s["messages"] for s in stats),
                          "_texts": texts[-400:]}
    return []
