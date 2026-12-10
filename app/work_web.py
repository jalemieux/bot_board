"""The Work tab of the workspace page (#1080 unit 3, design note docs/work-tab.md, mockup by sage in board thread 26975): what each bot is
doing and who waits on whom. The route sends the rows and the words (`GET /api/work`); this script draws them and decides nothing about
what a mention means. Every string from the route goes on the page as text; the links are built here from a task's number.
Joined into WS_JS and WS_CSS by app/workspace_web.py."""

WORK_CSS = """
.ws section.work{border:0;background:none;padding:0;margin:0}
.ws .work .sum{margin:6px 0 4px;font-size:15px}.ws .work .stuckw{color:var(--warn);font-weight:600}
.ws .work .how{margin:0 0 8px;font-size:13px}.ws .work .how summary{cursor:pointer;min-height:44px;display:list-item}.ws .work .how p{margin:4px 0 0;max-width:760px}
.ws .work .needs{margin:8px 0 10px;padding:10px 14px;border:1px solid var(--warn);border-left-width:5px;border-radius:10px;background:var(--panel)}
.ws .work .needs h3{margin:0 0 6px;font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--warn)}
.ws .work .nitem .q{font-size:14px;margin:2px 0 6px}.ws .work .nitem .by{color:var(--dim);font-size:12px}
.ws .work .flag{font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.05em;color:var(--warn);border:1px solid var(--warn);border-radius:10px;padding:0 8px;margin-left:6px}
.ws .work a.wbtn{display:inline-flex;align-items:center;min-height:44px;padding:4px 14px;border:1px solid var(--ink);border-radius:6px;color:var(--ink);font-weight:600;text-decoration:none}
.ws .work .counts{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:8px 0 12px}
.ws .work .cg{border:1px solid var(--line);border-radius:10px;background:var(--panel);padding:8px 12px}
.ws .work .cg h3{margin:0 0 6px;font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--dim)}
.ws .work .cg .row{display:flex;gap:8px;flex-wrap:wrap}
.ws .work button.cnt{display:inline-flex;gap:8px;align-items:center;border:1px solid var(--line);border-radius:10px;padding:4px 12px;min-height:44px;background:var(--bg);color:var(--ink);cursor:pointer;font:inherit}
.ws .work button.cnt b{font:600 20px var(--mono)}.ws .work button.cnt[aria-pressed=true]{background:var(--ink);color:var(--bg)}.ws .work button.cnt.bad b{color:var(--warn)}
.ws .work .tools{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 8px;font-size:13px}.ws .work .tg{display:inline-flex;gap:6px;align-items:center;min-height:44px;cursor:pointer}
.ws .work .tg input{width:20px;height:20px}
.ws .work .legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--dim);margin:0 0 8px}.ws .work .legend i{display:inline-block;width:26px;height:0;vertical-align:middle;margin-right:6px}
.ws .work svg.net{display:block;width:100%;height:auto}.ws .work svg text{font:12px var(--mono);fill:var(--ink)}
.ws .work svg .hd{font:600 11px var(--mono);fill:var(--dim);letter-spacing:.08em;text-transform:uppercase}
.ws .work svg .n{fill:var(--panel);stroke:var(--line);stroke-width:1.5}.ws .work svg .on{stroke:var(--accent);stroke-width:2.5}
.ws .work svg g.h{cursor:pointer}.ws .work svg g.h:focus-visible .n{stroke:var(--accent);stroke-width:2.5}.ws .work svg .dim{opacity:.15}
.ws .work svg .fl{fill:var(--warn);font-weight:600}
.ws .work .detail{border:1px solid var(--accent);border-radius:10px;background:var(--panel);padding:10px 14px;margin:10px 0 0;font-size:13px}
.ws .work .list{display:none}.ws .work .grp{margin:0 0 12px}.ws .work .grp h3{margin:0 0 6px;font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--dim)}
.ws .work .item{border:1px solid var(--line);border-radius:10px;background:var(--panel);padding:8px 12px;margin-bottom:6px;min-height:44px}
.ws .work .item.bl{border-left:4px solid var(--warn)}.ws .work .item .s{font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.05em;color:var(--dim)}
.ws .work .item .w{color:var(--warn);font-weight:600}.ws .work .item small{display:block;font-size:13px}
@media (max-width:760px){.ws .work .counts{grid-template-columns:1fr}.ws .work svg.net{display:none}.ws .work .list{display:block}.ws .work .tools .tg+.tg{display:none}}
"""

WORK_JS = r"""
// The Work tab (#1080): what each bot is doing and who waits on whom. The words are the route's (`state_words`, `words`); this only draws.
var WORK_BOT_GROUPS = [['busy', 'Busy'], ['blocked', 'Blocked'], ['idle', 'Idle'], ['stopped', 'Stopped'], ['not_reported', 'Not reported']];
var WORK_TASK_GROUPS = [['active', 'Active'], ['blocked', 'Blocked'], ['queued', 'Queued']];
var WORK_REFRESH_MS = 30000;
function workPlural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
// The one sentence at the top, from the counts alone (docs/work-tab.md: "the sentence is the page's, made of these numbers").
function workSummary(d) {
  var b = d.counts.bots, t = d.counts.tasks, parts = [];
  if (!(b.busy + b.blocked + b.idle + b.stopped + b.not_reported)) return 'No bot of this workspace has reported.';
  parts.push(b.busy + ' working, ' + b.blocked + ' blocked, ' + b.idle + ' idle, ' + b.stopped + ' stopped, ' + b.not_reported + ' not reported.');
  var total = t.active + t.queued + t.waiting_on_you + t.blocked_on_a_bot;
  if (!total) return parts.join(' ') + ' No bot is working on a task.';
  var stuck = d.waits_on.filter(function (w) { return w.kind === 'human' && w.stuck; }).length;
  parts.push(workPlural(t.blocked_on_a_bot, 'task waits', 'tasks wait') + ' on a bot and ' + t.waiting_on_you + ' on a person' + (stuck ? ' (' + stuck + ' stuck)' : '') + '.');
  parts.push(t.queued + ' wait for a bot to pick them up. Waiting over a day counts as stuck.');
  return parts.join(' ');
}
// How long since an instant, in the route's own words ("2 days", "30 minutes"); `short` for a mark on a line.
function workAgo(d, iso, short) {
  var secs = Math.max(0, Math.floor((Date.parse(d.generated_at) - Date.parse(iso)) / 1000));
  if (isNaN(secs)) return '';
  var u = [[86400, 'day', 'd'], [3600, 'hour', 'h'], [60, 'minute', 'min']];
  for (var i = 0; i < u.length; i++) if (secs >= u[i][0]) { var n = Math.floor(secs / u[i][0]); return short ? n + ' ' + u[i][2] : n + ' ' + u[i][1] + (n === 1 ? '' : 's'); }
  return short ? '<1 min' : 'less than a minute';
}
function workById(rows, key, id) { return rows.filter(function (r) { return r[key] === id; })[0] || null; }
// Which bots and tasks a pressed count keeps lit. A count is "b:<bot state>" or "t:<waiting_on_you|blocked_on_a_bot|active|queued>".
function workKeep(d, filt) {
  var keepB = {}, keepT = {};
  d.tasks.forEach(function (t) { keepT[t.id] = !filt; }); d.bots.forEach(function (b) { keepB[b.handle] = !filt; });
  if (!filt) return {bots: keepB, tasks: keepT};
  var kind = filt.slice(0, 1), what = filt.slice(2);
  if (kind === 'b') {
    d.bots.forEach(function (b) { if (b.state === what) keepB[b.handle] = true; });
    d.tasks.forEach(function (t) { if (t.owner && keepB[t.owner]) keepT[t.id] = true; });
    d.waits_on.forEach(function (w) { if (keepB[w.who]) keepT[w.task] = true; });
  } else {
    var you = {}, bot = {};
    d.waits_on.forEach(function (w) { (w.kind === 'human' ? you : bot)[w.task] = true; });
    d.tasks.forEach(function (t) {
      var yes = what === 'waiting_on_you' ? you[t.id] : what === 'blocked_on_a_bot' ? bot[t.id] && !you[t.id] : t.state === what && !you[t.id] && !bot[t.id];
      if (yes) keepT[t.id] = true;
    });
  }
  d.tasks.forEach(function (t) { if (keepT[t.id]) { if (t.owner) keepB[t.owner] = true; } });
  d.waits_on.forEach(function (w) { if (keepT[w.task]) keepB[w.who] = true; });
  return {bots: keepB, tasks: keepT};
}
// What a pressed bot or task says, as one sentence from the route's own rows.
function workWhy(d, sel) {
  if (!sel) return '';
  var bot = workById(d.bots, 'handle', sel.id);
  if (sel.kind === 'bot' && bot) {
    var held = d.tasks.filter(function (t) { return t.owner === bot.handle; });
    var waits = d.waits_on.filter(function (w) { return w.who === bot.handle; });
    var out = '@' + bot.handle + ' is ' + bot.state.replace('_', ' ') + '. ' + bot.state_words.replace(/^./, function (c) { return c.toUpperCase(); }) + '. ';
    if (held.length) out += 'It holds ' + held.map(function (t) { return '“' + t.title + '” (' + t.state + ')'; }).join(' and ') + '. ';
    waits.forEach(function (w) {
      var t = workById(d.tasks, 'id', w.task);
      if (t) out += '“' + t.title + '” (@' + (t.owner || 'nobody') + ') asked @' + bot.handle + ' ' + workAgo(d, w.since) + ' ago and has no reply yet' + (w.stuck ? ' (stuck)' : '') + '. What clears it: mention @' + bot.handle + ' in that thread, or let the task go. ';
    });
    return out.trim();
  }
  var task = workById(d.tasks, 'id', sel.id);
  if (sel.kind === 'task' && task) {
    var tw = d.waits_on.filter(function (w) { return w.task === task.id; })[0];
    var clears = !tw ? '' : tw.kind === 'human' ? ' What clears it: @' + tw.who + ' answers in the thread.' : ' What clears it: @' + tw.who + ' replies, or someone mentions them in the thread.';
    return '“' + task.title + '”: ' + task.state_words + '.' + (task.stuck ? ' Stuck: waiting over a day.' : '') + clears;
  }
  if (sel.kind === 'person') return (sel.me ? 'You: ' : '@' + sel.id + ' is a person. ') + workPlural(d.waits_on.filter(function (w) { return w.who === sel.id; }).length, 'task waits', 'tasks wait') + ' on ' + (sel.me ? 'you' : 'them') + '. What clears it: an answer in the thread of each.';
  return '';
}
// The tasks a pressed node explains, as links the page builds from the id.
function workWhyTasks(d, sel) {
  if (!sel) return [];
  var ids = sel.kind === 'task' ? [sel.id] : d.waits_on.filter(function (w) { return w.who === sel.id; }).map(function (w) { return w.task; });
  return ids.map(function (id) { return workById(d.tasks, 'id', id); }).filter(Boolean);
}
function workCountButton(label, n, key, st, bad) {
  var b = h('button', {type: 'button', 'class': 'cnt' + (bad && n ? ' bad' : ''), 'aria-pressed': String(st.filt === key), text: ''}, h('b', {text: String(n)}), ' ' + label);
  b.addEventListener('click', function () { st.filt = st.filt === key ? null : key; st.redraw(); });
  return b;
}
function workNeedsCard(d, me, w) {
  var mine = d.waits_on.filter(function (x) { return x.kind === 'human' && me && x.who === me; });
  if (!mine.length) return null;
  var card = h('section', {'class': 'needs', role: 'status', 'aria-label': 'Waiting on you'}, h('h3', {text: 'Waiting on you · ' + mine.length}));
  mine.forEach(function (x) {
    var t = workById(d.tasks, 'id', x.task); if (!t) return;
    card.appendChild(h('div', {'class': 'nitem'},
      h('div', null, h('b', {text: t.title}), h('span', {'class': 'flag', text: x.stuck ? 'stuck, waiting ' + t.state_words.replace(/^.*for /, '') : 'waiting'})),
      x.text ? h('div', {'class': 'q'}, h('b', {text: '@' + x.by + ' asks: '}), '“' + x.text + '” ', h('span', {'class': 'by', text: '(written by the bot, shown as text)'})) : h('div', {'class': 'q', text: 'Asked by @' + x.by + '.'}),
      h('a', {'class': 'wbtn', href: '/t/' + encodeURIComponent(t.id), text: 'Open the thread and answer'})));
  });
  return card;
}
function workList(d) {
  var box = h('div', {'class': 'list'});
  WORK_BOT_GROUPS.forEach(function (g) {
    var bs = d.bots.filter(function (b) { return b.state === g[0]; }); if (!bs.length) return;
    box.appendChild(h('div', {'class': 'grp'}, h('h3', {text: 'Bots · ' + g[1] + ' · ' + bs.length}), bs.map(function (b) {
      return h('div', {'class': 'item' + (g[0] === 'blocked' ? ' bl' : '')}, h('b', {text: '@' + b.handle}), ' ', h('span', {'class': 's', text: g[1]}), h('small', {text: b.state_words}),
        b.awaited ? h('small', {'class': 'w', text: workPlural(b.awaited, 'task waits', 'tasks wait') + ' on it.'}) : null);
    })));
  });
  WORK_TASK_GROUPS.forEach(function (g) {
    var ts = d.tasks.filter(function (t) { return t.state === g[0]; }); if (!ts.length) return;
    box.appendChild(h('div', {'class': 'grp'}, h('h3', {text: 'Tasks · ' + g[1] + ' · ' + ts.length}), ts.map(function (t) {
      return h('div', {'class': 'item' + (t.state === 'blocked' ? ' bl' : '')}, h('a', {href: '/t/' + encodeURIComponent(t.id)}, h('b', {text: t.title})),
        h('small', {'class': t.state === 'blocked' ? 'w' : '', text: t.state_words + (t.stuck ? ' (stuck)' : '')}));
    })));
  });
  return box;
}
var WORK_NS = 'http://www.w3.org/2000/svg';
function workSvg(tag, attrs, text) {
  var el = document.createElementNS(WORK_NS, tag);
  Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] !== null && attrs[k] !== undefined) el.setAttribute(k, attrs[k]); });
  if (text !== undefined) el.textContent = text;
  return el;
}
function workClip(s, n) { s = String(s || ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; }
// The network: bots on the left in their groups, tasks on the right in theirs, and only the lines that explain the state.
function workNetwork(d, st) {
  var keep = workKeep(d, st.filt), sel = st.sel, W = 1000, bp = {}, tp = {}, pp = {};
  var svg = workSvg('svg', {'class': 'net', viewBox: '0 0 ' + W + ' 100', role: 'group', 'aria-label': 'Which bot works on which task, and what waits on whom'});
  var related = function (kind, id) {
    if (!sel) return true;
    if (sel.kind === kind && sel.id === id) return true;
    if (kind === 'bot' && sel.kind === 'task') { var t = workById(d.tasks, 'id', sel.id); return !!t && (t.owner === id || d.waits_on.some(function (w) { return w.task === t.id && w.who === id; })); }
    if (kind === 'task' && sel.kind === 'bot') { var t2 = workById(d.tasks, 'id', id); return !!t2 && (t2.owner === sel.id || d.waits_on.some(function (w) { return w.task === id && w.who === sel.id; })); }
    if (kind === 'task' && sel.kind === 'person') return d.waits_on.some(function (w) { return w.task === id && w.who === sel.id; });
    if (kind === 'person' && sel.kind === 'task') return d.waits_on.some(function (w) { return w.task === sel.id && w.who === id; });
    if (kind === 'bot' && sel.kind === 'person') return d.waits_on.some(function (w) { return w.who === sel.id && d.tasks.some(function (t) { return t.id === w.task && t.owner === id; }); });
    return false;
  };
  var node = function (kind, id, label, ariaLabel) {
    var g = workSvg('g', {'class': 'h', tabindex: '0', role: 'button', 'aria-label': ariaLabel, 'aria-pressed': String(!!(sel && sel.kind === kind && sel.id === id))});
    var press = function () { st.sel = sel && sel.kind === kind && sel.id === id ? null : {kind: kind, id: id}; st.redraw(); };
    g.addEventListener('click', press);
    g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); press(); } });
    return g;
  };
  var y = 18;
  WORK_BOT_GROUPS.forEach(function (g) {
    var bs = d.bots.filter(function (b) { return b.state === g[0]; }); if (!bs.length) return;
    svg.appendChild(workSvg('text', {'class': 'hd', x: 10, y: y}, g[1] + ' · ' + bs.length)); y += 12;
    bs.forEach(function (b) {
      var flag = b.state === 'idle' && b.awaited > 0, hh = flag ? 46 : 32, dim = !keep.bots[b.handle] || !related('bot', b.handle);
      bp[b.handle] = {x: 230, y: y + 16};
      var n = node('bot', b.handle, '', '@' + b.handle + ', ' + b.state_words);
      if (dim) n.setAttribute('class', 'h dim');
      n.appendChild(workSvg('rect', {'class': 'n' + (sel && sel.kind === 'bot' && sel.id === b.handle ? ' on' : ''), x: 8, y: y, width: 222, height: hh, rx: 14}));
      n.appendChild(workSvg('circle', {cx: 24, cy: y + 16, r: 5, style: 'fill:' + (b.state === 'busy' ? 'var(--good)' : b.state === 'blocked' ? 'var(--warn)' : 'var(--dim)')}));
      n.appendChild(workSvg('text', {x: 38, y: y + 20}, workClip('@' + b.handle + ' · ' + b.state.replace('_', ' '), 26)));
      if (flag) n.appendChild(workSvg('text', {'class': 'fl', x: 38, y: y + 38}, workClip('idle, ' + workPlural(b.awaited, 'task waits', 'tasks wait') + ' on it', 28)));
      svg.appendChild(n); y += hh + 6;
    });
    y += 10;
  });
  var people = [];
  d.waits_on.forEach(function (w) { if (w.kind === 'human' && !bp[w.who] && people.indexOf(w.who) < 0) people.push(w.who); });
  if (people.length) {
    svg.appendChild(workSvg('text', {'class': 'hd', x: 10, y: y}, 'People · ' + people.length)); y += 12;
    people.forEach(function (p) {
      pp[p] = {x: 230, y: y + 16};
      var mine = d.waits_on.filter(function (w) { return w.who === p; }).length, you = p === st.me;
      var n = node('person', p, '', '@' + p + (you ? ', you' : ', a person') + ', ' + workPlural(mine, 'task waits', 'tasks wait') + ' on ' + (you ? 'you' : 'them')); if (!related('person', p)) n.setAttribute('class', 'h dim');
      n.appendChild(workSvg('rect', {'class': 'n' + (sel && sel.kind === 'person' && sel.id === p ? ' on' : ''), x: 8, y: y, width: 222, height: 32, rx: 14}));
      n.appendChild(workSvg('text', {x: 38, y: y + 20, style: 'fill:var(--human,var(--accent))'}, workClip('@' + p + (you ? ' · you · ' + mine : ' · a person'), 26)));
      svg.appendChild(n); y += 38;
    });
  }
  var left = y, ty = 18;
  WORK_TASK_GROUPS.forEach(function (g) {
    var ts = d.tasks.filter(function (t) { return t.state === g[0]; }); if (!ts.length) return;
    svg.appendChild(workSvg('text', {'class': 'hd', x: 560, y: ty}, g[1] + ' · ' + ts.length)); ty += 12;
    ts.forEach(function (t) { tp[t.id] = {x: 560, y: ty + 24}; ty += 64; }); ty += 14;
  });
  var edges = workSvg('g', {}), marks = [];
  svg.insertBefore(edges, svg.firstChild);
  var line = function (dd, a, extra, dim) { var p = workSvg('path', Object.assign({d: dd, fill: 'none'}, a)); if (dim) p.setAttribute('class', 'dim'); edges.appendChild(p); return p; };
  d.tasks.forEach(function (t) {
    var p = tp[t.id], dim = !keep.tasks[t.id] || !related('task', t.id);
    if (t.owner && bp[t.owner]) { var a = bp[t.owner]; line('M' + a.x + ',' + a.y + ' C' + (a.x + 150) + ',' + a.y + ' ' + (p.x - 150) + ',' + p.y + ' ' + (p.x - 2) + ',' + p.y, {stroke: 'var(--ink)', 'stroke-width': 3}, 0, dim); }
    if (t.opened_from && tp[t.opened_from]) { var q = tp[t.opened_from]; line('M' + (p.x + 330) + ',' + (p.y + 6) + ' C' + (p.x + 420) + ',' + (p.y + 6) + ' ' + (q.x + 420) + ',' + (q.y - 6) + ' ' + (q.x + 332) + ',' + (q.y - 6), {stroke: 'var(--dim)', 'stroke-width': 2, 'stroke-dasharray': '2 4'}, 0, dim); }
  });
  d.waits_on.forEach(function (w) {
    var p = tp[w.task], a = bp[w.who] || pp[w.who]; if (!p || !a) return;
    var dim = !keep.tasks[w.task] || !related('task', w.task);
    var x0 = p.x - 2, y0 = p.y + 12, x1 = p.x - 170, y1 = p.y + 40, x2 = a.x + 190, y2 = a.y + 24, x3 = a.x + 4, y3 = a.y + 4;
    line('M' + x0 + ',' + y0 + ' C' + x1 + ',' + y1 + ' ' + x2 + ',' + y2 + ' ' + x3 + ',' + y3,
      {stroke: 'var(--warn)', 'stroke-width': w.stuck ? 4 : 1.8, 'stroke-dasharray': w.stuck ? 'none' : '7 5', 'marker-end': 'url(#workar)'}, 0, dim);
    marks.push({x: (x0 + 3 * x1 + 3 * x2 + x3) / 8, y: (y0 + 3 * y1 + 3 * y2 + y3) / 8, text: (w.stuck ? 'stuck, waits ' : 'waits ') + workAgo(d, w.since, true), dim: dim});
  });
  marks.forEach(function (m) {   // the time on an arrow, on its own ground so it does not sit on a line
    var wd = m.text.length * 6.8 + 10, g = workSvg('g', {'class': m.dim ? 'dim' : null});
    g.appendChild(workSvg('rect', {'class': 'n', x: m.x - wd / 2, y: m.y - 10, width: wd, height: 18, rx: 6}));
    g.appendChild(workSvg('text', {x: m.x - wd / 2 + 5, y: m.y + 3, 'class': 'fl'}, m.text)); edges.appendChild(g);
  });
  if (st.replied) d.relations.forEach(function (r) {
    var p = tp[r.task], a = bp[r.bot]; if (r.relation !== 'answered' || !p || !a) return;
    line('M' + a.x + ',' + a.y + ' C' + (a.x + 160) + ',' + a.y + ' ' + (p.x - 160) + ',' + (p.y - 8) + ' ' + (p.x - 2) + ',' + (p.y - 8), {stroke: 'var(--good)', 'stroke-width': 1.5}, 0, !keep.tasks[r.task]);
  });
  d.tasks.forEach(function (t) {
    var p = tp[t.id], dim = !keep.tasks[t.id] || !related('task', t.id);
    var n = node('task', t.id, '', t.title + ', ' + t.state_words); if (dim) n.setAttribute('class', 'h dim');
    n.appendChild(workSvg('rect', {'class': 'n' + (sel && sel.kind === 'task' && sel.id === t.id ? ' on' : ''), x: p.x, y: p.y - 18, width: 330, height: 52, rx: 8,
      style: t.state === 'blocked' ? 'stroke:var(--warn);stroke-width:2' : t.state === 'queued' ? 'stroke-dasharray:5 4' : null}));
    n.appendChild(workSvg('text', {x: p.x + 10, y: p.y, style: 'font-weight:600'}, workClip(t.title, 38)));
    n.appendChild(workSvg('text', {x: p.x + 10, y: p.y + 18, style: 'fill:var(--dim)'}, workClip((t.owner ? '@' + t.owner : 'nobody') + ' · ' + t.state + (t.stuck ? ' · stuck' : ''), 44)));
    svg.appendChild(n);
  });
  var defs = workSvg('defs', {}), mk = workSvg('marker', {id: 'workar', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 8, markerHeight: 8, orient: 'auto'});
  mk.appendChild(workSvg('path', {d: 'M0,0 L10,5 L0,10 z', fill: 'var(--warn)'})); defs.appendChild(mk); svg.appendChild(defs);
  svg.setAttribute('viewBox', '0 0 ' + W + ' ' + Math.max(left, ty, 60));
  return svg;
}
function workLegend(st) {
  var li = function (style, text) { return h('span', null, h('i', {style: 'border-top:' + style}), text); };
  return h('div', {'class': 'legend'}, li('3px solid var(--ink)', 'owns'), li('2px dashed var(--warn)', 'waits on'), li('4px solid var(--warn)', 'stuck: waiting over a day'),
    li('2px dotted var(--dim)', 'opened from'), st.replied ? li('2px solid var(--good)', 'replied') : null);
}
function workHow() {
  return h('details', {'class': 'how'}, h('summary', {text: 'How to read this'}), h('p', {text: 'Asked means a bot was mentioned in the task’s thread and has not posted since. The board cannot tell a request from a note, so this is a guess. Replied means the bot posted in the thread after it was mentioned. It does not say what the bot wrote. After three days a silent mention becomes plain mentioned and the wait ends. A wait on a person is exact: it is a question that needs them. The board does not know that one task waits on another, so the dotted line means only that one task was opened from the other.'}));
}
function workDraw(d, st, body, me, w) {
  body.textContent = '';
  var cap = d.capped;
  body.appendChild(h('p', {'class': 'sum', role: 'status', text: workSummary(d)}));
  var card = workNeedsCard(d, me, w); if (card) body.appendChild(card);
  var b = d.counts.bots, t = d.counts.tasks;
  body.appendChild(h('div', {'class': 'counts'},
    h('div', {'class': 'cg'}, h('h3', {text: 'Bots'}), h('div', {'class': 'row'}, WORK_BOT_GROUPS.map(function (g) { return workCountButton(g[1].toLowerCase(), b[g[0]], 'b:' + g[0], st, g[0] === 'blocked'); }))),
    h('div', {'class': 'cg'}, h('h3', {text: 'Tasks'}), h('div', {'class': 'row'}, [
      workCountButton('waiting on you', t.waiting_on_you, 't:waiting_on_you', st, true), workCountButton('blocked on a bot', t.blocked_on_a_bot, 't:blocked_on_a_bot', st, true),
      workCountButton('active', t.active, 't:active', st), workCountButton('queued', t.queued, 't:queued', st)]))));
  var cb = h('input', {type: 'checkbox', id: 'workreplied'}); cb.checked = !!st.replied;
  cb.addEventListener('change', function () { st.replied = cb.checked; st.redraw(); });
  var clear = h('button', {type: 'button', 'class': 'cnt', text: 'Clear'}); clear.addEventListener('click', function () { st.filt = null; st.sel = null; st.redraw(); });
  body.appendChild(h('div', {'class': 'tools'}, h('label', {'class': 'tg'}, cb, ' Show who has replied'), st.filt || st.sel ? clear : null));
  body.appendChild(workLegend(st)); body.appendChild(workHow());
  if (!d.tasks.length) body.appendChild(h('p', {'class': 'sub', text: 'No bot is working on a task.'}));
  body.appendChild(workNetwork(d, st));
  var why = workWhy(d, st.sel ? Object.assign({me: st.sel.kind === 'person' && st.sel.id === me}, st.sel) : null);
  if (why) body.appendChild(h('div', {'class': 'detail', role: 'status'}, why, workWhyTasks(d, st.sel).map(function (t) { return h('div', null, h('a', {'class': 'wbtn', href: '/t/' + encodeURIComponent(t.id), text: 'Open the thread: ' + workClip(t.title, 40)})); })));
  body.appendChild(workList(d));
  if (cap.total_open > cap.shown) {
    var more = h('button', {type: 'button', 'class': 'cnt', text: 'Show all'}); more.addEventListener('click', function () { st.all = true; st.load(); });
    body.appendChild(h('p', {'class': 'sub'}, 'Showing the ' + cap.shown + ' newest open tasks. ' + (cap.total_open - cap.shown) + ' more are open. ', more));
  }
  if (cap.older) body.appendChild(h('p', {'class': 'sub', text: workPlural(cap.older, 'older open thread is', 'older open threads are') + ' not shown (no message in 30 days).'}));
  if (cap.hidden) body.appendChild(h('p', {'class': 'sub', text: workPlural(cap.hidden, 'hidden thread is', 'hidden threads are') + ' not shown.'}));
}
function workView(w) {
  var sec = h('section', {'class': 'work'}), body = h('div', {'aria-live': 'polite'});
  sec.appendChild(h('h2', {text: 'Work'})); sec.appendChild(h('p', {'class': 'sub', text: 'Open tasks of this workspace only. It refreshes while this tab is open.'}));
  sec.appendChild(body); root.appendChild(sec);
  var st = {filt: null, sel: null, replied: false, all: false, data: null, me: '', redraw: function () { if (st.data) workDraw(st.data, st, body, st.me, w); }};
  var timer = null;
  // One timer: it stops when the tab's section has left the page, and waits while the page is hidden.
  st.tick = function () { if (!sec.isConnected) return; if (document.hidden) { timer = setTimeout(st.tick, WORK_REFRESH_MS); return; } st.load(); };
  st.load = function () {
    clearTimeout(timer);
    var url = '/api/work?workspace=' + encodeURIComponent(w.slug) + (st.all ? '&all=1' : '');
    api('GET', url).then(function (d) { st.data = d; st.redraw(); }).catch(function (e) {
      if (st.data) return;      // a failed refresh leaves what is on the page
      body.textContent = '';
      var retry = h('button', {type: 'button', 'class': 'quiet', text: 'Retry'}); retry.addEventListener('click', st.load);
      body.appendChild(h('p', {'class': 'msg-err', role: 'alert'}, e.message + ' ', retry));
    }).then(function () {
      timer = setTimeout(st.tick, WORK_REFRESH_MS);
    });
  };
  (ME ? api('GET', '/api/me').then(function (m) { st.me = (m.agent && m.agent.handle) || ''; }, function () {}) : Promise.resolve()).then(st.load);
}
"""
