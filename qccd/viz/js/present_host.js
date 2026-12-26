// THE PRESENT MODE, FOR A PAGE THAT FRAMES DESIGN PAGES (two machines side by side).
//
// A design page presents itself (js/present.js).  A page that shows SEVERAL of them in frames
// and drives them from one transport presents them together, and this is its half: it takes
// the screen for the element that holds the frames, puts every frame in the Present mode as a
// framed page (`PRESENT.enter({framed: true})`: no bar and no screen of the frame's own), and
// reads the keys through the frames' own table, so the host has no key of its own to keep in
// step.  A key that moves the view (held: move, turn, zoom) goes to the frame under the
// pointer, or to every frame when the pointer is over none; a key that is a verb is the
// host's where the host gave a function for it (`verbs`: the transport), and the frames'
// otherwise (the program, flat or 3-D, the names, the fit).  A key pressed INSIDE a frame
// arrives the same way: the frame moves its own view and posts every verb here.
//
//   QCCD_PRESENT_HOST.enter({ root, frames, program, verbs, onEnter, onLeave, screen })
//     root      the element that takes the screen (it holds the frames, and whatever of the
//               host's stays: a clock, a strip)
//     frames    the <iframe>s, same origin as the host
//     program   what of the program each frame opens on: 'off', 'now', 'col'
//     verbs     { 'toggle-play', 'seek-next', 'seek-prev', 'seek-first', 'seek-last',
//                 'faster', 'slower', 'glide' }: the host's transport, each a function
//     screen    false: do not ask for the screen (a harness, or a host that already has it)
//   QCCD_PRESENT_HOST.leave()      puts every frame back and gives the screen back
//   QCCD_PRESENT_HOST.press(key, mods, frame)   a key, as the listener reads it (callable
//                                  without an event; `frame` is the index it is for)
//   QCCD_PRESENT_HOST.release(key), .state(), .on(), .keys()
//
// The host's own page says what it hides while presenting: this sets `data-present="1"` on
// its <body> and `data-present-root="1"` on `root`, and nothing else of the host's.
// Not inlined in a design page and not part of its stamp: a host page inlines it itself.
(function () {
'use strict';
var H = { on: false, o: null, frames: [], over: -1, full: false };

function winOf(f) { try { var w = f && f.contentWindow; return (w && w.PRESENT) ? w : null; } catch (e) { return null; } }
function wins(only) {
  var out = [];
  for (var i = 0; i < H.frames.length; i++) {
    if (only !== undefined && only !== null && only >= 0 && i !== only) continue;
    var w = winOf(H.frames[i]); if (w) out.push(w);
  }
  return out;
}
function table() { var w = wins()[0]; return w ? w.PRESENT.keys() : []; }
function rowOf(key) { var t = table(); for (var i = 0; i < t.length; i++) if (t[i].keys.indexOf(key) >= 0) return t[i]; return null; }

function fsEl() { return document.fullscreenElement || document.webkitFullscreenElement || null; }
function screenSet(on) {
  var root = H.o && H.o.root; if (!root) return false;
  try {
    if (on && !fsEl()) {
      var p = root.requestFullscreen ? root.requestFullscreen() : (root.webkitRequestFullscreen ? root.webkitRequestFullscreen() : null);
      H.full = true;
      if (p && p.catch) p.catch(function () { H.full = false; });
    } else if (!on && fsEl()) {
      H.full = false;
      var q = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen();
      if (q && q.catch) q.catch(function () {});
    }
  } catch (e) { H.full = false; }
  return on;
}
function fsChanged() { if (H.on && H.full && !fsEl()) { H.full = false; leave(); } }

// A VERB, from a key of the host's or from a frame (`from`: its index, -1 the host).
function verb(v, from) {
  if (!H.on || !v) return null;
  var mine = H.o.verbs && H.o.verbs[v];
  if (typeof mine === 'function') return mine(from);
  if (v === 'exit') {
    // a key card up in a frame goes first; then the mode
    var up = wins().filter(function (w) { return w.PRESENT.state().keys; });
    if (up.length) { up.forEach(function (w) { w.PRESENT.keyCard(false); }); return 'keys'; }
    return leave();
  }
  if (v === 'full') return screenSet(!fsEl());
  if (v === 'keys') { var k = wins(from >= 0 ? from : (H.over >= 0 ? H.over : 0))[0]; return k ? k.PRESENT.keyCard() : null; }
  if (v === 'program') {
    // every frame shows the same of its program: the next after the first frame's
    var all = wins(), order = ['off', 'now', 'col'];
    if (!all.length) return null;
    var next = order[(order.indexOf(all[0].PRESENT.prog()) + 1) % order.length];
    all.forEach(function (w) { w.PRESENT.program(next); });
    return next;
  }
  // the view's own: the frame it came from, the frame under the pointer, or all of them
  var out = null;
  wins(from >= 0 ? from : H.over).forEach(function (w) { out = w.PRESENT.act(v); });
  return out;
}
function press(key, mods, from) {
  mods = mods || {};
  if (!H.on) return { verb: null, result: null };
  if (mods.alt && key === 'Enter') return { verb: 'exit', result: leave() };
  if (mods.ctrl || mods.meta || mods.alt) return { verb: null, result: null };
  var row = rowOf(key);
  if (!row) return { verb: null, result: null };
  if (row.hold) {
    wins(from !== undefined && from >= 0 ? from : H.over).forEach(function (w) { w.PRESENT.press(key, mods); });
    return { verb: row.hold, result: true };
  }
  return { verb: row.verb, result: verb(row.verb, from === undefined ? -1 : from) };
}
function release(key) { wins().forEach(function (w) { w.PRESENT.release(key); }); }
function releaseAll() { wins().forEach(function (w) { w.PRESENT.releaseAll(); }); }

function onKey(e) {
  if (!H.on) return;
  var t = e.target, tag = t && t.tagName;
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || (t && t.isContentEditable)) return;
  var r = press(e.key, { shift: e.shiftKey, ctrl: e.ctrlKey, alt: e.altKey, meta: e.metaKey }, -1);
  if (r.verb) { e.preventDefault(); e.stopImmediatePropagation(); }
}
function onKeyUp(e) { if (H.on) release(e.key); }
function onMessage(e) {
  var d = e && e.data;
  if (!H.on || !d || d.qccd !== 'present' || d.what !== 'key') return;
  for (var i = 0; i < H.frames.length; i++) {
    var w = null; try { w = H.frames[i].contentWindow; } catch (x) { w = null; }
    if (w && w === e.source) { verb(d.verb, i); return; }
  }
}
function overs(on) {
  H.frames.forEach(function (f, i) {
    if (on) { f._qph = [function () { H.over = i; }, function () { if (H.over === i) H.over = -1; }];
              f.addEventListener('mouseenter', f._qph[0]); f.addEventListener('mouseleave', f._qph[1]); }
    else if (f._qph) { f.removeEventListener('mouseenter', f._qph[0]); f.removeEventListener('mouseleave', f._qph[1]); f._qph = null; }
  });
}

var WIRED = false;
function wire() {
  if (WIRED) return; WIRED = true;
  window.addEventListener('keydown', onKey, true);
  window.addEventListener('keyup', onKeyUp, true);
  window.addEventListener('message', onMessage);
  window.addEventListener('blur', releaseAll);
  document.addEventListener('fullscreenchange', fsChanged);
  document.addEventListener('webkitfullscreenchange', fsChanged);
}
function enter(o) {
  o = o || {};
  if (H.on) return state();
  H.o = o; H.frames = Array.prototype.slice.call(o.frames || []); H.over = -1; H.on = true;
  wire(); overs(true);
  document.body.setAttribute('data-present', '1');
  if (o.root) o.root.setAttribute('data-present-root', '1');
  wins().forEach(function (w) { w.PRESENT.enter({ framed: true, program: o.program || 'off' }); });
  if (o.screen !== false) screenSet(true);
  if (typeof o.onEnter === 'function') o.onEnter();
  return state();
}
function leave() {
  if (!H.on) return false;
  var o = H.o || {}, wasFull = H.full;
  wins().forEach(function (w) { w.PRESENT.leave(); });
  overs(false);
  H.on = false; H.full = false;
  document.body.removeAttribute('data-present');
  if (o.root) o.root.removeAttribute('data-present-root');
  if (wasFull && fsEl()) { try { var q = document.exitFullscreen ? document.exitFullscreen() : document.webkitExitFullscreen(); if (q && q.catch) q.catch(function () {}); } catch (e) { /* gone */ } }
  if (typeof o.onLeave === 'function') o.onLeave();
  H.o = null; H.frames = [];
  return false;
}
// a frame loaded again while the host presents (another machine chosen): put it in the mode too
function adopt(frame) {
  var w = winOf(frame);
  if (!H.on || !w) return false;
  var first = wins().filter(function (x) { return x !== w && x.PRESENT.on(); })[0];
  w.PRESENT.enter({ framed: true, program: first ? first.PRESENT.prog() : ((H.o && H.o.program) || 'off') });
  return true;
}
function state() {
  return { on: H.on, fullScreen: !!fsEl(), over: H.over,
           frames: H.frames.map(function (f) { var w = winOf(f); return w ? w.PRESENT.state() : null; }) };
}

window.QCCD_PRESENT_HOST = { on: function () { return H.on; }, enter: enter, leave: leave, adopt: adopt,
                             press: press, release: release, verb: verb, state: state, keys: table };
})();
