"""Which host a workspace's repository is on (#944, docs/github-events.md, section 2).

One input, a URL or a bare `owner/name`, and one of five answers, so the page infers none of it:
`forgejo`, `github`, `both` (the person chooses), `not_checked` (a host that could answer was not asked: why) and `not_found`.
Nothing is saved here. The host is never taken from the input as an address: it only selects one of the two known names.
A private GitHub repository is shown only to a human; to an admin bot it reads as not found, so a bot cannot use the board's
token to probe for one."""
from __future__ import annotations

import threading
import time
import urllib.parse

from . import fleet, forge, github, workspaces

TTL = 60            # seconds a repeated input is answered from the cache: typing detects as it goes, GitHub allows 60 an hour unauthenticated
CACHE_MAX = 200
_cache: dict = {}
_lock = threading.Lock()


class Refused(ValueError):
    """The input is not something the board can look up; `code` says why: not_a_repository or unsupported_host."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def clear_cache() -> None:
    """Drop what was answered: the token changed, so earlier answers may be wrong (#944)."""
    github.forget_limit()
    with _lock:
        _cache.clear()


def parse(text: str) -> tuple[str | None, str, str]:
    """(host hint or None, owner, name) from an address or a bare owner/name."""
    text = (text or "").strip()
    host = None
    if text.startswith("git@github.com:"):
        host, path = "github", text[len("git@github.com:"):]
    elif "://" in text:
        try:
            u = urllib.parse.urlsplit(text)
        except ValueError as exc:
            raise Refused("not_a_repository", "That address cannot be read.") from exc
        name = (u.hostname or "").lower()
        if u.scheme not in ("http", "https") or not name:
            raise Refused("unsupported_host", "Only an http or https address of GitHub or of this fleet's forge is supported.")
        forge_host = (urllib.parse.urlsplit(fleet.forge_url()).hostname or "").lower() if fleet.forge_url() else ""
        if name in ("github.com", "www.github.com"):
            host = "github"
        elif forge_host and name == forge_host:
            host = "forgejo"
        else:
            raise Refused("unsupported_host", "Only GitHub and this fleet's Forgejo are supported.")
        path = u.path
    else:
        path = text
    parts = [p for p in path.strip("/").split("/") if p]
    if len(parts) < 2:
        raise Refused("not_a_repository", "A repository is owner/name, or its address.")
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not workspaces.REPOSITORY.fullmatch(f"{owner}/{repo}"):
        raise Refused("not_a_repository", "The repository is owner/name: letters, digits, dot, dash and underscore.")
    return host, owner, repo


def _forgejo(owner: str, name: str):
    """(found, asked): found is {host, repository, url, pushed_at, private} or None; asked is False when the board has no forge to ask."""
    if not forge.configured():
        return None, False
    got = forge.get_repository(owner, name, read=True, timeout=3)
    if got is None:
        return None, True
    return {"host": "forgejo", "repository": got["full_name"], "url": f"{fleet.forge_url().rstrip('/')}/{got['full_name']}",
            "pushed_at": got["pushed_at"], "private": False}, True


def _github(owner: str, name: str):
    got = github.get_repository(owner, name)
    if got is None:
        return None
    return {"host": "github", "repository": got["full_name"], "url": got["html_url"] or f"https://github.com/{got['full_name']}",
            "pushed_at": got["pushed_at"], "private": got["private"]}


def detect(text: str, human: bool) -> dict:
    """The five-result answer for this input (see the module's note). `human` is whether the caller is a person: an admin bot
    is not shown a private repository."""
    hint, owner, name = parse(text)
    key = (hint, owner.lower(), name.lower(), bool(human), bool(github.token()))
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < TTL:
            return dict(hit[1])
    found, not_checked = [], None
    if hint in (None, "forgejo"):
        try:
            got, _ = _forgejo(owner, name)
            if got:
                found.append(got)
        except forge.ForgeError:
            not_checked = not_checked or {"why": "unreachable"}
    if hint in (None, "github"):
        try:
            got = _github(owner, name)
            if got and got["private"] and not human:
                got = None                  # an admin bot is not told that a private repository exists
            if got:
                found.append(got)
            elif got is None and not github.token() and not (hint is None and found):
                not_checked = not_checked or {"why": "no_token"}     # without a token a 404 may be a private repository
        except github.GitHubError as exc:
            not_checked = not_checked or {"why": exc.why, "retry_at": exc.retry_at}
    if len(found) > 1:
        out = {"result": "both", "candidates": found}
    elif found:
        out = {"result": found[0]["host"], **found[0]}
    elif not_checked:
        out = {"result": "not_checked", **not_checked}
    else:
        out = {"result": "not_found"}
    out["input"] = text.strip()
    with _lock:
        if len(_cache) >= CACHE_MAX:
            _cache.clear()
        _cache[key] = (now, dict(out))
    return out


def verify(host: str, full_name: str, human: bool) -> None:
    """Before a repository is saved on `host`: the lookup that detect makes must find it there, so a page cannot make the board
    link what was not found. Raises ValueError, or PermissionError for a private GitHub repository and an admin bot.
    A Forgejo repository keeps the board's older rule: the name is taken on trust (docs/workspace-repository.md)."""
    if host == "forgejo":
        return
    owner, _, name = full_name.partition("/")
    if not workspaces.REPOSITORY.fullmatch(full_name):
        raise ValueError("The repository is owner/name: letters, digits, dot, dash and underscore.")
    try:
        got = github.get_repository(owner, name)
    except github.GitHubError as exc:
        raise ValueError(f"GitHub could not be asked: {exc}") from exc
    if got is None or (got["private"] and not human):
        # an admin bot is told what detect tells it: not found. It must not learn from the link that a private repository exists.
        raise ValueError(f"{full_name} was not found on GitHub.")


def _may_link(slug: str, agent: dict) -> dict:
    ws = workspaces.find(slug)
    if not (workspaces.can_manage(ws, agent) or workspaces.is_admin_bot(agent)):
        raise PermissionError("Only a human or an admin bot can link a repository.")
    return ws


def detect_for_new(text: str, agent: dict) -> dict:
    """The same question before the workspace exists (#1018): whoever may create a workspace may ask, and an admin bot is not shown a
    private repository, as everywhere."""
    if not workspaces.is_admin(agent):
        raise PermissionError("Only a human creates a workspace.")
    return detect(text, agent["kind"] == "human")


def detect_for(slug: str, text: str, agent: dict) -> dict:
    """The detect route's work: who may ask, then `detect`. A manager's or admin bot's question may cost GitHub a request."""
    _may_link(slug, agent)
    return detect(text, agent["kind"] == "human")


def link(slug: str, repository: str, host: str, agent: dict) -> dict:
    """Link, or unlink with "", after the permission check and, for a GitHub repository, the lookup that finds it there."""
    _may_link(slug, agent)
    repository = (repository or "").strip()
    if repository:
        verify(host, repository, agent["kind"] == "human")
    return workspaces.set_repository(slug, repository, agent, host)
