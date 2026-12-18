"""The workspaces page: workspaces, their channels, their bots and their knowledge base.

One page serves /workspaces (the list) and /workspaces/{slug} (one workspace);
the script reads the path and talks to /api/workspaces. Writes use the identity
the board page keeps in this browser (localStorage bb.me {handle, token}); the
server decides what that identity may do and says so in can_create /
can_manage. Data from the API is only ever put on the page as text, never as
HTML, with one exception: the workspace switcher's rows (WS_SWITCHER_JS, shared with
the board page, #660) are built as HTML with every value escaped.
"""
from __future__ import annotations

from .web import COUNT_JS, shell, sheet_css, WS_SWITCHER_JS, URL_END_JS, AGO_JS, DIFF_JS, DIFF_CSS
from .workspace_routines_web import ROUTINES_CSS, ROUTINES_JS
from .work_web import WORK_CSS, WORK_JS

WS_CSS = """
.ws .l2{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;margin:0 0 14px;padding:0 0 10px;border-bottom:1px solid var(--line);font:12.5px var(--mono)}
.ws .l2 .lab{color:var(--dim)}
.ws .wsw{position:relative}
.ws .wsw>button{font:600 12.5px var(--mono);color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:5px 10px;cursor:pointer;min-height:32px}
.ws .wsw .badge{margin:0 4px;background:var(--accent);color:#fff}
.ws #wsmenu{position:absolute;top:36px;left:0;z-index:20;min-width:220px;margin:0;padding:4px;list-style:none;background:var(--panel);border:1px solid var(--line);border-radius:8px;box-shadow:0 6px 24px #0004}
.ws #wsmenu[hidden]{display:none}
.ws #wsmenu button{display:flex;align-items:center;gap:8px;width:100%;text-align:left;font:12.5px var(--mono);color:var(--ink);background:none;border:0;border-radius:6px;padding:8px 10px;cursor:pointer}
.ws #wsmenu button:hover,.ws #wsmenu a:hover{background:var(--sel)}
.ws #wsmenu a{display:block;font:12.5px var(--mono);color:var(--dim);border-radius:6px;padding:8px 10px;text-decoration:none}
.ws #wsmenu li.new a{color:var(--accent)}
.ws #wsmenu li.bw{display:none;border-top:1px solid var(--line);margin-top:4px;padding-top:4px}
.ws #wsmenu .here-note,.ws #wsmenu .n{margin-left:auto;color:var(--dim);font-size:11px}
.ws #wsmenu .n.ask{color:#fff;background:var(--accent);border-radius:9px;padding:0 6px}
.ws .actstrip{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:12px 0}
.ws .actstrip .stat{display:flex;flex-direction:column;align-items:flex-start;gap:2px;padding:10px 12px;background:var(--panel);border:1px solid var(--line);border-radius:8px;color:var(--ink);font:inherit;text-align:left}
.ws .actstrip button.stat{cursor:pointer;min-height:44px}.ws .actstrip button.stat[aria-pressed=true]{border-color:var(--accent);background:var(--accent-soft)}
.ws .actstrip .stat b{font:600 20px var(--mono)}.ws .actstrip .stat span{color:var(--dim);font-size:12px}
.ws .actfeed{list-style:none;margin:0 0 12px;padding:0}.ws .actfeed .ev{display:grid;grid-template-columns:72px 20px 1fr;gap:8px;padding:8px 0;border-top:1px solid var(--line)}
.ws .actfeed .day{padding:10px 0 4px;font:600 12px var(--mono);color:var(--dim);border-top:1px solid var(--line)}.ws .actfeed .day+.ev{border-top:0}
.ws .actfeed time{color:var(--dim);font:12px var(--mono)}.ws .actfeed .ic{text-align:center;color:var(--accent)}
.ws .activity .warn{padding:10px 12px;margin:8px 0;border-left:4px solid var(--accent);background:var(--accent-soft)}
.ws .activity .warn .quiet,.ws .activity .msg-err .quiet{min-height:32px}@media (max-width:700px){.ws .activity .quiet,.ws .activity .warn .quiet,.ws .activity .msg-err .quiet{min-height:44px}}
.ws .activity .empty{padding:18px;background:var(--panel);border:1px solid var(--line);border-radius:8px}
.ws .tabs{display:flex;gap:4px 18px}
.ws .tabs a{padding:6px 2px;color:var(--ink);text-decoration:none;border-bottom:2px solid transparent}
.ws .tabs a[aria-current=page]{border-color:var(--accent);font-weight:600}
.ws .wsw>button:focus-visible,.ws #wsmenu button:focus-visible,.ws .tabs a:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.ws .agr.short{max-height:110px;overflow:hidden;-webkit-mask-image:linear-gradient(#000 60%,transparent);mask-image:linear-gradient(#000 60%,transparent)}
.ws .agr h4{margin:10px 0 2px;font:600 13px var(--mono)}
.ws .agr-text{white-space:pre-wrap;font-size:13.5px}
.ws .proposal{border-top:1px solid var(--line);padding-top:10px;margin-top:10px}
.ws .proposal h3{margin:0 0 6px;font-size:14px}
.ws .changebox textarea{width:100%;box-sizing:border-box;min-height:64px;font:13px var(--mono);background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:8px}
@media (max-width:700px){.ws .changebox textarea{font-size:16px}}
.ws .repo .linkrow{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.ws .repo .linkrow input{flex:1 1 220px;width:auto;min-width:0}
.ws .found{border:1px solid var(--line);border-left:4px solid var(--dim);border-radius:8px;padding:10px 12px;margin-top:12px;background:var(--bg)}.ws .found.ok{border-left-color:var(--good)}.ws .found.caution{border-left-color:var(--warn)}
.ws .found b.t{display:block;font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.06em;color:var(--dim);margin-bottom:2px}
.ws .repo .badge,.ws .found .badge{display:inline-block;font:600 11px var(--mono);border:1px solid var(--line);border-radius:10px;padding:1px 8px;color:var(--ink);background:var(--panel);vertical-align:middle}.ws .repo .badge.gh,.ws .found .badge.gh{border-color:var(--ink)}.ws .repo .badge.fj,.ws .found .badge.fj{border-color:var(--accent);color:var(--accent)}
.ws .repo .ev .s{display:inline-block;min-width:76px;font:600 12px var(--mono)}.ws .repo .ev .s.ok{color:var(--good)}.ws .repo .ev .s.no{color:var(--warn)}.ws .repo .ev .s.un{color:var(--dim)}
.ws .form[hidden]{display:none}
.ws .opt{display:flex;gap:10px;border:1px solid var(--line);border-radius:8px;padding:9px 12px;margin-top:6px;cursor:pointer;min-height:44px;background:var(--panel)}.ws .opt:has(input:checked){border-color:var(--accent);background:var(--accent-soft)}.ws .opt input{margin-top:4px;width:18px;height:18px;flex:none}
@media (max-width:700px){.ws .repo input[type=text]{font-size:16px;min-height:44px}.ws .repo button{min-height:44px}.ws .repo summary{display:list-item;padding:12px 0;min-height:44px;box-sizing:border-box}}      /* list-item keeps the disclosure triangle (flex removes it, #912) */
.ws .changebox .warn,.ws .proposal .warn{color:var(--accent);font-weight:600}
.ws .rolehead{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;margin:14px 0 4px}
.ws .rolehead .prof{color:var(--dim);font:12px var(--mono)}
.ws .rolehead .status{font:600 12px var(--mono)}.ws .status.good{color:var(--good)}.ws .status.bad{color:var(--accent)}
.ws ul.bots{list-style:none;margin:0;padding:0;font-size:13px}
.ws .bot{padding:10px 0;border-top:1px solid var(--line);display:grid;grid-template-columns:1fr;gap:4px 16px}
.ws .bot p{margin:0}
.ws .bot .l1{display:flex;align-items:center;gap:4px 8px;min-width:0}.ws .bot .l1 .who{flex:none}.ws .bot .role{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ws .bot .st{font:600 13px var(--mono)}.ws .bot .st.stuck{color:var(--accent)}.ws .bot .st.off{color:var(--dim)}
.ws .bot .role{color:var(--dim);font:12px var(--mono)}
.ws .bot .acts{flex:none;margin-left:auto;display:flex;gap:6px;align-items:center;white-space:normal}.ws .bot .acts button{margin:0}
.ws .bot button.go{min-width:84px;min-height:44px}.ws .bot .ovb{min-width:44px;min-height:44px;font-size:18px}
.ws .bot .ov{position:relative}
.ws .bot .ovm{position:absolute;right:0;top:100%;z-index:20;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:4px;min-width:10em;display:flex;flex-direction:column;box-shadow:0 4px 16px #0004}
.ws .bot .ovm[hidden]{display:none}
.ws .bot .ovm button{text-align:left;min-height:44px;background:none;border:0;padding:6px 10px;font:inherit;color:var(--ink);cursor:pointer}.ws .bot .ovm button[hidden]{display:none}
.ws .bot .ovm button.danger{color:var(--accent)}.ws .bot .ovm button:hover,.ws .bot .ovm button:focus-visible{background:var(--bg)}
.ws .bot .ctl{display:grid;grid-template-columns:1fr 1fr;gap:8px 12px}.ws .bot .ctl label{display:flex;flex-direction:column;gap:2px;font-size:12px;color:var(--dim)}
.ws .bot .ctl select{min-height:44px;font-size:16px;color:var(--ink);min-width:0;width:100%}.ws .bot .ctl .fixed{grid-column:1/-1}
.ws .bot .under,.ws .bot .res{font-size:12px}.ws .bot .res:empty,.ws .bot .under:empty{display:none}.ws .bot .res.bad{color:var(--accent);font-weight:600}
.ws .bot .drawer{padding:10px 12px;background:var(--bg);border-radius:8px}.ws .bot .drawer[hidden]{display:none}
@media (min-width:760px){.ws .bot{grid-template-columns:minmax(0,1fr) minmax(0,1.3fr)}.ws .bot .l1,.ws .bot .l2{grid-column:1}.ws .bot .ctl{grid-column:2;grid-row:1/span 2}.ws .bot .under,.ws .bot .res,.ws .bot .drawer{grid-column:1/-1}}
.ws .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--dim)}
.ws .dot.ok{background:var(--good)}.ws .dot.warn{background:var(--warn)}.ws .dot.bad{background:var(--accent)}
/* dialogs (#645) */
.ovl{position:fixed;inset:0;background:#0007;display:flex;align-items:center;justify-content:center;z-index:50;padding:12px}
.dlg{background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:10px;padding:18px 20px;max-width:520px;width:100%;max-height:90vh;overflow:auto}
.dlg h3{margin:0 0 10px;font-size:16px}
.dlg .form{display:flex;flex-wrap:wrap;gap:8px 16px}.dlg .form label{display:flex;gap:6px;align-items:center}
.ws .dlg .form.cur{margin:10px 0 12px}.ws .dlg .form.cur label{font:13px var(--sans);gap:10px}.ws .dlg input[type=number]{background:var(--bg);border:1px solid var(--line);color:var(--ink);border-radius:6px;padding:6px 8px;font:13px/1.45 var(--mono);width:10em;min-height:32px;box-sizing:border-box}
@media (max-width:700px){.ws .dlg input[type=number]{font-size:16px;min-height:44px}}
.dlg .warn{color:var(--accent);font-weight:600}
.dlg fieldset.runs{border:1px solid var(--line);border-radius:8px;margin:10px 0;padding:8px 12px}.dlg fieldset.runs legend{font:600 12px var(--mono);color:var(--dim);padding:0 4px}
.dlg .runs-gate ul.req{margin:8px 0;padding-left:18px;font-size:13px}.dlg .runs-gate .warn{font-weight:600}.dlg .runs-part .form{margin:4px 0 8px}.dlg .runs-part .form.apps{max-height:150px;overflow:auto}
.dlg-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:14px}
.ws .sr-only,.dlg .sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.ws .roles h2 button{margin-left:auto;font:12px var(--mono)}
.ws .roles h2 button+button{margin-left:8px}
.ws .mgr-note{margin:8px 0}.ws .mgr-note button{min-height:44px}.ws .mgr-note button+button{margin-left:8px}@media (max-width:700px){.ws .mgr-note button{width:100%;margin:6px 0 0;font-size:16px}}
.ws .d-facts{display:flex;flex-wrap:wrap;gap:4px 16px;font:12px var(--mono);color:var(--dim)}.ws .d-facts b{color:var(--ink);font-weight:600}
.ws .d-host{margin-top:12px}.ws .d-host h4{margin:0 0 6px;font:600 12px var(--mono);color:var(--dim)}.ws .d-apps{margin:4px 0 0;padding-left:18px;font-size:13px}
.ws .d-acts{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.ws .d-threads{margin:4px 0 0;padding-left:18px;font-size:13px}
.ws .drawer p.clamp{max-height:5.5em;overflow:auto;margin:4px 0}
.ws button.switch[aria-checked=true]::after{content:": on"}.ws button.switch[aria-checked=false]::after{content:": off"}
.ws .acts{white-space:nowrap}.ws .acts button,.ws .acts a{margin-right:8px}
.ws .kb-back{display:none;background:none;color:var(--accent);padding:0 4px;font:600 13px var(--mono)}      /* shown only on a phone, below */
@media (max-width:700px){
.ws .acts a{display:inline-flex;align-items:center;min-height:44px;min-width:44px;justify-content:center}
.ws .acts button,.dlg-actions button,.ws .roles h2 button,.ws .rolehead button,.ws .d-acts button,.ws .roles .row button{min-height:44px;min-width:44px;font-size:16px}
.ws .dlg textarea,.ws .dlg input[type=text]{font-size:16px}.ws .dlg label.check{min-height:44px;align-items:center}.ws .dlg input[type=checkbox]{width:22px;height:22px}
.ws .dlg select{min-height:44px;font-size:16px}.ws .dlg input[type=text]{min-height:44px}.ws .dlg input[list]{min-height:44px}
.ws .wsw>button{min-height:44px;font-size:16px}.ws .tabs a{padding:12px 2px}
.ws #newws input:not([type=checkbox]):not([type=radio]),.ws #newws textarea,.ws #newws select{min-height:44px;font-size:16px}
.ws #newws button[type=submit]{min-height:44px;width:100%}.ws label.rowopt,.ws label.rowopt .sub{font-size:16px}.ws #newws label.check{min-height:44px;align-items:center}
""" + sheet_css(".ws #wsmenu:not([hidden])") + """.ws #wsmenu button,.ws #wsmenu a{min-height:48px;font-size:16px}.ws #wsmenu a{display:flex;align-items:center}.ws #wsmenu li.bw{display:block}
.ws .kb-side{max-width:none;flex-basis:100%}.ws .kb-reader{flex-basis:100%}
.ws .kb.reading .kb-side{display:none}.ws .kb:not(.reading) .kb-reader{display:none}.ws .kb-back{display:inline-flex;align-items:center;min-height:44px}}
.ws .kb:not(.reading) .kb-back{display:none}
.ws .sub{color:var(--dim);font-size:13px}
.ws section{background:var(--panel);border:1px solid var(--line);border-radius:9px;padding:14px 16px;margin:0 0 14px}
.ws section h2{margin:0 0 8px;font-size:15px;text-transform:none;letter-spacing:0;display:flex;gap:10px;align-items:baseline}
.ws .wshead{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.ws .wshead h1{margin:0}
.ws button.newws{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:8px 14px;font:600 13px var(--sans);cursor:pointer}
.ws section[hidden]{display:none}
.ws fieldset.repochoice{border:0;margin:6px 0;padding:0;display:grid;gap:6px}.ws fieldset.repochoice legend{padding:0;font-weight:600;margin-bottom:4px}
.ws label.rowopt{display:flex;align-items:flex-start;gap:10px;min-height:44px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;cursor:pointer}
.ws label.rowopt.quiet{border-style:dashed}.ws label.rowopt input{margin-top:4px}.ws .repo-more{padding:0 0 4px 30px}.ws .repo-more[hidden]{display:none}
@media (max-width:700px){.ws button.newws{min-height:44px}}
.ws section h2 small{font:12px var(--mono);color:var(--dim)}
.ws form{display:grid;gap:8px;margin:6px 0 0}
.ws label{display:grid;gap:3px;font-size:12px;color:var(--dim);font-family:var(--mono)}
.ws label.check{display:flex;gap:8px;align-items:flex-start;font-family:inherit;font-size:13px}
.ws label.check input{width:auto;margin-top:2px}
.ws input[type=text],.ws input[type=password],.ws textarea,.ws select{background:var(--bg);border:1px solid var(--line);color:var(--ink);border-radius:6px;padding:6px 8px;font:13px/1.45 var(--mono);width:100%}
.ws textarea{min-height:5em;resize:vertical}
.ws button{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:6px 13px;font:600 12px var(--mono);cursor:pointer;justify-self:start}
.ws button.quiet{background:var(--accent-soft);color:var(--accent)}
.ws button.danger{background:transparent;color:#b42318;border:1px solid currentColor}
.ws button.link{background:none;color:var(--accent);padding:0;font-weight:400;text-decoration:underline}
.ws button:disabled{opacity:.5;cursor:default}
.ws .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.ws .msg-ok{color:var(--good);font-size:13px}.ws .msg-err{color:var(--accent);font-size:13px;white-space:pre-wrap}
.ws details summary{cursor:pointer;color:var(--dim);font-size:13px}
.ws .cards{display:grid;gap:14px;margin:4px 0 20px}
.ws .card{border:1px solid var(--line);border-radius:12px;background:var(--panel);padding:14px 18px}
.ws .card h3{margin:0;font:600 16px var(--mono)}
.ws .card h3 a{color:var(--ink)}
.ws .card p{margin:4px 0 8px;color:var(--dim);font-size:13.5px}
.ws .facts{display:flex;gap:4px 16px;flex-wrap:wrap;font:12px var(--mono);color:var(--dim)}
.ws .facts b{color:var(--ink);font-weight:500}
.ws .badge{display:inline-block;border-radius:4px;padding:0 6px;font:11px var(--mono);background:var(--line);color:var(--dim);margin-left:6px;vertical-align:middle}
.ws .badge.archived{background:var(--dim);color:var(--bg)}
.ws .warn{color:var(--warn)}
.ws .chs{display:grid;gap:0;border:1px solid var(--line);border-radius:10px;overflow:hidden}
.ws .ch{padding:10px 14px;border-top:1px solid var(--line);display:grid;gap:3px}
.ws .ch:first-child{border-top:0}
.ws .ch .n{font:600 13px var(--mono)}.ws .ch .n a{color:var(--ink)}
.ws .ch .tp,.ws .ch .fc{color:var(--dim);font-size:12.5px;white-space:pre-wrap}
.ws .ch .fc{border-left:3px solid var(--line);padding-left:10px}
.ws .ch .refs{font:12px var(--mono);color:var(--dim)}
.ws .kb{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start;margin-top:8px}
.ws .kb-side{flex:1 1 220px;max-width:300px;display:grid;gap:8px;min-width:0}
.ws .kb-side input{background:var(--bg);border:1px solid var(--line);color:var(--ink);border-radius:6px;padding:6px 8px;font:12.5px var(--mono);width:100%;box-sizing:border-box}
.ws .kb-tree{display:grid;gap:10px;max-height:70vh;overflow:auto}
.ws .kb-fname{font:600 11px var(--mono);color:var(--dim);text-transform:uppercase;letter-spacing:.05em;padding:2px 6px}
.ws .kb-item{display:block;width:100%;text-align:left;background:none;color:var(--ink);font:400 12.5px var(--mono);padding:4px 6px 4px 14px;border-radius:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ws .kb-item:hover{background:var(--sel)}
.ws .kb-item.on{background:var(--accent-soft);color:var(--accent);font-weight:600}
.ws .kb-reader{flex:999 1 480px;min-width:0;border-left:1px solid var(--line);padding-left:18px}
.ws .kb-meta{display:flex;flex-wrap:wrap;gap:4px 14px;font:12px var(--mono);color:var(--dim);border-bottom:1px solid var(--line);padding-bottom:8px}
.ws .kb-path{color:var(--ink);font-weight:600}
.ws .md{font-size:14px;line-height:1.6;overflow-wrap:anywhere}
.ws .md h3{font-size:18px;margin:16px 0 6px}.ws .md h4{font-size:15.5px;margin:14px 0 4px}.ws .md h5,.ws .md h6{font-size:14px;margin:12px 0 4px}
.ws .md p{margin:8px 0}.ws .md ul,.ws .md ol{margin:6px 0;padding-left:22px}
.ws .md code{font:12.5px var(--mono);background:var(--sel);border-radius:4px;padding:1px 4px}
.ws .md pre{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:10px;overflow:auto}
.ws .md pre code{background:none;padding:0}
.ws .md blockquote{margin:6px 0;padding-left:10px;border-left:3px solid var(--line);color:var(--dim)}
.ws .md hr{border:0;border-top:1px solid var(--line);margin:14px 0}
.ws .kb-foot{border-top:1px solid var(--line);margin-top:12px;padding-top:6px}
.ws .kb-hist{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline}
.ws .kb-hist .on{font-weight:700;text-decoration:none}
.ws .refs button.link{font:12px var(--mono)}
.ws table{width:100%;border-collapse:collapse;font-size:13px}
.ws td,.ws th{padding:5px 8px 5px 0;border-top:1px solid var(--line);text-align:left;vertical-align:top}
.ws th{font:600 12px var(--mono);color:var(--dim)}
.ws td.p{font-family:var(--mono)}
.ws .two{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
"""

WS_JS = r"""
(function () {
'use strict';
var ME = null; try { ME = JSON.parse(localStorage.getItem('bb.me')); } catch (err) {}
var root = document.getElementById('ws');
var parts = location.pathname.replace(/\/+$/, '').split('/').filter(Boolean);   // ["workspaces", slug?]
var SLUG = parts.length > 1 ? decodeURIComponent(parts[1]) : null;

function h(tag, attrs) {
  var el = document.createElement(tag);
  attrs = attrs || {};
  Object.keys(attrs).forEach(function (k) {
    if (k === 'text') el.textContent = attrs[k];
    else if (k === 'html') return;
    else if (attrs[k] !== null && attrs[k] !== undefined) el.setAttribute(k, attrs[k]);
  });
  // Children: nodes, text, numbers, arrays of those; null, undefined and false (from `cond && el`) are skipped.
  var add = function (x) {
    if (x === null || x === undefined || x === false || x === true) return;
    if (Array.isArray(x)) x.forEach(add);
    else el.appendChild(x instanceof Node ? x : document.createTextNode(String(x)));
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
function note(el, text, ok) { el.textContent = text; el.className = ok ? 'msg-ok' : 'msg-err'; }
function field(label, name, kind, value, extra) {
  var input = kind === 'textarea' ? h('textarea', {name: name}) : h('input', {type: kind || 'text', name: name});
  if (value) input.value = value;
  if (extra) Object.keys(extra).forEach(function (k) { input.setAttribute(k, extra[k]); });
  return h('label', null, label, input);
}
function seedFields() {
  return [h('details', null, h('summary', {text: 'Seed its knowledge base (optional)'}),
    h('p', {'class': 'sub', text: 'What you give here becomes one request in the admin workspace. An admin bot reads it and writes the knowledge base; the workspace is usable right away.'}),
    field('Describe it, in words', 'seed_description', 'textarea'),
    field('Links, one per line', 'seed_links', 'textarea'),
    field('Paste documents or notes', 'seed_text', 'textarea', '', {rows: 8}))];
}
function seedOf(f) {
  var d = f.elements.seed_description.value.trim(), t = f.elements.seed_text.value.trim();
  var links = f.elements.seed_links.value.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
  if (!d && !t && !links.length) return null;
  return {description: d, text: t, links: links};
}
function refsOf(text) {
  return text.split('\n').map(function (s) { return s.trim(); }).filter(Boolean).map(function (s) {
    var m = /^(\S+)\s*(mandatory|\*)?$/.exec(s);
    return {path: m ? m[1] : s, mandatory: !!(m && m[2])};
  });
}
function refsText(refs) { return (refs || []).map(function (r) { return r.path + (r.mandatory ? ' mandatory' : ''); }).join('\n'); }

// ---- the list ----------------------------------------------------------------
function listView() {
  api('GET', '/api/workspaces').then(function (d) {
    // the top bar's Workspaces tab opens the workspace in view; the list is /workspaces?all, from the switcher's last row
    var scope = ''; try { scope = JSON.parse(localStorage.getItem('bb.scope')) || ''; } catch (e) {}
    var movedFrom = (/[?&]from=(fleet|routines)\b/.exec(location.search) || [])[1], moved = !!movedFrom;      // an old /fleet or /routines link or bookmark: say where it went, once (#751, #820)
    if (scope && !moved && !/[?&]all\b/.test(location.search) && d.workspaces.some(function (w) { return w.slug === scope && !w.archived; })) {
      location.replace('/workspaces/' + encodeURIComponent(scope)); return;
    }
    root.textContent = '';
    var title = h('h1', {text: 'Workspaces'}), create = null;
    if (d.can_create) create = h('button', {type: 'button', 'class': 'newws', text: '+ New workspace', 'aria-expanded': 'false', 'aria-controls': 'newws'});
    root.appendChild(h('div', {'class': 'wshead'}, title, create));
    if (moved) {
      if (movedFrom === 'routines') root.appendChild(h('p', {'class': 'sub', role: 'status', text: 'The routines page moved. Each workspace has a Routines tab, the Admin workspace too: open one to see its routines. The ones the board ships, such as the daily review, are in the Admin workspace.'}));
      else root.appendChild(h('p', {'class': 'sub', role: 'status', text: 'The bots page moved. Open a workspace: its Team tab starts, stops and shows its bots. Machines and Configuration have their own pages in the top bar.'}));
      history.replaceState(null, '', '/workspaces');
    }
    root.appendChild(h('p', {'class': 'sub', text: 'A workspace is where bots work: its channels, its bots and its knowledge base. A bot sees only its own workspace.'}));
    var mod = moderatorNote(d); if (mod) root.appendChild(mod);
    // the form sits under the heading, shut until asked for: by the button, by #new in the address, or when there is no workspace yet (#998)
    var form = null;
    if (d.can_create) {
      form = newWorkspace(); form.id = 'newws';
      var openForm = function (focus) {
        form.hidden = false; create.setAttribute('aria-expanded', 'true');
        if (focus) { form.scrollIntoView && form.scrollIntoView({block: 'nearest'}); var slug = form.querySelector('input[name=slug]'); if (slug) slug.focus(); }
      };
      form.hidden = true;
      create.addEventListener('click', function () { if (form.hidden) openForm(true); else { form.hidden = true; create.setAttribute('aria-expanded', 'false'); } });
      root.appendChild(form);
      if (!d.workspaces.length) {
        root.appendChild(h('p', {'class': 'sub', text: 'No workspace yet. Create the first one: it gets a General channel, and a team if you ask for one.'}));
        openForm(false);
      } else if (location.hash === '#new') openForm(true);
    } else {
      root.appendChild(h('p', {'class': 'sub', id: 'newws-why', role: 'note', text: 'Creating a workspace: only a person signed in on the board page can create one. Sign in there, then come back to this page.'}));
    }
    var cards = h('div', {'class': 'cards'});
    if (!d.workspaces.length && !d.can_create) cards.appendChild(h('p', {'class': 'sub', text: 'No workspace yet.'}));
    d.workspaces.forEach(function (w) {
      cards.appendChild(h('div', {'class': 'card'},
        h('h3', null, h('a', {href: '/workspaces/' + encodeURIComponent(w.slug), text: w.name || w.slug}),
          w.archived ? h('span', {'class': 'badge archived', text: 'archived'}) : null),
        h('p', {text: w.purpose || ''}),
        h('div', {'class': 'facts'},
          h('span', null, 'channel ', h('a', {href: '/c/' + encodeURIComponent(w.channel), text: '#' + w.channel})),
          h('span', null, 'bots ', h('b', {text: w.bots.length ? w.bots.map(function (b) { return '@' + b; }).join(', ') : 'none'})))));
    });
    root.appendChild(cards);
    window.addEventListener('hashchange', function () { if (form && form.hidden && location.hash === '#new') { form.hidden = false; create.setAttribute('aria-expanded', 'true'); var slug = form.querySelector('input[name=slug]'); if (slug) slug.focus(); } });
  }).catch(function (e) { root.textContent = ''; root.appendChild(h('p', {'class': 'msg-err', text: e.message})); });
}
// Where the new workspace's repository comes from (#1018, sage's mockup A): a new one on this fleet's Forgejo (the default, what the board did
// on its own before), one that already exists (looked up as the person types, with the Team tab's words, before anything is made), or none
// for now. A line above the button says what pressing it does.
function repoChoice(slugOf, setReady) {
  var pick = null, seq = 0, timer = null, fast = false, mode = 'create';
  var says = h('p', {'class': 'sub', role: 'status'}), found = h('div', {'aria-live': 'polite'});
  var lookup = h('input', {type: 'text', autocomplete: 'off', 'class': 'mono', name: 'repo_text', placeholder: 'owner/name, or an address', 'aria-label': 'Existing repository: an address, or owner/name'});
  var more = h('div', {'class': 'repo-more', hidden: ''}, h('label', null, 'Address or owner/name', lookup), found);
  var row = function (value, title, blurb, cls) {
    var radio = h('input', {type: 'radio', name: 'repo_mode', value: value});
    if (value === 'create') radio.checked = true;
    radio.addEventListener('change', function () { mode = value; refresh(); if (value === 'existing') lookup.focus(); });
    return h('label', {'class': 'rowopt ' + (cls || '')}, radio, h('span', null, h('b', {text: title}), h('br'), h('span', {'class': 'sub', text: blurb})));
  };
  var refresh = function () {
    more.hidden = mode !== 'existing';
    var slug = slugOf() || 'its-slug';
    says.textContent = mode === 'create' ? 'Creates fleet/' + slug + ' on this fleet’s Forgejo, empty.'
      : mode === 'none' ? 'No repository. Link or create one later on the Team tab.'
      : pick ? 'Links ' + pick.repository + ' on ' + (pick.host === 'github' ? 'GitHub' : 'this fleet’s Forgejo') + '.' : 'Look the repository up first: the workspace is made when exactly one is found.';
    setReady(mode !== 'existing' || !!pick);
  };
  var choose = function (p) { pick = p; refresh(); };
  var show = function (el) { found.textContent = ''; if (el) found.appendChild(el); };
  var look = function () {
    var text = lookup.value.trim(), mine = ++seq; choose(null);
    if (!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(text) && !/^(https?:\/\/|git@)/.test(text)) { show(null); return; }
    show(h('p', {'class': 'sub', text: 'Looking it up…'}));
    api('POST', '/api/workspaces/repository/detect', {input: text}).then(function (r) { if (mine === seq) show(foundBox(r, text, choose, look, false)); },
      function (e) { if (mine === seq) show(h('div', {'class': 'found caution', role: 'alert'}, h('b', {'class': 't', text: 'Cannot look that up'}), h('p', {'class': 'sub', text: e.message}))); });
  };
  lookup.addEventListener('paste', function () { fast = true; });
  lookup.addEventListener('input', function () { choose(null); clearTimeout(timer); timer = setTimeout(look, fast ? 0 : 400); fast = false; });
  var box = h('fieldset', {'class': 'repochoice'}, h('legend', {text: 'Repository'}),
    row('create', 'Create one on this fleet’s Forgejo', 'An empty repository named after the slug. The bots and routines use it for code.'),
    row('existing', 'Use an existing repository', 'On GitHub or on this Forgejo. The board looks it up and says which.'), more,
    row('none', 'No repository for now', 'Link or create one later, on the Team tab.', 'quiet'));
  refresh();
  return {el: box, says: says, refresh: refresh, value: function () { return mode === 'existing' && pick ? {mode: 'existing', repository: pick.repository, host: pick.host} : {mode: mode === 'existing' ? 'create' : mode}; }};
}
function newWorkspace() {
  var out = h('p'), go = h('button', {type: 'submit', text: 'Create workspace'});
  var slugField = field('Slug (its General channel is #slug)', 'slug', 'text', '', {required: '', pattern: '[A-Za-z0-9][A-Za-z0-9._-]{1,63}'});
  var repo = repoChoice(function () { return slugField.querySelector('input').value.trim(); }, function (ok) { go.disabled = !ok; });
  slugField.querySelector('input').addEventListener('input', repo.refresh);
  var f = h('form', null,
    h('div', {'class': 'two'}, slugField, field('Name', 'name', 'text', '', {required: ''})),
    field('Purpose', 'purpose', 'textarea'), repo.el,
    h('label', {'class': 'check'}, h('input', {type: 'checkbox', name: 'team_setup', checked: ''}),
      ' Set up how its team works together: an admin bot talks it through with you, in a thread in its General channel.'),
    seedFields(), repo.says, go, out);
  f.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var body = {slug: f.elements.slug.value.trim(), name: f.elements.name.value.trim(), purpose: f.elements.purpose.value.trim(),
                team_setup: f.elements.team_setup.checked, repository_choice: repo.value()};
    var seed = seedOf(f); if (seed) body.seed = seed;
    api('POST', '/api/workspaces', body).then(function (d) {
      // with the team setup asked for, go to the conversation it started: an admin bot answers there
      location.href = d.workspace.team_thread_id ? '/t/' + d.workspace.team_thread_id : '/workspaces/' + encodeURIComponent(d.workspace.slug);
    })
      .catch(function (e) { note(out, e.message); });
  });
  return h('section', null, h('h2', {text: 'New workspace'}), f);
}

// ---- one workspace ------------------------------------------------------------
// Row 2 of the top bar (#644, #645): the workspace in view, with the same numbers as the board page's switcher
// (what waits on you in each other workspace), and the workspace's tabs.
function workspaceBar(current, tab) {
  var menu = h('ul', {id: 'wsmenu', hidden: ''}), total = h('span', {'class': 'badge', hidden: ''});
  var btn = h('button', {type: 'button', id: 'wsbtn', 'aria-haspopup': 'true', 'aria-expanded': 'false', 'aria-controls': 'wsmenu'}, current, total, ' ▾');
  Promise.all([api('GET', '/api/workspaces'), ME ? api('GET', '/api/status').catch(function () { return {}; }) : {}]).then(function (r) {
    var counts = r[1].counts || {}, others = 0;
    var items = r[0].workspaces.filter(function (x) { return !x.archived || x.slug === current; }).map(function (x) {
      var n = x.slug === current ? 0 : counts[x.slug] || 0; others += n;
      return {slug: x.slug, label: x.name, n: n};
    });
    menu.innerHTML = wsRows(items, current, [{href: '/workspaces?all', text: 'All workspaces'}].concat(r[0].can_create ? [{href: '/workspaces?all#new', text: '+ New workspace', cls: 'new'}] : [],
      [{href: '/machines', text: 'Board-wide', cls: 'bw'}]));
    total.textContent = others; total.hidden = !others;
  });
  wsSwitcher(btn, menu, function (w) {
    if (w === current) return;
    try { localStorage.setItem('bb.scope', JSON.stringify(w)); } catch (e) {}
    location.href = '/workspaces/' + encodeURIComponent(w);
  });
  var tabs = h('div', {'class': 'tabs'}, [['team', 'Team'], ['work', 'Work'], ['channels', 'Channels and knowledge'], ['activity', 'Activity'], ['routines', 'Routines']].map(function (t) {
    return h('a', {href: '#' + t[0], 'aria-current': t[0] === tab ? 'page' : null, text: t[1]});
  }));
  return h('nav', {'class': 'l2', 'aria-label': 'workspace'}, h('span', {'class': 'lab', text: 'Workspace'}), h('div', {'class': 'wsw'}, btn, menu), tabs);
}
function wsView() {
  api('GET', '/api/workspaces/' + encodeURIComponent(SLUG)).then(function (d) {
    var w = d.workspace, shown = null;
    if (!w.archived) try { localStorage.setItem('bb.scope', JSON.stringify(w.slug)); } catch (e) {}      // the workspace in view is the one the Workspaces tab opens next (#964)
    var draw = function () {
      var tab = location.hash === '#work' ? 'work' : location.hash === '#channels' ? 'channels' : location.hash === '#activity' ? 'activity' : /^#routines(\/\d+)?$/.test(location.hash) ? 'routines' : 'team';
      if (tab === shown) return; shown = tab;
      root.textContent = '';
      root.appendChild(workspaceBar(w.slug, tab));
      root.appendChild(h('h1', null, w.name || w.slug, w.archived ? h('span', {'class': 'badge archived', text: 'archived'}) : null));
      if (w.purpose) root.appendChild(h('p', {'class': 'sub', text: w.purpose}));
      if (tab === 'team') { teamView(w); return; }
      if (tab === 'work') { workView(w); return; }
      if (tab === 'activity') { activityView(w); return; }
      if (tab === 'routines') { routinesView(w); return; }
      root.appendChild(knowledgeNote(w));
      root.appendChild(channelsSection(w));
      root.appendChild(knowledgeSection(w));
      if (w.can_manage && !w.archived) root.appendChild(settingsSection(w));
      if (w.can_manage && w.archived && w.slug !== 'admin') root.appendChild(deleteSection(w));
    };
    window.addEventListener('hashchange', draw); draw();
  }).catch(function (e) { root.textContent = ''; root.appendChild(h('p', {'class': 'msg-err', text: e.message})); });
}
// The Activity tab (#738, option A): what happened in the last 24 hours, as counts and one feed. A click on a count
// narrows the feed to that kind. Everything from the forge is put on the page as text, and a link is made only when its
// address starts with http, https or /: a forge cannot send a script: address into a href.
var ACT_STATS = [['merged', 'PRs merged'], ['opened', 'PRs and issues opened'], ['closed', 'issues closed'], ['review', 'reviews'],
                 ['commit', 'commits'], ['thread', 'threads started or completed'], ['message', 'messages'], ['bots', 'bots active']];
var ACT_ICON = {merged: '\u2713', opened: '+', closed: '\u2713', review: '\u25cf', commit: '\u2325', thread: '\u2022'};
function safeHref(u) { u = u || ''; return /^(https?:\/\/|\/(?![\/\\]))/.test(u) && !/[\\\u0000-\u001f\u007f]/.test(u) ? u : null; }
function dayName(t) {      // "Today", "Yesterday", else the date: a 24-hour window spans two days
  var midnight = function (x) { return new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(); };
  var days = Math.round((midnight(new Date()) - midnight(t)) / 86400000);
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : t.toLocaleDateString([], {month: 'short', day: 'numeric'});
}
function activityView(w) {
  var sec = h('section', {'class': 'activity'}), body = h('div', {'aria-live': 'polite'}), filter = null;
  sec.appendChild(h('h2', null, 'Activity'));
  sec.appendChild(body);
  root.appendChild(sec);
  var load = function () {
    body.textContent = '';
    body.appendChild(h('p', {'class': 'sub', 'aria-busy': 'true', text: 'Loading the last 24 hours\u2026'}));
    api('GET', '/api/workspaces/' + encodeURIComponent(w.slug) + '/activity?hours=24').then(function (d) { draw(d.activity); })
      .catch(function (e) {
        body.textContent = '';
        var retry = h('button', {type: 'button', 'class': 'quiet', text: 'Retry'}); retry.addEventListener('click', load);
        body.appendChild(h('p', {'class': 'msg-err', role: 'alert'}, e.message + ' ', retry));
      });
  };
  var draw = function (a) {
    body.textContent = '';
    var since = new Date(a.since);
    body.appendChild(h('p', {'class': 'sub', title: since.toISOString(), text: 'Since ' + since.toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}) + ' \u00b7 last ' + a.hours + ' hours'}));
    if (a.forge === 'none') {
      body.appendChild(h('div', {'class': 'warn', role: 'status'}, h('b', null, 'No repository is linked to ' + (w.name || w.slug) + '. '),
        'Pull requests, issues, reviews and commits are not shown; the counts below are from the board only. ', h('a', {href: '#team', text: 'A manager can have the board create one on the Team tab.'})));
    } else if (a.forge === 'unset') {
      body.appendChild(h('div', {'class': 'warn', role: 'status'}, h('b', null, 'The board has no forge address or token, so it cannot read the repository. '),
        'Showing threads and messages from the board only. Set FORGEJO_URL (the forge\u2019s address) and FORGEJO_TOKEN (a token that can read it) under Shared secrets on the ', h('a', {href: '/configuration', text: 'Configuration page'}), '.'));
    } else if (a.forge === 'down') {
      var retry = h('button', {type: 'button', 'class': 'quiet', text: 'Retry'}); retry.addEventListener('click', load);
      body.appendChild(h('div', {'class': 'warn', role: 'alert'}, h('b', null, 'The forge did not answer. '),
        'Showing threads and messages from the board only. Pull requests, issues, reviews and commits will appear when it answers. ', retry,
        h('details', null, h('summary', {text: 'Details'}), h('span', {'class': 'sub', text: a.reason}))));
    }
    if (!a.events.length && !a.counts.message) {
      body.appendChild(h('div', {'class': 'empty'}, h('h3', {text: 'Nothing in the last ' + a.hours + ' hours'}),
        h('p', {text: 'No ' + (a.forge === 'ok' ? 'pull request, issue, commit, ' : '') + 'thread or message in ' + (w.name || w.slug) + ' in this time.'})));
    } else {
      var strip = h('div', {'class': 'actstrip'}), feed = h('ul', {'class': 'actfeed'});
      var fill = function () {
        feed.textContent = '';
        var shown = a.events.filter(function (e) { return !filter || e.kind === filter; }), day = '';
        shown.forEach(function (e) {
          var href = safeHref(e.url), when = new Date(e.at), d = dayName(when);
          if (d !== day) { day = d; feed.appendChild(h('li', {'class': 'day', text: d})); }
          feed.appendChild(h('li', {'class': 'ev ' + e.kind},
            h('time', {datetime: e.at, title: when.toISOString(), text: when.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}),
            h('span', {'class': 'ic', 'aria-hidden': 'true', text: ACT_ICON[e.kind] || '\u2022'}),
            h('div', null, href ? h('a', {href: href, rel: 'noopener noreferrer', text: e.text}) : h('span', {text: e.text}),
              h('div', {'class': 'sub', text: e.by ? '@' + e.by : 'author not named'}))));
        });
        if (filter) feed.insertBefore(h('li', {'class': 'sub', text: 'Showing ' + shown.length + ' of ' + a.events.length + '.'}), feed.firstChild);
        if (!shown.length) feed.appendChild(h('li', {'class': 'sub', text: filter ? 'Nothing of that kind in this time.' : 'Nothing to list.'}));
      };
      ACT_STATS.forEach(function (s) {
        if (a.counts[s[0]] === undefined) return;       // the forge's counts are absent, not zero, when the forge is
        var n = h('b', {text: String(a.counts[s[0]])}), label = h('span', {text: s[1]});
        if (a.events.some(function (e) { return e.kind === s[0]; })) {
          var b = h('button', {type: 'button', 'class': 'stat', 'aria-pressed': String(filter === s[0])}, n, label);
          b.addEventListener('click', function () {
            filter = filter === s[0] ? null : s[0];
            Array.prototype.forEach.call(strip.querySelectorAll('button'), function (x) { x.setAttribute('aria-pressed', 'false'); });
            if (filter) b.setAttribute('aria-pressed', 'true');
            fill();
          });
          strip.appendChild(b);
        } else strip.appendChild(h('div', {'class': 'stat'}, n, label));
      });
      body.appendChild(strip); body.appendChild(feed); fill();
    }
    body.appendChild(h('p', {'class': 'sub', text: (a.forge === 'ok' ? 'Pull requests, issues, reviews and commits come from ' + a.repository + ' on the forge; threads and messages come from the board.' + (a.capped ? ' This repository is busy: the forge lists are cut at fifty items, so the counts are at least these.' : '')
      : 'Threads and messages come from the board.')}));
  };
  load();
}
// The Team tab (#645): the agreement first, then the bots under the roles the agreement names.
// The workspace's repository (#715, #944): its link when it has one, else a manager can have the board create it or link one that
// exists. One field takes an address or owner/name; the board says what it found, and on which host, before anything is saved.
var REPO_HOSTS = {forgejo: 'this fleet’s Forgejo', github: 'GitHub'};
function hostBadge(host) { return h('span', {'class': 'badge ' + (host === 'github' ? 'gh' : 'fj'), text: host === 'github' ? 'GitHub' : 'Forgejo'}); }
// Where the board's GitHub token goes (#986, #991, #992). One token, GH_TOKEN, under Shared secrets: the bots write with it and the board reads
// with it. The kind of token is one constant and the place one link, used by the Events line and the lookup box; the permissions are not in these
// texts: they are printed once, where the name is typed.
var TOKEN_NAME = 'GH_TOKEN';
var TOKEN_KIND = 'a fine-grained token named exactly ' + TOKEN_NAME + ' (it starts with github_pat_)';
function tokenLink() { return h('a', {href: '/configuration#secrets', text: 'Shared secrets on the Configuration page'}); }
// How events reach the board, one line (sage's mockup). A GitHub repository's line comes from the poll's own status (`repository_events`),
// which says how the last visit went; it promises nothing about how late an event is. It returns a string, or a list of strings
// and links (what h() takes as children) where the line points at the token's section.
function eventsLine(host, ev) {
  if (host !== 'github') return 'Forgejo sends events to the board as they happen.';
  var out = ev && ev.outcome || 'waiting', at = ev && ev.last_poll ? ago(ev.last_poll) : '';
  if (out === 'ok') return 'The board checks GitHub about once a minute. Last checked ' + at + '.';
  if (out === 'missed') return 'The board checks GitHub about once a minute. The last check found more events than it could read, so some were skipped.';
  if (out === 'rate_limited') return 'GitHub asked the board to wait. It checks again at ' + (clockOf(ev.retry_at) || 'a later time') + '.';
  if (out === 'no_token') return ['The board cannot see this repository: it may be private, or the name may be wrong. If it is private, a human adds ' + TOKEN_KIND + ' under ', tokenLink(), ', with access to this repository.'];
  if (out === 'token_rejected') return ['GitHub refused ' + TOKEN_NAME + '. It may have expired or been revoked. A human replaces it under ', tokenLink(), '.'];
  if (out === 'not_found') return ['The board cannot find this repository on GitHub: the name may be wrong, or ' + TOKEN_NAME + ' does not include this repository. Check the link. A human gives it access to this repository, under ', tokenLink(), '.'];
  if (out === 'unreachable') return 'GitHub could not be reached. The board tries again in a minute.';
  return 'The board has not checked GitHub yet. It does so about once a minute.';
}
// The state word that leads the line, and its colour: a repository that sends no events must not read as calm (sage). ok is green, no is the
// warning colour, un is dim.
function eventsState(host, ev) {
  if (host !== 'github') return ['events', 'ok'];
  var out = ev && ev.outcome || 'waiting';
  return {ok: ['working', 'ok'], missed: ['missed events', 'no'], rate_limited: ['paused', 'no'], no_token: ['waiting', 'no'], token_rejected: ['not working', 'no'],
    not_found: ['not working', 'no'], unreachable: ['not reachable', 'no']}[out] || ['waiting', 'un'];
}
function eventsRow(host, ev) {
  var st = eventsState(host, ev);
  return h('p', {'class': 'sub ev', role: 'status'}, h('span', {'class': 's ' + st[1], text: st[0]}), ' ', eventsLine(host, ev));
}
// Forgejo's repository has no push time: its last update stands for it
function lastPush(c) { return c.pushed_at ? (c.host === 'forgejo' ? 'Last updated ' : 'Last pushed ') + ago(c.pushed_at) : ''; }
function clockOf(iso) { var d = new Date(iso); return isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}); }
// What the detect route found, in words, with a host badge. `choose` gets the one repository that may be linked, or nothing yet.
// A manager who knows a Forgejo repository's name can still link it when the board could not find it (the forge down or without an
// address, a repository its token cannot see): a second, explicit step, for a bare owner/name only. GitHub always needs the lookup.
function trust(typed, bare, choose) {
  if (!bare) return null;
  var sure = h('button', {type: 'button', 'class': 'quiet', text: 'Link it as a Forgejo repository without checking'}), said = h('span', {'class': 'sub'});
  sure.addEventListener('click', function () { choose({repository: typed, host: 'forgejo'}); said.textContent = ' The board will take the name as given and will not look for it.'; });
  return h('p', null, sure, said);
}
function foundBox(r, typed, choose, again, bare) {
  var kind = 'found', title = '', body = [];
  var one = function (c) { return h('p', {'class': 'sub'}, h('b', {'class': 'mono', text: c.repository}), ' ', hostBadge(c.host)); };
  if (r.result === 'forgejo' || r.result === 'github') {
    kind += ' ok'; title = 'Found on ' + REPO_HOSTS[r.result];
    body = [one({repository: r.repository, host: r.result}), h('p', {'class': 'sub', text: r.result === 'github' ? 'The board will check GitHub about once a minute.' : eventsLine(r.result)})];
    choose({repository: r.repository, host: r.result});
  } else if (r.result === 'both') {
    kind += ' caution'; title = 'Found on both';
    body = [h('p', {'class': 'sub', text: r.candidates[0].repository + ' is on this fleet’s Forgejo and on GitHub. Which one is this workspace’s?'})].concat(r.candidates.map(function (c) {
      var radio = h('input', {type: 'radio', name: 'repohost'});
      radio.addEventListener('change', function () { choose({repository: c.repository, host: c.host}); });
      return h('label', {'class': 'opt'}, radio, h('span', null, h('b', {text: 'The ' + (c.host === 'github' ? 'GitHub' : 'Forgejo') + ' repository'}), ' ', hostBadge(c.host), h('br'),
        h('span', {'class': 'sub', text: lastPush(c)})));
    }));
  } else if (r.result === 'not_checked') {
    kind += ' caution'; title = 'Not checked on GitHub';
    var why = r.why === 'no_token' ? ['and GitHub does not show it without a token. It may be private, or the name may be wrong. Check the spelling. If it is private, a human adds ' + TOKEN_KIND + ' under ', tokenLink(), ', with access to this repository. Then check again.']
      : r.why === 'token_rejected' ? ['GitHub refused ' + TOKEN_NAME + '. It may have expired or been revoked. A human replaces it under ', tokenLink(), '. Then check again.']
      : r.why === 'rate_limited' ? 'GitHub asked the board to wait. It checks again at ' + (clockOf(r.retry_at) || 'a later time') + '.'
      : 'GitHub could not be reached just now. Check again in a minute.';
    var again_btn = h('button', {type: 'button', 'class': 'quiet', text: 'Check again'});
    again_btn.addEventListener('click', again);
    // no token: "is not on this fleet's Forgejo, and GitHub does not show it ..."; the others begin a sentence of their own
    body = [h('p', {'class': 'sub'}, typed + ' is not on this fleet’s Forgejo' + (r.why === 'no_token' ? ', ' : '. '), why), h('p', null, again_btn), trust(typed, bare, choose)];
  } else {
    kind += ' caution'; title = 'Not found';
    body = [h('p', {'class': 'sub'}, typed + ' is on neither this fleet’s Forgejo nor GitHub. The name may be wrong, or ' + TOKEN_NAME + ' does not include this repository. Check the spelling. A human gives it access to this repository, under ', tokenLink(), '.'), trust(typed, bare, choose)];
  }
  return h('div', {'class': kind, role: 'status'}, h('b', {'class': 't', text: title}), body);
}
function repositoryCard(w) {
  var sec = h('section', {'class': 'repo'}, h('h2', null, 'Repository')), out = h('p', {'class': 'sub', role: 'status'});
  var canAct = !!(ME && w.can_manage && !w.archived);
  var url = '/api/workspaces/' + encodeURIComponent(w.slug) + '/repository';
  var host = w.repository_host || 'forgejo';
  // one field: an address or owner/name, looked up as the person types (after a short pause, at once on a paste), also used to change the link (#752)
  var linkForm = function (label) {
    var name = h('input', {type: 'text', autocomplete: 'off', 'aria-label': 'Repository to link: an address, or owner/name', placeholder: 'owner/name, or an address', 'class': 'mono', disabled: canAct ? null : ''});
    var link = h('button', {type: 'button', text: label, disabled: ''}), linkOut = h('p', {'class': 'sub'}), found = h('div', {'aria-live': 'polite'});
    var pick = null, seq = 0, timer = null, fast = false;
    var show = function (el) { found.textContent = ''; if (el) found.appendChild(el); };
    var choose = function (p) { pick = p; link.disabled = !canAct || !p; };
    var look = function () {
      var text = name.value.trim(), mine = ++seq; choose(null);
      if (!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(text) && !/^(https?:\/\/|git@)/.test(text)) { show(null); return; }
      show(h('p', {'class': 'sub', text: 'Looking it up…'}));
      api('POST', url + '/detect', {input: text}).then(function (r) { if (mine === seq) show(foundBox(r, text, choose, look, /^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(text))); },
        function (e) { if (mine === seq) show(h('div', {'class': 'found caution', role: 'alert'}, h('b', {'class': 't', text: 'Cannot look that up'}), h('p', {'class': 'sub', text: e.message}))); });
    };
    name.addEventListener('paste', function () { fast = true; });
    name.addEventListener('input', function () { choose(null); clearTimeout(timer); timer = setTimeout(look, fast ? 0 : 400); fast = false; });
    var send = function () {
      if (link.disabled || !pick) return;
      link.disabled = true; linkOut.setAttribute('role', 'status'); note(linkOut, 'Linking…', true);
      api('PUT', url, {repository: pick.repository, host: pick.host})
        .then(function () { location.reload(); }, function (e) { link.disabled = false; linkOut.setAttribute('role', 'alert'); note(linkOut, e.message); });
    };
    link.addEventListener('click', send);
    name.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') send(); });
    return h('div', null, h('p', {'class': 'linkrow'}, name, link), found, linkOut);
  };
  if (w.repository) {
    sec.appendChild(h('p', null, w.repository_url ? h('a', {href: w.repository_url, 'class': 'mono', text: w.repository}) : h('span', {'class': 'mono', text: w.repository}), ' ', hostBadge(host)));
    sec.appendChild(eventsRow(host, w.repository_events));
    // the routine that offers its new issues to the bots and reposts the stuck ones (#809): said once, linked, so a person can pause it
    if (w.issue_routine) sec.appendChild(h('p', {'class': 'sub'}, 'New issues are offered to the bots, and stuck ones are posted again, by ',
      h('a', {href: '/workspaces/' + encodeURIComponent(w.slug) + '#routines/' + w.issue_routine, text: 'this routine'}), '. Pause or delete it there.'));
    if (!canAct) { sec.appendChild(h('p', {'class': 'sub', text: 'Only a manager of this workspace, signed in on the board page, can change or unlink the repository.'})); return sec; }
    // Change opens the same field; Unlink asks first, since the workspace then has no repository for its bots and routines
    var change = h('details', {'class': 'repo-change'}, h('summary', {text: 'Change repository'}), linkForm('Link repository'));
    var unlink = h('button', {type: 'button', 'class': 'quiet danger', text: 'Unlink'}), ask = h('p', {'class': 'sub', hidden: ''});
    var yes = h('button', {type: 'button', 'class': 'quiet danger', text: 'Unlink ' + w.repository}), no = h('button', {type: 'button', text: 'Cancel'});
    ask.appendChild(document.createTextNode('The workspace stops using it: its bots read no repository from here, and the repository stays on ' + (host === 'github' ? 'GitHub' : 'the forge') + '. '));
    ask.appendChild(yes); ask.appendChild(document.createTextNode(' ')); ask.appendChild(no);
    unlink.addEventListener('click', function () { ask.hidden = false; unlink.hidden = true; no.focus(); });
    no.addEventListener('click', function () { ask.hidden = true; unlink.hidden = false; unlink.focus(); });
    yes.addEventListener('click', function () {
      yes.disabled = true; out.setAttribute('role', 'status'); note(out, 'Unlinking…', true);
      api('PUT', url, {repository: ''})
        .then(function () { location.reload(); }, function (e) { yes.disabled = false; out.setAttribute('role', 'alert'); note(out, e.message); });
    });
    sec.appendChild(change); sec.appendChild(h('p', null, unlink)); sec.appendChild(ask); sec.appendChild(out);
    return sec;
  }
  var btn = h('button', {type: 'button', text: 'Create repository', disabled: canAct ? null : '', title: canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
  btn.addEventListener('click', function () {
    btn.disabled = true; note(out, 'Asking the forge…', true);
    api('POST', url)
      .then(function () { location.reload(); }, function (e) { btn.disabled = false; note(out, e.message); });
  });
  sec.appendChild(h('p', {'class': 'sub', text: 'This workspace has no repository yet. The board creates an empty one on the forge, named after the workspace.'}));
  sec.appendChild(h('p', null, btn));
  if (!canAct) sec.appendChild(h('p', {'class': 'sub', text: 'Only a manager of this workspace, signed in on the board page, can create or link a repository.'}));
  sec.appendChild(h('p', {'class': 'sub', text: 'Or link one that exists: paste an address or type owner/name. The board works out whether it is on this fleet’s Forgejo or on GitHub.'}));
  sec.appendChild(linkForm('Link repository'));
  sec.appendChild(out);
  return sec;
}
function teamView(w) {
  var slot = h('div'); root.appendChild(slot);
  Promise.all([
    api('GET', '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge/team/agreement.md').then(function (d) { return d.document; }, function () { return null; }),
    proposalDocs(w),
    agreementRevision(w),
    api('GET', '/api/workspaces').then(function (d) { return d.moderator || {}; }, function () { return {}; })
  ]).then(function (r) {
    slot.appendChild(repositoryCard(w));
    slot.appendChild(agreementCard(w, r[0]));
    slot.appendChild(changeBox(w, r[0] ? r[0].revision : r[2], r[3]));
    if (r[1].length) slot.appendChild(proposalsView(w, r[0], r[1], r[2]));
    // The Bots section draws itself, and again after an action, in place instead of a page reload (#1068). One fetch, one failure rule:
    // the first draw falls back to an empty team and no machines; a later one keeps what is on the page.
    var box = h('div'), timers = [];
    slot.appendChild(box);
    var load = function () {
      return Promise.all([
        api('GET', '/api/workspaces/' + encodeURIComponent(w.slug) + '/team').then(function (d) { return d.team; }, function () { return null; }),
        api('GET', '/api/fleet').then(function (d) { return d.hosts; }, function () { return null; })
      ]).then(function (x) {
        var old = box.firstChild;
        if (old && (!x[0] || !x[1])) return;
        var v = rolesView(w, (x[0] || {roles: []}).roles || [], x[1] || [], soon);
        if (old && old.out && old.out.textContent) note(v.out, old.out.textContent, old.out.className === 'msg-ok');      // what the page says now
        box.replaceChildren(v);
      });
    };
    // After an action the keeper needs a few seconds: refresh a few times. One set of timers: a new action replaces the last one's,
    // and a section being typed in is left alone.
    var soon = function () {
      timers.forEach(clearTimeout);
      timers = [2500, 7000, 15000].map(function (ms) {
        return setTimeout(function () {
          var a = document.activeElement;
          if (a && a.closest && a.closest('section.roles') && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
          load();
        }, ms);
      });
    };
    load();
  });
}
// A proposed change to the agreement (#646): the admin bot saves the whole proposed text as team/proposals/<thread id>.md,
// with `<!-- base: <revision> -->` on its first line. The page, not the bot, computes the difference; only a human's Apply writes
// the agreement, with the text this page showed.
function parseProposal(body) {      // the one place the base revision is read; a missing or malformed one is no base
  var m = /^<!--\s*base:\s*(\d+)\s*-->[ \t]*\r?\n?/.exec(body);
  var crlf = function (t) { return t.replace(/\r\n/g, '\n'); };      // the server stores a Windows line ending as a newline
  return m ? {base: parseInt(m[1], 10), text: crlf(body.slice(m[0].length))} : {base: null, text: crlf(body)};
}
// The revision a first agreement is written over: 0 for a workspace that never had one, else the last revision of one that was deleted.
function agreementRevision(w) {
  return api('GET', '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge/team/agreement.md/history').then(function (d) {
    return d.revisions.reduce(function (m, x) { return Math.max(m, x.revision); }, 0);
  }, function () { return 0; });
}
// "Change the agreement" (#646): the words go to the workspace's General channel as a thread that mentions the admin bot, which
// drafts a proposal (the team-setup skill). Nothing changes until a human applies it on this tab.
function changeBox(w, rev, admin) {
  var canAct = !!(ME && w.can_manage && !w.archived);
  var sec = h('section', {'class': 'changebox'}, h('h2', {text: 'Change the agreement'}));
  if (!canAct) { sec.appendChild(h('p', {'class': 'sub', text: 'Only a manager of this workspace, signed in on the board page, can ask for a change.'})); return sec; }
  var text = h('textarea', {rows: '3', maxlength: '4000', 'aria-label': 'what should change', placeholder: 'For example: add a marketer who writes release notes, or: only ask security about security-sensitive changes'});
  var go = h('button', {type: 'submit', text: 'Draft it'}), out = h('p', {role: 'status'});
  var form = h('form', null, text, h('div', {'class': 'dlg-actions'}, go), out);
  if (!admin.handle || !admin.running) sec.appendChild(h('p', {'class': 'warn', text: admin.handle ? 'The admin bot @' + admin.handle + ' is stopped, so nobody will read the request until it runs.' : 'There is no admin bot, so nobody will read the request.'}));
  sec.appendChild(h('p', {'class': 'sub', text: 'Say what you want in plain words. The admin bot asks what it cannot guess, then saves a proposal here. Nothing changes until you apply it.'}));
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var words = text.value.trim(); if (!words) return;
    go.disabled = true;
    api('POST', '/api/messages', {channel: w.channel, body: 'Amendment request for ' + w.slug + ', agreement revision ' + rev + ':\n' + words + (admin.handle ? '\n\n@' + admin.handle : '')}).then(function (d) {
      var warn = (d.warnings || []).map(function (x) { return x.text || ('@' + x.mention + ' is ' + x.state + ', so nobody will read it yet.'); }).join(' ');
      out.className = 'msg-ok'; out.textContent = ''; out.appendChild(document.createTextNode('Asked. The conversation is in '));
      out.appendChild(h('a', {href: '/t/' + d.message.id, text: 'thread #' + d.message.id})); out.appendChild(document.createTextNode('.' + (warn ? ' ' + warn : '')));
      text.value = ''; go.disabled = false;
    }).catch(function (e) { go.disabled = false; note(out, e.message); });
  });
  sec.appendChild(form);
  return sec;
}
function proposalDocs(w) {
  var base = '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge/';
  return api('GET', '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge').then(function (d) {
    var docs = d.documents.filter(function (x) { return /^team\/proposals\/\d+\.md$/.test(x.path); });
    return Promise.all(docs.map(function (x) {
      return api('GET', base + x.path).then(function (r) {
        var q = parseProposal(r.document.body);
        return {path: x.path, tid: parseInt(x.path.replace(/\D/g, ''), 10), revision: r.document.revision, author: r.document.author, base: q.base, text: q.text};
      });
    })).then(function (list) { return list.sort(function (a, b) { return b.tid - a.tid; }); });      // newest first
  }, function () { return []; });
}
/*DIFF*/
function diffView(oldText, newText) {
  var pre = h('pre', {'class': 'diff', tabindex: '0', 'aria-label': 'what the proposal changes'});
  diffParts(oldText, newText).forEach(function (l) {
    if (l.t === 'gap') pre.appendChild(h('span', {'class': 'gap', text: '…\n'}));
    else pre.appendChild(h('span', {'class': l.t, text: diffLine(l) + '\n'}));
  });
  return pre;
}
function threadReply(w, tid, text) {      // the outcome, in the proposal's own thread, as the person who pressed the button
  return api('GET', '/api/messages/' + tid).then(function (d) {
    if (!w.channels.some(function (c) { return c.slug === d.message.channel; })) throw new Error('Thread #' + tid + ' is not in this workspace, so nothing was written or posted.');
    return api('POST', '/api/messages', {channel: d.message.channel, reply_to: tid, body: text});
  });
}
function proposalsView(w, doc, proposals, goneRev) {
  var canAct = !!(ME && w.can_manage && !w.archived), base = '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge/';
  var sec = h('section', {'class': 'proposals'}, h('h2', null, 'Proposed changes', h('small', {text: String(proposals.length)})));
  if (proposals.length > 1) sec.appendChild(h('p', {'class': 'sub', text: 'Applying one proposal makes the others out of date: they were drafted against the revision before it, and can only be rejected.'}));
  if (!canAct) sec.appendChild(h('p', {'class': 'sub', text: 'Only a manager of this workspace, signed in on the board page, can apply or reject.'}));
  proposals.forEach(function (p) {
    var rev = doc ? doc.revision : goneRev, stale = p.base === null || p.base !== rev, hidden = p.text.search(HIDDEN) >= 0, out = h('p', {role: 'status'});
    var card = h('div', {'class': 'proposal'},
      h('h3', null, h('a', {href: '/t/' + p.tid, text: 'Proposal from thread #' + p.tid}), p.author ? h('small', {text: ' saved by @' + p.author}) : null),
      h('p', {'class': 'sub'}, 'The admin bot explains it in ', h('a', {href: '/t/' + p.tid, text: 'its thread'}), '.'));
    card.appendChild(diffView(doc ? doc.body.replace(/\r\n/g, '\n') : '', p.text));      // an agreement stored before CRLF was normalised
    if (stale) card.appendChild(h('p', {'class': 'warn', text: p.base === null ? 'It names no revision it was drafted against, so it cannot be applied. Reject it and ask for a new one.'
      : 'Out of date: it was drafted against revision ' + p.base + ', and the agreement is at revision ' + rev + '. It can only be rejected.'}));
    if (hidden) card.appendChild(h('p', {'class': 'warn', text: 'The proposal contains characters a reader cannot see (shown as <U+…> in the difference). It cannot be applied: reject it and ask for a clean one.'}));
    if (doc && /^\|\s*Role\s*\|/mi.test(doc.body) && !/^\|\s*Role\s*\|/mi.test(p.text))
      card.appendChild(h('p', {'class': 'warn', text: 'The agreement has a Roles table and this proposal has none. Applying it would remove the roles the Team tab reads.'}));
    var apply = h('button', {type: 'button', text: 'Apply', disabled: canAct && !stale && !hidden ? null : '', title: canAct ? (stale ? 'Out of date' : hidden ? 'Has invisible characters' : null) : 'Only a manager of this workspace, signed in on the board page'});
    var reject = h('button', {type: 'button', 'class': 'quiet danger', text: 'Reject', disabled: canAct ? null : ''});
    var drop = function () { return api('DELETE', base + p.path, {base_revision: p.revision, reason: 'applied or rejected'}); };
    apply.addEventListener('click', function () {
      apply.disabled = reject.disabled = true;
      // read both again at press time: what is written is what this page showed, or nothing
      Promise.all([api('GET', base + p.path), api('GET', base + 'team/agreement.md').catch(function () { return agreementRevision(w).then(function (n) { return {document: {revision: n}}; }); })]).then(function (r) {
        var q = parseProposal(r[0].document.body);
        if (q.text !== p.text || q.base !== p.base || r[1].document.revision !== rev) { note(out, 'The proposal or the agreement changed since this page loaded. Reload to see the current difference.'); return; }
        if (q.text.search(HIDDEN) >= 0) { note(out, 'The proposal contains invisible characters and cannot be applied.'); return; }
        return api('GET', '/api/messages/' + p.tid).then(function (m) {
          if (!w.channels.some(function (c) { return c.slug === m.message.channel; })) throw new Error('Thread #' + p.tid + ' is not in this workspace, so nothing was written.');
        }).then(function () { return api('PUT', base + 'team/agreement.md', {body: p.text, base_revision: rev, reason: 'Applied the proposal from thread ' + p.tid, sources: [String(p.tid)]}); })
          .then(function (d) { return threadReply(w, p.tid, 'Applied. The team agreement is now revision ' + d.document.revision + '.'); })
          .then(drop).then(function () { note(out, 'Applied.', true); setTimeout(function () { location.reload(); }, 1500); });
      }).catch(function (e) { apply.disabled = reject.disabled = false; note(out, e.message + (/revision|409/.test(e.message) ? ' Someone changed the agreement: reload and ask the admin bot for a new proposal.' : '')); });
    });
    reject.addEventListener('click', function () {
      dialog('Reject the proposal', [h('p', {text: 'Reject the proposal from thread #' + p.tid + '? The agreement stays as it is, and the thread is told.'})], [{text: 'Reject', danger: true, run: function (el, close, fail) {
        el.disabled = true;
        threadReply(w, p.tid, 'Rejected. The team agreement is unchanged.').then(drop).then(function () { close(); location.reload(); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
    });
    card.appendChild(h('div', {'class': 'dlg-actions'}, reject, apply)); card.appendChild(out); sec.appendChild(card);
  });
  return sec;
}
function agreementCard(w, doc) {
  if (!doc) return h('section', null, h('h2', {text: 'Team agreement'}), h('p', {'class': 'sub', text: 'This workspace has no team agreement yet. Bots work without one, and nothing says who reviews or who merges.'}));
  var open = false, box = h('div', {'class': 'agr'}), more = h('button', {type: 'button', 'class': 'quiet', 'aria-expanded': 'false', text: 'Read the whole agreement'});
  doc.body.split(/\n(?=#+ )/).forEach(function (part) {
    var m = part.match(/^#+ +(.*)\n?([\s\S]*)$/); if (!m || /^team agreement$/i.test(m[1].trim()) && !m[2].trim() || /^roles$/i.test(m[1].trim())) return;      // the Roles table is the bots list below
    box.appendChild(h('h4', {text: m[1].trim()})); box.appendChild(h('div', {'class': 'agr-text', text: m[2].trim()}));
  });
  box.classList.add('short');
  more.addEventListener('click', function () { open = !open; box.classList.toggle('short', !open); more.setAttribute('aria-expanded', String(open)); more.textContent = open ? 'Show less' : 'Read the whole agreement'; });
  return h('section', null, h('h2', null, 'Team agreement', h('small', {text: 'revision ' + doc.revision + (doc.author ? ', last edited by ' + doc.author : '') + (doc.created_at ? ', ' + doc.created_at.slice(0, 10) : '')})), box, more);
}
/*AGO*/
/*COUNT*/
// A modal dialog: a title, some nodes, buttons. Escape and the Cancel button close it, and focus returns to what opened it.
function dialog(title, nodes, buttons) {
  var opener = document.activeElement, ov = h('div', {'class': 'ovl'}), box = h('div', {'class': 'dlg', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'dlgt'});
  var close = function () { document.removeEventListener('keydown', onKey); ov.remove(); if (opener && opener.focus) opener.focus(); };
  var err = h('p', {'class': 'msg-err', role: 'alert'});
  // Escape closes; Tab stays inside the dialog (aria-modal does not do that by itself)
  var onKey = function (ev) {
    if (ev.key === 'Escape') { close(); return; }
    if (ev.key !== 'Tab') return;
    var f = Array.prototype.filter.call(box.querySelectorAll('button, select, input, a[href]'), function (x) { return !x.disabled && !x.hidden; });
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1];
    if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
    else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
    else if (!box.contains(document.activeElement)) { ev.preventDefault(); first.focus(); }
  };
  box.appendChild(h('h3', {id: 'dlgt', text: title}));
  nodes.forEach(function (n) { box.appendChild(n); });
  box.appendChild(err);
  var cancel = h('button', {type: 'button', 'class': 'quiet', text: 'Cancel'});
  var row = h('div', {'class': 'dlg-actions'}, cancel);
  cancel.addEventListener('click', close);
  var fail = function (msg) { err.textContent = msg; };      // an error stays in the dialog, where the person is looking
  buttons.forEach(function (bt) {
    var el = h('button', {type: 'button', 'class': bt.danger ? 'danger' : '', text: bt.text});
    el.addEventListener('click', function () { err.textContent = ''; bt.run(el, close, fail); });
    row.appendChild(el);
    if (bt.init) bt.init(el);
  });
  box.appendChild(row); ov.appendChild(box); root.appendChild(ov);      // inside the page, so its button rules reach the dialog
  ov.addEventListener('click', function (ev) { if (ev.target === ov) close(); });
  document.addEventListener('keydown', onKey);
  // a destructive dialog starts on Cancel, so Enter does not delete
  var danger = buttons.some(function (bt) { return bt.danger; });
  (danger ? cancel : box.querySelector('select, input') || row.lastChild).focus();
  return close;
}
// Where a bot runs (#877, docs/runtime-choice.md): the choice, what its machine must allow, and the reason and apps a bot needs on the
// machine. The machine's state is said in words, not a greyed control: the choice stays clickable and the box says what blocks it.
// o: {handle, now ('container' or 'host'), box() the machine's /api/fleet row, harness() the harness, onchange()}. It returns the
// node, ready() (may the form be sent), changed(), values() (what the API takes) and update(), for the form to call when the machine changes.
function runsPart(o) {
  var choice = o.now || 'container', box = {}, why = h('input', {type: 'text', maxlength: '200', 'aria-label': 'why it needs the machine'});
  var count = h('span', {'class': 'dim', text: '0 / 200'}), gate = h('div', {'class': 'runs-gate'}), norun = h('p', {'class': 'sub', hidden: ''});
  var group = 'runs-' + (o.handle || 'new'), picks = {};
  var pick = function (v, title, note) {
    var i = h('input', {type: 'radio', name: group, value: v}); picks[v] = i;
    i.addEventListener('change', function () { choice = v; update(); });
    return h('label', {'class': 'check'}, i, h('span', null, h('b', {text: title}), ' ', h('span', {'class': 'dim', text: note})));
  };
  var fieldset = h('fieldset', {'class': 'runs'}, h('legend', {text: 'Runs'}),
    pick('container', 'In a container', 'Walled off from the machine. The default.'),
    pick('host', 'On this machine', 'Outside a container: it can read the user\'s files, tokens and screen.'));
  var appsBox = h('div', {'class': 'form apps', role: 'group', 'aria-label': 'apps it uses'});
  var fields = h('div', null, h('label', null, 'Why it needs the machine ', count, why), h('p', {'class': 'sub', text: 'The apps it uses'}), appsBox);
  var note = h('p', {'class': 'sub', hidden: ''}), block = h('p', {'class': 'warn', hidden: ''});
  var hostPart = h('div', null, gate, fields);
  var node = h('div', {'class': 'runs-part'}, fieldset, norun, hostPart, note, block);
  var noRuntime = function () { return !!(box.runtime && box.runtime.setting === 'host'); };
  var gateOk = function () { return !!box.reporting && box.host_bots === true && box.host_consent !== 'none'; };      // a machine that has not agreed is not offered the host (#1014)
  var row = function (state, cls, text) { return h('li', null, h('b', {'class': cls, text: state}), ' ' + text); };
  function update() {
    box = o.box() || {};
    var name = box.name || 'the machine', none = noRuntime();
    fieldset.hidden = none; norun.hidden = !none; hostPart.hidden = none || choice !== 'host';
    norun.textContent = none ? 'Every bot on ' + name + ' runs on the machine, because ' + name + ' has no container runtime. There is nothing to choose.' : '';
    Object.keys(picks).forEach(function (v) { picks[v].checked = v === choice; });
    gate.textContent = '';
    var rows = [];
    if (!box.reporting) rows.push(row('unknown', 'warn', name + ' is not reporting, so its host-bots switch and its apps are not known.'));
    else if (box.host_bots !== true) rows.push(row('off', 'warn', 'Host bots are off on ' + name + '. A human turns them on, on the Machines page.'));
    else rows.push(row('on', '', 'Host bots are on.'));
    if (box.reporting && box.host_bots === true && box.host_consent === 'none') rows.push(row('no', 'warn', name + ' has not agreed to run bots directly. On it, run bot_board host-bots on, then come back here. The board cannot do it for the machine.'));
    else if (box.reporting && box.host_bots === true && box.host_consent === 'all') rows.push(row('yes', '', name + ' has agreed: bots may run directly on it.'));
    if (o.handle && box.reporting && gateOk()) {
      var low = function (x) { return String(x).toLowerCase(); };
      rows.push(!Array.isArray(box.host_allowed) ? row('unknown', 'dim', 'whether ' + name + ' lists @' + o.handle + ': shown to signed-in humans.')
        : box.host_allowed.map(low).indexOf(low(o.handle)) >= 0 || box.host_allowed.indexOf('*') >= 0 ? row('yes', '', name + (box.host_allowed.indexOf('*') >= 0 ? ' allows every bot, @' + o.handle + ' included.' : ' lists @' + o.handle + '.'))
        : row('no', 'warn', 'Add the line ' + o.handle + ' to ~/.config/bot_board/host-bots-allowed on ' + name + '. Until then the bot runs in a container.'));
    }
    gate.appendChild(h('ul', {'class': 'req'}, rows));
    fields.hidden = !gateOk();
    appsBox.textContent = '';
    var apps = (box.apps || []).filter(function (a) { return a && a.name; });
    apps.forEach(function (a) { appsBox.appendChild(h('label', {'class': 'check'}, h('input', {type: 'checkbox', value: a.name}), ' ' + a.name + ' ' + (a.version || ''))); });
    if (!apps.length) appsBox.appendChild(h('span', {'class': 'dim', text: /^Darwin/.test(box.os || '') ? 'none found in /Applications' : 'none reported by this machine'}));
    var texts = [];
    if (!o.handle && !none && choice === 'host' && gateOk() && box.host_consent !== 'all') texts.push('After you start it, ' + name + ' must also allow this bot: add its handle as one line in ~/.config/bot_board/host-bots-allowed there. The Team tab shows the handle once the bot exists. Until then it runs in a container.');
    if (!none && choice === 'container' && /^Darwin/.test(box.os || '') && o.harness && o.harness() === 'claude')
      texts.push('A claude bot in a container on a Mac needs the fleet secret CLAUDE_CODE_OAUTH_TOKEN: a container cannot read the Keychain login. Set it on the Configuration page.');
    note.hidden = !texts.length; note.textContent = texts.join(' ');
    // the state lines above say what blocks it; this one says only what is missing from the form
    var why_ = !none && choice === 'host' && gateOk() && !why.value.trim() ? 'Say why it needs the machine.' : '';
    block.hidden = !why_; block.textContent = why_ ? 'Waiting: ' + why_ : '';
    if (o.onchange) o.onchange();
  }
  function ready() { return noRuntime() || choice !== 'host' || (gateOk() && why.value.trim().length > 0); }
  why.addEventListener('input', function () { count.textContent = why.value.length + ' / 200'; update(); });
  update();
  return {node: node, update: update, ready: function () { return ready(); }, changed: function () { return !noRuntime() && choice !== o.now; },
    values: function () {
      if (noRuntime()) return {};
      if (choice !== 'host') return {runs: 'container'};
      return {runs: 'host', host_reason: why.value.trim(),
              host_apps: Array.prototype.filter.call(appsBox.querySelectorAll('input'), function (i) { return i.checked; }).map(function (i) { return i.value; })};
    }};
}
// A host bot's block (#733, from the bots page's #595): how it runs, who set it and when, why, whether its machine listed it, its apps
// (a warning for one the machine does not have), and the two things a manager does: edit the reason and apps, move it back to a container.
function hostBlock(b, ctx) {
  var box = (ctx.allHosts || []).filter(function (x) { return x.name === b._host; })[0] || {}, silent = !box.reporting, url = '/api/fleet/bots/' + encodeURIComponent(b.handle) + '/host';
  var lc = function (x) { return String(x).toLowerCase(); };
  var hidden = !silent && !Array.isArray(box.host_allowed);       // the list is for signed-in humans (#927): without it, whether the machine listed the bot is unknown, not no
  var listed = silent || hidden || box.host_allowed.map(lc).indexOf(lc(b.handle)) >= 0 || box.host_allowed.indexOf('*') >= 0;      // a line * allows every bot (#1014)
  var found = {}; (box.apps || []).forEach(function (a) { if (a && a.name) found[lc(a.name)] = a.version || ''; });
  var runs = b.on_host && b.runmode === 'host' ? 'on its machine, outside a container' : b.on_host ? 'in a container now, and on its machine from its next start'
    : 'in a container (its machine\'s host switch is off, or it moved)';
  var d = h('div', {'class': 'd-host'}, h('h4', {text: 'Runs on the host'}));
  d.appendChild(h('div', {'class': 'd-facts'}, h('span', null, 'runs ', h('b', {text: runs})),
    h('span', null, 'set by ', h('b', {text: b.host_by || '?'}), b.host_at ? ' ' + ago(b.host_at) : ''),
    silent ? h('span', {'class': 'warn'}, 'its machine is not reporting, so whether it is listed and which apps it has are not known')
           : hidden ? h('span', {'class': 'dim'}, 'whether the machine listed it is shown to signed-in humans')
           : listed ? h('span', null, 'listed in the machine\'s host-bots-allowed file ', h('b', {text: 'yes'})) : null));
  if (!listed) d.insertBefore(h('p', {'class': 'warn'}, 'Waiting for you: add the line ', h('b', {text: b.handle}), ' to ~/.config/bot_board/host-bots-allowed on the machine, or run bot_board host-bots on there to allow every bot.'), d.firstChild.nextSibling);
  d.appendChild(h('p', {'class': 'sub clamp'}, h('b', {text: 'Why it needs the host: '}), b.host_reason || ''));
  if ((b.host_apps || []).length) d.appendChild(h('ul', {'class': 'd-apps'}, b.host_apps.map(function (n) {
    var v = found[lc(n)];
    return silent ? h('li', null, n) : v === undefined ? h('li', {'class': 'warn'}, n + ' ', h('b', {text: (/^Darwin/.test(box.os || '') ? 'not found in /Applications on this Mac' : 'not reported by this machine')})) : h('li', null, n + ' ', h('b', {text: v}));
  })));
  var acts = h('div', {'class': 'd-acts'});
  var act = function (text, fn, cls) {
    var el = h('button', {type: 'button', 'class': cls || 'quiet', text: text, disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
    el.addEventListener('click', fn); acts.appendChild(el);
  };
  act('edit why and apps…', function () {
    var why = h('input', {type: 'text', maxlength: '200', 'aria-label': 'why it needs the host'}), apps = h('input', {type: 'text', 'aria-label': 'apps'});
    why.value = b.host_reason || ''; apps.value = (b.host_apps || []).join(', ');
    dialog('Host details of @' + b.handle, [h('label', null, 'Why does it need the host? One line.', why), h('label', null, 'The apps it uses, separated by commas', apps)],
      [{text: 'Save', run: function (el, close, fail) {
        el.disabled = true;
        api('PUT', url, {reason: why.value.trim(), apps: apps.value.split(',').map(function (x) { return x.trim(); }).filter(Boolean)})
          .then(function () { close(); ctx.said('Host details of @' + b.handle + ' saved.', true); ctx.again(); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  d.appendChild(acts);
  return d;
}
// Stopping or killing a bot that holds open threads asks what happens to them (#733): hand them off once it has stopped (the default,
// since a stopped bot that keeps its threads holds them from everyone, #217), keep them, or retire it (#167). The API takes
// `threads: handoff|retire`; keep sends nothing.
function stopDialog(b, kill, ctx) {
  var n = b.open_threads || 0, name = 'threads-' + b.handle, verb = kill ? 'Kill' : 'Stop';
  var opt = function (v, label, note, on) {
    var i = h('input', {type: 'radio', name: name, value: v}); if (on) i.checked = true;
    return h('label', {'class': 'check'}, i, ' ', h('b', {text: label}), ' ', h('span', {'class': 'dim', text: note}));
  };
  var opts = [opt('handoff', 'Hand them off', 'released once it has stopped; the next bot that watches claims each', true),
              opt('keep', 'Keep them', 'for a planned restart or a move; nobody else can pick them up meanwhile'),
              opt('retire', 'Retire', 'hand them off, and drop it from the stopped list')];
  var intro = '@' + b.handle + ' holds ' + n + ' open thread' + (n === 1 ? '' : 's') + '. What should happen to ' + (n === 1 ? 'it' : 'them') + ' when it stops?';
  dialog(verb + ' @' + b.handle + '?', [h('p', {text: intro})].concat(kill ? [h('p', {'class': 'warn', text: 'Kill stops it now: the run it is in is cut short and its reply is lost.'})] : [], opts),
    [{text: verb, danger: !!kill, run: function (el, close, fail) {
      var choice = opts.map(function (l) { return l.firstChild; }).filter(function (i) { return i.checked; })[0].value;
      var body = {host: b._host, run: false, harness: b.harness || null};
      if (kill) body.kill = true;
      if (choice !== 'keep') body.threads = choice;
      el.disabled = true;
      api('PUT', '/api/fleet/bots/' + encodeURIComponent(b.handle), body)
        .then(function () { close(); ctx.said(verb + ' asked for @' + b.handle + (choice === 'keep' ? ', keeping its threads.' : choice === 'retire' ? ', handing its threads off and retiring it.' : ', handing its threads off.'), true); ctx.again(); })
        .catch(function (e) { el.disabled = false; fail(e.message); });
    }}]);
}
// The switch for how a bot takes new threads, after the board has taken the change (#1002). It acts at once, on the board's own data, so the drawer
// is not reloaded (a reload closed it and the confirmation was out of view): the switch, the fact line and a note beside it change in place.
function claimsChanged(b, to, sw, fact, say) {
  b.claims = to;
  sw.setAttribute('aria-checked', String(to === 'open'));
  fact.textContent = to === 'mentioned' ? 'no, works when mentioned' : 'yes';
  say.textContent = to === 'open' ? 'Now takes new work.' : 'Now works only when a thread mentions it.';
}
// Model and effort (#1049, docs/model-and-usage.md). The lists come from the board's one route (GET /api/fleet/models), read once; a harness the
// board does not set says so, and nothing reads "default" as if the board knew which model that is.
var MODELS = null;
function harnessModels() { return MODELS ? Promise.resolve(MODELS) : api('GET', '/api/fleet/models').then(function (r) { MODELS = r.harnesses || {}; return MODELS; }); }
// What the "Model and thinking" cell of the bots table says (#1135), as data the page draws: {codex: true} for a harness the board does not set (one sentence,
// no button), else {l1, tag1, l2, tag2, unknown}. Where the board does not know the model it says so, and a launcher's report is "last run, 3 h ago"
// (always with its age: "last run, 3 h ago"), never "default" alone.
function modelCell(b, up, human) {
  var m = b.model || {}, harness = b.harness || 'its harness';
  if (!m.sets) return {fixed: harness + ' chooses', note: 'The board does not set the model for ' + harness + '.'};
  var out = {l1: '', tag1: '', l2: '', tag2: '', unknown: false, l2unknown: false};
  if (m.model) { out.l1 = m.model; out.tag1 = m.own_model && m.own_model === m.model ? 'set for this bot' : 'from the role'; }
  else if (m.last_model) { out.l1 = m.last_model; out.tag1 = 'last run, ' + ago(m.last_at); }
  // the board gives a launcher's last-reported model to a signed-in person only (#1135), so a visitor is told that, not that nothing was reported
  else { out.l1 = human ? 'No model reported yet' : 'Sign in to see the last model'; out.unknown = true; }
  if (!m.efforts_offered) out.l2 = harness + ' has no thinking level';
  else if (m.effort) { out.l2 = 'Thinking: ' + m.effort; out.tag2 = m.own_effort && m.own_effort === m.effort ? 'set for this bot' : 'from the role'; }
  else { out.l2 = 'Thinking: its harness decides'; out.l2unknown = true; }
  return out;
}
function modelCellNode(b, up, ctx) {
  var c = modelCell(b, up, !!ME), name = '@' + b.handle;
  if (c.fixed) return h('span', {'class': 'mcell fixed'}, h('b', {text: c.fixed}), h('span', {'class': 'l2', text: c.note}));
  var l1 = c.unknown ? h('span', {'class': 'unk', text: c.l1}) : h('span', null, h('b', {text: c.l1}), ' ', h('span', {'class': 'src', text: c.tag1}));
  var l2 = h('span', {'class': 'l2'}, c.l2, c.tag2 ? ' ' : '', c.tag2 ? h('span', {'class': 'src', text: c.tag2}) : '');
  var el = h('button', {type: 'button', 'class': 'mcell', 'aria-label': 'Model and thinking of ' + name + ': ' + c.l1 + ', ' + c.l2 + '. Change it.',
                        disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'}, l1, l2);
  el.addEventListener('click', function () { modelDialog(b, '/api/fleet/bots/' + encodeURIComponent(b.handle), ctx); });
  return el;
}
// The two fields for a harness: a model (the harness's own names as a list, "Another model…" for a typed one) and a thinking level (only where the
// harness takes one). spec: the harness's row of the table. It returns the node and values() ({model, effort}, null for "not set").
function modelPick(spec, harness, model, effort) {
  var aliases = spec.aliases || [], other = h('input', {type: 'text', maxlength: '100', 'aria-label': 'model name', autocomplete: 'off', placeholder: spec.model_hint || 'model name'});
  var node = h('div', {'class': 'form'}), sel = null, ef = null, OTHER = '__other__';
  if (aliases.length) {
    var opts = [h('option', {value: '', text: 'Let the harness decide'})].concat(aliases.map(function (x) { return h('option', {value: x, text: x}); }));
    if (model && aliases.indexOf(model) < 0) opts.push(h('option', {value: model, text: model}));
    opts.push(h('option', {value: OTHER, text: 'Another model…'}));
    sel = h('select', {'aria-label': 'model'}, opts);
    sel.value = model || '';
    other.hidden = true;
    sel.addEventListener('change', function () { other.hidden = sel.value !== OTHER; if (!other.hidden) other.focus(); });
    node.appendChild(h('label', null, 'Model ', sel)); node.appendChild(other);
  } else { other.value = model || ''; other.setAttribute('aria-label', 'model'); node.appendChild(h('label', null, 'Model ', other)); }
  if ((spec.efforts || []).length) {
    ef = h('select', {'aria-label': 'thinking'}, [h('option', {value: '', text: 'Let the harness decide'})].concat(spec.efforts.map(function (x) { return h('option', {value: x, text: x}); })));
    ef.value = effort || '';
    node.appendChild(h('label', null, 'Thinking ', ef));
  } else node.appendChild(h('div', {'class': 'found'}, h('b', {'class': 't', text: 'Thinking'}), harness + ' has no thinking level.'));
  return {node: node, values: function () {
    var m = sel && sel.value !== OTHER ? sel.value : other.value.trim();
    return {model: m || null, effort: ef && ef.value || null};
  }};
}
// Two radios: the role's default, or a choice for this bot only. `mk(chosen)` is called when the choice changes, with 'role' or 'own'.
function roleOrOwn(name, roleTitle, roleNote, ownTitle, own, onchange) {
  var radio = function (v, title, note) {
    var i = h('input', {type: 'radio', name: name, value: v}); if (v === own) i.checked = true;
    i.addEventListener('change', function () { onchange(v); });
    return h('label', {'class': 'opt'}, i, h('span', null, h('b', {text: title}), h('span', {'class': 'dim', text: ' ' + note})));
  };
  return h('fieldset', null, h('legend', {text: 'Use'}), radio('role', roleTitle, roleNote), radio('own', ownTitle, 'Choose below.'));
}
function modelDialog(b, url, ctx) {
  var m = b.model || {}, name = '@' + b.handle;
  if (!m.sets) {
    dialog('Model of ' + name, [h('p', {'class': 'sub', text: name + ' runs ' + (b.harness || 'a harness') + '. The board does not set the model or the thinking level of a ' + (b.harness || 'this') + ' bot, so there is nothing to change here. Change it in ' + (b.harness || 'the harness') + ' on its machine.'})], []);
    return;
  }
  harnessModels().then(function (t) {
    var spec = t[b.harness] || {efforts: [], aliases: []}, chosen = (m.own_model || m.own_effort) ? 'own' : 'role', pick = modelPick(spec, b.harness, m.own_model || m.model, m.own_effort || m.effort);
    var follows = (m.follows || 0) + ' bot' + (m.follows === 1 ? '' : 's') + ' follow' + (m.follows === 1 ? 's' : '') + ' it';
    var roleWords = [m.role_model || 'harness decides'].concat(m.role_effort ? ['thinking ' + m.role_effort] : []).join(', ') + '. ' + follows.charAt(0).toUpperCase() + follows.slice(1) + '.';
    var show = function (v) { chosen = v; pick.node.hidden = v === 'role'; };
    var radios = roleOrOwn('mdl-' + b.handle, 'The same as every ' + (m.role || 'role') + ' bot', roleWords, 'Only for ' + name, chosen, show);
    show(chosen);
    var now = [m.model || 'the harness decides'].concat(m.effort ? ['thinking ' + m.effort] : []).join(', ');
    dialog('Model and thinking of ' + name, [h('p', {'class': 'sub', text: 'Now: ' + now + '. It uses a change from its next run. A run in progress finishes as it is.'}), radios, pick.node],
      [{text: 'Change', run: function (el, close, fail) {
        var v = chosen === 'role' ? {model: null, effort: null} : pick.values();
        if (chosen === 'own' && !v.model && !v.effort) { fail('Pick a model or a thinking level, or choose the role\'s default.'); return; }
        el.disabled = true;
        api('PUT', url + '/model', v).then(function () { close(); ctx.said('Model and thinking of ' + name + ' changed. It uses them from its next run.', true); ctx.again(); })
          .catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  }).catch(function (e) { ctx.said('The model lists did not load: ' + e.message, false); });
}
// A bot's drawer (#18527): facts, the threads it holds, and one action for each thing a manager changes. Each calls the endpoint the
// bots page used, and asks again before anything that cannot be undone.
function drawer(b, up, ctx) {
  var st = b.state || {}, w = ctx.w, d = h('div', {'class': 'drawer-body'});
  var facts = [['session', b.session_started ? 'started ' + ago(b.session_started) : ''], ['launcher', b.launcher || ''], ['last run', b.last_run ? ago(b.last_run) : ''],
               ['last post', b.last_post ? ago(b.last_post) : ''], ['role', b.profile || 'none'], ['channels', (b.channels || []).length ? b.channels.map(function (c) { return '#' + c; }).join(', ') : 'any'],
               ['takes new work', b.claims === 'mentioned' ? 'no, works when mentioned' : 'yes'],
               ['runs', b.runs === 'host' ? 'on the machine' : b.runs === 'container' ? 'in a container' : 'where its machine says']].filter(function (x) { return x[1]; });
  var why = [b.problem, st.reason, up ? b.health : ''].filter(Boolean);
  why.forEach(function (t) { d.appendChild(h('p', {'class': 'warn', text: t})); });      // what is wrong comes first
  var takesFact = null;      // the "takes new work" value, changed in place by its switch
  d.appendChild(h('div', {'class': 'd-facts'}, facts.map(function (x) { var v = h('b', {text: x[1]}); if (x[0] === 'takes new work') takesFact = v; return h('span', null, x[0] + ' ', v); })));
  // the message cursor (#1022): the one its launcher saved beside the board's latest message, with a warning when the bot is ahead of the
  // board (it then skips every message until the board catches up); read when the drawer is built, and again by the dialog
  var curLine = h('p', {'class': 'sub', role: 'status'});
  d.appendChild(curLine);
  var showCursor = function (c) {
    curLine.className = c.ahead ? 'warn' : 'sub';
    curLine.textContent = c.saved === null || c.saved === undefined ? '' :
      'Message cursor ' + c.saved + ', the board is at ' + c.board + '.' + (c.ahead ? ' The bot is ahead of the board, so it skips new messages until the board reaches ' + c.saved + '. Use message cursor… to repair it.' : '') +
      (c.state === 'asked' ? ' A move is asked and not yet passed to the machine.' : c.state === 'queued' || c.state === 'applied' ? ' ' + c.said + '.' : '');
    return c;
  };
  api('GET', '/api/fleet/bots/' + encodeURIComponent(b.handle) + '/cursor').then(showCursor).catch(function () {});
  var vtext = function (label, v, dflt) { return h('p', {'class': 'sub clamp'}, h('b', {text: label + ': '}), v ? v : h('span', {'class': 'dim', text: 'the fleet default, until set'})); };
  d.appendChild(vtext('Voice', b.voice)); d.appendChild(vtext('Personality', b.personality));
  var held = b.open_threads || 0, list = b.open_thread_list || [];
  if (held) {
    var ul = h('ul', {'class': 'd-threads'}, list.slice(0, 3).map(function (t) { return h('li', null, h('a', {href: '/t/' + t.thread_id, text: '#' + t.channel + ' · ' + (t.title || '(untitled)')}), ' ', h('span', {'class': 'dim', text: ago(t.last_at)})); }));
    if (held > Math.min(list.length, 3)) ul.appendChild(h('li', {'class': 'dim', text: 'and ' + (held - Math.min(list.length, 3)) + ' more'}));
    d.appendChild(h('p', {'class': 'sub', text: 'Holds ' + held + ' open thread' + (held === 1 ? '' : 's') + ':'})); d.appendChild(ul);
  }
  var url = '/api/fleet/bots/' + encodeURIComponent(b.handle), acts = h('div', {'class': 'd-acts'});
  var act = function (text, fn, cls) {
    var el = h('button', {type: 'button', 'class': cls || 'quiet', text: text, disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
    el.addEventListener('click', fn); acts.appendChild(el); return el;
  };
  var done = function (close, text) { close(); ctx.said(text, true); ctx.again(); };
  act('where it runs…', function () {
    var box = (ctx.allHosts || []).filter(function (x) { return x.name === b._host; })[0] || {};
    var now = b.runs || (box.runtime && box.runtime.setting === 'host' ? 'host' : 'container'), go = null;
    var part = runsPart({handle: b.handle, now: now, box: function () { return box; }, harness: function () { return b.harness; },
      onchange: function () { if (go) go.disabled = !(part.changed() && part.ready()); }});
    dialog('Where @' + b.handle + ' runs', [h('p', {'class': 'sub', text: 'Now: ' + (now === 'host' ? 'on the machine' : 'in a container') + ' on ' + b._host + '.'}), part.node,
      h('p', {'class': 'sub', text: '@' + b.handle + ' starts a new harness session and rereads its rules. Its checkout stays. The keeper applies the change when the bot is idle, so a run in progress finishes first.'})],
      [{text: 'Change where it runs', init: function (el) { go = el; el.disabled = true; }, run: function (el, close, fail) {
        el.disabled = true;
        var want = b.want === 'running' || (!b.want && botUp(b));      // the change must not start or stop it
        api('PUT', url, Object.assign({host: b._host, run: want, harness: b.harness || null}, part.values()))
          .then(function () { done(close, 'Asked for @' + b.handle + ' to run ' + (part.values().runs === 'host' ? 'on the machine' : 'in a container') + '. It starts a new session when it is idle.'
            + (part.values().runs === 'host' && box.runtime && box.runtime.setting !== 'host' ? ' The machine must also list @' + b.handle + ' in its host-bots-allowed file, or have agreed for every bot (bot_board host-bots on there); until then the bot waits and says so here and on the Machines page.' : '')); })
          .catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  act('role…', function () {
    var sel = h('select', {'aria-label': 'profile'}), fresh = h('input', {type: 'checkbox', id: 'dfresh'});
    api('GET', '/api/profiles').then(function (r) { r.profiles.forEach(function (x) { var o = h('option', {value: x.name, text: x.name}); if (x.name === (b.profile || '')) o.selected = true; sel.appendChild(o); }); });
    dialog('Role of @' + b.handle, [h('p', {'class': 'sub', text: 'The profile it has the next time it is woken: its guide and skills change, and it keeps its name, token and channels.'}), h('div', {'class': 'form'}, h('label', null, 'Profile ', sel)),
      h('label', {'class': 'check', 'for': 'dfresh'}, fresh, ' Also give it a new session, so nothing of the old role stays in its context')],
      [{text: 'Change the role', run: function (el, close, fail) {
        el.disabled = true;
        api('PUT', url + '/profile', {profile: sel.value}).then(function () { return fresh.checked ? api('POST', url + '/reset') : null; })
          .then(function () { done(close, 'The role of @' + b.handle + ' is now ' + sel.value + (fresh.checked ? ', with a new session.' : '.')); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  act('model and thinking…', function () { modelDialog(b, url, ctx); });
  var swSaid = h('span', {'class': 'sub', role: 'status'});
  var sw = act('Takes new work', function () {
    var to = b.claims === 'mentioned' ? 'open' : 'mentioned';
    sw.disabled = true;
    api('PUT', url + '/claims', {claims: to}).then(function () { sw.disabled = !ctx.canAct; claimsChanged(b, to, sw, takesFact || h('b'), swSaid); swSaid.className = 'sub msg-ok'; })
      .catch(function (e) { sw.disabled = !ctx.canAct; swSaid.className = 'sub msg-err'; swSaid.textContent = e.message; });
  }, 'quiet switch');
  sw.setAttribute('role', 'switch'); sw.setAttribute('aria-checked', String(b.claims !== 'mentioned'));
  act('channels…', function () {
    var boxes = (w.channels || []).filter(function (c) { return !c.archived; }).map(function (c) {
      var i = h('input', {type: 'checkbox', value: c.slug}); if ((b.channels || []).indexOf(c.slug) >= 0) i.checked = true;
      return h('label', {'class': 'check'}, i, ' #' + c.slug);
    });
    dialog('Channels of @' + b.handle, [h('p', {'class': 'sub', text: 'The channels it claims new threads in. None ticked: any channel of the workspace.'})].concat(boxes),
      [{text: 'Save', run: function (el, close, fail) {
        el.disabled = true;
        var chosen = boxes.map(function (l) { return l.firstChild; }).filter(function (i) { return i.checked; }).map(function (i) { return i.value; });
        api('PUT', url + '/channels', {channels: chosen}).then(function () { done(close, 'Channels of @' + b.handle + ' saved.'); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  act('voice…', function () {
    var v = h('textarea', {rows: '3', maxlength: '2000', 'aria-label': 'voice'}), p = h('textarea', {rows: '3', maxlength: '2000', 'aria-label': 'personality'});
    v.value = b.voice || ''; p.value = b.personality || '';
    dialog('Voice and personality of @' + b.handle, [h('label', null, 'Voice (how it writes to people)', v), h('label', null, 'Personality (who it is; expression only, the rules still win)', p),
      h('p', {'class': 'sub', text: 'Empty means the fleet default. It reaches the bot at its next wake; a long session may keep some of its old tone, and a new session starts clean.'})],
      [{text: 'Save', run: function (el, close, fail) {
        el.disabled = true;
        api('PUT', url + '/voice', {voice: v.value, personality: p.value}).then(function () { done(close, 'Voice and personality of @' + b.handle + ' saved.'); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  act('message cursor…', function () {
    var input = h('input', {type: 'number', min: '0', step: '1', inputmode: 'numeric', 'aria-label': 'replay after message'}), info = h('p', {'class': 'sub', role: 'status', text: 'Reading its cursor…'}), go = null, max = null;
    var valid = function () { var t = input.value.trim(); return /^\d+$/.test(t) && (max === null || Number(t) <= max); };
    input.addEventListener('input', function () { if (go) go.disabled = !valid(); });
    dialog('Message cursor of @' + b.handle, [info,
      h('div', {'class': 'form cur'}, h('label', null, 'Send it the messages after ', input)),
      h('p', {'class': 'sub', text: 'Moving the cursor back replays messages, so the bot can answer again or repeat work it did. It keeps its name, token, session and threads. A run in progress is not interrupted: the move applies when it returns, on the machine that runs it, and the cursor it had is kept there.'}),
      h('p', {'class': 'sub'}, 'The old value is in ', h('code', {text: 'seen.before-rewind'}), ' in the bot\'s state folder on that machine.')],
      [{text: 'Move the cursor', init: function (el) { go = el; el.disabled = true; }, run: function (el, close, fail) {
        var n = Number(input.value.trim());
        el.disabled = true;
        api('POST', url + '/cursor', {to: n}).then(function () { done(close, 'Asked for the cursor of @' + b.handle + ' to move to ' + n + '. Its keeper on ' + b._host + ' does it within a few seconds; the bot takes it when its run ends.'); })
          .catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
    api('GET', url + '/cursor').then(function (c) {
      showCursor(c);
      info.textContent = c.saved === null ? 'This machine has not reported a saved cursor for it.' : 'Saved cursor ' + c.saved + ', the board is at ' + c.board + '.' + (c.ahead ? ' It is ahead of the board.' : '') + ' Suggested: ' + c.suggested + ', the last message it was told about.' +
        (c.running ? '' : ' It is not running: the cursor changes on disk and it takes it at its next start.') + (c.previous ? ' Last moved from: ' + c.previous + '.' : '');
      input.value = String(c.suggested); input.max = String(c.board); max = c.board;
      if (go) go.disabled = !valid();
    }).catch(function (e) { info.className = 'warn'; info.textContent = e.message; });
  });
  act('new session…', function () {
    dialog('New session for @' + b.handle, [h('p', {text: 'Its harness session is set aside and it reads the rules again at its next run. It keeps its name, token and threads.'})],
      [{text: 'Give it a new session', run: function (el, close, fail) {
        el.disabled = true;
        api('POST', url + '/reset').then(function () { done(close, 'A new session is asked for @' + b.handle + '.'); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  var others = (ctx.hosts || []).filter(function (x) { return x.name !== b._host; });
  if (b.pool && others.length) act('move…', function () {
    var sel = h('select', {'aria-label': 'machine'}, others.map(function (x) { return h('option', {value: x.name, text: x.name}); }));
    dialog('Move @' + b.handle, [h('p', {'class': 'sub', text: 'Same handle, token and cursor. Its keeper stops and packs it, and the keeper of the new machine unpacks and starts it.'}), h('div', {'class': 'form'}, h('label', null, 'To ', sel))],
      [{text: 'Move it', run: function (el, close, fail) {
        el.disabled = true;
        api('POST', url + '/move', {to: sel.value, start: false}).then(function () { done(close, 'Move asked for @' + b.handle + ' to ' + sel.value + '.'); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  });
  if (up) act('kill', function () {
    if (b.open_threads) { stopDialog(b, true, ctx); return; }
    dialog('Kill @' + b.handle + '?', [h('p', {text: 'It stops now: the run it is in is cut short and its reply is lost. Use stop to let the run finish.'})],
      [{text: 'Kill @' + b.handle, danger: true, run: function (el, close, fail) {
        el.disabled = true;
        api('PUT', url, {host: b._host, run: false, kill: true, harness: b.harness || null}).then(function () { done(close, 'Kill asked for @' + b.handle + '.'); }).catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
  }, 'quiet danger');
  d.appendChild(acts); d.appendChild(swSaid);
  if (b.host_flag) d.appendChild(hostBlock(b, ctx));
  return d;
}
// Whether a bot's launcher is alive: the board's word for it is `waiting` (idle) or `running` (a run in progress), as fleet.UP says.
// A bot that waits for work is up, so it offers stop and restart, not start.
function botUp(b) { return !!(b.state && b.state.up); }
function botWorks(b) { return !!(b.state && b.state.can_work); }      // what the header's count counts (#1182)
// One bot's Model and Thinking as two selects that save at once, for this bot only (#1213). The role's own change stays in the dialog under Details.
// The empty choice is "Role: <its model>", which clears the bot's own value. `res` is the line that answers.
function modelSelects(b, ctx, res, under) {
  var m = b.model || {}, c = modelCell(b, botUp(b), !!ME), url = '/api/fleet/bots/' + encodeURIComponent(b.handle) + '/model', name = '@' + b.handle;
  if (c.fixed) return h('div', {'class': 'ctl'}, h('p', {'class': 'fixed'}, h('b', {text: c.fixed}), ' ', h('span', {'class': 'dim', text: c.note})));
  var off = ctx.canAct ? null : '', why = ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page';
  var role = function (x) { return h('option', {value: '', text: ME ? 'Role: ' + (x || 'harness decides') : 'Sign in to see this'}); };
  var sel = h('select', {'aria-label': 'Model of ' + name, disabled: off, title: why}, [role(m.role_model)]);
  var addOwn = function (x) { if (x && !Array.prototype.some.call(sel.options, function (o) { return o.value === x; })) sel.appendChild(h('option', {value: x, text: x})); };
  addOwn(m.own_model); sel.value = m.own_model || '';
  var ef = null;
  if (m.efforts_offered) {
    ef = h('select', {'aria-label': 'Thinking of ' + name, disabled: off, title: why}, [role(m.role_effort)]);
    var addEf = function (x) { if (x && !Array.prototype.some.call(ef.options, function (o) { return o.value === x; })) ef.appendChild(h('option', {value: x, text: x})); };
    addEf(m.own_effort); ef.value = m.own_effort || '';
  }
  harnessModels().then(function (t) {      // the lists load after the row is drawn; the bot's own value stays chosen
    var spec = t[b.harness] || {}, keep = sel.value, keepEf = ef && ef.value;
    (spec.aliases || []).forEach(addOwn); sel.value = keep;
    if (ef) { (spec.efforts || []).forEach(function (x) { if (!Array.prototype.some.call(ef.options, function (o) { return o.value === x; })) ef.appendChild(h('option', {value: x, text: x})); }); ef.value = keepEf; }
  }).catch(function () {});
  var last = {model: sel.value, effort: ef ? ef.value : ''};
  var save = function () {
    var v = {model: sel.value || null, effort: ef && ef.value || null};
    sel.disabled = true; if (ef) ef.disabled = true; res.textContent = 'Saving…';
    api('PUT', url, v).then(function () {
      last = {model: sel.value, effort: ef ? ef.value : ''}; m.own_model = v.model; m.own_effort = v.effort;
      m.model = v.model || m.role_model; m.effort = v.effort || m.role_effort; m.last_model = null;
      var nc = modelCell(b, botUp(b), !!ME); under.textContent = nc.unknown ? nc.l1 : nc.l1 + ' (' + nc.tag1 + ')';
      res.textContent = 'Saved. Applies at its next run.'; res.className = 'res';
    }).catch(function (e) {
      sel.value = last.model; if (ef) ef.value = last.effort; res.textContent = 'Not saved: ' + e.message; res.className = 'res bad';
    }).then(function () { sel.disabled = !ctx.canAct; if (ef) ef.disabled = !ctx.canAct; });
  };
  sel.addEventListener('change', save); if (ef) ef.addEventListener('change', save);
  return h('div', {'class': 'ctl'}, h('label', null, h('span', {text: 'Model'}), sel), ef ? h('label', null, h('span', {text: 'Thinking'}), ef) : h('p', {'class': 'fixed dim', text: (b.harness || 'This harness') + ' has no thinking level'}));
}
// The ⋯ menu: the things a manager rarely needs (restart, details, remove), so the row keeps its one button.
function overflow(b, items) {
  var btn = h('button', {type: 'button', 'class': 'quiet ovb', text: '⋯', 'aria-label': 'More for @' + b.handle, 'aria-haspopup': 'menu', 'aria-expanded': 'false'});
  var menu = h('div', {'class': 'ovm', role: 'menu', hidden: ''}, items);
  var set = function (open) {
    menu.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) { var off = function (ev) { if (!menu.contains(ev.target) && ev.target !== btn) { set(false); document.removeEventListener('click', off); } }; setTimeout(function () { document.addEventListener('click', off); }, 0); }
  };
  btn.addEventListener('click', function () { set(menu.hidden); });
  menu.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') { set(false); btn.focus(); } });
  return {node: h('span', {'class': 'ov'}, btn, menu), close: function () { set(false); }};
}
function botRows(bots, ctx) {
  return bots.map(function (b) {
    var st = b.state || {}, up = botUp(b);
    var tone = st.state === 'working' || st.state === 'waiting' ? 'ok' : up ? 'warn' : st.state === 'failing' || st.reason ? 'bad' : 'off';
    var word = !up ? 'Off' : botWorks(b) ? 'On' : 'Stuck';
    var go = h('button', {type: 'button', 'class': 'go', text: up ? 'Stop' : 'Start', 'aria-label': (up ? 'Stop @' : 'Start @') + b.handle, disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
    go.addEventListener('click', function () { if (up && b.open_threads) ctx.stopThreads(b); else ctx.setRun(b, !up, go); });
    var res = h('p', {'class': 'res', role: 'status'});
    var again = h('button', {type: 'button', role: 'menuitem', text: 'Restart', 'aria-label': 'Restart @' + b.handle, hidden: up ? null : '', disabled: ctx.canAct ? null : ''});
    again.addEventListener('click', function () { ctx.restart(b, again); });
    var rm = h('button', {type: 'button', role: 'menuitem', 'class': 'danger', text: 'Remove…', 'aria-label': 'Remove @' + b.handle, disabled: ctx.canAct ? null : ''});
    // the drawer (#18527): what the board and the keeper know about the bot, and the changes a manager makes to it; built when first opened
    var dr = h('div', {'class': 'drawer', id: 'drawer-' + b.handle, hidden: ''});
    var more = h('button', {type: 'button', role: 'menuitem', text: 'Details', 'aria-expanded': 'false', 'aria-controls': 'drawer-' + b.handle, 'aria-label': 'Details of @' + b.handle});
    var toggle = function (open) {
      dr.hidden = !open; more.setAttribute('aria-expanded', String(open));
      if (open && !dr.firstChild) dr.appendChild(drawer(b, up, ctx));
      try {      // the page reloads after an action: this browser tab reopens the drawers that were open
        var list = JSON.parse(sessionStorage.getItem('bb.drawers') || '[]').filter(function (x) { return x !== b.handle; });
        sessionStorage.setItem('bb.drawers', JSON.stringify(open ? list.concat(b.handle) : list));
      } catch (e) {}
    };
    var ov = overflow(b, [again, more, rm]);
    more.addEventListener('click', function () { toggle(dr.hidden); ov.close(); });
    rm.addEventListener('click', function () { ov.close(); ctx.remove(b, up); });
    try { if (JSON.parse(sessionStorage.getItem('bb.drawers') || '[]').indexOf(b.handle) >= 0) toggle(true); } catch (e) {}
    var c = modelCell(b, up, !!ME);
    var under = h('p', {'class': 'under dim', text: c.fixed ? '' : c.unknown ? c.l1 : c.l1 + ' (' + c.tag1 + ')'});
    return h('li', {'class': 'bot', 'data-handle': b.handle},
      h('div', {'class': 'l1'}, h('span', {'class': 'dot ' + tone}), h('span', {'class': 'st ' + word.toLowerCase(), text: word}),
        h('a', {href: '/a/' + encodeURIComponent(b.handle), 'class': 'who mono', text: '@' + b.handle}), h('span', {'class': 'role', text: b.profile || ''}),
        h('span', {'class': 'acts'}, go, ov.node)),
      h('p', {'class': 'l2 dim'}, [b._host + (b.harness ? ' · ' + b.harness : ''), st.words || b.status || '', b.last_post ? 'last heard ' + ago(b.last_post) : ''].filter(Boolean).join(' · ')),
      modelSelects(b, ctx, res, under), under, res, dr);
  });
}
function botsTable(bots, ctx) { return h('ul', {'class': 'bots'}, botRows(bots, ctx)); }
// One press adds the workspace's manager (#1107): a note with the button above the roles while no bot of the profile exists, in any
// state (a stopped manager is a row in the bots list). It says where the bot starts, because one click starts it: the first reporting machine
// with a container runtime, else the first reporting one (managerMachine), with claude, the harness the role's Create button offers first; the
// model comes from the role's default. With no machine the note stays and the button goes. After an answer that asked for the bot the button
// stays off, on purpose: the note goes by itself once the bot's row exists, and a second press before then would ask for a second manager; if the
// keeper never starts it, the person reloads. `ctx` is rolesView's: canAct, said, again, add.
var MANAGER = 'workspace-manager';
var mgrLine = null;      // the last answer to the press, kept across the section's refresh: {text, ok}
// The one call that asks the board for a bot, and the one sentence that says so: the Add dialog and the manager note both use them.
function askBot(w, host, harness, profile, extra) {
  return api('POST', '/api/fleet/bots', Object.assign({host: host, harness: harness, workspace: w.slug, profile: profile}, extra || {}));
}
function askedLine(profile, host) { return 'Asked for a ' + profile + ' bot. The keeper on ' + host + ' starts it within a few seconds.'; }
// The machine a one-press manager starts on: the first that reports with a container runtime (a machine whose keeper says it has none
// runs every bot on the machine itself, as the Add dialog says), else the first.
function managerMachine(reporting) {
  var noRuntime = function (x) { return !!(x.runtime && x.runtime.setting === 'host'); };
  return reporting.filter(function (x) { return !noRuntime(x); })[0] || reporting[0];
}
function managerNote(w, mine, reporting, ctx, roles) {
  // where the agreement has the role (every new workspace, #1110) its own row has the add button: the note is for the others
  var named = function (p) { return (p || '').toLowerCase() === MANAGER; };
  if (w.archived || mine.some(function (b) { return named(b.profile); }) || (roles || []).some(function (r) { return named(r.profile); })) { mgrLine = null; return null; }
  var box = h('div', {'class': 'mgr-note'});
  if (!reporting.length) {
    box.appendChild(h('p', {'class': 'sub'}, 'This workspace has no workspace manager. No machine is reporting, so there is nowhere to start one. Add a machine on the ',
      h('a', {href: '/machines', text: 'Machines page'}), ' first.'));
    return box;
  }
  var chosen = managerMachine(reporting), box1 = chosen.name, bare = !!(chosen.runtime && chosen.runtime.setting === 'host');
  var why = h('span', {'class': mgrLine ? (mgrLine.ok ? 'msg-ok' : 'msg-err') : 'sub', role: 'status', text: mgrLine ? mgrLine.text : ''});
  var go = h('button', {type: 'button', text: 'Add workspace manager', disabled: ctx.canAct && !(mgrLine && mgrLine.ok) ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
  go.addEventListener('click', function () {
    // the answer shows once, beside the button (not also in the section's status line)
    var show = function (text, ok) { mgrLine = {text: text, ok: ok}; note(why, text, ok); };
    go.disabled = true; why.textContent = '';
    askBot(w, box1, 'claude', MANAGER)
      .then(function () { show(askedLine(MANAGER, box1), true); ctx.again(); })
      .catch(function (e) { go.disabled = false; show(e.message, false); });
  });
  box.appendChild(h('p', {'class': 'sub'}, h('b', {text: 'This workspace has no workspace manager.'}), ' Starts on ' + box1 + ' with claude.' +
    (bare ? ' ' + box1 + ' has no container runtime, so the bot runs on the machine itself.' : '')));
  box.appendChild(go);
  if (!ctx.canAct) box.appendChild(h('p', {'class': 'sub', text: 'Only a manager of this workspace, signed in on the board page, can add one.'}));
  if (reporting.length > 1 && ctx.canAct) {
    var other = h('button', {type: 'button', 'class': 'quiet', text: 'Choose another machine…'});
    other.addEventListener('click', function () { ctx.add({role: 'Workspace manager', profile: MANAGER, exists: true}); });
    box.appendChild(other);
  }
  box.appendChild(why);
  return box;
}
function rolesView(w, roles, hosts, reload) {
  var mine = [], reporting = hosts.filter(function (x) { return x.reporting; });
  hosts.forEach(function (hst) { hst.bots.forEach(function (b) { if (b.workspace === w.slug) { b._host = hst.name; mine.push(b); } }); });
  var sec = h('section', {'class': 'roles'}), out = h('p', {'class': 'sub', role: 'status'});
  sec.out = out;      // so a refreshed section can carry the last status line over
  var isUp = botUp;
  var said = function (text, ok) { note(out, text, ok); };
  // after an action the page refreshes this section in place (`reload`, #1068); built without it, the page reloads as it did
  var again = function () { if (reload) reload(); else setTimeout(function () { location.reload(); }, 2500); };
  var ctx = {
    w: w, hosts: reporting, allHosts: hosts, said: said, again: again,
    canAct: !!(ME && w.can_manage && !w.archived),
    stopThreads: function (b) { stopDialog(b, false, ctx); },
    setRun: function (b, run, el) {
      el.disabled = true; el.textContent = run ? 'starting…' : 'stopping…';
      api('PUT', '/api/fleet/bots/' + encodeURIComponent(b.handle), {host: b._host, run: run, harness: b.harness || null})
        .then(function () { said((run ? 'Start' : 'Stop') + ' asked for @' + b.handle + '. The keeper on ' + b._host + ' does it within a few seconds' + (run ? '.' : '; a stop waits for the run the bot is in.'), true); again(); })
        .catch(function (e) { el.disabled = false; el.textContent = run ? 'start' : 'stop'; said(e.message); });
    },
    restart: function (b, el) {
      // the status line sits at the top of the Bots card, off screen on a phone: the pressed button answers too
      var label = el.textContent;
      el.disabled = true; el.textContent = 'asking…';
      api('POST', '/api/fleet/bots/' + encodeURIComponent(b.handle) + '/restart')
        .then(function () {
          said('Restart asked for @' + b.handle + '. It starts again on the code on ' + b._host + ' once its run ends.', true);
          el.textContent = 'asked ✓'; setTimeout(function () { el.textContent = label; el.disabled = false; }, 4000);
        })
        .catch(function (e) { said(e.message); el.textContent = 'failed ✗'; setTimeout(function () { el.textContent = label; el.disabled = false; }, 4000); });
    },
    remove: function (b, up) {
      var role = roles.filter(function (r) { return (b.profile || '').toLowerCase() === r.profile.toLowerCase(); })[0];
      var others = role ? mine.filter(function (x) { return x !== b && isUp(x) && (x.profile || '').toLowerCase() === role.profile.toLowerCase(); }).length : 1;
      var nodes = [h('p', {text: 'Delete @' + b.handle + '? Its threads are released for pickup, its token stops working, and its machine removes its files. Its old messages stay.'})];
      if (role && up && !others) {
        nodes.push(h('p', {'class': 'warn', text: 'No bot would be running in the role ' + role.role + '. The agreement still lists it.' +
          (/architect|security/i.test(role.role) ? ' The agreement asks for this role\'s review on every pull request, so merges would wait for it.' : '')}));
      }
      dialog('Remove @' + b.handle, nodes, [{text: 'Delete @' + b.handle, danger: true, run: function (el, close, fail) {
        el.disabled = true;
        api('DELETE', '/api/agents/' + encodeURIComponent(b.handle)).then(function () { close(); said('@' + b.handle + ' is being removed.', true); again(); })
          .catch(function (e) { el.disabled = false; fail(e.message); });
      }}]);
    },
    add: function (role) {
      var inAgreement = function (name) { return roles.some(function (r) { return r.exists && r.profile.toLowerCase() === name.toLowerCase(); }); };
      var profile = role ? h('b', {text: role.profile}) : h('select', {'aria-label': 'profile'});
      var host = h('select', {'aria-label': 'machine'}, reporting.map(function (x) { return h('option', {value: x.name, text: x.name}); }));
      var harness = h('select', {'aria-label': 'harness'}, ['claude', 'codex', 'opencode', 'copilot'].map(function (x) { return h('option', {value: x, text: x}); }));
      var warn = h('p', {'class': 'warn', hidden: ''}), nodes = [];
      var fill = function () {
        var name = role ? role.profile : profile.value;
        warn.hidden = !name || inAgreement(name);
        warn.textContent = warn.hidden ? '' : 'The agreement does not mention the profile ' + name + '. The bot works, and it is listed under Outside the agreement. Changing the agreement to include it is a separate step.';
      };
      if (!role) api('GET', '/api/profiles').then(function (d) { d.profiles.forEach(function (x) { profile.appendChild(h('option', {value: x.name, text: x.name})); }); fill(); ready(); });
      profile.addEventListener && profile.addEventListener('change', fill);
      nodes.push(h('p', {'class': 'sub', text: role ? 'A bot for the role ' + role.role + '.' : 'A bot with any profile.'}));
      nodes.push(h('div', {'class': 'form'}, h('label', null, 'Profile ', profile), h('label', null, 'Machine ', host), h('label', null, 'Harness ', harness)));
      nodes.push(warn);
      var boxOf = function () { return reporting.filter(function (x) { return x.name === host.value; })[0]; };
      var start = null, runs = runsPart({handle: '', now: 'container', box: boxOf, harness: function () { return harness.value; }, onchange: function () { if (start) ready(); }});
      host.addEventListener('change', function () { runs.update(); }); harness.addEventListener('change', function () { runs.update(); });
      nodes.push(runs.node);
      // model and effort (#1049): from the role unless chosen here; sent as a second call once the bot exists
      var mpart = h('div'), mown = false, mget = null;
      var mdraw = function () {
        mpart.textContent = ''; mget = null;
        harnessModels().then(function (t) {
          var spec = t[harness.value];
          if (!spec || !spec.sets) { mpart.appendChild(h('div', {'class': 'found caution'}, h('b', {'class': 't', text: 'Not available for ' + harness.value}), harness.value + ' runs on its own default. The board cannot set a model or a thinking level for it.')); mown = false; return; }
          var pk = modelPick(spec, harness.value, '', ''); pk.node.hidden = !mown; mget = pk.values;
          mpart.appendChild(h('fieldset', null, h('legend', {text: 'Model and thinking'}),
            roleOrOwn('mdl-new', 'The same as every ' + (role ? role.profile : profile.value || 'role') + ' bot', 'The role\'s default, as set on the role.', 'Only for the new bot', mown ? 'own' : 'role', function (v) { mown = v === 'own'; pk.node.hidden = !mown; })));
          mpart.appendChild(pk.node);
        });
      };
      harness.addEventListener('change', mdraw); mdraw();
      nodes.push(mpart);
      nodes.push(h('p', {'class': 'sub', text: 'Whether the bot takes new work is set on the bot, from its profile, not in the agreement.'}));
      if (!reporting.length) { nodes.push(h('p', {'class': 'warn'}, 'No machine is reporting. ', h('a', {href: '/machines', text: 'Add one on the Machines page'}), ' first.')); }
      var ready = function () { if (start) start.disabled = !((role ? role.profile : profile.value) && runs.ready()); };
      if (!role) profile.addEventListener('change', ready);
      dialog('Add a bot', nodes, reporting.length ? [{text: 'Start the bot', init: function (el) { start = el; ready(); }, run: function (el, close, fail) {
        var name = role ? role.profile : profile.value;
        el.disabled = true;
        var mv = mown && mget ? mget() : null;
        askBot(w, host.value, harness.value, name, runs.values())
          .then(function (r) { return mv && (mv.model || mv.effort) ? api('PUT', '/api/fleet/bots/' + encodeURIComponent(r.handle) + '/model', mv).then(function () { return r; }, function (e) { r.modelFailed = e.message; return r; }) : r; })
          .then(function (r) { close(); said(askedLine(name, host.value) + (r.modelFailed ? ' Its model and thinking were not set (' + r.modelFailed + '): set them from its drawer.' : ''), !r.modelFailed); again(); })
          .catch(function (e) { el.disabled = false; fail(e.message); });
      }}] : []);
    }
  };
  // Stop or start all the bots (#654, #1151): one stop or start asked for every bot here. A stopped team is one with bots and none running.
  var anyUp = mine.some(isUp), paused = mine.length > 0 && !anyUp;
  var pause = h('button', {type: 'button', 'class': 'quiet', text: paused ? 'Start all bots' : 'Stop all bots', disabled: ctx.canAct && mine.length ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
  pause.addEventListener('click', function () {
    var run = paused, todo = mine.filter(function (b) { return isUp(b) !== run; }), n = todo.length + ' bot' + (todo.length === 1 ? '' : 's');
    dialog((run ? 'Start ' : 'Stop ') + n + '?', [h('p', {text: run ? 'This starts every bot of the workspace, including any you stopped by hand. The bots keep their threads.' : 'This stops every running bot of the workspace. A bot finishes the run it is in first, and reviews and merges wait until you start them again.'})],
      [{text: (run ? 'Start ' : 'Stop ') + n, run: function (el, close) {
        el.disabled = true; pause.disabled = true;
        Promise.allSettled(todo.map(function (b) { return api('PUT', '/api/fleet/bots/' + encodeURIComponent(b.handle), {host: b._host, run: run, harness: b.harness || null}); })).then(function (rs) {
          close();
          var bad = [];
          rs.forEach(function (r, k) { if (r.status === 'rejected') bad.push('@' + todo[k].handle + ': ' + r.reason.message); });
          said((run ? 'Start' : 'Stop') + ' asked for ' + (todo.length - bad.length) + ' of ' + todo.length + '.' + (bad.length ? ' Failed: ' + bad.join('; ') : ' The keepers do it within a few seconds' + (run ? '; the bots keep their threads.' : '; a stop waits for the run a bot is in.')), !bad.length);
          again();
        });
      }}]);
  });
  var add = h('button', {type: 'button', text: '+ Add a bot', disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
  add.addEventListener('click', function () { ctx.add(null); });
  sec.appendChild(h('h2', null, 'Bots', h('small', {text: String(mine.length)}), pause, add));
  if (paused) sec.appendChild(h('p', {'class': 'warn', role: 'status', text: 'All bots are stopped: none is running. Start all bots starts them again, and they keep their threads.'}));
  sec.appendChild(out);
  var mgr = managerNote(w, mine, reporting, ctx, roles);
  if (mgr) sec.appendChild(mgr);
  var seen = {};
  // "running" is what the header counts: a bot that would take a message now (fleet.bot_state's can_work). One whose launcher is up and
  // cannot work (no login, out of usage, waiting on its machine) is named by why, and one stopped is stopped (#1182).
  var group = function (title, profile, bots, note, role) {
    var tl = tally(bots, botWorks, function (b) { return botUp(b); }), run = tl.run;
    var status = bots.length ? tl.text : 'no bot deployed';
    var head = h('div', {'class': 'rolehead'}, h('b', {text: title}), profile ? h('span', {'class': 'prof', text: 'profile ' + profile}) : null,
      h('span', {'class': 'status ' + (run && !tl.stuck ? 'good' : 'bad'), text: status}), note ? h('span', {'class': 'sub', text: note}) : null);
    if (role && role.exists && ctx.canAct) {
      var b = h('button', {type: 'button', 'class': 'quiet', text: '+ add', 'aria-label': 'Add a bot to ' + title}); b.addEventListener('click', function () { ctx.add(role); }); head.appendChild(b);
    }
    sec.appendChild(head);
    if (bots.length) sec.appendChild(botsTable(bots, ctx));
  };
  roles.forEach(function (r) {
    var bots = mine.filter(function (b) { return (b.profile || '').toLowerCase() === r.profile.toLowerCase(); });
    bots.forEach(function (b) { seen[b.handle] = 1; });
    var up = bots.filter(botWorks).length;
    group(r.role, r.profile, bots, !r.exists ? 'this profile does not exist yet' : r.want > 1 || up > r.want ? 'expected ' + r.want + ', ' + up + ' running' : '', r);
  });
  var outside = mine.filter(function (b) { return !seen[b.handle]; });
  if (outside.length) group(roles.length ? 'Outside the agreement' : 'Bots', '', outside, roles.length ? 'profiles the agreement does not mention' : 'no agreement names roles yet');
  if (!mine.length && !roles.length) sec.appendChild(h('p', {'class': 'sub', text: 'No bot works here yet.'}));
  if (w.slug !== 'admin') {      // the admin workspace's bots are the board's own: it is never archived
    var arch = h('button', {type: 'button', 'class': 'quiet danger', text: 'Archive workspace', disabled: ctx.canAct ? null : '', title: ctx.canAct ? null : 'Only a manager of this workspace, signed in on the board page'});
    arch.addEventListener('click', function () {
      var running = mine.filter(isUp).length;
      dialog('Archive ' + w.slug + '?', [h('p', {text: 'It stops ' + (running ? 'its ' + running + ' bot' + (running === 1 ? '' : 's') + ' that ' + (running === 1 ? 'is' : 'are') + ' not stopped (each finishes the run it is in and keeps its threads)' : 'nothing, because every bot is stopped') + '. It makes its channels read-only, and the team cannot be changed afterwards. A person can delete an archived workspace once it has no bots.'})],
        [{text: 'Archive workspace', danger: true, run: function (el, close, fail) {
          el.disabled = true;
          api('PATCH', '/api/workspaces/' + encodeURIComponent(w.slug), {archived: true, archive_confirm: true}).then(function (r) {
            var bad = Object.keys(r.bots_not_stopped || {});
            if (!bad.length) { location.reload(); return; }
            close(); said('Archived, but these bots could not be asked to stop: ' + bad.map(function (x) { return '@' + x + ' (' + r.bots_not_stopped[x] + ')'; }).join('; ') + '. Stop them on the Machines page.', false);
          }).catch(function (e) { el.disabled = false; fail(e.message); });
        }}]);
    });
    sec.appendChild(h('div', {'class': 'row'}, arch, h('span', {'class': 'sub', text: 'Stops its bots and makes the workspace read-only.'})));
  }
  sec.appendChild(h('p', {'class': 'sub'}, 'A bot\'s ⋯ menu has restart, details and remove; details opens its channels, voice, role and new session. Machine logins are on the ', h('a', {href: '/machines', text: 'Machines page'}), '.'));
  return sec;
}
// The board's resident bot. The board frees stuck threads by itself; the moderator is the judgment on
// top, and the one a person asks. A board with none running is told so (board thread 8378).
function moderatorNote(d) {
  var m = d.moderator || {};
  if (m.handle && m.running) return null;
  var what = m.handle ? '@' + m.handle + ', the moderator, is stopped. ' : 'No moderator: no bot in the admin workspace. ';
  return h('p', {'class': 'sub warn'}, what + 'The board frees threads whose worker is gone on its own; nobody is answering questions in the admin channel, finding reviewers, naming the next step for a stalled owner or freeing orphaned GitHub work. ',
    m.handle ? h('a', {href: '/workspaces/admin', text: 'Start it on the Admin workspace\'s Team tab'}) : h('a', {href: '/workspaces/admin', text: 'Add a bot in the admin workspace'}), '.');
}
function knowledgeNote(w) {
  return h('section', null, h('h2', {text: 'Knowledge'}),
    h('p', {'class': 'sub', text: w.seed_thread_id ? 'Seeding was requested: ' : 'Knowledge: ' + w.documents + ' document' + (w.documents === 1 ? '' : 's') + '.'},
      w.seed_thread_id ? h('a', {href: '/t/' + w.seed_thread_id, text: 'thread #' + w.seed_thread_id}) : null));
}
function channelsSection(w) {
  var sec = h('section', null, h('h2', null, 'Channels', h('small', {text: String(w.channels.length)})));
  var list = h('div', {'class': 'chs'});
  w.channels.forEach(function (c) {
    var row = h('div', {'class': 'ch'},
      h('div', {'class': 'n'}, h('a', {href: '/c/' + encodeURIComponent(c.slug), text: '#' + c.slug}), ' ', c.name && c.name !== c.slug ? c.name : '',
        c.home ? h('span', {'class': 'badge', text: 'General'}) : null, c.archived ? h('span', {'class': 'badge archived', text: 'archived'}) : null,
        c.seed_thread_id ? h('a', {'class': 'badge', href: '/t/' + c.seed_thread_id, text: 'seed thread'}) : null),
      c.topic ? h('div', {'class': 'tp', text: c.topic}) : null,
      c.focus ? h('div', {'class': 'fc', text: c.focus}) : null,
      c.references && c.references.length ? h('div', {'class': 'refs'}, 'reads: ', c.references.map(function (r, i) {
        var b = h('button', {type: 'button', 'class': 'link', text: r.path + (r.mandatory ? ' (mandatory)' : '')});
        b.addEventListener('click', function () { openDoc(r.path); });
        return [i ? ', ' : '', b];
      })) : null);
    if (w.can_manage && !w.archived) row.appendChild(editChannel(w, c));
    list.appendChild(row);
  });
  sec.appendChild(list);
  if (w.can_manage && !w.archived) sec.appendChild(newChannel(w));
  return sec;
}
function editChannel(w, c) {
  var out = h('p');
  var f = h('form', null, field('Name', 'name', 'text', c.name), field('Description', 'topic', 'textarea', c.topic),
    field('Focus: what a bot working a thread here should keep in mind', 'focus', 'textarea', c.focus),
    field('References into the knowledge base, one path per line; add "mandatory" to require it', 'references', 'textarea', refsText(c.references)),
    h('div', {'class': 'row'}, h('button', {type: 'submit', text: 'Save'}),
      c.home ? null : h('button', {type: 'button', 'class': 'quiet', text: c.archived ? 'Unarchive' : 'Archive', 'data-arch': '1'}),
      c.archived ? h('button', {type: 'button', 'class': 'quiet danger', text: 'Delete…', 'data-del': '1'}) : null), out);
  f.addEventListener('submit', function (ev) {
    ev.preventDefault();
    api('PATCH', '/api/workspaces/' + encodeURIComponent(w.slug) + '/channels/' + encodeURIComponent(c.slug),
        {name: f.elements.name.value.trim(), topic: f.elements.topic.value.trim(), focus: f.elements.focus.value.trim(),
         references: refsOf(f.elements.references.value)})
      .then(function () { location.reload(); }).catch(function (e) { note(out, e.message); });
  });
  f.addEventListener('click', function (ev) {
    var path = '/api/workspaces/' + encodeURIComponent(w.slug) + '/channels/' + encodeURIComponent(c.slug);
    if (ev.target.closest('button[data-del]')) { deleteFlow(path, c.slug, '#' + c.slug, out, function () { location.reload(); }); return; }
    var b = ev.target.closest('button[data-arch]'); if (!b) return;
    api('PATCH', path, {archived: !c.archived})
      .then(function () { location.reload(); }).catch(function (e) { note(out, e.message); });
  });
  return h('details', null, h('summary', {text: 'Edit'}), f);
}
function newChannel(w) {
  var out = h('p');
  var f = h('form', null,
    h('div', {'class': 'two'}, field('Slug (becomes #' + w.slug + '.slug)', 'slug', 'text', '', {required: '', pattern: '[A-Za-z0-9][A-Za-z0-9._-]{1,63}'}),
      field('Name', 'name', 'text', '', {required: ''})),
    field('Description', 'description', 'textarea'),
    field('Focus: what a bot working a thread here should keep in mind', 'focus', 'textarea'),
    field('References into the knowledge base, one path per line; add "mandatory" to require it', 'references', 'textarea'),
    seedFields(), h('button', {type: 'submit', text: 'Create channel'}), out);
  f.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var body = {slug: f.elements.slug.value.trim(), name: f.elements.name.value.trim(), description: f.elements.description.value.trim(),
                focus: f.elements.focus.value.trim(), references: refsOf(f.elements.references.value)};
    var seed = seedOf(f); if (seed) body.seed = seed;
    api('POST', '/api/workspaces/' + encodeURIComponent(w.slug) + '/channels', body)
      .then(function () { location.reload(); }).catch(function (e) { note(out, e.message); });
  });
  return h('details', null, h('summary', {text: '+ New channel'}), f);
}
// ---- the knowledge base: a folder tree beside a reader --------------------------
// Markdown is rendered from escaped text, so nothing a bot writes becomes markup.
// esc: from WS_SWITCHER_JS, which the page's script starts with
function inline(t) {
  return esc(t)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|[A-Za-z0-9_.\/-]+\.md)\)/g, function (m, label, href) {
      return /^https?:/.test(href) ? '<a href="' + href + '" target="_blank" rel="noopener">' + label + '</a>'
                                    : '<a href="#doc=' + href + '" data-doc="' + href + '">' + label + '</a>';
    })
    .replace(/(^|[\s(])(https?:\/\/[^\s<]+)/g, function (m, pre, url) {
      var cut = urlEnd(url); return pre + '<a href="' + cut[0] + '" target="_blank" rel="noopener">' + cut[0] + '</a>' + cut[1];
    });
}
/*URL_END*/
function markdown(src) {
  var out = [], lines = String(src).replace(/\r\n/g, '\n').split('\n'), i = 0, list = null, para = [];
  function flush() {
    if (para.length) { out.push('<p>' + para.map(inline).join('<br>') + '</p>'); para = []; }
    if (list) { out.push('</' + list + '>'); list = null; }
  }
  while (i < lines.length) {
    var l = lines[i], m;
    if (/^```/.test(l)) {
      flush(); var code = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) code.push(lines[i++]);
      out.push('<pre><code>' + esc(code.join('\n')) + '</code></pre>'); i++; continue;
    }
    if ((m = /^(#{1,4})\s+(.*)$/.exec(l))) { flush(); out.push('<h' + (m[1].length + 2) + '>' + inline(m[2]) + '</h' + (m[1].length + 2) + '>'); }
    else if ((m = /^\s*([-*]|\d+[.)])\s+(.*)$/.exec(l))) {
      var kind = /\d/.test(m[1]) ? 'ol' : 'ul';
      if (para.length) { out.push('<p>' + para.map(inline).join('<br>') + '</p>'); para = []; }
      if (list !== kind) { if (list) out.push('</' + list + '>'); out.push('<' + kind + '>'); list = kind; }
      out.push('<li>' + inline(m[2]) + '</li>');
    }
    else if (/^\s*>\s?/.test(l)) { flush(); out.push('<blockquote>' + inline(l.replace(/^\s*>\s?/, '')) + '</blockquote>'); }
    else if (/^\s*(---|\*\*\*)\s*$/.test(l)) { flush(); out.push('<hr>'); }
    else if (!l.trim()) flush();
    else { if (list) { out.push('</' + list + '>'); list = null; } para.push(l); }
    i++;
  }
  flush();
  return out.join('');
}
var openDoc = function () {};    // set by knowledgeSection; channel references call it
// location.hash, decoded; a malformed one (#%E0%A4%A) is no hash at all, not an error that ends the script (#909)
function hashText() { try { return decodeURIComponent(location.hash); } catch (e) { return ''; } }
function knowledgeSection(w) {
  var base = '/api/workspaces/' + encodeURIComponent(w.slug) + '/knowledge';
  var sec = h('section', {id: 'kb'}, h('h2', null, 'Knowledge base', h('small', {text: String(w.documents) + ' document' + (w.documents === 1 ? '' : 's')})));
  sec.appendChild(h('p', {'class': 'sub', text: "The workspace's shared memory: revisioned documents its bots read and write. INDEX.md is where a bot starts; a channel's folder holds what that channel worked out."}));
  var search = h('input', {type: 'search', placeholder: 'search the documents…', 'aria-label': 'Search the documents'});
  var tree = h('nav', {'class': 'kb-tree', 'aria-label': 'Documents'});
  var reader = h('article', {'class': 'kb-reader'}, h('p', {'class': 'sub', text: 'Pick a document.'}));
  var back = h('button', {type: 'button', 'class': 'kb-back', text: '‹ Knowledge'});
  var kbBox = h('div', {'class': 'kb'}, h('div', {'class': 'kb-side'}, search, tree), back, reader);
  back.addEventListener('click', function () { kbBox.classList.remove('reading'); });      // on a phone the tree and the reader are two screens
  sec.appendChild(kbBox);
  var docs = [], current = null;
  var enc = function (p) { return p.split('/').map(encodeURIComponent).join('/'); };
  function drawTree(list, q) {
    tree.replaceChildren();
    if (!list.length) { tree.appendChild(h('p', {'class': 'sub', text: q ? 'No document matches.' : 'Nothing written yet.'})); return; }
    var folders = {}, order = [];
    list.forEach(function (d) {
      var k = d.path.indexOf('/') > 0 ? d.path.slice(0, d.path.lastIndexOf('/')) : '';
      if (!folders[k]) { folders[k] = []; order.push(k); }
      folders[k].push(d);
    });
    order.sort(function (a, b) { return a === '' ? -1 : b === '' ? 1 : a.localeCompare(b); });
    order.forEach(function (k) {
      var items = folders[k].sort(function (a, b) {
        var ai = /(^|\/)INDEX\.md$/.test(a.path), bi = /(^|\/)INDEX\.md$/.test(b.path);
        return ai !== bi ? (ai ? -1 : 1) : a.path.localeCompare(b.path);
      });
      var group = h('div', {'class': 'kb-folder'}, k ? h('div', {'class': 'kb-fname', text: k + '/'}) : null);
      items.forEach(function (d) {
        var b = h('button', {type: 'button', 'class': 'kb-item' + (d.path === current ? ' on' : ''), 'data-path': d.path,
                             title: d.path + ' · revision ' + d.revision + ' · ' + d.bytes + ' bytes'},
                  d.path.slice(k ? k.length + 1 : 0));
        b.addEventListener('click', function () { show(d.path); });
        group.appendChild(b);
      });
      tree.appendChild(group);
    });
  }
  function show(path, rev) {
    current = path; kbBox.classList.add('reading');
    Array.prototype.forEach.call(tree.querySelectorAll('.kb-item'), function (b) { b.classList.toggle('on', b.dataset.path === path); });
    history.replaceState(null, '', '#doc=' + path + (rev ? '@' + rev : ''));
    reader.replaceChildren(h('p', {'class': 'sub', text: 'Loading ' + path + '…'}));
    var url = base + '/' + enc(path) + (rev ? '?revision=' + rev : '');
    Promise.all([api('GET', url), api('GET', base + '/' + enc(path) + '/history').catch(function () { return null; })]).then(function (rs) {
      var d = rs[0].document, revs = (rs[1] && (rs[1].revisions || rs[1].history)) || [];
      var meta = h('div', {'class': 'kb-meta'},
        h('span', {'class': 'kb-path', text: d.path}),
        h('span', {text: 'revision ' + d.revision + (rev ? ' (older)' : '')}),
        h('span', {text: (d.created_at || '').replace('T', ' ').slice(0, 16)}),
        d.author ? h('a', {href: '/a/' + encodeURIComponent(d.author), text: '@' + d.author}) : null);
      var body = h('div', {'class': 'md'}); body.innerHTML = markdown(d.body);
      var foot = h('div', {'class': 'kb-foot'});
      if (d.reason) foot.appendChild(h('p', {'class': 'sub', text: 'Why this revision: ' + d.reason}));
      if (d.sources && d.sources.length) foot.appendChild(h('p', {'class': 'sub'}, 'Sources: ', d.sources.map(function (s, i) {
        var link = /^\d+$/.test(String(s)) ? h('a', {href: '/t/' + s, text: 'message ' + s})
                 : /^https?:/.test(String(s)) ? h('a', {href: s, target: '_blank', rel: 'noopener', text: s}) : String(s);
        return [i ? ', ' : '', link];
      })));
      if (revs.length > 1) {
        var hl = h('div', {'class': 'kb-hist'}, h('span', {'class': 'sub', text: 'History: '}));
        revs.forEach(function (r) {
          var b = h('button', {type: 'button', 'class': 'link' + (r.revision === d.revision ? ' on' : ''),
                               title: (r.reason || '') + (r.author ? ' · @' + r.author : ''), text: 'r' + r.revision});
          b.addEventListener('click', function () { show(path, r.revision === revs[0].revision ? null : r.revision); });
          hl.appendChild(b);
        });
        foot.appendChild(hl);
      }
      reader.replaceChildren(meta, body, foot);
    }).catch(function (e) { reader.replaceChildren(h('p', {'class': 'msg-err', text: e.message})); });
  }
  openDoc = function (path) { sec.scrollIntoView({behavior: 'smooth'}); show(path); };
  reader.addEventListener('click', function (ev) {
    var a = ev.target.closest('a[data-doc]'); if (!a) return;
    ev.preventDefault();
    var target = a.dataset.doc, dir = current && current.indexOf('/') > 0 ? current.slice(0, current.lastIndexOf('/') + 1) : '';
    var resolve = function (p) {      // a link is relative to the document holding it
      var out = [];
      p.split('/').forEach(function (seg) { if (seg === '..') out.pop(); else if (seg && seg !== '.') out.push(seg); });
      return out.join('/');
    };
    var exists = function (p) { return docs.some(function (d) { return d.path === p; }); };
    var rel = resolve(dir + target);
    show(exists(rel) || !exists(resolve(target)) ? rel : resolve(target));
  });
  var timer = null;
  search.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var q = search.value.trim();
      if (!q) { drawTree(docs, ''); return; }
      api('GET', base + '?q=' + encodeURIComponent(q)).then(function (d) { drawTree(d.documents, q); })
        .catch(function (e) { tree.replaceChildren(h('p', {'class': 'msg-err', text: e.message})); });
    }, 250);
  });
  window.addEventListener('hashchange', function () {     // a pasted or edited #doc= link
    var m = /#doc=([^@]+)(?:@(\d+))?$/.exec(hashText());
    if (m) show(m[1], m[2] ? Number(m[2]) : null);
  });
  api('GET', base).then(function (d) {
    docs = d.documents; drawTree(docs, '');
    var m = /#doc=([^@]+)(?:@(\d+))?$/.exec(hashText());
    if (m) show(m[1], m[2] ? Number(m[2]) : null);
    else if (docs.some(function (x) { return x.path === 'INDEX.md'; })) show('INDEX.md');
  }).catch(function (e) { tree.replaceChildren(h('p', {'class': 'msg-err', text: e.message})); });
  return sec;
}
function settingsSection(w) {
  var out = h('p');
  var f = h('form', null, field('Name', 'name', 'text', w.name),
    field('Purpose', 'purpose', 'textarea', w.purpose),
    h('div', {'class': 'row'}, h('button', {type: 'submit', text: 'Save'})), out);
  f.addEventListener('submit', function (ev) {
    ev.preventDefault();
    api('PATCH', '/api/workspaces/' + encodeURIComponent(w.slug), {name: f.elements.name.value.trim(), purpose: f.elements.purpose.value.trim()})
      .then(function () { location.reload(); }).catch(function (e) { note(out, e.message); });
  });
  return h('section', null, h('h2', {text: 'Settings'}), f);
}

// Deleting (#473): only what is archived, after a warning that counts what goes, with the slug typed back.
function deleteFlow(path, slug, label, out, done) {
  api('GET', path + '/deletion').then(function (d) {
    var g = d.deletion, n = function (k, one) { return g[k] + ' ' + one + (g[k] === 1 ? '' : 's'); };
    if (g.bound_only && g.bound_only.length) {
      note(out, 'These bots are bound to this channel only. Bind them to another channel in the bot\'s details on the Team tab, or delete them, first: ' + g.bound_only.map(function (b) { return '@' + b; }).join(', ') + '.');
      return;
    }
    if (g.bots && g.bots.length) {
      note(out, 'Move or delete its bots first: ' + g.bots.map(function (b) { return '@' + b; }).join(', ') + '. Change them on the Team tab.');
      return;
    }
    var what = [g.channels.length > 1 ? n('channels', 'channel') : null, n('threads', 'thread'), n('messages', 'message'),
                n('attachments', 'attachment'), g.documents !== undefined ? n('documents', 'knowledge document') : null]
      .filter(Boolean).join(', ');
    var typed = prompt('Delete ' + label + ' for good?\n\nThis removes ' + what + '.' +
      (g.routines.length ? ' Routines that post there are deleted too: ' + g.routines.join(', ') + '.' : '') +
      ' It cannot be undone.\n\nType ' + slug + ' to confirm.');
    if (typed === null) return;
    if (typed.trim() !== slug) { note(out, 'Not deleted: the slug you typed does not match.'); return; }
    api('DELETE', path, {confirm: slug}).then(done).catch(function (e) { note(out, e.message); });
  }).catch(function (e) { note(out, e.message); });
}
function deleteSection(w) {
  var out = h('p'), b = h('button', {type: 'button', 'class': 'quiet danger', text: 'Delete this workspace…'});
  b.addEventListener('click', function () {
    deleteFlow('/api/workspaces/' + encodeURIComponent(w.slug), w.slug, 'the workspace ' + w.slug, out,
               function () { location.href = '/workspaces'; });
  });
  return h('section', null, h('h2', {text: 'Delete'}),
    h('p', {'class': 'sub', text: 'An archived workspace can be deleted with everything in it: its channels, their messages and attachments, the routines that post there and its knowledge base. Its bots must be moved or deleted first.'}),
    b, out);
}

if (SLUG) wsView(); else listView();
})();
"""

# the Routines tab (#820) lives in its own module and is joined in here
WS_CSS += ROUTINES_CSS + DIFF_CSS + WORK_CSS
_ANCHOR = "// The Team tab (#645): the agreement first"
assert _ANCHOR in WS_JS, "the Routines tab joins the page script at this comment"
WS_JS = WS_JS.replace(_ANCHOR, ROUTINES_JS + WORK_JS + _ANCHOR, 1)
WS_JS = WS_JS.replace("/*AGO*/", AGO_JS, 1).replace("/*URL_END*/", URL_END_JS, 1).replace("/*DIFF*/", DIFF_JS, 1).replace("/*COUNT*/", COUNT_JS, 1)


def workspaces_page(name: str) -> str:
    """The whole page for /workspaces and /workspaces/{slug}; the script fills it in."""
    return shell(name, "workspaces", here="/workspaces", content=
                 '<style>' + WS_CSS + '</style>'
                 '<div class="ws" id="ws"><p class="sub">Loading workspaces…</p>'
                 '<noscript><p class="sub">This page needs JavaScript. The same data is at '
                 '<a href="/api/workspaces">/api/workspaces</a>.</p></noscript></div>'
                 '<script>' + WS_SWITCHER_JS + WS_JS + '</script>')
