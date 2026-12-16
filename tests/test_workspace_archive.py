"""#1151: archiving a workspace stops its bots (an archived workspace's page is read-only, so nobody could afterwards), and the Team tab has the
Stop all bots / Start all bots and Archive workspace buttons. Run with python -m unittest discover -s tests."""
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
from app import db, main, workspace_web          # noqa: E402
import bare_board                                # noqa: E402


class Archive(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        self.token = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()["token"]
        self.human = {"Authorization": "Bearer " + self.token}
        for slug in ("aaa", "bbb"):
            self.client.post("/api/workspaces", headers=self.human, json={"slug": slug, "name": slug, "purpose": "x"}).raise_for_status()
        keeper = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        bots = (("ann", "aaa", "waiting"), ("bea", "aaa", "stopped"), ("cy", "bbb", "waiting"), ("dee", "aaa", "stopped"))
        for h, ws, _ in bots:
            self.client.post("/api/agents", json={"handle": h, "kind": "claude-code", "workspace": ws}).raise_for_status()
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + keeper}, json={"bots": [
            {"handle": h, "harness": "claude", "status": st, "serves": "/pool", "pool": True} for h, _, st in bots]}).raise_for_status()
        with db._write_lock, db.conn() as c:
            for h, ws, _ in bots:
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, workspace) VALUES (?, 'box', 'claude', ?, 'op', ?, ?)", (h, 0 if h == "bea" else 1, db.now(), ws))

    def runs(self):
        return {r["handle"]: r["run"] for r in db.conn().execute("SELECT handle, run FROM fleet_bots")}

    def test_archiving_stops_the_workspaces_running_bots_and_only_those(self):
        r = self.client.patch("/api/workspaces/aaa", headers=self.human, json={"archived": True, "archive_confirm": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(sorted(r.json()["bots_stopped"]), ["ann", "dee"], "ann is up; dee was asked to run and has not started; bea is stopped; cy is of another workspace")
        self.assertEqual(r.json()["bots_not_stopped"], {})
        self.assertEqual(self.runs(), {"ann": 0, "bea": 0, "cy": 1, "dee": 0})
        self.assertTrue(r.json()["workspace"]["archived"])

    def test_the_count_in_the_dialog_is_the_count_of_up_bots_the_stop_covers(self):
        up = [b["handle"] for h in self.client.get("/api/fleet", headers=self.human).json()["hosts"] for b in h["bots"]
              if b.get("workspace") == "aaa" and b["state"]["up"]]
        r = self.client.patch("/api/workspaces/aaa", headers=self.human, json={"archived": True, "archive_confirm": True})
        self.assertTrue(set(up) <= set(r.json()["bots_stopped"]), (up, r.json()["bots_stopped"]))

    def test_the_first_message_of_a_new_team_uses_the_new_words(self):
        from app import fleet
        import inspect
        src = inspect.getsource(fleet)
        self.assertNotIn("Pause team", src)
        self.assertIn("Stop all bots on the Team page", src)

    def test_a_refused_archive_stops_nothing(self):
        r = self.client.patch("/api/workspaces/aaa", headers=self.human, json={"archived": True})       # no archive_confirm
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.runs(), {"ann": 1, "bea": 0, "cy": 1, "dee": 1})

    def test_a_rename_stops_nothing(self):
        r = self.client.patch("/api/workspaces/aaa", headers=self.human, json={"name": "A"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("bots_stopped", r.json())
        self.assertEqual(self.runs()["ann"], 1)

    def test_the_admin_workspace_is_never_archived(self):
        r = self.client.patch("/api/workspaces/admin", headers=self.human, json={"archived": True, "archive_confirm": True})
        self.assertEqual(r.status_code, 409)

    def test_the_page_has_the_new_words_and_the_archive_button_moved_to_the_team_tab(self):
        js = workspace_web.WS_JS
        for needle in ("'Stop all bots'", "'Start all bots'", "text: 'Archive workspace'", "bots_not_stopped"):
            self.assertIn(needle, js)
        for gone in ("'Pause team'", "'Resume team'"):
            self.assertNotIn(gone, js)
        settings = js[js.index("function settingsSection("):js.index("// Deleting (#473)")]
        self.assertNotIn("Archive", settings)


class Page(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Team tab's UI checks")
        a = Archive("test_a_rename_stops_nothing")
        a.setUp()
        self.addCleanup(a.doCleanups)
        self.a = a
        pw = a.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        a.stack.callback(self.browser.close)

    def page(self, width=1100, slug="aaa"):
        ctx = self.browser.new_context(viewport={"width": width, "height": 900})
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.a.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.a.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                      content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test/workspaces/%s#team" % slug)
        page.wait_for_selector("section.roles", timeout=15000)
        return page

    def test_stop_all_then_archive_from_the_team_tab(self):
        page = self.page()
        self.assertEqual(page.inner_text("section.roles h2 button:has-text('bots')"), "Stop all bots")
        page.click("button:has-text('Archive workspace')")
        page.wait_for_selector(".dlg")
        self.assertIn("1 bot that is not stopped", page.inner_text(".dlg"))
        page.click(".dlg-actions button:has-text('Archive workspace')")
        page.wait_for_selector(".badge.archived", timeout=15000)
        self.assertEqual(self.a.runs()["ann"], 0)

    def test_the_admin_workspace_has_no_archive_button(self):
        page = self.page(slug="admin")
        self.assertEqual(page.query_selector_all("button:has-text('Archive workspace')"), [])

    def test_the_buttons_fit_a_phone(self):
        page = self.page(390)
        self.assertTrue(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"))
        h = page.evaluate("() => [...document.querySelectorAll('button')].find(b => b.textContent === 'Archive workspace').getBoundingClientRect().height")
        self.assertGreaterEqual(h, 44)


if __name__ == "__main__":
    unittest.main()
