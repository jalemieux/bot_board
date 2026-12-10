"""What a bot's runs use (#1050, unit 4 of docs/model-and-usage.md).

The launcher posts one record per harness invocation to POST /api/me/usage. The board keeps it as the bot's launcher
reported it: a count the harness did not give is None ("not reported"), never zero, and nothing here is a price or a
decision. Only this module and the usage view read `usage_runs` and `usage_days` (tests/test_usage.py reads the source
to see it). The record carries no prompt, no reply and no token."""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from . import db
from .fleet import HARNESSES, MODEL_RE

OUTCOMES = ("ok", "retry", "limited", "capacity", "logged_out", "session_lost", "context_overflow", "bad_invocation",
            "exhausted", "unknown")
COUNTS = ("input", "output", "cache_read", "cache_creation", "reasoning")
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
MAX_COUNT = 10 ** 10            # tokens in one run
MAX_PER_HOUR = int(os.environ.get("USAGE_MAX_PER_HOUR", 120))
MAX_PER_DAY = int(os.environ.get("USAGE_MAX_PER_DAY", 1000))
KEEP_DAYS = int(os.environ.get("USAGE_KEEP_DAYS", 90))
# the bot's own `at` may be this far before the board's receive time (a spooled record is sent at a later run) or after it
AT_BEFORE = timedelta(days=7)
AT_AFTER = timedelta(minutes=5)


class Refused(Exception):
    """A record the board will not keep: `.status` is the HTTP answer, the text says why."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _count(name: str, v):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        raise Refused(422, f"{name} is a whole, finite number")
    if v < 0 or v > MAX_COUNT:
        raise Refused(422, f"{name} is between 0 and {MAX_COUNT}")
    return int(v)


def _at(v, received: datetime) -> str:
    """The bot's time for the run, clamped to a window around the board's receive time. A value that is not a time is the receive time."""
    try:
        at = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if at.tzinfo is None:
            raise ValueError
    except ValueError:
        return _iso(received)
    return _iso(min(max(at, received - AT_BEFORE), received + AT_AFTER))


def record(agent: dict, body: dict) -> bool:
    """Keep one run's usage for `agent`. True when kept, False when this (bot, run_id) was already kept. Only a bot of a
    workspace posts (PermissionError otherwise), and only for itself: the handle is the caller's. `Refused` carries the 422 or 429."""
    if agent["kind"] in db.UNSCOPED_KINDS or agent["kind"] == "ci" or agent.get("interactive"):
        raise PermissionError("only a bot that runs a harness reports its usage")
    run_id = body.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise Refused(422, "run_id is 1 to 64 letters, digits and . _ : -")
    if body.get("harness") not in HARNESSES:
        raise Refused(422, "harness is one of " + ", ".join(HARNESSES))
    outcome = body.get("outcome")
    if outcome is not None and outcome not in OUTCOMES:
        raise Refused(422, "outcome is one of " + ", ".join(OUTCOMES))
    model = body.get("model")
    if model is not None and not (isinstance(model, str) and MODEL_RE.fullmatch(model)):
        raise Refused(422, "model is a name of letters, digits and . _ : / @ + -, up to 100")
    counts = {k: _count(k, body.get(k)) for k in COUNTS}
    received = datetime.now(timezone.utc)
    h = agent["handle"]
    with db._write_lock, db.conn() as c:
        if c.execute("SELECT 1 FROM usage_runs WHERE handle=? AND run_id=?", (h, run_id)).fetchone():
            return False            # a repeat is harmless and costs the bot nothing against its caps
        for span, cap, what in ((timedelta(hours=1), MAX_PER_HOUR, "an hour"), (timedelta(days=1), MAX_PER_DAY, "a day")):
            if c.execute("SELECT COUNT(*) FROM usage_runs WHERE handle=? AND received_at>=?", (h, _iso(received - span))).fetchone()[0] >= cap:
                raise Refused(429, f"at most {cap} usage records {what}")
        c.execute("INSERT INTO usage_runs(handle, run_id, harness, model, outcome, input, output, cache_read, cache_creation,"
                  " reasoning, at, received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (h, run_id, body["harness"], model, outcome, *(counts[k] for k in COUNTS), _at(body.get("at"), received), _iso(received)))
    return True


def prune() -> int:
    """Fold the records older than KEEP_DAYS into usage_days (one row per bot, day, harness and model: the sums, UTC days),
    then delete them. A sum over runs that reported nothing stays None. Returns the number of records folded."""
    cut = _iso(datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS))
    if db.conn().execute("SELECT 1 FROM usage_runs WHERE received_at<? LIMIT 1", (cut,)).fetchone() is None:
        return 0                # nothing old: the sweep writes nothing, as it does every five minutes
    sums = ", ".join(f"SUM({k}) AS {k}" for k in COUNTS)
    with db._write_lock, db.conn() as c:
        rows = c.execute(f"SELECT handle, substr(at,1,10) AS day, harness, COALESCE(model,'') AS model, COUNT(*) AS runs, {sums}"
                         " FROM usage_runs WHERE received_at<? GROUP BY 1,2,3,4", (cut,)).fetchall()
        for r in rows:
            adds = ", ".join(f"{k}=CASE WHEN usage_days.{k} IS NULL THEN excluded.{k} WHEN excluded.{k} IS NULL THEN usage_days.{k}"
                             f" ELSE usage_days.{k}+excluded.{k} END" for k in COUNTS)
            c.execute(f"INSERT INTO usage_days(handle, day, harness, model, runs, {', '.join(COUNTS)}) VALUES (?,?,?,?,?,?,?,?,?,?)"
                      f" ON CONFLICT(handle, day, harness, model) DO UPDATE SET runs=usage_days.runs+excluded.runs, {adds}",
                      (r["handle"], r["day"], r["harness"], r["model"], r["runs"], *(r[k] for k in COUNTS)))
        return c.execute("DELETE FROM usage_runs WHERE received_at<?", (cut,)).rowcount


BY = ("bot", "workspace", "model", "day")
DEFAULT_SINCE_DAYS = 30


def _since(value) -> str:
    """The first UTC day to count, as YYYY-MM-DD. None is DEFAULT_SINCE_DAYS ago; anything that is not a date or a UTC time is a 422."""
    if value in (None, ""):
        return _iso(datetime.now(timezone.utc) - timedelta(days=DEFAULT_SINCE_DAYS))[:10]
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise Refused(422, "since is a UTC date such as 2026-12-01") from None
    if at.tzinfo is not None:
        at = at.astimezone(timezone.utc)
    return at.date().isoformat()


def rollup(agent: dict, by: str = "bot", since=None) -> dict:
    """What the bots' runs used, summed by `by` (bot, workspace, model or day) from `since` on. A human reads every bot (any human
    manages every workspace); a bot reads only its own rows, whatever `by` says. A count nobody reported stays None, never zero,
    and nothing here is a price: the numbers are what each bot's launcher reported, and the answer says so. Usage decides nothing."""
    if by not in BY:
        raise Refused(422, "by is one of " + ", ".join(BY))
    if agent["kind"] == "human":
        own = None
    elif agent["kind"] in db.UNSCOPED_KINDS or agent["kind"] == "ci":
        raise PermissionError("usage is read by a human, or by a bot for itself")
    else:
        own = agent["handle"]
    day = _since(since)
    key = {"bot": "u.handle", "model": "COALESCE(u.model,'')", "day": "u.day",
           "workspace": "COALESCE(w.slug,'')"}[by]
    sums = ", ".join(f"SUM(u.{k}) AS {k}" for k in COUNTS)
    # runs and days are the same row shape: a run is one record, a day carries its own count
    rows = ("SELECT handle, substr(at,1,10) AS day, COALESCE(model,'') AS model, 1 AS runs, " + ", ".join(COUNTS) +
            " FROM usage_runs UNION ALL SELECT handle, day, model, runs, " + ", ".join(COUNTS) + " FROM usage_days")
    q = (f"SELECT {key} AS key, SUM(u.runs) AS runs, {sums} FROM ({rows}) u LEFT JOIN agents a ON a.handle=u.handle"
         " LEFT JOIN workspaces w ON w.id=a.workspace_id WHERE u.day>=?")
    args: list = [day]
    if own:
        q += " AND u.handle=?"
        args.append(own)
    q += " GROUP BY 1 ORDER BY 1" if by in ("day", "model", "workspace") else " GROUP BY 1 ORDER BY runs DESC, 1"
    out = [dict(r) for r in db.conn().execute(q, args)]
    for r in out:
        r["key"] = r["key"] or None        # no model or no workspace (a retired bot) is null, not an empty name
    return {"by": by, "since": day, "rows": out, "reported_by_launchers": True,
            "note": "Counts are what each bot's launcher reported. A count nobody reported is null, not zero. No price is kept."}
