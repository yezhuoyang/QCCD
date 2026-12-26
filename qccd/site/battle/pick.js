// Compare two rows side by side: the picker any board page of the site can include.
//
//   <script src="<site root>battle/pick.js"></script>
//
// A row says which page it opens by two attributes on its link (or on any element of the row):
//
//   data-compare-page="<the page, as an href from this page>"   data-compare-name="<a short name>"
//   data-compare-group="<the task>"    (optional: two rows of different groups are flagged)
//
// Each such element gets a small "compare" control after it.  The first two chosen are kept (for
// this tab, across the site's pages, so one may come from one board and one from another), and a
// slim bar at the foot of the window offers "Compare side by side", which opens
// <site root>battle/?a=<page>&b=<page>&an=<name>&bn=<name>.  Rows a page writes later (a tab, a
// "Show all") are found as they appear.
//
// The controls are declared for agents (data-hint + window.QCCD_HINTS, docs/agent-interface.md).
(function () {
'use strict';
if (window.QCCD_COMPARE) return;
var me = document.currentScript;
var BATTLE = new URL('.', (me && me.src) || location.href);       // this script's own folder: <site root>battle/
var KEY = 'qccd.compare';

function load() {
  try { var v = JSON.parse(sessionStorage.getItem(KEY) || '[]'); return Array.isArray(v) ? v.filter(function (x) { return x && typeof x.p === 'string'; }).slice(0, 2) : []; }
  catch (e) { return []; }
}
var chosen = load();
function save() { try { sessionStorage.setItem(KEY, JSON.stringify(chosen)); } catch (e) {} }

// the page a row opens, as a path on this server; null for anything that is not this site's
function pageOf(node) {
  var raw = node.getAttribute('data-compare-page');
  if (!raw) return null;
  var u;
  try { u = new URL(raw, location.href); } catch (e) { return null; }
  if ((u.protocol !== 'http:' && u.protocol !== 'https:') || u.origin !== location.origin) return null;
  return u.pathname + u.search;
}
function indexOf(p) { for (var i = 0; i < chosen.length; i++) if (chosen[i].p === p) return i; return -1; }

function toggle(p, name, group) {
  var i = indexOf(p);
  if (i >= 0) chosen.splice(i, 1);
  else { if (chosen.length >= 2) chosen.shift(); chosen.push({ p: p, n: name || '', g: group || '' }); }   // a third takes the place of the first
  save(); paint();
}
function clear() { chosen = []; save(); paint(); }
function link() {
  if (chosen.length < 2) return null;
  var q = new URLSearchParams();
  q.set('a', chosen[0].p); if (chosen[0].n) q.set('an', chosen[0].n);
  q.set('b', chosen[1].p); if (chosen[1].n) q.set('bn', chosen[1].n);
  return BATTLE.pathname + '?' + q.toString();
}

// ------------------------------------------------------------------ the controls on the rows
function control(node) {
  if (node.__qcmp) return;
  var p = pageOf(node);
  if (!p) return;
  var b = document.createElement('button');
  b.type = 'button'; b.className = 'qcmp-b'; b.setAttribute('data-hint', 'compare:pick');
  b.setAttribute('data-compare-for', p);
  b.textContent = 'compare';
  var name = node.getAttribute('data-compare-name') || (node.textContent || '').trim().slice(0, 60);
  b.setAttribute('aria-label', 'compare ' + name + ' side by side with another row');
  b.title = 'Choose this row to play side by side with another';
  b.addEventListener('click', function (ev) { ev.preventDefault(); ev.stopPropagation(); toggle(p, name, node.getAttribute('data-compare-group') || ''); });
  node.__qcmp = b;
  // a table row holds cells only: the control goes into its first cell
  if (node.tagName === 'TR') { var c = node.cells && node.cells[0]; if (!c) return; c.appendChild(document.createTextNode(' ')); c.appendChild(b); }
  else node.insertAdjacentElement('afterend', b);
}
function scan() {
  var ns = document.querySelectorAll('[data-compare-page]');
  for (var i = 0; i < ns.length; i++) control(ns[i]);
  mark();
}
function mark() {
  var bs = document.querySelectorAll('button.qcmp-b');
  for (var i = 0; i < bs.length; i++) {
    var k = indexOf(bs[i].getAttribute('data-compare-for'));
    var on = k >= 0 ? 'true' : 'false', text = k >= 0 ? 'comparing ' + 'AB'.charAt(k) : 'compare';
    // written only when it changes: the observer below hears every write
    if (bs[i].getAttribute('aria-pressed') !== on) bs[i].setAttribute('aria-pressed', on);
    if (bs[i].textContent !== text) bs[i].textContent = text;
  }
}

// ------------------------------------------------------------------ the bar
var tray = null;
function paint() {
  mark();
  if (!chosen.length) { if (tray) tray.hidden = true; return; }
  if (!tray) {
    tray = document.createElement('div'); tray.id = 'qcmp-tray'; tray.setAttribute('role', 'region'); tray.setAttribute('aria-label', 'Compare side by side');
    document.body.appendChild(tray);
  }
  tray.hidden = false; tray.textContent = '';
  chosen.forEach(function (c, i) {
    var chip = document.createElement('span'); chip.className = 'qcmp-chip qcmp-' + 'ab'.charAt(i);
    var t = document.createElement('b'); t.textContent = 'AB'.charAt(i); chip.appendChild(t);
    chip.appendChild(document.createTextNode(' ' + (c.n || c.p) + ' '));
    var x = document.createElement('button'); x.type = 'button'; x.className = 'qcmp-x'; x.setAttribute('data-hint', 'compare:remove');
    x.setAttribute('aria-label', 'remove ' + (c.n || c.p)); x.textContent = '\u00d7';
    x.addEventListener('click', function () { toggle(c.p); });
    chip.appendChild(x); tray.appendChild(chip);
  });
  var to = link();
  if (to) {
    if (chosen[0].g && chosen[1].g && chosen[0].g !== chosen[1].g) { var w = document.createElement('span'); w.className = 'qcmp-warn'; w.textContent = 'different tasks'; w.title = 'These two rows run different tasks, so their times answer different questions.'; tray.appendChild(w); }
    var a = document.createElement('a'); a.className = 'qcmp-go'; a.href = to; a.setAttribute('data-hint', 'compare:go'); a.textContent = 'Compare side by side \u2192';
    tray.appendChild(a);
  } else { var s = document.createElement('span'); s.className = 'qcmp-more'; s.textContent = 'choose one more row'; tray.appendChild(s); }
  var c = document.createElement('button'); c.type = 'button'; c.className = 'qcmp-clear'; c.setAttribute('data-hint', 'compare:clear'); c.textContent = 'Clear';
  c.addEventListener('click', clear); tray.appendChild(c);
}

var CSS =
  'button.qcmp-b{font:11.5px/1 ui-sans-serif,system-ui,"Segoe UI",Arial,sans-serif;margin-left:7px;padding:3px 7px;border:1px solid #cfcdc4;border-radius:999px;' +
  'background:#fff;color:#56545e;cursor:pointer;vertical-align:middle;white-space:nowrap}' +
  'button.qcmp-b:hover{border-color:#9cb9e4;color:#173f7e}' +
  'button.qcmp-b[aria-pressed="true"]{background:#eaf0fa;border-color:#9cb9e4;color:#173f7e;font-weight:600}' +
  '#qcmp-tray{position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:60;display:flex;align-items:center;gap:10px;flex-wrap:wrap;' +
  'max-width:min(940px,calc(100vw - 24px));padding:8px 12px;background:#fff;border:1px solid #d9d7cf;border-radius:12px;' +
  'box-shadow:0 6px 24px rgba(18,16,28,.16);font:13px/1.3 ui-sans-serif,system-ui,"Segoe UI",Arial,sans-serif;color:#15141a}' +
  '#qcmp-tray[hidden]{display:none}' +
  '#qcmp-tray .qcmp-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 4px 3px 5px;border:1px solid #e4e2db;border-radius:8px;background:#fbfaf7;max-width:320px}' +
  '#qcmp-tray .qcmp-chip b{display:inline-block;width:18px;height:18px;border-radius:5px;color:#fff;font:700 11.5px/18px ui-sans-serif,system-ui,sans-serif;text-align:center;flex:0 0 auto}' +
  '#qcmp-tray .qcmp-a b{background:#1f5bb5}#qcmp-tray .qcmp-b b{background:#b4551a}' +
  '#qcmp-tray button{font:inherit;border:1px solid #cfcdc4;border-radius:7px;background:#fff;color:#56545e;cursor:pointer;padding:3px 8px}' +
  '#qcmp-tray button.qcmp-x{border:0;background:none;padding:0 4px;font-size:15px;line-height:1}' +
  '#qcmp-tray a.qcmp-go{background:#1a2540;color:#fff;border-radius:7px;padding:6px 12px;font-weight:600;text-decoration:none;white-space:nowrap}' +
  '#qcmp-tray a.qcmp-go:hover{background:#27365c}' +
  '#qcmp-tray .qcmp-more{color:#8a8892}#qcmp-tray .qcmp-warn{color:#8a4b00;font-size:12px}';

function boot() {
  var st = document.createElement('style'); st.id = 'qcmp-css'; st.textContent = CSS; document.head.appendChild(st);
  scan(); paint();
  // rows written later: one pass a frame at most
  var due = false;
  try {
    new MutationObserver(function () { if (due) return; due = true; requestAnimationFrame(function () { due = false; scan(); }); })
      .observe(document.body, { childList: true, subtree: true });
  } catch (e) {}
  // chosen on another page of the site in this tab meanwhile
  window.addEventListener('pageshow', function () { chosen = load(); paint(); });
}

window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, __HINTS__);
window.QCCD_COMPARE = { chosen: function () { return chosen.slice(); }, toggle: toggle, clear: clear, link: link, scan: scan };
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
