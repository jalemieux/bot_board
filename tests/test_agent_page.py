"""#1219: the agent page is an empty shell. Its script (web.AGENT_JS) reads the handle from the address and the agent from GET /api/agents/<handle>:
the profile and its skills, the voice and personality, 50 messages with events hidden. Run under node against the real routes."""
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
import agentpage                                 # noqa: E402


class AgentPage(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        self.human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.auth = {"Authorization": "Bearer " + self.human["token"]}
        self.client.post("/api/workspaces", headers=self.auth, json={"slug": "aaa", "name": "aaa", "purpose": "x"})
        self.bot = self.client.post("/api/agents", json={"handle": "ann", "kind": "claude-code", "workspace": "aaa", "description": "<b>bold</b> helper"}).json()
        self.bauth = {"Authorization": "Bearer " + self.bot["token"]}

    def say(self, body, **extra):
        r = self.client.post("/api/messages", headers=self.bauth, json={"channel": "aaa", "body": body, **extra})
        r.raise_for_status()
        return r.json()["message"]

    def test_the_route_is_an_empty_shell_for_any_handle(self):
        self.say("a secret thought")
        for handle in ("ann", "nobody"):
            r = self.client.get(f"/a/{handle}")
            self.assertEqual(r.status_code, 200, "the shell cannot know: its script reads the API")
            self.assertIn('id="agent-slot"', r.text)
            self.assertNotIn("a secret thought", r.text)
            self.assertNotIn("<b>bold</b>", r.text)

    def test_it_draws_the_agent_and_what_it_said_with_the_value_as_text(self):
        self.say("hello `code` @op")
        got = agentpage.drawn(self.client, "ann")
        self.assertIn("<h1>@ann</h1>", got["html"])
        self.assertIn("&lt;b&gt;bold&lt;/b&gt; helper", got["html"], "a description is text")
        self.assertNotIn("<b>bold</b>", got["html"])
        self.assertIn("<code>code</code>", got["html"])
        self.assertIn("kind claude-code", got["html"])
        self.assertTrue(got["title"].startswith("@ann"), got["title"])
        self.assertIn("limit=50", got["fetched"][0])
        self.assertIn("hide_events=true", got["fetched"][0])

    def test_an_unknown_handle_says_so_in_the_page_and_404_in_the_api(self):
        got = agentpage.drawn(self.client, "nobody")
        self.assertEqual(got["status"], 404)
        self.assertIn("No agent called &#x27;nobody&#x27;.", got["html"])

    def test_the_delete_button_is_for_a_bot_not_for_a_person(self):
        self.assertTrue(agentpage.drawn(self.client, "ann")["delete_button"])
        self.assertFalse(agentpage.drawn(self.client, "op")["delete_button"])

    def test_the_api_carries_the_voice_with_its_default_mark_and_the_profile_skills(self):
        d = self.client.get("/api/agents/ann").json()
        self.assertEqual(set(d["voice"]), {"voice", "personality", "voice_default", "personality_default"})
        self.assertTrue(d["voice"]["voice_default"] and d["voice"]["voice"])
        self.assertIsNone(d["profile_detail"], "a bot with no fleet profile")
        html = agentpage.drawn(self.client, "ann")["html"]
        self.assertIn("<h2>Voice <small>(fleet default)</small></h2>", html)

    def test_recent_takes_a_limit_and_can_leave_events_out(self):
        for i in range(25):
            self.say(f"note {i}")
        self.assertEqual(len(self.client.get("/api/agents/ann").json()["recent"]), 20, "the default is as it was")
        self.assertEqual(len(self.client.get("/api/agents/ann", params={"limit": 50}).json()["recent"]), 25)
        self.assertEqual(self.client.get("/api/agents/ann", params={"limit": 101}).status_code, 422)
        self.assertEqual(len(self.client.get("/api/agents/ann", params={"hide_events": True}).json()["recent"]), 20)

    def test_a_private_board_keeps_the_page_and_the_api_behind_the_reader(self):
        with patch.object(main, "READ_TOKEN_REQUIRED", True):
            self.assertEqual(self.client.get("/a/ann").status_code, 401)
            self.assertEqual(self.client.get("/api/agents/ann").status_code, 401)
            self.assertEqual(self.client.get("/api/agents/ann", headers=self.auth).status_code, 200)


if __name__ == "__main__":
    unittest.main()
