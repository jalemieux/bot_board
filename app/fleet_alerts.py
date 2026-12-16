"""The fleet's alerts, written once (#918): what needs a person across the boxes, with its words, its buttons and where it
points. `build` is a pure function of the hosts (as `fleet.hosts()` gives them, each bot with its `state` and `clear_key`) and
the claude token's due date. Two readers use it: `status.rollup` takes each alert's one line and key for the bell and /admin,
and `GET /api/fleet` gives a human the whole list for the Machines page, which only draws it (its buttons send each item's
own key; pressing them is for a human, so a reader who is not one gets the list with no buttons. It is not on the open /api/status).

An alert is {title, text: [parts], bots: [{handle, host}], buttons: [{cls, label, items}], href}. A part is a string, {code},
{href, text} or {time}, which the page sets as text and the browser localizes."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from . import fleet, web

CLAUDE_LINK = {"href": "/configuration#secrets", "text": "Configuration: shared secrets"}
# GitHub's CLI is optional: bots use it only for a repository on GitHub, and it holds no bot (#1187). Its check runs with the fleet's GH_TOKEN
# (docs/github-token.md), so an expired state means that token was refused, and `gh auth login` changes nothing while GH_TOKEN is set.
GH_LINK = {"href": "/configuration#secrets", "text": "Configuration: shared secrets"}
GH_HINT = [" GitHub's ", {"code": "gh"}, " is optional: it is used only for repositories on GitHub, and a bot without it still works. For a GitHub repository, set or replace ",
           {"code": "GH_TOKEN"}, " under ", {"href": GH_LINK["href"], "text": GH_LINK["text"]}, " (run ", {"code": "gh auth login"},
           " on this machine only when no ", {"code": "GH_TOKEN"}, " is set); if your repositories are on Forgejo, ignore this."]
CLAUDE_HINT = [" Or log every machine in at once: run ", {"code": "claude setup-token"}, " on a machine with a browser, and set the token it prints as ",
               {"code": "CLAUDE_CODE_OAUTH_TOKEN"}, " under ", CLAUDE_LINK, "."]
NO_IMAGE = "image here yet"      # the words of the keeper's check() when a harness image is not on the box (tests/test_fleet_alerts.py reads bin/keeper)
IN_IMAGE = ("claude", "codex", "opencode", "copilot")      # the logins the keeper checks inside the harness image; gh is not one
_TIME = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")


def _plural(n: int, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _detail(text) -> list:
    """A diagnostic with timestamps in it: the text, with each valid ISO time as {time: iso}, which the browser localizes."""
    text, parts, end = str(text or ""), [], 0
    for m in _TIME.finditer(text):
        try:
            datetime.fromisoformat(m.group(0).replace("Z", "+00:00"))
        except ValueError:
            continue        # 2026-99-99: not a time, left as text
        if m.start() > end:
            parts.append(text[end:m.start()])
        parts.append({"time": m.group(0)})
        end = m.end()
    if end < len(text):
        parts.append(text[end:])
    return parts


def _rt_down(h: dict) -> bool:
    """A box whose container runtime is down or missing cannot see or pull its harness images: that one cause is the alert, not one per image (#970)."""
    rt = h.get("runtime") if isinstance(h.get("runtime"), dict) else {}
    return (rt.get("setting") or "host") != "host" and rt.get("state") in ("down", "missing")


def _cred_no_image(h: dict, c: dict) -> bool:
    return _rt_down(h) and c.get("state") == "missing" and c.get("name") in IN_IMAGE


# What a person does to log a harness back in, by where the bot runs (#1020). A container reads the host's codex login (bin/bot mounts
# ~/.codex/auth.json) but not claude's, whose login the container cannot see: a fleet secret takes its place, and so for copilot.
# opencode has no fleet secret the board knows: it is told to log in on the machine.
LOGIN_HOST = {"claude": ["run ", {"code": "claude"}, " and type ", {"code": "/login"}],
              "codex": ["run ", {"code": "codex login"}, " (", {"code": "codex login --device-auth"}, " on a machine with no browser)"],
              "copilot": ["run ", {"code": "copilot"}, " and type ", {"code": "/login"}],
              "opencode": ["run ", {"code": "opencode auth login"}]}
# How soon a bot is back, by harness: claude and codex have a status command, which the launcher asks every minute while logged out;
# copilot and opencode have none, so the launcher waits out BOT_LIMIT_WAIT (ten minutes) and tries a run, and the alert goes when that run works.
LOGIN_BACK = {"claude": "The bots carry on by themselves within a minute of the login working, and this alert goes then.",
              "codex": "The bots carry on by themselves within a minute of the login working, and this alert goes then.",
              "": "The board cannot check this login, so each bot tries again by itself within ten minutes of the login working, and this alert goes once that run works."}
LOGIN_SECRET = {"claude": ("CLAUDE_CODE_OAUTH_TOKEN", "claude setup-token"), "copilot": ("COPILOT_GITHUB_TOKEN", None)}


def _where(host: dict, b: dict) -> str:
    """Where a bot runs: what its launcher decided (`runmode`, written by the keeper), else its own setting, else its machine's
    default (a box with no container runtime runs every bot on the host)."""
    if b.get("runmode") in ("host", "container"):
        return b["runmode"]
    rt = host.get("runtime") if isinstance(host.get("runtime"), dict) else {}
    return b.get("runs") or ("host" if rt.get("setting") == "host" else "container")


def _login_steps(harness: str, bots: list) -> list:
    """The parts after the diagnostic of a login alert: what to do, where, for the bots on the host and for the ones in a
    container, then what the board does by itself. `bots` is [(box name, bot)]; a bot's `where` is set by the caller."""
    on_host = sorted({box for box, b in bots if b.get("_where") == "host"})
    in_box = sorted({box for box, b in bots if b.get("_where") != "host"})
    out = []
    if on_host:
        out += [f" On {', '.join(on_host)}, as the user the bots run as, "] + LOGIN_HOST.get(harness, ["log ", harness, " in"]) + ["."]
    if in_box:
        secret = LOGIN_SECRET.get(harness)
        if harness == "codex":
            out += [f" On {', '.join(in_box)} the bots run in containers and read the machine's codex login: ", *LOGIN_HOST["codex"], " on the machine itself."]
        elif secret:
            out += [f" The bots on {', '.join(in_box)} run in containers, which cannot use a login on the machine. Set ", {"code": secret[0]}, " under ", CLAUDE_LINK]
            out += [" (make one with ", {"code": secret[1]}, " on a machine with a browser)."] if secret[1] else ["."]
        else:
            out += [f" The bots on {', '.join(in_box)} run in containers, and the board does not know a way to log {harness} in inside one yet: "
                    "a login on the machine does not reach it."]
    return out + [" Messages are kept. " + LOGIN_BACK.get(harness, LOGIN_BACK[""])] \
        + (CLAUDE_HINT if harness == "claude" and on_host and not in_box else [])


def build(hosts: list, claude_token: dict | None = None) -> dict:
    """{alerts, banner}: the banner is {n, items: [{handle, box, reason}]} for bots running outside a container, else None."""
    groups: dict = {}
    for h in hosts:
        if not h.get("reporting"):
            continue
        no_login = {c["name"] for c in h.get("credentials") or [] if c.get("state") != "ok"}
        for b in h.get("bots") or []:
            st = b.get("state") or {}
            problem = b.get("problem") or ""
            if st.get("state") == "needs login" and not problem and b.get("harness") in no_login:
                continue
            limited = st.get("state") in ("out of usage", "at capacity")
            if not (problem or limited or st.get("state") in ("needs login", "needs you") or (st.get("state") == "failing" and not st.get("can_work"))):
                continue
            # the same trouble on many bots, on many boxes, is one alert
            reason = problem or (str(st.get("reason") or "").split(":")[0] if limited else st.get("reason") or "")
            if _rt_down(h) and NO_IMAGE in str(reason):
                continue        # the runtime alert below says it
            key = (("problem" if problem else st.get("state")), b.get("harness") or "", reason)
            g = groups.setdefault(key, {"kind": key[0], "harness": key[1], "reason": reason, "bots": []})
            g["bots"].append((h["name"], {**b, "_where": _where(h, b)}))
    alerts = []
    for g in groups.values():
        bots, harness, n = g["bots"], g["harness"], len(g["bots"])
        boxes = sorted(dict.fromkeys(host for host, _ in bots))
        clear = [{"host": host, "handle": b["handle"], "key": b["clear_key"]} for host, b in bots if b.get("clear_key")]
        dismiss = [{"cls": "clear-alert", "label": "Dismiss", "items": clear}] if len(clear) == n else []

        def redo(label, run, cls="", bots=bots):
            return {"cls": "redo" + cls, "label": label, "items": [{"handle": b["handle"], "host": host, "run": run} for host, b in bots]}
        stopped = all(not str(b.get("status") or "").startswith(fleet.UP) for _, b in bots)
        chips = [{"handle": b["handle"], "host": host} for host, b in bots]
        href = f"/a/{bots[0][1]['handle']}" if n == 1 else "/machines#fleet-attention"
        if g["kind"] in ("out of usage", "at capacity"):
            reason = str(bots[0][1]["state"].get("reason") or "").rstrip(".")
            alerts.append({"title": harness + (" usage limit reached" if g["kind"] == "out of usage" else " is at capacity"),
                           "text": _detail(reason) + [". Nothing to do: " + ("they carry on" if n > 1 else "it carries on") + " by itself once the limit resets."],
                           "bots": chips, "buttons": [] if stopped else [redo("Stop them" if n > 1 else "Stop it", 0)],
                           "href": f"/machines#box-{boxes[0]}"})
        elif g["kind"] == "needs you":      # up, and blocked before it can start a session: the reason says what to do (#1013)
            who = f"@{bots[0][1]['handle']} is" if n == 1 else f"{n} bots are"
            alerts.append({"title": f"{who} waiting on {', '.join(boxes)}", "text": _detail(g["reason"]) + ["."],
                           "bots": chips, "buttons": [], "href": f"/machines#box-{boxes[0]}"})
        elif g["kind"] == "needs login":
            alerts.append({"title": f"{harness} needs a login on {', '.join(boxes)}",
                           "text": _detail(g["reason"]) + ["."] + _login_steps(harness, bots),
                           "bots": chips, "buttons": [], "href": f"/machines#box-{boxes[0]}"})
        else:
            asked = any(b.get("want") == "running" for _, b in bots)
            alerts.append({"title": ("Could not start " if asked and stopped else "Trouble with ") + _plural(n, "bot"), "text": _detail(g["reason"]),
                           "bots": chips, "buttons": [redo("Try again", 1), redo("Leave stopped", 0, " quiet")] if asked and stopped else dismiss,
                           "href": href})
    for h in hosts:
        box = f"/machines#box-{h['name']}"
        if not h.get("reporting"):
            alerts.append({"title": f"{h['name']} stopped reporting", "bots": [], "buttons": [], "href": box,
                           "text": [f"Last heard {web.ago(h.get('reported_at'))}. Its bots may still run, but the board cannot see or control them. On {h['name']}, run ",
                                    {"code": "~/.bot_board/src/bin/bot install"}, " to restart its keeper."]})
            continue
        if _rt_down(h):
            rt = h["runtime"]
            held = sum(int(c.get("held") or 0) for c in h.get("credentials") or [] if _cred_no_image(h, c))
            detail = str(rt.get("detail") or "").rstrip(".")
            alerts.append({"title": f"{rt.get('setting')} is {'not running' if rt.get('state') == 'down' else 'not installed'} on {h['name']}", "bots": [], "buttons": [],
                           "href": box,
                           "text": [detail + (". " if detail else "") + "The bots here run in containers, so none can start until it is "
                                    + ("running" if rt.get("state") == "down" else "installed") + "; the keeper then pulls the harness images by itself."
                                    + (f" It is holding {_plural(held, 'bot')}." if held else "")]})
        for c in h.get("credentials") or []:
            if c.get("state") == "ok" or _cred_no_image(h, c):
                continue
            fix = []
            if c.get("name") == "claude":
                fix = ([" Make a new one with ", {"code": "claude setup-token"}, " and replace ", {"code": "CLAUDE_CODE_OAUTH_TOKEN"}, " under ",
                        {"href": CLAUDE_LINK["href"], "text": CLAUDE_LINK["text"]}, "."] if c.get("state") == "rejected" else CLAUDE_HINT)
            elif c.get("name") == "gh":
                fix = GH_HINT
            alerts.append({"title": f"{c.get('name')} {c.get('state')}{' (optional)' if c.get('name') == 'gh' else ''} on {h['name']}", "bots": [], "buttons": [], "href": box,
                           "text": [str(c.get("detail") or "Check this login on the machine").rstrip(".") + "."
                                    + (f" It is holding {_plural(int(c['held']), 'bot')}." if c.get("held") else "")] + fix})
    if claude_token:
        left = claude_token["days_left"]
        alerts.append({"title": "The fleet's claude token " + ("has expired" if left <= 0 else "expires today" if left == 1 else f"expires in {left} days"),
                       "bots": [], "buttons": [], "href": "/configuration#secrets",
                       "text": [f"It was set on {str(claude_token['set_at'])[:10]}, and a token from ", {"code": "claude setup-token"},
                                " lasts a year. Make a new one and replace ", {"code": "CLAUDE_CODE_OAUTH_TOKEN"}, " under ", CLAUDE_LINK,
                                "; every machine picks it up within minutes."]})
    host = [{"handle": b["handle"], "box": h["name"], "reason": b.get("host_reason") or "moved back; leaves the host at its next restart"}
            for h in hosts for b in h.get("bots") or [] if (b.get("host_flag") or b.get("runmode") == "host") and not b.get("deleted")]
    return {"alerts": alerts, "banner": {"n": len(host), "items": host} if host else None}


def without_buttons(model: dict) -> dict:
    """The same list for a reader who is not a human: what to read, with nothing to press (the buttons carry each bot's clear key)."""
    return {**model, "alerts": [{**a, "buttons": []} for a in model["alerts"]]}


def line(alert: dict) -> str:
    """The alert in one line, for the bell: its title and the first sentence of its text, as plain words."""
    plain = "".join(p if isinstance(p, str) else p.get("code") or p.get("text") or p.get("time") or "" for p in alert["text"])
    first = re.split(r"(?<=[.!?])\s", plain.strip(), maxsplit=1)[0].rstrip(".")
    return f"{alert['title']}: {first}" if first else alert["title"]
