"""#1123 unit B, sage's design: the role page says where its text comes from, in the block the skill page has, for seven states, shows the difference by
field for two of them, and the roles list marks the two that need a decision. The renderers run under node against the API's own data (tests/regpages.py)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
import regpages                                     # noqa: E402
from app import db, registry, registry_web          # noqa: E402

FILE = ("---\nname: zeta\nrole: Keeps the zeta.\ntakes_new_work: false\nskills:\n  - name: github-lifecycle\n---\n\n"
        "## Responsibilities\n\nDo the zeta work.\n\n## Focus\n\nSmall steps.\n\n## Avoid\n\nBig ones.\n")
SAME = {'role': 'Keeps the zeta.', 'responsibilities': 'Do the zeta work.', 'focus': 'Small steps.', 'avoid': 'Big ones.',
        'skills': [{'name': 'github-lifecycle'}], 'takes_new_work': False}


class RoleShipPage(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.PROFILES_DIR = registry.PROFILES_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'PROFILES_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        registry._shipped_cache.clear()
        self.human = self.register('jac', 'human'); self.tick = 100

    def ship(self, text=FILE, name='zeta'):
        f = Path(self.dir.name) / (name + '.md')
        f.write_text(text); os.utime(f, (self.tick, self.tick)); self.tick += 1

    def started(self):
        self.ship(); registry.seed()

    def mine(self, **change):
        self.call('PUT', '/api/profiles/zeta', {**SAME, **change, 'base_revision': 1, 'reason': 'x'}, auth=self.human)

    def page(self, name='zeta'):
        return regpages.profile_html(self.client, name)

    def test_the_product_file_says_so_the_top_right_names_the_file_and_a_save_makes_the_boards_own(self):
        self.started()
        html = self.page()
        self.assertIn('From the product', html)
        self.assertIn('A release changes it for every bot of this role on this board, including whether it takes new work.', html)
        self.assertIn('Its model and thinking are set on this board and a release does not change them.', html)
        self.assertRegex(html, r'<div class="right">shipped · [0-9a-f]{8} · ')
        self.assertNotIn('rev 1 ·', html.split('Clone')[0], 'no revision number describes a text the file serves')
        self.assertIn("You are changing a shipped role. Saving makes this board's own version", html)
        self.assertIn("Save as this board's own version", html)
        self.assertIn('Set on this board; a release does not change it.', html)
        self.assertNotIn('data-ship=', html, 'nothing to decide')

    def test_a_role_made_here_has_no_shipped_version_and_no_buttons(self):
        registry.create_profile({'name': 'only-here', 'role': 'r'}, None)
        html = self.page('only-here')
        self.assertIn("This board&#x27;s own", html); self.assertIn('It has no shipped version.', html)
        self.assertNotIn('data-ship=', html); self.assertNotIn('You are changing a shipped role', html)
        self.assertIn('rev 1 ·', html)

    def test_an_override_the_file_has_not_moved_from_offers_going_back_only(self):
        self.started(); self.mine(focus='Mine.')
        html = self.page()
        self.assertIn('Changed on this board', html)
        self.assertIn('The shipped one has not changed since the edit was made.', html)
        self.assertIn('data-ship="take">Take the shipped one</button>', html); self.assertNotIn('data-ship="keep"', html)
        self.assertIn('Save as rev 3', html); self.assertRegex(html, r'<div class="right">rev 2 · ')

    def test_the_shipped_one_changed_shows_the_difference_by_field_and_counts_fields(self):
        self.started(); self.mine(focus='Mine.')
        self.ship(FILE.replace('Do the zeta work.', 'Do the zeta work well.').replace('takes_new_work: false', 'takes_new_work: true'))
        html = self.page()
        self.assertIn('The shipped one changed since your edit', html)
        self.assertIn('This board uses your version, so a release does not reach the bots here.', html)
        self.assertIn('<span class="chip">3 fields differ</span>', html)
        self.assertIn('Show the difference', html)
        for name in ('responsibilities', 'focus', 'takes new work'):
            self.assertIn('@@ ' + name + ' @@', html)
        self.assertNotIn('@@ role @@', html, 'a field that is the same is not shown')
        self.assertIn('<span class="del">- Do the zeta work well.\n</span>', html); self.assertIn('<span class="add">+ Do the zeta work.\n</span>', html)
        self.assertIn('<span class="del">- yes\n</span>', html); self.assertIn('<span class="add">+ no\n</span>', html)
        self.assertIn('data-ship="take">Take the shipped one</button>', html); self.assertIn('data-ship="keep">Keep mine</button>', html)
        self.assertNotIn('bots of this role read', html); self.assertNotIn('0 bots', html)
        self.assertIn('No bot carries this role yet.', html, 'no bot carries it: said in words, not a zero')

    def test_the_page_loads_the_file_for_every_role_of_the_boards_own_that_has_one_and_for_no_other(self):
        self.started(); self.mine(focus='Mine.', takes_new_work=True)          # state 3: the file has not moved, and takes_new_work differs
        base = ['/api/profiles/zeta', '/api/profiles/zeta/history', '/api/skills', '/api/fleet', '/api/profiles', '/api/profiles/templates', '/api/fleet/models', '/api/me']
        args = (registry_web.PROFILE_PAGE_JS, '/fleet/profiles/zeta', '')
        regpages.smoke(*args, regpages.routes_for(self.client, base + ['/api/profiles/zeta/shipped']))
        with self.assertRaises(AssertionError, msg='the dialog needs the file to name a change to takes new work'):
            regpages.smoke(*args, regpages.routes_for(self.client, base))
        registry.create_profile({'name': 'only-here', 'role': 'r'}, None)       # no file: nothing to ask for
        regpages.smoke(registry_web.PROFILE_PAGE_JS, '/fleet/profiles/only-here', '', regpages.routes_for(self.client, [u.replace('zeta', 'only-here') for u in base]))

    def test_a_copy_with_no_record_says_decide_once(self):
        self.started(); self.mine(focus='Mine.')
        db.conn().execute("UPDATE profiles SET shipped_hash=NULL WHERE name='zeta'"); db.conn().commit()
        html = self.page()
        self.assertIn('Differs from the shipped one', html)
        self.assertIn('This copy was here before roles could ship as files', html)
        self.assertIn('<span class="chip">1 field differs</span>', html); self.assertIn('@@ focus @@', html)
        self.assertIn('data-ship="keep">Keep mine</button>', html)

    def test_a_file_the_board_cannot_read_and_a_file_that_is_gone_say_nothing_to_decide(self):
        self.started()
        self.ship(FILE.replace('role: Keeps the zeta.', 'role:'))
        html = self.page()
        self.assertIn('Cannot read the shipped file', html); self.assertIn('Nothing to decide here.', html); self.assertNotIn('data-ship=', html)
        (Path(self.dir.name) / 'zeta.md').unlink()
        html = self.page()
        self.assertIn('The product no longer ships this', html)
        self.assertIn('it is this board&#x27;s own from now on. Nothing to decide here.', html); self.assertNotIn('data-ship=', html)
        self.assertNotIn('Cannot read the shipped file', html)

    def test_the_text_of_a_role_is_escaped_in_the_difference(self):
        self.started(); self.mine(focus='<script>alert(1)</script>')
        self.ship(FILE.replace('Small steps.', 'Smaller steps.'))
        html = self.page()
        self.assertNotIn('<script>alert(1)', html); self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)

    def test_the_list_marks_the_two_states_that_need_a_decision_and_counts_them(self):
        self.started(); self.mine(focus='Mine.')
        self.ship(FILE.replace('Small steps.', 'Smaller steps.'))                  # zeta: the shipped one changed
        self.ship(FILE.replace('zeta', 'omega'), 'omega'); registry.seed()          # omega: served from its file
        self.ship(FILE.replace('zeta', 'beta'), 'beta'); registry.seed()
        db.conn().execute("UPDATE profiles SET use_shipped=0, shipped_hash=NULL, focus='Else.' WHERE name='beta'"); db.conn().commit()      # beta: differs
        parts = [self.client.get('/api/profiles').json(), self.client.get('/api/fleet').json(), {'templates': []}]
        html = regpages._run(registry_web.ROLES_JS, "(function () { var D = composeRoles(JSON.parse(require('fs').readFileSync(0, 'utf8'))); return rolesHtml(D.profiles, D.orphans, D.shipped); })()", parts)
        self.assertIn('<p class="sub" id="roles-decide" role="status">2 roles need a decision.</p>', html)
        self.assertEqual(html.count('newer shipped version'), 1); self.assertEqual(html.count('differs from the shipped one'), 1)
        self.assertRegex(html, r'id="profile-zeta".*?newer shipped version')
        self.assertRegex(html, r'id="profile-beta".*?class="chip skillchip" title="[^"]*">differs from the shipped one')
        row = html.split('id="profile-omega"')[1].split('</tr>')[0]
        self.assertNotIn('skillchip', row, 'a role served from its file has no chip')

    def test_the_state_chip_wraps_in_the_roles_table_which_makes_its_chips_nowrap(self):
        from app import web
        self.assertIn(".fleet-page table.profiles .chip{white-space:nowrap}", web.FLEET_CSS, 'the rule the chip must outweigh')
        self.assertIn(".fleet-page table.profiles .skillchip{white-space:normal;max-width:100%}", registry_web.REG_CSS)
        self.assertIn(".fleet-page table.profiles td.who{white-space:normal}", registry_web.REG_CSS)

    def test_the_route_gives_the_file_as_the_six_fields_and_says_404_for_none(self):
        self.started()
        d = self.client.get('/api/profiles/zeta/shipped').json()
        self.assertEqual({k: d[k] for k in ('name', 'role', 'responsibilities', 'focus', 'avoid', 'skills', 'takes_new_work')},
                         {'name': 'zeta', 'role': 'Keeps the zeta.', 'responsibilities': 'Do the zeta work.', 'focus': 'Small steps.', 'avoid': 'Big ones.',
                          'skills': [{'name': 'github-lifecycle', 'mandatory': False}], 'takes_new_work': False})
        self.assertRegex(d['hash'], r'^[0-9a-f]{8}$')
        self.assertEqual(self.client.get('/api/profiles/nobody/shipped').status_code, 404)
        self.assertEqual(self.client.get('/api/profiles/..%2Fx/shipped').status_code, 404)


if __name__ == "__main__":
    unittest.main()
