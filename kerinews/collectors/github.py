"""GitHub activity: commits, pull requests, issues, releases and discussions per repo, plus new ecosystem repos."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import timedelta

from .. import util
from ..model import Context, Item
from ..relevance import finalize, keri_matches

API = "https://api.github.com"
BATCH = 8

REPO_FIELDS = """
fragment R on Repository {
  nameWithOwner url description isPrivate isArchived createdAt
  defaultBranchRef { target { ... on Commit {
    history(since: $since, until: $until, first: 100) {
      totalCount nodes { messageHeadline committedDate url author { name user { login } } }
    } } } }
  pullRequests(first: 50, orderBy: {field: UPDATED_AT, direction: DESC}) {
    nodes { number title url state createdAt mergedAt closedAt updatedAt author { login } } }
  issues(first: 50, orderBy: {field: UPDATED_AT, direction: DESC}, filterBy: {since: $issuesSince}) {
    nodes { number title url state createdAt closedAt author { login } } }
  releases(first: 10, orderBy: {field: CREATED_AT, direction: DESC}) {
    nodes { name tagName url publishedAt isPrerelease isDraft description } }
  discussions(first: 20, orderBy: {field: UPDATED_AT, direction: DESC}) {
    nodes { title url createdAt updatedAt bodyText category { name } comments { totalCount } author { login } } }
}
"""

BOT = re.compile(r"\[bot\]$|^(dependabot|github-actions|renovate)", re.I)
MERGE = re.compile(r"^Merge (pull request|branch|remote-tracking)", re.I)


def token() -> str | None:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")


def headers() -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token():
        h["Authorization"] = f"Bearer {token()}"
    return h


def rest(path: str, params: dict | None = None):
    url = util.with_query(f"{API}{path}", params) if params else f"{API}{path}"
    return util.fetch_json(url, headers=headers())


def graphql(query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode()
    body, _ = util.fetch(f"{API}/graphql", data=payload, headers={**headers(), "Content-Type": "application/json"},
                         method="POST", timeout=60)
    data = json.loads(body)
    if data.get("errors") and not data.get("data"):
        raise RuntimeError(f"GraphQL error: {data['errors'][0].get('message')}")
    return data.get("data") or {}


def list_org_repos(org: str) -> list[dict]:
    repos, page = [], 1
    while page <= 10:
        batch = rest(f"/orgs/{org}/repos", {"type": "public", "per_page": 100, "page": page, "sort": "pushed"})
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def rule_value(rules: list[dict], full_name: str, key: str):
    for rule in rules or []:
        if re.search(rule["match"], full_name, re.I):
            return rule[key]
    return None


def select_repos(cfg: dict) -> list[dict]:
    """Resolve configured orgs/repos into a list of {full_name, sections}."""
    selected: dict[str, dict] = {}
    for entry in cfg.get("orgs", []):
        include = re.compile(entry["include"], re.I) if entry.get("include") else None
        exclude = re.compile(entry["exclude"], re.I) if entry.get("exclude") else None
        for repo in list_org_repos(entry["org"]):
            if repo.get("private") or repo.get("archived"):
                continue
            if repo.get("fork") and cfg.get("skip_forks", True):
                continue
            if include and not include.search(repo["name"]):
                continue
            if exclude and exclude.search(repo["name"]):
                continue
            selected[repo["full_name"]] = {"full_name": repo["full_name"], "sections": list(entry.get("sections", []))}
    for full_name in cfg.get("repos", []):
        selected.setdefault(full_name, {"full_name": full_name, "sections": []})
    return list(selected.values())


def fetch_activity(repos: list[dict], since: str, until: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(repos), BATCH):
        chunk = repos[i:i + BATCH]
        parts = []
        for n, repo in enumerate(chunk):
            owner, name = repo["full_name"].split("/", 1)
            parts.append(f"r{n}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ ...R }}")
        query = ("query($since: GitTimestamp!, $until: GitTimestamp!, $issuesSince: DateTime!) {\n"
                 + "\n".join(parts) + "\n}\n" + REPO_FIELDS)
        data = graphql(query, {"since": since, "until": until, "issuesSince": since})
        for n, repo in enumerate(chunk):
            node = data.get(f"r{n}")
            if node and not node.get("isPrivate"):
                out[repo["full_name"]] = node
    return out


def summarize_repo(node: dict, since, until) -> dict:
    hist = (((node.get("defaultBranchRef") or {}).get("target") or {}).get("history") or {})
    commits = hist.get("nodes") or []
    authors = Counter()
    samples = []
    for c in commits:
        who = ((c.get("author") or {}).get("user") or {}).get("login") or (c.get("author") or {}).get("name") or "unknown"
        authors[who] += 1
        if not MERGE.match(c.get("messageHeadline", "")) and len(samples) < 6:
            samples.append({"title": c["messageHeadline"], "url": c["url"], "date": c["committedDate"]})
    merged, opened_prs = [], []
    for pr in (node.get("pullRequests") or {}).get("nodes") or []:
        who = (pr.get("author") or {}).get("login", "")
        row = {"number": pr["number"], "title": pr["title"], "url": pr["url"], "author": who}
        if util.in_window(util.parse_date(pr.get("mergedAt")), since, until):
            merged.append({**row, "date": pr["mergedAt"]})
        elif util.in_window(util.parse_date(pr.get("createdAt")), since, until) and pr["state"] == "OPEN":
            opened_prs.append({**row, "date": pr["createdAt"]})
    opened_issues, closed_issues = [], 0
    for issue in (node.get("issues") or {}).get("nodes") or []:
        if util.in_window(util.parse_date(issue.get("createdAt")), since, until):
            opened_issues.append({"number": issue["number"], "title": issue["title"], "url": issue["url"],
                                  "author": (issue.get("author") or {}).get("login", ""), "date": issue["createdAt"],
                                  "state": issue["state"]})
        if util.in_window(util.parse_date(issue.get("closedAt")), since, until):
            closed_issues += 1
    releases = [
        {"name": r.get("name") or r["tagName"], "tag": r["tagName"], "url": r["url"], "date": r["publishedAt"],
         "prerelease": r.get("isPrerelease", False), "notes": util.one_line(r.get("description"), 400)}
        for r in (node.get("releases") or {}).get("nodes") or []
        if not r.get("isDraft") and util.in_window(util.parse_date(r.get("publishedAt")), since, until)
    ]
    discussions = [
        {"title": d["title"], "url": d["url"], "date": d["updatedAt"], "created": d["createdAt"],
         "category": (d.get("category") or {}).get("name", ""), "comments": (d.get("comments") or {}).get("totalCount", 0),
         "author": (d.get("author") or {}).get("login", ""), "summary": util.one_line(d.get("bodyText"), 300),
         "new": util.in_window(util.parse_date(d.get("createdAt")), since, until)}
        for d in (node.get("discussions") or {}).get("nodes") or []
        if util.in_window(util.parse_date(d.get("updatedAt")), since, until)
    ]
    humans = {a: n for a, n in authors.items() if not BOT.search(a)}
    return {
        "repo": node["nameWithOwner"], "url": node["url"], "description": node.get("description") or "",
        "commits": hist.get("totalCount", 0), "authors": [a for a, _ in Counter(humans).most_common(8)],
        "bot_commits": sum(n for a, n in authors.items() if BOT.search(a)),
        "commit_samples": samples, "merged_prs": merged, "opened_prs": opened_prs,
        "opened_issues": opened_issues, "closed_issues": closed_issues, "releases": releases, "discussions": discussions,
        "new": util.in_window(util.parse_date(node.get("createdAt")), since, until), "created": node.get("createdAt"),
    }


def is_active(row: dict) -> bool:
    return bool(row["commits"] or row["merged_prs"] or row["opened_prs"] or row["opened_issues"] or row["closed_issues"]
                or row["releases"] or row["discussions"] or row["new"])


STRONG_TOPICS = {"keri", "vlei", "did-webs", "keri-protocol", "keripy", "signify"}


def search_ecosystem(topics: list[str], tracked: set[str], since, until, m=None) -> tuple[list[dict], list[dict]]:
    """Repos with KERI topics outside the tracked set: (new, active)."""
    new, active, seen = [], [], set()
    day = (since - timedelta(days=1)).strftime("%Y-%m-%d")
    for topic in topics:
        for qualifier, bucket in (("created", new), ("pushed", active)):
            data = rest("/search/repositories", {"q": f"topic:{topic} {qualifier}:>={day} fork:false",
                                                 "sort": "updated", "per_page": 50})
            for repo in data.get("items", []):
                key = repo["full_name"]
                if key in tracked or (qualifier, key) in seen or repo.get("private"):
                    continue
                repo_topics = set(repo.get("topics", []))
                if m is not None and not (repo_topics & STRONG_TOPICS) and not keri_matches(
                        f"{key} {repo.get('description') or ''} {' '.join(repo_topics)}", m):
                    continue
                created = util.parse_date(repo.get("created_at"))
                pushed = util.parse_date(repo.get("pushed_at"))
                if qualifier == "created" and not util.in_window(created, since, until):
                    continue
                if qualifier == "pushed" and not util.in_window(pushed, since, until):
                    continue
                seen.add((qualifier, key))
                bucket.append({"repo": key, "url": repo["html_url"], "description": repo.get("description") or "",
                               "stars": repo.get("stargazers_count", 0), "language": repo.get("language") or "",
                               "created": repo.get("created_at"), "pushed": repo.get("pushed_at"),
                               "topics": repo.get("topics", [])})
    active = [r for r in active if r["repo"] not in {n["repo"] for n in new}]
    return new, active


def collect(ctx: Context) -> list[Item]:
    cfg = ctx.config.get("github", {})
    m = ctx.matchers
    since_s, until_s = util.iso(ctx.since), util.iso(ctx.until)
    repos = select_repos(cfg)
    nodes = fetch_activity(repos, since_s, until_s)
    rows, items = [], []
    for repo in repos:
        node = nodes.get(repo["full_name"])
        if not node:
            continue
        row = summarize_repo(node, ctx.since, ctx.until)
        if not is_active(row):
            continue
        full = row["repo"]
        row["category"] = rule_value(cfg.get("category_rules"), full, "category") or "programmatic"
        row["sections"] = ["github", *repo["sections"], *(rule_value(cfg.get("repo_sections"), full, "sections") or [])]
        rows.append(row)
        for rel in row["releases"]:
            items.append(Item(
                id=util.item_id("gh-release", rel["url"]), title=f"{full} {rel['name']}", url=rel["url"], date=rel["date"],
                source="GitHub", source_type="github", kind="release", sections=list(dict.fromkeys(row["sections"])),
                category=row["category"], summary=rel["notes"], extra={"repo": full, "prerelease": rel["prerelease"]}))
        for disc in row["discussions"]:
            items.append(finalize(Item(
                id=util.item_id("gh-discussion", disc["url"]), title=disc["title"], url=disc["url"], date=disc["date"],
                source=f"GitHub Discussions · {full}", source_type="github", kind="discussion",
                sections=list(dict.fromkeys(row["sections"])), category=row["category"], summary=disc["summary"],
                author=disc["author"], extra={"repo": full, "comments": disc["comments"], "new": disc["new"]}), m))
        if row["new"]:
            items.append(Item(
                id=util.item_id("gh-repo", row["url"]), title=f"New repository: {full}", url=row["url"],
                date=row["created"], source="GitHub", source_type="github", kind="repo",
                sections=list(dict.fromkeys(row["sections"])), category=row["category"], summary=row["description"],
                extra={"repo": full}))
    rows.sort(key=lambda r: (len(r["releases"]), len(r["merged_prs"]), r["commits"]), reverse=True)
    tracked = {r["full_name"] for r in repos}
    eco_new, eco_active = search_ecosystem(cfg.get("search_topics", []), tracked, ctx.since, ctx.until, m)
    for repo in eco_new:
        items.append(finalize(Item(
            id=util.item_id("gh-repo", repo["url"]), title=f"New ecosystem repository: {repo['repo']}", url=repo["url"],
            date=repo["created"], source="GitHub search", source_type="github", kind="repo", sections=["github"],
            category="programmatic", summary=repo["description"], extra={"topics": repo["topics"], "stars": repo["stars"]}),
            m, fixed_category=True))
    ctx.run["github"] = {
        "tracked_repos": len(repos), "active_repos": rows, "ecosystem_new": eco_new, "ecosystem_active": eco_active,
        "totals": {
            "commits": sum(r["commits"] for r in rows),
            "merged_prs": sum(len(r["merged_prs"]) for r in rows),
            "opened_issues": sum(len(r["opened_issues"]) for r in rows),
            "releases": sum(len(r["releases"]) for r in rows),
        },
    }
    return items
