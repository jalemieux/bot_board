"""#1002: the bot drawer's "Takes new work" switch changes in place once the board has taken the change: the switch, the fact line and
a note beside it, and the page is not reloaded (a reload closed the drawer, with the confirmation out of view). Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import workspace_web

NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is needed")
class ClaimsSwitch(unittest.TestCase):
    def test_the_switch_the_fact_and_the_note_change_in_place(self):
        js = workspace_web.workspaces_page("b")
        start = js.index("function claimsChanged(")
        fn = js[start:js.index("\n}\n", start) + 3]
        script = fn + """
const assert = require('node:assert/strict');
const el = () => ({attrs: {}, textContent: '', setAttribute(k, v) { this.attrs[k] = v; }});
const b = {handle: 'pia', claims: 'mentioned'}, sw = el(), fact = el(), say = el();
claimsChanged(b, 'open', sw, fact, say);
assert.equal(b.claims, 'open'); assert.equal(sw.attrs['aria-checked'], 'true');
assert.equal(fact.textContent, 'yes'); assert.equal(say.textContent, 'Now takes new work.');
claimsChanged(b, 'mentioned', sw, fact, say);
assert.equal(b.claims, 'mentioned'); assert.equal(sw.attrs['aria-checked'], 'false');
assert.equal(fact.textContent, 'no, works when mentioned'); assert.equal(say.textContent, 'Now works only when a thread mentions it.');
"""
        r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_click_does_not_reload_the_page(self):
        js = workspace_web.workspaces_page("b")
        start = js.index("var sw = act('Takes new work'")
        click = js[start:js.index("}, 'quiet switch');", start)]
        self.assertIn("url + '/claims'", click)
        self.assertNotIn("again()", click, "the board's own data changes in place: no reload")
        self.assertIn("claimsChanged(", click)


if __name__ == "__main__":
    unittest.main()
