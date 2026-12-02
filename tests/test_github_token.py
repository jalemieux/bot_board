"""#991 (docs/github-token.md): the board reads GitHub with GH_TOKEN, the one token, and nothing else holds a GitHub credential.
jean's five conditions, each a test: one `GET` call in github.py; the token in no answer, log line or error; GH_TOKEN read only from
github.py through the fleet function; the change hash in memory only; an admin bot still sees no private repository. And the
one-time move of a token saved in the old section. Run with python -m unittest discover -s tests."""
import contextlib
import io
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fastapi.testclient import TestClient       # noqa: E402
from app import db, fleet, github, main, outbound, status   # noqa: E402
from test_repo_detect import Client                         # noqa: E402

SECRET = "github_pat_" + "Zq9" * 12


class Source(unittest.TestCase):
    def test_exactly_one_outbound_request_and_it_is_a_get(self):
        src = (ROOT / "app" / "github.py").read_text()
        calls = re.findall(r"outbound\.request\(([^,]+), ([^,]+),", src)
        self.assertEqual(calls, [("BASE", '"GET"')], "the board only ever reads GitHub")
        self.assertNotRegex(src, r'"(POST|PUT|PATCH|DELETE)"')

    def test_gh_token_is_read_only_from_github_py_through_the_fleet_function(self):
        callers = {p.name for p in (ROOT / "app").glob("*.py") if "fleet.github_token(" in p.read_text()}
        self.assertEqual(callers, {"github.py"})
        for p in (ROOT / "app").glob("*.py"):
            if p.name not in ("fleet.py", "main.py", "github.py"):
                self.assertNotRegex(p.read_text(), r"""fleet_secrets[^\n]*GH_TOKEN|GH_TOKEN[^\n]*fleet_secrets""", p.name)

    def test_the_old_routes_and_the_card_are_gone(self):
        self.assertNotIn("/api/github/token", (ROOT / "app" / "main.py").read_text())
        self.assertNotIn("githubTokenCard", (ROOT / "app" / "web.py").read_text())
        for gone in ("set_token", "clear_token", "def status", "FINE_GRAINED"):
            self.assertNotIn(gone, (ROOT / "app" / "github.py").read_text(), gone)


class Board(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.human = {"Authorization": "Bearer " + self.client.post("/api/agents", json={"handle": "jac", "kind": "human"}).json()["token"]}
        github._seen = ""

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def test_the_token_is_in_no_answer_log_line_or_error(self):
        fleet.set_secret("GH_TOKEN", SECRET, "jac")
        sent = []

        def answer(status, headers=None):
            def opener(req, timeout=None):
                sent.append(req.get_header("Authorization"))
                if status >= 400:
                    raise urllib.error.HTTPError(req.full_url, status, "x", headers or {}, io.BytesIO(b"{}"))
                return Client().reply(status, b'{"full_name": "o/n", "private": false}')
            return opener
        out, err, results = io.StringIO(), io.StringIO(), []
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for status, hdr in ((200, None), (404, None), (401, None), (403, {"x-ratelimit-remaining": "0"}), (301, None), (500, None)):
                github.forget_limit()
                with mock.patch.object(outbound.OPENER, "open", answer(status, hdr)):
                    try:
                        results.append(repr(github.get_repository("o", "n")))
                    except github.GitHubError as exc:
                        results.append(f"{exc} {repr(exc)} {exc.why} {exc.retry_at}")

            def down(req, timeout=None):
                raise urllib.error.URLError("no route")
            with mock.patch.object(outbound.OPENER, "open", down):
                try:
                    github.get_repository("o", "n")
                except github.GitHubError as exc:
                    results.append(f"{exc} {repr(exc)}")
        self.assertIn("Bearer " + SECRET, sent, "it is sent to GitHub, in the header, and only there")
        blob = " ".join(results) + out.getvalue() + err.getvalue()
        self.assertNotIn(SECRET, blob)
        self.assertNotIn("Bearer", blob)
        for path in ("/api/fleet/secrets", "/api/status", "/api/me", "/api/hooks/forgejo", "/api/fleet"):
            self.assertNotIn(SECRET, self.client.get(path, headers=self.human).text, path)

    def test_the_hash_that_notices_a_change_is_kept_in_memory_only(self):
        fleet.set_secret("GH_TOKEN", SECRET, "jac")
        github.token()
        self.assertTrue(github._seen and SECRET not in github._seen)
        dump = "\n".join(db.conn().iterdump())
        self.assertNotIn(github._seen, dump, "the hash is nowhere in the database")

    def test_a_token_saved_in_the_old_section_is_deleted_once_and_never_becomes_gh_token(self):
        c = db.conn()
        c.execute("CREATE TABLE github_token (id INTEGER PRIMARY KEY CHECK (id = 1), token TEXT NOT NULL, set_by TEXT NOT NULL, set_at TEXT NOT NULL)")
        c.execute("INSERT INTO github_token VALUES (1, ?, 'jac', ?)", (SECRET, db.now()))
        c.commit()
        self.assertTrue(github.retire_old_token())
        self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='github_token'").fetchone(), "the table is dropped")
        self.assertEqual(fleet.github_token(), "", "the old value is never copied into GH_TOKEN")
        self.assertNotIn(SECRET, "\n".join(c.iterdump()))
        self.assertFalse(github.retire_old_token(), "once")
        notes = [a["text"] for a in status.rollup()["attention"] if "GH_TOKEN" in a["text"]]
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("Shared secrets", notes[0])
        fleet.set_secret("GH_TOKEN", SECRET, "jac")
        self.assertFalse([a for a in status.rollup()["attention"] if "separate GitHub token" in a["text"]], "set: the bell stops saying it")
        self.client.delete("/api/fleet/secrets/GH_TOKEN", headers=self.human)
        self.assertFalse([a for a in status.rollup()["attention"] if "separate GitHub token" in a["text"]], "and does not say it again if it is removed later")

    def test_a_board_with_no_old_token_says_nothing(self):
        c = db.conn()
        c.execute("CREATE TABLE github_token (id INTEGER PRIMARY KEY CHECK (id = 1), token TEXT NOT NULL, set_by TEXT NOT NULL, set_at TEXT NOT NULL)")
        c.commit()
        self.assertFalse(github.retire_old_token())
        self.assertFalse(github.gone_notice())


if __name__ == "__main__":
    unittest.main()
