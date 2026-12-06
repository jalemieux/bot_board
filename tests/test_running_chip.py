"""#232: the header's chip counts the bots the fleet reports running, not every recent token."""
import os
import tempfile
import threading
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import db, fleet, main, web, workspaces


class RunningChip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, 'board.db')
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.register('jac', 'human')
        self.keeper = self.register('keeper-box', 'keeper')
        self.register('routines', 'cron')
        for h in ('ann', 'bob', 'cal', 'dot', 'eve'):
            self.register(h, 'claude-code')

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, 'conn'):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind):
        r = self.client.post('/api/agents', json={'handle': handle, 'kind': kind})
        self.assertEqual(r.status_code, 201, r.text)
        return {'Authorization': 'Bearer ' + r.json()['token']}

    def seen(self, handles, at):
        marks = ','.join('?' * len(handles))
        db.conn().execute(f'UPDATE agents SET last_seen_at=? WHERE handle IN ({marks})', (at, *handles))
        db.conn().commit()

    def report(self):
        r = self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting'},
            {'handle': 'bob', 'harness': 'claude', 'status': 'running 7756'},
            {'handle': 'cal', 'harness': 'claude', 'status': 'stopped'},
            {'handle': 'dot', 'harness': 'claude', 'status': 'waiting', 'health': 'logged out since 00:00'},
        ]})
        self.assertEqual(r.status_code, 200, r.text)

    def test_counts_running_bots_not_keepers_runner_humans_or_stray_tokens(self):
        self.report()
        # everyone made a request just now: cal's token was used by hand, though its launcher is stopped
        self.seen(['jac', 'keeper-box', 'routines', 'ann', 'bob', 'cal', 'dot'], db.now())
        self.assertEqual(db.stats()['active'], 7)       # presence itself is unchanged
        self.assertEqual(fleet.running(), {'bots': 2, 'working': 1, 'starting': 0, 'login': 1, 'blocked': 0, 'keepers': 1, 'runners': 1, 'humans': 1})

    def test_a_bot_no_keeper_reports_counts_by_presence(self):
        self.report()
        self.seen(['eve'], db.now())
        self.assertEqual(fleet.running()['bots'], 3)
        self.seen(['eve'], '2026-01-01T00:00:00+00:00')
        self.assertEqual(fleet.running()['bots'], 2)

    def test_header_shows_running_with_breakdown(self):
        self.report()
        self.seen(['jac', 'keeper-box', 'routines'], db.now())
        page = self.client.get('/').text
        self.assertIn('<a href="/workspaces" class="tab"', page)  # the count counts bots, and the bots live in workspaces (thread 17902)
        self.assertIn('<span id="nag">2 bots running, 1 waiting for a login</span>', page)
        self.assertIn('title="2 bots running (1 working) · 1 keeper · 1 runner · 1 human · 1 waiting for a login"', page)
        self.assertNotIn(' active</a>', page)
        # the presence refresh leaves it alone: "active agents" is another number (#456, review)
        self.assertNotIn("$('#nag').textContent", web.APP_JS)
        self.assertEqual(web.running_chip(None), '')

    def chip(self):
        return web.running_chip(fleet.running())

    def ask(self, handle):
        try:
            workspaces.find('proj')
        except KeyError:
            workspaces.create({'slug': 'proj', 'name': 'proj', 'purpose': 'x'}, db.get_agent_by_handle('jac'))
        self.assertIsNone(fleet.want(handle, 'box', True, 'claude', 'jac', workspace='proj'))

    def test_a_wanted_bot_that_has_not_started_reads_starting_not_zero(self):
        # #776: the keeper reported a bot stopped, and a human asked for it to run: it is on its way
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'stopped'}]})
        self.ask('ann')
        self.assertIn('<span id="nag">1 bot starting</span>', self.chip())
        self.assertIn('1 starting', self.chip())

    def test_a_bot_waiting_on_its_machine_is_counted_beside_the_login_one(self):      # #1016
        waits = 'waiting for consent: the board says ann runs on its host; add the line ann to /x/host-bots-allowed on this machine'
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting', 'health': waits},
            {'handle': 'bob', 'harness': 'claude', 'status': 'waiting'}]})
        self.assertEqual(fleet.running()['blocked'], 1)
        self.assertEqual(fleet.running()['bots'], 1, 'a bot that cannot work is not running')
        label = web.running_label(fleet.running())
        self.assertEqual(label['text'], '1 bot running, 1 waiting on its machine')
        self.assertIn('1 waiting on its machine', label['title'])
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting', 'health': waits}]})
        self.assertEqual(web.running_label(fleet.running())['text'], '1 bot waiting on its machine', 'never "0 bots running" alone')

    def test_the_status_answer_carries_the_chip_words_so_an_open_page_can_refresh_it(self):      # #781
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'stopped'}]})
        self.ask('ann')
        st = self.client.get('/api/status').json()
        self.assertEqual(st['running']['starting'], 1)
        self.assertEqual(st['running_label']['text'], '1 bot starting')
        self.assertIn('1 starting', st['running_label']['title'])
        self.assertIn('<span id="nag">%s</span>' % st['running_label']['text'], self.chip(), 'the page and the answer spell it alike')
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting'}]})
        self.assertEqual(self.client.get('/api/status').json()['running_label']['text'], '1 bot running')
        self.assertIn("document.getElementById('nag')", web.ADMIN_ALERT_JS)          # the bell's poll puts the words in the chip

    def test_the_status_answer_scans_the_fleet_once(self):
        calls = []
        real = fleet.hosts
        fleet.hosts = lambda: (calls.append(1), real())[1]
        self.addCleanup(setattr, fleet, 'hosts', real)
        self.assertEqual(self.client.get('/api/status').status_code, 200)
        self.assertEqual(len(calls), 1)

    def test_a_running_bot_beside_a_starting_one_says_both(self):
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting'},
            {'handle': 'bob', 'harness': 'claude', 'status': 'stopped'}]})
        self.ask('bob')
        self.assertIn('<span id="nag">1 bot running, 1 starting</span>', self.chip())

    def test_a_bot_with_no_login_reads_waiting_for_a_login(self):
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'dot', 'harness': 'claude', 'status': 'waiting', 'health': 'logged out since 00:00'}]})
        self.assertIn('<span id="nag">1 bot waiting for a login</span>', self.chip())

    def test_zero_only_when_no_bot_is_wanted_and_all_running_reads_as_before(self):
        self.assertIn('<span id="nag">0 bots running</span>', self.chip())
        self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={'bots': [
            {'handle': 'ann', 'harness': 'claude', 'status': 'waiting'},
            {'handle': 'bob', 'harness': 'claude', 'status': 'running 7756'}]})
        self.assertIn('<span id="nag">2 bots running</span>', self.chip())

    def test_the_top_bar_has_tabs_not_a_manage_menu(self):
        # thread 9918, #644: Board and the board-wide pages as tabs; the current page is marked
        for path, current in (('/', '/'), ('/machines', '/machines'), ('/configuration', '/configuration'), ('/roles', '/roles'),
                              ('/skills', '/skills'), ('/workspaces', '/workspaces')):
            page = self.client.get(path).text
            self.assertNotIn('id="manage"', page, path)
            self.assertNotIn('id="navboard"', page, path)
            self.assertNotIn('<a href="/fleet" class="tab"', page, path)     # the bots are a tab of each workspace
            self.assertNotIn('<a href="/routines" class="tab"', page, path)    # so are the routines (#820)
            for href in ('/', '/workspaces', '/machines', '/configuration', '/roles', '/skills'):
                cur = ' aria-current="page"' if href == current else ''
                self.assertRegex(page, f'<a href="{href}" class="tab" title="[^"]*"{cur}>', (path, href))

    def test_the_old_fleet_page_is_now_one_page_per_subject(self):
        # #644: Machines, Configuration, Roles and Skills each show only their own panes; Fleet is not a tab any more
        panes = {'/machines': 'tab-machines tab-settings', '/configuration': 'tab-settings',
                 '/roles': 'tab-roles', '/skills': 'tab-skills'}
        for path, shown in panes.items():
            page = self.client.get(path).text
            self.assertIn(f'data-panes="{shown}"', page, path)
            self.assertNotIn('class="fleet-tabs"', page, path)
            self.assertNotIn('>Fleet</a>', page.split('</header>')[0], path)
        self.assertIn('<h1>Machines</h1>', self.client.get('/machines').text)
        self.assertNotIn('id="addbot"', self.client.get('/roles').text, 'adding a bot belongs to the bots page')

    def test_the_phone_menu_names_the_current_page_and_carries_the_theme(self):
        # #647: at 700px and under the tab row is one button with the page's name, opening a sheet
        for path, name in (('/', 'Board'), ('/machines', 'Machines'), ('/skills', 'Skills'), ('/workspaces', 'Workspaces')):
            page = self.client.get(path).text
            self.assertIn(f'<span class="short">{name}</span>', page, path)
            self.assertIn('id="themerow"', page, path)
        css = web.TOPNAV_RESPONSIVE_CSS
        for needle in ('.topnav .links.open{position:fixed', '.topnav .links.open::before', '#themebtn{display:none}', 'min-height:48px'):
            self.assertIn(needle, css)


if __name__ == '__main__':
    unittest.main()
