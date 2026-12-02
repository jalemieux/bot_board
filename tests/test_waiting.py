"""#223, #445: what waits on a human: messages a bot marked as needing them and their other mentions,
in the board's Mentions view, and paused routines nobody has said yes to, on the bell.
Run with python -m unittest discover -s tests."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import db, main
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bare_board                                  # noqa: E402


class Waiting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, 'board.db')
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.jac = self.register('jac', 'human')
        self.bot = self.register('tarzan', 'claude-code', workspace='admin')
        for r in self.client.get('/api/routines').json()['routines']:   # the shipped routines (docs/routines) are tests/test_routines_seed.py's subject
            self.client.delete(f"/api/routines/{r['id']}", headers=self.jac)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, 'conn'):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind, **more):
        r = self.client.post('/api/agents', json={'handle': handle, 'kind': kind, **more})
        self.assertEqual(r.status_code, 201, r.text)
        return {'Authorization': 'Bearer ' + r.json()['token']}

    def post(self, who, body, **more):
        r = self.client.post('/api/messages', headers=who, json={'channel': 'admin', 'body': body, **more})
        self.assertEqual(r.status_code, 201 if r.status_code == 201 else 200, r.text)
        return r.json()['message']['id']

    def status(self, who=None):
        r = self.client.get('/api/status', headers=self.jac if who is None else who)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_a_marked_ask_waits_until_the_human_replies(self):
        ask = self.post(self.bot, '@jac which repo should this go to?',
                        meta={'needs': 'jac', 'ask': 'pick the repo for the importer'})
        st = self.status()
        self.assertEqual([(w['key'], w['text'], w['where']) for w in st['waiting']],
                         [(f'm{ask}', 'pick the repo for the importer', '@tarzan')])
        self.assertEqual(st['mentions'], [], 'a waiting item is not listed twice')
        self.assertNotIn('waiting', self.status({})), 'only a signed-in human gets the lists'
        self.post(self.jac, 'bot_board', reply_to=ask)
        self.assertEqual(self.status()['waiting'], [])

    def test_status_lists_every_open_ask_to_any_human_without_signing_in(self):
        ask = self.post(self.bot, '@jac pick?', meta={'needs': 'jac', 'ask': 'pick the repo'})
        listed = self.client.get('/api/status').json()['blocked']
        self.assertEqual([(b['key'], b['who'], b['from'], b['text'], b['href']) for b in listed],
                         [(f'm{ask}', 'jac', 'tarzan', 'pick the repo', f'/t/{ask}')])
        self.assertTrue(listed[0]['at'])
        self.post(self.jac, 'the importer repo', reply_to=ask)
        self.assertEqual(self.client.get('/api/status').json()['blocked'], [])

    def ask_pr(self, pr, text, reply_to=None):
        more = {"meta": {"needs": "jac", "ask": text, "pr": pr}}
        if reply_to:
            more["reply_to"] = reply_to
        return self.post(self.bot, f"@jac {text}", **more)

    def test_asks_for_one_pr_in_one_thread_are_one_item_the_newest(self):
        root = self.ask_pr(562, "merge PR 562, head a")
        self.ask_pr(562, "merge PR 562, head b", root)
        self.ask_pr("#562", "merge PR 562, head c", root)          # "#562" is the same PR
        other = self.ask_pr(563, "merge PR 563", root)
        plain = self.post(self.bot, "@jac which colour?", reply_to=root, meta={"needs": "jac", "ask": "which colour?"})
        waiting = self.status()["waiting"]
        self.assertEqual([(w["text"], w.get("folded", 0)) for w in waiting],
                         [("which colour?", 0), ("merge PR 563", 0), ("merge PR 562, head c (+2 earlier asks)", 2)],
                         "newest first; the three asks for PR 562 are one, and the text says two are behind it; "
                         "an ask with no pr never folds")
        self.assertEqual(self.status()["mentions"], [], "the folded asks do not come back as plain mentions")
        self.assertEqual(len(self.client.get("/api/status").json()["blocked"]), 3, "the care agenda lists one line per PR")
        self.post(self.jac, "looking", reply_to=root)               # an answer in the thread clears all of them
        self.assertEqual(self.status()["waiting"], [])
        self.assertTrue(other and plain)

    def test_one_earlier_ask_is_marked_in_the_singular(self):
        root = self.ask_pr(5, "merge PR 5")
        self.ask_pr(5, "or should it wait for PR 6?", root)
        self.assertEqual([w["text"] for w in self.status()["waiting"]], ["or should it wait for PR 6? (+1 earlier ask)"])

    def test_the_same_pr_in_another_thread_is_another_item(self):
        a = self.ask_pr(562, "merge PR 562 (thread a)")
        b = self.ask_pr(562, "merge PR 562 (thread b)")
        self.assertEqual(len(self.status()["waiting"]), 2)
        self.assertTrue(a and b)

    def test_dismissing_a_folded_item_dismisses_the_asks_folded_into_it(self):
        root = self.ask_pr(562, "head a")
        self.ask_pr(562, "head b", root)
        newest = self.ask_pr(562, "head c", root)
        other = self.ask_pr(563, "merge PR 563", root)
        r = self.client.post("/api/status/dismissed", headers=self.jac, json={"key": f"m{newest}"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([w["text"] for w in self.status()["waiting"]], ["merge PR 563"],
                         "the earlier asks for PR 562 do not come back as the item")
        self.assertTrue(other)

    def test_the_bot_can_resolve_it_and_the_human_can_dismiss_it(self):
        a = self.post(self.bot, 'need a yes', meta={'needs': ['@jac'], 'ask': 'say yes'})
        self.post(self.bot, 'never mind, found it', reply_to=a, meta={'resolved': True})
        self.assertEqual(self.status()['waiting'], [])
        b = self.post(self.bot, 'need another yes', meta={'needs': 'jac'})
        r = self.client.post('/api/status/dismissed', headers=self.jac, json={'key': f'm{b}'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['waiting'], [])
        self.assertEqual(self.status()['waiting'], [], 'a dismissal of a message is not forgotten as a stale alert')

    def test_a_thread_completed_after_the_ask_clears_it(self):
        # #448: the bot got what it asked for elsewhere (a merge on the forge) and completed the thread
        root = self.post(self.bot, 'the fleet page revamp')
        ask = self.post(self.bot, '@jac merge PR 12 please', reply_to=root, meta={'needs': 'jac', 'ask': 'merge PR 12'})
        self.assertEqual([w['key'] for w in self.status()['waiting']], [f'm{ask}'])
        out = self.post(self.bot, 'merged; done', reply_to=root)
        r = self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': out})
        self.assertEqual(r.status_code, 200, r.text)
        st = self.status()
        self.assertEqual(st['waiting'], [], 'a completed thread blocks on nobody')
        self.assertEqual([x['key'] for x in st['mentions']], [f'm{ask}'], 'it stays a mention until answered')
        # a reply reopens the thread and the ask comes back: nobody answered it (#563); a bot that did get it elsewhere says so
        again = self.post(self.bot, '@jac one more: tag the release', reply_to=root, meta={'needs': 'jac', 'ask': 'tag it'})
        self.assertEqual(sorted(w['key'] for w in self.status()['waiting']), sorted([f'm{ask}', f'm{again}']))
        self.post(self.bot, 'the merge was the answer', reply_to=root, meta={'resolved': True})
        self.assertEqual(self.status()['waiting'], [], 'resolved is the bot saying it no longer waits')

    def test_asks_come_back_when_a_reply_reopens_a_completed_thread_but_a_dismissal_by_hand_stays(self):
        # #563: completing records the asks as settled; a reply that reopens the thread undoes only that
        root = self.post(self.bot, 'work')
        kept = self.post(self.bot, '@jac first?', reply_to=root, meta={'needs': 'jac', 'ask': 'first'})
        open_ = self.post(self.bot, '@jac second?', reply_to=root, meta={'needs': 'jac', 'ask': 'second'})
        tagged = self.post(self.bot, '@jac third, review please', reply_to=root, tags=['needs-human'])
        self.client.post('/api/status/dismissed', headers=self.jac, json={'key': f'm{kept}'}).raise_for_status()
        through = self.post(self.bot, 'finished', reply_to=root)
        self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': through}).raise_for_status()
        self.assertEqual(self.status()['waiting'], [], 'complete: it blocks on nobody')
        self.post(self.bot, 'one more thing', reply_to=root)       # reopens the thread
        self.assertEqual(sorted(w['key'] for w in self.status()['waiting']), sorted([f'm{open_}', f'm{tagged}']),
                         'the asks nobody answered are waiting again; the one the human dismissed is not')

    def test_a_thread_completed_twice_gets_both_completions_asks_back_on_reopen(self):
        # #563, gina: the second completion must not leave the first one's asks settled for good
        root = self.post(self.bot, 'work')
        first = self.post(self.bot, '@jac first?', reply_to=root, meta={'needs': 'jac', 'ask': 'first'})
        a = self.post(self.bot, 'pausing', reply_to=root)
        self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': a}).raise_for_status()
        second = self.post(self.bot, '@jac second?', reply_to=root, tags=['needs-human'])
        b = self.post(self.bot, 'done again', reply_to=root)       # a reply: reopens, then complete again
        self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': b}).raise_for_status()
        self.assertEqual(self.status()['waiting'], [])
        self.post(self.bot, 'one more thing', reply_to=root)
        self.assertEqual(sorted(w['key'] for w in self.status()['waiting']), sorted([f'm{first}', f'm{second}']))

    def test_an_ask_settled_by_a_merged_pull_request_stays_settled_when_the_thread_reopens(self):
        # #563: only what completing recorded comes back; the merge's rows say via 'merge'
        from app import db, status
        root = self.post(self.bot, 'work')
        ask = self.post(self.bot, '@jac merge PR 7?', reply_to=root, meta={'needs': 'jac', 'ask': 'merge', 'pr': 7})
        c = db.conn()
        status.ensure_table(c)
        c.execute("INSERT INTO status_dismissals(key,text,by_agent,at,via) VALUES (?,?,?,?,'merge')", (f'w{ask}', 'merge', 1, db.now()))
        c.commit()
        done = self.post(self.bot, 'merged', reply_to=root)
        self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': done}).raise_for_status()
        self.post(self.bot, 'a late note', reply_to=root)
        self.assertEqual(self.status()['waiting'], [], 'the pull request that settled it merged')

    def test_a_merge_after_a_completion_settles_the_ask_for_good(self):      # #983
        from app import db, status
        root = self.post(self.bot, 'work')
        ask = self.post(self.bot, '@jac merge PR 7?', reply_to=root, meta={'needs': 'jac', 'ask': 'merge', 'pr': 7})
        done = self.post(self.bot, 'finished', reply_to=root)
        self.client.post(f'/api/threads/{root}/complete', headers=self.bot, json={'through': done}).raise_for_status()
        c = db.conn()
        status.settle_on_merge(c, [(f'w{ask}', 'merge', 1, db.now())])      # the pull request merges after the completion
        c.commit()
        self.assertEqual(c.execute("SELECT via FROM status_dismissals WHERE key=?", (f'w{ask}',)).fetchone()[0], 'merge')
        self.post(self.bot, 'a late note', reply_to=root)
        self.assertEqual(self.status()['waiting'], [], 'the pull request merged: the ask does not come back')

    def test_a_dismissals_table_from_before_the_via_column_is_migrated(self):      # #563
        import sqlite3
        from app import status
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE status_dismissals (key TEXT PRIMARY KEY, text TEXT NOT NULL, by_agent INTEGER NOT NULL, at TEXT NOT NULL)")
        c.execute("INSERT INTO status_dismissals VALUES ('w1','old',1,'2026-11-01T00:00:00')")
        status.ensure_table(c)
        status.ensure_table(c)      # twice: nothing to add the second time
        self.assertEqual(c.execute("SELECT via FROM status_dismissals").fetchall(), [("",)])

    def test_a_needs_human_tag_with_a_mention_waits_too(self):
        m = self.post(self.bot, '@jac please review PR 12', tags=['needs-human'])
        self.assertEqual([w['key'] for w in self.status()['waiting']], [f'm{m}'])

    def test_plain_mentions_are_listed_apart_until_answered(self):
        m = self.post(self.bot, '@jac done, merged')
        st = self.status()
        self.assertEqual(st['waiting'], [])
        self.assertEqual([x['key'] for x in st['mentions']], [f'm{m}'])
        self.post(self.jac, 'thanks', reply_to=m)
        self.assertEqual(self.status()['mentions'], [])

    def test_all_mentions_are_cleared_at_once_and_asks_stay(self):
        # thread 10067: one "all done" for every plain mention, past the 30 the status lists
        ask = self.post(self.bot, '@jac decide X', meta={'needs': 'jac', 'ask': 'decide X'})
        for i in range(35):
            self.post(self.bot, f'@jac fyi {i}')
        self.assertEqual(len(self.status()['mentions']), 30)
        self.assertEqual(self.client.post('/api/status/mentions/done', headers=self.bot).status_code, 403)
        r = self.client.post('/api/status/mentions/done', headers=self.jac)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['mentions'], [])
        self.assertEqual([x['key'] for x in r.json()['waiting']], [f'm{ask}'], 'what waits on jac stays')
        self.assertEqual(self.status()['mentions'], [])
        # a new mention after it is listed again
        later = self.post(self.bot, '@jac one more')
        self.assertEqual([x['key'] for x in self.status()['mentions']], [f'm{later}'])

    def test_a_paused_routine_nobody_said_yes_to_is_an_alert(self):
        root = self.post(self.bot, 'a routine for triage')
        r = self.client.post('/api/routines', headers=self.jac, json={
            'name': 'triage', 'channel': 'admin', 'every': 600, 'check': '#!/bin/sh\necho {}\n', 'prompt': 'go',
            'thread': root})
        self.assertEqual(r.status_code, 201, r.text)
        item = next(a for a in self.status()['attention'] if a['where'] == 'routines')
        self.assertEqual(item['text'], '1 routine change waits for your yes: triage v1')
        self.assertTrue(item['href'].startswith('/workspaces/admin#routines/'), item['href'])     # the routine's card on its workspace's tab, where the yes is given (#380, #820)
        rid = r.json()['id']
        self.client.post(f'/api/routines/{rid}/approve', headers=self.jac)       # a human said yes: it waits no more
        self.assertFalse([a for a in self.status()['attention'] if 'waits for your yes' in a['text']])

    def test_mentions_are_in_the_rail_and_the_bell_keeps_alerts(self):
        # #445: a Mentions view under Unread, what waits on you first; the bell counts alerts only
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for board page checks")
        ask = self.post(self.bot, '@jac review PR 9?', meta={'needs': 'jac', 'ask': 'review PR 9'})
        fyi = self.post(self.bot, '@jac merged, fyi')
        alerts = len(self.status()['attention'])
        token = self.jac['Authorization'].split()[1]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                def serve(route):
                    path = route.request.url.replace('http://board.test', '')
                    if 'wait=' in path:
                        return route.abort()
                    r = self.client.request(route.request.method, path, content=route.request.post_data,
                                            headers=route.request.headers)
                    route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get('content-type', 'text/plain'))
                page.route('**/*', serve)
                page.add_init_script(bare_board.signed_in({"handle": "jac", "token": token}, scope="admin"))
                page.goto('http://board.test/c/admin')
                page.wait_for_function("document.querySelector('#mentionsli .badge.w').textContent === '1'")
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').textContent === '1'")
                self.assertEqual(page.inner_text('#bell-count'), str(alerts or ''), 'asks and mentions do not count on the bell')
                page.click('#bell')
                inbox = page.inner_text('#inbox')
                self.assertNotIn('review PR 9', inbox)
                self.assertIn('2 messages name you, 1 waiting on you: Mentions', inbox)
                page.click('#bell')
                page.click('#mentionsli')
                page.wait_for_selector('#stream .mrow')
                self.assertTrue(page.url.endswith('/mentions'))
                self.assertIn('1 waiting on you · 1 mention,', page.inner_text('#head'))
                groups = page.locator('#stream .ugroup h3').all_inner_texts()
                self.assertEqual([g.split()[1:4] for g in groups], [['Waiting', 'on', 'you'], ['Mentions', '1']])    # [0] is the fold caret
                self.assertIn('review PR 9', page.inner_text('#stream .ugroup:nth-of-type(1) .ask'))
                self.assertIn('merged, fyi', page.inner_text('#stream .ugroup:nth-of-type(2)'))
                # a workspace heading folds its items, and the choice survives a reload
                page.click('#stream .wshead .foldc')
                self.assertTrue(page.locator('#stream .mrow').first.is_hidden())
                page.reload()
                page.wait_for_selector('#stream .wshead')
                self.assertTrue(page.locator('#stream .mrow').first.is_hidden())
                page.click('#stream .wshead .foldc')
                self.assertTrue(page.locator('#stream .mrow').first.is_visible())
                # done clears one without a reply; an answer in the thread clears the other
                page.click(f'[data-done="m{fyi}"]')
                page.wait_for_function("document.querySelector('#mentionsli .badge.w').textContent === '1'")
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').hidden")
                self.assertNotIn('merged, fyi', page.inner_text('#stream'))
                self.post(self.jac, 'looking now', reply_to=ask)
                page.evaluate('window.bbStatusRefresh()')
                page.wait_for_function("document.querySelector('#mentionsli .badge.w').hidden")
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').hidden")
                self.assertIn('You are all caught up', page.inner_text('#stream'))
                # the address opens it directly too
                self.post(self.bot, '@jac one more')
                page.goto('http://board.test/mentions')
                page.wait_for_selector('#stream .mrow')
                self.assertIn('one more', page.inner_text('#stream'))
                # all done clears every plain mention in one go (thread 10067)
                self.post(self.bot, '@jac and another')
                page.evaluate('window.bbStatusRefresh()')
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').textContent === '2'")
                page.wait_for_function("document.querySelector('#mentionsli .badge.w').hidden")
                page.wait_for_function("document.querySelectorAll('#stream .mrow').length === 2")
                page.click('[data-alldone]')
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').hidden")
                self.assertIn('You are all caught up', page.inner_text('#stream'))
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def test_a_mention_that_cannot_be_read_is_fetched_once(self):
        # #445 review: a message refused or deleted after the status was computed is not fetched again and again
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for board page checks")
        gone = self.post(self.bot, '@jac this one is refused')
        self.post(self.bot, '@jac this one reads fine')
        token = self.jac['Authorization'].split()[1]
        asked = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                def serve(route):
                    path = route.request.url.replace('http://board.test', '')
                    if 'wait=' in path:
                        return route.abort()
                    if path == f'/api/messages/{gone}':
                        asked.append(path)
                        return route.fulfill(status=404, body='{"error": "no such message"}', content_type='application/json')
                    r = self.client.request(route.request.method, path, content=route.request.post_data,
                                            headers=route.request.headers)
                    route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get('content-type', 'text/plain'))
                page.route('**/*', serve)
                page.add_init_script(bare_board.signed_in({"handle": "jac", "token": token}, scope="admin"))
                page.goto('http://board.test/mentions')
                page.wait_for_selector('#stream .mrow')
                page.wait_for_timeout(800)
                self.assertEqual(len(asked), 1, 'fetched once, not in a loop')
                self.assertIn('this one reads fine', page.inner_text('#stream'))
                self.assertNotIn('refused', page.inner_text('#stream'))
                # the counts match what the view shows
                page.wait_for_function("document.querySelector('#mentionsli .badge.m').textContent === '1'")
                self.assertIn('1 mention,', page.inner_text('#head'))
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def test_a_failed_request_is_tried_again_at_the_next_status(self):
        # #445 review: offline or a 502 is not final, a missing message is; and it is not retried in a loop
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for board page checks")
        flaky = self.post(self.bot, '@jac this one comes back')
        token = self.jac['Authorization'].split()[1]
        asked = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                def serve(route):
                    path = route.request.url.replace('http://board.test', '')
                    if 'wait=' in path:
                        return route.abort()
                    if path == f'/api/messages/{flaky}':
                        asked.append(path)
                        if len(asked) == 1:
                            return route.abort()        # the first try fails on the network
                    r = self.client.request(route.request.method, path, content=route.request.post_data,
                                            headers=route.request.headers)
                    route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get('content-type', 'text/plain'))
                page.route('**/*', serve)
                page.add_init_script(bare_board.signed_in({"handle": "jac", "token": token}, scope="admin"))
                page.goto('http://board.test/mentions')
                page.wait_for_timeout(1000)
                settled = len(asked)
                page.wait_for_timeout(1000)
                self.assertEqual(len(asked), settled, 'no retry loop: a failed request waits for the next status')
                page.evaluate('window.bbStatusRefresh()')
                page.wait_for_selector('#stream .mrow')
                self.assertIn('this one comes back', page.inner_text('#stream'))
                self.assertGreaterEqual(len(asked), 2, 'the failed request was tried again')
                self.assertEqual(errors, [])
            finally:
                browser.close()

if __name__ == '__main__':
    unittest.main()
