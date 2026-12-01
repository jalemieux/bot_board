"""#943: `fleetUp` in the fleet pages' script (FLEET_ALERTS_JS) says a bot is up for the same statuses as `fleet.UP`, which the board uses for the
same question. Two spellings of one rule must not drift. Run with python -m unittest discover -s tests."""
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import fleet, web


def fleet_up_source() -> str:
    m = re.search(r"function fleetUp\(status\) \{.*?\n", web.FLEET_ALERTS_JS)
    assert m, "fleetUp is not in FLEET_ALERTS_JS any more: pin its replacement here"
    return m.group(0)


class FleetUpPin(unittest.TestCase):
    def test_the_script_names_exactly_the_statuses_fleet_up_does(self):
        words = re.findall(r"indexOf\('([a-z]+)'\) === 0", fleet_up_source())
        self.assertEqual(tuple(words), fleet.UP, "FLEET_ALERTS_JS fleetUp and fleet.UP name different statuses")

    @unittest.skipUnless(shutil.which("node"), "node is needed")
    def test_it_answers_as_the_board_does_for_each_status(self):
        samples = ["waiting", "running", "waiting 3s", "running (2 turns)", "stopped", "", "  waiting", "login needed", None]
        js = fleet_up_source() + "\nconst s = %s;\nconsole.log(JSON.stringify(s.map(fleetUp)));" % repr(samples).replace("None", "null")
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        import json
        ours = json.loads(out.stdout)
        board = [bool(s) and str(s).startswith(fleet.UP) for s in samples]
        self.assertEqual(ours, board, dict(zip(map(str, samples), zip(ours, board))))


if __name__ == "__main__":
    unittest.main()
