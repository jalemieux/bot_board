"""#1173 unit 2b (jean's points 5 to 7): what docker-compose.yml's Forgejo publishes and allows."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = (ROOT / "docker-compose.yml").read_text()
FORGEJO = COMPOSE[COMPOSE.index("\n  forgejo:"):]


class ForgejoCompose(unittest.TestCase):
    def test_no_ssh_port_is_published_and_ssh_is_off(self):
        self.assertNotIn("2222", FORGEJO.split("environment:")[0])
        self.assertIn('FORGEJO__server__DISABLE_SSH: "true"', FORGEJO)
        ports = re.findall(r'^\s+- "([^"]+)"', FORGEJO.split("volumes:")[0], re.M)
        self.assertEqual({p.rsplit(":", 1)[-1] for p in ports}, {"3000"}, ports)

    def test_webhooks_go_to_the_board_only_unless_asked(self):
        line = re.search(r"FORGEJO__webhook__ALLOWED_HOST_LIST: (.*)", FORGEJO).group(1)
        self.assertEqual(line, "${FORGEJO_WEBHOOK_HOSTS:-bot_board}")
        for wide in ("private", "loopback", "100.64.0.0/10"):
            self.assertNotIn(wide, line)

    def test_the_image_is_pinned_by_digest_and_can_be_moved(self):
        line = re.search(r"^\s+image: (.*)", FORGEJO, re.M).group(1)
        self.assertRegex(line, r"\$\{FORGEJO_IMAGE:-codeberg\.org/forgejo/forgejo:17@sha256:[0-9a-f]{64}\}")

    def test_the_forgejo_ports_follow_the_boards_bind_address(self):
        self.assertIn('"${BOT_BOARD_BIND_IP:-127.0.0.1}:3000:3000"', FORGEJO)

    def test_the_webhook_target_forge_setup_makes_is_the_one_allowed(self):
        setup = (ROOT / "deploy" / "forge-setup").read_text()
        self.assertIn("http://bot_board:8080/api/hooks/forgejo", setup)


if __name__ == "__main__":
    unittest.main()
