"""The board wakes a workspace's manager on an interval (#1090, app/manager_wake.py).
Run with python -m unittest discover -s tests."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from app import db, forge, manager_wake, progress
from test_progress import Base


class ManagerWake(Base):
    def setUp(self):
        super().setUp()
        self.mgr = self.register("nova", "claude-code", "sg")
        self.report("nova", "waiting")
        self.add("nova", profile="workspace-manager")
        self.thread = self.post("Something to do.")["id"]
        self.assertEqual(self.claim(self.thread, auth=self.bot).status_code, 200)       # an open thread: edie holds it

    def ticks(self):
        rows = db.conn().execute("SELECT id, body, thread_id, meta, board_id FROM messages WHERE meta LIKE '%manager_wake%' ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def age(self, minutes):
        db.conn().execute("UPDATE manager_wake_state SET last_at=?", ((datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds"),))
        db.conn().commit()

    def test_a_tick_mentions_only_the_manager_in_a_conversation_and_ticks_share_one_thread(self):
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        (t1,) = self.ticks()
        board = db.conn().execute("SELECT slug, kind FROM boards WHERE id=?", (t1["board_id"],)).fetchone()
        self.assertEqual(board["kind"], "conversation")
        self.assertEqual(sorted(r["handle"] for r in db.conn().execute(
            "SELECT a.handle FROM members m JOIN agents a ON a.id=m.agent_id WHERE m.board_id=?", (t1["board_id"],))), ["board", "nova"])
        m = db.get_message(t1["id"])
        self.assertEqual((m["author"], m["mentions"]), ("board", ["nova"]))
        self.assertEqual(progress.sweep().get("managers", []), [], "the interval has not passed")
        self.age(11)
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        t1, t2 = self.ticks()
        self.assertEqual(t2["thread_id"], t1["id"], "the second tick replies under the first: one thread")
        self.age(8)
        self.assertEqual(progress.sweep().get("managers", []), [], "8 minutes is under 10")
        self.age(9.5)
        self.assertEqual(progress.sweep().get("managers", []), ["nova"], "a sweep up to a minute early still counts")

    def test_nothing_open_means_no_tick_and_the_forge_failing_means_a_tick(self):
        self.client.post(f"/api/threads/{self.thread}/complete", headers=self.bot, json={"through": self.thread})
        db.conn().execute("UPDATE workspaces SET repository='fleet/sg' WHERE slug='sg'")
        db.conn().commit()
        with mock.patch.object(forge, "has_open_work", return_value=False) as ask:
            self.assertEqual(progress.sweep().get("managers", []), [])
            self.assertEqual(ask.call_count, 1)
        with mock.patch.object(forge, "has_open_work", return_value=True):
            self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        self.age(11)
        with mock.patch.object(forge, "has_open_work", side_effect=forge.ForgeError("down")):
            self.assertEqual(progress.sweep().get("managers", []), ["nova"], "a forge that cannot be asked is 'something is open'")

    def test_a_manager_that_is_not_waiting_gets_no_tick_and_none_piles_up(self):
        for state in ("working", "stopped"):
            self.report("nova", state)
            self.assertEqual(progress.sweep().get("managers", []), [], state)
        self.report("nova", "waiting")
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        self.assertEqual(len(self.ticks()), 1, "one tick on return, not one per missed interval")

    def test_a_failed_run_does_not_stop_the_next_tick(self):          # the board sets the next one: nothing the bot does is needed
        progress.sweep()
        self.age(11)
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])

    def test_the_workspaces_interval_decides_and_zero_is_off(self):
        self.assertEqual(self.client.put("/api/workspaces/sg/manager-wake", headers=self.human, json={"minutes": 0}).status_code, 200)
        self.assertEqual(progress.sweep().get("managers", []), [], "0 is off")
        self.client.put("/api/workspaces/sg/manager-wake", headers=self.human, json={"minutes": 30})
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        self.age(11)
        self.assertEqual(progress.sweep().get("managers", []), [], "30 minutes is not over")
        self.age(31)
        self.assertEqual(progress.sweep().get("managers", []), ["nova"])
        self.assertEqual({db.get_message(t["id"])["mentions"][0] for t in self.ticks()}, {"nova"})

    def test_the_setting_is_a_humans_and_is_bounded(self):
        url = "/api/workspaces/sg/manager-wake"
        for who in (self.bot, self.mgr):
            self.assertEqual(self.client.put(url, headers=who, json={"minutes": 5}).status_code, 403)
        for bad in (1, 4, 1441, -1, True, "10", 2.5):
            self.assertEqual(self.client.put(url, headers=self.human, json={"minutes": bad}).status_code, 422, bad)
        r = self.client.get(url, headers=self.bot)
        self.assertEqual(r.json()["manager_wake"]["minutes"], 10)
        self.assertEqual(r.json()["manager_wake"]["managers"], [{"handle": "nova", "last_tick": None, "next_due": None}])
        progress.sweep()
        (m,) = self.client.get(url, headers=self.bot).json()["manager_wake"]["managers"]
        self.assertTrue(m["last_tick"] and m["next_due"] > m["last_tick"])

    def test_the_kind_is_the_boards_alone(self):
        for who in (self.bot, self.human, self.mgr):
            r = self.client.post("/api/messages", headers=who, json={"channel": "sg", "body": "hi", "meta": {"kind": "manager_wake"}})
            self.assertIn(r.status_code, (400, 403, 422), r.text)

    def test_the_bots_own_wake_limits_are_untouched(self):
        progress.sweep()
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM wakes").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
