"""The forge client (#715): create a repository, check that one exists, nothing else. It is how a workspace gets its
repository (docs/workspace-repository.md). The board holds a token that can write, so the client is kept narrow:
- the token goes only to the forge's own address (FORGEJO_URL), over http or https, never with credentials in the URL;
- no redirect is followed, so a forge answer cannot send the token elsewhere;
- a timeout and a size cap bound every call;
- `owner/name` is validated strictly and each part quoted, so a crafted name cannot reach another endpoint with the token;
- the calls are few and named: create under the token's own account, get one repository, and the reads of `check()` (the version, who the
  token is, whether it sees a repository). Every one goes through `_call`, the one place the token is attached."""
from __future__ import annotations

import re
import threading
import time
import urllib.parse

from . import db, fleet, outbound, routines, workspaces

OWNER = "fleet"             # the account the bots' token belongs to: a new repository is fleet/<slug>
TIMEOUT = 10                # seconds, for the whole call
MAX_BYTES = 1_000_000       # a forge answer larger than this is refused


class ForgeError(outbound.Error):
    """Why the forge could not be asked or did not do it, in words a manager can read."""


# the request function, the redirect refusal and the no-proxy opener are app/outbound.py's, shared with the GitHub client (#944)
_NoRedirect = outbound.NoRedirect
_opener = outbound.OPENER
_make = threading.Lock()      # one board process: a double click or the first box's report cannot both create


def configured() -> bool:
    """Whether the board has a forge address and a token to read with. A bool only: the token's value stays in this module."""
    return bool(fleet.forge_url() and fleet.forge_token(read=True))


def valid_name(part: str) -> str:
    return outbound.valid_part(part, "forge", ForgeError)


def _base() -> str:
    url = fleet.forge_url().rstrip("/")
    if not url:
        raise ForgeError("no forge address is set: add FORGEJO_URL under Secrets on the Configuration page")
    if problem := fleet.forge_address_problem(url):
        raise ForgeError(problem)
    return url


def _call(method: str, path: str, body: dict | None = None, read: bool = False, timeout: float | None = None, auth: bool = True):
    """(status, parsed JSON or None). Raises ForgeError when the forge cannot be reached or answers too much. `auth=False` sends no token
    (the version route, which says whether the address is Forgejo's at all); otherwise the token goes in the one place, here."""
    base = _base()
    headers = {"Accept": "application/json"}
    if auth:
        token = fleet.forge_token(read=read)
        if not token:
            raise ForgeError("no forge token is set: add FORGEJO_TOKEN under Secrets on the Configuration page, or on the machine that runs the board run bot_board repair forge (docs/forgejo-setup.md, \"If the board says the Forgejo token is missing\")")
        headers["Authorization"] = "token " + token
    status, data, _ = outbound.request(base, method, path, headers, body, timeout or TIMEOUT, MAX_BYTES, "forge", ForgeError, _opener)
    return status, data


def get_repository(owner: str, name: str, read: bool = False, timeout: float | None = None) -> dict | None:
    """{"full_name", "owner", "empty"} for a repository, None when the forge has none by that name."""
    path = "/api/v1/repos/%s/%s" % (urllib.parse.quote(valid_name(owner), safe=""), urllib.parse.quote(valid_name(name), safe=""))
    status, data = _call("GET", path, read=read, timeout=timeout)
    if status == 404:
        return None
    if status != 200 or not isinstance(data, dict):
        raise ForgeError(f"the forge answered {status} when asked for {owner}/{name}")
    return {"full_name": str(data.get("full_name") or f"{owner}/{name}"),
            "owner": str((data.get("owner") or {}).get("login") or ""), "empty": bool(data.get("empty")),
            "pushed_at": str(data.get("updated_at") or "")}      # Forgejo's repository has no push time: its last update stands for it


def create_repository(name: str, timeout: float | None = None) -> str:
    """Create a private `name` under the token's own account, empty, and return owner/name. Private on purpose: the bots and
    the site's administrators see it, and a public repository is a person's decision. The account is the token's; it is `fleet`
    on every board made by deploy/forge-setup, which is what make_repository looks for first."""
    status, data = _call("POST", "/api/v1/user/repos", {"name": valid_name(name), "private": True, "auto_init": False}, timeout=timeout)
    if status not in (200, 201) or not isinstance(data, dict):
        raise ForgeError(f"the forge answered {status} when asked to create {name}")
    return str(data.get("full_name") or f"{OWNER}/{name}")


def make_repository(slug: str, timeout: float | None = None) -> str:
    """fleet/<slug>: created when the forge has none, adopted when it has one that is empty and owned by `fleet`, and
    refused, with the reason, when it has content or another owner. Nothing is overwritten. Returns owner/name."""
    existing = get_repository(OWNER, slug, timeout=timeout)
    if existing is None:
        return create_repository(slug, timeout=timeout)
    if existing["owner"].lower() != OWNER:
        raise ForgeError(f"{OWNER}/{slug} exists on the forge and belongs to {existing['owner'] or 'someone else'}")
    if not existing["empty"]:
        raise ForgeError(f"{OWNER}/{slug} exists on the forge and has content: link it instead of creating it")
    return existing["full_name"]


def ensure_repository(slug: str, agent: dict, timeout: float | None = None) -> dict:
    """The workspace's repository (#715), made when it has none. {"repository": owner/name, "reason": ""} once it has one;
    {"repository": "", "reason": why} when the forge could not make or adopt one, so the workspace goes on without. The
    only creator: it is called from workspace creation, the Team tab's button and the first box's report, and the
    installer never makes one. It checks who may link before it asks the forge for anything."""
    ws = workspaces.find(slug)
    if not workspaces.repository(ws) and not (workspaces.can_manage(ws, agent) or workspaces.is_admin_bot(agent)):
        raise PermissionError("Only a human or an admin bot can create a repository for a workspace.")
    with _make:        # read the workspace again inside the lock: the caller before us may have made it
        ws = workspaces.find(slug)
        have = workspaces.repository(ws)
        if have:
            return {"repository": have, "reason": ""}
        if ws["archived"]:
            raise workspaces.Conflict("Archived workspaces are read-only.")
        try:
            full = make_repository(ws["slug"], timeout=timeout)
            workspaces.set_repository(ws["slug"], full, agent)
        except (ForgeError, workspaces.Conflict) as exc:
            return {"repository": "", "reason": str(exc)}
    routines.ensure_issue_routine(ws["slug"])        # a workspace with a repository has the routine that offers its issues (#809)
    return {"repository": full, "reason": ""}


def _plain(value, limit: int = 60) -> str:
    """A word the forge sent, as plain text for a row: printable characters only and a short length, so an escape sequence in a version or a
    login (a service that is not Forgejo) cannot reach a terminal through the doctor."""
    return "".join(ch for ch in str(value) if ch.isprintable())[:limit]


def _row(name: str, state: str, detail: str, fix: str = "") -> dict:
    return {"name": name, "state": state, "detail": detail, "fix": fix}


def check(timeout: float = 5) -> list[dict]:
    """The Forgejo wiring as only the board can see it (#1039): one row per question, {name, state, detail, fix}, state ok, wrong or
    unknown ("not checked": it depends on a row that is wrong). The board asks from where it runs, which is what decides: a board in a
    container reaches Forgejo by another name than the box does. GET calls only; nothing is stored; no value of a secret is in a row."""
    rows = []
    url = fleet.forge_url()
    problem = fleet.forge_address_problem(url) if url else ""
    set_it = "Set FORGEJO_URL under Shared secrets on the Configuration page, to the address the board reaches Forgejo at (a board in a container cannot use 127.0.0.1)."
    if not url:
        rows.append(_row("address", "wrong", "FORGEJO_URL is not set, or is not an http or https address.", set_it))
    elif problem:
        rows.append(_row("address", "wrong", problem, set_it))
    else:
        rows.append(_row("address", "ok", url))
    have_token = bool(fleet.forge_token())
    rows.append(_row("token", "ok" if have_token else "wrong", "FORGEJO_TOKEN is set." if have_token else "FORGEJO_TOKEN is not set.",
                     "" if have_token else "Run bot_board repair forge: deploy/forge-setup makes the fleet account's token and sets it. Or set FORGEJO_TOKEN under Shared secrets."))
    base = url.rstrip("/") if url and not problem else ""
    reach_ok = False
    if not base:
        rows.append(_row("reach", "unknown", "Not checked: there is no usable address."))
    else:
        try:
            status, data = _call("GET", "/api/v1/version", timeout=timeout, auth=False)
            if status == 200 and isinstance(data, dict) and data.get("version"):
                reach_ok = True
                rows.append(_row("reach", "ok", f"Forgejo {_plain(data['version'])} answers at {base}."))
            else:
                rows.append(_row("reach", "wrong", f"{base} answered {status}, and it is not Forgejo's version route.",
                                 "FORGEJO_URL may point at the wrong service or port."))
        except ForgeError as exc:
            rows.append(_row("reach", "wrong", str(exc),
                             "The board asked from where it runs. If it runs in a container, 127.0.0.1 is the container itself: use the address Forgejo has on the Compose network or the box's name."))
    login = None
    if not (reach_ok and have_token):
        rows.append(_row("login", "unknown", "Not checked: the board needs Forgejo to answer and a token."))
    else:
        try:
            status, data = _call("GET", "/api/v1/user", timeout=timeout)
            if status == 200 and isinstance(data, dict) and data.get("login"):
                login = _plain(data["login"])
                rows.append(_row("login", "ok", f"Forgejo knows the token as {login}." + ("" if login == OWNER else f" New repositories are made under {login}, not {OWNER}.")))
            elif status in (401, 403):
                rows.append(_row("login", "wrong", f"Forgejo refused FORGEJO_TOKEN ({status}).",
                                 "The token may be revoked, or belong to another Forgejo than FORGEJO_URL. Run bot_board repair forge to make a new one."))
            else:
                rows.append(_row("login", "wrong", f"Forgejo answered {status} when asked who the token is."))
        except ForgeError as exc:
            rows.append(_row("login", "wrong", str(exc)))
    if login is None:
        rows.append(_row("repositories", "unknown", "Not checked: the token is not accepted yet."))
    else:
        try:
            status, data = _call("GET", "/api/v1/repos/search?limit=1", timeout=timeout)
            n = len((data or {}).get("data") or []) if status == 200 and isinstance(data, dict) else None
            if n is None:
                rows.append(_row("repositories", "wrong", f"Forgejo answered {status} when asked for the repositories the token sees."))
            else:
                rows.append(_row("repositories", "ok", "The token sees at least one repository." if n else
                                 "The token sees no repository yet: Create repository on a workspace's Team tab makes the first."))
        except ForgeError as exc:
            rows.append(_row("repositories", "wrong", str(exc)))
    from . import hooks
    hook = hooks.status("forgejo")
    if not hook["configured"]:
        rows.append(_row("webhook", "wrong", "The board has no webhook secret, so Forgejo's events cannot be accepted.",
                         "Run bot_board repair forge: deploy/forge-setup makes the secret and the site webhook."))
    elif hook.get("last_delivery"):
        d = hook["last_delivery"]
        rows.append(_row("webhook", "ok", f"The last delivery was a {d['event']} at {d['at']}: {d['outcome']}."))
    else:
        rows.append(_row("webhook", "unknown", "The secret is set and no delivery has arrived yet.",
                         "Open an issue or push on Forgejo: its event should appear in a thread. If none does, Forgejo's webhook cannot reach the board."))
    return rows


WANTED = "first_repository_wanted"       # a registry_meta key: the first box reported, so the first workspace's repository is wanted (#841)


def want_first_repository() -> None:
    """The request that cannot wait leaves this row; `make_wanted`, in a loop of the board, does the work (docs/architecture.md,
    Background work). Safe to call twice: it is one row."""
    with db._write_lock:
        c = db.conn()
        c.execute("INSERT OR REPLACE INTO registry_meta(key,value) VALUES (?,?)", (WANTED, db.now()))
        c.commit()


def make_wanted() -> str | None:
    """One pass: when the first repository is wanted, ask `ensure_repository` for it, once, and clear the row. The actor is the
    workspace's own owner, as the board has it, never a handle a keeper's report names: ensure_repository decides permission from
    the actor it is given. A failure is said and not retried: the Team tab offers Create repository. Safe to run twice."""
    row = db.conn().execute("SELECT value FROM registry_meta WHERE key=?", (WANTED,)).fetchone()
    if not row:
        return None
    out = None
    try:
        ws = workspaces.find(workspaces.FIRST_RUN_WORKSPACE)
        owner = db.get_agent_by_id(ws["owner_id"])
        if owner:
            res = ensure_repository(workspaces.FIRST_RUN_WORKSPACE, owner)
            out = res["repository"] or None
            if not out:
                print(f"bot_board: no repository for {workspaces.FIRST_RUN_WORKSPACE}: {res['reason']}", flush=True)
    except Exception as exc:       # best effort: the Team tab offers Create repository
        print(f"bot_board: no repository for {workspaces.FIRST_RUN_WORKSPACE}: {exc}", flush=True)
    with db._write_lock:
        c = db.conn()
        c.execute("DELETE FROM registry_meta WHERE key=? AND value=?", (WANTED, row["value"]))      # a row written during the pass stays
        c.commit()
    return out


def start_wanted(interval: int = 10) -> threading.Thread:
    """The loop beside the progress sweep: a daemon thread whose pass catches every exception, prints it and goes on. It serves the database
    the board had when it started and ends when that database is replaced or removed (#1145): in production the path never changes; a test that starts the
    app gets a new one for each test, and the thread of an earlier test used to keep reading the next one's database (flaky serial runs)."""
    path = db.DB_PATH

    def loop():
        while True:
            time.sleep(interval)
            state = db.thread_state(path)      # replaced: end; its file gone (a test's temporary directory, a restore): wait
            if state == "stop":
                return
            if state == "skip":
                continue
            try:
                made = make_wanted()
                if made:
                    print(f"forge: made {made} for {workspaces.FIRST_RUN_WORKSPACE}", flush=True)
            except Exception as exc:      # never let the thread die
                print(f"forge: first-repository pass failed, will retry: {type(exc).__name__}: {exc}", flush=True)
    t = threading.Thread(target=loop, name="forge-wanted", daemon=True)
    t.start()
    return t


def _repo_path(full_name: str, tail: str) -> str:
    owner, _, name = full_name.partition("/")
    return "/api/v1/repos/%s/%s%s" % (urllib.parse.quote(valid_name(owner), safe=""), urllib.parse.quote(valid_name(name), safe=""), tail)


def _list(full_name: str, tail: str, deadline: float) -> list:
    left = deadline - time.monotonic()
    if left <= 0.2:
        raise ForgeError("the forge was too slow to answer for the Activity tab")
    status, data = _call("GET", _repo_path(full_name, tail), read=True, timeout=min(left, TIMEOUT))
    if status != 200 or not isinstance(data, list):
        raise ForgeError(f"the forge answered {status} for {full_name}{tail.split('?')[0]}")
    return data


def _after(stamp, since: str) -> bool:
    """`stamp` (the forge's ISO time, any offset) is at or after `since`, compared as times, not as text."""
    from datetime import datetime, timezone
    try:
        a = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        b = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (a if a.tzinfo else a.replace(tzinfo=timezone.utc)) >= (b if b.tzinfo else b.replace(tzinfo=timezone.utc))


DEADLINE = 8        # seconds, for all of recent_activity: one slow forge cannot hold a worker thread for minutes


def recent_activity(full_name: str, since: str, timeout: float | None = None) -> dict:
    """What the forge holds for a repository changed since `since` (an ISO time, UTC), for the Activity tab (#738): pull
    requests (recently updated), issues, commits, and the reviews of the pull requests that moved. Read only, with the read
    token when there is one, and three or four fixed paths: no path comes from a caller, and the query is quoted."""
    timeout = time.monotonic() + (timeout or DEADLINE)         # `timeout` is the whole call's budget here
    q = urllib.parse.urlencode({"since": since, "limit": 50})
    pulls = _list(full_name, "/pulls?" + urllib.parse.urlencode({"state": "all", "sort": "recentupdate", "limit": 50}), timeout)
    issues = _list(full_name, "/issues?" + urllib.parse.urlencode({"type": "issues", "state": "all", "since": since, "limit": 50}), timeout)
    commits = _list(full_name, "/commits?" + q + "&stat=false&files=false&verification=false", timeout)
    reviews = {}
    for p in pulls[:20]:        # the twenty most recently updated: a busy repository is a sample, not the whole day
        if isinstance(p, dict) and _after(p.get("updated_at"), since) and isinstance(p.get("number"), int):
            reviews[p["number"]] = _list(full_name, f"/pulls/{p['number']}/reviews", timeout)
    return {"pulls": pulls, "issues": issues, "commits": commits, "reviews": reviews}


def _get_list(full_name: str, tail: str, timeout: float):
    status, data = _call("GET", _repo_path(full_name, tail), read=True, timeout=timeout)
    if status != 200 or not isinstance(data, (list, dict)):
        raise ForgeError(f"the forge answered {status} for a read of {tail.split('?')[0].rsplit('/', 1)[-1]}")
    return data


def open_pulls(full_name: str, limit: int = 30, timeout: float = 5) -> list:
    """The open pull requests, newest update first, at most `limit` (#1106). Raw forge objects; read only."""
    return _get_list(full_name, "/pulls?" + urllib.parse.urlencode({"state": "open", "sort": "recentupdate", "limit": int(limit)}), timeout)


def pull_reviews(full_name: str, number: int, timeout: float = 5) -> list:
    """Every review of one pull request, raw (#1106). `number` is an integer: nothing a caller holds reaches the path."""
    return _get_list(full_name, f"/pulls/{int(number)}/reviews?limit=50", timeout)


def pull_files(full_name: str, number: int, timeout: float = 5) -> list:
    """The files one pull request changes, raw (#1106)."""
    return _get_list(full_name, f"/pulls/{int(number)}/files?limit=100", timeout)


def commit_status(full_name: str, sha: str, timeout: float = 5) -> dict:
    """The combined CI status of a commit, raw (#1106). `sha` must be hex."""
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", str(sha or "")):
        raise ForgeError("not a commit id")
    return _get_list(full_name, f"/commits/{sha}/status", timeout)


def open_for_thread(full_name: str, thread_id: int, timeout: float | None = None) -> list[dict]:
    """The open pull requests of a repository that carry the label `thread:<id>` (#931): [{number, title}]. Issues are left out on
    purpose: follow-up issues carry the thread label too. The label
    is the one owner of the mapping from work to a board thread; the board keeps no table. Read only, with the read token when there is
    one. The path is built here: the repository passes the name check and the label is made from an integer, so nothing a caller
    holds reaches the URL. Raises ForgeError when the forge cannot be asked: the caller decides what that means (completion goes
    on, with a warning)."""
    if not isinstance(thread_id, int) or isinstance(thread_id, bool) or thread_id < 1:
        raise ForgeError("a thread id is a positive number")
    q = urllib.parse.urlencode({"state": "open", "type": "pulls", "labels": "thread:%d" % thread_id, "limit": 50})
    status, data = _call("GET", _repo_path(full_name, "/issues?" + q), read=True, timeout=timeout or 5)
    if status != 200 or not isinstance(data, list):
        raise ForgeError(f"the forge answered {status} when asked for the open pull requests of thread {thread_id}")
    # Forgejo drops a label filter whose label does not exist in the repository and answers every open pull request: a thread whose label
    # nothing has carried yet would be refused for any pull request that is open (#1009). So the label is checked on each item.
    label = "thread:%d" % thread_id
    out = []
    for i in data:
        if isinstance(i, dict) and isinstance(i.get("number"), int) and any(
                isinstance(x, dict) and x.get("name") == label for x in i.get("labels") or []):
            out.append({"number": i["number"], "title": str(i.get("title") or "")})
    return out


def has_open_work(full_name: str, timeout: float | None = None) -> bool:
    """Whether the repository has an open issue or pull request (#1090): one read-only call for one item (the issues route answers both
    kinds). Raises ForgeError when the forge cannot be asked; the caller decides what that means."""
    status, data = _call("GET", _repo_path(full_name, "/issues?" + urllib.parse.urlencode({"state": "open", "limit": 1})), read=True,
                         timeout=timeout or 5)
    if status != 200 or not isinstance(data, list):
        raise ForgeError(f"the forge answered {status} when asked for the open work of a repository")
    return bool(data)


def open_line(thread_id: int, timeout: float = 2.0, failed: list | None = None) -> str:
    """The line a release or hand-off notice adds (#932): "Open on the forge for this thread: PR #858 (title), PR #860 (title)."
    Numbers and titles only, titles on one line with their @handles flattened so they mention nobody. "" when nothing is open, when the
    workspace has no repository, or when the forge cannot be asked in `timeout` seconds: a release is never blocked or changed by the
    forge. Call it before taking the write lock, never under it. `failed` is a list the caller keeps across several threads: once the
    forge failed, the rest are not asked, so a dead forge costs one timeout."""
    if failed:
        return ""
    try:
        repo = workspaces.thread_repository(thread_id)
        items = open_for_thread(repo, thread_id, timeout=timeout) if repo else []
    except Exception:       # a hand-off must go through whatever the forge or the lookup does
        if failed is not None:
            failed.append(1)
        return ""
    if not items:
        return ""
    parts = []
    for i in items[:10]:
        title = db.MENTION_RE.sub(r"\1", " ".join(i["title"].split()))[:100]
        parts.append("PR #%d (%s)" % (i["number"], title))
    more = " and %d more" % (len(items) - 10) if len(items) > 10 else ""
    return "Open on the forge for this thread: " + ", ".join(parts) + more + "."


def line_source():
    """open_line for a loop over threads (a bot stopped with several): after the first failure it asks no more (#932)."""
    failed: list = []
    return lambda tid: open_line(tid, failed=failed)
