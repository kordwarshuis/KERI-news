"""HTTP, time and text helpers (stdlib only)."""

from __future__ import annotations

import email.utils
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

USER_AGENT = "Mozilla/5.0 (compatible; KERI-News/1.0; +https://github.com/kordwarshuis/KERI-news)"
RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} for {redact(url)}")
        self.status = status
        self.body = body


def redact(url: str) -> str:
    return re.sub(r"(key|token)=[^&]+", r"\1=[REDACTED]", url)


def fetch(url: str, *, headers: dict | None = None, data: bytes | None = None, method: str | None = None,
          timeout: float = 30, retries: int = 2, backoff: float = 3.0) -> tuple[bytes, dict]:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    hdrs.update(headers or {})
    last: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:2000]
            last = HttpError(exc.code, url, body)
            if exc.code not in RETRY_STATUS or attempt == retries:
                raise last from None
            retry_after = exc.headers.get("Retry-After")
            wait = float(retry_after) if retry_after and retry_after.isdigit() else backoff * (attempt + 1)
            time.sleep(min(wait, 30))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
            if attempt == retries:
                raise
            time.sleep(backoff * (attempt + 1))
    raise last  # pragma: no cover


def fetch_json(url: str, **kw) -> Any:
    kw.setdefault("headers", {})
    kw["headers"].setdefault("Accept", "application/json")
    body, _ = fetch(url, **kw)
    return json.loads(body.decode("utf-8"))


def fetch_text(url: str, **kw) -> str:
    body, _ = fetch(url, **kw)
    return body.decode("utf-8", "replace")


def with_query(url: str, params: dict) -> str:
    sep = "&" if "?" in url else "?"
    return url + sep + urllib.parse.urlencode(params)


# ---------- time ----------

def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def parse_date(value: Any) -> datetime | None:
    """Parse ISO 8601, RFC 2822, epoch seconds or struct_time into an aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, time.struct_time):
        return datetime(*value[:6], tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    text = str(value).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def in_window(dt: datetime | None, since: datetime, until: datetime) -> bool:
    return dt is not None and since <= dt <= until


# ---------- text ----------

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"<\s*(br|/p|/div|/li|/h[1-6]|/tr|/td|/th|/ul|/ol|/table)[^>]*>", re.I)


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", value, flags=re.S | re.I)
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def one_line(value: str | None, limit: int = 280) -> str:
    text = re.sub(r"\s+", " ", html_to_text(value)).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:") + "…"


def item_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts if p is not None)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def normalize_url(url: str) -> str:
    try:
        p = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return url
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(p.query)
                                    if not k.lower().startswith(("utm_", "fbclid", "gclid", "source"))])
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", query, ""))


def domain(url: str) -> str:
    try:
        host = urllib.parse.urlsplit(url).netloc.lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host
