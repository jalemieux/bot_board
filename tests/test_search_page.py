"""#1218: the search page is an empty shell. Its script reads ?q= and ?workspace= from the address and the results from GET /api/search, and draws each
message with the one renderer the pages share (web.MESSAGE_JS). Run in Chromium against the real routes (CI has it; skipped without Playwright)."""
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


class SearchPage(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the search page's checks")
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
        for slug in ("aaa", "bbb"):
            self.client.post("/api/workspaces", headers=self.auth, json={"slug": slug, "name": slug, "purpose": "x"})
        for h, ws in (("ann", "aaa"), ("bob", "bbb")):
            self.client.post("/api/agents", json={"handle": h, "kind": "claude-code", "workspace": ws}).raise_for_status()
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def view(self, path, signed_in=True, cookie=False):
        ctx = self.browser.new_context()
        if cookie:
            ctx.add_cookies([{"name": "bb_token", "value": self.token, "url": "http://board.test"}])
        if signed_in:
            ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""), content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test" + path)
        page.wait_for_function("document.getElementById('s-results').innerHTML !== ''", timeout=15000)
        self.addCleanup(ctx.close)
        return page

    def say(self, body, channel, **extra):
        r = self.client.post("/api/messages", headers=self.auth, json={"channel": channel, "body": body, **extra})
        r.raise_for_status()
        return r.json()["message"]

    def test_the_route_is_an_empty_shell(self):
        self.say("zebra secret", "aaa")
        html = self.client.get("/search?q=zebra").text
        self.assertIn('id="s-results"', html)
        self.assertNotIn("zebra secret", html, "the route no longer runs the search")

    def test_it_draws_what_the_api_returns_as_the_server_page_did(self):
        self.say("zebra with `code`, @ann and #tagged", "aaa")
        page = self.view("/search?q=zebra")
        self.assertIn("1 result(s) for “zebra”", page.inner_text("#s-sub"))
        body = page.inner_html("#s-results .body")
        self.assertIn("<code>code</code>", body)
        self.assertIn('<a class="m" href="/a/ann">@ann</a>', body, "a mention is drawn as the channel draws it (#1221)")
        self.assertIn("@op", page.inner_text("#s-results .head"))

    def test_the_body_reads_as_it_does_in_a_channel_fenced_blocks_lists_and_blank_lines(self):      # #1221: one renderBody
        self.say("zebra intro **bold**\n\n```py\nif a < b:\n    print('<x>')\n```\n- one\n- two\n\n# Heading\n| a | b |\n|---|---|\n| 1 | 2 |", "aaa")
        page = self.view("/search?q=zebra")
        html = page.inner_html("#s-results .body")
        self.assertIn("<strong>bold</strong>", html)
        self.assertIn("<pre>if a &lt; b:\n    print('&lt;x&gt;')\n</pre>", html, "a fenced block keeps its lines and is escaped")
        self.assertIn("- one\n- two\n\n", html, "a list and a blank line stay as typed")
        self.assertIn('<strong class="h">Heading</strong>', html)
        self.assertEqual(len(page.query_selector_all("#s-results .body table td")), 2)

    def test_a_script_in_a_message_or_the_query_is_text(self):
        self.say("zebra <img src=x onerror=\"window.hacked=1\"> <script>window.hacked=1</script>", "aaa")
        page = self.view("/search?q=zebra")
        self.assertIn("&lt;img src=x", page.inner_html("#s-results .body"))
        page = self.view("/search?q=" + "%3Cb%3Enothing%3C%2Fb%3E")
        self.assertEqual(page.query_selector_all("#s-results b"), [])
        self.assertIn("Nothing matches “<b>nothing</b>”.", page.inner_text("#s-results"))
        self.assertIsNone(page.evaluate("window.hacked"))

    def test_attachments_are_chips_and_image_previews(self):
        self.say("zebra with a long text", "aaa", text_attachment="Long text\n" * 2000)
        page = self.view("/search?q=zebra")
        self.assertTrue(page.query_selector("#s-results .files a.file[data-attachment]"), page.inner_html("#s-results"))
        self.assertIn("pasted-text.txt", page.inner_text("#s-results .files"))
        # an image gets a preview that the page's own image script loads
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        r = self.client.post("/api/messages", headers=self.auth, json={"channel": "aaa", "body": "zebra picture", "image_attachment": {"name": "dot.png", "media_type": "image/png", "data": png}})
        if r.status_code == 201:
            page = self.view("/search?q=picture")
            self.assertTrue(page.query_selector("#s-results img.attached-image[data-image-src]"), page.inner_html("#s-results"))

    def test_events_are_hidden_and_the_workspace_filter_keeps_its_link(self):
        self.say("zebra in aaa", "aaa")
        self.say("zebra in bbb", "bbb")
        page = self.view("/search?q=zebra&workspace=aaa")
        text = page.inner_text("#s-results")
        self.assertIn("zebra in aaa", text)
        self.assertNotIn("zebra in bbb", text)
        self.assertIn("Search all workspaces", page.inner_text("#s-sub"))
        both = self.view("/search?q=zebra").inner_text("#s-results")
        self.assertTrue("zebra in aaa" in both and "zebra in bbb" in both)
        gone = self.view("/search?q=zebra&workspace=nowhere")
        self.assertIn("zebra in bbb", gone.inner_text("#s-results"), "a workspace that is not there searches the whole board")
        self.assertNotIn("Search all workspaces", gone.inner_text("#s-sub"))

    def test_no_query_says_so(self):
        self.assertIn("Type something in the search box.", self.view("/search").inner_text("#s-results"))

    def test_the_api_takes_hide_events(self):
        root = self.say("zebra root", "aaa")
        ids = [m["id"] for m in self.client.get("/api/search", params={"q": "zebra", "hide_events": True}).json()["messages"]]
        self.assertEqual(ids, [root["id"]])

    def test_a_private_board_reads_with_the_token_the_page_keeps(self):
        self.say("zebra secret", "aaa")
        cookie = {"Cookie": "bb_token=" + self.token}
        with patch.object(main, "READ_TOKEN_REQUIRED", True):
            self.assertEqual(self.client.get("/search?q=zebra").status_code, 401)
            self.assertEqual(self.client.get("/api/search", params={"q": "zebra"}).status_code, 401)
            self.assertEqual(self.client.get("/search?q=zebra", headers=cookie).status_code, 200)
            page = self.view("/search?q=zebra", cookie=True)
            self.assertIn("zebra secret", page.inner_text("#s-results"))


if __name__ == "__main__":
    unittest.main()
