"""#1188: `bot ps` prints its table with `column` when the box has it and from python when it does not (a minimal Linux has none).
Run with python -m unittest discover -s tests."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BOT = str(Path(__file__).resolve().parents[1] / "bin" / "bot")


class PsTable(unittest.TestCase):
    def run_ps(self, with_column):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        state = home / ".config/bot_board/bots"
        for h, harness in (("ann", "claude"), ("bartholomew", "codex")):
            (state / h).mkdir(parents=True)
            (state / h / "harness").write_text(harness + "\n"); (state / h / "workspace").write_text("general\n")
        bindir = home / "bin"; bindir.mkdir()
        for tool in ("bash", "python3", "cat", "date", "tr", "cut", "ls", "sort", "basename", "dirname", "sed", "awk", "grep", "head", "tail", "wc", "git", "env", "rm", "mkdir") + (("column",) if with_column else ()):
            real = shutil.which(tool)
            if real: (bindir / tool).symlink_to(real)
        env = {"HOME": str(home), "BOT_CONFIG": str(home / "missing"), "PATH": str(bindir)}
        r = subprocess.run(["/bin/bash", BOT, "ps", "-a"], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_the_table_is_printed_with_and_without_column(self):
        for with_column in (True, False):
            out = self.run_ps(with_column)
            self.assertTrue(out[0].split()[:3] == ["HANDLE", "HARNESS", "STATUS"], (with_column, out))
            self.assertEqual(sorted(l.split()[0] for l in out[1:]), ["ann", "bartholomew"], (with_column, out))
            cols = {l.index("claude") for l in out if "claude" in l} | {l.index("HARNESS") for l in out[:1]}
            self.assertEqual(len(cols), 1, "the columns line up: %r" % out)


if __name__ == "__main__":
    unittest.main()
