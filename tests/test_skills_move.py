"""#978 (unit 2 of docs/where-files-live.md): the one-time move, the states of an override against its file, and the two actions (take the
shipped one, keep mine) behind the same permission as PUT /api/skills. A temporary skills directory stands in for docs/skills."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, registry                        # noqa: E402

SKILL = "---\nname: alpha\ndescription: Do the alpha thing\n---\n\nStep one.\n"


class SkillsMove(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.SKILLS_DIR = registry.SKILLS_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'SKILLS_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        registry._shipped_cache.clear()
        self.human = self.register('jac', 'human')
        self.bot = self.register('ada', 'claude-code')

    def ship(self, text=SKILL, name='alpha'):
        (Path(self.dir.name) / name).mkdir(exist_ok=True)
        (Path(self.dir.name) / name / 'SKILL.md').write_text(text)
        os.utime(Path(self.dir.name) / name / 'SKILL.md', (self.tick, self.tick)); self.tick += 1

    tick = 100

    def row(self, body, fields, rev=1):
        with db._write_lock, db.conn() as c:
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('alpha',?,?,?,'old',?)", (rev, json.dumps(fields), body, db.now()))

    def skill(self):
        return self.call('GET', '/api/skills/alpha?json')['skill']

    def forget_move(self):
        db.conn().execute("DELETE FROM registry_meta WHERE key=?", (registry.MOVED,)); db.conn().commit()

    def test_the_move_serves_an_equal_copy_from_the_file_and_leaves_a_different_one(self):
        self.ship(); self.ship(SKILL.replace('alpha', 'beta').replace('Step one.', 'Shipped text.'), 'beta')
        self.row('Step one.\n', {'description': 'Do the alpha thing'})
        with db._write_lock, db.conn() as c:
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('beta',1,?,?,'old',?)", (json.dumps({'description': 'Do the alpha thing'}), 'An edited text.\n', db.now()))
        self.forget_move()
        self.assertEqual(registry.move_to_files(), 1)
        self.assertEqual(registry.current_revision('alpha'), 2, 'a revision is written; no row is deleted')
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM skills WHERE name='alpha'").fetchone()[0], 2)
        self.assertEqual((self.skill()['source'], self.skill()['shipped_state']), ('shipped', 'shipped'))
        beta = self.call('GET', '/api/skills/beta?json')['skill']
        self.assertEqual((beta['source'], beta['shipped_state'], beta['revision']), ('override', 'differs', 1), 'a person decides once, on its page')
        self.assertEqual(registry.move_to_files(), 0, 'once: the marker is set')
        self.assertEqual(registry.current_revision('alpha'), 2)

    def test_the_move_compares_after_the_writes_normalisation(self):
        self.ship(SKILL.replace('Step one.', 'Step one.\n\n\n'))
        self.row('Step one.\n\n', {'description': 'Do the alpha thing'})
        self.forget_move()
        self.assertEqual(registry.move_to_files(), 1, 'trailing blank lines are not a difference')

    def test_the_states_of_an_override(self):
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.assertEqual(self.skill()['shipped_state'], 'changed')
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        self.assertEqual(self.skill()['shipped_state'], 'shipped_changed')
        only = self.call('PUT', '/api/skills/only-here', {'body': 'b', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.assertEqual(self.call('GET', '/api/skills/only-here?json')['skill']['shipped_state'], 'mine')

    def test_a_file_the_board_will_not_serve_is_unreadable_not_unchanged(self):      # sage's sixth state
        self.ship(SKILL.replace('Do the alpha thing', ''))      # no description: the board will not serve it
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.assertEqual((self.skill()['source'], self.skill()['shipped_state']), ('mine', 'unreadable'))      # the source word stays: no file is served
        self.assertEqual(self.drift(), [])
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 1}, auth=self.human, expected=409)

    def test_take_the_shipped_one_writes_a_revision_by_the_caller_and_keeps_the_history(self):
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        out = self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 1}, auth=self.human)['skill']
        self.assertEqual((out['source'], out['revision'], out['author']), ('shipped', 2, 'jac'))
        self.assertIn('Step two.', out['body'])
        hist = self.call('GET', '/api/skills/alpha/history')['revisions']
        self.assertEqual([h['revision'] for h in hist], [2, 1]); self.assertIn('Mine.', hist[1]['body'])
        self.assertEqual(self.drift(), [])
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 2}, auth=self.human, expected=409)

    def test_keep_mine_stops_the_drift_and_keeps_the_text(self):
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'keep', 'base_revision': 1}, auth=self.human, expected=409)      # nothing moved yet
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        self.assertEqual([d['name'] for d in self.drift()], ['alpha'])
        out = self.call('POST', '/api/skills/alpha/shipped', {'action': 'keep', 'base_revision': 1, 'reason': 'ours is better'}, auth=self.human)['skill']
        self.assertEqual((out['source'], out['shipped_state'], out['revision'], out['body']), ('override', 'changed', 2, 'Mine.\n'))
        self.assertEqual(self.drift(), [])
        self.ship(SKILL.replace('Step one.', 'Step three.'))
        self.assertEqual([d['name'] for d in self.drift()], ['alpha'], 'a later release moves it again')

    def test_every_revision_is_written_by_one_helper_that_clips_the_reason(self):      # gina: six INSERTs, one clipped
        self.assertEqual(sum(1 for line in Path(registry.__file__).read_text().splitlines() if "INSERT INTO skills" in line), 1)
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        registry.keep_override('alpha', 1, 'k' * 900, None)
        registry.take_shipped('alpha', 2, 't' * 900, None)
        reasons = [r[0] for r in db.conn().execute("SELECT reason FROM skills WHERE name='alpha' ORDER BY revision")]
        self.assertEqual([len(r) for r in reasons], [1, 500, 500])

    def test_a_stale_revision_and_a_skill_with_no_file_are_refused(self):
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 5}, auth=self.human, expected=409)
        self.call('PUT', '/api/skills/only-here', {'body': 'b', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.call('POST', '/api/skills/only-here/shipped', {'action': 'take', 'base_revision': 1}, auth=self.human, expected=409)
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'wipe', 'base_revision': 1}, auth=self.human, expected=422)

    def test_the_actions_keep_the_permission_of_put_skills_checked_on_the_server(self):
        self.ship()
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.ship(SKILL.replace('Step one.', 'Step two.'))
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 1}, auth=self.bot, expected=403)
        self.call('POST', '/api/skills/alpha/shipped', {'action': 'take', 'base_revision': 1}, expected=401)
        self.assertEqual(registry.current_revision('alpha'), 1, 'nothing was written')

    def test_the_shipped_text_is_readable_as_text(self):
        self.ship()
        out = self.call('GET', '/api/skills/alpha/shipped')
        self.assertEqual((out['name'], out['description']), ('alpha', 'Do the alpha thing')); self.assertIn('Step one.', out['body'])
        self.call('GET', '/api/skills/nothing-here/shipped', expected=404)
        self.call('GET', '/api/skills/..%2Fetc/shipped', expected=404)
        self.call('GET', '/api/skills/x.y/shipped', expected=422)      # only _check_name's names reach the filesystem

    def drift(self):
        return self.call('GET', '/api/skills/drift')['drift']


if __name__ == '__main__':
    unittest.main()
