"""#887, #918: the fleet's alerts and the host banner are built once, in `fleet_alerts.build`, for the bell and for the Machines page
(a human's GET /api/fleet carries the whole list; the page's script only draws it). The builder is a pure function of the hosts."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, fleet, fleet_alerts, web


def bot(handle, status='waiting', **extra):
    return dict(handle=handle, status=status, harness='codex', **extra)


def host(name, bots, reporting=True, **extra):
    return dict(name=name, bots=bots, reporting=reporting, reported_at=db.now(), keeper='keeper-' + name, cores=8, load=0.3,
                mem_total_mb=16000, mem_free_mb=12000, **extra)


def model(hosts, token=None):
    # /api/fleet gives each bot its `state` (fleet.hosts); the fixtures get it the same way
    hosts = [{**h, 'bots': [{**b, 'state': fleet.bot_state(b, h['reporting'])} for b in h['bots']]} for h in hosts]
    return json.loads(json.dumps(fleet_alerts.build(hosts, token)))


def text(alert):
    return ' '.join(p if isinstance(p, str) else p.get('code') or p.get('text') or p.get('time') or '' for p in alert['text'])


class FleetAlerts(unittest.TestCase):
    def test_usage_alert_is_grouped_and_says_nothing_needs_doing(self):
        reason = 'out of codex usage: weekly limit; resets Monday'
        m = model([host('live', [bot('one', health=reason),
                                 bot('two', 'stopped', health=reason, want='running', set_by='op', set_at=db.now())])])
        self.assertEqual(len(m['alerts']), 1)
        a = m['alerts'][0]
        self.assertIn('codex usage limit reached', a['title'])
        self.assertIn('once the limit resets', text(a))
        self.assertEqual({b['handle'] for b in a['bots']}, {'one', 'two'})
        self.assertIn('Stop them', [b['label'] for b in a['buttons']])

    def test_a_drained_machine_with_a_retired_bot_has_no_alert(self):
        m = model([host('live', [bot('ready'), bot('retired', 'stopped', health='out of codex usage: old limit',
                                                   want='stopped', set_by='op', set_at=db.now())]), host('other', [])])
        self.assertEqual(m['alerts'], [])

    def test_requested_start_and_failure_stay_in_view_with_a_fix(self):
        m = model([host('live', [bot('starting', 'stopped', want='running', set_by='op', set_at=db.now()),
                                 bot('broken', 'stopped', want='running', problem='codex not installed',
                                     set_by='op', set_at=db.now())])])
        a = next(x for x in m['alerts'] if 'Could not start 1 bot' in x['title'])
        self.assertIn('codex not installed', text(a))
        labels = [b['label'] for b in a['buttons']]
        self.assertIn('Try again', labels)
        self.assertIn('Leave stopped', labels)

    def test_an_expired_gh_login_says_gh_is_optional_and_what_to_run(self):      # #1187
        m = model([host('box', [], credentials=[dict(name='gh', state='expired', detail='the token in GH_TOKEN is invalid')])])
        a = [x for x in m['alerts'] if x['title'].startswith('gh ')][0]
        plain = fleet_alerts.line(a) + ' ' + ''.join(p if isinstance(p, str) else p.get('code', '') for p in a['text'])
        self.assertIn('optional', plain)
        self.assertIn('gh auth login', plain)
        self.assertIn('GH_TOKEN', plain)
        self.assertIn('gh expired (optional) on box', a['title'])
        self.assertTrue(any(isinstance(p, dict) and p.get('href') == '/configuration#secrets' for p in a['text']), 'it links to the shared secrets')
        self.assertIn('Forgejo', plain)
        self.assertNotIn('holding', plain, 'it holds no bot')

    def test_credentials_and_a_held_bot(self):
        m = model([host('empty', [], credentials=[dict(name='claude', state='missing', detail='Run claude /login')])])
        self.assertIn('Run claude /login', ' '.join(text(a) for a in m['alerts']))
        held = model([host('box', [bot('dex', health='logged out of codex')],
                           credentials=[dict(name='codex', state='missing', detail='not logged in')])])
        self.assertIn('codex missing on box', ' '.join(a['title'] + text(a) for a in held['alerts']))
        self.assertEqual(len(held['alerts']), 1, 'the bots a bad credential holds are not one more alert each')

    def test_a_rejected_credential_says_how_to_replace_it_and_how_many_bots_it_holds(self):
        m = model([host('box', [], credentials=[dict(name='claude', state='rejected', held=1,
                                                      detail='token rejected: API Error: 401 OAuth access token is invalid.')])])
        a = m['alerts'][0]
        self.assertEqual(a['title'], 'claude rejected on box')
        self.assertIn({'code': 'claude setup-token'}, a['text'])
        held = model([host('box', [], credentials=[dict(name='claude', state='missing', held=2, detail='not logged in')])])
        self.assertEqual(held['alerts'][0]['title'], 'claude missing on box')
        self.assertIn('not logged in. It is holding 2 bots.', text(held['alerts'][0]))

    def test_a_down_runtime_is_one_alert_not_an_alert_per_image_and_bot(self):
        image = 'no claude image here yet; the keeper pulls example:3000/jac/bot_board-harness-claude:latest'
        down = dict(setting='docker', state='down', detail='failed to connect to the docker API at unix:///x.sock')
        m = model([host('mac', [{**bot('alina', 'stopped', want='running', set_by='op', set_at=db.now(), health='held: claude ' + image),
                              'harness': 'claude'}],
                        runtime=down, credentials=[dict(name='claude', state='missing', held=1, detail=image),
                                                    dict(name='codex', state='missing', held=0, detail=image.replace('claude', 'codex'))])])
        self.assertEqual([a['title'] for a in m['alerts']], ['docker is not running on mac'])
        words = text(m['alerts'][0])
        self.assertIn('failed to connect to the docker API', words)
        self.assertIn('It is holding 1 bot.', words)
        self.assertNotIn('setup-token', words)
        self.assertEqual(m['alerts'][0]['buttons'], [])

    def test_the_words_the_alert_hides_are_the_keepers(self):
        self.assertIn(fleet_alerts.NO_IMAGE, (Path(__file__).resolve().parents[1] / 'bin' / 'keeper').read_text())

    def test_a_down_runtime_hides_a_harness_login_by_its_state_but_not_a_secret(self):
        down = dict(setting='docker', state='down', detail='x')
        m = model([host('mac', [], runtime=down, credentials=[dict(name='claude', state='missing', held=0, detail='reworded'),
                                                               dict(name='gh', state='missing', detail='no GH_TOKEN (fleet.env) and no login')])])
        self.assertEqual([a['title'] for a in m['alerts']], ['docker is not running on mac', 'gh missing (optional) on mac'])

    def test_a_working_runtime_with_an_image_not_pulled_yet_keeps_its_alerts(self):
        image = 'no codex image here yet; the keeper pulls example:3000/jac/bot_board-harness-codex:latest'
        m = model([host('box', [], runtime=dict(setting='docker', state='ok', detail=''),
                        credentials=[dict(name='codex', state='missing', detail=image)])])
        self.assertEqual([a['title'] for a in m['alerts']], ['codex missing on box'])

    def test_a_login_alert_says_the_messages_are_kept(self):      # #1019: the Machines card and the board banner say it alike
        m = model([host('mac', [bot('dex', health='logged out of codex')])])
        self.assertEqual(m['alerts'][0]['title'], 'codex needs a login on mac')
        words = ' '.join(a['title'] + text(a) for a in m['alerts'])
        self.assertIn('Messages are kept.', words)

    def login_text(self, *hosts):
        a = [a for a in model(list(hosts))['alerts'] if 'needs a login' in a['title']]
        self.assertEqual(len(a), 1)
        return ''.join(p if isinstance(p, str) else p.get('code', '') for p in a[0]['text'])

    def test_a_login_alert_says_what_to_run_where_by_how_the_bot_runs(self):      # #1020
        runtime = dict(setting='docker', state='ok', detail='')
        sick = lambda h, **x: dict(bot(h), harness='claude', health='logged out of claude since now', **x)
        host_bot = self.login_text(host('mac', [sick('ann', runs='host')], runtime=runtime))
        self.assertIn('as the user the bots run as, run claude and type /login', host_bot)
        self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', host_bot.split('Or log every machine')[0], 'a host login fixes a host bot')
        box_bot = self.login_text(host('mac', [sick('ann')], runtime=runtime))
        self.assertIn('run in containers, which cannot use a login on the machine. Set CLAUDE_CODE_OAUTH_TOKEN', box_bot)
        self.assertNotIn('type /login', box_bot, 'a container user is not sent through a host-only login')
        no_runtime = self.login_text(host('mac', [sick('ann')], runtime=dict(setting='host', state='ok', detail='')))
        self.assertIn('type /login', no_runtime, 'a box with no container runtime runs every bot on the machine')
        mixed = self.login_text(host('mac', [sick('ann', runs='host'), sick('bo', runs='container')], runtime=runtime))
        self.assertIn('type /login', mixed)
        self.assertIn('CLAUDE_CODE_OAUTH_TOKEN', mixed)

    def test_codex_in_a_container_reads_the_host_login_and_the_alert_says_when_it_ends(self):
        runtime = dict(setting='docker', state='ok', detail='')
        words = self.login_text(host('mac', [bot('dex', health='logged out of codex since now')], runtime=runtime))
        self.assertIn('read the machine\'s codex login: run codex login', words)
        self.assertIn('Messages are kept. The bots carry on by themselves within a minute of the login working, and this alert goes then.', words)

    def test_what_the_launcher_decided_beats_the_setting_and_each_harness_says_how_soon(self):      # #1020, architect's review
        runtime = dict(setting='docker', state='ok', detail='')
        sick = lambda h, harness, **x: dict(bot(h), harness=harness, health=f'logged out of {harness} since now', **x)
        waits = self.login_text(host('mac', [sick('ann', 'claude', runs='host', runmode='container')], runtime=runtime))
        self.assertIn('CLAUDE_CODE_OAUTH_TOKEN', waits, 'set to host, started in a container: the login on the machine cannot help')
        self.assertNotIn('type /login', waits)
        ran = self.login_text(host('mac', [sick('ann', 'claude', runmode='host')], runtime=runtime))
        self.assertIn('type /login', ran)
        cp = self.login_text(host('mac', [sick('cy', 'copilot', runmode='host')], runtime=runtime))
        self.assertIn('within ten minutes of the login working', cp)
        self.assertNotIn('within a minute', cp)
        oc = self.login_text(host('mac', [sick('oz', 'opencode', runmode='container')], runtime=runtime))
        self.assertIn('does not know a way to log opencode in inside one yet', oc)
        self.assertNotIn('then restart them', oc)

    def test_a_host_that_stopped_reporting_is_an_alert(self):
        m = model([host('offline', [bot('ghost')], reporting=False)])
        self.assertIn('offline stopped reporting', ' '.join(a['title'] + text(a) for a in m['alerts']))

    def test_health_timestamps_are_times_and_diagnostics_are_plain_strings(self):
        health = 'out of codex usage since 2026-10-17T06:57:20Z: <script>bad</script>'
        m = model([host('live', [bot('limited', health=health)])])
        parts = [p for a in m['alerts'] for p in a['text']]
        self.assertIn({'time': '2026-10-17T06:57:20Z'}, parts)
        self.assertIn('<script>bad</script>', ' '.join(p for p in parts if isinstance(p, str)) + ' '.join(
            str(p.get('text', '')) for p in parts if isinstance(p, dict)),
            'the model keeps the raw text; the renderer sets it as text, never as HTML')
        self.assertNotIn('2026-99-99', json.dumps([{'time': p['time']} for p in parts if isinstance(p, dict) and 'time' in p]))
        bad = model([host('live', [bot('limited', health='out of codex usage 2026-99-99T06:57:20Z x')])])
        self.assertNotIn({'time': '2026-99-99T06:57:20Z'}, [p for a in bad['alerts'] for p in a['text']])

    def test_the_claude_token_alert(self):
        for left, when in ((10, 'expires in 10 days'), (1, 'expires today'), (0, 'has expired'), (-3, 'has expired')):
            with self.subTest(left=left):
                m = model([], {'set_at': '2025-11-25T00:00:00+00:00', 'days_left': left, 'renew_by': '2026-11-25'})
                self.assertEqual([a['title'] for a in m['alerts']], ["The fleet's claude token " + when])
                self.assertIn('2025-11-25', text(m['alerts'][0]))
        self.assertEqual(model([], None)['alerts'], [])

    def test_the_banner_counts_host_bots_even_after_a_move_back(self):
        m = model([host('mac', [bot('a', host_flag=True), bot('b')])])
        self.assertIsNotNone(m['banner'])
        self.assertEqual(m['banner']['n'], 1)
        self.assertIsNone(model([host('mac', [bot('b')])])['banner'])

    def test_the_banner_says_what_a_host_bot_is(self):
        mira = dict(host_flag=True, runmode='host', host_reason='Godot captures', want='running')
        m = model([host('jacs-m5', [bot('mira', **mira), bot('edie', runmode='native')]), host('box', [bot('zed', runmode='native')])])
        self.assertEqual(m['banner']['items'], [{'handle': 'mira', 'box': 'jacs-m5', 'reason': 'Godot captures'}])
        moved = dict(want='running', runmode='host', host_flag=False)
        self.assertEqual(model([host('jacs-m5', [bot('mira', **moved)])])['banner']['n'], 1,
                         'a bot moved back but still running on the host stays in the banner')

    def test_the_bell_and_the_page_share_the_list_and_only_a_human_gets_the_buttons(self):      # #918
        from fastapi.testclient import TestClient
        import os
        import tempfile
        import threading
        from app import main
        with tempfile.TemporaryDirectory() as tmp:
            db.DB_PATH = os.path.join(tmp, 'board.db')
            db._local = threading.local()
            with TestClient(main.app) as c:
                keeper = c.post('/api/agents', json={'handle': 'keeper-box', 'kind': 'keeper'}).json()['token']
                human = {'Authorization': 'Bearer ' + c.post('/api/agents', json={'handle': 'op', 'kind': 'human'}).json()['token']}
                c.put('/api/fleet/hosts/box', headers={'Authorization': 'Bearer ' + keeper}, json={'bots': [], 'credentials': [
                    {'name': 'claude', 'kind': 'login', 'state': 'missing', 'detail': 'not logged in'}]}).raise_for_status()
                bell = [a['text'] for a in c.get('/api/status').json()['attention'] if a['where'] == 'fleet']
                page = c.get('/api/fleet', headers=human).json()['alerts']['alerts']
                self.assertEqual([fleet_alerts.line(a) for a in page], ['claude missing on box: not logged in'])
                for a in page:
                    self.assertIn(fleet_alerts.line(a), bell, 'one list: the bell has each alert as one line')
                titles = [a['title'] for a in page]
                self.assertEqual([t.split(': ')[0] for t in bell if any(t.startswith(x + ': ') for x in titles)], titles, 'the bell and the page name the same alerts')
                self.assertEqual([a['buttons'] for a in c.get('/api/fleet').json()['alerts']['alerts']], [[]], 'a reader who is not a human gets the list to read, with nothing to press')
                self.assertNotIn('items', json.dumps(c.get('/api/status').json()))
            if hasattr(db._local, 'conn'):
                db._local.conn.close()

    def test_the_page_renders_the_script_and_a_placeholder_not_the_alerts(self):
        page = web.fleet_page('board')
        self.assertIn('<div id="fleet-alerts"></div>', page)
        self.assertNotIn('codex usage limit reached', page.split('<script')[0])


if __name__ == '__main__':
    unittest.main()
