"""#180: a fresh install starts one default bot, in the admin workspace, with a harness that
is here and logged in; or says exactly what to do. Run with python -m unittest discover -s tests."""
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
from fastapi.testclient import TestClient     # noqa: E402
from app import db, main, workspaces          # noqa: E402
from test_keeper_creds import load_keeper     # noqa: E402

SOURCE = (ROOT / "bin/bot").read_text()
BOARD = "http://board.invalid:8080"


class Install(unittest.TestCase):
    """A piped install against a stand-in checkout: its bin/keeper answers `harnesses` with
    the rows a test gives, its bin/bot plays `keeper install` and writes the keeper's note."""

    def install(self, rows, *args, note=None, tty=None, installed=False, saved_bot=False, env=None, commands=None, keeper_exit=None):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            src = home / "src"
            (src / ".git").mkdir(parents=True)
            (src / "bin").mkdir()
            (src / "deploy").mkdir()
            (src / "deploy/containers").write_text((ROOT / "deploy/containers").read_text())      # the question where the bots run (#878)
            (src / "deploy/host-bots").write_text((ROOT / "deploy/host-bots").read_text())        # and whether they may run on the host (#1014)
            (src / "bin/keeper").write_text("import sys\nsys.stdout.write(%r)\n" % "".join("\t".join(r) + "\n" for r in rows))
            (src / "bin/bot").write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@"\n'
                                         + (f'echo "# default bot: {note}" >> "$BOT_CONFIG"\n' if note else "")
                                         + (f"exit {keeper_exit}\n" if keeper_exit else ""))
            (src / "bin/bot").chmod(0o755)
            if installed:     # a box that has had a keeper: its token is there
                (home / ".config/bot_board").mkdir(parents=True)
                (home / ".config/bot_board/keeper-box.token").write_text("t\n")
            if saved_bot:
                state = home / ".config/bot_board/bots/ada"
                state.mkdir(parents=True, exist_ok=True)
                (state / "harness").write_text("claude\n")
            if tty is not None:
                (home / "tty").write_text(tty)
            (home / "commands").mkdir()
            (home / "commands/git").write_text("#!/usr/bin/env bash\nexit 0\n")
            (home / "commands/git").chmod(0o755)
            for name, body in (commands or {}).items():
                (home / "commands" / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
                (home / "commands" / name).chmod(0o755)
            config = home / "config"
            r = subprocess.run(["bash", "-s", "--", "install", *args], input=SOURCE, capture_output=True, text=True,
                               timeout=20, env={**os.environ, "HOME": tmp, "BOT_CONFIG": str(config),
                                                "BOT_BOARD_DIR": str(home), "BOARD": BOARD, "BOT_INSTALL_WAIT": "1",
                                                "PATH": str(home / "commands") + os.pathsep + os.environ["PATH"],
                                                "BOT_TTY": str(home / ("tty" if tty is not None else "none")),
                                                # one tty file answers both questions in a test: the containers one is answered by its switch (#878)
                                                **({"BOT_BOARD_CONTAINERS": "0"} if tty is not None else {}),
                                                **(env or {})})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.log = (home / "keeper.log").read_text() if (home / "keeper.log").exists() else ""      # the quiet install's notes (#766)
            self.log_mode = oct((home / "keeper.log").stat().st_mode & 0o777) if (home / "keeper.log").exists() else None
            return r, config.read_text()

    CLAUDE_OK = [("claude", "ok", ""), ("codex", "missing", "not logged in"), ("copilot", "absent", ""),
                 ("opencode", "absent", "")]

    def test_no_terminal_takes_the_suggestion_and_says_what_started(self):
        r, config = self.install(self.CLAUDE_OK, note="@ada (claude) in workspace admin, started", env={"BOT_HANDLE": "ada"})
        self.assertEqual(r.stdout.splitlines(), ["keeper", "install"])
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        self.assertIn('KEEPER_DEFAULT_HANDLE="ada"', config)
        self.assertIn("no terminal to ask on: starting a default bot with claude (logged in)", r.stderr)
        self.assertIn(f"started @ada (claude) in workspace admin; manage it at {BOARD}/workspaces", r.stderr)

    def test_the_terminal_is_asked(self):
        r, config = self.install(self.CLAUDE_OK, tty="\n")
        self.assertIn("Start a default bot with claude (logged in)? [Y/n/other]", r.stderr)
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        r, config = self.install(self.CLAUDE_OK, tty="n\n")
        self.assertNotIn("KEEPER_DEFAULT_BOT", config)
        rows = self.CLAUDE_OK[:3] + [("opencode", "ok", "")]
        r, config = self.install(rows, tty="other\nopencode\n")
        self.assertIn("Which harness (claude, codex, opencode)?", r.stderr)
        self.assertIn('KEEPER_DEFAULT_BOT="opencode"', config)
        # a harness not logged in yet is taken too: the keeper holds the bot until it is (#283)
        r, config = self.install(self.CLAUDE_OK, tty="codex\n", note="@ada (codex) in workspace admin, started")
        self.assertIn('KEEPER_DEFAULT_BOT="codex"', config)
        self.assertIn("codex is not logged in on this machine yet, so the keeper holds the bot until it is: "
                      "run codex login. It starts by itself; no second install.", r.stderr)

    def test_a_working_container_runtime_puts_the_bots_in_containers(self):
        # #652: found on a first install, the runtime is turned on and one line says so; a loopback
        # board is reached on the host network on Linux, as the host's name on a Mac (by the runner, not a setting)
        up = {"docker": "exit 0"}
        r, config = self.install(self.CLAUDE_OK, env={"BOARD": "http://127.0.0.1:8080"}, commands={**up, "uname": "echo Linux"})
        self.assertIn('BOT_RUNTIME="docker"', config)
        self.assertNotIn("BOT_CONTAINER", config)     # the runner reads the board at each run (#673)
        self.assertIn("the bots run in containers (docker)", r.stderr)
        self.assertIn("they share this machine's network, so they can reach any service on 127.0.0.1", r.stderr)
        r, config = self.install([("codex", "ok", "")], env={"BOARD": "http://127.0.0.1:8080"}, commands={**up, "uname": "echo Darwin"})
        self.assertNotIn("BOT_CONTAINER", config)
        # a board that is not on loopback needs neither
        r, config = self.install(self.CLAUDE_OK, commands={**up, "uname": "echo Linux"})
        self.assertIn('BOT_RUNTIME="docker"', config)
        self.assertNotIn("BOT_CONTAINER", config)

    def test_under_bot_board_install_the_notes_go_to_the_log_and_only_actions_print(self):
        # #766: bot_board install prints one block; the container note and the outcome lines are in the keeper's log
        up = {"docker": "exit 0", "uname": "echo Linux"}
        r, config = self.install(self.CLAUDE_OK, note="@ada (claude) in workspace admin, started", commands=up, env={"BOT_BOARD_QUIET": "1"})
        self.assertEqual(r.stdout.splitlines(), ["keeper", "install"])
        self.assertEqual(r.stderr, "", "nothing informative on the screen")
        self.assertEqual(self.log_mode, "0o600", "the log is owner-only")
        for line in ("no terminal to ask on: starting a default bot with claude", "the bots run in containers (docker)", "started @ada (claude) in workspace admin"):
            self.assertIn(line, self.log)
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        # what a person must do still prints: a harness that is not logged in
        r, _ = self.install([("claude", "missing", "not logged in"), ("codex", "absent", ""), ("copilot", "absent", ""), ("opencode", "absent", "")],
                            note="@ada (claude) in workspace admin, started", commands=up, env={"BOT_BOARD_QUIET": "1"})
        self.assertIn("claude is not logged in on this machine yet", r.stderr)
        # and a failure: no harness at all
        r, _ = self.install([("claude", "absent", ""), ("codex", "absent", ""), ("copilot", "absent", ""), ("opencode", "absent", "")],
                            env={"BOT_BOARD_QUIET": "1"})
        self.assertIn("no default bot: no harness found", r.stderr)

    def test_a_keeper_that_made_no_service_is_not_a_failed_install_and_nothing_is_waited_for(self):
        # #549: `keeper install` exits 75 on a box with no systemd user manager; the install ends cleanly, at once, with no default bot to wait for
        import time
        began = time.time()
        r, config = self.install(self.CLAUDE_OK, keeper_exit=75, env={"BOT_INSTALL_WAIT": "30"})
        self.assertLess(time.time() - began, 20, "it did not wait for a default bot that cannot start")
        self.assertNotIn("has not heard back", r.stderr)

    def test_no_working_runtime_says_the_bots_run_on_the_machine(self):
        r, config = self.install(self.CLAUDE_OK, commands={"docker": "exit 1"})   # installed, engine down
        self.assertNotIn("BOT_RUNTIME", config)
        self.assertIn("the bots run on this machine, with your user's access", r.stderr)

    def test_claude_on_a_mac_stays_on_the_host_for_its_keychain_login(self):
        r, config = self.install(self.CLAUDE_OK, commands={"docker": "exit 0", "uname": "echo Darwin"})
        self.assertNotIn("BOT_RUNTIME", config)
        self.assertIn("Keychain", r.stderr)

    def test_a_box_that_already_has_a_runtime_setting_keeps_it(self):
        r, config = self.install(self.CLAUDE_OK, commands={"docker": "exit 0"}, env={"BOT_RUNTIME": "podman"})
        self.assertNotIn('BOT_RUNTIME="docker"', config)

    def test_a_logged_out_harness_still_gets_the_first_bot_held_until_a_login(self):
        # #283: a new machine needs no second install; the fleet's claude token, or a login, frees the bot
        r, config = self.install([("claude", "missing", "not logged in"), ("codex", "absent", ""),
                                  ("copilot", "absent", ""), ("opencode", "absent", "")],
                                 note="@ada (claude) in workspace admin, started")
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)
        self.assertIn("starting a default bot with claude (not logged in yet)", r.stderr)
        self.assertIn(f"claude is not logged in on this machine yet, so the keeper holds the bot until it is: set "
                      f"CLAUDE_CODE_OAUTH_TOKEN on {BOARD}/configuration if it is not there yet (make it with claude setup-token on a "
                      "machine with a browser), or run claude, then /login here. It starts by itself; no second install.",
                      r.stderr)
        self.assertNotIn("rerun install", r.stderr)
        # a bot already on the box says so, and nothing about holding a new one
        r, _ = self.install([("claude", "missing", "not logged in"), ("codex", "absent", ""),
                             ("copilot", "absent", ""), ("opencode", "absent", "")], note="@ada already on this box")
        self.assertIn("@ada is on this box already", r.stderr)
        self.assertNotIn("holds the bot", r.stderr)

    def test_no_harness_starts_nothing_and_says_what_to_do(self):
        r, config = self.install([(h, "absent", "") for h in ("claude", "codex", "copilot", "opencode")])
        self.assertIn("no harness found: install Claude Code, Codex, Copilot or OpenCode, then rerun install"
                      f" or use + Add a bot on a workspace's Team tab, at {BOARD}/workspaces", r.stderr)

    def test_waiting_for_a_sign_in_says_so(self):
        r, _ = self.install(self.CLAUDE_OK, note="waiting: no board admin yet")
        self.assertIn(f"open {BOARD} and sign in; your bot (claude) starts then", r.stderr)
        self.assertIn("first sign-in creates Admin > General", r.stderr)
        self.assertIn(f"wait about 15 seconds, then check {BOARD}/workspaces", r.stderr)
        self.assertIn(f"post in Admin > General ({BOARD}/c/admin)", r.stderr)
        self.assertIn("sign out and sign in again", r.stderr)

    def test_a_keeper_without_bots_still_offers_the_first_bot(self):
        r, config = self.install(self.CLAUDE_OK, installed=True, tty="y\n")
        self.assertIn("Start a default bot with claude (logged in)? [Y/n/other]", r.stderr)
        self.assertIn('KEEPER_DEFAULT_BOT="claude"', config)

    def test_an_update_with_saved_bots_or_no_bot_never_asks(self):
        r, config = self.install(self.CLAUDE_OK, installed=True, saved_bot=True, tty="y\n")
        self.assertNotIn("KEEPER_DEFAULT_BOT", config)
        self.assertNotIn("Start a default bot", r.stderr)
        r, config = self.install(self.CLAUDE_OK, "--no-bot", installed=True, tty="y\n")
        self.assertEqual(r.stdout.splitlines(), ["keeper", "install"])
        self.assertNotIn("KEEPER_DEFAULT_BOT", config)


    def test_a_value_that_would_run_as_shell_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "src/.git").mkdir(parents=True)
            (home / "src/bin").mkdir()
            (home / "commands").mkdir()
            (home / "commands/git").write_text("#!/usr/bin/env bash\nexit 0\n")
            (home / "commands/git").chmod(0o755)
            r = subprocess.run(["bash", "-s", "--", "install", "--no-bot"], input=SOURCE, capture_output=True, text=True,
                               timeout=20, env={**os.environ, "HOME": tmp, "BOT_CONFIG": str(home / "config"),
                                                "BOT_BOARD_DIR": str(home), "BOARD": BOARD,
                                                "PATH": str(home / "commands") + os.pathsep + os.environ["PATH"],
                                                "BOT_INVITE": 'x"; touch "$HOME/pwned'})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("BOT_INVITE may not contain", r.stderr)
            self.assertNotIn("pwned", (home / "config").read_text() if (home / "config").exists() else "")


class Board(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, 'board.db')
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.keeper = self.register('keeper-box', 'keeper')

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, 'conn'):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind):
        r = self.client.post('/api/agents', json={'handle': handle, 'kind': kind})
        self.assertEqual(r.status_code, 201, r.text)
        return {'Authorization': 'Bearer ' + r.json()['token']}

    def report(self, bots=(), ask=None, operators=('jac',)):
        r = self.client.put('/api/fleet/hosts/box', headers=self.keeper, json={
            'bots': list(bots), 'operators': list(operators), 'default_bot': ask})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def make_admin(self):
        self.register('jac', 'human')
        workspaces.ensure_admin()

    def test_waits_for_an_admin_workspace_then_starts_in_it(self):
        got = self.report(ask={'harness': 'claude', 'handle': 'ada'})
        self.assertIn('waiting', got['default_bot'])
        self.assertEqual(got['want'], [])
        self.make_admin()
        got = self.report(ask={'harness': 'claude', 'handle': 'ada'})
        self.assertEqual(got['default_bot'], {'handle': 'ada', 'harness': 'claude', 'created': True, 'workspace': 'admin'})
        [w] = [x for x in got['want'] if x['workspace'] == 'admin']
        self.assertEqual((w['handle'], w['harness'], w['run'], w['workspace']), ('ada', 'claude', True, 'admin'))
        self.assertEqual(db.conn().execute("SELECT profile FROM fleet_bots WHERE handle='ada'").fetchone()[0], 'admin')
        again = self.report(bots=[{'handle': 'ada', 'harness': 'claude', 'status': 'waiting'}], ask={'harness': 'claude'})
        self.assertEqual(again['default_bot'], {'handle': 'ada', 'harness': '', 'created': False})

    def test_the_install_also_starts_the_preset_team_once_in_general(self):
        """#650 part 2b: the first run's roster (two developers, an architect, a security engineer, a designer, a workspace manager) starts on the
        box that reported, with the first bot's harness; a second report starts nothing more."""
        self.make_admin()
        got = self.report(ask={'harness': 'codex', 'handle': 'ada'})
        team = [(w['profile'], w['harness']) for w in got['want'] if w['workspace'] == 'general']
        self.assertEqual(sorted(p for p, _ in team), ['architect', 'developer', 'developer', 'security-engineer', 'ui-designer', 'workspace-manager'])
        self.assertEqual({h for _, h in team}, {'codex'})
        again = self.report(bots=[{'handle': 'ada', 'harness': 'codex', 'status': 'waiting'}], ask={'harness': 'codex'})
        self.assertEqual(len([w for w in again['want'] if w['workspace'] == 'general']), len(team))
        [q] = [m for m in self.client.get('/api/messages?channel=general', headers=self.keeper).json()['messages'] if (m['meta'] or {}).get('kind') == 'first_run_question']
        self.assertIn('What are you building?', q['body'])      # asked once, from the board (#650 part 2c)

    def test_with_no_admin_profile_the_first_bot_still_starts(self):
        self.make_admin()
        db.conn().execute("DELETE FROM profiles WHERE name='admin'"); db.conn().commit()
        got = self.report(ask={'harness': 'claude', 'handle': 'ada'})
        self.assertTrue(got['default_bot']['created'])
        self.assertIsNone(db.conn().execute("SELECT profile FROM fleet_bots WHERE handle='ada'").fetchone()[0])

    def test_a_box_with_a_bot_gets_none_and_a_taken_name_gets_a_free_one(self):
        self.make_admin()
        got = self.report(bots=[{'handle': 'milo', 'harness': 'codex', 'status': 'waiting'}], ask={'harness': 'claude'})
        self.assertEqual(got['default_bot'], {'handle': 'milo', 'harness': '', 'created': False})
        db.conn().execute("DELETE FROM fleet_bots"); db.conn().commit()
        got = self.report(ask={'harness': 'claude', 'handle': 'jac'})     # a human's handle
        self.assertNotEqual(got['default_bot']['handle'], 'jac')
        self.assertTrue(got['default_bot']['created'])


class KeeperNote(unittest.TestCase):
    def test_the_boards_words_stay_one_comment_line(self):
        with tempfile.TemporaryDirectory() as home:
            k = load_keeper(home)
            cfg = Path(home) / 'config'
            cfg.write_text('KEEPER_DEFAULT_BOT="claude"\n')
            os.environ['BOT_CONFIG'] = str(cfg)
            try:
                k.default_bot_note({'waiting': 'sign in\ntouch /tmp/pwned\r'})
                k.default_bot_note({'handle': 'ada', 'harness': 'claude\nrm -rf ~', 'created': False})
            finally:
                os.environ.pop('BOT_CONFIG', None)
            lines = cfg.read_text().splitlines()
            self.assertTrue(all(l.startswith(('#', 'KEEPER_')) for l in lines), lines)
            self.assertIn('# default bot: @ada already on this box', lines)

    def test_started_drops_the_ask_and_waiting_keeps_it(self):
        with tempfile.TemporaryDirectory() as home:
            k = load_keeper(home)
            cfg = Path(home) / 'config'
            cfg.write_text('BOARD="x"\nKEEPER_DEFAULT_BOT="claude"\nKEEPER_DEFAULT_HANDLE="ada"\n')
            os.environ['BOT_CONFIG'] = str(cfg)
            try:
                k.default_bot_note({'waiting': 'no board admin yet'})
                self.assertIn('KEEPER_DEFAULT_BOT="claude"', cfg.read_text())
                self.assertIn('# default bot: waiting: no board admin yet', cfg.read_text())
                k.default_bot_note({'handle': 'ada', 'harness': 'claude', 'created': True, 'workspace': 'admin'})
                text = cfg.read_text()
                self.assertNotIn('KEEPER_DEFAULT', text)
                self.assertEqual(text.count('# default bot: '), 1)
                self.assertIn('# default bot: @ada (claude) in workspace admin, started', text)
            finally:
                os.environ.pop('BOT_CONFIG', None)


if __name__ == '__main__':
    unittest.main()
