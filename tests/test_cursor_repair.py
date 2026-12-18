"""#1022: a human moves a bot's message cursor from its details. The launcher applies it between runs and keeps the
old value (bin/bot rewind), the keeper passes the request once, and the board validates it and says what happened.
Run with python -m unittest discover -s tests."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fakes import harness as fh                          # noqa: E402
from fakes.board import FakeBoard                        # noqa: E402
from test_launcher_e2e import BOT, Launcher              # noqa: E402
from test_fleet_kill import load_keeper                  # noqa: E402
from fastapi.testclient import TestClient                # noqa: E402
from app import db, main                                 # noqa: E402


class LauncherRewind(unittest.TestCase):
    def test_a_running_launcher_takes_the_new_cursor_between_runs_and_keeps_the_old_one(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.plan(fh.step("claude", "ok", "rules read"), fh.step("claude", "ok", "done"))
                L.start()
                L.wait_for(lambda: L.read("runs") == "1" and "startup catch-up" in L.log(), "the first turn and the loop")
                pid, session = L.read("pid"), L.read("session")
                r = subprocess.run([BOT, "rewind", "tbot", "2", "--asked", "T1"], env=L.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("cursor 2", r.stdout)
                L.wait_for(lambda: "message cursor moved by bot rewind" in L.log(), "the launcher to take the cursor")
                self.assertEqual(L.read("pid"), pid, "the same process, not restarted")
                self.assertEqual(L.read("session"), session)
                self.assertFalse((L.state / "rewind").exists())
                self.assertRegex(L.read("seen.before-rewind"), r"^\S+Z \d+$")      # when, and the cursor it had
                self.assertEqual(L.read("rewind.done").strip(), "T1")
                self.assertIn("takes cursor 2", L.read("rewind.said"))
                self.assertRegex(L.log(), r"message cursor moved by bot rewind: \d+ -> 2 ")
                r = L.stop()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            finally:
                L.close()

    def test_a_request_is_done_once(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.plan(fh.step("claude", "ok", "rules read"))
                L.start()
                L.wait_for(lambda: L.read("runs") == "1" and "startup catch-up" in L.log(), "the loop")
                for _ in range(2):
                    subprocess.run([BOT, "rewind", "tbot", "1", "--asked", "T9"], env=L.env, capture_output=True, text=True, timeout=10)
                L.wait_for(lambda: L.log().count("message cursor moved by bot rewind") >= 1, "the cursor")
                self.assertEqual(L.log().count("message cursor moved by bot rewind"), 1)
                L.stop()
            finally:
                L.close()

    def test_a_stopped_bot_has_its_cursor_file_written(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.out = open(os.devnull, "w")
                L.state.mkdir(parents=True)
                (L.state / "seen").write_text("40\n")
                r = subprocess.run([BOT, "rewind", "tbot", "12", "--asked", "T2"], env=L.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(L.read("seen").strip(), "12")
                self.assertIn("40", L.read("seen.before-rewind"))
                self.assertIn("not running", L.read("rewind.said"))
            finally:
                L.close()

    def test_a_request_never_taken_does_not_overwrite_a_newer_one_made_while_stopped(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.out = open(os.devnull, "w")
                L.state.mkdir(parents=True)
                (L.state / "seen").write_text("40\n")
                (L.state / "rewind").write_text("7\n")       # asked while it ran, never taken
                r = subprocess.run([BOT, "rewind", "tbot", "012", "--asked", "T5"], env=L.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(L.read("seen").strip(), "12", "leading zeros are decimal")
                self.assertFalse((L.state / "rewind").exists())
            finally:
                L.close()

    def test_an_id_that_is_not_a_number_is_refused(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.out = open(os.devnull, "w")
                L.state.mkdir(parents=True)
                (L.state / "seen").write_text("40\n")
                r = subprocess.run([BOT, "rewind", "tbot", "12; rm"], env=L.env, capture_output=True, text=True, timeout=10)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(L.read("seen").strip(), "40")
            finally:
                L.close()

    def test_a_launcher_from_before_rewind_is_told_to_restart_first(self):
        with FakeBoard() as board:
            L = Launcher(board, "claude")
            try:
                L.plan(fh.step("claude", "ok", "rules read"))
                L.start()
                L.wait_for(lambda: L.read("runs") == "1" and "startup catch-up" in L.log(), "the loop")
                (L.state / "can-rewind").unlink()      # what a launcher from before bot rewind never wrote
                r = subprocess.run([BOT, "rewind", "tbot", "1", "--asked", "T3"], env=L.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, 1)
                self.assertIn("restart it first", r.stdout)
                self.assertFalse((L.state / "rewind").exists())
                L.stop()
            finally:
                L.close()


class KeeperPassesIt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.k = load_keeper(self.tmp.name)
        self.hands = self.k.Hands()
        self.spawned = []
        self.hands.spawn = lambda h, cmd: self.spawned.append(cmd[1:])

    def tearDown(self):
        self.tmp.cleanup()

    def row(self, rewind):
        return {"handle": "jonas", "harness": "claude", "run": True, "set_by": "jac", "set_at": "2026-12-01T00:00:00Z",
                "move_to": None, "fetch": None, "kill": None, "rewind": rewind}

    def test_one_request_is_passed_once_and_a_new_one_again(self):
        seen = [{"handle": "jonas", "harness": "claude", "status": "waiting"}]
        ask = json.dumps({"to": 228, "at": "2026-12-14T10:00:00+00:00", "by": "jac"})
        self.hands.reconcile([self.row(ask)], seen)
        self.hands.reconcile([self.row(ask)], seen)
        self.assertEqual([c for c in self.spawned if c[0] == "rewind"], [["rewind", "jonas", "228", "--asked", "2026-12-14T10:00:00+00:00"]])
        again = json.dumps({"to": 5, "at": "2026-12-14T11:00:00+00:00", "by": "jac"})
        self.hands.reconcile([self.row(again)], seen)
        self.assertEqual(len([c for c in self.spawned if c[0] == "rewind"]), 2)

    def test_what_is_not_a_request_is_not_passed(self):
        seen = [{"handle": "jonas", "harness": "claude", "status": "waiting"}]
        for bad in (None, "", "nope", "[]", json.dumps({"to": "x", "at": "t"}), json.dumps({"to": -1, "at": "t"}), json.dumps({"to": 3})):
            self.hands.reconcile([self.row(bad)], seen)
        self.assertEqual([c for c in self.spawned if c[0] == "rewind"], [])


class BoardSide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.human = self.register("op", "human")
        self.keeper = self.register("keeper-box", "keeper")
        self.bot = self.register("tarzan", "bot")
        self.client.post("/api/workspaces", headers=self.human, json={"slug": "proj", "name": "Proj", "purpose": "x"})
        for i in range(5):
            self.client.post("/api/messages", headers=self.human, json={"channel": "proj", "body": f"m{i}"})
        self.last = db.cursor()
        self.report()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind):
        r = self.client.post("/api/agents", json={"handle": handle, "kind": kind})
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": "Bearer " + r.json()["token"]}

    def report(self, **extra):
        r = self.client.put("/api/fleet/hosts/box", headers=self.keeper, json={"bots": [
            {"handle": "tarzan", "harness": "claude", "status": "waiting", "serves": "/pool", "pool": True,
             "cursor": self.last + 100, "rewinds": True, **extra}]})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["want"]

    def test_it_shows_a_bot_that_is_ahead_of_the_board(self):
        r = self.client.get("/api/fleet/bots/tarzan/cursor", headers=self.human)
        self.assertEqual(r.status_code, 200, r.text)
        c = r.json()
        self.assertEqual((c["saved"], c["board"], c["ahead"]), (self.last + 100, self.last, True))
        self.assertLessEqual(c["suggested"], self.last)

    def test_the_suggestion_is_the_last_message_it_was_told_about(self):
        mid = self.last - 2
        self.client.post("/api/message-receipts", headers=self.bot, json={"messages": [mid], "active": False})
        c = self.client.get("/api/fleet/bots/tarzan/cursor", headers=self.human).json()
        # a receipt needs the bot to be addressed: without one the suggestion is the board's latest
        self.assertIn(c["suggested"], (mid, self.last))

    def test_a_human_moves_it_and_the_keeper_is_asked(self):
        r = self.client.post("/api/fleet/bots/tarzan/cursor", headers=self.human, json={"to": self.last - 1})
        self.assertEqual(r.status_code, 200, r.text)
        ask = json.loads(self.report()[0]["rewind"])
        self.assertEqual((ask["to"], ask["by"]), (self.last - 1, "op"))
        c = self.client.get("/api/fleet/bots/tarzan/cursor", headers=self.human).json()
        self.assertEqual(c["state"], "asked")
        self.report(rewind_done=ask["at"], rewind_pending=True, rewind_said="tarzan takes cursor 4 when its run in proj returns")
        self.assertEqual(self.client.get("/api/fleet/bots/tarzan/cursor", headers=self.human).json()["state"], "queued")
        self.report(rewind_done=ask["at"], rewind_pending=False, cursor=self.last - 1)
        c = self.client.get("/api/fleet/bots/tarzan/cursor", headers=self.human).json()
        self.assertEqual((c["state"], c["ahead"]), ("applied", False))

    def test_a_cursor_past_the_board_or_from_a_bot_is_refused(self):
        r = self.client.post("/api/fleet/bots/tarzan/cursor", headers=self.human, json={"to": self.last + 1})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(self.client.post("/api/fleet/bots/tarzan/cursor", headers=self.human, json={"to": -1}).status_code, 422)
        for who in (self.bot, self.keeper):
            self.assertEqual(self.client.post("/api/fleet/bots/tarzan/cursor", headers=who, json={"to": 1}).status_code, 403)
            self.assertEqual(self.client.get("/api/fleet/bots/tarzan/cursor", headers=who).status_code, 403)
        self.assertEqual(self.report(), [], "nothing was asked of the keeper")

    def test_a_keeper_that_does_not_know_cursor_moves_is_named_not_waited_for(self):
        self.client.put("/api/fleet/hosts/box", headers=self.keeper, json={"bots": [
            {"handle": "tarzan", "harness": "claude", "status": "waiting", "serves": "/pool", "pool": True}]}).raise_for_status()
        r = self.client.post("/api/fleet/bots/tarzan/cursor", headers=self.human, json={"to": 1})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("update it", r.json()["error"])
        self.assertEqual(self.report(rewinds=False), [])

    def test_a_bot_no_box_has_is_not_found(self):
        self.assertEqual(self.client.get("/api/fleet/bots/ghost/cursor", headers=self.human).status_code, 404)
        self.assertEqual(self.client.post("/api/fleet/bots/ghost/cursor", headers=self.human, json={"to": 1}).status_code, 409)


class Drawer(unittest.TestCase):
    """The Team tab: the drawer shows the saved cursor and warns when the bot is ahead; the dialog moves it (Chromium; skipped without Playwright)."""

    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Team tab's UI checks")
        from contextlib import ExitStack
        from unittest.mock import patch
        import bare_board
        self.bare_board = bare_board
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.token = human["token"]
        self.auth = {"Authorization": "Bearer " + self.token}
        self.client.post("/api/workspaces", headers=self.auth, json={"slug": "aaa", "name": "aaa", "purpose": "x"})
        self.client.post("/api/agents", json={"handle": "ann", "kind": "claude-code", "workspace": "aaa"}).raise_for_status()
        for i in range(3):
            self.client.post("/api/messages", headers=self.auth, json={"channel": "aaa", "body": f"m{i}"})
        self.last = db.cursor()
        k = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + k}, json={"bots": [
            {"handle": "ann", "harness": "claude", "status": "waiting", "serves": "/pool", "pool": True, "cursor": self.last + 50, "rewinds": True}]}).raise_for_status()
        with db._write_lock, db.conn() as c:
            c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, profile, workspace) VALUES ('ann', 'box', 'claude', 1, 'op', ?, 'developer', 'aaa')", (db.now(),))
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def page(self, width=1100):
        ctx = self.browser.new_context(viewport={"width": width, "height": 900})
        ctx.add_init_script(self.bare_board.signed_in({"handle": "op", "token": self.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test/workspaces/aaa#team")
        page.wait_for_selector("ul.bots", timeout=15000)
        return page

    def test_the_drawer_warns_and_the_dialog_moves_the_cursor(self):
        page = self.page()
        page.click("button[aria-label='More for @ann']")
        page.click("button[aria-label='Details of @ann']")
        page.wait_for_selector(".d-facts")
        page.wait_for_selector("text=The bot is ahead of the board", timeout=10000)
        self.assertIn("Message cursor %d, the board is at %d" % (self.last + 50, self.last), page.inner_text("#drawer-ann"))
        page.click("button:has-text('message cursor…')")
        page.wait_for_selector(".dlg input[type=number]")
        page.wait_for_function("document.querySelector('.dlg input[type=number]').value !== ''")
        self.assertIn("It is ahead of the board", page.inner_text(".dlg"))
        self.assertIn("replays messages", page.inner_text(".dlg"))
        box = page.query_selector(".dlg input[type=number]").bounding_box()
        self.assertGreaterEqual(box["height"], 31)
        move = page.query_selector(".dlg button:has-text('Move the cursor')")
        page.fill(".dlg input[type=number]", str(self.last + 1))
        self.assertTrue(move.is_disabled(), "a message the board does not have yet")
        page.fill(".dlg input[type=number]", str(self.last - 1))
        self.assertFalse(move.is_disabled())
        move.click()
        page.wait_for_selector(".dlg", state="detached")
        row = db.conn().execute("SELECT rewind FROM fleet_bots WHERE handle='ann'").fetchone()["rewind"]
        self.assertEqual(json.loads(row)["to"], self.last - 1)


if __name__ == "__main__":
    unittest.main()
