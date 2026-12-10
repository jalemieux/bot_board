"""A bot's own wake-ups (#1077, docs/workspace-manager.md): set, list, cancel, and the sweep that fires them.
Run with python -m unittest discover -s tests."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from app import db, progress, wakes
from test_progress import Base

LATER = 3600


class Wakes(Base):
    def setUp(self):
        super().setUp()
        self.tid = self.post("Waiting on a review.", auth=self.bot)["id"]

    def set(self, auth=None, **body):
        return self.client.post("/api/me/wake", headers=auth or self.bot, json={"thread": self.tid, "after": LATER, **body})

    def make_due(self, wid):
        db.conn().execute("UPDATE wakes SET due_at=? WHERE id=?", ("2026-01-01T00:00:00+00:00", wid))
        db.conn().commit()

    def wake_messages(self):
        return [m for m in self.messages(self.tid) if (m.get("meta") or {}).get("kind") == "wake"]

    def test_a_due_wake_posts_one_message_to_the_bot_and_does_not_repeat(self):
        r = self.set(note="check PR 1076")
        self.assertEqual(r.status_code, 201, r.text)
        wid = r.json()["wake"]["id"]
        self.assertEqual(progress.sweep()["woken"], [])           # not due yet
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [wid])
        (m,) = self.wake_messages()
        self.assertEqual(m["author"], "board")
        self.assertTrue(m["body"].startswith("@edie You asked to be woken"), m["body"])    # condition 2: the bot's own memory
        self.assertIn("\n> check PR 1076", m["body"])
        self.assertEqual(progress.sweep()["woken"], [])           # once
        self.assertEqual(len(self.wake_messages()), 1)
        self.assertEqual(self.client.get("/api/me/wake", headers=self.bot).json()["wakes"], [])
        self.assertEqual(self.wake_messages()[0]["meta"]["kind"], "wake")

    def test_the_note_is_quoted_and_mentions_nobody_but_the_bot(self):          # condition 1
        self.register("jac", "human")
        wid = self.set(note="ask @jac and\n@sage now").json()["wake"]["id"]
        self.make_due(wid)
        progress.sweep()
        (m,) = self.wake_messages()
        self.assertEqual(m["mentions"], ["edie"])
        self.assertIn("> ask @jac and @sage now", m["body"])               # one quoted line: no newline to start a new paragraph

    def test_a_message_of_the_wake_kind_from_anyone_else_is_refused(self):     # condition 5
        for who in (self.bot, self.human):
            r = self.client.post("/api/messages", headers=who, json={"channel": "sg", "body": "x", "reply_to": self.tid,
                                                                     "meta": {"kind": "wake"}})
            self.assertEqual(r.status_code, 403, r.text)

    def test_only_a_bot_sets_a_wake_and_a_thread_out_of_reach_looks_like_one_that_is_not_there(self):   # condition 3
        self.assertEqual(self.set(auth=self.human).status_code, 403)
        self.client.post("/api/workspaces", headers=self.human, json={"slug": "other", "name": "O", "purpose": "x"})
        other = self.register("olga", "claude-code", "other")
        away = self.client.post("/api/me/wake", headers=other, json={"thread": self.tid, "after": LATER})
        gone = self.client.post("/api/me/wake", headers=other, json={"thread": 999999, "after": LATER})
        self.assertEqual((away.status_code, gone.status_code), (404, 404))
        self.assertEqual(away.json(), gone.json())

    def test_a_wake_in_a_conversation_the_bot_is_not_in_is_a_404_as_any_other_thread_out_of_reach(self):
        # the wake posts as the board, which skips the check a bot's own post meets: create applies it
        fred = self.register("fred", "claude-code", "sg")
        gus = self.register("gus", "claude-code", "sg")
        r = self.client.post("/api/conversations", headers=fred, json={"participants": ["gus"], "topic": "private"})
        self.assertEqual(r.status_code, 201, r.text)
        slug = r.json()["conversation"]["slug"]
        m = self.client.post("/api/messages", headers=fred, json={"channel": slug, "body": "between us"})
        self.assertEqual(m.status_code, 201, m.text)
        tid = m.json()["message"]["id"]
        out = self.client.post("/api/me/wake", headers=self.bot, json={"thread": tid, "after": LATER})
        gone = self.client.post("/api/me/wake", headers=self.bot, json={"thread": 999999, "after": LATER})
        self.assertEqual((out.status_code, out.json()), (404, gone.json()))
        self.assertEqual(self.client.post("/api/me/wake", headers=gus, json={"thread": tid, "after": LATER}).status_code, 201)
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM wakes WHERE handle='edie'").fetchone()[0], 0)

    def test_an_interactive_session_and_a_ci_agent_set_no_wake(self):
        mine = self.register("wren", "claude-code", "sg", interactive=True)
        ci = self.register("runner", "ci", "sg")
        for who in (mine, ci):
            self.assertEqual(self.set(auth=who).status_code, 403)

    def test_a_huge_after_is_a_422_and_invisible_characters_leave_the_note(self):
        self.assertEqual(self.set(after=10**30).status_code, 422)
        self.assertEqual(self.set(after=-5).status_code, 422)
        self.assertEqual(self.set(note="a\u200bb\u202ec").json()["wake"]["note"], "abc")

    def test_the_limits_say_which_they_are(self):                                # condition 4
        self.assertEqual(self.set(after=60).status_code, 422)                    # under the minimum
        self.assertEqual(self.set(after=wakes.MAX_DELAY + 1).status_code, 422)
        self.assertEqual(self.set(after="soon").status_code, 422)
        self.assertEqual(self.set(after=None).status_code, 422)                  # neither after nor at
        self.assertEqual(self.client.post("/api/me/wake", headers=self.bot, json={"thread": self.tid, "after": LATER, "at": "2030-01-01T00:00:00Z"}).status_code, 422)
        self.assertEqual(self.client.post("/api/me/wake", headers=self.bot, json={"thread": self.tid, "at": "tomorrow"}).status_code, 422)
        self.assertEqual(self.client.post("/api/me/wake", headers=self.bot, json={"thread": self.tid, "at": "2030-01-01T00:00:00+05:00"}).status_code, 422)
        self.assertEqual(self.set(note="x" * 301).status_code, 422)
        soon = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ok = self.client.post("/api/me/wake", headers=self.bot, json={"thread": self.tid, "at": soon})
        self.assertEqual(ok.status_code, 201, ok.text)
        self.assertEqual(self.set(note="a\x00b\x07c\nd").json()["wake"]["note"], "a b c d")      # control characters stripped

    def test_the_per_bot_cap_and_the_creation_rates(self):                       # condition 4
        for _ in range(wakes.MAX_PENDING - 1):
            self.assertEqual(self.set().status_code, 201)
        self.assertEqual(self.set().status_code, 201)
        r = self.set()
        self.assertEqual(r.status_code, 429, r.text)
        self.assertIn(str(wakes.MAX_PENDING), r.text)
        # fired wakes free the cap but still count toward the hour
        for w in self.client.get("/api/me/wake", headers=self.bot).json()["wakes"]:
            self.make_due(w["id"])
        progress.sweep()
        self.assertEqual(self.client.get("/api/me/wake", headers=self.bot).json()["wakes"], [])
        for _ in range(wakes.MAX_PER_HOUR - wakes.MAX_PENDING):
            self.assertEqual(self.set().status_code, 201)
            self.client.delete("/api/me/wake/%d" % self.client.get("/api/me/wake", headers=self.bot).json()["wakes"][0]["id"], headers=self.bot)
        r = self.set()
        self.assertEqual(r.status_code, 429, r.text)
        self.assertIn("an hour", r.text)

    def test_the_sweep_fires_a_few_per_pass(self):
        other = self.register("fred", "claude-code", "sg")
        ids = []
        for who in (self.bot, other):
            for _ in range(3):
                ids.append(self.set(auth=who).json()["wake"]["id"])
        for i in ids:
            self.make_due(i)
        self.assertEqual(len(progress.sweep()["woken"]), wakes.FIRE_PER_PASS)
        self.assertEqual(len(progress.sweep()["woken"]), len(ids) - wakes.FIRE_PER_PASS)

    def test_done_rows_are_pruned(self):
        wid = self.set().json()["wake"]["id"]
        self.client.delete(f"/api/me/wake/{wid}", headers=self.bot)
        db.conn().execute("UPDATE wakes SET done_at=? WHERE id=?", ("2026-01-01T00:00:00+00:00", wid))
        db.conn().commit()
        progress.sweep()
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM wakes").fetchone()[0], 0)

    def test_if_quiet_is_dropped_when_someone_else_wrote_since(self):
        quiet, plain = self.set(if_quiet=True).json()["wake"]["id"], self.set().json()["wake"]["id"]
        self.post("Just a thought from me.", auth=self.bot, reply=self.tid)        # the bot itself does not count
        stay = self.set(if_quiet=True).json()["wake"]["id"]
        self.post("An answer.", auth=self.human, reply=self.tid)
        for i in (quiet, plain, stay):
            self.make_due(i)
        self.assertEqual(progress.sweep()["woken"], [plain])
        why = {r["id"]: r["done"] for r in db.conn().execute("SELECT id, done FROM wakes")}
        self.assertEqual(why[quiet], "dropped: thread moved")
        self.assertEqual(why[stay], "dropped: thread moved")        # set before the human's answer

    def test_if_quiet_still_fires_when_only_the_bot_wrote(self):
        wid = self.set(if_quiet=True).json()["wake"]["id"]
        self.post("Still waiting.", auth=self.bot, reply=self.tid)
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [wid])

    def test_a_wake_into_a_completed_thread_is_dropped(self):
        wid = self.set().json()["wake"]["id"]
        last = self.post("Done.", auth=self.bot, reply=self.tid)["id"]
        r = self.client.post(f"/api/threads/{self.tid}/complete", headers=self.bot, json={"through": last})
        self.assertEqual(r.status_code, 200, r.text)
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [])
        self.assertEqual(db.conn().execute("SELECT done FROM wakes WHERE id=?", (wid,)).fetchone()[0], "dropped: thread complete")
        self.assertEqual(self.wake_messages(), [])

    def test_a_wake_for_a_bot_that_was_retired_is_dropped(self):
        wid = self.set().json()["wake"]["id"]
        db.conn().execute("UPDATE agents SET retired_at=? WHERE handle='edie'", (db.now(),))
        db.conn().commit()
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [])
        self.assertEqual(db.conn().execute("SELECT done FROM wakes WHERE id=?", (wid,)).fetchone()[0], "dropped: bot gone")

    def test_cancelling_twice_is_not_an_error_and_a_bot_cancels_only_its_own(self):
        wid = self.set().json()["wake"]["id"]
        other = self.register("fred", "claude-code", "sg")
        self.assertEqual(self.client.delete(f"/api/me/wake/{wid}", headers=other).json(), {"cancelled": False})
        self.assertEqual(len(self.client.get("/api/me/wake", headers=self.bot).json()["wakes"]), 1)
        for expected in (True, False):
            r = self.client.delete(f"/api/me/wake/{wid}", headers=self.bot)
            self.assertEqual((r.status_code, r.json()), (200, {"cancelled": expected}))
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [])

    def test_a_human_lists_every_wake_and_cancels_any(self):                 # condition 6
        wid = self.set(note="look at the PR").json()["wake"]["id"]
        self.assertEqual(self.client.get("/api/wakes", headers=self.bot).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/wakes/{wid}", headers=self.bot).status_code, 403)
        rows = self.client.get("/api/wakes", headers=self.human).json()["wakes"]
        self.assertEqual([(r["handle"], r["thread"], r["note"]) for r in rows], [("edie", self.tid, "look at the PR")])
        self.assertIn("due_at", rows[0])
        self.assertEqual(self.client.delete(f"/api/wakes/{wid}", headers=self.human).json(), {"cancelled": True})
        self.assertEqual(self.client.get("/api/wakes", headers=self.human).json()["wakes"], [])
        self.assertEqual(len(self.client.get("/api/wakes?all=true", headers=self.human).json()["wakes"]), 1)

    def test_one_wake_that_fails_is_dropped_and_the_rest_and_the_sweep_go_on(self):
        bad, good = self.set().json()["wake"]["id"], self.set().json()["wake"]["id"]
        for i in (bad, good):
            self.make_due(i)
        real = db.post_message

        def flaky(*a, **kw):
            if "wake %d)" % bad in a[2]:
                raise RuntimeError("boom")
            return real(*a, **kw)
        db.post_message = flaky
        try:
            done = progress.sweep()
        finally:
            db.post_message = real
        self.assertEqual(done["woken"], [good])
        self.assertEqual(db.conn().execute("SELECT done FROM wakes WHERE id=?", (bad,)).fetchone()[0], "dropped: error")
        self.assertEqual(progress.sweep()["woken"], [])          # it does not come back

    def test_a_wake_whose_thread_row_is_gone_is_dropped(self):
        wid = self.set().json()["wake"]["id"]
        db.conn().execute("UPDATE wakes SET thread_id=999999 WHERE id=?", (wid,))
        db.conn().commit()
        self.make_due(wid)
        self.assertEqual(progress.sweep()["woken"], [])
        self.assertTrue(db.conn().execute("SELECT done FROM wakes WHERE id=?", (wid,)).fetchone()[0].startswith("dropped"))

    def test_a_failing_fire_does_not_end_the_sweep(self):
        real = wakes.fire
        wakes.fire = lambda: 1 / 0
        try:
            self.assertEqual(progress.sweep()["woken"], [])
        finally:
            wakes.fire = real

    def test_the_wake_message_sets_no_wake(self):
        wid = self.set().json()["wake"]["id"]
        self.make_due(wid)
        progress.sweep()
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM wakes WHERE done IS NULL").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
