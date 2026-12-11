"""The Usage page (#1051): its words and tables as functions of the route's answer (run under node), and its wiring in a browser at 1100px
and 390px (Playwright and Chromium; skipped without them). Run with python -m unittest discover -s tests."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from fastapi.testclient import TestClient       # noqa: E402
from app import db, main, usage_web, web         # noqa: E402
import bare_board                                # noqa: E402


def counts(**kw):
    base = dict(runs=0, input=None, output=None, cache_read=None, cache_creation=None, reasoning=None, reported=False, last_at=None)
    return {**base, **kw}


BOT = {"by": "bot", "since": "2026-11-11", "truncated": False,
       "total": counts(runs=45, input=6100000, output=645000, cache_read=None, reported=True),
       "silent": [{"handle": "pia", "harness": "copilot", "runs": 40}, {"handle": "bjorn", "harness": "claude", "runs": 0}],
       "rows": [dict(counts(runs=5, input=900, output=40, reported=True, last_at="2026-12-10T10:00:00+00:00"), key="bert"),
                dict(counts(runs=40, last_at="2026-12-09T10:00:00+00:00"), key="pia")]}


def render(expression, answers=None):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    script = usage_web.USAGE_PURE_JS + "\nconst A = JSON.parse(require('fs').readFileSync(0, 'utf8'));\nprocess.stdout.write(" + expression + ");"
    out = subprocess.run(["node", "-e", script], input=json.dumps(answers or {"bot": BOT, "view": BOT}), capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout


class Words(unittest.TestCase):
    def test_the_sentence_names_who_reported_nothing_and_says_the_total_is_higher_only_when_one_ran(self):
        html = render("summaryHtml(A.bot, 30)")
        self.assertIn("<b>1 bot reported</b> 6.1M input and 645K output tokens in the last 30 days.", html)
        self.assertIn("2 bots reported no counts:</span> @pia (ran 40 times) and @bjorn (no run in 30 days). The real total is higher.", html)
        quiet = dict(BOT, silent=[{"handle": "bjorn", "harness": "claude", "runs": 0}])
        html = render("summaryHtml(A.bot, 30)", {"bot": quiet, "view": quiet})
        self.assertIn("1 bot reported no counts:</span> @bjorn (no run in 30 days).", html)
        self.assertNotIn("real total", html)

    def test_a_bot_that_ran_and_one_that_did_not_get_their_own_words_without_a_harness_name(self):
        table = render("tableHtml('bot', A, 30, Date.parse('2026-12-10T12:00:00Z'))")
        self.assertIn("Ran 40 times and reported no counts.", table)
        self.assertIn("No run in the last 30 days.", table)
        self.assertNotIn("copilot", table)
        self.assertIn("2 h ago", table)

    def test_a_count_nobody_reported_reads_not_reported_never_zero(self):
        table = render("tableHtml('bot', A, 30)")
        row = table[table.index("@bert"):table.index("</tr>", table.index("@bert"))]
        self.assertIn('<td>900</td>', row)
        self.assertIn('<td><span class="nr">not reported</span></td>', row, "cache read is null")
        self.assertNotIn(">0<", row)

    def test_nothing_reported_yet_is_one_sentence(self):
        empty = dict(BOT, total=counts(), rows=[], silent=[])
        self.assertIn("No launcher has reported usage yet.", render("usageHtml('bot', A, 30)", {"bot": empty, "view": empty}))

    def test_every_value_from_the_route_is_escaped(self):
        evil = dict(BOT, rows=[dict(BOT["rows"][0], key="<img src=x onerror=1>")], silent=[{"handle": "<b>x", "harness": "<i>", "runs": 0}])
        html = render("usageHtml('bot', A, 30)", {"bot": evil, "view": evil})
        self.assertNotIn("<img", html)
        self.assertNotIn("<b>x", html)
        self.assertIn("&lt;img src=x onerror=1&gt;", html)

    def test_by_day_draws_a_gap_for_a_day_with_no_row_and_a_model_without_a_name_is_its_own_row(self):
        day = {"by": "day", "since": "2026-12-08", "truncated": False, "total": BOT["total"], "silent": [],
               "rows": [dict(counts(runs=3, input=10, output=5, reported=True), key="2026-12-08"), dict(counts(runs=1, input=1, output=1, reported=True), key="2026-12-10")]}
        out = render("chartHtml(A.view, '2026-12-10') + '|' + tableHtml('day', A, 30)", {"bot": BOT, "view": day})
        self.assertEqual(out.count("<rect"), 2)
        self.assertIn("–", out)
        self.assertNotIn("no run reported", out, "the table lists only days with a row; the chart marks the gaps")
        self.assertEqual(out.count('<b class="k">2026-'), 2, "the two days with a row")
        self.assertIn("Output tokens a day, 2026-12-08 to today (UTC)", out)
        model = {"by": "model", "since": "x", "truncated": False, "total": BOT["total"], "silent": [],
                 "rows": [dict(counts(runs=40), key=None, harness="copilot")]}
        table = render("tableHtml('model', A, 30)", {"bot": BOT, "view": model})
        self.assertIn('<span class="nr">not reported</span><span class="sub2">copilot</span>', table)


class Wiring(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Usage page's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.client.post("/api/workspaces", headers={"Authorization": "Bearer " + human["token"]}, json={"slug": "sg", "name": "SG", "purpose": "x"})
        for handle, body in (("edie", {"model": "claude-sonnet-5-5", "input": 1200, "output": 300}), ("fred", {}), ("gus", None)):
            tok = self.client.post("/api/agents", json={"handle": handle, "kind": "claude-code", "workspace": "sg"}).json()["token"]
            if body is not None:
                r = self.client.post("/api/me/usage", headers={"Authorization": "Bearer " + tok}, json={"run_id": "r1", "harness": "claude", **body})
                self.assertEqual(r.status_code, 200, r.text)
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)
        self.human = human
        self.requests = []

    def page(self, width, token=True):
        ctx = self.browser.new_context(viewport={"width": width, "height": 900})
        if token:
            ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.human["token"]}))
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def serve(route):
            self.requests.append(route.request.url)
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        return page, errors

    def test_the_page_draws_the_three_cases_and_switches_grouping_and_period_at_1100px(self):
        page, errors = self.page(1100)
        page.goto("http://board.test/usage")
        page.wait_for_selector("#usage-root[data-drawn=bot]", timeout=15000)
        text = page.inner_text("#usage-body")
        self.assertIn("1 bot reported 1.2K input and 300 output tokens in the last 30 days.", text)
        self.assertIn("2 bots reported no counts", text)
        self.assertIn("@fred (ran 1 time) and @gus (no run in 30 days)", text)
        self.assertIn("Ran 1 time and reported no counts.", text)
        self.assertIn("No run in the last 30 days.", text)
        self.assertIn("Usage", page.inner_text("nav.links"), "the top bar has the page")
        page.click("button[data-by=day]")
        page.wait_for_selector("#usage-root[data-drawn=day]")
        self.assertIn("A day with no report is a dash, not a zero.", page.inner_text(".usage-page .chart .sub"))
        self.assertNotIn("has no bar", page.inner_text(".usage-page .chart .sub"), "one caption per width")
        page.click("button[data-by=model]")
        page.wait_for_selector("#usage-root[data-drawn=model]")
        self.assertIn("claude-sonnet-5-5", page.inner_text("#usage-body"))
        page.select_option("#usage-period", "7")
        page.wait_for_function("() => document.querySelector('#usage-period').value === '7' && !!document.querySelector('#usage-root[data-drawn=model]')")
        page.wait_for_timeout(300)
        self.assertTrue(any("by=model" in u and "since=" in u for u in self.requests), self.requests)
        self.assertEqual(errors, [])

    def test_at_390px_it_has_no_sideways_scroll_and_shows_cards(self):
        page, errors = self.page(390)
        page.goto("http://board.test/usage")
        page.wait_for_selector("#usage-root[data-drawn=bot]", timeout=15000)
        self.assertEqual(page.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")[0], 390)
        self.assertTrue(page.is_visible(".usage-page .cards"))
        self.assertFalse(page.is_visible(".usage-page table"))
        page.click("button[data-by=day]")
        page.wait_for_selector("#usage-root[data-drawn=day]")
        self.assertEqual(page.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")[0], 390)
        self.assertFalse(page.is_visible(".usage-page .chart text"), "the chart's labels would be about 5px: the range is a line of text instead")
        caption = page.inner_text(".usage-page .chart .sub")
        self.assertIn("to today (UTC)", caption)
        self.assertIn("A day with no report has no bar.", caption)
        self.assertNotIn("is a dash", caption, "one caption per width")
        self.assertEqual(errors, [])

    def test_a_reader_without_a_login_is_told_to_sign_in(self):
        page, errors = self.page(1100, token=False)
        page.goto("http://board.test/usage")
        page.wait_for_selector("#usage-root [role=alert]", timeout=15000)
        self.assertIn("Sign in as a human", page.inner_text("#usage-root"))


class Nav(unittest.TestCase):
    def test_usage_is_a_board_wide_link_after_skills(self):
        links = [h for h, _, _ in web.ADMIN_LINKS]
        self.assertEqual(links[-2:], ["/skills", "/usage"])


if __name__ == "__main__":
    unittest.main()
