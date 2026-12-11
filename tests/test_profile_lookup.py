"""#1123 (unit 3A of docs/where-files-live.md): a shipped profile with no override is read from its file; a save is an override that records the file's
hash; take and keep decide a drifted one; the one-time move changes only a row equal to its file; one function reads the six fields. A temporary
directory stands in for docs/profiles."""
import ast
import hashlib
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, registry                        # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FILE = ("---\nname: zeta\nrole: Keeps the zeta.\ntakes_new_work: false\nskills:\n  - name: github-lifecycle\n---\n\n"
        "## Responsibilities\n\nDo the zeta work,\nwrapped at eighty columns.\n\n## Focus\n\nSmall steps.\n\n## Avoid\n\nBig ones.\n")


class ProfileLookup(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.PROFILES_DIR = registry.PROFILES_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'PROFILES_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        registry._shipped_cache.clear()
        self.human = self.register('jac', 'human')
        self.bot = self.register('ada', 'claude-code')

    tick = 100

    def ship(self, text=FILE, name='zeta'):
        path = Path(self.dir.name) / (name + '.md')
        path.write_text(text); os.utime(path, (self.tick, self.tick)); self.tick += 1

    def started(self):
        """The file arrives on a board that had none: seed() makes its row, served from the file."""
        self.ship(); registry.seed()

    def profile(self):
        return registry.get_profile('zeta')

    def forget_move(self):
        db.conn().execute("DELETE FROM registry_meta WHERE key=?", (registry.PROFILES_MOVED,)); db.conn().commit()

    def test_a_starter_nobody_edited_changes_with_its_file_and_everything_that_reads_it_follows(self):
        self.started()
        p = self.profile()
        self.assertEqual((p['source'], p['shipped_state'], p['role'], p['takes_new_work']), ('shipped', 'shipped', 'Keeps the zeta.', False))
        self.assertEqual(p['responsibilities'], 'Do the zeta work, wrapped at eighty columns.')
        self.assertEqual(p['token'], 'shipped:' + hashlib.sha256(FILE.encode()).hexdigest()[:8])
        before = registry.profile_text(p)
        self.ship(FILE.replace('Keeps the zeta.', 'Keeps the zeta well.').replace('takes_new_work: false', 'takes_new_work: true').replace('github-lifecycle', 'forgejo-lifecycle'))
        self.assertEqual(self.profile()['role'], 'Keeps the zeta well.')
        self.assertTrue(registry.takes_new_work_of('zeta'))
        self.assertEqual(registry.roles_of_profiles()['zeta'], 'Keeps the zeta well.')
        self.assertIn('zeta', registry.used_by().get('forgejo-lifecycle', []))
        self.assertNotIn('zeta', registry.used_by().get('github-lifecycle', []))
        self.assertEqual([x['role'] for x in registry.list_profiles() if x['name'] == 'zeta'], ['Keeps the zeta well.'])
        after = registry.profile_text(self.profile())
        self.assertNotEqual(hashlib.sha256(before.encode()).hexdigest(), hashlib.sha256(after.encode()).hexdigest(), 'X-Agents-Revision moves with no step by a person')
        self.assertIn('Keeps the zeta well.', after)

    def test_a_bot_keeps_its_profile_model_and_effort_across_the_move_to_a_file(self):
        self.started()
        registry.set_model_defaults('zeta', 'claude-sonnet-5-5', 'high', {'id': None, 'kind': 'human', 'handle': 'jac'})
        p = self.profile()
        self.assertEqual((p['model'], p['effort'], p['name']), ('claude-sonnet-5-5', 'high', 'zeta'))
        self.ship(FILE.replace('Keeps', 'Holds'))
        p = self.profile()
        self.assertEqual((p['role'], p['model'], p['effort'], p['revision']), ('Holds the zeta.', 'claude-sonnet-5-5', 'high', 1))

    def test_a_save_is_an_override_that_records_the_file_and_take_or_keep_decide_it(self):
        self.started()
        fields = {'role': 'My zeta.', 'responsibilities': 'Mine.', 'focus': '', 'avoid': '', 'skills': [], 'takes_new_work': True}
        out = self.call('PUT', '/api/profiles/zeta', {**fields, 'base_revision': 1, 'reason': 'mine'}, auth=self.human)['profile']
        self.assertEqual((out['source'], out['shipped_state'], out['role'], out['revision']), ('override', 'changed', 'My zeta.', 2))
        self.assertEqual(db.conn().execute("SELECT shipped_hash FROM profiles WHERE name='zeta'").fetchone()[0], hashlib.sha256(FILE.encode()).hexdigest())
        self.assertEqual(self.call('GET', '/api/profiles/drift')['drift'], [])
        self.ship(FILE.replace('Small steps.', 'Smaller steps.'))
        self.assertEqual(self.call('GET', '/api/profiles/drift')['drift'], [{'name': 'zeta', 'state': 'shipped_changed', 'revision': 2}])
        kept = self.call('POST', '/api/profiles/zeta/keep', {'base_revision': 2}, auth=self.human)['profile']
        self.assertEqual((kept['shipped_state'], kept['revision'], kept['role']), ('changed', 3, 'My zeta.'))
        self.assertEqual(self.call('GET', '/api/profiles/drift')['drift'], [])
        self.ship(FILE.replace('Small steps.', 'Smallest steps.'))
        took = self.call('POST', '/api/profiles/zeta/take-shipped', {'base_revision': 3, 'reason': 'ok'}, auth=self.human)['profile']
        self.assertEqual((took['source'], took['role'], took['focus'], took['revision'], took['takes_new_work']), ('shipped', 'Keeps the zeta.', 'Smallest steps.', 4, False))
        hist = self.call('GET', '/api/profiles/zeta/history')['revisions']
        self.assertEqual([h['revision'] for h in hist], [4, 3, 2, 1])
        self.assertEqual((hist[0]['focus'], hist[1]['role'], hist[0]['reason']), ('Smallest steps.', 'My zeta.', 'ok'), 'History keeps what was served after each step')

    def test_take_and_keep_are_for_writers_and_refuse_a_stale_revision(self):
        self.started()
        self.call('PUT', '/api/profiles/zeta', {'role': 'My zeta.', 'base_revision': 1, 'reason': 'x'}, auth=self.human)
        self.ship(FILE.replace('Small', 'Tiny'))
        status = lambda path, body, who: self.client.post('/api/profiles/zeta/' + path, json=body, headers=who).status_code
        self.assertEqual(status('take-shipped', {'base_revision': 2}, self.bot), 403)
        self.assertEqual(status('keep', {'base_revision': 2}, self.bot), 403)
        self.assertEqual(status('take-shipped', {'base_revision': 1}, self.human), 409, 'stale')
        self.assertEqual(status('keep', {'base_revision': 1}, self.human), 409, 'stale')
        self.assertEqual(self.profile()['role'], 'My zeta.', 'nothing changed')
        self.assertEqual(status('take-shipped', {'base_revision': 2}, self.human), 200)
        self.assertEqual(status('take-shipped', {'base_revision': 3}, self.human), 409, 'the shipped one already')
        self.assertEqual(status('keep', {'base_revision': 3}, self.human), 409)

    def test_keep_on_a_text_equal_to_the_file_says_to_take_it(self):
        self.started()
        same = {'role': 'Keeps the zeta.', 'responsibilities': 'Do the zeta work, wrapped at eighty columns.', 'focus': 'Small steps.', 'avoid': 'Big ones.',
                'skills': [{'name': 'github-lifecycle'}], 'takes_new_work': False}
        out = self.call('PUT', '/api/profiles/zeta', {**same, 'base_revision': 1, 'reason': 'same'}, auth=self.human)['profile']
        self.assertEqual(out['shipped_state'], 'same')
        r = self.client.post('/api/profiles/zeta/keep', json={'base_revision': 2}, headers=self.human)
        self.assertEqual(r.status_code, 409); self.assertIn('take the shipped one', r.text)

    def test_the_move_changes_a_row_equal_to_its_file_and_never_one_that_differs(self):
        self.ship(); self.ship(FILE.replace('zeta', 'omega'), 'omega')
        same = {'role': 'Keeps the zeta.', 'responsibilities': 'Do the zeta work, wrapped at eighty columns.', 'focus': 'Small steps.', 'avoid': 'Big ones.',
                'skills': [{'name': 'github-lifecycle'}], 'takes_new_work': False}
        registry.create_profile({'name': 'zeta', **same}, None)
        registry.create_profile({'name': 'omega', **{**same, 'role': 'Keeps the omega.', 'focus': 'Small steps!'}}, None)      # one word changed
        self.forget_move()
        self.assertEqual(registry.move_profiles_to_files(), 1)
        z, o = registry.get_profile('zeta'), registry.get_profile('omega')
        self.assertEqual((z['source'], z['revision']), ('shipped', 2))
        self.assertEqual((o['source'], o['shipped_state'], o['revision'], o['focus']), ('override', 'differs', 1, 'Small steps!'), 'a differing row is not touched')
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM profiles WHERE name IN ('zeta','omega')").fetchone()[0], 2, 'no row is deleted')
        self.assertEqual(db.conn().execute("SELECT role FROM profiles WHERE name='zeta'").fetchone()[0], 'Keeps the zeta.', 'the row keeps its text')
        self.assertEqual(registry.move_profiles_to_files(), 0, 'once')
        self.assertEqual(self.call('GET', '/api/profiles/drift')['drift'], [{'name': 'omega', 'state': 'differs', 'revision': 1}])

    def test_the_workspace_manager_as_a_person_saved_it_is_moved_when_it_equals_the_file_and_left_when_one_word_differs(self):
        registry.PROFILES_DIR = self.old                       # the real file
        registry._shipped_cache.clear()
        ship = registry.shipped_profile('workspace-manager')
        self.assertIsNotNone(ship)
        row = lambda: db.conn().execute("SELECT * FROM profiles WHERE name='workspace-manager'").fetchone()
        db.conn().execute("UPDATE profiles SET use_shipped=0, shipped_hash=NULL, revision=5, role=?, responsibilities=?, focus=?, avoid=?, skills=?, takes_new_work=?"
                          " WHERE name='workspace-manager'", (ship['role'], ship['responsibilities'], ship['focus'], ship['avoid'], registry.json.dumps(ship['skills']), int(ship['takes_new_work'])))
        db.conn().commit(); self.forget_move()
        self.assertEqual(registry.move_profiles_to_files(), 1)
        self.assertEqual((row()['use_shipped'], row()['revision']), (1, 6))
        db.conn().execute("UPDATE profiles SET use_shipped=0, revision=5, focus=? WHERE name='workspace-manager'", (ship['focus'] + ' Plus a word.',))
        db.conn().commit(); self.forget_move()
        self.assertEqual(registry.move_profiles_to_files(), 0)
        p = registry.get_profile('workspace-manager')
        self.assertEqual((p['source'], p['shipped_state'], p['revision'], p['focus']), ('override', 'differs', 5, ship['focus'] + ' Plus a word.'))

    def test_a_file_that_cannot_be_served_leaves_the_rows_last_text_and_says_so(self):
        self.started()
        (Path(self.dir.name) / 'zeta.md').unlink()
        p = self.profile()
        self.assertEqual((p['source'], p['shipped_state'], p['role'], p['token']), ('shipped', 'removed', 'Keeps the zeta.', 1), 'the text written when it arrived; the file is gone')
        self.ship(FILE.replace('Keeps the zeta.', ''))            # no role: not served
        self.assertEqual(self.profile()['shipped_state'], 'unreadable')
        self.ship('---\nname: other\nrole: x\n---\n')              # a name that is not its file's
        self.assertEqual(self.profile()['shipped_state'], 'unreadable')
        self.ship('---\nrole: x\n---\n\n## Focus\n\n' + 'x' * 4001 + '\n')
        self.assertEqual(self.profile()['shipped_state'], 'unreadable', 'a field over 4000 characters')

    def test_the_reader_by_name_has_the_skills_guards(self):
        for bad in ('../etc/passwd', 'a/b', '', 'Z', 'x' * 65, 'drift'):
            with self.assertRaises(ValueError, msg=bad):
                registry.shipped_profile(bad)
        outside = tempfile.TemporaryDirectory(); self.addCleanup(outside.cleanup)
        (Path(outside.name) / 'real.md').write_text(FILE)
        os.symlink(Path(outside.name) / 'real.md', Path(self.dir.name) / 'zeta.md')
        self.assertIsNone(registry.shipped_profile('zeta'), 'a symlink out is refused')
        (Path(self.dir.name) / 'zeta.md').unlink()
        self.ship(FILE + 'x' * (registry.MAX_BODY + 10))
        self.assertIsNone(registry.shipped_profile('zeta'), 'over the size cap')
        self.ship()
        a = registry.shipped_profile('zeta')
        self.assertEqual(a['hash'], hashlib.sha256(FILE.encode()).hexdigest(), 'the hash is of the bytes the text came from')

    def test_the_templates_list_still_reads_every_starter(self):
        self.ship(); self.ship(FILE.replace('zeta', 'omega'), 'omega')
        self.assertEqual({t['name'] for t in registry.templates()}, {'zeta', 'omega'})

    def test_only_one_function_selects_a_profiles_six_text_fields(self):
        cols = re.compile(r"\b(role|responsibilities|focus|avoid|skills|takes_new_work)\b|\*", re.I)
        for path in sorted((ROOT / 'app').glob('*.py')):
            tree = ast.parse(path.read_text())
            for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [tree]:
                body = fn.body if fn is not tree else [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
                for node in [x for st in body for x in ast.walk(st)]:
                    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                        continue
                    for m in re.finditer(r"SELECT\s+(.*?)\s+FROM\s+profiles\b", node.value, re.I | re.S):
                        name = getattr(fn, 'name', '<module>')
                        if cols.search(m.group(1)):
                            # init() copies a pre-history profile's stored text into its first history row, once: it serves nothing
                            self.assertIn((path.name, name), {('registry.py', '_serving_rows'), ('registry.py', 'init')}, f"{path.name}:{name} selects a profile's text fields: use _serving_rows")


if __name__ == '__main__':
    unittest.main()
