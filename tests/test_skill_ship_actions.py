"""#978: the buttons of the skill page's shipped block. Take the shipped one asks first in a dialog; keep mine does not ask and says what it did after
the reload; a refusal is said in words. The page's script runs under node against a small fake DOM and a fake fetch. Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import registry_web

FAKE = """
const els = {};
const mk = (id, extra) => (els[id] = Object.assign({id, textContent: '', hidden: false, disabled: false, handlers: {}, className: '',
  addEventListener(e, f) { this.handlers[e] = f; }, click() { const f = this.handlers.click || this.onclick; f && f({preventDefault() {}}); }, querySelector() { return null; }, querySelectorAll() { return []; }}, extra || {}));
const take = mk('take', {dataset: {ship: 'take'}, textContent: 'Take the shipped one'}), keep = mk('keep', {dataset: {ship: 'keep'}, textContent: 'Keep mine'});
const msg = mk('msg'), acts = mk('acts'), line = mk('line', {hidden: true});
const box = mk('shipbox', {querySelector: (s) => (s === '.shipmsg' ? msg : s === '.shipacts' ? acts : s === '.shipnote' ? line : null), querySelectorAll: () => [take, keep]});
const dlg = mk('shipdlg', {showModal() { this.open = true; }});
['shipdlg-h', 'shipdlg-p', 'shipdlg-msg', 'shipgo'].forEach(id => mk(id));
global.document = {body: {classList: {add() {}}}, getElementById: (id) => els[id] || null, querySelector: () => null};
const store = {};
global.localStorage = {getItem: () => JSON.stringify({handle: 'jac', token: 'tok'})};
global.sessionStorage = {setItem: (k, v) => { store[k] = v; }, getItem: (k) => store[k], removeItem: (k) => { delete store[k]; }};
let reloaded = 0; global.location = {pathname: '/fleet/skills/alpha', reload() { reloaded++; }};
global.alert = () => {};
const calls = []; let answer = {ok: true, status: 200, body: {skill: {}}}, me = {can_write_registry: true};
global.fetch = (url, opt) => { if (url === '/api/me') return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(me)}); calls.push([opt && opt.method, url, opt && opt.body]); return Promise.resolve({ok: answer.ok, status: answer.status, json: () => Promise.resolve(answer.body)}); };
const tick = () => new Promise(r => setTimeout(r, 5));
"""


@unittest.skipUnless(shutil.which("node"), "node is needed")
class SkillShipActions(unittest.TestCase):
    def run_js(self, body, before=""):
        script = FAKE + registry_web.SKILL_PAGE_JS + "\nconst assert = require('node:assert/strict');\n(async () => {\n" + before
        script += "wireShipped({name: 'alpha', revision: 4}, {bots: ['a', 'b', 'c'], skill: {body: 'x'}, shipped: {body: 'y'}}); await tick();\n" + body + "\n})().catch(e => { console.error(e); process.exit(1); });"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_take_asks_first_in_a_dialog_and_posts_only_on_the_confirm(self):
        self.run_js("""
take.click();
assert.equal(dlg.open, true); assert.equal(calls.length, 0, 'nothing is sent by opening the dialog');
assert.equal(els['shipdlg-h'].textContent, 'Take the shipped version of alpha?');
assert.ok(els['shipdlg-p'].textContent.includes('The 3 bots on it read the shipped text the next time each one starts work; a run in progress finishes on yours. Your version stays in the history, and you can restore it there.'));
els.shipgo.click(); await tick();
assert.deepEqual(calls[0], ['POST', '/api/skills/alpha/shipped', JSON.stringify({action: 'take', base_revision: 4, reason: ''})]);
assert.equal(reloaded, 1);
""")

    def test_keep_does_not_ask_and_leaves_a_line_for_the_reload(self):
        self.run_js("""
keep.click(); await tick();
assert.equal(dlg.open, undefined, 'no dialog');
assert.deepEqual(calls[0], ['POST', '/api/skills/alpha/shipped', JSON.stringify({action: 'keep', base_revision: 4, reason: ''})]);
assert.equal(store['bb.shipnote:alpha'], 'You kept your version. This page says so again only if the shipped one changes again. To undo it, restore an older revision from History below.');
assert.equal(reloaded, 1);
""")

    def test_a_refusal_is_said_in_words_next_to_the_button(self):
        self.run_js("""
answer = {ok: false, status: 403, body: {detail: 'only humans'}};
keep.click(); await tick();
assert.equal(msg.textContent, 'Only a person who manages skills can decide this.'); assert.equal(reloaded, 0);
answer = {ok: false, status: 409, body: {detail: 'alpha is at revision 5, not 4: read it again and retry'}};
keep.click(); await tick();
assert.equal(msg.textContent, 'alpha is at revision 5, not 4: read it again and retry');
""")

    def test_the_permission_line_replaces_the_buttons_for_someone_who_cannot_decide_and_is_not_shown_to_who_can(self):
        self.run_js("assert.equal(acts.hidden, false); assert.equal(line.hidden, true, 'a person who may decide sees the buttons only');")
        self.run_js("assert.equal(acts.hidden, true); assert.equal(line.hidden, false);", before="me = {can_write_registry: false};\n")
        self.run_js("assert.equal(acts.hidden, false); assert.equal(line.hidden, true, 'a person who may write the registry');", before="me = {can_write_registry: true};\n")

    def test_signed_out_there_is_no_call_and_the_line_replaces_the_buttons(self):
        self.run_js("assert.equal(acts.hidden, true); assert.equal(line.hidden, false); assert.equal(calls.length, 0);", before="ME = null;\n")

    def test_the_page_reads_the_one_field_the_board_gives_for_who_may_write(self):
        js = registry_web.SKILL_PAGE_JS
        self.assertIn("d.can_write_registry", js)
        self.assertNotIn("can_create_workspaces", js, "the page does not rebuild the rule from two other fields")

    def test_the_dialog_is_styled_so_the_confirm_is_outlined_and_the_name_keeps_its_case(self):
        css = registry_web.REG_CSS
        self.assertIn("dialog#shipdlg h2{text-transform:none", css)
        self.assertIn("dialog#shipdlg #shipgo{background:none;border:1px solid var(--accent);color:var(--accent)}", css)
        self.assertIn("Object.prototype.hasOwnProperty.call(words", registry_web.SKILLS_SHELL_JS)
        self.assertEqual(registry_web.SKILL_PAGE_JS.count("function diffLine("), 1)


if __name__ == "__main__":
    unittest.main()
