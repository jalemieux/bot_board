"""The check on `GH_TOKEN` (#993, docs/github-token.md, "What the board can and cannot see of a token"): what the board can learn of the token
with GET calls only, for each linked GitHub repository and for one typed name.

Who may ask: a person who may set a fleet secret (the route's check), and a row is made only for a workspace that person may manage.
What it answers: per repository one of five states (works, missing a read area, not reached, refused, not checked), a count of the other
repositories the token reaches (never their names), and a note that write cannot be seen. What it never answers or stores: the token, a
response body, a permission name outside the fixed set. The calls are capped (ROWS_MAX), stop at the `github.low()` reserve, and a repeated
question inside TTL seconds is answered from memory, one at a time (coalesced)."""
from __future__ import annotations

import threading
import time

from . import db, github, repo_detect, workspaces

ROWS_MAX = 12           # linked repositories probed per call: three GETs each, plus one for the count
TTL = 30                # seconds a repeated question is answered from memory (a click that repeats costs nothing)
CACHE_MAX = 50
WRITE_NOTE = "Whether it can write cannot be checked; a missing write permission shows when a bot first pushes, opens or labels."

_lock = threading.Lock()          # one check at a time: a second caller waits and then reads the first's answer
_cache: dict = {}


def _words(repo: str, result: dict) -> str:
    state, missing = result["state"], result["missing"]
    if state == "works":
        off = result.get("off") or []
        return ("GH_TOKEN can read Metadata, Issues and Pull requests"
                + (f" ({', '.join(off)} turned off on the repository)" if off else "") + ".")      # the write note is said once, in the answer's `write`
    if state == "missing":
        return f"GH_TOKEN reaches it but cannot read {', '.join(missing)}. Give the token that permission on this repository."
    if state == "not_reached":
        return "GH_TOKEN does not reach it, or there is no such repository (GitHub answers the same for both)."
    if state == "refused":
        return "GitHub refused GH_TOKEN: it is wrong, expired or revoked."
    why = result.get("why")
    return {"reserve": "Not checked: the hour's allowance of GitHub calls is nearly spent.",
            "rate": "Not checked: GitHub asked the board to wait."}.get(why, "Not checked: GitHub did not answer.")


def _row(workspace: str, repo: str) -> dict:
    owner, _, name = repo.partition("/")
    try:
        result = github.probe_repository(owner, name)
    except github.GitHubError:
        result = {"state": "not_checked", "missing": [], "probes": [], "why": "unreachable"}
    return {"workspace": workspace, "repository": repo, "state": result["state"], "missing": result["missing"],
            "probes": [{"area": p["area"], "status": p["status"], "permission": p["permission"]} for p in result["probes"]],
            "detail": _words(repo, result)}


def _linked(agent: dict) -> list:
    """(slug, owner/name) of each linked GitHub repository of a workspace the asker may manage."""
    out = []
    for r in db.conn().execute("SELECT * FROM workspaces WHERE repository_host='github' AND repository<>'' ORDER BY slug"):
        if workspaces.can_manage(r, agent):
            out.append((r["slug"], r["repository"]))
    return out


def _compute(agent: dict, typed: str) -> dict:
    if not github.has_token():
        return {"token": "not_set", "rows": [], "more": 0, "others": None, "typed": None, "write": WRITE_NOTE,
                "detail": "GH_TOKEN is not set. Set it under Shared secrets."}
    linked = _linked(agent)
    shown, more = linked[:ROWS_MAX], max(0, len(linked) - ROWS_MAX)
    rows = []
    for slug, repo in shown:
        row = _row(slug, repo)
        rows.append(row)
        if row["state"] == "refused":          # the token is wrong: asking about more repositories only repeats it
            break
    out = {"token": "set", "rows": rows, "more": more, "others": None, "typed": None, "write": WRITE_NOTE}
    if typed:
        _host, owner, name = repo_detect.parse(typed)
        out["typed"] = _row("", f"{owner}/{name}")
    if not rows or rows[0]["state"] != "refused":
        other = github.count_other({r.lower() for _s, r in linked})
        out["others"] = other if other["count"] is not None else None
    return out


def check(agent: dict, typed: str = "") -> dict:
    """The answer for this asker. `typed` is an optional `owner/name` (or an address) checked as well, by the parser the board already has;
    `repo_detect.Refused` is raised for one it cannot read, and a name on another host is refused."""
    typed = (typed or "").strip()
    if typed:
        host, _o, _n = repo_detect.parse(typed)
        if host == "forgejo":
            raise repo_detect.Refused("unsupported_host", "The check is for GitHub repositories.")
    key = (github.token_mark(), agent.get("handle"), typed.lower())      # by the asker: what a caller may manage can differ per person
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
        out = _compute(agent, typed)
        if len(_cache) >= CACHE_MAX:
            _cache.clear()
        _cache[key] = (time.time(), out)
        return out
