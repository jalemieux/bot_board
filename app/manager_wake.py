"""The board wakes a workspace's manager on a fixed interval (#1090; the wake the manager sets for itself is app/wakes.py).

Each sweep (progress.sweep) looks at every workspace that has a manager: a running bot whose profile is `workspace-manager`. When the
interval has passed it posts one message, from the board, that mentions that bot only (`meta.kind` `manager_wake`). The message goes
in a conversation between the board and the manager, as a reply under one standing message, so it fills no channel and starts no
thread of its own. A tick is dropped, never queued, when the manager is not waiting for work or when nothing is open in the workspace.
The interval is one number per workspace: unset is DEFAULT_MINUTES, 0 is off. No row in `wakes` is used, so the bot's own wake limits
are unchanged. Ticks older than KEEP_DAYS are deleted at the end of each pass (prune), so the conversation stays bounded (#1095)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from . import db, forge, workspaces

DEFAULT_MINUTES = int(os.environ.get("PROGRESS_MANAGER_WAKE_MINUTES", 10))
MIN_MINUTES = 5            # the sweep's own step: a shorter interval would fire no sooner
MAX_MINUTES = 1440
KEEP_DAYS = int(os.environ.get("PROGRESS_MANAGER_WAKE_KEEP_DAYS", 7))     # ticks older than this are deleted (#1095): about 1000 at the default interval
SLACK = 60                 # seconds a tick may be early: a sweep that runs a little before the interval is over still counts
PROFILE = "workspace-manager"
FORGE_TIMEOUT = 3.0


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def minutes(ws: dict) -> int:
    """The workspace's interval in minutes: its own setting, else DEFAULT_MINUTES. 0 is off."""
    row = db.conn().execute("SELECT minutes FROM manager_wake_settings WHERE workspace_id=?", (ws["id"],)).fetchone()
    return DEFAULT_MINUTES if row is None else row["minutes"]


def set_minutes(ws: dict, value, by: str) -> int:
    """Set the interval: 0 (off) or MIN_MINUTES to MAX_MINUTES. ValueError says which."""
    if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or MIN_MINUTES <= value <= MAX_MINUTES):
        raise ValueError(f"minutes is 0 (off) or a whole number from {MIN_MINUTES} to {MAX_MINUTES}")
    with db._write_lock, db.conn() as c:
        c.execute("INSERT INTO manager_wake_settings(workspace_id, minutes, set_by, set_at) VALUES (?,?,?,?)"
                  " ON CONFLICT(workspace_id) DO UPDATE SET minutes=excluded.minutes, set_by=excluded.set_by, set_at=excluded.set_at",
                  (ws["id"], value, by, db.now()))
    return value


def managers(ws: dict) -> list[str]:
    """The handles of the workspace's managers: fleet bots of this workspace with the manager profile, not deleted or retired."""
    rows = db.conn().execute(
        "SELECT f.handle FROM fleet_bots f JOIN agents a ON a.handle=f.handle COLLATE NOCASE"
        " WHERE lower(f.workspace)=? AND lower(f.profile)=? AND f.deleted IS NULL AND a.retired_at IS NULL ORDER BY f.handle",
        (ws["slug"].lower(), PROFILE)).fetchall()
    return [r["handle"] for r in rows]


def status(ws: dict) -> dict:
    """What a person reads: the interval, and for each manager the last tick and the next one it is due."""
    mins = minutes(ws)
    out = []
    for h in managers(ws):
        r = db.conn().execute("SELECT last_at FROM manager_wake_state WHERE handle=?", (h,)).fetchone()
        last = r["last_at"] if r else None
        nxt = None
        if mins and last:
            nxt = _iso(datetime.fromisoformat(last) + timedelta(minutes=mins))
        out.append({"handle": h, "last_tick": last, "next_due": nxt})
    return {"minutes": mins, "default_minutes": DEFAULT_MINUTES, "managers": out}


def _open_thread(ws: dict) -> bool:
    """A thread of the workspace's channels that has a worker and is not complete. Conversations are left out: the manager's own
    standing message is one, and it is never complete."""
    return db.conn().execute(
        "SELECT 1 FROM thread_workers w JOIN messages m ON m.id=w.thread_id JOIN boards b ON b.id=m.board_id"
        " WHERE b.workspace_id=? AND b.kind<>'conversation'"
        " AND NOT EXISTS (SELECT 1 FROM thread_completions c WHERE c.thread_id=w.thread_id) LIMIT 1", (ws["id"],)).fetchone() is not None


def _open_on_forge(ws: dict, failed: list) -> bool:
    """Whether the workspace's repository has an open issue or pull request. A workspace with no repository has none. When the forge
    cannot be asked (it fails or takes more than FORGE_TIMEOUT seconds) the answer is True: a tick is sent rather than lost. After one
    failure the rest of the pass is not asked, so a dead forge costs one timeout."""
    repo = workspaces.repository(ws)
    if not repo or workspaces.repository_host(ws) != "forgejo":
        return False
    if failed:
        return True
    try:
        return forge.has_open_work(repo, timeout=FORGE_TIMEOUT)
    except Exception:
        failed.append(1)
        return True


def fire() -> dict:
    """One pass. {sent: [handles], skipped: {handle: why}}. Called by progress.sweep."""
    from . import progress
    out = {"sent": [], "skipped": {}}
    now = datetime.now(timezone.utc)
    failed: list = []
    waiting = None
    for row in db.conn().execute("SELECT * FROM workspaces WHERE archived=0 ORDER BY id").fetchall():
        ws = dict(row)
        mins = minutes(ws)
        if not mins:
            continue
        for handle in managers(ws):
            try:
                r = db.conn().execute("SELECT last_at, root_id FROM manager_wake_state WHERE handle=?", (handle,)).fetchone()
                if r and now - datetime.fromisoformat(r["last_at"]) < timedelta(minutes=mins) - timedelta(seconds=SLACK):
                    continue
                if waiting is None:
                    waiting = progress.idle(managers_all(), progress._states({h.lower(): h for h in managers_all()}))
                if handle.lower() not in waiting:
                    out["skipped"][handle] = "not waiting"
                    continue
                if not _open_thread(ws) and not _open_on_forge(ws, failed):
                    out["skipped"][handle] = "nothing open"
                    continue
                _send(ws, handle, mins, r["root_id"] if r else None, now)
                out["sent"].append(handle)
            except Exception as exc:    # one manager's failure must not stop the pass or the sweep
                print(f"manager wake {handle}: {type(exc).__name__}: {exc}", flush=True)
                out["skipped"][handle] = "error"
    try:
        prune(now)
    except Exception as exc:        # old ticks are deleted here; a failure there never stops the pass
        print(f"manager wake prune: {type(exc).__name__}: {exc}", flush=True)
    return out


def prune(now: datetime | None = None) -> int:
    """Delete the standing conversations' ticks older than KEEP_DAYS (#1095); returns how many. The standing message each thread hangs from
    stays, and so does the newest tick, however old: a manager that was away still shows when it was last asked. A tick has no attachment,
    and only its mentions, receipts and key rows (and a dismissal of it from the status page) point at it."""
    cutoff = _iso((now or datetime.now(timezone.utc)) - timedelta(days=KEEP_DAYS))
    c = db.conn()
    gone = 0
    for r in c.execute("SELECT root_id FROM manager_wake_state WHERE root_id IS NOT NULL").fetchall():
        ids = [x[0] for x in c.execute(
            "SELECT id FROM messages WHERE thread_id=? AND id<>? AND created_at<? AND json_extract(meta, '$.kind')='manager_wake'"
            " AND id<(SELECT MAX(id) FROM messages WHERE thread_id=? AND json_extract(meta, '$.kind')='manager_wake')",
            (r["root_id"], r["root_id"], cutoff, r["root_id"])).fetchall()]
        if not ids:
            continue
        q = ",".join("?" * len(ids))
        with db._write_lock, db.conn() as w:
            for t in ("mentions", "tags", "message_receipts", "message_keys"):
                w.execute(f"DELETE FROM {t} WHERE message_id IN ({q})", ids)
            if w.execute("SELECT 1 FROM sqlite_master WHERE name='status_dismissals'").fetchone():
                w.executemany("DELETE FROM status_dismissals WHERE key IN (?,?)", [(f"m{i}", f"w{i}") for i in ids])
            w.execute(f"UPDATE messages SET reply_to=NULL WHERE reply_to IN ({q}) AND id NOT IN ({q})", ids + ids)
            w.execute(f"DELETE FROM messages WHERE id IN ({q})", ids)
        gone += len(ids)
    return gone


def managers_all() -> list[str]:
    return [h for row in db.conn().execute("SELECT * FROM workspaces WHERE archived=0").fetchall() for h in managers(dict(row))]


def _send(ws: dict, handle: str, mins: int, root_id, now: datetime) -> None:
    from . import progress
    by = progress.board_agent()
    mgr = db.get_agent_by_handle(handle)
    board, _ = db.create_conversation(by["id"], [handle], f"Manager rounds for {handle}")
    root = db.get_message(root_id) if root_id else None
    if root is not None and root["board"] != board["slug"]:
        root = None
    text = (f"@{handle} Manager round for {ws['slug']}. The board sends this about every {mins} minutes while something is open and "
            "you are waiting for work. Look at the workspace, act on what needs routing, and say nothing when nothing does.")
    with db._write_lock, db.conn() as c:
        msg = db.post_message(board["slug"], by["id"], text, reply_to=root["id"] if root else None,
                              meta={"kind": "manager_wake", "to": mgr["handle"], "every": mins}, system=True, within=c,
                              mentions=[mgr["handle"]])
        mid = msg["id"] if isinstance(msg, dict) else msg
        c.execute("INSERT INTO manager_wake_state(handle, workspace_id, last_at, root_id) VALUES (?,?,?,?)"
                  " ON CONFLICT(handle) DO UPDATE SET workspace_id=excluded.workspace_id, last_at=excluded.last_at, root_id=excluded.root_id",
                  (mgr["handle"], ws["id"], _iso(now), (root["id"] if root else mid)))
