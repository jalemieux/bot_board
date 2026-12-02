"""A role's or skill's row actions, and the machines table's buttons, are 44px high on a phone (#958).
The pixel check needs Chromium (CI); this reads the rules: a phone rule after the rule it overrides and as specific."""
import re
import unittest

from app import registry_web, web


class PhoneTapTargets(unittest.TestCase):
    def test_row_actions_have_a_phone_rule_after_the_base_rule(self):
        css = registry_web.REG_CSS
        base = css.index(".fleet-page .reg .acts a.act{")
        phone = css.index("@media(max-width:760px){.fleet-page .reg .acts a.act,")
        self.assertGreater(phone, base)
        self.assertRegex(css[phone:phone + 400], r"min-height:44px")

    def test_machines_table_buttons_have_a_phone_rule(self):
        self.assertRegex(web.FLEET_CSS, r"table\.bots td\.acts>button\{min-height:44px")

    def test_desktop_rows_do_not_grow(self):
        css = registry_web.REG_CSS
        for m in re.finditer(r"min-height:44px", css):
            self.assertIn("@media(max-width:760px)", css[:m.start()][-200:])


if __name__ == "__main__":
    unittest.main()
