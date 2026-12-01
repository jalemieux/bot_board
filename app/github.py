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

from . import outbound

BASE = "https://api.github.com"
TIMEOUT = 5                 # seconds; the detect route waits for this, off the event loop
MAX_BYTES = 1_000_000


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
    global _blocked_until
    with _limit_lock:
        _blocked_until = 0.0


def _wait_until(got: dict) -> float:
    """When GitHub says to ask again, from its headers, at least a minute and at most an hour from now."""
    now = time.time()
    try:
        until = float(got.get("x-ratelimit-reset")) if got.get("x-ratelimit-reset") else now + float(got.get("retry-after") or MAX_WAIT)
    except ValueError:
        until = now + MAX_WAIT
    return min(max(until, now + 60), now + MAX_WAIT)


def token() -> str:
    """The board's read token for GitHub, or "" when none is set. A human sets it (a later unit)."""
    return ""


def get_repository(owner: str, name: str, timeout: float | None = None) -> dict | None:
    """{"full_name", "private", "pushed_at", "html_url"} for a repository, None when GitHub says there is none by that name
    (with no token a private repository answers the same, so the caller must not read None as "does not exist" then)."""
    path = "/repos/%s/%s" % (urllib.parse.quote(outbound.valid_part(owner, "GitHub", GitHubError), safe=""),
                             urllib.parse.quote(outbound.valid_part(name, "GitHub", GitHubError), safe=""))
    global _blocked_until
    with _limit_lock:
        if time.time() < _blocked_until:
            raise GitHubError("GitHub asked the board to wait", "rate_limited", _iso(_blocked_until))      # no call: typing or a loop cannot burn the limit
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bot-board"}
    if token():
        headers["Authorization"] = "Bearer " + token()
    status, data, got = outbound.request(BASE, "GET", path, headers, None, timeout or TIMEOUT, MAX_BYTES, "GitHub", GitHubError,
                                         keep=("x-ratelimit-remaining", "x-ratelimit-reset", "retry-after"))
    if status == 404:
        return None
    if status in (403, 429):
        with _limit_lock:
            _blocked_until = _wait_until(got)
        raise GitHubError("GitHub's rate limit is reached", "rate_limited", _iso(_blocked_until))
    if status != 200 or not isinstance(data, dict):
        raise GitHubError(f"GitHub answered {status} when asked for {owner}/{name}")
    return {"full_name": str(data.get("full_name") or f"{owner}/{name}"), "private": bool(data.get("private")),
            "pushed_at": str(data.get("pushed_at") or ""), "html_url": str(data.get("html_url") or "")}
