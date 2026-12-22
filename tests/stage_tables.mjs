// THE STAGE TABLES AGAINST A FRAME-BY-FRAME WALK: node tests/stage_tables.mjs <page.html>
//
// `states[i]`, `before[i]` and `SLOTS[i]` are not kept for every frame: the page keeps the
// stage every `STAGE_KEY` frames and what each frame changed, and makes an entry when it is
// read (`deriveStage`).  What the entries must be is what the page kept before that: a copy
// of the whole stage after every frame, the chains drawn again after every frame.  This walks
// the frames that way, with the page's own `applyFrame`, `chainView`, `pathsOf` and
// `drawnChains`, and compares every entry, key order included, in the order of the frames,
// in a shuffled order and backwards; then derives the stage again and compares once more.
//
// Prints one JSON object.
import { loadPage } from "./shim.mjs";
import { PAGE_HOOK } from "./drive.mjs";

globalThis.__QCCD_SYNC = true;
const page = process.argv[2];
loadPage(page, PAGE_HOOK + `
;globalThis.__tab = {
  get states(){ return states; }, get before(){ return before; }, get SLOTS(){ return SLOTS; },
  get cum(){ return cum; }, get FINAL(){ return FINAL; }, n: P.frames.length, key: STAGE_KEY,
  most: stageMaxOcc(), derive(){ deriveStage(P.frames); },
  kinds: (function(){ const k = {}; for (const f of P.frames) { const t = f.type + (f.shift ? ':shift' : '') + (f.moves ? ':moves' : '') + (f.c2lr ? ':c2lr' : ''); k[t] = (k[t] || 0) + 1; } return k; })(),
  walk(){
    const st = {pos:{}, q:{}, gone:{}}, out = [], bef = [];
    for (const f of P.frames) { bef.push(Object.assign({}, st.pos)); applyFrame(st, f);
      out.push({st: {pos: Object.assign({}, st.pos), q: Object.assign({}, st.q)}}); }
    const cv = chainView(), ch = cv.chains;
    const rail = (a, b) => { const s = SPUR_CTX.pair[a + '>' + b]; return s === undefined ? null : s; };
    P.frames.forEach((f, i) => {
      if (f.type === 'init') ch.start(f.place || {});
      else if (f.type === 'swap') ch.swap(f.pairs || [], f.at || []);
      else if (f.type === 'simd') {
        const paths = pathsOf(f, bef[i]), mv = [];
        const ions = f.moves ? f.moves.map(m => m[0]) : Object.keys(paths).sort((a, b) => a < b ? -1 : a > b ? 1 : 0);
        for (const ion of ions) { const w = paths[ion]; if (!w || w.length < 2) continue;
          mv.push([ion, w[0], w[w.length - 1], rail(w[0], w[1]), rail(w[w.length - 2], w[w.length - 1])]); }
        ch.move(mv);
      }
      out[i].before = bef[i]; out[i].slots = drawnChains(ch, cv.first);
    });
    return {rows: out, final: st};
  }
};
`);
const T = globalThis.__tab;
const ref = T.walk();
const J = JSON.stringify;
const row = (i) => J([T.states[i], T.before[i], T.SLOTS[i]]);
const want = ref.rows.map((r) => J([r.st, r.before, r.slots]));
const bad = (order) => { const out = []; for (const i of order) if (row(i) !== want[i]) out.push(i); return out; };
const all = want.map((_, i) => i);
let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
const mixed = all.slice(); for (let i = mixed.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [mixed[i], mixed[j]] = [mixed[j], mixed[i]]; }
const out = { page: page.replace(/\\/g, "/").split("/").pop(), frames: T.n, key: T.key, kinds: T.kinds,
  lengths: [T.states.length, T.before.length, T.SLOTS.length, T.cum.length],
  in_order: bad(all).slice(0, 5), shuffled: bad(mixed).slice(0, 5), backwards: bad(all.slice().reverse()).slice(0, 5),
  final: J(T.FINAL) === J(ref.final), beyond: T.states[T.n] === undefined && T.SLOTS[-1] === undefined,
  same_object: T.n ? (T.states[0] === T.states[0] && T.SLOTS[0] === T.SLOTS[0]) : true };
{ // the most ions a site holds at the end of a frame, counted from the walk
  const mo = {}; for (const r of ref.rows) { const occ = {}; for (const ion in r.st.pos) occ[r.st.pos[ion]] = (occ[r.st.pos[ion]] || 0) + 1;
    for (const s in occ) if (!(mo[s] >= occ[s])) mo[s] = occ[s]; }
  const srt = (o) => J(Object.keys(o).sort().map((k) => [k, o[k]]));
  out.most = srt(mo) === srt(T.most); }
T.derive();
out.derived_again = bad(all).slice(0, 5);
console.log(J(out));
