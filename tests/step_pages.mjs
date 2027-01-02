// A whole Trotter step is one run to its reader, whatever page holds which part of it.
//
//   node tests/step_pages.mjs <folder> <first page> [<second page> ...]
//
// Serves the folder, opens the first page in headless Chrome (DevTools protocol, no npm) and moves
// through the step by its bar, by Play, by Step and Reset, and by a line of the QEC program.  Prints
// one JSON line: after each move, the page that is open, the instruction of the step the bar names,
// and the length of the browser's history.  Exit 2: no Chrome.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { startChrome } from './chrome_path.mjs';

const [folder, ...pages] = process.argv.slice(2);
const server = http.createServer((req, res) => {
  const name = decodeURIComponent(new URL(req.url, 'http://x').pathname.slice(1)), there = pages.includes(name);
  res.writeHead(there ? 200 : 404, { 'Content-Type': 'text/html; charset=utf-8' });
  res.end(there ? fs.readFileSync(path.join(folder, name)) : '');
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const { chrome, debugUrl } = await startChrome('qccd-step-', ['--window-size=1536,900']);
const ws = new WebSocket(debugUrl); await new Promise((r) => (ws.onopen = r));
let seq = 0; const wait = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (wait[d.id]) { wait[d.id](d.result); delete wait[d.id]; } };
const send = (method, params = {}) => new Promise((r) => { wait[++seq] = r; ws.send(JSON.stringify({ id: seq, method, params })); });
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r && r.result ? r.result.value : undefined; };
await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1536, height: 900, deviceScaleFactor: 1, mobile: false });

// what the reader sees: the page that is loaded and ready, and the number the bar names
const seen = () => ev(`(() => {
  const n = document.querySelector('.ly-step-n'), m = n && /^instruction ([\\d,]+) of ([\\d,]+)$/.exec(n.textContent);
  return document.readyState === 'complete' && m ? {page: location.pathname.slice(1), at: +m[1].replace(/,/g, ''), of: +m[2].replace(/,/g, ''),
    playing: document.getElementById('play').textContent === 'Pause', history: history.length, amber: document.querySelectorAll('.ly-ln.ly-cur').length} : null; })()`);
async function until(ok) {
  let s = null;
  for (let i = 0; i < 400; i++) { s = await seen(); if (s && ok(s)) return s; await sleep(50); }
  return { stuck: s };
}
const click = (id) => ev(`document.getElementById(${JSON.stringify(id)}).click()`);
const key = async (k) => { for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key: k, text: type === 'keyDown' ? k : undefined }); };
const bar = async (share) => {
  const b = await ev(`(() => { const r = document.querySelector('.ly-step-bar').getBoundingClientRect(); return [r.left, r.top + r.height / 2, r.width]; })()`);
  const at = { x: b[0] + share * b[2], y: b[1], button: 'left', clickCount: 1 };
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...at });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...at });
};
const part = (k) => (s) => s.page === pages[k];

const out = {};
await send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/${pages[0]}` });
out.opened = await until(part(0));
await bar(0.999);
out.clicked_at_the_end = await until(part(pages.length - 1));
await click('reset');
out.reset = await until((s) => s.page === pages[0] && s.at === 1);
await ev('LAYERS.seek(P.frames.length - 1)');
await click('step');
out.stepped_over_the_edge = await until(part(1));
await ev('LAYERS.seek(0)');
await key('k');
out.key_back_over_the_edge = await until(part(0));
await key('j');
await key('j');
out.key_on_over_the_edge = await until(part(1));
await click('reset');
await until((s) => s.page === pages[0] && s.at === 1);
await ev('LAYERS.seek(P.frames.length - 3)');
await click('play');
out.played_over_the_edge = await until((s) => s.page === pages[1] && s.playing);
await click('play');
// a line of the QEC program that is executed on the first page only, clicked on the last one
await bar(0.999);
await until(part(pages.length - 1));
out.line = await ev(`(() => { const T = LAYERS.part, l = Object.keys(T.low).find((x) => T.low[x][0] === 0 && LAYERS.FIRSTLOW[x] === undefined);
  if (!l) return null; document.querySelector('.ly-lines[data-layer="low"] .ly-ln[data-line="' + l + '"]').click(); return [+l, T.low[l][2] + 1]; })()`);
out.clicked_a_line = await until(part(0));
console.log(JSON.stringify(out));
ws.close(); chrome.kill(); server.close(); setTimeout(() => process.exit(0), 200);
