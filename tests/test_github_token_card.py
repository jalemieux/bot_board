"""#944: the Configuration page's GitHub token card. Its script runs under node against a small fake DOM and a fake fetch.
Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import web

FAKE = """
class N { constructor(t){this.tag=t;this.attrs={};this.kids=[];this.handlers={};this._t='';this.value='';this.disabled=false;}
  setAttribute(k,v){this.attrs[k]=v;if(k==='disabled')this.disabled=true;} appendChild(c){this.kids.push(c);return c;}
  set textContent(v){this._t=v;if(v==='')this.kids=[];} get textContent(){return this._t+this.kids.map(k=>k.textContent).join('');}
  addEventListener(e,f){this.handlers[e]=f;} click(){this.handlers.click&&this.handlers.click();}
  all(tag){const out=[];const walk=n=>{n.kids.forEach(k=>{if(k.tag===tag)out.push(k);walk(k);});};walk(this);return out;} }
global.document = {createElement:t=>new N(t), createTextNode:s=>{const n=new N('');n._t=s;return n;}, getElementById:id=>BOXES[id]||null};
const BOXES = {githubcard: new N('div')};
var ME = {handle: 'jac', token: 'tok'};
global.location = {hash: ''};
"""


@unittest.skipUnless(shutil.which("node"), "node is needed")
class GitHubTokenCard(unittest.TestCase):
    def test_set_replace_and_remove(self):
        js = web.FLEET_JS
        code = js[js.index("function sEl("):js.index("function secretWhen(")] + js[js.index("function githubCall("):js.index("function listSecrets()")]
        script = FAKE + code + """
const assert = require('node:assert/strict');
const tick = () => new Promise(r => setTimeout(r, 10));
let state = {configured: false}; const calls = []; let refuse = null;
global.fetch = (url, opt) => {
  calls.push([opt.method, url, opt.body, opt.headers.Authorization]);
  if (opt.method === 'PUT') { if (refuse) return Promise.resolve({ok: false, status: 422, json: () => Promise.resolve({detail: refuse})}); state = {configured: true, set_by: 'jac', ends: 'ABCD'}; }
  if (opt.method === 'DELETE') state = {configured: false};
  return Promise.resolve({ok: true, json: () => Promise.resolve(state)});
};
(async () => {
  githubTokenCard(); await tick();
  const box = BOXES.githubcard;
  assert.ok(box.textContent.includes('Not set.') && box.textContent.includes('fine-grained token') && box.textContent.includes('no bot and no machine receives it'));
  const input = box.all('input')[0], save = box.all('button')[0];
  assert.equal(input.attrs.type, 'password', 'a token is never typed in the clear');
  assert.equal(save.disabled, true);
  input.value = 'ghp_classic'; input.handlers.input(); assert.equal(save.disabled, true, 'a classic token is not even offered');
  input.value = 'github_pat_abc'; input.handlers.input(); assert.equal(save.disabled, false);
  save.click(); await tick(); await tick();
  assert.deepEqual(calls.find(c => c[0] === 'PUT'), ['PUT', '/api/github/token', JSON.stringify({token: 'github_pat_abc'}), 'Bearer tok']);
  assert.ok(box.textContent.includes('Set by @jac, ends \\u2026ABCD.'));
  assert.ok(!box.textContent.includes('github_pat_abc'), 'the token is not shown again');
  assert.equal(box.all('button')[0].textContent, 'Replace');
  const rm = box.all('button').find(b => b.textContent === 'Remove'); rm.click(); await tick(); await tick();
  assert.ok(box.textContent.includes('Not set.'));
  // GitHub refusing it is said on the card
  refuse = 'GitHub refused this token.';
  const again = BOXES.githubcard.all('input')[0]; again.value = 'github_pat_zzz'; again.handlers.input();
  BOXES.githubcard.all('button')[0].click(); await tick(); await tick();
  assert.ok(BOXES.githubcard.textContent.includes('GitHub refused this token.'));
  // signed out: nothing to press
  ME = null; githubTokenCard();
  assert.ok(BOXES.githubcard.textContent.includes('Sign in on the board page'));
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_a_link_ending_in_github_scrolls_to_the_section_and_focuses_the_field_once(self):
        js = web.FLEET_JS
        code = js[js.index("function sEl("):js.index("function secretWhen(")] + js[js.index("function githubCall("):js.index("function listSecrets()")]
        script = FAKE + code + """
const assert = require('node:assert/strict');
const tick = () => new Promise(r => setTimeout(r, 10));
global.location = {hash: '#github'};
const events = [];
N.prototype.focus = function () { events.push(['focus', this.tag, this.attrs.type]); };
BOXES.github = new N('section'); BOXES.github.scrollIntoView = () => events.push(['scroll']);
global.fetch = () => Promise.resolve({ok: true, json: () => Promise.resolve({configured: false})});
(async () => {
  githubTokenCard(); await tick();
  assert.deepEqual(events, [['scroll'], ['focus', 'input', 'password']]);
  githubTokenCard(); await tick();
  assert.equal(events.length, 2, 'drawn again after a save: the focus is not taken back');
  events.length = 0; githubTokenCard.focused = false; location.hash = '';
  githubTokenCard(); await tick();
  assert.deepEqual(events, [], 'no #github, no move');
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_card_is_on_the_configuration_page_only(self):
        self.assertIn('id="githubcard"', web.configuration_page("b"))
        self.assertNotIn('id="githubcard"', web.fleet_page("b"))


if __name__ == "__main__":
    unittest.main()
