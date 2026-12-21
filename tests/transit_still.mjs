// A STEP IN WHICH NOBODY MOVES IS PLACED ONCE: node tests/transit_still.mjs
//
// `Transit.place` keeps its answer for a step with no path, no swap and no C2LR shift, and
// gives it again for every instant of that step.  This harness pins the three things that
// must stay true for that to be a saving and not a change:
//
//   same     the kept answer is, number for number, what a transit that keeps nothing places,
//            at every instant asked for and with `rest` either way;
//   follows  when the caller's geometry moves under the same step (the editor drags a trap),
//            the next answer is at the new place;
//   moving   a step in which one ion does move is never taken for a still one.
//
// It prints one JSON object; `tests/test_transit_parity.py` reads it.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
new Function(readFileSync(join(here, "..", "qccd", "viz", "js", "transit.js"), "utf8"))();

// a small deterministic generator: the scenario must be the same on every run
let seed = 20261221;
function rnd() { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; }

const PITCH = 0.3, TRAPS = 40;
const nodes = {}, axis = {};
for (let i = 0; i < TRAPS; i++) {
  nodes["N" + i] = [(i % 8) * 4 + rnd(), Math.floor(i / 8) * 4 + rnd()];
  const a = rnd() * Math.PI; axis["N" + i] = [Math.cos(a), Math.sin(a)];
}
function transit() {
  return new globalThis.QCCDTransit.Transit({
    pos: (id) => nodes[id] || null,
    axis: (id) => axis[id] || [1, 0],
    site: (id) => id,
    slotOffsets: (id, k) => {
      const off = [];
      for (let j = 0; j < k; j++) off.push((j - (k - 1) / 2) * PITCH);
      return { off, pitch: PITCH };
    },
    bow: 0.5, span: () => 1.2, across: () => 0.2, rail: 0.1,
  });
}

// 120 ions, one to five in a trap, and one step that only acts on them where they are
const pos = {};
for (let q = 0; q < 120; q++) pos["q" + q] = "N" + Math.floor(rnd() * TRAPS);
const still = { before: pos, pos: pos, paths: {}, c2lr: null, swaps: null };
const order = transit().slotOrder([still]);
const ask = (T, step, t, rest) =>
  T.place({ before: step.before, pos: step.pos, paths: step.paths, c2lr: null, swaps: null,
            t: t, rest: rest, ordStart: order[0], ordEnd: order[0] });
const flat = (PL) => {
  const out = {};
  for (const ion in PL.live) {
    const p = PL.live[ion];
    out[ion] = [p.x, p.y, p.fly ? 1 : 0, p.node || "", p.pitch || 0, p.room || 0];
  }
  return JSON.stringify([out, Object.keys(PL.flying), PL.occStart, PL.occEnd, PL.passes.pairs]);
};

const kept = transit();
let same = true, reused = 0, last = null;
for (const [t, rest] of [[0, false], [0.25, false], [0.5, false], [1, false], [0.5, true], [1, true]]) {
  const a = ask(kept, still, t, rest), b = ask(transit(), still, t, rest);
  if (flat(a) !== flat(b)) same = false;
  if (last && a === last) reused += 1;
  last = a;
}

// the geometry moves under the same step: the trap of q0 is dragged three units to the right
const home = pos.q0, before = ask(kept, still, 0.5, false).live.q0.x;
nodes[home] = [nodes[home][0] + 3, nodes[home][1]];
const moved = ask(kept, still, 0.5, false);
const follows = Math.abs(moved.live.q0.x - before - 3) < 1e-12 &&
                flat(moved) === flat(ask(transit(), still, 0.5, false));

// one ion walks to the next trap: two instants of that step are two pictures
const pos2 = Object.assign({}, pos), from = pos.q1, to = from === "N0" ? "N1" : "N0";
pos2.q1 = to;
const walk = { before: pos, pos: pos2, paths: { q1: [from, to] } };
const ord2 = transit().slotOrder([walk]);
const T2 = transit();
const at = (t) => T2.place({ before: pos, pos: pos2, paths: walk.paths, c2lr: null, swaps: null,
                             t: t, rest: false, ordStart: {}, ordEnd: ord2[0] });
const m1 = at(0.25), m2 = at(0.75);
const moving = m1 !== m2 && Math.hypot(m1.live.q1.x - m2.live.q1.x, m1.live.q1.y - m2.live.q1.y) > 0.1;

console.log(JSON.stringify({ ions: Object.keys(pos).length, same, reused, follows, moving }));
