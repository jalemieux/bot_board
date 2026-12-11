"""What a bot's runs use (#1050, unit 4 of docs/model-and-usage.md).

The launcher posts one record per harness invocation to POST /api/me/usage. The board keeps it as the bot's launcher
reported it: a count the harness did not give is None ("not reported"), never zero, and nothing here is a price or a
decision. Only this module and the usage view read `usage_runs` and `usage_days` (tests/test_usage.py reads the source
to see it). The record carries no prompt, no reply and no token."""
from __future__ import annotations

import os
import re
import threading
import time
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
MAX_ROWS = 200      # rows one answer carries; a bot can make a distinct valid model per record, so by=model is unbounded otherwise
UNKNOWN = "unknown"


def _since(value) -> str:
    """The first UTC day to count, as YYYY-MM-DD. None is DEFAULT_SINCE_DAYS ago; anything that is not a date or a UTC time is a 422."""
    if value in (None, ""):
        return _iso(datetime.now(timezone.utc) - timedelta(days=DEFAULT_SINCE_DAYS))[:10]
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if at.tzinfo is not None:
            at = at.astimezone(timezone.utc)
        return at.date().isoformat()
    except (ValueError, OverflowError):
        raise Refused(422, "since is a UTC date such as 2026-12-01") from None


def _add(a, b):
    """Sum two counts where None means "nobody reported": None only when neither side reported."""
    return b if a is None else a if b is None else a + b


def _visible(agent: dict) -> tuple[set, bool]:
    """The workspace ids whose bots `agent` may read, and whether it may read a bot of no workspace (a deleted bot, or one
    registered with none): `workspaces.can_manage` per workspace, so this narrows when management does. A bot reads only itself."""
    from . import workspaces
    ids = {w["id"] for w in (dict(r) for r in db.conn().execute("SELECT * FROM workspaces")) if workspaces.can_manage(w, agent)}
    return ids, workspaces.is_admin(agent)


def rollup(agent: dict, by: str = "bot", since=None) -> dict:
    """What the bots' runs used, summed by `by` (bot, workspace, model or day) from `since` on. A human reads the bots of the workspaces
    it manages (`workspaces.can_manage`); a bot reads only its own rows, whatever `by` says. A count nobody reported stays None,
    never zero, and nothing here is a price: the numbers are what each bot's launcher reported, and the answer says so.
    Every view is made from the same per-bot rows (`base`), so the four add up to the same `total`. Usage decides nothing."""
    if by not in BY:
        raise Refused(422, "by is one of " + ", ".join(BY))
    if agent["kind"] == "human":
        own = None
    elif agent["kind"] in db.UNSCOPED_KINDS or agent["kind"] == "ci":
        raise PermissionError("usage is read by a human, or by a bot for itself")
    else:
        own = agent["handle"].lower()
    since_day = _since(since)
    ws_ids, no_workspace_ok = _visible(agent)

    # the bots in scope: the roster, not only those with a record, so a bot that never reported is named
    roster = {}
    for r in db.conn().execute("SELECT a.handle, a.workspace_id, w.slug, f.harness FROM agents a LEFT JOIN workspaces w ON w.id=a.workspace_id"
                               " LEFT JOIN fleet_bots f ON f.handle=a.handle AND f.deleted=0"
                               " WHERE a.retired_at IS NULL AND a.kind NOT IN ('human','keeper','cron','ci') AND a.interactive=0"):
        h = r["handle"].lower()
        if own and h != own:
            continue
        if own is None and not (r["workspace_id"] in ws_ids or (r["workspace_id"] is None and no_workspace_ok)):
            continue
        roster[h] = {"handle": r["handle"], "workspace": r["slug"] or UNKNOWN, "harness": r["harness"]}

    # base: one row per (bot, day, harness, model) from runs and from folded days; a run's last time is its own, a folded day's is the day
    cols = ", ".join(COUNTS)
    q = ("SELECT handle, day, harness, model, SUM(runs) AS runs, MAX(last) AS last, " + ", ".join(f"SUM({k}) AS {k}" for k in COUNTS) +
         " FROM (SELECT handle, substr(at,1,10) AS day, harness, COALESCE(model,'') AS model, 1 AS runs, at AS last, " + cols +
         " FROM usage_runs UNION ALL SELECT handle, day, harness, model, runs, day AS last, " + cols + " FROM usage_days)"
         " WHERE day>=? GROUP BY handle, day, harness, model")
    base = []
    for r in db.conn().execute(q, (since_day,)):
        h = r["handle"].lower()
        if h not in roster:
            if own or not (no_workspace_ok and _gone(h)):
                continue
            roster[h] = {"handle": r["handle"], "workspace": UNKNOWN, "harness": r["harness"]}      # a deleted bot's history is kept, under unknown
        base.append(dict(r, bot=h))

    def sums(rows):
        out = {"runs": sum(x["runs"] for x in rows)}
        for k in COUNTS:
            v = None
            for x in rows:
                v = _add(v, x[k])
            out[k] = v
        out["reported"] = any(out[k] is not None for k in COUNTS)
        out["last_at"] = max((x["last"] for x in rows), default=None)
        return out

    def group(keyf):
        groups: dict = {}
        for x in base:
            groups.setdefault(keyf(x), []).append(x)
        return groups

    total = sums(base)
    per_bot = {h: sums(rows) for h, rows in group(lambda x: x["bot"]).items()}
    rows = []
    if by == "bot":
        for h, v in per_bot.items():
            rows.append({"key": roster[h]["handle"], **v})
        rows.sort(key=lambda r: (-r["runs"], r["key"]))
    elif by == "workspace":
        for slug, xs in group(lambda x: roster[x["bot"]]["workspace"]).items():
            reporting = {x["bot"] for x in xs if any(x[k] is not None for k in COUNTS)}
            rows.append({"key": slug, **sums(xs), "bots_reporting": len(reporting),
                         "bots_total": sum(1 for b in roster.values() if b["workspace"] == slug)})
        rows.sort(key=lambda r: (-r["runs"], r["key"]))
    elif by == "model":
        for (model, harness), xs in group(lambda x: (x["model"], x["harness"])).items():
            rows.append({"key": model or None, "harness": harness, **sums(xs)})
        rows.sort(key=lambda r: (-r["runs"], r["key"] or "", r["harness"]))
    else:
        for d, xs in group(lambda x: x["day"]).items():
            rows.append({"key": d, **sums(xs)})
        rows.sort(key=lambda r: r["key"])
    silent = [{"handle": b["handle"], "harness": b["harness"], "runs": per_bot.get(h, {}).get("runs", 0)}
              for h, b in sorted(roster.items()) if not per_bot.get(h, {}).get("reported")]
    truncated = len(rows) > MAX_ROWS
    return {"by": by, "since": since_day, "rows": rows[:MAX_ROWS], "truncated": truncated, "total": total, "silent": silent, "reported_by_launchers": True,
            "note": "Counts are what each bot's launcher reported. A count nobody reported is null, not zero. No price is kept. "
                    "A bot's workspace is its current one, so a bot that moved takes its history with it, and a deleted bot's rows are under "
                    f"{UNKNOWN}. A day with no run has no row."}


def _gone(handle: str) -> bool:
    """A handle with usage rows that is no longer a live bot: retired, or never registered here."""
    r = db.conn().execute("SELECT retired_at, kind FROM agents WHERE handle=?", (handle,)).fetchone()
    return r is None or r["retired_at"] is not None


LAST_MODELS_SECONDS = 5         # the Team tab's pages poll the fleet answer: one read of usage_runs serves them all
_last: dict = {}                # database path -> (time, rows): a test that points at a new database never reads the old one's answer
_last_lock = threading.Lock()


def _last_models_query() -> dict:
    rows = db.conn().execute("SELECT handle, model, at, MAX(received_at) FROM usage_runs WHERE model IS NOT NULL AND model <> '' GROUP BY handle")
    return {r["handle"].lower(): (r["model"], r["at"]) for r in rows}


def last_models() -> dict:
    """{handle (lower case): (model, time of the run)} for each bot's latest run whose launcher reported a model (#1135): what the Team tab says a
    bot's "last run" was when the board sets none. One query, kept LAST_MODELS_SECONDS; a bot with no such run is not in it. Read only. It is
    outside the usage routes' scope rules, so its caller gives it to a human reader only (fleet.hosts, `private`)."""
    now = time.monotonic()
    with _last_lock:
        hit = _last.get(db.DB_PATH)
        if hit and now - hit[0] < LAST_MODELS_SECONDS:
            return hit[1]
    try:
        rows = _last_models_query()
    except db.sqlite3.Error:
        rows = {}
    with _last_lock:
        _last[db.DB_PATH] = (now, rows)
    return rows


def clear_last_models() -> None:
    with _last_lock:
        _last.clear()
