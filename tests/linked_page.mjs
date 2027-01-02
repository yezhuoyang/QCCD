// THE SAME PAGE TWICE: a design page that stands alone, and the same page linking the Studio
// (qccd/viz/linked.py).  Both are opened in a real Chrome and taken through the same steps; after
// each step everything the reader sees must be the same, element for element and box for box.
//
//   node tests/linked_page.mjs <folder> <name> [<name> ...]
//
// reads <folder>/alone/<name> and <folder>/linked/<name>.  One JSON line per page; exit 1 on any
// difference, exception or console error.
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { startChrome } from './chrome_path.mjs';

const [folder, ...names] = process.argv.slice(2);
const MIME = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript' };
const server = http.createServer((req, res) => {
  const p = path.join(folder, decodeURIComponent(req.url.split(/[?#]/)[0]));
  if (!fs.existsSync(p) || fs.statSync(p).isDirectory()) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'content-type': MIME[path.extname(p)] || 'application/octet-stream' });
  fs.createReadStream(p).pipe(res);
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const BASE = `http://127.0.0.1:${server.address().port}/`;

const { chrome, debugUrl } = await startChrome('qccd-linked-', ['--window-size=1440,900', '--hide-scrollbars']);
const ws = new WebSocket(debugUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let seq = 0, errors = [], loaded = () => {};
const waiting = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id) { const w = waiting.get(m.id); waiting.delete(m.id); return m.error ? w.rej(new Error(m.error.message)) : w.res(m.result); }
  if (m.method === 'Page.loadEventFired') loaded();
  if (m.method === 'Runtime.exceptionThrown') errors.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text).split('\n')[0]);
  if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error' && !/favicon/.test(m.params.entry.url || '')) errors.push(m.params.entry.text + ' ' + (m.params.entry.url || ''));
};
const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; waiting.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
const evaluate = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable');

// what a step does in the page, by name
const STEPS = {
  'as it opens': '0',
  'in the middle': 'seek(Math.floor(P.frames.length / 2))',
  'at the end': 'seek(P.frames.length - 1)',
  'every pane': `(async () => { for (const b of document.querySelectorAll('nav#tabs button.tab, nav.tabs button.tab')) { b.click(); await new Promise((r) => setTimeout(r, 60)); } })()`,
  'the noise': 'window.NOISE && NOISE.set(true)',
  'without the noise': 'window.NOISE && NOISE.set(false)',
  'in 3-D': 'window.STAGE3D && STAGE3D.on()',
  'flat again': 'window.STAGE3D && STAGE3D.off()',
  'a lesson': "window.EDITOR && EDITOR.lessonLoad && EDITOR.lessonLoad('B2')",
};
// every element of the page's own part: its tag, its attributes, its text and its box; looked at
// until two looks in a row agree, since a busy computer lays a page out later
const SEEN = `(async () => {
  const look = () => [...document.querySelectorAll('main, main *')].map((e) => {
    const b = e.getBoundingClientRect(), text = e.childElementCount ? '' : e.textContent;
    return e.tagName + ' ' + [...e.attributes].map((a) => a.name + '=' + a.value).sort().join(' ') + ' | ' + text
      + ' | ' + [b.x, b.y, b.width, b.height].map((v) => Math.round(v * 10) / 10).join(',');
  });
  const pause = async () => {
    await new Promise((r) => setTimeout(r, 350));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  };
  await pause();
  let out = look();
  for (let i = 0; i < 20; i++) {
    await pause();
    const now = look(), same = now.length === out.length && now.every((v, k) => v === out[k]);
    out = now;
    if (same) break;
  }
  const body = [...document.body.attributes].map((a) => a.name + '=' + a.value).sort().join(' ');
  return { body, out, can3d: !!globalThis.STAGE3D, names: ['QCCD', 'QCCDEdit', 'EDITOR', 'NOISE', 'PRESENT', 'QCCDLayers'].filter((n) => globalThis[n]) };
})()`;

async function walk(url) {
  // the Studio remembers a reader's panels and settings: every walk is a first visit
  await send('Page.navigate', { url: 'about:blank' });
  await send('Storage.clearDataForOrigin', { origin: BASE.slice(0, -1), storageTypes: 'all' });
  errors = [];
  const up = new Promise((r) => { loaded = r; });
  await send('Page.navigate', { url });
  await up;
  // the page's own load, not the blank one's
  while (await evaluate("location.href === 'about:blank' || document.readyState !== 'complete'")) await new Promise((r) => setTimeout(r, 50));
  const shots = {};
  for (const [name, code] of Object.entries(STEPS)) { await evaluate(code); shots[name] = await evaluate(SEEN); }
  return { shots, errors };
}

let bad = 0;
for (const name of names) {
  const a = await walk(`${BASE}alone/${name}`), b = await walk(`${BASE}linked/${name}`), wrong = [];
  let elements = 0;
  for (const step of Object.keys(STEPS)) {
    const x = a.shots[step], y = b.shots[step];
    elements += x.out.length;
    if (x.out.length !== y.out.length) wrong.push(`${step}: ${x.out.length} elements alone, ${y.out.length} linked`);
    const i = x.out.findIndex((v, k) => v !== y.out[k]);
    if (i >= 0) wrong.push(`${step}: "${String(x.out[i]).slice(0, 300)}" became "${String(y.out[i]).slice(0, 300)}"`);
    const own = (s) => s.replace(/data-3d-ready=1 ?/, '').trim();      // a linked page may have the 3-D stage too
    if (own(x.body) !== own(y.body)) wrong.push(`${step}: the body's "${x.body}" became "${y.body}"`);
    for (const n of x.names) if (!y.names.includes(n)) wrong.push(`${step}: no ${n}`);
  }
  for (const e of [...a.errors.map((t) => 'alone: ' + t), ...b.errors.map((t) => 'linked: ' + t)]) wrong.push(e);
  console.log(JSON.stringify({ page: name, steps: Object.keys(STEPS).length, elements, can3d: b.shots['at the end'].can3d, wrong }));
  bad += wrong.length;
}
ws.close(); chrome.kill(); server.close();
process.exit(bad ? 1 : 0);
