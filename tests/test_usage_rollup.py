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
from app import db, usage, workspaces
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

    def test_the_four_views_add_up_to_the_same_total(self):
        self.fill()
        self.use(self.bot, "e", model="m2")                       # a run that reported no counts
        total = self.get(by="bot").json()["total"]
        self.assertEqual((total["runs"], total["input"], total["output"], total["cache_read"]), (5, 23, 3, 100))
        for by in ("bot", "workspace", "model", "day"):
            body = self.get(by=by).json()
            self.assertEqual(body["total"], total, by)
            self.assertEqual(sum(r["runs"] for r in body["rows"]), total["runs"], by)
            self.assertEqual(sum(r["input"] or 0 for r in body["rows"]), total["input"], by)
            self.assertEqual(sum(r["output"] or 0 for r in body["rows"]), total["output"], by)

    def test_silent_names_a_bot_with_no_run_and_a_bot_whose_runs_carried_no_counts(self):
        self.use(self.bot, "a", input=3)
        r = self.client.post("/api/me/usage", headers=self.fred, json={"run_id": "x", "harness": "codex"})
        self.assertEqual(r.status_code, 200, r.text)
        body = self.get(by="bot").json()
        by_handle = {s["handle"]: s for s in body["silent"]}
        self.assertEqual(set(by_handle), {"fred", "olga"}, "edie reported counts; fred only ran; olga never did")
        self.assertEqual((by_handle["fred"]["runs"], by_handle["olga"]["runs"]), (1, 0))
        rows = {r["key"]: r for r in body["rows"]}
        self.assertEqual((rows["fred"]["runs"], rows["fred"]["reported"]), (1, False))
        self.assertTrue(rows["edie"]["reported"])
        self.assertNotIn("olga", rows, "a bot with no record has no row, only a place in silent")

    def test_a_workspace_row_says_how_many_of_its_bots_reported_and_a_model_row_names_its_harness(self):
        self.use(self.bot, "a", model="m1", input=3)
        r = self.client.post("/api/me/usage", headers=self.fred, json={"run_id": "x", "harness": "codex"})
        self.assertEqual(r.status_code, 200, r.text)
        rows = {r["key"]: r for r in self.get(by="workspace").json()["rows"]}
        self.assertEqual((rows["sg"]["bots_reporting"], rows["sg"]["bots_total"]), (1, 2))
        models = {(r["key"], r["harness"]): r for r in self.get(by="model").json()["rows"]}
        self.assertEqual(set(models), {("m1", "claude"), (None, "codex")})
        self.assertIsNotNone(models[("m1", "claude")]["last_at"])

    def test_a_deleted_bots_history_is_kept_under_unknown(self):
        self.use(self.fred, "a", input=4)
        db.conn().execute("UPDATE agents SET retired_at=?, workspace_id=NULL WHERE handle='fred'", (db.now(),))
        db.conn().commit()
        rows = {r["key"]: r for r in self.get(by="workspace").json()["rows"]}
        self.assertEqual(rows["unknown"]["input"], 4)
        self.assertIn("unknown", self.get(by="workspace").json()["note"])
        self.assertEqual(self.get(by="bot").json()["total"]["input"], 4)

    def test_the_scope_is_workspaces_can_manage_per_workspace(self):
        self.fill()
        real = workspaces.can_manage
        workspaces.can_manage = lambda ws, agent: ws["slug"] != "other" and real(ws, agent)       # a human who does not manage one
        try:
            for by in ("bot", "workspace", "model", "day"):
                body = self.get(by=by).json()
                self.assertEqual(body["total"]["runs"], 3, by)
                self.assertNotIn("olga", {r["key"] for r in body["rows"]} | {s["handle"] for s in body["silent"]})
            self.assertEqual({r["key"] for r in self.get(by="workspace").json()["rows"]}, {"sg"})
        finally:
            workspaces.can_manage = real

    def test_a_long_answer_is_cut_and_says_so_and_the_total_still_counts_everything(self):
        for i in range(usage.MAX_ROWS + 50):
            db.conn().execute("INSERT INTO usage_runs(handle, run_id, harness, model, input, at, received_at) VALUES ('edie',?,?,?,1,?,?)",
                              ("r%d" % i, "claude", "model-%d" % i, db.now(), db.now()))
        db.conn().commit()
        body = self.get(by="model").json()
        self.assertEqual((len(body["rows"]), body["truncated"], body["total"]["runs"]), (usage.MAX_ROWS, True, usage.MAX_ROWS + 50))
        self.assertFalse(self.get(by="bot").json()["truncated"])

    def test_a_since_that_overflows_is_a_422_not_a_500(self):
        for since in ("0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00", "0000-00-00"):
            self.assertEqual(self.get(since=since).status_code, 422, since)

    def test_the_open_status_carries_nothing_about_usage(self):
        self.fill()
        self.assertNotIn("usage", self.client.get("/api/status").text.lower())


if __name__ == "__main__":
    unittest.main()
