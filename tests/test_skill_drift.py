"""#745: which of the board's own revisions of a skill differ from its docs/skills file (#977: a skill with no revision is served from the file). Run with python -m unittest discover -s tests."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import registry                            # noqa: E402

SKILL = "---\nname: alpha\ndescription: Do the alpha thing\n---\n\nStep one.\n"


class Drift(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.old, registry.SKILLS_DIR = registry.SKILLS_DIR, self.dir.name
        self.addCleanup(setattr, registry, 'SKILLS_DIR', self.old)
        self.oldwait, registry.SHIPPED_RECHECK = registry.SHIPPED_RECHECK, 0       # a file changed by the test is seen at once
        self.addCleanup(setattr, registry, 'SHIPPED_RECHECK', self.oldwait)
        self.human = self.register('jac', 'human')

    def ship(self, name, text):
        (Path(self.dir.name) / name).mkdir(exist_ok=True)
        (Path(self.dir.name) / name / 'SKILL.md').write_text(text)

    def drift(self):
        return self.call('GET', '/api/skills/drift')['drift']

    def override(self, text):
        """The board's own revision of alpha, made against the file (an edit on the page)."""
        self.call('PUT', '/api/skills/alpha', {'body': text, 'base_revision': 0, 'reason': 'mine'}, auth=self.human)

    def test_a_shipped_skill_with_no_row_is_served_from_its_file_and_is_not_drift(self):
        self.ship('alpha', SKILL)
        self.assertEqual(self.drift(), [])
        self.assertEqual(self.call('GET', '/api/skills/alpha?json')['skill']['source'], 'shipped')

    def test_an_override_differs_from_a_changed_file_and_nothing_is_written(self):
        self.ship('alpha', SKILL); self.override(SKILL)
        self.assertEqual(self.drift(), [])
        self.ship('alpha', SKILL.replace('Step one.', 'Step one.\n\nStep two.'))
        self.assertEqual(self.drift(), [{'name': 'alpha', 'state': 'shipped_changed', 'revision': 1}])
        self.assertEqual(registry.current_revision('alpha'), 1, 'read only')

    def test_a_changed_description_counts_and_an_edit_made_against_the_file_as_it_is_does_not(self):
        self.ship('alpha', SKILL); self.override(SKILL)
        self.ship('alpha', SKILL.replace('Do the alpha thing', 'Do the beta thing'))
        self.assertEqual([d['name'] for d in self.drift()], ['alpha'])
        self.ship('alpha', SKILL)
        self.assertEqual(self.drift(), [], 'the file is back to what the override equals')
        self.call('PUT', '/api/skills/alpha', {'body': SKILL.replace('Step one.', 'Edited here.'), 'base_revision': 1, 'reason': 'x'}, auth=self.human)
        self.assertEqual(self.drift(), [], 'made against the file as it is: changed from the shipped one, not drift')
        self.ship('alpha', SKILL.replace('Step one.', 'Step two.'))
        self.assertEqual(self.drift(), [{'name': 'alpha', 'state': 'shipped_changed', 'revision': 2}])

    def test_a_copy_with_no_record_of_its_file_that_differs_is_differs(self):      # a row from before the lookup
        self.ship('alpha', SKILL)
        with registry.db._write_lock, registry.db.conn() as c:
            c.execute("INSERT INTO skills(name,revision,fields,body,reason,created_at) VALUES ('alpha',1,'{\"description\": \"Do the alpha thing\"}',?,'old',?)",
                      ('An older text.\n', registry.db.now()))
        self.assertEqual(self.drift(), [{'name': 'alpha', 'state': 'differs', 'revision': 1}])

    def test_a_deleted_skill_and_a_board_only_skill_are_not_drift(self):
        self.ship('alpha', SKILL)
        self.call('DELETE', '/api/skills/alpha', {'base_revision': 0, 'reason': 'gone'}, auth=self.human)
        self.call('PUT', '/api/skills/only-here', {'body': '---\ndescription: d\n---\n\nbody\n', 'base_revision': 0, 'reason': 'x'}, auth=self.human)
        self.assertEqual(self.drift(), [])

    def test_a_skill_cannot_be_named_drift(self):
        r = self.call('PUT', '/api/skills/drift', {'body': '---\ndescription: d\n---\n\nbody\n', 'base_revision': 0, 'reason': 'x'},
                      auth=self.human, expected=422)
        self.assertIn('drift', str(r))


if __name__ == '__main__':
    unittest.main()
