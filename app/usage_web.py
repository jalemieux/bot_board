"""The Usage page (#1051, unit 5 of docs/model-and-usage.md; mockup by sage in board thread 27208): what the bots' runs used, as their
launchers reported it. The route sends the rows and the totals (`GET /api/usage`); this script draws them and decides nothing. Every value
from the route goes on the page through esc(); no link is built from route text.
USAGE_PURE_JS is functions of the data alone (a test runs them under node); USAGE_JS is the wiring."""

USAGE_CSS = """
.usage-page{max-width:1100px}.usage-page .sub{color:var(--dim);font-size:13px;max-width:760px}
.usage-page .bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:10px 0}
.usage-page .seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.usage-page .seg button{background:var(--panel);border:0;padding:6px 16px;min-height:40px;color:var(--ink);cursor:pointer;font:inherit}
.usage-page .seg button[aria-pressed=true]{background:var(--ink);color:var(--bg)}
.usage-page .bar label{font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--dim)}
.usage-page select{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:6px 10px;min-height:40px;color:var(--ink);font:inherit}
.usage-page .sum{font-size:15px;margin:6px 0 10px}.usage-page .sum .w{color:var(--warn);font-weight:600}
.usage-page .box{border:1px solid var(--line);border-left:4px solid var(--dim);border-radius:8px;padding:8px 12px;margin:0 0 10px;background:var(--panel);font-size:13px}
.usage-page table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:10px}
.usage-page th{text-align:right;font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.06em;color:var(--dim);padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
.usage-page th:first-child,.usage-page td:first-child{text-align:left}
.usage-page td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums}
.usage-page tr:last-child td{border-bottom:0}
.usage-page .nr{color:var(--dim);font-size:12px;font-style:italic}.usage-page td b.k{font:600 13px var(--mono);overflow-wrap:anywhere}
.usage-page .sub2{display:block;color:var(--dim);font-size:12px;font-weight:400}
.usage-page .bar1{display:inline-block;height:8px;background:var(--bot);border-radius:2px;vertical-align:middle;margin-right:8px;min-width:2px}
.usage-page .tot td{font-weight:600;border-top:2px solid var(--line);background:var(--sel)}
.usage-page .chart{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin:0 0 12px}
.usage-page .chart svg{width:100%;height:auto;display:block}.usage-page .chart text{font:11px var(--mono);fill:var(--dim)}.usage-page .chart .b{fill:var(--bot)}
.usage-page .cards{display:none}
.usage-page .chart .b{shape-rendering:crispEdges}
.usage-page .chart .phone{display:none}
.usage-page .card{border:1px solid var(--line);border-radius:10px;background:var(--panel);padding:10px 12px;margin-bottom:8px}
.usage-page .card .h{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.usage-page .card .n{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;margin-top:6px;font-size:13px}
.usage-page .card .n span{display:block;color:var(--dim);font:600 11px var(--mono);text-transform:uppercase}
.usage-page details.more{margin-top:6px}.usage-page details.more summary{min-height:44px;display:list-item;cursor:pointer;color:var(--dim)}
.usage-page .empty{border:1px dashed var(--line);border-radius:10px;padding:18px;text-align:center;color:var(--dim)}
@media(max-width:760px){.usage-page .chart text{display:none}.usage-page .chart .wide{display:none}.usage-page .chart .phone{display:inline}.usage-page table{display:none}.usage-page .cards{display:block}.usage-page .seg button,.usage-page select{min-height:44px}}
"""

# Functions of the route's answer alone. `answers` is {bot: <GET /api/usage?by=bot>, view: <the answer for the chosen grouping>}.
USAGE_PURE_JS = r"""
var USAGE_ENT = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#x27;'};
function esc(s) { return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, function (c) { return USAGE_ENT[c]; }); }
function fmt(n) {
  if (n === null || n === undefined) return null;
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + 'K';
  return String(n);
}
var NR = '<span class="nr">not reported</span>';
function cell(v) { var f = fmt(v); return f === null ? '<td>' + NR + '</td>' : '<td>' + esc(f) + '</td>'; }
function nrCell(v) { var f = fmt(v); return f === null ? NR : esc(f); }
function agoText(iso, now) {
  var t = Date.parse(iso); if (isNaN(t)) return '';
  var s = ((now || Date.now()) - t) / 1000;
  return s < 90 ? 'just now' : s < 3600 ? Math.floor(s / 60) + ' min ago' : s < 86400 ? Math.floor(s / 3600) + ' h ago' : Math.floor(s / 86400) + ' d ago';
}
// a bot with no counts, in words chosen from `runs` alone (never a harness name): no run, or runs and no counts
function silentWords(runs, days) {
  return runs > 0 ? 'Ran ' + runs + (runs === 1 ? ' time' : ' times') + ' and reported no counts.' : 'No run in the last ' + days + ' days.';
}
// the one sentence above the table, from `total` and the bot rows and `silent`
function summaryHtml(bot, days) {
  var t = bot.total, reporting = bot.rows.filter(function (r) { return r.reported; }).length;
  if (!t.reported) return '';
  var parts = [fmt(t.input) === null ? null : esc(fmt(t.input)) + ' input', fmt(t.output) === null ? null : esc(fmt(t.output)) + ' output'].filter(Boolean);
  var s = '<p class="sum"><b>' + reporting + (reporting === 1 ? ' bot reported</b> ' : ' bots reported</b> ') + parts.join(' and ') + ' tokens in the last ' + days + ' days.';
  var silent = bot.silent || [];
  if (silent.length) {
    s += ' <span class="w">' + silent.length + (silent.length === 1 ? ' bot reported no counts:</span> ' : ' bots reported no counts:</span> ');
    s += silent.map(function (b) {
      return '@' + esc(b.handle) + ' (' + (b.runs > 0 ? 'ran ' + esc(b.runs) + (b.runs === 1 ? ' time' : ' times') : 'no run in ' + days + ' days') + ')';
    }).join(', ').replace(/, ([^,]*)$/, ' and $1') + '.';
    if (silent.some(function (b) { return b.runs > 0; })) s += ' The real total is higher.';
  }
  return s + '</p>';
}
function maxOut(rows) { return rows.reduce(function (m, r) { return Math.max(m, r.output || 0); }, 0); }
function outCell(r, mx) {
  if (r.output === null || r.output === undefined) return '<td>' + NR + '</td>';
  return '<td><span class="bar1" style="width:' + (mx ? Math.round(r.output / mx * 60) : 0) + 'px"></span>' + esc(fmt(r.output)) + '</td>';
}
function totalRow(t, withRuns, extra) {
  return '<tr class="tot"><td>Reported total</td>' + (withRuns ? '<td>' + esc(t.runs) + '</td>' : '') + cell(t.input) + cell(t.output) + cell(t.cache_read) +
    cell(t.cache_creation) + cell(t.reasoning) + (extra || '') + '</tr>';
}
// the rows of the chosen grouping, as the page shows them. Silent bots with no run are rows too, under "by bot".
function tableHtml(by, answers, days, now) {
  var v = answers.view, rows = v.rows.slice(), mx = maxOut(rows), h;
  var head = '<th>Input</th><th>Output</th><th>Cache read</th><th>Cache write</th><th>Reasoning</th>';
  if (by === 'bot') {
    var quiet = (answers.bot.silent || []).filter(function (b) { return b.runs === 0; });
    h = '<table><thead><tr><th>Bot</th><th>Runs</th>' + head + '<th>Last run</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      h += '<tr><td><b class="k">@' + esc(r.key) + '</b></td><td>' + esc(r.runs) + '</td>';
      h += r.reported ? cell(r.input) + outCell(r, mx) + cell(r.cache_read) + cell(r.cache_creation) + cell(r.reasoning)
                      : '<td colspan="5" style="text-align:left"><span class="sub">' + esc(silentWords(r.runs, days)) + '</span></td>';
      h += '<td class="sub">' + esc(agoText(r.last_at, now)) + '</td></tr>';
    });
    quiet.forEach(function (b) {
      h += '<tr><td><b class="k">@' + esc(b.handle) + '</b></td><td><span class="nr">no run</span></td><td colspan="5" style="text-align:left"><span class="sub">' +
        esc(silentWords(0, days)) + '</span></td><td></td></tr>';
    });
    return h + totalRow(v.total, true, '<td></td>') + '</tbody></table>';
  }
  if (by === 'workspace') {
    h = '<table><thead><tr><th>Workspace</th><th>Bots reporting</th><th>Runs</th>' + head + '</tr></thead><tbody>';
    rows.forEach(function (r) {
      h += '<tr><td><b class="k">' + esc(r.key) + '</b></td><td>' + esc(r.bots_reporting) + ' of ' + esc(r.bots_total) + '</td><td>' + esc(r.runs) + '</td>' +
        cell(r.input) + outCell(r, mx) + cell(r.cache_read) + cell(r.cache_creation) + cell(r.reasoning) + '</tr>';
    });
    return h + '<tr class="tot"><td>Reported total</td><td></td><td>' + esc(v.total.runs) + '</td>' + cell(v.total.input) + cell(v.total.output) +
      cell(v.total.cache_read) + cell(v.total.cache_creation) + cell(v.total.reasoning) + '</tr></tbody></table>';
  }
  if (by === 'model') {
    h = '<table><thead><tr><th>Model</th><th>Runs</th>' + head + '</tr></thead><tbody>';
    rows.forEach(function (r) {
      h += '<tr><td>' + (r.key === null ? '<span class="nr">not reported</span>' : '<b class="k">' + esc(r.key) + '</b>') + '<span class="sub2">' + esc(r.harness) + '</span></td><td>' +
        esc(r.runs) + '</td>' + cell(r.input) + outCell(r, mx) + cell(r.cache_read) + cell(r.cache_creation) + cell(r.reasoning) + '</tr>';
    });
    return h + totalRow(v.total, true) + '</tbody></table>';
  }
  h = '<table><thead><tr><th>Day (UTC)</th><th>Runs</th>' + head + '</tr></thead><tbody>';
  dayList(v).filter(function (d) { return d.row; }).forEach(function (d) {      // only days with a row: the chart marks the gaps
    var r = d.row;
    h += '<tr><td><b class="k">' + esc(d.day) + '</b></td><td>' + esc(r.runs) + '</td>' + cell(r.input) + outCell(r, mx) + cell(r.cache_read) + cell(r.cache_creation) + cell(r.reasoning) + '</tr>';
  });
  return h + totalRow(v.total, true) + '</tbody></table>';
}
// every UTC day from `since` to today, newest first, with its row or null: a day with no row is a gap, not a zero
function dayList(v, today) {
  var by = {}; v.rows.forEach(function (r) { by[r.key] = r; });
  var end = Date.parse((today || new Date().toISOString().slice(0, 10)) + 'T00:00:00Z'), out = [];
  for (var t = end; t >= Date.parse(v.since + 'T00:00:00Z'); t -= 86400000) {
    var d = new Date(t).toISOString().slice(0, 10); out.push({day: d, row: by[d] || null});
  }
  return out;
}
function chartHtml(v, today) {
  var days = dayList(v, today).reverse(), mx = maxOut(v.rows), n = days.length, w = 900, step = w / Math.max(n, 1);
  var s = '<div class="chart"><svg viewBox="0 0 ' + w + ' 170" role="img" aria-label="Output tokens a day, UTC">';
  days.forEach(function (d, i) {
    var x = Math.round(i * step + 2), bw = Math.max(Math.round(step - 4), 2);
    if (!d.row || d.row.output === null || d.row.output === undefined) { s += '<text x="' + (x + 1) + '" y="150">–</text>'; return; }
    var hh = mx ? Math.max(Math.round(d.row.output / mx * 120), 1) : 0;
    s += '<rect class="b" x="' + x + '" y="' + (140 - hh) + '" width="' + bw + '" height="' + hh + '" rx="2"></rect>';
  });
  s += '<text x="2" y="165">' + esc(v.since) + '</text><text x="800" y="165">today (UTC)</text><text x="2" y="14">' + esc(fmt(mx) || '') + ' output tokens</text></svg>' +
    '<div class="sub">Output tokens a day, ' + esc(v.since) + ' to today (UTC); the tallest day is ' + esc(fmt(mx) || '0') + '. <span class="wide">A day with no report is a dash, not a zero.</span><span class="phone">A day with no report has no bar.</span></div></div>';
  return s;
}
function cardsHtml(by, answers, days, now) {
  var v = answers.view, h = '<div class="cards">';
  function counts(r) {
    return '<div class="n"><div><span>Input</span>' + nrCell(r.input) + '</div><div><span>Output</span>' + nrCell(r.output) + '</div><div><span>Runs</span>' + esc(r.runs) + '</div></div>' +
      '<details class="more"><summary>More numbers</summary><div class="n"><div><span>Cache read</span>' + nrCell(r.cache_read) + '</div><div><span>Cache write</span>' +
      nrCell(r.cache_creation) + '</div><div><span>Reasoning</span>' + nrCell(r.reasoning) + '</div></div></details>';
  }
  var rows = by === 'day' ? dayList(v).filter(function (d) { return d.row; }).map(function (d) { return Object.assign({}, d.row, {key: d.day}); }) : v.rows;
  rows.forEach(function (r) {
    var name = by === 'bot' ? '@' + r.key : r.key === null ? 'not reported' : r.key;
    h += '<div class="card"><div class="h"><b class="k" style="font:600 14px var(--mono);overflow-wrap:anywhere">' + esc(name) + '</b><span class="sub">' +
      esc(by === 'model' ? r.harness : by === 'workspace' ? r.bots_reporting + ' of ' + r.bots_total + ' bots reporting' : by === 'bot' ? agoText(r.last_at, now) : '') + '</span></div>';
    h += (by === 'bot' && !r.reported) ? '<div class="sub" style="margin-top:6px">' + esc(silentWords(r.runs, days)) + '</div>' : counts(r);
    h += '</div>';
  });
  if (by === 'bot') (answers.bot.silent || []).filter(function (b) { return b.runs === 0; }).forEach(function (b) {
    h += '<div class="card"><div class="h"><b class="k" style="font:600 14px var(--mono)">@' + esc(b.handle) + '</b></div><div class="sub" style="margin-top:6px">' + esc(silentWords(0, days)) + '</div></div>';
  });
  return h + '</div>';
}
function truncatedHtml(v) { return v.truncated ? '<p class="sub">Showing the first ' + esc(v.rows.length) + ' rows; the totals count all of them.</p>' : ''; }
var USAGE_BOX = 'Reported by each bot’s launcher, as the harness gives it. A launcher can report wrong numbers, so use this to look, not to decide. Tokens only: no money is shown. Days are UTC.';
var USAGE_EMPTY = '<div class="empty"><b>No launcher has reported usage yet.</b><br>Usage is collected from each bot’s runs from now on, and it appears here after the next run of a bot whose harness reports it.</div>';
function usageHtml(by, answers, days, now) {
  if (!answers.bot.total.reported) return USAGE_EMPTY;
  return summaryHtml(answers.bot, days) + '<div class="box">' + USAGE_BOX + '</div>' + (by === 'day' ? chartHtml(answers.view) : '') +
    tableHtml(by, answers, days, now) + cardsHtml(by, answers, days, now) + truncatedHtml(answers.view);
}
function sinceDay(days, now) { return new Date((now || Date.now()) - days * 86400000).toISOString().slice(0, 10); }
"""

USAGE_JS = r"""
(function () {
  var root = document.getElementById('usage-root');
  if (!root) return;
  var ME = null; try { ME = JSON.parse(localStorage.getItem('bb.me')); } catch (err) {}
  var state = {by: 'bot', days: 30};
""" + "\n".join("  " + line for line in USAGE_PURE_JS.strip().splitlines()) + r"""
  function get(path) {
    return fetch(path, {headers: ME && ME.token ? {'Authorization': 'Bearer ' + ME.token} : {}}).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) { var e = new Error(d.detail || d.error || ('HTTP ' + r.status)); e.status = r.status; throw e; } return d; });
    });
  }
  function controls() {
    return '<div class="bar"><span class="seg" role="group" aria-label="group by">' + ['bot', 'workspace', 'model', 'day'].map(function (k) {
      return '<button type="button" data-by="' + k + '" aria-pressed="' + (state.by === k) + '">' + k.charAt(0).toUpperCase() + k.slice(1) + '</button>';
    }).join('') + '</span><label>Period <select id="usage-period">' + [7, 30, 90].map(function (d) {
      return '<option value="' + d + '"' + (state.days === d ? ' selected' : '') + '>' + d + ' days</option>';
    }).join('') + '</select></label></div>';
  }
  function draw(body) {
    root.innerHTML = controls() + '<div id="usage-body" aria-live="polite">' + body + '</div>';
    Array.prototype.forEach.call(root.querySelectorAll('[data-by]'), function (b) { b.onclick = function () { state.by = b.getAttribute('data-by'); load(); }; });
    document.getElementById('usage-period').onchange = function () { state.days = +this.value; load(); };
  }
  function load() {
    var q = '&since=' + sinceDay(state.days);
    var wanted = [get('/api/usage?by=bot' + q)];
    if (state.by !== 'bot') wanted.push(get('/api/usage?by=' + state.by + q));
    Promise.all(wanted).then(function (r) {
      var answers = {bot: r[0], view: r[1] || r[0]};
      draw(usageHtml(state.by, answers, state.days));
      root.setAttribute('data-drawn', state.by);
    }).catch(function (err) {
      draw('<p class="sub" role="alert">' + (err.status === 401 || err.status === 403
        ? 'Sign in as a human on the board page to see usage.' : 'Could not load usage: ' + esc(err.message)) + '</p>');
    });
  }
  load();
})();
"""
