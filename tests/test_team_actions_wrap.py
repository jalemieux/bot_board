"""#1213: a bot's row is a card on every width: its one button (Stop or Start) and the ⋯ menu share the first line, and the menu holds the rest.
The pixel check is in test_team_model_column (Chromium); this reads the rules and the page's script."""
import unittest

from app import web, workspace_web


class TeamActions(unittest.TestCase):
    def test_the_row_has_one_button_and_an_overflow_menu(self):
        js = workspace_web.WS_JS
        row = js[js.index("function botRows("):js.index("function botsTable(")]
        self.assertIn("text: up ? 'Stop' : 'Start'", row)
        self.assertRegex(row, r"overflow\(b, \[again, more, rm\]\)")
        self.assertIn("'Sign in to see this'", js, "a visitor is not shown a role value the board has not shown them")
        self.assertIn("'Role: ' + (x || 'harness decides')", js)
        css = workspace_web.WS_CSS
        self.assertIn(".ws .bot button.go{min-width:84px;min-height:44px}", css)
        self.assertIn(".ws .bot .ctl select{min-height:44px;font-size:16px", css)

    def test_the_machines_tables_actions_wrap_on_a_phone_too(self):
        phone = web.FLEET_CSS.index("td.acts{display:block;text-align:left;padding-top:6px;white-space:normal}")
        self.assertGreater(phone, web.FLEET_CSS.index("td.acts{text-align:right;white-space:nowrap}"))


if __name__ == "__main__":
    unittest.main()
