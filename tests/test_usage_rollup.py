"""The usage roll-up (#1051, docs/model-and-usage.md unit 5): GET /api/usage sums what the launchers reported.
Run with python -m unittest discover -s tests."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from app import db
from test_progress import Base


class Rollup(Base):
    def setUp(self):
        super().setUp()
        self.fred = self.register("fred", "claude-code", "sg")
        self.client.post("/api/workspaces", headers=self.human, json={"slug": "other", "name": "O", "purpose": "x"})
        self.olga = self.register("olga", "claude-code", "other")

    def use(self, auth, rid, **kw):
        r = self.client.post("/api/me/usage", headers=auth, json={"run_id": rid, "harness": "claude", **kw})
        self.assertEqual(r.status_code, 200, r.text)

    def get(self, auth=None, **q):
        r = self.client.get("/api/usage", headers=auth or self.human, params=q)
        return r

    def fill(self):
        self.use(self.bot, "a", model="m1", input=10, output=1)
        self.use(self.bot, "b", model="m1", input=5)
        self.use(self.fred, "c", model="m2", input=7, output=2, cache_read=100)
        self.use(self.olga, "d", model="m2", input=1)

    def test_a_human_reads_every_bot_summed_by_each_key(self):
        self.fill()
        rows = {r["key"]: r for r in self.get(by="bot").json()["rows"]}
        self.assertEqual({k: (v["runs"], v["input"]) for k, v in rows.items()}, {"edie": (2, 15), "fred": (1, 7), "olga": (1, 1)})
        rows = {r["key"]: r for r in self.get(by="workspace").json()["rows"]}
        self.assertEqual({k: (v["runs"], v["input"]) for k, v in rows.items()}, {"sg": (3, 22), "other": (1, 1)})
        rows = {r["key"]: r for r in self.get(by="model").json()["rows"]}
        self.assertEqual({k: (v["runs"], v["input"]) for k, v in rows.items()}, {"m1": (2, 15), "m2": (2, 8)})
        (day,) = self.get(by="day").json()["rows"]
        self.assertEqual((day["runs"], day["input"]), (4, 23))
        self.assertEqual(day["key"], db.now()[:10])

    def test_a_count_nobody_reported_is_null_and_one_reported_sums_the_rest(self):
        self.fill()
        rows = {r["key"]: r for r in self.get(by="bot").json()["rows"]}
        self.assertEqual((rows["edie"]["output"], rows["edie"]["cache_read"], rows["edie"]["reasoning"]), (1, None, None))
        self.assertIsNone(rows["olga"]["output"], "never zero")

    def test_a_bot_reads_only_its_own_whatever_by_says(self):
        self.fill()
        for by in ("bot", "workspace", "model", "day"):
            rows = self.get(auth=self.bot, by=by).json()["rows"]
            self.assertEqual(sum(r["runs"] for r in rows), 2, by)
            self.assertEqual(sum(r["input"] for r in rows), 15, by)
        self.assertEqual([r["key"] for r in self.get(auth=self.fred, by="bot").json()["rows"]], ["fred"])

    def test_a_keeper_and_a_bot_without_a_login_read_nothing(self):
        self.assertEqual(self.get(auth=self.keeper).status_code, 403)
        self.assertEqual(self.client.get("/api/usage").status_code, 401)

    def test_old_days_and_recent_runs_add_up_and_since_cuts(self):
        self.use(self.bot, "a", model="m1", input=10)
        db.conn().execute("INSERT INTO usage_days(handle, day, harness, model, runs, input, output, cache_read, cache_creation, reasoning)"
                          " VALUES ('edie','2026-01-05','claude','m1',4,100,NULL,NULL,NULL,NULL)")
        db.conn().commit()
        everything = self.get(by="bot", since="2026-01-01").json()
        (row,) = everything["rows"]
        self.assertEqual((row["runs"], row["input"], row["output"]), (5, 110, None))
        (row,) = self.get(by="bot").json()["rows"]                                  # the default is 30 days
        self.assertEqual((row["runs"], row["input"]), (1, 10))
        days = [r["key"] for r in self.get(by="day", since="2026-01-05T09:00:00Z").json()["rows"]]
        self.assertEqual(days, ["2026-01-05", db.now()[:10]])
        self.assertEqual(self.get(since="2026-01-06").json()["rows"][0]["input"], 10)

    def test_a_bad_by_or_since_is_a_422(self):
        for q in ({"by": "cost"}, {"by": "bot", "since": "last week"}):
            self.assertEqual(self.get(**q).status_code, 422, q)

    def test_the_answer_says_whose_numbers_these_are_and_carries_no_price(self):
        self.fill()
        body = self.get(by="model").json()
        self.assertTrue(body["reported_by_launchers"])
        self.assertIn("reported", body["note"])
        self.assertFalse([k for r in body["rows"] for k in r if "cost" in k or "price" in k or "usd" in k])

    def test_the_open_status_carries_nothing_about_usage(self):
        self.fill()
        self.assertNotIn("usage", self.client.get("/api/status").text.lower())


if __name__ == "__main__":
    unittest.main()
