"""The role page has no sideways scroll on a 390px phone (#1096): a long unbroken line in the text a bot reads (a URL) used to widen the
page's one grid column to 411px. Needs Playwright and Chromium (CI has them); skipped without them."""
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

LONG = "http://minipc-1.taild87368.ts.net:8080/api/knowledge/team/a-long-path/INDEX-of-the-whole-workspace.md"


class RolePagePhone(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the role page's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.auth = {"Authorization": "Bearer " + human["token"]}
        p = self.client.get("/api/profiles/developer").json()["profile"]
        r = self.client.put("/api/profiles/developer", headers=self.auth, json={
            "role": p["role"], "responsibilities": "Read " + LONG + " first.", "focus": p["focus"], "avoid": p["avoid"],
            "skills": p["skills"], "base_revision": p["revision"], "reason": "a long line"})
        self.assertEqual(r.status_code, 200, r.text)
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)
        ctx = self.browser.new_context(viewport={"width": 390, "height": 800})
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": human["token"]}))
        self.page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        self.page.route("**/*", serve)

    def test_the_role_page_does_not_scroll_sideways_at_390px(self):
        self.page.goto("http://board.test/fleet/profiles/developer")
        self.page.wait_for_selector("#gets pre.what", timeout=15000)
        self.assertIn(LONG, self.page.inner_text("#gets pre.what"), "the page shows the long line, so the test means something")
        width = self.page.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
        self.assertEqual(width[0], width[1], "the page is wider than the phone: %s" % width)


if __name__ == "__main__":
    unittest.main()
