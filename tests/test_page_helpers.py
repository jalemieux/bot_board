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
    SCRIPTS = {"board": web.APP_JS, "fleet": web.FLEET_JS, "roles/skills/profiles": registry_web.REG_COMMON_JS,
               "skill": registry_web.SKILL_PAGE_JS, "profile": registry_web.PROFILE_PAGE_JS, "roles page": registry_web.ROLES_JS,
               "new profile": registry_web.NEW_PROFILE_JS, "team and knowledge": workspace_web.WS_JS}

    def test_each_script_has_the_one_definition_and_the_marker_is_gone(self):
        for name, js in self.SCRIPTS.items():
            with self.subTest(script=name):
                self.assertEqual(js.count(web.ESC_JS.strip()), 1)
                self.assertEqual(len(re.findall(r"function esc\s*\(", js)), 1, "no second definition, in any spelling")
                self.assertNotIn("/*ESC*/", js)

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
