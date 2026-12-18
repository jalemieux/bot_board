"""#1135: the Team tab's bots table has a "Model and thinking" column (sage's option A). The cell's words are tested under node; the
phone layout and the button-to-dialog path in Chromium (CI has it; skipped without Playwright)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fastapi.testclient import TestClient       # noqa: E402
from app import db, fleet, main, usage, workspace_web   # noqa: E402
import bare_board                                # noqa: E402

CELL = workspace_web.WS_JS[workspace_web.WS_JS.index("function modelCell(b, up, human)"):workspace_web.WS_JS.index("function modelPick(")]


def cell(b, up=True, human=True):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    js = ("function ago(iso){return '7 d ago';}\n" + CELL + f"\nconsole.log(JSON.stringify(modelCell({json.dumps(b)}, {json.dumps(up)}, {json.dumps(human)})));")
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


class CellWords(unittest.TestCase):
    M = {"sets": True, "efforts_offered": True, "role": "developer-4", "model": None, "effort": None, "own_model": None, "own_effort": None}

    def test_each_value_says_where_it_comes_from(self):
        c = cell({"harness": "claude", "model": dict(self.M, model="claude-sonnet-5-5", effort="medium")})
        self.assertEqual((c["l1"], c["tag1"], c["l2"], c["tag2"]), ("claude-sonnet-5-5", "from the role", "Thinking: medium", "from the role"))
        c = cell({"harness": "claude", "model": dict(self.M, model="opus", own_model="opus", effort="high", own_effort="high")})
        self.assertEqual((c["tag1"], c["tag2"]), ("set for this bot", "set for this bot"))

    def test_nothing_known_says_so_and_never_default(self):
        c = cell({"harness": "claude", "model": self.M})
        self.assertEqual((c["l1"], c["unknown"], c["l2"], c["l2unknown"]), ("No model reported yet", True, "Thinking: its harness decides", True))
        self.assertNotIn("default", json.dumps(c))
        c = cell({"harness": "claude", "model": self.M}, human=False)
        self.assertEqual(c["l1"], "Sign in to see the last model", "a visitor is never given the last run, so the cell does not say none was reported")

    def test_a_reported_model_always_says_how_long_ago_for_a_running_bot_and_a_stopped_one(self):
        m = dict(self.M, last_model="claude-sonnet-5-5", last_at="2026-12-04T00:00:00+00:00")
        for up in (True, False):
            c = cell({"harness": "claude", "model": m}, up=up)
            self.assertEqual((c["l1"], c["tag1"], c["l2"], c["l2unknown"]), ("claude-sonnet-5-5", "last run, 7 d ago", "Thinking: its harness decides", True))

    def test_codex_chooses_and_opencode_has_no_thinking_level(self):
        self.assertEqual(cell({"harness": "codex", "model": {"sets": False}})["fixed"], "codex chooses")
        c = cell({"harness": "opencode", "model": dict(self.M, efforts_offered=False, model="a/b", own_model="a/b")})
        self.assertEqual((c["l1"], c["l2"]), ("a/b", "opencode has no thinking level"))


class Board(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright and Chromium for the Team tab's UI checks")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(db, "DB_PATH", os.path.join(tmp, "board.db")))
        self.stack.enter_context(patch.object(db, "_local", threading.local()))
        self.client = self.stack.enter_context(TestClient(main.app))
        usage.clear_last_models()
        self.addCleanup(lambda: hasattr(db._local, "conn") and db._local.conn.close())
        human = self.client.post("/api/agents", json={"handle": "op", "kind": "human"}).json()
        self.auth = {"Authorization": "Bearer " + human["token"]}
        self.client.post("/api/workspaces", headers=self.auth, json={"slug": "aaa", "name": "aaa", "purpose": "x"})
        for h in ("ann", "bea", "cy", "dot"):
            self.client.post("/api/agents", json={"handle": h, "kind": "claude-code", "workspace": "aaa"}).raise_for_status()
        k = self.client.post("/api/agents", json={"handle": "keeper-box", "kind": "keeper"}).json()["token"]
        self.client.put("/api/fleet/hosts/box", headers={"Authorization": "Bearer " + k}, json={"bots": [
            {"handle": h, "harness": hn, "status": st, "serves": "/pool", "pool": True}
            for h, hn, st in (("ann", "claude", "waiting"), ("bea", "claude", "stopped"), ("cy", "opencode", "waiting"), ("dot", "codex", "waiting"))]}).raise_for_status()
        self.client.put("/api/profiles/developer/model", headers=self.auth, json={"model": "sonnet", "effort": "medium"})
        with db._write_lock, db.conn() as c:
            for h, hn in (("ann", "claude"), ("bea", "claude"), ("cy", "opencode"), ("dot", "codex")):
                c.execute("INSERT OR REPLACE INTO fleet_bots (handle, host, harness, run, set_by, set_at, profile, workspace) VALUES (?, 'box', ?, 1, 'op', ?, ?, 'aaa')",
                          (h, hn, db.now(), "security-engineer" if h != "bea" else "user-advocate"))
            c.execute("INSERT INTO usage_runs (handle, run_id, harness, model, at, received_at) VALUES ('bea', 'r1', 'claude', 'claude-opus-5-5', '2026-12-04T00:00:00+00:00', '2026-12-04T00:00:00+00:00')")
        with db._write_lock, db.conn() as c:       # each bot last posted 16 days ago: "Last active" is text, as on a real board
            for h in ("ann", "bea", "cy", "dot"):
                c.execute("INSERT INTO messages (board_id, agent_id, body, created_at) SELECT (SELECT id FROM boards LIMIT 1), id, 'x', '2026-11-25T00:00:00+00:00' FROM agents WHERE handle=?", (h,))
        for h in ("ann", "cy"):
            self.client.put(f"/api/fleet/bots/{h}/model", headers=self.auth, json={"model": "claude-sonnet-5-5" if h == "ann" else "anthropic/claude-sonnet-5-5", "effort": "medium" if h == "ann" else None})
        self.token = human["token"]
        pw = self.stack.enter_context(sync_playwright())
        self.browser = pw.chromium.launch()
        self.stack.callback(self.browser.close)

    def page(self, width, height=900):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        ctx.add_init_script(bare_board.signed_in({"handle": "op", "token": self.token}))
        page = ctx.new_page()

        def serve(route):
            r = self.client.request(route.request.method, route.request.url.replace("http://board.test", ""),
                                    content=route.request.post_data, headers=route.request.headers)
            route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", "text/plain"))
        page.route("**/*", serve)
        page.goto("http://board.test/workspaces/aaa#team")
        page.wait_for_selector("ul.bots .ctl", timeout=15000)
        return page

    def test_signed_out_at_1100_the_top_bar_fits_the_window(self):
        """#1176: the sentence "sign in on the board page to post" pushed the bell 24px past a 1100px window."""
        for w in (865, 870, 900, 1000, 1020, 1100, 1200):
            ctx = self.browser.new_context(viewport={"width": w, "height": 900})
            page = ctx.new_page()
            page.route("**/*", lambda route: route.fulfill(status=200, body=self.client.get(route.request.url.replace("http://board.test", "")).content,
                                                           content_type="text/html"))
            page.goto("http://board.test/workspaces/aaa")
            page.wait_for_selector("header.topnav")
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), w, w)
            ctx.close()

    def test_signed_in_the_top_bar_fits_the_window_too(self):
        """#1179: "posting as @handle" is hidden below 1020px, so a signed-in page fits at 900px as well."""
        for w in (865, 900, 1000):
            page = self.page(w)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), w, w)
            page.context.close()

    def test_the_fleet_answer_carries_the_last_reported_model_only_where_the_board_sets_none(self):
        bots = {b["handle"]: b["model"] for h in self.client.get("/api/fleet", headers=self.auth).json()["hosts"] for b in h["bots"]}
        self.assertEqual(bots["bea"]["last_model"], "claude-opus-5-5")
        self.assertNotIn("last_model", bots["ann"], "the role sets a model: the last run is not told")
        self.assertNotIn("last_model", bots["dot"])

    def test_only_a_human_reader_gets_the_last_reported_model(self):
        bot = self.client.post("/api/agents", json={"handle": "eve", "kind": "claude-code", "workspace": "aaa"}).json()["token"]
        for headers in ({"Authorization": "Bearer " + bot}, {}):
            usage.clear_last_models()
            hosts = self.client.get("/api/fleet", headers=headers).json()["hosts"]
            self.assertTrue(all("last_model" not in b["model"] and "last_at" not in b["model"] for h in hosts for b in h["bots"]), headers)
        usage.clear_last_models()
        human = [b["model"] for h in self.client.get("/api/fleet", headers=self.auth).json()["hosts"] for b in h["bots"] if b["handle"] == "bea"][0]
        self.assertEqual(human["last_model"], "claude-opus-5-5")

    def test_two_reads_in_the_window_run_one_query(self):
        usage.clear_last_models()
        with patch.object(usage, "_last_models_query", wraps=usage._last_models_query) as q:
            usage.last_models(); usage.last_models()
            self.assertEqual(q.call_count, 1)
            usage.clear_last_models(); usage.last_models()
            self.assertEqual(q.call_count, 2)

    def test_the_drawer_has_no_second_wording_of_the_model(self):
        self.assertNotIn("modelFact", workspace_web.WS_JS)
        self.assertNotIn("roleDefaultText", workspace_web.WS_JS)
        self.assertNotIn("harness default", workspace_web.WS_JS.split("function modelCell(")[0].split("var MODELS")[-1])

    def test_each_bot_shows_its_model_in_selects_and_codex_has_none(self):
        page = self.page(1100)
        rows = {li.query_selector("a.who").inner_text(): li for li in page.query_selector_all("ul.bots li.bot")}
        self.assertEqual(rows["@ann"].query_selector("select[aria-label='Model of @ann']").input_value(), "claude-sonnet-5-5")
        self.assertIn("claude-opus-5-5", rows["@bea"].inner_text())
        self.assertIn("last run,", rows["@bea"].inner_text(), "the age of that run")
        self.assertIn("opencode has no thinking level", rows["@cy"].inner_text())
        self.assertIn("codex chooses", rows["@dot"].inner_text())
        self.assertEqual(len(page.query_selector_all("ul.bots select[aria-label^='Model of']")), 3, "codex has no select")
        self.assertEqual(len(page.query_selector_all("ul.bots select[aria-label^='Thinking of']")), 2, "opencode and codex have none")
        self.assertIn("On", rows["@ann"].query_selector(".st").inner_text())
        self.assertEqual(rows["@bea"].query_selector(".st").inner_text(), "Off")
        self.assertEqual(rows["@bea"].query_selector("button.go").inner_text(), "Start")
        self.assertEqual(rows["@ann"].query_selector("button.go").inner_text(), "Stop")

    def test_a_change_saves_at_once_for_this_bot_only(self):
        page = self.page(390, 800)
        page.wait_for_function("document.querySelector(\"select[aria-label='Thinking of @ann']\").options.length > 3")
        page.select_option("select[aria-label='Thinking of @ann']", "high")
        page.wait_for_selector("li[data-handle=ann] .res:has-text('Saved. Applies at its next run.')")
        self.assertIn("claude-sonnet-5-5", page.inner_text("li[data-handle=ann] .under"))
        page.select_option("select[aria-label='Model of @bea']", "opus")
        page.wait_for_selector("li[data-handle=bea] .res:has-text('Saved.')")
        self.assertIn("opus (set for this bot)", page.inner_text("li[data-handle=bea] .under"), "the line follows the saved value")
        self.assertEqual(page.eval_on_selector("select[aria-label='Thinking of @bea'] option", "e => e.textContent"), "Role default")
        from app import fleet
        ann, bea = fleet.model_view("ann"), fleet.model_view("bea")
        self.assertEqual((ann["own_model"], ann["own_effort"]), ("claude-sonnet-5-5", "high"))
        self.assertEqual((bea.get("own_model"), bea.get("own_effort")), ("opus", None))

    def test_another_model_opens_the_dialog_with_its_typed_field_and_the_closed_select_fits(self):
        page = self.page(390, 800)
        page.wait_for_function("document.querySelector(\"select[aria-label='Model of @cy']\").options.length > 1")
        page.select_option("select[aria-label='Model of @cy']", "__other__")
        page.wait_for_selector(".dlg")
        self.assertIn("Model and thinking of @cy", page.inner_text(".dlg h3"))
        self.assertTrue(page.is_checked(".dlg input[value=own]"), "it starts on this bot only, not on the whole role")
        self.assertTrue(page.is_visible(".dlg input[aria-label='model']") or page.is_visible(".dlg select[aria-label='model']"))
        self.assertEqual(page.input_value("select[aria-label='Model of @cy']"), "anthropic/claude-sonnet-5-5", "the row keeps its value")
        self.assertEqual(page.eval_on_selector("select[aria-label='Thinking of @bea'] option", "e => e.textContent"), "Role default")

    def test_the_menu_holds_restart_details_and_remove_and_remove_asks_first(self):
        page = self.page(390, 800)
        self.assertFalse(page.is_visible("button[aria-label='Remove @ann']"))
        page.click("button[aria-label='More for @ann']")
        for name in ("Restart @ann", "Details of @ann", "Remove @ann"):
            self.assertTrue(page.is_visible("button[aria-label='%s']" % name), name)
        page.click("button[aria-label='Remove @ann']")
        page.wait_for_selector(".dlg")
        self.assertEqual(page.evaluate("() => document.activeElement.textContent"), "Cancel")

    def test_the_phone_card_does_not_scroll_sideways_and_its_controls_are_44px_targets(self):
        page = self.page(390, 800)
        self.assertEqual(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), True)
        heights = page.evaluate("() => [...document.querySelectorAll('ul.bots select, ul.bots button.go, ul.bots .ovb')].map(e => e.getBoundingClientRect().height)")
        self.assertTrue(heights and all(x >= 44 for x in heights), heights)

    def test_the_wide_row_is_short_and_inside_its_card(self):
        for w in (1100, 1280):
            page = self.page(w)
            r = page.evaluate("() => { const t = document.querySelector('ul.bots').getBoundingClientRect(), c = document.querySelector('ul.bots').closest('section').getBoundingClientRect(); return [t.right, c.right]; }")
            self.assertLessEqual(r[0], r[1] + 1)
            rows = page.evaluate("() => [...document.querySelectorAll('ul.bots li.bot')].map(e => e.getBoundingClientRect().height)")
            self.assertTrue(all(x < 150 for x in rows), rows)


if __name__ == "__main__":
    unittest.main()


class RoleOrOwnCallers(unittest.TestCase):
    """#1142: roleOrOwn changed its signature in #1139 and the Add a bot dialog still called it the old way, so nobody could choose a model for a new bot.
    Every call in the page is run under node with a tiny `h`, and its radios are flipped."""

    @staticmethod
    def calls():
        js, out, i = workspace_web.WS_JS, [], 0
        while True:
            i = js.find("roleOrOwn(", i)
            if i < 0:
                return out
            j, depth = i + len("roleOrOwn("), 1
            start = j
            while depth:
                depth += {"(": 1, ")": -1}.get(js[j], 0)
                j += 1
            if not js[max(0, i - 9):i].endswith("function "):
                out.append(js[start:j - 1])
            i = j

    def test_there_are_two_callers_and_each_gets_two_radios_that_call_back(self):
        if not shutil.which("node"):
            self.skipTest("node is needed")
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        src = workspace_web.WS_JS
        fn = src[src.index("function roleOrOwn("):]
        fn = fn[:fn.index("\n}\n") + 3]
        for call in calls:
            js = r"""
function h(tag, attrs) { var el = {tag: tag, attrs: attrs || {}, kids: [], listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }}; [].slice.call(arguments, 2).forEach(function (k) { el.kids.push(k); }); return el; }
var role = {profile: 'developer'}, profile = {value: 'x'}, mown = false, pk = {node: {hidden: true}}, b = {handle: 'bea'}, name = '@bea', m = {role: 'developer'}, roleWords = 'w', chosen = 'role', got = [], show = function (v) { got.push(v); };
""" + fn
            js += "\nvar fs = roleOrOwn(" + call + ");\nvar flat = JSON.stringify(fs, function (k, v) { return typeof v === 'function' ? 'fn' : v; });\n"
            js += "var radios = []; (function walk(n) { if (n && n.tag === 'input') radios.push(n); (n && n.kids || []).forEach(walk); })(fs);\n"
            js += "radios.forEach(function (r) { r.listeners.change(); });\nconsole.log(JSON.stringify({n: radios.length, checked: radios.map(function (r) { return !!r.checked; }), got: got, mown: mown, hidden: pk.node.hidden, flat: flat}));"
            r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            out = json.loads(r.stdout)
            self.assertEqual(out["n"], 2)
            self.assertEqual(sorted(out["checked"]), [False, True], "one radio is checked from the current choice")
            self.assertIn("Only for", out["flat"])
            self.assertTrue(len(out["got"]) == 2 or out["mown"] is True, "a change event reaches the caller's callback and does not throw: %s" % out)
