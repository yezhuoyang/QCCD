// The Debug page: any program on the website, step by step, checked by rules.
//
// The program runs in a Studio page hosted in the frame #dFrame, UNCHANGED: a leaderboard
// entry, a Reproduce run, a compiled example, the Design page, or a file.  This script drives
// it from outside -- it seeks the Studio's own animation, reads the Studio's own state tables,
// and draws on the Studio's own picture (one <g> appended to its SVG) -- so whatever the
// Studio shows at "Step k", the panels here describe, and a rule that fails there is crossed
// out there.
//
// Steps count from 1, as the Studio's status line counts them.  Internally `cur` is the
// Studio's frame index (step - 1).
//
// The rules are the rule language of the Rules page, judged by the grader's own Python
// (qccd.debug, in worker.js) on the device and programme the Studio exports.  Stepping,
// watching and tracing need none of that: they read the Studio's tables directly.
//
// Everything a person can do here an agent can do through `window.QCCD_DEBUG` (declared in
// debug_api.json) and the declared controls (`data-hint` + `window.QCCD_HINTS` below).
//
// WHAT THE PAGE IS FOR (the user, 2026-12-01): checking a compiled program against its rules.
// So the panel opens on Rules -- the program's own rule set, Check, your own rules beside it,
// every verdict -- and the rest (This step, Watch, Breakpoints, Report) are tools a click away.
// The program is shown view-only (the Studio's own #embed mode): nothing on the machine can be
// edited here, and none of the Design page's tools load their panels.  Nothing of the panel
// shows before a program is open.  The Tutorial teaches the rules on real Goal 3 programs and
// on copies of them broken on purpose (qccd/debug/faults.py), one architecture at a time.
(function () {
'use strict';
var CFG = window.QCCD_DEBUG_CONFIG || { root: '../', catalogue: [], rulesets: [], examples: [], python: {} };
// WHERE THE PROGRAM IS.  'frame': the Debug page, the Studio page in its frame (#dFrame).
// 'inpage': the Studio page itself, the debugger a panel beside it (opened by its Debug button
// or the bar's Debug link, through the loader the site build puts on every Studio page).
var HOST = CFG.host === 'inpage' ? 'inpage' : 'frame';
var NS = 'http://www.w3.org/2000/svg';
var PALETTE = ['#2a78d6', '#1baf7a', '#7b4ae0', '#d9822b', '#0f9bb0', '#c43d9b', '#8a7d12', '#4b5563'];
var RED = '#e0201b';
var STORE = 'qccd.studio.autosave';

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s === undefined || s === null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
function own(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
function plural(n, w) { return n + ' ' + w + (n === 1 ? '' : 's'); }

// ------------------------------------------------------------------ state

var S = {
  src: null, title: '', kind: '',      // what is open: kind page | design | file | studio
  win: null, B: null,                  // the frame's window and the bridge into its Studio
  frames: null, n: 0, cur: 0,
  watch: [],                           // {id, kind, color, trail}
  isolate: false, trails: true, crosses: true,
  rules: { set: 'standard', assertions: '', result: null, running: false, stale: false, shown: {}, open: {}, error: '' },
  F: null,                             // the located failures, indexed by frame
  bps: { steps: [], conds: [], onFail: true, onWatch: false },
  exprs: [], exprVals: {},
  // Why: every rule at the step shown, and the cases of one of them (`rules_at`, `inspect`)
  why: { rule: null, at: null, key: '', list: null, cases: null, busy: false, error: '', closest: {}, guide: {} },
  notes: [], noteSeq: 0,               // what an agent reviewing the program pinned to a step
  fixOpen: {}, agentHelp: false, runHelp: false,
  tab: 'rules', pending: null, picking: false, flash: null,
  rfilter: 'all', rq: '',              // the results list: which verdicts, and a text filter
  pageSet: null,                       // the rule set the program's own page was judged by (D.ruleset)
  pair: null,                          // the device and programme as the Studio exported them, once per program
  broken: null,                        // the broken copy open now: {fault, rule, step, story, from}
  lesson: null,                        // the tutorial: {id, at} while a lesson runs
  active: HOST === 'frame'             // in a Studio page: whether the panel is open
};
// the tab names a link or an agent used before 2026-12-01: State and Why are one tab now, This step
var TAB_ALIAS = { state: 'step', why: 'step', tutorial: 'learn' };
function tabName(t) { t = String(t || ''); return TAB_ALIAS[t] || (['rules', 'step', 'learn', 'watch', 'breaks', 'report'].indexOf(t) >= 0 ? t : 'rules'); }

// ------------------------------------------------------------------ the controls (both hosts)

// the step bar: stepping, and the failures -- the two things a rule check needs.  Following ions
// (Watch) and running to breakpoints (Breakpoints) carry their own buttons in their tabs.
var TOOLS_HTML =
  '<span class="q-tp">' +
  '<button id="dFirst" type="button" data-hint="debug:first" title="first step (Home)" aria-label="first step">&#x23EE;</button>' +
  '<button id="dBack" type="button" data-hint="debug:back" title="back one step (Left arrow)" aria-label="back one step">&#x25C0;</button>' +
  '<label class="q-stepbox">Step <input id="dStep" type="number" min="1" value="1" data-hint="debug:step" aria-label="step number"> ' +
  '<span id="dOf">/ 0</span></label>' +
  '<button id="dFwd" type="button" data-hint="debug:forward" title="forward one step (Right arrow)" aria-label="forward one step">&#x25B6;</button>' +
  '<button id="dLast" type="button" data-hint="debug:last" title="last step (End)" aria-label="last step">&#x23ED;</button></span>' +
  '<span class="q-sep"></span>' +
  '<span class="q-fnav"><button id="dPrevFail" type="button" class="q-fail" data-hint="debug:prevfail" title="the previous step where a rule fails (Shift+Left)">&#x25C0; failure</button>' +
  '<span id="dFails" class="q-fcount" aria-live="polite"></span>' +
  '<button id="dNextFail" type="button" class="q-fail" data-hint="debug:nextfail" title="the next step where a rule fails (Shift+Right)">failure &#x25B6;</button></span>' +
  '<span class="q-grow"></span>' +
  '<button id="dCrosses" type="button" class="q-tgl q-on" aria-pressed="true" data-hint="debug:crosses" title="the red crosses where rules fail, on the picture">Crosses</button>';
// Rules first and largest: what the page is for.  This step, then the tutorial; the tools after them.
var SIDE_HTML =
  '<div id="dCoach" aria-live="polite" hidden></div>' +
  '<div id="dTabs" role="tablist">' +
  '<button type="button" role="tab" data-tab="rules" data-hint="debug:tab:rules" class="q-tmain" aria-selected="true">Rules</button>' +
  '<button type="button" role="tab" data-tab="step" data-hint="debug:tab:step">This step</button>' +
  '<button type="button" role="tab" data-tab="learn" data-hint="debug:tab:learn">Tutorial</button>' +
  '<span class="q-grow"></span>' +
  '<button type="button" role="tab" data-tab="watch" data-hint="debug:tab:watch" class="q-tsub">Watch</button>' +
  '<button type="button" role="tab" data-tab="breaks" data-hint="debug:tab:breaks" class="q-tsub">Breakpoints</button>' +
  '<button type="button" role="tab" data-tab="report" data-hint="debug:tab:report" class="q-tsub">Report</button></div>' +
  '<div class="q-pane" id="pRules" data-pane="rules"></div>' +
  '<div class="q-pane" id="pStep" data-pane="step" hidden></div>' +
  '<div class="q-pane" id="pLearn" data-pane="learn" hidden></div>' +
  '<div class="q-pane" id="pWatch" data-pane="watch" hidden></div>' +
  '<div class="q-pane" id="pBreaks" data-pane="breaks" hidden></div>' +
  '<div class="q-pane" id="pReport" data-pane="report" hidden></div>';
var TIME_HTML = '<svg id="dTimeSvg" aria-label="timeline: every step, the steps where rules fail and where what you watch changes"></svg>';
// the panel a Studio page gets: the same controls, one column
var INPAGE_HTML =
  '<div class="q-ihead"><b>Debug</b><span id="dSrc" class="q-src" data-hint="debug:source"></span><span class="q-grow"></span>' +
  '<a id="dFull" target="_blank" rel="noopener" data-hint="debug:fullpage">open in the Debug page</a>' +
  '<button id="dClose" type="button" data-hint="debug:close" title="close the debugger" aria-label="close the debugger">&times;</button></div>' +
  '<div id="dbgBar"><span id="dTools" class="q-tools">' + TOOLS_HTML + '</span></div>' +
  '<div id="dTime" data-hint="debug:timeline">' + TIME_HTML + '</div>' +
  '<div id="dMsg" role="status"></div>' +
  '<div id="dErr" role="alert" hidden></div>' +
  '<div id="dbgSide">' + SIDE_HTML + '</div>';

// ------------------------------------------------------------------ the bridge
//
// The Studio keeps its tables in page-scope `const`/`let` bindings (P, states, IONP ...),
// which are not properties of its window.  An inline script, run in the frame, hands out
// getters for them: no eval, so this also works under the workspace mirror's CSP.
var BRIDGE_SRC = "(function(){try{if(typeof P==='undefined'||!P||!P.frames){window.__QCCD_DEBUG_BRIDGE={ok:false," +
  "why:'this page has no Studio animation'};return;}window.__QCCD_DEBUG_BRIDGE={ok:true," +
  "get P(){return P},get A(){return A},get D(){return D},get frame(){return frame},get phase(){return phase}," +
  "get states(){return states},get before(){return before},get nodeById(){return nodeById}," +
  "get segById(){return segById},get IONP(){return IONP},get svg(){return svg}," +
  "px:function(n){return px(n)},py:function(n){return py(n)}," +
  "edgePoint:function(a,b,t){return edgePoint(a,b,t)}," +
  "vbPerPx:function(){return typeof vbPerPx==='function'?vbPerPx():1}," +
  "seek:function(i,o){return seek(i,o||{})}};}catch(e){window.__QCCD_DEBUG_BRIDGE={ok:false,why:String(e)}}})();";

function bridge(win) {
  var doc = win.document;
  if (!win.__QCCD_DEBUG_BRIDGE) {
    var s = doc.createElement('script');
    s.textContent = BRIDGE_SRC;
    (doc.head || doc.documentElement).appendChild(s);
  }
  return win.__QCCD_DEBUG_BRIDGE || { ok: false, why: 'the page did not answer' };
}

// the Studio, framed: no site bar, the whole frame for the stage
var FRAME_CSS = '#sitenav,#sitefoot,#qcnav,#qc-layer{display:none!important}main{height:100vh!important}';

function attach(win) {
  var B = bridge(win);
  if (!B.ok) throw new Error(B.why || 'this page has no Studio animation');
  var doc = win.document;
  if (HOST === 'frame' && !doc.getElementById('qdbg-css')) {
    var st = doc.createElement('style');
    st.id = 'qdbg-css';
    st.textContent = FRAME_CSS;
    (doc.head || doc.documentElement).appendChild(st);
    // debugging a program, not designing one: the Studio's own view-only mode (#embed) -- the
    // stage, the Program column and the transport; no head, tools, rail or editing.  A page
    // opened from the site carries #embed in its address already; one drawn from a file or a
    // broken copy (srcdoc, no address) is put in it here, by the Studio's own function.
    try {
      if (doc.body.getAttribute('data-embed') !== '1' && typeof win.embedMode === 'function') win.embedMode(false, false);
    } catch (e) { /* it stays as it is */ }
    try { if (typeof win.relayout === 'function') win.relayout(); } catch (e) { /* lays out itself */ }
  }
  // every frame the Studio draws, the overlay follows (ions move between frames too)
  if (typeof win.draw === 'function' && !win.draw.__qdbg) {
    var orig = win.draw;
    var wrapped = function () {
      var r = orig.apply(this, arguments);
      try { onDraw(); } catch (e) { if (window.console) console.warn('debug overlay', e); }
      return r;
    };
    wrapped.__qdbg = true;
    win.draw = wrapped;
  }
  if (!win.__qdbgAttached) {
    win.__qdbgAttached = true;
    // a zoom or a pan changes the viewBox, and the crosses keep their size on screen
    try {
      new win.MutationObserver(function () { paint(); }).observe(B.svg, { attributes: true, attributeFilter: ['viewBox'] });
    } catch (e) { /* no observer: the next draw repaints */ }
    B.svg.addEventListener('click', onStageClick, true);
  }
  S.win = win; S.B = B;
  // the rule set this program's own page was judged by (a leaderboard or Goal 3 page says so), the
  // one Check starts from; any other page starts from the website's standard set
  var own = B.D && B.D.ruleset && B.D.ruleset.ruleset;
  S.pageSet = own && CFG.rulesets.some(function (r) { return r.name === own; }) ? own : null;
  syncFrames(true);
}

function syncFrames(force) {
  var B = S.B; if (!B) return;
  var fr = B.P.frames;
  if (!force && fr === S.frames) return;
  var changed = S.frames && fr !== S.frames;
  S.frames = fr; S.n = fr.length;
  S.events = {};
  if (changed && S.rules.result) { S.rules.stale = true; }
  $('dStep').max = String(Math.max(1, S.n));
  $('dOf').textContent = '/ ' + S.n;
}

// ------------------------------------------------------------------ reading the Studio

function frameAt(i) { return (S.frames && S.frames[i]) || {}; }
// THE BACKGROUND COOLING OPEN AT EACH STEP (docs/tsir.md), read off the frames by the rule the
// replay reads it by: `cool ... in background` opens one, the next barrier closes it, and every
// step between runs under it.  `{open, close, ions}` in frame positions (close -1: no barrier
// closes it), or null where none is open.
function backgroundAt(i) {
  if (!S.bg || S.bg.frames !== S.frames) {
    var at = [], open = null;
    for (var k = 0; k < S.n; k++) {
      var f = frameAt(k);
      if (open && f.type === 'barrier') { open.close = k; at[k] = open; open = null; }
      else if (open) at[k] = open;
      else if (f.type === 'cool' && f.background && f.ions && f.ions.length) at[k] = open = { open: k, close: -1, ions: f.ions.slice() };
    }
    S.bg = { frames: S.frames, at: at };
  }
  return S.bg.at[i] || null;
}
function posAfter(i) { var st = S.B.states[i]; return (st && st.pos) || {}; }
function posBefore(i) { return (S.B.before && S.B.before[i]) || {}; }
function nbarAfter(i) { var st = S.B.states[i]; return (st && st.q) || {}; }
function node(id) { return S.B.nodeById[id]; }
function nodeKind(id) {
  var n = node(id); if (!n) return null;
  return n.kind === 'junction' ? 'junction' : (n.kind || 'site');
}
function rail(id) { return S.B.segById[id]; }
function ions() {
  var seen = {}, out = [], i, k;
  for (i = 0; i < Math.min(S.n, 4); i++) for (k in posAfter(i)) if (!seen[k]) { seen[k] = 1; out.push(k); }
  for (k in posAfter(S.n - 1)) if (!seen[k]) { seen[k] = 1; out.push(k); }
  return out.sort(natural);
}
function natural(a, b) {
  var x = String(a).match(/^(\D*)(\d*)(.*)$/), y = String(b).match(/^(\D*)(\d*)(.*)$/);
  if (x[1] !== y[1]) return x[1] < y[1] ? -1 : 1;
  if (x[2] !== y[2]) return (+x[2] || 0) - (+y[2] || 0);
  return x[3] < y[3] ? -1 : x[3] > y[3] ? 1 : 0;
}
function kindOf(id) {
  if (!S.B) return null;
  if (node(id)) return nodeKind(id);
  if (rail(id)) return 'rail';
  var p = posAfter(Math.max(0, S.cur));
  if (own(p, id)) return 'ion';
  for (var i = 0; i < S.n; i += Math.max(1, Math.floor(S.n / 50))) if (own(posAfter(i), id)) return 'ion';
  return null;
}
function occupants(pos, id) {
  var out = [];
  for (var k in pos) if (pos[k] === id) out.push(k);
  return out.sort(natural);
}
function movedIn(i) {
  var a = posBefore(i), b = posAfter(i), out = [];
  for (var k in b) if (a[k] !== b[k]) out.push(k);
  return out.sort(natural);
}
function acted(f) {
  var out = {};
  (f.acts || []).forEach(function (t) { t.forEach(function (x) { out[x] = 1; }); });
  (f.pairs || []).forEach(function (t) { t.forEach(function (x) { out[x] = 1; }); });
  (f.ions || []).forEach(function (x) { out[x] = 1; });
  (f.moves || []).forEach(function (m) { out[m[0]] = 1; });
  if (f.type === 'init') for (var k in (f.place || {})) out[k] = 1;
  return out;
}
function describe(f, i) {
  // the instruction in a sentence, from the Studio's frame
  var t = f.type || '?';
  if (t === 'init') { var n = Object.keys(f.place || {}).length; return 'places ' + plural(n, 'ion'); }
  if (t === 'simd') {
    if (f.shift) return (f.cls ? f.cls + ': ' : '') + 'rotates loop ' + f.shift[0] + ' by ' + f.shift[1];
    if (f.c2lr) return (f.cls ? f.cls + ': ' : '') + (f.c2lr.kind || 'C2LR step');
    var mv = (f.moves || []).map(function (m) { var p = m[1] || []; return m[0] + ' ' + p[0] + '→' + p[p.length - 1]; });
    return (f.cls ? f.cls + ': ' : '') + (mv.length ? mv.slice(0, 4).join(', ') + (mv.length > 4 ? ', …' : '') : 'no move');
  }
  if (t === 'gate') {
    var ops = (f.pairs && f.pairs.length ? f.pairs : (f.acts || [])).map(function (a) { return a.join(','); });
    return (f.gate || 'gate') + ' ' + ops.slice(0, 6).join(' ') + (ops.length > 6 ? ' …' : '') +
      (f.sites && f.sites.length ? ' at ' + f.sites.slice(0, 3).join(', ') : '');
  }
  if (t === 'measure' || t === 'reset' || t === 'decode') return t + ' ' + (f.ions || []).slice(0, 8).join(',');
  if (t === 'cool') return 'cool ' + ((f.ions && f.ions.length) ? f.ions.slice(0, 8).join(',') : 'every ion') +
    (f.background ? ' in background' : '');
  return t;
}

// does step i change or touch entity e?  (watch events; computed once per entity, then kept)
function eventsOf(id) {
  if (S.events[id]) return S.events[id];
  var kind = kindOf(id), out = new Uint8Array(S.n), i, f, a, b;
  for (i = 0; i < S.n; i++) {
    f = frameAt(i); a = posBefore(i); b = posAfter(i);
    if (kind === 'ion') {
      if (a[id] !== b[id] || acted(f)[id]) out[i] = 1;
    } else if (kind === 'rail') {
      var r = rail(id);
      if (!r) continue;
      for (var k in b) {
        if ((a[k] === r.a && b[k] === r.b) || (a[k] === r.b && b[k] === r.a)) { out[i] = 1; break; }
      }
      if (!out[i]) (f.moves || []).forEach(function (m) {
        var p = m[1] || [];
        for (var j = 1; j < p.length; j++) if ((p[j - 1] === r.a && p[j] === r.b) || (p[j - 1] === r.b && p[j] === r.a)) out[i] = 1;
      });
    } else if (kind) {
      if (occupants(a, id).join() !== occupants(b, id).join()) out[i] = 1;
      else if ((f.sites || []).indexOf(id) >= 0) out[i] = 1;
      else (f.moves || []).forEach(function (m) { if ((m[1] || []).indexOf(id) >= 0) out[i] = 1; });
    }
  }
  S.events[id] = out;
  return out;
}

// ------------------------------------------------------------------ going places

function goto(i, why) {
  if (!S.B || !S.n) return S.cur;
  i = Math.max(0, Math.min(S.n - 1, Math.round(i)));
  S.cur = i;                       // first: the Studio's redraw then finds the debugger already here
  S.B.seek(i, {});
  if (why) say(why);
  refresh();
  return i;
}
function stepBy(d) { return goto(S.cur + (d === undefined ? 1 : d)); }

function failureStarts() { return (S.F && S.F.starts) || []; }
function nextIn(list, from, back) {
  if (back) { for (var j = list.length - 1; j >= 0; j--) if (list[j] < from) return list[j]; }
  else { for (var k = 0; k < list.length; k++) if (list[k] > from) return list[k]; }
  return null;
}
function nextFailure(back) {
  var j = nextIn(failureStarts(), S.cur, back);
  if (j === null) { say(S.F ? 'no failure ' + (back ? 'before' : 'after') + ' this step' : 'check the rules first (Rules)'); return null; }
  goto(j);
  var here = (S.F.at[j] || []).filter(function (x) { return x.f0 === j; });
  say(here.length ? here[0].rule + ' fails here: ' + here[0].message : '');
  return j;
}
function watchEventSteps() {
  var out = [];
  if (!S.watch.length) return out;
  var ev = S.watch.map(function (w) { return eventsOf(w.id); });
  for (var i = 0; i < S.n; i++) for (var k = 0; k < ev.length; k++) if (ev[k][i]) { out.push(i); break; }
  return out;
}
function nextEvent(back, only) {
  var list = only ? stepsOf(eventsOf(only)) : watchEventSteps();
  if (!S.watch.length && !only) { say('watch something first (Watch)'); return null; }
  var j = nextIn(list, S.cur, back);
  if (j === null) { say('nothing you watch changes ' + (back ? 'before' : 'after') + ' this step'); return null; }
  return goto(j);
}
function stepsOf(arr) { var out = []; for (var i = 0; i < arr.length; i++) if (arr[i]) out.push(i); return out; }

// Continue: run to the next breakpoint.  Steps, failures and watch events are known here; a
// condition is the rule language's, asked of Python.
function continueRun(back) {
  if (!S.B) return Promise.resolve(null);
  var cands = [], why = {};
  function cand(i, w) { if (i !== null && i !== undefined) { cands.push(i); why[i] = why[i] || w; } }
  cand(nextIn(S.bps.steps.map(function (s) { return s - 1; }).sort(function (a, b) { return a - b; }), S.cur, back), 'a breakpoint on this step');
  if (S.bps.onFail && S.F) cand(nextIn(failureStarts(), S.cur, back), 'a rule starts failing here');
  if (S.bps.onWatch && S.watch.length) cand(nextIn(watchEventSteps(), S.cur, back), 'something you watch changes here');
  var conds = S.bps.conds.filter(function (c) { return c.on; });
  var asks = conds.map(function (c) {
    return pyCall('find', { condition: c.text, start: S.cur + 1, backward: !!back }).then(function (r) {
      if (r.found) cand(r.step - 1, 'the condition ' + c.text + ' holds (' + r.instant + ')');
      else if (r.error) c.error = r.error;
    }, function (e) { c.error = String(e.message || e); });
  });
  say(asks.length ? 'running ' + (back ? 'backward' : 'forward') + '…' : '');
  return Promise.all(asks).then(function () {
    if (!cands.length) {
      goto(back ? 0 : S.n - 1);
      say('ran to the ' + (back ? 'first' : 'last') + ' step: no breakpoint on the way');
      return { step: S.cur + 1, stopped: 'the end' };
    }
    var j = back ? Math.max.apply(null, cands) : Math.min.apply(null, cands);
    goto(j);
    say('stopped at step ' + (j + 1) + ': ' + why[j]);
    renderPane();
    return { step: j + 1, stopped: why[j] };
  });
}

// ------------------------------------------------------------------ the overlay

function onDraw() {
  if (!S.B) return;
  if (!S.active) { paint(); return; }
  syncFrames(false);
  var f = S.B.frame;
  if (typeof f === 'number' && f !== S.cur) { S.cur = f; refreshSoon(); }
  paint();
}
// the Studio playing at 256x changes step every animation frame: the panels follow at most ten
// times a second, and once more when it stops
var refreshT = null, refreshedAt = 0;
function refreshSoon() {
  if (refreshT) return;
  var wait = Math.max(0, 100 - (Date.now() - refreshedAt));
  refreshT = setTimeout(function () { refreshT = null; refreshedAt = Date.now(); refresh(); }, wait);
}

function svgEl(doc, tag, attrs) {
  var e = doc.createElementNS(NS, tag);
  for (var k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}
function nodeXY(id) {
  var n = node(id); if (!n) return null;
  return [S.B.px(n), S.B.py(n)];
}
function ionXY(id) {
  var p = S.B.IONP[id];
  if (p && p.c && p.c.getAttribute('display') !== 'none' && p.c.getAttribute('cx') !== null) {
    return [+p.c.getAttribute('cx'), +p.c.getAttribute('cy'), +(p.c.getAttribute('r') || 6)];
  }
  var at = posAfter(S.cur)[id];
  var xy = at ? nodeXY(at) : null;
  return xy ? [xy[0], xy[1], 6] : null;
}
function railPts(id) {
  var r = rail(id); if (!r) return null;
  var out = [];
  for (var k = 0; k <= 8; k++) {
    var p = S.B.edgePoint(r.a, r.b, k / 8);
    if (p) out.push([p.x, p.y]);
  }
  return out.length ? out : null;
}
function whereXY(w) {
  if (w.kind === 'ion') { var q = ionXY(w.id); if (q) return q; return w.at ? nodeXY(w.at) : null; }
  if (w.kind === 'rail') { var pts = railPts(w.id); return pts ? pts[4] || pts[0] : null; }
  if (w.kind === 'loop') return null;
  return nodeXY(w.id);
}

function paint() {
  var B = S.B; if (!B) return;
  var doc = S.win.document, svg = B.svg;
  var g = doc.getElementById('qdbg');
  if (!S.active) { if (g) g.remove(); return; }       // the panel closed: nothing of it stays
  if (!g) { g = svgEl(doc, 'g', { id: 'qdbg' }); }
  if (g.parentNode !== svg || svg.lastChild !== g) svg.appendChild(g);
  while (g.firstChild) g.removeChild(g.firstChild);
  var k = B.vbPerPx() || 1, i = S.cur;
  // isolate: a veil over the whole picture, and above it again only what you watch (and the ions
  // crossed out at this step): the rest of the machine stays visible, faded, for context
  if (S.isolate) {
    g.appendChild(svgEl(doc, 'rect', { x: -1e5, y: -1e5, width: 2e5, height: 2e5, fill: '#ffffff', 'fill-opacity': '0.72',
      'pointer-events': 'none' }));
    var keep = {};
    S.watch.forEach(function (w) { if (w.kind === 'ion') keep[w.id] = 1; });
    if (S.crosses) here().forEach(function (x) { x.where.forEach(function (w) { if (w.kind === 'ion') keep[w.id] = 1; }); });
    for (var ion in keep) {
      var p = B.IONP[ion];
      if (!p || !p.c || p.c.getAttribute('display') === 'none') continue;
      [p.c, p.t].forEach(function (e) {
        if (!e) return;
        var c = e.cloneNode(true);
        c.removeAttribute('id'); c.setAttribute('pointer-events', 'none');
        g.appendChild(c);
      });
    }
  }
  // trails: where each watched ion has been, the last steps up to this one
  if (S.trails) S.watch.forEach(function (w) {
    if (w.kind !== 'ion' || w.trail === false) return;
    var pts = [], last = null;
    for (var j = Math.max(0, i - 40); j <= i; j++) {
      var at = posAfter(j)[w.id]; if (!at || at === last) continue;
      var xy = nodeXY(at); if (xy) { pts.push(xy); last = at; }
    }
    var now = ionXY(w.id); if (now) pts.push([now[0], now[1]]);
    if (pts.length > 1) {
      g.appendChild(svgEl(doc, 'polyline', { points: pts.map(function (q) { return q[0].toFixed(1) + ',' + q[1].toFixed(1); }).join(' '),
        fill: 'none', stroke: w.color, 'stroke-width': (3 * k).toFixed(2), 'stroke-opacity': '0.45',
        'stroke-linejoin': 'round', 'stroke-linecap': 'round', 'stroke-dasharray': (6 * k) + ' ' + (4 * k), 'pointer-events': 'none' }));
      pts.slice(0, -1).forEach(function (q) {
        g.appendChild(svgEl(doc, 'circle', { cx: q[0], cy: q[1], r: 2.6 * k, fill: w.color, 'fill-opacity': '0.55', 'pointer-events': 'none' }));
      });
    }
  });
  // watched things, each in its colour
  S.watch.forEach(function (w) {
    var lab = null;
    if (w.kind === 'ion') {
      var q = ionXY(w.id); if (!q) return;
      g.appendChild(svgEl(doc, 'circle', { cx: q[0], cy: q[1], r: q[2] + 4.5 * k, fill: 'none', stroke: w.color,
        'stroke-width': (2.6 * k).toFixed(2), 'pointer-events': 'none' }));
      lab = [q[0] + q[2] + 6 * k, q[1] - q[2] - 3 * k];
    } else if (w.kind === 'rail') {
      var pts = railPts(w.id); if (!pts) return;
      g.appendChild(svgEl(doc, 'polyline', { points: pts.map(function (q) { return q.join(','); }).join(' '), fill: 'none',
        stroke: w.color, 'stroke-width': (7 * k).toFixed(2), 'stroke-opacity': '0.4', 'stroke-linecap': 'round', 'pointer-events': 'none' }));
      lab = [pts[4][0] + 6 * k, pts[4][1] - 6 * k];
    } else {
      var c = nodeXY(w.id); if (!c) return;
      var s = 13 * k;
      if (w.kind === 'junction') {
        g.appendChild(svgEl(doc, 'polygon', { points: [[c[0], c[1] - s], [c[0] + s, c[1]], [c[0], c[1] + s], [c[0] - s, c[1]]].map(function (q) { return q.join(','); }).join(' '),
          fill: w.color, 'fill-opacity': '0.08', stroke: w.color, 'stroke-width': (2.4 * k).toFixed(2), 'pointer-events': 'none' }));
      } else {
        g.appendChild(svgEl(doc, 'rect', { x: c[0] - s, y: c[1] - s, width: 2 * s, height: 2 * s, rx: 3 * k,
          fill: w.color, 'fill-opacity': '0.08', stroke: w.color, 'stroke-width': (2.4 * k).toFixed(2), 'pointer-events': 'none' }));
      }
      lab = [c[0] + s + 3 * k, c[1] - s];
    }
    if (lab) label(doc, g, lab[0], lab[1], w.id, w.color, k);
  });
  // the crosses: every failure of a shown rule at this step, where it happens.  A place (site,
  // junction, rail) gets a cross; an ion standing in a place the same failure names gets a red
  // ring instead, and crosses closer than 16 px on screen are one cross with every rule beside it
  if (S.crosses && S.F) {
    var spots = [], rings = {};
    here().forEach(function (x) {
      var named = {};
      x.where.forEach(function (w) { if (w.kind !== 'ion') named[w.id] = 1; });
      x.where.forEach(function (w) {
        if (w.kind === 'loop' || w.kind === 'circuit') return;
        if (w.kind === 'ion' && w.at && named[w.at]) { rings[w.id] = rings[w.id] || x.f0 === i; return; }
        var xy = whereXY(w); if (!xy) return;
        var sp = null;
        for (var j = 0; j < spots.length; j++) if (Math.hypot(spots[j].x - xy[0], spots[j].y - xy[1]) < 16 * k) { sp = spots[j]; break; }
        if (!sp) { sp = { x: xy[0], y: xy[1], items: [], fresh: false }; spots.push(sp); }
        if (sp.items.indexOf(x) < 0) sp.items.push(x);
        if (x.f0 === i) sp.fresh = true;
      });
    });
    for (var ri in rings) {
      var q2 = ionXY(ri); if (!q2) continue;
      g.appendChild(svgEl(doc, 'circle', { cx: q2[0], cy: q2[1], r: q2[2] + 2.2 * k, fill: 'none', stroke: RED,
        'stroke-width': ((rings[ri] ? 2.4 : 1.6) * k).toFixed(2), 'pointer-events': 'none' }));
    }
    spots.forEach(function (sp) { cross(doc, g, sp, k); });
  }
  // gauges: beside what a case names, the number its rule compares with its limit -- for every
  // failure that starts at this step, and every case Why shows at this step
  var gs = [], wc = S.why.cases;
  var whyHere = S.tab === 'step' && wc && wc.step === i + 1 && !wc.every_step;
  if (S.crosses && S.F) here().forEach(function (x) {
    if (x.gauge && x.f0 === i && !(whyHere && x.rule === wc.rule)) gs.push({ g: x.gauge, where: x.where, values: x.values });   // Why draws its own
  });
  if (whyHere) (wc.shown || []).forEach(function (c) { if (c.gauge && c.step) gs.push({ g: c.gauge, where: c.where, values: c.values }); });
  drawGauges(doc, g, gs, k);
  if (S.flash && S.flash.until > Date.now()) {
    var fx = whereXY(S.flash.where);
    if (fx) g.appendChild(svgEl(doc, 'circle', { cx: fx[0], cy: fx[1], r: 22 * k, fill: 'none', stroke: '#111827',
      'stroke-width': (2 * k).toFixed(2), 'stroke-dasharray': (4 * k) + ' ' + (3 * k), 'pointer-events': 'none' }));
  }
}

function drawGauges(doc, g, list, k) {
  var spots = [], drawn = 0;
  list.forEach(function (it) {
    if (drawn >= 12) return;
    // the ion the case is about (its `i = ion q1`), else the first ion or place it names
    var mine = Object.keys(it.values || {}).map(function (n) { return (/^ion (\S+)$/.exec(String(it.values[n])) || [])[1]; }).filter(Boolean);
    var ws = (it.where || []).filter(function (q) { return q.kind !== 'circuit' && q.kind !== 'loop'; });
    var w = ws.filter(function (q) { return q.kind === 'ion' && mine.indexOf(q.id) >= 0; })[0] ||
            ws.filter(function (q) { return q.kind === 'ion'; })[0] || ws[0];
    var xy = w && whereXY(w); if (!xy) return;
    // gauges of things close together stack under the first, each naming its own
    var sp = spots.filter(function (s) { return Math.hypot(s.x - xy[0], s.y - xy[1]) < 48 * k; })[0];
    if (!sp) { sp = { x: xy[0], y: xy[1], r: xy[2] || 6, n: 0 }; spots.push(sp); }
    var stack = sp.n++;
    if (stack >= 4) return;
    drawn++;
    xy = [sp.x, sp.y, sp.r];
    var G = it.g, top = Math.max(Math.abs(G.value), Math.abs(G.limit)) * 1.25 || 1, W = 62 * k, H = 6 * k;
    // under the place's own label (a site's name is drawn just below it), stacked when several share a spot
    var x0 = xy[0] - W / 2, y0 = xy[1] + (xy[2] || 6) + (76 + stack * 22) * k, ink = G.holds ? '#127a4a' : RED;
    if (!stack) g.appendChild(svgEl(doc, 'line', { x1: xy[0], y1: xy[1] + (xy[2] || 6), x2: xy[0], y2: y0 - 13 * k, stroke: ink,
      'stroke-width': (1 * k).toFixed(2), 'stroke-dasharray': (2 * k) + ' ' + (2 * k), 'pointer-events': 'none' }));
    g.appendChild(svgEl(doc, 'rect', { 'class': 'qdbg-gauge', x: x0 - 2 * k, y: y0 - 13 * k, width: W + 4 * k, height: H + 17 * k, rx: 3 * k, fill: '#ffffff',
      'fill-opacity': '0.88', stroke: ink, 'stroke-width': (0.8 * k).toFixed(2), 'pointer-events': 'none' }));
    g.appendChild(svgEl(doc, 'rect', { x: x0, y: y0, width: W, height: H, rx: 2 * k, fill: '#ebeae5', 'pointer-events': 'none' }));
    g.appendChild(svgEl(doc, 'rect', { x: x0, y: y0, width: (W * Math.max(0, Math.min(1, G.value / top))).toFixed(2), height: H, rx: 2 * k,
      fill: ink, 'fill-opacity': '0.85', 'pointer-events': 'none' }));
    var lx = x0 + W * Math.max(0, Math.min(1, G.limit / top));
    g.appendChild(svgEl(doc, 'line', { x1: lx, y1: y0 - 2 * k, x2: lx, y2: y0 + H + 2 * k, stroke: '#15141a', 'stroke-width': (1.6 * k).toFixed(2),
      'pointer-events': 'none' }));
    var t = svgEl(doc, 'text', { x: x0, y: y0 - 3 * k, 'font-size': (9.5 * k).toFixed(2), 'font-weight': '700', fill: ink,
      'font-family': 'ui-sans-serif,system-ui,sans-serif', 'pointer-events': 'none' });
    t.textContent = (w.kind === 'ion' ? w.id + ': ' : '') + num(G.value) + ' ' + (OPS[G.op] || G.op) + ' ' + num(G.limit);
    var tt = svgEl(doc, 'title', {}); tt.textContent = G.text + ' (room ' + num(G.room) + ')';
    t.appendChild(tt);
    g.appendChild(t);
  });
}

function label(doc, g, x, y, text, color, k) {
  var t = svgEl(doc, 'text', { x: x, y: y, 'font-size': (11 * k).toFixed(2), 'font-weight': '700', fill: color,
    stroke: '#ffffff', 'stroke-width': (3 * k).toFixed(2), 'paint-order': 'stroke', 'stroke-linejoin': 'round',
    'font-family': 'ui-sans-serif,system-ui,sans-serif', 'pointer-events': 'none' });
  t.textContent = text;
  g.appendChild(t);
}

function cross(doc, g, sp, k) {
  var s = (sp.fresh ? 9 : 7) * k, w = (sp.fresh ? 3.4 : 2.4) * k;
  var grp = svgEl(doc, 'g', { 'class': 'qdbg-x', cursor: 'pointer', 'data-rules': sp.items.map(function (x) { return x.rule; }).join(' ') });
  grp.appendChild(svgEl(doc, 'circle', { cx: sp.x, cy: sp.y, r: s + 4 * k, fill: '#ffffff', 'fill-opacity': '0.75', stroke: RED,
    'stroke-width': (1.2 * k).toFixed(2), 'stroke-opacity': sp.fresh ? '0.9' : '0.45' }));
  [[-1, -1, 1, 1], [-1, 1, 1, -1]].forEach(function (d) {
    grp.appendChild(svgEl(doc, 'line', { x1: sp.x + d[0] * s, y1: sp.y + d[1] * s, x2: sp.x + d[2] * s, y2: sp.y + d[3] * s,
      stroke: RED, 'stroke-width': w.toFixed(2), 'stroke-linecap': 'round', 'stroke-opacity': sp.fresh ? '1' : '0.7' }));
  });
  var ids = [], seen = {};
  sp.items.forEach(function (x) { if (!seen[x.rule]) { seen[x.rule] = 1; ids.push(x.rule); } });
  var tag = svgEl(doc, 'text', { x: sp.x + s + 5 * k, y: sp.y + 4 * k, 'font-size': (11.5 * k).toFixed(2), 'font-weight': '800', fill: RED,
    stroke: '#ffffff', 'stroke-width': (3.2 * k).toFixed(2), 'paint-order': 'stroke', 'stroke-linejoin': 'round',
    'font-family': 'ui-sans-serif,system-ui,sans-serif' });
  tag.textContent = ids.slice(0, 3).join(' · ') + (ids.length > 3 ? ' +' + (ids.length - 3) : '');
  grp.appendChild(tag);
  var tt = svgEl(doc, 'title', {});
  tt.textContent = sp.items.map(function (x) { return x.rule + ': ' + x.message; }).join('\n');
  grp.appendChild(tt);
  grp.addEventListener('click', function (e) {
    e.stopPropagation(); e.preventDefault();
    var x = sp.items[0];
    S.rules.open[x.rule] = true; showTab('rules'); selectFailure(x);
  }, true);
  g.appendChild(grp);
}

// a click on the stage while Pick is on watches what is under it
function onStageClick(e) {
  if (!S.picking || !S.B) return;
  e.stopPropagation(); e.preventDefault();
  var svg = S.B.svg, pt = svg.createSVGPoint();
  pt.x = e.clientX; pt.y = e.clientY;
  var m = svg.getScreenCTM(); if (!m) return;
  var q = pt.matrixTransform(m.inverse()), k = S.B.vbPerPx() || 1, best = null, bd = 18 * k;
  for (var ion in S.B.IONP) {
    var xy = ionXY(ion); if (!xy) continue;
    var d = Math.hypot(xy[0] - q.x, xy[1] - q.y);
    if (d < Math.max(bd, xy[2] + 3 * k)) { bd = d; best = ion; }
  }
  if (!best) {
    S.B.A.nodes.forEach(function (n) {
      var d = Math.hypot(S.B.px(n) - q.x, S.B.py(n) - q.y);
      if (d < bd) { bd = d; best = n.id; }
    });
  }
  if (!best) {
    S.B.A.segments.forEach(function (s) {
      var p = S.B.edgePoint(s.a, s.b, 0.5);
      if (p) { var d = Math.hypot(p.x - q.x, p.y - q.y); if (d < bd) { bd = d; best = s.id; } }
    });
  }
  if (best) { addWatch([best]); say('watching ' + best); }
}

// ------------------------------------------------------------------ watching

function addWatch(ids) {
  var added = [], bad = [];
  (ids || []).forEach(function (raw) {
    var id = String(raw).trim(); if (!id) return;
    if (S.watch.some(function (w) { return w.id === id; })) return;
    var kind = kindOf(id);
    if (!kind) { bad.push(id); return; }
    var used = S.watch.map(function (w) { return w.color; });
    var color = PALETTE.filter(function (c) { return used.indexOf(c) < 0; })[0] || PALETTE[S.watch.length % PALETTE.length];
    S.watch.push({ id: id, kind: kind, color: color, trail: true });
    added.push(id);
  });
  if (added.length || bad.length) { writeUrl(); refresh(); }
  if (bad.length) say((bad.length === 1 ? bad[0] + ' is' : bad.join(', ') + ' are') + ' not an ion, site, junction or rail here');
  return { added: added, unknown: bad };
}
function removeWatch(ids) {
  S.watch = S.watch.filter(function (w) { return (ids || []).indexOf(w.id) < 0; });
  writeUrl(); refresh();
}
function lookAt(id, i) {
  var w = typeof id === 'string' ? { id: id, kind: kindOf(id) } : id;
  var pos = posAfter(i), f = frameAt(i);
  if (w.kind === 'ion') {
    var at = pos[w.id], q = nbarAfter(i)[w.id];
    return { kind: 'ion', at: at === undefined ? null : at, at_kind: at ? nodeKind(at) : null,
             nbar: q === undefined ? null : +(+q).toFixed(4), this_step: acted(f)[w.id] ? describe(f, i) : null,
             moved: posBefore(i)[w.id] !== at };
  }
  if (w.kind === 'rail') {
    var r = rail(w.id) || {}, a = posBefore(i), crossing = [];
    for (var k in pos) if ((a[k] === r.a && pos[k] === r.b) || (a[k] === r.b && pos[k] === r.a)) crossing.push(k);
    (f.moves || []).forEach(function (m) {
      var p = m[1] || [];
      for (var j = 1; j < p.length; j++) if (((p[j - 1] === r.a && p[j] === r.b) || (p[j - 1] === r.b && p[j] === r.a)) && crossing.indexOf(m[0]) < 0) crossing.push(m[0]);
    });
    return { kind: 'rail', ends: [r.a, r.b], capacity: r.cap === undefined ? null : r.cap, crossing: crossing.sort(natural) };
  }
  var n = node(w.id) || {}, here_ = occupants(pos, w.id);
  return { kind: w.kind, ions: here_, capacity: n.cap === undefined ? null : n.cap,
           over: n.cap !== undefined && n.cap !== null && here_.length > n.cap,
           changed: occupants(posBefore(i), w.id).join() !== here_.join() };
}
function lookText(L) {
  if (L.kind === 'ion') return (L.at ? 'at ' + L.at + (L.at_kind === 'junction' ? ' (junction)' : '') : 'in transit') +
    (L.nbar !== null ? ' · n̄ ' + L.nbar : '') + (L.this_step ? ' · ' + L.this_step : '');
  if (L.kind === 'rail') return (L.crossing.length ? 'crossed by ' + L.crossing.join(', ') : 'nobody crosses') +
    (L.capacity !== null ? ' · capacity ' + L.capacity : '');
  return (L.ions.length ? L.ions.join(', ') : 'empty') + (L.capacity !== null ? ' · ' + L.ions.length + '/' + L.capacity : '') +
    (L.over ? ' · OVER CAPACITY' : '');
}
function trace(id, from, to, limit) {
  var kind = kindOf(id);
  if (!kind) throw new Error(id + ' is not an ion, site, junction or rail of this program');
  var a = Math.max(0, (from || 1) - 1), b = Math.min(S.n - 1, (to || S.n) - 1), ev = eventsOf(id), out = [];
  for (var i = a; i <= b; i++) {
    if (i !== a && !ev[i]) continue;
    out.push(Object.assign({ step: i + 1, instruction: describe(frameAt(i), i) }, lookAt({ id: id, kind: kind }, i)));
    if (out.length >= (limit || 200)) return { entity: id, kind: kind, events: out, truncated: true };
  }
  return { entity: id, kind: kind, events: out, truncated: false };
}

// ------------------------------------------------------------------ Python (the rule language)

var PY = { w: null, seq: 0, wait: {}, state: 'off', note: '', ready: null, key: null, digest: null };
// in the person's workspace the same module runs in the workspace's own Python, behind its service
// (POST /api/debug/web): nothing to download, and the answers are the ones this page's worker gives
var VIA_SERVICE = !!(CFG.python && CFG.python.backend === 'service' && CFG.python.endpoint);
function pyStart() {
  if (PY.ready) return PY.ready;
  if (VIA_SERVICE) { PY.state = 'ready'; PY.ready = Promise.resolve(); return PY.ready; }
  if (typeof Worker === 'undefined') return Promise.reject(new Error('this browser cannot run the rule language (no workers)'));
  PY.state = 'loading';
  // the smallest WebAssembly module there is: a page whose policy refuses WebAssembly says so here,
  // at once, where the runtime itself would only stop answering
  var probe = (typeof WebAssembly === 'object' && WebAssembly.compile)
    ? WebAssembly.compile(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]))
    : Promise.reject(new Error('this browser has no WebAssembly'));
  PY.ready = probe.then(null, function (e) {
    PY.state = 'failed';
    PY.note = 'the rule language cannot run on this page: ' + (/Content Security|wasm-unsafe-eval|unsafe-eval/i.test(String(e && e.message))
      ? 'the page\'s security policy refuses WebAssembly' : String((e && e.message) || e));
    renderPy();
    throw new Error(PY.note);
  }).then(function () { return new Promise(function (resolve, reject) {
    try { PY.w = new Worker(CFG.python.worker || 'worker.js', { type: 'module' }); }
    catch (e) { PY.state = 'failed'; PY.note = String(e.message || e); reject(e); return; }
    var fail = function (why) {
      PY.state = 'failed'; PY.note = 'the rule language could not start in this browser: ' + why;
      for (var id in PY.wait) { PY.wait[id][1](new Error(PY.note)); delete PY.wait[id]; }
      renderPy(); reject(new Error(PY.note));
    };
    var slow = setTimeout(function () { if (PY.state === 'loading') fail('it did not answer in two minutes (a slow connection, or a page policy refusing WebAssembly)'); }, 120000);
    PY.w.onmessage = function (e) {
      var m = e.data || {};
      if (m.fatal) { clearTimeout(slow); fail(m.fatal); return; }
      if (m.progress) { PY.note = m.progress; say(m.progress); renderPy(); return; }
      var cb = PY.wait[m.id]; if (!cb) return;
      delete PY.wait[m.id];
      if (m.ok) cb[0](m.out); else cb[1](new Error(m.error));
    };
    PY.w.onerror = function (e) { PY.state = 'failed'; PY.note = 'the rule language did not start: ' + (e.message || 'an error'); renderPy(); reject(new Error(PY.note)); };
    send(null, []).then(function () { clearTimeout(slow); PY.state = 'ready'; renderPy(); resolve(); }, function (e) { clearTimeout(slow); fail(e.message); });
  }); });
  return PY.ready;
}
function send(fn, args) {
  if (VIA_SERVICE) {
    return fetch(CFG.python.endpoint, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
                                        body: JSON.stringify({ fn: fn, args: args }) }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(((j || {}).error || {}).message || 'the workspace answered ' + r.status);
        return j.text;
      });
    });
  }
  return new Promise(function (res, rej) {
    var id = ++PY.seq;
    PY.wait[id] = [res, rej];
    PY.w.postMessage({ id: id, fn: fn, args: args });
  });
}
function pyJSON(fn, args) {
  return pyStart().then(function () { return send(fn, args); }).then(function (out) {
    var r = JSON.parse(out);
    if (!r.ok) throw new Error(r.error || 'the rule language refused');
    return r;
  });
}
// The device and programme as the Studio exports them.  The program is view-only here, so it is
// exported once per program opened, not on every call: an export of a Goal 3 program is a few
// hundred kilobytes, and Why, watch expressions and conditions call Python on every step.  In a
// Studio page's own panel the person may still edit (the Design page), so there it is exported
// again when the Studio's program changes (its frames are a new array then).
function exported() {
  if (!S.win || !S.win.EDITOR) throw new Error('open a program first');
  if (S.pair && S.pair.frames === S.frames) return S.pair;
  var pair;
  try { pair = S.win.EDITOR.exportPair(); }
  catch (e) { throw new Error('the Studio cannot export this design: ' + (e.message || e)); }
  var tsir = completeExport(pair.tsir.text, S.frames);
  S.pair = { arch: pair.arch.text, tsir: tsir, frames: S.frames,
             digest: pair.arch.text.length + ':' + tsir.length + ':' + hash(tsir) + hash(pair.arch.text) };
  return S.pair;
}
// The Studio's export (Q.framesToTsir) writes a program back from the animation's frames, and drops
// what the rules need but the animation's writer did not ask for: a single-ion pulse's ions (a frame
// keeps them as `acts`), every gate's angles (`params`), and the step annotations the page keeps
// (`batch`, `round`, ...).  Without them R34 and R12 judged pulses that touched no ion, and W10
// compared no angles (found 2026-12-01).  A physical swap and the chain positions an instruction
// states (`at`) are frame fields, and the export writes them itself.  The frames carry all of it, one frame per instruction: it is put back here, so the
// rules judge the program the page shows as the grader judges the program it was drawn from.
// `c2lr_merge` and `c2lr_merged` are a C2LR cool that merges the legs of the gate after it, and that
// gate: without them the replay cools unmerged crystals, and R7 failed on every lattice page whose
// own verdict passes it (found 2026-12-19).  `train` and `recool` are a step that follows the one
// before it and a re-cool (docs/tsir.md): without them the replay times the first as a step of its own
// and the second as a full cooling, and HS8 has no re-cool to judge.  The list is every note a frame
// keeps (qccd/viz/render.py), and tests/test_debug.py holds the two lists together.
// A machine whose units run side by side has a recorded clock: a frame says how far it moves
// (`advance`, us).  The starts and ends are written from it, or the replay would add the units' steps
// up one after another and heat every ion for all of them (R7 failed on 16 units).
var EXPORT_META = ['batch', 'check', 'kind', 'round', 'group', 'phase', 'trigger', 'hops', 'window', 'call',
                   'c2lr_merge', 'c2lr_merged', 'train', 'recool'];
function completeExport(text, frames) {
  var doc;
  try { doc = JSON.parse(text); } catch (e) { return text; }
  (doc.instructions || []).forEach(function (d, i) {
    var f = frames && frames[i];
    if (!f || (f.id !== undefined && f.id !== d.id)) return;
    if (d.type === 'gate') {
      if (!(d.ions && d.ions.length) && !(d.pairs && d.pairs.length) && f.acts && f.acts.length) {
        var ions = [], single = f.acts.every(function (a) { return a.length === 1; });
        f.acts.forEach(function (a) { a.forEach(function (x) { ions.push(x); }); });
        d.ions = ions;
        if (single) d.arity = 1;
      }
      if (f.params && f.params.length && !(d.params && d.params.length)) d.params = f.params.map(function (p) { return p.slice(); });
    }
    var m = d.meta || {};
    EXPORT_META.forEach(function (k) { if (f[k] !== undefined && m[k] === undefined) m[k] = f[k]; });
    if (Object.keys(m).length) d.meta = m;
  });
  if (frames && frames.length && frames.length === (doc.instructions || []).length &&
      frames.every(function (f) { return f.advance !== undefined; })) {
    var now = 0;
    doc.instructions.forEach(function (d, i) { d.t0 = Math.round(now * 1000); now += frames[i].advance; d.t1 = Math.round(now * 1000); });
    doc.meta = Object.assign({}, doc.meta, { clock: 'recorded' });
  }
  return JSON.stringify(doc);
}
// What the rules judge: the program the page was drawn from.  A page with a "Download and reproduce"
// zip (every Goal 3 point) carries the very documents the grader judged -- the machine, the program
// with its own notes (which ions are data, which spares), and the certificate with the circuit -- so
// they are read from there; any other page, from the Studio's export, completed from its frames.
function b64(buf) {
  var u = new Uint8Array(buf), out = '', CH = 0x8000;
  for (var i = 0; i < u.length; i += CH) out += String.fromCharCode.apply(null, u.subarray(i, i + CH));
  return btoa(out);
}
function sourcePair() {
  if (S.pairP && S.pairP.frames === S.frames) return S.pairP.p;
  var frames = S.frames, rep = S.B && S.B.D && S.B.D.reproduce, href = rep && rep.href;
  var p;
  if (href && !S.broken && S.src && !VIA_SERVICE) {
    p = fetch(new URL(href, S.win.location.href).href).then(function (r) {
      if (!r.ok) throw new Error('the zip answered ' + r.status);
      return r.arrayBuffer();
    }).then(function (buf) { return pyJSON('unpack_reproduce', [b64(buf)]); }).then(function (r) {
      if ((JSON.parse(r.tsir).instructions || []).length !== S.n) throw new Error('the zip holds another program');
      return { arch: r.arch, tsir: r.tsir, cert: r.certificate || '', from: 'zip', frames: frames,
               digest: 'zip:' + r.tsir.length + ':' + hash(r.tsir) + hash(r.arch) };
    }).catch(function () { return exported(); });
  } else {
    p = Promise.resolve().then(exported);
  }
  S.pairP = { frames: frames, p: p };
  return p;
}
function pySession() {
  if (!S.win || !S.win.EDITOR) return Promise.reject(new Error('open a program first'));
  var model = (S.B.D && S.B.D.model) || null;
  return pyStart().then(sourcePair).then(function (pair) {
    S.pair = pair;
    if (PY.key && PY.digest === pair.digest) return PY.key;
    return pyJSON('open_session', [pair.arch, pair.tsir, JSON.stringify(model), S.title || 'programme', pair.cert || '']).then(function (r) {
      PY.key = r.key; PY.digest = pair.digest; PY.summary = r.summary;
      PY.aligned = r.summary.steps === S.n;
      return r.key;
    });
  });
}
function hash(s) { var h = 2166136261; for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); }
function pyCall(verb, args) {
  return pySession().then(function (key) { return pyJSON('call', [key, verb, JSON.stringify(args || {})]); });
}

// ------------------------------------------------------------------ rules

// Check: the rule set and your own rules together ("all"), your rules alone ("mine"), or the set's
// rules named in `only`.  Every verdict comes back at once, each failure located.
function runCheck(opts) {
  opts = opts || {};
  if (opts.rules !== undefined) S.rules.set = String(opts.rules);
  if (opts.assertions !== undefined) S.rules.assertions = String(opts.assertions);
  if (!S.B) return Promise.reject(new Error('open a program first'));
  var mine = opts.scope === 'mine';
  if (mine && !String(S.rules.assertions || '').trim()) {
    S.rules.error = 'Your rules are empty: write one, load a file, or insert an example first';
    say(S.rules.error); renderRules(); return Promise.reject(new Error(S.rules.error));
  }
  S.rules.running = true; S.rules.error = ''; S.rules.scope = mine ? 'mine' : (opts.only ? 'only' : 'all');
  if (S.tab === 'rules') renderRules();
  var t0 = Date.now();
  var set = mine ? null : setArg();
  var args = { rules: set, assertions: S.rules.assertions || null, limit: 400 };
  if (opts.only) args.only = opts.only;
  say(PY.state === 'ready' ? 'checking…' : 'starting the rule checker (once), then checking…');
  return pyCall('check', args).then(function (r) {
    S.rules.running = false; S.rules.stale = false;
    S.rules.result = r; S.rules.ms = Date.now() - t0;
    S.rules.shown = {};
    S.rules.open = {};
    r.rules.forEach(function (x) { if (x.verdict === 'fails') S.rules.shown[x.id] = true; });
    if (S.rfilter !== 'all' && !r.rules.some(function (x) { return verdictClass(x.verdict) === S.rfilter; })) S.rfilter = 'all';
    indexFailures();
    S.tl = null;
    writeUrl();
    say(r.failing.length ? plural(r.failing.length, 'rule') + ' fail: ' + r.failing.join(', ') + ' (failure ▶ goes to the first)'
                         : 'every rule that applies holds');
    if (S.tab === 'rules') renderRules();
    refresh();
    lessonTick();
    return r;
  }, function (e) {
    S.rules.running = false; S.rules.error = String(e.message || e);
    say(S.rules.error); if (S.tab === 'rules') renderRules();
    throw e;
  });
}
function verdictClass(v) { return v === 'fails' ? 'fails' : v === 'holds' ? 'holds' : 'na'; }

// the located failures, by frame: `at[i]` every failure crossed out at frame i
function indexFailures() {
  var r = S.rules.result; if (!r) { S.F = null; return; }
  var list = [], always = [];
  r.rules.forEach(function (x) {
    (x.failures || []).forEach(function (f) {
      var e = { rule: x.id, title: x.title, message: f.message, where: f.where || [], instant: f.instant, phase: f.phase,
                step: f.step, until: f.until, values: f.values, gauge: f.gauge || null };
      if (f.step === null || f.step === undefined) { e.f0 = 0; e.f1 = S.n - 1; e.always = true; always.push(e); }
      else { e.f0 = Math.max(0, Math.min(S.n - 1, f.step - 1)); e.f1 = Math.max(e.f0, Math.min(S.n - 1, (f.until || f.step) - 1)); }
      list.push(e);
    });
  });
  var at = new Array(S.n), starts = {};
  list.forEach(function (e) {
    if (!S.rules.shown[e.rule]) return;
    for (var i = e.f0; i <= e.f1; i++) (at[i] || (at[i] = [])).push(e);
    if (!e.always) starts[e.f0] = 1;
  });
  S.F = { list: list, at: at, starts: Object.keys(starts).map(Number).sort(function (a, b) { return a - b; }), always: always };
}
function here() { return (S.F && S.F.at[S.cur]) || []; }

function selectFailure(x) {
  if (!x) return;
  goto(x.f0);
  var w = x.where.filter(function (q) { return q.kind !== 'circuit' && q.kind !== 'loop'; })[0];
  if (w) { S.flash = { where: w, until: Date.now() + 2400 }; paint(); setTimeout(paint, 2500); }
  say(x.rule + ' at step ' + (x.f0 + 1) + (x.f1 > x.f0 ? '–' + (x.f1 + 1) : '') + ': ' + x.message);
}

// ------------------------------------------------------------------ the panels

function refresh() {
  if (!S.B) return;
  var inp = $('dStep');
  if (inp && document.activeElement !== inp) inp.value = String(S.cur + 1);
  paint();
  // what depends on the step: this step's tab, the error card, the cursor on the timeline.  The
  // Rules tab does not change with the step (its list is the whole program's), so stepping never
  // rebuilds it -- it was most of a step's time with a long result open.
  if (S.tab === 'step') renderStep();
  else if (S.tab === 'watch') renderWatch();
  else if (S.tab === 'learn') renderLearn();
  else if (S.tab === 'breaks' || S.tab === 'report') renderPane();
  renderErr();
  drawTimeline();
  failCount();
  writeUrl();
  if (S.exprs.length && S.tab === 'watch') evalExprs();
  if (S.tab === 'step' && S.rules.result && (S.why.at !== S.cur || S.why.key !== whyKey())) whySoon();
  lessonTick();
}
// beside the failure buttons: how many steps start a failure, and which of them this is
function failCount() {
  var el = $('dFails'); if (!el) return;
  var st = failureStarts();
  if (!S.F) { el.textContent = ''; el.title = 'check the rules first'; return; }
  var k = st.indexOf(S.cur);
  el.textContent = st.length ? (k >= 0 ? (k + 1) + ' / ' + st.length : st.length + '') : '0';
  el.title = st.length ? plural(st.length, 'step') + ' where a rule starts failing' : 'no rule fails';
  el.className = 'q-fcount' + (st.length ? ' q-bad' : ' q-ok');
}

function showTab(t) {
  S.tab = tabName(t);
  Array.prototype.forEach.call(document.querySelectorAll('#dTabs [role=tab]'), function (b) {
    b.setAttribute('aria-selected', b.getAttribute('data-tab') === S.tab ? 'true' : 'false');
  });
  Array.prototype.forEach.call(document.querySelectorAll('#dbgSide .q-pane'), function (p) {
    p.hidden = p.getAttribute('data-pane') !== S.tab;
  });
  renderPane();
  if (S.tab === 'step' && S.B && S.rules.result && (S.why.at !== S.cur || S.why.key !== whyKey())) whySoon();
  writeUrl();
}

function renderPane() {
  var t = S.tab;
  if (t === 'rules') renderRules();
  else if (t === 'step') renderStep();
  else if (t === 'learn') renderLearn();
  else if (t === 'watch') renderWatch();
  else if (t === 'breaks') renderBreaks();
  else if (t === 'report') renderReport();
}

function ent(id, kind) {
  return '<button type="button" class="q-ent" data-hint="debug:entity" data-ent="' + esc(id) + '" title="watch ' + esc(id) + '">' + esc(id) + '</button>';
}
function stateOf(i) {
  var f = frameAt(i), pos = posAfter(i), over = [], counts = {}, k;
  for (k in pos) if (pos[k]) counts[pos[k]] = (counts[pos[k]] || 0) + 1;
  for (k in counts) { var n = node(k); if (n && n.cap !== undefined && n.cap !== null && counts[k] > n.cap) over.push({ place: k, ions: counts[k], capacity: n.cap }); }
  var q = nbarAfter(i), hot = Object.keys(q).sort(function (a, b) { return q[b] - q[a]; }).slice(0, 5)
    .map(function (x) { return { ion: x, nbar: +(+q[x]).toFixed(4) }; });
  var fails = here().filter(function (x) { return true; }).map(function (x) {
    return { rule: x.rule, message: x.message, from: x.f0 + 1, until: x.f1 + 1, starts_here: x.f0 === i, where: x.where };
  });
  var watched = {};
  S.watch.forEach(function (w) { watched[w.id] = lookAt(w, i); });
  var bg = backgroundAt(i), cooling = null;
  if (bg) cooling = { role: bg.open === i ? 'opens' : bg.close === i ? 'closes' : 'under', cooling_step: bg.open + 1,
                      closes_at_step: bg.close < 0 ? null : bg.close + 1, ions: bg.ions.slice() };
  return { step: i + 1, of: S.n, type: f.type, class: f.cls || null, instruction: describe(f, i), moved: movedIn(i),
           background: cooling,
           over_capacity: over, hottest: hot, watch: watched, failures: fails, notes: notesAt(i + 1),
           checked: !!S.rules.result, stale: !!S.rules.stale };
}

// THIS STEP: the instruction, the failures that are here, every rule at work at this step (what
// was the Why tab), then what moved, what you watch and the hottest ions (what was the State tab).
function renderStep() {
  var el = $('pStep'); if (!el) return;
  if (!S.B) { el.innerHTML = '<p class="q-mut">Open a program first.</p>'; return; }
  var st = stateOf(S.cur), f = frameAt(S.cur);
  var h = '<h3>Step ' + st.step + ' <span class="q-mut">/ ' + st.of + '</span> <code>' + esc(st.type) + '</code>' +
          (st.class ? ' <code>' + esc(st.class) + '</code>' : '') + '</h3>';
  h += '<p class="q-what">' + esc(st.instruction) + '</p>';
  if (st.background) {
    // which background cooling is open at this step, and where it closes
    var bgc = st.background, go = function (n) {
      return '<button type="button" class="q-mini" data-hint="debug:why:gostep" data-go="' + n + '">step ' + n + '</button>';
    };
    var who = bgc.ions.slice(0, 6).map(function (x) { return ent(x); }).join(' ') + (bgc.ions.length > 6 ? ' \u2026' : '');
    var end = bgc.closes_at_step === null ? 'no barrier closes it before the program ends (R0)'
            : 'the barrier at ' + go(bgc.closes_at_step) + ' closes it';
    h += '<p class="q-what"><b>Background cooling</b> ' + (
      bgc.role === 'opens' ? 'starts here on ' + who + ': the steps after it run while it lasts, and ' + end + '. The ions are cold from there on, not before.'
      : bgc.role === 'closes' ? 'of ' + go(bgc.cooling_step) + ' ends here: the clock waits for what is left of the cooling\u2019s time, and ' + who + ' ' + (bgc.ions.length === 1 ? 'is' : 'are') + ' cold from here on.'
      : 'of ' + go(bgc.cooling_step) + ' is still running on ' + who + ' while this step runs; ' + end + '. Nothing may reach those ions or their sites until then (R0).') + '</p>';
  }
  if (S.rules.result) {
    var fl = st.failures;
    h += '<h4>' + (fl.length ? '<span class="q-bad">\u2717 ' + plural(fl.length, 'failure') + ' here</span>' : '<span class="q-ok">\u2713 no rule fails here</span>') +
         (S.rules.stale ? ' <span class="q-mut">(the program changed since it was checked)</span>' : '') + '</h4>';
    if (fl.length) h += '<ul class="q-fails">' + fl.slice(0, 30).map(function (x, j) {
      return '<li><button type="button" class="q-fl" data-hint="debug:failure" data-fi="' + j + '"><b>' + esc(x.rule) + '</b> ' +
        (x.starts_here ? '<span class="q-new">starts here</span> ' : '<span class="q-mut">since step ' + x.from + '</span> ') + esc(x.message) + '</button></li>';
    }).join('') + '</ul>';
    h += whyHTML();
  } else {
    h += '<div class="q-callout">Check the rules first, in <b>Rules</b>: then this tab lists every rule at this step, how many cases ' +
         'it judges here and whether they hold, with the values each case compares. ' +
         '<button type="button" class="q-mini" data-hint="debug:step:check" id="sCheck">Check all</button></div>';
  }
  if (st.notes.length) h += '<h4>Notes at this step</h4>' + notesHTML(st.notes);
  if (f.moves && f.moves.length) {
    h += '<details' + (f.moves.length <= 12 ? ' open' : '') + '><summary>' + plural(f.moves.length, 'ion') + ' move</summary><ul class="q-kv">' +
      f.moves.slice(0, 40).map(function (m) { return '<li>' + ent(m[0]) + ' <span class="q-mut">' + esc((m[1] || []).join(' \u2192 ')) + '</span></li>'; }).join('') +
      (f.moves.length > 40 ? '<li class="q-mut">\u2026 and ' + (f.moves.length - 40) + ' more</li>' : '') + '</ul></details>';
  } else if (st.moved.length) {
    h += '<p><b>Moved:</b> ' + st.moved.slice(0, 40).map(function (x) { return ent(x); }).join(' ') + (st.moved.length > 40 ? ' \u2026' : '') + '</p>';
  }
  if (st.over_capacity.length) h += '<p class="q-bad"><b>Over capacity:</b> ' + st.over_capacity.map(function (o) { return ent(o.place) + ' ' + o.ions + '/' + o.capacity; }).join(', ') + '</p>';
  if (S.watch.length) {
    h += '<h4>Watched</h4><ul class="q-kv">' + S.watch.map(function (w) {
      return '<li><i class="q-dot" style="background:' + w.color + '"></i>' + ent(w.id) + ' <span class="q-mut">' + esc(lookText(st.watch[w.id])) + '</span></li>';
    }).join('') + '</ul>';
  }
  if (st.hottest.length && st.hottest[0].nbar > 0) {
    h += '<h4>Hottest ions <span class="q-mut">(n\u0304, the Studio\'s heating)</span></h4><p>' +
      st.hottest.map(function (x) { return ent(x.ion) + ' ' + x.nbar; }).join(' \u00b7 ') + '</p>';
  }
  var keep = el.scrollTop;
  el.innerHTML = h;
  el.scrollTop = keep;
  Array.prototype.forEach.call(el.querySelectorAll('.q-fl[data-fi]'), function (b) {
    b.onclick = function () { var x = here()[+b.getAttribute('data-fi')]; if (x) selectFailure(x); };
  });
  if ($('sCheck')) $('sCheck').onclick = function () { runCheck({}).catch(function () { /* said */ }); };
  wireWhy(el);
  wireGo(el);
  wireEnts(el);
  wireNotes(el);
}
function wireEnts(el) {
  Array.prototype.forEach.call(el.querySelectorAll('.q-ent'), function (b) {
    b.onclick = function () { addWatch([b.getAttribute('data-ent')]); };
  });
}

function allIds() {
  if (!S.B) return [];
  return ions().concat(S.B.A.nodes.map(function (n) { return n.id; }), S.B.A.segments.map(function (s) { return s.id; }));
}

function renderWatch() {
  var el = $('pWatch');
  if (!S.B) { el.innerHTML = '<p class="q-mut">Open a program to watch its ions, sites, junctions and rails.</p>'; return; }
  var ids = allIds();
  var h = '<p class="q-mut q-small">Highlight and follow parts of the machine: each gets a colour on the picture, ions a trail; ' +
          'the arrows below go to the steps where any of them changes (Alt+\u2190 / Alt+\u2192).</p>' +
          '<div class="q-row"><button id="dPrevEv" type="button" class="q-ev" data-hint="debug:prevevent" title="previous step where something you watch changes (Alt+Left)">\u25C0 change</button>' +
          '<button id="dNextEv" type="button" class="q-ev" data-hint="debug:nextevent" title="next step where something you watch changes (Alt+Right)">change \u25B6</button>' +
          '<span class="q-grow"></span>' +
          '<button id="dIsolate" type="button" class="q-tgl' + (S.isolate ? ' q-on' : '') + '" aria-pressed="' + S.isolate + '" data-hint="debug:isolate">Isolate</button>' +
          '<button id="dTrails" type="button" class="q-tgl' + (S.trails ? ' q-on' : '') + '" aria-pressed="' + S.trails + '" data-hint="debug:trails">Trails</button></div>' +
          '<div class="q-row"><input id="wIn" list="wIds" placeholder="q0, C3, J1 …" data-hint="debug:watch:input" aria-label="ids to watch">' +
          '<datalist id="wIds">' + ids.slice(0, 3000).map(function (x) { return '<option value="' + esc(x) + '">'; }).join('') + '</datalist>' +
          '<button type="button" id="wAdd" data-hint="debug:watch:add">Watch</button></div>' +
          '<div class="q-row"><button type="button" id="wSel" data-hint="debug:watch:selection">Watch the Studio\'s selection</button>' +
          '<button type="button" id="wPick" class="q-tgl' + (S.picking ? ' q-on' : '') + '" aria-pressed="' + S.picking + '" data-hint="debug:watch:pick">Pick on the picture</button></div>';
  if (S.watch.length) {
    h += '<ul class="q-wl">' + S.watch.map(function (w, j) {
      var L = lookAt(w, S.cur);
      return '<li><i class="q-dot" style="background:' + w.color + '"></i><b>' + esc(w.id) + '</b> <span class="q-mut">' + esc(w.kind) + '</span>' +
        '<span class="q-grow"></span>' +
        '<button type="button" class="q-mini" data-hint="debug:watch:prev" data-w="' + j + '" data-a="prev" title="previous step where ' + esc(w.id) + ' changes">◀</button>' +
        '<button type="button" class="q-mini" data-hint="debug:watch:next" data-w="' + j + '" data-a="next" title="next step where ' + esc(w.id) + ' changes">▶</button>' +
        (w.kind === 'ion' ? '<button type="button" class="q-mini q-tgl' + (w.trail !== false ? ' q-on' : '') + '" data-hint="debug:watch:trail" data-w="' + j + '" data-a="trail" title="trail">trail</button>' : '') +
        '<button type="button" class="q-mini" data-hint="debug:watch:remove" data-w="' + j + '" data-a="del" title="stop watching" aria-label="stop watching ' + esc(w.id) + '">×</button>' +
        '<div class="q-sub">' + esc(lookText(L)) + '</div></li>';
    }).join('') + '</ul>';
    h += '<p><button type="button" id="wClear" data-hint="debug:watch:clear">Stop watching all</button></p>';
  }
  h += '<h4>Watch expressions <span class="q-mut">(the rule language, with t the instant after this step)</span></h4>' +
       '<div class="q-row"><input id="xIn" placeholder="occupancy(&quot;C0&quot;, t)" data-hint="debug:expr:input" aria-label="an expression">' +
       '<button type="button" id="xAdd" data-hint="debug:expr:add">Add</button></div>';
  if (S.exprs.length) h += '<ul class="q-wl">' + S.exprs.map(function (x, j) {
    var v = S.exprVals[x];
    return '<li><code>' + esc(x) + '</code><span class="q-grow"></span><b class="' + (v && v.error ? 'q-bad' : '') + '">' +
      esc(v === undefined ? '…' : (v.error || v.text)) + '</b>' +
      '<button type="button" class="q-mini" data-hint="debug:expr:remove" data-x="' + j + '" aria-label="remove">×</button></li>';
  }).join('') + '</ul>';
  el.innerHTML = h;
  var inp = $('wIn');
  $('dPrevEv').onclick = function () { nextEvent(true); };
  $('dNextEv').onclick = function () { nextEvent(false); };
  $('dIsolate').onclick = function () { S.isolate = !S.isolate; renderWatch(); paint(); };
  $('dTrails').onclick = function () { S.trails = !S.trails; renderWatch(); paint(); };
  $('wAdd').onclick = function () { addWatch(inp.value.split(/[\s,]+/)); inp.value = ''; };
  inp.onkeydown = function (e) { if (e.key === 'Enter') $('wAdd').onclick(); };
  $('wSel').onclick = function () {
    var sel = [];
    try { sel = (S.win.EDITOR.selection() || []).map(function (s) { return s.id; }); } catch (e) { sel = []; }
    if (!sel.length) say('nothing is selected in the Studio: click a site, junction or rail there first (or use Pick)');
    else addWatch(sel);
  };
  $('wPick').onclick = function () { S.picking = !S.picking; renderWatch(); say(S.picking ? 'click an ion, site, junction or rail on the picture to watch it' : ''); };
  if ($('wClear')) $('wClear').onclick = function () { S.watch = []; writeUrl(); refresh(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-w]'), function (b) {
    b.onclick = function () {
      var w = S.watch[+b.getAttribute('data-w')], a = b.getAttribute('data-a'); if (!w) return;
      if (a === 'del') removeWatch([w.id]);
      else if (a === 'trail') { w.trail = w.trail === false; paint(); renderWatch(); }
      else nextEvent(a === 'prev', w.id);
    };
  });
  var xi = $('xIn');
  $('xAdd').onclick = function () { var v = xi.value.trim(); if (v && S.exprs.indexOf(v) < 0) S.exprs.push(v); xi.value = ''; renderWatch(); evalExprs(); };
  xi.onkeydown = function (e) { if (e.key === 'Enter') $('xAdd').onclick(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-x]'), function (b) {
    b.onclick = function () { S.exprs.splice(+b.getAttribute('data-x'), 1); renderWatch(); };
  });
}
var exprTimer = null;
function evalExprs() {
  if (!S.exprs.length) return;
  clearTimeout(exprTimer);
  exprTimer = setTimeout(function () {
    var at = S.cur + 1;
    pyCall('value', { exprs: S.exprs.slice(), step: at }).then(function (r) {
      if (S.cur + 1 !== at) return;
      S.exprVals = {};
      r.values.forEach(function (v) { S.exprVals[v.expr] = v; });
      if (S.tab === 'watch') renderWatch();
    }, function (e) {
      S.exprs.forEach(function (x) { S.exprVals[x] = { error: String(e.message || e) }; });
      if (S.tab === 'watch') renderWatch();
    });
  }, 180);
}

function renderPy() {
  var el = $('pyState'); if (!el) return;
  el.textContent = VIA_SERVICE ? '' : PY.state === 'off' ? 'The rule language loads the first time you check (about 13 MB, once).'
    : PY.state === 'loading' ? (PY.note || 'loading the rule language…')
    : PY.state === 'failed' ? PY.note : '';
}

function verdictBadge(v, n) {
  if (v === 'holds') return '<span class="q-vb q-ok">✓ holds</span>';
  if (v === 'fails') return '<span class="q-vb q-bad">✗ fails' + (n ? ' ×' + n : '') + '</span>';
  if (v === 'does not apply') return '<span class="q-vb q-na">does not apply</span>';
  return '<span class="q-vb q-na">could not be checked</span>';
}

// ------------------------------------------------------------------ the Rules tab
//
// Four views.  Check: a rule set and/or your own assertions, judged on the program.  Find a rule:
// every rule the website knows, searchable, grouped as the Rules page groups them, each written
// out with its words highlighted and one click from your assertions.  Learn to write one: the
// language in a few lines and a cookbook of worked examples, pattern by pattern.  Words: every
// word the language has, what it gives and what it means.  (Until 2026-11-30 the tab offered the
// chosen rule set as one long text and five examples; a reader could not find "all ions moving
// together move the same way" in it, let alone learn to write it.)

var LIB = CFG.library || { groups: [], rules: [] };
var LIB_BY = {};
LIB.rules.forEach(function (r) { LIB_BY[r.id] = r; });
var KW = {};
(CFG.keywords || []).forEach(function (k) { KW[k] = 1; });
var WORDS = {};
(CFG.words || []).forEach(function (w) { WORDS[w.w] = w; });

// a formula as the checker reads it: keywords, the language's words (with their meaning on
// hover), names in quotes, numbers, a rule's id; a call to a word the language does not have is
// marked, which is most of what goes wrong when a rule is first written
function hl(text) {
  var out = '', re = /"(?:[^"\\]|\\.)*"?|[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?(?:e-?\d+)?|<=|>=|!=|\s+|[^\sA-Za-z0-9_"]/g, m, prev = '';
  while ((m = re.exec(text))) {
    var t = m[0], rest = text.slice(re.lastIndex);
    if (t.charAt(0) === '"') out += '<span class="q-hs">' + esc(t) + '</span>';
    else if (/^\s+$/.test(t)) out += esc(t);
    else if (/^\d/.test(t)) out += '<span class="q-hn">' + esc(t) + '</span>';
    else if (/^[A-Za-z_]/.test(t)) {
      if (KW[t]) out += '<span class="q-hk">' + t + '</span>';
      else if (WORDS[t]) out += '<span class="q-hw" title="' + esc(WORDS[t].sig + ' → ' + WORDS[t].ret + ': ' + WORDS[t].m) + '">' + t + '</span>';
      else if (prev === 'assert' && /^[A-Za-z][A-Za-z0-9_]*$/.test(t)) out += '<span class="q-hi">' + t + '</span>';
      else if (/^\s*\(/.test(rest)) out += '<span class="q-hu" title="not a word of the rule language: see Words">' + t + '</span>';
      else out += '<span class="q-hv">' + t + '</span>';
    } else out += '<span class="q-ho">' + esc(t) + '</span>';
    if (!/^\s+$/.test(t)) prev = t;
  }
  return out;
}
// the words a text calls that the language does not have
function unknownWords(text) {
  var bad = {}, re = /"(?:[^"\\]|\\.)*"|([A-Za-z_][A-Za-z0-9_]*)\s*\(/g, m;
  while ((m = re.exec(text))) if (m[1] && !WORDS[m[1]] && !KW[m[1]]) bad[m[1]] = 1;
  return Object.keys(bad);
}
// a catalogue rule written out as an assertion of your own, ready to edit
function ruleAsAssertion(r, id) {
  var body = String(r.text || '').replace(/\s+$/, '');
  if (!/;$/.test(body)) body += ';';
  return 'assert ' + (id || r.id + '_mine') + ' "' + String(r.title || '').replace(/"/g, "'") + '"' +
    (r.when ? '\n  when ' + r.when : '') + ':\n' + body;
}
function ruleSearch(q) {
  q = String(q || '').toLowerCase().trim();
  if (!q) return null;
  var syn = CFG.synonyms || {};
  var terms = q.split(/[\s,]+/).filter(Boolean).map(function (w) {
    var alts = [w].concat(syn[w] || []);
    Object.keys(syn).forEach(function (k) { if (k.indexOf(' ') > 0 && q.indexOf(k) >= 0) alts = alts.concat(syn[k]); });
    return alts;
  });
  var hits = {};
  LIB.rules.forEach(function (r) {
    var hay = (r.id + ' ' + r.title + ' ' + r.about + ' ' + r.text + ' ' + (r.when || '') + ' ' + r.sets.join(' ')).toLowerCase();
    var aka = String(r.aka || '').toLowerCase();
    if (r.id.toLowerCase() === q) { hits[r.id] = 100; return; }
    var score = 0;
    for (var i = 0; i < terms.length; i++) {
      var best = 0;
      terms[i].forEach(function (a, j) {
        if (hay.indexOf(a) >= 0 || aka.indexOf(a) >= 0)
          best = Math.max(best, (j ? 1 : 2) + (r.title.toLowerCase().indexOf(a) >= 0 ? 2 : 0) + (aka.indexOf(a) >= 0 ? 3 : 0));
      });
      if (!best) return;
      score += best;
    }
    hits[r.id] = score;
  });
  return hits;
}

function rulesViewTabs() {
  var v = S.rview || 'check';
  function on(id) { return (v === id ? ' q-on' : '') + '" aria-selected="' + (v === id) + '"'; }
  return '<div class="q-rvs" role="tablist">' +
    '<button type="button" role="tab" data-rv="check" data-hint="debug:rules:v:check" class="q-rv' + on('check') + '>Check</button>' +
    '<button type="button" role="tab" data-rv="find" data-hint="debug:rules:v:find" class="q-rv' + on('find') + '>Library <span class="q-mut">' + LIB.rules.length + '</span></button>' +
    '<button type="button" role="tab" data-rv="learn" data-hint="debug:rules:v:learn" class="q-rv' + on('learn') + '>Examples <span class="q-mut">' + CFG.examples.length + '</span></button>' +
    '<button type="button" role="tab" data-rv="words" data-hint="debug:rules:v:words" class="q-rv' + on('words') + '>Words <span class="q-mut">' + (CFG.words || []).length + '</span></button></div>';
}

function renderRules() {
  var el = $('pRules'); if (!el) return;
  var v = S.rview || 'check';
  var keep = el.scrollTop, focus = document.activeElement && document.activeElement.id;
  var h = rulesViewTabs();
  if (v === 'find') h += findHTML();
  else if (v === 'learn') h += learnHTML();
  else if (v === 'words') h += wordsHTML();
  else h += checkHTML();
  el.innerHTML = h;
  el.scrollTop = keep;
  Array.prototype.forEach.call(el.querySelectorAll('[data-rv]'), function (b) {
    b.onclick = function () { S.rview = b.getAttribute('data-rv'); renderRules(); lessonTick(); };
  });
  if (v === 'find') wireFind(el);
  else if (v === 'learn') wireLearn(el);
  else if (v === 'words') wireWords(el);
  else wireCheck(el);
  if (focus && $(focus) && /^(rFq|rQ|rWq)$/.test(focus)) $(focus).focus();
}

// -- Check
//
// 1. The rule set: the one this program's page was judged by, chosen already, and Check all.
// 2. Your rules: written here, inserted from Examples or the Library, loaded from a file, saved.
// 3. The verdicts, every rule one row, failing first; chips filter them, a box searches them.

function setObj() {
  if (S.rules.set === 'file' && S.rules.fileSet) return { name: 'file', title: S.rules.fileSet.name, rules: S.rules.fileSet.ids || [] };
  return CFG.rulesets.filter(function (r) { return r.name === S.rules.set; })[0] || null;
}
// what Python is handed for the rule set chosen: a name, a loaded file's text, or none
function setArg() {
  if (S.rules.set === 'none') return null;
  if (S.rules.set === 'file') return S.rules.fileSet ? S.rules.fileSet.text : null;
  return S.rules.set;
}
function mineCount(text) {
  return String(text || '').split(/\n\s*\n/).filter(function (x) { return /\S/.test(x.replace(/^\s*#.*$/mg, '')); }).length;
}
function editorHTML() {
  var bad = unknownWords(S.rules.assertions || '');
  return '<div class="q-ed" data-hint="debug:rules:assertions"><pre class="q-hl" id="rHl" aria-hidden="true">' + hl(S.rules.assertions || '') + '\n</pre>' +
    '<textarea id="rAs" rows="6" spellcheck="false" aria-label="your rules, in the rule language" placeholder="assert MINE &quot;A site holds one ion at most&quot;:&#10;forall s:sites, t:instants. occupancy(s, t) <= 1;">' +
    esc(S.rules.assertions) + '</textarea></div>' +
    '<p class="q-mut q-edn" id="rUnk">' + edNote(bad) + '</p>';
}
function edNote(bad) {
  return bad.length ? '<span class="q-bad">Not words of the language: ' + bad.map(esc).join(', ') + '.</span> See <a href="#" data-rv-link="words">Words</a>.'
    : 'One rule a paragraph, each <code>assert ID "title":</code> then the formula and <code>;</code>. Keywords, <span class="q-hw">words</span>, ' +
      '<span class="q-hs">"names"</span> and <span class="q-hn">numbers</span> are coloured as the checker reads them; hover a word for its meaning.';
}
function checkHTML() {
  var set = setObj(), n = set ? set.rules.length : 0, mine = mineCount(S.rules.assertions);
  var opts = CFG.rulesets.map(function (r) {
      return '<option value="' + esc(r.name) + '"' + (r.name === S.rules.set ? ' selected' : '') + '>' + esc(r.name) +
        (r.name === S.pageSet ? ' (this program\'s)' : '') + ' \u2014 ' + esc(r.title || '') + ' (' + r.rules.length + ')</option>';
    }).join('') +
    (S.rules.fileSet ? '<option value="file"' + (S.rules.set === 'file' ? ' selected' : '') + '>from your file: ' + esc(S.rules.fileSet.name) + '</option>' : '') +
    '<option value="none"' + (S.rules.set === 'none' ? ' selected' : '') + '>none: only your rules</option>';
  var groups = {}, gorder = [];
  CFG.examples.forEach(function (x, j) { if (!groups[x.g]) { groups[x.g] = []; gorder.push(x.g); } groups[x.g].push([x, j]); });
  var label = S.rules.running ? 'Checking\u2026' : 'Check all ' + (S.rules.set === 'none' ? '' : n + ' rules') +
              (mine ? (S.rules.set === 'none' ? plural(mine, 'rule') + ' of yours' : ' + ' + mine + ' of yours') : '');
  var h = '<section class="q-card"><div class="q-cardh"><span class="q-num">1</span>The rule set</div>' +
          '<select id="rSet" class="q-wide" data-hint="debug:rules:set" aria-label="the rule set">' + opts + '</select>' +
          (set ? '<p class="q-mut q-small">' + (S.rules.set === S.pageSet ? 'The rules this program was judged by on the website. ' : '') +
            '<a href="#" id="rSeeSet" data-hint="debug:rules:seeset">Read its ' + n + ' rules \u2192</a></p>' : '') +
          '<div class="q-row"><button type="button" id="rCheck" class="q-p q-big" data-hint="debug:rules:check"' + (S.rules.running ? ' disabled' : '') + '>' +
          esc(label) + '</button><span id="pyState" class="q-mut q-small"></span></div></section>';
  h += '<section class="q-card"><div class="q-cardh"><span class="q-num">2</span>Your rules <span class="q-mut">' + (mine ? '(' + mine + ')' : '') + '</span>' +
       '<span class="q-grow"></span>' +
       '<button type="button" id="rLoad" class="q-mini" data-hint="debug:rules:load" title="read rules from a .rules or .txt file">Load\u2026</button>' +
       '<input type="file" id="rFile" accept=".rules,.txt,text/plain" hidden aria-label="a rules file">' +
       '<button type="button" id="rSave" class="q-mini" data-hint="debug:rules:save" title="your rules as a .rules file"' + (mine ? '' : ' disabled') + '>Save</button>' +
       '<button type="button" id="rClear" class="q-mini" data-hint="debug:rules:clear" title="empty Your rules"' + (mine ? '' : ' disabled') + '>Clear</button></div>' +
       '<select id="rEx" class="q-wide" data-hint="debug:rules:example" aria-label="insert an example"><option value="">Insert an example\u2026</option>' +
       gorder.map(function (g) {
         return '<optgroup label="' + esc(g) + '">' + groups[g].map(function (q) { return '<option value="' + q[1] + '">' + esc(q[0].t) + '</option>'; }).join('') + '</optgroup>';
       }).join('') + '</select>' + editorHTML() +
       '<div class="q-row"><button type="button" id="rCheckMine" data-hint="debug:rules:checkmine"' + (S.rules.running || !mine ? ' disabled' : '') +
       '>Check your rules alone</button><span class="q-mut q-small">The Library and Examples add rules here.</span></div></section>';
  if (S.rules.error) h += '<p class="q-bad q-errline">' + esc(S.rules.error) + '</p>';
  h += resultsHTML();
  return h;
}

function resultsHTML() {
  var r = S.rules.result;
  if (!r) return S.B ? '<p class="q-mut q-small">No check yet: press <b>Check all</b>. Every rule gets a verdict, and every failure is crossed out in red on the picture, where and when it happens.</p>' : '';
  var c = { fails: 0, holds: 0, na: 0 };
  r.rules.forEach(function (x) { c[verdictClass(x.verdict)]++; });
  var what = S.rules.scope === 'mine' ? 'your rules' : (r.ruleset ? r.ruleset : 'your rules') + (S.rules.scope !== 'mine' && S.rules.assertions.trim() && r.ruleset ? ' and yours' : '');
  var h = '<section class="q-res"><div class="q-sumh"><b>' + plural(r.rules.length, 'rule') + '</b> <span class="q-mut">\u00b7 ' + esc(what) + ' \u00b7 ' + (S.rules.ms / 1000).toFixed(1) + ' s' +
          (S.broken ? ' \u00b7 on the broken copy' : '') + '</span>' +
          (S.pair && S.pair.from === 'zip' ? '<div class="q-mut q-small" title="the machine, the program and the certificate of the page\'s Download and reproduce zip">' +
            'judged on the documents the grader judged: the page\'s reproduce zip, circuit included</div>' : '') + '</div>';
  h += '<div class="q-chips" role="group" aria-label="show">' +
       chip('fails', '\u2717 ' + c.fails + ' fail', c.fails) + chip('holds', '\u2713 ' + c.holds + ' hold', c.holds) +
       chip('na', c.na + ' do not apply', c.na) + chip('all', 'all ' + r.rules.length, r.rules.length) +
       '<input id="rFq" type="search" class="q-fq" placeholder="filter\u2026" value="' + esc(S.rq) + '" data-hint="debug:rules:filter" aria-label="filter the verdicts"></div>';
  if (S.rules.stale) h += '<p class="q-bad">The program changed since this check: press Check again.</p>';
  if (S.B && S.B.P.truncated) h += '<p class="q-mut q-small">This page carries the first ' + S.n + ' of ' + S.B.P.n_instructions + ' instructions (a page shows at most 20,000): the rules judged those.</p>';
  else if (PY.aligned === false) h += '<p class="q-mut q-small">The Studio exported ' + PY.summary.steps + ' instructions for an animation of ' + S.n + ' frames; failures are drawn by position.</p>';
  var q = String(S.rq || '').toLowerCase().trim();
  var order = r.rules.filter(function (x) {
    if (S.rfilter !== 'all' && verdictClass(x.verdict) !== S.rfilter) return false;
    return !q || (x.id + ' ' + x.title + ' ' + (x.text || '')).toLowerCase().indexOf(q) >= 0;
  }).sort(function (a, b) {
    var ra = { fails: 0, holds: 1, na: 2 }[verdictClass(a.verdict)], rb = { fails: 0, holds: 1, na: 2 }[verdictClass(b.verdict)];
    return ra - rb || (a.origin === 'yours' ? -1 : 0) - (b.origin === 'yours' ? -1 : 0);
  });
  if (!order.length) h += '<p class="q-mut q-small">No verdict matches.</p>';
  h += '<ul class="q-rl">' + order.map(ruleRowHTML).join('') + '</ul></section>';
  return h;
}
function chip(k, label, n) {
  return '<button type="button" class="q-chip q-c-' + k + (S.rfilter === k ? ' q-on' : '') + '" data-rf="' + k + '" data-hint="debug:rules:verdicts"' +
    (n || k === 'all' ? '' : ' disabled') + ' aria-pressed="' + (S.rfilter === k) + '">' + esc(label) + '</button>';
}
function ruleRowHTML(x) {
  var open = !!S.rules.open[x.id];
  var s = '<li class="' + (x.verdict === 'fails' ? 'q-f' : '') + (open ? ' q-open' : '') + '" data-row="' + esc(x.id) + '"><div class="q-rh">' +
    (x.verdict === 'fails' ? '<input type="checkbox" data-hint="debug:rules:show" data-show="' + esc(x.id) + '"' + (S.rules.shown[x.id] ? ' checked' : '') + ' title="cross it out on the picture" aria-label="show ' + esc(x.id) + ' on the picture">' : '<span class="q-cbsp"></span>') +
    '<button type="button" class="q-rbtn" data-hint="debug:rule" data-rule="' + esc(x.id) + '" aria-expanded="' + open + '"><b>' + esc(x.id) + '</b> ' + esc(x.title) +
    (x.origin === 'yours' ? ' <span class="q-tag">yours</span>' : '') + '</button>' + verdictBadge(x.verdict, x.count) + '</div>';
  if (open) {
    var lib = LIB_BY[x.id];
    if (lib && lib.about && x.origin !== 'yours') s += '<p class="q-about">' + esc(lib.about) + '</p>';
    s += '<pre class="q-code q-hlc">' + hl((x.when ? 'when ' + x.when + ':\n' : '') + x.text) + '</pre>';
    if (x.reason) s += '<p class="q-mut q-small">' + esc(x.reason) + '</p>';
    if (x.verdict === 'fails' || S.why.guide[x.id]) s += guideHTML(x.id);
    var f0 = x.failures && x.failures[0] && x.failures[0].step;
    s += '<div class="q-row">' +
         (f0 ? '<button type="button" class="q-mini q-fail" data-hint="debug:rules:first" data-first="' + esc(x.id) + '">First failure: step ' + f0 + '</button>' : '') +
         '<button type="button" class="q-mini" data-hint="debug:rules:why" data-why="' + esc(x.id) + '">Its cases at this step</button>' +
         (x.verdict === 'holds' ? '<button type="button" class="q-mini" data-hint="debug:rules:closest" data-closest="' + esc(x.id) + '">Closest case</button>' : '') +
         (lib && x.origin !== 'yours' ? '<button type="button" class="q-mini" data-hint="debug:rules:copy" data-copy="' + esc(x.id) + '">Copy into your rules</button>' : '') + '</div>';
    if (S.why.closest[x.id]) s += closestHTML(S.why.closest[x.id]);
    var rn = S.notes.filter(function (n) { return n.rule === x.id; });
    if (rn.length) s += notesHTML(rn);
    if (x.failures) {
      s += '<ul class="q-fails">' + x.failures.slice(0, 60).map(function (f, j) {
        var steps = f.step === null || f.step === undefined ? 'every step' : 'step ' + f.step + (f.until && f.until > f.step ? '\u2013' + f.until : '');
        var where = (f.where || []).filter(function (w) { return w.kind !== 'circuit'; }).map(function (w) { return w.id; }).slice(0, 4).join(', ');
        return '<li><button type="button" class="q-fl" data-hint="debug:failure" data-rule="' + esc(x.id) + '" data-j="' + j + '"><b>' + steps + '</b>' +
          (where ? ' <span class="q-where">' + esc(where) + '</span>' : '') + ' ' + esc(f.message) + '</button></li>';
      }).join('') + (x.failures.length > 60 ? '<li class="q-mut">\u2026 ' + (x.failures.length - 60) + ' more</li>' : '') +
      (x.truncated ? '<li class="q-mut">' + x.count + ' counterexamples in all; the first ' + x.failures.length + ' spans are located</li>' : '') + '</ul>';
    }
  }
  return s + '</li>';
}
function wireEditor(el) {
  var ta = $('rAs'), hlb = $('rHl');
  if (!ta) return;
  function sync() {
    hlb.innerHTML = hl(ta.value) + '\n';
    hlb.scrollTop = ta.scrollTop;
    var u = $('rUnk');
    if (u) u.innerHTML = edNote(unknownWords(ta.value));
    wireRvLinks(el);
  }
  ta.oninput = function () { S.rules.assertions = ta.value; S.rules.caret = ta.selectionStart; sync(); lessonTick(); };
  ta.onscroll = function () { hlb.scrollTop = ta.scrollTop; };
  ta.onkeyup = ta.onclick = function () { S.rules.caret = ta.selectionStart; };
  // the counts on the buttons follow what is written, once the person stops typing
  ta.onchange = ta.onblur = function () { writeUrl(); renderRules(); };
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(function () { hlb.style.height = ta.offsetHeight + 'px'; }).observe(ta);
}
function wireRvLinks(el) {
  Array.prototype.forEach.call(el.querySelectorAll('[data-rv-link]'), function (a) {
    a.onclick = function (e) { e.preventDefault(); S.rview = a.getAttribute('data-rv-link'); renderRules(); };
  });
}
// a rule added to Your rules: after what is there, a blank line between (or in its place, replace)
function addAssertion(text, view, replace) {
  var cur = S.rules.assertions || '';
  S.rules.assertions = (!replace && cur.trim() ? cur.replace(/\s+$/, '') + '\n\n' : '') + text;
  S.rview = view || 'check';
  writeUrl();
  if (S.tab !== 'rules') showTab('rules'); else renderRules();
  var ta = $('rAs');
  if (ta) { ta.scrollTop = ta.scrollHeight; }
  lessonTick();
}
// a file of rules: a rule set (it says `ruleset "..."`) is checked as the set; anything else is rules
// of your own, put into Your rules
function loadRulesText(name, text) {
  text = String(text || '').replace(/\r\n/g, '\n');
  if (/^\s*ruleset\s+"/m.test(text)) {
    var ids = [], m, re = /^\s*assert\s+([A-Za-z][\w]*)/mg;
    while ((m = re.exec(text))) ids.push(m[1]);
    var use = /^\s*use\s+([^;]+);/mg;
    while ((m = use.exec(text))) m[1].split(',').forEach(function (x) { if (x.trim()) ids.push(x.trim()); });
    S.rules.fileSet = { name: name, text: text, ids: ids };
    S.rules.set = 'file';
    say(name + ' is a rule set: it is the set to check now (its includes count too)');
    renderRules();
    return { as: 'set', rules: ids.length };
  }
  addAssertion(text.trim(), 'check');
  say(name + ': ' + plural(mineCount(text), 'rule') + ' added to Your rules');
  return { as: 'mine', rules: mineCount(text) };
}
function saveRules() {
  var text = (S.rules.assertions || '').trim() + '\n';
  var a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['# rules written on the QCCD Debug page\n\n' + text], { type: 'text/plain' }));
  a.download = 'my.rules'; document.body.appendChild(a); a.click();
  setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
  say('your rules saved as my.rules');
}
function wireCheck(el) {
  renderPy();
  wireEditor(el);
  wireRvLinks(el);
  $('rSet').onchange = function () { S.rules.set = this.value; renderRules(); writeUrl(); };
  if ($('rSeeSet')) $('rSeeSet').onclick = function (e) { e.preventDefault(); S.rview = 'find'; S.rfind = { q: '', only: true, open: {} }; renderRules(); };
  $('rEx').onchange = function () {
    var x = CFG.examples[+this.value]; if (!x) return;
    addAssertion(x.text);
  };
  $('rCheck').onclick = function () { runCheck({}).catch(function () { /* said */ }); };
  $('rCheckMine').onclick = function () { runCheck({ scope: 'mine' }).catch(function () { /* said */ }); };
  $('rLoad').onclick = function () { $('rFile').click(); };
  $('rFile').onchange = function () {
    var f = this.files && this.files[0]; if (!f) return;
    var fr = new FileReader();
    fr.onload = function () { loadRulesText(f.name, String(fr.result)); };
    fr.onerror = function () { say('could not read ' + f.name); };
    fr.readAsText(f);
  };
  $('rSave').onclick = saveRules;
  $('rClear').onclick = function () { S.rules.assertions = ''; writeUrl(); renderRules(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-rf]'), function (b) {
    b.onclick = function () { S.rfilter = b.getAttribute('data-rf'); renderRules(); };
  });
  if ($('rFq')) $('rFq').oninput = function () {
    S.rq = this.value; var at = this.selectionStart; renderRules();
    var q2 = $('rFq'); if (q2) { q2.focus(); try { q2.setSelectionRange(at, at); } catch (e) { /* fine */ } }
  };
  Array.prototype.forEach.call(el.querySelectorAll('[data-why]'), function (b) {
    b.onclick = function () { showWhy(b.getAttribute('data-why')).catch(function () { /* said */ }); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-first]'), function (b) {
    b.onclick = function () {
      var id = b.getAttribute('data-first');
      var hit = S.F && S.F.list.filter(function (e) { return e.rule === id && !e.always; })[0];
      if (hit) { if (!S.rules.shown[id]) { S.rules.shown[id] = true; indexFailures(); } selectFailure(hit); }
    };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-closest]'), function (b) {
    b.onclick = function () { loadClosest(b.getAttribute('data-closest')).catch(function (e) { say(String(e.message || e)); }); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-copy]'), function (b) {
    b.onclick = function () { addAssertion(ruleAsAssertion(LIB_BY[b.getAttribute('data-copy')])); };
  });
  wireGo(el);
  wireNotes(el);
  wireEnts(el);
  Array.prototype.forEach.call(el.querySelectorAll('[data-rule].q-rbtn'), function (b) {
    b.onclick = function () { var id = b.getAttribute('data-rule'); S.rules.open[id] = !S.rules.open[id]; renderRules(); lessonTick(); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-show]'), function (b) {
    b.onchange = function () { S.rules.shown[b.getAttribute('data-show')] = b.checked; indexFailures(); S.tl = null; refresh(); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('.q-fl[data-rule]'), function (b) {
    b.onclick = function () {
      var id = b.getAttribute('data-rule'), j = +b.getAttribute('data-j');
      var hit = S.F && S.F.list.filter(function (e) { return e.rule === id; })[j];
      if (hit) { if (!S.rules.shown[id]) { S.rules.shown[id] = true; indexFailures(); S.tl = null; } selectFailure(hit); }
    };
  });
}

// -- Find a rule

function findHTML() {
  var F = S.rfind || (S.rfind = { q: '', only: false });
  F.open = F.open || {}; F.pick = F.pick || {};
  var set = setObj();
  var inSet = {};
  if (set) set.rules.forEach(function (id) { inSet[id] = 1; });
  var hits = ruleSearch(F.q);
  var picked = Object.keys(F.pick).filter(function (k) { return F.pick[k]; });
  var h = '<p class="q-mut q-small">Every rule the website knows, as the grader reads it. Search by what a rule is about — ' +
    '<a href="#" data-q="same direction">same direction</a>, <a href="#" data-q="odd even">odd even</a>, <a href="#" data-q="swap">swap</a>, ' +
    '<a href="#" data-q="laser position">laser position</a>, <a href="#" data-q="junction">junction</a>, <a href="#" data-q="heat">heat</a> — or by its id (R22, C11, W2). ' +
    'Tick rules to add them to Your rules together.</p>' +
    '<div class="q-row"><input id="rQ" type="search" placeholder="search every rule…" value="' + esc(F.q) + '" data-hint="debug:rules:search" aria-label="search every rule"></div>' +
    (picked.length ? '<div class="q-pickbar"><b>' + plural(picked.length, 'rule') + ' ticked</b> <span class="q-mut">' + esc(picked.join(', ')) + '</span><span class="q-grow"></span>' +
      '<button type="button" class="q-p q-mini" id="rAddPicked" data-hint="debug:rules:addpicked">Add to your rules</button>' +
      '<button type="button" class="q-mini" id="rUnpick" data-hint="debug:rules:unpick">Untick all</button></div>' : '') +
    (set ? '<label class="q-chk"><input type="checkbox" id="rOnly"' + (F.only ? ' checked' : '') + '><span>only the ' + set.rules.length + ' rules of the set chosen under Check, <code>' + esc(set.name) + '</code></span></label>' : '');
  var shown = 0;
  LIB.groups.forEach(function (g) {
    var ids = g.rules.filter(function (id) { return (!F.only || inSet[id]) && (!hits || hits[id]); });
    if (hits) ids.sort(function (a, b) { return hits[b] - hits[a]; });
    if (!ids.length) return;
    shown += ids.length;
    h += '<h4 class="q-gh">' + esc(g.title) + ' <span class="q-mut">' + ids.length + '</span></h4><p class="q-mut q-gb">' + esc(g.blurb) + '</p>';
    h += '<ul class="q-lib">' + ids.map(function (id) {
      var r = LIB_BY[id], open = !!F.open[id] || (hits && hits[id] === 100);
      var s = '<li><input type="checkbox" data-pick="' + esc(id) + '" data-hint="debug:rules:pick"' + (F.pick[id] ? ' checked' : '') + ' aria-label="tick ' + esc(id) + '">' +
        '<button type="button" class="q-rbtn q-lr" data-lib="' + esc(id) + '" aria-expanded="' + open + '"><b>' + esc(id) + '</b> ' + esc(r.title) + '</button>' +
        (r.core ? '<span class="q-core" title="in every rule set">core</span>' : '') +
        (inSet[id] ? '<span class="q-inset" title="in the rule set chosen under Check">in ' + esc(set.name) + '</span>' : '');
      if (open) {
        s += '<div class="q-lbody"><p class="q-about">' + esc(r.about) + '</p>' +
          '<pre class="q-code q-hlc">' + hl((r.when ? 'when ' + r.when + ':\n' : '') + r.text + ';') + '</pre>' +
          '<p class="q-mut q-sets">' + (r.sets.length ? 'In the rule sets ' + r.sets.map(function (n) { return '<code>' + esc(n) + '</code>'; }).join(' ') : 'In no rule set yet: add it to your rules to use it.') +
          (r.source ? '<br>Source: ' + esc(r.source) : '') + '</p>' +
          '<div class="q-row"><button type="button" class="q-mini" data-copy="' + esc(id) + '" data-hint="debug:rules:copy">Copy into your rules</button>' +
          (r.sets.length ? '<button type="button" class="q-mini" data-only="' + esc(id) + '" data-hint="debug:rules:only">Check the program by this rule alone</button>' : '') +
          '<a class="q-mini" href="' + esc(CFG.root) + 'rules/#' + esc(id) + '" target="_blank" rel="noopener">on the Rules page ↗</a></div></div>';
      }
      return s + '</li>';
    }).join('') + '</ul>';
  });
  if (!shown) h += '<p class="q-mut">No rule matches. Try another word, or <a href="#" data-rv-link="learn">write your own from an example</a>.</p>';
  return h;
}
function wireFind(el) {
  var F = S.rfind;
  wireRvLinks(el);
  var q = $('rQ');
  q.oninput = function () {
    F.q = q.value; var at = q.selectionStart; renderRules();
    var q2 = $('rQ'); q2.focus(); try { q2.setSelectionRange(at, at); } catch (e) { /* a search box may refuse */ }
  };
  if ($('rOnly')) $('rOnly').onchange = function () { F.only = this.checked; renderRules(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-q]'), function (a) {
    a.onclick = function (e) { e.preventDefault(); F.q = a.getAttribute('data-q'); renderRules(); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-lib]'), function (b) {
    b.onclick = function () { var id = b.getAttribute('data-lib'); F.open[id] = !(F.open[id] || (b.getAttribute('aria-expanded') === 'true')); renderRules(); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-pick]'), function (b) {
    b.onchange = function () { F.pick[b.getAttribute('data-pick')] = b.checked; renderRules(); };
  });
  if ($('rAddPicked')) $('rAddPicked').onclick = function () {
    var ids = Object.keys(F.pick).filter(function (k) { return F.pick[k] && LIB_BY[k]; });
    F.pick = {};
    addAssertion(ids.map(function (id) { return ruleAsAssertion(LIB_BY[id]); }).join('\n\n'));
    say(plural(ids.length, 'rule') + ' added to Your rules: press Check all, or Check your rules alone');
  };
  if ($('rUnpick')) $('rUnpick').onclick = function () { F.pick = {}; renderRules(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-copy]'), function (b) {
    b.onclick = function () { addAssertion(ruleAsAssertion(LIB_BY[b.getAttribute('data-copy')])); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-only]'), function (b) {
    b.onclick = function () {
      var r = LIB_BY[b.getAttribute('data-only')];
      var set = r.sets.indexOf(S.rules.set) >= 0 ? S.rules.set : r.sets[0];
      S.rview = 'check'; S.rules.open[r.id] = true;
      runCheck({ rules: set, only: [r.id] }).catch(function () { /* said */ });
    };
  });
}

// -- Learn to write one

var GRAMMAR = [
  ['forall x:S. P', 'P holds for every x in the set S — <code>forall i:ions, t:instants. heat(i, t) &lt;= 5</code>'],
  ['exists x:S. P', 'P holds for at least one x in S'],
  ['forall a, b:S where C. P', 'every pair from S for which C is true: <code>where simultaneous(a, b)</code> keeps pairs in one step'],
  ['P and Q · P or Q · not P · P implies Q', 'combine conditions; <code>A implies B</code> only checks B where A is true'],
  ['=  !=  <  <=  >  >=  in', 'compare numbers, names and places; <code>x in S</code> asks whether x belongs to S'],
  ['"C0", "q3"', 'a name in double quotes is the site, ion or rail of that name'],
  ['count(S), size(S), max(a, b)', 'numbers from sets and numbers'],
  ['assert ID "title" when C: P;', 'a rule: an id and a title (both optional), when it applies (optional), the formula, and a closing <code>;</code>']
];
function learnHTML() {
  var h = '<p class="q-mut">A rule is one statement about the program that must be true: for every <i>this</i>, <i>that</i> holds. ' +
    'You write it with a handful of keywords and the language\'s <a href="#" data-rv-link="words">words</a> — about places, ions, operations, instants and the input circuit. ' +
    'Every example below runs as it stands: press <b>Insert</b>, then <b>Check</b>. The <b>Tutorial</b> tab teaches the same, step by step, on Goal 3 programs.</p>' +
    '<h4>The language in eight lines</h4><table class="q-gram">' + GRAMMAR.map(function (g) {
      return '<tr><td><pre class="q-hlc">' + hl(g[0]) + '</pre></td><td>' + g[1] + '</td></tr>';
    }).join('') + '</table>';
  var groups = {}, order = [];
  CFG.examples.forEach(function (x, j) { if (!groups[x.g]) { groups[x.g] = []; order.push(x.g); } groups[x.g].push([x, j]); });
  order.forEach(function (g) {
    h += '<h4 class="q-gh">' + esc(g) + '</h4>';
    groups[g].forEach(function (p) {
      var x = p[0];
      h += '<div class="q-ex"><div class="q-ext"><b>' + esc(x.t) + '</b></div><p>' + md(x.d) + '</p>' +
        '<pre class="q-code q-hlc">' + hl(x.text) + '</pre>' +
        '<div class="q-row"><button type="button" class="q-mini" data-ins="' + p[1] + '" data-hint="debug:rules:insert">Insert</button>' +
        '<button type="button" class="q-mini" data-insck="' + p[1] + '" data-hint="debug:rules:insertcheck">Insert and check it alone</button></div></div>';
    });
  });
  h += '<p class="q-mut">Every rule of the website is written the same way: open any in the <a href="#" data-rv-link="find">Library</a> and copy it to start from.</p>';
  return h;
}
function wireLearn(el) {
  wireRvLinks(el);
  Array.prototype.forEach.call(el.querySelectorAll('[data-ins]'), function (b) {
    b.onclick = function () { addAssertion(CFG.examples[+b.getAttribute('data-ins')].text); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-insck]'), function (b) {
    b.onclick = function () {
      addAssertion(CFG.examples[+b.getAttribute('data-insck')].text);
      runCheck({ scope: 'mine' }).catch(function () { /* said */ });
    };
  });
}

// -- Words

var WORD_GROUPS = { hardware: 'The machine', time: 'Instants and the state', execution: 'The execution', circuit: 'The input circuit', model: 'The clock' };
function wordsHTML() {
  var q = String(S.rwq || '').toLowerCase().trim();
  var h = '<p class="q-mut">Every word a rule may use. A word in <b>bold</b> is a set a variable can range over (<code>forall i:ions.</code>). ' +
    'Press a word to put it into your assertions where the cursor was.</p>' +
    '<div class="q-row"><input id="rWq" type="search" placeholder="search the words: heat, junction, step…" value="' + esc(S.rwq || '') + '" aria-label="search the words"></div>';
  var by = {};
  (CFG.words || []).forEach(function (w) {
    if (q && (w.w + ' ' + w.sig + ' ' + w.ret + ' ' + w.m).toLowerCase().indexOf(q) < 0) return;
    (by[w.g] = by[w.g] || []).push(w);
  });
  var any = false;
  Object.keys(WORD_GROUPS).forEach(function (g) {
    if (!by[g]) return;
    any = true;
    h += '<h4 class="q-gh">' + esc(WORD_GROUPS[g]) + ' <span class="q-mut">' + by[g].length + '</span></h4><ul class="q-words">' + by[g].map(function (w) {
      return '<li><button type="button" class="q-ent" data-word="' + esc(w.sig) + '" title="insert ' + esc(w.sig) + '">' + (w.set ? '<b>' + esc(w.sig) + '</b>' : esc(w.sig)) +
        '</button> <span class="q-mut">→ ' + esc(w.ret) + '</span><div class="q-wm">' + esc(w.m) + '</div></li>';
    }).join('') + '</ul>';
  });
  if (!any) h += '<p class="q-mut">No word matches.</p>';
  return h;
}
function wireWords(el) {
  var q = $('rWq');
  q.oninput = function () {
    S.rwq = q.value; var at = q.selectionStart; renderRules();
    var q2 = $('rWq'); q2.focus(); try { q2.setSelectionRange(at, at); } catch (e) { /* a search box may refuse */ }
  };
  Array.prototype.forEach.call(el.querySelectorAll('[data-word]'), function (b) {
    b.onclick = function () {
      var w = b.getAttribute('data-word'), cur = S.rules.assertions || '';
      var at = typeof S.rules.caret === 'number' && S.rules.caret <= cur.length ? S.rules.caret : cur.length;
      S.rules.assertions = cur.slice(0, at) + w + cur.slice(at);
      S.rules.caret = at + w.length;
      say('added ' + w + ' to your assertions (Check tab)');
    };
  });
}

// ------------------------------------------------------------------ explaining a rule
//
// The review guide (qccd/debug/guide.md, CFG.guide): what a rule's failure usually means and what
// to change -- the same words an agent reviewing the program reads.  A gauge: the number a rule
// compares with its limit, both drawn, so a near miss looks like one.

var OPS = { '<=': '≤', '>=': '≥', '!=': '≠', 'in': '∈', 'notin': '∉', '<': '<', '>': '>', '=': '=' };
function num(v) { return typeof v === 'number' ? String(+v.toPrecision(6)) : String(v); }
// a little Markdown: `code`, **bold**, *italic* (never inside code)
function md(s) {
  return esc(s).split(/(`[^`]+`)/).map(function (part) {
    if (/^`[^`]+`$/.test(part)) return '<code>' + part.slice(1, -1) + '</code>';
    return part.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/\*([^*\s][^*]*)\*/g, '<i>$1</i>');
  }).join('');
}
function guideHTML(id) {
  var g = CFG.guide && CFG.guide[id];
  if (!g) return '';
  return '<div class="q-guide"><p><b>Usually means</b> ' + md(g.means) + '</p><p><b>Fix</b> ' + md(g.fix) + '</p></div>';
}
function gaugeHTML(g) {
  if (!g || typeof g.value !== 'number' || typeof g.limit !== 'number') return '';
  var top = Math.max(Math.abs(g.value), Math.abs(g.limit)) * 1.25 || 1;
  var pv = Math.max(0, Math.min(100, 100 * g.value / top)), pl = Math.max(0, Math.min(100, 100 * g.limit / top));
  return '<div class="q-gauge' + (g.holds ? '' : ' q-gbad') + '"><div class="q-gbar" title="' + esc(g.text) + '"><i style="width:' + pv.toFixed(1) +
    '%"></i><b style="left:' + pl.toFixed(1) + '%"></b></div><span><code>' + esc(g.left) + '</code> ' + num(g.value) + ' ' + (OPS[g.op] || esc(g.op)) +
    ' <code>' + esc(g.right) + '</code> ' + num(g.limit) + ' <span class="q-mut">room ' + num(g.room) + '</span></span></div>';
}

// the runtime error: where a shown rule starts failing, the page stops on it the way a debugger
// stops on an exception -- which rule, at which step, the values that broke it, the fix
function errorsHere() { return here().filter(function (x) { return x.f0 === S.cur && !x.always; }); }
function renderErr() {
  var el = $('dErr'); if (!el) return;
  var xs = S.active && S.B ? errorsHere() : [];
  if (!xs.length) { el.hidden = true; el.innerHTML = ''; return; }
  var x = xs[0], fix = !!S.fixOpen[x.rule], g = CFG.guide && CFG.guide[x.rule];
  var vals = Object.keys(x.values || {}).slice(0, 4).map(function (k) { return k + ' = ' + x.values[k]; }).join(' · ');
  // the comparison that broke, drawn (its sentence otherwise), and the case's variables once
  el.innerHTML = '<div class="q-errh"><b>✗ ' + esc(x.rule) + ' broken at step ' + (x.f0 + 1) + '</b> ' + esc(x.title || '') +
    (xs.length > 1 ? ' <span class="q-mut">and ' + plural(xs.length - 1, 'more failure') + ' here</span>' : '') + '</div>' +
    (x.gauge ? gaugeHTML(x.gauge) : '<div class="q-errm">' + esc(x.message) + '</div>') +
    (vals ? '<div class="q-errv">' + esc(vals) + '</div>' : '') +
    '<div class="q-row"><button type="button" id="eWhy" data-hint="debug:error:why">Why? Every case here</button>' +
    (g ? '<button type="button" id="eFix" class="q-tgl' + (fix ? ' q-on' : '') + '" aria-pressed="' + fix + '" data-hint="debug:error:fix">How to fix it</button>' : '') +
    '</div>' + (fix ? guideHTML(x.rule) : '');
  el.hidden = false;
  $('eWhy').onclick = function () { showWhy(x.rule).catch(function () { /* said */ }); };
  if ($('eFix')) $('eFix').onclick = function () { S.fixOpen[x.rule] = !fix; renderErr(); };
}

// ------------------------------------------------------------------ why: the rules at this step

function whyKey() { return S.rules.set + '\u0000' + S.rules.assertions; }
function whyArgs() {
  return { step: S.cur + 1, rules: setArg(), assertions: S.rules.assertions || null };
}
var whyTimer = null;
function whySoon() { clearTimeout(whyTimer); whyTimer = setTimeout(function () { loadWhy().catch(function () { /* shown */ }); }, 160); }
function loadWhy() {
  if (!S.B) return Promise.resolve(null);
  var at = S.cur, key = whyKey(), rule = S.why.rule, args = whyArgs();
  S.why.busy = true; S.why.error = '';
  if (S.tab === 'step') renderStep();
  var jobs = [pyCall('rules_at', args)];
  if (rule) jobs.push(pyCall('inspect', Object.assign({ rule: rule, limit: 30 }, args)));
  return Promise.all(jobs).then(function (rs) {
    if (S.cur !== at || whyKey() !== key || S.why.rule !== rule) return null;   // stepped on meanwhile
    S.why.busy = false; S.why.at = at; S.why.key = key; S.why.list = rs[0]; S.why.cases = rs[1] || null;
    if (S.tab === 'step') renderStep();
    paint();
    return { rules: rs[0], inspect: rs[1] || null };
  }, function (e) {
    S.why.busy = false; S.why.error = String(e.message || e);
    if (S.tab === 'step') renderStep();
    throw e;
  });
}
// This step, on one rule (or on the one already chosen, for undefined)
function showWhy(rule) {
  if (rule !== undefined && rule !== S.why.rule) { S.why.rule = rule; S.why.cases = null; }
  if (S.tab !== 'step') showTab('step'); else renderStep();
  return loadWhy();
}
var HERE_RANK = { 'fails': 0, 'holds': 1, 'too many cases': 2, 'could not be checked': 3, 'nothing to judge': 4, 'does not apply': 5 };
function hereBadge(r) {
  if (r.here === 'fails') return '<span class="q-vb q-bad">✗ ' + r.failing + ' of ' + plural(r.cases, 'case') + '</span>';
  if (r.here === 'holds') return '<span class="q-vb q-ok">✓ ' + plural(r.cases, 'case') + (r.every_step ? ', every step' : '') + '</span>';
  if (r.here === 'nothing to judge') return '<span class="q-vb q-na">nothing here</span>';
  return '<span class="q-vb q-na" title="' + esc(r.note || '') + '">' + esc(r.here) + '</span>';
}
// every rule at this step, in This step: how many cases each judges here, and one rule's cases
function whyHTML() {
  var L = S.why.list, fresh = !!L && S.why.at === S.cur && S.why.key === whyKey();
  var h = '<h4>Every rule at this step <span class="q-mut">(' + (S.rules.set === 'none' ? 'your rules' : esc(S.rules.set) + (S.rules.assertions.trim() ? ' and yours' : '')) + ')</span></h4>' +
          '<p class="q-mut q-small">How many cases each rule judges at this step, and whether they hold. Choose one to see every case with the values it compares.</p>';
  if (S.why.error) h += '<p class="q-bad">' + esc(S.why.error) + '</p>';
  if (!fresh) h += '<p class="q-mut">' + (S.why.busy ? 'judging this step\u2026' : 'loading\u2026') + ' <span id="pyState"></span></p>';
  if (L) {
    var rank = function (r) { return own(HERE_RANK, r.here) ? HERE_RANK[r.here] : 9; };
    var rows = L.rules.slice().sort(function (a, b) { return rank(a) - rank(b); });
    h += '<ul class="q-wr' + (fresh ? '' : ' q-stale') + '">' + rows.map(function (r) {
      var sel = r.id === S.why.rule;
      return '<li class="' + (r.here === 'fails' ? 'q-f' : '') + (sel ? ' q-sel' : '') + '"><div class="q-rh"><button type="button" class="q-rbtn" data-hint="debug:why:rule" data-wr="' +
        esc(r.id) + '" aria-expanded="' + sel + '"><b>' + esc(r.id) + '</b> ' + esc(r.title) + '</button>' + hereBadge(r) + '</div>' + (sel ? casesHTML() : '') + '</li>';
    }).join('') + '</ul>';
  }
  return h;
}
function wireWhy(el) {
  renderPy();
  Array.prototype.forEach.call(el.querySelectorAll('[data-wr]'), function (b) {
    b.onclick = function () {
      var id = b.getAttribute('data-wr');
      S.why.rule = S.why.rule === id ? null : id; S.why.cases = null;
      renderStep();
      if (S.why.rule) loadWhy().catch(function () { /* shown */ });
      else paint();
    };
  });
  var gd = el.querySelector('details.q-gd');
  if (gd) gd.addEventListener('toggle', function () { S.why.guide[S.why.rule] = gd.open; });
  if ($('wyClosest')) $('wyClosest').onclick = function () { loadClosest(S.why.rule).catch(function (e) { say(String(e.message || e)); }); };
  wireGo(el);
}
function casesHTML() {
  var id = S.why.rule, c = S.why.cases;
  var h = '<div class="q-cases">';
  if (CFG.guide && CFG.guide[id]) h += '<details class="q-gd"' + (S.why.guide[id] ? ' open' : '') + '><summary>What a failure usually means, and the fix</summary>' + guideHTML(id) + '</details>';
  if (!c || c.rule !== id || c.step !== S.cur + 1) h += '<p class="q-mut">judging ' + esc(id) + ' at this step…</p>';
  else {
    h += '<pre class="q-code">' + esc((c.when ? 'when ' + c.when + ':\n' : '') + c.text) + '</pre>';
    if (c.note) h += '<p class="q-mut">' + esc(c.note) + '</p>';
    if (c.truncated) h += '<p class="q-mut">' + esc(c.truncated) + '</p>';
    if (c.shown && c.shown.length) {
      h += '<p class="q-mut">' + plural(c.cases, 'case') + (c.failing ? ', ' + c.failing + ' failing' : '') +
           (c.every_step ? '; they name no moment, so they are the same at every step' : '') +
           (c.shown.length < c.cases ? '; the first ' + c.shown.length + ' shown, failing first, then the closest to failing' : '') + '</p>';
      h += c.shown.map(caseHTML).join('');
    }
  }
  h += '<div class="q-row"><button type="button" id="wyClosest" data-hint="debug:why:closest">Closest case in the whole program</button></div>';
  if (S.why.closest[id]) h += closestHTML(S.why.closest[id]);
  return h + '</div>';
}
function caseHTML(cs) {
  var vals = Object.keys(cs.values || {}).map(function (k) {
    return '<span class="q-bind"><i>' + esc(k) + '</i> = ' + esc(cs.values[k]) + '</span>';
  }).join(' ');
  var where = (cs.where || []).filter(function (w) { return w.kind !== 'circuit' && w.kind !== 'loop'; }).slice(0, 6)
    .map(function (w) { return ent(w.id); }).join(' ');
  // a body that is one comparison is all in its gauge; a larger one shows every part
  var one = cs.gauge && cs.why && cs.why.left && !cs.why.parts;
  return '<div class="q-case ' + (cs.holds ? 'q-hold' : 'q-fail') + '"><div class="q-caseh">' +
    (cs.holds ? '<b class="q-ok">✓</b> ' : '<b class="q-bad">✗</b> ') + vals + '</div>' + gaugeHTML(cs.gauge) +
    (one ? '' : '<div class="q-tree">' + treeHTML(cs.why) + '</div>') + (where ? '<div class="q-at">' + where + '</div>' : '') + '</div>';
}
// the rule's body under one case: every part with its value, true parts green, false ones red
function treeHTML(t) {
  if (!t) return '';
  var cls = t.value === true ? 'q-t' : t.value === false ? 'q-fz' : 'q-un';
  if (t.parts && (t.op === 'and' || t.op === 'or' || t.op === 'implies' || t.op === 'not')) {
    return '<div class="q-node ' + cls + '"><span class="q-op">' + esc(t.op) +
      (t.vacuous ? ' <span class="q-mut">(its condition is false: nothing to check)</span>' : '') + '</span>' + t.parts.map(treeHTML).join('') + '</div>';
  }
  if (t.left && t.right) {
    return '<div class="q-leaf ' + cls + '"><code>' + esc(t.left.text) + '</code> <b>' + esc(t.left.value) + '</b> ' + (OPS[t.op] || esc(t.op)) +
      ' <code>' + esc(t.right.text) + '</code> <b>' + esc(t.right.value) + '</b>' +
      (t.room !== undefined ? ' <span class="q-mut">room ' + esc(num(t.room)) + '</span>' : '') + '</div>';
  }
  return '<div class="q-leaf ' + cls + '"><code>' + esc(t.text) + '</code> ' +
    (t.error ? '<span class="q-mut">' + esc(t.error) + '</span>' : '<b>' + esc(String(t.value)) + '</b>') +
    (t.fails_at ? ' <span class="q-mut">fails at ' + esc(t.fails_at) + '</span>' : '') + '</div>';
}
function loadClosest(id) {
  if (!id) return Promise.reject(new Error('choose a rule first'));
  say('looking for the closest case of ' + id + '…');
  return pyCall('closest', { rule: id, rules: setArg(), assertions: S.rules.assertions || null })
    .then(function (r) {
      S.why.closest[id] = r;
      renderPane();
      say(r.found ? id + ': the closest case has room ' + num(r.room) + (r.case.step ? ', at step ' + r.case.step : '') : (r.note || 'no closest case'));
      return r;
    });
}
function closestHTML(r) {
  if (!r.found) return '<p class="q-mut">' + esc(r.note || 'no case compares a number with a limit') + '</p>';
  var cs = r.case;
  return '<div class="q-closest"><p>The closest of ' + plural(r.searched, 'case') + (r.complete ? '' : ' searched (the rule has more)') +
    ': room <b>' + esc(num(r.room)) + '</b>' + (cs.step ? ', at <button type="button" class="q-mini" data-hint="debug:why:gostep" data-go="' + cs.step +
    '">step ' + cs.step + '</button>' : ' (it names no moment)') + '</p>' + caseHTML(cs) + '</div>';
}
function wireGo(el) {
  Array.prototype.forEach.call(el.querySelectorAll('[data-go]'), function (b) {
    b.onclick = function () { goto(+b.getAttribute('data-go') - 1); };
  });
}

// ------------------------------------------------------------------ notes
//
// An agent reviewing the program pins what it found to a step, and to a rule: the person sees each
// note at its step (State), on the timeline, beside the rule and in the report, and may remove any.

var NOTE_INK = '#7c3aed';            // the agent's cursor (workspace/web/pageact.js)
function notesAt(step) { return S.notes.filter(function (n) { return n.step === step; }); }
function addNote(a) {
  need();
  var text = String(a.text || '').trim().slice(0, 2000);
  if (!text) throw new Error('a note needs text');
  var step = a.step === undefined || a.step === null ? S.cur + 1 : Math.round(+a.step);
  if (!(step >= 1 && step <= S.n)) throw new Error('there is no step ' + a.step + ': this program has steps 1 to ' + S.n);
  var n = { id: ++S.noteSeq, step: step, rule: a.rule ? String(a.rule).slice(0, 40) : null, text: text,
            by: a.by ? String(a.by).slice(0, 40) : null };
  S.notes.push(n);
  S.notes.sort(function (p, q) { return p.step - q.step || p.id - q.id; });
  refresh();
  return n;
}
function notesHTML(list) {
  return '<ul class="q-notes">' + list.map(function (n) {
    return '<li><div class="q-noteh"><span class="q-by">' + (n.by ? 'via ' + esc(n.by) : 'note') + '</span> ' +
      '<button type="button" class="q-mini" data-hint="debug:why:gostep" data-go="' + n.step + '">step ' + n.step + '</button>' +
      (n.rule ? ' <b>' + esc(n.rule) + '</b>' : '') + '<span class="q-grow"></span>' +
      '<button type="button" class="q-mini" data-hint="debug:note:remove" data-note="' + n.id + '" aria-label="remove this note">×</button></div>' +
      '<div class="q-notet">' + md(n.text) + '</div></li>';
  }).join('') + '</ul>';
}
function wireNotes(el) {
  Array.prototype.forEach.call(el.querySelectorAll('[data-note]'), function (b) {
    b.onclick = function () { var id = +b.getAttribute('data-note'); S.notes = S.notes.filter(function (n) { return n.id !== id; }); refresh(); };
  });
  wireGo(el);
}

// ------------------------------------------------------------------ the person's own agent
//
// "Review with my agent": where a chat to the person's agent is on the page (their workspace's
// Studio, or a website page opened through it), the request is written into the chat for them to
// send -- a page never sends for them.  Elsewhere, how to open this page with their agent.

function reviewPrompt() {
  var set = S.rules.set === 'none' ? 'my assertions' : 'the ' + S.rules.set + ' rules';
  return 'Review this program with me in the Debug panel, against ' + set + '. For each rule that fails, go to the step where it ' +
         'first fails, show me the cases there and what usually fixes it, and pin a note at that step. Then tell me which ' +
         'passing rules came closest to failing.';
}
function agentLink() {
  var u = new URL(link());
  return 'http://127.0.0.1:47100/web/' + sitePath() + (HOST === 'inpage' ? u.hash : u.search);
}
function agentHelpHTML() {
  return '<div class="q-agenthelp"><p>Your own agent (Codex, Claude Code or Cursor) can review this program with you, here: it checks the rules, ' +
    'steps to each failure, opens its cases and pins notes to the steps, while you watch its cursor. It runs on your computer.</p>' +
    '<p><a class="q-go" href="' + esc(agentLink()) + '" target="_blank" rel="noopener" data-hint="debug:agent:open">Open this page with my agent</a></p>' +
    '<p class="q-mut">This opens the same page from your own computer (127.0.0.1), with a chat to your agent; it works while your workspace is ' +
    'running (<code>qccd web</code>). The Agent button in the site\'s bar says how to set one up.</p></div>';
}
function reviewWithAgent() {
  var text = reviewPrompt();
  if (typeof window.QCCD_AGENT_DRAFT === 'function' && window.QCCD_AGENT_DRAFT(text) !== false) {
    S.agentHelp = false;
    say('the review request is in your agent\'s chat: press Send there');
    renderPane();
    return { drafted: true, text: text };
  }
  S.agentHelp = !S.agentHelp;
  renderPane();
  return { drafted: false };
}

// "Run agent review": a review of this program by the person's own agent, in Docker, with a report
// page (qccd/review).  It runs in their workspace: where this page has one (its Studio, or a website
// page opened through it), the host says where its review page is (QCCD_AGENT_REVIEW_URL), and this
// opens it and hands the program over by postMessage once it says it is ready.  The person signs in
// and presses Run there -- this page never starts a review.  Elsewhere, how to open it with one.
function reviewRequest() {
  if (!S.win || !S.win.EDITOR) throw new Error('open a program first');
  var pair = S.win.EDITOR.exportPair();
  return { title: S.title || 'a programme', arch: pair.arch.text, program: pair.tsir.text, model: (S.B && S.B.D && S.B.D.model) || null,
           rules: S.rules.set || 'standard', assertions: S.rules.assertions || '', steps: S.n, link: S.kind === 'file' ? null : link(),
           source: { kind: S.kind || '', path: S.src || '' } };
}
function runHelpHTML() {
  return '<div class="q-agenthelp"><p>An agent review runs on your computer, in Docker: you sign in once with your own Claude or ChatGPT ' +
    'account, the grader\'s rule check judges every rule, and your agent explains what fails, where, and how to fix it. A report page ' +
    'shows it when it is done.</p>' +
    '<p><a class="q-go" href="' + esc(agentLink()) + '" target="_blank" rel="noopener" data-hint="debug:review:open">Open this page from my workspace</a></p>' +
    '<p class="q-mut">This opens the same page from your own computer (127.0.0.1); it works while your workspace is running ' +
    '(<code>qccd web</code>) and Docker is running.</p></div>';
}
function runAgentReview() {
  var url = window.QCCD_AGENT_REVIEW_URL;
  if (!url) { S.runHelp = !S.runHelp; renderPane(); return { opened: false }; }
  var req;
  try { req = reviewRequest(); } catch (e) { say(String(e.message || e)); return { opened: false, error: String(e.message || e) }; }
  var w = window.open(url, '_blank');
  if (!w) {
    say('the browser kept the review page from opening: allow pop-ups for this page, then press Run agent review again');
    return { opened: false, error: 'the browser blocked the new tab' };
  }
  var origin = new URL(url, location.href).origin, sent = false;
  var onMsg = function (e) {
    if (sent || e.source !== w || e.origin !== origin || !e.data || e.data.qccd !== 'review-ready') return;
    sent = true; window.removeEventListener('message', onMsg);
    w.postMessage({ qccd: 'review-request', request: req }, origin);
  };
  window.addEventListener('message', onMsg);
  setTimeout(function () { window.removeEventListener('message', onMsg); }, 120000);
  S.runHelp = false;
  say('the review page opened in a new tab: pick your agent there, and press Run');
  renderPane();
  return { opened: true };
}

function renderBreaks() {
  var el = $('pBreaks');
  var h = '<div class="q-row"><button id="dContBack" type="button" data-hint="debug:continueback" title="run backward to the previous breakpoint (Shift+F8)">\u25C0\u25C0 back</button>' +
    '<button id="dCont" type="button" class="q-p" data-hint="debug:continue" title="run forward to the next breakpoint (F8)">Continue \u25B6\u25B6</button></div>' +
    '<p class="q-mut q-small"><b>Continue</b> (F8) runs from this step to the next breakpoint; <b>back</b> (Shift+F8) to the previous one.</p>' +
    '<label class="q-chk"><input type="checkbox" id="bFail" data-hint="debug:breaks:onfail"' + (S.bps.onFail ? ' checked' : '') + '> stop where a shown rule starts failing</label>' +
    '<label class="q-chk"><input type="checkbox" id="bWatch" data-hint="debug:breaks:onwatch"' + (S.bps.onWatch ? ' checked' : '') + '> stop where something you watch changes</label>' +
    '<h4>On steps</h4><div class="q-row"><input id="bStepIn" type="number" min="1" placeholder="step" data-hint="debug:breaks:stepinput" aria-label="a step number">' +
    '<button type="button" id="bStepAdd" data-hint="debug:breaks:addstep">Add</button>' +
    '<button type="button" id="bHere" data-hint="debug:breaks:here">Add this step</button></div>';
  if (S.bps.steps.length) h += '<ul class="q-wl">' + S.bps.steps.slice().sort(function (a, b) { return a - b; }).map(function (s) {
    return '<li><button type="button" class="q-ent" data-hint="debug:breaks:go" data-go="' + s + '">step ' + s + '</button><span class="q-grow"></span>' +
      '<button type="button" class="q-mini" data-hint="debug:breaks:remove" data-del="' + s + '" aria-label="remove">×</button></li>';
  }).join('') + '</ul>';
  h += '<h4>On conditions <span class="q-mut">(the rule language over the instant t)</span></h4>' +
    '<div class="q-row"><input id="bCond" placeholder="occupancy(&quot;J0&quot;, t) > 0" data-hint="debug:breaks:condition" aria-label="a condition">' +
    '<button type="button" id="bCondAdd" data-hint="debug:breaks:addcond">Add</button></div>';
  if (S.bps.conds.length) h += '<ul class="q-wl">' + S.bps.conds.map(function (c, j) {
    return '<li><input type="checkbox" data-hint="debug:breaks:condon" data-on="' + j + '"' + (c.on ? ' checked' : '') + ' aria-label="use it"><code>' + esc(c.text) + '</code>' +
      '<span class="q-grow"></span><button type="button" class="q-mini" data-hint="debug:breaks:findprev" data-find="' + j + '" data-back="1" title="find the previous step where it holds">◀</button>' +
      '<button type="button" class="q-mini" data-hint="debug:breaks:findnext" data-find="' + j + '" title="find the next step where it holds">▶</button>' +
      '<button type="button" class="q-mini" data-hint="debug:breaks:removecond" data-dc="' + j + '" aria-label="remove">×</button>' +
      (c.error ? '<div class="q-sub q-bad">' + esc(c.error) + '</div>' : '') + '</li>';
  }).join('') + '</ul>';
  el.innerHTML = h;
  $('dCont').onclick = function () { continueRun(false); };
  $('dContBack').onclick = function () { continueRun(true); };
  $('bFail').onchange = function () { S.bps.onFail = this.checked; S.tl = null; drawTimeline(); };
  $('bWatch').onchange = function () { S.bps.onWatch = this.checked; };
  var addStep = function (s) { s = Math.round(+s); if (s >= 1 && s <= S.n && S.bps.steps.indexOf(s) < 0) S.bps.steps.push(s); renderBreaks(); drawTimeline(); };
  $('bStepAdd').onclick = function () { addStep($('bStepIn').value); };
  $('bHere').onclick = function () { addStep(S.cur + 1); };
  $('bCondAdd').onclick = function () { var v = $('bCond').value.trim(); if (v) S.bps.conds.push({ text: v, on: true }); renderBreaks(); };
  Array.prototype.forEach.call(el.querySelectorAll('[data-go]'), function (b) { b.onclick = function () { goto(+b.getAttribute('data-go') - 1); }; });
  Array.prototype.forEach.call(el.querySelectorAll('[data-del]'), function (b) {
    b.onclick = function () { var s = +b.getAttribute('data-del'); S.bps.steps = S.bps.steps.filter(function (x) { return x !== s; }); renderBreaks(); drawTimeline(); };
  });
  Array.prototype.forEach.call(el.querySelectorAll('[data-on]'), function (b) { b.onchange = function () { S.bps.conds[+b.getAttribute('data-on')].on = b.checked; }; });
  Array.prototype.forEach.call(el.querySelectorAll('[data-dc]'), function (b) { b.onclick = function () { S.bps.conds.splice(+b.getAttribute('data-dc'), 1); renderBreaks(); }; });
  Array.prototype.forEach.call(el.querySelectorAll('[data-find]'), function (b) {
    b.onclick = function () {
      var c = S.bps.conds[+b.getAttribute('data-find')];
      find(c.text, !!b.getAttribute('data-back'), true).then(function (r) { c.error = r.error || ''; renderBreaks(); }, function (e) { c.error = String(e.message || e); renderBreaks(); });
    };
  });
}

function find(condition, back, go) {
  return pyCall('find', { condition: condition, start: S.cur + 1, backward: !!back }).then(function (r) {
    if (r.found && go !== false) { goto(r.step - 1); say(condition + ' holds ' + r.instant); }
    else if (!r.found) say(r.error || r.note || 'not found');
    return r;
  });
}

// ------------------------------------------------------------------ the report

// what the page shows, as link parameters: the step, the watch list, the rules, the tab
function stateParams() {
  var q = new URLSearchParams();
  if (S.B) q.set('step', String(S.cur + 1));
  if (S.watch.length) q.set('watch', S.watch.map(function (w) { return w.id; }).join(','));
  if (S.rules.set && S.rules.set !== 'standard') q.set('rules', S.rules.set);
  if (S.rules.assertions.trim()) q.set('assert', S.rules.assertions);
  if (S.rules.result) q.set('check', '1');
  if (S.tab !== 'rules') q.set('tab', S.tab);
  if (S.lesson) q.set('lesson', S.lesson.id + '.' + (S.lesson.at + 1));
  return q;
}
// this page, as a path under the site's root (board/steane/01_stationary_chain.html)
function sitePath() {
  try {
    var root = new URL(CFG.root, location.href).pathname;
    return location.pathname.indexOf(root) === 0 ? location.pathname.slice(root.length) : location.pathname.replace(/^\//, '');
  } catch (e) { return ''; }
}
// the link that reopens exactly this: on a Studio page, the page itself with `#debug&...`; on the
// Debug page, `?src=<page>&...`
function link() {
  var q = stateParams(), u = new URL(location.href);
  if (HOST === 'inpage') { u.hash = 'debug' + (String(q) ? '&' + String(q) : ''); return u.href; }
  u.search = ''; u.hash = '';
  if (S.src) u.searchParams.set('src', S.src);
  q.forEach(function (v, k) { u.searchParams.set(k, v); });
  return u.href;
}
// from a Studio page: the same program on the Debug page (its list, files, the frame to itself)
function fullLink() {
  var q = stateParams(), u = new URL(CFG.root + 'debug/', location.href);
  u.searchParams.set('src', sitePath());
  q.forEach(function (v, k) { u.searchParams.set(k, v); });
  return u.href;
}
// `#debug&step=12&watch=q0,C3` (a Studio page's link) as what to show
function hashState() {
  var h = (location.hash || '').replace(/^#/, '');
  if (!/^debug(&|$)/.test(h)) return null;
  var q = new URLSearchParams(h.replace(/^debug&?/, ''));
  return { step: +q.get('step') || null, watch: (q.get('watch') || '').split(',').filter(Boolean),
           rules: q.get('rules'), assertions: q.get('assert'), check: q.get('check') === '1', tab: q.get('tab') && tabName(q.get('tab')) };
}
var urlTimer = null;
function writeUrl() {
  if (!history.replaceState) return;
  clearTimeout(urlTimer);
  urlTimer = setTimeout(function () {
    try {
      if (HOST === 'inpage') {
        // the page's own address, with the debugger's state in its hash while the panel is open
        if (S.active) history.replaceState(null, '', link());
        else if (hashState()) history.replaceState(null, '', location.pathname + location.search);
        var full = $('dFull'); if (full) full.href = fullLink();
        return;
      }
      // a file from the reader's computer has no address: the link names no source then
      history.replaceState(null, '', S.kind === 'file' ? location.pathname : link());
    } catch (e) { /* a sandbox */ }
  }, 250);
}
function report() {
  var r = S.rules.result, st = S.B ? stateOf(S.cur) : null;
  var md = ['# Debug report: ' + (S.title || 'no program open'), ''];
  if (S.src) md.push('Program: ' + S.title + ' (`' + S.src + '`), ' + S.n + ' steps.');
  if (r) {
    md.push('Rules: ' + (r.ruleset || 'none') + (S.rules.assertions.trim() ? ' plus my assertions' : '') + '. ' +
            (r.failing.length ? r.failing.length + ' fail: ' + r.failing.join(', ') + '.' : 'Every rule that applies holds.'));
    r.rules.filter(function (x) { return x.verdict === 'fails'; }).forEach(function (x) {
      md.push('', '## ' + x.id + ' ' + x.title + ' (' + x.count + ')', '', '```', x.text, '```');
      (x.failures || []).slice(0, 5).forEach(function (f) {
        md.push('- step ' + (f.step || 'every') + (f.until && f.until > f.step ? '–' + f.until : '') + ' at ' +
                ((f.where || []).map(function (w) { return w.id; }).slice(0, 4).join(', ') || '(no place)') + ': ' + f.message);
      });
    });
    if (S.rules.assertions.trim()) md.push('', '## My assertions', '', '```', S.rules.assertions.trim(), '```');
  } else md.push('Rules: not checked.');
  if (S.notes.length) {
    md.push('', '## Notes');
    S.notes.forEach(function (n) { md.push('- step ' + n.step + (n.rule ? ', ' + n.rule : '') + (n.by ? ' (via ' + n.by + ')' : '') + ': ' + n.text); });
  }
  if (st) {
    md.push('', '## Step ' + st.step + ' / ' + st.of, '', st.type + (st.class ? ' ' + st.class : '') + ': ' + st.instruction);
    if (st.moved.length) md.push('', 'Moved: ' + st.moved.join(', '));
    st.failures.forEach(function (f) { md.push('- ' + f.rule + ': ' + f.message); });
    if (S.watch.length) { md.push('', 'Watched:'); S.watch.forEach(function (w) { md.push('- ' + w.id + ': ' + lookText(st.watch[w.id])); }); }
  }
  md.push('', 'Reopen exactly here: ' + link());
  return { markdown: md.join('\n'), link: link(), state: st, notes: S.notes.slice(),
           rules: r ? { ruleset: r.ruleset || null, failing: r.failing, rules: r.rules.map(function (x) {
             return { id: x.id, verdict: x.verdict, count: x.count || 0, first: (x.failures || [])[0] || null }; }) } : null };
}
function renderReport() {
  var el = $('pReport'), rep = report();
  el.innerHTML = '<p class="q-mut q-small">What the page shows, as a bug report: paste it into a comment, an issue or a message. The link reopens this page on this program, at this step, with these rules and this watch list.</p>' +
    '<div class="q-row"><button type="button" id="repCopy" class="q-p" data-hint="debug:report:copy">Copy as Markdown</button>' +
    '<button type="button" id="repLink" data-hint="debug:report:link">Copy the link</button>' +
    '<button type="button" id="repJson" data-hint="debug:report:json">Download as data</button></div>' +
    '<pre class="q-code q-rep">' + esc(rep.markdown) + '</pre>' +
    '<h4>Have an agent review it</h4>' +
    '<div class="q-row"><button type="button" id="rAgent" class="q-tgl' + (S.agentHelp ? ' q-on' : '') + '" aria-pressed="' + S.agentHelp +
    '" data-hint="debug:rules:agent">Review with my agent</button><span class="q-mut q-small">your own Codex, Claude Code or Cursor, working in this panel while you watch</span></div>' +
    (S.agentHelp ? agentHelpHTML() : '') +
    '<div class="q-row"><button type="button" id="rRun" class="q-tgl' + (S.runHelp ? ' q-on' : '') + '" aria-pressed="' + S.runHelp +
    '" data-hint="debug:rules:run">Run agent review</button><span class="q-mut q-small">with your own Claude or ChatGPT account, in Docker on your computer: a report page when it is done</span></div>' +
    (S.runHelp ? runHelpHTML() : '');
  $('rAgent').onclick = function () { reviewWithAgent(); };
  $('rRun').onclick = function () { runAgentReview(); };
  $('repCopy').onclick = function () { copy(rep.markdown, 'report copied'); };
  $('repLink').onclick = function () { copy(rep.link, 'link copied'); };
  $('repJson').onclick = function () {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify({ report: rep, result: S.rules.result }, null, 1)], { type: 'application/json' }));
    a.download = 'debug-report.json'; document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
  };
}
function copy(text, ok) {
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { say(ok); }, function () { say('select the text and copy it'); });
  else say('select the text and copy it');
}

// ------------------------------------------------------------------ the timeline

// The timeline: every step, red where a shown rule fails, a tick where something watched changes,
// breakpoints and notes.  Everything but the cursor is the same from step to step, so it is drawn
// once (until the check, the watch list, the breakpoints, the notes or the width change) and a
// step moves the cursor alone -- redrawing a few thousand failure spans on every step was a good
// part of a step's time.
function drawTimeline() {
  var svg = $('dTimeSvg'); if (!svg) return;
  var W = Math.max(200, svg.clientWidth || svg.parentNode.clientWidth || 800), H = 44, n = Math.max(1, S.n);
  var x = function (i) { return 6 + (W - 12) * (n === 1 ? 0.5 : i / (n - 1)); };
  var key = [W, n, S.F ? S.F.list.length : -1, Object.keys(S.rules.shown).filter(function (k) { return S.rules.shown[k]; }).join(','),
             S.watch.map(function (w) { return w.id + w.color; }).join(','), S.bps.steps.join(','), S.notes.length].join('|');
  if (!S.tl || S.tl.key !== key || !svg.querySelector('#tlCur')) {
    var h = '<rect x="0" y="0" width="' + W + '" height="' + H + '" fill="transparent"/>' +
            '<line x1="6" y1="22" x2="' + (W - 6) + '" y2="22" stroke="#cfceca" stroke-width="2"/>';
    if (S.F) {
      var bins = {}, spans = {};
      S.F.list.forEach(function (e) {
        if (!S.rules.shown[e.rule] || e.always) return;
        var a = Math.round(x(e.f0)), b = Math.round(x(e.f1)), k = a + ':' + b;
        if (!spans[k]) { spans[k] = 1; h += '<rect x="' + a + '" y="16" width="' + Math.max(2, b - a) + '" height="12" fill="' + RED + '" fill-opacity="0.16"/>'; }
        bins[a] = 1;
      });
      for (var px in bins) h += '<line x1="' + px + '" y1="12" x2="' + px + '" y2="32" stroke="' + RED + '" stroke-width="2"/>';
    }
    S.watch.forEach(function (w, row) {
      var ev = eventsOf(w.id), last = -9, y = 37 + (row % 2) * 4;
      for (var i = 0; i < S.n; i++) if (ev[i]) { var px2 = Math.round(x(i)); if (px2 - last >= 2) { h += '<rect x="' + (px2 - 1) + '" y="' + y + '" width="2" height="3" fill="' + w.color + '"/>'; last = px2; } }
    });
    S.bps.steps.forEach(function (s) { var p = x(s - 1); h += '<path d="M' + (p - 4) + ' 2 L' + (p + 4) + ' 2 L' + p + ' 9 Z" fill="#2a78d6"/>'; });
    S.notes.forEach(function (nt) { var p = x(nt.step - 1); h += '<path d="M' + p + ' 34 L' + (p + 4) + ' 38 L' + p + ' 42 L' + (p - 4) + ' 38 Z" fill="' + NOTE_INK + '"/>'; });
    h += '<line id="tlCur" x1="0" y1="4" x2="0" y2="40" stroke="#111827" stroke-width="2"' + (S.B ? '' : ' display="none"') + '/>';
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.innerHTML = h;
    S.tl = { key: key };
    svg.onclick = function (e) {
      var r = svg.getBoundingClientRect(), f = (e.clientX - r.left) / Math.max(1, r.width);
      goto(Math.round(f * (Math.max(1, S.n) - 1)));
    };
  }
  var cur = svg.querySelector('#tlCur');
  if (cur && S.B) { var cx = x(S.cur).toFixed(1); cur.setAttribute('x1', cx); cur.setAttribute('x2', cx); cur.removeAttribute('display'); }
}

// ------------------------------------------------------------------ the tutorial
//
// Lessons are data (qccd/site/debugpage.py LESSONS, in CFG.lessons): each opens a Goal 3 program of
// one architecture, and walks through writing a rule, checking it, and testing it on the program as
// compiled and on a copy broken on purpose (qccd/debug/faults.py, made in the page's Python).  A
// step says something, may show a rule, may point at a control, may offer to do itself ("Do it for
// me"), and moves on by itself once what it asks for is true -- whoever did it.

var LESSONS = CFG.lessons || [];
var TSTORE = 'qccd.debug.tutorial';
function lessonsDone() { try { return JSON.parse(localStorage.getItem(TSTORE) || '{}') || {}; } catch (e) { return {}; } }
function markDone(id) { var d = lessonsDone(); d[id] = 1; try { localStorage.setItem(TSTORE, JSON.stringify(d)); } catch (e) { /* kept for the visit */ } }
function lessonById(id) { return LESSONS.filter(function (l) { return l.id === id; })[0] || null; }
function curLesson() { var l = S.lesson && lessonById(S.lesson.id); return l ? { l: l, at: S.lesson.at, st: l.steps[S.lesson.at] } : null; }
// THE GUARDED PROGRAMS (qccd/site/debugpage.py GUARDED).  This page's catalogue is every visitor's,
// so it names no page a visitor may not open; Goal 3's points (members) and layers/ (its readers) are
// in files under the paths that guard them.  Each is fetched once and its rows join the catalogue when
// the server lets it out; refused (401, 403) or unreachable, the public list stands.
var guardedReady = null;
function guardedRows() {
  if (guardedReady) return guardedReady;
  var have = {};
  CFG.catalogue.forEach(function (r) { have[r.u] = 1; });
  guardedReady = Promise.all((CFG.guarded || []).map(function (u) {
    if (typeof fetch !== 'function') return null;
    return fetch(CFG.root + u, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : []; })
      .then(function (rows) {
        (Array.isArray(rows) ? rows : []).forEach(function (r) { if (r && r.u && !have[r.u]) { have[r.u] = 1; CFG.catalogue.push(r); } });
      }, function () { /* refused or offline: the public list stands */ });
  })).then(function () { return CFG.catalogue; });
  return guardedReady;
}
function hasGoal3() { return CFG.catalogue.some(function (r) { return r.g === 'Goal 3'; }); }
var MEMBERS_ONLY = 'Goal 3’s programs open for signed-in members: sign in from the bar above, then come back.';
// the lesson's Goal 3 page: the point it names, else its family's first on its code
function lessonProgram(l) {
  var g3 = CFG.catalogue.filter(function (r) { return r.g === 'Goal 3' && r.c === l.code && r.f === l.family; });
  return g3.filter(function (r) { return r.p === l.point; })[0] || g3[0] || null;
}
var FAMILY_INK = { C2LR: '#0f766e', WISE: '#7c3aed', Cyclone: '#b45309', Grid: '#1d4ed8', Conveyor: '#be185d', Helios: '#4d7c0f' };
function famChip(f) { return '<span class="q-fam" style="--fam:' + (FAMILY_INK[f] || '#475569') + '">' + esc(f) + '</span>'; }

function startLesson(id, at) {
  var l = lessonById(id); if (!l) throw new Error('no lesson ' + id + ': the lessons are ' + LESSONS.map(function (x) { return x.id; }).join(', '));
  S.lesson = { id: id, at: Math.max(0, Math.min(l.steps.length - 1, at || 0)), met: false };
  writeUrl();
  // the first step opens the program: on the Debug page nothing else is on screen before it is open
  var first = l.steps[S.lesson.at];
  var go = Promise.resolve();
  if (HOST === 'frame' && first && first.do && first.do.open && (!S.B || S.lesson.at === 0)) go = lessonDo();
  else if (HOST === 'frame') {
    // resumed in the middle (a link, ?lesson=T5.7): what the lesson had open by then, the program or its copy
    var last = null, wrote = null;
    for (var j = S.lesson.at; j >= 0 && !last; j--) if (l.steps[j].do && l.steps[j].do.open) last = l.steps[j].do;
    // and the rule it had written by then, unless Your rules hold something of the reader's
    for (var w = S.lesson.at - 1; w >= 0 && wrote === null; w--) if (l.steps[w].do && l.steps[w].do.write !== undefined) wrote = l.steps[w].do.write === 'rule' ? l.steps[w].rule : l.steps[w].do.write;
    if (wrote && !String(S.rules.assertions || '').trim()) S.rules.assertions = String(wrote);
    var prog = lessonProgram(l);
    if (last && last.open === 'broken' && !(S.broken && S.broken.fault === last.fault)) go = openBroken(last.fault, l);
    else if (last && (!S.B || S.broken || !prog || S.src !== prog.u)) go = openLessonProgram(l);
  }
  return go.then(function () { renderTutorial(); lessonTick(); return lessonStatus(); },
                 function (e) { S.lessonErr = String((e && e.message) || e); renderTutorial(); return lessonStatus(); });
}
function lessonStatus() {
  var L = curLesson();
  return L ? { lesson: L.l.id, title: L.l.title, step: L.at + 1, of: L.l.steps.length, met: !!S.lesson.met } : { lesson: null };
}
function lessonGo(delta) {
  var L = curLesson(); if (!L) return;
  var to = L.at + delta;
  if (to >= L.l.steps.length) {
    markDone(L.l.id);
    var nx = LESSONS[LESSONS.indexOf(L.l) + 1];
    S.lesson = null;
    say('lesson ' + L.l.id + ' done' + (nx ? ': next, ' + nx.title : ': that was the last one'));
    S.lessonNext = nx ? nx.id : null;
    renderTutorial(); if (S.B) showTab('learn'); writeUrl();
    return;
  }
  S.lesson.at = Math.max(0, to); S.lesson.met = false;
  renderTutorial(); writeUrl(); lessonTick();
  var st = L.l.steps[S.lesson.at];
  if (st && st.point) setTimeout(function () { pointAt(st.point); }, 150);
}
// do the step's action, in its order: open, the rule set, Your rules, check, the views, then go
function lessonDo() {
  var L = curLesson(); if (!L) return Promise.resolve();
  var l = L.l, st = L.st, d = st.do || {};
  S.lessonBusy = true; renderTutorial();
  var chain = Promise.resolve();
  if (d.open === 'good') chain = chain.then(function () { return openLessonProgram(l); });
  else if (d.open === 'broken') chain = chain.then(function () { return openBroken(d.fault, l); });
  chain = chain.then(function () {
    if (d.write !== undefined) { S.rules.assertions = d.write === 'rule' ? String(st.rule || '') : String(d.write); S.rview = 'check'; writeUrl(); }
    if (d.write !== undefined || d.check) { if (S.tab !== 'rules' && !d.tab) showTab('rules'); else if (S.tab === 'rules') renderRules(); }
    if (d.check) return runCheck(d.check === 'mine' ? { scope: 'mine' } : {}).catch(function () { /* said */ });
  }).then(function () {
    if (d.tab) showTab(d.tab);
    if (d.rview) {
      S.rview = d.rview;
      if (d.rview === 'find') S.rfind = { q: d.q || '', only: false, open: {}, pick: {} };
      if (d.rview === 'words') S.rwq = d.q || '';
      if (S.tab !== 'rules') showTab('rules'); else renderRules();
    }
    if (d.open_rule) {
      S.rules.open[d.open_rule] = true; S.rfilter = 'all'; S.rview = 'check';
      if (S.tab !== 'rules') showTab('rules'); else renderRules();
      var row = document.querySelector('#pRules [data-row="' + d.open_rule + '"]');
      if (row && row.scrollIntoView) row.scrollIntoView({ block: 'center' });
    }
    if (d.go === 'failure') { var fs = failureStarts(); if (fs.length) { goto(fs[0]); var x = (S.F.at[fs[0]] || []).filter(function (e) { return e.f0 === fs[0]; })[0]; if (x) selectFailure(x); } }
    else if (typeof d.go === 'number') goto(d.go - 1);
  }).then(function () { S.lessonBusy = false; renderTutorial(); lessonTick(); }, function (e) {
    S.lessonBusy = false; S.lessonErr = String((e && e.message) || e); say(S.lessonErr); renderTutorial();
  });
  S.lessonErr = '';
  return chain;
}
function openLessonProgram(l) {
  return guardedRows().then(function () {
    var prog = lessonProgram(l);
    if (!prog) throw new Error(hasGoal3() || !(CFG.guarded || []).length ? 'this site has no Goal 3 ' + l.family + ' program for ' + l.code
                                                                          : 'This lesson opens a Goal 3 program. ' + MEMBERS_ONLY);
    return S.B && !S.broken && S.src === prog.u ? null : open(prog.u);
  }).then(function () { S.rules.set = l.set; if (S.tab === 'rules') renderRules(); });
}
// a copy of the open lesson program broken on purpose: Python finds the place and draws the page
function openBroken(fault, l) {
  var prog = lessonProgram(l);
  var first = S.B && !S.broken && prog && S.src === prog.u ? Promise.resolve() : openLessonProgram(l);
  var model;
  return first.then(function () {
    model = (S.B.D && S.B.D.model) || null;
    var f = (CFG.faults || {})[fault] || {};
    say('making the broken copy: ' + (f.title || fault) + '\u2026 (the rule checker finds the place, then draws the page)');
    return pyStart().then(sourcePair);
  }).then(function (pair) {
    return pyJSON('broken_page', [pair.arch, pair.tsir, fault, l.set, JSON.stringify(model)]);
  }).then(function (r) {
    var b = { fault: r.fault, rule: r.rule, step: r.step, story: r.story, title: r.title, from: prog.u, family: l.family, set: l.set };
    return openHTML(r.html, 'Broken copy \u00b7 ' + l.family + ' \u00b7 ' + r.title).then(function () {
      S.broken = b; S.rules.set = l.set;
      say('the broken copy is open: ' + r.story);
      renderPane();
    });
  });
}
// whether the step asks for what is true now
function lessonMet() {
  var L = curLesson(); if (!L) return false;
  var ex = L.st.expect; if (!ex) return false;
  var r = S.rules.result, v = {};
  if (r) r.rules.forEach(function (x) { v[x.id] = x.verdict; });
  var prog = lessonProgram(L.l);
  if (ex.open === 'good' && !(S.B && !S.broken && prog && S.src === prog.u)) return false;
  if (ex.open === 'broken' && !(S.B && S.broken)) return false;
  if (ex.checked && !(r && !S.rules.running)) return false;
  if (ex.fails && !(r && !S.rules.running && ex.fails.every(function (id) { return v[id] === 'fails'; }))) return false;
  if (ex.holds && !(r && ex.holds.every(function (id) { return v[id] === 'holds'; }))) return false;
  if (ex.na && !(r && ex.na.every(function (id) { return v[id] === 'does not apply'; }))) return false;
  if (ex.at_failure && !(S.B && failureStarts().indexOf(S.cur) >= 0)) return false;
  if (ex.step && !(S.B && S.cur + 1 === ex.step)) return false;
  if (ex.tab && S.tab !== ex.tab) return false;
  if (ex.rview && !(S.tab === 'rules' && (S.rview || 'check') === ex.rview)) return false;
  if (ex.opened && !(S.tab === 'rules' && S.rules.open[ex.opened])) return false;
  if (ex.wrote && String(S.rules.assertions || '').indexOf(ex.wrote) < 0) return false;
  return true;
}
// after anything that may have done what the step asks: mark it, and move on a moment later
var lessonT = null;
function lessonTick() {
  var L = curLesson(); if (!L || !L.st.expect) return;
  var met = lessonMet();
  if (met === !!S.lesson.met) return;
  S.lesson.met = met;
  renderTutorial();
  clearTimeout(lessonT);
  if (met) {
    var at = S.lesson.at, id = S.lesson.id;
    lessonT = setTimeout(function () { if (S.lesson && S.lesson.id === id && S.lesson.at === at && S.lesson.met) lessonGo(1); }, 1400);
  }
}
function pointAt(sel) {
  var el = null;
  try { el = document.querySelector(sel); } catch (e) { el = null; }
  if (!el) return false;
  if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
  el.classList.remove('q-point'); void el.offsetWidth; el.classList.add('q-point');
  setTimeout(function () { el.classList.remove('q-point'); }, 2600);
  return true;
}
var TAGS = { 'a good rule': 'q-tg-good', 'a better rule': 'q-tg-good', 'a bad rule': 'q-tg-bad', 'a bad program': 'q-tg-badp',
             'a rule to test': 'q-tg-test', 'a rule file': 'q-tg-test' };
function lessonsListHTML(compact) {
  var done = lessonsDone();
  return '<ol class="q-lessons' + (compact ? ' q-compact' : '') + '">' + LESSONS.map(function (l) {
    return '<li class="' + (done[l.id] ? 'q-done' : '') + '"><button type="button" class="q-lesson" data-hint="debug:learn:start" data-lesson="' + esc(l.id) + '">' +
      '<span class="q-lt"><b>' + esc(l.title) + '</b>' + (done[l.id] ? ' <span class="q-ok" title="done">\u2713</span>' : '') + '</span>' +
      '<span class="q-lm">' + famChip(l.family) + ' <span class="q-mut">' + esc(l.blurb) + '</span></span></button></li>';
  }).join('') + '</ol>';
}
// the Tutorial tab: every lesson; the step of the lesson being played is in the coach, above the tabs
function renderTutorial() { renderCoach(); if (S.tab === 'learn') renderLearn(); }
function renderLearn() {
  var el = $('pLearn'); if (!el) return;
  var L = curLesson();
  if (HOST === 'inpage' && !L) {
    el.innerHTML = '<p>The tutorial runs on the Debug page, on Goal 3 programs and copies of them broken on purpose: ' +
      'how to write a rule, load rules, and test whether each rule is right.</p>' +
      '<p><a class="q-go" href="' + esc(CFG.root) + 'debug/?lesson=T1" target="_blank" rel="noopener" data-hint="debug:learn:page">Open the tutorial</a></p>';
    return;
  }
  var nx = !L && S.lessonNext && lessonById(S.lessonNext);
  el.innerHTML = (nx ? '<div class="q-callout q-ok-callout">Lesson done. <button type="button" class="q-p q-mini" data-hint="debug:learn:start" data-lesson="' + esc(nx.id) + '">Next: ' + esc(nx.title) + '</button></div>' : '') +
    (L ? '<div class="q-callout">You are in lesson ' + (LESSONS.indexOf(L.l) + 1) + ', <b>' + esc(L.l.title) + '</b>, step ' + (L.at + 1) + ' of ' + L.l.steps.length +
         ': its step is the card above the tabs. Choose another lesson to switch.</div>' : '') +
    '<p class="q-mut q-small">How to write a rule, load rules, and check whether each rule is right \u2014 on real Goal 3 programs, one architecture at a time. ' +
    'Each rule is tested twice: on the program as compiled (a right rule holds) and on a copy broken on purpose (a right rule fails, where it was broken).</p>' +
    lessonsListHTML(false);
  wireLessonList(el);
}
// THE COACH: the lesson's step, above the tabs, so whatever tab the step opens, the step stays in view
function renderCoach() {
  var el = $('dCoach'); if (!el) return;
  var L = curLesson();
  if (!L) { el.hidden = true; el.innerHTML = ''; return; }
  var l = L.l, st = L.st, n = l.steps.length, mini = !!S.coachMini;
  var h = '<div class="q-chead"><b class="q-ctitle">' + (LESSONS.indexOf(l) + 1) + '. ' + esc(l.title) + '</b>' + famChip(l.family) +
          '<span class="q-grow"></span><span class="q-mut q-small">' + (L.at + 1) + ' / ' + n + '</span>' +
          '<button type="button" class="q-mini" id="lMin" data-hint="debug:learn:min" aria-expanded="' + !mini + '" title="' + (mini ? 'show the step' : 'fold the step away') + '">' + (mini ? '\u25BE' : '\u25B4') + '</button>' +
          '<button type="button" class="q-mini" id="lAll" data-hint="debug:learn:all" title="leave the lesson" aria-label="leave the lesson">\u00d7</button></div>';
  if (!mini) {
    h += '<div class="q-dots">' + l.steps.map(function (_, j) { return '<i class="' + (j < L.at ? 'q-d-done' : j === L.at ? 'q-d-now' : '') + '"></i>'; }).join('') + '</div>' +
         '<div class="q-lstep">' + (st.tag ? '<span class="q-tg ' + (TAGS[st.tag] || '') + '">' + esc(st.tag) + '</span>' : '') +
         '<p>' + md(fillCounts(st.say)) + '</p>' +
         (st.rule ? '<pre class="q-code q-hlc q-lrule">' + hl(st.rule) + '</pre>' : '') +
         (S.broken && S.broken.story && st.do && st.do.open === 'broken' && S.lesson.met ? '<p class="q-mut q-small"><b>What was broken:</b> ' + esc(S.broken.story) + '</p>' : '') +
         '</div>';
    if (S.lessonErr) h += '<p class="q-bad q-small">' + esc(S.lessonErr) + '</p>';
    h += '<div class="q-row q-lnav"><button type="button" id="lBack" data-hint="debug:learn:back"' + (L.at ? '' : ' disabled') + ' aria-label="the previous step">\u25C0</button>';
    if (st.do) h += '<button type="button" class="' + (S.lesson.met ? '' : 'q-p') + '" id="lDo" data-hint="debug:learn:do"' + (S.lessonBusy ? ' disabled' : '') + '>' +
                    esc(S.lessonBusy ? 'Working\u2026' : (st.button || 'Do it for me')) + '</button>';
    if (st.point) h += '<button type="button" id="lPoint" data-hint="debug:learn:point">Show me where</button>';
    h += '<span class="q-grow"></span>' +
         (st.expect ? '<span class="q-lstate ' + (S.lesson.met ? 'q-ok' : 'q-mut') + '">' + (S.lesson.met ? '\u2713 done' : 'or do it yourself') + '</span>' : '') +
         '<button type="button" id="lNext" class="' + (S.lesson.met || !st.expect ? 'q-p' : '') + '" data-hint="debug:learn:next">' + (L.at + 1 === n ? 'Finish \u2713' : 'Next \u25B6') + '</button></div>';
  }
  el.innerHTML = h;
  el.hidden = false;
  $('lMin').onclick = function () { S.coachMini = !S.coachMini; renderCoach(); };
  $('lAll').onclick = function () { S.lesson = null; renderTutorial(); writeUrl(); };
  if ($('lDo')) $('lDo').onclick = function () { lessonDo(); };
  if ($('lPoint')) $('lPoint').onclick = function () { if (!pointAt(st.point)) say('that part of the page is not showing now'); };
  if ($('lBack')) $('lBack').onclick = function () { lessonGo(-1); };
  if ($('lNext')) $('lNext').onclick = function () { lessonGo(1); };
}
// {n:ID} and {at:ID} in a lesson's words: how many cases of rule ID failed in the last check, and
// its first failing step -- the program decides them, so the lesson never quotes a number of its own
function fillCounts(text) {
  var r = S.rules.result, by = {};
  if (r) r.rules.forEach(function (x) { by[x.id] = x; });
  return String(text || '').replace(/\{(n|at):([A-Za-z]\w*)\}/g, function (_, k, id) {
    var x = by[id];
    if (!x || x.verdict !== 'fails') return '\u2026';
    if (k === 'n') return String(x.count || (x.failures || []).length);
    var f = (x.failures || []).filter(function (q) { return q.step; })[0];
    return f ? String(f.step) : '\u2026';
  });
}
function wireLessonList(el) {
  Array.prototype.forEach.call(el.querySelectorAll('[data-lesson]'), function (b) {
    b.onclick = function () { startLesson(b.getAttribute('data-lesson')).catch(function (e) { say(String(e.message || e)); }); };
  });
}

// ------------------------------------------------------------------ opening a program

var sayTimer = null;
function say(text) {
  var m = $('dMsg'); if (!m) return;
  m.textContent = text || ''; m.style.display = text ? '' : 'none';
  clearTimeout(sayTimer);
  if (text) sayTimer = setTimeout(function () { m.style.display = 'none'; }, 7000);
}
function autosaved() {
  try {
    var raw = localStorage.getItem(STORE); if (!raw) return null;
    var snap = JSON.parse(raw);
    var a = snap.arch || {}, geo = a.geometry || {};
    var calls = ((snap.program || {}).calls || []).length;
    return { raw: raw, name: a.name || (snap.seed && snap.seed.args && snap.seed.args[0]) || 'your design', calls: calls,
             nodes: (geo.nodes || []).length || null };
  } catch (e) { return null; }
}
var FAMILIES = ['C2LR', 'WISE', 'Cyclone', 'Grid', 'Conveyor', 'Helios'];
var CODE_NAMES = { surface3: 'surface d=3', surface5: 'surface d=5', surface7: 'surface d=7', color3: 'colour d=3', color5: 'colour d=5',
                   color7: 'colour d=7', hgp58: 'HGP [[58,4]]', bb72: 'BB [[72,12,6]]' };
function goal3HTML() {
  var g3 = CFG.catalogue.filter(function (r) { return r.g === 'Goal 3' && r.c; });
  if (!g3.length) return '<p class="q-mut">' + ((CFG.guarded || []).length ? esc(MEMBERS_ONLY) : 'This site carries no Goal 3 program.') + '</p>';
  var codes = [];
  g3.forEach(function (r) { if (codes.indexOf(r.c) < 0) codes.push(r.c); });
  codes.sort(function (a, b) { var o = Object.keys(CODE_NAMES); return (o.indexOf(a) + 99) % 99 - (o.indexOf(b) + 99) % 99; });
  var code = S.g3code && codes.indexOf(S.g3code) >= 0 ? S.g3code : codes[0];
  var h = '<div class="q-codes" role="tablist">' + codes.map(function (c) {
    return '<button type="button" role="tab" class="q-code-t' + (c === code ? ' q-on' : '') + '" aria-selected="' + (c === code) + '" data-hint="debug:start:code" data-code="' + esc(c) + '">' + esc(CODE_NAMES[c] || c) + '</button>';
  }).join('') + '</div><table class="q-g3"><tbody>';
  FAMILIES.concat(g3.map(function (r) { return r.f; }).filter(function (f, i, a) { return FAMILIES.indexOf(f) < 0 && a.indexOf(f) === i; })).forEach(function (f) {
    var rows = g3.filter(function (r) { return r.c === code && r.f === f; });
    if (!rows.length) return;
    h += '<tr><th>' + famChip(f) + '</th><td>' + rows.map(function (r) {
      return '<button type="button" class="q-pt" data-hint="debug:start:program" data-src="' + esc(r.u) + '" title="' + esc(r.t + (r.n ? ' \u00b7 ' + r.n + ' instructions' : '') + (r.s ? ' \u00b7 rules: ' + r.s : '')) + '">' + esc(r.p) + '</button>';
    }).join('') + '</td></tr>';
  });
  return h + '</tbody></table>';
}
function renderStart() {
  var el = $('dStart'), mine = autosaved();
  var groups = {};
  CFG.catalogue.forEach(function (r) { if (r.g !== 'Goal 3') (groups[r.g] = groups[r.g] || []).push(r); });
  el.innerHTML = '<div class="q-start">' +
    '<header class="q-hero"><h2>Check a compiled program against its rules</h2>' +
    '<p class="q-lead">Open a program, and the rules it was judged by are ready: press <b>Check all</b> and every rule gets a verdict, ' +
    'with every failure crossed out in red on the machine, at the step it happens. Write rules of your own beside them, load them from a file, ' +
    'and step to each failure to see why.</p></header>' +
    '<div class="q-sgrid">' +
    '<section class="q-card q-tutcard"><h3>New here? The tutorial</h3><p class="q-mut">' + LESSONS.length + ' short lessons on real Goal 3 programs: ' +
    'write a rule, load rules, and test whether each rule is right \u2014 on the program as compiled and on a copy broken on purpose. ' +
    'Broadcasting, WISE\'s odd-even swaps and Cyclone\'s in-chain swap included.</p>' + lessonsListHTML(true) + '</section>' +
    '<section class="q-card q-g3card"><h3>Goal 3 programs</h3><p class="q-mut">Every code on every architecture, each opened with its own rule set.</p>' +
    '<div id="sG3">' + goal3HTML() + '</div></section>' +
    '</div>' +
    '<section class="q-card q-wide"><h3>Any program on the website</h3><input id="sQ" type="search" placeholder="search ' + CFG.catalogue.length +
    ' programs: a leaderboard entry, a paper, an example\u2026" data-hint="debug:start:search" aria-label="search the programs"><div id="sList" class="q-list"></div></section>' +
    '<div class="q-sgrid q-sgrid-s">' +
    '<section class="q-card"><h3>A file from your computer</h3><p class="q-mut">A Studio page saved from this site (.html), or a machine and its program together: ' +
    'choose the .arch.json and the .tsir.json at once.</p><input type="file" id="sFile" multiple accept=".html,.htm,.json" data-hint="debug:start:file" aria-label="open a file"></section>' +
    (mine ? '<section class="q-card"><h3>Your design</h3><p class="q-mut">The design you last left on the Design page, <b>' + esc(mine.name) + '</b>' +
      (mine.calls ? ', with a program of ' + plural(mine.calls, 'statement') : ', with no program yet') + ' (opened view-only).</p>' +
      '<button type="button" id="sMine" data-hint="debug:start:design">Check my design</button></section>' : '') +
    '</div></div>';
  var list = function () {
    var q = ($('sQ').value || '').toLowerCase().split(/\s+/).filter(Boolean), h = '';
    Object.keys(groups).forEach(function (g) {
      var rows = groups[g].filter(function (r) { var t = (r.t + ' ' + r.u).toLowerCase(); return q.every(function (w) { return t.indexOf(w) >= 0; }); });
      if (!rows.length) return;
      var cap = q.length ? 120 : 6;
      h += '<h4>' + esc(g) + ' <span class="q-mut">' + rows.length + '</span></h4>' + rows.slice(0, cap).map(function (r) {
        return '<button type="button" class="q-src" data-hint="debug:start:program" data-src="' + esc(r.u) + '">' + esc(r.t) + '<small>' + esc(r.u) + '</small></button>';
      }).join('') + (rows.length > cap ? '<p class="q-mut q-small">\u2026 type to narrow ' + rows.length + ' programs</p>' : '');
    });
    $('sList').innerHTML = h || '<p class="q-mut">No program matches.</p>';
    Array.prototype.forEach.call($('sList').querySelectorAll('[data-src]'), function (b) {
      b.onclick = function () { open(b.getAttribute('data-src')); };
    });
  };
  var wireG3 = function () {
    Array.prototype.forEach.call(el.querySelectorAll('#sG3 [data-code]'), function (b) {
      b.onclick = function () { S.g3code = b.getAttribute('data-code'); $('sG3').innerHTML = goal3HTML(); wireG3(); };
    });
    Array.prototype.forEach.call(el.querySelectorAll('#sG3 [data-src]'), function (b) {
      b.onclick = function () { open(b.getAttribute('data-src')); };
    });
  };
  wireG3();
  wireLessonList(el);
  $('sQ').oninput = list; list();
  if ($('sMine')) $('sMine').onclick = function () { open('design'); };
  $('sFile').onchange = function () { openFiles(this.files); };
}
// The start (nothing open) is the whole page: no step bar, no panels, no timeline.  They come when
// a program opens.
function showStart(on) {
  document.body.setAttribute('data-qopen', on ? '0' : '1');
  $('dStart').style.display = on ? '' : 'none';
  $('dFrame').style.visibility = on ? 'hidden' : 'visible';
  if (on) renderStart();
}

var opening = null;
function open(src, opts) {
  opts = opts || {};
  src = String(src || '').replace(/^\/+/, '').replace(/#.*$/, '');
  var frame = $('dFrame');
  var page = src === 'design' || src === 'studio' ? 'studio.html' : src;
  var hit = CFG.catalogue.filter(function (r) { return r.u === page; })[0];
  S.src = src; S.kind = src === 'design' ? 'design' : src === 'studio' ? 'studio' : 'page';
  S.title = src === 'design' ? 'your design' : src === 'studio' ? 'the Design page' : (hit ? hit.t : src);
  // view-only (#embed): the program is checked here, never edited
  return load(function () { frame.removeAttribute('srcdoc'); frame.src = CFG.root + page + '#embed'; }, function (win) {
    if (src === 'design') {
      var mine = autosaved();
      if (!mine) throw new Error('the Design page has saved no design in this browser yet');
      var r = win.EDITOR.importText(mine.raw);
      if (!r || r.ok === false) throw new Error('your saved design could not be opened: ' + (((r || {}).problems || [])[0] || {}).message);
      S.title = 'your design: ' + mine.name;
    }
  }, opts);
}
function openHTML(html, title, after) {
  var frame = $('dFrame');
  S.src = null; S.kind = 'file'; S.title = title;
  return load(function () { frame.removeAttribute('src'); frame.srcdoc = html; }, after || null, {});
}
function openFiles(files) {
  files = Array.prototype.slice.call(files || []);
  if (!files.length) return Promise.resolve();
  return Promise.all(files.map(function (f) {
    return new Promise(function (res, rej) { var fr = new FileReader(); fr.onload = function () { res({ name: f.name, text: String(fr.result) }); }; fr.onerror = function () { rej(new Error('could not read ' + f.name)); }; fr.readAsText(f); });
  })).then(function (got) {
    var html = got.filter(function (g) { return /\.html?$/i.test(g.name); })[0];
    if (html) return openHTML(html.text, html.name);
    var docs = got.map(function (g) { try { return { name: g.name, text: g.text, doc: JSON.parse(g.text) }; } catch (e) { return { name: g.name, bad: e.message }; } });
    var bad = docs.filter(function (d) { return d.bad; })[0];
    if (bad) throw new Error(bad.name + ' is not JSON: ' + bad.bad);
    var tsir = docs.filter(function (d) { return d.doc && Array.isArray(d.doc.instructions); })[0];
    var arch = docs.filter(function (d) { return d.doc && d.doc.geometry && d.doc.schema_version; })[0];
    if (tsir && !arch) throw new Error(tsir.name + ' is a program: choose its .arch.json together with it (both files at once)');
    if (tsir && arch) {
      say('drawing ' + tsir.name + ' on ' + arch.name + ' (the rule language draws it, as the site would)\u2026');
      return pyJSON('render_page', [arch.text, tsir.text, 'null']).then(function (r) { return openHTML(r.html, tsir.name + ' on ' + arch.name); });
    }
    // a saved design (.studio.json) or a machine (.arch.json): the Studio opens it, view-only
    var saved = docs[0], frame = $('dFrame');
    S.src = null; S.kind = 'file'; S.title = saved.name;
    return load(function () { frame.removeAttribute('srcdoc'); frame.src = CFG.root + 'studio.html#embed'; }, function (win) {
      var r = win.EDITOR.importText(saved.text);
      if (!r || r.ok === false) throw new Error(saved.name + ' could not be opened: ' + ((((r || {}).problems || [])[0] || {}).message || 'the Studio refused it'));
    }, {});
  }).catch(function (e) { say(String(e.message || e)); showStart(!S.B); });
}
// load: set the frame going, wait for its Studio, attach, then apply what the link asked for
function load(start, after, opts) {
  var frame = $('dFrame');
  var keepSet = S.rules.set;
  S.B = null; S.win = null; S.frames = null; S.n = 0; S.cur = 0; S.F = null; S.events = {}; S.pair = null; S.pairP = null; S.broken = null; S.tl = null;
  S.rules.result = null; S.rules.stale = false; S.rules.open = {}; PY.key = null; PY.digest = null;
  S.why.list = null; S.why.cases = null; S.why.rule = null; S.why.closest = {};
  showStart(false);
  say('opening ' + S.title + '\u2026');
  $('dSrc').innerHTML = esc(S.title) + (S.src && S.kind === 'page' ? ' <a href="' + esc(CFG.root + S.src) + '" target="_blank" rel="noopener" data-hint="debug:source:page">open its page \u2197</a>' : '');
  renderPane();
  opening = new Promise(function (resolve, reject) {
    var t0 = Date.now(), done = false;
    frame.onload = function () {
      var win = frame.contentWindow;
      (function poll() {
        if (done) return;
        var ready = false;
        try { ready = !!(win.EDITOR && win.EDITOR.ready && win.EDITOR.ready()) || (win.EDITOR && win.EDITOR.why && win.EDITOR.why()); } catch (e) { ready = false; }
        if (!ready && Date.now() - t0 < 30000) { setTimeout(poll, 120); return; }
        done = true;
        try {
          if (!win.EDITOR) throw new Error('this page has no Studio animation to debug');
          if (after) after(win);
          attach(win);
          // the program's own rule set, where its page names one; else the set chosen before
          S.rules.set = S.pageSet || (keepSet && keepSet !== 'file' ? keepSet : 'standard');
          var p = S.pending; S.pending = null;
          if (p && p.rules) S.rules.set = p.rules;
          if (p && p.watch) addWatch(p.watch);
          goto(p && p.step ? Math.max(0, Math.min(S.n - 1, p.step - 1)) : 0);
          renderPane();
          say(S.n ? 'Step 1 to ' + S.n + ': the arrows step; Rules \u2192 Check all checks the program' : 'this program has no steps');
          if (p && p.check) runCheck({}).catch(function () {});
          // the rule checker starts loading now, so the first Check does not wait for it
          if (!VIA_SERVICE && PY.state === 'off') setTimeout(function () { if (PY.state === 'off') pyStart().catch(function () { /* said where it is used */ }); }, 1200);
          resolve({ title: S.title, src: S.src, steps: S.n });
        } catch (e) { say(String(e.message || e)); reject(e); }
      })();
    };
    try { start(); } catch (e) { reject(e); }
  });
  return opening;
}

// ------------------------------------------------------------------ the agent's API (debug_api.json)

function arg(a) { return a && typeof a === 'object' ? a : {}; }
function need() { if (!S.B) throw new Error('no program is open: call open (sources lists them)'); }
var API = {
  about: function () {
    return { page: 'the Debug page: any program of the website step by step, checked by rules',
             numbering: 'steps count from 1, as the Studio\'s status line does (Step k / N)',
             verbs: CFG.verbs, rules_language: CFG.root + 'rules/', rulesets: CFG.rulesets.map(function (r) { return r.name; }) };
  },
  sources: function (a) {
    a = arg(a);
    var q = String(a.q || '').toLowerCase().split(/\s+/).filter(Boolean);
    var rows = CFG.catalogue.filter(function (r) { var s = (r.t + ' ' + r.u).toLowerCase(); return q.every(function (w) { return s.indexOf(w) >= 0; }); });
    var mine = autosaved();
    return { total: rows.length, programs: rows.slice(0, +a.limit || 40).map(function (r) { return { title: r.t, group: r.g, src: r.u }; }),
             design: mine ? { src: 'design', name: mine.name, statements: mine.calls } : null };
  },
  open: function (a) { return open(String(arg(a).src || '')); },
  status: function () {
    var r = S.rules.result;
    return { host: HOST === 'inpage' ? 'this Studio page' : 'the Debug page', panel_open: S.active,
             open: S.B ? { title: S.title, src: S.src, steps: S.n } : null, step: S.B ? S.cur + 1 : null,
             watch: S.watch.map(function (w) { return { id: w.id, kind: w.kind }; }), isolate: S.isolate,
             rules: { set: S.rules.set, assertions: S.rules.assertions, checked: !!r, stale: S.rules.stale, running: S.rules.running,
                      failing: r ? r.failing : null, error: S.rules.error || null },
             python: PY.state, tab: S.tab, why: S.why.rule ? { rule: S.why.rule } : null, notes: S.notes.length,
             broken: S.broken ? { fault: S.broken.fault, rule: S.broken.rule, step: S.broken.step } : null, lesson: lessonStatus(),
             error_here: S.B ? errorsHere().map(function (x) { return { rule: x.rule, message: x.message }; }) : [],
             breakpoints: { steps: S.bps.steps, conditions: S.bps.conds.map(function (c) { return c.text; }), on_failure: S.bps.onFail, on_watch: S.bps.onWatch } };
  },
  goto: function (a) { need(); var s = +arg(a).step; if (!isFinite(s)) throw new Error('goto needs a step'); var i = goto(s < 0 ? S.n + s : s - 1); return stateOf(i); },
  step: function (a) { need(); var d = arg(a).delta; return stateOf(stepBy(d === undefined ? 1 : +d)); },
  state: function (a) { need(); var s = arg(a).step; var i = s === undefined ? S.cur : Math.max(0, Math.min(S.n - 1, +s - 1)); return stateOf(i); },
  watch: function (a) {
    need(); a = arg(a);
    var res = {};
    if (a.clear) S.watch = [];
    if (a.remove) removeWatch([].concat(a.remove).map(String));
    if (a.add) res = addWatch([].concat(a.add).map(String));
    if (a.isolate !== undefined) { S.isolate = !!a.isolate; syncToggles(); }
    if (a.trails !== undefined) { S.trails = !!a.trails; syncToggles(); }
    refresh();
    return Object.assign({ watch: S.watch.map(function (w) { return { id: w.id, kind: w.kind, color: w.color, now: lookAt(w, S.cur) }; }),
                           isolate: S.isolate, trails: S.trails }, res);
  },
  trace: function (a) { need(); a = arg(a); return trace(String(a.entity || ''), +a.from || 1, +a.to || S.n, +a.limit || 200); },
  check: function (a) {
    need(); a = arg(a);
    var job = runCheck({ rules: a.rules, assertions: a.assertions, only: a.only }).then(function (r) {
      return { all_hold: r.all_hold, ruleset: r.ruleset || null, failing: r.failing, seconds: S.rules.ms / 1000,
               rules: r.rules.map(function (x) { return { id: x.id, title: x.title, verdict: x.verdict, count: x.count || 0, reason: x.reason,
                 origin: x.origin, first: (x.failures || []).slice(0, 3) }; }) };
    });
    var slow = new Promise(function (res) { setTimeout(function () { res({ running: true, note: 'still checking (a long program takes a minute in the browser); call status, then failures' }); }, 75000); });
    return Promise.race([job, slow]);
  },
  failures: function (a) {
    a = arg(a);
    if (!S.F) return { checked: false, note: 'call check first' };
    var out = S.F.list.filter(function (e) {
      return (!a.rule || e.rule === a.rule) && (!a.from || e.f1 + 1 >= +a.from) && (!a.to || e.f0 + 1 <= +a.to);
    });
    return { total: out.length, failures: out.slice(0, +a.limit || 50).map(function (e) {
      return { rule: e.rule, from: e.always ? null : e.f0 + 1, until: e.always ? null : e.f1 + 1, phase: e.phase, where: e.where, message: e.message };
    }) };
  },
  next_failure: function () { need(); var j = nextFailure(false); return { step: j === null ? null : j + 1, here: stateOf(S.cur).failures }; },
  prev_failure: function () { need(); var j = nextFailure(true); return { step: j === null ? null : j + 1, here: stateOf(S.cur).failures }; },
  find: function (a) { need(); a = arg(a); return find(String(a.condition || ''), !!a.backward, a.go !== false); },
  value: function (a) {
    need(); a = arg(a);
    return pyCall('value', { exprs: [].concat(a.exprs || []).map(String), step: a.step === undefined ? S.cur + 1 : +a.step });
  },
  breakpoints: function (a) {
    a = arg(a);
    if (a.clear) { S.bps.steps = []; S.bps.conds = []; }
    [].concat(a.add_steps || []).forEach(function (s) { s = Math.round(+s); if (s >= 1 && S.bps.steps.indexOf(s) < 0) S.bps.steps.push(s); });
    var rm = [].concat(a.remove_steps || []).map(Number);
    S.bps.steps = S.bps.steps.filter(function (s) { return rm.indexOf(s) < 0; });
    [].concat(a.add_conditions || []).forEach(function (c) { if (!S.bps.conds.some(function (x) { return x.text === c; })) S.bps.conds.push({ text: String(c), on: true }); });
    var rc = [].concat(a.remove_conditions || []).map(String);
    S.bps.conds = S.bps.conds.filter(function (c) { return rc.indexOf(c.text) < 0; });
    if (a.on_failure !== undefined) S.bps.onFail = !!a.on_failure;
    if (a.on_watch !== undefined) S.bps.onWatch = !!a.on_watch;
    if (S.tab === 'breaks') renderBreaks();
    drawTimeline();
    return API.status().breakpoints;
  },
  continue: function (a) { need(); return continueRun(!!arg(a).backward); },
  report: function () { return report(); },
  link: function () { return { link: link() }; },
  // a review: every verb below shows what it returns, in the panel, where the person is looking
  review: function (a) {
    need(); a = arg(a);
    var same = S.rules.result && !S.rules.stale && (a.rules === undefined || String(a.rules) === S.rules.set);
    showTab('rules'); S.rview = 'check';
    return (same ? Promise.resolve(S.rules.result) : runCheck({ rules: a.rules })).then(function (r) {
      return { ruleset: r.ruleset || null, failing: r.failing, notes: S.notes.length,
               rules: r.rules.map(function (x) {
                 var f = (x.failures || [])[0], g = (CFG.guide || {})[x.id];
                 return { id: x.id, title: x.title, verdict: x.verdict, count: x.count || 0, reason: x.reason || null,
                          first_step: f ? f.step : null, first: f ? f.message : null,
                          means: g ? g.means : null, fix: g ? g.fix : null };
               }),
               next: 'for each failing rule: inspect it at its first_step, then note what you found there; closest shows how near a rule that holds came to failing' };
    });
  },
  rules_at: function (a) {
    need(); a = arg(a);
    if (a.step !== undefined) goto(+a.step - 1);
    return showWhy(undefined).then(function (r) { return r ? r.rules : S.why.list; });
  },
  inspect: function (a) {
    need(); a = arg(a);
    if (!a.rule) throw new Error('inspect needs a rule: an id from check or review');
    if (a.step !== undefined) goto(+a.step - 1);
    return showWhy(String(a.rule)).then(function (r) { return r ? r.inspect : S.why.cases; });
  },
  closest: function (a) {
    need(); a = arg(a);
    if (!a.rule) throw new Error('closest needs a rule: an id from check or review');
    var id = String(a.rule);
    if (id !== S.why.rule) { S.why.rule = id; S.why.cases = null; }
    showTab('step');
    return loadClosest(id).then(function (r) {
      if (a.go && r.found && r.case.step) { goto(r.case.step - 1); loadWhy().catch(function () { /* shown */ }); }
      else loadWhy().catch(function () { /* shown */ });
      return r;
    });
  },
  guide: function (a) {
    var id = String(arg(a).rule || ''), g = (CFG.guide || {})[id];
    if (!g) throw new Error('the guide has no row for ' + JSON.stringify(id) + ': it has ' + Object.keys(CFG.guide || {}).length + ' rules');
    S.why.guide[id] = true;
    if (S.B) showWhy(id).catch(function () { /* shown */ });
    return { rule: id, means: g.means, fix: g.fix };
  },
  note: function (a) { var n = addNote(arg(a)); return { note: n, notes: S.notes.length }; },
  notes: function (a) {
    a = arg(a);
    if (a.clear) S.notes = [];
    if (a.remove !== undefined) S.notes = S.notes.filter(function (n) { return n.id !== +a.remove; });
    if (a.clear || a.remove !== undefined) refresh();
    return { notes: S.notes.slice() };
  }
};
if (HOST === 'inpage') {
  API.open = VIA_SERVICE ? function () {
    throw new Error('in your workspace the debugger opens beside the program on this page: the Design page, or a run\'s own page');
  } : function (a) {
    var src = String(arg(a).src || '');
    if (!src || src === 'design' || src === 'studio') src = 'studio.html';
    var to = new URL(CFG.root + src.replace(/^\/+/, ''), location.href);
    to.hash = 'debug';
    setTimeout(function () { location.assign(to.href); }, 50);
    return { navigating: to.pathname + to.hash, note: 'the debugger opens beside that page\'s program' };
  };
  Object.keys(API).forEach(function (k) {
    if (k === 'about' || k === 'sources' || k === 'open' || k === 'link') return;
    var f = API[k];
    API[k] = function (a) { return S.active ? f(a) : enter().then(function () { return f(a); }); };
  });
}
window.QCCD_DEBUG = API;

// what every control does, in the words an agent and the hover card read (docs/agent-interface.md)
window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, {
  'debug:open': { t: 'Programs', d: 'choose the program to check: a Goal 3 program, any program of the website, your design, or a file' },
  'debug:learn': { t: 'Tutorial', d: 'the lessons: how to write and load rules, and test whether each is right' },
  'debug:source': { t: 'Program', d: 'the program open in the page' },
  'debug:source:page': { t: 'Open the page', d: 'the program\'s own page, in a new tab' },
  'debug:fullpage': { t: 'Open in the Debug page', d: 'this program on the Debug page, in a new tab: its list of every program, files from your computer' },
  'debug:close': { t: 'Close the debugger', d: 'close the panel; the program stays where it is' },
  'debug:first': { t: 'First step', d: 'go to step 1' },
  'debug:back': { t: 'Back', d: 'go back one step' },
  'debug:step': { t: 'Step', d: 'the step shown; type a number to go there' },
  'debug:forward': { t: 'Forward', d: 'go forward one step' },
  'debug:last': { t: 'Last step', d: 'go to the last step' },
  'debug:prevfail': { t: 'Previous failure', d: 'go to the previous step where a shown rule starts failing' },
  'debug:nextfail': { t: 'Next failure', d: 'go to the next step where a shown rule starts failing' },
  'debug:prevevent': { t: 'Previous change', d: 'go to the previous step where something you watch changes' },
  'debug:nextevent': { t: 'Next change', d: 'go to the next step where something you watch changes' },
  'debug:continueback': { t: 'Continue backward', d: 'run back to the previous breakpoint' },
  'debug:continue': { t: 'Continue', d: 'run forward to the next breakpoint (steps, conditions, failures, watched changes)' },
  'debug:isolate': { t: 'Isolate', d: 'fade every ion you do not watch, to follow a few' },
  'debug:trails': { t: 'Trails', d: 'draw where each watched ion has been over the last steps' },
  'debug:crosses': { t: 'Crosses', d: 'show or hide the red crosses where rules fail' },
  'debug:split': { t: 'Divider', d: 'drag to make the panel wider or narrower' },
  'debug:timeline': { t: 'Timeline', d: 'every step: red where rules fail, coloured ticks where watched things change, blue marks for breakpoints, purple diamonds for notes; click to go there' },
  'debug:tab:watch': { t: 'Watch', d: 'ions, sites, junctions and rails to highlight and follow, and watch expressions' },
  'debug:tab:rules': { t: 'Rules', d: 'check the program: its own rule set and your rules, every verdict, every failure crossed out on the picture' },
  'debug:tab:step': { t: 'This step', d: 'the step shown: its instruction, the failures here, every rule at work at this step with its cases, what moved, what you watch' },
  'debug:tab:learn': { t: 'Tutorial', d: 'lessons on Goal 3 programs: write a rule, load rules, and test whether each rule is right on the program and on a copy broken on purpose' },
  'debug:why:rule': { t: 'A rule at this step', d: 'show this rule\'s cases at this step: its variables, the places it names, and the value of every part of the rule' },
  'debug:why:closest': { t: 'Closest case', d: 'of every case this rule judges in the whole program, the one that holds with the least room (the hottest gate under the heat budget)' },
  'debug:why:gostep': { t: 'Go to that step', d: 'show the step it happens at' },
  'debug:error:why': { t: 'Why?', d: 'every case of this rule at this step, with the values it compares (This step)' },
  'debug:error:fix': { t: 'How to fix it', d: 'what a failure of this rule usually means, and what to change' },
  'debug:rules:why': { t: 'Its cases at this step', d: 'this rule\'s cases at the step shown, with the values each compares (This step)' },
  'debug:rules:closest': { t: 'Closest case', d: 'the case of this rule that holds with the least room, in the whole program' },
  'debug:rules:agent': { t: 'Review with my agent', d: 'write a review request into your own agent\'s chat (Codex, Claude Code or Cursor), which works in this panel while you watch; where this page has no chat, how to open it with one' },
  'debug:agent:open': { t: 'Open this page with my agent', d: 'this page from your own computer, with a chat to your agent (your workspace must be running: qccd web)' },
  'debug:rules:run': { t: 'Run agent review', d: 'opens your workspace\'s review page with this program: you sign in with your own Claude or ChatGPT account and press Run there; the rule check judges every rule, your agent explains in Docker, and the page becomes its report. Only the person runs one; where this page has no workspace, how to open it with one' },
  'debug:review:open': { t: 'Open this page from my workspace', d: 'this page from your own computer, where Run agent review opens the review page (your workspace and Docker must be running: qccd web)' },
  'debug:note:remove': { t: 'Remove note', d: 'remove this note' },
  'debug:tab:breaks': { t: 'Breakpoints', d: 'where Continue stops: steps, conditions, failures, watched changes' },
  'debug:tab:report': { t: 'Report', d: 'what the page shows as a bug report, with a link back to exactly here' },
  'debug:entity': { t: 'Watch this', d: 'add this ion, site, junction or rail to the watch list' },
  'debug:failure': { t: 'A failure', d: 'go to the step where it fails and point at the place' },
  'debug:rule': { t: 'A rule', d: 'show the rule\'s text and every place it fails' },
  'debug:watch:input': { t: 'Ids to watch', d: 'ion, site, junction or rail ids, separated by commas' },
  'debug:watch:add': { t: 'Watch', d: 'watch the ids typed beside it' },
  'debug:watch:selection': { t: 'Watch the selection', d: 'watch what is selected in the Studio' },
  'debug:watch:pick': { t: 'Pick on the picture', d: 'while on, a click on the picture watches the ion, site, junction or rail under it' },
  'debug:watch:prev': { t: 'Previous change', d: 'the previous step where this changes' },
  'debug:watch:next': { t: 'Next change', d: 'the next step where this changes' },
  'debug:watch:trail': { t: 'Trail', d: 'draw where this ion has been' },
  'debug:watch:remove': { t: 'Stop watching', d: 'remove it from the watch list' },
  'debug:watch:clear': { t: 'Stop watching all', d: 'empty the watch list' },
  'debug:expr:input': { t: 'Expression', d: 'a term of the rule language, with t the instant after this step: occupancy("C0", t), position("q3", t)' },
  'debug:expr:add': { t: 'Add expression', d: 'evaluate it at every step you visit' },
  'debug:expr:remove': { t: 'Remove expression', d: 'stop evaluating it' },
  'debug:rules:set': { t: 'Rule set', d: 'the website\'s rule set to check: standard (this site\'s machine), one per paper, or none' },
  'debug:rules:example': { t: 'Insert an example', d: 'insert an example rule into Your rules, to start from' },
  'debug:rules:v:check': { t: 'Check', d: 'judge the program by a rule set and your own assertions' },
  'debug:rules:v:find': { t: 'Library', d: 'every rule the website knows, searchable, each written out, to read, tick and add to Your rules' },
  'debug:rules:v:learn': { t: 'Examples', d: 'the rule language in eight lines, and worked examples pattern by pattern' },
  'debug:rules:v:words': { t: 'Words', d: 'every word a rule may use, and what it means' },
  'debug:rules:seeset': { t: 'The set, written out', d: 'every rule of the chosen set, searchable, in the Library' },
  'debug:rules:copy': { t: 'Copy into your rules', d: 'the rule as one of Your rules, to change and check' },
  'debug:rules:only': { t: 'This rule alone', d: 'check the program by this one rule' },
  'debug:rules:search': { t: 'Search the rules', d: 'by what a rule is about, or by its id' },
  'debug:rules:insert': { t: 'Insert', d: 'put this example into Your rules' },
  'debug:rules:insertcheck': { t: 'Insert and check it alone', d: 'put this example into Your rules and check the program by your rules alone' },
  'debug:rules:assertions': { t: 'Your rules', d: 'your own rules in the rule language: one a paragraph, each assert ID "title": then the formula and ;' },
  'debug:rules:check': { t: 'Check all', d: 'judge the program by the rule set and Your rules, and cross out every failure' },
  'debug:rules:show': { t: 'Show on the picture', d: 'cross this rule\'s failures out on the picture' },
  'debug:breaks:onfail': { t: 'Stop at failures', d: 'Continue stops where a shown rule starts failing' },
  'debug:breaks:onwatch': { t: 'Stop at changes', d: 'Continue stops where something you watch changes' },
  'debug:breaks:stepinput': { t: 'Step', d: 'a step number for a breakpoint' },
  'debug:breaks:addstep': { t: 'Add step breakpoint', d: 'stop at the step typed beside it' },
  'debug:breaks:here': { t: 'Add this step', d: 'stop at the step shown' },
  'debug:breaks:go': { t: 'Go to breakpoint', d: 'show that step' },
  'debug:breaks:remove': { t: 'Remove breakpoint', d: 'remove that step breakpoint' },
  'debug:breaks:condition': { t: 'Condition', d: 'a formula of the rule language over the instant t, e.g. occupancy("J0", t) > 0' },
  'debug:breaks:addcond': { t: 'Add condition', d: 'stop where the condition holds' },
  'debug:breaks:condon': { t: 'Use condition', d: 'whether Continue stops on this condition' },
  'debug:breaks:findprev': { t: 'Find previous', d: 'the previous step where the condition holds' },
  'debug:breaks:findnext': { t: 'Find next', d: 'the next step where the condition holds' },
  'debug:breaks:removecond': { t: 'Remove condition', d: 'remove the condition' },
  'debug:report:copy': { t: 'Copy as Markdown', d: 'copy the report' },
  'debug:report:link': { t: 'Copy the link', d: 'copy the link that reopens the page exactly here' },
  'debug:report:json': { t: 'Download as data', d: 'the report and every verdict as a JSON file' },
  'debug:start:design': { t: 'Debug my design', d: 'open the design you last left on the Design page' },
  'debug:start:file': { t: 'Open a file', d: 'a Studio page, a saved design, or a machine and its program together (the person\'s to choose)' },
  'debug:start:search': { t: 'Search programs', d: 'find a program of the website by its title or path' },
  'debug:start:program': { t: 'A program', d: 'open this program in the page, view-only, with the rule set it was judged by' },
  'debug:start:code': { t: 'A Goal 3 code', d: 'show the Goal 3 programs of this code, architecture by architecture' },
  'debug:step:check': { t: 'Check all', d: 'check the program by its rule set and your rules (as Check all in Rules)' },
  'debug:rules:checkmine': { t: 'Check your rules alone', d: 'judge the program by Your rules only, each with its own verdict' },
  'debug:rules:load': { t: 'Load rules', d: 'read rules from a .rules or .txt file on your computer: a rule set (it says ruleset "...") becomes the set to check, anything else goes into Your rules' },
  'debug:rules:save': { t: 'Save your rules', d: 'download Your rules as a .rules file' },
  'debug:rules:clear': { t: 'Clear your rules', d: 'empty Your rules' },
  'debug:rules:verdicts': { t: 'Show verdicts', d: 'show only the rules that fail, hold or do not apply, or all of them' },
  'debug:rules:filter': { t: 'Filter verdicts', d: 'show only the rules whose id, title or formula has these words' },
  'debug:rules:first': { t: 'First failure', d: 'go to the first step where this rule fails and point at the place' },
  'debug:rules:pick': { t: 'Tick a rule', d: 'tick this rule to add it to Your rules with the others ticked' },
  'debug:rules:addpicked': { t: 'Add the ticked rules', d: 'add every ticked rule to Your rules, ready to check together' },
  'debug:rules:unpick': { t: 'Untick all', d: 'untick every ticked rule' },
  'debug:learn:start': { t: 'A lesson', d: 'start this lesson: it opens its Goal 3 program and walks through writing, loading and testing rules' },
  'debug:learn:all': { t: 'Leave the lesson', d: 'leave the lesson; every lesson is in the Tutorial tab' },
  'debug:learn:min': { t: 'Fold the step', d: 'fold the step of the lesson away to a line, or show it again' },
  'debug:learn:do': { t: 'Do it for me', d: 'do what this step of the lesson asks: open the program or its broken copy, write the rule, check, go to the failure' },
  'debug:learn:point': { t: 'Show me where', d: 'flash the part of the page this step is about' },
  'debug:learn:back': { t: 'Back', d: 'the previous step of the lesson' },
  'debug:learn:next': { t: 'Next', d: 'the next step of the lesson (it moves on by itself once the step is done)' },
  'debug:learn:page': { t: 'Open the tutorial', d: 'the tutorial on the Debug page, in a new tab' }
});

// ------------------------------------------------------------------ wiring

function syncToggles() {
  [['dIsolate', S.isolate], ['dTrails', S.trails], ['dCrosses', S.crosses]].forEach(function (p) {
    var b = $(p[0]); if (!b) return;
    b.className = 'q-tgl' + (p[1] ? ' q-on' : ''); b.setAttribute('aria-pressed', String(!!p[1]));
  });
}
// the toolbar, the tabs and the timeline: the same on both hosts
function wireTools() {
  $('dFirst').onclick = function () { goto(0); };
  $('dBack').onclick = function () { stepBy(-1); };
  $('dFwd').onclick = function () { stepBy(1); };
  $('dLast').onclick = function () { goto(S.n - 1); };
  $('dStep').onchange = function () { goto((+this.value || 1) - 1); };
  $('dPrevFail').onclick = function () { nextFailure(true); };
  $('dNextFail').onclick = function () { nextFailure(false); };
  $('dCrosses').onclick = function () { S.crosses = !S.crosses; syncToggles(); paint(); };
  Array.prototype.forEach.call(document.querySelectorAll('#dTabs [role=tab]'), function (b) {
    b.onclick = function () { showTab(b.getAttribute('data-tab')); };
  });
}
// the debugger's keys.  On the Debug page every key below; in a Studio page the plain arrows,
// Home and End stay the Studio's own (it steps, and the panel follows), and the debugger takes
// only the keys the Studio does not have -- caught before the Studio, which would otherwise read
// Shift+Right as one more step too.
function onKey(e) {
  var t = e.target, tag = t && t.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
  if (!S.B || !S.active) return;
  // the Studio is presenting and the panel is put away: every key is the Present mode's
  if (HOST === 'inpage' && document.body.getAttribute('data-present') === '1' &&
      document.body.getAttribute('data-present-debug') !== '1') return;
  var k = e.key, mod = e.shiftKey || e.altKey, done = true;
  if (k === 'ArrowRight' && e.shiftKey) nextFailure(false);
  else if (k === 'ArrowLeft' && e.shiftKey) nextFailure(true);
  else if (k === 'ArrowRight' && e.altKey) nextEvent(false);
  else if (k === 'ArrowLeft' && e.altKey) nextEvent(true);
  else if (k === 'F8') continueRun(e.shiftKey);
  else if (HOST === 'inpage') done = false;
  else if (k === 'ArrowRight') stepBy(1);
  else if (k === 'ArrowLeft') stepBy(-1);
  else if (k === 'Home') goto(0);
  else if (k === 'End') goto(S.n - 1);
  else done = false;
  if (done) { e.preventDefault(); if (HOST === 'inpage' && (mod || k === 'F8')) e.stopImmediatePropagation(); }
}
function wirePage() {
  $('dOpen').onclick = function () { showStart(true); };
  if ($('dLearn')) $('dLearn').onclick = function () {
    if (S.B) showTab('learn'); else { showStart(true); var t = document.querySelector('.q-tutcard'); if (t && t.scrollIntoView) t.scrollIntoView({ block: 'start' }); }
  };
  document.addEventListener('keydown', onKey);
  // the divider: the panel's width, remembered
  var split = $('dSplit'), side = $('dbgSide');
  try { var w0 = +localStorage.getItem('qccd.debug.side'); if (w0 > 240) side.style.width = w0 + 'px'; } catch (e) { /* default */ }
  split.onpointerdown = function (e) {
    split.setPointerCapture(e.pointerId);
    var x0 = e.clientX, wd = side.getBoundingClientRect().width;
    document.body.classList.add('dragging');
    split.onpointermove = function (m) { side.style.width = Math.max(260, Math.min(window.innerWidth * 0.7, wd - (m.clientX - x0))) + 'px'; drawTimeline(); };
    split.onpointerup = function () {
      split.onpointermove = null; document.body.classList.remove('dragging');
      try { localStorage.setItem('qccd.debug.side', String(Math.round(side.getBoundingClientRect().width))); } catch (e2) { /* fine */ }
    };
  };
  window.addEventListener('resize', function () { drawTimeline(); });
}

// ------------------------------------------------------------------ in a Studio page

// the Studio has its program once it has booted (or said why it cannot)
function studioReady() {
  return new Promise(function (resolve, reject) {
    var t0 = Date.now();
    (function poll() {
      var E = window.EDITOR, ok = false;
      try { ok = !!(E && ((E.ready && E.ready()) || (E.why && E.why()))); } catch (e) { ok = false; }
      if (ok) { resolve(); return; }
      if (Date.now() - t0 > 20000) { reject(new Error('the Studio on this page did not finish loading')); return; }
      setTimeout(poll, 100);
    })();
  });
}
// the panel open or shut: the Studio gives up the panel's width and lays itself out again
function setLayout(on) {
  // the element rail folds while the panel is open (the picture needs the width more than the
  // parts do; its grip opens it again) and comes back as it was
  var rail = $('rail');
  if (rail && typeof window.foldPanel === 'function') {
    try {
      if (on) { S.railWas = rail.getAttribute('data-collapsed') === '1'; if (!S.railWas) window.foldPanel(rail, true); }
      else if (S.railWas === false) window.foldPanel(rail, false);
    } catch (e) { /* the rail stays as it is */ }
  }
  if (on) document.body.setAttribute('data-qdbg', '1'); else document.body.removeAttribute('data-qdbg');
  try { if (typeof window.relayout === 'function') window.relayout(); } catch (e) { /* lays out itself */ }
  var btn = $('qdbgBtn');
  if (btn) { btn.className = 'tgl' + (on ? ' on' : ''); btn.setAttribute('aria-pressed', String(!!on)); }
}
function enter(state) {
  if (S.active && $('dbg')) return Promise.resolve(API.status());
  return studioReady().then(function () {
    if (!$('dbg')) {
      var a = document.createElement('aside');
      a.id = 'dbg'; a.className = 'inpage'; a.setAttribute('aria-label', 'Debug');
      a.innerHTML = INPAGE_HTML;
      document.body.appendChild(a);
      wireTools();
      $('dClose').onclick = function () { exit(); };
    }
    S.active = true;
    setLayout(true);
    attach(window);
    S.src = sitePath(); S.kind = 'page'; S.title = document.title;
    $('dSrc').textContent = S.title;
    var st = state || hashState() || {};
    // the program's own rule set, where its page names one, as the Debug page starts from it: a
    // design page's Check judges by the rules its verdict was given by.  A set the reader chose
    // here before, or a check already made, is kept
    if (S.pageSet && S.rules.set === 'standard' && !S.rules.result) S.rules.set = S.pageSet;
    if (st.rules) S.rules.set = st.rules;
    if (st.assertions) S.rules.assertions = st.assertions;
    syncToggles();
    showTab(st.tab || S.tab);
    if (st.watch && st.watch.length) addWatch(st.watch);
    // where the reader already is: the Studio's own step, unless a link names another
    goto(st.step ? st.step - 1 : (typeof S.B.frame === 'number' ? S.B.frame : 0));
    say(S.n ? 'debugging this program: \u25C0 \u25B6 step it, Rules checks it, \u00d7 closes the panel'
            : 'this program has no steps yet: write one in the Write pane');
    if (st.check) runCheck({}).catch(function () { /* said */ });
    return API.status();
  });
}
function exit() {
  if (!S.active) return { open: false };
  S.active = false; S.picking = false;
  var p = $('dbg'); if (p) p.remove();
  setLayout(false);
  paint();
  writeUrl();
  return { open: false };
}

function boot() {
  if (HOST === 'inpage') {
    window.QCCD_DEBUG_INPAGE = { enter: enter, exit: exit,
                                 toggle: function () { return S.active ? Promise.resolve(exit()) : enter(); },
                                 get active() { return S.active; } };
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', function () { if (S.active) drawTimeline(); });
    return;
  }
  $('dTools').innerHTML = TOOLS_HTML;
  // the runtime error at the head of the panels, as in a Studio page's panel: never over the Studio
  $('dbgSide').innerHTML = '<div id="dErr" role="alert" hidden></div>' + SIDE_HTML;
  $('dTime').innerHTML = TIME_HTML;
  wireTools();
  wirePage();
  syncToggles();
  // the guarded programs arrive after the page: the start, if it is showing, is drawn again with them
  guardedRows().then(function () { if (!S.B && $('dStart').style.display !== 'none' && document.activeElement !== $('sQ')) renderStart(); });
  var q = new URLSearchParams(location.search);
  if (q.get('rules')) S.rules.set = q.get('rules');
  if (q.get('assert')) S.rules.assertions = q.get('assert');
  if (q.get('tab')) S.tab = tabName(q.get('tab'));
  showTab(S.tab);
  var src = q.get('src'), ls = /^(\w+)(?:\.(\d+))?$/.exec(q.get('lesson') || '');
  if (ls && lessonById(ls[1]) && !src) {
    showStart(true);
    startLesson(ls[1], ls[2] ? +ls[2] - 1 : 0).catch(function (e) { say(String(e.message || e)); });
    return;
  }
  if (src) {
    S.pending = { step: +q.get('step') || null, watch: (q.get('watch') || '').split(',').filter(Boolean), check: q.get('check') === '1',
                  rules: q.get('rules') || null };
    if (ls && lessonById(ls[1])) S.lesson = { id: ls[1], at: Math.max(0, (+ls[2] || 1) - 1), met: false };
    open(src).then(function () { if (S.lesson) showTab('learn'); }, function () { showStart(true); });
  } else showStart(true);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
