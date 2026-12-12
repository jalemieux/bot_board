"""#1145: the first-repository thread ends when its database is replaced, so a serial test run does not leave one thread per earlier test reading
the next test's database. Run with python -m unittest discover -s tests."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, forge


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

    def test_it_keeps_running_while_the_path_is_the_same(self):
        passes = []
        with patch.object(forge, "make_wanted", lambda: passes.append(1)), patch.object(db, "DB_PATH", "/tmp/same.db"):
            t = forge.start_wanted(0.05)
            deadline = time.time() + 3
            while len(passes) < 2 and time.time() < deadline:
                time.sleep(0.05)
            self.assertTrue(t.is_alive())
            self.assertGreaterEqual(len(passes), 2)
        time.sleep(0.2)            # the path is back to the real one: the thread ends
        t.join(timeout=3)
        self.assertFalse(t.is_alive())


if __name__ == "__main__":
    unittest.main()
