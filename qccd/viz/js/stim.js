// js/stim.js -- THE STIM CIRCUIT BEHIND A LOGICAL ERROR RATE.
//
// The entry of a memory board is ranked by a number: errors per round, sampled from a noisy stim
// circuit that was written from the page's own hardware program.  A page built with
// `render_html(stim=...)` carries that circuit, and this view shows it beside the animation: the
// estimate with its interval, where the errors come from, and the circuit block by block, each
// block one hardware instruction with what its noise was priced from.  A click on a block moves the
// animation there, and the block of the step on screen is marked while the program plays.
//
// The data (`D.stim`, written by `qccd/qec/stim_view.py`):
//   {v, name, noise, decoder, ler: {per_round, per_round_lo, per_round_hi, errors, shots, rounds, seed},
//    stats: {detectors, ions, nbar_max, chain_max}, budget: [{line, errors, titles, ops, clauses}],
//    total, links: {noise?, evaluation?}, blocks: [{step: frame|null, head, why: [text], stim: [line],
//    noise: [which lines of `stim` are noise]}]}
(function () {
  'use strict';
  if (typeof D === 'undefined' || !D || !D.stim || !D.stim.blocks) return;
  const S = D.stim, KEY = 'mb.noise';
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // what every control of the view does, declared where the control is made
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, {
    'noise:open': { t: 'Noise model', d: 'Opens the panel that shows how this hardware program becomes a noisy stim circuit, instruction by instruction, and the logical error rate measured from it.' },
    'noise:close': { t: 'Close the noise panel', d: 'Hides the noise panel; the program and the animation are unchanged.' },
    'noise:download': { t: 'Download the stim circuit', d: 'Saves the noisy stim circuit this page was graded on, annotated with the hardware instruction each block came from.' },
  });

  // ---------------------------------------------------------------- the panel
  const sci = (x) => Number(x).toExponential(2).replace(/e([+-])(\d)$/, 'e$10$2');          // 4.76e-04
  const link = (to, text) => (S.links && S.links[to] ? `<a href="${esc(S.links[to])}">${text}</a>` : text);

  function summary() {
    const e = S.ler, s = S.stats, total = S.total || 1;
    const rows = S.budget.map((b) => `<tr title="${esc(b.clauses.join('\n'))}"><td>${esc(b.titles.join(' + ') || b.line)}</td>`
      + `<td><code>${esc(b.ops.join(', '))}</code></td><td class="n">${b.errors.toFixed(4)}</td>`
      + `<td class="n">${(100 * b.errors / total).toFixed(0)}%</td></tr>`).join('');
    return `<div class="st-big">LER per round ${sci(e.per_round)} <small>(95%: ${sci(e.per_round_lo)} to ${sci(e.per_round_hi)})</small></div>`
      + `<small>${e.errors} logical errors in ${Number(e.shots).toLocaleString('en-US')} shots of ${e.rounds} rounds, decoded by `
      + `${esc(S.decoder)}, seed ${e.seed}; noise model ${esc(S.noise)}. The stim circuit below has ${s.detectors} detectors and `
      + `${s.ions} qubits, one per ion. Highest n&#772; at a two-qubit gate: ${Number((s.nbar_max || 0).toPrecision(3))}; longest chain `
      + `at a gate: ${s.chain_max}.</small>`
      + `<table><tr><th>where the error comes from</th><th>stim</th><th>expected errors</th><th>share</th></tr>${rows}`
      + `<tr><td><b>total</b></td><td></td><td class="n"><b>${total.toFixed(4)}</b></td><td></td></tr></table>`
      + `<small>Hover a row for the clauses of the noise model's text that book it; ${link('noise', 'the noise model, clause by clause')}, `
      + `and every term it uses on ${link('evaluation', 'the Evaluation page')}. Red lines below are noise. Each block is one hardware `
      + `instruction: click it to move the animation there; the block of the current step is highlighted as the program plays.</small>`;
  }

  function block(b) {
    const at = b.step === null ? '' : ` <span>step ${b.step + 1}</span>`;
    const code = b.stim.map((l, i) => (b.noise.includes(i) ? `<i>${esc(l)}</i>` : esc(l))).join('\n');
    return `<div class="st-blk"${b.step === null ? '' : ` data-step="${b.step}"`}><div class="st-h">${esc(b.head)}${at}</div>`
      + b.why.map((w) => `<div class="st-why">${esc(w)}</div>`).join('')
      + (code ? `<pre>${code}</pre>` : '<div class="st-why">no stim line: it changes no qubit and takes no time</div>') + '</div>';
  }

  // ---------------------------------------------------------------- putting it on the page
  function mount() {
    document.body.insertAdjacentHTML('beforeend',
      '<button id="stimOpen" type="button" data-open="0" data-hint="noise:open" title="how this program becomes a noisy stim circuit">Noise model &middot; stim</button>'
      + '<div id="stimBox" data-open="0"><div class="st-head"><b>From ions to noise: the stim program</b>'
      + `<a id="stimSave" data-hint="noise:download" download="${esc(S.name)}.stim" href="#">download .stim</a>`
      + '<button id="stimClose" type="button" data-hint="noise:close" title="close">&times;</button></div>'
      + `<div class="st-sum">${summary()}</div><div class="st-list">${S.blocks.map(block).join('')}</div></div>`);
    const pill = document.getElementById('stimOpen'), box = document.getElementById('stimBox'), list = box.querySelector('.st-list');

    // opening it, and following the animation
    const blockAt = {};
    for (const el of list.children) if (el.dataset.step !== undefined) blockAt[el.dataset.step] = el;
    let marked = -1;
    const isOpen = () => box.dataset.open === '1';

    function mark(force) {
      if (frame === marked && !force) return;
      marked = frame;
      const old = list.querySelector('.cur'), el = blockAt[frame];
      if (old) old.classList.remove('cur');
      if (!el) return;
      el.classList.add('cur');
      if (!isOpen()) return;
      const top = el.offsetTop - list.offsetTop;
      if (top < list.scrollTop || top > list.scrollTop + list.clientHeight - 60) list.scrollTop = Math.max(0, top - 40);
    }
    function open(on) {
      box.dataset.open = pill.dataset.open = on ? '1' : '0';
      try { localStorage.setItem(KEY, on ? '1' : '0'); } catch (e) { /* no store */ }
      if (on) mark(true);
    }

    pill.addEventListener('click', () => open(true));
    document.getElementById('stimClose').addEventListener('click', () => open(false));
    list.addEventListener('click', (ev) => {
      const el = ev.target.closest('.st-blk');
      if (el && el.dataset.step !== undefined) seek(Number(el.dataset.step));
    });
    document.getElementById('stimSave').addEventListener('click', (ev) => {
      const text = S.blocks.map((b) => [`# ${b.head}`, ...b.stim].join('\n')).join('\n') + '\n';
      ev.currentTarget.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    });
    setInterval(() => mark(false), 200);

    let want = null;
    try { want = localStorage.getItem(KEY); } catch (e) { /* no store */ }
    if (want === '1' || /[#&](noise|stim)\b/.test(location.hash)) open(true);
  }
  // the page works without this view, so a fault here stays here
  try { mount(); } catch (e) { if (window.console) console.error('stim', e); }
})();
