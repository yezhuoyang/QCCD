// THE STIM CIRCUIT BEHIND A LOGICAL ERROR RATE, read as a reader reads it (qccd/viz/js/stim.js).
//
//   node tests/stim_view.mjs <page.html> [<page.html> ...]
//
// Opens each page in a real Chrome, opens the panel with its button, clicks a block, steps the
// animation, saves the circuit and closes the panel.  One JSON line per page with what was seen.
import { pathToFileURL } from 'node:url';
import { startChrome } from './chrome_path.mjs';

const { chrome, debugUrl } = await startChrome('qccd-stim-', ['--window-size=1440,900']);
const ws = new WebSocket(debugUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let seq = 0, errors = [], loaded = () => {};
const waiting = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id) { const w = waiting.get(m.id); waiting.delete(m.id); return m.error ? w.rej(new Error(m.error.message)) : w.res(m.result); }
  if (m.method === 'Page.loadEventFired') loaded();
  if (m.method === 'Runtime.exceptionThrown') errors.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text).split('\n')[0]);
};
const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; waiting.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
await send('Page.enable'); await send('Runtime.enable');

const WALK = `(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const open = document.getElementById('stimOpen'), box = document.getElementById('stimBox');
  if (!open) return { panel: false };
  const closedFirst = getComputedStyle(box).display === 'none';
  open.click(); await wait(50);
  const list = box.querySelector('.st-list'), blocks = [...list.children];
  const placed = blocks.filter((b) => b.dataset.step !== undefined), target = placed[Math.floor(placed.length / 2)];
  const seen = { panel: true, closedFirst, shown: getComputedStyle(box).display !== 'none',
    summary: box.querySelector('.st-sum').innerText, links: [...box.querySelectorAll('.st-sum a')].map((a) => a.getAttribute('href')),
    titles: [...box.querySelectorAll('tr[title]')].map((r) => r.title), text: list.innerText,
    noise: [...list.querySelectorAll('pre i')].map((i) => i.textContent) };
  target.click(); await wait(300);
  seen.clicked = { wanted: Number(target.dataset.step), frame, marked: list.querySelector('.cur') === target };
  seek(Number(placed[1].dataset.step)); await wait(300);
  const r = placed[1].getBoundingClientRect(), l = list.getBoundingClientRect();
  seen.stepped = { marked: list.querySelector('.cur') === placed[1], inView: r.top >= l.top - 1 && r.top < l.bottom };
  const save = document.getElementById('stimSave');
  save.addEventListener('click', (e) => e.preventDefault());
  save.click();
  seen.saved = { name: save.download, text: await (await fetch(save.href)).text() };
  document.getElementById('stimClose').click();
  seen.closedLast = getComputedStyle(box).display === 'none';
  return seen;
})()`;

for (const page of process.argv.slice(2)) {
  errors = [];
  const up = new Promise((r) => { loaded = r; });
  await send('Page.navigate', { url: pathToFileURL(page).href });
  await up;
  const r = await send('Runtime.evaluate', { expression: WALK, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) errors.push(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  console.log(JSON.stringify({ page, errors, ...(r.result.value || {}) }));
}
ws.close(); chrome.kill();
process.exit(0);
