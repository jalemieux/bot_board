"""#1027: the board page's top bar fits a phone: no sideways scroll at 390px, the workspace switcher cuts a long name and keeps the bell and the
page button in view. Needs Playwright and Chromium (CI has them); skipped without them."""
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
from app import db, main, web                    # noqa: E402
import bare_board                                # noqa: E402


class PhoneTopnav(unittest.TestCase):
    def test_the_phone_rules_come_after_the_base_rules(self):
        css = web.APP_CSS
        self.assertLess(css.index(".topnav{grid-column:1/-1;display:flex"), css.index("/* the top bar fits the phone"))
        self.assertIn(".topnav .wsw{flex:1 1 0;min-width:96px}", css)
        self.assertIn(".topnav #signinbtn{display:none}", css)
        self.assertIn('id="signrow"', web.app_page("b", "http://x", {}))

    def test_the_top_bar_does_not_overflow_at_390px(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the top bar's UI checks")
        with ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
            stack.enter_context(patch.object(db, "_local", threading.local()))
            client = stack.enter_context(TestClient(main.app))
            human = client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
            long_name = "a-workspace-with-a-very-long-name"
            client.post("/api/workspaces", headers={"Authorization": "Bearer " + human["token"]},
                        json={"slug": long_name, "name": long_name, "purpose": "x"}).raise_for_status()
            pw = stack.enter_context(sync_playwright())
            browser = pw.chromium.launch()
            stack.callback(browser.close)
            ctx = browser.new_context(viewport={"width": 390, "height": 800})
            ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": human["token"]}, scope=long_name))
            page = ctx.new_page()

            def serve(route):
                r = client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                   content=route.request.post_data, headers=route.request.headers)
                route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
            page.route("**/*", serve)
            page.goto("http://board.test/")
            page.wait_for_selector("#wsname:not(:empty)")
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390, "no sideways scroll")
            self.assertLessEqual(page.evaluate("document.querySelector('.topnav').scrollWidth"), page.evaluate("document.querySelector('.topnav').clientWidth") + 1)
            self.assertGreaterEqual(page.evaluate("document.querySelector('#wsbtn').getBoundingClientRect().width"), 96, "the switcher keeps a floor for the name")
            self.assertFalse(page.is_visible("#signinbtn"), "sign out is in the Board menu on a phone")
            page.click("#navmore")
            self.assertTrue(page.is_visible("#signrow"))
            for sel in ("#bell", "#navmore"):
                right = page.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().right")
                self.assertLessEqual(right, 390, f"{sel} is in view")


if __name__ == "__main__":
    unittest.main()
