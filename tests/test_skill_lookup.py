"""#977 (unit 1 of docs/where-files-live.md): a skill is found by name, the database's current revision when this board has
one, else the shipped file under docs/skills. Nothing is copied; the file is read as text and bounded. Run with
python -m unittest discover -s tests."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, registry                        # noqa: E402

SKILL = "---\nname: alpha\ndescription: Do the alpha thing\n---\n\nStep one.\n"


class SkillLookup(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.SKILLS_DIR = registry.SKILLS_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'SKILLS_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0       # a file changed by the test is seen at once
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        registry._shipped_cache.clear()
        self.human = self.register('jac', 'human')

    def ship(self, name, text=SKILL):
        (Path(self.dir.name) / name).mkdir(exist_ok=True)
        (Path(self.dir.name) / name / 'SKILL.md').write_text(text)

    def get(self, name='alpha', **kw):
        return self.call('GET', f'/api/skills/{name}?json', **kw)['skill']

    def rows(self, name='alpha'):
        return db.conn().execute('SELECT COUNT(*) FROM skills WHERE name=?', (name,)).fetchone()[0]

    def test_a_shipped_skill_has_no_row_and_a_release_changes_it_everywhere(self):
        self.ship('alpha')
        sk = self.get()
        self.assertEqual((sk['source'], sk['revision'], sk['description']), ('shipped', 0, 'Do the alpha thing'))
        self.assertIn('Step one.', sk['body'])
        self.assertEqual(self.rows(), 0)
        registry.seed()
        self.assertEqual(self.rows(), 0, 'seed no longer copies skills')
        self.assertIn('alpha', [s['name'] for s in self.call('GET', '/api/skills')['skills']])
        before = registry.shipped_skill('alpha')['hash']
        self.ship('alpha', SKILL.replace('Step one.', 'Step two.'))
        os.utime(Path(self.dir.name) / 'alpha' / 'SKILL.md', (1, 1))      # a release: the file changes
        self.assertIn('Step two.', self.get()['body'])
        self.assertNotEqual(registry.shipped_skill('alpha')['hash'], before)

    def test_an_edit_is_an_override_that_wins_and_records_the_hash_it_was_made_against(self):
        self.ship('alpha')
        self.call('PUT', '/api/skills/alpha', {'body': SKILL.replace('Step one.', 'Mine.'), 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        sk = self.get()
        self.assertEqual((sk['source'], sk['revision']), ('override', 1))
        self.assertIn('Mine.', sk['body'])
        fields = db.conn().execute("SELECT fields FROM skills WHERE name='alpha'").fetchone()[0]
        self.assertIn(registry.shipped_skill('alpha')['hash'], fields)
        self.ship('alpha', SKILL.replace('Step one.', 'Changed in a release.'))
        os.utime(Path(self.dir.name) / 'alpha' / 'SKILL.md', (2, 2))
        self.assertIn('Mine.', self.get()['body'], 'the override still wins over a changed shipped one')

    def test_editing_an_override_keeps_the_hash_it_was_made_against_and_a_new_override_takes_the_files(self):
        self.ship('alpha')
        first = registry.shipped_skill('alpha')['hash']
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.ship('alpha', SKILL.replace('Step one.', 'Moved on.'))
        os.utime(Path(self.dir.name) / 'alpha' / 'SKILL.md', (5, 5))
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine again.', 'fields': {'description': 'd'}, 'base_revision': 1, 'reason': 'y'}, auth=self.human)
        import json
        fields = lambda rev: json.loads(db.conn().execute('SELECT fields FROM skills WHERE name=? AND revision=?', ('alpha', rev)).fetchone()[0])
        self.assertEqual(fields(2)['shipped_hash'], first, 'the marker survives an edit: the file moved after the first one')
        self.assertNotEqual(registry.shipped_skill('alpha')['hash'], first)
        with db._write_lock, db.conn() as c:       # going back to the file, then editing again, starts a new override
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('alpha',3,'{\"use\": \"shipped\"}','','back',?)", (db.now(),))
        self.call('PUT', '/api/skills/alpha', {'body': 'New.', 'fields': {'description': 'd'}, 'base_revision': 3, 'reason': 'z'}, auth=self.human)
        self.assertEqual(fields(4)['shipped_hash'], registry.shipped_skill('alpha')['hash'])

    def test_a_file_is_checked_once_a_second_not_on_every_call(self):
        registry.SHIPPED_RECHECK = 60
        self.ship('alpha')
        self.assertIn('Step one.', registry.shipped_skill('alpha')['body'])
        self.ship('alpha', SKILL.replace('Step one.', 'Step two.'))
        os.utime(Path(self.dir.name) / 'alpha' / 'SKILL.md', (6, 6))
        self.assertIn('Step one.', registry.shipped_skill('alpha')['body'], 'inside the window the listing is reused')
        registry.SHIPPED_RECHECK = 0
        self.assertIn('Step two.', registry.shipped_skill('alpha')['body'])

    def test_a_revision_that_says_use_shipped_reads_the_file_and_a_skill_with_no_file_is_mine(self):
        self.ship('alpha')
        self.call('PUT', '/api/skills/alpha', {'body': 'Mine.', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        with db._write_lock, db.conn() as c:
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('alpha',2,'{\"use\": \"shipped\"}','','back',?)", (db.now(),))
        sk = self.get()
        self.assertEqual((sk['source'], sk['revision']), ('shipped', 2))
        self.assertIn('Step one.', sk['body'])
        self.call('PUT', '/api/skills/only-here', {'body': 'b', 'fields': {'description': 'd'}, 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.assertEqual(self.get('only-here')['source'], 'mine')

    def test_deleting_a_shipped_skill_sticks(self):
        self.ship('alpha')
        self.call('DELETE', '/api/skills/alpha', {'base_revision': 0, 'reason': 'gone'}, auth=self.human)
        self.call('GET', '/api/skills/alpha', expected=404)
        self.assertNotIn('alpha', [s['name'] for s in self.call('GET', '/api/skills')['skills']])
        registry.seed()
        self.call('GET', '/api/skills/alpha', expected=404)

    def test_the_revision_a_launcher_compares_is_the_files_hash_for_a_shipped_skill(self):
        self.ship('alpha')
        profile = {'skills': [{'name': 'alpha', 'mandatory': True}]}
        first = registry.resolve(profile)[0]['revision']
        self.assertRegex(first, r'^shipped:[0-9a-f]{8}$')
        token = registry.skills_revision(profile)
        self.ship('alpha', SKILL.replace('Step one.', 'Step two.'))
        os.utime(Path(self.dir.name) / 'alpha' / 'SKILL.md', (3, 3))
        self.assertNotEqual(registry.skills_revision(profile), token, 'a release moves the launcher\'s token')

    def test_a_file_that_is_not_a_regular_file_inside_the_directory_is_not_served(self):
        outside = Path(self.dir.name).parent / 'outside-skill.md'
        outside.write_text(SKILL.replace('alpha', 'link'))
        self.addCleanup(outside.unlink)
        (Path(self.dir.name) / 'link').mkdir()
        os.symlink(outside, Path(self.dir.name) / 'link' / 'SKILL.md')
        self.assertIsNone(registry.shipped_skill('link'), 'a symlink out is refused')
        real = Path(self.dir.name) / 'real'
        real.mkdir()
        (real / 'SKILL.md').write_text(SKILL.replace('alpha', 'real'))
        os.symlink(real, Path(self.dir.name) / 'folder-link')
        self.assertIsNone(registry.shipped_skill('folder-link'), 'a linked folder is refused')
        self.assertIsNotNone(registry.shipped_skill('real'))

    def test_a_big_or_broken_file_is_not_served_and_a_name_cannot_leave_the_directory(self):
        self.ship('big', SKILL.replace('alpha', 'big') + 'x' * (registry.MAX_BODY + 5000))
        self.ship('nodesc', '---\nname: nodesc\n---\n\nbody\n')
        self.ship('other', SKILL)       # the frontmatter names alpha, the folder is other
        (Path(self.dir.name) / 'binary').mkdir()
        (Path(self.dir.name) / 'binary' / 'SKILL.md').write_bytes(b'\xff\xfe\x00')
        for name in ('big', 'nodesc', 'other', 'binary'):
            self.assertIsNone(registry.shipped_skill(name), name)
        for name in ('../x', 'a/b', '..', 'a.b', ''):
            with self.assertRaises(ValueError):
                registry.shipped_skill(name)


if __name__ == '__main__':
    unittest.main()
