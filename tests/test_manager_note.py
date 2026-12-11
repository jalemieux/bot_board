"""#1107: a workspace with no workspace manager shows a note and one button above its roles; one press asks for the bot on the first
machine that reports, with claude. Runs the page's function under node with a fake DOM; skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import workspace_web
from test_repository_card import FAKE


class ManagerNote(unittest.TestCase):
    def run_js(self, body):
        if not shutil.which("node"):
            self.skipTest("node is needed")
        js = workspace_web.WS_JS
        h = js[js.index("function h(tag, attrs)"):js.index("function api(")]
        note = js[js.index("function note("):js.index("function field(")]          # the page's one answer line
        fn = js[js.index("var MANAGER ="):js.index("function rolesView(")]
        script = FAKE + h + note + fn + """
const assert = require('node:assert/strict');
const tick = ms => new Promise(r => setTimeout(r, ms));
const calls = []; let refuse = null;
function api(method, path, body) { calls.push([method, path, body]); return refuse ? Promise.reject(new Error(refuse)) : Promise.resolve({handle: 'x'}); }
const said = []; let agained = 0;
const mkctx = (canAct) => ({canAct: canAct, said: (t, ok) => said.push([t, ok]), again: () => agained++, add: (r) => said.push(['dialog', r])});
const w = {slug: 'crew', archived: false};
const box = n => ({name: n});
const texts = el => el.textContent;
""" + body
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_note_says_where_it_starts_and_one_press_asks_once(self):
        self.run_js("""
(async () => {
  const el = managerNote(w, [], [box('minipc-2')], mkctx(true));
  assert.match(texts(el), /This workspace has no workspace manager\\. Starts on minipc-2 with claude\\./);
  const [go] = el.all('button'); assert.equal(go.textContent, 'Add workspace manager'); assert.ok(!go.disabled);
  assert.equal(el.all('button').length, 1, 'one machine: no choice to offer');
  go.click(); assert.ok(go.disabled, 'disabled while asking');
  await tick(10);
  assert.deepEqual(calls, [['POST', '/api/fleet/bots', {host: 'minipc-2', harness: 'claude', workspace: 'crew', profile: 'workspace-manager'}]]);
  assert.match(texts(el), /Asked for a workspace-manager bot\\. The keeper on minipc-2 starts it within a few seconds\\./);
  assert.equal(agained, 1); assert.ok(go.disabled, 'stays disabled until the section is redrawn');
  assert.deepEqual(said, [], 'the answer shows once, beside the button, not in the status line');
  assert.ok(el.all('span').some(x => (x.attrs['class'] === 'msg-ok' || x.className === 'msg-ok')));
  const again = managerNote(w, [], [box('minipc-2')], mkctx(true));      // the section redrawn
  assert.match(texts(again), /Asked for a workspace-manager bot/); assert.ok(again.all('button')[0].attrs.disabled !== undefined || again.all('button')[0].disabled);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_a_refusal_shows_beside_the_button_and_the_button_comes_back(self):
        self.run_js("""
(async () => {
  refuse = 'no machine named minipc-2 has reported';
  const el = managerNote(w, [], [box('minipc-2')], mkctx(true));
  const [go] = el.all('button'); go.click(); await tick(10);
  assert.ok(!go.disabled); assert.match(texts(el), /no machine named minipc-2 has reported/); assert.equal(agained, 0);
  assert.deepEqual(said, []); assert.ok(el.all('span').some(x => (x.attrs['class'] === 'msg-err' || x.className === 'msg-err')));
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_several_machines_offer_the_dialog_with_the_role_chosen(self):
        self.run_js("""
const el = managerNote(w, [], [box('a'), box('b')], mkctx(true));
assert.match(texts(el), /Starts on a with claude/);
const other = el.all('button')[1]; assert.equal(other.textContent, 'Choose another machine…'); other.click();
assert.deepEqual(said[0], ['dialog', {role: 'Workspace manager', profile: 'workspace-manager', exists: true}]);
""")

    def test_it_starts_on_a_machine_with_a_container_runtime_and_says_so_when_there_is_none(self):
        self.run_js("""
(async () => {
  const mac = {name: 'mac', runtime: {setting: 'host'}}, lin = {name: 'lin', runtime: {setting: 'docker'}};
  let el = managerNote(w, [], [mac, lin], mkctx(true));
  assert.match(texts(el), /Starts on lin with claude\\./); assert.doesNotMatch(texts(el), /container runtime/);
  el.all('button')[0].click(); await tick(10);
  assert.equal(calls[0][2].host, 'lin');
  el = managerNote(w, [], [mac], mkctx(true));
  assert.match(texts(el), /Starts on mac with claude\\. mac has no container runtime, so the bot runs on the machine itself\\./);
  el.all('button')[0].click(); await tick(10);
  assert.equal(calls[1][2].host, 'mac');
  el = managerNote(w, [], [{name: 'plain'}], mkctx(true));        // a keeper that said nothing about a runtime
  assert.match(texts(el), /Starts on plain with claude\\./);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_a_reader_who_cannot_act_is_told_who_can_and_the_first_sentence_is_bold(self):
        self.run_js("""
const el = managerNote(w, [], [box('a')], mkctx(false));
assert.match(texts(el), /Only a manager of this workspace, signed in on the board page, can add one\\./);
assert.equal(el.all('button')[0].attrs.disabled, '');
assert.ok(el.all('b').some(x => x.textContent === 'This workspace has no workspace manager.'));
""")

    def test_the_button_text_is_16px_on_a_phone(self):
        self.assertRegex(workspace_web.WS_CSS if hasattr(workspace_web, "WS_CSS") else workspace_web.workspaces_page("b"),
                         r"max-width:700px\)\{\.ws \.mgr-note button\{[^}]*font-size:16px")

    def test_where_the_agreement_names_the_role_its_own_row_adds_it_and_the_note_stays_away(self):
        self.run_js("""
const row = {role: 'Workspace manager', profile: 'workspace-manager', exists: true};
assert.equal(managerNote(w, [], [box('a')], mkctx(true), [{role: 'Developer', profile: 'developer'}, row]), null);
assert.notEqual(managerNote(w, [], [box('a')], mkctx(true), [{role: 'Developer', profile: 'developer'}]), null);
assert.notEqual(managerNote(w, [], [box('a')], mkctx(true), []), null);
""")

    def test_the_dialog_and_the_note_ask_through_one_function_and_say_one_sentence(self):
        page = workspace_web.workspaces_page("b")
        self.assertEqual(page.count("'/api/fleet/bots', Object.assign({host: host,"), 1)
        self.assertEqual(page.count("api('POST', '/api/fleet/bots'"), 1, "one place writes the call")
        self.assertEqual(page.count("starts it within a few seconds.'"), 1, "one place writes the sentence")
        self.assertEqual(page.count("askedLine("), 3)       # the definition and its two callers

    def test_no_machine_keeps_the_note_and_drops_the_button(self):
        self.run_js("""
const el = managerNote(w, [], [], mkctx(true));
assert.match(texts(el), /No machine is reporting, so there is nowhere to start one\\. Add a machine on the Machines page first\\./);
assert.equal(el.all('button').length, 0);
""")

    def test_nothing_shows_when_a_manager_exists_in_any_state_or_the_workspace_is_archived(self):
        self.run_js("""
for (const b of [{profile: 'workspace-manager', handle: 'nova', _up: true}, {profile: 'Workspace-Manager', handle: 'tim'}])
  assert.equal(managerNote(w, [b], [box('a')], mkctx(true)), null);
assert.equal(managerNote({slug: 'c', archived: true}, [], [box('a')], mkctx(true)), null);
assert.notEqual(managerNote(w, [{profile: 'developer'}], [box('a')], mkctx(true)), null);
""")

    def test_a_person_who_cannot_act_sees_the_disabled_button_and_why(self):
        self.run_js("""
const el = managerNote(w, [], [box('a'), box('b')], mkctx(false));
const [go] = el.all('button'); assert.equal(go.attrs.disabled, ''); assert.match(go.attrs.title, /Only a manager of this workspace/);
assert.equal(el.all('button').length, 1, 'no second button for someone who cannot add');
""")

    def test_the_roles_view_draws_it_once_above_the_roles_and_the_page_parses(self):
        page = workspace_web.workspaces_page("b")
        view = page[page.index("function rolesView("):page.index("// The board's resident bot")]
        self.assertEqual(view.count("managerNote(w, mine, reporting, ctx, roles)"), 1)
        self.assertLess(view.index("managerNote(w, mine, reporting, ctx, roles)"), view.index("roles.forEach(function (r) {"))
        self.assertIn("@media (max-width:700px){.ws .mgr-note button{width:100%", page)


if __name__ == "__main__":
    unittest.main()
