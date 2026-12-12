"""#993: the Shared secrets page shows the check on GH_TOKEN: a Check button on the GH_TOKEN row, the answer's rows and counts as text, one typed
repository, the write note once, and a redraw of the list keeps the answer. The page script runs under node against a small fake DOM.
Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import web
from test_secrets_gh_token_words import FAKE


@unittest.skipUnless(shutil.which("node"), "node is needed")
class GhCheckPage(unittest.TestCase):
    def run_script(self, body):
        js = web.FLEET_JS
        code = js[js.index("function sEl("):js.index("function secretWhen(")]
        start = js.index("var ghPanel = null")
        code += js[start:js.index("\nlistSecrets();\n", start)]
        script = FAKE + code + """
const assert = require('node:assert/strict');
const tick = () => new Promise(r => setTimeout(r, 10));
function claudeCard() {} function machineLine() { return null; } function secretWhen() { return new N('td'); }
function replaceRow() {} function removeSecret() {}
let secrets = [{name: 'GH_TOKEN', ends: 'abcd', set_by: 'jac', set_at: 'x'}];
function secretCall() { return Promise.resolve({secrets: secrets, boxes: [], plain_name: 'FORGEJO_URL'}); }
global.location = {hash: ''};
const urls = [];
let answer = null;
global.fetch = (url, opts) => { urls.push([url, opts.headers.Authorization]); return Promise.resolve({ok: !answer.status, status: answer.status || 200, json: () => Promise.resolve(answer.body)}); };
const panelText = () => BOXES.secretlist.all('div').find(d => d.attrs['class'] === 'gh-check').textContent;
const btn = t => BOXES.secretlist.all('button').find(b => b.textContent === t);
(async () => {
""" + body + """
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_check_button_asks_and_the_answer_is_shown_as_text(self):
        self.run_script("""
  listSecrets(); await tick();
  assert.ok(btn('Check'), 'a Check button on the GH_TOKEN row');
  assert.equal(btn('Check').attrs['aria-label'], 'Check GH_TOKEN');
  assert.ok(panelText().includes('Use Check'), 'before a check the panel says how');
  answer = {body: {token: 'set', more: 2, write: 'Whether it can write cannot be checked.',
    others: {count: 7, or_more: false},
    rows: [{workspace: 'game', repository: 'jac/curunir', state: 'works', detail: 'GH_TOKEN can read Metadata, Issues and Pull requests.'},
           {workspace: 'web', repository: 'jac/site', state: 'missing', detail: 'GH_TOKEN reaches it but cannot read Issues.'}]}};
  btn('Check').click(); await tick();
  assert.deepEqual(urls, [['/api/github/check', 'Bearer tok']]);
  const t = panelText();
  assert.ok(t.includes('Works') && t.includes('jac/curunir (game)'), t);
  assert.ok(t.includes('Cannot read an area') && t.includes('cannot read Issues'), t);
  assert.ok(t.includes('2 more linked repositories were not checked.'), t);
  assert.ok(t.includes('The token also reaches 7 other repositories.'), t);
  assert.equal(t.split('Whether it can write cannot be checked.').length - 1, 1, 'said once');
  assert.ok(BOXES.secretlist.all('p').some(p => p.attrs['class'] === 'sub gh-detail'), 'the detail is under the row');
""")

    def test_a_typed_repository_is_sent_encoded_and_its_row_is_shown(self):
        self.run_script("""
  answer = {body: {token: 'set', more: 0, rows: [], others: {count: 100, or_more: true}, write: 'W.',
    typed: {workspace: '', repository: 'o/n', state: 'not_reached', detail: 'GH_TOKEN does not reach it.'}}};
  listSecrets(); await tick();
  btn('Check').click(); await tick();
  const inp = BOXES.secretlist.all('input').find(i => i.attrs['aria-label'] === 'Repository to check');
  const go = btn('Check a repository');
  assert.equal(go.disabled, true);
  inp.value = ' o/n '; inp.handlers.input();
  assert.equal(go.disabled, false);
  urls.length = 0;
  go.click(); await tick();
  assert.deepEqual(urls, [['/api/github/check?repository=o%2Fn', 'Bearer tok']]);
  const t = panelText();
  assert.ok(t.includes('Not reached') && t.includes('o/n') && t.includes('does not reach it'), t);
  assert.ok(t.includes('100 or more other repositories'), t);
  assert.ok(t.includes('No workspace has a GitHub repository linked yet.'));
""")

    def test_a_refusal_is_shown_as_an_alert_and_a_redraw_keeps_the_answer(self):
        self.run_script("""
  listSecrets(); await tick();
  answer = {status: 403, body: {detail: 'only a human manages the fleet secrets'}};
  btn('Check').click(); await tick();
  let alert = BOXES.secretlist.all('p').find(p => p.attrs.role === 'alert');
  assert.ok(alert && alert.textContent.includes('only a human'), 'the refusal is said');
  listSecrets(); await tick();
  alert = BOXES.secretlist.all('p').find(p => p.attrs.role === 'alert');
  assert.ok(alert, 'the list was drawn again and still shows the answer');
""")

    def test_not_set_says_where_and_without_the_token_row_there_is_no_panel(self):
        self.run_script("""
  answer = {body: {token: 'not_set', rows: [], more: 0, others: null, typed: null, write: 'W.', detail: 'GH_TOKEN is not set. Set it under Shared secrets.'}};
  listSecrets(); await tick();
  btn('Check').click(); await tick();
  assert.ok(panelText().includes('GH_TOKEN is not set. Set it under Shared secrets.'));
  assert.ok(!btn('Check a repository'), 'nothing to ask a repository of without a token');
  secrets = [];
  listSecrets(); await tick();
  assert.equal(BOXES.secretlist.all('div').filter(d => d.attrs['class'] === 'gh-check').length, 0, 'no GH_TOKEN row: no panel');
  assert.ok(!btn('Check'));
""")

    def test_the_page_never_puts_the_answer_in_html(self):
        js = web.FLEET_JS
        block = js[js.index("var ghPanel = null"):js.index("function listSecrets()")]
        self.assertNotIn("innerHTML", block)
        self.assertNotIn("insertAdjacentHTML", block)
