"""#1013: a bot whose launcher is up but cannot start a session, because it waits for its machine's consent or for a container runtime, is a
state of its own: "needs you", cannot work, with the launcher's own sentence as the reason. The Machines alerts, the bot's page and
GET /api/agents/<handle> say so; none says "waiting for work"."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, fleet_alerts             # noqa: E402
import agentpage                                     # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONSENT = "waiting for consent: the board says oz runs on its host; add the line oz to /Users/jac/.config/bot_board/host-bots-allowed on this machine"
NO_RUNTIME = "set to run in a container, but this box has no container runtime: install Docker or Podman, run bot_board containers, then restart the bots"


class BlockedStart(Base):
    def report(self, health, handle="oz"):
        return {"cores": 8, "load": 0.1, "mem_total_mb": 16000, "mem_free_mb": 9000, "os": "Darwin 25",
                "bots": [{"handle": handle, "harness": "claude", "status": "waiting", "serves": "", "health": health}]}

    def test_the_states_from_a_launchers_own_waits(self):
        for health, words in ((CONSENT, "waiting for its machine's consent"), (NO_RUNTIME, "no container runtime on its machine")):
            st = fleet.bot_state({"status": "waiting", "health": health})
            self.assertEqual((st["state"], st["words"], st["reason"], st["can_work"], st["up"]), ("needs you", words, health, False, True))
        self.assertTrue(fleet.bot_state({"status": "waiting", "health": "last run failed"})["can_work"], "an ordinary failed run still takes the next message")

    def test_the_words_are_the_launchers(self):
        launcher = (ROOT / "bin" / "bot").read_text()
        for lead, _ in fleet.WAITS:
            self.assertIn(lead, launcher, "bin/bot writes this sentence into the health line; bot_state matches its start")

    def test_the_machines_alert_names_the_bot_the_box_and_what_to_do(self):
        host = {"name": "jacs-m5", "reporting": True, "reported_at": db.now(), **self.report(CONSENT)}
        host["bots"] = [{**b, "state": fleet.bot_state(b, True)} for b in host["bots"]]
        built = fleet_alerts.build([host])
        self.assertEqual(len(built["alerts"]), 1)
        a = built["alerts"][0]
        self.assertEqual(a["title"], "@oz is waiting on jacs-m5")
        words = " ".join(p if isinstance(p, str) else p.get("code") or p.get("text") or "" for p in a["text"])
        self.assertIn("add the line oz to /Users/jac/.config/bot_board/host-bots-allowed", words)
        self.assertEqual(a["bots"], [{"handle": "oz", "host": "jacs-m5"}])

    def test_the_bots_page_and_the_agents_api_say_what_the_keeper_reports(self):
        keeper = self.register("keeper-m5", "keeper")
        self.register("oz", "claude-code")
        self.call("PUT", "/api/fleet/hosts/jacs-m5", self.report(CONSENT), auth=keeper)
        agent = self.call("GET", "/api/agents/oz")["agent"]
        self.assertEqual((agent["fleet"]["box"], agent["fleet"]["state"], agent["fleet"]["can_work"]), ("jacs-m5", "needs you", False))
        self.assertIn("host-bots-allowed", agent["fleet"]["reason"])
        page = agentpage.drawn(self.client, "oz")["html"]
        self.assertIn("now: waiting for its machine&#x27;s consent on jacs-m5", page.replace("&#39;", "&#x27;"))
        self.assertIn("add the line oz to /Users/jac/.config/bot_board/host-bots-allowed on this machine", page)
        self.call("PUT", "/api/fleet/hosts/jacs-m5", self.report(""), auth=keeper)
        self.assertNotIn("now: waiting for its machine", agentpage.drawn(self.client, "oz")["html"], "the line clears with the next report")
        self.assertEqual(self.call("GET", "/api/agents/oz")["agent"]["fleet"]["state"], "waiting")


if __name__ == "__main__":
    unittest.main()
