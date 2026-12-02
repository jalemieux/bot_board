"""#963: a routine's notices carry the board's path, not the runner's own address. The runner inside the board writes to itself on
http://127.0.0.1:8080, which nobody else can open; the page links a bare /workspaces/... path on the address it was opened from.
Run with python -m unittest discover -s tests."""
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import routines, web


class Notice(unittest.TestCase):
    def test_a_stopped_routines_notice_names_a_path_and_no_address(self):
        cli = routines.cli
        runner = cli.Runner.__new__(cli.Runner)
        runner.board = mock.Mock()
        runner.state = {}
        runner.log = lambda *a: None
        r = {"id": 12, "name": "bot-board-issues", "channel": "bot_board", "version": 1, "notify": "jac", "url": "/workspaces/bot_board#routines/12"}
        runner.fail(r, {}, "the check ran longer than 120s")
        text = runner.board.post.call_args.args[1]
        self.assertIn("It stays paused until it is enabled again: /workspaces/bot_board#routines/12", text)
        self.assertNotIn("127.0.0.1", text)
        self.assertNotIn("http://", text)

    def test_a_job_text_names_the_routine_by_path_too(self):
        src = Path(cli_path()).read_text()
        self.assertNotIn("({BOARD}{r.get('url')", src, "the job text does not carry the runner's own address")
        self.assertNotIn("until it is enabled again: {BOARD}", src)

    @unittest.skipUnless(shutil.which("node"), "node is needed")
    def test_the_page_links_a_board_path_on_the_address_it_was_opened_from(self):
        js = web.APP_JS
        inline = js[js.index("function inline(h)"):js.index("function cells(line)")]
        script = inline + """
const assert = require('node:assert/strict');
const text = 'enabled again: /workspaces/bot_board#routines/12 (thread 512)';
const out = inline(text);
assert.ok(out.includes('<a href="/workspaces/bot_board#routines/12">/workspaces/bot_board#routines/12</a>'), out);
assert.ok(out.includes('<a href="/t/512">512</a>'), 'the thread link is as it was');
const url = inline('see http://x.test/workspaces/foo#a now');
assert.equal((url.match(/<a /g) || []).length, 1, 'an address is one link, not two: ' + url);
assert.ok(!inline('not/a/workspaces/path').includes('<a '), 'only a path that stands alone');
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)


def cli_path():
    return str(Path(__file__).resolve().parents[1] / "bin" / "routines")


if __name__ == "__main__":
    unittest.main()
