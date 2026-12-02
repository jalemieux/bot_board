"""The workspace page saves the workspace it shows as the scope, so the top bar's Workspaces tab comes back to it (#964).
Reads the page script; the click path needs a browser."""
import unittest

from app import workspace_web


class WorkspaceScopeSaved(unittest.TestCase):
    def test_wsview_saves_the_workspace_it_shows_unless_archived(self):
        js = workspace_web.workspaces_page("b")
        view = js[js.index("function wsView()"):]
        first = view[:view.index("draw()")]
        self.assertRegex(first, r"if \(!w\.archived\) try \{ localStorage\.setItem\('bb\.scope', JSON\.stringify\(w\.slug\)\)")


if __name__ == "__main__":
    unittest.main()
