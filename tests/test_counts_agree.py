"""#1182: the Team tab, the header chip and the Machines page count the bots the same way. A bot is running when it would take a message now
(fleet.bot_state's can_work); one whose launcher is up but cannot work is named by why, and a failed last run is in the row's words,
not only in the drawer. Chromium for the pages (skipped without Playwright). Run with python -m unittest discover -s tests."""
import os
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
from app import db, fleet, main, web            # noqa: E402
import bare_board                                # noqa: E402


class Words(unittest.TestCase):
    def test_a_failed_last_run_is_in_the_words_not_only_the_reason(self):
        st = fleet.bot_state({"status": "waiting", "health": "last run failed (exit 1) at 10:00"})
        self.assertEqual((st["state"], st["can_work"]), ("failing", True))
        self.assertEqual(st["words"], "waiting for work, last run failed")
        self.assertEqual(fleet.bot_state({"status": "running game", "health": "last run failed (exit 1)"})["words"], "working on game, last run failed")
        self.assertEqual(fleet.bot_state({"status": "waiting"})["words"], "waiting for work")


class Pages(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the page checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.token = human["token"]
        self.auth = {"Authorization": "Bearer " + self.token}
        self.client.post("/api/workspaces", headers=self.auth, json={"slug": "aaa", "name": "aaa", "purpose": "x"})
        for h in ("ann", "bea", "cy", "dot"):
            self.client.post("/api/agents", json={"handle": h, "kind": "claude-code", "workspace": "aaa"}).raise_for_status()
        k = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        rows = [("ann", "waiting", "logged out of claude since 10:00: run claude and /login"), ("bea", "waiting", ""),
                ("cy", "waiting", "last run failed (exit 1) at 10:00"), ("dot", "stopped", "")]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + k}, json={"bots": [
            {"handle": h, "harness": "claude", "status": st, "serves": "/pool", "pool": True, "health": hl} for h, st, hl in rows]}).raise_for_status()
        with db._write_lock, db.conn() as c:
            for h, st, hl in rows:
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, workspace) VALUES (?, 'box', 'claude', ?, 'op', ?, 'aaa')",
                          (h, int(st != "stopped"), db.now()))
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def page(self, path, wait):
        ctx = self.browser.new_context(viewport={"width": 1100, "height": 900})
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test" + path)
        page.wait_for_selector(wait, timeout=15000)
        return page

    def test_the_three_places_say_the_same_and_the_rows_say_what_failed(self):
        team = self.page("/workspaces/aaa#team", "table.bots")
        heads = [x.inner_text() for x in team.query_selector_all(".rolehead .status")]
        self.assertIn("2 running, 1 waiting for a login, 1 stopped", heads)
        rows = {tr.query_selector("a.mono").inner_text(): tr.inner_text() for tr in team.query_selector_all("table.bots tr:has(a.mono)")}
        self.assertIn("needs a login", rows["@ann"])
        self.assertIn("waiting for work, last run failed", rows["@cy"])
        self.assertNotIn("failed", rows["@bea"])
        chip = self.client.get("/api/status").json()
        self.assertIn("2 bots running, 1 waiting for a login", str(chip))
        machines = self.page("/machines", "#fleet-machines table.machines tr[id^=box-]")
        self.assertIn("2 running, 1 waiting for a login", machines.inner_text("#fleet-machines"))


if __name__ == "__main__":
    unittest.main()
