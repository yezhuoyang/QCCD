// The JS half of tests/test_noise_mode.py: the Noise mode's bookings, without a browser.
//
//   node tests/noise_mode.mjs <cases.json>   ->  one JSON line on stdout
//
// The cases are tests/test_eval_parity.py's (a machine's calls, the page's frames and model, the
// evaluation payload).  For each, the page's interpreter (qccd/viz/js/evaluate.js) books every
// channel of the noise model one by one (`noiseBookings`, what the Noise mode lists and draws);
// this reports their sums by budget line, how many places each line has, whether they come in the
// programme's order, every channel's formula as source text, and whether the values each booking's
// formula reads can be listed.
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, '..');
const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
for (const f of ['qccd/viz/js/edit.js', 'qccd/viz/engine.js', 'qccd/viz/js/evaluate.js']) {
  new Function(fs.readFileSync(path.join(root, f), 'utf8'))();
}
const Q = globalThis.QCCD;
Q.setSchema(cases.schema_blob);
if (globalThis.QCCDEdit && cases.schema_blob.bounds) globalThis.QCCDEdit.setBounds(cases.schema_blob.bounds);
Q.setTemplates(cases.templates, cases.template_default);
const E = Q.evaluation;
const out = [];
for (const c of cases.cases) {
  try {
    const st = Q.applyProgram(c.calls).ok, dev = st.device;
    const m = Q.makeModel(st.primitives, Q.degrees(dev), Q.cornerEndpoints(dev), dev.segments,
      Object.assign({ bends: Q.bendsOf(dev), c2lr: Q.c2lrContext(dev, st.control, st.name, c.classes || {}) },
                    c.model, { policy: { table: c.clock, objective: 'fastest' } }));
    m._pair = Q.pairIndex(dev);
    const s = E.session(c.payload, c.frames, c.loops, m, c.classes || {}, dev,
      { control: st.control, budget: st.budget, primitives: st.primitives, species: st.species }, { closedLoops: c.closed_loops });
    const e = s.evaluator(), chans = c.payload.channels;
    const r = E.noiseBookings(e, chans);
    const lines = {};
    let ordered = true, inputsOk = 0, inputsTried = 0, prev = -2, badStep = 0;
    const F = e.run.steps.length;
    r.list.forEach((b, i) => {
      if (b.step < prev) ordered = false;
      prev = b.step;
      if (b.step < -1 || b.step >= F) badStep++;
      for (const [k, v] of b.lines) { const l = lines[k] || (lines[k] = { faults: 0, places: 0 }); l.faults += v; l.places += 1; }
      if (i % 7 === 0 && inputsTried < 300) {
        inputsTried++;
        try { chans[b.ch].probs.forEach(t => E.formulaInputs(e, t, b.env)); inputsOk++; } catch (err) { /* counted as failed */ }
      }
    });
    const formulas = {};
    chans.forEach(ch => { formulas[ch.name] = ch.probs.map(t => E.formulaSource(t)); });
    // the chance each ion is leaked (a model that leaks): every leakage booking marked with its
    // ions' chances, each a probability; at every repump, the chances after its step (what
    // tests/test_noise_mode.py holds to the sampled circuit); and after() agreeing with the walk
    let leak = null;
    const t = E.leakTrack(e.run, r.list, chans);
    if (t) {
      const kinds = new Set(['LEAKAGE', 'REPUMP', 'LEAKAGE_PARTNER']);
      let unmarked = 0, outside = 0, mismatch = 0;
      const rp = new Set(), snaps = [], at = {};
      r.list.forEach(b => {
        const op = chans[b.ch].op;
        if (!kinds.has(op)) return;
        if (!b.leak) unmarked++; else for (const v of b.leak) if (!(v >= 0 && v <= 1)) outside++;
        if (op === 'REPUMP') rp.add(b.step);
      });
      t.walk(0, F, (st, s) => {
        if (rp.has(st)) { const o = {}; e.run.ions.forEach((ion, i) => { o[ion] = s[i]; }); snaps.push(o); }
        if (st % 13 === 0 || st === F - 1) at[st] = Array.from(s);
      });
      for (const k of Object.keys(at).map(Number).reverse()) {
        const a = t.after(k);
        for (let i = 0; i < a.length; i++) if (a[i] !== at[k][i]) mismatch++;
      }
      leak = { unmarked, outside, mismatch, snaps, repumps: rp.size, total: t.total(F - 1) };
    }
    out.push({ name: c.name, n: r.list.length, lines, ordered, badStep, inputsOk, inputsTried, formulas, leak });
  } catch (err) {
    out.push({ name: c.name, error: (err && err.message) || String(err), stack: err && err.stack && err.stack.split('\n').slice(0, 4).join(' | ') });
  }
}
console.log(JSON.stringify({ results: out }));
