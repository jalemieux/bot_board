"""#743, #944: the Team tab's Repository card links an existing repository from one field: the board says which host it found, and nothing
is saved until it found exactly one. The card's script runs under node against a small fake DOM. Skipped without node."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import workspace_web

FAKE = """
class N { constructor(t){this.tag=t;this.attrs={};this.kids=[];this.handlers={};this._t='';}
  setAttribute(k,v){this.attrs[k]=v;} appendChild(c){this.kids.push(c);return c;}
  set textContent(v){this._t=v;if(v==='')this.kids=[];} get textContent(){return this._t+this.kids.map(k=>k.textContent).join('');}
  insertBefore(c,ref){const i=this.kids.indexOf(ref);this.kids.splice(i<0?this.kids.length:i,0,c);return c;} get firstChild(){return this.kids[0];}
  addEventListener(e,f){this.handlers[e]=f;} get children(){return this.kids.filter(k=>k.tag);}
  querySelectorAll(s){const out=[];const walk=n=>{n.kids.forEach(k=>{if(k.tag==='button')out.push(k);walk(k);});};walk(this);return out;}
  all(tag){const out=[];const walk=n=>{n.kids.forEach(k=>{if(k.tag===tag)out.push(k);walk(k);});};walk(this);return out;}
  click(){this.handlers.click&&this.handlers.click();} }
global.Node = N;
global.document = {createElement:t=>new N(t), createTextNode:s=>{const n=new N('');n._t=s;return n;}};
var root = new N('div');
var ME = null;
"""



def run(script):
    if not shutil.which("node"):
        raise unittest.SkipTest("node is needed")
    js = workspace_web.WS_JS
    h = js[js.index("function h(tag, attrs)"):js.index("function api(")]
    note = js[js.index("function note("):js.index("function field(")]
    ago = js[js.index("function ago("):js.index("// A modal dialog")]          # the page's own, which the card uses for "last checked"
    card = js[js.index("var REPO_HOSTS"):js.index("function teamView(")]
    r = subprocess.run(["node", "-e", FAKE + h + note + ago + card + script], capture_output=True, text=True, timeout=30)
    return r


COMMON = """
const assert = require('node:assert/strict');
const tick = ms => new Promise(r => setTimeout(r, ms));
N.prototype.focus = function () { this.focused = true; };
const calls = []; let refuse = null, detect = {};
global.location = {reload() { calls.push('reload'); }};
function api(method, path, body) {
  calls.push([method, path, body]);
  if (path.endsWith('/detect')) return detect[body.input] ? Promise.resolve(detect[body.input]) : Promise.reject(new Error('Only GitHub and this fleet\\u2019s Forgejo are supported.'));
  return refuse ? Promise.reject(new Error(refuse)) : Promise.resolve({});
}
ME = {token: 't'};
// type, or paste, and wait for what the board found
async function enter(input, text, pasted) { input.value = text; if (pasted) input.handlers.paste(); input.handlers.input(); await tick(pasted ? 20 : 450); }
const button = (sec, text) => sec.all('button').find(b => b.textContent === text);
"""


class RepositoryCard(unittest.TestCase):
    def test_a_manager_changes_or_unlinks_a_linked_repository(self):
        r = run(COMMON + """
(async () => {
const w = {slug: 'game', can_manage: true, archived: false, repository: 'jac/old', repository_url: 'http://f/jac/old', repository_host: 'forgejo'};
const sec = repositoryCard(w);
assert.deepEqual(sec.all('a').map(a => a.attrs.href), ['http://f/jac/old']);
assert.ok(sec.textContent.includes('Forgejo'), 'its host is named');
assert.ok(sec.textContent.includes('Forgejo sends events to the board as they happen.'));
// Change: the same field; the board looks it up, then the same PUT with the host it found
detect['jac/new'] = {result: 'forgejo', repository: 'jac/new', host: 'forgejo', url: 'http://f/jac/new', pushed_at: ''};
const input = sec.all('input')[0], link = button(sec, 'Link repository');
await enter(input, 'jac/new', true);
assert.deepEqual(calls[0], ['POST', '/api/workspaces/game/repository/detect', {input: 'jac/new'}]);
assert.equal(link.disabled, false); link.click();
assert.deepEqual(calls[1], ['PUT', '/api/workspaces/game/repository', {repository: 'jac/new', host: 'forgejo'}]);
// Unlink asks first, then sends an empty repository
const unlink = button(sec, 'Unlink'), yes = button(sec, 'Unlink jac/old'), no = button(sec, 'Cancel');
assert.equal(calls.length, 2, 'nothing sent yet');
unlink.click(); assert.equal(unlink.hidden, true); assert.equal(no.focused, true, 'the safe button has focus');
assert.ok(sec.textContent.includes('stays on the forge'));
no.click(); assert.equal(unlink.hidden, false);
unlink.click(); yes.click();
assert.deepEqual(calls[2], ['PUT', '/api/workspaces/game/repository', {repository: ''}]);
await tick(20); assert.ok(calls.includes('reload'));
// not a manager: the link, a visible reason, and no controls
const quiet = repositoryCard({slug: 'game', can_manage: false, repository: 'jac/old'});
assert.equal(quiet.all('button').length, 0);
assert.ok(quiet.textContent.includes('Only a manager of this workspace'));
})().catch(e => { console.error(e); process.exit(1); });
""")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_a_github_repository_shows_its_host_and_says_events_are_not_read_yet(self):
        r = run(COMMON + """
const sec = repositoryCard({slug: 'game', can_manage: true, archived: false, repository: 'acme/site', repository_url: 'https://github.com/acme/site', repository_host: 'github'});
assert.deepEqual(sec.all('a').map(a => a.attrs.href), ['https://github.com/acme/site']);
assert.ok(sec.all('span').some(s => s.attrs['class'] === 'badge gh' && s.textContent === 'GitHub'));
assert.ok(sec.textContent.includes('The board has not checked GitHub yet.'), 'no status yet: it says so, and promises no delay');
button(sec, 'Unlink').click();
assert.ok(sec.textContent.includes('stays on GitHub'), 'the words name the host');
""")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_events_line_says_how_the_last_check_went(self):
        r = run(COMMON + """
const card = ev => repositoryCard({slug: 'game', can_manage: false, repository: 'acme/site', repository_url: 'https://github.com/acme/site', repository_host: 'github', repository_events: ev});
const said = ev => card(ev).textContent;
const minutesAgo = m => new Date(Date.now() - m * 60000).toISOString();
assert.ok(said({host: 'github', outcome: 'ok', last_poll: minutesAgo(23)}).includes('The board checks GitHub about once a minute. Last checked 23 min ago.'));
assert.ok(said({host: 'github', outcome: 'rate_limited', retry_at: '2026-12-02T14:32:00+00:00'}).includes('GitHub asked the board to wait. It checks again at '));
const KIND = 'a fine-grained token with read access (it starts with github_pat_)', LINK = 'the GitHub token section of the Configuration page';
assert.ok(said({outcome: 'no_token'}).includes('The board cannot see this repository: it may be private, or the name may be wrong. If it is private, a human adds ' + KIND + ' in ' + LINK + '.'));
assert.ok(card({outcome: 'no_token'}).all('a').some(a => a.attrs.href === '/configuration#github' && a.textContent === LINK), 'the Events line links to the token section');
assert.ok(said({outcome: 'token_rejected'}).includes('GitHub refused the board\\u2019s token, so no events reach the board. A human replaces it with ' + KIND + ' in ' + LINK + '. A classic token is not accepted.'));
assert.ok(said({outcome: 'not_found'}).includes('The board cannot find this repository on GitHub: the name may be wrong, or the token does not include it. Check the link. If the token does not include it, a human replaces it with ' + KIND + ' that includes this repository, in ' + LINK + '.'));
assert.ok(said({outcome: 'unreachable'}).includes('could not be reached'));
assert.ok(said({outcome: 'missed'}).includes('some were skipped'));
assert.ok(said(undefined).includes('has not checked GitHub yet'));
for (const ev of [{outcome: 'ok', last_poll: minutesAgo(1)}, {outcome: 'rate_limited'}, {outcome: 'no_token'}]) assert.ok(!/\\blate\\b/.test(said(ev)), 'nothing about how late events are');
const fj = repositoryCard({slug: 'game', can_manage: false, repository: 'jac/x', repository_host: 'forgejo'});
assert.ok(fj.textContent.includes('Forgejo sends events to the board as they happen.'));
""")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_a_failing_check_does_not_read_as_calm(self):
        r = run(COMMON + """
const row = ev => repositoryCard({slug: 'game', can_manage: false, repository: 'acme/site', repository_host: 'github', repository_events: ev}).all('span').find(s => (s.attrs['class'] || '').startsWith('s '));
for (const [outcome, word, cls] of [['ok', 'working', 'ok'], ['rate_limited', 'paused', 'no'], ['no_token', 'waiting', 'no'], ['token_rejected', 'not working', 'no'],
    ['not_found', 'not working', 'no'], ['unreachable', 'not reachable', 'no'], ['missed', 'missed events', 'no']]) {
  const s = row({outcome}); assert.equal(s.textContent, word, outcome); assert.equal(s.attrs['class'], 's ' + cls, outcome);
}
assert.equal(row(undefined).attrs['class'], 's un', 'not checked yet is dim, not a fault');
const fj = repositoryCard({slug: 'game', can_manage: false, repository: 'jac/x', repository_host: 'forgejo'}).all('span').find(s => (s.attrs['class'] || '').startsWith('s '));
assert.equal(fj.textContent, 'events');
""")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        css = workspace_web.WS_CSS
        self.assertIn(".ws .repo .ev .s.no{color:var(--warn)}", css)

    def test_one_function_is_named_ago_on_the_page_and_the_cards_days_are_its_own(self):
        js = workspace_web.WS_JS
        self.assertEqual(js.count("function ago("), 1, "a second `ago` would silently replace the first (sage saw '3 d ago')")
        self.assertIn("function daysAgo(", js)

    def test_the_board_says_what_it_found_before_anything_is_linked(self):
        r = run(COMMON + """
(async () => {
const sec = repositoryCard({slug: 'game', name: 'Game', can_manage: true, archived: false, repository: ''});
const input = sec.all('input')[0], link = button(sec, 'Link repository');
assert.equal(link.attrs.disabled, '', 'nothing typed: nothing to link');
for (const bad of ['jac', 'jac/', '/x', 'a b/c', 'a/b/c']) { await enter(input, bad, true); assert.equal(link.disabled, true, bad); }
assert.equal(calls.filter(c => c[0] === 'POST').length, 0, 'text that is not a repository is not looked up');
// found on one host
detect['jac/bot_board'] = {result: 'forgejo', repository: 'jac/bot_board', host: 'forgejo'};
await enter(input, ' jac/bot_board ', true);
assert.ok(sec.textContent.includes('Found on this fleet\\u2019s Forgejo') && sec.textContent.includes('Forgejo sends events'));
assert.equal(link.disabled, false);
// found on GitHub, by its address
detect['https://github.com/acme/site'] = {result: 'github', repository: 'acme/site', host: 'github', pushed_at: '2026-12-01T10:00:00Z'};
await enter(input, 'https://github.com/acme/site', true);
assert.ok(sec.textContent.includes('Found on GitHub') && sec.textContent.includes('The board will check GitHub about once a minute.'));
link.click();
assert.deepEqual(calls[calls.length - 1], ['PUT', '/api/workspaces/game/repository', {repository: 'acme/site', host: 'github'}]);
await tick(20); calls.length = 0;
// found on both: nothing links until the person chooses
detect['acme/site'] = {result: 'both', candidates: [
  {host: 'forgejo', repository: 'acme/site', pushed_at: new Date(Date.now() - 2 * 86400000).toISOString()}, {host: 'github', repository: 'acme/site', pushed_at: new Date(Date.now() - 21 * 86400000).toISOString()}]};
await enter(input, 'acme/site', true);
assert.ok(sec.textContent.includes('Found on both') && sec.textContent.includes('Last updated 2 days ago') && sec.textContent.includes('Last pushed 21 days ago'));
assert.equal(link.disabled, true, 'no guess');
const radios = sec.all('input').filter(i => i.attrs.type === 'radio');
assert.equal(radios.length, 2); radios[1].handlers.change();
assert.equal(link.disabled, false); link.click();
assert.deepEqual(calls[calls.length - 1], ['PUT', '/api/workspaces/game/repository', {repository: 'acme/site', host: 'github'}]);
await tick(20);
// not checked is never said as not found, and can be checked again
detect['acme/private'] = {result: 'not_checked', why: 'no_token'};
await enter(input, 'acme/private', true);
assert.ok(sec.textContent.includes('Not checked on GitHub') && !sec.textContent.includes('Not found'));
const KIND = 'a fine-grained token with read access (it starts with github_pat_)', LINK = 'the GitHub token section of the Configuration page';
const said2 = sec.textContent;
assert.ok(said2.includes('acme/private is not on this fleet\\u2019s Forgejo, and GitHub does not show it without a token. It may be private, or the name may be wrong. Check the spelling. If it is private, a human adds ' + KIND + ' in ' + LINK + '. It is not a shared secret. Then check again.'));
const tokenLink = sec.all('a').find(a => a.attrs.href === '/configuration#github');
assert.ok(tokenLink && tokenLink.textContent === LINK, 'the page is a link to its section');
assert.equal(link.disabled, true);
const before = calls.length; button(sec, 'Check again').click(); await tick(20);
assert.equal(calls.length, before + 1, 'Check again asks again');
detect['acme/limited'] = {result: 'not_checked', why: 'rate_limited', retry_at: '2026-12-02T14:32:00+00:00'};
await enter(input, 'acme/limited', true);
assert.ok(sec.textContent.includes('GitHub asked the board to wait. It checks again at '));
detect['acme/refused'] = {result: 'not_checked', why: 'token_rejected'};
await enter(input, 'acme/refused', true);
assert.ok(sec.textContent.includes('GitHub refused the board\u2019s token'));
assert.ok(sec.textContent.includes('GitHub refused the board\\u2019s token. A human replaces it with ' + KIND + ' in ' + LINK + '. A classic token is not accepted. Then check again.'));
detect['acme/down'] = {result: 'not_checked', why: 'unreachable'};
await enter(input, 'acme/down', true);
assert.ok(sec.textContent.includes('could not be reached'));
// not found
detect['ghost/none'] = {result: 'not_found'};
await enter(input, 'ghost/none', true);
assert.ok(sec.textContent.includes('Not found') && sec.textContent.includes('on neither this fleet\\u2019s Forgejo nor GitHub'));
assert.ok(sec.textContent.includes('acme/site') === false && sec.textContent.includes('ghost/none is on neither this fleet\\u2019s Forgejo nor GitHub. Check the spelling. If it is a private GitHub repository, the board\\u2019s token must include it. A human replaces the token with ' + KIND + ' that includes this repository, in ' + LINK + '.'));
assert.ok(sec.all('a').some(a => a.attrs.href === '/configuration#github'), 'not found points at the token section too');
assert.equal(link.disabled, true);
// a manager who knows the name can still link it as a Forgejo repository, as a second, explicit step; never a GitHub one
await enter(input, 'ghost/none', true);
button(sec, 'Link it as a Forgejo repository without checking').click();
assert.equal(link.disabled, false); assert.ok(sec.textContent.includes('will take the name as given'));
link.click(); assert.deepEqual(calls[calls.length - 1], ['PUT', '/api/workspaces/game/repository', {repository: 'ghost/none', host: 'forgejo'}]);
await tick(20);
await enter(input, 'acme/private', true);
assert.ok(button(sec, 'Link it as a Forgejo repository without checking'), 'also when GitHub was not checked');
detect['https://github.com/ghost/gone'] = {result: 'not_found'};
await enter(input, 'https://github.com/ghost/gone', true);
assert.equal(button(sec, 'Link it as a Forgejo repository without checking'), undefined, 'not for an address: GitHub is always checked');
// an address from another host: the route's refusal is shown
await enter(input, 'https://gitlab.com/a/b', true);
assert.ok(sec.textContent.includes('Cannot look that up') && sec.textContent.includes('are supported'));
// editing after a result takes the result away
detect['jac/bot_board'] = {result: 'forgejo', repository: 'jac/bot_board', host: 'forgejo'};
await enter(input, 'jac/bot_board', true); assert.equal(link.disabled, false);
input.value = 'jac/bot_boar'; input.handlers.input(); assert.equal(link.disabled, true, 'the field changed: no stale result is linked');
await tick(450);
// a refusal on save is shown, and the button is usable again
await enter(input, 'jac/bot_board', true);
refuse = 'jac/bot_board belongs to the workspace other.';
link.click(); await tick(20);
assert.ok(sec.textContent.includes('belongs to the workspace other.'));
assert.equal(link.disabled, false);
assert.equal(sec.all('p').find(p => p.textContent.includes('belongs to the workspace')).attrs.role, 'alert');
assert.ok(sec.all('p').some(p => p.attrs['class'] === 'linkrow'), 'the field and the button share a row');
// not a manager: nothing to press; a linked workspace has no form
const quiet = repositoryCard({slug: 'game', can_manage: false, repository: ''});
assert.equal(quiet.all('input')[0].attrs.disabled, '');
assert.ok(quiet.textContent.includes('Only a manager of this workspace'), 'a visible reason, not only a tooltip');
assert.equal(repositoryCard({slug: 'game', repository: 'jac/x', repository_url: 'http://f/jac/x'}).all('input').length, 0);
})().catch(e => { console.error(e); process.exit(1); });
""")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_cards_phone_rules_come_after_the_rules_they_override(self):
        css = workspace_web.WS_CSS
        phone = css.index("@media (max-width:700px){.ws .repo input[type=text]")
        for base in (".ws .repo .opt{display:flex", ".ws .repo .found{border:1px solid", ".ws .repo .linkrow{display:flex"):
            self.assertLess(css.index(base), phone, base + " comes before the phone rule")
        self.assertIn(".ws .repo button{min-height:44px}", css[phone:phone + 200])
        self.assertIn(".ws .repo summary{display:list-item;padding:12px 0;min-height:44px", css[phone:phone + 400], "the triangle stays (#912)")
        self.assertIn("font-size:16px;min-height:44px", css[phone:phone + 200])
        self.assertNotIn(".found.warn", css, "the page's own .warn colour must not leak into the box")


if __name__ == "__main__":
    unittest.main()
