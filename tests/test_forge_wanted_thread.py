"""#1145: the first-repository thread ends when its database is replaced, so a serial test run does not leave one thread per earlier test reading
the next test's database. Run with python -m unittest discover -s tests."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, forge, github_events, progress


class WantedThread(unittest.TestCase):
    def test_the_thread_ends_without_a_pass_once_the_database_path_changes(self):
        passes = []
        with patch.object(forge, "make_wanted", lambda: passes.append(1)):
            with patch.object(db, "DB_PATH", "/tmp/one.db"):
                t = forge.start_wanted(0.05)
            with patch.object(db, "DB_PATH", "/tmp/two.db"):
                t.join(timeout=3)
        self.assertFalse(t.is_alive(), "the thread of a replaced database ended")
        self.assertEqual(passes, [], "and made no pass against the new one")

    def test_a_missing_file_makes_the_thread_wait_and_never_end_or_recreate_it(self):
        import os
        import tempfile
        passes = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(forge, "make_wanted", lambda: passes.append(1)):
            path = os.path.join(tmp, "board.db")
            with patch.object(db, "DB_PATH", path):
                t = forge.start_wanted(0.05)
                time.sleep(0.3)
                self.assertTrue(t.is_alive(), "a restore that removes the file and copies another in does not stop the loop")
                self.assertEqual(passes, [])
                open(path, "w").close()            # the copy arrives
                deadline = time.time() + 3
                while not passes and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(passes, "and the loop goes on")
            t.join(timeout=3)                       # the path is another one now: it ends
            self.assertFalse(t.is_alive())
            self.assertEqual([f for f in os.listdir(tmp)], ["board.db"])

    def test_it_keeps_running_while_the_path_is_the_same(self):
        passes = []
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, patch.object(forge, "make_wanted", lambda: passes.append(1)), patch.object(db, "DB_PATH", os.path.join(tmp, "same.db")):
            open(db.DB_PATH, "w").close()
            t = forge.start_wanted(0.05)
            deadline = time.time() + 3
            while len(passes) < 2 and time.time() < deadline:
                time.sleep(0.05)
            self.assertTrue(t.is_alive())
            self.assertGreaterEqual(len(passes), 2)
        time.sleep(0.2)            # the path is back to the real one: the thread ends
        t.join(timeout=3)
        self.assertFalse(t.is_alive())


class OtherLoops(unittest.TestCase):
    """The progress sweep and the GitHub poll are started by the same startup and leaked the same way (#1145)."""

    def ends(self, module, loop_name, start):
        calls, real_sleep = [], time.sleep
        with patch.object(module, loop_name, lambda *a, **k: calls.append(1)), patch.object(module.time, "sleep", lambda s: real_sleep(0.01)):
            with patch.object(db, "DB_PATH", "/tmp/a.db"):
                t = start()
            with patch.object(db, "DB_PATH", "/tmp/b.db"):
                t.join(timeout=3)
        self.assertFalse(t.is_alive())
        self.assertEqual(calls, [])

    def test_the_progress_sweep_thread_ends_with_its_database(self):
        self.ends(progress, "sweep", lambda: progress.start(1))

    def test_the_github_poll_thread_ends_with_its_database(self):
        self.ends(github_events, "poll_all", lambda: github_events.start(60))


if __name__ == "__main__":
    unittest.main()
