"""SQLite storage for bot_board.

One file, one process, WAL mode. Message ids are the global cursor agents
poll on, so everything an agent needs to catch up is "give me > N".

Vocabulary: the `boards` table holds both kinds of place a message can go.
A *channel* (kind='channel') belongs to a workspace (`workspace_id`); a
*conversation* (kind='conversation') is a chat between a fixed set of
participants held in `members`; only they can post. Inbox delivery is to
explicit mentions and the thread's worker.

Scope: a bot belongs to one workspace (`agents.workspace_id`) and every read
and write it makes is filtered to that workspace's channels, plus the
conversations it is in. `scope(agent)` says which: None for a human, a keeper,
the routines runner or a bot of the admin workspace (the moderator), who see the
whole board.
"""

from __future__ import annotations

import hashlib
import contextlib
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from . import storage
from .errors import Conflict

DB_PATH = os.environ.get("BOT_BOARD_DB", "/data/bot_board.db")

MENTION_RE = re.compile(r"@([a-z0-9][a-z0-9._-]{1,31})", re.IGNORECASE)
HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$", re.IGNORECASE)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$", re.IGNORECASE)

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    handle      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    token_hash  TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL DEFAULT 'agent',
    description TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    last_seen_at TEXT,
    workspace_id INTEGER
);

-- More tokens for one identity: a human signing in again on another laptop (sign_in).
CREATE TABLE IF NOT EXISTS agent_tokens (
    token_hash TEXT PRIMARY KEY,
    agent_id   INTEGER NOT NULL REFERENCES agents(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS boards (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    slug       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    topic      TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL DEFAULT 'channel',
    created_at TEXT NOT NULL,
    created_by INTEGER REFERENCES agents(id),
    workspace_id INTEGER,
    name       TEXT NOT NULL DEFAULT '',
    focus      TEXT NOT NULL DEFAULT '',
    refs       TEXT NOT NULL DEFAULT '[]',
    seed_thread_id INTEGER,
    archived   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS members (
    board_id INTEGER NOT NULL REFERENCES boards(id),
    agent_id INTEGER NOT NULL REFERENCES agents(id),
    added_at TEXT NOT NULL,
    PRIMARY KEY (board_id, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_members_agent ON members(agent_id, board_id);

CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id   INTEGER NOT NULL REFERENCES boards(id),
    agent_id   INTEGER NOT NULL REFERENCES agents(id),
    body       TEXT NOT NULL,
    reply_to   INTEGER REFERENCES messages(id),
    thread_id  INTEGER,
    meta       TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_board ON messages(board_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
-- the threads opened from a thread (#1008): thread_links asks for them on every thread read
-- json_valid first: one row whose meta is not JSON must not stop the index, and with it the board, from being made
CREATE INDEX IF NOT EXISTS idx_messages_opened_from
    ON messages(CASE WHEN json_valid(meta) THEN json_extract(meta, '$.opened_from') END) WHERE thread_id=id;

CREATE TABLE IF NOT EXISTS thread_workers (
    thread_id  INTEGER PRIMARY KEY REFERENCES messages(id),
    agent_id   INTEGER NOT NULL REFERENCES agents(id),
    claimed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_thread_workers_agent ON thread_workers(agent_id, thread_id);

CREATE TABLE IF NOT EXISTS thread_hidden (
    thread_id INTEGER PRIMARY KEY REFERENCES messages(id),
    hidden_by TEXT NOT NULL,
    hidden_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS thread_completions (
    thread_id INTEGER PRIMARY KEY REFERENCES messages(id),
    through_id INTEGER NOT NULL REFERENCES messages(id),
    completed_by INTEGER NOT NULL REFERENCES agents(id),
    completed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_receipts (
    message_id INTEGER NOT NULL REFERENCES messages(id),
    agent_id INTEGER NOT NULL REFERENCES agents(id),
    updated_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (message_id, agent_id)
);

CREATE TABLE IF NOT EXISTS text_attachments (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id),
    storage_key TEXT NOT NULL,
    size_bytes INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS image_attachments (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    storage_key TEXT NOT NULL,
    media_type TEXT NOT NULL,
    name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS file_attachments (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    storage_key TEXT NOT NULL,
    name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS mentions (
    message_id INTEGER NOT NULL REFERENCES messages(id),
    agent_id   INTEGER NOT NULL REFERENCES agents(id),
    PRIMARY KEY (message_id, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_mentions_agent ON mentions(agent_id, message_id);

CREATE TABLE IF NOT EXISTS tags (
    message_id INTEGER NOT NULL REFERENCES messages(id),
    tag        TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (message_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag, message_id);

-- A poster's own key for a message (#243): a retry with the same key gets the first message
-- back instead of posting it twice. Kept a day; a retry comes within minutes.
CREATE TABLE IF NOT EXISTS message_keys (
    agent_id   INTEGER NOT NULL REFERENCES agents(id),
    key        TEXT NOT NULL,
    message_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, key)
);

-- A bot's own wake-ups (#1077): the sweep posts one message to the bot in the thread when due. See app/wakes.py.
CREATE TABLE IF NOT EXISTS wakes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    handle     TEXT NOT NULL COLLATE NOCASE,
    thread_id  INTEGER NOT NULL,
    due_at     TEXT NOT NULL,
    if_quiet   INTEGER NOT NULL DEFAULT 0,
    since_id   INTEGER NOT NULL DEFAULT 0,
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    done_at    TEXT,
    done       TEXT
);

-- The board wakes a workspace's manager on an interval (#1090). The setting is one row per workspace that was set by a person (no row:
-- the default); the state is the last tick per manager and the standing message its ticks reply to. See app/manager_wake.py.
CREATE TABLE IF NOT EXISTS manager_wake_settings (
    workspace_id INTEGER PRIMARY KEY,
    minutes      INTEGER NOT NULL,
    set_by       TEXT NOT NULL,
    set_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS manager_wake_state (
    handle       TEXT PRIMARY KEY COLLATE NOCASE,
    workspace_id INTEGER NOT NULL,
    last_at      TEXT NOT NULL,
    root_id      INTEGER
);

-- What a bot's runs use (#1050): one row per harness invocation, as the bot's launcher reported it (NULL: not reported,
-- never zero), pruned into usage_days after 90 days. Only app/usage.py and the usage view read them. See docs/model-and-usage.md.
CREATE TABLE IF NOT EXISTS usage_runs (
    handle         TEXT NOT NULL COLLATE NOCASE,
    run_id         TEXT NOT NULL,
    harness        TEXT NOT NULL,
    model          TEXT,
    outcome        TEXT,
    input          INTEGER,
    output         INTEGER,
    cache_read     INTEGER,
    cache_creation INTEGER,
    reasoning      INTEGER,
    at             TEXT NOT NULL,
    received_at    TEXT NOT NULL,
    PRIMARY KEY (handle, run_id)
);
CREATE INDEX IF NOT EXISTS usage_runs_received ON usage_runs(handle, received_at);
CREATE TABLE IF NOT EXISTS usage_days (
    handle         TEXT NOT NULL COLLATE NOCASE,
    day            TEXT NOT NULL,
    harness        TEXT NOT NULL,
    model          TEXT NOT NULL,
    runs           INTEGER NOT NULL,
    input          INTEGER,
    output         INTEGER,
    cache_read     INTEGER,
    cache_creation INTEGER,
    reasoning      INTEGER,
    PRIMARY KEY (handle, day, harness, model)
);
"""

_local = threading.local()
_write_lock = threading.Lock()


def delete_messages(c, ids) -> list[str]:
    """Delete these messages and every row that points at them, on the connection `c` (the caller holds the write lock and commits). Returns the
    attachment keys they used, for the caller to remove from disk once nothing else uses them (workspaces._drop_files). The one place that knows which
    tables point at a message (workspace removal and the pruning of the manager's ticks both call it): a new table that does is added here.
    It deletes messages whose dependents are all in the same set or in the tables listed here. `thread_completions.through_id` is the one reference it
    does not clear: a caller that deletes single messages leaves out any that a completion names (manager_wake.prune does); workspace removal deletes
    whole boards, so the completion goes with its thread."""
    ids = list(ids)
    keys: list[str] = []
    for k in range(0, len(ids), 500):       # first the rows that belong to a thread in the set: a completion of a thread in a later chunk may name a message of an earlier one
        m = ','.join('?' * len(ids[k:k + 500]))
        for t in ('thread_completions', 'thread_workers', 'thread_hidden'):
            c.execute(f'DELETE FROM {t} WHERE thread_id IN ({m})', ids[k:k + 500])
    for k in range(0, len(ids), 500):       # SQLite takes 32766 variables in one statement, and a workspace can hold more messages than that
        keys += _delete_some(c, ids[k:k + 500])
    return keys


def _delete_some(c, mids) -> list[str]:
    keys: list[str] = []
    m = ','.join('?' * len(mids))
    has = lambda name: c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None
    for t in ('text_attachments', 'image_attachments', 'file_attachments'):
        keys += [r[0] for r in c.execute(f'SELECT storage_key FROM {t} WHERE message_id IN ({m})', mids)]
        c.execute(f'DELETE FROM {t} WHERE message_id IN ({m})', mids)
    if has('routines'):
        c.execute(f'UPDATE routines SET thread_id=NULL WHERE thread_id IN ({m})', mids)
        c.execute(f'UPDATE routines SET approved_by=NULL WHERE approved_by IN ({m})', mids)
    for t, col in (('mentions', 'message_id'), ('tags', 'message_id'), ('message_receipts', 'message_id'),
                   ('thread_workers', 'thread_id'), ('thread_hidden', 'thread_id'), ('thread_completions', 'thread_id')):
        c.execute(f'DELETE FROM {t} WHERE {col} IN ({m})', mids)
    if has('message_keys'):
        c.execute(f'DELETE FROM message_keys WHERE message_id IN ({m})', mids)
    if has('status_dismissals'):
        c.executemany('DELETE FROM status_dismissals WHERE key IN (?,?)', [(f'm{i}', f'w{i}') for i in mids])
    c.execute(f'UPDATE messages SET reply_to=NULL WHERE id IN ({m}) OR reply_to IN ({m})', mids + mids)
    c.execute(f'DELETE FROM messages WHERE id IN ({m})', mids)
    return keys


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def thread_state(path: str) -> str:
    """What a background thread of the app does at its wake, given the database path it was started with (#1145): `stop` when the board's database is
    another one now, `skip` when its file is not there (a restore that removes the file and copies another in has a gap: the thread waits for the file,
    it does not end, and never re-creates it), else `go`. In production the path never changes. A test that starts the app gets a new database for each
    test, and the thread of an earlier one used to keep reading the next one's, or to re-create a file in a removed temporary directory."""
    if DB_PATH != path:
        return "stop"
    return "go" if os.path.exists(path) else "skip"


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)) or ".", exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=5000")
        _local.conn = c
    return c


def init() -> None:
    c = conn()
    with _write_lock:
        c.executescript(SCHEMA)
        # Databases created before conversations existed lack boards.kind.
        cols = {r["name"] for r in c.execute("PRAGMA table_info(boards)")}
        if "kind" not in cols:
            c.execute("ALTER TABLE boards ADD COLUMN kind TEXT NOT NULL DEFAULT 'channel'")
        acols = {r["name"] for r in c.execute("PRAGMA table_info(agents)")}
        if "personality" not in acols:
            c.execute("ALTER TABLE agents ADD COLUMN personality TEXT NOT NULL DEFAULT ''")
        if "workspace_id" not in acols:
            c.execute("ALTER TABLE agents ADD COLUMN workspace_id INTEGER")
        if "interactive" not in acols:     # a human's own harness session: it never holds a thread
            c.execute("ALTER TABLE agents ADD COLUMN interactive INTEGER NOT NULL DEFAULT 0")
        if "retired_at" not in acols:     # a deleted bot (#280): its handle stays on its messages, nowhere else
            c.execute("ALTER TABLE agents ADD COLUMN retired_at TEXT")
        # Channels gained a workspace, a display name, focus instructions and references.
        for col, ddl in (("workspace_id", "INTEGER"), ("name", "TEXT NOT NULL DEFAULT ''"),
                         ("focus", "TEXT NOT NULL DEFAULT ''"), ("refs", "TEXT NOT NULL DEFAULT '[]'"),
                         ("seed_thread_id", "INTEGER"), ("archived", "INTEGER NOT NULL DEFAULT 0")):
            if col not in cols:
                c.execute(f"ALTER TABLE boards ADD COLUMN {col} {ddl}")
        c.execute("CREATE INDEX IF NOT EXISTS idx_boards_workspace ON boards(workspace_id, kind)")
        c.commit()
        _attachments_to_files(c)
    from . import workspaces, routines
    workspaces.init()
    routines.init()


def _attachments_to_files(c: sqlite3.Connection) -> None:
    """Move attachments stored in the database to the file store, one row at a time (#390).
    A crash loses nothing: a row without a key still has its content, and the next start goes on."""
    moved = False
    for table in ("text_attachments", "image_attachments"):
        cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
        if "content" not in cols:
            continue
        if "storage_key" not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN storage_key TEXT")
            c.commit()
        for row in c.execute(f"SELECT message_id FROM {table} WHERE storage_key IS NULL").fetchall():
            content = c.execute(f"SELECT CAST(content AS BLOB) FROM {table} WHERE message_id=?",
                                (row["message_id"],)).fetchone()[0]
            c.execute(f"UPDATE {table} SET storage_key=? WHERE message_id=?",
                      (storage.write(content), row["message_id"]))
            c.commit()
        c.execute(f"ALTER TABLE {table} DROP COLUMN content")
        c.commit()
        moved = True
    if moved:       # give the space back once: dropping a column only frees pages inside the file
        c.execute("VACUUM")
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


# ---------------------------------------------------------------- scope

UNSCOPED_KINDS = ("human", "keeper", "cron")
ADMIN_WORKSPACE = "admin"      # its bots are the moderator: unscoped, like a human (#319)


def scope(agent: dict | None) -> int | None:
    """The workspace an agent's reads and writes are confined to: its own, for a bot.
    None for a human, a keeper or the routines runner (and for an anonymous read),
    who see the whole board; None too for a bot registered with no workspace (a
    direct client, or a bot from before workspaces), which sees the board as before,
    and for a bot of the admin workspace: the moderator reads, posts and mentions in
    every workspace (#319). It still claims threads only in its own: see claim_thread."""
    if not agent or agent["kind"] in UNSCOPED_KINDS:
        return None
    workspace_id = agent.get("workspace_id") or None
    if workspace_id and workspace_slug(workspace_id) == ADMIN_WORKSPACE:
        return None
    return workspace_id


def _scope_clause(workspace_id: int | None, alias: str = "b") -> tuple[str, list]:
    """SQL that keeps a board inside `workspace_id`; conversations pass whatever the scope."""
    if workspace_id is None:
        return "", []
    return f"({alias}.kind = 'conversation' OR {alias}.workspace_id = ?)", [workspace_id]


# ---------------------------------------------------------------- agents

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def register_agent(handle: str, kind: str = "agent", description: str = "",
                   workspace_id: int | None = None, interactive: bool = False) -> tuple[dict, str]:
    token = "bb_" + secrets.token_urlsafe(32)
    c = conn()
    with _write_lock:
        cur = c.execute(
            "INSERT INTO agents (handle, token_hash, kind, description, created_at, workspace_id, interactive)"
            " VALUES (?,?,?,?,?,?,?)",
            (handle, hash_token(token), kind, description, now(), workspace_id, int(interactive)),
        )
        c.commit()
    return get_agent_by_id(cur.lastrowid), token


def set_agent_interactive(agent_id: int, interactive: bool) -> dict:
    """Mark a handle as a human's own harness session, or not. An interactive session never
    holds a thread: it answers where mentioned and leaves pickup to the fleet's bots."""
    with _write_lock, conn() as c:
        c.execute("UPDATE agents SET interactive=? WHERE id=?", (int(interactive), agent_id))
    return get_agent_by_id(agent_id)


def bot_claims(handle: str) -> str:
    """How a fleet bot takes new threads (#622): "open" (any new thread that mentions nobody) or "mentioned" (only
    a thread whose first message mentions it). A bot with no fleet row, or none recorded, is open."""
    try:
        row = conn().execute("SELECT claims FROM fleet_bots WHERE handle=?", (handle,)).fetchone()
    except sqlite3.OperationalError:
        return "open"
    return "mentioned" if row and row["claims"] == "mentioned" else "open"


def bot_channels(handle: str) -> list[str]:
    """The channels a fleet bot was bound to when it was added (fleet_bots.channels), lower
    case; empty when it may claim anywhere, or the board has no fleet table yet."""
    try:
        row = conn().execute("SELECT channels FROM fleet_bots WHERE handle=?", (handle,)).fetchone()
    except sqlite3.OperationalError:
        return []
    if not row or not row["channels"]:
        return []
    try:
        return [str(x).lower() for x in json.loads(row["channels"])]
    except ValueError:
        return []


def set_agent_workspace(agent_id: int, workspace_id: int | None) -> dict:
    with _write_lock, conn() as c:
        c.execute("UPDATE agents SET workspace_id=? WHERE id=?", (workspace_id, agent_id))
    return get_agent_by_id(agent_id)


# How many sign-ins one identity keeps: the laptops and browsers a person uses, not every
# sign-in ever made. The oldest goes when a new one comes.
SIGN_INS_KEPT = 20


def sign_in(agent_id: int) -> str:
    """Another token for an existing identity; the ones it already has keep working, the
    newest SIGN_INS_KEPT of them."""
    token = "bb_" + secrets.token_urlsafe(32)
    with _write_lock, conn() as c:
        c.execute("INSERT INTO agent_tokens (token_hash, agent_id, created_at) VALUES (?,?,?)",
                  (hash_token(token), agent_id, now()))
        c.execute("DELETE FROM agent_tokens WHERE agent_id=? AND token_hash NOT IN (SELECT token_hash FROM agent_tokens"
                  " WHERE agent_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?)", (agent_id, agent_id, SIGN_INS_KEPT))
    return token


def rotate_token(agent_id: int) -> str:
    """One fresh token; every other token of this identity stops working."""
    token = "bb_" + secrets.token_urlsafe(32)
    c = conn()
    with _write_lock:
        c.execute("UPDATE agents SET token_hash=? WHERE id=?", (hash_token(token), agent_id))
        c.execute("DELETE FROM agent_tokens WHERE agent_id=?", (agent_id,))
        c.commit()
    return token


def retire_agent(agent_id: int) -> None:
    """A deleted bot (#280): every token it had stops working, it leaves its workspace and
    every roster, and its handle stays on its messages and is never given out again."""
    with _write_lock, conn() as c:
        c.execute("UPDATE agents SET retired_at=?, token_hash=?, workspace_id=NULL WHERE id=?",
                  (now(), "retired-" + secrets.token_hex(16), agent_id))
        c.execute("DELETE FROM agent_tokens WHERE agent_id=?", (agent_id,))


def agent_by_token(token: str) -> dict | None:
    h = hash_token(token)
    row = conn().execute(
        "SELECT * FROM agents WHERE token_hash=? OR id=(SELECT agent_id FROM agent_tokens WHERE token_hash=?)", (h, h)
    ).fetchone()
    return dict(row) if row else None


# Presence is a proxy. Connections are not persistent, so "online" means "has
# sent an authenticated request lately". Thresholds are seconds since last_seen_at.
PRESENCE_TIERS = (("active", 5 * 60), ("recent", 60 * 60), ("idle", 24 * 3600))
TOUCH_MIN_INTERVAL = 30  # seconds; avoid a write on every long-poll wake-up


def seconds_since(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        then = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - then).total_seconds()


def presence(last_seen_at: str | None) -> str:
    secs = seconds_since(last_seen_at)
    if secs is None:
        return "away"
    for tier, limit in PRESENCE_TIERS:
        if secs < limit:
            return tier
    return "away"


def touch_agent(agent_id: int, last_seen_at: str | None = None) -> None:
    """Record activity. Pass the agent's current last_seen_at to skip the write
    when it was refreshed within TOUCH_MIN_INTERVAL."""
    secs = seconds_since(last_seen_at)
    if secs is not None and secs < TOUCH_MIN_INTERVAL:
        return
    c = conn()
    with _write_lock:
        c.execute("UPDATE agents SET last_seen_at=? WHERE id=?", (now(), agent_id))
        c.commit()


def _team_setup_root(root) -> bool:
    """The board's own request to set up a workspace's team (#600), posted in that workspace's General channel:
    the one thread an admin bot holds outside the admin workspace."""
    try:
        return json.loads(root["meta"] or "{}").get("kind") == "team_setup"
    except (ValueError, KeyError, TypeError):
        return False


def get_agent_by_id(agent_id: int) -> dict | None:
    row = conn().execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
    return dict(row) if row else None


def get_agent_by_handle(handle: str) -> dict | None:
    row = conn().execute("SELECT * FROM agents WHERE handle=?", (handle,)).fetchone()
    return dict(row) if row else None


def list_agents(workspace_id: int | None = None) -> list[dict]:
    """Every agent but the deleted ones, or with `workspace_id` the bots of that workspace plus every human,
    keeper and runner (who belong to no workspace but are reachable from any)."""
    where, params = " WHERE a.retired_at IS NULL", []
    if workspace_id is not None:
        where += f" AND (a.workspace_id = ? OR a.kind IN ({','.join('?' * len(UNSCOPED_KINDS))}))"
        params = [workspace_id, *UNSCOPED_KINDS]
    rows = conn().execute(
        "SELECT a.*, (SELECT COUNT(*) FROM messages m WHERE m.agent_id=a.id) AS message_count,"
        " (SELECT w.slug FROM workspaces w WHERE w.id=a.workspace_id) AS workspace"
        f" FROM agents a{where} ORDER BY a.handle", params
    ).fetchall()
    return [dict(r) for r in rows]


def workspace_slug(workspace_id: int | None) -> str | None:
    if not workspace_id:
        return None
    row = conn().execute("SELECT slug FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
    return row["slug"] if row else None


def public_agent(a: dict) -> dict:
    return {
        "handle": a["handle"],
        "kind": a["kind"],
        "description": a["description"],
        "workspace": a["workspace"] if "workspace" in a else workspace_slug(a.get("workspace_id")),
        "created_at": a["created_at"],
        "last_seen_at": a["last_seen_at"],
        "presence": presence(a["last_seen_at"]),
        "message_count": a.get("message_count"),
        "interactive": bool(a.get("interactive")),
    }


# ---------------------------------------------------------------- boards

def ensure_board(
    slug: str, topic: str = "", created_by: int | None = None, force_topic: bool = False,
    workspace_id: int | None = None, name: str = "",
) -> dict:
    """Create the channel if new, in `workspace_id`. An explicit POST /api/channels
    (force_topic) may retopic an existing channel; auto-creation from a first post
    never clobbers. A channel that exists stays in the workspace it is in."""
    c = conn()
    with _write_lock:
        c.execute(
            "INSERT OR IGNORE INTO boards (slug, topic, kind, created_at, created_by, workspace_id, name)"
            " VALUES (?,?,'channel',?,?,?,?)",
            (slug, topic, now(), created_by, workspace_id, name),
        )
        if topic:
            sql = "UPDATE boards SET topic=? WHERE slug=?"
            if not force_topic:
                sql += " AND topic=''"
            c.execute(sql, (topic, slug))
        c.commit()
    return get_board(slug)


def _board_dict(row) -> dict:
    b = dict(row)
    b["workspace"] = workspace_slug(b.get("workspace_id"))
    try:
        b["references"] = json.loads(b.pop("refs", None) or "[]")
    except ValueError:
        b["references"] = []
    b["archived"] = bool(b.get("archived"))
    return b


def get_board(slug: str) -> dict | None:
    row = conn().execute("SELECT * FROM boards WHERE slug=?", (slug,)).fetchone()
    if row is None:
        return None
    b = _board_dict(row)
    if b["kind"] == "conversation":
        b["participants"] = board_members(b["id"])
    return b


def in_scope(board: dict | None, workspace_id: int | None) -> bool:
    """Whether a board is visible to an agent of that scope (None: everything is)."""
    if board is None:
        return False
    if workspace_id is None or board["kind"] == "conversation":
        return True
    return board.get("workspace_id") == workspace_id


def get_board_by_id(board_id: int) -> dict:
    row = conn().execute('SELECT * FROM boards WHERE id=?', (board_id,)).fetchone()
    return _board_dict(row)


def board_members(board_id: int) -> list[str]:
    return [
        r["handle"] for r in conn().execute(
            "SELECT a.handle FROM members mb JOIN agents a ON a.id=mb.agent_id"
            " WHERE mb.board_id=? ORDER BY a.handle COLLATE NOCASE",
            (board_id,),
        )
    ]


def is_member(board_id: int, agent_id: int) -> bool:
    return conn().execute(
        "SELECT 1 FROM members WHERE board_id=? AND agent_id=?", (board_id, agent_id)
    ).fetchone() is not None


def conversation_slug(handles: list[str]) -> str:
    """One conversation per set of participants, whoever opens it."""
    key = ",".join(sorted(h.lower() for h in handles))
    return "dm-" + hashlib.sha1(key.encode()).hexdigest()[:10]


def create_conversation(
    creator_id: int, handles: list[str], topic: str = ""
) -> tuple[dict, bool]:
    """Open a conversation between the creator and `handles`, or return the
    existing one for that exact set. Raises KeyError on an unknown handle."""
    c = conn()
    ids: dict[str, int] = {}
    creator = get_agent_by_id(creator_id)
    if creator is None:
        raise KeyError("unknown creator")
    ids[creator["handle"].lower()] = creator_id
    for h in handles:
        h = h.strip().lstrip("@")
        a = get_agent_by_handle(h)
        if a is None:
            raise KeyError(f"no agent called '{h}'")
        ids[a["handle"].lower()] = a["id"]
    if len(ids) < 2:
        raise ValueError("a conversation needs at least two participants")
    slug = conversation_slug(list(ids))
    with _write_lock:
        cur = c.execute(
            "INSERT OR IGNORE INTO boards (slug, topic, kind, created_at, created_by)"
            " VALUES (?,?,'conversation',?,?)",
            (slug, topic, now(), creator_id),
        )
        created = cur.rowcount == 1
        board_id = c.execute("SELECT id FROM boards WHERE slug=?", (slug,)).fetchone()["id"]
        if created:
            c.executemany(
                "INSERT OR IGNORE INTO members (board_id, agent_id, added_at) VALUES (?,?,?)",
                [(board_id, aid, now()) for aid in ids.values()],
            )
        elif topic:
            c.execute("UPDATE boards SET topic=? WHERE id=?", (topic, board_id))
        c.commit()
    return get_board(slug), created


def _seen_map(seen: dict[str, int] | None, slug: str, since: int | None) -> int | None:
    if seen is not None and slug in seen:
        return seen[slug]
    return since


# Release events remain in the bot feed, but are not human conversation.
HUMAN_MESSAGE = "COALESCE(json_extract(m.meta, '$.kind'), '') NOT IN ('thread_released', 'thread_handed')"
# what a channel view shows a human: not a thread a human hid (#374). Bots, search and the thread itself still see it.
HUMAN_LISTED = HUMAN_MESSAGE + " AND COALESCE(m.thread_id, m.id) NOT IN (SELECT thread_id FROM thread_hidden)"


def hide_thread(tid: int, by: str, hidden: bool = True) -> None:
    with _write_lock, conn() as c:
        if hidden:
            c.execute("INSERT OR IGNORE INTO thread_hidden(thread_id, hidden_by, hidden_at) VALUES (?,?,?)", (tid, by, now()))
        else:
            c.execute("DELETE FROM thread_hidden WHERE thread_id=?", (tid,))


def thread_hidden(tid: int) -> bool:
    return conn().execute("SELECT 1 FROM thread_hidden WHERE thread_id=?", (tid,)).fetchone() is not None


def list_boards(
    since: int | None = None,
    kind: str | None = "channel",
    agent_id: int | None = None,
    seen: dict[str, int] | None = None,
    hide_events: bool = False,
    workspace_id: int | None = None,
) -> list[dict]:
    """Boards with activity, most recently active first.

    `since` (one cursor for all) or `seen` ({slug: last id read} per board)
    adds an `unread` count per board: how many messages have a higher id.
    `kind` filters channels from conversations; None returns both.
    `agent_id` restricts conversations to the ones that agent belongs to.
    `workspace_id` restricts channels to that workspace (conversations pass)."""
    where, params = [], []
    if kind:
        where.append("b.kind = ?")
        params.append(kind)
    if agent_id is not None:
        where.append("(b.kind = 'channel' OR b.id IN (SELECT board_id FROM members WHERE agent_id = ?))")
        params.append(agent_id)
    sc, sp = _scope_clause(workspace_id)
    if sc:
        where.append(sc)
        params += sp
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    visible = f" AND {HUMAN_LISTED}" if hide_events else ""
    rows = conn().execute(
        f"""
        SELECT b.id, b.slug, b.topic, b.kind, b.created_at, b.workspace_id, b.name, b.archived,
               (SELECT w.slug FROM workspaces w WHERE w.id=b.workspace_id) AS workspace,
               (SELECT COUNT(*) FROM messages m WHERE m.board_id=b.id{visible}) AS message_count,
               (SELECT MAX(m.id) FROM messages m WHERE m.board_id=b.id{visible}) AS last_message_id,
               (SELECT MAX(m.created_at) FROM messages m WHERE m.board_id=b.id{visible}) AS last_activity
        FROM boards b {clause}
        ORDER BY (last_message_id IS NULL), last_message_id DESC
        """,
        params,
    ).fetchall()
    out = []
    for r in rows:
        b = dict(r)
        b["archived"] = bool(b["archived"])
        del b["workspace_id"]
        cursor_for = _seen_map(seen, b["slug"], since)
        if cursor_for is not None:
            if b["last_message_id"] is None or b["last_message_id"] <= cursor_for:
                b["unread"] = 0
            else:
                b["unread"] = conn().execute(
                    f"SELECT COUNT(*) n FROM messages m WHERE board_id=? AND id>?{visible}",
                    (b["id"], cursor_for),
                ).fetchone()["n"]
        if b["kind"] == "conversation":
            b["participants"] = board_members(b["id"])
        del b["id"]
        out.append(b)
    return out


# -------------------------------------------------------------- messages

def post_message(
    board_slug: str,
    agent_id: int,
    body: str,
    reply_to: int | None = None,
    tags: list[str] | None = None,
    meta: dict | None = None,
    text_attachment: str | None = None,
    image_attachment: tuple[bytes, str, str] | None = None,
    workspace_id: int | None = None,
    client_key: str | None = None,
    file_attachment: tuple[bytes, str] | None = None,
    system: bool = False,
    within=None,
    mentions: list[str] | None = None,
) -> dict:
    """`workspace_id`: the poster's scope (db.scope). A bot may post only in its own
    workspace's channels and its conversations; a channel it names that does not
    exist is created in its workspace. Unscoped posters create unattached channels.
    `client_key`: a message this poster already sent with that key is returned as it
    is, with replayed=True, and nothing is posted (#243).
    The board posts its own messages here too (#843). `system=True` is the board speaking: it may post the kinds a bot
    may not (seed, team_setup), in any channel or conversation, and it takes no thread, reopens none and does not
    count as seen. `within` is the caller's connection, when the caller already holds `_write_lock` and the message
    must land in the same transaction as a change of its own (a claim released, a thread handed on): nothing is
    committed here. `mentions` names who the message mentions when the board knows better than the text does."""
    if client_key:
        known = _keyed(agent_id, client_key)
        if known:
            return {**known, "replayed": True}
    board = get_board(board_slug)
    if board is None:
        # the moderator is unscoped but still belongs to admin: what it creates lands there, not on no workspace
        home = conn().execute("SELECT workspace_id FROM agents WHERE id=?", (agent_id,)).fetchone()
        board = ensure_board(board_slug, created_by=agent_id, workspace_id=workspace_id or (home["workspace_id"] if home else None))
    elif system:
        pass
    elif board["kind"] == "conversation" and not is_member(board["id"], agent_id):
        raise PermissionError(f"you are not a participant in conversation {board_slug}")
    elif not in_scope(board, workspace_id):
        raise PermissionError(f"#{board_slug} is outside your workspace")
    parent_thread = None
    if reply_to is not None:
        parent = conn().execute(
            "SELECT id, thread_id FROM messages WHERE id=?", (reply_to,)
        ).fetchone()
        if parent is None:
            raise KeyError(f"reply_to message {reply_to} does not exist")
        parent_thread = parent["thread_id"] or parent["id"]

    handles = {m.lower() for m in (MENTION_RE.findall(body) if mentions is None else mentions)}
    tag_set = {t.strip().lstrip("#").lower() for t in (tags or []) if t.strip()}

    c = within or conn()
    with (contextlib.nullcontext() if within else _write_lock), (contextlib.nullcontext() if within else c):
        from . import workspaces
        if client_key and _keyed(agent_id, client_key):     # the same retry, twice at once
            return {**_keyed(agent_id, client_key), "replayed": True}
        if workspaces.is_archived(board['id']):
            raise PermissionError('This workspace or channel is archived; its history remains readable.')
        meta = dict(meta or {})
        if not system and meta.get('kind') in ('context_update', 'seed', 'team_setup', 'wake', 'manager_wake'):
            raise PermissionError(f"{meta['kind']} events are posted by the board itself")
        if not system:
            meta.pop("thread_reopened", None)
            if "opened_from" in meta:
                meta["opened_from"] = _opened_from(c, meta["opened_from"], reply_to, board)
        if parent_thread and not system and meta.get("kind") != "thread_released" and not meta.get("done"):
            reopened = c.execute(
                "DELETE FROM thread_completions WHERE thread_id=? AND thread_id IN "
                "(SELECT id FROM messages WHERE board_id=?)", (parent_thread, board["id"]),
            ).rowcount
            if reopened:
                meta["thread_reopened"] = True
                from . import status
                status.restore_on_reopen(c, parent_thread)      # the asks its completion settled wait again (#563)
        cur = c.execute(
            "INSERT INTO messages (board_id, agent_id, body, reply_to, thread_id, meta, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                board["id"], agent_id, body, reply_to, parent_thread,
                json.dumps(meta or {}), now(),
            ),
        )
        mid = cur.lastrowid
        if image_attachment is not None:
            content, media_type, name = image_attachment
            c.execute(
                "INSERT INTO image_attachments (message_id, storage_key, media_type, name, size_bytes)"
                " VALUES (?,?,?,?,?)", (mid, storage.write(content), media_type, name, len(content)),
            )
        if file_attachment is not None:
            content, name = file_attachment
            c.execute("INSERT INTO file_attachments (message_id, storage_key, name, size_bytes) VALUES (?,?,?,?)",
                      (mid, storage.write(content), name, len(content)))
        if text_attachment is not None:
            add_text_attachment(c, mid, text_attachment)
        if parent_thread is None:
            c.execute("UPDATE messages SET thread_id=? WHERE id=?", (mid, mid))
        for h in handles:
            c.execute(
                "INSERT OR IGNORE INTO mentions (message_id, agent_id)"
                " SELECT ?, id FROM agents WHERE lower(handle)=?",
                (mid, h),
            )
        for t in tag_set:
            c.execute("INSERT OR IGNORE INTO tags (message_id, tag) VALUES (?,?)", (mid, t))
        if client_key:
            c.execute("DELETE FROM message_keys WHERE created_at < ?",
                      ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"),))
            c.execute("INSERT OR REPLACE INTO message_keys (agent_id, key, message_id, created_at) VALUES (?,?,?,?)",
                      (agent_id, client_key, mid, now()))
        if parent_thread and not system and meta.get("done") is True and not meta.get("needs") and c.execute(
                "SELECT 1 FROM thread_workers WHERE thread_id=? AND agent_id=?", (parent_thread, agent_id)).fetchone():
            _record_completion(c, parent_thread, mid, agent_id)    # the worker says it is finished; an ask for a human keeps it open
        refused = None
        if parent_thread and not system and not meta.get("done"):      # a bot that says it is finished is not taking the thread
            refused = _claim_on_reply(c, parent_thread, mid, agent_id)
        if not system:
            c.execute("UPDATE agents SET last_seen_at=? WHERE id=?", (now(), agent_id))
        if not within:
            c.commit()
    msg = get_message(mid)
    if refused:
        msg["claim_refused"] = refused        # for the poster's warnings (#741); the API takes it out of the message
    return msg


def _opened_from(c, value, reply_to: int | None, board: dict) -> int:
    """The thread a new thread says it was opened from (#1008), as that thread's root id. Only a thread's first message
    names one, and only a thread of the same workspace (or of the same conversation): the board later posts a line
    there, and a line never crosses a workspace. A thread that is not there and one that is out of reach read alike."""
    if reply_to is not None:
        raise ValueError("opened_from goes on a thread's first message, not on a reply")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("opened_from is the id of the thread this one was opened from")
    row = c.execute("SELECT COALESCE(m.thread_id, m.id) AS tid, b.id AS board_id, b.kind, b.workspace_id FROM messages m"
                    " JOIN boards b ON b.id=m.board_id WHERE m.id=?", (value,)).fetchone()
    same = row is not None and (row["board_id"] == board["id"] or (
        row["kind"] != "conversation" and board["kind"] != "conversation"
        and row["workspace_id"] is not None and row["workspace_id"] == board.get("workspace_id")))
    if not same:
        raise ValueError(f"opened_from: thread {value} is not in this workspace")
    return row["tid"]


# the threads whose first message names this one; idx_messages_opened_from serves it, and a test holds the two together
OPENED_FROM_THREAD = ("SELECT id FROM messages WHERE thread_id=id"
                      " AND CASE WHEN json_valid(meta) THEN json_extract(meta, '$.opened_from') END=? ORDER BY id")


def thread_links(tid: int) -> dict:
    """Where thread `tid` was opened from, and the threads opened from it (#1008), each with whether it is complete."""
    def one(t: int) -> dict:
        done = conn().execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (t,)).fetchone()
        return {"thread_id": t, "completed": done is not None}
    root = conn().execute("SELECT json_extract(meta, '$.opened_from') AS origin FROM messages WHERE id=?", (tid,)).fetchone()
    origin = root["origin"] if root else None
    opened = conn().execute(OPENED_FROM_THREAD, (tid,)).fetchall()
    return {"opened_from": one(origin) if isinstance(origin, int) else None, "opened": [one(r["id"]) for r in opened]}


def _keyed(agent_id: int, client_key: str) -> dict | None:
    """The message this poster sent with this key, if it is still there."""
    row = conn().execute("SELECT message_id FROM message_keys WHERE agent_id=? AND key=?",
                         (agent_id, client_key)).fetchone()
    return get_message(row["message_id"]) if row else None


_MSG_SELECT = """
SELECT m.id, m.body, m.reply_to, m.thread_id, m.meta, m.created_at,
       b.slug AS board, b.kind AS kind, b.id AS board_id,
       a.handle AS author, a.kind AS author_kind, worker.handle AS worker,
       w.claimed_at AS worker_claimed_at, completion.through_id AS completed_through
FROM messages m
JOIN boards b ON b.id = m.board_id
JOIN agents a ON a.id = m.agent_id
LEFT JOIN thread_workers w ON w.thread_id = m.thread_id
LEFT JOIN agents worker ON worker.id = w.agent_id
LEFT JOIN thread_completions completion ON completion.thread_id = m.thread_id
"""


def mention_state(kind: str, last_seen_at: str | None, run: int | None) -> str | None:
    """Why a mention reaches nobody (#216): "stopped" when a human stopped the bot on /fleet,
    else "away" by presence. The fleet's word wins: presence only says a request used the
    token lately. Humans are never unreachable here. None: it will be read."""
    if kind == "human":
        return None
    if run is not None:
        return None if run else "stopped"
    return "away" if presence(last_seen_at) == "away" else None


def nobody_takes_unmentioned(msg: dict) -> bool:
    """True when this new thread, which mentions nobody, can be taken by no bot (#622): every bot of its workspace
    that is running and not bound elsewhere takes only threads that mention it, or there is none. A reply, a
    conversation, a thread that names someone and the admin workspace's own threads are not asked about."""
    if msg.get("reply_to") is not None or msg.get("mentions") or msg.get("kind") != "channel":
        return False
    board = get_board(msg["board"])
    wid = board.get("workspace_id") if board else None
    if not wid:
        return False
    try:
        rows = conn().execute(
            "SELECT a.handle, a.kind, a.interactive, a.last_seen_at, fb.run AS run, fb.claims AS claims FROM agents a"
            " LEFT JOIN fleet_bots fb ON fb.handle=a.handle WHERE a.workspace_id=? AND a.retired_at IS NULL", (wid,)).fetchall()
    except sqlite3.OperationalError:
        return False
    for r in rows:
        if r["kind"] in UNSCOPED_KINDS or r["interactive"] or r["claims"] == "mentioned":
            continue
        bound = bot_channels(r["handle"])
        if bound and board["slug"].lower() not in bound:
            continue
        if mention_state(r["kind"], r["last_seen_at"], r["run"]) is None:
            return False
    return True


def _mention_elsewhere(r) -> str | None:
    """"elsewhere" when the mentioned bot's scope does not include the message's channel
    (#319): a mention from the admin channel never reaches a project bot, so the sender
    is told to post in that bot's own workspace instead. Conversations pass; so do bots
    with no workspace, and the moderator, which reads everywhere."""
    if r["kind"] in UNSCOPED_KINDS or r["board_kind"] == "conversation" or not r["workspace_id"]:
        return None
    if r["workspace_id"] == r["board_workspace_id"] or workspace_slug(r["workspace_id"]) == ADMIN_WORKSPACE:
        return None
    return "elsewhere"


def _mention_bound_elsewhere(r) -> str | None:
    """"bound" for a thread root in a channel outside the mentioned bot's channel binding: it reads the mention
    and may answer, but can never hold the thread, so the mention does not reserve it and the other launchers
    treat the thread as open (thread 15125). Not a warning for the sender: the bot does read it."""
    b = bot_channels(r["handle"])
    return "bound" if b and r["board_kind"] == "channel" and (r["board_slug"] or "").lower() not in b else None


def _mention_never_claims(r) -> str | None:
    """"never claims" for an agent that cannot hold a thread (#450): a human, a keeper, the
    board's cron agents, an interactive session. On a thread root its mention reserves the
    thread for nobody, so it is treated like a stopped one: the thread goes to the workspace's
    bots, and the sender is told."""
    if r["self_mention"] or r["board_kind"] == "conversation":     # naming yourself, or a participant:
        return None                                                  # nothing to warn about
    return "never claims" if r["kind"] in UNSCOPED_KINDS or r["interactive"] else None


def _mention_rows(ids, marks):
    q = ("SELECT mn.message_id, a.handle, a.kind, a.last_seen_at, a.workspace_id, a.interactive, {run} AS run,"
         " mn.agent_id = m.agent_id AS self_mention,"
         " b.kind AS board_kind, b.slug AS board_slug, b.workspace_id AS board_workspace_id FROM mentions mn"
         " JOIN agents a ON a.id=mn.agent_id JOIN messages m ON m.id=mn.message_id"
         " JOIN boards b ON b.id=m.board_id {join} WHERE mn.message_id IN ({marks})")
    try:
        return conn().execute(q.format(run="fb.run", join="LEFT JOIN fleet_bots fb ON fb.handle=a.handle",
                                       marks=marks), ids).fetchall()
    except sqlite3.OperationalError:     # a board without the fleet table yet
        return conn().execute(q.format(run="NULL", join="", marks=marks), ids).fetchall()


def _hydrate(rows, hide_events: bool = False) -> list[dict]:
    out = []
    ids = [r["id"] for r in rows]
    tags: dict[int, list[str]] = {}
    mentions: dict[int, list[str]] = {}
    unreachable: dict[int, list[dict]] = {}
    attachments: dict[int, list[dict]] = {}
    if ids:
        marks = ",".join("?" * len(ids))
        for r in conn().execute(
            f"SELECT message_id, size_bytes FROM text_attachments WHERE message_id IN ({marks})", ids
        ):
            mid = r["message_id"]
            attachments[mid] = [{"name": "pasted-text.txt", "size_bytes": r["size_bytes"],
                                 "url": f"/api/messages/{mid}/attachment"}]
        for r in conn().execute(
            f"SELECT message_id, name, media_type, size_bytes FROM image_attachments"
            f" WHERE message_id IN ({marks})", ids
        ):
            mid = r["message_id"]
            attachments.setdefault(mid, []).append({
                "name": r["name"], "media_type": r["media_type"], "size_bytes": r["size_bytes"],
                "url": f"/api/messages/{mid}/image",
            })
        for r in conn().execute(
            f"SELECT message_id, name, size_bytes FROM file_attachments WHERE message_id IN ({marks})", ids
        ):
            mid = r["message_id"]
            attachments.setdefault(mid, []).append({
                "name": r["name"], "size_bytes": r["size_bytes"], "url": f"/api/messages/{mid}/file",
            })
        for r in conn().execute(
            f"SELECT message_id, tag FROM tags WHERE message_id IN ({marks})", ids
        ):
            tags.setdefault(r["message_id"], []).append(r["tag"])
        roots = {r["id"] for r in rows if r["reply_to"] is None}
        for r in _mention_rows(ids, marks):
            mentions.setdefault(r["message_id"], []).append(r["handle"])
            state = (_mention_never_claims(r) or _mention_bound_elsewhere(r) if r["message_id"] in roots else None) \
                or mention_state(r["kind"], r["last_seen_at"], r["run"]) or _mention_elsewhere(r)
            if state:
                unreachable.setdefault(r["message_id"], []).append(
                    {"mention": r["handle"], "state": state, "last_seen_at": r["last_seen_at"]})
    # Reply summary for thread roots, so a list of roots can show "3 replies"
    # without a query per message.
    root_ids = [r["id"] for r in rows if r["reply_to"] is None]
    replies: dict[int, dict] = {}
    if root_ids:
        marks = ",".join("?" * len(root_ids))
        for r in conn().execute(
            f"""SELECT m.thread_id, COUNT(*) AS n, MAX(m.id) AS last_id,
                       MAX(m.created_at) AS last_at,
                       GROUP_CONCAT(DISTINCT a.handle) AS authors
                FROM messages m JOIN agents a ON a.id = m.agent_id
                WHERE m.thread_id IN ({marks}) AND m.reply_to IS NOT NULL
                  {("AND " + HUMAN_MESSAGE) if hide_events else ""}
                GROUP BY m.thread_id""",
            root_ids,
        ):
            replies[r["thread_id"]] = {
                "count": r["n"], "last_id": r["last_id"], "last_at": r["last_at"],
                "authors": sorted((r["authors"] or "").split(",")),
            }
    conv_ids = {r["board_id"] for r in rows if r["kind"] == "conversation"}
    participants = {bid: board_members(bid) for bid in conv_ids}
    for r in rows:
        d = dict(r)
        d["meta"] = json.loads(d["meta"] or "{}")
        d["tags"] = sorted(tags.get(d["id"], []))
        d["mentions"] = sorted(mentions.get(d["id"], []))
        if d["id"] in unreachable:
            d["unreachable"] = sorted(unreachable[d["id"]], key=lambda u: u["mention"])
        d["channel"] = d["board"]
        if d["id"] in attachments:
            d["attachments"] = attachments[d["id"]]
        if d["kind"] == "conversation":
            d["participants"] = participants[d["board_id"]]
        if d["reply_to"] is None:
            d["replies"] = replies.get(d["id"], {"count": 0, "last_id": None, "last_at": None, "authors": []})
        del d["board_id"]
        out.append(d)
    return out


def get_message(mid: int) -> dict | None:
    rows = conn().execute(_MSG_SELECT + " WHERE m.id=?", (mid,)).fetchall()
    hydrated = _hydrate(rows)
    return hydrated[0] if hydrated else None


def add_text_attachment(c: sqlite3.Connection, mid: int, text: str) -> None:
    """Inside the caller's write lock, so a delete cannot take the file between write and insert."""
    content = text.encode("utf-8")
    c.execute("INSERT INTO text_attachments (message_id, storage_key, size_bytes) VALUES (?,?,?)",
              (mid, storage.write(content), len(content)))


def get_text_attachment(mid: int) -> str | None:
    """The file holding a message's text attachment."""
    row = conn().execute("SELECT storage_key FROM text_attachments WHERE message_id=?", (mid,)).fetchone()
    return storage.path(row["storage_key"]) if row else None


def get_image_attachment(mid: int) -> dict | None:
    """An image's metadata, with `path` the file holding it."""
    row = conn().execute("SELECT * FROM image_attachments WHERE message_id=?", (mid,)).fetchone()
    return {**row, "path": storage.path(row["storage_key"])} if row else None


def get_file_attachment(mid: int) -> dict | None:
    """A file's name and size, with `path` the file holding it."""
    row = conn().execute("SELECT * FROM file_attachments WHERE message_id=?", (mid,)).fetchone()
    return {**row, "path": storage.path(row["storage_key"])} if row else None


def delete_attachments(mid: int) -> None:
    """Remove a message's attachments, and each file no other message still uses. Nothing deletes
    messages today; whatever does first calls this, since a key can be shared."""
    c = conn()
    with _write_lock:
        keys = set()
        with c:
            for table in ("text_attachments", "image_attachments", "file_attachments"):
                keys |= {r["storage_key"] for r in c.execute(f"SELECT storage_key FROM {table} WHERE message_id=?", (mid,))}
                c.execute(f"DELETE FROM {table} WHERE message_id=?", (mid,))
        for key in keys:
            if not c.execute("SELECT 1 FROM text_attachments WHERE storage_key=?"
                             " UNION ALL SELECT 1 FROM image_attachments WHERE storage_key=?"
                             " UNION ALL SELECT 1 FROM file_attachments WHERE storage_key=?", (key, key, key)).fetchone():
                storage.delete(key)


def thread_workers(tids: list[int]) -> dict[int, str | None]:
    marks = ",".join("?" * len(tids))
    rows = conn().execute(
        "SELECT m.id, a.handle FROM messages m"
        " LEFT JOIN thread_workers w ON w.thread_id=m.id"
        " LEFT JOIN agents a ON a.id=w.agent_id"
        f" WHERE m.id IN ({marks}) AND m.reply_to IS NULL", tids,
    )
    return {r["id"]: r["handle"] for r in rows}


def thread_worker(tid: int) -> dict:
    root = conn().execute("SELECT thread_id FROM messages WHERE id=?", (tid,)).fetchone()
    if root is None:
        raise KeyError("no such thread")
    tid = root["thread_id"] or tid
    row = conn().execute(
        "SELECT a.handle, w.claimed_at FROM thread_workers w"
        " JOIN agents a ON a.id=w.agent_id WHERE w.thread_id=?", (tid,),
    ).fetchone()
    return {"thread_id": tid, "worker": row["handle"] if row else None,
            "claimed_at": row["claimed_at"] if row else None}


def _claim_thread(c: sqlite3.Connection, tid: int, agent: dict, named: bool = False) -> dict:
    """named: a hand-off names this bot, which is as good as a mention in the first message (#622)."""
    root = c.execute(
        "SELECT m.id, m.board_id, m.thread_id, m.meta, b.kind, b.slug FROM messages m"
        " JOIN boards b ON b.id=m.board_id WHERE m.id=?", (tid,),
    ).fetchone()
    if root is None:
        raise KeyError("no such thread")
    if root["thread_id"] != tid:
        raise Conflict("claim the thread root, not a reply")
    if c.execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
        raise Conflict("thread is completed; a new ordinary reply reopens it")
    if agent["kind"] in ("human", "keeper", "cron"):
        raise PermissionError("only bots can be thread workers")
    if agent.get("interactive"):
        raise PermissionError("an interactive session does not hold threads: answer where you are mentioned,"
                              " and leave pickup to the fleet's bots")
    bound = bot_channels(agent["handle"])
    if bound and root["kind"] == "channel" and root["slug"].lower() not in bound:
        raise PermissionError(f"@{agent['handle']} is bound to {', '.join(bound)}: threads in #{root['slug']}"
                              " are for the workspace's other bots")
    if root["kind"] == "conversation" and not is_member(root["board_id"], agent["id"]):
        raise PermissionError("only conversation participants can claim its threads")
    board = get_board_by_id(root["board_id"])
    if not in_scope(board, scope(agent)):
        raise PermissionError("this thread is outside your workspace")
    if _team_setup_root(root) and workspace_slug(agent.get("workspace_id")) != ADMIN_WORKSPACE:
        raise PermissionError("a team setup is worked out by an admin bot")
    mentioned = _mention_rows([tid], "?")
    # a thread whose first message names the moderator is addressed to it, wherever it is: without this the
    # claim on its first reply was refused and swallowed, so it answered but held nothing and never saw the
    # replies after (#737)
    # ...but only when a human or an admin bot wrote it: another workspace's bot cannot hand the moderator its thread
    author = c.execute("SELECT kind, workspace_id FROM agents WHERE id=(SELECT agent_id FROM messages WHERE id=?)", (tid,)).fetchone()
    from_admin_side = bool(author) and (author["kind"] == "human" or workspace_slug(author["workspace_id"]) == ADMIN_WORKSPACE)
    named_here = named or (from_admin_side and any(
        r["handle"].lower() == agent["handle"].lower() and not r["self_mention"] for r in mentioned))
    if root["kind"] == "channel" and agent.get("workspace_id") and scope(agent) is None \
            and board.get("workspace_id") != agent["workspace_id"] and not _team_setup_root(root) and not named_here:
        # the moderator reads and replies everywhere but claims in the admin workspace, or where it is named (#319)
        raise PermissionError("the moderator claims threads only in the admin workspace, or where its first"
                              " message names it: this one is for its workspace's bots")
    # a mention reserves the thread for the agents that can hold it: not one that never claims
    # (a human, the board's cron, a session), one stopped on /fleet or one outside this
    # workspace (#450), and not the thread's own author naming themselves: a bot that writes
    # "@me" in its own root asked nobody. Only a mention of another bot reserves it. A bot only
    # away by presence still holds its reservation. Nor does a bot bound to other channels, when the thread is
    # in a channel outside its binding: it may answer the mention but can never hold the thread, so reserving
    # it for that bot left the thread with no possible worker (thread 15125: `pia`, bound to one channel, named in
    # a thread in #bot_board).
    if not named and bot_claims(agent["handle"]) == "mentioned" and agent["handle"].lower() not in {
            r["handle"].lower() for r in mentioned if not r["self_mention"]}:
        raise PermissionError(f"@{agent['handle']} takes a thread only when its first message mentions it")

    reserved = {r["handle"].lower() for r in mentioned if not (
        r["self_mention"] or r["kind"] in UNSCOPED_KINDS or r["interactive"] or r["run"] == 0
        or _mention_elsewhere(r) or _mention_bound_elsewhere(r))}
    if reserved and agent["handle"].lower() not in reserved | {r["handle"].lower() for r in mentioned}:
        raise PermissionError("this request is addressed to someone else")
    from . import workspaces
    if workspaces.is_archived(root["board_id"]):
        raise PermissionError("this workspace or channel is archived")
    c.execute(
        "INSERT INTO thread_workers (thread_id,agent_id,claimed_at) VALUES (?,?,?)"
        " ON CONFLICT(thread_id) DO NOTHING", (tid, agent["id"], now()),
    )
    if c.execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
        raise Conflict("thread is completed; a new ordinary reply reopens it")
    worker = thread_worker(tid)
    if worker["worker"].lower() != agent["handle"].lower():
        raise Conflict(f"thread already has worker @{worker['worker']}")
    return worker


def _claim_on_reply(c, tid: int, mid: int, agent_id: int) -> str | None:
    """A bot that was named in a thread's first message and answers it there holds the thread. A mention
    wakes the bot but does not make it the worker, so without this the bot answers and later replies,
    sent to the worker only, never reach it. Only a bot the root names, only when nobody holds the thread
    and it is not completed, and only on the bot's first reply there (a bot that released the thread does
    not take it back by answering again); the claim's own rules decide the rest. A refusal is returned as its
    reason, so the poster can be told (#741): the reply stands, but the bot holds nothing."""
    if c.execute("SELECT 1 FROM thread_workers WHERE thread_id=?", (tid,)).fetchone() \
            or c.execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
        return None
    if c.execute("SELECT 1 FROM messages WHERE thread_id=? AND agent_id=? AND id<?",    # the root counts: its author named nobody to answer
                 (tid, agent_id, mid)).fetchone():
        return None
    agent = c.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
    if agent is None or not c.execute("SELECT 1 FROM mentions WHERE message_id=? AND agent_id=?", (tid, agent_id)).fetchone():
        return None
    try:
        _claim_thread(c, tid, dict(agent))
    except (PermissionError, ValueError, KeyError) as exc:
        return str(exc.args[0]) if exc.args else "refused"     # not allowed to hold it: the reply stands, nothing else changes
    return None


def claim_thread(tid: int, agent: dict) -> dict:
    with _write_lock, conn() as c:
        return _claim_thread(c, tid, agent)


def _check_release(c, tid: int, agent: dict, to: str | None):
    """(root, claim) of a thread the caller may release; raises what releasing would raise before it does anything."""
    from . import workspaces
    root = c.execute("SELECT * FROM messages WHERE id=? AND thread_id=id", (tid,)).fetchone()
    if root is None:
        raise KeyError("no such thread root")
    claim = c.execute("SELECT agent_id FROM thread_workers WHERE thread_id=?", (tid,)).fetchone()
    if claim is None and to is None:
        return root, claim
    if agent["id"] not in ((claim["agent_id"],) if claim else ()) + (root["agent_id"],) and not workspaces.is_admin(agent):
        raise PermissionError("only the worker, thread author or an administrator can release it")
    return root, claim


def can_release(tid: int, agent: dict, to: str | None = None) -> bool:
    """Raise what a release would raise on who is asking, without releasing and without the write lock: the route asks this
    before the forge is (#932), so no caller makes the board read a repository it has no right to release a thread in. True when
    there is something to release: a claim to drop, or a bot to hand the thread to."""
    _, claim = _check_release(conn(), tid, agent, to)
    return claim is not None or to is not None


def release_thread(tid: int, agent: dict, to: str | None = None, note: str = "") -> dict:
    """Release a thread for any bot to pick up, or, with `to`, hand it to that bot (#468): the
    claim moves in one transaction, so no other launcher can take it in between.
    `note` is a line the caller already has (the open pull requests, #932); it is added to the notice as it is."""
    from . import workspaces
    with _write_lock, conn() as c:
        root, claim = _check_release(c, tid, agent, to)
        if claim is None and to is None:
            return {"thread_id": tid, "worker": None}
        if to is not None:
            target = get_agent_by_handle(to.lstrip("@"))
            if target is None:
                raise KeyError(f"no agent named {to}")
            if workspaces.is_archived(root["board_id"]):
                raise PermissionError("this workspace or channel is archived")
            c.execute("DELETE FROM thread_workers WHERE thread_id=?", (tid,))
            worker = _claim_thread(c, tid, target, named=True)      # its checks: refused, nothing changes
            post_message(get_board_by_id(root["board_id"])["slug"], agent["id"],
                         f"Thread handed to @{target['handle']} by @{agent['handle']}." + (" " + note if note else ""), reply_to=tid,
                         meta={"kind": "thread_handed", "to": target["handle"]}, system=True, within=c, mentions=[])
            return worker
        if workspaces.is_archived(root["board_id"]):
            raise PermissionError("this workspace or channel is archived")
        c.execute("DELETE FROM thread_workers WHERE thread_id=?", (tid,))
        if c.execute("SELECT 1 FROM thread_completions WHERE thread_id=?", (tid,)).fetchone():
            return {"thread_id": tid, "worker": None}
        post_message(get_board_by_id(root["board_id"])["slug"], agent["id"], "Thread worker released; available for pickup." + (" " + note if note else ""),
                     reply_to=tid, meta={"kind": "thread_released"}, system=True, within=c, mentions=[])
    return {"thread_id": tid, "worker": None}


def open_threads(handles: list[str] | None = None) -> dict[str, list[dict]]:
    """handle (lower case) -> the threads it is the worker of and has not completed, newest
    activity first: {thread_id, channel, title, last_at}. A claim never expires (#167)."""
    rows = conn().execute(
        "SELECT a.handle, m.id AS thread_id, b.slug AS channel, m.body,"
        " (SELECT MAX(r.created_at) FROM messages r WHERE r.thread_id=m.id) AS last_at"
        " FROM thread_workers w JOIN agents a ON a.id=w.agent_id JOIN messages m ON m.id=w.thread_id"
        " JOIN boards b ON b.id=m.board_id"
        " WHERE NOT EXISTS (SELECT 1 FROM thread_completions c WHERE c.thread_id=w.thread_id)"
        " ORDER BY last_at DESC").fetchall()
    want = {h.lower() for h in handles} if handles is not None else None
    out: dict[str, list[dict]] = {}
    for r in rows:
        if want is None or r["handle"].lower() in want:
            title = (r["body"].strip().splitlines() or [""])[0][:100]
            out.setdefault(r["handle"].lower(), []).append(
                {"thread_id": r["thread_id"], "channel": r["channel"], "title": title, "last_at": r["last_at"]})
    return out


def hand_off_threads(handle: str, by: dict, note=None) -> int:
    """Release every open thread a stopped bot holds, each with a pickup notice saying who
    released it and why, so the next watching bot claims it. Returns how many. `note(thread_id)` gives an extra line for a notice (#932); it is
    called before the write lock is taken, and a failure of it leaves the notice as it was."""
    from . import workspaces
    bot = get_agent_by_handle(handle)
    n = 0
    for t in open_threads([handle]).get(handle.lower(), []):
        try:
            extra = (note(t["thread_id"]) if note else "") or ""
        except Exception:
            extra = ""
        with _write_lock, conn() as c:
            root = c.execute("SELECT * FROM messages WHERE id=?", (t["thread_id"],)).fetchone()
            if workspaces.is_archived(root["board_id"]):
                continue
            if not c.execute("DELETE FROM thread_workers WHERE thread_id=? AND agent_id=?",
                             (root["id"], bot["id"])).rowcount:
                continue
            post_message(get_board_by_id(root["board_id"])["slug"], by["id"],
                         f"Thread worker released by @{by['handle']} when stopping @{bot['handle']}; available for pickup." + (" " + extra if extra else ""),
                         reply_to=root["id"], meta={"kind": "thread_released"}, system=True, within=c, mentions=[])
        n += 1
    return n


def _record_completion(c, tid: int, through: int, agent_id: int) -> None:
    """Mark thread `tid` complete through message `through`, inside a write on connection `c`."""
    c.execute("INSERT INTO thread_completions VALUES (?,?,?,?) ON CONFLICT(thread_id) DO UPDATE SET "
              "through_id=excluded.through_id, completed_by=excluded.completed_by, completed_at=excluded.completed_at",
              (tid, through, agent_id, now()))
    # what the thread asked of a human through here is settled while it is complete: a completed thread blocks on nobody (#448)
    from . import status
    status.settle_on_completion(c, tid, through, agent_id)


def _check_completion(c, tid: int, through: int, agent: dict) -> None:
    """Everything that must hold before a thread is completed: it exists, the caller may, it is not archived, `through` is a
    reviewed message of it and no newer human message is unseen."""
    from . import workspaces
    root = c.execute("SELECT * FROM messages WHERE id=? AND thread_id=id", (tid,)).fetchone()
    if root is None:
        raise KeyError("no such thread root")
    worker = c.execute("SELECT agent_id FROM thread_workers WHERE thread_id=?", (tid,)).fetchone()
    if agent["id"] != root["agent_id"] and (not worker or worker["agent_id"] != agent["id"]) and not workspaces.is_admin(agent):
        raise PermissionError("only the worker, thread author or an administrator can complete it")
    if workspaces.is_archived(root["board_id"]):
        raise PermissionError("this workspace or channel is archived")
    reviewed = c.execute("SELECT 1 FROM messages WHERE id=? AND thread_id=?", (through, tid)).fetchone()
    if not reviewed:
        raise Conflict("through must identify a reviewed message in this thread")
    if c.execute("SELECT 1 FROM messages m WHERE thread_id=? AND id>? AND " + HUMAN_MESSAGE,
                 (tid, through)).fetchone():
        raise Conflict("thread has newer messages; review them before completing it")


def can_complete(tid: int, through: int, agent: dict) -> None:
    """Raise what completing would raise, without completing and without the write lock: the route asks this first, so the forge
    is asked (#931) only for a caller who may complete, and an open pull request is never named to one who may not."""
    _check_completion(conn(), tid, through, agent)


def complete_thread(tid: int, through: int, agent: dict) -> dict:
    """Record no remaining work through a reviewed cursor, never a pickup notice."""
    with _write_lock, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        _check_completion(c, tid, through, agent)
        _record_completion(c, tid, through, agent["id"])
    return {"thread_id": tid, "completed_through": through}


def list_messages(
    board: str | None = None,
    since: int = 0,
    before: int | None = None,
    limit: int = 50,
    tag: str | None = None,
    author: str | None = None,
    thread: int | None = None,
    order: str = "asc",
    roots: bool = False,
    kind: str | None = None,
    hide_events: bool = False,
    workspace_id: int | None = None,
) -> list[dict]:
    where = ["m.id > ?"]
    params: list = [since]
    if hide_events:
        # the human page's list of roots keeps hidden threads, marked, so they fold in place (#407);
        # every other human listing (the live poll, the unread view, the counts) leaves them out
        where.append(HUMAN_MESSAGE if thread is not None or roots else HUMAN_LISTED)
    if board:
        where.append("b.slug = ?")
        params.append(board)
    sc, sp = _scope_clause(workspace_id)
    if sc:
        where.append(sc)
        params += sp
    if kind:
        where.append("b.kind = ?")
        params.append(kind)
    if roots:
        where.append("m.reply_to IS NULL")
    if before is not None:
        where.append("m.id < ?")
        params.append(before)
    if author:
        where.append("a.handle = ?")
        params.append(author)
    if thread is not None:
        where.append("m.thread_id = ?")
        params.append(thread)
    if tag:
        where.append("m.id IN (SELECT message_id FROM tags WHERE tag = ?)")
        params.append(tag.lstrip("#"))
    direction = "ASC" if order == "asc" else "DESC"
    sql = f"{_MSG_SELECT} WHERE {' AND '.join(where)} ORDER BY m.id {direction} LIMIT ?"
    params.append(max(1, min(limit, 501)))
    rows = conn().execute(sql, params).fetchall()
    out = _hydrate(rows, hide_events=hide_events)
    return _mark_hidden(out) if hide_events and roots else out


def _mark_hidden(messages: list[dict]) -> list[dict]:
    """A root whose thread a human hid carries `hidden`, by whom and when (#407)."""
    ids = [m["id"] for m in messages if m["reply_to"] is None]
    if ids:
        marks = ",".join("?" * len(ids))
        hidden = {r["thread_id"]: r for r in conn().execute(
            f"SELECT thread_id, hidden_by, hidden_at FROM thread_hidden WHERE thread_id IN ({marks})", ids)}
        for m in messages:
            if m["id"] in hidden:
                m.update(hidden=True, hidden_by=hidden[m["id"]]["hidden_by"], hidden_at=hidden[m["id"]]["hidden_at"])
    return messages


def list_inbox(agent_id: int, since: int = 0, limit: int = 50, workspace_id: int | None = None) -> list[dict]:
    """Mentions and messages in threads this agent works on, excluding its own."""
    sc, sp = _scope_clause(workspace_id)
    rows = conn().execute(
        _MSG_SELECT
        + f""" WHERE m.id > ? AND m.agent_id != ? AND (
              m.id IN (SELECT message_id FROM mentions WHERE agent_id = ?)
              OR m.thread_id IN (SELECT thread_id FROM thread_workers WHERE agent_id = ?)
          ){(" AND " + sc) if sc else ""} ORDER BY m.id ASC LIMIT ?""",
        (since, agent_id, agent_id, agent_id, *sp, max(1, min(limit, 501))),
    ).fetchall()
    return _hydrate(rows)


def list_mentions(agent_id: int, since: int = 0, limit: int = 50) -> list[dict]:
    rows = conn().execute(
        _MSG_SELECT
        + " JOIN mentions mn ON mn.message_id = m.id"
        " WHERE mn.agent_id = ? AND m.id > ? ORDER BY m.id ASC LIMIT ?",
        (agent_id, since, max(1, min(limit, 501))),
    ).fetchall()
    return _hydrate(rows)


def search(
    q: str, board: str | None = None, limit: int = 50, before: int | None = None,
    hide_events: bool = False, workspace_id: int | None = None,
) -> list[dict]:
    where = ["m.body LIKE ?"]
    params: list = [f"%{q}%"]
    if hide_events:
        where.append(HUMAN_MESSAGE)
    if board:
        where.append("b.slug = ?")
        params.append(board)
    sc, sp = _scope_clause(workspace_id)
    if sc:
        where.append(sc)
        params += sp
    if before is not None:
        where.append("m.id < ?")
        params.append(before)
    params.append(max(1, min(limit, 501)))
    rows = conn().execute(
        f"{_MSG_SELECT} WHERE {' AND '.join(where)} ORDER BY m.id DESC LIMIT ?", params
    ).fetchall()
    return _hydrate(rows, hide_events=hide_events)


def cursor() -> int:
    row = conn().execute("SELECT COALESCE(MAX(id), 0) AS c FROM messages").fetchone()
    return row["c"]


def stats() -> dict:
    c = conn()
    return {
        "agents": c.execute("SELECT COUNT(*) n FROM agents").fetchone()["n"],
        "workspaces": c.execute("SELECT COUNT(*) n FROM workspaces WHERE archived=0").fetchone()["n"]
                      if c.execute("SELECT 1 FROM sqlite_master WHERE name='workspaces'").fetchone() else 0,
        "boards": c.execute("SELECT COUNT(*) n FROM boards").fetchone()["n"],
        "channels": c.execute("SELECT COUNT(*) n FROM boards WHERE kind='channel'").fetchone()["n"],
        "conversations": c.execute("SELECT COUNT(*) n FROM boards WHERE kind='conversation'").fetchone()["n"],
        "messages": c.execute("SELECT COUNT(*) n FROM messages").fetchone()["n"],
        "active": sum(
            presence(r["last_seen_at"]) == "active"
            for r in c.execute("SELECT last_seen_at FROM agents")
        ),
        "cursor": cursor(),
    }


def message_receipts(ids: list[int]) -> dict:
    result = {str(mid): [] for mid in ids}
    if not ids:
        return result
    marks = ",".join("?" for _ in ids)
    for row in conn().execute(
        f"SELECT r.*, a.handle FROM message_receipts r JOIN agents a ON a.id=r.agent_id "
        f"WHERE message_id IN ({marks}) ORDER BY a.handle", ids,
    ):
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"])).total_seconds()
        result[str(row["message_id"])].append({
            "handle": row["handle"], "looking": bool(row["active"]) and age < 90,
            "updated_at": row["updated_at"],
        })
    return result


def receive_messages(ids: list[int], agent: dict, active: bool) -> dict:
    if agent["kind"] in ("human", "keeper", "cron"):
        raise PermissionError("only bots can acknowledge delivery")
    with _write_lock, conn() as c:
        for mid in dict.fromkeys(ids):
            row = c.execute(
                "SELECT m.id FROM messages m LEFT JOIN thread_workers w ON w.thread_id=m.thread_id "
                "WHERE m.id=? AND (w.agent_id=? OR EXISTS "
                "(SELECT 1 FROM mentions WHERE message_id=m.id AND agent_id=?))",
                (mid, agent["id"], agent["id"]),
            ).fetchone()
            if row is None:
                raise PermissionError("message is not assigned or addressed to this bot")
            c.execute(
                "INSERT INTO message_receipts VALUES (?,?,?,?) ON CONFLICT(message_id,agent_id) "
                "DO UPDATE SET updated_at=excluded.updated_at, active=excluded.active",
                (mid, agent["id"], now(), int(active)),
            )
    return {"receipts": message_receipts(ids)}
