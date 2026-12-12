"""The GitHub client (#944): read a repository and its events. The board only ever reads: one `GET` in this file, to the one host.

It uses the board's one hardened request function (app/outbound.py): the only host is api.github.com, fixed here and never
taken from an input; no redirect is followed with a token; a timeout and a size cap bound the call; `owner/name` is validated
and quoted before it reaches a path. The token is `GH_TOKEN`, the fleet secret the bots write with (docs/github-token.md, #991):
read here, through `fleet.github_token()`, and nowhere else; it is never logged, never in an answer or an error text."""
from __future__ import annotations

import hashlib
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


OLD_TABLE = "github_token"      # the board's own token of before #991: read-only and board-only, so it could not become GH_TOKEN
GONE = "github_token_gone"      # a registry_meta key: the old token was there and has been deleted; the bell says so until GH_TOKEN is set
_seen = ""                      # a short hash of the token last used, in memory only: a different one means the person changed it


def retire_old_token() -> bool:
    """At each start: if the old table is there, delete its token and drop it, once (#991). The value is never copied into GH_TOKEN:
    it is read-only and GH_TOKEN goes to every bot, where a read-only value would shadow a bot's own login and fail at the first pull
    request. When a token was saved, leave a marker, so the bell and one notice to the humans say it is gone. True when it was."""
    c = db.conn()
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (OLD_TABLE,)).fetchone():
        return False
    had = c.execute(f"SELECT 1 FROM {OLD_TABLE}").fetchone() is not None
    with db._write_lock:
        c.execute(f"DROP TABLE {OLD_TABLE}")
        if had:
            c.execute("INSERT OR REPLACE INTO registry_meta(key,value) VALUES (?,?)", (GONE, db.now()))
        c.commit()
    return had


def gone_notice() -> bool:
    """Whether the bell should say the old token is gone: it was, and GH_TOKEN is not set yet."""
    from . import fleet
    if not db.conn().execute("SELECT 1 FROM registry_meta WHERE key=?", (GONE,)).fetchone():
        return False
    if fleet.github_token():
        with db._write_lock:
            db.conn().execute("DELETE FROM registry_meta WHERE key=?", (GONE,))      # said once: set, it is not said again if it is removed later
            db.conn().commit()
        return False
    return True


NOTICE = ("The board's separate GitHub token is gone. Set `GH_TOKEN` under Shared secrets on the Configuration page (a fine-grained token, "
          "limited to the repositories to use). Until then GitHub repositories are not read.")


def token() -> str:
    """GH_TOKEN, or "" when it is not set. A change of its value is noticed here (#991): the board remembers a short hash, and when the
    value differs it forgets the rate counters and the lookup cache, as the old route did when the token was saved."""
    global _seen
    from . import fleet
    value = fleet.github_token()
    mark = hashlib.sha256(value.encode()).hexdigest()[:12] if value else ""
    if mark != _seen:
        _seen = mark
        try:
            from . import repo_detect
            repo_detect.clear_cache()       # forgets the rate counters too (forget_limit) and what was looked up with the old token
        except Exception:       # a cache that cannot be cleared must not stop a read
            forget_limit()
    return value


_remaining = _limit = _reset = None      # what GitHub said last: the calls left in the hour, the hour's allowance, when it renews
RESERVE_PART = 5         # extra lookups stop when less than a fifth of the allowance is left (12 of 60 without a token, 1000 of 5000 with one)


def low() -> bool:
    """Whether the hour's budget is nearly spent, so only the calls that cannot wait are made (#944). Relative to the allowance GitHub
    gave: without a token that is 60 an hour, and an absolute reserve would always be spent."""
    return _remaining is not None and _limit is not None and _remaining < max(5, _limit // RESERVE_PART)


def renews_at() -> str:
    """When GitHub renews the hour's allowance, as an ISO time, or "" when it has not said."""
    return _iso(_reset) if _reset else ""


def _get(path: str, extra: dict | None = None, keep: tuple = ("x-ratelimit-remaining", "x-ratelimit-reset", "retry-after"),
         limit: int = MAX_BYTES):
    """(status, data, headers) for one GET on api.github.com, with GH_TOKEN when there is one."""
    key = token()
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
        raise GitHubError("GitHub refused GH_TOKEN", "token_rejected")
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
        raise GitHubError("GitHub refused GH_TOKEN", "token_rejected")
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


# ---------------------------------------------------------------- the check (#993, docs/github-token.md, "What the board can and cannot see")
# What a person's `GH_TOKEN` can do, seen with GET calls only: whether GitHub accepts it, whether it reaches a repository, and whether it can
# READ each area the board needs. Whether it can write is not visible and is never probed. A probe keeps the status code and one permission
# header and nothing of the body; permission names are from a fixed set.
AREAS = (("metadata", "Metadata", ""), ("issues", "Issues", "/issues?per_page=1"), ("pull_requests", "Pull requests", "/pulls?per_page=1"))
PERMISSION_NAMES = frozenset(a[0] for a in AREAS)
_PERMISSION_HEADER = "x-accepted-github-permissions"
REACHED_PAGE = 100


def token_mark() -> str:
    """A short hash of GH_TOKEN as it is now ("" when not set): a cache key that is not the token, and that changes with it."""
    token()
    return _seen


def has_token() -> bool:
    return bool(token())


def _permission(got: dict) -> str:
    """The one permission header, cut down to `name=level` pairs from the fixed set: whatever else GitHub puts there is dropped."""
    out = []
    for part in (got.get(_PERMISSION_HEADER) or "").replace(",", ";").split(";"):
        key, _, level = part.strip().partition("=")
        if key.strip() in PERMISSION_NAMES and level.strip() in ("read", "write"):
            out.append(f"{key.strip()}={level.strip()}")
    return "; ".join(out[:3])


def probe_repository(owner: str, name: str) -> dict:
    """What the token can read on one repository, by three GETs (Metadata, then Issues and Pull requests):
    {"state": works | missing | not_reached | refused | not_checked, "missing": [area labels], "probes": [{"area", "status", "permission"}]}.
    A repository the token does not reach and one that does not exist both answer 404, so both say `not_reached`: the check cannot confirm
    that a private repository exists. Never a body, never the token."""
    base = "/repos/%s/%s" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                             urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""))
    probes, missing, off = [], [], []
    for area, label, tail in AREAS:
        if low():
            return {"state": "not_checked", "missing": missing, "probes": probes, "why": "reserve"}
        try:
            _waiting()
            status, _data, got = _get(base + tail, keep=(_PERMISSION_HEADER, "retry-after"), limit=2_000_000)
            _checked(status, got, label)
        except GitHubError as exc:
            if exc.why == "token_rejected":
                return {"state": "refused", "missing": [], "probes": probes, "why": ""}
            return {"state": "not_checked", "missing": missing, "probes": probes, "why": "rate" if exc.why == "rate_limited" else "unreachable"}
        probes.append({"area": area, "status": status, "permission": _permission(got)})
        if status == 404 and area == "metadata":
            return {"state": "not_reached", "missing": [], "probes": probes, "why": ""}
        if status == 410:
            off.append(label)           # the repository has this area turned off: not the token's doing
        elif status in (403, 404):
            missing.append(label)       # what GitHub answers a token that lacks the read permission
        elif status != 200:
            return {"state": "not_checked", "missing": missing, "probes": probes, "why": "unreachable"}      # a 5xx or anything else says nothing of the token
    state = "missing" if missing else "works"
    return {"state": state, "missing": missing, "probes": probes, "why": "", "off": off}


def count_other(linked: set) -> dict:
    """How many repositories the token reaches besides the linked ones (lower-case `owner/name`), never their names: {"count", "or_more"}
    from one page of `GET /user/repos` ("100 or more" when the page is full), or {"count": None} when that cannot be told."""
    none = {"count": None, "or_more": False}
    if low():
        return none
    try:
        _waiting()
        status, data, got = _get("/user/repos?per_page=%d" % REACHED_PAGE, keep=("retry-after",), limit=EVENTS_MAX_BYTES)
        _checked(status, got, "repositories")
    except GitHubError:
        return none
    if status != 200 or not isinstance(data, list):
        return none
    names = [str(r.get("full_name") or "").lower() for r in data if isinstance(r, dict)]
    return {"count": len([n for n in names if n not in linked]), "or_more": len(names) >= REACHED_PAGE}
