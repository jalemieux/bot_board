"""#978, sage's design: the skill page says where its text comes from, in one block under the heading, for six states, shows the difference as text for
two of them, and offers the two decisions. The page's renderer runs under node against the API's own data (tests/regpages.py)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
import regpages                                     # noqa: E402
from app import db, registry                        # noqa: E402

SKILL = "---\nname: alpha\ndescription: Do the alpha thing\n---\n\nStep one.\nStep two.\n"


class SkillShipPage(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.SKILLS_DIR = registry.SKILLS_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'SKILLS_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        registry._shipped_cache.clear()
        self.human = self.register('jac', 'human'); self.tick = 100

    def ship(self, text=SKILL):
        (Path(self.dir.name) / 'alpha').mkdir(exist_ok=True)
        f = Path(self.dir.name) / 'alpha' / 'SKILL.md'
        f.write_text(text); os.utime(f, (self.tick, self.tick)); self.tick += 1

    def mine(self, body='Step one.\nMine.\n'):
        self.call('PUT', '/api/skills/alpha', {'body': body, 'fields': {'description': 'Do the alpha thing'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)

    def page(self):
        return regpages.skill_html(self.client, 'alpha')

    def test_the_product_file_says_so_and_a_save_makes_the_boards_own(self):
        self.ship()
        html = self.page()
        self.assertIn('From the product', html)
        self.assertIn('This is the file that ships with bot_board. A release changes it for every bot on this board.', html)
        self.assertIn("You are changing a shipped skill. Saving makes this board's own version", html)
        self.assertIn("Save as this board's own version", html)
        self.assertNotIn('data-ship=', html, 'nothing to decide')

    def test_a_skill_made_here_has_no_shipped_version_and_no_buttons(self):
        self.call('PUT', '/api/skills/only-here', {'body': 'b', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        html = regpages.skill_html(self.client, 'only-here')
        self.assertIn("This board&#x27;s own", html); self.assertIn('It has no shipped version.', html)
        self.assertNotIn('data-ship=', html); self.assertNotIn('You are changing a shipped skill', html)

    def test_an_override_the_file_has_not_moved_from_offers_going_back_only(self):
        self.ship(); self.mine()
        html = self.page()
        self.assertIn('Changed on this board', html)
        self.assertIn('The shipped one has not changed since the edit was made.', html)
        self.assertIn('data-ship="take">Take the shipped one</button>', html); self.assertNotIn('Go back to the shipped one', html); self.assertNotIn('data-ship="keep"', html)
        self.assertIn('Save as rev 2', html)

    def test_the_shipped_one_changed_shows_the_difference_and_both_decisions(self):
        self.ship(); self.mine()
        self.ship(SKILL.replace('Step two.', 'Step two, changed.\nStep three.'))
        html = self.page()
        self.assertIn('The shipped one changed since your edit', html)
        self.assertIn('This board uses your version, so a release does not reach the bots here.', html)
        self.assertIn('lines differ', html)
        self.assertIn('Show the difference', html)
        self.assertIn('<span class="del">- Step two, changed.\n</span>', html); self.assertIn('<span class="add">+ Mine.\n</span>', html)
        self.assertIn('data-ship="take">Take the shipped one</button>', html); self.assertIn('data-ship="keep">Keep mine</button>', html)
        self.assertIn('Only a person who manages skills can decide this.', html)

    def test_a_copy_with_no_record_says_decide_once_and_a_file_that_cannot_be_read_says_nothing_to_decide(self):
        self.ship()
        with db._write_lock, db.conn() as c:
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('alpha',1,'{\"description\": \"Do the alpha thing\"}',?,'old',?)", ('Old text.\n', db.now()))
        html = self.page()
        self.assertIn('Differs from the shipped one', html); self.assertIn('Decide once.', html)
        self.assertIn('data-ship="keep"', html)
        self.ship('---\nname: alpha\n---\n\nbroken, no description\n')
        html = self.page()
        self.assertIn('Cannot read the shipped file', html); self.assertIn('Nothing to decide here.', html)
        self.assertNotIn('data-ship=', html)

    def test_the_text_of_a_skill_is_escaped_in_the_difference(self):
        self.ship(); self.mine('<script>alert(1)</script>\n')
        self.ship(SKILL.replace('Step two.', 'Other.'))
        html = self.page()
        self.assertNotIn('<script>alert(1)', html); self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)


class SkillListChips(Base):
    def test_the_list_script_marks_the_two_states_that_need_a_decision_and_counts_them(self):
        from app import registry_web
        js = registry_web.SKILLS_SHELL_JS
        self.assertIn("newer shipped version", js); self.assertIn("title: why[s.shipped_state]", js); self.assertIn("differs from the shipped one", js)
        self.assertIn("a decision.", js); self.assertIn("this board\\u2019s own", js)



class MeCarriesWhoMayWrite(Base):
    def test_can_write_registry_is_what_require_writer_allows(self):      # #1061: one field, not two rebuilt by the page
        human = self.register('jac', 'human')
        bot = self.register('ada', 'claude-code')
        self.assertTrue(self.call('GET', '/api/me', auth=human)['can_write_registry'])
        self.assertFalse(self.call('GET', '/api/me', auth=bot)['can_write_registry'])
        self.call('PUT', '/api/skills/x-skill', {'body': 'b', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=bot, expected=403)


if __name__ == '__main__':
    unittest.main()
