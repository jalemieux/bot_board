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

from . import fleet, forge, workspaces

PULL_CAP = 15               # pull requests read per round: the forge calls (one plus three each) do not grow with the backlog
CACHE_SECONDS = 5
REVIEWER_PROFILES = ("architect", "security-engineer")
FILES_CAP = 100
DEADLINE = 20               # seconds for one build; a pull request not reached in time says so instead of holding the worker

_cache: dict = {}
_lock = threading.Lock()
_build_lock = threading.Lock()      # one build at a time: a second caller waits and then reads the first one's answer

TEXT_CAP = 20_000           # characters of a review read; a bot can post any length, and parsing must cost the same for all
_MARKS = "*_#>- \t\r"
# Where a clause may start after the first of a line: after a sentence end, or after "(...):" as the architect writes it.
# Also after "review of <commit>:", the opening the architect writes ("Architect review of 820dc13: good to merge ..."); a colon elsewhere
# ("After that one edit: good to merge") is not a boundary, so a conditional is still no verdict (#1196).
_BOUNDARY = re.compile(r"[.!?][ \t]|\)[ \t]?:|\breview of [0-9a-f]{7,40}:[ \t]", re.I)


def _clauses(text: str):
    """Each clause start of a text, with the markdown marks and white space before it skipped. Linear in the text: a line is
    stripped once, and each boundary is a two-character match."""
    for line in text[:TEXT_CAP].split("\n"):
        starts = [0] + [m.end() for m in _BOUNDARY.finditer(line)]
        for a in starts:
            while a < len(line) and line[a] in _MARKS:
                a += 1
            yield line[a:a + 16].lower()


def _starts(text: str, phrase: str) -> bool:
    for c in _clauses(text):
        if c.startswith(phrase) and not c[len(phrase):len(phrase) + 1].isalnum():
            return True
    return False


_WITHDRAWN = re.compile(r"\bwithdr(?:aw|awn|ew|ays?)\b", re.I)
_SIGNED = re.compile(r"\A\s*bot ([A-Za-z0-9][A-Za-z0-9_.-]{0,38})\b", re.I)


def verdict(body) -> str:
    """`not yet`, `good`, or `` (no verdict) for one review text. `Not yet` at a clause start wins; else `Good to merge` at a clause
    start; neither is no verdict (never a yes). A withdrawal is read by latest_by_role: it only counts when no clause-start good is there."""
    text = str(body or "")
    if _starts(text, "not yet"):
        return "not yet"
    return "good" if _starts(text, "good to merge") else ""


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
        withdrawn = not v and bool(_WITHDRAWN.search(body[:TEXT_CAP]))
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


def _can_work() -> set:
    """Handles (lower case) of the bots that would take a message now: `fleet.bot_state`, the one reading /fleet and the Team tab share."""
    out = set()
    try:
        for h in fleet.hosts():
            for b in h["bots"]:
                if fleet.bot_state(b, h["reporting"])["can_work"]:
                    out.add(b["handle"].lower())
    except Exception:       # the fleet view is a convenience here; a failure leaves every owner "not working", never a failed answer
        pass
    return out


def _docs_only(files: list, changed) -> bool:
    """Only when every changed file was read (the forge pages its answer): the count read equals the pull request's `changed_files`."""
    return bool(files) and changed == len(files) and all(f.startswith("docs/") or f.endswith(".md") for f in files)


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
    if p["ci"] == "none" and _docs_only(p["files"], p.get("changed_files")):
        pass            # a docs-only change runs no CI: absence is not a failure
    elif p["ci"] != "success":
        reasons.append(f"CI is {p['ci']}")
    if p["mergeable"] is None:
        reasons.append("mergeable not known yet")
    elif p["mergeable"] is False:
        reasons.append("it conflicts with main" + (f"; {p['owner']} rebases" if p["owner"] else ""))
    if reasons:
        return {"state": "blocked", "reasons": reasons}
    return {"state": "owner merges" if p["owner"] else "ready", "reasons": []}


def _cached(ws_id, now):
    with _lock:
        hit = _cache.get(ws_id)
    return hit[1] if hit and now - hit[0] < CACHE_SECONDS else None


def build(ws, now: float | None = None) -> dict:
    """The answer for workspace `ws`. Raises forge.ForgeError when the forge cannot be asked at all, ValueError when the workspace has
    no Forgejo repository. Served from a cache for CACHE_SECONDS; one build at a time, so a second caller after the cache ran out waits and
    reads the first one's answer."""
    full = workspaces.repository(ws)
    if not full or workspaces.repository_host(ws) != "forgejo":
        raise ValueError("the workspace has no Forgejo repository")
    now = time.monotonic() if now is None else now
    if (hit := _cached(ws["id"], now)) is not None:
        return hit
    with _build_lock:
        if (hit := _cached(ws["id"], time.monotonic() if now is None else now)) is not None:
            return hit
        out = _fetch(ws, full)
    with _lock:
        _cache[ws["id"]] = (now, out)
    return out


def _fetch(ws, full: str) -> dict:
    end = time.monotonic() + DEADLINE
    left = lambda: end - time.monotonic()
    roles = {r["profile"].lower(): [b.lower() for b in r["have"]] for r in workspaces.team(ws)["roles"] if r["profile"].lower() in REVIEWER_PROFILES}
    required = sorted(roles)
    raw = forge.open_pulls(full, PULL_CAP + 1, timeout=min(5, max(left(), 1)))
    working = _can_work()
    down = False
    pulls = []
    for x in raw[:PULL_CAP]:
        if not isinstance(x, dict) or not isinstance(x.get("number"), int):
            continue
        head = str((x.get("head") or {}).get("sha") or "")
        owner = _label(x.get("labels"), "bot:")
        p = {"number": x["number"], "title": str(x.get("title") or "")[:120], "head": head, "owner": owner,
             "owner_can_work": owner.lower() in working, "thread": _label(x.get("labels"), "thread:"),
             "mergeable": x.get("mergeable"), "changed_files": x.get("changed_files"), "updated": x.get("updated_at") or "", "reviews": {}, "files": [], "ci": "unknown"}
        try:
            if down or left() <= 1:
                raise forge.ForgeError("not read: the forge did not answer" if down else "not read: the build ran out of time")
            t = min(5, left())
            p["reviews"] = latest_by_role(forge.pull_reviews(full, x["number"], timeout=t), roles, head)
            p["files"] = [f.get("filename") for f in forge.pull_files(full, x["number"], timeout=min(5, max(left(), 1))) if isinstance(f, dict)
                          and isinstance(f.get("filename"), str)][:FILES_CAP]
            p["ci"] = _ci(full, head) if head else "unknown"
        except forge.ForgeError as e:
            p["error"] = str(e)[:160]
            down = down or "not read" not in p["error"]     # the first forge failure ends the asking: the rest are not read
        p["assessment"] = assess(p, required) if "error" not in p else {"state": "blocked", "reasons": ["the forge could not be read for it"]}
        pulls.append(p)
    return {"repository": full, "required": required, "pulls": pulls, "truncated": len(raw) > PULL_CAP,
            "as_signed": "Reviewers are as their text signs them: the forge has one account for the fleet, so any bot can sign as another.",
            "note": "Advisory. The team agreement wins where it differs from this assessment."}


def clear_cache() -> None:
    with _lock:
        _cache.clear()
