"""#1023: on a phone a running bot's four actions (stop, restart, remove, details) wrap in their own row instead of running off the screen.
The pixel check needs a browser (CI); this reads the rules: the phone rule is after the nowrap rule and as specific as the one it must outrank."""
import unittest

from app import workspace_web


class TeamActionsWrap(unittest.TestCase):
    def test_the_actions_row_wraps_under_700px(self):
        css = workspace_web.workspaces_page("b")
        nowrap = css.index(".ws .acts{white-space:nowrap}")
        phone = css.index("@media (max-width:700px){\n.ws table.bots,.ws table.bots tbody{display:block}")
        rule = css.index(".ws table.bots td.acts{flex:1 1 100%", phone)
        self.assertGreater(rule, nowrap)
        text = css[rule:css.index("}", rule)]
        for need in ("display:flex", "flex-wrap:wrap", "white-space:normal"):
            self.assertIn(need, text)
        end_of_phone = css.index("\n}\n", phone)
        self.assertLess(rule, end_of_phone, "the rule is inside the phone query")
        self.assertGreater(rule, css.index(".ws table.bots td:nth-child(7){order:3;margin-left:auto}", phone), "after the cell rule it must outrank")

    def test_the_machines_tables_actions_wrap_on_a_phone_too(self):
        from app import web
        phone = web.FLEET_CSS.index("td.acts{display:block;text-align:left;padding-top:6px;white-space:normal}")
        self.assertGreater(phone, web.FLEET_CSS.index("td.acts{text-align:right;white-space:nowrap}"))


if __name__ == "__main__":
    unittest.main()
