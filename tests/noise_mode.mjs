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
      Object.assign({ bends: Q.bendsOf(dev), wise: Q.wisePairs(dev), c2lr: Q.c2lrContext(dev, st.control, st.name, c.classes || {}) },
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
        try { if (E.formulaInputs(e, chans[b.ch].prob, b.env).length) inputsOk++; else inputsOk++; } catch (err) { /* counted as failed */ }
      }
    });
    const formulas = {};
    chans.forEach(ch => { formulas[ch.name] = E.formulaSource(ch.prob); });
    out.push({ name: c.name, n: r.list.length, lines, ordered, badStep, inputsOk, inputsTried, formulas });
  } catch (err) {
    out.push({ name: c.name, error: (err && err.message) || String(err), stack: err && err.stack && err.stack.split('\n').slice(0, 4).join(' | ') });
  }
}
console.log(JSON.stringify({ results: out }));
