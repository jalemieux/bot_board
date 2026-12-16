"""bot_board install --forge: the board and Forgejo in Docker, wired together, and a first bot in a container, in one
line. Docker, curl, jq and the keeper installer are fakes that log what they were asked; nothing here touches a real
Docker. Run with python -m unittest discover -s tests."""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FAKE_JQ = r'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if a[:1] == ["-n"] and a[-1] == "{value: env.CLAUDE_CODE_OAUTH_TOKEN}":      # the token comes by the environment (#817)
    print(json.dumps({"value": __import__("os").environ["CLAUDE_CODE_OAUTH_TOKEN"]}))
elif a[:1] == ["-n"] and "env.H" in a[-1]:                                  # the sign-in body, from the environment (#819)
    e = __import__("os").environ
    print(json.dumps({"handle": e["H"], "kind": "human", "invite_code": e["I"]}))
elif a[:1] == ["-n"]:                    # jq -n --arg k v '<filter>'
    args = {a[i + 1]: a[i + 2] for i in range(len(a)) if a[i] == "--arg"}
    f = a[-1]
    if "kind" in f:
        print(json.dumps({"handle": args["h"], "kind": "human", "invite_code": args["i"]}))
    else:
        print(json.dumps({"value": args["v"]}))
else:                                     # jq -r .token, or .path
    print(json.load(sys.stdin)[a[-1].lstrip(".")])
'''
FAKE_CURL = r'''#!/usr/bin/env python3
import os, sys
log = os.environ["FAKE_LOG"]
open(log, "a").write("curl " + " ".join(sys.argv[1:]) + "\n")
if "-d" in sys.argv:
    open(log, "a").write("body " + sys.argv[sys.argv.index("-d") + 1] + "\n")
if "--data" in sys.argv and sys.argv[sys.argv.index("--data") + 1] == "@-":
    open(log, "a").write("stdin " + sys.stdin.read() + "\n")
for i, x in enumerate(sys.argv):
    if x == "-H" and sys.argv[i + 1].startswith("@"):
        open(log, "a").write("header-file " + open(sys.argv[i + 1][1:]).read().strip() + "\n")
url = [x for x in sys.argv[1:] if x.startswith("http")][0]
if url.endswith("/api/agents"):
    print('{"token": "tok-human"}')
if url.endswith("/api/signin-links"):
    print('{"path": "/signin/abc"}')
'''
FAKE_DOCKER = r'''#!/bin/sh
echo "docker $*" >> "$FAKE_LOG"
exit 0
'''
FAKE_BOT = r'''#!/bin/sh
echo "bot $* BOARD=$BOARD CONTAINERS=${BOT_BOARD_CONTAINERS:-}" >> "$FAKE_LOG"
'''
FAKE_RUN = r'''#!/bin/sh
echo "run.sh $*" >> "$FAKE_LOG"
'''
FAKE_NATIVE = r'''#!/bin/sh
echo "forgejo-native $1 BOARD=$BOARD" >> "$FAKE_LOG"
[ "$1" = env ] && echo "export FORGE=http://127.0.0.1:3001 FORGEJO_BIN=/x/forgejo FORGEJO_WORK_PATH=/x/work"
[ "$1" = status ] && echo "forgejo-native: running at http://localhost:3001/"
exit 0
'''
FAKE_SETUP = r'''#!/bin/sh
echo "forge-setup BOARD=$BOARD TOKEN=$BOARD_HUMAN_TOKEN FORGE=$FORGE" >> "$FAKE_LOG"
'''


def script(path, text):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class ForgeInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name)
        self.src = home / ".bot_board" / "src"
        (self.src / "bin").mkdir(parents=True)
        (self.src / "deploy").mkdir()
        shutil.copy(ROOT / "bin" / "bot_board", self.src / "bin" / "bot_board")
        script(self.src / "bin" / "bot", FAKE_BOT)
        script(self.src / "deploy" / "forge-setup", FAKE_SETUP)
        (self.src / ".env.example").write_text("# example\nBOT_BOARD_BIND_IP=127.0.0.1\n#FORGEJO_HOST=board-box.example.ts.net\n")
        (self.src / "deploy" / "harness.Dockerfile").write_text("FROM scratch\n")
        self.bin = home / "fakebin"
        self.bin.mkdir()
        for name, text in (("jq", FAKE_JQ), ("curl", FAKE_CURL), ("docker", FAKE_DOCKER)):
            script(self.bin / name, text)
        self.log = home / "log"
        self.log.write_text("")
        self.cfg = home / ".config" / "bot_board" / "config"
        self.env = {**os.environ, "HOME": str(home), "PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "FAKE_LOG": str(self.log),
                    "BOT_BOARD_SRC": str(self.src), "BOT_BOARD_DIR": str(home / ".bot_board" / "board"), "BOT_BOARD_FROM_SRC": "1",
                    "BOT_CONFIG": str(self.cfg), "HANDLE": "ada"}
        for k in ("BOT_BOARD_BIND_IP", "FORGEJO_HOST", "CLAUDE_CODE_OAUTH_TOKEN", "HARNESS", "DOCKER", "BOARD"):
            self.env.pop(k, None)

    def run_install(self, *extra, **env):
        return subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "--forge", *extra],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def calls(self):
        return self.log.read_text().splitlines()

    def started(self):
        return [c for c in self.calls() if c not in ("docker compose version", "docker info")]      # the preflight check starts nothing

    def test_one_line_brings_up_the_board_forgejo_the_wiring_and_a_first_bot_in_a_container(self):
        r = self.run_install("--containers", CLAUDE_CODE_OAUTH_TOKEN="sk-test", FORGEJO_HOST="box.example", BOT_BOARD_BIND_IP="100.64.0.9")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = "\n".join(self.calls())
        self.assertIn("docker compose --profile forge up -d --build", calls)
        self.assertIn("docker build --build-arg HARNESS=claude", calls)
        self.assertIn("-t localhost/jac/bot_board-harness-claude:latest", calls)
        self.assertIn("forge-setup BOARD=http://127.0.0.1:8080 TOKEN=tok-human FORGE=http://127.0.0.1:3000", calls)
        self.assertIn("/api/fleet/secrets/CLAUDE_CODE_OAUTH_TOKEN", calls, "the claude token goes to the board as a fleet secret")
        # #817: the token and the board's own token are not in any command's arguments; they arrive on stdin and by a file
        argv = [ln for ln in self.calls() if ln.startswith("curl ")]
        self.assertTrue(all("sk-test" not in ln and "tok-human" not in ln for ln in argv), argv)
        self.assertIn('stdin {"value": "sk-test"}', calls)
        self.assertIn("header-file Authorization: Bearer tok-human", calls)
        self.assertIn("bot install --no-bot BOARD=http://127.0.0.1:8080", calls)
        self.assertIn("/api/signin-links", calls)
        self.assertLess(calls.index("docker compose"), calls.index("forge-setup"), "Forgejo is up before it is wired")
        self.assertLess(calls.index("forge-setup"), calls.index("bot install"), "and the keeper comes last")
        config = self.cfg.read_text()
        for line in ('BOT_RUNTIME="docker"', 'BOT_CONTAINER_HOST_NETWORK="1"', 'BOT_HARNESS_REGISTRY="localhost"', 'KEEPER_DEFAULT_BOT="claude"'):
            self.assertIn(line, config)
        env = (self.src / ".env").read_text()
        self.assertIn("BOT_BOARD_BIND_IP=100.64.0.9", env)
        self.assertIn("FORGEJO_HOST=box.example", env)
        self.assertNotIn("127.0.0.1", env, "the old bind address is replaced, not kept beside the new one")

    def test_with_docker_the_bots_still_run_as_you_unless_containers_is_asked_for(self):      # #1173
        r = self.run_install(CLAUDE_CODE_OAUTH_TOKEN="sk-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = "\n".join(self.calls())
        self.assertIn("docker compose --profile forge up -d --build", calls, "Forgejo is in Docker when Docker is there")
        self.assertNotIn("docker build", calls, "no harness image: the bots are not in containers")
        config = self.cfg.read_text()
        for line in ("BOT_RUNTIME", "BOT_CONTAINER_HOST_NETWORK", "BOT_HARNESS_REGISTRY"):
            self.assertNotIn(line, config)
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        block = r.stdout[r.stdout.index("bot_board is up at"):]
        self.assertIn("the bots run as you, with your user's access, so they can read Forgejo's admin password; --containers keeps them out of it", block)
        self.assertNotIn("Needs:", block, "a bot that runs as you uses your login, not CLAUDE_CODE_OAUTH_TOKEN")

    def test_the_keeper_install_is_told_the_answer_so_it_never_picks_containers_by_itself(self):      # jean, review 2830
        """deploy/containers picks containers when a runtime works and nothing answers: the install must answer for it."""
        self.run_install()
        self.assertIn("bot install --no-bot BOARD=http://127.0.0.1:8080 CONTAINERS=0", "\n".join(self.calls()))
        self.log.write_text("")
        self.run_install("--containers")
        self.assertIn("CONTAINERS=1", "\n".join(self.calls()))
        # the real deploy/containers, with a docker that works: asked 0, it writes no BOT_RUNTIME; asked nothing, it does
        shutil.copy(ROOT / "deploy" / "containers", self.src / "deploy" / "containers")
        self.cfg.unlink(missing_ok=True)
        for answer, expect in (("0", False), ("", True)):
            self.cfg.parent.mkdir(parents=True, exist_ok=True); self.cfg.write_text('KEEPER_DEFAULT_BOT="claude"\n')
            r = subprocess.run(["bash", str(self.src / "deploy" / "containers"), "install"], capture_output=True, text=True, timeout=60,
                               env={**self.env, "BOT_BOARD_CONTAINERS": answer, "BOT_TTY": "/nonexistent"})
            self.assertEqual("BOT_RUNTIME" in self.cfg.read_text(), expect, (answer, r.stdout + r.stderr))

    def test_a_forgejo_that_came_by_default_says_what_it_installs_asks_and_names_the_way_out(self):      # #1173, jean 2 and 4
        tty = Path(self.tmp.name) / "tty"
        for answer, goes in (("n\n", False), ("y\n", True), ("\n", True)):
            self.log.write_text(""); tty.write_text(answer)
            r = self.run_install(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY=str(tty))
            self.assertIn("this install also sets up a Forgejo", r.stdout)
            self.assertIn("a Forgejo container", r.stdout)
            self.assertIn("It listens on this machine only. Without it: bot_board install --no-forge", r.stdout)
            self.assertEqual(r.returncode == 0, goes, (answer, r.stdout + r.stderr))
            if not goes:
                self.assertIn("nothing was installed", r.stderr)
                self.assertEqual(self.started(), [], "a no starts nothing")
        r = self.run_install(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY="/nonexistent")
        self.assertEqual(r.returncode, 0, "with no terminal the default is taken, never a hang")
        r = self.run_install(BOT_TTY="/nonexistent")
        self.assertNotIn("this install also sets up", r.stdout, "asked for by name: no question")

    def test_a_native_default_names_what_it_fetches_and_a_missing_tool_names_the_plain_install(self):      # #1173
        r = self.native(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY="/nonexistent")
        self.assertIn("a pinned Forgejo binary, fetched from codeberg.org and checked against a checksum", r.stdout)
        self.log.write_text("")
        # a PATH of its own, which has no jq, whatever this machine has
        only = Path(self.tmp.name) / "onlybin"; only.mkdir()
        for tool in ("bash", "sh", "env", "tail", "head", "sed", "grep", "dirname", "mkdir", "chmod", "cat", "uname", "id", "awk", "date", "wc",
                     "tr", "mv", "rm", "touch", "cp", "sleep", "seq", "basename", "python3", "openssl", "curl", "ln", "readlink", "mktemp", "sort", "cut"):
            found = shutil.which(tool)
            if found: (only / tool).symlink_to(found)
        env = {**self.env, "BOT_BOARD_FORGE_DEFAULT": "1", "FORGE_NATIVE": "1", "PATH": str(only)}
        r = subprocess.run(["/bin/bash", str(self.src / "bin" / "bot_board"), "install", "--forge"], env=env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("install --forge needs", r.stderr)
        self.assertIn("To install the board and the bots without one: bot_board install --no-forge", r.stderr)
        self.assertEqual(self.calls(), [], "nothing was started")

    def test_the_folder_of_the_password_file_is_mode_700_whatever_the_checkout_is(self):      # #1173, jean
        other = Path(self.tmp.name) / "projects" / "bb"
        shutil.copytree(self.src, other, symlinks=True)
        before = oct((other.parent).stat().st_mode & 0o777)
        r = subprocess.run(["bash", str(other / "bin" / "bot_board"), "install", "--forge"], env={**self.env, "BOT_BOARD_SRC": str(other)},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(oct((Path(self.tmp.name) / ".bot_board").stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct(other.parent.stat().st_mode & 0o777), before, "the checkout's own parent is not touched")

    def test_a_docker_that_does_not_answer_stops_the_install_before_it_writes_anything(self):      # #1173, gina
        script(self.bin / "docker", '#!/bin/sh\necho "docker $*" >> "$FAKE_LOG"\n[ "$1" = info ] && exit 1\nexit 0\n')
        r = self.run_install(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY="/nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Docker does not answer", r.stderr)
        self.assertIn("bot_board install --no-forge", r.stderr)
        self.assertFalse(self.cfg.exists(), "no config written")
        self.assertFalse(any("up -d" in c for c in self.calls()), "nothing was started")

    def test_the_consent_line_says_where_it_listens(self):      # #1173, jean
        for env, said in (({}, "It listens on this machine only."), ({"BOT_BOARD_BIND_IP": "100.64.0.9"}, "It listens on 100.64.0.9: anyone who can reach that address can reach it.")):
            r = self.run_install(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY="/nonexistent", **env)
            self.assertIn(said, r.stdout)
        r = self.native(BOT_BOARD_FORGE_DEFAULT="1", BOT_TTY="/nonexistent", FORGEJO_BIND="0.0.0.0")
        self.assertIn("It listens on 0.0.0.0:", r.stdout)

    def test_a_box_set_up_for_docker_stops_a_docker_forge_install_that_runs_the_bots_as_you(self):
        self.cfg.parent.mkdir(parents=True); self.cfg.write_text('BOT_RUNTIME="docker"\n')
        r = self.run_install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("set to run its bots in containers", r.stderr)
        self.assertEqual(self.cfg.read_text(), 'BOT_RUNTIME="docker"\n')
        self.assertEqual(self.started(), [], "nothing was started")

    def test_containers_without_docker_stops_before_anything_starts(self):
        r = self.native("--containers")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--containers needs Docker", r.stderr)
        self.assertEqual(self.calls(), [], "nothing was started")

    def test_a_mac_uses_docker_only_when_asked_and_then_without_host_networking(self):      # #815
        script(self.bin / "uname", "#!/bin/sh\necho Darwin\n")
        r = self.run_install("--containers", FORGE_DOCKER="1", CLAUDE_CODE_OAUTH_TOKEN="sk-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = "\n".join(self.calls())
        self.assertIn("docker compose --profile forge up -d --build", calls, "a Mac that asks for Docker gets the Docker install")
        self.assertIn("docker build --build-arg HARNESS=claude", calls)
        config = self.cfg.read_text()
        self.assertIn('BOT_RUNTIME="docker"', config)
        self.assertNotIn("BOT_CONTAINER_HOST_NETWORK", config, "a Mac has no host network: the runner reaches the board as the host (#673)")
        self.assertIn('BOT_HARNESS_REGISTRY="localhost"', config)

    def test_forge_docker_needs_docker_and_does_not_mix_with_native(self):
        script(self.bin / "uname", "#!/bin/sh\necho Darwin\n")
        (self.bin / "docker").unlink()
        r = self.run_install(FORGE_DOCKER="1", PATH=str(self.bin) + os.pathsep + "/usr/bin" + os.pathsep + "/bin")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FORGE_DOCKER=1 needs Docker", r.stderr)
        script(self.bin / "docker", FAKE_DOCKER)
        r = self.run_install(FORGE_DOCKER="1", FORGE_NATIVE="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ask for opposite things", r.stderr)
        self.assertEqual(self.started(), [])

    def native(self, *extra, **env):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE)
        script(self.src / "deploy" / "forge-setup", "#!/bin/sh\necho \"forge-setup BOARD=$BOARD TOKEN=$BOARD_HUMAN_TOKEN FORGE=$FORGE BIN=$FORGEJO_BIN\" >> \"$FAKE_LOG\"\n")
        return self.run_install(*extra, **{"FORGE_NATIVE": "1", **env})

    def test_without_docker_the_board_and_a_native_forgejo_are_wired_and_the_bots_run_as_you(self):
        r = self.native()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = "\n".join(self.calls())
        self.assertNotIn("docker", calls)
        self.assertIn("forge-setup BOARD=http://127.0.0.1:8080 TOKEN=tok-human FORGE=http://127.0.0.1:3001 BIN=/x/forgejo", calls)
        self.assertLess(calls.index("run.sh up"), calls.index("forgejo-native start"), "the board first")
        self.assertLess(calls.index("forgejo-native start"), calls.index("forge-setup"), "Forgejo is up before it is wired")
        self.assertLess(calls.index("forge-setup"), calls.index("bot install"), "and the keeper comes last")
        config = self.cfg.read_text()
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        self.assertNotIn("BOT_RUNTIME", config, "no container runtime: the bots run as the user")
        self.assertIn("the bots run as you, with your user's access", r.stdout)
        self.assertIn("admin password", r.stdout)
        self.assertIn("curl -fsS -X POST http://127.0.0.1:8080/api/signin-links -H @/dev/fd/", calls,
                      "the install asks the board for a sign-in link, with the token by a file descriptor and not in the arguments (#817)")
        self.assertIn("header-file Authorization: Bearer tok-human", calls, "the human's token")
        self.assertIn("http://127.0.0.1:8080/signin/abc", r.stdout + r.stderr, "and opens it, or prints it with no browser")

    def test_the_install_ends_with_the_doctor_and_a_wrong_row_is_said_but_never_fails_it(self):      # #1039
        script(self.src / "deploy" / "doctor", '#!/bin/sh\necho "doctor BOARD=$BOARD TOKEN=$BOARD_HUMAN_TOKEN $*" >> "$FAKE_LOG"\necho "doctor: WRONG  login  Forgejo refused FORGEJO_TOKEN"\nexit 1\n')
        r = self.run_install(CLAUDE_CODE_OAUTH_TOKEN="sk-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        self.assertIn("doctor BOARD=http://127.0.0.1:8080 TOKEN=tok-human forge", calls)
        self.assertLess(calls.index("forge-setup BOARD=http://127.0.0.1:8080 TOKEN=tok-human FORGE=http://127.0.0.1:3000"), calls.index("doctor BOARD=http://127.0.0.1:8080 TOKEN=tok-human forge"))
        self.assertIn("doctor: WRONG  login", r.stderr)
        self.assertIn("bot_board doctor shows what, bot_board repair forge fixes it", r.stderr)

    def test_a_wiring_that_is_fine_says_nothing_extra_at_the_end_of_the_install(self):      # #1039
        script(self.src / "deploy" / "doctor", '#!/bin/sh\necho "doctor: all ok"\nexit 0\n')
        r = self.run_install(CLAUDE_CODE_OAUTH_TOKEN="sk-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("doctor: all ok", r.stdout + r.stderr)
        self.assertNotIn("not fully wired", r.stderr)

    def test_a_docker_command_with_a_prefix_stays_on_docker(self):
        r = self.run_install(DOCKER="env docker")      # as "sudo docker" would be
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("docker compose --profile forge up -d --build", "\n".join(self.calls()))

    def test_a_box_set_up_for_docker_does_not_go_native(self):
        self.cfg.parent.mkdir(parents=True); self.cfg.write_text('BOT_RUNTIME="docker"\n')
        r = self.native()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("set to run its bots in containers", r.stderr)
        self.assertIn("bot_board containers", r.stderr, "the command that changes the setting is named (#878)")
        self.assertEqual(self.cfg.read_text(), 'BOT_RUNTIME="docker"\n', "the install changed nothing")
        self.assertIn("bot_board uninstall all --purge", r.stderr)
        self.assertNotIn("keeps using Docker", r.stderr)
        self.assertEqual(self.calls(), [], "nothing was started")

    def test_native_is_asked_for_with_1_only(self):
        r = self.run_install(FORGE_NATIVE="0")
        self.assertIn("docker compose --profile forge up", "\n".join(self.calls()), r.stderr)

    def test_a_forgejo_that_is_not_set_up_stops_the_install(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", "#!/bin/sh\n[ \"$1\" = env ] && exit 1\necho \"forgejo-native $1\" >> \"$FAKE_LOG\"\n")
        r = self.run_install(FORGE_NATIVE="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not set up", r.stderr)
        self.assertNotIn("forge-setup", "\n".join(self.calls()))

    def test_stop_start_and_a_purge_take_the_native_forgejo_with_the_board(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE)
        home = Path(self.env["HOME"])
        ini = home / ".bot_board" / "forgejo" / "work" / "custom" / "conf" / "app.ini"
        def bot_board(*a):
            return subprocess.run(["bash", str(self.src / "bin" / "bot_board"), *a], env=self.env, capture_output=True, text=True, timeout=60)
        bot_board("stop", "board")
        self.assertNotIn("forgejo-native", "\n".join(self.calls()), "a Docker box has none")
        ini.parent.mkdir(parents=True); ini.write_text("x")
        bot_board("stop", "board"); bot_board("start", "board")
        calls = self.calls()
        self.assertIn("forgejo-native stop BOARD=http://127.0.0.1:8080", calls)
        self.assertIn("forgejo-native start BOARD=http://127.0.0.1:8080", calls)
        r = bot_board("uninstall", "board", "--purge")
        self.assertFalse((home / ".bot_board" / "forgejo").exists(), r.stdout + r.stderr)

    def test_a_purge_never_removes_a_folder_that_is_not_a_forgejo(self):
        script(self.src / "run.sh", FAKE_RUN)
        precious = Path(self.env["HOME"]) / "documents"; precious.mkdir(); (precious / "keep").write_text("x")
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "uninstall", "board", "--purge"],
                           env={**self.env, "FORGEJO_DIR": str(precious)}, capture_output=True, text=True, timeout=60)
        self.assertTrue((precious / "keep").exists(), r.stdout + r.stderr)

    def test_an_existing_forge_is_wired_by_the_install_with_its_address_and_token(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forge-setup", "#!/bin/sh\necho \"forge-setup BOARD=$BOARD FORGE=$FORGE EXISTING=$FORGE_EXISTING TOKEN=$BOARD_HUMAN_TOKEN\" >> \"$FAKE_LOG\"\n")
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "board"],
                           env={**self.env, "FORGE_ADDRESS": "http://forge.example:3000", "FORGEJO_TOKEN": "tok-fleet"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self.calls()
        self.assertIn("forge-setup BOARD=http://127.0.0.1:8080 FORGE=http://forge.example:3000 EXISTING=1 TOKEN=tok-human", calls)
        self.assertLess(calls.index("run.sh up"), [i for i, c in enumerate(calls) if c.startswith("forge-setup")][0], "the board is up first")

    def test_the_tokens_reach_forge_setup_only_and_not_the_board_that_starts_first(self):
        script(self.src / "run.sh", "#!/bin/sh\necho \"run.sh up TOKEN=${FORGEJO_TOKEN:-none} READ=${FORGEJO_READ_TOKEN:-none}\" >> \"$FAKE_LOG\"\n")
        script(self.src / "deploy" / "forge-setup", "#!/bin/sh\necho \"forge-setup TOKEN=$FORGEJO_TOKEN READ=$FORGEJO_READ_TOKEN\" >> \"$FAKE_LOG\"\n")
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "board"],
                           env={**self.env, "FORGE_ADDRESS": "http://forge.example:3000", "FORGEJO_TOKEN": "tok-w", "FORGEJO_READ_TOKEN": "tok-r"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = "\n".join(self.calls())
        self.assertIn("run.sh up TOKEN=none READ=none", calls)
        self.assertIn("forge-setup TOKEN=tok-w READ=tok-r", calls)

    def test_an_address_with_a_password_in_it_is_refused(self):
        script(self.src / "run.sh", FAKE_RUN)
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "board"],
                           env={**self.env, "FORGE_ADDRESS": "http://fleet:secret@forge.example:3000", "FORGEJO_TOKEN": "tok-w"},
                           capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("user name or password", r.stderr)

    def test_an_existing_forge_without_its_token_stops_the_install(self):
        script(self.src / "run.sh", FAKE_RUN)
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "board"],
                           env={**{k: v for k, v in self.env.items() if k != "FORGEJO_TOKEN"}, "FORGE_ADDRESS": "http://forge.example:3000"},
                           capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("needs FORGEJO_TOKEN", r.stderr)

    def test_the_containers_switches_reach_the_installer_as_the_environment_and_the_command_asks_again(self):     # #878
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "containers", '#!/bin/sh\necho "containers $1 TTY=${BOT_TTY:-}" >> "$FAKE_LOG"\n')
        for flag, value in (("--containers", "1"), ("--no-containers", "0")):
            self.log.write_text("")
            r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "install", "bots", flag], env=self.env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"CONTAINERS={value}", "\n".join(c for c in self.calls() if c.startswith("bot install")), flag)
        self.log.write_text("")
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "containers"], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c.split(" TTY")[0] for c in self.calls()], ["containers ask"])
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "status", "--containers"], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("go with install", r.stderr)

    def test_no_docker_on_the_path_is_enough_to_go_native(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE)
        (self.bin / "docker").unlink()
        r = self.run_install(PATH=str(self.bin) + os.pathsep + "/usr/bin:/bin")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("forgejo-native start", "\n".join(self.calls()))

    def test_the_invite_code_goes_with_the_sign_in(self):
        r = self.run_install(INVITE="open-sesame")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('"invite_code": "open-sesame"', "\n".join(self.calls()))
        self.assertFalse([c for c in self.calls() if c.startswith("curl ") and "open-sesame" in c],
                         "the invite code is on curl's standard input, not in its arguments (#819)")

    def test_running_it_again_does_not_double_the_config(self):
        self.run_install("--containers")
        self.run_install("--containers")
        config = self.cfg.read_text()
        self.assertEqual(config.count("BOT_RUNTIME="), 1)
        self.assertEqual((self.src / ".env").read_text().count("BOT_BOARD_BIND_IP="), 1)

    def test_another_harness_is_built_and_chosen(self):
        r = self.run_install("--containers", HARNESS="codex")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("HARNESS=codex", "\n".join(self.calls()))
        self.assertIn('KEEPER_DEFAULT_BOT="codex"', self.cfg.read_text())
        self.assertNotIn("fleet/secrets", "\n".join(self.calls()), "no claude token, none sent")

    def test_the_native_install_ends_with_one_block_that_says_where_forgejo_is_and_how_to_sign_in(self):
        # #769: the plain install's block with Forgejo in it: the address, where it lives, who to sign in as, the password file (never the password)
        r = self.native()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        block = r.stdout[r.stdout.index("bot_board is up at"):]
        lines = block.splitlines()
        self.assertEqual(lines[0], "bot_board is up at http://127.0.0.1:8080")
        self.assertIn("  Installed: the board, in ~/.bot_board/board (data: board.db, back it up; log: board.log)", lines)
        forgejo = next(l for l in lines if "Forgejo:" in l)
        self.assertIn("http://localhost:3001", forgejo)
        self.assertIn("sign in as ada, password in ~/.bot_board/forgejo-admin-password; the board has its address as FORGEJO_URL", forgejo)
        self.assertIn("manage it with ~/.bot_board/bot_board stop|start board, or ", block)
        self.assertIn("a keeper (log: keeper.log) and a default bot, claude, which starts within a minute", block)
        self.assertIn("the bots run as you, with your user's access, so they can read Forgejo's admin password", block)
        self.assertIn("  Runs:      in the background until you stop it or restart this machine", lines)
        self.assertNotIn("hunter2", r.stdout + r.stderr, "the password is never printed")
        self.assertTrue(lines[-1].startswith("Next:"), "Next is the last line")
        # nothing else from the steps: they ran into the log
        self.assertNotIn("forge-setup", r.stdout)
        before = r.stdout[:r.stdout.index("bot_board is up at")].splitlines()      # the one wait line, and the sign-in link when no browser opened it
        self.assertEqual([l for l in before if "starting the board and Forgejo" not in l and "open this link once" not in l], [])

    def test_the_docker_install_block_names_forgejo_in_docker_and_the_bots_reach(self):
        self.assertEqual(self.run_install("--containers").returncode, 0)
        r = self.run_install("--containers")
        block = r.stdout[r.stdout.index("bot_board is up at"):]
        self.assertIn("Forgejo: http://localhost:3000 (in Docker; sign in as ada, password in ~/.bot_board/forgejo-admin-password", block)
        self.assertIn("the bots run in a container (they share this machine's network, so they can reach any service on 127.0.0.1)", block)

    def test_the_log_never_holds_the_human_token_and_a_webhook_warning_stays_on_the_screen(self):
        # #769 (gina): the log names each step and holds its output; a command line with BOARD_HUMAN_TOKEN is never written
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE.replace("exit 0", "[ \"$1\" = start ] && echo 'forgejo-native: the settings allow webhooks to private, not loopback (BOARD): change ALLOWED_HOST_LIST in app.ini and restart'\nexit 0"))
        script(self.src / "deploy" / "forge-setup", "#!/bin/sh\necho \"forge-setup BOARD=$BOARD TOKEN=$BOARD_HUMAN_TOKEN FORGE=$FORGE BIN=$FORGEJO_BIN\" >> \"$FAKE_LOG\"\n")
        r = self.run_install(FORGE_NATIVE="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = (self.cfg.parent / "keeper.log").read_text()
        self.assertIn("--- forge-setup", log)
        self.assertIn("--- forgejo-native start", log)
        self.assertNotIn("tok-human", log, "the human's board token is not in the log")
        self.assertNotIn("tok-human", r.stdout + r.stderr, "nor on the screen")
        self.assertEqual(oct((self.cfg.parent / "keeper.log").stat().st_mode & 0o777), "0o600", "the log is owner-only")
        self.assertEqual(oct(self.cfg.parent.stat().st_mode & 0o777), "0o700", "and so is its directory")
        self.assertIn("the settings allow webhooks to private, not loopback", r.stderr, "an action line of the step still prints")

    def test_the_forgejo_line_has_a_fallback_when_status_says_nothing(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE.replace('[ "$1" = status ] && echo "forgejo-native: running at http://localhost:3001/"', ""))
        script(self.src / "deploy" / "forge-setup", FAKE_SETUP)
        r = self.run_install(FORGE_NATIVE="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Forgejo: not answering yet: run ~/.bot_board/src/deploy/forgejo-native status", r.stdout.replace(str(self.src), "~/.bot_board/src"))

    def test_a_failing_step_prints_the_end_of_its_log_and_the_cause(self):
        script(self.src / "run.sh", FAKE_RUN)
        script(self.src / "deploy" / "forgejo-native", FAKE_NATIVE)
        script(self.src / "deploy" / "forge-setup", "#!/bin/sh\necho 'forge-setup: boom, the cause' >&2\nexit 1\n")
        r = self.run_install(FORGE_NATIVE="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("boom, the cause", r.stderr)
        self.assertIn("forge-setup failed", r.stderr)

    def test_it_stops_before_starting_anything_when_it_cannot_work(self):
        uname = self.bin / "uname"
        script(uname, "#!/bin/sh\necho Darwin\n")
        r = self.run_install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a Mac, Forgejo from Homebrew", (self.cfg.parent / "keeper.log").read_text(), "a Mac takes the native path, with or without Docker (#651); the note is in the log (#769)")
        self.assertEqual(self.started(), [], "a Mac never starts Docker")
        uname.unlink()
        r = self.run_install(HANDLE="a")                                  # not a handle
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("HANDLE", r.stderr)
        r = self.run_install(HARNESS="vim")
        self.assertIn("HARNESS", r.stderr)
        self.assertEqual(self.started(), [])
        r = self.run_install(FORGE_NATIVE="1", HANDLE="a")
        self.assertIn("HANDLE", r.stderr)

    def test_forge_goes_only_with_install_and_with_the_whole_set(self):
        r = subprocess.run(["bash", str(self.src / "bin" / "bot_board"), "status", "--forge"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertIn("--forge goes with install", r.stderr)
        r = self.run_install("board")
        self.assertIn("together", r.stderr)


if __name__ == "__main__":
    unittest.main()
