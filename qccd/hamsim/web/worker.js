// The layers' checker, run in the page: the same Python the site build judges an entry with.
//
// A module worker, so a check never freezes the page.  It loads Pyodide from the Debug page's
// folder (a pinned release the site build copies there) and the languages' own sources
// (lang.json beside this file: `qccd.hamsim.lang.web.bundle`), once, then answers calls to
// `qccd.hamsim.lang.web`: JSON text in, JSON text out.
//
//   page -> worker   {id, fn, arg}                fn: check
//   worker -> page   {id, ok: true, out}          out: the function's JSON text
//                    {id, ok: false, error}       the runtime itself failed
//                    {progress: "..."}            what the first load is doing
import { loadPyodide } from '../../debug/pyodide/pyodide.esm.js';

const HERE = new URL('./', import.meta.url).href;
const PYODIDE = new URL('../../debug/pyodide/', import.meta.url).href;
let booting = null, W = null;

function say(text) { self.postMessage({ progress: text }); }
function fatal(e) { self.postMessage({ fatal: String((e && (e.message || e.reason)) || e || 'the checker stopped') }); }
self.addEventListener('error', fatal);
self.addEventListener('unhandledrejection', function (e) { fatal(e.reason || e); });

async function boot() {
  const t0 = performance.now();
  say('starting Python (about 13 MB, once; the browser keeps it)');
  const py = await loadPyodide({ indexURL: PYODIDE });
  say('loading the languages');
  const res = await fetch(HERE + 'lang.json');
  if (!res.ok) throw new Error('the languages did not load (' + res.status + ')');
  const files = await res.json();
  const root = '/home/pyodide/hamsim-py';
  for (const rel in files) {
    const path = root + '/' + rel;
    py.FS.mkdirTree(path.slice(0, path.lastIndexOf('/')));
    py.FS.writeFile(path, files[rel]);
  }
  py.runPython("import sys\nsys.path.insert(0, '" + root + "')\nimport qccd.hamsim.lang.web");
  W = py.pyimport('qccd.hamsim.lang.web');
  say('ready in ' + Math.round((performance.now() - t0) / 100) / 10 + ' s');
}

self.onmessage = async (e) => {
  const m = e.data || {};
  try {
    if (!booting) booting = boot();
    await booting;
    if (!m.fn) { self.postMessage({ id: m.id, ok: true, out: '{"ok": true}' }); return; }
    const f = W[m.fn];
    if (typeof f !== 'function') throw new Error('no function ' + m.fn);
    self.postMessage({ id: m.id, ok: true, out: String(f(String(m.arg))) });
  } catch (err) {
    self.postMessage({ id: m.id, ok: false, error: String((err && err.message) || err) });
  }
};
