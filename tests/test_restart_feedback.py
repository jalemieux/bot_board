"""Thread 25385: pressing restart (or stop) on a bot's row answers on the button itself, because the Bots card's
status line is off screen on a phone. Runs the row's script under node with a fake DOM; skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import workspace_web
from test_repository_card import FAKE


class RestartFeedback(unittest.TestCase):
    def test_the_button_says_what_happened(self):
        if not shutil.which("node"):
            self.skipTest("node is needed")
        js = workspace_web.WS_JS
        h = js[js.index("function h(tag, attrs)"):js.index("function api(")]
        note = js[js.index("function note("):js.index("function field(")]
        ago = js[js.index("function ago("):js.index("// A modal dialog")]
        ctx = js[js.index("    setRun: function"):js.index("    remove: function")]
        script = FAKE + h + note + ago + """
const assert = require('node:assert/strict');
const tick = ms => new Promise(r => setTimeout(r, ms));
let fail = null; const log = []; const again = () => {}; const sayIt = (t) => log.push(t);
function said(t) { sayIt(t); }
function api() { return fail ? Promise.reject(new Error(fail)) : Promise.resolve({}); }
const ctx = {""" + ctx.rstrip().rstrip(',') + """};
const mk = () => { const el = new N('button'); el._t = 'restart'; return el; };
const b = {handle: 'jean', _host: 'minipc-1'};
(async () => {
  const el = mk(); ctx.restart(b, el);
  assert.equal(el.textContent, 'asking…'); assert.ok(el.disabled);
  await tick(20);
  assert.equal(el.textContent, 'asked ✓'); assert.equal(log.length, 1);
  fail = 'nope'; const bad = mk(); ctx.restart(b, bad); await tick(20);
  assert.equal(bad.textContent, 'failed ✗'); assert.equal(log[1], 'nope');
  fail = null; const st = mk(); ctx.setRun(b, false, st);
  assert.equal(st.textContent, 'stopping…');
  setTimeout(() => process.exit(0), 10);
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
