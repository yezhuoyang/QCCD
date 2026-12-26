// qccd/viz/js/noise.js -- THE NOISE MODE.
//
// The user (2026-12-01): a mode in which you watch, while the programme plays, how every ion
// heats up (a heat map on the stage), where every Pauli error goes in (a mark on the ion it
// hits, at the step it is charged), and the injected channels themselves in the Program column
// beside the instructions, each with the formula that gives its probability -- "so the user can
// check whether the noise model is right for their design".
//
// NOTHING HERE IS A SECOND NOISE MODEL.  The page carries the evaluation texts' parse trees
// (`D.evaluation.payload`: the clock's noise model, qccd/evalset/library/qccd-noise@N.eval) and
// `js/evaluate.js` reads them over the engine's replay with the grader's semantics
// (tests/test_eval_parity.py holds the two to each other, budget line by budget line).  This
// file only asks that interpreter for every channel it books (`noiseBookings`) and draws them:
//
//   * on the stage: ions coloured by the n-bar the noise model reads (the template's heat
//     colours), a ring on each ion a channel hits at the step on screen, and -- the transport
//     bar's "n̄" and "noise events" -- each ion's n-bar and the channels charged on it written
//     above it, so a line of the listing can be found on the machine (the user, 2026-12-01);
//   * in the Source circuit, each statement followed by the channels charged while the
//     machine carries it out;
//   * in the Program column, a Noise view: the programme as the noisy circuit is written -- each
//     instruction with the channels charged before and after it -- and under it the selected
//     channel's formula, the values it read, its result and its source;
//   * under the stage, the timeline: a few ions' lanes over the steps around the one playing --
//     their operations, transport, idle windows, cooling, every Pauli channel and every rise in
//     n-bar -- and the first ion's n-bar against the gate threshold.
//
// A NOISE MODEL THAT LEAKS (qccd-noise@8: LEAKAGE, REPUMP, LEAKAGE_PARTNER; the user, 2026-12-17:
// "make sure leakage error is debuggable in Noise mode").  A leak is not a Pauli error, a repump
// and a partner's error act only on a leak, so the mode tells them apart: their own colours, the
// chance each ion is leaked after the step on screen (`EV.leakTrack`, exact ion by ion, and the
// chance the sampled circuit, circuit.clifft, gives: tests/test_noise_mode.py) written over the
// ion ("L"), in every leakage channel's explanation and as a lane under the timeline's n-bar; and
// a conditional channel weighed on the machine by the chance it acts at all.
//
// The mode is off until asked for (the Noise button, `#noise`, `EDITOR.noiseMode`): a design
// page stays quiet unless the reader asks (the user's rule, 2026-10-21).  It reads the page as
// it is now: after an edit, the live evaluation; else the shipped programme's, made once.
(function () {
'use strict';
var Q = globalThis.QCCD;
if (!Q || !Q.evaluation || typeof document === 'undefined') return;
var EV = Q.evaluation;

var LIMIT = 2000000;              // bookings kept; a programme with more says it was cut
var NZ = { on: false, data: null, sess: null, err: null, focus: null, sel: -1, list: null,
           ringAt: -1, ring: null, tlAt: -2, tlKey: '', labAt: -1, lab: null };

function payload() { return (D.evaluation && D.evaluation.payload) || null; }
function chans() { var p = payload(); return (p && p.channels) || []; }
function noiseName() { return (D.evaluation && D.evaluation.noise) || 'the noise model'; }
function thr() { return (PH && PH.gate_threshold) || 1; }
function nt(v) { return EV.numText(v); }
function px2(v) { return Math.round(v * 10) / 10; }

// ------------------------------------------------------------------ the bookings

// Everything the mode shows, from one walk of the noise model's channels: the bookings in the
// programme's order, where each step's start, each step's expected faults and the running total,
// and the listing's rows (a channel charged before its instruction comes before it).
function compute(force) {
  var ED = globalThis.EDITOR;
  var s = ED && ED.noiseSession ? ED.noiseSession() : null;
  if (!s) {
    NZ.data = null; NZ.sess = null;
    NZ.err = payload() ? 'the programme could not be priced in the browser' : 'this page carries no noise model';
    return null;
  }
  if (!force && NZ.sess === s && (NZ.data || NZ.err)) return NZ.data;
  NZ.sess = s; NZ.err = null; NZ.data = null; NZ.sel = -1;
  var t0 = Date.now(), e, r;
  try { e = s.evaluator(); r = EV.noiseBookings(e, chans(), { limit: LIMIT }); }
  catch (err) { NZ.err = (err && err.message) || String(err); return null; }
  var run = e.run, F = run.steps.length, list = r.list, n = list.length;
  // index 0 is the preparation (step -1); step i is index i + 1
  var first = new Int32Array(F + 2).fill(-1), last = new Int32Array(F + 2).fill(-1);
  var per = new Float64Array(F + 1), cum = new Float64Array(F + 1);
  var lines = [], lineIx = {};
  chans().forEach(function (ch) {
    (ch.counted.length ? ch.counted.map(function (c) { return c[0]; }) : [ch.name]).forEach(function (k) {
      if (!Object.prototype.hasOwnProperty.call(lineIx, k)) { lineIx[k] = lines.length; lines.push(k); }
    });
  });
  var lineStep = lines.map(function () { return new Float64Array(F + 1); });
  for (var i = 0; i < n; i++) {
    var b = list[i], ix = b.step + 1;
    if (first[ix] < 0) first[ix] = i;
    last[ix] = i + 1;
    for (var j = 0; j < b.lines.length; j++) {
      per[ix] += b.lines[j][1];
      lineStep[lineIx[b.lines[j][0]]][ix] += b.lines[j][1];
    }
  }
  var acc = 0;
  for (var k = 0; k <= F; k++) { acc += per[k]; cum[k] = acc; }
  // the rows: -1 the preparation's heading, -(i + 2) instruction i, >= 0 a booking
  var rows = [], rowOf = new Int32Array(F).fill(-1), when = function (bk) { return chans()[bk.ch].when === 'before'; };
  rows.push(-1);
  if (first[0] >= 0) for (var p0 = first[0]; p0 < last[0]; p0++) rows.push(p0);
  for (var st = 0; st < F; st++) {
    var a = first[st + 1], z = last[st + 1], q;
    if (a >= 0) for (q = a; q < z; q++) if (when(list[q])) rows.push(q);
    rowOf[st] = rows.length;
    rows.push(-(st + 2));
    if (a >= 0) for (q = a; q < z; q++) if (!when(list[q])) rows.push(q);
  }
  var rowOfB = new Int32Array(n).fill(-1);
  for (var ri = 0; ri < rows.length; ri++) if (rows[ri] >= 0) rowOfB[rows[ri]] = ri;
  // the chance each ion is leaked, when the model leaks (a programme cut short has no track: the
  // chances past the cut would be wrong)
  var leak = null;
  if (!r.truncated) { try { leak = EV.leakTrack(run, list, chans()); } catch (err) { leak = null; } }
  NZ.data = { e: e, run: run, list: list, first: first, last: last, per: per, cum: cum,
              lines: lines, lineStep: lineStep, rows: rows, rowOf: rowOf, rowOfB: rowOfB, truncated: r.truncated,
              total: acc, ms: Date.now() - t0, aligned: F === P.frames.length, src: undefined, leak: leak };
  NZ.ringAt = -1; NZ.tlAt = -2; NZ.labAt = -1;
  return NZ.data;
}
// THE SOURCE CIRCUIT'S ROWS: every statement, and under it the channels charged at the steps
// that carry it out -- the steps the certificate's join says realise it, and before those the
// shuttling towards it (the template's `qMarksFor`, which the stage card reads too).  A step
// the join names no statement for (cooling, the compiler's own bookkeeping) stays with the
// statement before it; channels charged before the first statement come first.
// null when the page carries no circuit, or the programme on screen is not the one it compiled.
function srcRows() {
  var d = NZ.data;
  if (!d) return null;
  if (d.src !== undefined) return d.src;
  d.src = null;
  if (typeof SRC === 'undefined' || !SRC || typeof circuitOf !== 'function' || !circuitOf() || !d.aligned) return null;
  var nL = SRC.lines.length, F = d.run.steps.length, lineOf = new Int32Array(F + 1), cur = 0, cnt = new Int32Array(nL + 1), L, i;
  for (var st = 0; st < F; st++) {
    L = qFirstLine(qMarksFor(P.frames[st] || {}));
    if (L > 0 && L <= nL) cur = L;
    lineOf[st + 1] = cur;
  }
  // A STEP THAT CARRIES OUT SEVERAL STATEMENTS AT ONCE (a broadcast pulse, a batch of gates):
  // each channel goes under the statement of the ion it hits -- the ion is the qubit in a
  // compiled programme (`q12` carries q[12]) -- and only one that hits none of them (crosstalk
  // on the whole chip) under the step's first
  var S = circuitOf(), lineFor = function (b) {
    var base = lineOf[b.step + 1];
    if (b.step < 0) return base;
    var ids = (S.realises || {})[(P.frames[b.step] || {}).id] || [];
    if (ids.length < 2) return base;
    for (var t = 0; t < b.targets.length; t++) {
      var m = /^q(\d+)$/.exec(b.targets[t]);
      if (!m) continue;
      for (var u = 0; u < ids.length; u++) { var o = QOP[ids[u]]; if (o && o.line <= nL && o.q.indexOf(+m[1]) >= 0) return o.line; }
    }
    return base;
  };
  var lineB = new Int32Array(d.list.length);
  for (i = 0; i < d.list.length; i++) { lineB[i] = lineFor(d.list[i]); cnt[lineB[i]]++; }
  var start = new Int32Array(nL + 1), rows = new Int32Array(d.list.length + nL), at = new Int32Array(nL + 1).fill(-1);
  // line 0's channels first, then for each line L its own row and its channels
  var pos = cnt[0];
  for (L = 1; L <= nL; L++) { at[L] = pos; rows[pos] = -L; pos++; start[L] = pos; pos += cnt[L]; }
  for (i = 0; i < d.list.length; i++) rows[start[lineB[i]]++] = i;
  d.src = { rows: rows, at: at };
  return d.src;
}
function srcRelist() {
  if (typeof qRelist !== 'function') return;
  var s = NZ.on ? srcRows() : null;
  if (s) qRelist(s.rows, s.at); else qRelist(null, null);
}
function data() { return NZ.on ? (NZ.data || compute()) : null; }
function at(step) {
  var d = data();
  if (!d || step < -1 || step >= d.run.steps.length) return [];
  var a = d.first[step + 1];
  return a < 0 ? [] : d.list.slice(a, d.last[step + 1]);
}
function amountOf(b) { var t = 0; for (var i = 0; i < b.lines.length; i++) t += b.lines[i][1]; return t; }

// ------------------------------------------------------------------ a channel, explained

var OPCLS = { X_ERROR: 'x', Y_ERROR: 'y', Z_ERROR: 'z', DEPOLARIZE1: 'd', DEPOLARIZE2: 'd',
              PAULI_CHANNEL_1: 'pc', PAULI_CHANNEL_2: 'pc', LEAKAGE: 'lk', LEAKAGE_PARTNER: 'lp', REPUMP: 'rp' };
// THE LEAKAGE CHANNELS: a leak (magenta), a repump (green, it undoes a leak), and the partner of a
// leaked ion (amber, an error only when the other ion is leaked)
function leakOp(ch) { return ch.op === 'LEAKAGE' || ch.op === 'REPUMP' || ch.op === 'LEAKAGE_PARTNER'; }
function conditional(ch) { var o = EV.NOISE_OPS[ch.op]; return !!(o && o.conditional); }
// how likely a channel is to do anything: its probability, or for a repump or a partner's error
// that probability times the chance its ion (its pair) is leaked just before it
function weightOf(b) { return EV.leakWeight(b, chans()[b.ch]); }
function leakText(v) { return v > 0 ? (v < 1e-3 ? v.toExponential(1).replace('e+', 'e') : String(Number(v.toPrecision(2)))) : '0'; }
// a leakage channel on one of its ions, in a few words: what the ion's leak chance does
function leakNote(b, ch, ion) {
  var lk = b.leak, j = b.targets.indexOf(ion);
  if (!lk || j < 0) return '';
  var L0 = lk[j];
  if (ch.op === 'LEAKAGE') return ' · L ' + leakText(L0) + ' → ' + leakText(L0 + (1 - L0) * b.probs[0]);
  if (ch.op === 'REPUMP') return ' · L ' + leakText(L0) + ' → ' + leakText(L0 * Math.max(0, 1 - b.probs[0] - b.probs[1]));
  if (ch.op === 'LEAKAGE_PARTNER') {
    var o = [];
    for (var k = 0; k < b.targets.length; k++) if (k !== j) o.push(b.targets[k] + ' leaked ' + leakText(lk[k]));
    return o.length ? ' · if ' + o.join(', ') : '';
  }
  return '';
}
function opHTML(ch, ps) {
  return '<b class="nzop nz-' + (OPCLS[ch.op] || 'd') + '">' + esc(ch.op) + '</b>(' +
         ps.map(function (p) { return '<span class="nzp">' + esc(nt(p)) + '</span>'; }).join(', ') + ')';
}
function callText(ch, ps) { return ch.op + '(' + ps.map(nt).join(', ') + ')'; }
// what each probability is called: `p` alone, else the operation's names for them
function probLabels(ch) { return ch.probs.length === 1 ? ['p'] : EV.NOISE_OPS[ch.op].args; }
function inputsOf(e, ch, env) {
  var seen = Object.create(null), out = [];
  ch.probs.forEach(function (t) {
    EV.formulaInputs(e, t, env).forEach(function (x) { if (!seen[x.text]) { seen[x.text] = 1; out.push(x); } });
  });
  return out;
}
function targetsText(t) {
  return t.length <= 6 ? t.join(' ') : t.slice(0, 5).join(' ') + ' … ' + t.length + ' ions';
}
// One booking, all of it: what it is, the line the noisy circuit carries, the formula, every
// value the formula read under this binding, the result, the expected faults by budget line,
// what it models and where the number comes from.
function explain(b) {
  var d = NZ.data, ch = chans()[b.ch], inputs = [];
  try { inputs = inputsOf(d.e, ch, b.env); } catch (err) { inputs = []; }
  var stepTxt = b.step < 0 ? 'the preparation' : 'step ' + (b.step + 1);
  var h = '<div class="nzh"><b>' + esc(ch.name) + '</b> <span class="mut">' + esc(ch.title || '') + ' &middot; ' +
          esc(ch.when === 'before' ? 'charged before' : 'charged after') + ' its operation, ' + stepTxt + '</span></div>';
  h += '<div class="nzline">' + opHTML(ch, b.probs) + ' ' + esc(b.targets.join(' ')) + '</div>';
  var labels = probLabels(ch);
  ch.probs.forEach(function (t, i) {
    h += '<div class="nzf"><span class="mut">' + esc(labels[i]) + ' =</span> ' + esc(EV.formulaText(t)) + '</div>';
  });
  var vals = inputs.filter(function (x) { return !x.body || x.text.indexOf('(') < 0; });
  var defs = inputs.filter(function (x) { return x.body && x.text.indexOf('(') >= 0; });
  if (vals.length) {
    h += '<div class="nzv"><span class="mut">where</span> ' + vals.map(function (x) {
      return '<span class="nzkv"><code>' + esc(x.text) + '</code> = <b>' + esc(x.valueText) + '</b></span>';
    }).join(' ') + '</div>';
  }
  defs.forEach(function (x) {
    h += '<div class="nzv nzdef"><code>' + esc(x.text) + '</code> = <b>' + esc(x.valueText) + '</b> <span class="mut">— ' +
         esc(x.body) + '</span></div>';
  });
  h += '<div class="nzr"><span class="mut">=</span> <b>' + esc(b.probs.map(nt).join(', ')) + '</b> <span class="mut">&middot; expected faults ' +
       esc(nt(amountOf(b))) + (b.lines.length > 1 || b.lines[0][0] !== ch.name
         ? ' (' + b.lines.map(function (l) { return esc(l[0]) + ' ' + esc(nt(l[1])); }).join(', ') + ')' : '') + '</span></div>';
  if (leakOp(ch)) h += leakHTML(b, ch);
  if (ch.about) h += '<div class="nzabout">' + esc(ch.about) + '</div>';
  if (ch.source) h += '<div class="nzsrc mut">source: ' + esc(ch.source) + '</div>';
  return h;
}
// WHAT A LEAKAGE CHANNEL DOES HERE: the chance each of its ions is leaked before it and after it,
// what is sampled, and what the decoder's prior writes in its place
function leakHTML(b, ch) {
  var lk = b.leak, t = b.targets, n = Math.min(t.length, 6), h = '<div class="nzleak">', j;
  if (!lk) return h + '<span class="mut">the chance each ion is leaked is not followed here (the programme was cut short)</span></div>';
  var row = function (ion, a, z) {
    return '<span class="nzkv"><code>' + esc(ion) + '</code> leaked <b>' + esc(leakText(a)) + '</b>' + (z === undefined ? '' : ' → <b>' + esc(leakText(z)) + '</b>') + '</span>';
  };
  if (ch.op === 'LEAKAGE') {
    h += '<div><span class="mut">the chance the ion is out of the qubit, before → after:</span> ';
    for (j = 0; j < n; j++) h += row(t[j], lk[j], lk[j] + (1 - lk[j]) * b.probs[0]) + ' ';
    h += (t.length > n ? '<span class="mut">… ' + t.length + ' ions</span>' : '') + '</div>';
    h += '<div class="mut">Sampled by Clifft (circuit.clifft): a leaked ion takes no gate and no noise, its gate partner is disturbed ' +
         'instead, and it reads 0 or 1 at random until a reset or a repump. The decoder\'s prior (circuit.stim) writes ' +
         '<b class="nz-d">DEPOLARIZE1</b>(' + esc(nt(Math.min(0.75, 0.75 * b.probs[0]))) + ') here instead: the expected faults above are that fold.</div>';
  } else if (ch.op === 'REPUMP') {
    var stay = Math.max(0, 1 - b.probs[0] - b.probs[1]);
    h += '<div><span class="mut">acts on a leaked ion only: to |0⟩ with ' + esc(nt(b.probs[0])) + ', to |1⟩ with ' + esc(nt(b.probs[1])) +
         ', stays leaked with ' + esc(nt(stay)) + '. Before → after:</span> ';
    for (j = 0; j < n; j++) h += row(t[j], lk[j], lk[j] * stay) + ' ';
    h += (t.length > n ? '<span class="mut">… ' + t.length + ' ions</span>' : '') + '</div>';
    h += '<div class="mut">Expected faults 0: the leaks it clears were counted when they happened.</div>';
  } else {
    var s = 0;
    for (j = 0; j < t.length; j++) s += lk[j];
    h += '<div><span class="mut">only if one ion of the pair is leaked (the gate is then skipped and the other ion takes X, Y or Z):</span> ';
    for (j = 0; j < n; j++) h += row(t[j], lk[j]) + ' ';
    h += '</div><div class="mut">so an error here with about <b>' + esc(nt(s * b.p)) + '</b> (' + esc(leakText(s)) + ' × ' + esc(nt(b.p)) +
         '). Expected faults 0: the decoder\'s prior has no such line, the leak\'s own fold stands for it.</div>';
  }
  return h + '</div>';
}

// ------------------------------------------------------------------ the Program column's view

function renderRow(r, row) {
  var d = NZ.data, k = r._k;
  if (!d) { k[0].textContent = ''; k[1].textContent = ''; return; }
  var v = d.rows[row];
  r._ref = null;
  if (v === -1) {
    k[0].textContent = '';
    k[1].innerHTML = '<span class="nzi">prepare</span> <span class="mut">every ion starts in |0⟩</span>';
    return;
  }
  if (v < 0) {
    var i = -v - 2, f = P.frames[i] || {};
    k[0].textContent = String(i);
    k[1].innerHTML = '<span class="nzi"><b>' + esc(opText(f)) + '</b> ' + argsHTML(f) + '</span>';
    return;
  }
  var b = d.list[v], ch = chans()[b.ch];
  k[0].innerHTML = '<span class="nzx" title="' + esc(XTIP) + '">' + glyph(ch) + '</span>';
  k[1].innerHTML = opHTML(ch, b.probs) + ' <span class="nzt">' + esc(targetsText(b.targets)) + '</span> <span class="nzc">' + esc(ch.name) + '</span>' +
                   (leakOp(ch) && b.leak && b.targets.length === 1 ? '<span class="nzc nz-' + OPCLS[ch.op] + '">' + esc(leakNote(b, ch, b.targets[0])) + '</span>' : '');
}
// a channel's mark in the lists and on the timeline: a repump undoes a leak
function glyph(ch) { return ch.op === 'REPUMP' ? '↺' : '✖'; }
var XTIP = 'a noise channel: the line the noisy (Stim) circuit gets here -- the error, its probability, the ions it hits ' +
           'and the noise model\'s name for it. Click it for its formula; it is written over those ions on the machine.';
// a channel's row in the Source circuit (the template's `renderSrcRow` hands it here)
function srcRow(r, v) {
  var d = NZ.data, k = r._k, b = d && d.list[v];
  if (!b) { k[0].textContent = ''; k[1].textContent = ''; return; }
  var ch = chans()[b.ch];
  k[0].innerHTML = '<span class="nzx" title="' + esc(XTIP) + '">' + glyph(ch) + '</span>';
  k[1].innerHTML = '  ' + opHTML(ch, b.probs) + ' <span class="nzt">' + esc(targetsText(b.targets)) + '</span> <span class="nzc">' + esc(ch.name) +
                   ' · ' + (b.step < 0 ? 'preparation' : 'step ' + (b.step + 1)) + '</span>';
}
function srcRowCls(v) {
  var d = NZ.data, b = d && d.list[v];
  return ' nzq' + (b && b.step === frame ? ' nznow' : '');
}
// a channel picked in either list: the step it is charged at, selected in the Program
// column's view, explained under it, and written over its ions on the machine
function pickChannel(v) {
  var d = NZ.data;
  if (!d || !d.list[v]) return;
  NZ.sel = v;
  var row = d.rowOfB[v];
  if (NZ.list && row >= 0) { NZ.list.setSelection(row); NZ.list.scrollToRow(row, CENTRE); }
  if (d.list[v].step >= 0 && d.list[v].step !== frame) seek(d.list[v].step);
  NZ.labAt = -1;
  paintWhy();
  draw();
}
function rowStep(row) {
  var d = NZ.data, v = d ? d.rows[row] : -1;
  if (v === undefined || v === -1) return -1;
  return v < 0 ? -v - 2 : d.list[v].step;
}
function rowCls(row) { return NZ.data && rowStep(row) === frame && NZ.data.rows[row] >= 0 ? ' nznow' : ''; }
function pick(row) {
  var d = NZ.data;
  if (!d) return;
  var v = d.rows[row], st = rowStep(row);
  if (v >= 0) { NZ.sel = v; NZ.list.setSelection(row); }
  else { NZ.sel = -1; NZ.list.setSelection(-1); }
  if (st >= 0 && st !== frame) seek(st);
  NZ.labAt = -1;
  paintWhy();
  draw();
}
function paintWhy() {
  var w = document.getElementById('nWhy');
  if (!w) return;
  var d = NZ.data;
  if (!d) { w.innerHTML = '<span class="mut">' + esc(NZ.err || '') + '</span>'; return; }
  var b = NZ.sel >= 0 ? d.list[NZ.sel] : null;
  if (!b || b.step !== frame) {
    var here = at(frame);
    b = here.length ? here.reduce(function (x, y) { return amountOf(y) > amountOf(x) ? y : x; }) : null;
    if (NZ.sel >= 0 && d.list[NZ.sel].step !== frame) { NZ.sel = -1; if (NZ.list) NZ.list.setSelection(-1); }
  }
  w.innerHTML = b ? explain(b)
    : '<span class="mut">No channel is charged at step ' + (frame + 1) + '. Click a red line to see its formula.</span>';
}
function paintCount() {
  var c = document.getElementById('nCount'), d = NZ.data;
  if (!c) return;
  if (!d) { c.textContent = NZ.err || ''; return; }
  c.textContent = d.list.length.toLocaleString() + ' channels · ' + nt(d.total) + ' expected faults' +
                  (d.truncated ? ' (first ' + d.list.length.toLocaleString() + ')' : '');
}
function buildList() {
  if (NZ.list || !document.getElementById('nScroll')) return;
  NZ.list = makeList('nScroll', 'nPad', 'nWin', { render: renderRow, onPick: pick, cells: ['n', 'a'], cls: 'ln nln',
    rowCls: rowCls,
    onFollow: function (v) { var b = document.getElementById('nFollow'); if (b) { b.className = 'tgl' + (v ? ' on' : ''); b.setAttribute('aria-pressed', v ? 'true' : 'false'); } } });
  var fb = document.getElementById('nFollow');
  if (fb) fb.onclick = function () { NZ.list.setFollow(!NZ.list.follow); if (NZ.list.follow) cursor(true); };
}
function fillList() {
  buildList();
  if (!NZ.list) return;
  NZ.list.measure();
  NZ.list.setCount(NZ.data ? NZ.data.rows.length : 0);
  paintCount();
}

// ------------------------------------------------------------------ the stage

// the rings of the step on screen: every ion a channel hits, its probabilities added, and the
// kind of the largest
function ringsAt(f) {
  if (NZ.ringAt === f && NZ.ring) return NZ.ring;
  var out = {};
  at(f).forEach(function (b) {
    var op = chans()[b.ch].op, a = weightOf(b);
    b.targets.forEach(function (ion) {
      var o = out[ion] || (out[ion] = { p: 0, top: 0, op: op, n: 0 });
      o.p += a; o.n++;
      if (a > o.top) { o.top = a; o.op = op; }
    });
  });
  NZ.ringAt = f; NZ.ring = out;
  return out;
}
var RINGCOL = { x: '#dc2626', y: '#db2777', z: '#7c3aed', d: '#ea580c', pc: '#2563eb', lk: '#c026d3', lp: '#b45309', rp: '#15803d' };
function ring(ion, c, pt, r) {
  if (!c) return;
  var o = NZ.on && NZ.data ? ringsAt(frame)[ion] : null;
  if (!o || !(o.p > 0)) { c.setAttribute('display', 'none'); return; }
  var w = Math.max(1.1, Math.min(4.2, 0.55 * (Math.log10(o.p) + 8)));
  c.setAttribute('cx', pt.x); c.setAttribute('cy', pt.y);
  c.setAttribute('r', r + 1.6 + w);
  c.setAttribute('stroke', RINGCOL[OPCLS[o.op] || 'd']);
  c.setAttribute('stroke-width', w);
  c.setAttribute('stroke-dasharray', o.op === 'Z_ERROR' ? '3 2' : (o.op === 'REPUMP' || o.op === 'LEAKAGE_PARTNER') ? '1.5 2' : 'none');
  c.removeAttribute('display');
}
// THE n-bar THE NOISE MODEL READS, of one ion after the step on screen: the evaluation's replay
// (what the timeline plots and a gate's error reads), not the template's own heat tally
function nbar(ion) {
  var d = NZ.on ? data() : null;
  if (!d || !d.aligned) return null;
  var st = d.run.steps[frame], ai = d.run.ionIdx.get(ion);
  if (!st || ai === undefined) return null;
  var a = st.nbar1 || st.nbar0;
  return a ? a[ai] : null;
}

// THE LABELS OVER THE IONS: n-bar, and the step's channels on the ion they hit (largest first,
// three at most); the channel picked in a list is written however the boxes are set.  Above
// whatever the template already writes there (the hardware and the qubit labels).
var LABBOX = { nbar: 'tNzBar', events: 'tNzEv', leak: 'tNzLk' };
function labOn(k) {
  try { var v = localStorage.getItem('qccd.studio.noise.' + k); return v === null ? true : v === '1'; } catch (e) { return true; }
}
function labSet(k, on) {
  try { localStorage.setItem('qccd.studio.noise.' + k, on ? '1' : '0'); } catch (e) { /* no store */ }
  var cb = document.getElementById(LABBOX[k]);
  if (cb) cb.checked = !!on;
}
var LABG = null, LABP = [], SVGNS = 'http://www.w3.org/2000/svg';
// the step's channels by the ion they hit, likeliest first (the picked one before all)
function labLines(f) {
  if (NZ.labAt === f && NZ.lab) return NZ.lab;
  var out = {}, ev = labOn('events'), d = NZ.data, selB = d && NZ.sel >= 0 ? d.list[NZ.sel] : null;
  if (selB && selB.step !== f) selB = null;
  at(f).forEach(function (b) {
    var ch = chans()[b.ch], mine = b === selB;
    if (!ev && !mine) return;
    var wt = weightOf(b), lop = leakOp(ch);
    b.targets.forEach(function (ion) {
      (out[ion] || (out[ion] = [])).push({ t: callText(ch, b.probs) + ' ' + ch.name + (lop ? leakNote(b, ch, ion) : ''),
                                           c: 'nz-' + (OPCLS[ch.op] || 'd') + (mine ? ' sel' : ''), p: mine ? 2 : wt });
    });
  });
  for (var ion in out) out[ion].sort(function (x, y) { return y.p - x.p; });
  NZ.labAt = f; NZ.lab = out;
  return out;
}
function nbarShort(q) { return q ? String(Number(q.toPrecision(2))) : '0'; }
function nbarText(q) { return 'n̄ ' + nbarShort(q); }
// an ion's label: its n-bar, and when the model leaks, the chance it is leaked (`L`); `short`: the
// numbers alone
function labParts(m, short) {
  var out = [];
  if (m.q !== null) out.push(['nb', short ? nbarShort(m.q) : nbarText(m.q)]);
  if (m.lk) out.push(['lk', (short ? '' : 'L ') + leakText(m.lk)]);
  return out;
}
function labTxt(m, short) { return labParts(m, short).map(function (x) { return x[1]; }).join(' '); }
// THE n-bar ON EVERY ION'S HEAD (the user, 2026-12-04: "the n label must appear exactly on top of
// the head of each ion, no matter how we scale the window").  One label an ion, centred on its
// mark, its foot just above the head: above the ring a channel draws round it, and above the name
// written there if one is (the hardware or the qubit label).  It is the reader's label size
// (`labPx`).  Ions in a row closer than their labels are wide (a chain lying down) stack their
// labels up to NB_LINES lines, each still over its own ion; only where the lines are not enough do
// they shrink (the number alone first), never under NB_MIN_PX.  An ion with another right on its
// head (a chain upright) has its label beside it, on the left.  Where the stage is too cramped even
// so, the hottest ions keep theirs and the rest wait for room: no two labels ever write over each
// other.  The template lays the labels out again on every zoom, pan and resize (`ionLabels`), so
// a label never drifts off its ion.
//
// THE CHANNELS charged at the step go above: one block per place, as before.  Ions that sit
// together (a trap's chain, a few pixels apart) would write over each other, so they share a
// block: one line per channel, each starting with the ion's name; a lone ion's block needs no
// name.  Blocks that would still overlap are pushed up past the one in their way.  Sizes are
// screen pixels at any zoom.
var LAB_EVENTS = 3, LAB_BLOCK = 6, NB_MIN_PX = 5, NB_LINES = 3, NBT = {};
// the labels' size on screen: the template's, for every name on the stage (`setLabelSize`)
function labPx() { return (typeof HWL_PX === 'number' && HWL_PX > 0) ? HWL_PX : 11; }
// css px per drawing unit, as the browser draws the stage's view box
function userPx(svgEl) {
  var m = svgEl.getScreenCTM ? svgEl.getScreenCTM() : null;
  if (m && m.a) return Math.abs(m.a);
  return (svgEl.clientWidth || 1000) / ((typeof VB !== 'undefined' && VB && VB.w) || 1000);
}
function shown(e) { return !!e && e.getAttribute('display') !== 'none'; }
// the top of what is drawn on an ion's head, in drawing units: its mark, the ring round it, the
// name above it
function headTop(ion, p, cx, cy, r) {
  var top = cy - 1.08 * r;
  if (shown(p.n)) top = Math.min(top, cy - (parseFloat(p.n.getAttribute('r')) || 0) - 0.5 * (parseFloat(p.n.getAttribute('stroke-width')) || 0));
  if (shown(p.h)) top = Math.min(top, (parseFloat(p.h.getAttribute('y')) || cy) - 0.62 * (parseFloat(p.h.getAttribute('font-size')) || 0));
  var ql = typeof QLAB !== 'undefined' ? QLAB[ion] : null;
  if (shown(ql) && !(typeof QLAB_G !== 'undefined' && QLAB_G && !shown(QLAB_G)))
    top = Math.min(top, (parseFloat(ql.getAttribute('y')) || cy) - 0.82 * (parseFloat(ql.getAttribute('font-size')) || 0));
  return top;
}
function paintLabels() {
  var svgEl = document.getElementById('svg');
  if (!svgEl || !document.createElementNS || typeof IONP === 'undefined') return;
  var d = NZ.on ? data() : null, nb = !!d && labOn('nbar'), lkOn = !!d && !!d.leak && d.aligned && labOn('leak');
  var lines = d ? labLines(frame) : {}, LK = lkOn ? d.leak.after(frame) : null;
  if (!d || (!nb && !lkOn && !Object.keys(lines).length)) { if (LABG) LABG.setAttribute('display', 'none'); return; }
  if (!LABG) { LABG = document.createElementNS(SVGNS, 'g'); LABG.setAttribute('id', 'nzLabels'); svgEl.appendChild(LABG); }
  else if (LABG !== svgEl.lastChild) svgEl.appendChild(LABG);
  LABG.removeAttribute('display');
  var scale = userPx(svgEl), LAB_PX = labPx(), fs = LAB_PX / scale, ion;
  // every ion on the stage, and the top of its head
  var marks = [];
  for (ion in IONP) {
    var p = IONP[ion], c = p.c;
    if (!shown(c)) continue;
    var cx = parseFloat(c.getAttribute('cx')), cy = parseFloat(c.getAttribute('cy')), r = parseFloat(c.getAttribute('r')) || 4;
    marks.push({ ion: ion, x: cx, y: cy, r: r, head: headTop(ion, p, cx, cy, r) });
  }
  // THE n-bar, one label an ion, on its head
  var lab = [], used = {};
  marks.forEach(function (m) {
    m.top = m.head; m.q = nb ? nbar(m.ion) : null;
    var ai = LK ? d.run.ionIdx.get(m.ion) : undefined;
    m.lk = ai !== undefined && LK[ai] > 0 ? LK[ai] : 0;
    if (m.q !== null || m.lk) lab.push(m);
  });
  var EM = function (n) { return 0.62 * n + 0.35; };           // a label's width, in font sizes, for n characters
  var MINF = NB_MIN_PX / scale;
  // ROWS: ions on one line across (a chain lying down), left to right, cut into CLUSTERS where two
  // neighbours stand further apart than their labels are wide (theirs cannot meet)
  var rows = [], clusters = [];
  lab.slice().sort(function (a, b) { return a.y - b.y || a.x - b.x; }).forEach(function (m) {
    var row = rows.length ? rows[rows.length - 1] : null;
    if (row && Math.abs(row[0].y - m.y) < 0.5 * m.r) row.push(m); else rows.push([m]);
  });
  rows.forEach(function (row) {
    row.sort(function (a, b) { return a.x - b.x; });
    var cl = null;
    row.forEach(function (m, i) {
      var reach = i ? (EM(labTxt(m).length) + EM(labTxt(row[i - 1]).length)) / 2 * fs + 0.2 * fs : 0;
      if (!cl || m.x - row[i - 1].x > reach) { cl = []; clusters.push(cl); }
      cl.push(m);
    });
  });
  // a cluster at size f (the full text, or the number alone): each label on the lowest of NB_LINES
  // lines where it clears the labels already there, so it stays right over its own ion.  False if
  // the lines are not enough.  `last`: the stage is too small for them all even so (a cramped
  // window): the hottest ions are placed first and a label with no room left is not drawn (it
  // comes back as the stage grows), so no two labels ever write over each other
  function stack(cl, f, short, last) {
    var lines = [], order = cl.slice();
    if (last) order.sort(function (a, b) { return (b.q || 0) - (a.q || 0) || b.lk - a.lk || a.x - b.x; });
    for (var i = 0; i < order.length; i++) {
      var m = order[i], txt = labTxt(m, short), w = EM(txt.length) * f, lv = -1, l, k;
      var lo = m.x - w / 2 - 0.08 * f, hi = m.x + w / 2 + 0.08 * f;
      for (l = 0; l < NB_LINES && lv < 0; l++) {
        var on = lines[l] || [];
        for (k = 0; k < on.length; k++) if (lo < on[k][1] && on[k][0] < hi) break;
        if (k === on.length) lv = l;
      }
      if (lv < 0) { if (!last) return false; m.lv = -1; continue; }
      (lines[lv] || (lines[lv] = [])).push([lo, hi]); m.lv = lv; m.txt = txt; m.short = short; m.f = f;
    }
    return true;
  }
  // the reader's size if the lines hold it (the number alone before a smaller size: the colour
  // says it is n-bar), else smaller, never under NB_MIN_PX.  One foot for the cluster's lines (its
  // highest head), so a line never runs into the one above
  clusters.forEach(function (cl) {
    for (var f = fs; !(stack(cl, f, false) || stack(cl, f, true)); f *= 0.88)
      if (f * 0.88 <= MINF) { stack(cl, MINF, true, true); break; }
    var foot = Infinity;
    cl.forEach(function (m) { foot = Math.min(foot, m.head); });
    cl.forEach(function (m) { m.foot = foot; });
  });
  // where each label goes, in drawing units: its anchor, foot and size
  var put = [];
  lab.forEach(function (m) {
    if (m.lv < 0) return;                        // no room on this stage, at this zoom
    var f = m.f, txt = m.txt, short = m.short, x = m.x, y = m.foot - 0.22 * f - m.lv * 1.08 * f, side = false;
    // AN ION STACKED RIGHT OVER IT (a chain upright): the label between the two if it fits there
    // at the reader's size, more or less; else beside its head, on the left (the trap's own name
    // is written on its right)
    var up = null;
    for (var k = 0; k < marks.length; k++) {
      var o = marks[k];
      if (o !== m && o.y < m.y && Math.abs(o.x - m.x) < m.r && (!up || o.y > up.y)) up = o;
    }
    if (up && !m.lv) {
      var gap = m.foot - (up.y + up.r);
      if (gap >= 1.1 * 0.8 * f) f = Math.min(f, gap / 1.1), y = m.foot - 0.22 * f;
      else {
        var ring = IONP[m.ion].n, rr = shown(ring) ? Math.max(m.r, parseFloat(ring.getAttribute('r')) || 0) : m.r;
        f = m.f; txt = labTxt(m); short = false; side = true; x = m.x - rr - 0.3 * f; y = m.y + 0.33 * f;
      }
    }
    var w = EM(txt.length) * f;
    put.push({ m: m, f: f, txt: txt, short: short, x: x, y: y, side: side,
               box: [side ? x - w : x - w / 2, y - 0.78 * f, side ? x : x + w / 2, y + 0.06 * f] });
  });
  // never two labels over each other, nor over an ion: the hottest first, and one that would
  // land on a label already drawn waits for more room (a larger stage, a closer zoom)
  put.sort(function (a, b) { return (b.m.q || 0) - (a.m.q || 0) || b.m.lk - a.m.lk || a.x - b.x; });
  var kept = [];
  put.forEach(function (P) {
    var B = P.box;
    for (var k = 0; k < kept.length; k++) {
      var C = kept[k].box;
      if (B[0] < C[2] && C[0] < B[2] && B[1] < C[3] && C[1] < B[3]) return;
    }
    for (k = 0; k < marks.length; k++) {
      var o = marks[k];
      if (o !== P.m && B[0] < o.x + o.r && o.x - o.r < B[2] && B[1] < o.y + o.r && o.y - o.r < B[3]) return;
    }
    kept.push(P);
  });
  kept.forEach(function (P) {
    var m = P.m, t = NBT[m.ion];
    if (!t) { t = document.createElementNS(SVGNS, 'text'); t.setAttribute('class', 'nb'); t.setAttribute('data-ion', m.ion); NBT[m.ion] = t; }
    if (t.parentNode !== LABG) LABG.insertBefore(t, LABG.firstChild);
    if (t._key !== P.txt) {
      // the n-bar in its colour, the leak chance in the leak's
      t._key = P.txt;
      while (t.firstChild) t.removeChild(t.firstChild);
      labParts(m, P.short).forEach(function (x, k) {
        var ts = document.createElementNS(SVGNS, 'tspan');
        ts.setAttribute('class', x[0]);
        ts.textContent = (k ? ' ' : '') + x[1];
        t.appendChild(ts);
      });
    }
    t.setAttribute('text-anchor', P.side ? 'end' : 'middle');
    t.setAttribute('x', P.x); t.setAttribute('y', P.y); t.setAttribute('font-size', P.f);
    t.removeAttribute('display');
    used[m.ion] = 1;
    if (!P.side) m.top = P.y - 0.84 * P.f;      // the channels go above it
  });
  for (ion in NBT) if (!used[ion]) NBT[ion].setAttribute('display', 'none');
  // THE CHANNELS: every ion with one, and where its block starts (above the n-bar)
  var items = [];
  marks.forEach(function (m) {
    var ev = lines[m.ion] || [];
    if (!ev.length) return;
    var chars = 0;
    for (var e0 = 0; e0 < Math.min(ev.length, LAB_EVENTS); e0++) chars = Math.max(chars, ev[e0].t.length);
    items.push({ ion: m.ion, x: m.x, top: m.top, ev: ev, wpx: chars * 0.62 * LAB_PX });
  });
  // places: ions whose blocks would overlap across, on the same line, are one place
  items.sort(function (a, b) { return a.x - b.x; });
  var groups = [], lineH = 1.3 * LAB_PX / scale;
  items.forEach(function (it) {
    var g = null;
    for (var k = groups.length - 1; k >= 0 && k >= groups.length - 6; k--) {
      var last = groups[k].items[groups[k].items.length - 1];
      if ((it.x - last.x) * scale < Math.max(4 * LAB_PX, (it.wpx + last.wpx) / 2 + 6) && Math.abs(it.top - last.top) < lineH) { g = groups[k]; break; }
    }
    if (g) g.items.push(it); else groups.push({ items: [it] });
  });
  // each place's lines, top to bottom, likeliest first
  var blocks = groups.map(function (g) {
    var one = g.items.length === 1, evs = [], x = 0, top = Infinity;
    g.items.forEach(function (it) {
      x += it.x; top = Math.min(top, it.top);
      it.ev.forEach(function (e) { evs.push({ t: (one ? '' : it.ion + ': ') + e.t, c: e.c, p: e.p }); });
    });
    evs.sort(function (a, b) { return b.p - a.p; });
    var cap = one ? LAB_EVENTS : LAB_BLOCK, out = evs.slice(0, cap);
    if (evs.length > cap) out.push({ t: '+' + (evs.length - cap) + ' more', c: 'more' });
    var w = 0; out.forEach(function (l) { w = Math.max(w, l.t.length); });
    return { x: x / g.items.length, bottom: top - 0.2 * fs, lines: out, w: w * 0.62 * fs, h: out.length * 1.12 * fs,
             one: one ? g.items[0].ion : null, at: top - 0.2 * fs };
  });
  // pushed up past anything already in their way: a block placed before, an n-bar label, an ion
  // (a chain upright: the lower ion's block goes above the upper ion and its label)
  blocks.sort(function (a, b) { return b.bottom - a.bottom; });
  var placed = [], solid = [];
  kept.forEach(function (P) { solid.push({ x: (P.box[0] + P.box[2]) / 2, w: P.box[2] - P.box[0], bottom: P.box[3], h: P.box[3] - P.box[1] }); });
  marks.forEach(function (m) { solid.push({ x: m.x, w: 2 * m.r, bottom: m.y + m.r, h: 2 * m.r }); });
  blocks.forEach(function (b) {
    for (var guard = 0; guard < 40; guard++) {
      var hit = null, all = placed.concat(solid);
      for (var k = 0; k < all.length; k++) {
        var o = all[k];
        if (Math.abs(o.x - b.x) < (o.w + b.w) / 2 + 2 / scale && b.bottom > o.bottom - o.h - 1 / scale && b.bottom - b.h < o.bottom) { hit = o; break; }
      }
      if (!hit) break;
      b.bottom = hit.bottom - hit.h - 2 / scale;
    }
    // A LONE ION'S BLOCK PUSHED AWAY FROM IT says whose it is
    if (b.one && b.at - b.bottom > 0.5 * fs) b.lines = b.lines.map(function (l) {
      return l.c === 'more' ? l : { t: b.one + ': ' + l.t, c: l.c };
    });
    placed.push(b);
  });
  // draw: one pooled <text> per block, its lines as tspans
  for (var bi = 0; bi < placed.length; bi++) {
    var b = placed[bi], t2 = LABP[bi];
    if (!t2) { t2 = document.createElementNS(SVGNS, 'text'); t2.setAttribute('text-anchor', 'middle'); LABG.appendChild(t2); LABP[bi] = t2; t2._key = null; }
    var key = b.lines.map(function (l) { return l.c + '|' + l.t; }).join('\n');
    if (t2._key !== key) {
      t2._key = key;
      while (t2.firstChild) t2.removeChild(t2.firstChild);
      b.lines.forEach(function (l) { var ts = document.createElementNS(SVGNS, 'tspan'); ts.setAttribute('class', l.c); ts.textContent = l.t; t2.appendChild(ts); });
    }
    t2.setAttribute('font-size', fs);
    var kids = t2.childNodes, nK = kids.length;
    for (var j = 0; j < nK; j++) { kids[j].setAttribute('x', b.x); kids[j].setAttribute('y', b.bottom - (nK - 1 - j) * 1.12 * fs); }
    t2.removeAttribute('display');
  }
  for (var z = placed.length; z < LABP.length; z++) LABP[z].setAttribute('display', 'none');
}
function wireLabels() {
  [['nbar', 'tNzBar'], ['events', 'tNzEv'], ['leak', 'tNzLk']].forEach(function (kv) {
    var cb = document.getElementById(kv[1]);
    if (!cb) return;
    cb.checked = labOn(kv[0]);
    cb.onchange = function () { labSet(kv[0], cb.checked); NZ.labAt = -1; draw(); };
  });
}
// what an agent sets: either label, or both; returns what is shown
function labels(o) {
  if (o && typeof o === 'object') {
    if (o.nbar !== undefined) labSet('nbar', !!o.nbar);
    if (o.events !== undefined) labSet('events', !!o.events);
    if (o.leak !== undefined) labSet('leak', !!o.leak);
    NZ.labAt = -1;
    if (typeof draw === 'function') draw();
  }
  return { nbar: labOn('nbar'), events: labOn('events'), leak: labOn('leak') };
}

function heatLegend() {
  var t = thr(), stops = [0, t, 10 * t, 30 * t];
  return '<span class="nzlegend" title="n̄, the motional quanta an ion has gathered since it was last cooled; the gate threshold is ' +
         esc(nt(t)) + '"><i class="nzramp"></i>' + stops.map(function (v, i) {
           return '<span style="left:' + (i ? Math.round(100 * Math.log10(1 + v / t) / Math.log10(31)) : 0) + '%">' + esc(nt(v)) + '</span>';
         }).join('') + '</span>';
}
// THE TIMELINE'S HEAD: the step on screen's channels, the running total, and the heat colours.
// Not on the stage card: the card sits on the canvas, and a taller one covers the machine.
// Built once an evaluation, so the Follow menu stays open while the steps play; each step
// rewrites only its figures (`infoHTML`) and the ion followed.
function headHTML() {
  var d = NZ.data;
  if (!d) return '<div class="nzhead mut">noise: ' + esc(NZ.err || 'not computed') + '</div>';
  return '<div class="nzhead" title="expected faults: the sum of every channel’s probability, the number of errors one run is expected to suffer"><b>' +
    esc(noiseName()) + '</b> <span data-nz="info">' + infoHTML() + '</span><span class="grow"></span>' + followHTML() +
    ' <span class="mut">n̄</span> ' + heatLegend() + '</div>' + keyHTML();
}
function infoHTML() {
  var d = NZ.data, here = at(frame), sum = 0;
  here.forEach(function (b) { sum += amountOf(b); });
  var so = d.cum[Math.min(frame + 1, d.cum.length - 1)];
  return '<span class="mut">step ' + (frame + 1) + ':</span> ' + (here.length
    ? '<b>' + here.length + '</b> channel' + (here.length === 1 ? '' : 's') + ' <b>' + esc(nt(sum)) + '</b>'
    : 'no channel') + ' <span class="mut">&middot; so far</span> <b>' + esc(nt(so)) + '</b> <span class="mut">/ ' + esc(nt(d.total)) +
    ' expected faults' + (d.truncated ? ' (first ' + d.list.length.toLocaleString() + ' channels)' : '') + '</span>' +
    (d.leak && d.aligned ? ' <span class="mut">&middot; leaked now</span> <b class="nz-lk">' + esc(leakText(d.leak.total(frame))) + '</b> <span class="mut">ions expected</span>' : '');
}
// THE FOLLOW MENU: the hottest ion (the default), or any ion of the programme, by name
function natural(a, b) { return a.localeCompare(b, undefined, { numeric: true }); }
function followHTML() {
  var ions = NZ.data.run.ions.slice().sort(natural);
  return '<label class="nzfollow" data-hint="noise:follow" title="the ion the timeline follows: its lane on top and its n̄ curve; ' +
    'by default the hottest ion at the step on screen (the highest n̄), or any ion you choose">follow <select id="nzFollow">' +
    '<option value="">the hottest ion</option>' + ions.map(function (o) { return '<option value="' + esc(o) + '">' + esc(o) + '</option>'; }).join('') +
    '</select> <b data-nz="who"></b></label>';
}
function followWho(ion) {
  var d = NZ.data, ai = ion ? d.run.ionIdx.get(ion) : undefined, st = d.run.steps[Math.min(frame, d.run.steps.length - 1)];
  var a = st && (st.nbar1 || st.nbar0), v = a && ai !== undefined ? a[ai] : null;
  return ion ? (NZ.focus ? '' : ion + ' ') + (v === null ? '' : 'n̄ ' + nt(v)) : '';
}
// WHAT THE MARKS MEAN, in view while the mode is on: the reader is not left to guess
function keyHTML() {
  return '<div class="nzkey"><b>On the machine:</b> an ion\'s colour is its n̄ (the scale, right) · ' +
    '<span class="ringk"></span>a ring = a noise channel hits that ion at this step ' +
    '(<span class="nz-x">red X</span>, <span class="nz-z">violet Z, dashed</span>, <span class="nz-d">orange depolarizing</span>; thicker = likelier) · ' +
    '<b>✖</b> = one noise channel, a line of the noisy circuit: click one in a list to see it written over its ion, with its formula' +
    (NZ.data && NZ.data.leak ? ' · <b>leakage</b>: <span class="nz-lk">magenta ✖ a leak</span>, <span class="nz-rp">green ↺ a repump</span>, ' +
      '<span class="nz-lp">amber ✖ the partner of a leaked ion</span> (dotted rings: they act only on a leak); ' +
      '<span class="nz-lk">L</span> = the chance the ion is out of the qubit now' : '') + '</div>';
}

// ------------------------------------------------------------------ the timeline

function stepOps(st, ion) { return st.ops.filter(function (o) { return o.ions.indexOf(ion) >= 0; }); }
// THE ION THE TIMELINE FOLLOWS (the user, 2026-12-04: "user should be able to choose which qubit
// they want to follow; by default, always follow the hottest one").  The reader's choice
// (`NZ.focus`, the Follow menu or a lane's name), else the hottest ion at the step on screen: the
// highest n-bar after it, the heat the noise model charges a gate for.  On a tie (a gate's two
// ions) the one followed so far keeps the lane; with every ion cold (just cooled) the first ion
// operated from here on.
function hottest(run) {
  var st = run.steps[Math.min(frame, run.steps.length - 1)], nb = st && (st.nbar1 || st.nbar0), best = null, top = 0;
  if (nb) run.ions.forEach(function (ion) {
    var ai = run.ionIdx.get(ion), v = ai === undefined ? 0 : nb[ai];
    if (v > top) { top = v; best = ion; }
  });
  var was = NZ.hot && run.ionIdx.has(NZ.hot) && nb ? nb[run.ionIdx.get(NZ.hot)] : -1;
  if (best && was >= top) best = NZ.hot;                         // a tie: the one already followed
  if (!best) {
    if (NZ.hot && run.ionIdx.has(NZ.hot)) best = NZ.hot;
    for (var s = frame; s < Math.min(run.steps.length, frame + 40) && !best; s++) {
      var os = run.steps[s].ops;
      for (var k = 0; k < os.length && !best; k++) if (os[k].kind !== 'move' && os[k].kind !== 'cool' && os[k].kind !== 'swap' && os[k].ions.length) best = os[k].ions[0];
    }
    if (!best && run.ions.length) best = run.ions[0];
  }
  NZ.hot = best;
  return best;
}
function followed(run) { return NZ.focus && run.ionIdx.has(NZ.focus) ? NZ.focus : hottest(run); }
// the ions the lanes show: the one followed, then whoever shares a two-ion gate or a physical
// swap with it in the window
function laneIons(run, a, b) {
  var focus = followed(run);
  var out = focus ? [focus] : [];
  for (var j = a; j < b && out.length < LANES; j++) {
    run.steps[j].ops.forEach(function (o) {
      if ((o.kind === 'gate2' || o.kind === 'swap') && o.ions.indexOf(focus) >= 0)
        o.ions.forEach(function (x) { if (out.indexOf(x) < 0 && out.length < LANES) out.push(x); });
    });
  }
  return out;
}
var LANE_H = 28, LEFT = 58, TOP = 34, PLOT_H = 46, LANES = 3;
function shortWindow() { return typeof innerHeight === 'number' && innerHeight > 0 && innerHeight < 900; }
function tlSVG(W) {
  var d = NZ.data, run = d.run, F = run.steps.length;
  var N = Math.max(6, Math.min(36, Math.floor((W - LEFT - 12) / 30)));
  var a = Math.max(0, Math.min(frame - Math.floor(N * 0.4), F - N)), b = Math.min(F, a + N);
  var cw = (W - LEFT - 12) / Math.max(1, b - a);
  var tight = shortWindow();
  LANES = tight ? 2 : 3; PLOT_H = tight ? 30 : 46; TOP = tight ? 28 : 34; LANE_H = tight ? 25 : 28;
  var ions = laneIons(run, a, b), focus = ions[0];
  var LK_H = d.leak && d.aligned && focus !== undefined ? (tight ? 18 : 24) : 0;
  var H = TOP + ions.length * LANE_H + 14 + PLOT_H + LK_H + (tight ? 8 : 26);
  var X = function (j) { return LEFT + (j - a) * cw; }, Y = function (li) { return TOP + li * LANE_H + LANE_H / 2; };
  var h = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '">',
           '<defs><pattern id="nzHatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
           '<line x1="0" y1="0" x2="0" y2="5" class="nzhatch"/></pattern></defs>'];
  var j, li;
  // columns: the step on screen, cooling, and a click target each
  for (j = a; j < b; j++) {
    var st = run.steps[j];
    if (j === frame) h.push('<rect class="nzcur" x="' + px2(X(j)) + '" y="4" width="' + px2(cw) + '" height="' + (H - 8) + '"/>');
    // (a background cooling is drawn on the lanes of its ions, below: it lasts over many columns)
    if (st.kind === 'cool' && st.resets) h.push('<rect class="nzcool" x="' + px2(X(j) + 1) + '" y="' + (TOP - 4) + '" width="' + px2(cw - 2) + '" height="' + (ions.length * LANE_H + 4) + '"><title>cool: n̄ back to 0</title></rect>');
    h.push('<text class="nzcol" x="' + px2(X(j) + cw / 2) + '" y="' + (tight ? 11 : 14) + '">' + (j + 1) + '</text>');
  }
  // lanes
  ions.forEach(function (ion, li2) {
    var y = Y(li2), ai = run.ionIdx.get(ion);
    h.push('<text class="nzlane' + (li2 ? '' : ' nzfocus') + '" x="' + (LEFT - 6) + '" y="' + (y + 4) + '" data-ion="' + esc(ion) + '">' + esc(ion) + '</text>');
    h.push('<line class="nzwire" x1="' + LEFT + '" y1="' + y + '" x2="' + (W - 10) + '" y2="' + y + '"/>');
    for (var jj = a; jj < b; jj++) {
      var s2 = run.steps[jj], ops = stepOps(s2, ion), x0 = X(jj), xm = x0 + cw / 2;
      var placed = s2.pos0 && ai !== undefined && s2.pos0[ai] >= 0;
      // A BACKGROUND COOLING (docs/tsir.md), on the lane of each ion it cools: from the column of
      // the cooling, through every step that runs under it, to the barrier where it takes effect
      var bgc = s2.background;
      if (bgc && bgc.ions.indexOf(ion) >= 0) {
        var bgt = bgc.role === 'closes'
          ? 'the background cooling ends here: the clock waited ' + nt(bgc.waited) + ' µs, the cooling lasted ' + nt(bgc.lasted) + ' µs, n̄ back to 0'
          : bgc.role === 'opens' ? 'cool in background: the next steps run while it lasts; n̄ back to 0 at the barrier that closes it'
          : 'still being cooled in the background: n̄ back to 0 at the barrier that closes it';
        h.push('<rect class="nzcool" x="' + px2(x0 + (bgc.role === 'opens' ? 1 : 0)) + '" y="' + (y - LANE_H / 2 + 2) + '" width="' + px2(cw - (bgc.role === 'under' ? 0 : 1)) + '" height="' + (LANE_H - 4) + '"><title>' + esc(bgt) + '</title></rect>');
      }
      if (!ops.length && placed && s2.dt > 0 && s2.kind !== 'cool') {
        h.push('<rect class="nzidle" x="' + px2(x0 + 1) + '" y="' + (y - 5) + '" width="' + px2(cw - 2) + '" height="10"><title>idle ' + esc(nt(s2.dt)) + ' µs</title></rect>');
      }
      ops.forEach(function (o) {
        var bw = Math.min(cw - 6, 26), bx = xm - bw / 2;
        if (o.kind === 'move') {
          var ent = (o.entails || []).join('+') || 'shuttle', jn = o.path.slice(1, -1).some(function (nd) { return (run.degs[nd] || 0) >= 3; });
          h.push('<rect class="nzmove" x="' + px2(x0 + 2) + '" y="' + (y - 3) + '" width="' + px2(cw - 4) + '" height="6"><title>' + esc(ent) + ': ' + esc(o.path.join(' → ')) + '</title></rect>');
          if (jn) h.push('<rect class="nzjn" x="' + px2(xm - 4) + '" y="' + (y - 4) + '" width="8" height="8"/>');
          if (li2 === 0 && cw >= 36) h.push('<text class="nzsub" x="' + px2(xm) + '" y="' + (y + 15) + '">' + esc(ent.length > 12 ? ent.slice(0, 11) + '…' : ent) + '</text>');
        } else if (o.kind === 'swap') {
          var other = o.ions[0] === ion ? o.ions[1] : o.ions[0], ol = ions.indexOf(other);
          if (ol > li2) h.push('<path class="nzswap" d="M' + px2(bx) + ' ' + y + ' L' + px2(bx + bw) + ' ' + Y(ol) + ' M' + px2(bx) + ' ' + Y(ol) + ' L' + px2(bx + bw) + ' ' + y + '"><title>physical swap ' + esc(o.ions.join(' ↔ ')) + ': two neighbours of one chain exchange places</title></path>');
          else if (ol < 0) h.push('<text class="nzswapx" x="' + px2(xm) + '" y="' + (y + 4) + '">✕<title>physical swap with ' + esc(other) + '</title></text>');
        } else if (o.kind === 'cool') {
          // drawn as the column
        } else {
          var lab = o.kind === 'gate2' ? (o.gate || 'MS') : o.kind === 'measure' ? 'M' : o.kind === 'reset' ? '|0⟩' : (o.gate || '1Q');
          h.push('<rect class="nzbox' + (o.gate === 'VZ' ? ' nzvirt' : '') + '" x="' + px2(bx) + '" y="' + (y - 9) + '" width="' + px2(bw) + '" height="18" rx="3"><title>' + esc(o.label()) + '</title></rect>');
          h.push('<text class="nzboxt" x="' + px2(xm) + '" y="' + (y + 4) + '">' + esc(lab.length > 4 ? lab.slice(0, 4) : lab) + '</text>');
          if (o.kind === 'gate2' && li2 === 0) {
            var pl = ions.indexOf(o.ions[0] === ion ? o.ions[1] : o.ions[0]);
            if (pl > 0) h.push('<line class="nzlink" x1="' + px2(xm) + '" y1="' + (y + 9) + '" x2="' + px2(xm) + '" y2="' + (Y(pl) - 9) + '"/>');
          }
        }
      });
      // a rise in n-bar this step beyond the steady background (transport, a junction, a swap):
      // the background heats every placed ion every step, and is the curve's slope below
      if (ai !== undefined && s2.nbar0 && s2.nbar1 && s2.kind !== 'cool' && !s2.resets) {
        var dn = s2.nbar1[ai] - s2.nbar0[ai], ex = dn - (placed ? (run.anomalousPerUs || 0) * s2.dt : 0);
        if (ex > 1e-6) {
          h.push('<path class="nzheat" d="M' + px2(x0 + cw - 9) + ' ' + (y - 9) + ' l4 -7 l4 7 z"><title>Δn̄ = ' + esc(nt(dn)) + ' (n̄ ' + esc(nt(s2.nbar0[ai])) + ' → ' + esc(nt(s2.nbar1[ai])) + ')</title></path>');
          if (jj === frame && cw >= 40) h.push('<text class="nzheatt" x="' + px2(x0 + cw - 5) + '" y="' + (y - 18) + '">Δn̄ ' + esc(nt(dn)) + '</text>');
        }
      }
    }
  });
  // every Pauli channel, on the ion it hits: before its operation on the left, after on the right
  for (j = a; j < b; j++) {
    at(j).forEach(function (bk) {
      var ch = chans()[bk.ch];
      bk.targets.forEach(function (ion) {
        li = ions.indexOf(ion);
        if (li < 0) return;
        var x = X(j) + (ch.when === 'before' ? 5 : cw - 5), y = Y(li) - 12;
        h.push('<text class="nzerr nz-' + (OPCLS[ch.op] || 'd') + '" x="' + px2(x) + '" y="' + (y + 4) + '">' + glyph(ch) + '<title>' + esc(callText(ch, bk.probs) + ' — ' + ch.name + ', ' + (ch.when === 'before' ? 'before' : 'after') + ' step ' + (j + 1) + (leakOp(ch) ? leakNote(bk, ch, ion) : '')) + '</title></text>');
      });
    });
  }
  // the step on screen's largest channel on the first ion, written out (the rest are in the column)
  var mine = frame >= a && frame < b ? at(frame).filter(function (x) { return x.targets.indexOf(focus) >= 0; }) : [];
  if (mine.length) {
    var big = mine.reduce(function (x, y) { return y.p > x.p ? y : x; }), bch = chans()[big.ch];
    var lx = Math.min(W - 12, Math.max(LEFT + 4, X(frame) + cw / 2));
    h.push('<text class="nzlab nz-' + (OPCLS[bch.op] || 'd') + '" x="' + px2(lx) + '" y="' + (tight ? 20 : 23) + '">' + esc(bch.op + ' ' + nt(big.p)) +
           (mine.length > 1 ? ' +' + (mine.length - 1) : '') + '</text>');
  }
  // the focus ion's n-bar against the gate threshold
  if (focus !== undefined) {
    var ai2 = run.ionIdx.get(focus), y0 = TOP + ions.length * LANE_H + 14, y1 = y0 + PLOT_H, top = thr() * 1.5;
    for (j = a; j < b; j++) { var sj = run.steps[j]; if (sj.nbar0 && sj.nbar1) top = Math.max(top, sj.nbar0[ai2], sj.nbar1[ai2]); }
    var Yv = function (v) { return y1 - (v / top) * (PLOT_H - 6); }, pts = [];
    for (j = a; j < b; j++) {
      var sk = run.steps[j];
      if (!sk.nbar0 || !sk.nbar1) continue;
      pts.push(px2(X(j)) + ',' + px2(Yv(sk.nbar0[ai2])));
      pts.push(px2(X(j) + cw) + ',' + px2(Yv(sk.nbar1[ai2])));
    }
    h.push('<line class="nzaxis" x1="' + LEFT + '" y1="' + y1 + '" x2="' + (W - 10) + '" y2="' + y1 + '"/>' +
           '<text class="nzcol" x="' + (LEFT + 2) + '" y="' + (y0 + 4) + '" style="text-anchor:start">' + esc(nt(top)) + '</text>');
    if (pts.length) h.push('<polygon class="nzarea" points="' + px2(X(a)) + ',' + y1 + ' ' + pts.join(' ') + ' ' + px2(X(b)) + ',' + y1 + '"/>' +
                           '<polyline class="nztrace" points="' + pts.join(' ') + '"/>');
    h.push('<line class="nzthr" x1="' + LEFT + '" y1="' + px2(Yv(thr())) + '" x2="' + (W - 10) + '" y2="' + px2(Yv(thr())) + '"/>' +
           '<text class="nzthrt" x="' + (W - 12) + '" y="' + px2(Yv(thr()) - 3) + '">gate threshold: n̄ ' + esc(nt(thr())) + ' gathered since cooled</text>');
    h.push('<text class="nzlane" x="' + (LEFT - 6) + '" y="' + (y0 + 12) + '">n̄ ' + esc(focus) + '</text>');
    // THE CHANCE IT IS LEAKED, under its n-bar: a step line over the window, on its own scale
    if (LK_H) {
      var ly0 = y1 + 4, ly1 = ly0 + LK_H - 6, lv = [], lmax = 0;
      d.leak.walk(a, b, function (st3, s3) { var v3 = s3[ai2]; lv.push(v3); if (v3 > lmax) lmax = v3; });
      var LYv = function (v) { return ly1 - (lmax > 0 ? v / lmax : 0) * (ly1 - ly0); }, lp = [], prevL = a > 0 ? d.leak.after(a - 1)[ai2] : 0;
      for (j = a; j < b; j++) { lp.push(px2(X(j)) + ',' + px2(LYv(prevL))); prevL = lv[j - a]; lp.push(px2(X(j)) + ',' + px2(LYv(prevL)), px2(X(j) + cw) + ',' + px2(LYv(prevL))); }
      h.push('<line class="nzaxis" x1="' + LEFT + '" y1="' + ly1 + '" x2="' + (W - 10) + '" y2="' + ly1 + '"/>' +
             '<polyline class="nzleakt" points="' + lp.join(' ') + '"/>' +
             '<text class="nzlane nz-lk" x="' + (LEFT - 6) + '" y="' + (ly1 - 1) + '">L ' + esc(focus) + '</text>' +
             '<text class="nzthrt nz-lk" x="' + (W - 12) + '" y="' + (ly0 + 6) + '">leaked: ' + esc(leakText(frame >= a && frame < b ? lv[frame - a] : d.leak.after(frame)[ai2])) +
             ' now, up to ' + esc(leakText(lmax)) + ' here</text>');
    }
    // where a two-ion gate reads it
    for (j = a; j < b; j++) {
      run.steps[j].ops.forEach(function (o) {
        if (o.kind !== 'gate2' || o.ions.indexOf(focus) < 0) return;
        var bk = at(j).filter(function (x) { return chans()[x.ch].op === 'DEPOLARIZE2' && x.targets.indexOf(focus) >= 0; })[0];
        h.push('<circle class="nzgate" cx="' + px2(X(j) + cw / 2) + '" cy="' + px2(Yv(run.steps[j].nbar0[ai2])) + '" r="3.5"><title>' +
               esc((o.gate || 'MS') + ' reads n̄ = ' + nt(run.steps[j].nbar0[ai2]) + (bk ? '; p₂Q = ' + nt(bk.p) : '')) + '</title></circle>');
      });
    }
    if (!tight) h.push('<text class="nznote" x="' + LEFT + '" y="' + (y1 + LK_H + 16) + '">✖ Pauli channel (red X, violet Z, orange depolarizing' +
                       (LK_H ? '; magenta a leak, green ↺ a repump, amber the partner of a leaked ion' : '') +
                       ') · ▲ n̄ rises · orange bar: transport · hatched: idle · blue: cooling · one column per instruction, not to scale</text>');
  }
  // the click targets last, on top
  for (j = a; j < b; j++) h.push('<rect class="nzhit" data-step="' + j + '" x="' + px2(X(j)) + '" y="0" width="' + px2(cw) + '" height="' + (H - (tight ? 4 : 22)) + '"/>');
  h.push('</svg>');
  return { svg: h.join(''), a: a, b: b, ions: ions, height: H };
}
// the "leaked" box of the transport bar: only on a page whose noise model leaks
function leakBox() {
  var cb = document.getElementById('tNzLk'), l = cb && cb.parentNode;
  if (l && l.style) l.style.display = NZ.data && NZ.data.leak ? '' : 'none';
}
function paintTimeline(force) {
  leakBox();
  var box = document.getElementById('nTime');
  if (!box) return null;
  if (!NZ.on || !NZ.data) { box.innerHTML = NZ.on ? headHTML() : ''; NZ.tlHead = null; return null; }
  if (NZ.tlHead !== NZ.data || !box.querySelector('[data-nz="tl"]')) {
    box.innerHTML = headHTML() + '<div data-nz="tl"></div>';
    NZ.tlHead = NZ.data; force = true;
    var sel = document.getElementById('nzFollow');
    if (sel) sel.onchange = function () { focus(sel.value || null); };
  }
  var W = Math.max(360, box.clientWidth || 900), key = frame + '|' + W + '|' + NZ.focus;
  if (!force && NZ.tlKey === key) return NZ.tl;
  NZ.tlKey = key;
  NZ.tl = tlSVG(W);
  var info = box.querySelector('[data-nz="info"]');
  info.innerHTML = infoHTML(); info.title = info.textContent;   // whole, where a narrow dock cuts it short
  box.querySelector('[data-nz="tl"]').innerHTML = NZ.tl.svg;
  var s2 = document.getElementById('nzFollow'), who = box.querySelector('[data-nz="who"]');
  if (s2 && s2.value !== (NZ.focus || '')) s2.value = NZ.focus || '';
  if (who) who.textContent = followWho(NZ.tl.ions[0]);
  return NZ.tl;
}
function tlClick(ev) {
  var t = ev && ev.target, id = t && t.getAttribute && t.getAttribute('data-ion');
  if (id) { focus(id); return; }
  var s = t && t.getAttribute && t.getAttribute('data-step');
  if (s !== null && s !== undefined && s !== '') seek(parseInt(s, 10));
}

// ------------------------------------------------------------------ the mode

function cursor(force) {
  if (!NZ.on) return;
  // an edit replaced the evaluation (or undid back to the shipped one): read it again
  var ED = globalThis.EDITOR, s = ED && ED.noiseSession ? ED.noiseSession() : null;
  if (s !== NZ.sess) { compute(true); fillList(); force = true; srcRelist(); }
  if (NZ.list) {
    var d = NZ.data, row = d && frame < d.rowOf.length ? d.rowOf[frame] : -1;
    NZ.list.setCursor(row);
    if (force && row >= 0 && NZ.list.follow) NZ.list.scrollToRow(row, CENTRE);
  }
  paintWhy();
  paintTimeline(false);
}
function setOn(on) {
  on = on === undefined ? !NZ.on : !!on;
  NZ.on = on;
  document.body.setAttribute('data-noise', on ? '1' : '0');
  var b = document.getElementById('tNoise');
  if (b) { b.className = 'tgl noisy' + (on ? ' on' : ''); b.setAttribute('aria-pressed', on ? 'true' : 'false');
           b.textContent = on ? 'Leave noisy mode' : 'Noisy mode'; }
  var menu = document.getElementById('mode');
  if (on) {
    if (menu && NZ.colour === undefined) { NZ.colour = menu.value; menu.value = 'heat'; }
    compute(false);
    // the Program column shows the noise; leaving the mode gives it back what it showed
    if (typeof PROG_VIEW !== 'undefined' && PROG_VIEW !== 'noise') NZ.was = PROG_VIEW;
    setProgView('noise');
    fillList();
    srcRelist();
    cursor(true);
  } else {
    if (menu && NZ.colour !== undefined) { menu.value = NZ.colour; NZ.colour = undefined; }
    if (typeof PROG_VIEW !== 'undefined' && PROG_VIEW === 'noise') setProgView(NZ.was || 'hw');
    NZ.sel = -1;
    srcRelist();
    paintTimeline(true);
  }
  if (typeof sizeStage === 'function') sizeStage();
  draw();
  return state();
}
// the timeline's ion: one by name (pinned), or the hottest at every step (`'hottest'` or none)
function focus(ion) {
  NZ.focus = ion && ion !== 'hottest' ? String(ion) : null;
  NZ.tlKey = '';
  paintTimeline(true);
  return { follow: NZ.focus || 'hottest', ion: NZ.tl && NZ.tl.ions.length ? NZ.tl.ions[0] : null };
}
// one channel by its index in the lists (what a list row holds)
function booking(v) {
  var d = NZ.on ? data() : null, b = d && d.list[v];
  if (!b) return null;
  var ch = chans()[b.ch];
  return { step: b.step, p: b.p, probs: b.probs.slice(), channel: ch.name, op: ch.op, targets: b.targets.slice(), when: ch.when };
}
// what an agent or a test reads: the mode, and the step on screen with every channel charged there
function state() {
  var d = NZ.on ? data() : null;
  var out = { on: NZ.on, noise: noiseName(), error: NZ.err || null, frame: frame, labels: labels() };
  if (!d) return out;
  var sr = srcRows();
  out.source_rows = sr ? sr.rows.length : null;
  out.channels = d.list.length; out.expected_faults = d.total; out.truncated = d.truncated; out.ms = d.ms;
  out.so_far = d.cum[Math.min(frame + 1, d.cum.length - 1)];
  out.lines = {}; d.lines.forEach(function (k, i) { var t = 0; for (var j = 0; j < d.lineStep[i].length; j++) t += d.lineStep[i][j]; out.lines[k] = t; });
  out.timeline = NZ.tl ? { from: NZ.tl.a, to: NZ.tl.b, ions: NZ.tl.ions } : null;
  out.focus = NZ.tl && NZ.tl.ions.length ? NZ.tl.ions[0] : NZ.focus;
  out.follow = NZ.focus || 'hottest';
  // a model that leaks: the ions expected out of the qubit after the step on screen, and the likeliest
  if (d.leak && d.aligned) {
    var Lf = d.leak.after(frame), top = [];
    d.run.ions.forEach(function (ion, i) { if (Lf[i] > 0) top.push([ion, Lf[i]]); });
    top.sort(function (x, y) { return y[1] - x[1]; });
    out.leak = { expected_leaked: d.leak.total(frame), likeliest: top.slice(0, 5) };
  } else out.leak = null;
  return out;
}
// every channel charged at a step (the one on screen by default), each with its formula and the
// values it read
function bookingsAt(step) {
  if (!NZ.on) setOn(true);
  var s = step === undefined || step === null ? frame : Number(step);
  return at(s).map(function (b) {
    var ch = chans()[b.ch], ins = [];
    try { ins = inputsOf(NZ.data.e, ch, b.env); } catch (err) { ins = []; }
    return { channel: ch.name, op: ch.op, p: b.p, probs: b.probs.slice(), targets: b.targets.slice(), when: ch.when, step: b.step,
             formula: ch.probs.map(function (t) { return EV.formulaText(t); }).join(', '), inputs: ins.map(function (x) { return [x.text, x.valueText]; }),
             expected_faults: amountOf(b), lines: b.lines.map(function (l) { return l.slice(); }), source: ch.source || '',
             // a leakage channel: each target's chance of being leaked just before it, and (a repump,
             // a partner's error) the chance it acts at all
             leaked_before: b.leak ? Array.from(b.leak) : null, acts: leakOp(ch) ? weightOf(b) : b.p };
  });
}

globalThis.NOISE = { on: function () { return NZ.on; }, ring: ring, cursor: cursor,
                     focus: focus, set: setOn, state: state, bookingsAt: bookingsAt, paint: paintTimeline,
                     nbar: nbar, labels: paintLabels, setLabels: labels, srcRow: srcRow, srcRowCls: srcRowCls,
                     pickChannel: pickChannel, booking: booking,
                     resize: function () { if (NZ.list) { NZ.list.measure(); NZ.list.paint(true); } NZ.tlKey = ''; paintTimeline(true); },
                     relist: function () { if (NZ.on) { compute(true); fillList(); srcRelist(); cursor(true); } } };
wireLabels();
var tb = document.getElementById('tNoise');
if (tb) tb.onclick = function () { setOn(); };
var tl = document.getElementById('nTime');
if (tl) tl.onclick = tlClick;
})();
