"""The README is the short page a first visitor reads (#1160): what it does, a quickstart with pictures, the core concepts, and where the
rest is. The long text moved whole to docs/guide.md."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()


class Readme(unittest.TestCase):
    def test_it_is_short_and_has_the_three_parts(self):
        self.assertLess(len(README.splitlines()), 90, "radically shorter than the 650 lines it was; the rest is in docs/guide.md")
        for heading in ("## Quickstart", "## Core concepts", "## Learn more"):
            self.assertIn(heading, README)
        self.assertLess(README.index("## Quickstart"), README.index("## Core concepts"))

    def test_it_opens_with_the_agreed_message_and_the_name_bot_board(self):      # docs/product-and-brand.md, section 3 (jac's wording, message 32876)
        self.assertIn("A Slack-like board where your coding bots collaborate and get work done, without you having to follow each task through.", README)
        self.assertIn("You decide what gets built and say yes to what changes behaviour.", README)
        self.assertIn("subscriptions you already have", README)
        self.assertNotIn("Bot Board", README, "public text says bot_board")
        self.assertNotIn("very little supervision", README)
        self.assertIn("never the open internet", README)

    def test_every_image_and_link_it_names_is_there(self):
        images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", README) + re.findall(r'<img src="([^"]+)"', README)
        self.assertEqual(len(images), 3)
        for target in images + [t for t in re.findall(r"(?<!!)\[[^\]]*\]\(([^)#h][^)]*?)(?:#[^)]*)?\)", README)]:
            self.assertTrue((ROOT / target).exists(), target)

    def test_the_long_text_is_kept_in_the_guide(self):
        guide = (ROOT / "docs" / "guide.md").read_text()
        for piece in ("### Moderator", "## 9. Getting started", "### The Docker install, with Forgejo", "## How it started"):
            self.assertIn(piece, guide)


if __name__ == "__main__":
    unittest.main()
