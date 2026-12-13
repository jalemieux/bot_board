"""#1014: deploy/host-bots, how a machine says yes once to bots that run directly on it. `on` writes a line `*`, `off` removes the
file, `install` asks once and only on a machine with a container runtime, and never without a terminal. Run with python -m unittest
discover -s tests."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "host-bots"


class HostBotsScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfgdir = Path(self.tmp.name) / ".config" / "bot_board"
        self.cfg = self.cfgdir / "config"
        self.file = self.cfgdir / "host-bots-allowed"

    def run_script(self, mode, env=None, tty=None):
        e = {"PATH": os.environ["PATH"], "HOME": self.tmp.name, "BOT_CONFIG": str(self.cfg), "BOT_TTY": tty or "/nonexistent"}
        e.update(env or {})
        return subprocess.run(["bash", str(SCRIPT), mode], capture_output=True, text=True, env=e, timeout=30)

    def with_runtime(self):
        self.cfgdir.mkdir(parents=True, exist_ok=True)
        self.cfg.write_text('BOT_RUNTIME="docker"\n')

    def test_on_writes_a_star_once_and_off_removes_the_file(self):
        r = self.run_script("on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.file.read_text(), "*\n")
        self.assertEqual(oct(self.file.stat().st_mode & 0o777), "0o600")
        self.run_script("on")
        self.assertEqual(self.file.read_text(), "*\n", "twice writes one line")
        self.assertIn("every bot", self.run_script("status").stderr)
        r = self.run_script("off")
        self.assertFalse(self.file.exists())
        self.assertIn("no bot runs directly", r.stderr)
        self.assertIn("no bot may run directly", self.run_script("status").stderr)

    def test_off_prints_the_lines_it_removes(self):
        self.cfgdir.mkdir(parents=True)
        self.file.write_text("mira\n*\n")
        r = self.run_script("off")
        self.assertIn("removing from", r.stderr)
        self.assertIn("  mira", r.stderr)
        self.assertIn("  *", r.stderr)
        self.assertFalse(self.file.exists())

    def test_on_keeps_the_handles_already_named(self):
        self.cfgdir.mkdir(parents=True)
        self.file.write_text("mira\n")
        self.run_script("on")
        self.assertEqual(self.file.read_text(), "mira\n*\n")
        self.file.write_text("mira\n")
        self.assertIn("only the bots named", self.run_script("status").stderr)

    def test_install_asks_nothing_and_writes_nothing_on_a_machine_with_no_runtime(self):
        r = self.run_script("install", {"BOT_BOARD_HOST_BOTS": "1"})
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(self.file.exists())

    def test_install_with_no_terminal_says_no_and_does_not_hang(self):
        self.with_runtime()
        r = self.run_script("install")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.file.exists())
        self.assertIn("bot_board host-bots on", r.stderr, "it says how to allow it later")

    def test_install_takes_the_switch_and_a_typed_answer(self):
        self.with_runtime()
        self.assertEqual(self.run_script("install", {"BOT_BOARD_HOST_BOTS": "0"}).returncode, 0)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.run_script("install", {"BOT_BOARD_HOST_BOTS": "1"}).returncode, 0)
        self.assertEqual(self.file.read_text(), "*\n")
        self.run_script("off")
        tty = Path(self.tmp.name) / "tty"
        tty.write_text("n\n")
        self.run_script("install", tty=str(tty))
        self.assertFalse(self.file.exists(), "a no writes nothing")
        tty.write_text("yes\n")
        r = self.run_script("install", tty=str(tty))
        self.assertIn("May bots run directly on this machine?", r.stderr)
        self.assertEqual(self.file.read_text(), "*\n")
        tty.write_text("maybe\n")
        self.run_script("off")
        self.assertEqual(self.run_script("install", tty=str(tty)).returncode, 2)

    def test_install_never_asks_over_a_file_that_already_says_something(self):
        self.with_runtime()
        self.file.write_text("mira\n")
        r = self.run_script("install", {"BOT_BOARD_HOST_BOTS": "1"})
        self.assertEqual(self.file.read_text(), "mira\n")
        self.assertIn("left as it is", r.stderr)

    def test_a_bad_mode_is_refused(self):
        self.assertEqual(self.run_script("nonsense").returncode, 2)


if __name__ == "__main__":
    unittest.main()
