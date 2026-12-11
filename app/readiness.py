"""Which open pull requests can merge, and what the rest wait for (#1106): the read model of the workspace manager's triage.

`build(ws)` asks `forge.py` for raw reads of the workspace's repository (open pull requests, and for each its reviews, files and CI)
and turns them into facts per pull request plus an advisory `assessment`. It stores nothing, sends nothing, writes nothing.

What it says is as signed: a review is the reading of one bot as its text signs it ("bot gina, board thread ..."); the forge has
one account for the fleet, so any bot can sign as another. The team agreement wins where it differs from this answer: the answer is
a reading of the agreement's rule (architect and security engineer both good on the same commit, CI green), not the rule.
Required reviewers come from the agreement's Roles table (`workspaces.team`), not from a list here.
"""
from __future__ import annotations

import re
import threading
import time

from . import db, forge, workspaces

PULL_CAP = 15               # pull requests read per round: the forge calls (one plus three each) do not grow with the backlog
CACHE_SECONDS = 5
REVIEWER_PROFILES = ("architect", "security-engineer")
FILES_CAP = 100

_cache: dict = {}
_lock = threading.Lock()

# A verdict opens a clause: the start of a line, after a sentence end, or after "(...):" as the architect writes it.
_START = r"(?:^|(?<=[.!?])[ \t]+|(?<=\))[ \t]*:[ \t]*)[*_#>\s-]*"
_NOT_YET = re.compile(_START + r"not yet\b", re.I | re.M)
_GOOD = re.compile(_START + r"good to merge\b", re.I | re.M)
_WITHDRAWN = re.compile(r"\bwithdr(?:aw|awn|ew|ays?)\b", re.I)
_SIGNED = re.compile(r"\A\s*bot ([A-Za-z0-9][A-Za-z0-9_.-]{0,38})\b", re.I)


def verdict(body) -> str:
    """`not yet`, `good`, or `` (no verdict) for one review text. `Not yet` at a clause start wins; else `Good to merge` at a clause
    start; a text that mentions a withdrawal, or has neither, is no verdict (never a yes)."""
    text = str(body or "")
    if _NOT_YET.search(text):
        return "not yet"
    if _WITHDRAWN.search(text):
        return ""
    return "good" if _GOOD.search(text) else ""


def signer(body) -> str:
    m = _SIGNED.match(str(body or ""))
    return m.group(1).lower() if m else ""


def _label(labels, prefix: str) -> str:
    for x in labels or []:
        n = x.get("name") if isinstance(x, dict) else None
        if isinstance(n, str) and n.startswith(prefix) and len(n) > len(prefix):
            return n[len(prefix):]
    return ""


def latest_by_role(reviews: list, role_bots: dict, head: str) -> dict:
    """For each role, its latest verdict-bearing review (by id): {verdict, commit, on_head, by}. A later `not yet` or withdrawal replaces an
    earlier good; a review that carries neither (a comment, a question) does not replace anything. Dismissed reviews are skipped."""
    out = {}
    for r in sorted((r for r in reviews if isinstance(r, dict) and isinstance(r.get("id"), int)), key=lambda r: r["id"]):
        if r.get("dismissed"):
            continue
        body = r.get("body") or ""
        who = signer(body)
        v = verdict(body)
        withdrawn = not v and bool(_WITHDRAWN.search(body)) and ("good to merge" in body.lower())
        if not (v or withdrawn):
            continue
        for role, bots in role_bots.items():
            if who in bots:
                commit = str(r.get("commit_id") or "")
                out[role] = {"verdict": v or "withdrawn", "by": who, "commit": commit[:12], "on_head": commit == head}
    return out


def _ci(full: str, sha: str) -> str:
    try:
        s = forge.commit_status(full, sha).get("state") or ""
    except forge.ForgeError:
        return "unknown"
    return {"success": "success", "pending": "pending", "failure": "failure", "error": "failure"}.get(s, "none" if not s else s)


def _runs(handle: str) -> bool:
    row = db.conn().execute("SELECT run FROM fleet_bots WHERE lower(handle)=?", (handle.lower(),)).fetchone()
    return bool(row and row["run"])


def assess(p: dict, required: list) -> dict:
    """The advisory reading of one pull request's facts: `ready` (the human merges), `owner merges`, or `blocked` with reasons."""
    reasons = []
    if not required:
        reasons.append("the agreement's Roles table lists no architect or security engineer")
    for role in required:
        r = p["reviews"].get(role)
        if r is None:
            reasons.append(f"no verdict from the {role}")
        elif r["verdict"] != "good":
            reasons.append(f"the {role} said {r['verdict']}")
        elif not r["on_head"]:
            reasons.append(f"the {role}'s good is on {r['commit']}, not the head")
    if p["ci"] != "success":
        reasons.append(f"CI is {p['ci']}")
    if p["mergeable"] is False:
        reasons.append("it conflicts with main" + (f"; {p['owner']} rebases" if p["owner"] else ""))
    if reasons:
        return {"state": "blocked", "reasons": reasons}
    return {"state": "owner merges" if p["owner"] else "ready", "reasons": []}


def build(ws, now: float | None = None) -> dict:
    """The answer for workspace `ws`. Raises forge.ForgeError when the forge cannot be asked at all, ValueError when the workspace has
    no Forgejo repository. Served from a cache for CACHE_SECONDS."""
    full = workspaces.repository(ws)
    if not full or workspaces.repository_host(ws) != "forgejo":
        raise ValueError("the workspace has no Forgejo repository")
    now = time.monotonic() if now is None else now
    with _lock:
        hit = _cache.get(ws["id"])
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    roles = {r["profile"].lower(): [b.lower() for b in r["have"]] for r in workspaces.team(ws)["roles"] if r["profile"].lower() in REVIEWER_PROFILES}
    required = sorted(roles)
    raw = forge.open_pulls(full, PULL_CAP + 1)
    pulls = []
    for x in raw[:PULL_CAP]:
        if not isinstance(x, dict) or not isinstance(x.get("number"), int):
            continue
        head = str((x.get("head") or {}).get("sha") or "")
        owner = _label(x.get("labels"), "bot:")
        p = {"number": x["number"], "title": str(x.get("title") or "")[:120], "head": head, "owner": owner,
             "owner_runs": _runs(owner) if owner else False, "thread": _label(x.get("labels"), "thread:"),
             "mergeable": x.get("mergeable"), "updated": x.get("updated_at") or "", "reviews": {}, "files": [], "ci": "unknown"}
        try:
            p["reviews"] = latest_by_role(forge.pull_reviews(full, x["number"]), roles, head)
            p["files"] = [f.get("filename") for f in forge.pull_files(full, x["number"]) if isinstance(f, dict)][:FILES_CAP]
            p["ci"] = _ci(full, head) if head else "unknown"
        except forge.ForgeError as e:
            p["error"] = str(e)[:160]
        p["assessment"] = assess(p, required) if "error" not in p else {"state": "blocked", "reasons": ["the forge could not be read for it"]}
        pulls.append(p)
    out = {"repository": full, "required": required, "pulls": pulls, "truncated": len(raw) > PULL_CAP,
           "as_signed": "Reviewers are as their text signs them: the forge has one account for the fleet, so any bot can sign as another.",
           "note": "Advisory. The team agreement wins where it differs from this assessment."}
    with _lock:
        _cache[ws["id"]] = (now, out)
    return out


def clear_cache() -> None:
    with _lock:
        _cache.clear()
