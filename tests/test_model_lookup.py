"""#1047 (unit 1 of docs/model-and-usage.md): a bot's model and effort are one value in three layers (the bot's own, its role's default, the
harness's own), read by `fleet.model_of`, carried in GET /api/me, set by a human, and checked wherever they come from. Run with
python -m unittest discover -s tests."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, registry                 # noqa: E402


class ModelLookup(Base):
    def setUp(self):
        super().setUp()
        self.human = self.register('jac', 'human')
        self.ada = self.register('ada', 'claude-code')
        self.other = self.register('zoe', 'copilot')
        now = db.now()
        with db._write_lock, db.conn() as c:
            for handle, harness, profile in (('ada', 'claude', 'developer'), ('zoe', 'codex', 'developer'), ('ole', 'opencode', 'developer')):
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, profile) VALUES (?, 'box', ?, 1, 'jac', ?, ?)",
                          (handle, harness, now, profile))

    def me(self, who=None):
        return self.call('GET', '/api/me', auth=who or self.ada)['model']

    def test_three_layers_the_bot_then_its_role_then_the_harness(self):
        self.assertEqual(self.me(), {'model': None, 'effort': None, 'from': 'default'})
        self.call('PUT', '/api/profiles/developer/model', {'model': 'sonnet', 'effort': 'medium'}, auth=self.human)
        self.assertEqual(self.me(), {'model': 'sonnet', 'effort': 'medium', 'from': 'role'})
        self.call('PUT', '/api/fleet/bots/ada/model', {'model': 'opus'}, auth=self.human)
        self.assertEqual(self.me(), {'model': 'opus', 'effort': 'medium', 'from': 'bot'}, 'the bot overrides the model and keeps the role\'s effort')
        self.call('PUT', '/api/fleet/bots/ada/model', {}, auth=self.human)          # cleared: the role's again
        self.assertEqual(self.me()['from'], 'role')
        self.call('PUT', '/api/profiles/developer/model', {}, auth=self.human)
        self.assertEqual(self.me(), {'model': None, 'effort': None, 'from': 'default'})

    def test_who_set_it_and_when_is_recorded(self):
        self.call('PUT', '/api/fleet/bots/ada/model', {'model': 'opus', 'effort': 'high'}, auth=self.human)
        row = db.conn().execute("SELECT model, effort, model_by, model_at FROM fleet_bots WHERE handle='ada'").fetchone()
        self.assertEqual((row['model'], row['effort'], row['model_by']), ('opus', 'high', 'jac'))
        self.assertTrue(row['model_at'])

    def test_only_a_human_sets_it_a_bot_cannot_change_its_own(self):
        self.call('PUT', '/api/fleet/bots/ada/model', {'model': 'opus'}, auth=self.ada, expected=403)
        self.call('PUT', '/api/profiles/developer/model', {'model': 'opus'}, auth=self.ada, expected=403)
        self.assertEqual(self.me()['from'], 'default')

    def test_the_model_is_one_safe_word_whatever_its_source(self):
        for bad in ('--dangerously-skip', '-m x', 'a b', 'x;rm', '$(id)', 'a' * 101, "x'y", 'x\ny'):
            self.call('PUT', '/api/fleet/bots/ada/model', {'model': bad}, auth=self.human, expected=409 if len(bad) <= 100 else 422)
            self.call('PUT', '/api/profiles/developer/model', {'model': bad}, auth=self.human, expected=422 if len(bad) <= 100 else 422)
        self.assertEqual(self.me()['from'], 'default')
        # a bad value that got into the database some other way is still not returned (model_of checks, as the launcher will)
        with db._write_lock, db.conn() as c:
            c.execute("UPDATE fleet_bots SET model='--bad', effort='nonsense' WHERE handle='ada'")
            c.execute("UPDATE profiles SET model='x y', effort='low' WHERE name='developer'")
        self.assertEqual(self.me(), {'model': None, 'effort': 'low', 'from': 'role'})
        for ok in ('claude-sonnet-5-5', 'sonnet', 'anthropic/claude-3.5-sonnet:beta', 'a@b+c_d-e.f'):
            self.assertTrue(fleet.model_ok(ok), ok)

    def test_a_role_default_that_does_not_fit_a_harness_is_ignored_for_that_bot(self):      # gina's question on #1066
        self.call('PUT', '/api/profiles/developer/model', {'model': 'opus'}, auth=self.human)
        self.assertEqual(self.me()['model'], 'opus')
        self.assertEqual(fleet.model_of('ole'), {'model': None, 'effort': None, 'from': 'default'}, 'opencode takes provider/model')
        self.call('PUT', '/api/profiles/developer/model', {'model': 'anthropic/claude-3.5-sonnet'}, auth=self.human)
        self.assertEqual(fleet.model_of('ole')['model'], 'anthropic/claude-3.5-sonnet')
        self.call('PUT', '/api/fleet/bots/ole/model', {'model': 'opus'}, auth=self.human, expected=409)      # its own value must fit too

    def test_an_effort_the_harness_does_not_offer_is_refused(self):
        self.call('PUT', '/api/fleet/bots/ada/model', {'effort': 'extreme'}, auth=self.human, expected=409)
        self.call('PUT', '/api/fleet/bots/ole/model', {'effort': 'low'}, auth=self.human, expected=409)      # opencode: no effort
        self.call('PUT', '/api/profiles/developer/model', {'effort': 'extreme'}, auth=self.human, expected=422)

    def test_a_harness_the_board_cannot_set_is_refused_with_a_sentence_and_returns_default(self):
        r = self.client.put('/api/fleet/bots/zoe/model', json={'model': 'gpt-x'}, headers=self.human)
        self.assertEqual(r.status_code, 409)
        self.assertIn('the board does not set the model of a codex bot', r.json().get('error') or r.json().get('detail') or r.text)
        self.assertEqual(fleet.model_of('zoe'), {'model': None, 'effort': None, 'from': 'default'}, 'nothing claims what a default is')
        self.call('PUT', '/api/profiles/developer/model', {'model': 'sonnet'}, auth=self.human)
        self.assertEqual(fleet.model_of('zoe')['from'], 'default', 'a role default does not reach a harness the board cannot set')

    def test_the_table_is_one_read_route(self):
        got = self.call('GET', '/api/fleet/models', auth=self.human)['harnesses']
        self.assertTrue(got['claude']['sets'])
        self.assertEqual(got['claude']['efforts'], ['low', 'medium', 'high', 'xhigh', 'max'])
        self.assertFalse(got['codex']['sets'])
        self.assertIn('codex', got['codex']['why'])

    def test_an_unknown_bot_is_refused(self):
        self.call('PUT', '/api/fleet/bots/nobody/model', {'model': 'opus'}, auth=self.human, expected=409)
        self.call('PUT', '/api/profiles/ghost/model', {'model': 'opus'}, auth=self.human, expected=404)


if __name__ == '__main__':
    import unittest
    unittest.main()
