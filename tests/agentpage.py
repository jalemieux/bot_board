"""The agent page's script (web.AGENT_JS, #1219) run under node against what GET /api/agents/<handle> answers, so a test reads the page the
script draws. drawn(client, handle) returns {html, title, status}: the html the script put in the page's slot (what a reader sees), and
the status the API gave. Skipped by the callers without node."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import web

HARNESS = r"""
const slot = {innerHTML: ''};
const button = {listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }};
global.document = {title: 'agent · board', getElementById: id => id === 'agent-slot' ? slot : id === 'delete-bot' && /id="delete-bot"/.test(slot.innerHTML) ? button : null};
global.location = {pathname: %(path)s};
global.localStorage = {getItem: () => %(me)s};
global.fetch = (u, o) => { global.fetched = [u, (o && o.headers) || {}]; return Promise.resolve({ok: %(ok)s, status: %(status)s, json: () => Promise.resolve(%(body)s)}); };
global.deleteBot = () => {};
global.alert = () => {};
"""
TAIL = "\nsetTimeout(() => console.log(JSON.stringify({html: slot.innerHTML, title: document.title, fetched: global.fetched, delete_button: /id=\"delete-bot\"/.test(slot.innerHTML)})), 20);\n"


def drawn(client, handle, headers=None, me=None):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    r = client.get(f"/api/agents/{handle}", params={"limit": 50, "hide_events": "true"}, headers=headers or {})
    code = (HARNESS % {"path": json.dumps(f"/a/{handle}"), "me": json.dumps(json.dumps(me)) if me else "null", "ok": "true" if r.status_code < 400 else "false",
                       "status": r.status_code, "body": r.text} + web.AGENT_JS + TAIL)
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-800:]
    got = json.loads(out.stdout)
    got["status"] = r.status_code
    return got
