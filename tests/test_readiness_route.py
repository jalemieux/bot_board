"""#1106: the scope of GET /api/pulls/readiness. Run with python -m unittest discover -s tests."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from app import forge, readiness, workspaces
from test_progress import Base


class Route(Base):
    def setUp(self):
        super().setUp()
        self.fred = self.register("fred", "claude-code", "sg")
        self.client.post("/api/workspaces", headers=self.human, json={"slug": "other", "name": "O", "purpose": "x"})
        self.olga = self.register("olga", "claude-code", "other")
        readiness.clear_cache()
        seen = self.seen = []

        def build(ws):
            seen.append(ws["slug"])
            return {"pulls": []}
        p = mock.patch.object(readiness, "build", build); p.start(); self.addCleanup(p.stop)

    def test_a_bot_reads_its_own_workspace_whatever_it_names(self):
        r = self.client.get("/api/pulls/readiness", headers=self.fred, params={"workspace": "other"})
        self.assertEqual((r.status_code, self.seen), (200, ["sg"]))

    def test_a_human_names_one(self):
        self.assertEqual(self.client.get("/api/pulls/readiness", headers=self.human).status_code, 422)
        self.assertEqual(self.client.get("/api/pulls/readiness", headers=self.human, params={"workspace": "other"}).status_code, 200)
        self.assertEqual(self.seen, ["other"])

    def test_no_repository_and_forge_down(self):
        for exc, code in ((ValueError("none"), 404), (forge.ForgeError("x"), 502)):
            with mock.patch.object(readiness, "build", side_effect=exc):
                self.assertEqual(self.client.get("/api/pulls/readiness", headers=self.fred).status_code, code)

    def test_needs_a_token(self):
        self.assertIn(self.client.get("/api/pulls/readiness").status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
