"""/machines and /configuration: the hash picks the pane and an older link lands where it points, a reload keeps it, and a folded list opens for a
link (#750; these checks were part of the bots page's tab test, which went with the page in #733). Needs Playwright and Chromium; skipped without
them. Run with python -m unittest discover -s tests."""
import json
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
from fastapi.testclient import TestClient       # noqa: E402
from app import db, main                         # noqa: E402


class MachinesPage(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for /machines UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.stack.enter_context(patch.object(main, "READ_TOKEN_REQUIRED", False))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        token = self.client.post("/api/agents", json={"handle": "jac", "kind": "human"}).json()["token"]
        keeper = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + keeper}, json={
            "load": 1, "cores": 4, "mem_total_mb": 1000, "mem_free_mb": 500, "bots": [
                {"handle": "ann", "harness": "claude", "status": "running in x", "serves": "/pool", "pool": True}]}).raise_for_status()
        pw = self.stack.enter_context(sync_playwright())
        browser = pw.chromium.launch()
        self.stack.callback(browser.close)
        self.page = browser.new_page()
        self.errors = []
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        self.page.route("**/*", serve)
        self.page.add_init_script("localStorage.setItem('bb.me', " + json.dumps(json.dumps({"handle": "jac", "token": token})) + ")")

    def panes(self):
        return self.page.eval_on_selector_all(".tab-pane.on", "ps => ps.map(p => p.id)")

    def test_the_hash_names_what_the_page_shows_and_a_reload_keeps_it(self):
        for link, target in (("", "#fleet-machines"), ("#box-box", "#box-box"), ("#fleet-machines", "#fleet-machines")):
            with self.subTest(link):
                self.page.goto("http://board.test/machines" + link)
                self.page.wait_for_selector("#box-box")
                self.page.reload()
                self.page.wait_for_selector("#box-box")
                self.assertIn("tab-machines", self.panes())
                self.assertTrue(self.page.is_visible(target))
        self.assertEqual(self.errors, [])

    def test_a_link_to_the_add_machine_panel_opens_it_on_its_page(self):
        self.page.goto("http://board.test/machines#fleet-add-machine")
        self.page.wait_for_selector("#box-box")
        self.page.reload()
        target = "#fleet-add-machine"
        self.assertIn("tab-settings", self.panes(), "the pane that holds it is shown")
        self.assertTrue(self.page.is_visible(target + " summary"))
        self.assertTrue(self.page.eval_on_selector(target, "d => d.open"), "a folded list opens for the link")
        self.assertEqual(self.errors, [])

    def test_an_older_link_to_the_settings_lands_on_the_page_that_has_them_now(self):
        # the Skills page still carries the settings pane, hidden; a link to something in it goes to Configuration (the secrets) or Machines
        for link, path in (("#secrets", "/configuration"), ("#fleet-add-machine", "/machines")):
            with self.subTest(link):
                self.page.goto("http://board.test/skills" + link)
                self.page.wait_for_url("**" + path + link)
                self.page.wait_for_selector(link)
                self.assertTrue(self.page.is_visible(link))
                self.assertEqual(self.errors, [])

if __name__ == "__main__":
    unittest.main()
