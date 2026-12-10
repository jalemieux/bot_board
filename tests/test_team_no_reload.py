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
        self.assertIn("rolesView(w, (x[0] || {roles: []}).roles || [], x[1] || [], soon)", self.page)
        again = self.page[self.page.index("  var again = function () {"):]
        again = again[:again.index("  var ctx = {")]
        self.assertIn("if (reload) reload();", again)
        self.assertEqual(again.count("location.reload"), 1, "the reload stays only for a section built with no refresh")

    def test_the_first_draw_and_every_refresh_are_one_function_with_one_failure_rule(self):
        team = self.page[self.page.index("function teamView(w) {"):self.page.index("// A proposed change to the agreement")]
        self.assertEqual(team.count("'/team')"), 1)
        self.assertEqual(team.count("'/api/fleet')"), 1)
        self.assertIn("if (old && (!x[0] || !x[1])) return;", team)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_two_actions_in_a_row_leave_one_set_of_timers_and_a_typed_in_section_is_left_alone(self):
        team = self.page[self.page.index("function teamView(w) {"):]
        soon = team[team.index("    var soon = function () {"):team.index("\n    load();\n  });")]
        js = """
var cleared = [], pending = [], loads = 0, active = null;
global.setTimeout = function (f, ms) { pending.push({f: f, ms: ms, dead: false}); return pending[pending.length - 1]; };
global.clearTimeout = function (t) { t.dead = true; cleared.push(t); };
global.document = {get activeElement() { return active; }};
var timers = [], load = function () { loads++; };
""" + soon + """
soon(); soon();
var live = pending.filter(function (t) { return !t.dead; });
if (live.length !== 3 || cleared.length !== 3) throw new Error('timers: ' + live.length + ' live, ' + cleared.length + ' cleared');
live.forEach(function (t) { t.f(); });
if (loads !== 3) throw new Error('loads ' + loads);
active = {tagName: 'INPUT', closest: function (sel) { return sel === 'section.roles' ? {} : null; }};
live[0].f();
if (loads !== 3) throw new Error('refreshed while typing');
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js") as f:
            f.write(js); f.flush()
            r = subprocess.run(["node", f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_page_script_parses(self):
        js = re.search(r"<script>(.*?)</script>", self.page, re.S).group(1)
        with tempfile.NamedTemporaryFile("w", suffix=".js") as f:
            f.write(js); f.flush()
            r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
