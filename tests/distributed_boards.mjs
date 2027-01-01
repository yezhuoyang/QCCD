// The leaderboards of the Distributed Computation page, used as a reader uses them.
//
//   node tests/distributed_boards.mjs <index.html>
//
// Opens the page in headless Chrome (DevTools protocol, no npm) and prints one JSON line: the rows of
// the first board as it opens, ranked by Bell pairs, and shown whole; and where the address of an
// experiment that is now in the guide leads.  Exit 2: no Chrome.
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { findChrome } from './chrome_path.mjs';

const CHROME = findChrome();
if (!CHROME) { console.error('no Chrome found; set CHROME'); process.exit(2); }
const html = fs.readFileSync(process.argv[2]);
const server = http.createServer((req, res) => { res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); res.end(req.url === '/' ? html : 'the guide'); });
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const port = 9800 + Math.floor(Math.random() * 90), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qccd-boards-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, '--no-first-run', 'about:blank'], { stdio: 'ignore' });
let tabs = null;
for (let i = 0; i < 150 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); } catch { await sleep(100); } }
const ws = new WebSocket(tabs.find((t) => t.type === 'page').webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let seq = 0; const wait = {};
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (wait[d.id]) { wait[d.id](d.result); delete wait[d.id]; } };
const send = (method, params = {}) => new Promise((r) => { wait[++seq] = r; ws.send(JSON.stringify({ id: seq, method, params })); });
const ev = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true })).result.value;
const at = `http://127.0.0.1:${server.address().port}/`;
await send('Page.enable'); await send('Page.navigate', { url: at });
for (let i = 0; i < 100 && !(await ev("document.readyState === 'complete' && !!document.querySelector('.hs-inst')")); i++) await sleep(50);
// [rank, design, the ranked number] of every row in view, and the columns' heads in view
const ROWS = `(function(){ var b = document.querySelector('.hs-inst'), seen = function(e){ return e.getClientRects().length > 0; };
  return { heads: [...b.querySelectorAll('th')].filter(seen).map((e) => e.textContent),
    rows: [...b.querySelectorAll('tbody tr')].filter(seen).map((r) => [r.cells[0].textContent, r.querySelector('a').textContent, r.cells[r.cells.length - 1].textContent]) }; })()`;
const out = { opens: await ev(ROWS) };
await ev("(function(){ var s = document.querySelector('.hs-inst select'); s.value = 'pairs'; s.dispatchEvent(new Event('change')); })()");
out.pairs = await ev(ROWS);
await ev("document.querySelector('.hs-more').click()"); out.all = await ev(ROWS);
await ev("document.querySelector('.hs-more').click()"); out.short = await ev(ROWS);
await ev("location.hash = '#first'"); await sleep(300); out.stays = await ev('location.pathname + location.hash');
await ev("location.hash = '#native-ghz'"); await sleep(600); out.moves = await ev('location.pathname + location.hash');
console.log(JSON.stringify(out));
ws.close(); chrome.kill(); server.close(); setTimeout(() => process.exit(0), 200);
