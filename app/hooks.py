"""Forgejo webhooks (#379): a delivery that names a board thread becomes one line in it.

Development moves to a self-hosted Forgejo; the board stays what it is, the place
work is talked about. Forgejo posts each event to `POST /api/hooks/forgejo`. The
receiver reads the pull request's or issue's labels for `thread:<id>`, which the
skill `forgejo-lifecycle` has the bot that opens it attach (the thread link in the
body is the fallback), and posts one line into that thread as the board itself,
with no mention. The thread's
worker gets it the way it gets any reply; a worker that is gone is covered by the
usual release and pickup. A delivery that names no thread is accepted and ignored,
with the reason in the response, so Forgejo's delivery log says why.

The secret Forgejo signs with is set once by a human (`PUT /api/hooks/forgejo`) and
kept here, never handed to bots: it is not a fleet secret. The delivery id is the
message's `client_key`, so a redelivery posts nothing twice.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re

from datetime import datetime, timedelta, timezone

from . import db, progress, routines, workspaces

NAMES = ("forgejo",)
EXCERPT = 200       # characters of a review or comment quoted under the line

SCHEMA = """
CREATE TABLE IF NOT EXISTS hooks (
    name TEXT PRIMARY KEY,
    secret TEXT NOT NULL,
    set_by TEXT NOT NULL,
    set_at TEXT NOT NULL,
    last_at TEXT,
    last_event TEXT,
    last_outcome TEXT
);
CREATE TABLE IF NOT EXISTS hook_repos (
    name TEXT NOT NULL,
    repo TEXT NOT NULL,
    last_at TEXT NOT NULL,
    last_event TEXT NOT NULL,
    last_outcome TEXT NOT NULL,
    PRIMARY KEY (name, repo)
);
-- The thread an issue was announced in (#711): the board's own record, so an event on an issue nobody has labelled
-- yet still finds its thread. A thread: label on the issue wins over it.
CREATE TABLE IF NOT EXISTS forge_issue_threads (
    host TEXT NOT NULL DEFAULT 'forgejo',
    repo TEXT NOT NULL COLLATE NOCASE,
    number INTEGER NOT NULL,
    thread_id INTEGER NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (host, repo, number)
);
"""

# the label a bot attaches to the issue or pull request it opens from a thread
LABEL_RE = re.compile(r"^thread:\s*(\d+)$", re.IGNORECASE)
# the fallback: the board's own thread link in the body, from GET /api/threads/<id> `url`
THREAD_RE = re.compile(r"https?://[^\s<>()\[\]\"']+/t/(\d+)\b")
SIGNATURE_HEADERS = ("x-forgejo-signature", "x-gitea-signature", "x-hub-signature-256")
EVENT_HEADERS = ("x-forgejo-event", "x-gitea-event", "x-github-event")
TYPE_HEADERS = ("x-forgejo-event-type", "x-gitea-event-type", "x-github-event-type")
DELIVERY_HEADERS = ("x-forgejo-delivery", "x-gitea-delivery", "x-github-delivery")


class Refused(Exception):
    """A delivery the board will not take: `status` says how it is refused."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def init() -> None:
    with db._write_lock:
        c = db.conn()
        old = c.execute("SELECT 1 FROM sqlite_master WHERE name='forge_issue_threads'").fetchone() \
            and "host" not in {r["name"] for r in c.execute("PRAGMA table_info(forge_issue_threads)")}
        if old:      # the host joins the key (#944): copy and rename, once; a crash leaves the old table to be copied again
            c.executescript("BEGIN; DROP TABLE IF EXISTS forge_issue_threads_new;"
                            " CREATE TABLE forge_issue_threads_new (host TEXT NOT NULL DEFAULT 'forgejo', repo TEXT NOT NULL COLLATE NOCASE,"
                            " number INTEGER NOT NULL, thread_id INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY (host, repo, number));"
                            " INSERT INTO forge_issue_threads_new (host, repo, number, thread_id, at) SELECT 'forgejo', repo, number, thread_id, at FROM forge_issue_threads;"
                            " DROP TABLE forge_issue_threads; ALTER TABLE forge_issue_threads_new RENAME TO forge_issue_threads; COMMIT;")
        c.executescript(SCHEMA)


# -------------------------------------------------------------- the secret

def status(name: str) -> dict:
    """The hook without its secret: whether one is set, by whom, the last delivery, and the last one from each
    repository (#635), so a bot that set up a repository can see whether its events reach the board."""
    row = db.conn().execute("SELECT * FROM hooks WHERE name=?", (name,)).fetchone()
    if row is None:
        return {"name": name, "configured": False}
    repos = db.conn().execute("SELECT * FROM hook_repos WHERE name=? ORDER BY last_at DESC", (name,)).fetchall()
    return {"name": name, "configured": True, "set_by": row["set_by"], "set_at": row["set_at"],
            "last_delivery": {"at": row["last_at"], "event": row["last_event"], "outcome": row["last_outcome"]}
            if row["last_at"] else None,
            "repos": [{"repo": r["repo"], "at": r["last_at"], "event": r["last_event"], "outcome": r["last_outcome"]}
                      for r in repos]}


def set_secret(name: str, secret: str, by: str) -> None:
    c = db.conn()
    with db._write_lock:
        c.execute("INSERT INTO hooks (name, secret, set_by, set_at) VALUES (?,?,?,?)"
                  " ON CONFLICT(name) DO UPDATE SET secret=excluded.secret, set_by=excluded.set_by,"
                  " set_at=excluded.set_at", (name, secret, by, db.now()))
        c.commit()


def _secret(name: str) -> str | None:
    row = db.conn().execute("SELECT secret FROM hooks WHERE name=?", (name,)).fetchone()
    return row["secret"] if row else None


def _record(name: str, event: str, outcome: str, repo: str = "") -> None:
    c = db.conn()
    at = db.now()
    with db._write_lock:
        c.execute("UPDATE hooks SET last_at=?, last_event=?, last_outcome=? WHERE name=?",
                  (at, event, outcome[:200], name))
        if repo:
            c.execute("INSERT INTO hook_repos (name, repo, last_at, last_event, last_outcome) VALUES (?,?,?,?,?)"
                      " ON CONFLICT(name, repo) DO UPDATE SET last_at=excluded.last_at, last_event=excluded.last_event,"
                      " last_outcome=excluded.last_outcome", (name, repo[:200], at, event, outcome[:200]))
        c.commit()


def _header(headers, names: tuple[str, ...]) -> str:
    for n in names:
        v = headers.get(n)
        if v:
            return v.strip()
    return ""


def verify(name: str, raw: bytes, headers) -> None:
    """Refused unless a secret is set and the body's HMAC-SHA256 matches a signature header."""
    secret = _secret(name)
    if secret is None:
        raise Refused(503, f"no secret set for this hook: a human sets one with PUT /api/hooks/{name}")
    expected = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    sent = _header(headers, SIGNATURE_HEADERS)
    if not sent:
        raise Refused(401, "no signature header: set a secret on the Forgejo webhook")
    if sent.startswith("sha256="):
        sent = sent[len("sha256="):]
    if not hmac.compare_digest(expected, sent.lower()):
        raise Refused(401, "the signature does not match the secret set here")


# ------------------------------------------------------------- the event

def _flat(text: str) -> str:
    """A title or quote with its @handles flattened, so what Forgejo's users write mentions nobody here."""
    return db.MENTION_RE.sub(r"\1", text)


def _first_line(text: str | None) -> str:
    """The first non-empty line, with @handles flattened so the quote mentions nobody here."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            line = db.MENTION_RE.sub(r"\1", line)
            return line if len(line) <= EXCERPT else line[:EXCERPT - 3] + "..."
    return ""


def _who(payload: dict) -> str:
    s = payload.get("sender") or {}
    return s.get("login") or s.get("username") or "someone"


def describe(event: str, event_type: str, payload: dict) -> tuple[str, str] | None:
    """(what happened, excerpt) for an event the board tells the thread about, or None
    for one it does not (a push, an edit, a deleted comment)."""
    action = payload.get("action") or ""
    pr = payload.get("pull_request")
    issue = payload.get("issue")
    is_pull = pr is not None or bool(payload.get("is_pull")) or bool((issue or {}).get("pull_request"))
    obj = pr or issue or {}
    number = payload.get("number") or obj.get("number")
    ref = f"{'PR' if is_pull else 'issue'} #{number}" if number else ("the PR" if is_pull else "the issue")
    title = _flat((obj.get("title") or "").strip())
    ref_t = f"{ref} ({title})" if title else ref
    who = _who(payload)
    kind = event_type or event

    review = payload.get("review") or {}
    if kind in ("pull_request_review_approved", "pull_request_approved") or review.get("type") == "approved":
        return f"{who} approved {ref_t}", _first_line(review.get("content"))
    if kind in ("pull_request_review_rejected", "pull_request_rejected") or review.get("type") == "rejected":
        return f"{who} requested changes on {ref_t}", _first_line(review.get("content"))
    if kind in ("pull_request_review_comment", "pull_request_comment") and review:
        return f"{who} reviewed {ref_t} with comments", _first_line(review.get("content"))

    if event in ("issue_comment", "pull_request_comment") or kind in ("issue_comment", "pull_request_comment"):
        if action != "created":
            return None
        return f"{who} commented on {ref_t}", _first_line((payload.get("comment") or {}).get("body"))

    if event in ("pull_request", "issues") or pr is not None or issue is not None:
        if action == "closed":
            if is_pull:
                return (f"{who} merged {ref_t}" if obj.get("merged") else f"{who} closed {ref_t} without merging"), ""
            return f"{who} closed {ref_t}", ""
        if action in ("opened", "reopened"):
            return f"{who} {action} {ref_t}", _first_line(obj.get("body")) if action == "opened" else ""
        if action in ("synchronized", "synchronize"):
            return f"{who} pushed new commits to {ref_t}", ""
        if action == "review_requested":
            return f"{who} asked for a review on {ref_t}", ""
        if action == "label_updated":
            labels = ", ".join(l.get("name", "") for l in obj.get("labels") or [] if l.get("name"))
            return f"{who} changed the labels on {ref_t}" + (f" to: {labels}" if labels else ""), ""
        if action in ("edited", "deleted", "review_request_removed", "label_cleared", "milestoned", "demilestoned"):
            return None
        if action:
            return f"{who} {action.replace('_', ' ')} {ref_t}", ""
    return None


def thread_of(payload: dict) -> int | None:
    """The board thread the pull request or issue names: its `thread:<id>` label, else a
    thread link in its body."""
    for key in ("pull_request", "issue"):
        obj = payload.get(key) or {}
        for label in obj.get("labels") or []:
            m = LABEL_RE.match(str((label or {}).get("name") or "").strip())
            if m:
                return int(m.group(1))
    for key in ("pull_request", "issue"):
        obj = payload.get(key) or {}
        m = THREAD_RE.search(obj.get("body") or "")
        if m:
            return int(m.group(1))
    return None


def _issue_of(payload: dict):
    """(repo, number) of an issue event, else None. Pull requests are not announced."""
    issue = payload.get("issue") or {}
    repo = str((payload.get("repository") or {}).get("full_name") or "")
    number = issue.get("number") or payload.get("number")
    if not repo or not isinstance(number, int) or payload.get("pull_request") is not None or not issue:
        return None
    return repo, number


def known_thread(host: str, repo: str, number) -> int | None:
    """The thread an issue was announced in on that host (#711, #944), when it carries no thread: label of its own. The record is the
    board's own, not something a stranger can write."""
    row = db.conn().execute("SELECT thread_id FROM forge_issue_threads WHERE host=? AND repo=? AND number=?", (host, repo, number)).fetchone()
    return row["thread_id"] if row else None


def _known_thread(payload: dict) -> int | None:
    """The thread this Forgejo issue was announced in, when it carries no thread: label of its own."""
    key = _issue_of(payload)
    return known_thread("forgejo", *key) if key else None


ANNOUNCE_CAP = 20        # new issues announced per repository per hour: a bulk import must not queue a hundred threads


def _announced_lately(repo: str, host: str = "forgejo") -> int:
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    return db.conn().execute("SELECT COUNT(*) n FROM forge_issue_threads WHERE host=? AND repo=? AND at>=?", (host, repo, since)).fetchone()["n"]


def _announce(name: str, payload: dict) -> tuple[int, str] | tuple[None, str]:
    """A new issue with no thread, on a repository a workspace has linked: say it once in that workspace's General
    channel, as a new thread a developer takes, and remember which thread it is. Returns (thread, "") or
    (None, why not)."""
    key = _issue_of(payload)
    if key is None or payload.get("action") != "opened":
        return None, "no thread:<id> label on the pull request or issue, and no board thread link in its body"
    repo, number = key
    ws = workspaces.by_repository(repo, 'forgejo')
    if ws is None:
        return None, f"no thread:<id> label on the issue, and no workspace has linked {repo}"
    issue = payload.get("issue") or {}
    return announce("forgejo", ws, repo, number, " ".join(str(issue.get("title") or "").split()), issue.get("html_url") or "")


def announce(host: str, ws: dict, repo: str, number: int, title: str, url: str) -> tuple[int, str] | tuple[None, str]:
    """One thread in the workspace's General for a new issue nobody has labelled, and the board's record of which thread it is (#711).
    Both hosts use it: the key of the record and of the post carries the host (#944). `title` is already safe to show (a stranger's
    is not passed). Returns (thread, "") or (None, why not)."""
    if ws["archived"]:
        return None, f"the workspace {ws['slug']} is archived"
    if host == "forgejo" and routines.announces(repo):
        return None, f"the issue-feed routine for {repo} announces its issues"
    if _announced_lately(repo, host) >= ANNOUNCE_CAP:
        return None, f"{ANNOUNCE_CAP} issues of {repo} were announced in the last hour: the rest wait for the issue feed or a person"
    title = _flat(title)[:200]
    if host == "forgejo":
        how = (f"The thread worker labels the issue as its own on Forgejo: `bot:<your handle>` and `thread:<this "
               f"thread's id>`, by label id through `POST /repos/{repo}/issues/{number}/labels` (the forgejo-lifecycle "
               "skill, steps 0 and 1), taking off the `bot:` label of an owner that is not running.")
    else:
        how = ("The thread worker labels the issue as its own on GitHub with `gh`: `bot:<your handle>` and `thread:<this thread's id>` "
               f"(`gh issue edit {number} --repo {repo} --add-label ...`; the github-lifecycle skill), taking off the `bot:` label of an owner that is not running.")
    body = f"New issue to take: #{number} {title}\n{url}\n\n{how}"
    by = progress.board_agent()
    meta = {"kind": "forgejo", "event": "issue_announced", "repo": repo, "number": number, "url": url}
    if host != "forgejo":
        meta["host"] = host      # a Forgejo message has none: no host reads as forgejo (#944)
    try:
        msg = db.post_message(workspaces.home_slug(ws), by["id"], body, meta=meta, client_key=f"{host}:announce:{repo}#{number}")
    except PermissionError as exc:
        return None, str(exc)
    tid = msg.get("thread_id") or msg["id"]
    with db._write_lock, db.conn() as c:
        c.execute("INSERT OR IGNORE INTO forge_issue_threads (host, repo, number, thread_id, at) VALUES (?,?,?,?,?)",
                  (host, repo, number, tid, db.now()))
    return tid, ""


def _settle_merge_asks(tid: int, number, merge_id: int, by: int) -> None:
    """A PR merged: the asks already open in its thread that name it with meta.pr stop waiting, as if
    their asker had posted meta.resolved. They are settled the way a completed thread settles them
    (status_dismissals "w<id>"): the message stays a mention. An ask without pr, one for another PR,
    and one posted after the merge line are left alone."""
    if number is None:
        return
    c = db.conn()
    rows = c.execute("SELECT id, body, meta FROM messages WHERE thread_id=? AND id<? AND meta LIKE '%\"needs\"%'"
                     " AND meta LIKE '%\"pr\"%'", (tid, merge_id)).fetchall()
    hit = []
    for m in rows:
        meta = json.loads(m["meta"] or "{}")
        if isinstance(meta, dict) and str(meta.get("pr")).lstrip("#") == str(number):
            hit.append((f"w{m['id']}", (str(meta.get("ask") or m["body"]))[:200], by, db.now()))
    if hit:
        from . import status
        with db._write_lock, c:
            status.settle_on_merge(c, hit)


def _foreign_workspace(repo: str, board_slug: str, host: str = "forgejo") -> str:
    """The slug of the thread's workspace when `repo` is linked to another workspace (#721), else "". The label on an
    issue is the only thing that names a thread, and anyone who can label an issue could otherwise write into any
    workspace. A repository no workspace holds is unchecked, and the admin workspace's threads are open to every
    repository, since admin bots work across workspaces."""
    from . import workspaces
    mine = workspaces.by_repository(repo, host) if repo else None
    board = db.get_board(board_slug)
    if mine is None or board is None or board["workspace_id"] in (None, mine["id"]):
        return ""
    ws = db.conn().execute("SELECT slug FROM workspaces WHERE id=?", (board["workspace_id"],)).fetchone()
    return "" if ws is None or ws["slug"] == workspaces.ADMIN else ws["slug"]


STRANGER_MARK = "(from someone you do not know)"
STRANGER_CAP = 3        # lines about a stranger's issue or pull request per thread per hour


def post_event(host: str, repo: str, tid: int, what: str, excerpt: str, obj: dict, payload: dict, label: str, delivery,
               stranger: bool = False, quiet: bool = False) -> dict:
    """Post one forge event into thread `tid` as a line from the board (the one way, for both hosts, #944): the thread's root, the
    workspace check, the line and its `meta`, the post (a repeat of `delivery` posts nothing), and the settling of the asks a merged pull
    request closes. Returns {"status": 201, "message", "thread"}, {"status": 200, "replayed": True, ...} or {"status": 202, "ignored": why}.
    `what` and `excerpt` are already safe to show; the host is only a word in the line and a field in `meta` (absent for Forgejo).
    `stranger`: the line is about something a person nobody can vouch for wrote (#944). Such a line never goes into a completed thread,
    which a line would reopen, and at most STRANGER_CAP go into one thread in an hour: a stranger cannot keep waking a worker.
    `quiet`: an event the board missed and now catches up on (#1000): it never goes into a completed thread either."""
    root = db.get_message(tid)
    if root is None:
        return {"status": 202, "ignored": f"thread {tid} does not exist on this board", "event": label}
    tid = root["thread_id"] or root["id"]
    if quiet and db.conn().execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
        return {"status": 202, "ignored": f"thread {tid} is completed, and a late event does not reopen it", "event": label}
    if stranger:
        if db.conn().execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
            return {"status": 202, "ignored": f"thread {tid} is completed, and a stranger's issue does not reopen it", "event": label}
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        if db.conn().execute("SELECT COUNT(*) FROM messages WHERE thread_id=? AND created_at>=? AND json_extract(meta,'$.stranger')=1",
                             (tid, since)).fetchone()[0] >= STRANGER_CAP:
            return {"status": 202, "ignored": f"{STRANGER_CAP} lines about a stranger's work went into thread {tid} in the last hour", "event": label}
    home = _foreign_workspace(repo, root["board"], host)
    if home:
        return {"status": 202, "ignored": f"thread {tid} is in workspace {home}, not the workspace that holds {repo}", "event": label}
    url = obj.get("html_url") or ""
    body = f"{'GitHub' if host == 'github' else 'Forgejo'}: {what}" + (f" {url}" if url else "") + (f"\n> {excerpt}" if excerpt else "")
    meta = {"kind": "forgejo", "event": label, "action": payload.get("action") or "", "repo": repo,
            "number": payload.get("number") or obj.get("number"), "url": url, "delivery": delivery}
    if host != "forgejo":
        meta["host"] = host      # a Forgejo message has none: no host reads as forgejo (#944)
    if stranger:
        meta["stranger"] = True      # the cap above counts these
    by = progress.board_agent()
    try:
        msg = db.post_message(root["board"], by["id"], body, reply_to=tid, meta=meta, client_key=f"{host}:{delivery}" if delivery else None)
    except PermissionError as exc:        # an archived channel
        return {"status": 202, "ignored": str(exc), "event": label}
    if msg.pop("replayed", False):
        return {"status": 200, "replayed": True, "message": msg["id"], "thread": tid}
    if payload.get("action") == "closed" and payload.get("pull_request") is not None and obj.get("merged"):
        _settle_merge_asks(tid, meta["number"], msg["id"], by["id"])
    return {"status": 201, "message": msg["id"], "thread": tid}


def deliver(name: str, raw: bytes, headers) -> dict:
    """Check the signature, find the thread, post the line. Returns {"status", ...} for the
    response: 201 posted, 200 replayed (the same delivery again), 202 ignored (why).
    Raises Refused for a delivery the board will not take. A refusal is recorded as the last delivery too
    (#635), without its repository, since an unsigned body is not to be believed: a wrong secret then shows up
    in GET /api/hooks/forgejo instead of looking like silence."""
    try:
        verify(name, raw, headers)
    except Refused as exc:
        if _secret(name) is not None:
            _record(name, _header(headers, TYPE_HEADERS) or _header(headers, EVENT_HEADERS) or "?",
                    f"refused ({exc.status}): {exc.reason}")
        raise
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise Refused(400, f"the body is not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise Refused(400, "the body is not a JSON object")
    event = _header(headers, EVENT_HEADERS).lower()
    event_type = _header(headers, TYPE_HEADERS).lower()
    delivery = _header(headers, DELIVERY_HEADERS)
    label = event_type or event or "?"
    repo = str((payload.get("repository") or {}).get("full_name") or "")

    def ignored(reason: str) -> dict:
        _record(name, label, "ignored: " + reason, repo)
        return {"status": 202, "ignored": reason, "event": label}

    told = describe(event, event_type, payload)
    if told is None:
        return ignored(f"nothing to tell a thread about a {label} event"
                       + (f" ({payload['action']})" if payload.get("action") else ""))
    tid = thread_of(payload)
    if tid is None:
        tid = _known_thread(payload)
        if tid is not None and payload.get("action") == "opened":      # the announcement was this event: a redelivery
            _record(name, label, f"replayed: #{(_issue_of(payload) or ('', 0))[1]} is announced in thread {tid}", repo)
            return {"status": 200, "replayed": True, "thread": tid}
    if tid is None:
        announced, why = _announce(name, payload)
        if announced is None:
            return ignored(why)
        _record(name, label, f"announced #{(_issue_of(payload) or ('', 0))[1]} in thread {announced}", repo)
        return {"status": 201, "announced": True, "thread": announced}
    what, excerpt = told
    res = post_event("forgejo", repo, tid, what, excerpt, payload.get("pull_request") or payload.get("issue") or {}, payload, label, delivery)
    if res.get("ignored"):
        return ignored(res["ignored"])
    _record(name, label, (f"replayed: message {res['message']} in thread {res['thread']}" if res.get("replayed")
                          else f"posted message {res['message']} in thread {res['thread']}"), repo)
    return res
