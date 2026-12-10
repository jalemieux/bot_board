"""#1048, unit 2 of docs/model-and-usage.md: the launcher reads the bot's model and effort from GET /api/me at each run, maps them with one
function, harness_model_args, and passes the model as one quoted argument. The two functions are cut out of bin/bot and run under bash with
a stand-in for the board's answer. Run with python -m unittest discover -s tests."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import fleet  # noqa: E402

SRC = (ROOT / "bin" / "bot").read_text()
FUNCS = SRC[SRC.index("MODEL_RE='"):SRC.index("run_harness() {")]


def bash(script, me=None, opencode_file=None, harness="claude"):
    """Run resolve_run_model with `me` as the board's GET /api/me answer (None: the board does not answer). Returns the run's variables."""
    with tempfile.TemporaryDirectory() as state:
        if opencode_file is not None:
            (Path(state) / "opencode-model").write_text(opencode_file)
        prog = ("STATE=%s HARNESS=%s HANDLE=tbot BOARD=http://x\nlog() { echo \"LOG: $*\" >&2; }\n" % (state, harness) +
                ("api() { cat <<'EOF'\n%s\nEOF\n}\n" % json.dumps(me) if me is not None else "api() { return 22; }\n") + FUNCS + script)
        r = subprocess.run(["bash", "-c", prog], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.split("\n")[:-1], r.stderr


DUMP = 'printf "%s\\n" "${#MODEL_ARGS[@]}"; for a in ${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}; do printf "<%s>\\n" "$a"; done; echo "used=$RUN_MODEL|$RUN_EFFORT|$RUN_MODEL_FROM|$RUN_MODEL_NOTE"'


def resolve(me, **kw):
    return bash("resolve_run_model\n" + DUMP, me=me, **kw)


def mine(model, effort, frm="bot"):
    return {"handle": "tbot", "model": {"model": model, "effort": effort, "from": frm}}


@unittest.skipUnless(shutil.which("bash"), "bash is needed")
class LauncherModel(unittest.TestCase):
    def test_claude_gets_the_model_and_effort_each_as_one_argument(self):
        out, _ = resolve(mine("opus", "high"))
        self.assertEqual(out, ["4", "<--model>", "<opus>", "<--effort>", "<high>", "used=opus|high|bot|"])

    def test_the_role_default_is_recorded_as_such(self):
        out, _ = resolve(mine("sonnet", None, "role"))
        self.assertEqual(out[-1], "used=sonnet||role|")

    def test_nothing_set_runs_the_harness_default_with_no_flags(self):
        for me in (mine(None, None, "default"), {"handle": "tbot"}, None):     # the last two: a board older than the launcher, a board that does not answer
            with self.subTest(me=me):
                out, _ = resolve(me)
                self.assertEqual(out, ["0", "used=||default|"])

    def test_a_crafted_model_is_never_passed(self):
        for bad in ("--dangerously-skip-permissions", "-x", "a b", "$(id)", "x;rm", "x`id`", "a\nb", "x" * 101, "o'pus", 'o"pus', "a|b", "a&b", "a>b", "é"):
            with self.subTest(model=bad):
                out, err = resolve(mine(bad, "low"))
                self.assertNotIn("<--model>", out)
                self.assertEqual(out[0:3], ["2", "<--effort>", "<low>"], "the effort still goes: it is its own word from a fixed list")
                self.assertIn("does not fit the pattern", out[-1]); self.assertIn("does not fit the pattern", err)
                self.assertTrue(out[-1].startswith("used=|low|"))

    def test_an_effort_the_launcher_does_not_know_is_not_passed(self):
        for bad in ("ultra", "--max", "high;id", "HIGH", "$(id)"):
            with self.subTest(effort=bad):
                out, _ = resolve(mine("opus", bad))
                self.assertEqual(out[:3], ["2", "<--model>", "<opus>"])
                self.assertNotIn("<--effort>", out)
                self.assertIn("does not know", out[-1])

    def test_every_effort_word_the_board_offers_is_handled(self):
        """The board's list (app/fleet.py HARNESS_MODELS) and the launcher's case move together: a word the board offers is passed, for the harness it is offered for."""
        for harness, spec in fleet.HARNESS_MODELS.items():
            for effort in spec["efforts"]:
                with self.subTest(harness=harness, effort=effort):
                    out, _ = bash('harness_model_args %s opus%s %s\n%s' % (harness, "" if harness == "claude" else "/x", effort, DUMP), harness=harness)
                    self.assertIn("<--effort>", out); self.assertIn("<%s>" % effort, out)
        # and a harness the board offers none for gets none
        out, _ = bash("harness_model_args opencode p/m high\n" + DUMP)
        self.assertNotIn("<--effort>", out)

    def test_a_harness_the_board_does_not_set_gets_nothing(self):
        for harness in ("codex", "copilot"):
            out, _ = bash("harness_model_args %s opus high\n%s" % (harness, DUMP))
            self.assertEqual(out[0], "0", harness)

    def test_opencode_takes_provider_slash_model_and_no_effort(self):
        out, _ = resolve(mine("llama.cpp/qwen3.6-chat", "high"), harness="opencode")
        self.assertEqual(out[0], "2"); self.assertNotIn("<--effort>", out)
        out, err = resolve(mine("opus", None), harness="opencode")          # a role's bare alias does not fit opencode
        self.assertEqual(out[0], "0"); self.assertIn("provider/model", out[-1])

    def test_the_boards_model_wins_over_the_legacy_opencode_file(self):
        out, _ = resolve(mine("a/board", None), harness="opencode", opencode_file="b/file\n")
        self.assertIn("<a/board>", out); self.assertNotIn("<b/file>", out)
        self.assertTrue(out[-1].startswith("used=a/board||bot"), out[-1])

    def test_the_legacy_opencode_file_is_used_only_when_the_board_has_none_and_is_checked(self):
        for me in (mine(None, None, "default"), {"handle": "tbot"}, None):
            out, _ = resolve(me, harness="opencode", opencode_file="b/file\n")
            self.assertEqual(out[:3], ["2", "<--model>", "<b/file>"]); self.assertTrue(out[-1].startswith("used=b/file||file"), out[-1])
        for bad in ("--bad x\n", "noslash\n"):
            out, _ = resolve(None, harness="opencode", opencode_file=bad)
            self.assertEqual(out[0], "0"); self.assertIn("not passed", out[-1])

    def test_a_value_with_whitespace_or_a_wrong_type_from_the_board_is_not_passed(self):
        for me in ({"model": {"model": ["opus"], "effort": 5, "from": "bot"}}, {"model": "opus"}, {"model": None}, {"model": {"model": "a b", "effort": "low"}}):
            with self.subTest(me=me):
                out, _ = resolve(me)
                self.assertNotIn("<--model>", out); self.assertNotIn("<opus>", out)

    def test_the_run_wiring(self):
        """run_harness reads the board before it builds the command, claude gets MODEL_ARGS on a first run and on a resume, opencode_run uses them
        and not the file directly, and the record says what the run used."""
        rh = SRC[SRC.index("run_harness() {"):SRC.index("opencode_run() {")]
        self.assertLess(rh.index("resolve_run_model"), rh.index("claude -p"))
        self.assertEqual(rh.count('${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"}'), 2, "first run and resume")
        oc = SRC[SRC.index("opencode_run() {"):SRC.index("# classify_run <exit>")]
        self.assertIn("MODEL_ARGS", oc); self.assertNotIn("cat \"$STATE/opencode-model\"", oc)
        for key in ('"model": os.environ.get("RUN_MODEL")', '"effort": os.environ.get("RUN_EFFORT")', '"model_from"', '"model_note"'):
            self.assertIn(key, SRC)
        self.assertNotIn("eval", FUNCS.replace("eval-", ""), "the model never goes through eval")

    def test_bin_bot_is_valid_bash(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "bin" / "bot")], capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
