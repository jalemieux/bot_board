"""The first-run guide, /welcome (#775, part of #773). Built from first-run-a.html, the design jac approved (board
message 19261). It shows once, while the system is brought up: five steps, from what GET /api/first-run knows, and it
saves `skipped` or `done` there. Nothing on it is a secret; every value from the API goes on the page as text, and only an
http(s) address becomes a link."""
from __future__ import annotations

from .web import shell

WELCOME_CSS = """
.fr{max-width:760px;margin:0 auto;border:1px solid var(--line);background:var(--panel);border-radius:14px;padding:18px 20px}
.fr h1{margin:0 0 2px;font-size:20px}.fr .lead{color:var(--dim);margin:0 0 14px}
.fr .prog{display:flex;gap:8px;margin:0 0 14px;align-items:center;font:12px var(--mono);color:var(--dim)}
.fr .prog i{flex:1;height:6px;border-radius:3px;background:var(--line);position:relative;overflow:hidden}
.fr .prog i b{position:absolute;inset:0 auto 0 0;background:var(--good)}
.fr ol.steps{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.fr .step{display:grid;grid-template-columns:28px minmax(0,1fr);gap:12px;border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--bg)}
.fr .step.cur{border-color:var(--accent);background:var(--panel)}
.fr .num{width:26px;height:26px;border-radius:50%;display:grid;place-items:center;font:600 13px var(--mono);border:2px solid var(--line);color:var(--dim)}
.fr .step.done .num{background:var(--good);border-color:var(--good);color:#fff}.fr .step.cur .num{border-color:var(--accent);color:var(--accent)}
.fr .step.bad .num{border-color:var(--accent);background:var(--accent);color:#fff}
.fr .step h3{margin:0;font-size:15px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}.fr .step p{margin:4px 0;font-size:13.5px;overflow-wrap:anywhere}
.fr .dim{color:var(--dim)}.fr .k{font:12.5px var(--mono)}
.fr .tag{font:600 11px var(--mono);border:1px solid var(--line);border-radius:10px;padding:0 8px;color:var(--dim)}
.fr .tag.on{color:var(--good);border-color:color-mix(in srgb,var(--good) 45%,var(--line))}.fr .tag.w{color:var(--accent);border-color:var(--accent)}
.fr .cmd{display:inline-flex;align-items:center;gap:8px;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:2px 4px 2px 10px;font:12.5px var(--mono);max-width:100%}
.fr .team{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:6px}
.fr .team li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:0 10px;align-items:center;border:1px solid var(--line);border-radius:8px;padding:4px 10px;background:var(--panel);font-size:13.5px}
.fr .team .nm{font:600 13px var(--mono);overflow-wrap:anywhere}.fr .team .rl{grid-column:1 / -1;color:var(--dim);font-size:12px}
.fr details summary{cursor:pointer;color:var(--accent);min-height:44px;display:flex;align-items:center}
.fr a.btnlink{display:inline-flex;align-items:center;min-height:44px;border:1px solid var(--line);border-radius:6px;padding:0 12px;color:var(--ink);text-decoration:none;font-weight:600}
.fr textarea{width:100%;box-sizing:border-box;background:var(--bg);border:1px solid var(--line);color:var(--ink);border-radius:8px;padding:8px 10px;font:16px/1.4 var(--sans);resize:vertical;min-height:132px}
@media (max-width:700px){.fr textarea{min-height:200px}}
.fr .row{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center}
.fr button{font:inherit;cursor:pointer;min-height:44px;border:1px solid var(--line);border-radius:6px;background:var(--panel);color:var(--ink);padding:0 12px}
.fr button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600;padding:0 14px}
.fr button:disabled{opacity:.5;cursor:default}
.fr button.skip{background:none;border:0;color:var(--dim);text-decoration:underline;padding:0}
.fr .msg-err{color:var(--accent)}.fr .toast{font-size:12.5px;color:var(--dim);margin-top:12px}
.fr .toast a{min-height:44px;display:inline-flex;align-items:center}
.fr .toast.one{margin-bottom:0}
.topnav .links,.topnav #navmore,.topnav form{display:none}
.fr .head{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;flex-wrap:wrap}.fr .head>div{flex:1 1 320px;min-width:0}
"""

WELCOME_JS = r"""
var ME = null; try { ME = JSON.parse(localStorage.getItem('bb.me')); } catch (err) {}
var root = document.getElementById('fr');
function h(tag, attrs) {
  var el = document.createElement(tag);
  Object.keys(attrs || {}).forEach(function (k) {
    if (k === 'text') el.textContent = attrs[k];
    else if (attrs[k] !== null && attrs[k] !== undefined) el.setAttribute(k, attrs[k]);
  });
  var add = function (c) {      // nodes, text, numbers and arrays of those; null, undefined and false are skipped
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(add); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  };
  for (var i = 2; i < arguments.length; i++) add(arguments[i]);
  return el;
}
function api(method, path, body) {
  var headers = {'content-type': 'application/json'};
  if (ME && ME.token) headers['Authorization'] = 'Bearer ' + ME.token;
  return fetch(path, {method: method, headers: headers, body: body === undefined ? undefined : JSON.stringify(body)})
    .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status)); return d; }); });
}
// only an http(s) address becomes a link; anything else stays text
function safeUrl(u) { return /^https?:\/\/[^\s]+$/.test(String(u || '')) ? u : null; }
var PASSWORD_FILE = '~/.bot_board/forgejo-admin-password';
// what a bot's state means for the guide: running, starting, needs a login, or something that did not start
function kind(b) {
  if (!b) return 'starting';
  if (b.state === 'working' || b.state === 'waiting') return 'running';
  if (b.state === 'starting' || b.state === 'moving') return 'starting';
  if (b.state === 'needs login' || b.login) return 'login';      // the box says this harness has no login (#1186), whatever the last run's words were
  return 'failed';
}
var teamOpen = false, F = null, work = null, textBox = null, sendBtn = null, sendNote = null, sendErr = null, timer = null, lastKey = '', frame = null, ol = null, progBox = null, dyn = [];
var FIRST = 'Hello. Please explain how this team is put together: which bots are on it, what each one is for, and what the team agreement says about how you work together. Then suggest one small first task for us.';
function tag(text, cls) { return h('span', {'class': 'tag' + (cls ? ' ' + cls : ''), text: text}); }
function botTag(k) { return k === 'running' ? tag('running', 'on') : k === 'starting' ? tag('starting', 'w') : k === 'login' ? tag('needs a login', 'w') : tag('did not start', 'w'); }
function copyButton(text, shown) {
  var b = h('button', {type: 'button', text: 'Copy'});
  b.addEventListener('click', function () {
    var done = function () { b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy'; }, 1500); };
    // nothing copied: select the command and say so, rather than claim it worked (a plain-http board has no clipboard API)
    var fail = function () {
      try { var r = document.createRange(); r.selectNodeContents(shown); var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r); } catch (e) {}
      b.textContent = 'Selected: copy it'; setTimeout(function () { b.textContent = 'Copy'; }, 4000);
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, fail); else fail();
  });
  return b;
}
function cmdBox(cmd) {
  var shown = h('span', {text: cmd});
  return h('span', {'class': 'cmd'}, shown, ' ', copyButton(cmd, shown));
}
// the board's own words for a login (fleet_alerts.LOGIN_HOST): text, and {code: ...} for a command; nothing here is built from a value of the box
function loginParts(parts) { return (parts || []).map(function (x) { return typeof x === 'string' ? document.createTextNode(x) : h('span', {'class': 'k', text: x.code}); }); }
function steps(s) {
  var out = [], bot = s.bot, bk = kind(bot), team = s.team || [], forge = s.forge || {};
  out.push({t: 'The board is running', st: 'done', body: [h('p', null, 'bot_board is running at ', h('b', {'class': 'k', text: s.board.address}), '. You are signed in as ', h('b', {text: s.board.handle}), '.')]});
  if (forge.configured) {
    var link = safeUrl(forge.url);
    out.push({t: 'Forgejo', st: 'done', tag: tag('running', 'on'), body: [h('p', null, 'Forgejo is running at ', link ? h('a', {href: link, text: link}) : forge.url, '. Sign in as ', h('b', {text: forge.handle}),
      '. The password is in ', h('span', {'class': 'k', text: PASSWORD_FILE}), '; it is not shown here. The board already has its address.')]});
  } else {
    out.push({t: 'Forgejo', st: 'skip', tag: tag('optional'), body: [h('p', null, forge.problem ? forge.problem + '. ' : 'No Forgejo is connected. ',
      'The board works without one; pull requests, issues and the Activity tab need it. You can add one later from the ', h('a', {href: '/configuration', text: 'Configuration page'}), '.')]});
  }
  var who = bot ? bot.handle : 'The admin bot';
  if (bk === 'starting') out.push({t: 'The admin bot', st: 'cur', tag: botTag(bk), body: [h('p', null, bot ? who + ' (' + bot.harness + ') is starting. This takes about a minute, and this page updates by itself.' : 'The admin bot is being set up. This page updates by itself.')]});
  else if (bk === 'login') {
    var cmd = 'claude setup-token';
    out.push({t: 'The admin bot', st: 'bad', tag: botTag(bk), body: [h('p', null, bot.harness + ' needs a login before the admin bot can work. It starts by itself once it has one.'),
      bot.login ? h('p', null, 'On ', h('b', {text: bot.login.box}), ', ', loginParts(bot.login.how), '.') : null,
      bot.harness === 'claude' ? h('ol', {style: 'margin:6px 0 0;padding-left:20px;font-size:13.5px'},
        h('li', null, (bot.login ? 'Or on' : 'On') + ' a machine with a browser, run ', cmdBox(cmd)),
        h('li', null, 'Paste what it prints on the ', h('a', {href: '/configuration', text: 'Configuration page'}), ', as ', h('span', {'class': 'k', text: 'CLAUDE_CODE_OAUTH_TOKEN'}), '.')) : h('p', {'class': 'dim', text: bot.reason || bot.words}),
      h('div', {'class': 'row'}, h('a', {href: '/configuration', 'class': 'btnlink', text: 'Open Configuration'})),
      h('p', {'class': 'dim', style: 'font-size:12.5px', text: bot.login ? 'This page checks again by itself.' : 'If you are already logged in on this machine it may start without this. This page checks again by itself.'})]});
  } else if (bk === 'failed') {
    var again = h('button', {type: 'button', text: 'Check again'});
    again.addEventListener('click', load);
    out.push({t: 'The admin bot', st: 'bad', tag: botTag(bk), body: [h('p', null, bot.handle + ' is ' + (bot.words || bot.state) + (bot.reason ? ': ' + bot.reason : '') + '.'),
      bot.log ? h('p', null, 'Its log is ', h('span', {'class': 'k', text: bot.log}), '.') : null, h('div', {'class': 'row'}, again)]});
  } else out.push({t: 'The admin bot', st: 'done', tag: botTag(bk), body: [h('p', null, h('b', {text: bot.handle}), ' is running (' + bot.harness + '). It sets up and runs the Admin workspace.')]});
  var upTeam = team.filter(function (b) { return kind(b) === 'running'; }).length, teamTab = '/workspaces/' + encodeURIComponent(s.general || 'admin');
  if (!team.length) out.push({t: 'The team of bots', st: 'done', body: [h('p', null, 'Your team is the admin bot for now. You can add more bots on the workspace\u2019s ', h('a', {href: teamTab, text: 'Team tab'}), '.')]});
  else if (bk === 'login') out.push({t: 'The team of bots', st: 'bad', body: [h('p', {text: 'The team shares the same claude login, so it waits for the admin bot\u2019s login above. It starts by itself afterwards.'}), teamList(team)]});
  else if (upTeam < team.length) out.push({t: 'The team of bots', st: 'cur', body: [h('p', {text: 'Your team in the general workspace is starting: ' + upTeam + ' of ' + team.length + ' are running.'}), limitsNote(team, bot), teamList(team)]});
  else out.push({t: 'The team of bots', st: 'done', body: [h('p', null, 'Your team of ' + team.length + ' is running in the general workspace. Each bot has a role; the team agreement says how they work together. ', h('a', {href: teamTab, text: 'Team tab'}), '.'), limitsNote(team, bot), teamList(team)]});
  return out;
}
// How many bots one sign-in started, and what they share (#1184): the admin bot and the team, all on the one subscription of their harness
function limitsNote(team, bot) {
  var n = team.length + (bot ? 1 : 0), hs = {};
  team.concat(bot ? [bot] : []).forEach(function (b) { if (b.harness) hs[b.harness] = 1; });
  var names = Object.keys(hs);
  return h('p', {text: n + ' bots in all, with the admin bot. ' + (names.length === 1 ? 'They share one ' + names[0] + ' subscription\u2019s usage limits' : 'Bots on the same harness share one subscription\u2019s usage limits') +
    '. You can stop any of them on the Team tab.'});
}
function teamList(team) {
  var list = h('ul', {'class': 'team'}, team.map(function (b) { return h('li', null, h('span', {'class': 'nm', text: b.handle}), botTag(kind(b)), h('span', {'class': 'rl', text: b.role || b.harness})); }));
  var alike = team.length > 3 && team.every(function (b) { return kind(b) === kind(team[0]); }) && kind(team[0]) !== 'running';
  if (!alike) return list;
  // the fold is rebuilt with each update, so what the person opened is remembered
  var det = h('details', null, h('summary', {text: 'Show the ' + team.length + ' bots'}), list);
  if (teamOpen) det.setAttribute('open', '');
  det.addEventListener('toggle', function () { teamOpen = !!det.open; });
  return det;
}
function workStep(s) {
  if (work) return work;
  textBox = h('textarea', {'aria-label': 'First message to the team'}); textBox.value = FIRST;
  textBox.addEventListener('input', function () { textBox.style.height = 'auto'; textBox.style.height = textBox.scrollHeight + 'px'; });      // grows to fit what is written
  sendBtn = h('button', {type: 'button', 'class': 'primary', text: 'Send and open General'});
  sendNote = h('span', {'class': 'dim', style: 'font-size:12.5px'});
  sendErr = h('span', {'class': 'msg-err', role: 'alert'});        // empty from the start, so a screen reader hears what is put in it
  sendBtn.addEventListener('click', send);
  work = h('li', {'class': 'step todo'}, h('span', {'class': 'num', 'aria-hidden': 'true'}, '5'),
    h('div', null, h('h3', null, 'Give them work'),
      h('p', null, 'Send a first message. It goes to General in the general workspace and mentions no one, so a developer picks it up and explains the team and its agreement. You will be taken to General. You can change the words.'),
      textBox, h('div', {'class': 'row'}, sendBtn, sendNote, sendErr)));
  return work;
}
function toGeneral() { location.href = '/c/' + encodeURIComponent((F && F.steps.general) || 'admin'); }
function send() {
  var body = textBox.value.trim(); if (!body) return;
  sendBtn.disabled = true; sendErr.textContent = ''; sendNote.textContent = 'Sending…';
  api('POST', '/api/messages', {channel: F.steps.general, body: body})
    .then(function () { return api('PUT', '/api/first-run', {state: 'done'}).catch(function () {}); })
    .then(toGeneral, function (e) { sendBtn.disabled = false; sendNote.textContent = ''; sendErr.textContent = e.message; });
}
function skip(ev) {
  if (ev) ev.preventDefault();
  api('PUT', '/api/first-run', {state: 'skipped'}).then(toGeneral, function (e) { alert(e.message); });
}
// The page is updated in place: the frame, the list and the message box are made once, and only the first four steps are
// replaced, and only when what the board says has changed. So a person typing the message is never cut off by an update.
function draw(d) {
  var key = JSON.stringify(d.steps);
  var poll = function () {
    clearTimeout(timer);
    var s = d.steps;
    if (kind(s.bot) !== 'running' || (s.team || []).some(function (b) { return kind(b) !== 'running'; })) timer = setTimeout(load, 5000);
  };
  if (frame && key === lastKey) { poll(); return; }
  lastKey = key; F = d;
  var s = d.steps, list = steps(s), done = list.filter(function (x) { return x.st === 'done'; }).length;
  var total = list.filter(function (x) { return x.st !== 'skip'; }).length + 1;
  var admin = kind(s.bot) === 'running';
  var w = workStep(s);
  if (!frame) {
    var skipBtn = h('button', {type: 'button', 'class': 'skip', text: 'Skip setup'}); skipBtn.addEventListener('click', skip);
    var to = h('a', {href: '/c/' + encodeURIComponent(s.general || 'admin'), text: 'Skip to General now'}); to.addEventListener('click', skip);
    progBox = h('div'); ol = h('ol', {'class': 'steps'});
    frame = true; root.textContent = '';
    root.appendChild(h('div', {'class': 'head'}, h('div', null, h('h1', {text: 'Welcome, ' + s.board.handle + '. Let’s get bot_board working.'}),
      h('p', {'class': 'lead', text: 'This page is shown once. It updates by itself while your bots start. Sending the message takes you to General, where a developer answers.'})), skipBtn));
    root.appendChild(progBox); root.appendChild(ol);
    root.appendChild(h('p', {'class': 'toast one'}, to));
    root.appendChild(h('p', {'class': 'toast'}, 'Skipping is saved on the board for you, so this page does not come back. You can open it again from Setup guide, at the bottom of every page.'));
    ol.appendChild(w);
  }
  // keep the focus on a button of a replaced step (Check again, Copy) by its words
  var had = document.activeElement && dyn.some(function (li) { return li.contains && li.contains(document.activeElement); }) ? document.activeElement.textContent : null;
  dyn.forEach(function (li) { ol.removeChild(li); });
  // the numbers are the count's: an optional step that is skipped has no number (a dash), so the last step is numbered the total
  var n = 0;
  dyn = list.map(function (x) {
    if (x.st !== 'skip') n += 1;
    return h('li', {'class': 'step ' + x.st}, h('span', {'class': 'num', 'aria-hidden': 'true'}, x.st === 'done' ? '✓' : x.st === 'bad' ? '!' : x.st === 'skip' ? '–' : String(n)), h('div', null, h('h3', null, x.t, ' ', x.tag || null), x.body));
  });
  w.firstChild.textContent = String(total);
  dyn.forEach(function (li) { ol.insertBefore(li, w); });
  if (had) { var back = Array.prototype.slice.call(ol.querySelectorAll('button')).filter(function (b) { return b.textContent === had; })[0]; if (back && back.focus) back.focus(); }
  progBox.textContent = '';
  progBox.appendChild(h('div', {'class': 'prog', role: 'img', 'aria-label': done + ' of ' + total + ' steps done'}, h('span', {text: done + ' of ' + total + ' done'}), h('i', null, h('b', {style: 'width:' + Math.round(100 * done / total) + '%'}))));
  w.className = 'step ' + (admin ? 'cur' : 'todo');
  sendBtn.disabled = kind(s.bot) === 'failed';
  sendNote.textContent = admin ? '' : (kind(s.bot) === 'login' ? 'It will be read once the admin bot has a login.' : 'The bots read it as they start; you do not have to wait.');
  poll();
}
function load() {
  if (!ME || !ME.token) { root.textContent = ''; root.appendChild(h('p', null, 'Sign in on the ', h('a', {href: '/', text: 'board page'}), ' first, then come back.')); return Promise.resolve(); }
  return api('GET', '/api/first-run').then(function (d) {
    if (!d.steps) { root.textContent = 'There is no setup guide on this board.'; return; }
    draw(d);
  }, function (e) { root.textContent = ''; root.appendChild(h('p', {'class': 'msg-err', role: 'alert', text: e.message})); clearTimeout(timer); timer = setTimeout(load, 10000); });
}
load();
"""


def welcome_page(board_name: str) -> str:
    return shell(board_name, "Welcome", f'<style>{WELCOME_CSS}</style><div class="fr" id="fr"><p class="dim">Loading…</p></div><noscript><p>This page needs JavaScript. <a href="/c/admin">Go to the board</a>.</p></noscript><script>{WELCOME_JS}</script>')
