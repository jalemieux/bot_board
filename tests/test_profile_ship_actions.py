"""#1123 unit B: the buttons of the role page's shipped block. Take the shipped one asks first in a dialog that names a change to "takes new work";
keep mine does not ask and says what it did after the reload; a refusal is said in words. The page's script runs under node against a small fake DOM and a
fake fetch. Skipped without node."""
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
['shipdlg-h', 'shipdlg-p', 'shipdlg-msg', 'shipgo', 'shipdlg-tn'].forEach(id => mk(id));
global.document = {body: {classList: {add() {}}}, getElementById: (id) => els[id] || null, querySelector: () => null};
const store = {};
global.localStorage = {getItem: () => JSON.stringify({handle: 'jac', token: 'tok'})};
global.sessionStorage = {setItem: (k, v) => { store[k] = v; }, getItem: (k) => store[k], removeItem: (k) => { delete store[k]; }};
let reloaded = 0; global.location = {pathname: '/fleet/profiles/zeta', reload() { reloaded++; }};
global.alert = () => {};
const calls = []; let answer = {ok: true, status: 200, body: {profile: {}}}, me = {can_write_registry: true};
global.fetch = (url, opt) => { if (url === '/api/me') return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(me)}); calls.push([opt && opt.method, url, opt && opt.body]); return Promise.resolve({ok: answer.ok, status: answer.status, json: () => Promise.resolve(answer.body)}); };
const tick = () => new Promise(r => setTimeout(r, 5));
"""


@unittest.skipUnless(shutil.which("node"), "node is needed")
class RoleShipActions(unittest.TestCase):
    def run_js(self, body, before="", D="{profile: {takes_new_work: false}, shipped: {takes_new_work: true}}"):
        script = FAKE + registry_web.PROFILE_PAGE_JS + "\nconst assert = require('node:assert/strict');\n(async () => {\n" + before
        script += "wireProfShipped({name: 'zeta', revision: 4, bots: ['a', 'b', 'c']}, " + D + "); await tick();\n" + body + "\n})().catch(e => { console.error(e); process.exit(1); });"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_take_asks_first_in_a_dialog_names_the_takes_new_work_change_and_posts_only_on_the_confirm(self):
        self.run_js("""
take.click();
assert.equal(dlg.open, true); assert.equal(calls.length, 0, 'nothing is sent by opening the dialog');
assert.equal(els['shipdlg-h'].textContent, 'Take the shipped version of zeta?');
assert.equal(els['shipdlg-p'].textContent, 'Your version is replaced by the file that ships with bot_board. The 3 bots of this role read the shipped text the next time each one is woken. Your version stays in the history. Model and thinking stay as they are.');
assert.equal(els['shipdlg-tn'].hidden, false);
assert.equal(els['shipdlg-tn'].textContent, 'This changes whether the role takes new work: from no to yes.');
els.shipgo.click(); await tick();
assert.deepEqual(calls[0], ['POST', '/api/profiles/zeta/take-shipped', JSON.stringify({base_revision: 4, reason: ''})]);
assert.equal(reloaded, 1);
""")

    def test_the_dialog_says_nothing_about_takes_new_work_when_it_does_not_change_and_names_the_other_direction(self):
        self.run_js("take.click(); assert.equal(els['shipdlg-tn'].hidden, true); assert.equal(els['shipdlg-tn'].textContent, '');",
                    D="{profile: {takes_new_work: true}, shipped: {takes_new_work: true}}")
        self.run_js("take.click(); assert.equal(els['shipdlg-tn'].textContent, 'This changes whether the role takes new work: from yes to no.');",
                    D="{profile: {takes_new_work: true}, shipped: {takes_new_work: false}}")

    def test_a_role_with_no_bot_says_so_in_the_dialog_and_not_zero_bots(self):
        script_before = ""
        r = subprocess.run(["node", "-e", FAKE + registry_web.PROFILE_PAGE_JS + """
const assert = require('node:assert/strict');
(async () => {
wireProfShipped({name: 'zeta', revision: 4, bots: []}, {profile: {takes_new_work: true}, shipped: {takes_new_work: true}}); await tick();
take.click();
assert.equal(els['shipdlg-p'].textContent, 'Your version is replaced by the file that ships with bot_board. No bot carries this role yet. The first one reads the shipped text. Your version stays in the history. Model and thinking stay as they are.');
})().catch(e => { console.error(e); process.exit(1); });"""], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_keep_does_not_ask_and_leaves_a_line_for_the_reload(self):
        self.run_js("""
keep.click(); await tick();
assert.equal(dlg.open, undefined, 'no dialog');
assert.deepEqual(calls[0], ['POST', '/api/profiles/zeta/keep', JSON.stringify({base_revision: 4, reason: ''})]);
assert.equal(store['bb.shipnote:profile:zeta'], 'You kept your version. You can still take the shipped one with the button below. This page says so again only if the shipped one changes again.');
assert.equal(reloaded, 1);
""")

    def test_a_refusal_is_said_in_words_next_to_the_button(self):
        self.run_js("""
answer = {ok: false, status: 403, body: {detail: 'only humans'}};
keep.click(); await tick();
assert.equal(msg.textContent, 'Only a person who manages roles can decide this.'); assert.equal(reloaded, 0);
answer = {ok: false, status: 409, body: {detail: 'zeta is at revision 5, not 4: read it again and retry'}};
keep.click(); await tick();
assert.equal(msg.textContent, 'zeta is at revision 5, not 4: read it again and retry');
""")

    def test_the_permission_line_replaces_the_buttons_for_someone_who_cannot_decide(self):
        self.run_js("assert.equal(acts.hidden, false); assert.equal(line.hidden, true);")
        self.run_js("assert.equal(acts.hidden, true); assert.equal(line.hidden, false);", before="me = {can_write_registry: false};\n")
        self.run_js("assert.equal(acts.hidden, true); assert.equal(line.hidden, false); assert.equal(calls.length, 0);", before="ME = null;\n")

    def test_the_page_reads_the_one_field_for_who_may_write_and_shows_every_line_on_request(self):
        js = registry_web.PROFILE_PAGE_JS
        self.assertIn("d.can_write_registry", js); self.assertNotIn("can_create_workspaces", js)
        self.assertEqual(js.count("function diffLine("), 1)
        self.assertIn("roleDiffHtml(roleDiff(D.shipped, D.profile), true)", js)


if __name__ == "__main__":
    unittest.main()
