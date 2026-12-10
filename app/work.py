"""What each bot is doing and who waits on whom: the read model of the Work tab (#1080, design note docs/work-tab.md).

One answer, `build()`, from what the board already holds: the threads of a workspace's channels and their workers, the mentions in them,
the open asks to a person (`status.blocked()`, the rule the inbox uses) and each bot's activity as its keeper reported it. It stores
nothing, reads no conversation, and sends no message text but a short title (and, to a human, the line of an ask).

What it does not know, and so does not say: that one task waits on another; what a reply said; which commit a review was on. A mention
is a guess at a request ("asked"), since the board has no mark for one.
"""
from __future__ import annotations

import json
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone

from . import db, fleet, registry, status

WORK_DAYS = 30                      # an open thread older than this is counted, not drawn
STUCK_AFTER = 24 * 3600             # a wait this old is "stuck"
ASK_DAYS = 3                        # a mention with no reply is an ask for this long, then plain "mentioned"
TASK_CAP = 12                       # tasks in an answer unless all are asked for
HARD_CAP = 200                      # and the most that "all" returns
TITLE_CHARS = 120
TEXT_CHARS = 200
CACHE_SECONDS = 5                   # the same answer is served this long, so the cost does not grow with the open tabs

_cache: dict = {}
_cache_lock = threading.Lock()


def clean(text, limit: int) -> str:
    """One line of plain text: control and format characters removed, white space folded, cut to `limit`."""
    text = "".join(ch for ch in str(text or "").split("\n", 1)[0] if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    return " ".join(text.split())[:limit]


def _ago(iso: str, now: datetime) -> str:
    try:
        secs = max(0, int((now - datetime.fromisoformat(iso)).total_seconds()))
    except (TypeError, ValueError):
        return ""
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if secs >= size:
            n = secs // size
            return f"{n} {unit}{'s' * (n != 1)}"
    return "less than a minute"


def _age(iso: str, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return 0.0


def build(ws: dict, human: bool, everything: bool = False) -> dict:
    """The Work tab's answer for workspace `ws`. `human`: the reader is a person, who is also given the line of an ask. Served from a
    cache for CACHE_SECONDS, kept apart for a person and for a bot, so a person's answer never reaches a bot."""
    key = (ws["id"], bool(human), bool(everything))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    out = _build(ws, bool(human), bool(everything))
    with _cache_lock:
        _cache[key] = (time.monotonic(), out)
    return out


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _build(ws: dict, human: bool, everything: bool) -> dict:
    c = db.conn()
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=WORK_DAYS)).isoformat(timespec="seconds")
    boards = "SELECT id FROM boards WHERE workspace_id=? AND kind='channel'"
    # the open threads: roots of the workspace's channels, not completed, not hidden; those with a message in the window are drawn
    roots = c.execute(
        "SELECT m.id, m.body, m.meta, m.created_at, b.slug channel, a.handle author,"
        " (SELECT MAX(r.created_at) FROM messages r WHERE r.thread_id=m.id) last_at,"
        " EXISTS(SELECT 1 FROM thread_hidden h WHERE h.thread_id=m.id) hidden"
        " FROM messages m JOIN boards b ON b.id=m.board_id JOIN agents a ON a.id=m.agent_id"
        f" WHERE m.thread_id=m.id AND m.board_id IN ({boards})"
        " AND NOT EXISTS (SELECT 1 FROM thread_completions t WHERE t.thread_id=m.id)"
        " AND EXISTS (SELECT 1 FROM messages r WHERE r.thread_id=m.id AND r.created_at>=?)"
        " ORDER BY last_at DESC", (ws["id"], since)).fetchall()
    older = c.execute(
        "SELECT COUNT(*) FROM messages m WHERE m.thread_id=m.id AND m.board_id IN (" + boards + ")"
        " AND NOT EXISTS (SELECT 1 FROM thread_completions t WHERE t.thread_id=m.id)"
        " AND NOT EXISTS (SELECT 1 FROM thread_hidden h WHERE h.thread_id=m.id)"
        " AND NOT EXISTS (SELECT 1 FROM messages r WHERE r.thread_id=m.id AND r.created_at>=?)", (ws["id"], since)).fetchone()[0]
    hidden = sum(1 for r in roots if r["hidden"])
    roots = [r for r in roots if not r["hidden"]]
    ids = [r["id"] for r in roots]
    workers = db.thread_workers(ids) if ids else {}
    marks = ",".join("?" * len(ids))

    # the bots that are lanes: bots of this workspace, never a person, a keeper, the board or a human's own session
    people = [dict(r) for r in c.execute("SELECT id, handle, kind, workspace_id, interactive FROM agents WHERE retired_at IS NULL")]
    kinds = {a["id"]: a for a in people}
    bots = {a["handle"].lower(): a for a in people
            if a["workspace_id"] == ws["id"] and a["kind"] not in db.UNSCOPED_KINDS and not a["interactive"]}
    profile, role = registry.profiles_of_handles(), registry.roles_of_profiles()      # the roster's one way to say a bot's profile and role

    # what waits on a person: status.blocked() lists every ask on the board, so it is cut to the tasks of this workspace
    open_ids = set(ids)
    person: dict[int, dict[str, dict]] = {}      # task -> person -> the ask
    for w in status.blocked():
        try:
            tid = int(w["href"].rsplit("/", 1)[1])
        except (ValueError, IndexError):
            continue
        if tid in open_ids:
            person.setdefault(tid, {}).setdefault(w["who"], w)

    # who was mentioned in each task, and whether they replied (a line about a stranger's work is no reply)
    mentioned: dict[int, dict[int, tuple[int, str]]] = {}      # task -> mentioned agent -> (last mention, when)
    replied: dict[tuple[int, int], int] = {}
    if ids:
        for r in c.execute(
                "SELECT m.thread_id t, x.agent_id who, MAX(m.id) mid, MAX(m.created_at) at FROM mentions x"
                " JOIN messages m ON m.id=x.message_id JOIN agents au ON au.id=m.agent_id"
                # the board's own lines and a keeper's are never a request; a person's mention is (so this is not UNSCOPED_KINDS, which has "human")
                f" WHERE m.thread_id IN ({marks}) AND m.agent_id<>x.agent_id AND au.kind NOT IN ('cron','keeper')"
                " GROUP BY m.thread_id, x.agent_id", ids):
            mentioned.setdefault(r["t"], {})[r["who"]] = (r["mid"], r["at"])
        for r in c.execute(
                f"SELECT thread_id t, agent_id who, MAX(id) mid FROM messages WHERE thread_id IN ({marks})"
                " AND (meta IS NULL OR meta NOT LIKE '%\"stranger\"%') GROUP BY thread_id, agent_id", ids):
            replied[(r["t"], r["who"])] = r["mid"]

    tasks, relations, waits, held = [], [], [], {}
    for r in roots:
        tid, owner = r["id"], workers.get(r["id"])
        meta = _meta(r["meta"])
        opened = meta.get("opened_from") if isinstance(meta.get("opened_from"), int) and not isinstance(meta.get("opened_from"), bool) else None
        mine, rel = [], []
        if owner:
            rel.append({"task": tid, "bot": owner, "relation": "owns", "words": "owns it", "since": r["created_at"]})
            held.setdefault(owner.lower(), []).append(tid)
        for who, (mid, at) in mentioned.get(tid, {}).items():
            agent = kinds.get(who)
            if agent is None or agent["kind"] in db.UNSCOPED_KINDS or agent["handle"].lower() == (owner or "").lower():
                continue
            if replied.get((tid, who), 0) > mid:
                rel.append({"task": tid, "bot": agent["handle"], "relation": "answered", "words": "replied", "since": at})
            elif _age(at, now) <= ASK_DAYS * 86400:
                rel.append({"task": tid, "bot": agent["handle"], "relation": "asked", "since": at,
                            "words": f"asked {_ago(at, now)} ago, no reply yet"})
                if owner:      # on a thread nobody holds, a mention is the call to pick it up, not a wait
                    mine.append({"task": tid, "who": agent["handle"], "kind": "bot", "since": at, "why": "mention",
                                 "stuck": _age(at, now) > STUCK_AFTER})
            else:
                rel.append({"task": tid, "bot": agent["handle"], "relation": "mentioned", "since": at, "words": "mentioned, no reply"})
        for who, w in person.get(tid, {}).items():
            row = {"task": tid, "who": who, "kind": "human", "since": w["at"], "why": "needs",
                   "stuck": _age(w["at"], now) > STUCK_AFTER, "by": w["from"]}
            if human:
                row["text"] = clean(w["text"], TEXT_CHARS)
            mine.append(row)
        oldest = min((m["since"] for m in mine), default=None)
        state = "blocked" if mine else "active" if owner else "queued"
        tasks.append({
            "id": tid, "title": clean(r["body"], TITLE_CHARS), "channel": r["channel"], "url": f"/t/{tid}", "owner": owner,
            "state": state, "since": r["created_at"], "last_at": r["last_at"], "opened_from": opened,
            "stuck": bool(oldest and _age(oldest, now) > STUCK_AFTER),
            "state_words": _task_words(state, owner, mine, now)})
        relations += rel
        waits += mine

    # the counts are over every open task; the answer carries the newest TASK_CAP of them
    waiting_you = {w["task"] for w in waits if w["kind"] == "human"}
    waiting_bot = {w["task"] for w in waits if w["kind"] == "bot"} - waiting_you
    counts_tasks = {"waiting_on_you": len(waiting_you), "blocked_on_a_bot": len(waiting_bot),
                    "active": sum(1 for t in tasks if t["state"] == "active"),
                    "queued": sum(1 for t in tasks if t["state"] == "queued")}
    blocked_ids = {w["task"] for w in waits}
    awaited: dict[str, int] = {}
    for w in waits:
        awaited[w["who"].lower()] = awaited.get(w["who"].lower(), 0) + 1
    machines = fleet.machines()
    lanes = []
    for low, a in sorted(bots.items()):
        activity = (machines.get(low) or (None, None))[1]
        mine_t = held.get(low, [])
        n_wait = awaited.get(low, 0)
        if activity is None:
            state, words = "not_reported", "has not reported in a few minutes"
        elif activity not in ("working", "idle"):
            state, words = "stopped", activity
        elif mine_t:
            state = "blocked" if all(t in blocked_ids for t in mine_t) else "busy"
            words = f"holds {len(mine_t)} task{'s' * (len(mine_t) != 1)}" + (", all waiting" if state == "blocked" else "")
        elif activity == "working":
            state, words = "busy", "working, task not known"
        else:
            state, words = "idle", "idle" + (f", {n_wait} task{'s' * (n_wait != 1)} wait{'s' * (n_wait == 1)} on it" if n_wait else "")
        lanes.append({"handle": a["handle"], "profile": profile.get(low, ""), "role": role.get((profile.get(low) or "").lower(), ""), "state": state, "state_words": words, "activity": activity,
                      "task_known": bool(mine_t) or activity != "working", "tasks": mine_t, "awaited": n_wait, "since": None})
    counts_bots = {k: sum(1 for b in lanes if b["state"] == k) for k in ("busy", "blocked", "idle", "stopped", "not_reported")}

    limit = HARD_CAP if everything else TASK_CAP
    shown = tasks[:limit]
    keep = {t["id"] for t in shown}
    return {"workspace": ws["slug"], "generated_at": now.isoformat(timespec="seconds"), "bots": lanes, "tasks": shown,
            "relations": [r for r in relations if r["task"] in keep], "waits_on": [w for w in waits if w["task"] in keep],
            "counts": {"bots": counts_bots, "tasks": counts_tasks},
            "capped": {"shown": len(shown), "total_open": len(tasks), "older": older, "hidden": hidden}}


def _meta(raw) -> dict:
    try:
        m = json.loads(raw or "{}")
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


def _task_words(state: str, owner, waits: list, now: datetime) -> str:
    if state == "queued":
        return "queued: nobody is working it"
    if state == "active":
        return f"active: @{owner} is working it"
    w = min(waits, key=lambda x: x["since"])
    if w["kind"] == "human":
        return f"blocked: waits on @{w['who']} for {_ago(w['since'], now)}"
    return f"blocked: asked @{w['who']} {_ago(w['since'], now)} ago, no reply yet"
