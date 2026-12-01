"""#947: the browser tab names the workspace in view, not the board: the board page's four titles (a channel, unread, mentions, a thread)
end in tabName(), which is the scope or, with none, the board's name. Run with python -m unittest discover -s tests."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import web


class TabTitle(unittest.TestCase):
    def test_every_title_of_the_board_page_ends_in_the_workspace_in_view(self):
        js = web.APP_JS
        self.assertIn("function tabName(){ return SCOPE || INIT.name; }", js)
        titles = re.findall(r"document\.title = [^\n]*", js)
        self.assertEqual(len(titles), 4, titles)
        for t in titles:
            self.assertTrue(t.rstrip().endswith("' + tabName();"), t)
            self.assertNotIn("INIT.name", t)


if __name__ == "__main__":
    unittest.main()
