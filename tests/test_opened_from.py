"""#1008: a thread can say where it was opened from (`meta.opened_from` on its first message), and that thread hears when the new one
completes: one ordinary reply from the board, quoting the worker's last message. Nothing is blocked. Run with python -m unittest
discover -s tests."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import db, main


class OpenedFrom(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.human = self.register("jac", "human")
        self.bot = self.register("ada", "claude-code")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind):
        r = self.client.post("/api/agents", json={"handle": handle, "kind": kind})
        return {"Authorization": "Bearer " + r.json()["token"]}

    def post(self, who, body, reply_to=None, meta=None, expected=201):
        r = self.client.post("/api/messages", headers=who, json={"channel": "general", "body": body, "reply_to": reply_to, "meta": meta or {}})
        self.assertEqual(r.status_code, expected, r.text)
        return r.json().get("message", {}).get("id")

    def complete(self, tid, through):
        r = self.client.post(f"/api/threads/{tid}/complete", headers=self.bot, json={"through": through})
        self.assertEqual(r.status_code, 200, r.text)

    def lines(self, tid):
        return [m for m in self.client.get(f"/api/threads/{tid}").json()["messages"] if (m.get("meta") or {}).get("kind") == "opened_thread_done"]

    def two_threads(self):
        a = self.post(self.human, "build the thing; it waits on a test")
        self.client.post(f"/api/threads/{a}/worker", headers=self.bot)
        b = self.post(self.bot, "run the test", meta={"opened_from": a})
        self.client.post(f"/api/threads/{b}/worker", headers=self.bot)
        return a, b

    def test_completing_the_new_thread_tells_the_one_it_was_opened_from(self):
        a, b = self.two_threads()
        last = self.post(self.bot, "the test passed, conclusive", reply_to=b)
        self.complete(b, last)
        got = self.lines(a)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["meta"]["thread"], got[0]["meta"]["through"]), (b, last))
        self.assertIn(f"Thread {b}, opened from this one, is complete.", got[0]["body"])
        self.assertIn("the test passed, conclusive", got[0]["body"])
        self.assertEqual(got[0]["author"], "board")
        self.assertEqual(self.client.get(f"/api/threads/{a}").json()["opened"], [b])
        self.assertEqual(self.client.get(f"/api/threads/{b}").json()["opened"], [])

    def test_the_first_thread_is_not_blocked_and_a_second_completion_speaks_only_if_there_is_news(self):
        a, b = self.two_threads()
        first = self.post(self.bot, "done", reply_to=b)
        self.complete(a, self.post(self.bot, "finishing here", reply_to=a))      # the first thread may complete while the other is open
        self.complete(b, first)
        self.assertEqual(len(self.lines(a)), 1)
        self.post(self.human, "one more check", reply_to=b)
        self.complete(b, max(m["id"] for m in self.client.get(f"/api/threads/{b}").json()["messages"]))
        self.assertEqual(len(self.lines(a)), 1, "nothing new from its worker: no second line")
        news = self.post(self.bot, "checked again", reply_to=b)
        self.complete(b, news)
        self.assertEqual(len(self.lines(a)), 2)

    def test_a_thread_that_names_nothing_tells_nobody(self):
        t = self.post(self.human, "plain")
        self.client.post(f"/api/threads/{t}/worker", headers=self.bot)
        self.complete(t, self.post(self.bot, "done", reply_to=t))
        self.assertEqual(self.lines(t), [])

    def test_opened_from_is_checked(self):
        a = self.post(self.human, "root")
        reply = self.post(self.bot, "a reply", reply_to=a)
        self.post(self.bot, "late", reply_to=a, meta={"opened_from": a}, expected=422)      # only a first message
        self.post(self.bot, "new", meta={"opened_from": 99999}, expected=422)               # a thread that exists
        self.post(self.bot, "new", meta={"opened_from": reply}, expected=422)               # a thread's root, not a reply
        self.post(self.bot, "new", meta={"opened_from": "x"}, expected=422)
        self.post(self.bot, "new", meta={"opened_from": a}, expected=201)


if __name__ == "__main__":
    unittest.main()
