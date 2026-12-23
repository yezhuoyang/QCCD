// A design page of a distributed machine opens on its programs, whatever this browser remembers.
//
//   node tests/layers_open.mjs <page.html>
//
// The Hamiltonian section's pages have a Layers view too.  On 2026-12-23 a reader who had left it
// there, or had picked its columns, found every distributed design in the old view: the two shared
// one setting.  Opens the page in headless Chrome (DevTools protocol, no npm) once for each
// remembered state and prints one JSON line of the columns in view.  Exit 2: no Chrome.
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { findChrome } from './chrome_path.mjs';

const CHROME = findChrome();
if (!CHROME) { console.error('no Chrome found; set CHROME'); process.exit(2); }
const html = fs.readFileSync(process.argv[2]);
const server = http.createServer((req, res) => {
  const page = req.url === '/'; res.writeHead(page ? 200 : 404, { 'Content-Type': 'text/html; charset=utf-8' }); res.end(page ? html : '');
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const port = 9900 + Math.floor(Math.random() * 90), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qccd-layers-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, '--no-first-run', '--window-size=1536,730', 'about:blank'], { stdio: 'ignore' });
let tabs = null;
for (let i = 0; i < 150 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); } catch { await sleep(100); } }
const ws = new WebSocket(tabs.find((t) => t.type === 'page').webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let seq = 0; const wait = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (wait[d.id]) { wait[d.id](d.result); delete wait[d.id]; } };
const send = (method, params = {}) => new Promise((r) => { wait[++seq] = r; ws.send(JSON.stringify({ id: seq, method, params })); });
const ev = async (expression) => (await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })).result.value;
await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1536, height: 730, deviceScaleFactor: 1, mobile: false });

const REMEMBERED = {
  nothing: {},
  'the layers left on a Hamiltonian page': { 'qccd.studio.ly.view': 'off', 'qccd.studio.progview': 'both' },
  'the columns of a Hamiltonian page': { 'qccd.studio.ly.view': 'on', 'qccd.studio.ly.cols': 'ham,lq,qec,hw' },
};
const out = {};
for (const [name, keep] of Object.entries(REMEMBERED)) {
  const set = Object.entries(keep).map(([k, v]) => `localStorage.setItem(${JSON.stringify(k)}, ${JSON.stringify(v)});`).join('');
  const { identifier } = await send('Page.addScriptToEvaluateOnNewDocument', { source: `localStorage.clear();${set}` });
  await send('Page.navigate', { url: 'about:blank' });
  await send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/` });
  for (let i = 0; i < 300 && !(await ev("document.readyState === 'complete' && !!document.getElementById('pvlayers')")); i++) await sleep(100);
  await sleep(700);
  out[name] = await ev(`document.getElementById('paneP').getAttribute('data-view') !== 'layers' ? [] :
    [...document.querySelectorAll('#pLayers .ly-col')].filter((e) => e.getBoundingClientRect().width > 40).map((e) => e.getAttribute('data-layer') || e.getAttribute('data-col'))`);
  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier });
}
console.log(JSON.stringify(out));
ws.close(); chrome.kill(); server.close(); setTimeout(() => process.exit(0), 200);
