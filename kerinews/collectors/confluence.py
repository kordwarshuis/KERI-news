"""Confluence (e.g. Trust over IP wiki): meeting notes and pages that mention KERI or SEDI."""

from __future__ import annotations

import re
from datetime import timedelta

from .. import util
from ..model import Context, Item
from ..relevance import finalize, keri_matches

MEETING = re.compile(r"meeting notes|minutes|\bmeeting\b", re.I)
SKIP = re.compile(r"template", re.I)
DATE_IN_TITLE = re.compile(r"(\d{4}-\d{2}-\d{2})")
MENTION = re.compile(r'<a[^>]*user-mention[^>]*>(.*?)</a>', re.S)
TASK_LIST = re.compile(r'<ul[^>]*inline-task-list[^>]*>(.*?)</ul>', re.S)
TASK = re.compile(r'<li([^>]*)>(.*?)</li>', re.S)
ACTION_LINE = re.compile(r"^\s*(\((TBD|done|delayed[^)]*)\)|action( item)?s?:|AI:|TODO)", re.I)


def search(base: str, cql: str, limit: int) -> list[dict]:
    url = util.with_query(f"{base}/rest/api/content/search",
                          {"cql": cql, "limit": limit, "expand": "version,history,space,ancestors"})
    return util.fetch_json(url).get("results", [])


def page_body(base: str, page_id: str) -> str:
    data = util.fetch_json(f"{base}/rest/api/content/{page_id}?expand=body.view")
    return ((data.get("body") or {}).get("view") or {}).get("value", "")


ATTENDEES_HEADING = re.compile(r">\s*(?:<[^>]+>\s*)*Attendees\b\s*:?", re.I)


def attendees(body_html: str) -> list[str]:
    heading = ATTENDEES_HEADING.search(body_html)
    if not heading:
        return []
    seg = body_html[heading.end():heading.end() + 6000]
    end = re.search(r"</p>\s*<(h\d|table|p[^>]*>\s*<strong)|<h\d", seg[10:])
    seg = seg[: end.start() + 10] if end else seg[:2500]
    names = [util.html_to_text(n) for n in MENTION.findall(seg)]
    rest = util.html_to_text(MENTION.sub(",", seg))
    names += [n.strip(" .;:") for n in re.split(r"[,\n]", rest)]
    out = []
    for name in names:
        if (name and 2 <= len(name) <= 60 and name not in out and not re.search(r"agenda|time|notes|attendees", name, re.I)
                and not re.search(r'[<>"=/]', name)):
            out.append(name)
    return out[:60]


def action_items(body_html: str, text: str) -> list[dict]:
    items = []
    for block in TASK_LIST.findall(body_html):
        for attrs, inner in TASK.findall(block):
            label = util.one_line(inner, 240)
            if label:
                items.append({"text": label, "done": "checked" in attrs})
    if not items:
        for line in text.splitlines():
            label = util.one_line(line, 240)
            if ACTION_LINE.match(line) and not ACTION_HEADING.match(label):
                items.append({"text": label, "done": line.strip().lower().startswith("(done")})
    return items[:25]


ACTION_HEADING = re.compile(r"^\s*(action items?|AI|TODO)\s*:?\s*$", re.I)


def snippet(text: str, pattern: re.Pattern, width: int = 160) -> str:
    """Sentence-sized excerpt around the first match of *pattern*."""
    m = pattern.search(text)
    if not m:
        return ""
    start, end = max(0, m.start() - width), min(len(text), m.end() + width)
    excerpt = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("…" if start else "") + excerpt + ("…" if end < len(text) else "")


def collect(ctx: Context) -> list[Item]:
    m = ctx.matchers
    found: dict[str, Item] = {}
    verifiers: dict[str, list] = {}
    since_day = (ctx.item_start() - timedelta(days=1)).strftime("%Y-%m-%d")
    for space in ctx.config.get("confluence", []):
        base = space["base_url"].rstrip("/")
        for query in space.get("queries", []):
            cql = f'({query["cql"]}) AND lastmodified >= "{since_day}" order by lastmodified desc'
            for page in search(base, cql, space.get("max_results", 50)):
                pid = page["id"]
                version = page.get("version") or {}
                modified = util.parse_date(version.get("when"))
                if not util.in_window(modified, ctx.item_start(), ctx.until) or SKIP.search(page["title"]):
                    continue
                if query.get("verify"):
                    verifiers.setdefault(pid, []).append((query["verify"], list(query.get("sections", []))))
                    if pid in found:
                        continue
                elif pid in found:
                    for sec in query.get("sections", []):
                        if sec not in found[pid].sections:
                            found[pid].sections.append(sec)
                    found[pid].extra["verified"] = True
                    continue
                history = page.get("history") or {}
                created = util.parse_date(history.get("createdDate"))
                is_meeting = bool(MEETING.search(page["title"]))
                date_m = DATE_IN_TITLE.search(page["title"])
                ancestors = [a.get("title", "") for a in page.get("ancestors", [])]
                sections = [] if query.get("verify") else list(query.get("sections", []))
                found[pid] = Item(
                    id=util.item_id("confluence", base, pid, version.get("number")),
                    title=page["title"], url=base + page["_links"]["webui"], date=util.iso(modified),
                    source=f"{space['name']} · {query.get('label', query['id'])}", source_type="confluence",
                    kind="meeting" if is_meeting else "page", sections=sections, category=query.get("category", ""),
                    author=(version.get("by") or {}).get("displayName", ""),
                    extra={"page_id": pid, "space": (page.get("space") or {}).get("name", ""), "ancestors": ancestors[-3:],
                           "status": "new" if util.in_window(created, ctx.item_start(), ctx.until) else "updated",
                           "version": version.get("number"), "meeting_date": date_m.group(1) if date_m else None,
                           "verified": not query.get("verify"), "_base": base})
    items = []
    for pid, item in found.items():
        needs_body = item.kind == "meeting" or pid in verifiers
        body = page_body(item.extra["_base"], pid) if needs_body else ""
        text = util.html_to_text(body)
        snippets = []
        for rule, sections in verifiers.get(pid, []):
            if rule == "keri":
                hit = keri_matches(text, m)
                pattern = re.compile(re.escape(hit[0]), re.I) if hit else None
            else:
                pattern = re.compile(rule, re.I)
                found_m = pattern.search(text)
                hit = [found_m.group(0)] if found_m else []
            if not hit:
                continue
            item.extra["verified"] = True
            item.matched = list(dict.fromkeys(item.matched + hit))
            item.sections = list(dict.fromkeys(item.sections + sections))
            snippets.append(snippet(text, pattern))
        if not item.extra["verified"]:
            continue
        if item.kind == "meeting":
            if "meetings" not in item.sections:
                item.sections.append("meetings")
            item.extra["attendees"] = attendees(body)
            item.extra["action_items"] = action_items(body, text)
            item.extra["_text"] = text
        snippets = [s for s in snippets if s]
        if snippets:
            item.extra["snippets"] = snippets[:2]
        lead = _skip_boilerplate(text)
        item.summary = util.one_line(lead if item.kind == "meeting" or not snippets else snippets[0], 360)
        item.extra.pop("_base", None)
        item.extra.pop("verified", None)
        items.append(finalize(item, m, fixed_category=bool(item.category)))
    return items


def _skip_boilerplate(text: str) -> str:
    lines = [ln for ln in text.splitlines()
             if not re.search(r"antitrust|zoom meeting|^\s*(attendees|time|agenda item|lead|notes)\s*$|start recording",
                              ln, re.I)]
    return " ".join(lines[1:])
