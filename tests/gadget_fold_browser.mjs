// A folded run (GIR 0.3, qccd/gadget/fold.py) on the Design canvas, in headless Chrome:
//     node tests/gadget_fold_browser.mjs <folded build dir>
//
// The page never holds a folded run whole: it loads each gadget's macro from `macro/<id>.js`
// when the time on screen needs it and draws a window of the schedule around the playhead.
// This asks the page, at several times across the run, what it is showing:
//
//   boot       the first window, before any seek
//   seeks      per time asked for: the window it drew, whether every macro it needed had
//              arrived, how many calls it expanded, what runs at the playhead, the
//              instruction the Stack describes and its call chain, the program line lit
//   played     after playing across a window's edge: the playhead moved on, and the
//              window moved with it
//   errors     console errors and uncaught exceptions (must be none)
import path from "node:path";
import { pathToFileURL } from "node:url";
import { startChrome } from "./chrome_path.mjs";

const dir = path.resolve(process.argv[2]);

const { chrome, debugUrl } = await startChrome("qccd-fold-", ["--window-size=1600,1000", "--allow-file-access-from-files"]);
const ws = new WebSocket(debugUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let seq = 0;
const pending = new Map();
const errors = [];
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
  if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
  if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errors.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
});
const send = (method, params = {}) => new Promise((resolve) => { const id = ++seq; pending.set(id, resolve); ws.send(JSON.stringify({ id, method, params })); });
const evaluate = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text);
  return r.result.result.value;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const LOOK = `(() => { const G = window.GADGETS, M = G.M, w = M.gir.window || {};
  const ins = M.gir.program.instructions;
  const live = M.activeInstructions(G.S.t).filter((i) => !ins[i].refresh);
  const f = live.length ? ins[Math.min(...live)] : null;
  return { t: G.S.t, a: w.a, b: w.b, missing: w.missing, calls: w.calls, makespan: M.makespan,
    events: M.gir.events.length,
    running: M.gir.events.filter((e) => e[1] <= G.S.t && G.S.t < e[2]).length,
    // every row knows the module line it is written on: [gadget or null, kind, id]
    unplaced: M.gir.events.filter((e) => !e.hw || (e.hw[0] !== null && !(M.gir.hw || {}).gadgets[e.hw[0]])).length,
    inGadgets: M.gir.events.filter((e) => e.hw && e.hw[0] !== null).length,
    // every carry on screen is its road's own compiled program (roads.py), not a pretence
    carriesNow: M.gir.carries.length, carriesWithRun: M.gir.carries.filter((c) => c.run).length,
    focus: f ? { text: f.text, chain: (f.call || []).map((c) => c.gate), line: f.line, src: f.src || null } : null,
    lit: [...document.querySelectorAll("#progBody .pl.live")].length,
    stack: (document.getElementById("stkNow") || {}).innerText || "" };
})()`;

const out = { errors, seeks: [] };
try {
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: pathToFileURL(path.join(dir, "index.html")).href });
  let ready = false;
  for (let i = 0; i < 200 && !ready; i++) {
    try { ready = await evaluate("!!(window.GADGETS && window.GADGETS.ready())"); } catch (e) { /* loading */ }
    if (!ready) await sleep(100);
  }
  out.boot = await evaluate(LOOK);
  const T = out.boot.makespan;
  // across the run, and into the middle of its first call and of its longest
  const inCalls = await evaluate(`(() => { const F = window.GADGETS.FOLD, cs = F.g.calls;
    const mid = (c) => c.t0 + 0.5 * F.spanOf(c);
    const longest = cs.reduce((a, c) => (F.spanOf(c) > F.spanOf(a) ? c : a), cs[0]);
    return cs.length ? [mid(cs[0]), mid(longest)] : []; })()`);
  for (const at of [0.1 * T, 0.35 * T, 0.6 * T, 0.85 * T, ...inCalls]) {
    await evaluate(`(() => { const G = window.GADGETS; G.S.playing = false; G.seek(${at}); })()`);
    let r;
    for (let k = 0; k < 40; k++) { await sleep(150); r = await evaluate(LOOK); if (!r.missing) break; }
    await sleep(400);                       // the panels refresh every 180 ms
    out.seeks.push(Object.assign({ asked: at }, await evaluate(LOOK)));
  }
  await evaluate(`(() => { const G = window.GADGETS; G.seek(${0.2 * T}); G.S.rate = 2e6; G.S.playing = true; })()`);
  await sleep(1500);
  out.played = await evaluate(LOOK);
  await evaluate(`window.GADGETS.S.playing = false`);
} catch (e) {
  out.fatal = String(e && e.stack || e);
}
ws.close();
chrome.kill();
console.log(JSON.stringify(out));
process.exit(0);
