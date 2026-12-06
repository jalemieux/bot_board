"""#1008: a new thread may name the thread it was opened from. When it completes, the board posts one line in that
thread, so the worker there hears the outcome without anyone remembering to tell it.
Run with python -m unittest discover -s tests."""
import os
import subprocess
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


class OpenedFrom(unittest.TestCase):
    def setUp(self):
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
        for slug in ("proj", "other"):
            self.client.post("/api/workspaces", headers=self.human, json={"slug": slug, "name": slug, "purpose": "x"}).raise_for_status()
        self.eden = self.bot("eden", "proj")
        self.petra = self.bot("petra", "proj")
        self.stranger = self.bot("zed", "other")
        # the first thread: a discussion eden holds
        self.first = self.post(self.human, "which format?", channel="proj")
        self.claim(self.eden, self.first)
        # the thread opened from it: petra holds it
        self.second = self.post(self.eden, "test scene, open for a developer", channel="proj", opened_from=self.first)
        self.claim(self.petra, self.second)

    def bot(self, handle, workspace):
        r = self.client.post("/api/agents", json={"handle": handle, "kind": "claude-code", "workspace": workspace})
        return {"Authorization": "Bearer " + r.json()["token"]}

    def post(self, who, body, expect=201, **fields):
        r = self.client.post("/api/messages", headers=who, json={"body": body, **fields})
        self.assertEqual(r.status_code, expect, r.text)
        return r.json()["message"]["id"] if expect == 201 else r.json()

    def claim(self, who, tid):
        self.client.post(f"/api/threads/{tid}/worker", headers=who).raise_for_status()

    def complete(self, who, tid, through):
        r = self.client.post(f"/api/threads/{tid}/complete", headers=who, json={"through": through})
        self.assertEqual(r.status_code, 200, r.text)

    def lines(self, tid):
        ms = self.client.get(f"/api/threads/{tid}", headers=self.human).json()["messages"]
        return [m for m in ms if m["meta"].get("kind") == "thread_completed"]

    def inbox(self, who):
        return [m["id"] for m in self.client.get("/api/inbox", headers=who).json()["messages"]]

    def test_completing_the_thread_posts_one_line_where_it_was_opened_from(self):
        result = self.post(self.petra, "The scene is ready: awakening.html. @jac judged it good.", reply_to=self.second)
        self.complete(self.petra, self.second, result)
        (line,) = self.lines(self.first)
        self.assertEqual(line["author"], "board")
        self.assertIn(f"Thread {self.second}, opened from this one, is complete.", line["body"])
        self.assertIn(f"message {result}", line["body"])
        self.assertIn("> The scene is ready: awakening.html.", line["body"])
        self.assertEqual(line["meta"]["thread"], self.second)
        self.assertEqual(line["mentions"], [], "a quoted @handle notifies nobody")
        self.assertIn(line["id"], self.inbox(self.eden), "the worker of the first thread is woken by it")
        self.assertEqual(self.lines(self.second), [])

    def test_a_worker_that_says_done_in_a_message_tells_the_opener_too(self):
        done = self.post(self.petra, "Finished, the file is attached.", reply_to=self.second, meta={"done": True})
        (line,) = self.lines(self.first)
        self.assertEqual(line["meta"]["last"], done)

    def test_completed_again_with_nothing_new_from_the_worker_posts_no_second_line(self):
        result = self.post(self.petra, "ready", reply_to=self.second)
        self.complete(self.petra, self.second, result)
        thanks = self.post(self.human, "thanks", reply_to=self.second)       # reopens it
        self.complete(self.petra, self.second, thanks)
        self.assertEqual(len(self.lines(self.first)), 1)
        self.post(self.human, "one more thing", reply_to=self.second)
        more = self.post(self.petra, "done, and here is what changed", reply_to=self.second)
        self.complete(self.petra, self.second, more)
        self.assertEqual([m["meta"]["last"] for m in self.lines(self.first)], [result, more])

    def test_the_line_reopens_a_completed_first_thread_and_blocks_nothing(self):
        self.complete(self.eden, self.first, self.first)      # allowed while the second is open
        result = self.post(self.petra, "ready", reply_to=self.second)
        self.complete(self.petra, self.second, result)
        (line,) = self.lines(self.first)
        self.assertTrue(line["meta"].get("thread_reopened"))
        r = self.client.post(f"/api/threads/{self.first}/complete", headers=self.eden, json={"through": self.first})
        self.assertEqual(r.status_code, 409, "the line is news to review before completing again")
        self.complete(self.eden, self.first, line["id"])

    def test_a_thread_with_no_origin_completes_quietly(self):
        lone = self.post(self.human, "unrelated", channel="proj")
        self.claim(self.petra, lone)
        self.complete(self.petra, lone, lone)
        self.assertEqual(self.lines(self.first), [])

    def test_a_reply_id_resolves_to_its_thread(self):
        reply = self.post(self.eden, "a reply in the first thread", reply_to=self.first)
        third = self.post(self.eden, "another unit", channel="proj", opened_from=reply)
        got = self.client.get(f"/api/messages/{third}", headers=self.human).json()
        self.assertEqual(got.get("message", got)["meta"]["opened_from"], self.first)

    def test_what_is_refused(self):
        self.assertIn("first message", self.post(self.petra, "x", 422, reply_to=self.second, opened_from=self.first)["error"])
        self.assertIn("not in this workspace", self.post(self.eden, "x", 422, channel="proj", opened_from=999999)["error"])
        self.assertIn("not in this workspace", self.post(self.stranger, "x", 422, channel="other", opened_from=self.first)["error"],
                      "a line never crosses a workspace, and a thread out of reach reads like one that is not there")
        self.post(self.eden, "x", 422, channel="proj", meta={"opened_from": "12"})

    def test_the_thread_says_what_it_was_opened_from_and_what_was_opened_from_it(self):
        second = self.client.get(f"/api/threads/{self.second}", headers=self.human).json()
        self.assertEqual(second["opened_from"], {"thread_id": self.first, "completed": False})
        self.assertEqual(second["opened"], [])
        first = self.client.get(f"/api/threads/{self.first}", headers=self.human).json()
        self.assertIsNone(first["opened_from"])
        self.assertEqual(first["opened"], [{"thread_id": self.second, "completed": False}])
        self.complete(self.petra, self.second, self.second)
        first = self.client.get(f"/api/threads/{self.first}", headers=self.human).json()
        self.assertEqual(first["opened"], [{"thread_id": self.second, "completed": True}])

    def test_the_threads_opened_from_a_thread_are_found_by_index(self):
        plan = db.conn().execute("EXPLAIN QUERY PLAN " + db.OPENED_FROM_THREAD, (self.first,)).fetchall()
        text = " ".join(r["detail"] for r in plan)
        self.assertIn("idx_messages_opened_from", text, "every thread read asks this: it must not scan the messages")
        self.assertNotIn("SCAN", text)

    def test_a_row_whose_meta_is_not_json_does_not_stop_the_index(self):
        with db._write_lock, db.conn() as c:
            c.execute("DROP INDEX idx_messages_opened_from")
            c.execute("UPDATE messages SET meta='not json' WHERE id=?", (self.first,))
            c.executescript(db.SCHEMA)
        self.assertEqual([r["id"] for r in db.conn().execute(db.OPENED_FROM_THREAD, (self.first,))], [self.second])

    def test_the_thread_panel_links_both_ways(self):
        from app import web
        code = web.APP_JS[web.APP_JS.index("function threadLinks("):web.APP_JS.index("// The thread panel's list:")]
        script = r"""
const assert = require('node:assert/strict');
let el = {innerHTML: '', hidden: false};
function $(s){ assert.equal(s, '#tlinks'); return el; }
function threadUrl(id){ return '/t/' + id; }
""" + code + r"""
threadLinks({opened_from: {thread_id: 7, completed: false}, opened: [{thread_id: 9, completed: true}, {thread_id: 11, completed: false}]});
assert.equal(el.hidden, false);
assert.match(el.innerHTML, /opened from <a href="\/t\/7" title="open">#7<\/a>/);
assert.match(el.innerHTML, /opened <a href="\/t\/9" title="completed">#9 \u2713<\/a>, <a href="\/t\/11" title="open">#11<\/a>/);
threadLinks({opened_from: null, opened: []});
assert.equal(el.hidden, true);
assert.equal(el.innerHTML, '');
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
