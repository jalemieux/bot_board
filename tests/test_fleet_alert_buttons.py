"""#918: the Machines page draws the alert list a human's GET /api/fleet carries, and its buttons send the right items. Needs Playwright
and Chromium (CI has them); skipped without them. Run with python -m unittest discover -s tests."""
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
sys.path.insert(0, str(ROOT / "tests"))
from fastapi.testclient import TestClient       # noqa: E402
from app import db, main                         # noqa: E402
import bare_board                                # noqa: E402


class FleetAlertButtons(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Machines page's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        keeper = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + keeper}, json={"bots": [
            {"handle": "limited", "harness": "claude", "status": "waiting", "serves": "/pool", "pool": True,
             "health": "out of claude usage: weekly limit; resets Monday"}]}).raise_for_status()
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)
        ctx = self.browser.new_context()
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": human["token"]}))
        self.page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        self.page.route("**/*", serve)
        self.page.goto("http://board.test/machines")

    def test_the_alert_is_drawn_and_its_stop_button_sends_the_bot_and_its_box(self):
        self.page.wait_for_selector("#fleet-attention .fleet-alert", timeout=15000)
        self.assertIn("claude usage limit reached", self.page.inner_text("#fleet-attention .fleet-alert h3"))
        items = json.loads(self.page.get_attribute("#fleet-attention button.redo", "data-items"))
        self.assertEqual(items, [{"handle": "limited", "host": "box", "run": 0}])
        self.assertIn("NEEDS YOU · 1", self.page.inner_text("#fleet-attention > summary").upper())


if __name__ == "__main__":
    unittest.main()
