"""#1019: the board page's "Needs you" banner shows the fleet alerts that name a bot of the workspace in view, from GET /api/status `alerts`,
the first whole and the rest folded, with a count of the others. The model and the node run under node against a small fake DOM."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, web                      # noqa: E402

NODE = shutil.which("node")
FAKE = """
class N { constructor(t){this.tag=t;this.attrs={};this.kids=[];this.handlers={};this._t='';this.hidden=false;this.style={};}
  setAttribute(k,v){this.attrs[k]=v;} appendChild(c){this.kids.push(c);return c;} replaceChildren(){this.kids=[];this._t='';}
  set textContent(v){this._t=String(v);this.kids=[];} get textContent(){return this._t+this.kids.map(k=>k.textContent).join('');}
  set href(v){this.attrs.href=v;} get href(){return this.attrs.href;} addEventListener(e,f){this.handlers[e]=f;} click(){this.handlers.click&&this.handlers.click();}
  querySelectorAll(sel){return sel === 'time[data-local-time]' ? this.all('time') : [];} getAttribute(k){return this.attrs[k];}
  contains(el){let hit=false;const walk=n=>{n.kids.forEach(k=>{if(k===el)hit=true;walk(k);});};walk(this);return hit;} querySelector(sel){return this.all(sel)[0]||null;} focus(){document.activeElement=this;}
  all(tag){const out=[];const walk=n=>{n.kids.forEach(k=>{if(k.tag===tag)out.push(k);walk(k);});};walk(this);return out;} }
const BOX = new N('section');
global.document = {activeElement: null, createElement:t=>new N(t), createDocumentFragment:()=>new N('#frag'), createTextNode:s=>{const n=new N('');n._t=s;return n;}};
var $ = sel => sel === '#needsyou' ? BOX : null;
"""


def script(body):
    js = web.APP_JS
    start = js.index("function needsYouModel(")
    code = web.ALERT_PARTS_JS + js[start:js.index("window.addEventListener('bb:status'", start)]
    return FAKE + "var S = {agents: {copilot: {workspace: 'bot_board'}, cody: {workspace: 'bot_board'}, oz: {workspace: 'curunir'}}, status: null}, SCOPE = 'bot_board';\n" \
        + code + "\nconst assert = require('node:assert/strict');\n" + body


ALERTS = """[
 {title: 'copilot needs a login on mac', bots: [{handle: 'copilot', host: 'mac'}], href: '/machines#box-mac',
  text: ['not logged in. On mac, open a terminal, run ', {code: 'copilot'}, ' and sign in; the bots carry on by themselves. Messages are kept.']},
 {title: '@cody is waiting on mac', bots: [{handle: 'cody', host: 'mac'}], href: '/machines#box-mac', text: ['waiting for consent.']},
 {title: '@oz is waiting on jacs-m5', bots: [{handle: 'oz', host: 'jacs-m5'}], href: '/machines#box-jacs-m5', text: ['waiting for consent.']},
 {title: 'jacs-m5 stopped reporting', bots: [], href: '/machines#box-jacs-m5', text: ['Last heard 1h ago.']}]"""


@unittest.skipUnless(NODE, "node is needed")
class NeedsYouBanner(unittest.TestCase):
    def run_js(self, body):
        r = subprocess.run([NODE, "-e", script(body)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_the_model_keeps_the_workspace_in_views_bots_and_counts_the_rest(self):
        self.run_js(f"""
const A = {ALERTS};
let m = needsYouModel(A, S.agents, 'bot_board');
assert.deepEqual(m.shown.map(a => a.title), ['copilot needs a login on mac', '@cody is waiting on mac']);
assert.equal(m.more, 2, 'another workspace and a box with no bot are counted, not shown'); assert.equal(m.bots, 2);
m = needsYouModel(A, S.agents, 'curunir'); assert.deepEqual(m.shown.map(a => a.title), ['@oz is waiting on jacs-m5']); assert.equal(m.more, 3);
m = needsYouModel(A, S.agents, ''); assert.equal(m.shown.length, 3, 'no workspace in view: every alert that names a bot'); assert.equal(m.more, 1);
assert.deepEqual(needsYouModel([], S.agents, 'bot_board'), {{shown: [], more: 0, bots: 0}});
""")

    def test_the_banner_shows_the_first_whole_the_rest_folded_and_hides_without_alerts(self):
        self.run_js(f"""
S.status = {{alerts: {ALERTS}}};
renderNeedsYou();
assert.equal(BOX.hidden, false);
const text = BOX.textContent;
assert.ok(text.includes('Needs you 2 bots in bot_board'), text);
assert.ok(text.includes('copilot needs a login on mac') && text.includes('@copilot'));
assert.ok(text.includes('not logged in. On mac, open a terminal, run copilot and sign in; the bots carry on by themselves. Messages are kept.'), 'the steps, whole, with the reassurance');
assert.equal(BOX.all('details').length, 1, 'the second alert is folded');
assert.ok(BOX.all('details')[0].textContent.includes('@cody is waiting on mac'));
assert.ok(text.includes('2 more need a person on other workspaces and machines. Machines'));
assert.ok(BOX.all('a').some(a => a.attrs.href === '/machines#box-mac' && a.textContent === 'Open on Machines'));
assert.equal(BOX.all('code')[0].textContent, 'copilot', 'code is code');
S.status = {{alerts: []}}; renderNeedsYou(); assert.equal(BOX.hidden, true, 'it clears when the login is fixed');
""")

    def test_hide_folds_to_the_heading_and_a_different_set_opens_it_again(self):
        self.run_js(f"""
S.status = {{alerts: {ALERTS}}}; renderNeedsYou();
assert.equal(BOX.all('button')[0].className, 'nyhide');
BOX.all('button')[0].click();
assert.ok(BOX.textContent.startsWith('Needs you 2 bots in bot_board') && !BOX.textContent.includes('open a terminal'), 'folded to its heading');
assert.equal(BOX.all('button')[0].textContent, 'Show');
S.status = {{alerts: {ALERTS}.slice(0, 1)}}; renderNeedsYou();
assert.ok(BOX.textContent.includes('open a terminal'), 'the set changed: open again');
BOX.all('button')[0].click(); assert.ok(!BOX.textContent.includes('open a terminal'));
BOX.all('button')[0].click(); assert.ok(BOX.textContent.includes('open a terminal'), 'Show opens it');
""")

    def test_the_hide_button_does_not_carry_a_class_the_page_already_styles(self):      # sage: .fold stretched it to the width of the card
        self.assertIn("button.nyhide", web.APP_CSS)
        self.assertIn("hide.className = 'nyhide'", web.APP_JS)
        self.assertNotIn("needsyou button.fold", web.APP_CSS)

    def test_on_a_phone_it_is_one_line_closed_and_a_tap_opens_it_in_place(self):      # sage's phone design
        self.run_js(f"""
global.window = {{matchMedia: () => ({{matches: true, addEventListener() {{}}}})}};
S.status = {{alerts: {ALERTS}}}; renderNeedsYou();
const line = BOX.all('button')[0];
assert.equal(line.className, 'nytoggle'); assert.equal(line.attrs['aria-expanded'], 'false');
assert.equal(BOX.attrs.role, 'status', 'a change is heard');
assert.equal(line.textContent.replace('\u25be', ''), 'Needs you2 bots: copilot needs a login on mac, @cody is waiting on mac');
assert.ok(!BOX.textContent.includes('open a terminal'), 'closed: no card');
line.click();
assert.equal(BOX.all('button')[0].attrs['aria-expanded'], 'true');
assert.ok(BOX.textContent.includes('open a terminal') && BOX.textContent.includes('Messages are kept.'), 'opened in place, whole');
assert.equal(BOX.all('details').length, 1);
S.status = {{alerts: {ALERTS}.slice(0, 1)}}; renderNeedsYou();
assert.ok(BOX.textContent.includes('open a terminal'), 'a change of the set leaves it as the person left it');
BOX.all('button')[0].click();
assert.ok(!BOX.textContent.includes('open a terminal'), 'a second tap closes it');
S.status = {{alerts: {ALERTS}}}; renderNeedsYou();
assert.ok(!BOX.textContent.includes('open a terminal'), 'the set changing does not open a closed card');
""")

    def test_the_same_alerts_again_leave_the_nodes_alone_and_a_press_keeps_the_focus(self):      # gina: a status update must not rebuild the banner
        self.run_js(f"""
global.window = {{matchMedia: () => ({{matches: true, addEventListener() {{}}}})}};
S.status = {{alerts: {ALERTS}}}; renderNeedsYou();
const first = BOX.all('button')[0];
S.status = {{alerts: JSON.parse(JSON.stringify({ALERTS}))}}; renderNeedsYou();
assert.equal(BOX.all('button')[0], first, 'the same model twice keeps the same node');
first.focus(); first.click();
const after = BOX.all('button')[0];
assert.notEqual(after, first); assert.equal(document.activeElement, after, 'after a press the toggle has the focus');
assert.equal(after.attrs['aria-expanded'], 'true');
document.activeElement = null;
S.status = {{alerts: {ALERTS}.slice(0, 1)}}; renderNeedsYou();
assert.equal(document.activeElement, null, 'a change that nobody pressed does not take the focus');
""")

    def test_the_open_on_machines_link_is_a_local_path_or_machines(self):
        self.run_js("""
S.status = {alerts: [{title: 'a', bots: [{handle: 'copilot', host: 'mac'}], href: 'https://evil.example/', text: ['x']}]};
renderNeedsYou();
assert.ok(BOX.all('a').some(a => a.textContent === 'Open on Machines' && a.attrs.href === '/machines'));
S.status = {alerts: [{title: 'a', bots: [{handle: 'copilot', host: 'mac'}], href: '/machines#box-mac', text: ['x']}]};
renderNeedsYou();
assert.ok(BOX.all('a').some(a => a.textContent === 'Open on Machines' && a.attrs.href === '/machines#box-mac'));
""")

    def test_text_is_set_as_text_and_only_local_links_are_links(self):
        self.run_js("""
S.status = {alerts: [{title: '<img src=x onerror=1>', bots: [{handle: 'copilot', host: 'mac'}], href: '/machines',
  text: ['<b>bad</b>', {href: 'javascript:alert(1)', text: 'click'}, {href: '//evil.example/x', text: 'proto'}, {href: '/' + String.fromCharCode(92) + 'evil.example', text: 'slash'}, {href: '/configuration#secrets', text: 'Shared secrets'}]}]};
renderNeedsYou();
assert.ok(BOX.textContent.includes('<img src=x onerror=1>') && BOX.textContent.includes('<b>bad</b>'));
assert.ok(BOX.all('a').every(a => a.attrs.href.charAt(0) === '/' && !['/', String.fromCharCode(92)].includes(a.attrs.href.charAt(1))), 'no javascript:, //host or backslash-host link');
assert.ok(BOX.textContent.includes('proto') && BOX.textContent.includes('slash') && !BOX.all('a').some(a => a.textContent === 'proto' || a.textContent === 'slash'));
assert.ok(BOX.textContent.includes('click') && !BOX.all('a').some(a => a.textContent === 'click'), 'the unsafe link is plain text, not a link');
""")


class SharedGrammar(unittest.TestCase):
    def test_the_machines_page_and_the_board_page_draw_an_alerts_text_with_one_function(self):
        self.assertIn(web.ALERT_PARTS_JS, web.FLEET_ALERTS_JS)
        self.assertIn(web.ALERT_PARTS_JS, web.APP_JS)
        self.assertEqual(web.APP_JS.count("function fleetParts("), 1)
        self.assertNotIn("needsYouText", web.APP_JS, "one grammar, not a copy")


class StatusAlerts(Base):
    def test_the_status_answer_carries_the_alerts_whole_without_buttons(self):
        keeper = self.register("keeper-m5", "keeper")
        self.register("oz", "claude-code")
        health = "waiting for consent: the board says oz runs on its host; add the line oz to /x/host-bots-allowed on this machine"
        self.call("PUT", "/api/fleet/hosts/jacs-m5", {"cores": 8, "load": 0.1, "mem_total_mb": 16000, "mem_free_mb": 9000, "os": "Darwin 25",
                                                      "bots": [{"handle": "oz", "harness": "claude", "status": "waiting", "serves": "", "health": health}]}, auth=keeper)
        st = self.call("GET", "/api/status")
        alerts = st["alerts"]
        self.assertEqual([a["title"] for a in alerts], ["@oz is waiting on jacs-m5"])
        self.assertEqual(sorted(alerts[0]), ["bots", "href", "text", "title"])
        self.assertEqual(alerts[0]["bots"], [{"handle": "oz", "host": "jacs-m5"}])
        self.assertIn("host-bots-allowed", json.dumps(alerts[0]["text"]))
        self.assertTrue(any(i["text"].startswith("@oz is waiting on jacs-m5") for i in st["attention"]), "the bell has its line too")


if __name__ == "__main__":
    unittest.main()
