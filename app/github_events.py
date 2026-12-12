"""GitHub's events into threads (#944, docs/github-events.md): the board asks GitHub for the new events of each workspace's GitHub
repository and posts them the way the Forgejo webhook does, with the same `describe()` and the same thread rules.

GitHub is a place with strangers in it, so: a thread comes from the `thread:<id>` label only (a link in a body is a stranger's lever);
the title of an issue or pull request, and the text of a comment or review, are shown only when their author's `author_association` is
OWNER, MEMBER or COLLABORATOR, else a fixed line without them; a login is shown only if it looks like one. The events feed does not
carry `author_association`, so it is read from the object itself, and an object that cannot be read counts as a stranger's.

The poll is one request per repository (a 304 costs nothing), more only for new events. No write lock is held across a GitHub call."""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from . import db, github, hooks, workspaces

TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?")
NOT_FOUND_WAIT = 3600       # seconds before a repository GitHub does not show is asked for again
MAX_LOOKUPS = 40            # extra GitHub calls (a pull request, an author) one visit may make: a flood of comments cannot spend the board's hour
TITLE_MAX = 100


class _Budget(Exception):
    """This visit has made its extra calls, or GitHub's hour is nearly spent (`low`); the events left wait for the next."""

    def __init__(self, low: bool = False):
        super().__init__("low" if low else "budget")
        self.low = low

SCHEMA = """
-- The events the board has handled, per repository (#1000). GitHub's event ids do not rise with time across kinds (a push is near 29
-- billion, a pull request event near 22 billion), so "newer than the highest id seen" drops events: what is new is what is not here.
CREATE TABLE IF NOT EXISTS github_seen (
    repo TEXT NOT NULL COLLATE NOCASE,
    event_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (repo, event_id)
);
CREATE TABLE IF NOT EXISTS github_poll (
    repo TEXT PRIMARY KEY COLLATE NOCASE,
    etag TEXT NOT NULL DEFAULT '',
    last_event_id INTEGER NOT NULL DEFAULT 0,
    polled_at TEXT,
    outcome TEXT NOT NULL DEFAULT '',
    retry_at TEXT,
    interval INTEGER NOT NULL DEFAULT 60,
    ready INTEGER NOT NULL DEFAULT 0      -- the feed has been read once: what it held then is handled, what comes later is new (#1000)
);
"""

# GitHub event type -> the webhook name describe() reads, and the actions the board tells a thread about
ISSUE_ACTIONS = ("opened", "reopened", "closed")
PULL_ACTIONS = ("opened", "reopened", "closed", "merged", "synchronize", "review_requested")      # the feed says `merged`, not `closed`, for a merge
REVIEW_KINDS = {"approved": "pull_request_review_approved", "changes_requested": "pull_request_review_rejected",
                "commented": "pull_request_review_comment"}


def init() -> None:
    with db._write_lock:
        c = db.conn()
        c.executescript(SCHEMA)
        if "ready" not in {r["name"] for r in c.execute("PRAGMA table_info(github_poll)")}:
            c.execute("ALTER TABLE github_poll ADD COLUMN ready INTEGER NOT NULL DEFAULT 0")
            c.execute("UPDATE github_poll SET ready=1 WHERE etag != '' OR last_event_id > 0")      # a row that has read a feed before this column
            c.commit()


def status(repo: str) -> dict:
    """What the Team tab shows for a GitHub repository: when it was last polled, how it went, when it is asked again."""
    row = db.conn().execute("SELECT * FROM github_poll WHERE repo=?", (repo,)).fetchone()
    wait = _blocked()
    if row is None:
        return {"host": "github", "last_poll": None, "outcome": "waiting", "retry_at": wait or None}
    retry = wait or (row["retry_at"] if row["retry_at"] and row["retry_at"] > db.now() else None)
    return {"host": "github", "last_poll": row["polled_at"], "outcome": row["outcome"] or "waiting", "retry_at": retry}


def _blocked() -> str:
    with github._limit_lock:
        until = github._blocked_until
    return github._iso(until) if time.time() < until else ""


def _login(who) -> str:
    who = str((who or {}).get("login") or "")
    return who if LOGIN.fullmatch(who) else "someone"


def _safe_url(url: str, repo: str) -> str:
    """A link is printed only if it is on github.com, in this repository."""
    return url if isinstance(url, str) and url.lower().startswith(f"https://github.com/{repo}/".lower()) and not any(c.isspace() for c in url) else ""


class Pass:
    """One visit of one repository: its caches (a pull request fetched once, a trust looked up once)."""

    def __init__(self, repo: str):
        self.repo, (self.owner, self.name) = repo, repo.split("/", 1)
        self.pulls: dict = {}
        self.assoc: dict = {}
        self.lookups = 0

    def pull(self, number: int):
        if number not in self.pulls:
            if self.lookups >= MAX_LOOKUPS or github.low():
                raise _Budget(github.low())
            self.lookups += 1
            self.pulls[number] = github.get_pull(self.owner, self.name, number)
        return self.pulls[number]

    def trusted(self, key, fetch) -> bool:
        """Whether the author of an object is OWNER, MEMBER or COLLABORATOR. A lookup GitHub refuses or cannot answer is a no: a stranger's
        text is never shown on the strength of a call that failed."""
        if key not in self.assoc:
            if self.lookups >= MAX_LOOKUPS or github.low():
                return False      # past the budget a stranger is a stranger without a call
            self.lookups += 1
            try:
                got = fetch()
                self.assoc[key] = bool(got) and got.get("author_association") in TRUSTED
            except github.GitHubError:
                self.assoc[key] = False
        return self.assoc[key]


def build(ps: Pass, e: dict):
    """(event name, event type, webhook-shaped payload, stranger) for a GitHub event the board tells a thread about, else None.
    Text from an author who is not trusted is left out of the payload. Raises GitHubError when a call that decides the thread fails."""
    kind, p, repo = e.get("type"), e.get("payload") or {}, ps.repo
    sender = {"login": _login(e.get("actor"))}
    base = {"sender": sender, "repository": {"full_name": repo}}
    action = p.get("action") or ""
    if kind == "IssuesEvent" and action in ISSUE_ACTIONS:
        issue = dict(p.get("issue") or {})
        ok = ps.trusted(("i", issue.get("number")), lambda: github.get_issue(ps.owner, ps.name, issue["number"]))
        issue = {"number": issue.get("number"), "title": issue.get("title") if ok else "", "body": issue.get("body") if ok else "",
                 "html_url": _safe_url(issue.get("html_url"), repo), "labels": issue.get("labels") or [], "pull_request": None}
        return "issues", "", {**base, "action": action, "issue": issue}, not ok
    if kind == "IssueCommentEvent" and action == "created":
        issue, comment = dict(p.get("issue") or {}), dict(p.get("comment") or {})
        n = issue.get("number")
        i_ok = ps.trusted(("i", n), lambda: github.get_issue(ps.owner, ps.name, n))
        c_ok = ps.trusted(("c", comment.get("id")), lambda: github.get_comment(ps.owner, ps.name, comment["id"]))
        out_issue = {"number": n, "title": issue.get("title") if i_ok else "", "html_url": _safe_url(issue.get("html_url"), repo),
                     "labels": issue.get("labels") or [], "pull_request": issue.get("pull_request")}
        if not c_ok:
            return "silent"      # a stranger's comment is not told to the thread: each one would wake the worker
        return "issue_comment", "", {**base, "action": "created", "issue": out_issue, "comment": {"body": comment.get("body")}}, not i_ok
    if kind == "PullRequestEvent" and action in PULL_ACTIONS:
        pr = ps.pull(int((p.get("pull_request") or {}).get("number") or p.get("number") or 0))
        if pr is None:
            return None
        ok = pr.get("author_association") in TRUSTED
        out = {"number": pr.get("number"), "title": pr.get("title") if ok else "", "body": pr.get("body") if ok else "",
               "html_url": _safe_url(pr.get("html_url"), repo), "labels": pr.get("labels") or [], "merged": bool(pr.get("merged")) or action == "merged"}
        if action == "merged":
            action = "closed"       # a webhook says a merge is a close of a merged pull request; describe() and the merge settling read it so
        return "pull_request", "", {**base, "action": action, "number": out["number"], "pull_request": out}, not ok
    if kind == "PullRequestReviewEvent" and action == "created":
        review = dict(p.get("review") or {})
        etype = REVIEW_KINDS.get(str(review.get("state") or "").lower())
        pr = ps.pull(int((p.get("pull_request") or {}).get("number") or 0))
        if etype is None or pr is None:
            return None
        p_ok = pr.get("author_association") in TRUSTED
        r_ok = ps.trusted(("r", review.get("id")), lambda: github.get_review(ps.owner, ps.name, pr["number"], review["id"]))
        out = {"number": pr.get("number"), "title": pr.get("title") if p_ok else "", "html_url": _safe_url(pr.get("html_url"), repo),
               "labels": pr.get("labels") or [], "merged": bool(pr.get("merged"))}
        if not r_ok:
            return "silent"
        return "pull_request_review", etype, {**base, "action": "created", "pull_request": out, "review": {"content": review.get("body")}}, not p_ok
    return None


def thread_by_label(payload: dict) -> int | None:
    """The thread a pull request or issue names by its `thread:<id>` label. The link in a body is not read for GitHub."""
    for key in ("pull_request", "issue"):
        for label in (payload.get(key) or {}).get("labels") or []:
            m = hooks.LABEL_RE.match(str((label or {}).get("name") or "").strip())
            if m:
                return int(m.group(1))
    return None


def deliver(ws: dict, repo: str, e: dict, ps: Pass, replay: bool = False) -> str:
    """Post one event; the outcome in words for the log. Raises GitHubError when GitHub could not be asked. `replay`: the event is one the board
    missed (#1000): it is not announced, and it does not go into a completed thread."""
    built = build(ps, e)
    if built == "silent":
        return "ignored: from someone you do not know"
    if built is None:
        return "ignored"
    name, etype, payload, stranger = built
    told = hooks.describe(name, etype, payload)
    if told is None:
        return "ignored"
    what, excerpt = told
    tid = thread_by_label(payload)
    obj = payload.get("pull_request") or payload.get("issue") or {}
    issue = payload.get("issue") or {}
    if tid is None and issue and not issue.get("pull_request"):
        tid = hooks.known_thread("github", repo, issue["number"])      # the board's own record of an issue it announced
        if tid is not None and name == "issues" and payload["action"] == "opened":
            return "replayed"
    if tid is None:
        if replay:
            return "ignored: a missed event does not announce"
        if name == "issues" and payload["action"] == "opened":
            title = " ".join(str(issue.get("title") or "").split())[:TITLE_MAX] or f"opened by {payload['sender']['login']}, from someone you do not know"
            tid, why = hooks.announce("github", ws, repo, issue["number"], title, issue.get("html_url") or "")
            return "announced" if tid else "ignored: " + why
        return "ignored: no thread:<id> label"
    if stranger:
        what += " " + hooks.STRANGER_MARK
    res = hooks.post_event("github", repo, tid, what, excerpt, obj, payload, e.get("type", ""), str(e.get("id")), stranger, quiet=replay)
    return "ignored: " + res["ignored"] if res.get("ignored") else "replayed" if res.get("replayed") else "posted"


def _store(repo: str, **fields) -> None:
    with db._write_lock:
        c = db.conn()
        c.execute("INSERT OR IGNORE INTO github_poll (repo) VALUES (?)", (repo,))
        c.execute("UPDATE github_poll SET " + ", ".join(f"{k}=?" for k in fields) + " WHERE repo=?", (*fields.values(), repo))
        c.commit()


def _later(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _when(e: dict) -> tuple:
    """The order of events: by the time GitHub says they happened, then by id. Never by id alone: ids do not rise with time (#1000)."""
    return (str(e.get("created_at") or ""), int(e.get("id") or 0))


def _mark(repo: str, events) -> None:
    """Remember these events as handled."""
    rows = [(repo, str(e["id"]), str(e.get("created_at") or "")) for e in events if e.get("id") is not None]
    if rows:
        with db._write_lock:
            c = db.conn()
            c.executemany("INSERT OR IGNORE INTO github_seen (repo, event_id, created_at) VALUES (?,?,?)", rows)
            c.commit()


def _forget_old(repo: str, in_feed) -> None:
    """Drop the record of events older than two weeks, but never one the feed still holds: the feed keeps events for about three months, and an
    event forgotten while it is still in the feed would come back as new at every visit, oldest first (#1000)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    keep = [str(e["id"]) for e in in_feed if e.get("id") is not None]
    with db._write_lock:
        c = db.conn()
        c.execute("DELETE FROM github_seen WHERE repo=? AND created_at<? AND event_id NOT IN (%s)" % ",".join("?" * len(keep)), (repo, cutoff, *keep))
        c.commit()


def poll(ws: dict) -> str:
    """One visit of a workspace's GitHub repository. Returns the outcome stored for it: ok, missed, no_token, not_found,
    token_rejected, rate_limited or unreachable. Never raises."""
    repo = workspaces.repository(ws)
    row = db.conn().execute("SELECT * FROM github_poll WHERE repo=?", (repo,)).fetchone()
    now = db.now()
    if row and row["retry_at"] and row["retry_at"] > now:
        return row["outcome"]
    if row and row["polled_at"] and datetime.fromisoformat(row["polled_at"]) + timedelta(seconds=row["interval"]) > datetime.now(timezone.utc):
        return row["outcome"]       # GitHub asked for this long between visits
    ps = Pass(repo)
    try:
        got = github.get_events(ps.owner, ps.name, row["etag"] if row else "")
        if got["status"] == 304:
            _store(repo, polled_at=now, outcome="ok", retry_at=None, interval=got["interval"])
            return "ok"
        events = sorted(got["events"], key=_when)
        if row is None or not row["ready"]:         # the first read starts from now: GitHub's history is not replayed
            _mark(repo, events)
            _store(repo, etag=got["etag"], polled_at=now, outcome="ok", interval=got["interval"], ready=1)
            return "ok"
        seen = {r[0] for r in db.conn().execute("SELECT event_id FROM github_seen WHERE repo=?", (repo,))}
        replay = False
        if row["last_event_id"] and not seen:
            # a board from before #1000 kept the highest event id it had seen, which stopped it taking pull request events once a push went by.
            # Its place is the time of that event, if the feed still holds it: what is newer is replayed once (into threads that are not completed),
            # what is older is marked handled. If the feed no longer holds it, the board starts from now, as on a first visit.
            anchor = next((e for e in events if int(e.get("id") or 0) == row["last_event_id"]), None)
            cutoff = str(anchor.get("created_at") or "") if anchor else None
            old = [e for e in events if cutoff is None or str(e.get("created_at") or "") <= cutoff]
            _mark(repo, old)
            seen = {str(e["id"]) for e in old}
            replay = cutoff is not None
            _store(repo, last_event_id=0)
        fresh = [e for e in events if str(e.get("id")) not in seen]
        # more events than the pages read, and none of the ones read is known: some were never seen
        missed = not got["complete"] and bool(seen) and not any(str(e.get("id")) in seen for e in events)
        for e in fresh:
            try:
                deliver(ws, repo, e, ps, replay)
            except (github.GitHubError, _Budget):
                raise       # this event and the rest wait: they are not marked, so the next visit takes them
            except Exception as exc:       # one bad event must not stop the rest
                print(f"github: event {e.get('id')} of {repo} not posted: {type(exc).__name__}: {exc}", flush=True)
            _mark(repo, [e])
        _forget_old(repo, events)
        _store(repo, etag=got["etag"], polled_at=now, outcome="missed" if missed else "ok", retry_at=None, interval=got["interval"])
        return "missed" if missed else "ok"
    except _Budget as stop:
        # the rest wait: the feed is read again. When it was GitHub's hour running out, say so and wait for the renewal
        if stop.low:
            _store(repo, etag="", polled_at=now, outcome="rate_limited", retry_at=github.renews_at() or _later(600))
            return "rate_limited"
        _store(repo, etag="", polled_at=now, outcome="ok", retry_at=None)
        return "ok"
    except github.GitHubError as exc:
        why = exc.why
        if why == "not_found" and not github.token():
            why = "no_token"            # without a token a missing repository may be a private one
        _store(repo, polled_at=now, outcome=why, retry_at=_later(NOT_FOUND_WAIT) if why in ("not_found", "no_token", "token_rejected") else None)
        return why


def poll_all() -> dict:
    """Visit every active workspace whose repository is on GitHub. {repo: outcome}."""
    out = {}
    for w in db.conn().execute("SELECT * FROM workspaces WHERE repository_host='github' AND repository IS NOT NULL AND archived=0").fetchall():
        out[w["repository"]] = poll(dict(w))
    return out


def start(interval: int = 60) -> threading.Thread:
    """Poll inside the board, as a daemon thread, every `interval` seconds (never under a minute: GitHub asks for that)."""
    path = db.DB_PATH       # the thread ends when its database is replaced or removed (#1145)

    def loop():
        while True:
            time.sleep(max(60, interval))
            state = db.thread_state(path)
            if state == "stop":
                return
            if state == "skip":
                continue
            try:
                poll_all()
            except Exception as e:      # never let the thread die
                print(f"github: poll failed, will retry: {type(e).__name__}: {e}", flush=True)
    t = threading.Thread(target=loop, name="github-events", daemon=True)
    t.start()
    return t
