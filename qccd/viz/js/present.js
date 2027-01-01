// THE PRESENT MODE: the machine alone on the whole screen, for a talk.
//
// WHAT IT IS.  Everything on the page but the machine is put away, nothing can be edited, and
// the view is driven as a viewer is: the keys move it, the mouse turns it, the wheel zooms.
// The program is still there for whoever wants it -- nothing, the instruction being executed,
// or the whole Program column beside the machine -- and a bar with the transport comes with
// the pointer and goes after it.  Leaving puts the page back as it was: its view, its panels,
// its speed, whether it could be edited.
//
// ONE MODE, BOTH STAGES.  The flat stage and the 3-D stage answer the same three verbs:
//   move   across the machine          flat: `VIEW.panBy`      3-D: `STAGE3D.move`
//   turn   about the middle of the view flat: `VIEW.turnBy`     3-D: `STAGE3D.orbit`
//   zoom                                flat: `VIEW.zoomAt`     3-D: `STAGE3D.dolly`
// This file computes no position: it calls the stage that is on.
//
// ONE TABLE.  `KEYS` is the only reading of a key while presenting -- the page's one
// `keydown` listener hands every key here (`press`) -- and the key card is written from the
// same rows, so a key cannot exist without its line of help.  A key that is HELD (a move, a
// turn, a zoom) acts every frame until it is let go; `step(ms)` is that frame as a function, so
// a harness can hold a key for a known time without a clock.
//
// STATE IS ATTRIBUTES, never a class: `body[data-present]`, `[data-present-prog]`,
// `[data-present-bar]`, `[data-present-idle]`, and `style.display` on the bar and the card.
// The stylesheet reads them and so does a harness.
//
// IN A FRAME.  A page shown inside another (an example, the debugger, two machines side by
// side) presents inside its frame when the browser will not give it the screen.  `enter({framed:
// true})` is for a page that hosts frames and presents them itself: no bar and no screen of
// the frame's own, and the keys this file does not move the view with are handed to the host
// (`window.parent.postMessage({qccd: 'present', ...})`), which owns the transport there.
(function () {
'use strict';

var S = {
  on: false,
  prog: 'off',          // what of the program is shown: 'off', 'now' (the card), 'col' (the column)
  framed: false,        // a host page presents this frame: no bar, no screen of its own
  full: false,          // this page asked the browser for the whole screen, and has it
  keys: false,          // the key card is up
  bar: false,           // the bar is showing
  saved: null           // what leaving puts back
};
var HELD = {};          // key -> the row it holds, while it is down
var RAF = 0, LAST = 0, IDLE = 0;

function $(id) { return (typeof document !== 'undefined' && document.getElementById) ? document.getElementById(id) : null; }
function body() { return (typeof document !== 'undefined') ? document.body : null; }
function mark(name, v) {
  var b = body(); if (!b || !b.setAttribute) return;
  if (v === null || v === undefined) b.removeAttribute(name); else b.setAttribute(name, String(v));
}
function show(el, on) { if (el && el.style) el.style.display = on ? '' : 'none'; }
function s3() { return globalThis.STAGE3D || null; }
function is3d() { var t = s3(); return !!(t && t.isOn && t.isOn()); }
function has3d() { var t = s3(); return !!(t && $('stage3d') && body() && body().getAttribute && body().getAttribute('data-3d-ready') === '1'); }
function view() { return (typeof window !== 'undefined' && window.VIEW) ? window.VIEW : (globalThis.VIEW || null); }
function ed() { return globalThis.EDITOR || (typeof window !== 'undefined' ? window.EDITOR : null) || null; }

// ------------------------------------------------------------------- the three verbs
// `right` and `up` are fractions of what is on screen (its shorter side): the EYE moves that
// way, so the machine goes the other.  On the flat stage up is the top of the picture as it
// stands on screen, however it has been turned.
function move(right, up) {
  right = +right || 0; up = +up || 0;
  if (is3d()) return s3().move(right, up);
  var v = view(); if (!v || !v.panBy) return null;
  var r = stageRect(), side = Math.min(r.width, r.height) || 600;
  return v.panBy(-right * side, up * side);
}
// degrees, clockwise as the reader sees the machine from above
function turn(degrees) {
  degrees = +degrees || 0;
  if (is3d()) return s3().orbit(degrees * Math.PI / 180, 0);
  // the flat picture is turned only while it is presented: the editor reads a pointer through
  // the turn, but its handles and its rulers are drawn for an upright machine
  var v = view(); if (!v || !v.turnBy || !S.on) return null;
  return v.turnBy(degrees);
}
// factor > 1 is nearer
function zoom(factor) {
  factor = +factor || 1;
  if (!(factor > 0)) return null;
  if (is3d()) return s3().dolly(1 / factor);
  var v = view(); if (!v || !v.zoomAt) return null;
  var r = stageRect();
  // the wheel's own law: the box is multiplied by 1.0018^deltaY
  return v.zoomAt(r.left + r.width / 2, r.top + r.height / 2, -Math.log(factor) / Math.log(1.0018));
}
function fitView() {
  if (is3d()) { s3().view('corner', true); return true; }
  var v = view();
  if (v && v.turnTo) v.turnTo(0);
  if (typeof fit === 'function') fit();
  return true;
}
function stageRect() {
  var e = (typeof svg !== 'undefined' && svg && svg.getBoundingClientRect) ? svg.getBoundingClientRect() : null;
  if (e && e.width > 0) return e;
  return { left: 0, top: 0, width: (typeof L !== 'undefined' && L && L.W) || 800, height: (typeof L !== 'undefined' && L && L.H) || 600 };
}

// ------------------------------------------------------------------- the keys
// `hold` rows act while the key is down, `rate` a second: a move in fractions of the screen,
// a turn in degrees, a zoom as a factor.  Shift makes a held key three times as fast.
var KEYS = [
  { keys: ['w', 'W', 'ArrowUp'], hold: 'move', dir: [0, 1], label: 'W  \u2191', doc: 'move up the machine (in 3D: forward, the way you look)' },
  { keys: ['s', 'S', 'ArrowDown'], hold: 'move', dir: [0, -1], label: 'S  \u2193', doc: 'move down (in 3D: back)' },
  { keys: ['a', 'A', 'ArrowLeft'], hold: 'move', dir: [-1, 0], label: 'A  \u2190', doc: 'move left' },
  { keys: ['d', 'D', 'ArrowRight'], hold: 'move', dir: [1, 0], label: 'D  \u2192', doc: 'move right \u00b7 hold a key to keep moving, with shift three times as fast' },
  { keys: ['q', 'Q'], hold: 'turn', dir: -1, label: 'Q', doc: 'turn the machine anticlockwise' },
  { keys: ['e', 'E'], hold: 'turn', dir: 1, label: 'E', doc: 'turn it clockwise' },
  { keys: ['+', '='], hold: 'zoom', dir: 1, label: '+', doc: 'zoom in' },
  { keys: ['-', '_'], hold: 'zoom', dir: -1, label: '\u2212', doc: 'zoom out' },
  { keys: ['0'], verb: 'fit', label: '0', doc: 'the whole machine, upright (in 3D: the corner view)' },
  { keys: ['1'], verb: 'view-corner', label: '1', doc: '3D: look from a corner' },
  { keys: ['2'], verb: 'view-top', label: '2', doc: '3D: look straight down' },
  { keys: ['3'], verb: 'view-front', label: '3', doc: '3D: look from the front' },
  { keys: [' '], verb: 'toggle-play', label: 'space', doc: 'play / pause' },
  { keys: ['.', 'j', 'J', 'PageDown'], verb: 'seek-next', label: '.  pgdn', doc: 'next instruction (a presenter\u2019s clicker sends this)' },
  { keys: [',', 'k', 'K', 'PageUp'], verb: 'seek-prev', label: ',  pgup', doc: 'previous instruction' },
  { keys: ['Enter'], verb: 'glide', label: 'enter', doc: 'play the instruction on screen once more, slowly' },
  { keys: ['Home'], verb: 'seek-first', label: 'home', doc: 'first instruction' },
  { keys: ['End'], verb: 'seek-last', label: 'end', doc: 'last instruction' },
  { keys: [']'], verb: 'faster', label: ']', doc: 'play faster' },
  { keys: ['['], verb: 'slower', label: '[', doc: 'play slower' },
  { keys: ['p', 'P'], verb: 'program', label: 'P', doc: 'the program: nothing, the instruction being executed, the whole program beside the machine' },
  { keys: ['t', 'T'], verb: 'stage', label: 'T', doc: 'flat or 3D, on a machine built in layers' },
  { keys: ['l', 'L'], verb: 'labels', label: 'L', doc: 'the names on the machine, on or off' },
  { keys: ['f', 'F'], verb: 'full', label: 'F', doc: 'the whole screen, or back into the window' },
  { keys: ['?', 'h', 'H'], verb: 'keys', label: '?', doc: 'this card' },
  { keys: ['Escape'], verb: 'exit', label: 'esc', doc: 'put this card away \u00b7 otherwise leave the Present mode' }
];
var POINTER = [
  ['drag', 'turn the machine: in 3D round and over it, flat about the middle of the screen (its names stay upright)'],
  ['right-drag', 'move it'],
  ['wheel', 'zoom at the pointer'],
  ['move the pointer', 'the bar: play, the position in the program, speed, Program, 3D, Full screen, Exit'],
  ['double-click', '3D: back to the corner view']
];
var RATE = { move: 0.85, turn: 80, zoom: 2.6 };
function rowOf(key) {
  for (var i = 0; i < KEYS.length; i++) if (KEYS[i].keys.indexOf(key) >= 0) return KEYS[i];
  return null;
}
// A FRAME A HOST PRESENTS keeps only the keys that are held -- they move its own view -- and
// hands every other key to the host as the verb it means: the transport, the screen and the
// way out are the host's, and the host says which of its frames a P or a T is for (`act`).

// THE KEY, read from the table and nothing else.  Returns `{verb, result}` as the page's
// `pressKey` does; a key that is not in the table is not ours (`verb: null`), and one pressed
// with ctrl, alt or the command key is the browser's.
function press(key, mods, ctx) {
  mods = mods || {};
  if (!S.on) return { verb: null, result: null };
  if (mods.alt && key === 'Enter') return { verb: 'exit', result: leave() };
  if (mods.ctrl || mods.meta || mods.alt) return { verb: null, result: null };
  var row = rowOf(key);
  if (!row) return { verb: null, result: null };
  if (S.framed && row.verb) { tellHost('key', { key: key, verb: row.verb }); return { verb: row.verb, result: 'host' }; }
  if (S.keys && !row.hold && row.verb !== 'keys' && row.verb !== 'exit') keyCard(false);
  if (row.hold) {
    HELD[key] = { row: row, fast: !!mods.shift };
    loop();
    return { verb: row.hold, result: true };
  }
  return { verb: row.verb, result: act(row.verb) };
}
function release(key) {
  if (HELD[key]) delete HELD[key];
  // a letter let go with shift still down, or the other way round: the same key by another name
  var other = key && key.length === 1 ? (key === key.toLowerCase() ? key.toUpperCase() : key.toLowerCase()) : null;
  if (other && HELD[other]) delete HELD[other];
}
function releaseAll() { HELD = {}; }
function holding() { for (var k in HELD) return true; return false; }

// ONE FRAME OF THE HELD KEYS, `ms` long.  Opposite keys cancel; a diagonal is no faster than
// a side.
function step(ms) {
  var dt = Math.max(0, Math.min(100, +ms || 0)) / 1000, mx = 0, my = 0, tn = 0, zm = 0, fast = 1;
  for (var k in HELD) {
    var h = HELD[k], r = h.row;
    if (h.fast) fast = 3;
    if (r.hold === 'move') { mx += r.dir[0]; my += r.dir[1]; }
    else if (r.hold === 'turn') tn += r.dir;
    else if (r.hold === 'zoom') zm += r.dir;
  }
  if (mx || my || tn || zm) S.moved = true;
  var n = Math.sqrt(mx * mx + my * my);
  if (n > 0) move(mx / n * RATE.move * fast * dt, my / n * RATE.move * fast * dt);
  if (tn) turn(tn * RATE.turn * fast * dt);
  if (zm) zoom(Math.pow(RATE.zoom, zm * fast * dt));
  return { move: [mx, my], turn: tn, zoom: zm };
}
function loop() {
  if (RAF || typeof requestAnimationFrame !== 'function') return;
  LAST = 0;
  var tick = function (now) {
    RAF = 0;
    if (!S.on || !holding()) return;
    step(LAST ? now - LAST : 16);
    LAST = now;
    RAF = requestAnimationFrame(tick);
  };
  RAF = requestAnimationFrame(tick);
}

// ------------------------------------------------------------------- what a key does
function speedStep(dir) {
  var sel = $('speed'); if (!sel || !sel.options) return null;
  var i = sel.selectedIndex + dir;
  if (i < 0 || i >= sel.options.length) return sel.value;
  sel.selectedIndex = i;
  speedChanged(sel);
  return sel.value;
}
function speedChanged(sel) {
  try { sel.dispatchEvent(new Event('change')); } catch (e) { if (sel.onchange) sel.onchange(); }
  syncBar();
}
function act(verb) {
  switch (verb) {
    case 'fit': return fitView();
    case 'view-corner': case 'view-top': case 'view-front':
      if (is3d()) { s3().view(verb.slice(5), true); return verb.slice(5); }
      return null;
    case 'toggle-play': if (typeof playBtn !== 'undefined' && playBtn.onclick) playBtn.onclick(); syncBar(); return playing();
    case 'seek-next': seek(frame + 1, {}); return frame;
    case 'seek-prev': seek(frame - 1, {}); return frame;
    case 'seek-first': seek(0, {}); return frame;
    case 'seek-last': seek(lastFrame(), {}); return frame;
    case 'glide': seek(frame, { glide: true }); return frame;
    case 'faster': return speedStep(1);
    case 'slower': return speedStep(-1);
    case 'program': return program();
    case 'stage': return stage();
    case 'labels': { var b = $('tLabels'); if (b && b.onclick) b.onclick(); else if (b && b.click) b.click(); return b ? b.getAttribute('aria-pressed') : null; }
    case 'full': return fullScreen();
    case 'keys': return keyCard();
    case 'exit': if (S.keys) return keyCard(false); return leave();
  }
  if (String(verb).indexOf('addon:') === 0) return addonSet(String(verb).slice(6));
  return null;
}

// ------------------------------------------------------------------- an add-on's switch
// What a site puts beside a design page (its debugger) is put away with the rest of the page
// while it is presented.  `addon` gives it a switch in the bar and a key, so that it can come
// back beside the machine for whoever wants it:
//   PRESENT.addon({ id, keys, label, doc, text, hint, on(), set(on), present(on) })
// `keys` that the table already has are not taken; `on()` says whether the add-on is showing,
// `set(on)` shows or hides it (it may answer with a promise), and `present(on)` is told when
// the mode is entered and left.  The row joins `KEYS`, so its line is on the key card.
var ADDONS = [];
function addonOf(id) { for (var i = 0; i < ADDONS.length; i++) if (ADDONS[i].id === id) return ADDONS[i]; return null; }
function addon(o) {
  if (!o || !o.id || typeof o.set !== 'function' || addonOf(o.id)) return false;
  var keys = (o.keys || []).filter(function (k) { return !rowOf(k); });
  var row = { keys: keys, verb: 'addon:' + o.id, label: o.label || String(keys[0] || '').toUpperCase(), doc: o.doc || o.text || o.id };
  KEYS.splice(KEYS.length - 2, 0, row);          // before the key card's own row and the way out
  ADDONS.push(o);
  var slot = $('pbExtra');
  if (slot && slot.appendChild && typeof document !== 'undefined' && document.createElement) {
    var b = document.createElement('button');
    b.type = 'button'; b.id = 'pbAddon-' + o.id; b.textContent = o.text || o.id;
    b.setAttribute('aria-pressed', 'false');
    if (o.hint) b.setAttribute('data-hint', o.hint);
    b.onclick = function () { if (b.blur) b.blur(); addonSet(o.id); barShow(true); };
    slot.appendChild(b);
  }
  var card = $('presentKeys'); if (card) card._made = false;
  if (S.on && o.present) { try { o.present(true); } catch (e) { /* its own affair */ } }
  syncBar();
  return true;
}
function addonOn(o) { try { return !!(o.on && o.on()); } catch (e) { return false; } }
function addonSet(id, on) {
  var o = addonOf(id); if (!o || !S.on) return null;
  var want = on === undefined ? !addonOn(o) : !!on, r = null;
  var after = function () { if (S.on && typeof relayout === 'function') relayout(); syncBar(); };
  try { r = o.set(want); } catch (e) { r = null; }
  if (r && typeof r.then === 'function') r.then(after, after); else after();
  return want;
}
function addonsTell(on) {
  ADDONS.forEach(function (o) { if (o.present) { try { o.present(on); } catch (e) { /* its own affair */ } } });
}

// ------------------------------------------------------------------- the page, for a host
// A page that shows this one in a frame and drives it from its own clock (two machines side
// by side) reads it through `window.QCCD_PLAYER`, and needs nothing else of the page's own:
//   v                 1: the version of this list
//   ready()           {ready, priced, steps, why}: the page has booted; every step has its
//                     time; and when it has not, `why`: 'pending' (no price yet), 'blocked' (the
//                     page could not price the program), 'partial' (the price does not cover
//                     every step), 'untimed' (a step carries no time), 'total' (the steps do
//                     not add up to the page's own total)
//   steps()           how many steps the animation has
//   times()           microseconds each step takes, as the page prices it (`EDITOR.price()`),
//                     or null (`ready().why` says which).  The same array on every call until
//                     the price changes: read it, do not write to it
//   total()           their sum in microseconds, which is the page's own total to one part in
//                     a million, or null
//   show(step, part)  that step, `part` of the way through it (0 its start, 1 done): the
//                     transport funnel's second entry (`showAt`); null on a stale program
//   halt(), busy()    the page's own playback: stop it, is it running
//   types()           every step's instruction type
//   at()              [step, part] as drawn
//   title, truncated, whole    the page's name; whether the animation is cut short; the whole
//                     run in microseconds, rounded, where the page was given one
function pageSteps() { return (typeof P !== 'undefined' && P && P.frames) ? P.frames.length : 0; }
// THE TIMES, read once for each price the page computes (a host polls `ready()`, and a long
// program has tens of thousands of steps)
var TIMES = { of: null, n: -1, list: null, total: null, why: 'pending' };
function pageTimed() {
  var E = ed(), pr = null, n = pageSteps();
  try { pr = (E && E.price) ? E.price() : null; } catch (e) { pr = null; }
  if (pr && TIMES.of === pr && TIMES.n === n) return TIMES;
  var T = { of: pr, n: n, list: null, total: null, why: null };
  if (!pr) T.why = 'pending';
  else if (pr.blocked) T.why = 'blocked';
  else if (!pr.perFrame || pr.perFrame.length !== n) T.why = 'partial';
  else {
    var out = new Array(n), sum = 0;
    for (var i = 0; i < n; i++) {
      var us = pr.perFrame[i] && pr.perFrame[i][2];
      if (typeof us !== 'number' || !(us >= 0) || !isFinite(us)) { T.why = 'untimed'; break; }
      out[i] = us; sum += us;
    }
    var total = pr.totals && pr.totals.us;
    if (!T.why && typeof total === 'number' && Math.abs(total - sum) > 1e-6 * Math.max(1, total)) T.why = 'total';
    if (!T.why) { T.list = out; T.total = sum; }
  }
  TIMES = T;
  return T;
}
function pageTimes() { return pageTimed().list; }
// the page has booted and can be driven; `priced` adds that every step has its time
function pageReady() {
  var E = ed(), ok = false, T = pageTimed();
  try { ok = !!(E && E.ready && E.ready()); } catch (e) { ok = false; }
  return { ready: ok && typeof showAt === 'function', priced: ok && !!T.list, steps: pageSteps(), why: (ok && T.list) ? null : (T.why || 'pending') };
}
var PLAYER = {
  v: 1,
  ready: pageReady,
  steps: pageSteps, times: pageTimes, total: function () { return pageTimed().total; },
  show: function (step, part) { return (typeof showAt === 'function') ? showAt(step, part === undefined ? 1 : part) : null; },
  halt: function () { if (typeof raf !== 'undefined' && raf && typeof stop === 'function') stop(); return true; },
  busy: playing,
  types: function () { return (typeof P !== 'undefined' && P && P.frames) ? P.frames.map(function (f) { return String((f && f.type) || ''); }) : []; },
  at: function () { return [typeof frame === 'number' ? frame : 0, typeof phase === 'number' ? phase : 1]; },
  get title() { return (typeof document !== 'undefined' && document.title) || ''; },
  get truncated() { return !!(typeof P !== 'undefined' && P && P.truncated); },
  get whole() {
    try { var v = D.evaluation.values.T; return (typeof v === 'number' && isFinite(v)) ? v * 1000 : null; } catch (e) { return null; }
  }
};
function playing() { return (typeof raf !== 'undefined') && !!raf; }

// flat or 3-D, where the page has a 3-D stage.  The flat picture goes upright first: the 3-D
// stage opens on the flat stage's own picture, seen from above.
function stage(on) {
  if (!has3d()) return null;
  var t = s3(), want = on === undefined ? !t.isOn() : !!on;
  if (want === t.isOn()) return want;
  if (want) { var v = view(); if (v && v.turnTo && v.turn && v.turn()) v.turnTo(0); t.on(); }
  else t.off(false);
  syncBar();
  return t.isOn();
}

// ------------------------------------------------------------------- the program, three ways
var PROGS = ['off', 'now', 'col'];
function program(which) {
  if (which === undefined) which = PROGS[(PROGS.indexOf(S.prog) + 1) % PROGS.length];
  if (PROGS.indexOf(which) < 0) return null;
  S.prog = which;
  if (!S.on) return S.prog;
  mark('data-present-prog', S.prog);
  // the column takes its width from the stage and gives it back: lay the page out again, and
  // bring the executing row into view
  if (typeof relayout === 'function') relayout();
  if (S.prog !== 'off' && typeof syncCursor === 'function') { try { syncCursor(true); } catch (e) { /* no program */ } }
  if (S.prog === 'col' && typeof PLIST !== 'undefined' && PLIST && PLIST.scrollToRow && typeof VIEWPOS !== 'undefined' && VIEWPOS[frame] >= 0) {
    try { PLIST.scrollToRow(VIEWPOS[frame]); } catch (e) { /* not laid out yet */ }
  }
  syncBar();
  return S.prog;
}

// ------------------------------------------------------------------- the whole screen
function fsElement() { return (typeof document !== 'undefined') ? (document.fullscreenElement || document.webkitFullscreenElement || null) : null; }
function fsCan() {
  if (typeof document === 'undefined' || S.framed) return false;
  var el = document.documentElement;
  return !!(el && (el.requestFullscreen || el.webkitRequestFullscreen) && (document.fullscreenEnabled !== false));
}
function fullScreen(on) {
  var want = on === undefined ? !fsElement() : !!on;
  if (!fsCan()) return false;
  try {
    if (want && !fsElement()) {
      var el = document.documentElement, p = el.requestFullscreen ? el.requestFullscreen() : el.webkitRequestFullscreen();
      S.full = true;
      // refused (no key or click behind the call, a frame without leave): the window it is
      if (p && p.catch) p.catch(function () { S.full = false; syncBar(); });
    } else if (!want && fsElement()) {
      S.full = false;
      var q = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen();
      if (q && q.catch) q.catch(function () {});
    }
  } catch (e) { S.full = false; }
  syncBar();
  return want;
}
// the reader took the screen back (Esc, which a page in full screen never sees as a key):
// that is leaving
function fsChanged() {
  var has = !!fsElement();
  if (S.on && S.full && !has) { S.full = false; leave(); return; }
  if (!has) S.full = false;
  // the stage has the screen's size now: fit the machine to it, unless the reader has
  // already taken the view somewhere
  if (has && S.on && !S.moved && !is3d() && typeof setTimeout === 'function') {
    setTimeout(function () { if (S.on && !S.moved && !is3d() && typeof fit === 'function') fit(); }, 200);
  }
  syncBar();
}

// ------------------------------------------------------------------- the bar and the card
function syncBar() {
  if (!S.on) return;
  var n = (typeof P !== 'undefined' && P && P.frames) ? P.frames.length : 0;
  var seekEl = $('pbSeek'), at = $('pbAt'), play = $('pbPlay'), sp = $('pbSpeed'), src = $('speed');
  if (seekEl) { seekEl.max = String(Math.max(0, n - 1)); if (String(seekEl.value) !== String(frame)) seekEl.value = String(frame); }
  if (at) { var words = n ? (frame + 1).toLocaleString() + ' / ' + n.toLocaleString() : 'no program'; if (at.textContent !== words) at.textContent = words; }
  if (play) { var w = playing() ? 'Pause' : 'Play'; if (play.textContent !== w) play.textContent = w; play.disabled = !n; }
  if (sp && src && sp.value !== src.value) sp.value = src.value;
  var pg = $('pbProg');
  if (pg) { pg.textContent = S.prog === 'off' ? 'Program' : (S.prog === 'now' ? 'Program: step' : 'Program: all'); pg.setAttribute('aria-pressed', S.prog === 'off' ? 'false' : 'true'); }
  var b3 = $('pb3d');
  if (b3) { show(b3, has3d()); b3.setAttribute('aria-pressed', is3d() ? 'true' : 'false'); }
  var fu = $('pbFull');
  if (fu) { show(fu, fsCan()); fu.setAttribute('aria-pressed', fsElement() ? 'true' : 'false'); }
  ADDONS.forEach(function (o) { var b = $('pbAddon-' + o.id); if (b) b.setAttribute('aria-pressed', addonOn(o) ? 'true' : 'false'); });
}
// `draw()` calls this after every frame it draws while the page is presented
function frameDrawn() { if (S.on && S.bar) syncBar(); }

function barShow(on, stay) {
  if (!S.on || S.framed) return;
  S.bar = !!on;
  var bar = $('presentBar');
  if (bar) bar.setAttribute('data-show', on ? '1' : '0');
  mark('data-present-bar', on ? '1' : null);
  mark('data-present-idle', on ? null : '1');
  if (typeof clearTimeout === 'function') clearTimeout(IDLE);
  if (on) {
    syncBar();
    if (!stay && typeof setTimeout === 'function') IDLE = setTimeout(function () { if (!overBar && !S.keys) barShow(false); }, 2600);
  }
}
var overBar = false;

function keyCard(on) {
  S.keys = on === undefined ? !S.keys : !!on;
  var card = $('presentKeys');
  if (card) {
    if (S.keys && !card._made) { card.innerHTML = keyCardHTML(); card._made = true; }
    show(card, S.keys && S.on);
  }
  if (S.keys) barShow(true, true); else barShow(true);
  return S.keys;
}
function escHTML(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function keyCardHTML() {
  var line = function (k, d) { return '<div class="pkrow"><b>' + escHTML(k) + '</b><span>' + escHTML(d) + '</span></div>'; };
  var rows = KEYS.map(function (r) { return line(r.label, r.doc); }).join('');
  var ptr = POINTER.map(function (r) { return line(r[0], r[1]); }).join('');
  return '<div class="pk"><h3>Present: the keys</h3><div class="pkcols">' + rows + '</div>' +
         '<h3>The mouse</h3><div class="pkcols">' + ptr + '</div></div>';
}
function help() { return { keys: KEYS.map(function (r) { return [r.label, r.doc]; }), pointer: POINTER.slice() }; }

// ------------------------------------------------------------------- in and out
function tellHost(what, more) {
  try {
    if (typeof window === 'undefined' || !window.parent || window.parent === window) return;
    var msg = { qccd: 'present', what: what };
    for (var k in (more || {})) msg[k] = more[k];
    window.parent.postMessage(msg, (typeof location !== 'undefined' && location.origin && location.origin !== 'null') ? location.origin : '*');
  } catch (e) { /* no host */ }
}
function folded(id) { var e = $(id); return !!(e && e.getAttribute && e.getAttribute('data-collapsed') === '1'); }

// `o.framed`: a host page presents this frame itself.  `o.link`: opened by `#present`, so no
// key or click stands behind the call and the browser will not give the screen yet.
// `o.program`: what of the program to open on.
function enter(o) {
  o = o || {};
  if (S.on) return true;
  var E = ed(), v = view(), sel = $('speed');
  S.saved = {
    pose: v && v.pose ? v.pose() : null,
    rail: folded('rail'), dock: folded('dock'),
    viewOnly: !!(E && E.viewOnly && E.viewOnly()),
    speed: sel ? sel.value : null,
    cam: (is3d() && s3().camera) ? s3().camera() : null,
    was3d: is3d()
  };
  S.on = true; S.framed = !!o.framed; S.keys = false; S.moved = false; HELD = {};
  if (o.program && PROGS.indexOf(o.program) >= 0) S.prog = o.program;
  if (E && E.setViewOnly && !S.saved.viewOnly) { try { E.setViewOnly(true); } catch (e) { /* nothing to lock */ } }
  if (E && E.helpToggle) { try { E.helpToggle(false); } catch (e) {} }
  mark('data-present', '1');
  mark('data-present-prog', S.prog);
  if (S.framed) mark('data-present-framed', '1');
  if (typeof foldPanel === 'function') { foldPanel($('rail'), true); foldPanel($('dock'), true); }
  var b = $('tPresent'); if (b) { b.setAttribute('aria-pressed', 'true'); b.className = 'tgl on'; }
  show($('presentBar'), !S.framed);
  addonsTell(true);
  if (typeof relayout === 'function') relayout();
  // the stage is a new size: fit the machine to it, as the page does when it opens
  if (!is3d() && typeof fit === 'function') fit();
  if (!o.link && !S.framed) fullScreen(true);
  if (!S.framed) barShow(true);
  tellHost('entered', {});
  return true;
}
function leave() {
  if (!S.on) return false;
  var E = ed(), v = view(), sv = S.saved || {};
  releaseAll(); keyCard(false);
  if (typeof clearTimeout === 'function') clearTimeout(IDLE);
  var wasFull = S.full;
  S.on = false; S.full = false; S.bar = false;
  mark('data-present', null); mark('data-present-prog', null); mark('data-present-bar', null);
  mark('data-present-idle', null); mark('data-present-framed', null);
  show($('presentBar'), false); show($('presentKeys'), false);
  var bar = $('presentBar'); if (bar) bar.setAttribute('data-show', '0');
  var b = $('tPresent'); if (b) { b.setAttribute('aria-pressed', 'false'); b.className = 'tgl'; }
  if (sv.cam && sv.was3d && is3d()) { try { s3().setCamera(sv.cam); } catch (e) {} }
  if (wasFull && fsElement()) { try { var q = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen(); if (q && q.catch) q.catch(function () {}); } catch (e) {} }
  if (E && E.setViewOnly && !sv.viewOnly) { try { E.setViewOnly(false); } catch (e) {} }
  if (typeof foldPanel === 'function') { foldPanel($('rail'), !!sv.rail); foldPanel($('dock'), !!sv.dock); }
  var sel = $('speed');
  if (sel && sv.speed !== null && sv.speed !== undefined && sel.value !== sv.speed) { sel.value = sv.speed; try { sel.dispatchEvent(new Event('change')); } catch (e) { if (sel.onchange) sel.onchange(); } }
  addonsTell(false);
  if (typeof relayout === 'function') relayout();
  // the view as it was: upright, and the same part of the machine in the same box
  if (v && v.setPose && sv.pose) v.setPose(sv.pose); else if (v && v.turnTo) v.turnTo(0);
  S.framed = false; S.saved = null;
  tellHost('left', {});
  return false;
}
function set(on) {
  var want = on === undefined ? !S.on : !!on;
  if (want) enter(); else leave();
  return S.on;
}
function state() {
  var v = view(), t = s3();
  return { on: S.on, program: S.prog, framed: S.framed, fullScreen: !!fsElement(), keys: S.keys, bar: S.bar,
           stage: is3d() ? '3d' : 'flat', has3d: has3d(),
           held: Object.keys(HELD),
           view: is3d() ? (t.camera ? t.camera() : null) : (v && v.pose ? v.pose() : null) };
}

// ------------------------------------------------------------------- wiring
function wire() {
  if (typeof document === 'undefined' || !document.getElementById) return;
  var b = $('tPresent');
  if (b) b.onclick = function () { if (b.blur) b.blur(); set(); };
  var q = function (id, fn) { var e = $(id); if (e) e.onclick = function () { if (e.blur) e.blur(); fn(); barShow(true); }; };
  q('pbPlay', function () { act('toggle-play'); });
  q('pbPrev', function () { act('seek-prev'); });
  q('pbNext', function () { act('seek-next'); });
  q('pbProg', function () { program(); });
  q('pb3d', function () { stage(); });
  q('pbKeys', function () { keyCard(); });
  q('pbFull', function () { fullScreen(); });
  q('pbExit', function () { leave(); });
  var seekEl = $('pbSeek');
  if (seekEl) {
    seekEl.oninput = function () { seek(parseInt(seekEl.value, 10) || 0, {}); barShow(true, true); };
    seekEl.onchange = function () { if (seekEl.blur) seekEl.blur(); barShow(true); };
  }
  var sp = $('pbSpeed'), src = $('speed');
  if (sp && src && src.options && sp.appendChild && document.createElement) {
    for (var i = 0; i < src.options.length; i++) {
      var o = document.createElement('option'); o.value = src.options[i].value; o.textContent = src.options[i].textContent; sp.appendChild(o);
    }
    sp.value = src.value;
    sp.onchange = function () { src.value = sp.value; speedChanged(src); if (sp.blur) sp.blur(); };
  }
  var card = $('presentKeys'); if (card) card.onclick = function () { keyCard(false); };
  var bar = $('presentBar');
  if (bar && bar.addEventListener) {
    bar.addEventListener('pointerenter', function () { overBar = true; barShow(true, true); });
    bar.addEventListener('pointerleave', function () { overBar = false; barShow(true); });
  }
  if (!document.addEventListener) return;
  // the bar comes with the pointer -- but not with a drag, which is turning the machine
  document.addEventListener('pointermove', function (e) { if (S.on && !overBar && !S.keys && !(e && e.buttons)) barShow(true); });
  document.addEventListener('keyup', function (e) { if (S.on) release(e.key); });
  document.addEventListener('fullscreenchange', fsChanged);
  document.addEventListener('webkitfullscreenchange', fsChanged);
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('blur', releaseAll);
  }
}

globalThis.PRESENT = {
  on: function () { return S.on; },
  enter: enter, leave: leave, set: set, toggle: function () { return set(); },
  state: state, program: program, prog: function () { return S.prog; }, stage: stage,
  // the three verbs of the view, on whichever stage is showing
  move: move, turn: turn, zoom: zoom, fit: fitView,
  // the keys: the page's one listener calls `press`; a held key acts in `step`; `act` is
  // what a key's verb does, for a host that presents this page in a frame
  press: press, release: release, releaseAll: releaseAll, step: step, act: act,
  keys: function () { return KEYS.slice(); }, help: help, keyCard: keyCard,
  fullScreen: fullScreen, frame: frameDrawn, wire: wire,
  // a site's add-on (its debugger) asks for a switch in the bar and a key
  addon: addon, addons: function () { return ADDONS.map(function (o) { return { id: o.id, on: addonOn(o) }; }); }
};
if (typeof window !== 'undefined') window.QCCD_PLAYER = PLAYER; else globalThis.QCCD_PLAYER = PLAYER;
wire();
})();
