"""#998: a person who may create a workspace finds the action: a "+ New workspace" row in the switcher, and a button on the list page that
opens the form under the heading with the slug field focused; `#new` opens it the same way; with no workspace yet it is open; a person who
may not is told in words. Needs Playwright and Chromium (CI has them); skipped without them."""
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


class NewWorkspace(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the workspace list's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        self.human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def page(self, signed_in=True, width=1100):
        ctx = self.browser.new_context(viewport={"width": width, "height": 800})
        if signed_in:
            ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.human["token"]}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        return page

    def test_the_button_opens_the_form_under_the_heading_with_the_slug_focused(self):
        self.client.post("/api/workspaces", headers={"Authorization": "Bearer " + self.human["token"]},
                         json={"slug": "game", "name": "Game", "purpose": "x"}).raise_for_status()
        page = self.page()
        page.goto("http://board.test/workspaces?all")
        page.wait_for_selector("button.newws")
        self.assertFalse(page.is_visible("#newws"), "shut until asked for")
        page.click("button.newws")
        self.assertTrue(page.is_visible("#newws"))
        self.assertEqual(page.evaluate("document.activeElement && document.activeElement.name"), "slug")
        self.assertLess(page.evaluate("document.querySelector('#newws').getBoundingClientRect().top"),
                        page.evaluate("document.querySelector('.cards').getBoundingClientRect().top"), "the form is above the list")

    def test_new_in_the_address_opens_it_the_same_way(self):
        self.client.post("/api/workspaces", headers={"Authorization": "Bearer " + self.human["token"]},
                         json={"slug": "game", "name": "Game", "purpose": "x"}).raise_for_status()
        page = self.page()
        page.goto("http://board.test/workspaces?all#new")
        page.wait_for_selector("#newws:not([hidden])")
        self.assertEqual(page.evaluate("document.activeElement && document.activeElement.name"), "slug")

    def test_with_no_workspace_the_form_is_open_and_says_what_it_makes(self):
        # a board always has its General and Admin workspaces, so the empty answer is given to the page, which is what it must handle
        page = self.page()
        empty = lambda route: route.fulfill(status=200, content_type="application/json", body='{"workspaces": [], "can_create": true, "has_more": false}')
        page.route("**/api/workspaces", empty)
        page.route("**/api/workspaces?*", empty)
        page.goto("http://board.test/workspaces?all")
        page.wait_for_selector("#newws:not([hidden])")
        self.assertIn("No workspace yet. Create the first one", page.inner_text("main, body"))

    def test_a_person_who_may_not_create_is_told_in_words(self):
        page = self.page(signed_in=False)
        page.goto("http://board.test/workspaces?all")
        page.wait_for_selector("#newws-why")
        self.assertIn("only a person signed in on the board page can create one", page.inner_text("#newws-why"))
        self.assertFalse(page.is_visible("button.newws"))

    def test_the_form_asks_where_the_repository_comes_from_and_says_what_pressing_the_button_does(self):      # #1018
        page = self.page()
        page.route("**/api/workspaces/repository/detect", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body='{"result": "github", "repository": "acme/site", "host": "github", "private": false, "pushed_at": "2026-12-01T10:00:00Z"}'))
        page.goto("http://board.test/workspaces?all#new")
        page.wait_for_selector("#newws:not([hidden])")
        page.fill("input[name=slug]", "acme-site")
        says = lambda: page.inner_text("#newws form > p[role=status]")
        self.assertEqual(says(), "Creates fleet/acme-site on this fleet\u2019s Forgejo, empty.")
        self.assertTrue(page.is_checked("input[name=repo_mode][value=create]"), "the default")
        page.check("input[name=repo_mode][value=none]")
        self.assertIn("No repository.", says())
        page.check("input[name=repo_mode][value=existing]")
        self.assertTrue(page.is_disabled("#newws button[type=submit]"), "an existing repository must be found first")
        self.assertEqual(page.evaluate("document.activeElement && document.activeElement.name"), "repo_text")
        page.fill("input[name=repo_text]", "acme/site")
        page.wait_for_selector("#newws .found.ok")
        self.assertFalse(page.is_disabled("#newws button[type=submit]"))
        self.assertEqual(says(), "Links acme/site on GitHub.")

    def test_the_new_button_is_44px_on_a_phone(self):
        self.client.post("/api/workspaces", headers={"Authorization": "Bearer " + self.human["token"]},
                         json={"slug": "game", "name": "Game", "purpose": "x"}).raise_for_status()
        page = self.page(width=390)
        page.goto("http://board.test/workspaces?all")
        page.wait_for_selector("button.newws")
        self.assertGreaterEqual(page.evaluate("document.querySelector('button.newws').getBoundingClientRect().height"), 44)
        page.click("button.newws")
        for sel in ("#newws input[name=slug]", "#newws input[name=name]", "#newws button[type=submit]"):
            self.assertGreaterEqual(page.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().height"), 44, sel)
        self.assertGreaterEqual(page.evaluate("document.querySelector('#newws label.rowopt').getBoundingClientRect().height"), 44, "the choice rows")
        self.assertGreaterEqual(page.evaluate("document.querySelector('#newws button[type=submit]').getBoundingClientRect().width"), 300, "the button is full width")
        self.assertGreaterEqual(float(page.evaluate("getComputedStyle(document.querySelector('#newws input[name=slug]')).fontSize").replace("px", "")), 16,
                                "16px or more, so a phone does not zoom on the focused slug field")


if __name__ == "__main__":
    unittest.main()
