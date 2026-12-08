"""#1039: deploy/doctor says which board and which Forgejo are on this box and prints the board's own rows of GET /api/forge/check, with the fix
for each wrong one. Read only; the token reaches curl by standard input. A local server stands in for the board and a fake `docker` for Docker."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCTOR = ROOT / "deploy" / "doctor"
ROWS_OK = [{"name": n, "state": "ok", "detail": n + " fine", "fix": ""} for n in ("address", "token", "reach", "login", "repositories", "webhook")]


class Board:
    def __init__(self, rows):
        self.rows, self.seen = rows, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.seen.append((self.path, self.headers.get("Authorization")))
                if self.path == "/healthz":
                    body = b'{"ok": true, "version": "dev"}'
                elif self.path == "/api/forge/check":
                    if self.headers.get("Authorization") != "Bearer human-token":
                        self.send_response(403); self.end_headers(); return
                    body = json.dumps({"ok": all(r["state"] == "ok" for r in outer.rows), "checks": outer.rows}).encode()
                else:
                    self.send_response(404); self.end_headers(); return
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown(); self.server.server_close()


class Doctor(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(); self.addCleanup(self.home.cleanup)
        self.bin = Path(self.home.name) / "bin"; self.bin.mkdir()

    def docker(self, ps):
        f = self.bin / "docker"
        f.write_text("#!/bin/sh\n[ \"$1\" = info ] && exit 0\n[ \"$1\" = ps ] && printf '%s\\n' " + " ".join("'%s'" % l for l in ps) + "\nexit 0\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)

    def run_doctor(self, board, token="human-token", **env):
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.home.name, "BOARD": board, "BOARD_HUMAN_TOKEN": token, **env}
        return subprocess.run(["bash", str(DOCTOR), "forge"], capture_output=True, text=True, env=e, timeout=60)

    def test_all_rows_ok_exits_zero_and_names_the_board_and_forgejo_here(self):
        b = Board(ROWS_OK); self.addCleanup(b.stop)
        port = b.url.rsplit(":", 1)[1]
        self.docker([f"botboard-board-1 bot_board:latest 0.0.0.0:{port}->8080/tcp", "botboard-forgejo-1 codeberg.org/forgejo/forgejo:17 0.0.0.0:3000->3000/tcp"])
        r = self.run_doctor(b.url)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("it is the container botboard-board-1", r.stdout)
        self.assertIn("forgejo: the container botboard-forgejo-1", r.stdout)
        self.assertIn("the Forgejo is wired into the board", r.stdout)
        self.assertIn("repair would run deploy/forge-setup against the Compose Forgejo".replace("repair would run", "bot_board repair forge would run"), r.stdout)
        self.assertEqual([a for p, a in b.seen if p == "/api/forge/check"], ["Bearer human-token"])

    def test_a_wrong_row_is_shown_with_its_fix_and_exits_one(self):
        rows = [dict(r) for r in ROWS_OK]
        rows[3] = {"name": "login", "state": "wrong", "detail": "Forgejo refused FORGEJO_TOKEN (401).", "fix": "Run bot_board repair forge to make a new one."}
        rows[5] = {"name": "webhook", "state": "unknown", "detail": "no delivery yet", "fix": ""}
        b = Board(rows); self.addCleanup(b.stop)
        self.docker([])
        r = self.run_doctor(b.url)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("WRONG  login", r.stdout); self.assertIn("fix: Run bot_board repair forge", r.stdout)
        self.assertIn("?      webhook", r.stdout)
        self.assertIn("something is not wired", r.stdout)
        self.assertIn("forgejo: none found on this box", r.stdout)

    def test_a_row_that_cannot_be_checked_yet_does_not_fail_the_doctor(self):
        rows = [dict(r) for r in ROWS_OK]
        rows[5] = {"name": "webhook", "state": "unknown", "detail": "no delivery yet", "fix": ""}
        b = Board(rows); self.addCleanup(b.stop)
        self.docker([])
        r = self.run_doctor(b.url)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("?      webhook", r.stdout); self.assertIn("nothing is wrong", r.stdout)

    def test_a_native_forgejo_is_found_and_a_board_that_does_not_answer_exits_two(self):
        b = Board(ROWS_OK); self.addCleanup(b.stop)
        ini = Path(self.home.name) / ".bot_board" / "forgejo" / "work" / "custom" / "conf"; ini.mkdir(parents=True); (ini / "app.ini").write_text("x")
        (Path(self.home.name) / ".bot_board" / "board").mkdir()
        self.docker([])
        r = self.run_doctor(b.url)
        self.assertIn("forgejo: a native one", r.stdout); self.assertIn("board: a process on this box", r.stdout)
        r = self.run_doctor("http://127.0.0.1:9")
        self.assertEqual(r.returncode, 2); self.assertIn("no board answers", r.stdout + r.stderr)

    def test_a_token_with_a_quote_or_newline_never_reaches_the_curl_config(self):
        b = Board(ROWS_OK); self.addCleanup(b.stop)
        self.docker([])
        r = self.run_doctor(b.url, token='x"\nurl = "http://evil.example/')
        self.assertEqual(r.returncode, 2)
        self.assertIn("characters a board token does not have", r.stdout + r.stderr)
        self.assertEqual([p for p, _ in b.seen if p == "/api/forge/check"], [])

    def test_a_token_the_board_refuses_is_said_and_never_printed(self):
        b = Board(ROWS_OK); self.addCleanup(b.stop)
        self.docker([])
        r = self.run_doctor(b.url, token="a-bad-token")
        self.assertEqual(r.returncode, 2)
        self.assertIn("refused the check", r.stdout + r.stderr)
        self.assertNotIn("a-bad-token", r.stdout + r.stderr)


class SignIn(unittest.TestCase):
    """Without a token the doctor asks for a handle; it looks the handle up first and registers nobody."""
    def test_an_unknown_handle_is_refused_without_a_post(self):
        seen = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(("GET", self.path))
                body = b'{"ok": true}' if self.path == "/healthz" else b""
                self.send_response(200 if body else 404); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

            def do_POST(self):
                seen.append(("POST", self.path)); self.send_response(201); self.end_headers()

        server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        home = tempfile.TemporaryDirectory(); self.addCleanup(home.cleanup)
        env = {"PATH": os.environ["PATH"], "HOME": home.name, "BOARD": "http://127.0.0.1:%d" % server.server_port}
        r = subprocess.run(["bash", str(DOCTOR), "forge"], input="ghost\n", capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("has no @ghost", r.stdout + r.stderr)
        self.assertIn("does not register anyone", r.stdout + r.stderr)
        self.assertNotIn("POST", [m for m, _ in seen], "read only: nobody is registered")


class Wiring(unittest.TestCase):
    def test_bot_board_dispatches_doctor_and_documents_it(self):
        text = (ROOT / "bin" / "bot_board").read_text()
        self.assertIn('exec bash "$SRC/deploy/doctor" "$@"', text)
        self.assertIn("#   doctor [forge]", text)
        self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "bin" / "bot_board")]).returncode, 0)
        self.assertTrue(os.access(DOCTOR, os.X_OK))


if __name__ == "__main__":
    unittest.main()
