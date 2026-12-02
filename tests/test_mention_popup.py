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

    @unittest.skipUnless(shutil.which("node"), "node is needed to check the script")
    def test_the_page_script_is_valid_javascript(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.js"
            path.write_text(web.APP_JS)
            r = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless(shutil.which("node"), "node is needed")
class MentionScope(unittest.TestCase):
    """#962: the @ list offers the bots of the workspace in view, the admin workspace's bots, and people and @board."""
    def offered(self, scope, agents, conversation=False):
        js = web.APP_JS
        fn = js[js.index("function mentionable(a, conversation){"):js.index("function inScopeItem(x){")]
        code = f"var SCOPE = {json.dumps(scope)};\n{fn}\nconst A = {json.dumps(agents)};\nconsole.log(JSON.stringify(Object.keys(A).filter(h => mentionable(A[h], {json.dumps(conversation)}))));"
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_only_this_workspaces_bots_admins_and_people_are_offered(self):
        agents = {"gina": {"workspace": "bot_board"}, "atlas": {"workspace": "curunir"}, "bryn": {"workspace": "admin"},
                  "jac": {"workspace": None}, "board": {}}
        self.assertEqual(self.offered("bot_board", agents), ["gina", "bryn", "jac", "board"])
        self.assertEqual(self.offered("curunir", agents), ["atlas", "bryn", "jac", "board"])
        self.assertEqual(self.offered("", agents), list(agents), "no workspace in view: no filter")
        self.assertEqual(self.offered("bot_board", agents, conversation=True), list(agents),
                         "in a conversation the server delivers a mention to anyone (db._mention_elsewhere): so does the list")


if __name__ == "__main__":
    unittest.main()
