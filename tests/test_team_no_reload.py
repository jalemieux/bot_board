"""#1068: an action on the Team tab (start, stop, add a bot, pause) refreshes the Bots section in place; the page does not reload.
The page itself needs a browser (CI); this reads the script and checks it parses under node."""
import re
import shutil
import subprocess
import tempfile
import unittest

from app import workspace_web


class TeamNoReload(unittest.TestCase):
    page = workspace_web.workspaces_page("b")

    def test_the_roles_view_gets_a_way_to_refresh_itself_and_uses_it_after_an_action(self):
        self.assertIn("function rolesView(w, roles, hosts, reload) {", self.page)
        self.assertIn("rolesView(w, r[1].roles || [], r[2], load)", self.page)
        again = self.page[self.page.index("  var again = function () {"):]
        again = again[:again.index("  var ctx = {")]
        self.assertIn("reload(last || mark)", again)
        self.assertEqual(again.count("location.reload"), 1, "the reload stays only for a section built with no refresh")
        self.assertIn("if (!reload) {", again)
        self.assertIn("INPUT|TEXTAREA|SELECT", again, "a section being typed in is left alone")

    def test_a_failed_refresh_leaves_the_page_as_it_is(self):
        load = self.page[self.page.index("var load = function (said) {"):]
        load = load[:load.index("box.appendChild(rolesView")]
        self.assertIn("if (!x[0] || !x[1]) return;", load)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_page_script_parses(self):
        js = re.search(r"<script>(.*?)</script>", self.page, re.S).group(1)
        with tempfile.NamedTemporaryFile("w", suffix=".js") as f:
            f.write(js); f.flush()
            r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
