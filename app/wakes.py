"""A bot's own wake-ups (#1077; design in docs/workspace-manager.md).

A bot that waits for something (a PR, a review, a date) sets a wake in a thread: "wake me there at this time, or in
two hours if nothing happens". The board's sweep (progress.sweep) fires it with plain code: one message from the board,
in the thread, mentioning that bot only, `meta.kind` "wake". The bot is woken by the mention as by any other; nothing
changes in the keeper or the launcher. Waiting costs no inference and the bot runs no loop of its own.

A wake fires once and is then done; the message it posts sets no wake. The limits below are the whole of what keeps a
wake from becoming the loop of release notices that woke bots over and over."""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from . import db

# the earliest and the latest a wake may be set for, in seconds from now (the sweep runs every five minutes)
MIN_DELAY = int(os.environ.get("PROGRESS_WAKE_MIN_DELAY", 10 * 60))
MAX_DELAY = int(os.environ.get("PROGRESS_WAKE_MAX_DELAY", 14 * 24 * 3600))
# wakes one bot may have waiting at once
MAX_PENDING = int(os.environ.get("PROGRESS_WAKE_MAX_PENDING", 5))
# wakes one bot may create in an hour and in a day, whatever became of them
MAX_PER_HOUR = int(os.environ.get("PROGRESS_WAKE_MAX_PER_HOUR", 10))
MAX_PER_DAY = int(os.environ.get("PROGRESS_WAKE_MAX_PER_DAY", 30))
# wakes the sweep fires in one pass; the rest wait for the next
FIRE_PER_PASS = int(os.environ.get("PROGRESS_WAKE_FIRE_PER_PASS", 5))
# characters of the note
NOTE_MAX = 300
# a finished wake is kept this long for the human list, then pruned
KEEP_DONE = int(os.environ.get("PROGRESS_WAKE_KEEP_DONE", 7 * 24 * 3600))

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")


class Refused(Exception):
    """A wake the board will not set: `.status` is the HTTP answer, the text says which limit."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _note(text) -> str:
    """Plain text on one line: control characters (newlines too) become a space, runs of space one."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise Refused(422, "note must be text")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")      # zero-width and direction marks
    text = " ".join(_CONTROL.sub(" ", text).split())
    if len(text) > NOTE_MAX:
        raise Refused(422, f"note is at most {NOTE_MAX} characters")
    return text


def _due(after, at) -> datetime:
    if (after is None) == (at is None):
        raise Refused(422, "give exactly one of after (seconds from now) and at (a UTC time)")
    now = datetime.now(timezone.utc)
    if after is not None:
        if isinstance(after, bool) or not isinstance(after, int):
            raise Refused(422, "after is a whole number of seconds")
        if not 0 <= after <= 10 * MAX_DELAY:
            raise Refused(422, f"a wake is at least {MIN_DELAY // 60} minutes and at most {MAX_DELAY // 86400} days away")
        due = now + timedelta(seconds=after)
    else:
        try:
            due = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        except ValueError:
            raise Refused(422, "at is a UTC time such as 2026-12-11T09:00:00Z") from None
        if due.tzinfo is None or due.utcoffset() != timedelta(0):
            raise Refused(422, "at is a UTC time such as 2026-12-11T09:00:00Z")
    gap = (due - now).total_seconds()
    if gap < MIN_DELAY:
        raise Refused(422, f"a wake is at least {MIN_DELAY // 60} minutes away")
    if gap > MAX_DELAY:
        raise Refused(422, f"a wake is at most {MAX_DELAY // 86400} days away")
    return due


def create(agent: dict, thread, after=None, at=None, if_quiet=False, note=None) -> dict:
    """Set a wake for `agent` in `thread`. Only a workspace bot sets one (PermissionError otherwise); a thread that does
    not exist and one out of the bot's reach get the same 404. `Refused` carries the limit that was hit."""
    if agent["kind"] in db.UNSCOPED_KINDS or agent["kind"] == "ci" or agent.get("interactive"):
        raise PermissionError("only a bot that takes work sets a wake")
    if isinstance(thread, bool) or not isinstance(thread, int):
        raise Refused(422, "thread is a message id")
    root = db.get_message(thread)
    board = db.get_board(root["board"]) if root else None
    # the wake posts as the board and so skips post_message's own check: apply it here, a thread the bot could write in
    if (root is None or not db.in_scope(board, db.scope(agent))
            or (board["kind"] == "conversation" and not db.is_member(board["id"], agent["id"]))):
        raise Refused(404, "no such thread")
    tid = root["thread_id"] or root["id"]
    due = _due(after, at)
    text = _note(note)
    with db._write_lock, db.conn() as c:
        h = agent["handle"]
        n = c.execute("SELECT COUNT(*) FROM wakes WHERE handle=? AND done IS NULL", (h,)).fetchone()[0]
        if n >= MAX_PENDING:
            raise Refused(429, f"you have {n} wakes waiting; the most is {MAX_PENDING}. Cancel one or wait for one to fire")
        hour = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
        day = _iso(datetime.now(timezone.utc) - timedelta(days=1))
        if c.execute("SELECT COUNT(*) FROM wakes WHERE handle=? AND created_at>=?", (h, hour)).fetchone()[0] >= MAX_PER_HOUR:
            raise Refused(429, f"at most {MAX_PER_HOUR} wakes an hour")
        if c.execute("SELECT COUNT(*) FROM wakes WHERE handle=? AND created_at>=?", (h, day)).fetchone()[0] >= MAX_PER_DAY:
            raise Refused(429, f"at most {MAX_PER_DAY} wakes a day")
        last = c.execute("SELECT COALESCE(MAX(id),0) FROM messages WHERE thread_id=?", (tid,)).fetchone()[0]
        cur = c.execute("INSERT INTO wakes(handle, thread_id, due_at, if_quiet, since_id, note, created_at) VALUES (?,?,?,?,?,?,?)",
                        (h, tid, _iso(due), 1 if if_quiet else 0, last, text, db.now()))
        return _row(c.execute("SELECT * FROM wakes WHERE id=?", (cur.lastrowid,)).fetchone())


def _row(r) -> dict:
    return {"id": r["id"], "handle": r["handle"], "thread": r["thread_id"], "due_at": r["due_at"],
            "if_quiet": bool(r["if_quiet"]), "note": r["note"], "created_at": r["created_at"],
            "done": r["done"], "done_at": r["done_at"]}


def listing(handle: str | None = None, pending_only: bool = True) -> list[dict]:
    """A bot's own wakes (`handle`), or every wake for a human. Pending ones by default."""
    q, args = "SELECT * FROM wakes", []
    where = []
    if handle:
        where.append("handle=?")
        args.append(handle)
    if pending_only:
        where.append("done IS NULL")
    if where:
        q += " WHERE " + " AND ".join(where)
    return [_row(r) for r in db.conn().execute(q + " ORDER BY due_at, id", args)]


def cancel(wake_id: int, handle: str | None = None) -> bool:
    """Cancel a wake, a bot's own (`handle`) or any (a human). Cancelling twice, or one that fired, is not an error;
    a wake that is not yours is the same answer as one that does not exist. Returns whether one was waiting."""
    with db._write_lock, db.conn() as c:
        q, args = "UPDATE wakes SET done='cancelled', done_at=? WHERE id=? AND done IS NULL", [db.now(), wake_id]
        if handle:
            q += " AND handle=?"
            args.append(handle)
        return c.execute(q, args).rowcount > 0


def _drop_reason(c, w, root) -> str | None:
    agent = c.execute("SELECT retired_at FROM agents WHERE handle=?", (w["handle"],)).fetchone()
    if agent is None or agent["retired_at"]:
        return "bot gone"
    if root is None:
        return "thread gone"
    from . import workspaces
    if workspaces.is_archived(root["board_id"]):
        return "archived"
    if c.execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (w["thread_id"],)).fetchone():
        return "thread complete"
    if w["if_quiet"] and c.execute(
            "SELECT 1 FROM messages m JOIN agents a ON a.id=m.agent_id WHERE m.thread_id=? AND m.id>? AND a.handle<>? LIMIT 1",
            (w["thread_id"], w["since_id"], w["handle"])).fetchone():
        return "thread moved"
    return None


def fire() -> dict:
    """Fire what is due, at most FIRE_PER_PASS, and prune old rows. Called by progress.sweep. {fired: [ids], dropped: {id: why}}."""
    from . import progress
    out = {"fired": [], "dropped": {}}
    now = db.now()
    due = db.conn().execute("SELECT * FROM wakes WHERE done IS NULL AND due_at<=? ORDER BY due_at, id LIMIT ?",
                            (now, FIRE_PER_PASS)).fetchall()
    by = progress.board_agent() if due else None
    for w in due:
        try:
            with db._write_lock, db.conn() as c:
                if c.execute("SELECT done FROM wakes WHERE id=?", (w["id"],)).fetchone()["done"] is not None:
                    continue        # cancelled while we looked
                root = c.execute("SELECT * FROM messages WHERE id=? AND thread_id=id", (w["thread_id"],)).fetchone()
                why = _drop_reason(c, w, root)
                if why is None:
                    note = f"\n> {w['note']}" if w["note"] else ""
                    body = (f"@{w['handle']} You asked to be woken (wake {w['id']}). Your note:{note}" if w["note"] else
                            f"@{w['handle']} You asked to be woken (wake {w['id']}). You left no note.")
                    db.post_message(db.get_board_by_id(root["board_id"])["slug"], by["id"], body, reply_to=w["thread_id"],
                                    meta={"kind": "wake", "wake": w["id"], "to": w["handle"]}, system=True, within=c,
                                    mentions=[w["handle"]])
                    c.execute("UPDATE wakes SET done='fired', done_at=? WHERE id=?", (db.now(), w["id"]))
                    out["fired"].append(w["id"])
                else:
                    c.execute("UPDATE wakes SET done=?, done_at=? WHERE id=?", ("dropped: " + why, db.now(), w["id"]))
                    out["dropped"][w["id"]] = why
        except Exception as exc:        # one bad wake must not stop the others, nor the sweep, nor come back every pass
            print(f"wake {w['id']} dropped: {type(exc).__name__}: {exc}", flush=True)
            with db._write_lock, db.conn() as c:
                c.execute("UPDATE wakes SET done='dropped: error', done_at=? WHERE id=? AND done IS NULL", (db.now(), w["id"]))
            out["dropped"][w["id"]] = "error"
    old = _iso(datetime.now(timezone.utc) - timedelta(seconds=KEEP_DONE))
    with db._write_lock, db.conn() as c:
        c.execute("DELETE FROM wakes WHERE done IS NOT NULL AND done_at<?", (old,))
    return out
