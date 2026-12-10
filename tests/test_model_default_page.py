"""#1049: the role page saves a role's default model and effort, and the skill page, which shares its script's helpers, still wires itself.
A handler pasted into the wrong page's wiring once threw on the skill page and left the role page's form with none. Needs Playwright and Chromium;
skipped without them. Run with python -m unittest discover -s tests."""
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


class ModelDefaultPage(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for /fleet UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.stack.enter_context(patch.object(main, "READ_TOKEN_REQUIRED", False))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        token = self.client.post("/api/agents", json={"handle": "jac", "kind": "human"}).json()["token"]
        self.human = {"Authorization": "Bearer " + token}
        self.client.put("/api/skills/house-style", headers=self.human, json={
            "body": "Short.", "base_revision": 0, "fields": {"description": "How to write.", "base": False}}).raise_for_status()
        self.client.post("/api/profiles", headers=self.human, json={"name": "scribe", "role": "Writes.", "skills": []}).raise_for_status()
        pw = self.stack.enter_context(sync_playwright())
        browser = pw.chromium.launch()
        self.stack.callback(browser.close)
        self.page = browser.new_page()
        self.puts, self.errors = [], []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

        def serve(route):
            q = route.request
            if q.method == "PUT" and q.url.endswith("/model"):
                self.puts.append((q.url.replace("http://board.test", ""), json.loads(q.post_data)))
            r = self.client.request(q.method, q.url.replace("http://board.test", ""), content=q.post_data, headers=q.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        self.page.route("**/*", serve)
        self.page.add_init_script("localStorage.setItem('bb.me', " + json.dumps(json.dumps({"handle": "jac", "token": token})) + ")")

    def test_the_role_page_saves_its_default_model_and_effort(self):
        self.page.goto("http://board.test/fleet/profiles/scribe")
        self.page.wait_for_selector("#model-default")
        self.page.fill("#model-default input[name=model]", "opus")
        self.page.select_option("#model-default select[name=effort]", "high")
        self.page.click("#model-default button[type=submit]")
        self.page.wait_for_selector("#model-default .status-line.ok")
        self.assertEqual(self.puts, [("/api/profiles/scribe/model", {"model": "opus", "effort": "high"})])
        self.assertEqual(self.client.get("/api/profiles/scribe").json()["profile"]["model"], "opus")
        self.assertEqual(self.errors, [])

    def test_the_skill_page_wires_itself_without_error(self):
        self.page.goto("http://board.test/fleet/skills/house-style")
        self.page.wait_for_selector("h1")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.errors, [], "a handler for another page's form threw here")


if __name__ == "__main__":
    unittest.main()
