"""Renders the archive into a static GitHub Pages site (dist/)."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from urllib.parse import urlsplit

from . import __version__, archive, util
from .config import CATEGORIES, ROOT, Config

TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"
MARKER = ".kerinews-site"
FEED_RUNS = 30


def fmt_date(value: str | None, with_time: bool = False) -> str:
    dt = util.parse_date(value) if value else None
    if dt is None:
        return ""
    return dt.strftime("%-d %b %Y %H:%M UTC" if with_time else "%-d %b %Y")


def make_env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "xml"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["date"] = fmt_date
    env.filters["datetime"] = lambda v: fmt_date(v, True)
    env.filters["domain"] = util.domain
    env.filters["plural"] = util_plural
    env.globals["external_attrs"] = external_attrs
    return env


def external_attrs(url: Any) -> Markup:
    if not isinstance(url, str):
        return Markup("")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return Markup("")
    return Markup(' target="_blank" rel="noopener noreferrer"')


def run_summary(run: dict[str, Any]) -> dict[str, Any]:
    items = run.get("items", [])
    gh = run.get("github") or {}
    totals = gh.get("totals") or {}
    meetings = sum(1 for i in items if "meetings" in i["sections"])
    parts = [util_plural(len(items), "new item")]
    if gh.get("active_repos"):
        parts.append(f"{totals.get('commits', 0)} commits and {totals.get('merged_prs', 0)} merged PRs in "
                     f"{util_plural(len(gh['active_repos']), 'repo')}")
    if meetings:
        parts.append(util_plural(meetings, "meeting"))
    return {
        "run_id": run["run_id"], "generated_at": run.get("generated_at"), "window": run.get("window", {}),
        "trigger": run.get("trigger", ""), "items": len(items),
        "sections": dict(Counter(s for i in items for s in i["sections"])),
        "categories": {c: sum(1 for i in items if i.get("category") == c) for c in CATEGORIES},
        "github": totals, "active_repos": len(gh.get("active_repos", [])),
        "headline": (run.get("digest") or {}).get("headline", ""), "stats": " · ".join(parts),
        "failed_sources": [s["name"] for s in run.get("sources", []) if s.get("ok") is False],
        "ai": bool(run.get("digest")),
    }


def util_plural(n: int, word: str) -> str:
    if n == 1:
        return f"{n} {word}"
    return f"{n} {word[:-1] + 'ies' if word.endswith('y') and word[-2:-1] not in 'aeiou' else word + 's'}"


def glance(section: dict, run: dict, items: list[dict]) -> str:
    sid = section["id"]
    gh = run.get("github") or {}
    if sid == "github":
        t = gh.get("totals") or {}
        if not gh.get("active_repos") and not items:
            return "No activity in the tracked repositories."
        new = sum(1 for i in items if i["kind"] == "repo")
        text = (f"{t.get('commits', 0)} commits, {t.get('merged_prs', 0)} merged pull requests and "
                f"{util_plural(t.get('releases', 0), 'release')} across {len(gh.get('active_repos', []))} of "
                f"{gh.get('tracked_repos', 0)} tracked repositories")
        return text + (f"; {util_plural(new, 'new repository')}." if new else ".")
    if sid == "security":
        sc = run.get("security_context") or {}
        base = (f"{util_plural(len(items), 'KERI mention')} in {sc.get('scanned', 0)} security & identity headlines"
                if sc else util_plural(len(items), "item"))
        top = list((sc.get("theme_counts") or {}).items())[:3]
        return base + (" · top themes: " + ", ".join(f"{k} ({v})" for k, v in top) if top else "") + "."
    if sid == "community" and run.get("upcoming_meetings"):
        n = len(run["upcoming_meetings"])
        return (f"{util_plural(len(items), 'update')}; {util_plural(n, 'meeting')} scheduled next." if items
                else f"No new posts; {util_plural(n, 'meeting')} scheduled next.")
    if sid == "mainstream":
        return f"Yes — {util_plural(len(items), 'article')}." if items else "No mainstream coverage found."
    if sid == "business" and items:
        named = Counter(c for i in items for c in (i.get("extra") or {}).get("companies", []))
        top = ", ".join(f"{name} ({n})" for name, n in named.most_common(4))
        return f"{util_plural(len(items), 'new item')}" + (f" · {top}" if top else "") + "."
    return f"{util_plural(len(items), 'new item')}." if items else "Nothing new found."


def run_view(run: dict[str, Any], config: Config) -> dict[str, Any]:
    items = run.get("items", [])
    sections = []
    for section in config.get("sections", []):
        sec_items = [i for i in items if section["id"] in i["sections"]]
        sections.append({**section, "entries": sec_items, "glance": glance(section, run, sec_items),
                         "count": len(sec_items)})
    cat_cfg = config.get("categories", {})
    gh_rows = (run.get("github") or {}).get("active_repos", [])
    categories = []
    for cat in CATEGORIES:
        cat_items = [i for i in items if i.get("category") == cat]
        categories.append({
            "id": cat, "label": cat_cfg.get(cat, {}).get("label", cat.title()),
            "description": cat_cfg.get(cat, {}).get("description", ""), "count": len(cat_items),
            "repos": [r for r in gh_rows if r.get("category") == cat],
            "bullets": (run.get("digest") or {}).get(cat) or [], "top": cat_items[:6],
        })
    companies = [{"name": c.name, "url": c.url} for c in config.matchers.companies]
    return {"run": run, "summary": run_summary(run), "sections": sections, "categories": categories,
            "companies": companies}


def _prepare_out(out: Path) -> None:
    if out.exists():
        if any(out.iterdir()) and not (out / MARKER).exists():
            raise SystemExit(f"Refusing to overwrite {out}: it is not empty and was not created by kerinews")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("generated by kerinews; safe to delete\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copytree(STATIC, out / "assets")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build_site(config: Config, out: Path, runs_dir: Path = archive.RUNS_DIR) -> Path:
    out = out.resolve()
    runs = sorted((archive.load_run(p) for p in archive.list_runs(runs_dir)), key=lambda r: r["run_id"])
    _prepare_out(out)
    env = make_env()
    asset_hash = hashlib.sha1(b"".join(p.read_bytes() for p in sorted(STATIC.iterdir()) if p.is_file())).hexdigest()[:10]
    site = {**config.get("site", {}), "version": __version__, "built_at": util.iso(util.now_utc()), "asset_v": asset_hash}
    summaries = [run_summary(r) for r in reversed(runs)]
    common = {"site": site, "categories_cfg": config.get("categories", {}), "runs_total": len(runs)}

    page = env.get_template("run.html")
    for idx, run in enumerate(runs):
        nav = {"prev": runs[idx - 1]["run_id"] if idx else None,
               "next": runs[idx + 1]["run_id"] if idx + 1 < len(runs) else None}
        view = run_view(run, config)
        _write(out / "runs" / run["run_id"] / "index.html",
               page.render(**common, **view, nav=nav, root="../../", is_latest=idx == len(runs) - 1))
        _write(out / "data" / "runs" / f"{run['run_id']}.json", json.dumps(run, ensure_ascii=False, indent=1))
    if runs:
        latest = runs[-1]
        nav = {"prev": runs[-2]["run_id"] if len(runs) > 1 else None, "next": None}
        _write(out / "index.html",
               page.render(**common, **run_view(latest, config), nav=nav, root="", is_latest=True))
        _write(out / "data" / "latest.json", json.dumps(latest, ensure_ascii=False, indent=1))
    else:
        _write(out / "index.html", env.get_template("empty.html").render(**common, root=""))
    _write(out / "archive" / "index.html", env.get_template("archive.html").render(**common, runs=summaries, root="../"))
    _write(out / "data" / "index.json", json.dumps({"site": site, "runs": summaries}, ensure_ascii=False, indent=1))
    feed_runs = [{"summary": s, "view": run_view(r, config)} for s, r in zip(summaries, reversed(runs))][:FEED_RUNS]
    _write(out / "feed.xml", env.get_template("feed.xml").render(**common, entries=feed_runs))
    return out
