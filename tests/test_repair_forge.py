"""#1039 unit 2: `bot_board repair forge` runs deploy/forge-setup against the Forgejo this box has, in the mode `doctor --detect` finds, says
first what it will do, starts nothing, and runs the doctor again. A fake docker and a stand-in forge-setup record what they are called with."""
import json
import os
import stat
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROWS = [{"name": n, "state": "ok", "detail": n + " fine", "fix": ""} for n in ("address", "token", "reach", "login", "repositories", "webhook")]


class Board:
    def __init__(self):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = b'{"ok": true}' if self.path == "/healthz" else json.dumps({"ok": True, "checks": ROWS}).encode() if self.path == "/api/forge/check" else b""
                self.send_response(200 if body else 404); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown(); self.server.server_close()


class RepairForge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.src = t / "src"; (self.src / "deploy").mkdir(parents=True); (self.src / "bin").mkdir()
        for f in ("doctor",):
            (self.src / "deploy" / f).write_text((ROOT / "deploy" / f).read_text()); (self.src / "deploy" / f).chmod(0o755)
        self.setup_log = t / "setup.log"
        (self.src / "deploy" / "forge-setup").write_text('#!/bin/sh\necho "BOARD=$BOARD COMPOSE=$COMPOSE FORGE=$FORGE FORGEJO_BIN=$FORGEJO_BIN" >> %s\n' % self.setup_log)
        (self.src / "deploy" / "forgejo-native").write_text('#!/usr/bin/env bash\n[ "$1" = env ] && printf "export FORGE=%q FORGEJO_BIN=%q FORGEJO_WORK_PATH=%q\\n" http://127.0.0.1:3999 /x/forgejo /x/work\n')
        (self.src / "deploy" / "forgejo-native").chmod(0o755)
        self.bin = t / "bin"; self.bin.mkdir()
        self.docker_log = t / "docker.log"
        self.home = t / "home"; self.home.mkdir()
        self.board = Board(); self.addCleanup(self.board.stop)

    def docker(self, forgejo=True, workdir="/srv/stack"):
        ps = "forge-forgejo-1 codeberg.org/forgejo/forgejo:17" if forgejo else ""
        f = self.bin / "docker"
        f.write_text(f"""#!/bin/sh
echo "$@" >> {self.docker_log}
case "$1" in
  info) exit 0 ;;
  ps) [ -n "{ps}" ] && echo "{ps}"; exit 0 ;;
  inspect) case "$*" in *project.working_dir*) echo '{workdir}' ;; *) echo mystack ;; esac; exit 0 ;;
esac
exit 0
""")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)

    def run_bb(self, *args, **env):
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home), "BOT_BOARD_SRC": str(self.src), "BOARD": self.board.url,
             "BOARD_HUMAN_TOKEN": "tok", **env}
        return subprocess.run(["bash", str(ROOT / "bin" / "bot_board"), "repair", *args], capture_output=True, text=True, env=e, timeout=90)

    def test_a_compose_forgejo_is_wired_with_its_own_project_and_nothing_is_started(self):
        self.docker()
        r = self.run_bb("forge", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the Forgejo is the container forge-forgejo-1 (Compose project mystack)", r.stdout)
        self.assertIn("It starts no container.", r.stdout)
        call = self.setup_log.read_text()
        self.assertIn(f"BOARD={self.board.url}", call)
        self.assertIn("COMPOSE=docker compose --project-name mystack --project-directory /srv/stack --profile forge", call)
        self.assertIn("the Forgejo is wired into the board", r.stdout, "the doctor ran again")
        logged = self.docker_log.read_text()
        self.assertNotRegex(logged, r"(^|\n)compose[^\n]* up\b|run -d|(^|\n)start\b", "nothing is started")

    def test_dry_run_says_what_it_would_do_and_changes_nothing(self):
        self.docker()
        r = self.run_bb("forge", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("I will run deploy/forge-setup", r.stdout); self.assertIn("dry run: nothing was changed", r.stdout)
        self.assertFalse(self.setup_log.exists())

    def test_a_native_forgejo_runs_forge_setup_with_the_binary_it_names(self):
        self.docker(forgejo=False)
        ini = self.home / ".bot_board" / "forgejo" / "work" / "custom" / "conf"; ini.mkdir(parents=True); (ini / "app.ini").write_text("x")
        r = self.run_bb("forge", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the Forgejo is the native one", r.stdout)
        self.assertIn("FORGEJO_BIN=/x/forgejo", self.setup_log.read_text())

    def test_no_forgejo_here_is_said_and_one_is_not_installed(self):
        self.docker(forgejo=False)
        r = self.run_bb("forge", "--yes")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("repair does not install one", r.stderr); self.assertIn("FORGE_EXISTING=1", r.stderr)
        self.assertFalse(self.setup_log.exists())

    def test_a_label_value_the_filter_would_change_is_dropped_and_the_project_name_goes_alone(self):      # gina: My Projects must not become MyProjects
        self.docker(workdir="/srv/My Projects")
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.src / "deploy" / "doctor"), "--detect"], capture_output=True, text=True, env=e, timeout=30)
        self.assertEqual(r.stdout.splitlines(), ["forge=compose", "forge_container=forge-forgejo-1", "compose_project=mystack", "compose_dir="])
        r = self.run_bb("forge", "--yes")
        self.assertIn("COMPOSE=docker compose --project-name mystack --profile forge", self.setup_log.read_text())
        self.assertNotIn("--project-directory", self.setup_log.read_text())

    def test_the_repair_and_the_doctor_name_the_same_forgejo(self):      # one detection for both
        self.docker()
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home), "BOARD": self.board.url, "BOARD_HUMAN_TOKEN": "tok"}
        shown = subprocess.run(["bash", str(self.src / "deploy" / "doctor"), "forge"], capture_output=True, text=True, env=e, timeout=30).stdout
        detected = subprocess.run(["bash", str(self.src / "deploy" / "doctor"), "--detect"], capture_output=True, text=True, env=e, timeout=30).stdout
        self.assertIn("forge_container=forge-forgejo-1", detected)
        self.assertIn("forgejo: the container forge-forgejo-1", shown)

    def test_without_a_yes_and_without_a_terminal_it_changes_nothing(self):      # jean: it writes a token and a webhook secret to the board
        self.docker()
        r = self.run_bb("forge")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("run it with --yes", r.stderr)
        self.assertFalse(self.setup_log.exists())

    def test_a_label_that_starts_with_a_dash_is_dropped(self):
        self.docker(workdir="-rf")
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.src / "deploy" / "doctor"), "--detect"], capture_output=True, text=True, env=e, timeout=30)
        self.assertIn("compose_dir=", r.stdout.splitlines())

    def test_anything_but_forge_is_refused(self):
        self.docker()
        self.assertEqual(self.run_bb("everything").returncode, 2)
        self.assertEqual(self.run_bb("forge", "--please").returncode, 2)

    def test_detect_prints_only_key_values_from_safe_characters(self):
        self.docker()
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.src / "deploy" / "doctor"), "--detect"], capture_output=True, text=True, env=e, timeout=30)
        self.assertEqual(r.stdout.splitlines(), ["forge=compose", "forge_container=forge-forgejo-1", "compose_project=mystack", "compose_dir=/srv/stack"])


if __name__ == "__main__":
    unittest.main()
