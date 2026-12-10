"""#1049 (unit 3 of docs/model-and-usage.md): the Team tab shows and sets a bot's model and effort, and the role page its default. The board side
(`fleet.model_view`, `fleet.role_followers`) runs on a real database; the page functions run under node. Skipped without node.
Run with python -m unittest discover -s tests."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, registry_web, workspace_web   # noqa: E402


class ModelView(Base):
    def setUp(self):
        super().setUp()
        self.human = self.register('jac', 'human')
        now = db.now()
        with db._write_lock, db.conn() as c:
            for handle, harness in (('ada', 'claude'), ('bea', 'claude'), ('cy', 'claude'), ('dot', 'copilot'), ('ed', 'opencode')):
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, profile) VALUES (?, 'box', ?, 1, 'jac', ?, 'developer')",
                          (handle, harness, now))
        self.call('PUT', '/api/profiles/developer/model', {'model': 'sonnet', 'effort': 'medium'}, auth=self.human)

    def test_a_bot_that_follows_its_role_says_so_and_counts_who_else_does(self):
        v = fleet.model_view('ada')
        self.assertEqual((v['sets'], v['model'], v['effort'], v['from'], v['role']), (True, 'sonnet', 'medium', 'role', 'developer'))
        self.assertEqual((v['own_model'], v['own_effort']), (None, None))
        self.assertEqual(v['follows'], 4, 'ada, bea, cy (claude) and ed (opencode); copilot is not counted, the board does not set it')

    def test_a_bot_with_its_own_choice_leaves_the_followers_and_is_listed(self):
        self.call('PUT', '/api/fleet/bots/bea/model', {'model': 'opus'}, auth=self.human)
        v = fleet.model_view('bea')
        self.assertEqual((v['model'], v['effort'], v['from'], v['own_model']), ('opus', 'medium', 'bot', 'opus'))
        self.assertEqual(fleet.role_followers('developer'), {'follow': 3, 'own': ['bea']})

    def test_a_harness_the_board_does_not_set_says_so_and_has_no_value(self):
        v = fleet.model_view('dot')
        self.assertFalse(v['sets'])
        self.assertIn('copilot', v['why'])
        self.assertNotIn('model', v, 'nothing reads as if the board knew the harness default')

    def test_the_hint_and_whether_an_effort_is_offered_come_from_the_table(self):
        self.assertEqual(fleet.harness_models()['opencode']['model_hint'], 'provider/model')
        self.assertTrue(fleet.model_view('ada')['efforts_offered'])
        self.assertFalse(fleet.model_view('ed')['efforts_offered'])

    def test_the_profile_read_carries_who_follows_it(self):
        self.call('PUT', '/api/fleet/bots/bea/model', {'model': 'opus'}, auth=self.human)
        self.assertEqual(self.call('GET', '/api/profiles/developer', auth=self.human)['profile']['followers'], {'follow': 3, 'own': ['bea']})

    def test_an_unknown_bot_has_nothing(self):
        self.assertEqual(fleet.model_view('nobody')['sets'], False)


def node(script):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-900:]
    return json.loads(r.stdout)


DRAWER = workspace_web.WS_JS[workspace_web.WS_JS.index("function modelFact(b, which)"):workspace_web.WS_JS.index("function modelPick(")] \
    + workspace_web.WS_JS[workspace_web.WS_JS.index("function roleDefaultText(m)"):workspace_web.WS_JS.index("function modelDialog(")]


class DrawerFacts(unittest.TestCase):
    def facts(self, b):
        return node(DRAWER + f"\nconst b = {json.dumps(b)}; console.log(JSON.stringify([modelFact(b, 'model'), modelFact(b, 'effort'), roleDefaultText(b.model)]));")

    def test_each_value_says_where_it_comes_from(self):
        m = {'sets': True, 'model': 'claude-sonnet-5-5', 'effort': 'medium', 'role': 'developer-4', 'own_model': None, 'own_effort': None, 'role_model': 'claude-sonnet-5-5', 'role_effort': 'medium'}
        self.assertEqual(self.facts({'harness': 'claude', 'model': m})[:2], ['claude-sonnet-5-5 · from the role developer-4', 'medium · from the role developer-4'])
        m.update(model='opus', own_model='opus')
        self.assertEqual(self.facts({'harness': 'claude', 'model': m})[:2], ['opus · set for this bot', 'medium · from the role developer-4'], 'per field, not per bot')

    def test_a_value_nobody_set_is_the_harness_default_and_nothing_more(self):
        m = {'sets': True, 'model': None, 'effort': None, 'role': 'developer-4', 'efforts_offered': True}
        self.assertEqual(self.facts({'harness': 'claude', 'model': m})[:2], ['harness default', 'harness default'])

    def test_a_harness_the_board_does_not_set_says_so_by_name(self):
        out = self.facts({'harness': 'copilot', 'model': {'sets': False, 'why': 'x'}})
        self.assertEqual(out[0], 'harness default · the board does not set it for copilot')
        self.assertEqual(out[1], 'harness default · the board does not set it for copilot')

    def test_opencode_has_a_model_but_the_board_sets_no_effort(self):
        m = {'sets': True, 'model': 'anthropic/claude-sonnet-5-5', 'effort': None, 'role': 'developer-4', 'own_model': 'anthropic/claude-sonnet-5-5'}
        self.assertEqual(self.facts({'harness': 'opencode', 'model': m})[:2], ['anthropic/claude-sonnet-5-5 · set for this bot', 'harness default · not set by the board'])


class Css(unittest.TestCase):
    def test_a_hidden_form_stays_hidden_and_the_model_field_is_a_phone_target(self):
        self.assertIn(".ws .form[hidden]{display:none}", workspace_web.WS_CSS)       # .dlg .form's flex beat `hidden`: the fields showed under "the role's default"
        self.assertIn(".ws .dlg input[list]{min-height:44px}", workspace_web.WS_CSS)


class RolePageWiring(unittest.TestCase):
    """Sage found the handler inside the skill page's wiring (#1049): on the skill page it threw and stopped that page, on the role page nothing
    answered the form. The stand-in document here returns null for an id it does not know, as a browser does, so a handler on the wrong page throws."""

    def run_wire(self, fn, ids):
        js = registry_web.PROFILE_PAGE_JS if fn == 'wireProfile' else registry_web.SKILL_PAGE_JS
        script = r"""
const sent = [];
const mk = (extra) => Object.assign({listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }, querySelector: () => ({className: '', textContent: ''}), querySelectorAll: () => []}, extra || {});
const els = {'profile-edit': mk({elements: {}}), 'model-default': mk({elements: {model: {value: ' opus '}, effort: {value: 'high'}}})};
global.localStorage = {getItem: () => JSON.stringify({handle: 'jac', token: 't'})};
global.document = {body: {classList: {add() {}}}, getElementById: (id) => els[id] || null, addEventListener() {}, querySelectorAll: () => [], querySelector: () => null, title: ''};
global.location = {pathname: '/', search: ''};
global.alert = () => {}; global.confirm = () => false;
global.fetch = (url, o) => { sent.push([o.method, url, o.body]); return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve({})}); };
""" + js + r"""
wireProfile({name: 'developer', revision: 1, bots: [], kept: []});
els['model-default'].listeners.submit({preventDefault() {}});
setTimeout(() => console.log(JSON.stringify(sent)), 20);
"""
        return node(script)

    def test_the_role_pages_default_form_saves_through_the_profile_route(self):
        sent = self.run_wire('wireProfile', None)
        self.assertEqual(sent, [['PUT', '/api/profiles/developer/model', json.dumps({'model': 'opus', 'effort': 'high'}, separators=(',', ':'))]])

    def test_the_skill_page_does_not_look_for_the_role_form(self):
        sk = registry_web.SKILL_PAGE_JS
        self.assertNotIn("getElementById('model-default')", sk)
        self.assertEqual(registry_web.PROFILE_PAGE_JS.count("getElementById('model-default')"), 1)
        self.assertIn('#model-default input,.fleet-page #model-default select,.fleet-page #model-default button{min-height:44px;font-size:16px}', registry_web.REG_CSS)


class RolePage(unittest.TestCase):
    def html(self, profile, table):
        js = registry_web.PROFILE_PAGE_JS
        stubs = "global.localStorage={getItem:()=>null};global.document={body:{classList:{add(){}}},getElementById:()=>null};global.location={pathname:'/',search:''};"
        return node(stubs + js + f"\nconsole.log(JSON.stringify(modelDefaultHtml({json.dumps(profile)}, {json.dumps(table)})));")

    TABLE = {'claude': {'sets': True, 'efforts': ['low', 'medium'], 'aliases': ['opus', 'sonnet']}, 'copilot': {'sets': False, 'efforts': [], 'aliases': []}}

    def test_it_counts_who_follows_and_names_who_keeps_a_choice_of_their_own(self):
        out = self.html({'name': 'developer-4', 'model': 'sonnet', 'effort': 'medium', 'followers': {'follow': 2, 'own': ['mace']}}, self.TABLE)
        self.assertIn('2 bots of this role use this default from their next run.', out)
        self.assertIn('1 bot has a choice of its own and keeps it: @mace.', out)
        self.assertIn('value="sonnet"', out)
        self.assertIn('<option selected>medium</option>', out)
        self.assertIn('<option value="opus"></option>', out)

    def test_a_role_nobody_of_whom_the_board_sets_says_so(self):
        out = self.html({'name': 'x', 'followers': {'follow': 0, 'own': []}}, self.TABLE)
        self.assertIn('nothing follows it yet', out)


if __name__ == '__main__':
    unittest.main()
