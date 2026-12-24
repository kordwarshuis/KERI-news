"""AI summaries through any OpenAI-compatible chat-completions API (OpenAI, Microsoft Foundry / Azure OpenAI,
OpenRouter, ...). Optional: without a key, or when a call fails, the run continues without AI."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from . import util

DEFAULT_ENDPOINT = "https://api.openai.com/v1/chat/completions"

MEETING_PROMPT = """You summarise working-group meeting notes about KERI (Key Event Receipt Infrastructure) and related
specifications (ACDC, CESR, did:webs, vLEI, SEDI) for a news dashboard. Use only information present in the notes.
Return a JSON object: {"summary": "2-4 factual sentences on what was discussed and decided",
"decisions": ["..."], "action_items": ["owner: task"], "topics": ["3-6 short topic tags"]}.
Use empty lists when the notes contain nothing for a field. Do not invent names, dates or outcomes."""

DIGEST_PROMPT = """You are the editor of "KERI News", a dashboard on everything happening around KERI
(Key Event Receipt Infrastructure) and its ecosystem. Write a digest of the period using ONLY the numbered input lines.
Group bullets into:
- technical: specifications, protocol design, cryptography, research, standards work
- programmatic: code and software — commits, pull requests, releases, implementations
- organisational: foundation, governance, community, meetings, events, partnerships, policy/law, press coverage
Return a JSON object: {"headline": "one sentence capturing the period",
"technical": [{"text": "...", "refs": [line numbers]}], "programmatic": [...], "organisational": [...],
"watch": [{"text": "upcoming or unresolved things worth watching", "refs": [...]}]}.
At most 6 bullets per group, each under 35 words, concrete (name repos, specs, meetings, outlets). Every bullet must cite
the line numbers it is based on. Leave a group empty rather than speculate."""

DISCORD_PROMPT = """Summarise what a developer community discussed on Discord in this period, in 3-6 short bullets of
topics (no usernames, no quotes, no personal data). Return JSON: {"topics": ["..."]}."""

CLASSIFY_PROMPT = """Classify each numbered item from a KERI (Key Event Receipt Infrastructure) news dashboard into exactly
one category:
- technical: specifications, protocol design, cryptography, security research, standards
- programmatic: code and software — implementations, releases, SDKs, developer tooling, products being built
- organisational: foundations, governance, community, events, partnerships, business adoption, policy and law
Return JSON: {"categories": {"<number>": "technical" | "programmatic" | "organisational"}}."""


UNSUPPORTED = re.compile(r"unsupported|not supported|max_tokens|temperature|response_format", re.I)


class AI:
    """Client for an OpenAI-compatible chat-completions API. The key only ever comes from its own variable
    (AI_API_KEY), so GitHub tokens are never sent to a third-party endpoint."""

    def __init__(self, cfg: dict[str, Any], enabled: bool = True):
        self.cfg = cfg or {}
        self.endpoint = os.environ.get("AI_ENDPOINT") or self.cfg.get("endpoint", DEFAULT_ENDPOINT)
        self.model = os.environ.get("AI_MODEL") or self.cfg.get("model", "gpt-4.1-mini")
        self.auth_header = (os.environ.get("AI_AUTH_HEADER") or self.cfg.get("auth_header", "authorization")).lower()
        self.max_chars = int(self.cfg.get("max_input_chars", 18000))
        key_env = self.cfg.get("key_env", "AI_API_KEY")
        self.token = os.environ.get(key_env) or None
        self.calls = 0
        self.compat = False
        self.error: str | None = None
        self.enabled = False
        if not (enabled and self.cfg.get("enabled", True)):
            return
        if not self.token:
            self.error = f"AI off: set the {key_env} secret to enable"
        elif not self.endpoint.startswith("https://"):
            self.error = "AI off: the AI endpoint must use https://"
        else:
            self.enabled = True

    def _payload(self, system: str, user: str, max_tokens: int) -> dict[str, Any]:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user[: self.max_chars]}]
        if self.compat:
            # Reasoning models reject temperature/max_tokens/response_format and spend part of the budget on reasoning.
            return {"model": self.model, "max_completion_tokens": max_tokens * 4, "messages": messages}
        return {"model": self.model, "temperature": 0.2, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"}, "messages": messages}

    def _headers(self) -> dict[str, str]:
        auth = {"api-key": self.token} if self.auth_header == "api-key" else {"Authorization": f"Bearer {self.token}"}
        return {**auth, "Content-Type": "application/json", "Accept": "application/json"}

    def chat_json(self, system: str, user: str, max_tokens: int = 900) -> dict | None:
        if not self.enabled:
            return None
        while True:
            try:
                body, _ = util.fetch(self.endpoint, data=json.dumps(self._payload(system, user, max_tokens)).encode(),
                                     method="POST", timeout=90, retries=2, backoff=10, headers=self._headers())
            except util.HttpError as exc:
                if exc.status == 400 and not self.compat and UNSUPPORTED.search(exc.body):
                    self.compat = True
                    continue
                self.error = f"{exc} {exc.body[:200]}".strip()
                if exc.status in (401, 403, 404, 429):
                    self.enabled = False
                return None
            except Exception as exc:  # noqa: BLE001
                self.error = str(exc)[:300]
                return None
            self.calls += 1
            try:
                content = json.loads(body)["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError):
                self.error = f"Unexpected response from AI endpoint: {body[:120]!r}"
                self.enabled = False
                return None
            return parse_json(content) if isinstance(content, str) else None

    def meeting(self, title: str, text: str) -> dict | None:
        out = self.chat_json(MEETING_PROMPT, f"Meeting: {title}\n\nNotes:\n{text}", max_tokens=700)
        if not out or not isinstance(out.get("summary"), str) or not out["summary"].strip():
            return None
        return {"summary": out["summary"].strip(), "decisions": _strs(out.get("decisions")),
                "action_items": _strs(out.get("action_items")), "topics": _strs(out.get("topics"))[:6]}

    def digest(self, listing: str) -> dict | None:
        out = self.chat_json(DIGEST_PROMPT, listing, max_tokens=1400)
        if not out or not isinstance(out.get("headline"), str) or not out["headline"].strip():
            return None
        result = {"headline": out["headline"].strip()}
        for key in ("technical", "programmatic", "organisational", "watch"):
            bullets = []
            for b in _list(out.get(key)):
                if isinstance(b, str) and b.strip():
                    bullets.append({"text": b.strip(), "refs": []})
                elif isinstance(b, dict) and isinstance(b.get("text"), str) and b["text"].strip():
                    refs = [int(str(r).strip()) for r in _list(b.get("refs")) if str(r).strip().isdecimal()]
                    bullets.append({"text": b["text"].strip(), "refs": refs})
            result[key] = bullets[:6]
        return result

    def discord(self, texts: list[str]) -> list[str]:
        out = self.chat_json(DISCORD_PROMPT, "\n".join(texts), max_tokens=400)
        return _strs((out or {}).get("topics"))[:6]

    def classify(self, entries: list[str]) -> dict[int, str]:
        """entries[i] is a one-line description; returns {index: category} for the entries the model labelled."""
        if not entries:
            return {}
        listing = "\n".join(f"[{n}] {text[:260]}" for n, text in enumerate(entries, 1))
        out = self.chat_json(CLASSIFY_PROMPT, listing, max_tokens=60 + 12 * len(entries))
        cats = (out or {}).get("categories")
        if not isinstance(cats, dict):
            return {}
        valid = {"technical", "programmatic", "organisational"}
        labels = {}
        for k, v in cats.items():
            v = v.strip().lower() if isinstance(v, str) else None
            if str(k).strip().isdecimal() and v in valid and 0 < int(str(k).strip()) <= len(entries):
                labels[int(str(k).strip()) - 1] = v
        return labels


def parse_json(content: str) -> dict | None:
    content = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", content, re.S)
    if fenced:
        content = fenced.group(1)
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        brace = re.search(r"\{.*\}", content, re.S)
        if not brace:
            return None
        try:
            data = json.loads(brace.group(0))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _list(value) -> list:
    """Model output that should be a list: a lone value becomes a one-element list, anything else is dropped."""
    if isinstance(value, list):
        return value
    return [value] if isinstance(value, (str, int)) and not isinstance(value, bool) else []


def _strs(values) -> list[str]:
    return [str(v).strip() for v in _list(values) if isinstance(v, (str, int, float)) and str(v).strip()]


def digest_listing(run: dict[str, Any]) -> tuple[str, dict[int, dict]]:
    """Numbered, compact text listing of the run for the digest prompt, and the line-number → link map."""
    lines, refs = [], {}

    def add(text: str, title: str, url: str):
        n = len(refs) + 1
        refs[n] = {"title": title, "url": url}
        lines.append(f"[{n}] {text}")

    w = run["window"]
    lines.append(f"Period: {w['since'][:10]} to {w['until'][:10]}")
    gh = run.get("github") or {}
    if gh.get("active_repos"):
        lines.append("\nGITHUB ACTIVITY (repo [category]: counts; merged PR titles; releases):")
        for r in gh["active_repos"][:30]:
            prs = "; ".join(f'"{p["title"]}"' for p in r["merged_prs"][:5])
            rel = ", ".join(x["name"] for x in r["releases"])
            add(f'{r["repo"]} [{r["category"]}]: {r["commits"]} commits, {len(r["merged_prs"])} merged PRs, '
                f'{len(r["opened_issues"])} new issues' + (f"; merged: {prs}" if prs else "")
                + (f"; releases: {rel}" if rel else ""), r["repo"], r["url"])
    meetings = [i for i in run["items"] if i["kind"] == "meeting"]
    if meetings:
        lines.append("\nMEETINGS:")
        for i in meetings:
            ai = (i.get("extra") or {}).get("ai") or {}
            add(f'{(i.get("date") or "")[:10]} {i["title"]} ({i["source"]}): {ai.get("summary") or i["summary"][:300]}',
                i["title"], i["url"])
    others = [i for i in run["items"] if i["kind"] != "meeting"]
    if others:
        lines.append("\nOTHER ITEMS ([sections] [category] title — outlet — summary):")
        for i in others[:80]:
            add(f'[{",".join(i["sections"])}] [{i["category"]}] {i["title"]} — {i.get("outlet") or i["source"]} — '
                f'{(i.get("summary") or "")[:160]}', i["title"], i["url"])
    upcoming = run.get("upcoming_meetings") or []
    if upcoming:
        lines.append("\nUPCOMING MEETINGS:")
        for u in upcoming[:8]:
            add(f'{u["date"][:10]} {u["title"]}' + (f': {u["topic"]}' if u.get("topic") else ""), u["title"],
                u.get("source_url", ""))
    sec = run.get("security_context") or {}
    if sec.get("scanned"):
        lines.append(f'\nSECURITY & IDENTITY PRESS: {sec["scanned"]} headlines scanned, {sec["mentions"]} mention KERI. '
                     f'Most frequent KERI-relevant themes: ' + ", ".join(f"{k} ({v})" for k, v in
                                                                         list(sec.get("theme_counts", {}).items())[:6]))
    return "\n".join(lines), refs
