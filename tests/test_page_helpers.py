"""#1102: the page scripts share one `esc` (HTML-escape), a constant of script text spliced at a marker like URL_END_JS, and each script that uses
it has that one definition and no other. Run with python -m unittest discover -s tests."""
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import registry_web, web, workspace_web


class SharedEsc(unittest.TestCase):
    # a page's script as served: the board and the workspace page start with the switcher, which carries esc for both
    SCRIPTS = {"board": web.WS_SWITCHER_JS + web.APP_JS, "fleet": web.FLEET_JS, "roles/skills/profiles": registry_web.REG_COMMON_JS,
               "skill": registry_web.SKILL_PAGE_JS, "profile": registry_web.PROFILE_PAGE_JS, "roles page": registry_web.ROLES_JS,
               "new profile": registry_web.NEW_PROFILE_JS, "team and knowledge": web.WS_SWITCHER_JS + workspace_web.WS_JS, "search": web.SEARCH_JS, "agent": web.AGENT_JS}

    def test_each_script_has_the_one_definition_and_the_marker_is_gone(self):
        for name, js in self.SCRIPTS.items():
            with self.subTest(script=name):
                self.assertEqual(js.count(web.ESC_JS.strip()), 1)
                self.assertEqual(len(re.findall(r"function esc\s*\(", js)), 1, "no second definition, in any spelling")
                self.assertNotIn("/*ESC*/", js)
                self.assertEqual(js.count("replace(/[&<>\"']/g"), 1, "no other function that escapes the same five characters, under any name")

    def test_each_script_that_shows_a_time_has_the_one_ago_in_sages_words(self):
        from app import usage_web
        scripts = dict(self.SCRIPTS, usage=usage_web.USAGE_PURE_JS)
        for name in ("roles page", "team and knowledge", "usage", "fleet", "search", "agent"):
            with self.subTest(script=name):
                self.assertEqual(scripts[name].count(web.AGO_JS.strip()), 1)
                self.assertEqual(len(re.findall(r"function (?:ago|fleetAgo|agoText)\s*\(", scripts[name])), 1, "no second one under another name")
        self.assertEqual(len(re.findall(r"function (?:ago|agoText|fleetAgo)\s*\(", web.APP_JS)), 0, "the board page has no ago of its own")

    @unittest.skipUnless(shutil.which("node"), "node is needed")
    def test_ago_says_just_now_then_min_h_d_and_a_dash_for_no_time(self):
        out = subprocess.run(["node", "-e", web.AGO_JS + """
const now = Date.parse('2026-12-11T12:00:00Z'), at = s => new Date(now - s * 1000).toISOString();
console.log(JSON.stringify([ago(at(5), now), ago(at(59), now), ago(at(60), now), ago(at(300), now), ago(at(3 * 3600), now), ago(at(2 * 86400), now), ago(null, now), ago('', now), ago('nonsense', now), ago(at(-30), now)]));"""],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), '["just now","just now","1 min ago","5 min ago","3 h ago","2 d ago","—","—","—","just now"]')

    def test_the_servers_ago_says_the_same_words(self):
        from datetime import datetime, timedelta, timezone
        at = lambda secs: (datetime.now(timezone.utc) - timedelta(seconds=secs)).isoformat()
        self.assertEqual([web.ago(at(5)), web.ago(at(300)), web.ago(at(3 * 3600 + 5)), web.ago(at(2 * 86400 + 5)), web.ago(None), web.ago("")],
                         ["just now", "5 min ago", "3 h ago", "2 d ago", "—", "—"])

    def test_the_machines_page_takes_it_from_the_fleet_script_it_follows(self):
        self.assertNotIn("function esc", web.MACHINES_JS)

    @unittest.skipUnless(shutil.which("node"), "node is needed")
    def test_it_escapes_what_a_page_puts_in_markup_and_treats_null_as_empty(self):
        out = subprocess.run(["node", "-e", web.ESC_JS + "console.log(JSON.stringify([esc('<a href=\"x\">it\\'s & co</a>'), esc(null), esc(undefined), esc(0), esc('')]))"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), '["&lt;a href=&quot;x&quot;&gt;it&#x27;s &amp; co&lt;/a&gt;","","","0",""]')


if __name__ == "__main__":
    unittest.main()
