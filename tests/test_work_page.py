"""#1080 unit 3: the Work tab's page script. Pure functions run under node; the drawing needs a browser (sage checks it at 1100px and 390px)."""
import shutil
import subprocess
import tempfile
import unittest

from app import workspace_web, work_web


class WorkPage(unittest.TestCase):
    page = workspace_web.workspaces_page("b")

    def test_the_tab_is_listed_and_routed(self):
        self.assertIn("['work', 'Work']", self.page)
        self.assertIn("workView(w)", self.page)

    def test_no_route_string_reaches_innerhtml_and_links_are_built_from_the_id(self):
        self.assertNotIn("innerHTML", work_web.WORK_JS)
        self.assertNotIn("t.url", work_web.WORK_JS)
        self.assertIn("'/t/' + encodeURIComponent(t.id)", work_web.WORK_JS)

    def test_the_page_never_claims_a_verdict(self):
        low = work_web.WORK_JS.lower()
        for w in ("good to merge", "approved", "verdict"):
            self.assertNotIn(w, low)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_summary_filters_and_why(self):
        start = work_web.WORK_JS.index("function workPlural")
        end = work_web.WORK_JS.index("function workCountButton")
        js = work_web.WORK_JS[start:end] + """
var d = {counts: {bots: {busy: 3, blocked: 2, idle: 5, stopped: 1, not_reported: 1}, tasks: {waiting_on_you: 1, blocked_on_a_bot: 2, active: 3, queued: 3}},
  bots: [{handle: 'a', state: 'busy', state_words: 'working', awaited: 0}, {handle: 'b', state: 'idle', state_words: 'idle', awaited: 1}],
  tasks: [{id: 1, title: 'T1', owner: 'a', state: 'active', state_words: 'working', stuck: false}, {id: 2, title: 'T2', owner: 'a', state: 'blocked', state_words: 'waiting on @b for 2 days', stuck: true}],
  waits_on: [{task: 2, who: 'b', kind: 'bot', stuck: true}], relations: []};
var s = workSummary(d);
if (s.indexOf('2 tasks wait on a bot and 1 on a person') < 0) throw new Error(s);
var k = workKeep(d, 't:blocked_on_a_bot');
if (k.tasks[2] !== true || k.tasks[1] !== false || k.bots.b !== true) throw new Error(JSON.stringify(k));
var k0 = workKeep(d, null); if (!k0.tasks[1] || !k0.bots.a) throw new Error('none lit');
if (workWhy(d, {kind: 'task', id: 2}).indexOf('Stuck') < 0) throw new Error('why');
if (workWhy(d, null) !== '') throw new Error('empty');
d.generated_at = '2026-12-10T12:00:00Z'; d.waits_on[0].since = '2026-12-10T11:30:00Z';
if (workAgo(d, d.waits_on[0].since) !== '30 minutes' || workAgo(d, d.waits_on[0].since, true) !== '30 min') throw new Error('ago');
var wb = workWhy(d, {kind: 'bot', id: 'b'});
if (wb.indexOf('30 minutes ago') < 0 || wb.indexOf('What clears it') < 0) throw new Error(wb);
if (workWhy(d, {kind: 'task', id: 2}).indexOf('What clears it') < 0) throw new Error('task clears');
d.waits_on.push({task: 2, who: 'jac', kind: 'human', since: d.generated_at});
if (workWhy(d, {kind: 'person', id: 'jac', me: true}).indexOf('on you') < 0) throw new Error('you');
d.tasks = []; d.counts.tasks = {waiting_on_you: 0, blocked_on_a_bot: 0, active: 0, queued: 0};
if (workSummary(d).indexOf('No bot is working on a task.') < 0) throw new Error('empty state');
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js") as f:
            f.write(js); f.flush()
            r = subprocess.run(["node", f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_whole_page_script_parses(self):
        import re
        js = re.search(r"<script>(.*?)</script>", self.page, re.S).group(1)
        with tempfile.NamedTemporaryFile("w", suffix=".js") as f:
            f.write(js); f.flush()
            r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
