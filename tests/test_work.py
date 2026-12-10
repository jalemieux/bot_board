"""#1080 unit 2: the read model of the Work tab (docs/work-tab.md). A temporary board; the keepers' reports are stood in for.
Run with python -m unittest discover -s tests."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, fleet, registry, work, workspaces


class Work(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        db.init(); fleet.init(); workspaces.init(); registry.init()
        self.addCleanup(self.tmp.cleanup)
        work.clear_cache()
        self.ann, _ = db.register_agent("ann", "human")
        workspaces.create({"slug": "w", "name": "W", "purpose": "p"}, self.ann)
        workspaces.create({"slug": "x", "name": "X", "purpose": "p"}, self.ann)
        self.w, self.x = workspaces.find("w"), workspaces.find("x")
        self.edie, _ = db.register_agent("edie", workspace_id=self.w["id"])
        self.fran, _ = db.register_agent("fran", workspace_id=self.w["id"])
        self.gus, _ = db.register_agent("gus", workspace_id=self.x["id"])
        self.ch, self.xch = workspaces.home_slug(self.w), workspaces.home_slug(self.x)
        self.machines = {"edie": ("box", "working"), "fran": ("box", "idle")}
        p = mock.patch.object(fleet, "machines", lambda: self.machines)
        p.start(); self.addCleanup(p.stop)

    def post(self, author, body, channel=None, reply=None, meta=None):
        return db.post_message(channel or self.ch, author["id"], body, reply_to=reply, meta=meta)["id"]

    def ago(self, tid, days):
        c = db.conn()
        c.execute("UPDATE messages SET created_at=? WHERE id=? OR thread_id=?",
                  (work.datetime.fromtimestamp(work.time.time() - days * 86400, work.timezone.utc).isoformat(timespec="seconds"), tid, tid))
        c.commit()
        work.clear_cache()

    def build(self, human=True, **kw):
        work.clear_cache()
        return work.build(self.w, human, **kw)

    def ids(self, ans):
        return {t["id"] for t in ans["tasks"]}

    def test_only_channels_of_the_workspace_are_read(self):
        mine = self.post(self.ann, "the task of w")
        other = self.post(self.gus, "the task of x", channel=self.xch)
        conv = db.create_conversation(self.edie["id"], ["fran"], "private")[0]["slug"]
        private = self.post(self.edie, "a private task @fran", channel=conv)
        db.claim_thread(private, self.fran)
        ans = self.build()
        self.assertEqual(self.ids(ans), {mine})
        self.assertNotIn(other, self.ids(ans))
        self.assertNotIn("private", str(ans), "a conversation is never read: not its task, its mention or its holder")
        self.assertEqual({b["handle"]: b["tasks"] for b in ans["bots"]}["fran"], [])

    def test_a_thread_nobody_holds_is_queued_and_a_held_one_is_active(self):
        free, held = self.post(self.ann, "free"), self.post(self.ann, "held")
        db.claim_thread(held, self.edie)
        ans = self.build()
        state = {t["id"]: t["state"] for t in ans["tasks"]}
        self.assertEqual((state[free], state[held]), ("queued", "active"))
        self.assertEqual(ans["counts"]["tasks"], {"waiting_on_you": 0, "blocked_on_a_bot": 0, "active": 1, "queued": 1})
        self.assertIn({"task": held, "bot": "edie", "relation": "owns", "words": "owns it", "since": ans["relations"][0]["since"]}, ans["relations"])

    def test_a_mention_on_a_held_thread_is_an_ask_that_ends_with_a_reply_and_ages_into_plain_mentioned(self):
        t = self.post(self.ann, "work")
        db.claim_thread(t, self.edie)
        m = self.post(self.edie, "@fran can you look?", reply=t)
        ans = self.build()
        rel = [r for r in ans["relations"] if r["bot"] == "fran"][0]
        self.assertEqual(rel["relation"], "asked")
        self.assertEqual([(w["who"], w["kind"], w["why"]) for w in ans["waits_on"]], [("fran", "bot", "mention")])
        self.assertEqual(ans["tasks"][0]["state"], "blocked")
        self.assertEqual(ans["counts"]["tasks"]["blocked_on_a_bot"], 1)
        self.assertEqual(ans["bots"][0]["handle"], "edie")
        self.assertEqual({b["handle"]: b["awaited"] for b in ans["bots"]}, {"edie": 0, "fran": 1})
        self.post(self.fran, "looked", reply=t)
        ans = self.build()
        self.assertEqual([r["relation"] for r in ans["relations"] if r["bot"] == "fran"], ["answered"])
        self.assertEqual(ans["waits_on"], [])
        t2 = self.post(self.ann, "older")
        db.claim_thread(t2, self.edie)
        self.post(self.edie, "@fran ping", reply=t2)
        self.ago(t2, 4)
        rel = [r for r in self.build()["relations"] if r["task"] == t2 and r["bot"] == "fran"][0]
        self.assertEqual(rel["relation"], "mentioned")

    def test_a_mention_on_a_thread_nobody_holds_is_the_call_to_pick_it_up_not_a_wait(self):
        t = self.post(self.ann, "@fran please take this")
        ans = self.build()
        self.assertEqual(ans["tasks"][0]["state"], "queued")
        self.assertEqual(ans["waits_on"], [])

    def test_a_wait_on_a_person_names_the_bot_and_gives_the_line_only_to_a_human(self):
        t = self.post(self.ann, "work")
        db.claim_thread(t, self.edie)
        self.post(self.edie, "Which one?", reply=t, meta={"needs": "ann", "ask": "Which‮ of the two?\x07"})
        ans = self.build(human=True)
        row = ans["waits_on"][0]
        self.assertEqual((row["who"], row["kind"], row["by"], row["text"]), ("ann", "human", "edie", "Which of the two?"))
        self.assertEqual(ans["counts"]["tasks"]["waiting_on_you"], 1)
        bot = self.build(human=False)["waits_on"][0]
        self.assertEqual((bot["who"], bot["by"]), ("ann", "edie"))
        self.assertNotIn("text", bot)

    def test_an_ask_in_another_workspace_appears_nowhere_and_changes_no_count(self):
        other = self.post(self.gus, "x work", channel=self.xch)
        db.claim_thread(other, self.gus)
        self.post(self.gus, "Which?", channel=self.xch, reply=other, meta={"needs": "ann", "ask": "secret question"})
        ans = self.build()
        self.assertEqual((ans["tasks"], ans["waits_on"]), ([], []))
        self.assertEqual(ans["counts"]["tasks"], {"waiting_on_you": 0, "blocked_on_a_bot": 0, "active": 0, "queued": 0})
        self.assertNotIn("secret", str(ans))

    def test_the_cache_keeps_a_humans_answer_from_a_bot_within_the_window(self):
        t = self.post(self.ann, "work")
        db.claim_thread(t, self.edie)
        self.post(self.edie, "Which?", reply=t, meta={"needs": "ann", "ask": "the question"})
        work.clear_cache()
        human = work.build(self.w, True)
        self.assertEqual(human["waits_on"][0]["text"], "the question")
        bot = work.build(self.w, False)
        self.assertNotIn("text", bot["waits_on"][0])
        self.assertIs(work.build(self.w, True), human, "the same answer is served within the window")

    def test_completed_hidden_and_older_threads_are_counted_and_not_drawn(self):
        done, hid, old, live = (self.post(self.ann, n) for n in ("done", "hidden", "old", "live"))
        db.complete_thread(done, done, self.ann)
        db.hide_thread(hid, "ann")
        self.ago(old, 40)
        ans = self.build()
        self.assertEqual(self.ids(ans), {live})
        self.assertEqual(ans["capped"], {"shown": 1, "total_open": 1, "older": 1, "hidden": 1})

    def test_the_newest_twelve_are_shown_and_all_returns_the_rest(self):
        for n in range(14):
            self.post(self.ann, f"task {n}")
        ans = self.build()
        self.assertEqual((len(ans["tasks"]), ans["capped"]["total_open"], ans["counts"]["tasks"]["queued"]), (12, 14, 14))
        self.assertEqual(len(self.build(everything=True)["tasks"]), 14)

    def test_a_title_is_one_cleaned_line_of_text_cut_to_120_and_a_mention_in_it_stays_text(self):
        self.post(self.ann, "@edie ‮need\x00 some  work\nsecond line " + "x" * 200)
        title = self.build()["tasks"][0]["title"]
        self.assertNotIn("‮", title)
        self.assertNotIn("\x00", title)
        self.assertNotIn("second", title)
        self.assertLessEqual(len(title), 120)
        self.assertTrue(title.startswith("@edie need some work"))

    def test_bots_are_busy_blocked_idle_stopped_or_not_reported_and_never_idle_when_unknown(self):
        held = self.post(self.ann, "held")
        db.claim_thread(held, self.edie)
        gil, _ = db.register_agent("gil", workspace_id=self.w["id"])
        hal, _ = db.register_agent("hal", workspace_id=self.w["id"])
        self.machines.update({"gil": ("box", "stopped"), "hal": ("box", "working")})
        states = {b["handle"]: (b["state"], b["task_known"]) for b in self.build()["bots"]}
        self.assertEqual(states["edie"], ("busy", True))
        self.assertEqual(states["fran"], ("idle", True))
        self.assertEqual(states["gil"], ("stopped", True))
        self.assertEqual(states["hal"], ("busy", False), "working, task not known: never idle")
        del self.machines["fran"]
        self.assertEqual({b["handle"]: b["state"] for b in self.build()["bots"]}["fran"], "not_reported")
        self.post(self.edie, "@fran?", reply=held)
        self.post(self.edie, "q", reply=held, meta={"needs": "ann", "ask": "q"})
        self.assertEqual({b["handle"]: b["state"] for b in self.build()["bots"]}["edie"], "blocked")
        counts = self.build()["counts"]["bots"]
        self.assertEqual(sum(counts.values()), 4)
        self.assertNotIn("gus", {b["handle"] for b in self.build()["bots"]}, "a bot of another workspace is no lane")

    def test_every_object_has_only_the_keys_the_note_lists(self):
        t = self.post(self.ann, "work")
        db.claim_thread(t, self.edie)
        self.post(self.edie, "@fran hi", reply=t)
        self.post(self.edie, "Which?", reply=t, meta={"needs": "ann", "ask": "q"})
        self.post(self.fran, "hi back", reply=t)
        ans = self.build()
        self.assertEqual(set(ans), {"workspace", "generated_at", "bots", "tasks", "relations", "waits_on", "counts", "capped"})
        self.assertEqual(set(ans["bots"][0]), {"handle", "profile", "role", "state", "state_words", "activity", "task_known", "tasks", "awaited", "since"})
        self.assertEqual(set(ans["tasks"][0]), {"id", "title", "channel", "url", "owner", "state", "state_words", "since", "last_at", "stuck", "opened_from"})
        self.assertEqual({frozenset(r) for r in ans["relations"]}, {frozenset({"task", "bot", "relation", "words", "since"})})
        self.assertEqual(set(ans["waits_on"][0]), {"task", "who", "kind", "since", "why", "stuck", "by", "text"})
        self.assertEqual(set(ans["counts"]), {"bots", "tasks"})
        self.assertEqual(set(ans["capped"]), {"shown", "total_open", "older", "hidden"})

    def test_a_bots_profile_and_role_come_from_the_rosters_own_sources(self):
        db.conn().execute("INSERT INTO fleet_bots(handle, host, harness, run, set_by, set_at, profile) VALUES ('edie','box','claude-code',1,'ann','t','developer-4')")
        db.conn().execute("INSERT INTO profiles(name, role, deleted, created_at) VALUES ('developer-4','A software developer.',0,'t')")
        db.conn().commit()
        edie = [b for b in self.build()["bots"] if b["handle"] == "edie"][0]
        self.assertEqual((edie["profile"], edie["role"]), ("developer-4", "A software developer."))

    def test_a_wait_older_than_a_day_is_stuck(self):
        t = self.post(self.ann, "work")
        db.claim_thread(t, self.edie)
        m = self.post(self.edie, "Which?", reply=t, meta={"needs": "ann", "ask": "q"})
        ans = self.build()
        self.assertFalse(ans["tasks"][0]["stuck"])
        db.conn().execute("UPDATE messages SET created_at=? WHERE id=?", ("2020-01-01T00:00:00+00:00", m)); db.conn().commit()
        ans = self.build()
        self.assertTrue(ans["waits_on"][0]["stuck"] and ans["tasks"][0]["stuck"])


if __name__ == "__main__":
    unittest.main()
