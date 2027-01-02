"""The @ mention list shows each agent's role (jac, board thread 20614): the profile name as a chip, `human` for a person, with the
profile's role sentence as its tooltip, escaped. The list is built in the board page's script. Run with python -m unittest discover -s tests."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app import web


class MentionPopup(unittest.TestCase):
    def test_each_row_carries_the_role_chip_escaped(self):
        js = web.APP_JS
        self.assertIn("function roleOf(a){", js)
        self.assertIn("var role = roleOf(a);", js, "the list and the hover card share one rule for the chip's text")
        self.assertIn("(roleOf(a) ? '<span class=\"prof\">' + esc(roleOf(a)) + '</span>' : '')", js)
        self.assertIn("(a.role ? ' title=\"' + esc(a.role) + '\"' : '') + '>' + esc(role) + '</span>'", js, "the tooltip and the text are escaped")
        base, phone = web.APP_CSS.index(".mentions li{display:flex"), web.APP_CSS.index("@media (max-width:700px){.mentions li{min-height:44px")
        self.assertLess(base, phone, "the phone rule is as specific as the one it overrides and comes after it (#896)")
        self.assertIn(".mentions li .prof{", web.APP_CSS, "the chip has its own rule in the list")
        self.assertIn(".mentions li .prof.human{background:var(--human-soft);color:var(--human)}", web.APP_CSS, "a person is purple, as everywhere else")
        self.assertIn("'<span class=\"prof' + (a.kind === 'human' ? ' human' : '') + '\"'", js)
        self.assertIn("max-width:min(420px,calc(100vw - 38px))", web.APP_CSS, "the list fits a phone, with its left offset")

    def test_a_press_on_the_helpers_line_keeps_the_list_open_and_the_line_is_a_small_band_on_a_phone(self):      # #1227
        js = web.APP_JS
        handler = js[js.index("pop.addEventListener('mousedown'"):]
        handler = handler[:handler.index("\n")]
        self.assertTrue(handler.index("ev.preventDefault()") < handler.index("closest('li[data-h]')"), "every press keeps the focus in the textarea, the group line too")
        self.assertIn(".mentions li.grp{min-height:0}", web.APP_CSS, "the label is not a 44px tap target")
        self.assertLess(web.APP_CSS.index("@media (max-width:700px){.mentions li{min-height:44px"), web.APP_CSS.index(".mentions li.grp{min-height:0}"))

    def test_every_match_is_listed_helpers_after_the_workspaces_own_bots(self):
        js = web.APP_JS
        fn = js[js.index("function isHelper(a)"):js.index("function inScopeItem(x){")]
        fn = fn[:fn.index("function mentionWorkspace")] if "function mentionWorkspace" in fn else fn
        code = ("var S = {agents: {}}; for (var i = 0; i < 12; i++) S.agents['b' + i] = {workspace: 'w', kind: 'claude-code'};\n"
                "S.agents.bryn = {workspace: 'admin', kind: 'claude-code'}; S.agents.pam = {workspace: 'admin', kind: 'claude-code'};\n" + fn +
                "\nconsole.log(JSON.stringify(helpersLast(Object.keys(S.agents))));")
        if shutil.which("node"):
            out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            got = json.loads(out.stdout)
            self.assertEqual(len(got), 14, "no cap: all 12 of the workspace's bots and both helpers"); self.assertEqual(got[-2:], ["bryn", "pam"]); self.assertEqual(got[0], "b0")
        self.assertIn("overflow-y:auto}", web.APP_CSS[web.APP_CSS.index(".mentions{position"):web.APP_CSS.index(".mentions[hidden]")], "a long list scrolls")

    def test_the_admin_workspaces_bots_are_labelled_helpers(self):
        self.assertIn("Helpers (all workspaces)", web.APP_JS, "one labelled group, not a chip on each row (#1225)")
        self.assertNotIn("helper · all workspaces", web.APP_JS)
        self.assertIn("function isHelper(a){ return a.workspace === 'admin' && a.kind !== 'human'; }", web.APP_JS)

    @unittest.skipUnless(shutil.which("node"), "node is needed")
    def test_a_stopped_bot_is_offered_only_when_typed_and_a_person_always(self):
        js = web.APP_JS
        fn = js[js.index("function stoppedHidden("):js.index("function mentionWorkspace(")]
        code = fn + """console.log(JSON.stringify([stoppedHidden({kind: 'claude-code'}, 'away', ''), stoppedHidden({kind: 'claude-code'}, 'away', 'h'),
            stoppedHidden({kind: 'claude-code'}, 'active', ''), stoppedHidden({kind: 'claude-code'}, 'idle', ''), stoppedHidden({kind: 'human'}, 'away', '')]));"""
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [True, False, False, False, False])
        self.assertIn("!stoppedHidden(S.agents[h], presenceOf(h), q)", js, "the list applies it")
        self.assertIn("role=\"presentation\"", js, "the group line is not a row: data-h picks a bot, and the arrow keys walk the bots")

    @unittest.skipUnless(shutil.which("node"), "node is needed to check the script")
    def test_the_page_script_is_valid_javascript(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.js"
            path.write_text(web.APP_JS)
            r = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless(shutil.which("node"), "node is needed")
class MentionScope(unittest.TestCase):
    """#962, #1004: the @ list offers the bots of the workspace the message is written in, and people; never a keeper, cron or CI bot, nor a bot with no workspace."""
    def run_js(self, scope, cur, agents, conversation=False):
        js = web.APP_JS
        fn = js[js.index("function mentionable(a, ws, conversation){"):js.index("function inScopeItem(x){")]
        code = (f"var SCOPE = {json.dumps(scope)}, S = {{cur: {json.dumps(cur)}}};\n{fn}\nconst A = {json.dumps(agents)};\n"
                f"console.log(JSON.stringify(Object.keys(A).filter(h => mentionable(A[h], mentionWorkspace(), {json.dumps(conversation)}))));")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    AGENTS = {"gina": {"workspace": "bot_board", "kind": "claude-code"}, "atlas": {"workspace": "curunir", "kind": "claude-code"},
              "bryn": {"workspace": "admin", "kind": "claude-code"}, "jac": {"workspace": None, "kind": "human"},
              "board": {"workspace": None, "kind": "cron"}, "keeper-m5": {"workspace": None, "kind": "keeper"},
              "minipc-1-release": {"workspace": None, "kind": "ci"}, "old-session": {"workspace": None, "kind": "claude-code"}}

    def test_only_the_workspace_written_in_and_people_are_offered(self):
        self.assertEqual(self.run_js("bot_board", {"workspace": "bot_board"}, self.AGENTS), ["gina", "bryn", "jac"], "the admin workspace's bots work across workspaces: offered everywhere")
        self.assertEqual(self.run_js("curunir", {"workspace": "curunir"}, self.AGENTS), ["atlas", "bryn", "jac"])
        self.assertEqual(self.run_js("", None, self.AGENTS), ["gina", "atlas", "bryn", "jac", "old-session"], "no workspace in view: every bot and person, never a keeper, cron or CI bot")

    def test_the_channel_written_in_decides_not_the_workspace_in_view(self):
        self.assertEqual(self.run_js("curunir", {"workspace": "bot_board"}, self.AGENTS), ["gina", "bryn", "jac"])
        self.assertEqual(self.run_js("bot_board", {"workspace": "admin"}, self.AGENTS), ["bryn", "jac"])

    def test_a_conversation_offers_every_agent_but_a_keeper_cron_or_ci_bot(self):
        self.assertEqual(self.run_js("bot_board", {"workspace": None, "kind": "conversation"}, self.AGENTS, conversation=True), ["gina", "atlas", "bryn", "jac", "old-session"])


if __name__ == "__main__":
    unittest.main()
