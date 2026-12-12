"""#992 (unit 2 of docs/github-token.md): the Shared secrets form says what GH_TOKEN is, notes a name that starts with GITHUB, and a link
ending in #secrets lands on it. The page script runs under node against a small fake DOM. Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import web

FAKE = """
class N { constructor(t){this.tag=t;this.attrs={};this.kids=[];this.handlers={};this._t='';this.value='';this.disabled=false;this.className='';this.type='';}
  setAttribute(k,v){this.attrs[k]=v;if(k==='disabled')this.disabled=true;if(k==='type')this.type=v;} getAttribute(k){return this.attrs[k];}
  appendChild(c){this.kids.push(c);return c;}
  set textContent(v){this._t=v;if(v==='')this.kids=[];} get textContent(){return this._t+this.kids.map(k=>k.textContent).join('');}
  addEventListener(e,f){this.handlers[e]=f;} click(){this.handlers.click&&this.handlers.click();}
  all(tag){const out=[];const walk=n=>{n.kids.forEach(k=>{if(k.tag===tag)out.push(k);walk(k);});};walk(this);return out;} }
global.document = {createElement:t=>new N(t), createTextNode:s=>{const n=new N('');n._t=s;return n;}, getElementById:id=>BOXES[id]||null};
const BOXES = {secretlist: new N('div'), secrets: new N('section')};
var ME = {handle: 'jac', token: 'tok'};
"""


@unittest.skipUnless(shutil.which("node"), "node is needed")
class SecretsGhTokenWords(unittest.TestCase):
    def run_script(self, body):
        js = web.FLEET_JS
        code = js[js.index("function sEl("):js.index("function secretWhen(")]
        start = js.index("var ghPanel = null")      # the check block (#993) comes before the list
        code += js[start:js.index("\nlistSecrets();\n", start)]
        script = FAKE + code + """
const assert = require('node:assert/strict');
const tick = () => new Promise(r => setTimeout(r, 10));
const events = [];
N.prototype.focus = function () { events.push(['focus', this.attrs['aria-label']]); };
N.prototype.scrollIntoView = function () { events.push(['scroll', this.tag === 'section' ? 'section' : this.textContent.slice(0, 8)]); };
// the pieces of the page the list draws with, which have their own tests
function claudeCard() {} function machineLine() { return null; } function secretWhen() { return new N('td'); }
function replaceRow() {} function removeSecret() {} function saveSecret() {}
let secrets = [];
function secretCall() { return Promise.resolve({secrets: secrets, boxes: [], plain_name: 'FORGEJO_URL'}); }
global.location = {hash: ''};
const hint = () => BOXES.secretlist.all('p').find(p => p.attrs.id === 'secrethint');
const nameField = () => BOXES.secretlist.all('input')[0];
const type = t => { const n = nameField(); n.value = t; n.handlers.input(); };
(async () => {
""" + body + """
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_hint_says_what_gh_token_is_and_a_github_name_is_noted_not_blocked(self):
        self.run_script("""
  listSecrets(); await tick();
  const shape = 'Capitals, digits and underscores, ending in _TOKEN, _KEY or _SECRET, or FORGEJO_URL.';
  assert.equal(hint().textContent, shape);
  type('GH_TOKEN');
  assert.equal(hint().textContent, 'GH_TOKEN: a fine-grained token on the repositories to use. It needs write access.');
  assert.ok(!hint().textContent.includes('Contents'), 'the permission list is held until a pull request has been tried end to end');
  type('GITHUB_TOKEN');
  assert.equal(hint().textContent, 'The board reads GH_TOKEN, not GITHUB_TOKEN. Name it exactly GH_TOKEN.');
  assert.ok(!hint().className.includes('secret-err'), 'a note, not an error');
  const add = BOXES.secretlist.all('button').find(b => b.textContent === 'Add');
  BOXES.secretlist.all('input')[1].value = 'x'; BOXES.secretlist.all('input')[1].handlers.input();
  assert.equal(add.disabled, false, 'the name is allowed: another tool may want it');
  type('lowercase');
  assert.ok(hint().className.includes('secret-err'));
  type('OTHER_TOKEN');
  assert.equal(hint().textContent, shape);
""")

    def test_a_link_ending_in_secrets_types_the_name_and_focuses_it_when_gh_token_is_not_set(self):
        self.run_script("""
  location.hash = '#secrets';
  listSecrets(); await tick();
  assert.equal(nameField().value, 'GH_TOKEN');
  assert.ok(hint().textContent.startsWith('GH_TOKEN: a fine-grained token'));
  assert.deepEqual(events, [['scroll', 'section'], ['focus', 'Name of a new secret']]);
  listSecrets(); await tick();
  assert.equal(events.length, 2, 'drawn again after a save: the focus is not taken back');
""")

    def test_with_gh_token_set_the_page_shows_its_row_and_without_the_hash_nothing_moves(self):
        self.run_script("""
  secrets = [{name: 'GH_TOKEN', ends: 'abcd', set_by: 'jac', set_at: '2026-12-02T10:00:00Z'}, {name: 'OTHER_TOKEN', ends: 'wxyz', set_by: 'jac', set_at: '2026-12-02T10:00:00Z'}];
  location.hash = '#secrets';
  listSecrets(); await tick();
  assert.deepEqual(events, [['scroll', 'GH_TOKEN']]);
  assert.equal(nameField().value, '', 'nothing typed when the token is there');
  events.length = 0; listSecrets.landed = false; location.hash = '';
  listSecrets(); await tick();
  assert.deepEqual(events, []);
""")


if __name__ == "__main__":
    unittest.main()
