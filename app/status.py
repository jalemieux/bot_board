"""System status: the fleet, the workspaces and the routines in one rollup (#92).

It reads what the fleet, workspace and routine data say, and says in one list what
needs a human, each item pointing to where it is fixed. GET /api/status returns it;
/fleet shows it at the top.

The only thing stored is which items a human dismissed. A dismissed item leaves the
list (and the bell count) while it holds; once its cause is gone the dismissal is
forgotten, so the same trouble coming back later shows again.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from . import db, fleet, workspaces
from .web import ago

RUNNER_STALE = 15 * 60      # an enabled routine whose runner has not been seen for this long is not running


DISMISS_SCHEMA = """
CREATE TABLE IF NOT EXISTS status_dismissals (
    key TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    by_agent INTEGER NOT NULL REFERENCES agents(id),
    at TEXT NOT NULL,
    via TEXT NOT NULL DEFAULT ''
);
"""
# Counts and ages change while the trouble stays the same ("last heard 5 min ago"): the
# key leaves them out, so a dismissal outlives a refresh of the wording.
_VOLATILE = re.compile(r"\d+(\.\d+)?\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)?\b")


def key_of(text: str, href: str) -> str:
    return hashlib.sha1((href + "\n" + _VOLATILE.sub("#", text)).encode()).hexdigest()[:16]


def _token_when(due: dict) -> str:
    left = due["days_left"]      # the same words as the Machines page and the Claude card (#880)
    return "has expired" if left <= 0 else "expires today" if left == 1 else f"expires in {left} days"


def _item(text: str, href: str, where: str) -> dict:
    return {"text": text, "href": href, "where": where, "key": key_of(text, href)}


def ensure_table(c) -> None:
    """The dismissals table, with the `via` column a table made before #563 lacks. Single statements only: it runs inside
    the caller's transaction, which a script would end."""
    c.execute(DISMISS_SCHEMA.strip().rstrip(";"))
    if "via" not in {r[1] for r in c.execute("PRAGMA table_info(status_dismissals)")}:
        c.execute("ALTER TABLE status_dismissals ADD COLUMN via TEXT NOT NULL DEFAULT ''")



def settle_on_completion(c, tid: int, through: int, agent_id: int) -> None:
    """Completing thread `tid` settles what it asked of a human through message `through` (#448): w<id> ends the ask, the message
    stays a mention. The rows say `via='completion'`, so a reply that reopens the thread can bring them back (`restore_on_reopen`);
    a row that is already there (a hand dismissal, a merged pull request's, an earlier completion's) is left as it is."""
    ensure_table(c)
    c.execute("INSERT OR IGNORE INTO status_dismissals(key,text,by_agent,at,via) SELECT 'w' || id, substr(body,1,200), ?, ?, 'completion'"
              " FROM messages WHERE thread_id=? AND id<=? AND (meta LIKE '%\"needs\"%'"
              " OR id IN (SELECT message_id FROM tags WHERE tag='needs-human'))", (agent_id, db.now(), tid, through))


def settle_on_merge(c, rows: list) -> None:
    """A merged pull request settles the asks that name it (#448): rows of (key, text, by_agent, at) for w<id>. They say `via='merge'`,
    and a merge wins over an earlier completion's row (a reopen must not bring back an ask whose pull request merged, #983); a row
    a person wrote is left as it is."""
    ensure_table(c)
    c.executemany("INSERT INTO status_dismissals(key,text,by_agent,at,via) VALUES (?,?,?,?,'merge') ON CONFLICT(key) DO UPDATE SET "
                  "text=excluded.text, by_agent=excluded.by_agent, at=excluded.at, via='merge' WHERE status_dismissals.via='completion'", rows)


def restore_on_reopen(c, tid: int) -> None:
    """A reply reopened thread `tid` (#563): the asks its completions settled are waiting again, since nobody answered them. Only
    rows that say `via='completion'` go, whichever completion wrote them; a person's dismissal and a merged pull request's stay."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='status_dismissals'").fetchone():
        return
    ensure_table(c)
    c.execute("DELETE FROM status_dismissals WHERE via='completion' AND key IN (SELECT 'w' || id FROM messages WHERE thread_id=?)", (tid,))


def dismiss(key: str, agent: dict) -> dict:
    """Hide the item with this key until its cause is gone. KeyError when no current item has it."""
    if key.startswith("m") and key[1:].isdigit():     # a waiting or mention item: its message
        msg = db.get_message(int(key[1:]))
        item = msg and {"text": msg["body"][:200]}
    else:
        item = next((a for a in rollup()["attention"] if a["key"] == key), None)
    if item is None:
        raise KeyError("no current alert has that key")
    rows = [(key, item["text"], agent["id"], db.now())]
    if key.startswith("m") and key[1:].isdigit():
        rows += [(k, t, agent["id"], db.now()) for k, t in _folded_with(int(key[1:]), agent)]
    with db._write_lock, db.conn() as c:
        ensure_table(c)
        c.executemany("INSERT OR REPLACE INTO status_dismissals(key,text,by_agent,at) VALUES (?,?,?,?)", rows)
    return rollup(agent=agent)


def _folded_with(msg_id: int, agent: dict) -> list[tuple[str, str]]:
    """The earlier asks to this human, in the same thread, for the same PR as ask `msg_id`: they are shown
    folded into it (see asks), so dismissing it dismisses them, or they would come back as the item."""
    c = db.conn()
    row = c.execute("SELECT thread_id, meta FROM messages WHERE id=?", (msg_id,)).fetchone()
    pr = _pr_of(json.loads(row["meta"] or "{}")) if row else None
    if not pr:
        return []
    out = []
    for m in c.execute("SELECT id, body, meta FROM messages WHERE thread_id=? AND id<? AND meta LIKE '%\"pr\"%'"
                       " AND meta LIKE '%\"needs\"%'", (row["thread_id"] or msg_id, msg_id)):
        meta = json.loads(m["meta"] or "{}")
        if _pr_of(meta) == pr and _needs(meta, agent["handle"]):
            out.append((f"m{m['id']}", (str(meta.get("ask") or "").strip() or m["body"].split("\n", 1)[0])[:200]))
    return out


def dismiss_mentions(agent: dict) -> dict:
    """Clear every plain mention of this human at once, as a "done" on each would; what a bot
    waits on them for stays. asks() lists at most 30, so it is asked again until none is left."""
    for _ in range(20):
        items = asks(agent)["mentions"]
        if not items:
            break
        with db._write_lock, db.conn() as c:
            ensure_table(c)
            c.executemany("INSERT OR REPLACE INTO status_dismissals(key,text,by_agent,at) VALUES (?,?,?,?)",
                          [(x["key"], x["text"], agent["id"], db.now()) for x in items])
    return rollup(agent=agent)


def restore(key: str, agent: dict | None = None) -> dict:
    with db._write_lock, db.conn() as c:
        ensure_table(c)
        c.execute("DELETE FROM status_dismissals WHERE key=?", (key,))
    return rollup(agent=agent)


def _split(attention: list) -> tuple[list, list]:
    """(shown, dismissed); forgets dismissals whose item is gone."""
    c = db.conn()
    with db._write_lock:
        ensure_table(c)
    rows = {r["key"]: dict(r) for r in c.execute(
        "SELECT d.key, d.at, a.handle FROM status_dismissals d LEFT JOIN agents a ON a.id=d.by_agent")}
    current = {a["key"] for a in attention}
    gone = [k for k in rows if k not in current and k[:1] not in ("m", "w")]   # m<id>, w<id>: a message, see asks()
    if gone:
        with db._write_lock, c:
            c.executemany("DELETE FROM status_dismissals WHERE key=?", [(k,) for k in gone])
    shown = [a for a in attention if a["key"] not in rows]
    hidden = [{**a, "dismissed_by": rows[a["key"]]["handle"], "dismissed_at": rows[a["key"]]["at"]}
              for a in attention if a["key"] in rows]
    return shown, hidden


def _fleet(hosts: list, attention: list) -> list:
    out = []
    from . import github
    if github.token_moved():       # the board's own GitHub token was dropped (#991); until GH_TOKEN is set, GitHub is read without one
        attention.append(_item("The board's separate GitHub token is gone: set GH_TOKEN under Shared secrets. Until then GitHub repositories are read "
                               "without a token", "/configuration#secrets", "fleet"))
    due = fleet.claude_token_due()
    if due:
        attention.append(_item(f"The fleet's claude token {_token_when(due)}: replace {fleet.CLAUDE_TOKEN}"
                               " with a new one from claude setup-token", "/configuration#secrets", "fleet"))
    troubles = {}      # why -> [(box, handle)]: the same trouble on many bots is one item
    for h in hosts:
        if not h["reporting"]:
            attention.append(_item(f"{h['name']} is not reporting: last heard {ago(h['reported_at'])}",
                                   f"/machines#box-{h['name']}", "fleet"))
        # a login missing here is one item, not one more per bot it holds
        out_of = {c["name"] for c in h.get("credentials") or [] if c["kind"] == "login" and c["state"] != "ok"}
        for c in h.get("credentials") or []:
            if c["state"] in ("missing", "expired", "rejected") and (c.get("held") or c["kind"] == "login"):
                held = f", {c['held']} bot{'' if c['held'] == 1 else 's'} held" if c.get("held") else ""
                attention.append(_item(f"{c['name']} {c['state']} on {h['name']}{held}"
                                       + (f": {c['detail']}" if c.get("detail") else ""),
                                       f"/machines#box-{h['name']}", "fleet"))
        bots = []
        limited = {}
        for b in h["bots"]:
            st = b.get("state") or fleet.bot_state(b, h["reporting"])
            row = {k: b.get(k) for k in ("handle", "harness", "status", "want", "problem", "workspace")}
            row.update(state=st, up=st["can_work"], health=b.get("health") or "")
            bots.append(row)
            if st["state"] == "out of usage" and h["reporting"]:
                limited.setdefault(b.get("harness") or "harness", []).append(b)
                continue
            why = b.get("problem") or (row["health"] if b["status"].startswith(fleet.UP) else "")
            # a bot nobody asked for and that is simply stopped is not a problem; neither is one on a
            # box gone dark (the box's own item covers it) or one held by a login the box lacks (ditto)
            held = st["state"] == "needs login" and (b.get("harness") or "") in out_of
            if why and h["reporting"] and not held and (b["status"].startswith(fleet.UP) or b.get("want")):
                troubles.setdefault(why, []).append((h["name"], b["handle"]))
        for harness, blocked in limited.items():
            names = ", ".join("@" + b["handle"] for b in blocked)
            attention.append(_item(f"{harness} usage limit reached on {h['name']}: "
                                   f"{len(blocked)} bot(s) blocked ({names}). {blocked[0]['health']}",
                                   f"/machines#box-{h['name']}", "fleet"))
        out.append({"name": h["name"], "reporting": h["reporting"], "reported_at": h["reported_at"],
                    "load": h.get("load"), "cores": h.get("cores"), "credentials": h.get("credentials") or [],
                    "bots": bots, "up": sum(b["up"] for b in bots)})
    for why, bots in troubles.items():
        boxes = ", ".join(dict.fromkeys(box for box, _ in bots))
        if len(bots) == 1:
            attention.append(_item(f"@{bots[0][1]} on {boxes}: {why}", f"/a/{bots[0][1]}", "fleet"))
        else:
            attention.append(_item(f"{len(bots)} bots ({', '.join('@' + h for _, h in bots)}) on {boxes}: {why}",
                                   "/machines#fleet-attention", "fleet"))
    return out


def _workspaces(hosts: list, attention: list) -> list:
    # up: can take work now (#100); a logged-out bot on a reporting box is not up
    can = lambda h, b: (b.get("state") or fleet.bot_state(b, h["reporting"]))["can_work"]
    up = {b["handle"].lower() for h in hosts for b in h["bots"] if can(h, b)}
    out = []
    try:
        rows = db.conn().execute("SELECT * FROM workspaces WHERE archived=0 ORDER BY slug").fetchall()
    except db.sqlite3.OperationalError:
        return out
    for w in rows:
        w = dict(w)
        bots = workspaces.bots_of(w)
        working = [b for b in bots if b.lower() in up]
        if not bots:
            if w["slug"] == workspaces.ADMIN:
                attention.append(_item(f"workspace {w['slug']} has no bot: add one on its Team tab, so seed and routine "
                                       "requests are answered", f"/workspaces/{w['slug']}", "workspaces"))
            else:
                attention.append(_item(f"workspace {w['slug']} has no bot", f"/workspaces/{w['slug']}", "workspaces"))
        elif not working:
            attention.append(_item(f"workspace {w['slug']}: none of its bots is up "
                                   f"({', '.join('@' + b for b in bots)})", f"/workspaces/{w['slug']}", "workspaces"))
        out.append({"slug": w["slug"], "name": w["name"], "channel": workspaces.home_slug(w),
                    "bots": bots, "up": working})
    return out


def _routines(attention: list) -> list:
    from . import routines     # loads bin/routines; only when asked
    try:
        rows = routines.list_routines(full=True)
    except db.sqlite3.OperationalError:     # a board without routines yet
        return []
    runner = db.get_agent_by_handle(routines.cli.ME)
    seen = db.seconds_since(runner["last_seen_at"]) if runner and runner.get("last_seen_at") else None
    out = []
    for r in rows:
        last = r["jobs"][0] if r.get("jobs") else None
        row = {"id": r["id"], "name": r["name"], "state": r["state"], "channel": r["channel"], "url": r["url"],
               "every": r.get("every"), "failure": r.get("failure"), "problem": r.get("problem") or "",
               "last_job": last and {"at": last["created_at"], "done_by": last["done_by"]},
               "last_test": r.get("last_test") and {"ok": r["last_test"].get("ok"), "at": r["last_test"].get("at")}}
        href = r["url"]
        if r["state"] == "failed":
            attention.append(_item(f"routine {r['name']} failed: {r.get('failure') or 'see its page'}", href, "routines"))
        elif r["state"] == "enabled" and row["problem"]:
            attention.append(_item(f"routine {r['name']}: {row['problem']}", href, "routines"))
        out.append(row)
    waiting = [r for r in rows if r.get("waiting") and not r.get("problem")]
    ups = [r for r in rows if r.get("upgrade")]
    if waiting or ups:
        # versions nobody has said yes to, and drafted recipe upgrades: one item, one page, one click each (#380, #242)
        n = len(waiting) + len(ups)
        attention.append(_item(f"{n} routine change{'s' if n != 1 else ''} wait{'' if n != 1 else 's'} for your yes: "
                               + ", ".join(f"{r['name']} v{r['version']}" for r in waiting)
                               + (", " if waiting and ups else "") + ", ".join(f"{r['name']} (recipe v{r['upgrade']['to']})" for r in ups),
                               (waiting or ups)[0]["url"], "routines"))
    stalled = [r["name"] for r in out if r["state"] == "enabled"]
    if stalled and (seen is None or seen > RUNNER_STALE):    # one item: it is the runner that is down
        attention.append(_item(f"{len(stalled)} enabled routine(s) ({', '.join(stalled)}) but the runner "
                               f"(@{routines.cli.ME}) " + ("has never connected" if seen is None
                                                          else f"was last seen {int(seen // 60)} min ago"),
                               routines.page_url(None), "routines"))
    return out


MENTION_DAYS = 7     # how far back the Mentions list looks


def _needs(meta: dict, handle: str) -> bool:
    n = meta.get("needs")
    names = n if isinstance(n, list) else [n] if isinstance(n, str) else []
    return handle.lower() in {str(x).lower().lstrip("@") for x in names}


def _pr_of(meta) -> str | None:
    """The PR an ask names with meta.pr, as digits ("562" and "#562" are one PR), or None."""
    pr = meta.get("pr") if isinstance(meta, dict) else None
    if pr is None or isinstance(pr, bool):
        return None
    return str(pr).lstrip("#") or None


def asks(agent: dict) -> dict:
    """What bots wait on this human for (#223). waiting: messages marked meta.needs=<handle>
    (or tagged needs-human with an @mention of them); each stays until the human posts in that
    thread after it, its author posts meta.resolved there, the thread is completed after it, or it
    is dismissed. Asks in one thread that name the same PR (meta.pr) are one item, the newest, with
    `folded` counting the earlier ones: a bot that asks again at each new head is one ask. mentions: the
    other @mentions of the last MENTION_DAYS days the human has not posted after; they do not
    count on the bell."""
    c = db.conn()
    me, handle = agent["id"], agent["handle"]
    since = (datetime.now(timezone.utc) - timedelta(days=MENTION_DAYS)).isoformat(timespec="seconds")
    marks = {r["key"] for r in c.execute("SELECT key FROM status_dismissals WHERE key LIKE 'm%' OR key LIKE 'w%'")} \
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='status_dismissals'").fetchone() else set()
    gone = {k for k in marks if k[0] == "m"}          # dismissed by the human: off both lists
    settled = {k for k in marks if k[0] == "w"}       # its thread was completed: no longer an ask (#448)
    # the last time this human posted in each thread, and where an asker said it is resolved
    mine = {r["t"]: r["last"] for r in c.execute(
        "SELECT thread_id t, MAX(id) last FROM messages WHERE agent_id=? GROUP BY thread_id", (me,))}
    def answered(m):
        return mine.get(m["thread_id"] or m["id"], 0) > m["id"]
    def resolved(m):     # its asker said so, or the thread was completed after it: it blocks nobody (#448)
        t = m["thread_id"] or m["id"]
        if f"w{m['id']}" in settled:
            return True
        return c.execute("SELECT 1 FROM messages WHERE thread_id=? AND id>? AND agent_id=? AND meta LIKE '%\"resolved\"%'"
                         " AND json_extract(meta,'$.resolved')=1", (t, m["id"], m["agent_id"])).fetchone() or \
            c.execute("SELECT 1 FROM thread_completions WHERE thread_id=? AND through_id>=?", (t, m["id"])).fetchone()
    q = ("SELECT m.id, m.thread_id, m.agent_id, m.body, m.meta, m.created_at, a.handle author, b.slug channel,"
         " COALESCE((SELECT w.slug FROM workspaces w WHERE w.id=b.workspace_id), '') workspace"
         " FROM messages m JOIN agents a ON a.id=m.agent_id JOIN boards b ON b.id=m.board_id")
    waiting, seen, by_pr = [], set(), {}
    marked = c.execute(q + " WHERE m.agent_id<>? AND (m.meta LIKE '%\"needs\"%' OR m.id IN"
                       " (SELECT message_id FROM tags WHERE tag='needs-human')) ORDER BY m.id DESC LIMIT 500", (me,))
    for m in marked:
        meta = json.loads(m["meta"] or "{}")
        tagged = c.execute("SELECT 1 FROM tags WHERE message_id=? AND tag='needs-human'", (m["id"],)).fetchone() and \
            c.execute("SELECT 1 FROM mentions WHERE message_id=? AND agent_id=?", (m["id"], me)).fetchone()
        if not (_needs(meta, handle) or tagged) or answered(m) or resolved(m):
            continue
        seen.add(m["id"])
        if f"m{m['id']}" in gone:
            continue
        pr = _pr_of(meta)
        if pr and (m["thread_id"] or m["id"], pr) in by_pr:     # the newest ask for this PR is already listed
            by_pr[(m["thread_id"] or m["id"], pr)]["folded"] = by_pr[(m["thread_id"] or m["id"], pr)].get("folded", 0) + 1
            continue
        ask = str(meta.get("ask") or "").strip() or m["body"].split("\n", 1)[0]
        item = {"key": f"m{m['id']}", "where": "@" + m["author"], "text": ask[:200],
                "href": f"/t/{m['thread_id'] or m['id']}", "at": m["created_at"], "workspace": m["workspace"]}
        if pr:
            by_pr[(m["thread_id"] or m["id"], pr)] = item
        waiting.append(item)
    for item in waiting:      # the inbox shows that something is behind the item: a different question may be
        if item.get("folded"):
            n = item["folded"]
            item["text"] += f" (+{n} earlier ask{'s' if n != 1 else ''})"
    mentions = []
    rows = c.execute(q + " JOIN mentions x ON x.message_id=m.id WHERE x.agent_id=? AND m.agent_id<>?"
                     " AND m.created_at>=? ORDER BY m.id DESC LIMIT 200", (me, me, since))
    for m in rows:
        if m["id"] in seen or f"m{m['id']}" in gone or answered(m):
            continue
        mentions.append({"key": f"m{m['id']}", "where": "@" + m["author"], "text": m["body"].split("\n", 1)[0][:200],
                         "href": f"/t/{m['thread_id'] or m['id']}", "at": m["created_at"], "workspace": m["workspace"]})
        if len(mentions) >= 30:
            break
    return {"waiting": waiting, "mentions": mentions}


def blocked() -> list[dict]:
    """Every open ask a bot has put to a human, for the daily care agenda (#516): the human it
    waits on, the asking bot, the ask line, the thread and when it was asked. The same rule as
    each human's `waiting` list."""
    out = []
    for h in db.list_agents():
        if h["kind"] != "human":
            continue
        for w in asks(h)["waiting"]:
            out.append({"key": w["key"], "who": h["handle"], "from": w["where"].lstrip("@"), "text": w["text"],
                        "href": w["href"], "at": w["at"]})
    return out


def _versions(hosts: list, attention: list) -> list:
    """What runs against what should (#239); only what a person must fix goes on the bell."""
    from . import versions
    try:
        from . import routines
        recipes = routines.list_routines(full=False)
    except Exception:       # a board without routines, or bin/routines missing
        recipes = []
    rows = versions.rows(hosts, recipes)
    for text, href in versions.attention(rows):
        attention.append(_item(text, href, "fleet"))
    return rows


def rollup(hosts: list | None = None, agent: dict | None = None) -> dict:
    """{ok, attention: [{text, href, where, key}], dismissed, fleet, workspaces, routines}.
    hosts: fleet.hosts(), when the caller has it already (each call scans the messages for last posts).
    `ok` and `attention` leave out what a human dismissed; `dismissed` lists those."""
    attention: list = []
    hosts = fleet.hosts() if hosts is None else hosts
    out = {"fleet": _fleet(hosts, attention), "workspaces": _workspaces(hosts, attention),
           "routines": _routines(attention), "versions": _versions(hosts, attention)}
    shown, hidden = _split(attention)
    mine = asks(agent) if agent and agent["kind"] == "human" else {}
    if mine:      # per workspace slug, how many asks and mentions wait on this human: the switcher's numbers (#643)
        mine["counts"] = {}
        for item in mine["waiting"] + mine["mentions"]:
            mine["counts"][item["workspace"]] = mine["counts"].get(item["workspace"], 0) + 1
    return {"ok": not shown, "attention": shown, "dismissed": hidden, **mine, **out}
