// Side by side (`/battle/`): two programmes of the site, each on its own machine, on ONE clock.
//
// The page loads two Studio pages as they are, in two frames in the Studio's own view-only mode
// (#embed), and drives both from one transport.  A Studio page paces its own playback by step,
// for readability; here both sides follow the same PHYSICAL clock -- each programme's own time
// per step, as its page prices it under its declared physics -- so the faster one finishes first
// and the reader sees where the other spends its time.
//
// Nothing in the Studio is edited for this, so no page's stamp moves and any page already on the
// site can be put beside any other.  Everything that reaches into a frame is in THE ADAPTER
// below; a page that cannot give a time per step is shown step by step and the page says so.
//
// Every control is declared (data-hint + window.QCCD_HINTS at the end), so a person's agent can
// read and operate the page (docs/agent-interface.md).
(function () {
'use strict';
var CFG = window.QCCD_BATTLE_CONFIG || {};
var ROOT = new URL(CFG.root || '../', location.href);          // the site's root, as this page names it
var HERE = new URL('.', location.href).pathname;                // this page's own folder

// ------------------------------------------------------------------ small things
function $(id) { return document.getElementById(id); }
function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function clamp(a, x, b) { return x < a ? a : x > b ? b : x; }
// a duration in microseconds, as a reader says it
function dur(us) {
  if (!(us >= 0)) return '';
  if (us >= 1e6) return (us / 1e6).toFixed(us >= 1e7 ? 2 : 3) + ' s';
  if (us >= 1e3) return (us / 1e3).toFixed(us >= 1e5 ? 1 : 2) + ' ms';
  return (Math.round(us * 10) / 10) + ' \u00b5s';
}
function times(x) { return (x >= 10 ? x.toFixed(1) : x.toFixed(2)) + '\u00d7'; }

// A page of THIS site, from what a reader or a link gave: a path from the site's root
// ("board/goal3/p/surface3/c2lr5x4.html"), a path from the server's root ("/board/..."), or the
// page's whole address.  Anything else -- another site, a script address -- is refused: the
// frames are driven from here, so only the site's own pages are loaded into them.
function sitePath(raw) {
  raw = String(raw == null ? '' : raw).trim();
  if (!raw) return null;
  var u;
  try { u = new URL(raw, ROOT); } catch (e) { return null; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  if (u.origin !== location.origin) return null;
  var p = u.pathname;
  if (p === HERE || p === HERE + 'index.html') return null;      // not this page inside itself
  return p + u.search;
}

// ------------------------------------------------------------------ THE ADAPTER
//
// All the page knows about a Studio page, in one place: `adapt(win)` gives one object for a
// frame's page, whichever way the page can be driven --
//
//   { ok, declared, steps(), times(n) -> {ends, total} | {wait, why} | {why}, show(step, part),
//     halt(), busy(), types(), title(), truncated(), whole(), presents() }
//
// THE DECLARED WAY, where the page has it: `window.QCCD_PLAYER` (the template's js/present.js) --
// ready(), steps(), times() in microseconds per step, show(step, part) as a second entry of the
// transport funnel, halt(), busy(), types(), title, truncated, whole.  Nothing else of the page
// is read then.
//
// THE BRIDGE, for every page built before that: a Studio page keeps its tables in page-scope
// bindings, which are not properties of its window, so an inline script run in the frame hands
// out the few things needed (as the Debug page's bridge does): how many steps the animation has,
// whether the page cut it short, and `show(step, part)`, which goes through the Studio's own
// `seek` and then draws the step `part` of the way through.  The time per step is the Studio's
// own price (`EDITOR.price()`, declared for agents in editor_api.json).  Every name is
// feature-detected, and a page that lacks one is shown without what it cannot give.
var BRIDGE_SRC = "(function(){try{" +
  "if(typeof P==='undefined'||!P||!P.frames||typeof seek!=='function'||typeof draw!=='function'||typeof frame!=='number'){" +
  "window.__QCCD_SBS={ok:false,why:'it has no animation'};return;}" +
  "window.__QCCD_SBS={ok:true," +
  "steps:function(){return P.frames.length}," +
  "truncated:function(){return !!P.truncated}," +
  "whole:function(){try{var v=D.evaluation.values.T;return typeof v==='number'&&isFinite(v)?v*1000:null}catch(e){return null}}," +
  "types:function(){return P.frames.map(function(f){return String(f&&f.type||'')})}," +
  "busy:function(){return typeof raf!=='undefined'&&!!raf}," +
  "halt:function(){if(typeof raf!=='undefined'&&raf&&typeof stop==='function')stop()}," +
  "show:function(i,ph){if(typeof raf!=='undefined'&&raf&&typeof stop==='function')stop();" +
  "if(frame!==i)seek(i,{glide:true});if(typeof phase==='number'&&phase!==ph){phase=ph;draw();}}" +
  "};}catch(e){window.__QCCD_SBS={ok:false,why:String(e&&e.message||e)}}})();";

function bridge(win) {
  var doc = win.document;
  if (!win.__QCCD_SBS) {
    var s = doc.createElement('script');
    s.textContent = BRIDGE_SRC;
    (doc.head || doc.documentElement).appendChild(s);
  }
  var b = win.__QCCD_SBS || { ok: false, why: 'it did not answer' };
  if (b.ok) {
    b.declared = false;
    b.times = function (n) { return stepTimes(win, n); };
    b.title = function () { return String(doc.title || ''); };
    b.presents = function () { return !!win.PRESENT; };
  }
  return b;
}

// the declared way: the page's own player.  `ready()` is {ready, priced, steps} (and, where the
// page says it, `why` there is no time: anything but "pending" ends the wait)
var NO_TIME = { blocked: 'its page could not price the programme', partial: 'its price does not cover every step',
                untimed: 'its steps carry no time', total: 'its steps do not add up to its total' };
function player(win) {
  var p = win.QCCD_PLAYER;
  if (!p || typeof p.ready !== 'function' || typeof p.steps !== 'function' || typeof p.times !== 'function' ||
      typeof p.show !== 'function') return null;
  return { ok: true, declared: true,
    steps: function () { return p.steps() | 0; },
    truncated: function () { return !!p.truncated; },
    whole: function () { var v = p.whole; return typeof v === 'number' && isFinite(v) ? v : null; },
    types: function () { return typeof p.types === 'function' ? p.types() : []; },
    busy: function () { return typeof p.busy === 'function' && !!p.busy(); },
    halt: function () { if (typeof p.halt === 'function') p.halt(); },
    show: function (i, ph) { p.show(i, ph); },
    title: function () { return String(p.title || ''); },
    presents: function () { return !!win.PRESENT; },
    times: function (n) {
      var r = p.ready() || {};
      if (r.why && r.why !== 'pending') return { why: NO_TIME[r.why] || 'its page gives no time per step (' + r.why + ')' };
      if (!r.ready || !r.priced) return { wait: true, why: 'its page gives no time per step' };
      var ts = p.times();
      if (!ts || ts.length !== n) return { why: 'its price does not cover every step' };
      var ends = new Float64Array(n), t = 0;
      for (var i = 0; i < n; i++) {
        if (typeof ts[i] !== 'number' || !(ts[i] >= 0) || !isFinite(ts[i])) return { why: 'its steps carry no time' };
        t += ts[i]; ends[i] = t;
      }
      return { ends: ends, total: t };
    } };
}
function adapt(win) { return player(win) || bridge(win); }

// The time of every step, in microseconds, or why there is none.  Never guessed: the Studio's
// price must cover exactly the steps the page animates, and add up to the total it shows.
function stepTimes(win, n) {
  var E = win.EDITOR, pr = null;
  if (!E || typeof E.price !== 'function') return { why: 'its page has no price' };
  try { pr = E.price(); } catch (e) { return { why: 'its price failed' }; }
  if (!pr) return { wait: true, why: 'its price is not ready' };
  if (pr.blocked) return { why: 'its page could not price the programme' };
  var pf = pr.perFrame;
  if (!pf || pf.length !== n) return { why: 'its price does not cover every step' };
  var ends = new Float64Array(n), t = 0;
  for (var i = 0; i < n; i++) {
    var us = pf[i] && pf[i][2];
    if (typeof us !== 'number' || !(us >= 0) || !isFinite(us)) return { why: 'its steps carry no time' };
    t += us; ends[i] = t;
  }
  var total = pr.totals && pr.totals.us;
  if (typeof total === 'number' && Math.abs(total - t) > 1e-6 * Math.max(1, total)) return { why: 'its steps do not add up to its total' };
  return { ends: ends, total: t };
}

// What a programme's time goes to, by the step's type (the Studio's own instruction types): the
// strip over each side is drawn in these, on one scale for both sides.
var KINDS = [{ key: 'move', name: 'moving ions', color: '#4338ca' },
             { key: 'swap', name: 'swapping ions in a trap', color: '#b5459a' },
             { key: 'cool', name: 'cooling', color: '#6fb9d6' },
             { key: 'gate', name: 'gates', color: '#0f766e' },
             { key: 'read', name: 'readout and reset', color: '#c2850c' },
             { key: 'other', name: 'other', color: '#9a98a2' }];
var KIND_OF = { simd: 0, swap: 1, cool: 2, gate: 3, measure: 4, reset: 4 };
function kindOf(type) { return Object.prototype.hasOwnProperty.call(KIND_OF, type) ? KIND_OF[type] : KINDS.length - 1; }

// ------------------------------------------------------------------ the two sides
function Side(key) {
  this.key = key;
  this.root = document.querySelector('.sb-side[data-side="' + key + '"]');
  this.q = function (s) { return this.root.querySelector(s); };
  this.path = null; this.given = null; this.name = ''; this.B = null; this.win = null; this.frame = null;
  this.n = 0; this.ends = null; this.total = 0; this.truncated = false; this.whole = null; this.why = ''; this.state = 'empty';
  this.kind = null; this.byKind = null; this.strip = null;
  this.shown = [-1, -1];
}
Side.prototype.label = function () { return this.name || (this.key === 'a' ? 'A' : 'B'); };
Side.prototype.clock = function () { return this.state === 'ready' && !!this.ends; };
Side.prototype.say = function (text) { var m = this.q('.sb-msg'); m.textContent = text || ''; m.hidden = !text; };
Side.prototype.show = function (i, ph) {
  if (this.state !== 'ready') return;
  i = clamp(0, i, this.n - 1);
  if (this.shown[0] === i && this.shown[1] === ph && !this.B.busy()) return;
  try { this.B.show(i, ph); this.shown = [i, ph]; } catch (e) { this.state = 'failed'; this.why = 'its page stopped answering'; this.say(this.label() + ': ' + this.why + '.'); }
};
Side.prototype.load = function (path, name) {
  var me = this, hold = this.q('.sb-frame'), old = hold.querySelector('iframe');
  if (old) hold.removeChild(old);
  this.path = path; this.given = name || ''; this.name = name || ''; this.B = null; this.win = null; this.frame = null; this.n = 0; this.ends = null; this.total = 0;
  this.truncated = false; this.whole = null; this.why = ''; this.shown = [-1, -1]; this.kind = null; this.byKind = null; this.strip = null;
  this.q('.sb-name').textContent = this.name || (path ? path : 'nothing chosen');
  var open = this.q('.sb-open');
  if (!path) { this.state = 'empty'; open.hidden = true; this.say('Choose a page: press Change, or pick a row on a board.'); return; }
  open.hidden = false; open.href = path;
  this.state = 'loading'; this.say('Loading\u2026');
  var f = document.createElement('iframe');
  f.title = 'side ' + this.key.toUpperCase() + ': ' + (this.name || path);
  f.setAttribute('allowfullscreen', '');               // the present mode takes the screen for both frames
  f.addEventListener('load', function () { me.attach(f); });
  // the Studio's own view-only mode: the stage, its transport and, where the frame is wide
  // enough, the Program column; no head, tools, rail or editing
  f.src = path + '#embed';
  hold.appendChild(f);
};
Side.prototype.attach = function (f) {
  var me = this, win, B;
  try { win = f.contentWindow; B = adapt(win); } catch (e) { B = { ok: false, why: 'it could not be read' }; }
  if (!B.ok) {
    this.state = 'failed'; this.why = B.why;
    if (f.parentNode) f.parentNode.removeChild(f);       // what loaded is not a Studio page: it is not left under the message
    this.say('This page cannot be played here: ' + B.why + '. If it is a members\u2019 page, sign in and load it again.');
    return ready();
  }
  this.win = win; this.B = B; this.n = B.steps(); this.truncated = B.truncated();
  this.whole = null;                                   // a page cut short: the whole run's time, when its page says it
  if (this.truncated) { try { this.whole = B.whole(); } catch (e) { this.whole = null; } }
  if (!this.given) { var t = B.title().replace(/\s+-\s+.*$/, ''); this.name = t || this.path; this.q('.sb-name').textContent = this.name; }
  this.frame = f;
  try { if (window.QCCD_PRESENT_HOST && QCCD_PRESENT_HOST.on()) QCCD_PRESENT_HOST.adopt(f); } catch (e) {}   // loaded while presenting
  // a page prices its programme as it starts: ask until it has, for a few seconds
  var tries = 0;
  (function ask() {
    var c = B.times(me.n);
    if (c.wait && ++tries < 40) return setTimeout(ask, 250);
    if (c.ends) {
      me.ends = c.ends; me.total = c.total;
      if (!(me.whole >= me.total)) me.whole = null;     // never a whole shorter than the part that is shown
      // each step's kind and what each kind adds up to
      var ty = []; try { ty = B.types(); } catch (e) { ty = []; }
      me.kind = new Uint8Array(me.n); me.byKind = KINDS.map(function () { return 0; });
      for (var i = 0; i < me.n; i++) { me.kind[i] = kindOf(ty[i]); me.byKind[me.kind[i]] += c.ends[i] - (i ? c.ends[i - 1] : 0); }
    } else me.why = c.why;
    me.state = me.n > 0 ? 'ready' : 'failed';
    if (!me.n) me.why = 'its programme is empty';
    me.say(me.n ? '' : 'This page has no programme to play.');
    ready();
  })();
};

// ------------------------------------------------------------------ the shared transport
var A = null, Bs = null, SIDES = [];
var S = { mode: 'clock', playing: false, t: 0, s: 0, speed: 1, raf: 0, last: 0, wanted: 'clock' };
var RACE_MS = 40000;      // at 1x the longer programme takes this long on screen
var STEP_MS = 700;        // at 1x, one step in step-by-step

function clocks() { return A.clock() && Bs.clock(); }
function tmax() { return Math.max(A.clock() ? A.total : 0, Bs.clock() ? Bs.total : 0); }
function nmax() { return Math.max(A.state === 'ready' ? A.n : 0, Bs.state === 'ready' ? Bs.n : 0); }
function any() { return A.state === 'ready' || Bs.state === 'ready'; }
function atEnd() { return S.mode === 'clock' ? S.t >= tmax() : S.s >= nmax(); }

// the step a side is in at clock time t, and how far through it
function locate(side, t) {
  var e = side.ends, n = side.n;
  if (t >= side.total) return [n - 1, 1, true];
  var lo = 0, hi = n - 1;
  while (lo < hi) { var m = (lo + hi) >> 1; if (e[m] > t) hi = m; else lo = m + 1; }
  var t0 = lo ? e[lo - 1] : 0, d = e[lo] - t0;
  return [lo, d > 0 ? (t - t0) / d : 1, false];
}
// the time on a side's own clock once `k` of its steps are done
function elapsed(side, k) { return k <= 0 ? 0 : side.ends[Math.min(k, side.n) - 1]; }

// A side's strip: its whole run left to right, coloured by what each step is, on the scale of the
// longer programme -- so the shorter programme's strip is the shorter strip.  Drawn once into a
// canvas of its own; `drawStrip` copies it and greys what has not been played yet.
function buildStrip(sd, W, H, T, N) {
  var c = document.createElement('canvas'); c.width = W; c.height = H;
  var g = c.getContext('2d');
  if (sd.clock() && T > 0) {
    for (var i = 0; i < sd.n; i++) {
      var t0 = i ? sd.ends[i - 1] : 0, x0 = W * t0 / T, x1 = W * sd.ends[i] / T;
      if (x1 > x0) { g.fillStyle = KINDS[sd.kind[i]].color; g.fillRect(x0, 0, x1 - x0, H); }
    }
  } else if (N > 0) { g.fillStyle = '#b9b7c0'; g.fillRect(0, 0, W * sd.n / N, H); }
  return c;
}
function drawStrip(sd, frac) {
  var cv = sd.q('.sb-strip'), box = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  var W = Math.max(1, Math.round(box.width * dpr)), H = Math.max(1, Math.round(box.height * dpr)), T = tmax(), N = nmax();
  var key = [W, H, T, N, sd.n, sd.total].join(',');
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  if (!sd.strip || sd.strip.key !== key) sd.strip = { key: key, img: buildStrip(sd, W, H, T, N) };
  var g = cv.getContext('2d'), end = sd.clock() && T > 0 ? W * sd.total / T : (N ? W * sd.n / N : 0), x = end * clamp(0, frac, 1);
  g.clearRect(0, 0, W, H); g.drawImage(sd.strip.img, 0, 0);
  g.fillStyle = 'rgba(255,255,255,.62)'; g.fillRect(x, 0, Math.max(0, end - x), H);       // not played yet
  g.fillStyle = '#15141a'; g.fillRect(Math.min(W - 2 * dpr, Math.max(0, x - dpr)), 0, 2 * dpr, H);   // now
}
// what a side's time goes to, in words beside the colours (the numbers are not in the colours alone)
function kindsLine(sd) {
  var p = sd.q('.sb-kinds'); p.textContent = '';
  if (!sd.clock()) return;
  KINDS.forEach(function (k, j) {
    if (!(sd.byKind[j] > 0)) return;
    var s = el('span', 'sb-kind'), sw = el('i'); sw.style.background = k.color; s.appendChild(sw);
    s.appendChild(document.createTextNode(k.name + ' ' + dur(sd.byKind[j]))); p.appendChild(s);
  });
}

// ------------------------------------------------------------------ the VS between the two
//
// A picture of what the page says in words, never the only place it is said: the result line
// carries the result, and `QCCD_BATTLE.state().versus` carries it as data.
//
// a page cut short shows the first part of its programme: its time is the whole run's when its page says it
function full(sd) { return sd.truncated ? sd.whole : sd.total; }
// which whole run is the shorter, or null while there is nothing to compare (a side missing or
// without a clock, or cut short with no time for its whole run)
function verdict() {
  if (!A || !clocks()) return null;
  var fa = full(A), fb = full(Bs);
  if (fa == null || fb == null) return null;
  if (fa === fb) return { draw: true, winner: 'draw', ratio: 1 };
  var fast = fa < fb ? A : Bs, slow = fast === A ? Bs : A;
  return { draw: false, winner: fast.key, fast: fast, slow: slow, ratio: full(fast) > 0 ? full(slow) / full(fast) : null };
}
var VS = { shown: '', lean: 0, label: '', said: null, timer: 0 };
function versus() {
  var box = $('sbVs'); if (!box) return;
  var v = verdict(), shown = '', lean = 0, T = tmax(), words = '';
  // only on the shared clock: step by step it stays still
  if (v && S.mode === 'clock' && T > 0) {
    if (v.draw) { if (S.t >= T) shown = 'draw'; }
    else if (S.t >= Math.min(full(v.fast), T)) shown = v.fast.key;        // the moment the faster one is done
    else {
      // how much further through its own run one side is than the other: below 0 for A, above for B
      var fr = function (sd) { return full(sd) > 0 ? Math.min(1, S.t / full(sd)) : 1; }, d = fr(Bs) - fr(A);
      lean = (d < 0 ? -1 : 1) * Math.min(1, 1.2 * Math.sqrt(Math.abs(d)));
    }
  }
  if (shown === 'draw') words = 'A draw: the same time';
  else if (shown) words = v.fast.label() + ' finishes ' + (v.ratio ? times(v.ratio) + ' sooner' : 'first');
  var label = (A ? A.label() : 'A') + ' versus ' + (Bs ? Bs.label() : 'B') + (words ? '. ' + words : '');
  if (Math.abs(lean - VS.lean) > 0.004 || (lean === 0 && VS.lean !== 0)) { VS.lean = lean; box.style.setProperty('--vs-lean', lean.toFixed(3)); }
  if (shown !== VS.shown) { VS.shown = shown; box.setAttribute('data-shown', shown); }
  if (label !== VS.label) { VS.label = label; box.querySelector('svg').setAttribute('aria-label', label); }
  var key = shown + '|' + words;
  if (key !== VS.said) {
    VS.said = key;
    var say = box.querySelector('.sb-vs-say'); say.textContent = '';
    if (shown === 'draw') { say.appendChild(el('b', '', 'draw')); say.appendChild(el('span', 'sb-vs-long', 'the same time')); }
    else if (shown) {
      var w = el('span', 'sb-vs-win'); w.setAttribute('data-side', shown);
      w.appendChild(el('i', 'sb-vs-arrow')); w.appendChild(el('span', 'sb-tag', shown.toUpperCase())); say.appendChild(w);
      say.appendChild(el('span', 'sb-vs-long', v.fast.label() + ' finishes'));
      if (v.ratio) { say.appendChild(el('b', '', times(v.ratio))); say.appendChild(el('span', '', 'sooner')); }
      else say.appendChild(el('span', '', 'first'));
    }
  }
}
// the clock starts from zero: the swords meet once (the style sheet leaves this out for a reader
// who asked for no motion)
function clash() {
  var box = $('sbVs'); if (!box) return;
  box.removeAttribute('data-clash'); void box.offsetWidth; box.setAttribute('data-clash', '1');
  clearTimeout(VS.timer); VS.timer = setTimeout(function () { box.removeAttribute('data-clash'); }, 760);
}

function paint() {
  var T = tmax(), N = nmax();
  SIDES.forEach(function (sd) {
    var at = sd.q('.sb-at');
    if (sd.state !== 'ready') { at.textContent = ''; sd.root.removeAttribute('data-done'); var cv = sd.q('.sb-strip'); cv.getContext('2d').clearRect(0, 0, cv.width, cv.height); return; }
    var i, ph, done, now;
    if (S.mode === 'clock' && sd.clock()) {
      var L = locate(sd, S.t); i = L[0]; ph = L[1]; done = L[2]; now = Math.min(S.t, sd.total);
    } else {
      var k = Math.floor(S.s + 1e-9); done = k >= sd.n;
      i = Math.min(k, sd.n - 1); ph = done ? 1 : S.s - k;
      now = sd.clock() ? elapsed(sd, k) + (done ? 0 : ph * (sd.ends[i] - (i ? sd.ends[i - 1] : 0))) : null;
    }
    sd.show(i, ph);
    var words = 'step ' + (i + 1).toLocaleString() + ' of ' + sd.n.toLocaleString();
    if (now != null) words += ' \u00b7 ' + dur(now) + ' of ' + dur(sd.total);
    if (done) words += !sd.clock() ? ' \u00b7 at its last step' : sd.truncated ? ' \u00b7 the animation ends here' : ' \u00b7 finished';
    if (at.textContent !== words) { at.textContent = words; at.title = words; }
    if (done && !(sd.clock() && sd.truncated)) sd.root.setAttribute('data-done', '1'); else sd.root.removeAttribute('data-done');
    drawStrip(sd, sd.clock() ? (sd.total > 0 ? now / sd.total : 1) : (sd.n ? Math.min(S.s, sd.n) / sd.n : 0));
  });
  var sl = $('sbClock'), nowEl = $('sbNow');
  if (S.mode === 'clock') { sl.max = 10000; sl.value = T > 0 ? Math.round(10000 * S.t / T) : 0; nowEl.textContent = T > 0 ? dur(S.t) + ' / ' + dur(T) : ''; }
  else { sl.max = Math.max(1, N); sl.value = Math.floor(S.s + 1e-9); nowEl.textContent = N ? Math.min(N, Math.floor(S.s + 1e-9)).toLocaleString() + ' / ' + N.toLocaleString() + ' steps' : ''; }
  $('sbPlay').textContent = S.playing ? 'Pause' : (any() && atEnd() ? 'Play again' : 'Play');
  $('sbPlay').setAttribute('aria-pressed', S.playing ? 'true' : 'false');
  versus();
}

function tick(now) {
  if (!S.playing) return;
  var dt = Math.min(now - S.last, 100); S.last = now;        // a tab left in the background does not jump ahead
  if (S.mode === 'clock') S.t = Math.min(tmax(), S.t + dt * S.speed * tmax() / RACE_MS);
  else S.s = Math.min(nmax(), S.s + dt * S.speed / STEP_MS);
  paint();
  if (atEnd()) return pause();
  S.raf = requestAnimationFrame(tick);
}
function play() {
  if (!any() || S.playing) return;
  if (atEnd()) { S.t = 0; S.s = 0; }
  SIDES.forEach(function (sd) { try { if (sd.B) sd.B.halt(); } catch (e) {} });
  if (S.mode === 'clock' && clocks() && S.t === 0) clash();
  S.playing = true; S.last = performance.now(); paint();
  S.raf = requestAnimationFrame(tick);
}
function pause() {
  S.playing = false; if (S.raf) cancelAnimationFrame(S.raf); S.raf = 0;
  if (S.mode === 'step') S.s = Math.min(nmax(), Math.round(S.s));     // rest on a whole step
  paint();
}
function restart() { var was = S.playing; pause(); S.t = 0; S.s = 0; paint(); if (was) play(); }
// one event on: in step-by-step the next step of both; on the clock, the next moment either
// programme finishes a step
function nudge(dir) {
  pause();
  if (S.mode === 'step') { S.s = clamp(0, Math.floor(S.s + 1e-9) + dir, nmax()); return paint(); }
  var best = dir > 0 ? Infinity : 0, T = tmax(), eps = 1e-9 * Math.max(1, T);
  SIDES.forEach(function (sd) {
    if (!sd.clock()) return;
    var e = sd.ends, lo = 0, hi = sd.n;                       // first end beyond t
    while (lo < hi) { var m = (lo + hi) >> 1; if (e[m] > S.t + eps) hi = m; else lo = m + 1; }
    if (dir > 0) { if (lo < sd.n) best = Math.min(best, e[lo]); }
    else { var j = lo - 1; while (j >= 0 && e[j] >= S.t - eps) j--; if (j >= 0) best = Math.max(best, e[j]); }
  });
  S.t = dir > 0 ? (best === Infinity ? T : best) : best;
  paint();
}

function setMode(mode, quiet) {
  if (mode === 'clock' && !clocks()) mode = 'step';
  if (mode !== S.mode) {
    pause();
    // keep the place: the clock time the steps done amount to, or the steps done by that time
    if (mode === 'step') S.s = S.t >= tmax() && tmax() > 0 ? nmax() : Math.max.apply(null, SIDES.map(function (sd) { return sd.clock() ? locate(sd, S.t)[0] : 0; }));
    else S.t = Math.max.apply(null, SIDES.map(function (sd) { return sd.clock() ? elapsed(sd, Math.floor(S.s)) : 0; }));
    S.mode = mode;
  }
  if (!quiet) S.wanted = mode;
  var bs = document.querySelectorAll('#sbMode button');
  for (var i = 0; i < bs.length; i++) {
    var on = bs[i].getAttribute('data-mode') === S.mode;
    bs[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    bs[i].disabled = bs[i].getAttribute('data-mode') === 'clock' && !clocks();
  }
  $('sbPrev').textContent = '\u25c0 ' + (S.mode === 'clock' ? 'Event' : 'Step');
  $('sbNext').textContent = (S.mode === 'clock' ? 'Event' : 'Step') + ' \u25b6';
  paint();
}

// what the two totals say, in one line; or why there is no shared clock
function result() {
  var r = $('sbResult'); r.textContent = ''; r.removeAttribute('data-warn');
  function part(sd) {
    r.appendChild(el('b', 'sb-' + sd.key, sd.label()));
    r.appendChild(document.createTextNode(' ' + (!sd.truncated ? dur(sd.total) : sd.whole != null ? dur(sd.whole) + ' (the first ' + dur(sd.total) + ' is animated)' : 'at least ' + dur(sd.total))));
  }
  if (A.state === 'empty' && Bs.state === 'empty') return;
  if (A.state === 'loading' || Bs.state === 'loading') { r.textContent = 'Loading\u2026'; return; }
  if (clocks()) {
    part(A); r.appendChild(document.createTextNode(' \u00b7 ')); part(Bs);
    var cut = A.truncated || Bs.truncated, fa = full(A), fb = full(Bs), tail = el('span', 'sb-verdict');
    var fast = fa <= fb ? A : Bs, slow = fast === A ? Bs : A;
    if (fa == null || fb == null) tail.textContent = ' \u00b7 a page here animates only the first part of its programme, so the totals are not the whole run';
    else if (fa === fb) tail.textContent = ' \u00b7 the same time';
    else if (full(fast) > 0) {
      tail.appendChild(document.createTextNode(' \u00b7 ')); tail.appendChild(el('b', 'sb-' + fast.key, fast.label()));
      // where the difference is: the kind of step the slower programme spends the most more time on
      // (only when both whole runs are on the page: a part's kinds are not the run's)
      var top = -1, gap = 0;
      if (!cut) KINDS.forEach(function (k, j) { var d = slow.byKind[j] - fast.byKind[j]; if (d > gap) { gap = d; top = j; } });
      tail.appendChild(document.createTextNode(' finishes ' + times(full(slow) / full(fast)) + ' sooner' +
        (top >= 0 ? '; the other spends ' + dur(gap) + ' more on ' + KINDS[top].name : '')));
    }
    r.appendChild(tail);
    return;
  }
  var lack = SIDES.filter(function (sd) { return sd.state === 'ready' && !sd.clock(); });
  r.setAttribute('data-warn', '1');
  if (lack.length) r.textContent = 'No shared clock: ' + lack.map(function (sd) { return sd.label() + ' gives no time per step (' + sd.why + ')'; }).join('; ') + '. The two are shown step by step, and no time is compared.';
  else if (any()) r.textContent = 'One side is not loaded, so there is nothing to compare yet.';
  else r.textContent = 'Neither page could be played.';
}

function ready() {
  if (A.state === 'loading' || Bs.state === 'loading') { result(); return; }
  pause();
  setMode(clocks() ? S.wanted : 'step', true);
  S.t = 0; S.s = 0;                                  // a new pair starts at the start, in either mode
  result(); SIDES.forEach(kindsLine);
  document.body.setAttribute('data-sbs', any() ? 'open' : 'start');
  var ctl = document.querySelectorAll('#sbsBar button, #sbsBar input, #sbsBar select');
  for (var i = 0; i < ctl.length; i++) if (!ctl[i].hasAttribute('data-always')) ctl[i].disabled = !any() || (ctl[i].getAttribute('data-mode') === 'clock' && !clocks());
  presentSync();
}

// ------------------------------------------------------------------ which pages, and the address
function address() {
  var q = new URLSearchParams();
  if (A.path) { q.set('a', A.path); if (A.given) q.set('an', A.given); }
  if (Bs.path) { q.set('b', Bs.path); if (Bs.given) q.set('bn', Bs.given); }
  if (document.body.getAttribute('data-view') === 'rows') q.set('view', 'programs');
  var s = q.toString();
  try { history.replaceState(null, '', location.pathname + (s ? '?' + s : '')); } catch (e) {}
}
function choose(side, raw, name) {
  var p = sitePath(raw), form = side.q('.sb-form'), note = side.q('.sb-note');
  if (raw && !p) { note.textContent = 'That is not a page of this site. Give its path, as in board/goal3/p/surface3/c2lr5x4.html.'; note.hidden = false; return false; }
  note.hidden = true; form.hidden = true;
  pause(); side.load(p, name); address(); ready();
  document.body.setAttribute('data-sbs', 'open');
  return true;
}
function swap() {
  var a = [A.path, A.given], b = [Bs.path, Bs.given];
  pause(); A.load(b[0], b[1]); Bs.load(a[0], a[1]); address(); ready();
}
// ------------------------------------------------------------------ the present mode
//
// The whole screen for the two machines, the clock and the VS.  The mode is the Studio's own
// (js/present_host.js, the host's half: it puts each frame's page in its Present mode and reads
// the keys through the frames' own table); this page gives it the frames and its ONE transport.
// Offered only where the build has that file and a page here was built with the mode.
function presentable() {
  return !!window.QCCD_PRESENT_HOST && SIDES.some(function (sd) { try { return sd.state === 'ready' && sd.B.presents(); } catch (e) { return false; } });
}
function presentSync() {
  var b = $('sbPresent'); if (!b) return;
  var on = !!window.QCCD_PRESENT_HOST && QCCD_PRESENT_HOST.on();
  b.hidden = !presentable() && !on;
  b.textContent = on ? 'Leave' : 'Present'; b.setAttribute('aria-pressed', on ? 'true' : 'false');
  if (A) paint();                                       // the frames changed size: the strips are drawn again
}
function speedStep(d) {
  var s = $('sbSpeed'), i = clamp(0, s.selectedIndex + d, s.options.length - 1);
  if (i !== s.selectedIndex) { s.selectedIndex = i; S.speed = parseFloat(s.value) || 1; }
  return S.speed;
}
function present(on) {
  var H = window.QCCD_PRESENT_HOST; if (!H) return false;
  if (on === undefined) on = !H.on();
  if (!on) { H.leave(); return false; }
  if (H.on() || !presentable()) return H.on();
  // presented, the two are next to each other: the stacked view comes back on leaving
  var view = document.body.getAttribute('data-view');
  if (view === 'rows') setView('cols');
  H.enter({ root: $('sbs'), program: 'off',
            frames: SIDES.map(function (sd) { return sd.frame; }).filter(function (f) { return f && f.parentNode; }),
            verbs: { 'toggle-play': function () { S.playing ? pause() : play(); return S.playing; },
                     'seek-next': function () { nudge(1); }, 'seek-prev': function () { nudge(-1); },
                     'seek-first': function () { pause(); S.t = 0; S.s = 0; paint(); },
                     'seek-last': function () { pause(); S.t = tmax(); S.s = nmax(); paint(); },
                     'faster': function () { return speedStep(1); }, 'slower': function () { return speedStep(-1); } },
            onEnter: presentSync, onLeave: function () { if (view === 'rows') setView('rows'); presentSync(); } });
  return H.on();
}

function setView(v) {
  document.body.setAttribute('data-view', v === 'rows' ? 'rows' : 'cols');
  var bs = document.querySelectorAll('#sbView button');
  for (var i = 0; i < bs.length; i++) bs[i].setAttribute('aria-pressed', bs[i].getAttribute('data-view') === document.body.getAttribute('data-view') ? 'true' : 'false');
  address(); if (A) paint();
}

// ------------------------------------------------------------------ wiring
function boot() {
  A = new Side('a'); Bs = new Side('b'); SIDES = [A, Bs];
  $('sbPlay').onclick = function () { S.playing ? pause() : play(); };
  $('sbRestart').onclick = restart;
  $('sbPrev').onclick = function () { nudge(-1); };
  $('sbNext').onclick = function () { nudge(1); };
  $('sbSwap').onclick = swap;
  if ($('sbPresent')) $('sbPresent').onclick = function () { present(); };
  $('sbClock').oninput = function () {
    var v = +this.value;                       // read before pausing: `pause` paints, and paint writes the slider
    pause();
    if (S.mode === 'clock') S.t = tmax() * v / 10000; else S.s = v;
    paint();
  };
  $('sbSpeed').onchange = function () { S.speed = parseFloat(this.value) || 1; };
  $('sbMode').onclick = function (ev) { var b = ev.target.closest('button'); if (b && !b.disabled) setMode(b.getAttribute('data-mode')); };
  $('sbView').onclick = function (ev) { var b = ev.target.closest('button'); if (b) setView(b.getAttribute('data-view')); };
  SIDES.forEach(function (sd) {
    var form = sd.q('.sb-form'), field = sd.q('.sb-path');
    sd.q('.sb-change').onclick = function () { form.hidden = !form.hidden; if (!form.hidden) { field.value = sd.path || ''; field.focus(); field.select(); } };
    form.onsubmit = function (ev) { ev.preventDefault(); choose(sd, field.value, ''); };
  });
  var start = $('sbStartForm');
  if (start) start.onsubmit = function (ev) {
    ev.preventDefault();
    var a = $('sbStartA').value, b = $('sbStartB').value, note = $('sbStartNote');
    if (!sitePath(a) || !sitePath(b)) { note.textContent = 'Give two pages of this site, each by its path, as in board/goal3/p/surface3/c2lr5x4.html.'; note.hidden = false; return; }
    note.hidden = true; choose(A, a, ''); choose(Bs, b, '');
  };
  // Space plays and pauses, the arrows go one event on or back, Home starts over -- unless a
  // field or a button has the keys
  document.addEventListener('keydown', function (ev) {
    var t = ev.target, tag = t && t.tagName;
    if (ev.ctrlKey || ev.metaKey || ev.altKey || tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'BUTTON' || tag === 'A' || tag === 'SUMMARY') return;
    if (!any()) return;
    if (ev.key === ' ') { ev.preventDefault(); S.playing ? pause() : play(); }
    else if (ev.key === 'ArrowRight') { ev.preventDefault(); nudge(1); }
    else if (ev.key === 'ArrowLeft') { ev.preventDefault(); nudge(-1); }
    else if (ev.key === 'Home') { ev.preventDefault(); restart(); }
  });
  window.addEventListener('resize', function () { if (A) paint(); });
  var q = new URLSearchParams(location.search);
  setView(q.get('view') === 'programs' ? 'rows' : 'cols');
  var a = sitePath(q.get('a')), b = sitePath(q.get('b'));
  document.body.setAttribute('data-sbs', a || b ? 'open' : 'start');
  A.load(a, a ? q.get('an') || '' : ''); Bs.load(b, b ? q.get('bn') || '' : '');
  ready();
  if ((q.get('a') && !a) || (q.get('b') && !b)) { $('sbResult').setAttribute('data-warn', '1'); $('sbResult').textContent = 'A page in this link is not a page of this site, so it was not loaded.'; }
}

window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, __HINTS__);
// for the tests and a curious reader: the page's state, read-only
window.QCCD_BATTLE = { state: function () {
  var v = verdict();
  return { mode: S.mode, playing: S.playing, t: S.t, s: S.s, tmax: tmax(), nmax: nmax(),
           present: { offered: presentable(), on: !!window.QCCD_PRESENT_HOST && QCCD_PRESENT_HOST.on() },
           // the VS: who finishes first over the whole runs (`winner`, `ratio`), and what the emblem shows now
           versus: { winner: v ? v.winner : null, ratio: v ? v.ratio : null, shown: VS.shown, lean: VS.lean, text: VS.label },
           sides: SIDES.map(function (sd) { return { key: sd.key, path: sd.path, name: sd.name, state: sd.state, steps: sd.n, total: sd.total,
                                                     clock: sd.clock(), declared: !!(sd.B && sd.B.declared), why: sd.why, truncated: sd.truncated, whole: sd.whole, shown: sd.shown.slice(),
                                                     byKind: sd.byKind ? KINDS.map(function (k, j) { return [k.name, sd.byKind[j]]; }) : null }; }) }; },
  sitePath: sitePath, present: present };
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
