"""The one hardened HTTP client the board uses to call an outside service (#944).

`app/forge.py` (the fleet's Forgejo) and `app/github.py` (GitHub) are its two callers; a new service is a third, not a
new copy of this code. Every call keeps the same limits:
- the token goes only to the base address the caller gives, never with credentials in it;
- no redirect is followed and no proxy is read from the environment, so an answer cannot send the token elsewhere;
- a timeout and a size cap bound the call;
- `owner/name` parts are validated and quoted by the caller with `valid_part` before they reach a path."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")      # starts with a letter or digit: "." and ".." cannot match


class Error(Exception):
    """Why an outside service could not be asked, in words a manager can read."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None     # the 3xx is raised as an HTTPError below, and no header is sent on


# ProxyHandler({}): no HTTP_PROXY or HTTPS_PROXY from the board's environment
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def valid_part(part, what: str, error=Error) -> str:
    if not isinstance(part, str) or not _PART.fullmatch(part) or part.lower().endswith(".git"):
        raise error(f"{part!r} is not a name the {what} client will send: letters, digits, dot, dash and underscore, "
                    "starting with a letter or digit")
    return part


def request(base: str, method: str, path: str, headers: dict, body: dict | None, timeout: float, max_bytes: int,
            what: str, error=Error, opener=OPENER, keep: tuple = ()):
    """(status, parsed JSON or None, {name: value} of the response headers named in `keep`, lower case).
    Raises `error` when the service cannot be reached, answers with a redirect, or answers more than `max_bytes`."""
    req = urllib.request.Request(base + path, method=method, headers=dict(headers),
                                 data=json.dumps(body).encode() if body is not None else None)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    got = {}
    try:
        with opener.open(req, timeout=timeout) as r:
            status, raw = r.status, r.read(max_bytes + 1)
            got = {k: r.headers.get(k) for k in keep}
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read(max_bytes + 1)
        got = {k: exc.headers.get(k) for k in keep}
        if 300 <= status < 400 and status != 304:
            raise error(f"the {what} answered with a redirect ({status}); the client does not follow one with its token") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise error(f"the {what} did not answer: {getattr(exc, 'reason', exc)}") from exc
    if len(raw) > max_bytes:
        raise error(f"the {what}'s answer was larger than the client accepts")
    try:
        return status, (json.loads(raw.decode("utf-8")) if raw.strip() else None), got
    except (UnicodeDecodeError, ValueError):
        return status, None, got
