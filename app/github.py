"""The GitHub client (#944): ask whether a repository exists. Nothing else yet (the poller is a later unit).

It uses the board's one hardened request function (app/outbound.py): the only host is api.github.com, fixed here and never
taken from an input; no redirect is followed with a token; a timeout and a size cap bound the call; `owner/name` is validated
and quoted before it reaches a path. The token is the board's own, read from `token()`; it is never a fleet secret and never
reaches a bot."""
from __future__ import annotations

import threading
import time
import urllib.parse
from datetime import datetime, timezone

from . import db, outbound

BASE = "https://api.github.com"
TIMEOUT = 5                 # seconds; the detect route waits for this, off the event loop
MAX_BYTES = 1_000_000
EVENTS_MAX_BYTES = 4_000_000      # a page of 100 events of an issue-heavy repository is about half a megabyte


class GitHubError(outbound.Error):
    """Why GitHub could not be asked, in words a manager can read."""

    def __init__(self, message: str, why: str = "unreachable", retry_at: str = ""):
        super().__init__(message)
        self.why = why              # no_token, rate_limited or unreachable: what the detect answer says
        self.retry_at = retry_at


_limit_lock = threading.Lock()
_blocked_until = 0.0        # epoch seconds: after a refusal for the rate limit, no call is made until then (kept in memory; the poller stores its own, #944)
MAX_WAIT = 3600


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def forget_limit() -> None:
    """The token changed: a limit counted against the old one no longer holds."""
    global _blocked_until, _remaining, _limit, _reset
    with _limit_lock:
        _blocked_until = 0.0
        _remaining = _limit = _reset = None


def _wait_until(got: dict) -> float:
    """When GitHub says to ask again, from its headers, at least a minute and at most an hour from now."""
    now = time.time()
    try:
        until = float(got.get("x-ratelimit-reset")) if got.get("x-ratelimit-reset") else now + float(got.get("retry-after") or MAX_WAIT)
    except ValueError:
        until = now + MAX_WAIT
    return min(max(until, now + 60), now + MAX_WAIT)


SCHEMA = """
CREATE TABLE IF NOT EXISTS github_token (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    token TEXT NOT NULL,
    set_by TEXT NOT NULL,
    set_at TEXT NOT NULL
);
"""
FINE_GRAINED = "github_pat_"


def init() -> None:
    with db._write_lock:
        db.conn().executescript(SCHEMA)


def token() -> str:
    """The board's read token for GitHub, or "" when none is set. It is the board's own, kept like the Forgejo hook secret: never
    a fleet secret, never in an answer, never sent to a bot or a keeper (#944)."""
    row = db.conn().execute("SELECT token FROM github_token WHERE id=1").fetchone()
    return row["token"] if row else ""


def status() -> dict:
    """Whether a token is set, who set it, when, and its last four characters; never the token."""
    row = db.conn().execute("SELECT * FROM github_token WHERE id=1").fetchone()
    if row is None:
        return {"configured": False}
    return {"configured": True, "set_by": row["set_by"], "set_at": row["set_at"], "ends": row["token"][-4:]}


def set_token(value: str, by: str) -> dict:
    """Save the token after GitHub has said it works. A fine-grained token only: a classic one can also write, and no classic scope
    reads private repositories read-only. GitHub refusing it is a ValueError; GitHub not answering saves it, `verified` false."""
    value = (value or "").strip()
    if not value.startswith(FINE_GRAINED) or not value.replace("_", "").isalnum() or len(value) > 300:
        raise ValueError("Use a fine-grained token: it starts with github_pat_. The board does not take a classic token, which can also write.")
    verified = True
    try:
        status_code, _, _ = _get("/rate_limit", value)
        if status_code == 401:
            raise ValueError("GitHub refused this token.")
    except GitHubError:
        verified = False
    with db._write_lock:
        c = db.conn()
        c.execute("INSERT INTO github_token (id, token, set_by, set_at) VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET token=excluded.token,"
                  " set_by=excluded.set_by, set_at=excluded.set_at", (value, by, db.now()))
        c.commit()
    forget_limit()
    return {**status(), "verified": verified}


def clear_token() -> dict:
    with db._write_lock:
        c = db.conn()
        c.execute("DELETE FROM github_token WHERE id=1")
        c.commit()
    forget_limit()
    return status()


_remaining = _limit = _reset = None      # what GitHub said last: the calls left in the hour, the hour's allowance, when it renews
RESERVE_PART = 5         # extra lookups stop when less than a fifth of the allowance is left (12 of 60 without a token, 1000 of 5000 with one)


def low() -> bool:
    """Whether the hour's budget is nearly spent, so only the calls that cannot wait are made (#944). Relative to the allowance GitHub
    gave: without a token that is 60 an hour, and an absolute reserve would always be spent."""
    return _remaining is not None and _limit is not None and _remaining < max(5, _limit // RESERVE_PART)


def renews_at() -> str:
    """When GitHub renews the hour's allowance, as an ISO time, or "" when it has not said."""
    return _iso(_reset) if _reset else ""


def _get(path: str, key: str = "", extra: dict | None = None, keep: tuple = ("x-ratelimit-remaining", "x-ratelimit-reset", "retry-after"),
         limit: int = MAX_BYTES):
    """(status, data, headers) for one GET on api.github.com, with `key` (default: the board's token) when there is one."""
    key = key or token()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bot-board", **(extra or {})}
    if key:
        headers["Authorization"] = "Bearer " + key
    global _remaining, _limit, _reset
    status, data, got = outbound.request(BASE, "GET", path, headers, None, TIMEOUT, limit, "GitHub", GitHubError,
                                         keep=tuple(dict.fromkeys(keep + ("x-ratelimit-remaining", "x-ratelimit-limit", "x-ratelimit-reset"))))
    try:
        _remaining = int(got["x-ratelimit-remaining"]) if got.get("x-ratelimit-remaining") is not None else _remaining
        _limit = int(got["x-ratelimit-limit"]) if got.get("x-ratelimit-limit") is not None else _limit
        _reset = float(got["x-ratelimit-reset"]) if got.get("x-ratelimit-reset") is not None else _reset
    except (ValueError, TypeError):
        pass
    return status, data, got


def get_repository(owner: str, name: str, timeout: float | None = None) -> dict | None:
    """{"full_name", "private", "pushed_at", "html_url"} for a repository, None when GitHub says there is none by that name
    (with no token a private repository answers the same, so the caller must not read None as "does not exist" then)."""
    global _blocked_until
    path = "/repos/%s/%s" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                             urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""))
    with _limit_lock:
        if time.time() < _blocked_until:
            raise GitHubError("GitHub asked the board to wait", "rate_limited", _iso(_blocked_until))      # no call: typing or a loop cannot burn the limit
    status, data, got = _get(path)
    if status == 404:
        return None
    if status == 401:
        raise GitHubError("GitHub refused the board's token", "token_rejected")
    # a 403 is the rate limit only when GitHub says so; any other 403 must not stop every later call for an hour
    if status == 429 or (status == 403 and (got.get("x-ratelimit-remaining") == "0" or got.get("retry-after"))):
        with _limit_lock:
            _blocked_until = _wait_until(got)
        raise GitHubError("GitHub's rate limit is reached", "rate_limited", _iso(_blocked_until))
    if status != 200 or not isinstance(data, dict):
        raise GitHubError(f"GitHub answered {status} when asked for {owner}/{name}")
    return {"full_name": str(data.get("full_name") or f"{owner}/{name}"), "private": bool(data.get("private")),
            "pushed_at": str(data.get("pushed_at") or ""), "html_url": str(data.get("html_url") or "")}


def _checked(status: int, got: dict, what: str) -> None:
    """The refusals every call shares: a rejected token, the rate limit (a 403 only when GitHub says so; a 429 always)."""
    global _blocked_until
    if status == 401:
        raise GitHubError("GitHub refused the board's token", "token_rejected")
    if status == 429 or (status == 403 and (got.get("x-ratelimit-remaining") == "0" or got.get("retry-after"))):
        with _limit_lock:
            _blocked_until = _wait_until(got)
        raise GitHubError("GitHub's rate limit is reached", "rate_limited", _iso(_blocked_until))


def _waiting() -> None:
    with _limit_lock:
        if time.time() < _blocked_until:
            raise GitHubError("GitHub asked the board to wait", "rate_limited", _iso(_blocked_until))


def get_events(owner: str, name: str, etag: str = "", pages: int = 3) -> dict:
    """The newest events of a repository, newest first, up to `pages` pages of 100 (#944): {"status": 200 or 304, "events", "etag",
    "interval", "complete"}. `etag` makes an unchanged feed a 304, which costs nothing against the limit. Only the first page is
    conditional, and the next page's address is followed only when it is on api.github.com and the same events path. `complete` is
    False when the feed had more pages than were read."""
    base = "/repos/%s/%s/events" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                                    urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""))
    _waiting()
    path, events, first, last = base + "?per_page=100", [], None, None
    for n in range(pages):
        status, data, got = _get(path, extra={"If-None-Match": etag} if etag and n == 0 else None, keep=_KEEP, limit=EVENTS_MAX_BYTES)
        if status == 304 and n == 0:
            return {"status": 304, "events": [], "etag": etag, "interval": _interval(got), "complete": True}
        _checked(status, got, "events")
        if status == 404:
            raise GitHubError("GitHub has no such repository, or the board's token cannot see it", "not_found")
        if status != 200 or not isinstance(data, list):
            raise GitHubError(f"GitHub answered {status} for the events of {owner}/{name}")
        events += [e for e in data if isinstance(e, dict)]
        if n == 0:
            first = got
        nxt = _next(got.get("link"), base)
        if not nxt:
            return {"status": 200, "events": events, "etag": first.get("etag") or "", "interval": _interval(first), "complete": True}
        path = nxt
    return {"status": 200, "events": events, "etag": first.get("etag") or "", "interval": _interval(first), "complete": False}


def get_pull(owner: str, name: str, number: int) -> dict | None:
    """A pull request's title, labels, merged flag and address: GitHub's events carry only a stub of it (#944)."""
    path = "/repos/%s/%s/pulls/%d" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                                      urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""), int(number))
    _waiting()
    status, data, got = _get(path, keep=_KEEP)
    if status == 404:
        return None
    _checked(status, got, "pull request")
    if status != 200 or not isinstance(data, dict):
        raise GitHubError(f"GitHub answered {status} for pull request {number} of {owner}/{name}")
    return data


_KEEP = ("etag", "link", "x-poll-interval", "x-ratelimit-remaining", "x-ratelimit-reset", "retry-after")


def _interval(got: dict) -> int:
    try:
        return max(60, int(got.get("x-poll-interval") or 60))
    except ValueError:
        return 60


def _next(link: str | None, base: str) -> str:
    """The path of the next page from a Link header, only when it is this repository's events on api.github.com."""
    for part in (link or "").split(","):
        if 'rel="next"' in part and "<" in part:
            u = urllib.parse.urlsplit(part[part.index("<") + 1:part.index(">")])
            if f"{u.scheme}://{u.netloc}" == BASE and u.path == base:
                return u.path + "?" + u.query
    return ""


def _object(owner: str, name: str, tail: str) -> dict | None:
    path = "/repos/%s/%s/%s" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                                urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""), tail)
    _waiting()
    status, data, got = _get(path, keep=_KEEP)
    if status == 404:
        return None
    _checked(status, got, tail)
    if status != 200 or not isinstance(data, dict):
        raise GitHubError(f"GitHub answered {status} for {path}")
    return data


def get_issue(owner: str, name: str, number: int) -> dict | None:
    """An issue (or pull request) with its `author_association`, which the events feed does not carry (#944)."""
    return _object(owner, name, "issues/%d" % int(number))


def get_comment(owner: str, name: str, comment_id: int) -> dict | None:
    return _object(owner, name, "issues/comments/%d" % int(comment_id))


def get_review(owner: str, name: str, number: int, review_id: int) -> dict | None:
    return _object(owner, name, "pulls/%d/reviews/%d" % (int(number), int(review_id)))
