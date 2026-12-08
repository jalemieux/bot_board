"""#1018: when a workspace is made, the human chooses where its repository comes from: a new one on this fleet's Forgejo (also what a caller
that does not say gets), one that already exists (looked up before anything is made), or none for now. A repository linked to a workspace that
had none is told to its architect bots. Run with python -m unittest discover -s tests."""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, forge, github, repo_detect, workspaces      # noqa: E402

GH = {"full_name": "acme/site", "private": False, "pushed_at": "2026-12-01T10:00:00Z", "html_url": "https://github.com/acme/site"}


class RepositoryChoice(Base):
    def setUp(self):
        super().setUp()
        repo_detect.clear_cache()
        self.human = self.register('jac', 'human')
        self.bot = self.register('ada', 'claude-code')

    def create(self, slug, choice=None, expected=201, auth=None):
        body = {'slug': slug, 'name': slug, 'purpose': 'x'}
        if choice is not None:
            body['repository_choice'] = choice
        return self.call('POST', '/api/workspaces', body, auth=auth or self.human, expected=expected)

    def repo(self, slug):
        return workspaces.repository(workspaces.find(slug)), workspaces.find(slug)['repository_host']

    def test_no_choice_keeps_what_the_board_did_before_and_none_asks_nothing_of_the_forge(self):
        with mock.patch.object(forge, 'ensure_repository', return_value={'repository': 'fleet/aa', 'reason': ''}) as ensure:
            self.create('aa')
            self.create('bb', {'mode': 'create'})
        self.assertEqual(ensure.call_count, 2)
        with mock.patch.object(forge, 'ensure_repository', side_effect=AssertionError('the board was told: no repository')):
            out = self.create('cc', {'mode': 'none'})
        self.assertEqual(self.repo('cc'), ('', 'forgejo'))
        self.assertNotIn('repository_note', out)

    def test_an_existing_github_repository_is_looked_up_then_linked(self):
        with mock.patch.object(github, 'get_repository', return_value=GH), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=None), mock.patch.object(forge, 'configured', return_value=True):
            self.create('site', {'mode': 'existing', 'repository': 'https://github.com/acme/site', 'host': 'github'})
        self.assertEqual(self.repo('site'), ('acme/site', 'github'))

    def test_a_repository_the_board_cannot_find_makes_no_workspace(self):
        with mock.patch.object(github, 'get_repository', return_value=None), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=None), mock.patch.object(forge, 'configured', return_value=True):
            self.create('ghost', {'mode': 'existing', 'repository': 'acme/ghost', 'host': 'github'}, expected=422)
        self.assertEqual(self.call('GET', '/api/workspaces', auth=self.human)['workspaces'] and
                         [w['slug'] for w in self.call('GET', '/api/workspaces', auth=self.human)['workspaces'] if w['slug'] == 'ghost'], [])

    def test_found_on_both_needs_the_host_the_person_chose(self):
        fj = {"full_name": "acme/site", "owner": "acme", "empty": False, "pushed_at": "2026-11-30T09:00:00Z"}
        with mock.patch.object(github, 'get_repository', return_value=GH), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=fj), mock.patch.object(forge, 'configured', return_value=True):
            self.create('both', {'mode': 'existing', 'repository': 'acme/site', 'host': 'forgejo'})
        self.assertEqual(self.repo('both')[1], 'forgejo')

    def test_the_lookup_before_the_workspace_is_for_whoever_may_create_one(self):
        with mock.patch.object(github, 'get_repository', return_value=GH), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=None), mock.patch.object(forge, 'configured', return_value=True):
            got = self.call('POST', '/api/workspaces/repository/detect', {'input': 'acme/site'}, auth=self.human)
            self.assertEqual((got['result'], got['repository']), ('github', 'acme/site'))
            self.call('POST', '/api/workspaces/repository/detect', {'input': 'acme/site'}, auth=self.bot, expected=403)

    def test_a_workspace_that_gets_its_first_repository_tells_its_architects(self):
        self.create('game', {'mode': 'none'})
        now = db.now()
        with db._write_lock, db.conn() as c:
            c.execute("INSERT INTO fleet_bots (handle, host, harness, run, set_by, set_at, workspace, profile) VALUES ('gina', 'box', 'claude', 1, 'jac', ?, 'game', 'architect')", (now,))
            c.execute("INSERT INTO fleet_bots (handle, host, harness, run, set_by, set_at, workspace, profile) VALUES ('ray', 'box', 'claude', 1, 'jac', ?, 'game', 'developer')", (now,))
        with mock.patch.object(github, 'get_repository', return_value=GH), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=None), mock.patch.object(forge, 'configured', return_value=True):
            self.call('PUT', '/api/workspaces/game/repository', {'repository': 'acme/site', 'host': 'github'}, auth=self.human)
            self.call('PUT', '/api/workspaces/game/repository', {'repository': 'acme/site', 'host': 'github'}, auth=self.human)     # again: no second notice
        said = [m for m in self.call('GET', '/api/messages?channel=game', auth=self.human)['messages'] if (m.get('meta') or {}).get('kind') == 'repository_linked']
        self.assertEqual(len(said), 1)
        self.assertIn('@gina', said[0]['body'])
        self.assertNotIn('@ray', said[0]['body'])
        self.assertIn('acme/site', said[0]['body'])
        self.assertNotIn('architecture.md', said[0]['body'], 'the profile is the one place that says what an architect does')
        with mock.patch.object(github, 'get_repository', return_value=GH), mock.patch.object(github, 'token', return_value='t'), \
                mock.patch.object(forge, 'get_repository', return_value=None), mock.patch.object(forge, 'configured', return_value=True):
            self.call('PUT', '/api/workspaces/game/repository', {'repository': '', 'host': 'github'}, auth=self.human)
            self.call('PUT', '/api/workspaces/game/repository', {'repository': 'acme/site', 'host': 'github'}, auth=self.human)
        said = [m for m in self.call('GET', '/api/messages?channel=game', auth=self.human)['messages'] if (m.get('meta') or {}).get('kind') == 'repository_linked']
        self.assertEqual(len(said), 1, 'linked, unlinked and linked again: still told once')


    def test_the_lookup_result_box_is_styled_in_the_form_as_in_the_repository_card(self):      # sage, #1018
        from app import workspace_web
        css = workspace_web.WS_CSS
        self.assertIn('.ws .found{', css)
        self.assertNotIn('.ws .repo .found', css, 'one rule serves the card and the form')


if __name__ == '__main__':
    import unittest
    unittest.main()
