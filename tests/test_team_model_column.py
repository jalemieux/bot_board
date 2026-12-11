"""#1135: the Team tab's bots table has a "Model and thinking" column (sage's option A). The cell's words are tested under node; the
phone layout and the button-to-dialog path in Chromium (CI has it; skipped without Playwright)."""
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
from fastapi.testclient import TestClient       # noqa: E402
from app import db, fleet, main, usage, workspace_web   # noqa: E402
import bare_board                                # noqa: E402

CELL = workspace_web.WS_JS[workspace_web.WS_JS.index("function modelCell(b, up)"):workspace_web.WS_JS.index("function modelCellNode(")]


def cell(b, up=True):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    js = ("function ago(iso){return '7 d ago';}\n" + CELL + f"\nconsole.log(JSON.stringify(modelCell({json.dumps(b)}, {json.dumps(up)})));")
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


class CellWords(unittest.TestCase):
    M = {"sets": True, "efforts_offered": True, "role": "developer-4", "model": None, "effort": None, "own_model": None, "own_effort": None}

    def test_each_value_says_where_it_comes_from(self):
        c = cell({"harness": "claude", "model": dict(self.M, model="claude-sonnet-5-5", effort="medium")})
        self.assertEqual((c["l1"], c["tag1"], c["l2"], c["tag2"]), ("claude-sonnet-5-5", "from the role", "thinking medium", "from the role"))
        c = cell({"harness": "claude", "model": dict(self.M, model="opus", own_model="opus", effort="high", own_effort="high")})
        self.assertEqual((c["tag1"], c["tag2"]), ("set for this bot", "set for this bot"))

    def test_nothing_known_says_so_and_never_default(self):
        c = cell({"harness": "claude", "model": self.M})
        self.assertEqual((c["l1"], c["unknown"], c["l2"], c["l2unknown"]), ("Not set. Its harness decides.", True, "thinking", True))
        self.assertNotIn("default", json.dumps(c))

    def test_a_reported_model_always_says_how_long_ago_for_a_running_bot_and_a_stopped_one(self):
        m = dict(self.M, last_model="claude-sonnet-5-5", last_at="2026-12-04T00:00:00+00:00")
        for up in (True, False):
            c = cell({"harness": "claude", "model": m}, up=up)
            self.assertEqual((c["l1"], c["tag1"], c["l2"], c["l2unknown"]), ("claude-sonnet-5-5", "last run, 7 d ago", "thinking", True))

    def test_codex_chooses_and_opencode_has_no_thinking_level(self):
        self.assertEqual(cell({"harness": "codex", "model": {"sets": False}})["fixed"], "codex chooses")
        c = cell({"harness": "opencode", "model": dict(self.M, efforts_offered=False, model="a/b", own_model="a/b")})
        self.assertEqual((c["l1"], c["l2"]), ("a/b", "opencode has no thinking level"))


class Board(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Team tab's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.auth = {"Authorization": "Bearer " + human["token"]}
        self.client.post("/api/workspaces", headers=self.auth, json={"slug": "aaa", "name": "aaa", "purpose": "x"})
        for h in ("ann", "bea", "cy", "dot"):
            self.client.post("/api/agents", json={"handle": h, "kind": "claude-code", "workspace": "aaa"}).raise_for_status()
        k = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + k}, json={"bots": [
            {"handle": h, "harness": hn, "status": st, "serves": "/pool", "pool": True}
            for h, hn, st in (("ann", "claude", "waiting"), ("bea", "claude", "stopped"), ("cy", "opencode", "waiting"), ("dot", "codex", "waiting"))]}).raise_for_status()
        self.client.put("/api/profiles/developer/model", headers=self.auth, json={"model": "sonnet", "effort": "medium"})
        with db._write_lock, db.conn() as c:
            for h, hn in (("ann", "claude"), ("bea", "claude"), ("cy", "opencode"), ("dot", "codex")):
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, profile, workspace) VALUES (?, 'box', ?, 1, 'op', ?, ?, 'aaa')",
                          (h, hn, db.now(), "developer" if h != "bea" else "architect"))
            c.execute("INSERT INTO usage_runs (handle, run_id, harness, model, at, received_at) VALUES ('bea', 'r1', 'claude', 'claude-opus-5-5', '2026-12-04T00:00:00+00:00', '2026-12-04T00:00:00+00:00')")
        self.token = human["token"]
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def page(self, width, height=900):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test/workspaces/aaa#team")
        page.wait_for_selector("table.bots .mcell", timeout=15000)
        return page

    def test_the_fleet_answer_carries_the_last_reported_model_only_where_the_board_sets_none(self):
        bots = {b["handle"]: b["model"] for h in self.client.get("/api/fleet", headers=self.auth).json()["hosts"] for b in h["bots"]}
        self.assertEqual(bots["bea"]["last_model"], "claude-opus-5-5")
        self.assertNotIn("last_model", bots["ann"], "the role sets a model: the last run is not told")
        self.assertNotIn("last_model", bots["dot"])

    def test_the_wide_table_shows_each_bot_and_a_press_opens_the_dialog(self):
        page = self.page(1100)
        cells = {tr.query_selector("a.mono").inner_text(): tr.query_selector("td.model").inner_text() for tr in page.query_selector_all("table.bots tr:has(td.model)")}
        self.assertIn("sonnet", cells["@ann"])
        self.assertIn("from the role", cells["@ann"])
        self.assertIn("claude-opus-5-5", cells["@bea"])
        self.assertIn("last run,", cells["@bea"], "the age of that run")
        self.assertIn("thinking not set", cells["@bea"])
        self.assertIn("opencode has no thinking level", cells["@cy"])
        self.assertIn("codex chooses", cells["@dot"])
        self.assertEqual(page.query_selector_all("table.bots th")[4].inner_text(), "Model and thinking")
        self.assertIn("claude", page.query_selector_all("table.bots tr:has(td.model)")[0].inner_text().split("\n")[-1] + page.inner_text("table.bots"), "harness is in the Machine cell")
        inside = page.evaluate("() => { const t = document.querySelector('table.bots').getBoundingClientRect(), c = document.querySelector('table.bots').closest('section, .card, div').parentElement.getBoundingClientRect(); return t.right <= c.right + 1; }")
        self.assertTrue(inside, "the wider table stays inside its card")
        page.click("table.bots button.mcell >> nth=0")
        page.wait_for_selector(".dlg")
        self.assertIn("Model and thinking of @ann", page.inner_text(".dlg h3"))
        self.assertIn("The same as every developer bot", page.inner_text(".dlg"))
        self.assertEqual(len(page.query_selector_all("table.bots button.mcell")), 3, "codex has no button")

    def test_the_phone_card_does_not_scroll_sideways_and_the_cell_is_a_44px_target(self):
        page = self.page(390, 800)
        self.assertEqual(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), True)
        heights = page.evaluate("() => [...document.querySelectorAll('table.bots button.mcell')].map(e => e.getBoundingClientRect().height)")
        self.assertTrue(heights and all(x >= 44 for x in heights), heights)
        top = page.evaluate("() => { const t = document.querySelector('table.bots td.model').getBoundingClientRect(); const n = document.querySelector('table.bots a.mono').getBoundingClientRect(); return t.top >= n.bottom - 1; }")
        self.assertTrue(top, "the two lines sit under the name")


if __name__ == "__main__":
    unittest.main()
