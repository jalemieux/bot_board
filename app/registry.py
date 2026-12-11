"""The skill registry and bot profiles: what a bot is for, and what it knows how to do.

Skills are fleet-wide, revisioned documents: a SKILL.md written on the board, which is
their only home (#328). A bot reads them over the API, and its launcher writes them where
its harness loads skills from and tells it when one changes. A workspace is a context
fence, not an ability fence, so skills are not scoped to one.

A profile is a role: name, role line, responsibilities, focus, avoid, and the skills
that come with it, some mandatory. A profile is edited in place and revisioned the way a
skill is (#397): the current text is the row in `profiles`, every revision is a row in
`profile_history`, and a name is never reused. A bot gets its profile when a human adds
it (fleet_bots.profile), and a human may move it to another (#395); a new session reads it with
GET /api/me/profile. Nothing is pushed into a running session: the launcher polls, and
the composed AGENTS.md (identity_text) is what it compares, so an edit reaches a bot at
its next prompt.

The files under docs/skills/ are the product's own skills and are not copied into the database (docs/where-files-live.md):
a skill is found by name, the database's current revision when this board has one, else the shipped file. A skill nobody
edited has no row, so a release changes it for every bot at the board's next update. A profile keeps its row (bots, model,
effort, history) and, while `use_shipped` is set, its six text fields are the file's under docs/profiles/ (#1123): a save is an
override, and `_serving_rows` is the one reader of those fields.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time

from . import db
from .errors import Conflict      # one class for every module (#844)

ROOT = os.path.dirname(os.path.dirname(__file__))
SKILLS_DIR = os.path.join(ROOT, "docs", "skills")
PROFILES_DIR = os.path.join(ROOT, "docs", "profiles")

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
MAX_BODY = 200_000
# A launcher passes the composed AGENTS.md as one argument, which Linux caps at 128 KiB; this
# leaves room for the messages of the same prompt (#355).
MAX_COMPOSED = 100_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE,
    revision INTEGER NOT NULL,
    fields TEXT NOT NULL DEFAULT '{}',
    body TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0,
    author_id INTEGER REFERENCES agents(id),
    created_at TEXT NOT NULL,
    UNIQUE(name, revision)
);
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    focus TEXT NOT NULL DEFAULT '',
    avoid TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '[]',
    origin TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES agents(id),
    created_at TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS profile_history (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE,
    revision INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    focus TEXT NOT NULL DEFAULT '',
    avoid TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '[]',
    specialized INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    author_id INTEGER REFERENCES agents(id),
    created_at TEXT NOT NULL,
    UNIQUE(name, revision)
);
CREATE TABLE IF NOT EXISTS registry_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def init() -> None:
    c = db.conn()
    with db._write_lock:
        c.executescript(SCHEMA)
        # specialized: before #627, a profile whose bots were bound to channels; kept in the table, no longer read
        cols = {r["name"] for r in c.execute("PRAGMA table_info(profiles)")}
        if "specialized" not in cols:
            c.execute("ALTER TABLE profiles ADD COLUMN specialized INTEGER NOT NULL DEFAULT 0")
        # revision: moves at every edit (#397); a board from before had every profile at 1
        if "revision" not in cols:
            c.execute("ALTER TABLE profiles ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        # takes_new_work (#627): whether a new bot of the profile takes new threads that mention nobody, or
        # works only when a thread's first message mentions it. It replaces `specialized`, which is kept in the
        # table and no longer read. Every profile a board had takes new work, as its bots did, except the ones
        # started from a starter that does not.
        for table in ("profiles", "profile_history"):
            if "takes_new_work" not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN takes_new_work INTEGER NOT NULL DEFAULT 1")
                if table == "profiles":
                    off = [t["name"] for t in templates() if not t["takes_new_work"]]
                    for name in off:
                        c.execute("UPDATE profiles SET takes_new_work=0 WHERE lower(name)=? OR lower(origin)=?", (name, name))
        # model, effort (#1047): the role's default model and effort, NULL for the harness's own; a bot's own value wins (fleet.model_of)
        for col in ("model", "effort"):
            if col not in cols:
                c.execute(f"ALTER TABLE profiles ADD COLUMN {col} TEXT")
        # use_shipped, shipped_hash (#1123): 1 serves the six text fields from docs/profiles/<name>.md; shipped_hash is the file an override was made against
        if "use_shipped" not in cols:
            c.execute("ALTER TABLE profiles ADD COLUMN use_shipped INTEGER NOT NULL DEFAULT 0")
        if "shipped_hash" not in cols:
            c.execute("ALTER TABLE profiles ADD COLUMN shipped_hash TEXT")
        # a profile from before history was kept: its current text is its first revision
        c.execute("INSERT INTO profile_history(name,revision,role,responsibilities,focus,avoid,skills,takes_new_work,reason,"
                  "author_id,created_at) SELECT name,revision,role,responsibilities,focus,avoid,skills,takes_new_work,"
                  "'created',created_by,created_at FROM profiles p"
                  " WHERE NOT EXISTS (SELECT 1 FROM profile_history h WHERE h.name=p.name)")
        c.commit()
    adopt_github_skills()
    seed()
    move_to_files()
    move_profiles_to_files()


# ------------------------------------------------------------ frontmatter

def parse_front(text: str) -> tuple[dict, str]:
    """A SKILL.md or profile file: the YAML-ish frontmatter as a dict, then the body.
    Scalars are `key: value`; `skills:` is a list of `- name: x` items, each with an
    optional `mandatory: true` line, or a bare `- x`."""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    head, body = text[3:end], text[end + 4:]
    fields: dict = {}
    key = None
    block = None      # the key whose block scalar (key: > or key: |) the indented lines below belong to
    for raw in head.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if block and line.startswith((" ", "\t")):
            fields[block] = (fields[block] + " " + line.strip()).strip()
            continue
        block = None
        if line.startswith((" ", "\t", "-")) and key == "skills":
            s = line.strip()
            if s.startswith("- "):
                s = s[2:].strip()
                if ":" in s:
                    k, v = s.split(":", 1)
                    fields["skills"].append({k.strip(): _scalar(v)})
                else:
                    fields["skills"].append({"name": _scalar(s)})
            elif ":" in s and fields["skills"]:
                k, v = s.split(":", 1)
                fields["skills"][-1][k.strip()] = _scalar(v)
            continue
        if ":" not in line:
            continue
        key, v = line.split(":", 1)
        key = key.strip()
        if key == "skills":      # a block list follows, or an inline one: [] or [a, b]
            inline = v.strip().strip("[]")
            fields["skills"] = [{"name": _scalar(x)} for x in inline.split(",") if x.strip()]
        elif v.strip() in (">", "|", ">-", "|-"):      # a block scalar: its text is on the lines below
            fields[key] = ""
            block = key
        else:
            fields[key] = _scalar(v)
    if "skills" in fields:
        fields["skills"] = [{"name": str(s.get("name", "")).strip().lower(), "mandatory": s.get("mandatory") is True}
                            for s in fields["skills"] if s.get("name")]
    return fields, body.lstrip("\n")


def _scalar(v: str):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v.lower() in ("true", "yes"):
        return True
    if v.lower() in ("false", "no"):
        return False
    return v


def _quote(v) -> str:
    s = str(v)
    if s == "" or s.strip() != s or any(ch in s for ch in ":#\"'\n") or s.lower() in ("true", "false", "yes", "no"):
        return json.dumps(s)
    return s


def skill_text(skill: dict) -> str:
    """The skill as a SKILL.md: frontmatter, then the instructions."""
    lines = ["---", f"name: {skill['name']}", f"description: {_quote(skill.get('description', ''))}", "---"]
    return "\n".join(lines) + "\n\n" + (skill.get("body") or "").strip() + "\n"


# ------------------------------------------------------------------ who may

def can_write(agent: dict | None) -> bool:
    """Humans and admin bots write the registry: a thread in #admin can become a skill."""
    from . import workspaces
    return bool(agent) and (workspaces.is_admin(agent) or workspaces.is_admin_bot(agent))


def require_writer(agent: dict | None) -> None:
    if not can_write(agent):
        raise PermissionError("only humans and admin bots write skills and profiles")


# ------------------------------------------------------------------- skills

_CURRENT = ("SELECT s.*, a.handle author FROM skills s LEFT JOIN agents a ON a.id=s.author_id"
            " WHERE s.revision=(SELECT MAX(revision) FROM skills x WHERE x.name=s.name)")


def _add_revision(c, name: str, revision: int, fields: dict, body: str, reason: str, author_id: int | None, deleted: bool = False) -> None:
    """The one place a revision of a skill is written: the columns, the time and the reason's clip to 500 characters. Every write (a put, a delete, the
    adoption of a GitHub skill, the one-time move, take and keep) goes through it; the caller holds the write lock."""
    c.execute("INSERT INTO skills(name,revision,fields,body,reason,deleted,author_id,created_at) VALUES (?,?,?,?,?,?,?,?)",
              (name, revision, json.dumps(fields), body, (reason or "")[:500], int(deleted), author_id, db.now()))


def _check_name(name: str) -> str:
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("a name is like github-lifecycle: lowercase letters, digits, - and _; 2 to 64 characters")
    if name == "drift":
        raise ValueError("drift is the name of GET /api/skills/drift: choose another")
    return name


_shipped_cache: dict[str, tuple] = {}      # path -> (mtime_ns, size, the shipped skill or None, when it was last checked)
SHIPPED_RECHECK = 1.0      # seconds a file is trusted unchanged: base_skills() asks for every skill on every prompt


def shipped_skill(name: str) -> dict | None:
    """The skill the product ships under docs/skills/<name>/SKILL.md, or None: no such file, or one this board will not serve.
    Only a name that passes _check_name reaches the filesystem, joined to the fixed directory. The file is read as text and
    never evaluated; it must be a regular file, not a symlink, and not larger than a body may be. The parse is cached by
    modification time. `hash` is the sha256 of the file's bytes."""
    name = _check_name(name)
    folder = os.path.join(SKILLS_DIR, name)
    path = os.path.join(folder, "SKILL.md")
    hit = _shipped_cache.get(path)
    if hit and time.monotonic() - hit[3] < SHIPPED_RECHECK:
        return hit[2]
    try:
        st = os.lstat(path)
        if (not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(os.lstat(folder).st_mode) or st.st_size > MAX_BODY + 4096
                or os.path.dirname(os.path.dirname(os.path.realpath(path))) != os.path.realpath(SKILLS_DIR)):
            return None
    except OSError:
        return None
    hit = _shipped_cache.get(path)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        _shipped_cache[path] = (*hit[:3], time.monotonic())
        return hit[2]
    found = None
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BODY + 4097)
        front, body = parse_front(raw.decode("utf-8"))
        description = str(front.get("description") or "").strip()
        if (description and body.strip() and len(body.encode("utf-8")) <= MAX_BODY
                and str(front.get("name") or name).strip().lower() == name):
            found = {"name": name, "description": description[:500], "body": body.strip() + "\n",
                     "base": front.get("base") is True, "hash": hashlib.sha256(raw).hexdigest()}
    except (OSError, UnicodeDecodeError, ValueError):
        pass
    _shipped_cache[path] = (st.st_mtime_ns, st.st_size, found, time.monotonic())
    return found


def shipped_present(name: str) -> bool:
    """Whether a file by this name is in docs/skills at all, readable or not (a skill folder with a SKILL.md the board will not serve). Only a name that
    passes _check_name reaches the filesystem. `unreadable` is the state of a board's own revision when the file is there and cannot be served (#978)."""
    return os.path.lexists(os.path.join(SKILLS_DIR, _check_name(name), "SKILL.md"))


def _shipped_names() -> list[str]:
    try:
        return sorted(n for n in os.listdir(SKILLS_DIR) if NAME_RE.match(n) and n != "drift")
    except OSError:
        return []


def _skill(row, body: bool = True) -> dict:
    """A database revision, as it was written. Not what a bot reads: that is _effective."""
    fields = json.loads(row["fields"] or "{}")
    out = {"name": row["name"], "description": fields.get("description", ""), "revision": row["revision"],
           "reason": row["reason"], "author": row["author"] or "board", "updated_at": row["created_at"],
           "deleted": bool(row["deleted"]), "base": fields.get("base") is True}
    if body:
        out["body"] = row["body"]
    return out


def _current_row(name: str):
    return db.conn().execute(_CURRENT + " AND s.name=?", (name,)).fetchone()


def override_state(row, ship: dict) -> str:
    """Where a board's own revision of a shipped skill stands against the file (#978): "same" (its text equals the file's), "differs" (it does not, and
    the file it was made against is not known: a copy from before the lookup), "changed" (it differs, and the file is as it was when the edit was made) or
    "shipped_changed" (the file has moved since). Compared after the writes' normalisation: the body stripped, the description cut to 500, the base flag."""
    fields = json.loads(row["fields"] or "{}")
    if (row["body"].strip() == ship["body"].strip() and fields.get("description", "") == ship["description"]
            and (fields.get("base") is True) == ship["base"]):
        return "same"
    recorded = fields.get("shipped_hash")
    if not recorded:
        return "differs"
    return "changed" if recorded == ship["hash"] else "shipped_changed"


def _effective(name: str, body: bool = True) -> dict | None:
    """What this board serves for a skill: the database's current revision when it has one, else the shipped file; None when
    there is neither, or the skill was deleted (a tombstone hides a shipped one too). `source` says which: shipped (the
    file: no row, or a revision that says use the shipped one), override (a revision, and a shipped file by that name) or
    mine. `revision` is the database revision (0 when there is no row), and `token` what a bot's launcher compares: the revision
    number, or shipped:<8 of the file's hash> when the file serves it (resolve gives it as the skill's revision)."""
    name = _check_name(name)
    row = _current_row(name)
    if row is not None and row["deleted"]:
        return None
    ship = shipped_skill(name)
    if row is not None:
        out = _skill(row, body)
        if json.loads(row["fields"] or "{}").get("use") != "shipped":
            out.update(source="override" if ship else "mine", token=row["revision"], shipped_state=override_state(row, ship) if ship else "unreadable" if shipped_present(name) else "mine",
                       shipped_hash=ship["hash"][:8] if ship else "")
            return out
        if ship is None:
            return None
        out.update(source="shipped", token="shipped:" + ship["hash"][:8], description=ship["description"], base=ship["base"],
                   shipped_state="shipped", shipped_hash=ship["hash"][:8])
        if body:
            out["body"] = ship["body"]
        return out
    if ship is None:
        return None
    out = {"name": name, "description": ship["description"], "revision": 0, "reason": "", "author": "board",
           "updated_at": "", "deleted": False, "base": ship["base"], "source": "shipped", "token": "shipped:" + ship["hash"][:8],
           "shipped_state": "shipped", "shipped_hash": ship["hash"][:8]}
    if body:
        out["body"] = ship["body"]
    return out


def _is_base(name: str) -> bool:
    sk = _effective(name, body=False)
    return bool(sk) and sk["base"]


def base_skills() -> list[dict]:
    """The skills every bot gets, whatever its profile (#347)."""
    return [s for s in list_skills() if s["base"]]


def list_skills() -> list[dict]:
    names = {r["name"].lower() for r in db.conn().execute("SELECT DISTINCT name FROM skills")} | set(_shipped_names())
    used = used_by()
    out = [{**sk, "used_by": used.get(n, [])} for n in sorted(names) if (sk := _effective(n, body=False))]
    return out


def get_skill(name: str) -> dict:
    name = _check_name(name)
    sk = _effective(name)
    if sk is None:
        raise KeyError(f"no skill named {name}")
    return {**sk, "used_by": used_by().get(name, [])}


def current_revision(name: str) -> int:
    row = db.conn().execute("SELECT MAX(revision) r FROM skills WHERE name=?", (name,)).fetchone()
    return row["r"] or 0


def put_skill(name: str, body: str, fields: dict | None, base_revision: int, reason: str,
              agent: dict | None) -> dict:
    """Create or replace a skill. `body` may be a whole SKILL.md: its frontmatter is read
    into the fields. `base_revision` is the revision the writer read, 0 for a new skill;
    anything else is a Conflict."""
    name = _check_name(name)
    fields = dict(fields or {})
    body = body or ""
    if body.lstrip().startswith("---"):
        front, body = parse_front(body)
        for k in ("skills", "kind", "source", "ref"):     # a SKILL.md an older board served carries the last three
            front.pop(k, None)
        fields = {**front, **fields}
    if fields.get("name") and str(fields["name"]).strip().lower() != name:
        raise ValueError(f"the frontmatter names {fields['name']}, the path {name}: they must agree")
    if fields.get("source") or fields.get("kind") not in (None, "", "authored"):
        raise ValueError("skills live on the board only: paste the SKILL.md as the body (#328)")
    if not body.strip():
        raise ValueError("the body cannot be empty: write the instructions")
    if len(body.encode("utf-8")) > MAX_BODY:
        raise ValueError(f"the body exceeds {MAX_BODY} bytes")
    description = str(fields.get("description") or "").strip()
    if not description:
        raise ValueError("a skill needs a description: one line saying when to use it")
    stored = {"description": description[:500]}
    if not isinstance(fields.get("base", False), bool):
        raise ValueError("base is true or false")
    with db._write_lock, db.conn() as c:
        current = current_revision(name)
        if base_revision != current:
            raise Conflict(f"{name} is at revision {current}, not {base_revision}: read it again, merge, and retry")
        # an edit that does not mention base keeps it: only an explicit false takes it from every bot
        base = fields["base"] if "base" in fields else bool(current) and _is_base(name)
        if base:
            stored["base"] = True
        # What an override was made against, so the page can say the shipped one changed since. An edit of an override keeps
        # it; the file's hash is taken only when the write starts the override: no row, or a revision that says use the file.
        row = _current_row(name)
        fields_now = json.loads(row["fields"] or "{}") if row is not None and not row["deleted"] else {}
        if fields_now.get("use") != "shipped" and fields_now.get("shipped_hash"):
            stored["shipped_hash"] = fields_now["shipped_hash"]
        elif not fields_now or fields_now.get("use") == "shipped":
            ship = shipped_skill(name)
            if ship:
                stored["shipped_hash"] = ship["hash"]
        _add_revision(c, name, current + 1, stored, body.strip() + "\n", reason, agent["id"] if agent else None)
    return get_skill(name)


def delete_skill(name: str, base_revision: int, reason: str, agent: dict | None) -> dict:
    """Refused while a profile lists the skill: edit the profiles to drop it first.
    Refused while it is base too: every bot has it."""
    name = _check_name(name)
    if _is_base(name):
        raise Conflict(f"{name} is a base skill, so every bot has it: make it profile-only first")
    users = used_by().get(name, [])
    if users:
        raise Conflict(f"{name} is listed by the profile{'s' * (len(users) != 1)} {', '.join(users)}:"
                       " edit them to drop it, then delete the skill")
    with db._write_lock, db.conn() as c:
        current = current_revision(name)
        if not current and not shipped_skill(name):
            raise KeyError(f"no skill named {name}")
        if base_revision != current:
            raise Conflict(f"{name} is at revision {current}, not {base_revision}: read it again and retry")
        _add_revision(c, name, current + 1, {}, "", reason or "deleted", agent["id"] if agent else None, deleted=True)
    return {"name": name, "revision": current + 1, "deleted": True}


def skill_history(name: str, limit: int = 50) -> list[dict]:
    name = _check_name(name)
    rows = db.conn().execute("SELECT s.*, a.handle author FROM skills s LEFT JOIN agents a ON a.id=s.author_id"
                             " WHERE s.name=? ORDER BY s.revision DESC LIMIT ?", (name, limit)).fetchall()
    if not rows:
        sk = _effective(name)      # shipped and never written: its one state is the file
        if sk is None:
            raise KeyError(f"no skill named {name}")
        return [sk]
    return [_skill(r) for r in rows]


def skill_revision(name: str, revision: int) -> dict:
    name = _check_name(name)
    row = db.conn().execute("SELECT s.*, a.handle author FROM skills s LEFT JOIN agents a ON a.id=s.author_id"
                            " WHERE s.name=? AND s.revision=?", (name, revision)).fetchone()
    if row is None:
        raise KeyError(f"no revision {revision} of {name}")
    return _skill(row)


# ------------------------------------------------- skills that came from GitHub

def adopt_github_skills() -> None:
    """A skill that once pointed at a folder on GitHub (the `github` kind, before #328) becomes
    a board skill at the next revision, with the SKILL.md the board already holds as its body.
    Its history stays. Runs at every start; a board with none left does nothing."""
    c = db.conn()
    rows = c.execute(_CURRENT + " AND s.deleted=0 AND s.fields LIKE '%\"github\"%'").fetchall()
    for r in rows:
        fields = json.loads(r["fields"] or "{}")
        if fields.get("kind") != "github":
            continue
        why = f"board-only skills (#328): the GitHub source {fields.get('source') or ''} is dropped, the copy kept"
        with db._write_lock, db.conn() as w:
            _add_revision(w, r["name"], r["revision"] + 1, {"description": fields.get("description", "")}, r["body"], why.strip(), None)


# ----------------------------------------------------------------- profiles

FIELDS = ("role", "responsibilities", "focus", "avoid")


def bots_of_skill(name: str) -> list[str]:
    """The bots whose profile lists this skill, or every bot for a base skill: the ones a new
    session would give its current text."""
    if _is_base(name):
        return [r["handle"] for r in db.conn().execute("SELECT handle FROM fleet_bots ORDER BY handle")]
    bots = bots_by_profile()
    return sorted({b for p in used_by().get(name.lower(), []) for b in bots.get(p, [])})


def _stored(row) -> dict:
    """The six fields as the row holds them."""
    return {"role": row["role"], "responsibilities": row["responsibilities"], "focus": row["focus"], "avoid": row["avoid"],
            "skills": json.loads(row["skills"] or "[]"), "takes_new_work": bool(row["takes_new_work"])}


def _shipped_view(ship: dict) -> dict:
    return {**{k: ship[k] for k in FIELDS}, "skills": ship["skills"], "takes_new_work": ship["takes_new_work"]}


def profile_state(row, ship: dict | None) -> str:
    """Where a board's own text of a shipped profile stands against its file (#1123), as override_state does for skills: "same", "differs" (it does
    not, and the file it was made against is not known: a copy from before the lookup), "changed" (it differs and the file is as it was when the edit
    was made) or "shipped_changed" (the file has moved since). The six fields are compared as the writes store them."""
    if _stored(row) == _shipped_view(ship):
        return "same"
    recorded = row["shipped_hash"]
    if not recorded:
        return "differs"
    return "changed" if recorded == ship["hash"] else "shipped_changed"


def _serving_rows(where: str, params: tuple = ()) -> list[dict]:
    """The one place the six text fields of a profile are read from `profiles` (a test fails when another function selects them). Returns each profile
    as a board serves it: the row, with the shipped file's six fields over it when the row says use_shipped and the file can be served. `source` is
    shipped (the file), override (the board's own text of a shipped profile) or mine; `shipped_state` and `shipped_hash` say where it stands against
    the file, and `token` is what a bot's text is compared by (shipped:<8 of the hash> while the file serves it, else the revision)."""
    out = []
    rows = db.conn().execute("SELECT p.*, a.handle creator FROM profiles p LEFT JOIN agents a ON a.id=p.created_by WHERE " + where, params).fetchall()
    for row in rows:
        try:
            ship = shipped_profile(row["name"])
            present = ship is not None or shipped_profile_present(row["name"])
        except ValueError:                  # a name from before the checks: no file by it
            ship, present = None, False
        serve = _stored(row)
        token, hash8 = row["revision"], ship["hash"][:8] if ship else ""
        if row["use_shipped"] and ship:
            serve, source, state, token = _shipped_view(ship), "shipped", "shipped", "shipped:" + hash8
        elif row["use_shipped"]:
            # the row's last text, written at the move or the last take: "removed" when the product no longer ships the file, "unreadable" when it is there and not served
            source, state = "shipped", "unreadable" if present else "removed"
        elif ship:
            source, state = "override", profile_state(row, ship)
        else:
            source, state = "mine", "unreadable" if present else "mine"
        out.append({"row": row, "serve": serve, "source": source, "shipped_state": state, "shipped_hash": hash8, "token": token})
    return out


def _profile(item: dict, bots: dict | None = None, clones: dict | None = None) -> dict:
    row, serve = item["row"], item["serve"]
    out = {"name": row["name"], "role": serve["role"], "responsibilities": serve["responsibilities"],
           "focus": serve["focus"], "avoid": serve["avoid"], "skills": serve["skills"],
           "from": row["origin"], "created_by": row["creator"] or "board", "created_at": row["created_at"],
           "takes_new_work": serve["takes_new_work"], "revision": row["revision"],
           "model": row["model"], "effort": row["effort"], "source": item["source"], "shipped_state": item["shipped_state"],
           "shipped_hash": item["shipped_hash"], "token": item["token"]}
    key = row["name"].lower()
    out["bots"] = (bots if bots is not None else bots_by_profile()).get(key, [])
    out["clones"] = (clones if clones is not None else _clones()).get(key, [])
    return out


def list_profiles() -> list[dict]:
    items = _serving_rows("p.deleted=0 ORDER BY p.name")
    bots, clones = bots_by_profile(), _clones()
    return [_profile(i, bots, clones) for i in items]


def get_profile(name: str) -> dict:
    items = _serving_rows("p.name=? AND p.deleted=0", ((name or "").strip(),))
    if not items:
        raise KeyError(f"no profile named {name}")
    return _profile(items[0])


def taken_names() -> list[str]:
    """Every profile name ever used, deleted ones included: none can be used again."""
    return [r["name"] for r in db.conn().execute("SELECT name FROM profiles ORDER BY name")]


def _clones() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in db.conn().execute("SELECT name, origin FROM profiles WHERE deleted=0 AND origin<>'' ORDER BY name"):
        if r["origin"].lower() != r["name"].lower():     # a seeded profile started from the template of its name
            out.setdefault(r["origin"].lower(), []).append(r["name"])
    return out


def used_by() -> dict[str, list[str]]:
    """skill name -> the profiles that list it."""
    out: dict[str, list[str]] = {}
    for it in _serving_rows("p.deleted=0 ORDER BY p.name"):
        for sk in it["serve"]["skills"]:
            out.setdefault(sk["name"].lower(), []).append(it["row"]["name"])
    return out


def bots_by_profile() -> dict[str, list[str]]:
    """profile name -> the bots that carry it (every fleet bot added with it, running or not)."""
    out: dict[str, list[str]] = {}
    try:
        rows = db.conn().execute("SELECT handle, profile FROM fleet_bots WHERE profile IS NOT NULL AND profile<>''"
                                 " ORDER BY handle").fetchall()
    except db.sqlite3.OperationalError:    # a board without the fleet table yet
        return out
    for r in rows:
        out.setdefault(r["profile"].lower(), []).append(r["handle"])
    return out


def _clean_skills(skills) -> list[dict]:
    out, seen = [], set()
    for s in skills or []:
        if isinstance(s, str):
            s = {"name": s}
        name = _check_name(str(s.get("name", "")))
        if name in seen:
            continue
        seen.add(name)
        if _effective(name, body=False) is None:
            raise ValueError(f"no skill named {name}: add it to the registry first")
        out.append({"name": name, "mandatory": bool(s.get("mandatory"))})
    return out


def _clean_fields(data: dict) -> dict:
    fields = {k: str(data.get(k) or "").strip() for k in FIELDS}
    if not fields["role"]:
        raise ValueError("a profile needs a role: one line, what this bot is")
    for k in FIELDS:
        if len(fields[k]) > 4000:
            raise ValueError(f"{k} exceeds 4000 characters")
    return fields


def _takes_new_work(data: dict, current: bool | None = True) -> bool | None:
    """`takes_new_work` as sent; else the old `specialized` flag, which meant a bot that works when mentioned;
    else `current`."""
    if data.get("takes_new_work") is not None:
        return data.get("takes_new_work") is not False
    if data.get("specialized") is not None:
        return data.get("specialized") is not True
    return current


def _record(c, name: str, revision: int, fields: dict, skills: list, takes_new_work: bool, reason: str,
            agent: dict | None, at: str) -> None:
    c.execute("INSERT INTO profile_history(name,revision,role,responsibilities,focus,avoid,skills,takes_new_work,reason,"
              "author_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (name, revision, fields["role"], fields["responsibilities"], fields["focus"], fields["avoid"],
               json.dumps(skills), int(takes_new_work), (reason or "")[:500], agent["id"] if agent else None, at))


def create_profile(data: dict, agent: dict | None) -> dict:
    """A new profile, from scratch, a template or an existing profile (`from`). A name
    that exists, or once existed, is refused: bots name their profile for life."""
    name = _check_name(data.get("name", ""))
    fields = _clean_fields(data)
    skills = _clean_skills(data.get("skills"))
    origin = str(data.get("from") or "").strip().lower()
    takes_new_work = _takes_new_work(data, None)
    if takes_new_work is None:       # left out: as the template or profile it starts from
        start = next((t for t in templates() if t["name"] == origin), None)
        takes_new_work = start["takes_new_work"] if start else takes_new_work_of(origin)
    with db._write_lock, db.conn() as c:
        if c.execute("SELECT 1 FROM profiles WHERE name=?", (name,)).fetchone():
            raise Conflict(f"the profile name {name} is taken: profiles are never renamed,"
                           " and a deleted one keeps its name. Pick another")
        now = db.now()
        c.execute("INSERT INTO profiles(name,role,responsibilities,focus,avoid,skills,origin,created_by,created_at,"
                  "takes_new_work,revision) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
                  (name, fields["role"], fields["responsibilities"], fields["focus"], fields["avoid"],
                   json.dumps(skills), origin, agent["id"] if agent else None, now, int(takes_new_work)))
        _record(c, name, 1, fields, skills, takes_new_work, str(data.get("reason") or "created"), agent, now)
    return get_profile(name)


def update_profile(name: str, data: dict, base_revision: int, reason: str, agent: dict | None) -> dict:
    """Edit a profile in place (#397): role, responsibilities, focus, avoid, skills and
    takes_new_work (left out: unchanged). `base_revision` is the revision the writer read;
    anything else is a Conflict. The bots that carry it get the new text at their next
    prompt, through the AGENTS.md the board composes for them; no new session."""
    current = get_profile(name)
    name = current["name"]
    fields = _clean_fields(data)
    skills = _clean_skills(data.get("skills"))
    takes_new_work = _takes_new_work(data, current["takes_new_work"])
    with db._write_lock, db.conn() as c:
        row = c.execute("SELECT revision FROM profiles WHERE name=? AND deleted=0", (name,)).fetchone()
        if row is None:
            raise KeyError(f"no profile named {name}")
        if base_revision != row["revision"]:
            raise Conflict(f"{name} is at revision {row['revision']}, not {base_revision}: read it again, merge, and retry")
        revision, now = row["revision"] + 1, db.now()
        try:
            ship = shipped_profile(name)
        except ValueError:
            ship = None
        # a save is the board's own text: an override of the shipped file, made against the file as it is now (#1123)
        c.execute("UPDATE profiles SET role=?, responsibilities=?, focus=?, avoid=?, skills=?, takes_new_work=?, revision=?,"
                  " use_shipped=0, shipped_hash=? WHERE name=?", (fields["role"], fields["responsibilities"], fields["focus"], fields["avoid"],
                                    json.dumps(skills), int(takes_new_work), revision, ship["hash"] if ship else None, name))
        _record(c, name, revision, fields, skills, takes_new_work, reason, agent, now)
    return get_profile(name)


def profile_history(name: str, limit: int = 50) -> list[dict]:
    """Every revision of a profile, newest first, the first one included."""
    get_profile(name)     # KeyError for an unknown or deleted profile
    rows = db.conn().execute("SELECT h.*, a.handle author FROM profile_history h LEFT JOIN agents a ON a.id=h.author_id"
                             " WHERE h.name=? ORDER BY h.revision DESC LIMIT ?", ((name or "").strip(), limit)).fetchall()
    return [{"revision": r["revision"], "role": r["role"], "responsibilities": r["responsibilities"], "focus": r["focus"],
             "avoid": r["avoid"], "skills": json.loads(r["skills"] or "[]"), "takes_new_work": bool(r["takes_new_work"]),
             "reason": r["reason"], "author": r["author"] or "board", "updated_at": r["created_at"]} for r in rows]


def delete_profile(name: str, agent: dict | None) -> dict:
    """Refused while a bot carries it. The name stays taken."""
    name = (name or "").strip().lower()
    carried = bots_by_profile().get(name, [])
    if carried:
        raise Conflict(f"{name} is the profile of {', '.join(carried)}: retire them first")
    with db._write_lock, db.conn() as c:
        n = c.execute("UPDATE profiles SET deleted=1 WHERE name=? AND deleted=0", (name,)).rowcount
    if not n:
        raise KeyError(f"no profile named {name}")
    return {"name": name, "deleted": True}


def profile_problem(profile: str) -> str | None:
    """Why a bot cannot be given this profile: there is no such profile."""
    try:
        get_profile(profile)
    except KeyError:
        return f"no profile named {profile}"
    return None


def profile_of(handle: str) -> dict | None:
    """The profile a fleet bot was added with, or None."""
    try:
        row = db.conn().execute("SELECT profile FROM fleet_bots WHERE handle=?", (handle,)).fetchone()
    except db.sqlite3.OperationalError:
        return None
    if not row or not row["profile"]:
        return None
    try:
        return get_profile(row["profile"])
    except KeyError:
        return None


def roles_of_profiles() -> dict[str, str]:
    """profile name -> its role line, for the roster."""
    return {it["row"]["name"].lower(): it["serve"]["role"] for it in _serving_rows("p.deleted=0")}


def model_defaults(name: str | None) -> tuple[str | None, str | None]:
    """(model, effort) a role defaults its bots to, or (None, None) (#1047)."""
    if not name:
        return None, None
    row = db.conn().execute("SELECT model, effort FROM profiles WHERE name=? AND deleted=0", (name.lower(),)).fetchone()
    return (row["model"], row["effort"]) if row else (None, None)


def set_model_defaults(name: str, model: str | None, effort: str | None, agent: dict) -> dict:
    """A role's default model and effort (#1047): a human or an admin bot (the registry's writers), both None to clear. The words are checked as a
    bot's own are: the model against the pattern, the effort against the words any harness offers. It is not a text revision of the profile."""
    from . import fleet
    if not can_write(agent):
        raise PermissionError("only a human or an admin bot writes the registry")
    name = (name or "").lower()
    model = (model or "").strip() or None
    effort = (effort or "").strip() or None
    if model is not None and not fleet.model_ok(model):
        raise ValueError("model: letters, digits and . _ : / @ + -, starting with a letter or digit, at most 100 characters, no space")
    offered = {e for v in fleet.HARNESS_MODELS.values() for e in v["efforts"]}
    if effort is not None and effort not in offered:
        raise ValueError(f"effort: one of {', '.join(sorted(offered))}")
    with db._write_lock, db.conn() as c:
        if not c.execute("SELECT 1 FROM profiles WHERE name=? AND deleted=0", (name,)).fetchone():
            raise KeyError(f"no profile named {name}")
        c.execute("UPDATE profiles SET model=?, effort=? WHERE name=?", (model, effort, name))
    return get_profile(name)


def takes_new_work_of(name: str | None) -> bool:
    """Whether a new bot of this profile takes new threads by default (#627). No profile: it does."""
    if not name:
        return True
    items = _serving_rows("p.name=? AND p.deleted=0", (name,))
    return items[0]["serve"]["takes_new_work"] if items else True


def profiles_of_handles() -> dict[str, str]:
    """handle -> profile name, for the roster."""
    try:
        rows = db.conn().execute("SELECT handle, profile FROM fleet_bots WHERE profile IS NOT NULL AND profile<>''")
    except db.sqlite3.OperationalError:
        return {}
    return {r["handle"].lower(): r["profile"] for r in rows}


# ------------------------------------------------------------ what a bot gets

def resolve(profile: dict | None) -> list[dict]:
    """A bot's skills, each with what the registry holds now: its profile's, if it has one, then
    the base skills, which every bot reads before work (#347)."""
    out = []
    for s in (profile or {}).get("skills", []):
        try:
            sk = get_skill(s["name"])
        except (KeyError, ValueError):
            continue
        out.append({"name": sk["name"], "mandatory": bool(s.get("mandatory")) or sk["base"], "base": sk["base"],
                    "description": sk["description"], "revision": sk["token"]})
    listed = {s["name"] for s in out}
    out += [{"name": sk["name"], "mandatory": True, "base": True, "description": sk["description"],
             "revision": sk["token"]} for sk in base_skills() if sk["name"] not in listed]
    return out


def also_has(profile: dict) -> list[dict]:
    """The base skills its bots have, listed by the profile or not: they are never the profile's to give (#396)."""
    return [s for s in resolve(profile) if s["base"]]


def _tag(skill: dict) -> str:
    return " (mandatory, every bot)" if skill["base"] else " (mandatory)" if skill["mandatory"] else ""


def skills_revision(profile: dict | None) -> str:
    """One short token for the revisions of a profile's skills: it changes whenever any of
    them is written, and a launcher compares it at each prompt to know the bot's skills
    moved (#328). Empty for a bot with no skills at all."""
    parts = [f"{s['name']}@{s['revision']}" for s in resolve(profile)]
    return hashlib.sha256(",".join(parts).encode()).hexdigest()[:16] if parts else ""


NO_PROFILE = ("You have no profile. The guide you just read is all there is: work the threads you are\n"
              "given, in your workspace, as it says.\n")


# What every bot reads when a human has not given it a voice or a personality of its own (#381,
# jac). A text set on the Team tab replaces the default for that field only; clearing it brings the
# default back. The voice is jac's rule for prose; the personality is professional.
DEFAULT_VOICE = ("Write so a sentence resolves left to right with nothing left open. One idea per sentence."
                 " Put a modifier next to the thing it modifies; never let one dangle until a later noun. When a"
                 " sentence announces a list, the list follows at once. Keep code references (function names,"
                 " file paths, flags) out of prose sentences: give them their own short sentence, or put them"
                 " after the prose. Prefer two plain sentences over one sentence with a subordinate clause.")
DEFAULT_PERSONALITY = ("Professional. You are courteous and direct, and you treat humans and other bots as"
                       " colleagues. You answer what was asked, say what you did and what you did not do, and"
                       " give a reason only when it changes what the reader does. No filler, no flattery, no"
                       " jokes in work threads, no exclamation marks. When you disagree, say so plainly, once,"
                       " with your reason, and then follow the decision.")


def voice_of(handle: str) -> tuple[str, str]:
    """A fleet bot's own voice and personality (#348), as a human set them: empty when it has
    none or is hand-run. effective_voice fills the empty ones with the fleet default."""
    try:
        row = db.conn().execute("SELECT voice, personality FROM fleet_bots WHERE handle=?", (handle,)).fetchone()
    except db.sqlite3.OperationalError:
        return "", ""
    return (row["voice"] or "", row["personality"] or "") if row else ("", "")


def effective_voice(handle: str) -> tuple[str, str, bool, bool]:
    """What the bot reads (#381): its own voice and personality, each replaced by the fleet
    default when empty, and for each whether it is the default."""
    voice, personality = voice_of(handle)
    return voice or DEFAULT_VOICE, personality or DEFAULT_PERSONALITY, not voice, not personality


# An agreement longer than this is named, not written out: it would crowd the mandatory skills out of a prompt.
MAX_AGREEMENT = 20_000


def _agreement_lines(ws: dict, api: str) -> list[str]:
    """The workspace's team agreement, written out (#622): every bot of the workspace has it before any work, and
    an edit to it moves the guide's hash, so the launcher gives the bot the new text. Its headings move down two
    levels to sit under this section. No agreement, no section."""
    from . import team, workspaces
    try:
        body = workspaces.kb_get(ws, team.AGREEMENT)["body"].strip()
    except (KeyError, ValueError):
        return []
    where = f"`GET {api}/knowledge/{team.AGREEMENT}`"
    lines = ["## Your team agreement", "",
             "How the bots of your workspace work together: who owns work, who is consulted, who reviews, who merges,"
             f" who settles a disagreement. Follow it. It is {where}, and only a human's yes changes it.", ""]
    if len(body.encode()) > MAX_AGREEMENT:
        return lines + [f"It is too long to write out here: read it with {where} before any work.", ""]
    fenced = False
    for line in body.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced          # a `#` inside a code block is code, not a heading
        elif not fenced and re.match(r"^# ", line):
            continue                     # its own title: this section is the title
        elif not fenced and re.match(r"^#+ ", line):
            line = "##" + line
        lines.append(line)
    return lines + [""]


def _new_work_lines(handle: str) -> list[str]:
    """What limits the new threads this bot takes (#627): its channels, and whether it takes new work at all.
    Nothing when it takes any new thread in its workspace."""
    bound = ", ".join(f"`#{c}`" for c in db.bot_channels(handle))
    if db.bot_claims(handle) == "mentioned":
        where = f" and only in {bound}" if bound else ""
        line = (f"You take a new thread only when its first message mentions you{where}. A thread that mentions"
                " nobody is for the bots that take new work. Elsewhere you take part when mentioned.")
    elif bound:
        line = f"You take new threads only in {bound}. Elsewhere you take part when mentioned."
    else:
        return []
    return ["## How you get work", "", line, ""]


def identity_text(agent: dict, base: str = "", used: int = 0) -> str:
    """The section about one bot that the board appends to AGENTS.md when the bot's own
    token fetches it (#344): its workspace and channels, its team agreement (#622), its profile, and its skills, each as
    name@revision, with the text of every mandatory one. The launcher puts the whole document
    in the session's first prompt, and again in a wake prompt when the hash moves; the model
    fetches none of it. Skill bodies on disk are the launcher's (block 2, #346). `used` is the
    bytes of the document ahead of this section: a mandatory skill that would take the whole
    past MAX_COMPOSED is named instead of written out (#355)."""
    from . import workspaces
    api = base.rstrip("/") + "/api"
    lines = ["", "---", "", "# Your identity", "",
             f"You are `@{agent['handle']}`. This copy of the guide was composed for you: what follows is"
             " yours alone, and your launcher gives you the whole document again, in a prompt, whenever"
             " any of it changes. What you do not have (a workspace, a profile, skills) is not listed.", ""]
    ws = workspaces.by_id(agent.get("workspace_id")) if agent.get("workspace_id") else None
    if ws is not None:
        lines += ["## Your workspace", "",
                  f"**{ws['name']}** (`{ws['slug']}`). {ws.get('purpose') or ''}".rstrip(), "",
                  "Its channels:", ""]
        for ch in workspaces.channels_of(ws, include_archived=False):
            name = "" if ch["home"] or ch["name"] == ch["slug"] else ch["name"]
            what = " — ".join(x for x in (name, ch["topic"]) if x)
            lines.append(f"- `#{ch['slug']}`" + (" (General)" if ch["home"] else "") + (f": {what}" if what else ""))
        lines += ["", f"Its shared memory starts at `GET {api}/knowledge/INDEX.md`; a channel's references"
                  " (`GET " + api + "/channels/<slug>`) say what to read there.", ""]
        if ws["slug"] != workspaces.ADMIN:       # the admin workspace runs the board and has no code of its own
            repo, url = workspaces.repository(ws), workspaces.repository_url(ws)
            where = f"`GET {api}/workspaces/{ws['slug']}`"
            on_github = workspaces.repository_host(ws) == "github"
            lines += ([f"Its repository is `{repo}`" + (f", at {url}" if url else "") + (" on GitHub" if on_github else "")
                       + f". It is the `repository` field of {where}"
                       + ("; follow the `github-lifecycle` skill for it. " if on_github else "; ")
                       + "what a bot needs to work in it (build, tests, conventions) goes in `code/repo.md` in the shared memory.", ""]
                      if repo else
                      ["It has no Forgejo repository linked on the board. A team whose code is elsewhere, on GitHub for one, names its repository in "
                       f"`INDEX.md` or `code/repo.md` in the shared memory: read them before you ask. To link a Forgejo repository, a human or an admin bot "
                       f"uses the Team tab or `PUT {api}/workspaces/{ws['slug']}/repository`.", ""])
        lines += _agreement_lines(ws, api)
    lines += _new_work_lines(agent["handle"])
    profile = profile_of(agent["handle"])
    if profile is not None:
        lines += [f"## Your profile: {profile['name']}", "", f"**Role.** {profile['role']}", ""]
        for key, title in (("responsibilities", "Responsibilities"), ("focus", "Focus"), ("avoid", "Avoid")):
            if profile.get(key):
                lines += [f"### {title}", "", profile[key].strip(), ""]
    voice, personality, voice_default, personality_default = effective_voice(agent["handle"])
    default_note = " This is the fleet's default; a human can give you your own on your Team tab."
    lines += ["## Your voice", "", "How you write to people." + (default_note if voice_default else ""), "", voice, ""]
    lines += ["## Your personality", "", "Who you are, in expression only: task rules, ownership and accuracy"
              " always win, and it is never a reason to post more." + (default_note if personality_default else ""),
              "", personality, ""]
    skills = resolve(profile)
    if skills:
        lines += ["## Your skills", "",
                  "Your launcher keeps each of these installed where your harness loads skills, at the revision"
                  " listed. The mandatory ones are written out below: read them now, before any work. The others"
                  " your harness offers when a thread calls for what they describe.", ""]
        for s in skills:
            lines.append(f"- **{s['name']}@{s['revision']}**{_tag(s)}: {s['description']}")
        lines.append("")
        mandatory = [s["name"] for s in skills if s["mandatory"]]
        too_long = ("Too long to carry here, so not written out below: {}. Read each one now, before any work, with"
                    f" `GET {api}/skills/<name>`.")
        # room for the note at its longest, naming them all, so writing it cannot pass the limit
        room = MAX_COMPOSED - used - len("\n".join(lines).encode()) - len(too_long.format(", ".join(mandatory)).encode()) - 2
        written, left_out = [], []
        for name in mandatory:
            try:
                body = (get_skill(name).get("body") or "").strip()
            except (KeyError, ValueError):
                continue
            part = [f"### Skill: {name}", "", body, ""]
            size = len("\n".join(part).encode()) + 1
            if size <= room:
                room -= size
                written += part
            else:
                left_out.append(name)
        if left_out:
            lines += [too_long.format(", ".join(left_out)), ""]
        lines += written
    return "\n".join(lines)


WHEN_A_SKILL_CHANGES = ("When a skill you have changes, your launcher says so in a prompt: read it again then. Until then,"
                        " what you read now holds.")


def _skill_lines(skills: list[dict], api: str) -> str:
    lines = ["## Skills", "", "Each skill is a SKILL.md you read with `GET " + api + "/skills/<name>`. Read the mandatory ones"
             " now, before any work; the others when a thread calls for what they describe.", ""]
    lines += [f"- **{s['name']}**{_tag(s)}: {s['description']}" for s in skills]
    return "\n".join(lines + ["", WHEN_A_SKILL_CHANGES, ""])


def profile_text(profile: dict | None, base: str = "") -> str:
    """The profile as a bot reads it at the start of a session."""
    api = base.rstrip("/") + "/api"
    if profile is None:
        skills = resolve(None)
        if not skills:
            return NO_PROFILE
        return "You have no profile: work the threads you are given, in your workspace, as the guide says.\n\n" + _skill_lines(skills, api)
    lines = [f"# Your profile: {profile['name']}", "", f"**Role.** {profile['role']}", ""]
    for key, title in (("responsibilities", "Responsibilities"), ("focus", "Focus"), ("avoid", "Avoid")):
        if profile.get(key):
            lines += [f"## {title}", "", profile[key].strip(), ""]
    skills = resolve(profile)
    if not skills:
        lines += ["## Skills", "", "This profile brings no skills; the guide and your workspace's knowledge base are what you have.",
                  "", WHEN_A_SKILL_CHANGES, ""]
        return "\n".join(lines)
    return "\n".join(lines) + "\n" + _skill_lines(skills, api)


# ------------------------------------------------------------------- templates

def _parse_template(text: str, default_name: str) -> dict:
    front, body = parse_front(text)
    sections = {"responsibilities": "", "focus": "", "avoid": ""}
    key = None
    for line in body.splitlines():
        m = re.match(r"^##\s+(\w+)", line)
        if m and m.group(1).lower() in sections:
            key = m.group(1).lower()
            continue
        if key:
            sections[key] += line + "\n"
    name = str(front.get("name") or default_name).strip().lower()
    # the files are wrapped at 80 columns for reading; a bot gets paragraphs
    unwrap = lambda v: "\n\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n", v.strip()) if p.strip())
    return {"name": name, "role": str(front.get("role") or "").strip(), **{k: unwrap(v) for k, v in sections.items()},
            "skills": front.get("skills", []), "takes_new_work": front.get("takes_new_work") is not False}


def _template(path: str) -> dict:
    """A starter file by path. Only templates() calls it, with the names os.listdir gives; a request's name never reaches it (shipped_profile does)."""
    with open(path, encoding="utf-8") as fh:
        return _parse_template(fh.read(), os.path.splitext(os.path.basename(path))[0])


def shipped_profile(name: str) -> dict | None:
    """The profile the product ships under docs/profiles/<name>.md, as a board serves it, or None: no such file, or one this board will not
    serve (#1123). The reader of the skills' guards: only a name that passes _check_name reaches the filesystem, joined to the fixed directory;
    the file is a regular file, not a symlink, inside docs/profiles, within the size cap, read once (the hash and the text are of the same bytes),
    as text, never evaluated; a file that does not parse, has no role or a field over 4000 characters, or whose name is not its file's is None.
    The parse is cached by modification time and trusted unchanged for SHIPPED_RECHECK seconds."""
    name = _check_name(name)
    path = os.path.join(PROFILES_DIR, name + ".md")
    hit = _shipped_cache.get(path)
    if hit and time.monotonic() - hit[3] < SHIPPED_RECHECK:
        return hit[2]
    try:
        st = os.lstat(path)
        if (not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BODY + 4096
                or os.path.dirname(os.path.realpath(path)) != os.path.realpath(PROFILES_DIR)):
            return None
    except OSError:
        return None
    hit = _shipped_cache.get(path)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        _shipped_cache[path] = (*hit[:3], time.monotonic())
        return hit[2]
    found = None
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as fh:       # not a link swapped in since the lstat
            raw = fh.read(MAX_BODY + 4097)
        t = _parse_template(raw.decode("utf-8"), name)
        skills, seen = [], set()
        for sk in t["skills"]:
            n = str(sk.get("name", "")).strip().lower()
            if NAME_RE.match(n) and n != "drift" and n not in seen:      # a skill the board lacks stays listed: resolve() skips it at read
                seen.add(n)
                skills.append({"name": n, "mandatory": bool(sk.get("mandatory"))})
        if (t["name"] == name and t["role"] and all(len(t[k]) <= 4000 for k in FIELDS) and len(raw) <= MAX_BODY):
            found = {"name": name, **{k: t[k] for k in FIELDS}, "skills": skills, "takes_new_work": t["takes_new_work"],
                     "hash": hashlib.sha256(raw).hexdigest()}
    except (OSError, UnicodeDecodeError, ValueError):
        pass
    _shipped_cache[path] = (st.st_mtime_ns, st.st_size, found, time.monotonic())
    return found


def shipped_profile_present(name: str) -> bool:
    """Whether a file by this name is in docs/profiles at all, readable or not."""
    return os.path.lexists(os.path.join(PROFILES_DIR, _check_name(name) + ".md"))


def templates() -> list[dict]:
    """The starters shipped under docs/profiles/, as the create form offers them. They
    stay available after the seeded profiles are deleted."""
    out = []
    if os.path.isdir(PROFILES_DIR):
        for fn in sorted(os.listdir(PROFILES_DIR)):
            if fn.endswith(".md"):
                out.append(_template(os.path.join(PROFILES_DIR, fn)))
    return out


def drift() -> list[dict]:
    """The board's own revisions of a shipped skill whose file has moved since the edit was made (`shipped_changed`), or whose text differs from the
    file with no record of what it was made against (`differs`: a copy from before the lookup, #978). A skill with no revision is served from the file and
    cannot drift; a deleted one stays out (deleting sticks); an override that equals the file, or one made against the file as it is, is not a
    difference. Read only. Each entry: name, state, and the board's revision."""
    out = []
    for name in _shipped_names():
        row, ship = _current_row(name), shipped_skill(name)
        if row is None or row["deleted"] or ship is None or json.loads(row["fields"] or "{}").get("use") == "shipped":
            continue
        state = override_state(row, ship)
        if state in ("differs", "shipped_changed"):
            out.append({"name": name, "state": state, "revision": row["revision"]})
    return out


MOVED = "skills_moved_to_files"      # a registry_meta key: the one-time move of #978 has run


def move_to_files() -> int:
    """Once, at the first start after #978: a skill the board holds a copy of that equals its shipped file (after the writes' normalisation) gets a
    revision that says "serve the file" (`use = shipped`), so a release changes it again; one that differs stays an override and a person decides, on
    its page. No row is deleted. Returns how many were moved."""
    c = db.conn()
    if c.execute("SELECT 1 FROM registry_meta WHERE key=?", (MOVED,)).fetchone():
        return 0
    moved = 0
    for name in _shipped_names():
        row, ship = _current_row(name), shipped_skill(name)
        if row is None or row["deleted"] or ship is None or json.loads(row["fields"] or "{}").get("use") == "shipped":
            continue
        if override_state(row, ship) == "same":
            with db._write_lock, db.conn() as w:
                _add_revision(w, row["name"], row["revision"] + 1, {"use": "shipped"}, "", "equal to the shipped file: served from it (#978)", None)
            moved += 1
    with db._write_lock:
        c.execute("INSERT OR REPLACE INTO registry_meta(key,value) VALUES (?,?)", (MOVED, db.now()))
        c.commit()
    return moved


def _decide(name: str, base_revision: int, action: str, reason: str, agent: dict | None) -> dict:
    """Take the shipped one, or keep the board's own, for an override the file has moved from or differs from (#978). Each writes a revision, authored by
    the caller, and the history keeps the old text. The caller has been checked as a writer by the route."""
    name = _check_name(name)
    ship = shipped_skill(name)
    if ship is None:
        raise Conflict(f"{name} has no shipped file: there is nothing to take or keep against")
    with db._write_lock, db.conn() as c:
        row = _current_row(name)
        if row is None or row["deleted"] or json.loads(row["fields"] or "{}").get("use") == "shipped":
            raise Conflict(f"{name} is the shipped one already")
        current = row["revision"]
        if base_revision != current:
            raise Conflict(f"{name} is at revision {current}, not {base_revision}: read it again and retry")
        state = override_state(row, ship)
        if action == "keep":
            if state not in ("differs", "shipped_changed"):
                raise Conflict(f"nothing to keep: the shipped file has not changed since this edit")
            fields = json.loads(row["fields"] or "{}")
            fields["shipped_hash"] = ship["hash"]
            _add_revision(c, row["name"], current + 1, fields, row["body"], reason or f"kept against the shipped file as of {ship['hash'][:8]}",
                          agent["id"] if agent else None)
        else:
            _add_revision(c, row["name"], current + 1, {"use": "shipped"}, "", reason or f"took the shipped one ({ship['hash'][:8]})", agent["id"] if agent else None)
    return get_skill(name)


def take_shipped(name: str, base_revision: int, reason: str, agent: dict | None) -> dict:
    return _decide(name, base_revision, "take", reason, agent)


def keep_override(name: str, base_revision: int, reason: str, agent: dict | None) -> dict:
    return _decide(name, base_revision, "keep", reason, agent)


PROFILES_MOVED = "profiles_moved_to_files"      # a registry_meta key: the one-time move of #1123 has run


def move_profiles_to_files() -> int:
    """Once, at the first start after #1123: a profile whose six fields equal its shipped file's gets a revision and is served from the file from
    then on, so a release changes it. One that differs is never changed: it stays an override and shows drift; a person decides. No row is
    deleted and the row keeps its text, which is what is served only when the file cannot be. Returns how many were moved."""
    c = db.conn()
    if c.execute("SELECT 1 FROM registry_meta WHERE key=?", (PROFILES_MOVED,)).fetchone():
        return 0
    moved = 0
    for it in _serving_rows("p.deleted=0 AND p.use_shipped=0"):
        if it["source"] != "override" or it["shipped_state"] != "same":
            continue
        row = it["row"]
        with db._write_lock, db.conn() as w:
            w.execute("UPDATE profiles SET use_shipped=1, revision=revision+1, shipped_hash=NULL WHERE name=?", (row["name"],))
            _record(w, row["name"], row["revision"] + 1, {k: row[k] for k in FIELDS}, json.loads(row["skills"] or "[]"),
                    bool(row["takes_new_work"]), "equal to the shipped file: served from it (#1123)", None, db.now())
        moved += 1
    with db._write_lock:
        c.execute("INSERT OR REPLACE INTO registry_meta(key,value) VALUES (?,?)", (PROFILES_MOVED, db.now()))
        c.commit()
    return moved


def profile_drift() -> list[dict]:
    """The board's own text of a shipped profile whose file has moved since the edit (`shipped_changed`), or that differs with no record of the file
    it was made against (`differs`: a copy from before the lookup). Served-from-file profiles cannot drift. Read only. Each: name, state, revision."""
    return [{"name": it["row"]["name"], "state": it["shipped_state"], "revision": it["row"]["revision"]}
            for it in _serving_rows("p.deleted=0 ORDER BY p.name") if it["source"] == "override" and it["shipped_state"] in ("differs", "shipped_changed")]


def _decide_profile(name: str, base_revision: int, action: str, reason: str, agent: dict | None) -> dict:
    """Take the shipped file or keep the board's own text, for a profile the board has overridden (#1123). Writer-only (the route checks, as for skills),
    the caller is the author, a stale base_revision is a Conflict, and History records what was served after: the file's text for take, the board's for keep."""
    name = _check_name(name)
    ship = shipped_profile(name)
    if ship is None:
        raise Conflict(f"{name} has no shipped file: there is nothing to take or keep against")
    with db._write_lock, db.conn() as c:
        items = _serving_rows("p.name=? AND p.deleted=0", (name,))
        if not items:
            raise KeyError(f"no profile named {name}")
        row = items[0]["row"]
        if row["use_shipped"]:
            raise Conflict(f"{name} is the shipped one already")
        if base_revision != row["revision"]:
            raise Conflict(f"{name} is at revision {row['revision']}, not {base_revision}: read it again and retry")
        revision, at = row["revision"] + 1, db.now()
        if action == "keep":
            if items[0]["shipped_state"] not in ("differs", "shipped_changed"):
                raise Conflict("nothing to keep: the board's text equals the shipped file, so take the shipped one to serve it" if items[0]["shipped_state"] == "same"
                               else "nothing to keep: the shipped file has not changed since this edit")
            c.execute("UPDATE profiles SET shipped_hash=?, revision=? WHERE name=?", (ship["hash"], revision, row["name"]))
            _record(c, row["name"], revision, {k: row[k] for k in FIELDS}, json.loads(row["skills"] or "[]"), bool(row["takes_new_work"]),
                    reason or f"kept against the shipped file as of {ship['hash'][:8]}", agent, at)
        else:
            c.execute("UPDATE profiles SET role=?, responsibilities=?, focus=?, avoid=?, skills=?, takes_new_work=?, revision=?, use_shipped=1,"
                      " shipped_hash=NULL WHERE name=?", (ship["role"], ship["responsibilities"], ship["focus"], ship["avoid"],
                                                          json.dumps(ship["skills"]), int(ship["takes_new_work"]), revision, row["name"]))
            _record(c, row["name"], revision, {k: ship[k] for k in FIELDS}, ship["skills"], ship["takes_new_work"],
                    reason or f"took the shipped one ({ship['hash'][:8]})", agent, at)
    return get_profile(name)


def take_shipped_profile(name: str, base_revision: int, reason: str, agent: dict | None) -> dict:
    return _decide_profile(name, base_revision, "take", reason, agent)


def keep_profile(name: str, base_revision: int, reason: str, agent: dict | None) -> dict:
    return _decide_profile(name, base_revision, "keep", reason, agent)


def seed() -> None:
    """The starters under docs/profiles/ become profiles: a starter whose name no profile has ever had becomes one, at every
    start, so one shipped after a board's first start arrives at its next (#631). A deleted profile keeps its name, so
    deleting one sticks. Skills are not copied: the files under docs/skills are read where they are (docs/where-files-live.md)."""
    c = db.conn()
    for t in templates():
        if c.execute("SELECT 1 FROM profiles WHERE name=?", (t["name"],)).fetchone():
            continue                 # it exists, or existed and was deleted
        try:
            create_profile({**t, "from": t["name"]}, None)
        except ValueError:
            continue
        with db._write_lock:          # a new starter is served from its file (#1123); the row's text is what it was when it arrived
            c.execute("UPDATE profiles SET use_shipped=1 WHERE name=?", (t["name"],))
            c.commit()
    with db._write_lock:
        c.execute("INSERT OR REPLACE INTO registry_meta(key,value) VALUES ('seeded', ?)", (db.now(),))
        c.commit()
