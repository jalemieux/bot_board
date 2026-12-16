"""#774: the first-run guide's saved state and the facts it shows. A missing key means no guide; a fresh board's first
human gets `pending`; skip and done are saved; a bot is refused; the facts hold no secret. Run with python -m unittest
discover -s tests."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import db, fleet, main


class FirstRunApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.jac = self.register("jac", "human")       # the board's first human: the Admin workspace is made for them

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind):
        r = self.client.post("/api/agents", json={"handle": handle, "kind": kind})
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": "Bearer " + r.json()["token"]}

    def get(self, who=None):
        return self.client.get("/api/first-run", headers=who or self.jac)

    def test_a_fresh_boards_first_sign_in_makes_it_pending_and_only_that_one(self):
        self.assertEqual(self.get().json()["state"], "pending")
        second = self.register("sam", "human")
        self.assertIsNone(self.get(second).json()["state"], "a later human is not shown it: only the first sign-in made the Admin workspace")

    def test_an_old_board_with_no_key_has_no_guide(self):
        with db._write_lock:
            db.conn().execute("DELETE FROM registry_meta WHERE key LIKE 'first_run:%'"); db.conn().commit()
        got = self.get().json()
        self.assertIsNone(got["state"])
        self.assertIn("steps", got)       # the facts are still there: the page decides nothing without a state

    def test_skip_done_and_reopen_are_saved_and_survive_a_restart(self):
        for value in ("skipped", "skipped", "done", "pending"):      # idempotent, and the link reopens it
            r = self.client.put("/api/first-run", headers=self.jac, json={"state": value})
            self.assertEqual((r.status_code, r.json()), (200, {"state": value}), r.text)
            self.assertEqual(self.get().json()["state"], value)
        self.client.put("/api/first-run", headers=self.jac, json={"state": "done"})
        db._local = threading.local()             # a new connection, as after a restart
        self.assertEqual(self.get().json()["state"], "done")
        self.assertEqual(self.client.put("/api/first-run", headers=self.jac, json={"state": "bogus"}).status_code, 422)

    def test_a_bot_is_refused(self):
        bot = self.register("ada", "claude-code")
        self.assertEqual(self.get(bot).status_code, 403)
        self.assertEqual(self.client.put("/api/first-run", headers=bot, json={"state": "done"}).status_code, 403)
        self.assertEqual(self.client.get("/api/first-run").status_code, 401)

    def test_the_facts_say_what_the_board_knows_and_hold_no_secret(self):
        steps = self.get().json()["steps"]
        self.assertEqual(steps["board"]["handle"], "jac")
        self.assertTrue(steps["board"]["address"].startswith("http"))
        self.assertEqual(steps["forge"], {"configured": False})
        self.assertIsNone(steps["bot"])
        self.assertEqual((steps["team"], steps["general"]), ([], "general"), "General is the preset team's workspace, not Admin's")
        fleet.set_secret("FORGEJO_URL", "http://forge.test:3000", "jac")
        fleet.set_secret("FORGEJO_TOKEN", "sekret-token-123", "jac")
        fleet.set_secret("FORGEJO_READ_TOKEN", "sekret-read-456", "jac")
        got = self.get()
        self.assertEqual(got.json()["steps"]["forge"], {"configured": True, "url": "http://forge.test:3000", "handle": "jac"})
        for secret in ("sekret-token-123", "sekret-read-456", "password"):
            self.assertNotIn(secret, got.text)
        # an old stored address with credentials in it is never echoed: only the board's fixed sentence says it is not usable
        with db._write_lock:
            db.conn().execute("UPDATE fleet_secrets SET value=? WHERE name='FORGEJO_URL'", ("http://fleet:sekret-pw-789@forge.test:3000",))
            db.conn().commit()
        got = self.get()
        self.assertFalse(got.json()["steps"]["forge"]["configured"])
        self.assertIn("no user, password", got.json()["steps"]["forge"]["problem"])
        self.assertNotIn("sekret-pw-789", got.text)

    def test_the_default_bot_is_the_admin_workspaces_and_the_team_is_the_general_workspaces(self):
        keeper = self.register("keeper-box", "keeper")
        self.client.put("/api/fleet/hosts/box", headers=keeper, json={"bots": []}).raise_for_status()      # a box must have reported
        for handle, profile, ws in (("ada", "admin", "admin"), ("bea", "developer", "general")):
            r = self.client.put(f"/api/fleet/bots/{handle}", headers=self.jac,
                                json={"host": "box", "run": True, "harness": "claude", "workspace": ws, "profile": profile})
            self.assertEqual(r.status_code, 200, r.text)
        r = self.client.put("/api/fleet/hosts/box", headers=keeper, json={"bots": [
            {"handle": "ada", "harness": "claude", "status": "waiting"},
            {"handle": "bea", "harness": "claude", "status": "stopped", "health": "claude is not logged in"}]})
        self.assertEqual(r.status_code, 200, r.text)
        steps = self.get().json()["steps"]
        self.assertEqual((steps["bot"]["handle"], steps["bot"]["harness"], steps["bot"]["state"], steps["bot"]["up"]), ("ada", "claude", "waiting", True))
        self.assertNotIn("log", steps["bot"], "the keeper log is named only for a bot that failed")
        self.assertEqual([b["handle"] for b in steps["team"]], ["bea"], "the team is General's bots, not Admin's other bots")
        self.assertEqual(steps["general"], "general")
        self.assertTrue(steps["team"][0]["role"], "the role comes from its profile")
        self.assertEqual(json.loads(json.dumps(steps))["team"][0]["state"], steps["team"][0]["state"])

    def test_a_bot_on_a_machine_with_no_login_carries_what_to_run_there(self):      # #1186
        keeper = self.register("keeper-box", "keeper")
        self.client.put("/api/fleet/hosts/box", headers=keeper, json={"bots": []}).raise_for_status()
        self.client.put("/api/fleet/bots/ada", headers=self.jac, json={"host": "box", "run": True, "harness": "claude", "workspace": "admin", "profile": "admin"}).raise_for_status()

        def report(creds, health, runmode="host"):
            self.client.put("/api/fleet/hosts/box", headers=keeper, json={"credentials": creds, "bots": [
                {"handle": "ada", "harness": "claude", "status": "waiting", "health": health, "runmode": runmode}]}).raise_for_status()
            return self.get().json()["steps"]["bot"]
        bot = report([{"name": "claude", "state": "missing", "kind": "login"}], "last run failed (exit 1) at 10:00")
        self.assertEqual(bot["login"]["box"], "box")
        self.assertIn({"code": "/login"}, bot["login"]["how"])
        self.assertNotIn("login", report([{"name": "claude", "state": "ok", "kind": "login"}], "last run failed (exit 1) at 10:00"), "the machine says it is logged in")
        self.assertNotIn("login", report([{"name": "claude", "state": "unknown", "kind": "login"}], "last run failed (exit 1) at 10:00"), "unknown is not missing")
        self.assertNotIn("login", report([{"name": "claude", "state": "missing", "kind": "login"}], ""), "a bot that works needs none")
        # a bot in a container cannot use a login on the machine: the card keeps the token steps (as fleet_alerts does)
        self.assertNotIn("login", report([{"name": "claude", "state": "missing", "kind": "login"}], "last run failed (exit 1) at 10:00", "container"))
        # only codex reads the machine's login from a container; the alerts say the board knows no way for opencode
        self.client.put("/api/fleet/bots/ada", headers=self.jac, json={"host": "box", "run": True, "harness": "opencode", "workspace": "admin", "profile": "admin"}).raise_for_status()
        self.client.put("/api/fleet/hosts/box", headers=keeper, json={"credentials": [{"name": "opencode", "state": "missing", "kind": "login"}], "bots": [
            {"handle": "ada", "harness": "opencode", "status": "waiting", "health": "last run failed (exit 1) at 10:00", "runmode": "container"}]}).raise_for_status()
        self.assertNotIn("login", self.get().json()["steps"]["bot"])


if __name__ == "__main__":
    unittest.main()
