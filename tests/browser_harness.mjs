// A SITE DIRECTORY IN A REAL BROWSER: the directory served over HTTP with `/api/` proxied to
// a fresh API (`qccd/site/comments_api.py` on a temporary database, one admin made through
// its command line), and headless Chrome driven over the DevTools protocol.  No npm.
//
//   const h = await start({ site, python, serve: ['--discuss', 'anyone'] });
//   await h.open(h.BASE + 'discuss/');  await h.until("...", 'what');  h.step('name', ok);
//   await h.finish();        // prints the summary line and exits 1 on a failed step
//
// One JSON line per step on stdout, then a summary line; an uncaught exception or a console
// error in the page is a failed step.
import fs from 'fs';
import http from 'http';
import os from 'os';
import path from 'path';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const API_PY = path.join(HERE, '..', 'qccd', 'site', 'comments_api.py');
const MIME = { '.html': 'text/html; charset=utf-8', '.json': 'application/json', '.png': 'image/png', '.svg': 'image/svg+xml',
               '.css': 'text/css', '.js': 'text/javascript', '.woff2': 'font/woff2' };
export const ADMIN = { email: 'admin@example.org', password: 'admin-pass-123', name: 'Site Admin' };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

export async function start({ site, python = process.env.PYTHON || 'python', serve = [], shots = null, quiet = [] }) {
  const CHROME = process.env.CHROME || [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    '/usr/bin/google-chrome', '/usr/bin/chromium-browser', '/usr/bin/chromium',
  ].find(p => fs.existsSync(p));
  if (!CHROME) { console.error('no Chrome found; set CHROME'); process.exit(2); }

  // -------- the API on a temporary database
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'qccd-site-'));
  const db = path.join(tmp, 'comments.db');
  const run = (a) => new Promise((res, rej) => { const p = spawn(python, a, { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '', err = ''; p.stdout.on('data', d => out += d); p.stderr.on('data', d => err += d);
    p.on('close', c => c === 0 ? res(out) : rej(new Error(err || out))); });
  await run([API_PY, 'passwd', '--db', db, ADMIN.email, '--name', ADMIN.name, '--password', ADMIN.password]);
  const apiPort = 8600 + Math.floor(Math.random() * 400);
  const api = spawn(python, [API_PY, 'serve', '--db', db, '--port', String(apiPort), '--admins', ADMIN.email, ...serve], { stdio: ['ignore', 'pipe', 'pipe'] });
  let apiLog = ''; api.stdout.on('data', d => apiLog += d); api.stderr.on('data', d => apiLog += d);
  const getJSON = (u) => new Promise((res, rej) => http.get(u, r => { let s = ''; r.on('data', d => s += d); r.on('end', () => { try { res(JSON.parse(s)); } catch (e) { rej(e); } }); }).on('error', rej));
  // asked from here rather than from the page, so a refusal is not a console error there
  const apiCall = (method, p, body, headers = {}) => new Promise((res) => {
    const data = body == null ? null : Buffer.isBuffer(body) ? body : Buffer.from(JSON.stringify(body));
    const h = { ...headers };
    if (data) { h['Content-Length'] = data.length; if (!h['Content-Type']) h['Content-Type'] = 'application/json'; }
    const r = http.request({ host: '127.0.0.1', port: apiPort, path: p, method, headers: h },
      x => { let s = ''; x.on('data', d => s += d); x.on('end', () => { let j = null; try { j = JSON.parse(s); } catch {} res({ status: x.statusCode, json: j, headers: x.headers }); }); });
    r.on('error', () => res({ status: null })); if (data) r.write(data); r.end();
  });
  let up = false;
  for (let i = 0; i < 100 && !up; i++) { try { up = (await getJSON(`http://127.0.0.1:${apiPort}/api/health`)).ok; } catch { await sleep(100); } }
  if (!up) { console.error('the API did not start:\n' + apiLog); api.kill(); process.exit(2); }

  // -------- a static server with /api/ proxied
  const server = http.createServer((req, res) => {
    const u = decodeURIComponent(req.url.split('?')[0].split('#')[0]);
    if (u.startsWith('/api/')) {
      const p = http.request({ host: '127.0.0.1', port: apiPort, path: req.url, method: req.method, headers: req.headers }, r => { res.writeHead(r.statusCode, r.headers); r.pipe(res); });
      p.on('error', () => { res.writeHead(502); res.end('api down'); });
      req.pipe(p); return;
    }
    if (u === '/favicon.ico') { res.writeHead(204); return res.end(); }
    let p = path.join(site, u);
    if (u.endsWith('/')) p = path.join(p, 'index.html');
    if (!fs.existsSync(p) || fs.statSync(p).isDirectory()) { res.writeHead(404); return res.end('not found'); }
    res.writeHead(200, { 'content-type': MIME[path.extname(p)] || 'application/octet-stream' });
    fs.createReadStream(p).pipe(res);
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const BASE = `http://127.0.0.1:${server.address().port}/`;

  // -------- Chrome over CDP
  const port = 9300 + Math.floor(Math.random() * 500);
  const udd = fs.mkdtempSync(path.join(os.tmpdir(), 'qccd-site-chrome-'));
  const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${udd}`,
    '--disable-extensions', '--no-first-run', '--no-default-browser-check', '--window-size=1440,900', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
  let targets = null;
  for (let i = 0; i < 100 && !targets; i++) { try { targets = await getJSON(`http://127.0.0.1:${port}/json/list`); } catch { await sleep(100); } }
  const tab = targets.find(t => t.type === 'page');
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let seq = 0; const pending = new Map(); const listeners = new Map();
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const { res, rej } = pending.get(m.id); pending.delete(m.id); m.error ? rej(new Error(m.error.message)) : res(m.result); }
    else if (m.method && listeners.has(m.method)) listeners.get(m.method).forEach(f => f(m.params));
  };
  const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  const on = (method, f) => { if (!listeners.has(method)) listeners.set(method, []); listeners.get(method).push(f); };
  await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable'); await send('DOM.enable');
  const errors = [];
  const hush = (t) => quiet.some(q => t.includes(q));
  const note = (t) => { if (!hush(t)) errors.push(t); };
  on('Runtime.exceptionThrown', p => note('exception: ' + (p.exceptionDetails.exception?.description || p.exceptionDetails.text).split('\n')[0]));
  on('Log.entryAdded', p => { if (p.entry.level === 'error') note('console: ' + p.entry.text + (p.entry.url ? ' ' + p.entry.url : '')); });
  on('Runtime.consoleAPICalled', p => { if (p.type === 'error') note('console.error: ' + p.args.map(a => a.value || a.description).join(' ')); });
  let loaded = null;
  on('Page.loadEventFired', () => { if (loaded) loaded(); });
  async function open(url) {
    const p = new Promise(r => { loaded = r; });
    await send('Page.navigate', { url });
    await Promise.race([p, sleep(30000)]);
    loaded = null;
    await sleep(300);
  }
  async function evaluate(expr) {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error('probe: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result.value;
  }
  async function until(expr, what, ms = 8000) {
    const t0 = Date.now();
    for (;;) { const v = await evaluate(expr); if (v) return v; if (Date.now() - t0 > ms) throw new Error('timed out waiting for ' + what); await sleep(60); }
  }
  async function click(x, y) {
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  }
  const rectOf = (sel) => evaluate(`(function(){ var e = document.querySelector(${JSON.stringify(sel)}); if(!e) return null; e.scrollIntoView({block:'center', behavior:'instant'}); var r = e.getBoundingClientRect(); return {l: r.left, t: r.top, w: r.width, h: r.height}; })()`);
  // a real mouse click in the middle of the element, once it has stopped moving: a page that
  // is still laying out (a figure arriving, an equation being drawn) would take the click elsewhere
  async function press(sel) {
    let r = await rectOf(sel), n = 0;
    if (!r) throw new Error('nothing to click at ' + sel);
    for (let i = 0; i < 40 && n < 2; i++) {
      await sleep(70);
      const q = await rectOf(sel);
      if (!q) throw new Error('nothing to click at ' + sel);
      n = Math.abs(q.l - r.l) < 0.5 && Math.abs(q.t - r.t) < 0.5 && Math.abs(q.w - r.w) < 0.5 ? n + 1 : 0;
      r = q;
    }
    await click(r.l + r.w / 2, r.t + r.h / 2);
    await sleep(60);
  }
  async function type(text) { await send('Input.insertText', { text }); }
  async function key(k, mods = 0) {
    const code = { Enter: 13, Escape: 27 }[k] || k.toUpperCase().charCodeAt(0);
    const base = { key: k, windowsVirtualKeyCode: code, modifiers: mods, ...(k === 'Enter' ? { text: '\r' } : {}) };
    await send('Input.dispatchKeyEvent', { type: mods || k !== 'Enter' ? 'rawKeyDown' : 'keyDown', ...base });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
  }
  // a file put into an <input type=file>, as the reader's file dialog would
  async function chooseFile(sel, file) {
    const { root } = await send('DOM.getDocument', { depth: 0 });
    const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: sel });
    if (!nodeId) throw new Error('no file input at ' + sel);
    await send('DOM.setFileInputFiles', { nodeId, files: [file] });
  }
  async function shot(name) {
    if (!shots) return;
    fs.mkdirSync(shots, { recursive: true });
    const r = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(shots, name + '.png'), Buffer.from(r.data, 'base64'));
  }

  const steps = [];
  let failed = 0;
  function step(name, ok, detail) {
    const rec = { step: name, ok: !!ok, ...(detail ? { detail } : {}) };
    if (!ok) failed++;
    steps.push(rec); console.log(JSON.stringify(rec));
  }
  async function signIn(u) {
    await until("!!document.getElementById('qc-signin')", 'the Sign in control');
    await evaluate("document.getElementById('qc-signin').click()");
    await until("!!document.getElementById('qc-auth')", 'the sign-in dialog');
    await evaluate("document.getElementById('qc-email').focus()"); await type(u.email);
    await evaluate("document.getElementById('qc-pass').focus()"); await type(u.password);
    await evaluate("document.getElementById('qc-submit').click()");
    await until("!!document.getElementById('qc-add')", 'the + Comment control after signing in');
  }
  async function signOut() {
    await evaluate("document.getElementById('qc-me').click()");
    await until("!!document.getElementById('qc-signout')", 'the menu');
    await evaluate("document.getElementById('qc-signout').click()");
    await until("!!document.getElementById('qc-signin')", 'Sign in after signing out');
  }
  async function finish() {
    step('no exceptions or console errors', errors.length === 0, errors.length ? { errors } : null);
    ws.close(); chrome.kill(); server.close(); api.kill();
    try { fs.rmSync(udd, { recursive: true, force: true }); } catch {}
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch {}
    console.log(JSON.stringify({ steps: steps.length, failed, ok: failed === 0 }));
    process.exit(failed ? 1 : 0);
  }
  return { BASE, apiPort, apiCall, send, open, evaluate, until, click, press, rectOf, type, key, chooseFile, shot, step, signIn, signOut,
           finish, sleep, errors, tmp, apiLog: () => apiLog };
}
