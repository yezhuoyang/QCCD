// Where Chrome is and how it is started, for the drivers that run a real one: CHROME if set, else the usual install
// places on Windows, macOS and Linux (the same list as tests/chrome_path.py).
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const PLACES = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  path.join(os.homedir(), 'Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
  '/Applications/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium-browser', '/usr/bin/chromium',
];

export function findChrome() {
  return process.env.CHROME || PLACES.find((p) => fs.existsSync(p)) || null;
}

// Starts a headless Chrome of its own, and waits until it has a page to talk to.  `args` are the
// switches the driver adds (its window size).  Chrome picks a free port itself and writes it into
// its profile folder, so drivers that run side by side never meet on one port.  The first Chrome
// on a fresh machine can take well over ten seconds, hence the long wait.
export async function startChrome(prefix, args = [], { exe = findChrome(), wait = 60_000 } = {}) {
  if (!exe) { console.error('no Chrome found; set CHROME'); process.exit(2); }
  const udd = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  const chrome = spawn(exe, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${udd}`,
    '--disable-extensions', '--no-first-run', '--no-default-browser-check',
    '--enable-unsafe-swiftshader',      // 3-D drawing in software, on a machine with no graphics card
    ...args, 'about:blank'], { stdio: 'ignore' });
  const until = Date.now() + wait;
  while (Date.now() < until && chrome.exitCode === null) {
    try {
      const port = fs.readFileSync(path.join(udd, 'DevToolsActivePort'), 'utf8').split('\n')[0];
      const api = `http://127.0.0.1:${port}/json`;
      const tabs = await (await fetch(`${api}/list`)).json();
      const page = tabs.find((t) => t.type === 'page');
      if (page) return { chrome, udd, api, debugUrl: page.webSocketDebuggerUrl };
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  const why = chrome.exitCode === null ? `no page after ${wait / 1000} s` : `it ended with code ${chrome.exitCode}`;
  chrome.kill();
  throw new Error(`Chrome did not start: ${why} (${exe})`);
}
