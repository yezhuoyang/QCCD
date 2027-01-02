// THE LAYERS OF A CO-DESIGN: the Hamiltonian, the logical circuit and the QEC layer, each its
// whole program in a full-height column, beside the circuit and the machine programme.  The QEC
// column holds two texts: the logical circuit lowered to the code (every instruction as its
// transversal gate, automorphism or rotation steps, and the round of error correction that ends
// it, written out), over the protocols that define those words.
//
// The data is `render_html(layers=...)`'s (qccd/hamsim/lang/stack.py `payload`): each layer's
// lines already coloured word by word, a note for every word of its language, every check with
// the line it is about, and the links between neighbouring layers.  Every layer is drawn the way
// the page draws a hardware instruction: the word that names a step is a coloured tag (a gate,
// a rotation, a move, a preparation, a measurement, a round of error correction: one colour
// each, in every layer), a word of the grammar is coloured text, and pointing at either opens
// its card -- what it is, what it means, how it is written.  A click keeps the card open.  The
// Hamiltonian is read as math; Edit shows its text.  The links --
//
//     Hamiltonian line <-> logical lines   the terms each rz performs (computed by the checker)
//     logical line     <-> QEC program     the operations on the code the instruction is lowered to
//     QEC program line <-> protocol        where its protocol writes it, and the protocol it performs
//     protocol line    <-> circuit op      the protocol's expansion against the compiled circuit
//
// A click on a line lights what it is linked to in every other layer; on a design page a
// protocol line that the machine executes also takes the animation there, and the executing
// instruction lights its chain upward.  Edit turns the three texts into text boxes and checks
// what is written, in the page: the languages' own checker, run in a worker
// (qccd/hamsim/lang/web.py; `layers.check` is the worker's address).  `QCCDLayers.mount` is
// the widget.
(function () {
  'use strict';
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

  // what every control of the widget does, declared where the control is made (the agent
  // interface: a control without its sentence does not ship)
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, {
    'layers-view': {t: 'Layers view',
                    d: 'Show every layer of the co-design side by side, a full-height column each: the Hamiltonian, ' +
                       'the logical circuit, the QEC protocols, the gates and the hardware instructions.'},
    'layers-col': {t: 'Show or hide a layer\'s column', d: 'Each layer stands in a column of its own; this button shows or hides one.'},
    'layers-close': {t: 'Hide this column', d: 'Hides this layer\'s column; its button above the columns brings it back.'},
    'layers-wrap': {t: 'Wrap long lines',
                    d: 'Long lines wrap inside their column (on), or run on and scroll sideways (off).'},
    'layers-line': {t: 'A line of one layer',
                    d: 'Click to light what this line is linked to in every other layer: the Hamiltonian terms a rotation ' +
                       'performs, the operations on the code an instruction is lowered to, the protocol that defines each, ' +
                       'the instructions that use a protocol. On a design page a line the machine executes also takes the ' +
                       'animation to it: a line of the logical circuit, of the QEC program or of a protocol. Click again to clear. ' +
                       'Every highlighted word has a card: point at it for what it is, what it means and how it is written; ' +
                       'a click on the word keeps its card open until the next click or Escape.'},
    'layers-term': {t: 'A row of the Hamiltonian, written out',
                    d: 'The Hamiltonian on its lattice, every Pauli product with its number. A row is one layer of the ' +
                       'product formula: products on disjoint spins with one Pauli pattern. Click to light the logical ' +
                       'rotation that performs it, and its block in the evolution circuit below. Click again to clear.'},
    'layers-sec': {t: 'A section of a column',
                   d: 'Click to fold or unfold it: the Hamiltonian written out term by term, the evolution circuit, or ' +
                      'the protocols under the QEC program. It stays as you left it.'},
    'layers-flow': {t: 'A block of the evolution circuit',
                    d: 'The logical circuit as a circuit diagram, time running left to right, a wire for each code block, ' +
                       'between the brackets of the repeat. It shows as much as the column has room for: each block gate ' +
                       'by gate (its instructions on the wires, its name and angle above, the Hamiltonian terms it ' +
                       'performs below), else as a small box; in rows when the column is wide enough to read them as a ' +
                       'circuit, else on one line that scrolls sideways. Drag the column\'s edge for more room. It is ' +
                       'read from the logical circuit, so it changes when the circuit is compiled again. Error ' +
                       'correction is not drawn: a logical circuit does not write it, the protocol of every instruction ' +
                       'ends with a round. The amber block is where the circuit is. On a page whose machine runs a ' +
                       'whole step, that is the block the machine is executing: Play runs the step, and a click on a ' +
                       'block takes the animation to its first instruction. The page holds a stretch of a long step ' +
                       'at a time and loads the next by itself: a faded block is executed in a stretch that is not ' +
                       'loaded, and a click on it goes there; a block with a dashed edge runs across the edge of ' +
                       'the stretch that is loaded. On a page whose machine runs one round of error ' +
                       'correction, Play passes every block in turn and plays that round for each block whose ' +
                       'instructions end with it (marked with a dot); any other block is shown for a moment. Click a ' +
                       'block to go to its lines in the logical circuit; point at it to read what it does under the circuit.'},
    'layers-whole': {t: 'The whole step',
                    d: 'The machine programme is one whole Trotter step, and this bar is all of it, first instruction ' +
                       'on the left, last on the right. The amber mark is where the animation is. Click or drag ' +
                       'anywhere on the bar to go there. The page holds a stretch of the step at a time (the darker ' +
                       'stretch of the bar) and loads the next by itself: Play, Step, Glide and Phase run on through ' +
                       'the whole step, Reset goes back to its first instruction, and a click on a line or a block ' +
                       'that is executed elsewhere in the step goes there.'},
    'layers-flowd': {t: 'What a block of the circuit does',
                     d: 'The block pointed at, else clicked, else where the circuit is: the Hamiltonian terms it performs with their angle, and its ' +
                        'instructions in order. Each instruction tag and each Pauli letter has its card.'},
    'layers-checks': {t: 'The checks of this layer', d: 'Open or close the list of this layer\'s checks: what was checked, how, and on which line.'},
    'layers-check': {t: 'One check', d: 'Click to go to the line this check is about.'},
    'layers-edge': {t: 'Boundary between two columns',
                    d: 'Drag sideways: the column on the left and the one on the right share their room differently. ' +
                       'A double click shares it evenly.'},
    'layers-edit': {t: 'Edit the texts',
                    d: 'Turn the Hamiltonian, the logical circuit and the QEC protocols into text boxes. Check runs every check ' +
                       'again on what you wrote, here in the page; Done goes back to the checked view.'},
    'layers-text': {t: 'A layer\'s text', d: 'The program of this layer, to edit. Ctrl+Enter checks all three texts.'},
    'layers-run': {t: 'Check', d: 'Check the three texts as they stand: every layer\'s own checks and the ones between layers. A failed check names its line.'},
    'layers-lower': {t: 'Compile',
                     d: 'Write the logical circuit again from the Hamiltonian, for the same code blocks and spin placement, then check it. ' +
                        'A layer the code cannot perform is refused at its Hamiltonian line, with the reason.'},
    'layers-reset': {t: 'Reset', d: 'Put back the three texts as published.'},
    'layers-width': {t: 'The width of the layers',
                     d: 'The left edge of the panel that shows the layers. Drag sideways to make every column wider or ' +
                        'narrower, in proportion; a double click puts them back. A row with no room for its columns ' +
                        'scrolls sideways. The width you gave this panel for a single listing comes back with that listing.'},
  });

  // a page's way to check edited texts: the checker in a worker at `url`, started at the first
  // check.  `base` is what every request carries (the files' names, the page's own circuit).
  function checker(url, base) {
    let worker = null, seq = 0, waiting = {}, say = null;
    function fail(why) {
      for (const id in waiting) waiting[id].no(new Error(why));
      waiting = {}; worker = null;
    }
    return function run(req, tell) {
      say = tell;
      if (!worker) {
        try { worker = new Worker(new URL(url, location.href), {type: 'module'}); } catch (e) {
          return Promise.reject(new Error('this browser cannot start the checker here'));
        }
        worker.onmessage = (e) => {
          const m = e.data || {};
          if (m.progress) { if (say) say(m.progress); return; }
          if (m.fatal) { fail(m.fatal); return; }
          const w = waiting[m.id];
          if (!w) return;
          delete waiting[m.id];
          if (m.ok) w.yes(JSON.parse(m.out)); else w.no(new Error(m.error));
        };
        worker.onerror = () => fail('the checker did not load');
      }
      return new Promise((yes, no) => {
        const id = ++seq;
        waiting[id] = {yes, no};
        worker.postMessage({id, fn: 'check', arg: JSON.stringify(Object.assign({}, base, req))});
      });
    };
  }

  let TIP = null;
  function mount(root, S, opts) {
    opts = opts || {};
    // mounted again (an edited text was checked): the last mount's listeners go
    if (root._lyStop) root._lyStop.abort();
    const STOP = new AbortController();
    root._lyStop = STOP;
    const LIVE = {signal: STOP.signal};
    const prefix = opts.store || 'qccd.layers.';
    const store = {
      get(k) { try { return localStorage.getItem(prefix + k); } catch (e) { return null; } },
      set(k, v) { try { localStorage.setItem(prefix + k, v); } catch (e) { /* no store */ } },
    };
    if (opts.prepare) opts.prepare(S);     // what the page knows about this payload, before it is drawn
    const LAY = S.layers.map((l) => l.id);
    const BY = {};
    for (const l of S.layers) BY[l.id] = l;
    // A LAYER MAY STAND OVER ANOTHER, in that one's column (`over`): the logical circuit lowered
    // to the code, over the protocols that define its words.  It is a layer in every other way:
    // its lines are linked, clicked and followed by the animation as any layer's are.
    const HOST = {};
    for (const l of S.layers) if (l.over && BY[l.over] && !BY[l.over].over) HOST[l.id] = l.over;
    const OWN = LAY.filter((k) => !HOST[k]);
    const colOf = (k) => HOST[k] || k;
    const overOf = (k) => LAY.filter((h) => HOST[h] === k);
    const extra = opts.extra || [];
    const COLS = OWN.concat(extra.map((x) => x.id));
    // a column is named after the text that stands first in it
    const TITLE = (k) => (BY[k] ? BY[overOf(k)[0] || k].title : extra.find((x) => x.id === k).title);
    const dflt = (opts.cols || COLS).join(',');
    const chosen = new Set((store.get('cols') || dflt).split(',').filter((k) => COLS.includes(k)));
    if (!chosen.size) for (const k of dflt.split(',')) chosen.add(k);

    // ---- the links: tables 'a:b' of {line of a: [lines of b]} between two layers, read as a
    // graph.  A selection lights what it comes from (walking up the layers only) and what it
    // becomes (walking down only) -- never up and then down, which would light its siblings.
    const ORDER = {};
    [].concat.apply([], OWN.map((k) => overOf(k).concat([k]))).forEach((k, i) => { ORDER[k] = i; });
    const EDGE = {};
    const edge = (a, la, b, lb) => { (EDGE[a + ':' + la] = EDGE[a + ':' + la] || []).push([b, lb]); };
    for (const key in S.links) {
      const ab = key.split(':');
      if (ORDER[ab[0]] === undefined || ORDER[ab[1]] === undefined) continue;
      for (const l in S.links[key]) for (const m of S.links[key][l]) { edge(ab[0], +l, ab[1], m); edge(ab[1], m, ab[0], +l); }
    }
    function protoAt(line) {
      for (const name in S.protocols) { const sp = S.protocols[name]; if (line >= sp[0] && line <= sp[1]) return sp; }
      return null;
    }
    // what a line is linked to: {<layer>: [lines], span: [[a, b], ...]} (span: whole protocols)
    function linked(layer, line) {
      const out = {span: []};
      for (const k of LAY) out[k] = [];
      const span = (l) => { const sp = protoAt(l); if (sp && out.span.indexOf(sp) < 0) out.span.push(sp); return sp; };
      for (const dir of [-1, 1]) {
        const todo = [[layer, line]], seen = {};
        // a line inside a protocol stands for the protocol when asked what uses it
        if (layer === 'qec') { const sp = span(line); if (sp && sp[0] !== line && dir < 0) todo.push(['qec', sp[0]]); }
        while (todo.length) {
          const at = todo.pop();
          for (const to of EDGE[at[0] + ':' + at[1]] || []) {
            if ((ORDER[to[0]] - ORDER[at[0]]) * dir <= 0 || seen[to[0] + ':' + to[1]]) continue;
            seen[to[0] + ':' + to[1]] = 1;
            out[to[0]].push(to[1]);
            todo.push(to);
            if (to[0] === 'qec') { const sp = span(to[1]); if (sp && sp[0] !== to[1] && dir < 0) todo.push(['qec', sp[0]]); }
          }
        }
      }
      return out;
    }
    const hasLink = (layer, line) => {
      const x = linked(layer, line);
      return x.span.length > 0 || LAY.some((k) => x[k].length > 0);
    };

    // ---- the page
    const HINT = opts.hint || 'layers';
    const SHUT = new Set((store.get('shut') || '').split(',').filter(Boolean));
    let cols = '';
    for (const k of OWN) {
      const L = BY[k], bad = L.checks.filter((c) => !c.ok).length, over = overOf(k), T = BY[over[0] || k];
      // the text that stands over this one has the room it needs; this one folds under its own head
      const texts = !over.length ? '<div class="ly-lines" data-layer="' + k + '"></div>' :
        over.map((h) => '<div class="ly-half ly-half-over"><div class="ly-lines" data-layer="' + h + '"></div></div>').join('') +
        secHead('under-' + k, esc(T.under || L.title), esc(T.under_sub || L.file), 'ly-half') + '<div class="ly-lines" data-layer="' + k + '"></div></div>';
      cols += '<section class="ly-col" data-layer="' + k + '"><header><h4' + (T.sub ? ' title="' + esc(T.sub) + '"' : '') + '>' + esc(T.title) + '</h4><span class="ly-file">' +
              esc(T.file) + '</span><button class="ly-chk' + (bad ? ' bad' : '') + '" data-hint="' + HINT + '-checks" title="the checks of this layer">' +
              (bad ? bad + ' of ' + L.checks.length + ' fail' : L.checks.length + ' checks ✓') + '</button>' +
              (S.steps ? '<button class="ly-st" data-dir="-1" data-hint="layers-step" title="the statement before">‹</button>' +
                         '<button class="ly-st" data-dir="1" data-hint="layers-step" title="the next statement">›</button>' : '') +
              '<button class="ly-x" data-hint="' + HINT + '-close" title="hide this column">×</button></header>' +
              '<div class="ly-checks" hidden></div>' + texts + '</section>';
    }
    // ---- editing (a page that can check a text again: opts.edit = {layers, run(request, say)})
    const ED = opts.edit || null;
    const ST = opts.state || (opts.state = {});
    const textOf = (k) => BY[k].lines.map((sp) => sp.map((x) => x[1]).join('')).join('\n');
    const EDITS = ED ? ED.layers.filter((k) => BY[k]) : [];
    if (ED) {
      ST.texts = ST.texts || {};
      for (const k of EDITS) if (ST.texts[k] === undefined) ST.texts[k] = textOf(k);
      if (!ST.first) ST.first = {S, texts: Object.assign({}, ST.texts)};
    }
    const editing = !!(ED && ST.editing);
    const tools = !ED ? '' :
      '<span class="ly-status' + (ST.bad ? ' bad' : '') + '" role="status">' + esc(ST.msg || '') + '</span>' +
      (editing ? '<button class="ly-run" data-hint="' + HINT + '-run" title="check the texts as they stand (Ctrl+Enter)">Check</button>' +
                 '<button class="ly-lower" data-hint="' + HINT + '-lower" title="' + (S.edit ? 'write every program below the first one you changed again, then check'
                   : 'write the logical circuit again from the Hamiltonian, for the same blocks and spin placement, then check') + '">Compile</button>' +
                 '<button class="ly-reset" data-hint="' + HINT + '-reset" title="back to the texts as published">Reset</button>' : '') +
      '<button class="ly-edit' + (editing ? ' on' : '') + '" data-hint="' + HINT + '-edit" aria-pressed="' + editing + '" title="edit the texts and check them again, here in the page">' +
      (editing ? 'Done' : 'Edit') + '</button>';
    root.classList.add('ly');
    root.classList.toggle('ly-editing', editing);
    root.innerHTML =
      '<div class="ly-bar">' +
      COLS.map((k, i) => (i ? '<span class="ly-to">→</span>' : '') + '<button data-col="' + k + '" data-hint="' + HINT + '-col" title="show or hide the ' +
                         esc(TITLE(k)) + ' column">' + esc(TITLE(k)) + '</button>').join('') +
      '<span class="ly-grow"></span>' + tools + '<button class="ly-wrap" data-hint="' + HINT + '-wrap" title="wrap long lines inside their column">Wrap</button></div>' +
      (S.note ? '<p class="ly-note">' + S.note + '</p>' : '') + stepHTML(S) +
      (S.now ? '<p class="ly-now" data-hint="layers-now" aria-live="off"></p>' : '') +
      '<div class="ly-cols">' + cols + '</div>';
    const colsBox = root.querySelector('.ly-cols');
    // a text being edited is never folded away
    if (editing) for (const p of root.querySelectorAll('.ly-half.ly-shut')) p.classList.remove('ly-shut');
    // ---- under a layer's text.  The Hamiltonian written out on its lattice, a row for each
    // layer of the product formula; and the evolution circuit as a flow of blocks, time running
    // down, a wire for each code block.  The flow is read from the logical circuit (`S.flow`),
    // so it is the diagram of whatever scheme compiled that circuit.  A row and a block stand
    // for logical lines: they light with them (the executing ones amber), and a click goes there.
    function secHead(id, title, sub, cls) {
      return '<div class="ly-sec' + (cls ? ' ' + cls : '') + (SHUT.has(id) ? ' ly-shut' : '') + '" data-sec="' + id + '"><h5 role="button" tabindex="0" aria-expanded="' + !SHUT.has(id) +
             '" data-hint="' + HINT + '-sec" title="fold or unfold"><span class="ly-sec-t">' + title + '</span><small>' + sub + '</small></h5>';
    }
    function termsHTML(C, k) {
      let h = secHead('terms', 'Written out', C.terms + ' Pauli products on ' + C.spins + ' spins') + '<div class="ly-terms" data-notes="' + esc(k) + '">';
      C.rows.forEach((r, i) => {
        h += '<div class="ly-term' + (r.lq ? '' : ' ly-plain') + '"' + (r.lq ? ' data-goto="lq:' + r.lq + '" data-lines="' + r.lq + '"' : '') +
             ' data-hint="' + HINT + '-term" title="' + esc(r.terms + ' products on disjoint spins, all ' + r.letters + ': group ' + r.group +
             ' of the lattice’s bonds, one layer of the product formula') + '"><span class="ly-term-op">' +
             (i ? r.sign : 'H&#8239;=' + (r.sign === '+' ? '' : '&#8239;' + r.sign)) + '</span><span class="ly-term-tx">' + r.math + '</span></div>';
      });
      if (C.offset) h += '<div class="ly-term ly-plain"><span class="ly-term-op">+</span><span class="ly-term-tx">' + esc(C.offset) + '</span></div>';
      return h + '</div></div>';
    }
    // THE EVOLUTION CIRCUIT RUNS LEFT TO RIGHT, as a circuit is drawn: a horizontal wire for each
    // code block, a repeat as a pair of brackets with its count.  A block has two faces.  Drawn
    // gate by gate it is a frame on the wires it acts on with its instructions in their columns
    // (a two-block gate: a dot on the first block, a line, its tag on the second), its name
    // above the wires and the Hamiltonian terms it performs below them.  Drawn small it is a box
    // with its name.  `flowFit` shows the fullest face the column has room for.  What a block
    // stands for is also written under the circuit: the block pointed at, clicked, or current.
    const FLOW = [];                 // the detail of each block, by its number
    const FLOW_0 = '<span class="ly-fd-0">Point at a block of the circuit for what it does; click it to go to its lines.</span>';
    function flowHTML(F, k) {
      const wired = F.wires.length <= 6, n = wired ? F.wires.length : 1, P = 30;
      const at = {};
      F.wires.forEach((w, i) => { at[w.name] = i; });
      let wires = '';
      for (let i = 0; i < n; i++) wires += '<i class="ly-hw" style="top:' + (i * P + P / 2) + 'px"></i>';
      // a cell: a line above the wires, the wires with what stands on them, a line below
      const cell = (cls, inner, attrs, above, below) => '<div class="ly-fc' + (cls ? ' ' + cls : '') + '"' + (attrs || '') + '><span class="ly-fhd">' + (above || '') +
        '</span><div class="ly-fw" style="height:' + n * P + 'px">' + wires + inner + '</div>' +
        (below ? '<span class="ly-fcap" data-notes="' + esc(k) + '">' + below + '</span>' : '') + '</div>';
      const tagOf = (s) => '<span class="ly-tg ly-k-' + esc(s[0] || 'gate') + '" data-w="' + esc(s[1]) + '">' + esc(s[1]) + '</span>';
      // a page whose machine runs one whole step: every block is executed there, as far as the page animates
      const WHOLE = !!(S.step && S.step.on), SHARE = WHOLE && S.step.share ? S.step.share : null;
      const PT = partOf(S);
      const elsewhere = (lines) => !!PT && lines.some((l) => PT.lq[l]);
      const onMachine = '<span class="ly-tag" title="' + (WHOLE ? 'the machine of this page (' + esc(S.machine || '') + ') executes this block: every instruction\'s own gates and the round of error correction that ends it'
        : 'the machine programme of this page (' + esc(S.machine || '') + ') is the round of error correction that ends each instruction of this block') + '">on the machine</span>';
      const detail = (tag, html) => { FLOW.push({tag, html}); return FLOW.length - 1; };
      // where a row may break: between two blocks (CUT), never between a bracket of the repeat and
      // the block beside it, nor before the arrowheads that end the wires (GLUE marks a repeat's ends)
      const CUT = '\u0001', GLUE = '\u0002';
      const rowsOf = (html) => html.split(CUT).map((part) => {
        const run = part.split(GLUE).join('');
        return run.indexOf('<div class="ly-fc', 1) < 0 ? run : '<div class="ly-fj">' + run + '</div>';
      }).join('');
      // a block gate by gate: an instruction stands in the last column when its wires are free there
      function gates(nd, a, b) {
        const cols = [];
        for (const o of nd.ops || []) {
          const ix = wired ? o[2].map((w) => at[w]).filter((x) => x !== undefined) : [0];
          if (!ix.length) continue;
          const lo = Math.min.apply(null, ix), hi = Math.max.apply(null, ix);
          let c = cols[cols.length - 1];
          if (!c || c.busy.some((r) => r[0] <= hi && lo <= r[1])) { c = {busy: [], html: ''}; cols.push(c); }
          c.busy.push([lo, hi]);
          const chip = tagOf(o) + (o[3] > 1 ? '<small class="ly-fg-n">&times;' + o[3] + '</small>' : '');
          c.html += lo === hi
            ? '<span class="ly-fg1" style="grid-row:' + (lo - a + 1) + '">' + chip + '</span>'
            : '<span class="ly-fg2' + (ix[ix.length - 1] < ix[0] ? ' ly-up' : '') + '" style="grid-row:' + (lo - a + 1) + '/' + (hi - a + 2) +
              '"><span><i class="ly-fg-dot"></i></span><span>' + chip + '</span></span>';
        }
        return !cols.length ? '' : '<span class="ly-fb-g" data-notes="lq">' + cols.map((c) => '<span class="ly-fg-c" style="grid-template-rows:repeat(' + (b - a + 1) + ',' + P +
               'px)">' + c.html + '</span>').join('') + '</span>';
      }
      function node(nd) {
        if (nd.tag === 'repeat') {
          const count = Number(nd.count).toLocaleString('en-US');
          const id = detail('', '<div class="ly-fn-h"><b>repeat &times;' + count + '</b></div>' + (nd.note ? '<div class="ly-fn-n">' + nd.note + '</div>' : ''));
          const to = ' data-fi="' + id + '" data-goto="lq:' + nd.line + '" data-lines="' + nd.line + '" data-hint="' + HINT + '-flow"';
          return GLUE + cell('ly-fo', '<span class="ly-fbr"></span>', to) + nd.body.map(node).join(CUT) +
                 cell('ly-fe', '<span class="ly-fbr"></span><b class="ly-fx-n">&times;' + count + '</b>', to) + GLUE;
        }
        const ix = wired ? (nd.wires || []).map((w) => at[w]).filter((x) => x !== undefined) : [];
        const a = ix.length ? Math.min.apply(null, ix) : 0, b = ix.length ? Math.max.apply(null, ix) : n - 1;
        // of this block's operations, how many the page's frames execute (a whole step may be longer than the page)
        const sh = nd.here && S.machine && SHARE ? nd.lines.reduce((t, l) => { const s = SHARE[l] || [0, 0]; return [t[0] + s[0], t[1] + s[1]]; }, [0, 0]) : null;
        const far = !!(sh && sh[0] === 0), part = !!(sh && sh[0] > 0 && sh[0] < sh[1]);
        const here = !!(nd.here && S.machine) && !far;
        const id = detail(nd.tag,
          '<div class="ly-fn-h"><b data-notes="' + esc(k) + '">' + nd.title + '</b>' + (nd.angle ? '<span class="ly-fn-a">&theta;&#8239;=&#8239;' + esc(nd.angle) + '</span>' : '') +
          (here ? onMachine : '') + '</div>' +
          (nd.math ? '<div class="ly-fn-m" data-notes="' + esc(k) + '">' + nd.math + (nd.more ? ' <small>+ ' + nd.more + ' more</small>' : '') + '</div>' : '') +
          (nd.note ? '<div class="ly-fn-n">' + nd.note + '</div>' : '') +
          (nd.steps && nd.steps.length ? '<div class="ly-fn-steps">' + nd.steps.map(tagOf).join('') + '</div>' : '') +
          (!S.machine ? '' : WHOLE
            ? (part ? '<div class="ly-fn-n">On the machine: this page executes ' + Math.max(1, Math.round(100 * sh[0] / sh[1])) + '% of this block\'s operations' +
                      (PT ? ' in the stretch of the step that is loaded; the rest follows as the animation runs on (blocks overlap on the machine). Click the block to go to its first instruction.</div>'
                          : '; the rest is compiled and judged with the whole step. Click the block to go to its first instruction.</div>')
               : here ? '<div class="ly-fn-n">On the machine: the animation executes this block, each instruction\'s own gates and the round of error correction that ends it. Click the block to go to its first instruction.</div>'
               : far && elsewhere(nd.lines) ? '<div class="ly-fn-n">On the machine elsewhere in the step: the animation gets there by itself, and a click on the block goes to its first instruction now.</div>'
               : far ? '<div class="ly-fn-n">Compiled and judged with the whole step, but not among the instructions this page animates.</div>'
               : '<div class="ly-fn-n">Where the step starts: every ion in its trap, before the first instruction.</div>')
            : here
            ? '<div class="ly-fn-n">Animated: the round of error correction (' + esc(S.compiled || '') + ') that ends each of its instructions. Their own gates are checked; no machine programme holds them yet.</div>'
            : '<div class="ly-fn-n">Not animated: the machine programme of this page does not hold this block yet. Play passes over it.</div>'));
        const g = gates(nd, a, b);
        return cell('', '<div class="ly-fb ly-fk-' + esc(nd.tag) + (b > a ? ' ly-tall' : '') + (g ? '' : ' ly-nog') + (here ? ' ly-here' : '') + (far ? ' ly-far' : '') + (part ? ' ly-part' : '') + '" style="margin-top:' + (a * P + 3) +
                    'px;height:' + ((b - a + 1) * P - 6) + 'px" data-fi="' + id + '" data-goto="lq:' + nd.line + '" data-lines="' + nd.lines.join(',') + '"' +
                    (nd.key ? ' data-key="' + nd.key.join(',') + '"' : '') + ' data-hint="' + HINT + '-flow"><span class="ly-fb-c"><span class="ly-fb-s" data-notes="' + esc(k) + '">' +
                    (nd.short || nd.title) + '</span>' + (nd.sub ? '<span class="ly-fb-u">' + nd.sub + '</span>' : '') + '</span>' + g + '</div>', '',
                    nd.tag !== 'rot' ? '' : '<span data-notes="' + esc(k) + '">' + (nd.short || '') + '</span>' + (nd.angle ? '<i>&theta;&#8239;=&#8239;' + esc(nd.angle) + '</i>' : ''),
                    nd.math ? nd.math + (nd.more ? ' <small>+&#8239;' + nd.more + ' more</small>' : '') : '');
      }
      const heads = !wired ? '' : cell('ly-fl', F.wires.map((w) => '<span class="ly-fh" title="code block ' + esc(w.label) + '"><span>' + esc(w.label) + '</span></span>').join(''));
      return secHead('flow', 'Evolution circuit', F.blocks + ' blocks a step &middot; time runs left to right' +
                     (F.correct ? ' &middot; every instruction ends with a round of error correction (' + esc(F.correct) + ')' : '') + (!S.machine ? '' : !S.step ? ' &middot; amber: where the circuit is' : S.step.on ? ' &middot; amber: what the machine is executing' : '')) +
             '<div class="ly-fx">' + heads + rowsOf(F.nodes.map(node).join(CUT) + cell('ly-fz', '')) + '</div>' +
             '<div class="ly-fd" data-notes="lq" data-hint="' + HINT + '-flowd">' + FLOW_0 + '</div></div>';
    }
    function underHTML(k) {
      const h = (BY[k].concrete ? termsHTML(BY[k].concrete, k) : '') + (S.flow && S.flow.under === k ? flowHTML(S.flow, k) : '');
      return h ? '<div class="ly-under">' + h + '</div>' : '';
    }
    const ROWS = {};
    for (const k of LAY) {
      const L = BY[k];
      const byLine = {};
      for (const c of L.checks) (byLine[c.line] = byLine[c.line] || []).push(c);
      const g0 = new Set(L.starts || []);       // the lines where an instruction of the layer above starts
      const parts = [];
      L.lines.forEach((spans, i) => {
        const ln = i + 1, cs = byLine[ln] || [], bad = cs.some((c) => !c.ok);
        let tx = '';
        if (L.math && typeof L.math[i] === 'string') tx = L.math[i];          // the Hamiltonian, as math
        else for (const sp of spans) {
          const w = sp[1].trim();
          const note = sp[0] && L.notes[w] ? ' data-w="' + esc(w) + '"' : '';
          // a step's word is a tag in its kind's colour; a word of the grammar is coloured text
          const cls = sp[0].indexOf('tg-') === 0 ? 'ly-tg ly-k-' + sp[0].slice(3) : 'ly-t-' + sp[0];
          tx += sp[0] ? '<span class="' + cls + '"' + note + '>' + esc(sp[1]) + '</span>' : esc(sp[1]);
        }
        const mark = cs.length ? '<span class="ly-mk" title="' + esc(cs.map((c) => (c.ok ? '✓ ' : '✗ ') + c.claim + (c.how ? ' — ' + c.how : '')).join('\n')) +
                                 '">' + (bad ? '✗' : '✓') + '</span>' : '<span class="ly-mk"></span>';
        // the protocol the page's machine programme was compiled from
        const onM = k === 'qec' && !!S.machine && !!S.protocols && !!S.protocols[S.compiled] && S.protocols[S.compiled][0] === ln;
        parts.push('<div class="ly-ln' + (bad ? ' ly-bad' : '') + (hasLink(k, ln) ? '' : ' ly-plain') + (onM ? ' ly-here' : '') + (g0.has(ln) ? ' ly-g0' : '') +
                   '" data-layer="' + k + '" data-line="' + ln + '" data-hint="' + HINT + '-line"><span class="ly-no">' + ln + '</span>' + mark +
                   '<span class="ly-tx">' + (tx || ' ') + (onM ? '<span class="ly-tag" title="the machine programme of this page is one round of this protocol: ' +
                   esc(S.machine) + '">on the machine</span>' : '') + '</span></div>');
      });
      const box = root.querySelector('.ly-lines[data-layer="' + k + '"]');
      // a layer of several programs that run at once: each scrolls in a box of its own
      for (const p of L.panes || []) { parts[p[0] - 1] = '<div class="ly-pane">' + parts[p[0] - 1]; parts[p[1] - 1] += '</div>'; }
      box.innerHTML = parts.join('') + underHTML(k);
      box.classList.toggle('ly-math', !!L.math);
      ROWS[k] = {};
      for (const r of box.querySelectorAll('.ly-ln')) ROWS[k][r.getAttribute('data-line')] = r;
      const list = root.querySelector('.ly-col[data-layer="' + k + '"] .ly-checks');
      if (!list) continue;                       // a text over another: the column's checks are that one's
      list.innerHTML = L.checks.map((c, i) => '<div class="ly-check" data-layer="' + k + '" data-line="' + c.line + '" data-hint="' + HINT + '-check">' +
        '<span class="' + (c.ok ? 'ok' : 'no') + '">' + (c.ok ? '✓' : '✗') + '</span><span>' + esc(c.claim) +
        (c.how ? '<small>' + esc(c.how) + (c.line ? ' · line ' + c.line : '') + '</small>' : '') + '</span></div>').join('');
      if (L.checks.some((c) => !c.ok)) list.hidden = false;
    }
    const AREA = {};
    function gutter(k) {
      const ta = AREA[k], g = ta.previousSibling, n = ta.value.split('\n').length;
      const bad = {};
      if (!ST.dirty) for (const c of BY[k].checks) if (!c.ok && c.line) bad[c.line] = 1;
      let h = '';
      for (let i = 1; i <= n; i++) h += '<div' + (bad[i] ? ' class="bad"' : '') + '>' + i + '</div>';
      g.innerHTML = h;
      g.scrollTop = ta.scrollTop;
    }
    if (editing) {
      for (const k of EDITS) {
        const box = root.querySelector('.ly-lines[data-layer="' + k + '"]');
        const ed = document.createElement('div');
        ed.className = 'ly-ed';
        ed.innerHTML = '<div class="ly-gut"></div><textarea class="ly-text" data-layer="' + k + '" data-hint="' + HINT +
                       '-text" spellcheck="false" wrap="off" aria-label="' + esc(BY[k].title) + '"></textarea>';
        box.hidden = true;
        box.after(ed);
        const ta = AREA[k] = ed.lastChild;
        ta.value = ST.texts[k];
        gutter(k);
        const at = (ST.scroll || {})[k];
        if (at) { ta.scrollTop = at; ed.firstChild.scrollTop = at; }
        ta.addEventListener('scroll', () => { ed.firstChild.scrollTop = ta.scrollTop; }, LIVE);
        ta.addEventListener('input', () => {
          ST.texts[k] = ta.value;
          if (!ST.dirty) { ST.dirty = true; status('edited: Check to see what holds'); for (const x of EDITS) gutter(x); } else gutter(k);
        }, LIVE);
        ta.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); run(false); }
          if (ev.key === 'Tab' && !ev.shiftKey && !ev.ctrlKey && !ev.altKey) {      // a tab is four spaces, not a way out
            ev.preventDefault();
            const a = ta.selectionStart;
            ta.setRangeText('    ', a, ta.selectionEnd, 'end');
            ta.dispatchEvent(new Event('input'));
          }
        }, LIVE);
      }
    }
    function status(text, bad) {
      ST.msg = text; ST.bad = !!bad;
      const el = root.querySelector('.ly-status');
      if (el) { el.textContent = text; el.className = 'ly-status' + (bad ? ' bad' : ''); }
    }
    function again(S2) {            // draw the page again from a payload, as it stands
      ST.scroll = {};
      for (const k in AREA) ST.scroll[k] = AREA[k].scrollTop;
      if (opts.before) opts.before();       // the page takes back the columns it lent
      return mount(root, S2, opts);
    }
    let busy = false;
    async function run(lower) {
      if (!ED || busy) return null;
      busy = true;
      for (const b of root.querySelectorAll('.ly-run,.ly-lower,.ly-reset,.ly-edit')) b.disabled = true;
      status('checking…');
      try {
        const S2 = await ED.run({texts: Object.assign({}, ST.texts), lower: !!lower}, (text) => status(text));
        if (S2.texts) for (const k of EDITS) if (typeof S2.texts[k] === 'string') ST.texts[k] = S2.texts[k];
        const fails = [];
        let all = 0;
        for (const L of S2.layers) for (const c of L.checks) { all++; if (!c.ok) fails.push(L.title + (c.line ? ' line ' + c.line : '')); }
        ST.dirty = false;
        ST.msg = fails.length ? fails.length + ' of ' + all + ' checks fail: ' + fails.slice(0, 3).join(', ') + (fails.length > 3 ? ', …' : '')
                              : 'all ' + all + ' checks pass' + (S2.counts && S2.counts.cx ? ' · ' + S2.counts.cx.toLocaleString('en-US') + ' physical CNOTs a step' : '');
        ST.bad = fails.length > 0;
        ST.S = S2;
        return again(S2);
      } catch (e) {
        busy = false;
        for (const b of root.querySelectorAll('.ly-run,.ly-lower,.ly-reset,.ly-edit')) b.disabled = false;
        status(String((e && e.message) || e), true);
        return null;
      }
    }
    function setEditing(on) {
      if (!ED) return null;
      on = on === undefined ? !ST.editing : !!on;
      if (!on && ST.dirty) { ST.editing = false; return run(false); }       // leaving: what is shown is what was checked
      ST.editing = on;
      return again(S);
    }
    function reset() {
      if (!ED) return null;
      ST.texts = Object.assign({}, ST.first.texts);
      ST.dirty = false; ST.msg = 'the texts as published'; ST.bad = false; ST.S = null;
      return again(ST.first.S);
    }
    function toLine(k, line) {       // in a text box: select the line a check is about
      const ta = AREA[k];
      if (!ta) return false;
      const ls = ta.value.split('\n');
      let a = 0;
      for (let i = 0; i < line - 1 && i < ls.length; i++) a += ls[i].length + 1;
      ta.focus();
      ta.setSelectionRange(a, a + (ls[line - 1] || '').length);
      const lh = parseFloat(getComputedStyle(ta).lineHeight) || 18;
      ta.scrollTop = Math.max(0, (line - 1) * lh - ta.clientHeight / 3);
      return true;
    }
    const colEl = (k) => (BY[k] ? root.querySelector('.ly-col[data-layer="' + colOf(k) + '"]') : extra.find((x) => x.id === k).el);
    const linesOf = (k) => root.querySelector('.ly-lines[data-layer="' + k + '"]');
    function inView(k, line) {
      const col = linesOf(k), el = ROWS[k][line];
      if (!col || !el || !col.clientHeight) return;
      const into = (box, it, at) => {
        const h = box.clientHeight;
        if (at < box.scrollTop + 4 || at + it.offsetHeight > box.scrollTop + h - 20) box.scrollTop = Math.max(0, at - h / 3);
      };
      const pane = el.closest('.ly-pane');
      if (pane) into(pane, el, el.offsetTop);
      into(col, el, pane ? pane.offsetTop + el.offsetTop - pane.scrollTop : el.offsetTop);
    }

    // ---- selection (a click) and cursor (the executing instruction)
    let SEL = null;
    function clear(cls) { for (const el of root.querySelectorAll('.' + cls)) el.classList.remove(cls); }
    function mark(k, line, cls) { const el = ROWS[k] && ROWS[k][line]; if (el) el.classList.add(cls); return el; }
    // what stands under a text (a written-out row, a block of the flow) lights with its lines
    const UNDER = [];
    for (const el of root.querySelectorAll('.ly-under [data-lines]')) {
      const all = el.getAttribute('data-lines').split(',');
      UNDER.push([el, el.getAttribute('data-goto').split(':')[0], all, el.hasAttribute('data-key') ? el.getAttribute('data-key').split(',') : all]);
    }
    // under the circuit: the block pointed at, else the one clicked
    const flowBox = root.querySelector('.ly-fx'), flowDet = root.querySelector('.ly-fd');
    let flowAt = null;
    function flowDetail() {
      if (!flowDet) return;
      const el = flowAt || flowBox.querySelector('.ly-fb.ly-sel[data-fi], .ly-fo.ly-sel[data-fi]') || flowBox.querySelector('.ly-fb.ly-cur[data-fi]');
      const d = el ? FLOW[+el.getAttribute('data-fi')] : null;
      if (flowDet._of === d) return;
      flowDet._of = d;
      flowDet.className = 'ly-fd' + (d && d.tag ? ' ly-fk-' + d.tag : '');
      flowDet.innerHTML = d ? d.html : FLOW_0;
    }
    if (flowBox) {
      flowBox.addEventListener('mouseover', (ev) => { const b = ev.target.closest('[data-fi]'); if (b !== flowAt) { flowAt = b; flowDetail(); } }, LIVE);
      flowBox.addEventListener('mouseleave', () => { flowAt = null; flowDetail(); }, LIVE);
    }
    // AS MUCH AS THE COLUMN HAS ROOM FOR.  Fullest first: every block gate by gate, then every
    // block as a small box.  A face is taken when the circuit then stands on one line, or in a
    // few rows of a column wide enough for each row to read as a circuit (a narrow column would
    // stack the blocks, and a circuit is never a column of blocks).  When not even the boxes
    // fit, they stand on one line that scrolls sideways.  Fitted again when the column's width
    // changes; a few pixels (a scrollbar coming or going) never change the face.
    const FIT = {gates: {rows: 4, width: 320}, boxes: {rows: 3, width: 300}};
    let fitW = -1;
    function flowFit(force) {
      if (!flowBox) return;
      const w = flowBox.clientWidth;
      if (!w || (!force && Math.abs(w - fitW) <= 20)) return;
      fitW = w;
      const cells = Array.from(flowBox.children);
      const rows = () => { const tops = new Set(); for (const c of cells) tops.add(c.offsetTop); return tops.size; };
      const face = (name, inRows) => { flowBox.className = 'ly-fx' + (name === 'gates' ? ' ly-g' : '') + (inRows ? ' ly-rows' : ''); flowBox.setAttribute('data-face', name); };
      for (const name of ['gates', 'boxes']) {
        face(name, true);
        const r = rows();
        if (r === 1 || (r <= FIT[name].rows && w >= FIT[name].width)) return;
      }
      face('boxes', false);
    }
    if (flowBox && typeof ResizeObserver !== 'undefined') {
      if (root._flowRO) root._flowRO.disconnect();
      root._flowRO = new ResizeObserver(() => flowFit(false));
      root._flowRO.observe(flowBox.parentNode);
    }
    // The line follows: when the boxes clicked or linked change, or the boxes being executed, it
    // scrolls so the first of them is in view, clear of the wire names.  Never while the reader
    // points at the circuit: a box must not move from under the pointer.
    const flowSeen = {};
    function flowFollow() {
      if (!flowBox) return;
      let to = null;
      for (const kind of [['sel', '.ly-fb.ly-sel, .ly-fb.ly-link'], ['cur', '.ly-fb.ly-cur']]) {
        const on = Array.from(flowBox.querySelectorAll(kind[1]));
        const key = on.map((e) => e.getAttribute('data-goto')).join(' ');
        if (key !== flowSeen[kind[0]] && on.length && !to) to = on[0];
        flowSeen[kind[0]] = key;
      }
      if (!to || flowAt || flowBox.matches(':hover')) return;
      // in rows: the column scrolls down or up to the row of that box
      const col = flowBox.closest('.ly-lines');
      if (col && col.scrollHeight > col.clientHeight) {
        const c = col.getBoundingClientRect(), r = to.closest('.ly-fc').getBoundingClientRect();
        if (r.bottom > c.bottom - 6) col.scrollTop += Math.min(r.bottom - c.bottom + 6, r.top - c.top - 30);
        else if (r.top < c.top + 30) col.scrollTop += r.top - c.top - 30;
      }
      if (flowBox.scrollWidth <= flowBox.clientWidth) return;
      const box = flowBox.getBoundingClientRect(), b = to.getBoundingClientRect();
      const head = flowBox.querySelector('.ly-fl'), lead = head ? head.getBoundingClientRect().width : 0;
      // room after it for the box that comes next, so the reader sees where the circuit goes
      if (b.left >= box.left + lead && b.right + Math.min(44, box.width / 4) <= box.right) return;
      flowBox.scrollLeft += b.left - box.left - lead - 12;
    }
    function underMarks() {
      for (const u of UNDER) {
        const rows = ROWS[u[1]] || {};
        // executing or clicked: any of its lines; linked: the lines it is linked by
        for (const cls of ['ly-cur', 'ly-sel', 'ly-link']) {
          u[0].classList.toggle(cls, u[cls === 'ly-link' ? 3 : 2].some((l) => rows[l] && rows[l].classList.contains(cls)));
        }
      }
      flowDetail();
      flowFollow();
    }
    function select(layer, line, quiet) {
      clear('ly-sel'); clear('ly-link'); clear('ly-span');
      SEL = layer ? {layer, line} : null;
      if (!layer) { underMarks(); return null; }
      mark(layer, line, 'ly-sel');
      const x = linked(layer, line);
      for (const sp of x.span) for (let l = sp[0]; l <= sp[1]; l++) if (!(layer === 'qec' && l === line)) mark('qec', l, 'ly-span');
      for (const k of LAY) {
        const ls = x[k].slice().sort((a, b) => a - b);
        for (const l of ls) if (!(k === layer && l === line)) mark(k, l, 'ly-link');
        if (ls.length && k !== layer && chosen.has(colOf(k))) inView(k, ls[0]);
      }
      underMarks();
      if (!quiet && opts.onSelect) opts.onSelect(layer, line, x);
      return x;
    }
    // `follow`: true brings every layer's executing lines into view; 'moved' only those of a
    // layer whose executing lines changed, so a text follows the animation from one operation to
    // the next and stays where its reader scrolled it in between
    let CUR = {};
    const SEEN = {};
    // `held` is where every other program that runs at the same time stands
    function setCursor(cur, follow, held) {
      clear('ly-cur'); clear('ly-at');
      for (const k in held || {}) for (const l of held[k]) mark(k, l, 'ly-at');
      CUR = cur || {};
      for (const k of LAY) {
        const ls = [].concat(CUR[k] || []), key = ls.join(',');
        for (const l of ls) mark(k, l, 'ly-cur');
        if (ls.length && chosen.has(colOf(k)) && !SEL && (follow === true || (follow && key !== SEEN[k]))) inView(k, ls[0]);
        SEEN[k] = key;
      }
      underMarks();
    }

    // ---- which columns stand, and how wide; every boundary drags
    const WID = (() => { try { return JSON.parse(store.get('colws') || '{}') || {}; } catch (e) { return {}; } })();
    // a column the page owns (its circuit, its hardware listing) stands in the row while the
    // view shows, and goes back to the place a marker keeps for it
    const homes = extra.map((x) => ({x, mark: document.createComment('')}));
    const shown = () => COLS.filter((k) => chosen.has(k) && colEl(k) && colEl(k).parentNode === colsBox && !colEl(k).hidden);
    const BASE = opts.width || 250;
    // what a column asks for until the reader drags it: the one that carries the circuit, twice
    // the others, so the circuit has room to be drawn gate by gate
    const want = (k) => WID[k] || (S.flow && S.flow.under === k ? BASE * 2 : BASE);
    // a column is never narrower than this (layers.css: `.ly-col{min-width}`): a row with no room
    // for its columns scrolls sideways
    const MIN = 180;
    let standing = opts.standing === undefined ? true : !!opts.standing;      // extra columns stand only while the view shows
    function applyCols() {
      for (const k of OWN) colEl(k).hidden = !chosen.has(k);
      for (const b of root.querySelectorAll('.ly-bar button[data-col]')) b.className = chosen.has(b.getAttribute('data-col')) ? 'on' : '';
      for (const h of homes) {
        const el = h.x.el, want = standing && chosen.has(h.x.id);
        if (want && el.parentNode !== colsBox) {
          el.before(h.mark);
          const after = COLS.slice(COLS.indexOf(h.x.id) + 1).map(colEl).find((c) => c && c.parentNode === colsBox);
          colsBox.insertBefore(el, after || null);
          el.classList.add('ly-col'); el.setAttribute('data-layer', h.x.id); el.prepend(h.edge);
        }
        if (!want && el.parentNode === colsBox) {
          h.mark.replaceWith(el);
          el.classList.remove('ly-col'); el.removeAttribute('data-layer'); el.style.flex = ''; h.edge.remove();
        }
      }
      const sh = shown();
      sh.forEach((k, i) => {
        colEl(k).style.flex = want(k) + ' 1 0px';
        const e = colEl(k).querySelector(':scope > .ly-edge'); if (e) e.hidden = i === 0;
      });
      if (opts.onCols) opts.onCols(sh.reduce((a, k) => a + want(k), 0) || BASE, sh);
    }
    function dragX(el, start, move, end) {
      el.addEventListener('pointerdown', (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        el.setPointerCapture(ev.pointerId);
        el.classList.add('on');
        document.body.classList.add('ly-dragx');
        const x0 = ev.clientX, ctx = start();
        const mv = (e) => move(e.clientX - x0, ctx);
        const up = () => { el.removeEventListener('pointermove', mv); el.classList.remove('on'); document.body.classList.remove('ly-dragx'); end(ctx); };
        el.addEventListener('pointermove', mv);
        el.addEventListener('pointerup', up, {once: true});
        el.addEventListener('pointercancel', up, {once: true});
      });
    }
    const keepWidths = () => store.set('colws', JSON.stringify(WID));
    // The columns as they stand, in pixels, and what one pixel is in the kept widths.  A kept
    // width is a column's share of the row; the sum of them is what the row asks for (on a design
    // page: how wide the panel is), so a boundary that moves leaves the sum as it was.
    function measure() {
      const sh = shown(), px = {};
      let sum = 0, tot = 0;
      for (const x of sh) { px[x] = colEl(x).getBoundingClientRect().width; tot += px[x]; sum += want(x); }
      const unit = tot ? sum / tot : 1;
      for (const x of sh) { WID[x] = px[x] * unit; colEl(x).style.flex = WID[x] + ' 1 0px'; }
      return {px, unit};
    }
    function edgeFor(k) {
      const e = document.createElement('div');
      e.className = 'ly-edge';
      e.setAttribute('data-hint', HINT + '-edge');
      e.title = 'drag to share the room between these two columns differently (double-click: evenly)';
      const before = () => { const sh = shown(), i = sh.indexOf(k); return i > 0 ? sh[i - 1] : null; };
      dragX(e, () => {
        const a = before();
        if (!a) return null;
        const m = measure();
        return {a, pa: m.px[a], pb: m.px[k], unit: m.unit};
      }, (d, c) => {
        if (!c) return;
        const na = Math.max(Math.min(MIN, c.pa), Math.min(c.pa + c.pb - Math.min(MIN, c.pb), c.pa + d));
        WID[c.a] = na * c.unit; WID[k] = (c.pa + c.pb - na) * c.unit;
        colEl(c.a).style.flex = WID[c.a] + ' 1 0px';
        colEl(k).style.flex = WID[k] + ' 1 0px';
      }, (c) => { if (c) keepWidths(); });
      e.addEventListener('dblclick', () => {
        const a = before();
        if (!a) return;
        measure();
        WID[a] = WID[k] = (WID[a] + WID[k]) / 2;
        keepWidths(); applyCols();
      });
      return e;
    }
    for (const k of OWN) colEl(k).prepend(edgeFor(k));
    for (const h of homes) h.edge = edgeFor(h.x.id);
    function setCol(k, on) {
      if (on === undefined) on = !chosen.has(k);
      if (on) chosen.add(k); else chosen.delete(k);
      store.set('cols', COLS.filter((x) => chosen.has(x)).join(','));
      applyCols();
      if (SEL) select(SEL.layer, SEL.line, true);
      setCursor(CUR, true);
    }
    const wrapBtn = root.querySelector('.ly-wrap');
    wrapBtn.title = 'wrap long lines inside their column';
    function setWrap(on) {
      root.classList.toggle('ly-nowrap', !on);
      wrapBtn.className = 'ly-wrap' + (on ? ' on' : '');
      wrapBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    setWrap(store.get('wrap') !== '0');
    wrapBtn.addEventListener('click', () => { const on = root.classList.contains('ly-nowrap'); setWrap(on); store.set('wrap', on ? '1' : '0'); }, LIVE);

    root.addEventListener('click', (ev) => {
      const t = ev.target;
      if (t.closest('.ly-edit')) { setEditing(); return; }
      if (t.closest('.ly-run')) { run(false); return; }
      if (t.closest('.ly-lower')) { run(true); return; }
      if (t.closest('.ly-reset')) { reset(); return; }
      const x = t.closest('.ly-x');
      if (x) { setCol(x.closest('.ly-col').getAttribute('data-layer'), false); return; }
      const b = t.closest('.ly-bar button[data-col]');
      if (b) { setCol(b.getAttribute('data-col')); return; }
      const st = t.closest('.ly-st');
      if (st) { if (opts.onStep) opts.onStep(st.closest('.ly-col').getAttribute('data-layer'), +st.getAttribute('data-dir')); return; }
      const chk = t.closest('.ly-chk');
      if (chk) { const list = chk.closest('.ly-col').querySelector('.ly-checks'); list.hidden = !list.hidden; return; }
      const c = t.closest('.ly-check');
      if (c) { const k = c.getAttribute('data-layer'), ln = +c.getAttribute('data-line'); if (ln && !toLine(k, ln)) { select(k, ln); inView(k, ln); } return; }
      const sec = t.closest('.ly-sec > h5');
      if (sec) {            // a section under a text folds, and stays as the reader left it
        const box = sec.parentNode, id = box.getAttribute('data-sec'), shut = !box.classList.contains('ly-shut');
        box.classList.toggle('ly-shut', shut);
        sec.setAttribute('aria-expanded', String(!shut));
        if (shut) SHUT.add(id); else SHUT.delete(id);
        store.set('shut', Array.from(SHUT).join(','));
        return;
      }
      const dw = t.closest('.ly-fd [data-w]');
      if (dw) { pin(dw, ev.clientX, ev.clientY); return; }       // a word of the block's detail: its card
      const g = t.closest('[data-goto]');
      if (g) {              // a written-out row, a block of the flow: to the line it stands for
        const to = g.getAttribute('data-goto').split(':'), gl = +to[1], gw = t.closest('[data-w]');
        if (gw) pin(gw, ev.clientX, ev.clientY);
        if (SEL && SEL.layer === to[0] && SEL.line === gl) { if (!gw) select(null); } else { select(to[0], gl); if (chosen.has(colOf(to[0]))) inView(to[0], gl); }
        if (opts.onBlock && g.hasAttribute('data-fi') && g.hasAttribute('data-lines')) opts.onBlock(g.getAttribute('data-lines').split(',').map(Number));
        return;
      }
      const r = t.closest('.ly-ln');
      if (!r) return;
      const k = r.getAttribute('data-layer'), ln = +r.getAttribute('data-line');
      const word = t.closest('[data-w]');
      if (word) pin(word, ev.clientX, ev.clientY);
      // a click on a word explains it and selects its line; it never clears the selection
      if (SEL && SEL.layer === k && SEL.line === ln) { if (!word) select(null); } else select(k, ln);
    }, LIVE);

    root.addEventListener('keydown', (ev) => {       // a section's head is a button for the keyboard too
      if ((ev.key === 'Enter' || ev.key === ' ') && ev.target.matches && ev.target.matches('.ly-sec > h5')) { ev.preventDefault(); ev.target.click(); }
    }, LIVE);

    // a word's card, at the pointer: its tag, what it is, what it means, how it is written --
    // the card a hardware instruction has.  A click on the word keeps it open.
    if (!TIP) { TIP = document.createElement('div'); TIP.className = 'ly-tip'; document.body.appendChild(TIP); }
    const tip = TIP;
    let PIN = null;
    function noteOf(w) {
      // a word's language is its line's layer; under a text, the nearest `data-notes` says whose
    // (a block's instruction tags speak the logical circuit's, its math the Hamiltonian's)
      const host = w.closest('[data-notes], .ly-ln');
      const k = host && (host.getAttribute('data-notes') || host.getAttribute('data-layer'));
      return k && BY[k] ? BY[k].notes[w.getAttribute('data-w')] : null;
    }
    function cardHTML(w, n) {
      const shown = w.textContent.trim();
      return '<span class="' + (n.k ? 'ly-tg ly-k-' + n.k : 'ly-tipw') + '">' + esc(shown) + '</span><b class="n">' + esc(n.t) + '</b>' +
             '<div class="what">' + esc(n.d) + '</div>' + (n.f ? '<code>' + esc(n.f) + '</code>' : '');
    }
    function showTip(w, x, y) {
      const n = noteOf(w);
      if (!n) { hideTip(); return false; }
      tip.innerHTML = cardHTML(w, n);
      tip.style.display = 'block';
      const W = window.innerWidth || 1600, H = window.innerHeight || 900, wd = Math.min(460, W - 24);
      tip.style.left = Math.round(Math.max(8, Math.min(x + 14, W - wd - 8))) + 'px';
      tip.style.top = Math.round(y + 16 > H - 200 ? Math.max(8, y - 16 - tip.offsetHeight) : y + 16) + 'px';
      return true;
    }
    function hideTip() { tip.style.display = 'none'; tip.classList.remove('pin'); PIN = null; }
    function pin(w, x, y) { if (showTip(w, x, y)) { PIN = w; tip.classList.add('pin'); } }
    root.addEventListener('mousemove', (ev) => {
      const w = ev.target.closest && ev.target.closest('[data-w]');
      if (PIN) return;                          // a kept card stays where it is
      if (w) showTip(w, ev.clientX, ev.clientY); else tip.style.display = 'none';
    }, LIVE);
    root.addEventListener('mouseleave', () => { if (!PIN) tip.style.display = 'none'; }, LIVE);
    document.addEventListener('click', (ev) => { if (PIN && !(ev.target.closest && ev.target.closest('[data-w]'))) hideTip(); }, LIVE);
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && PIN) hideTip(); }, LIVE);
    STOP.signal.addEventListener('abort', () => { tip.style.display = 'none'; tip.classList.remove('pin'); });

    applyCols();
    // the page's handle on the widget, whichever mount is the live one
    const handle = root.QCCD_LAYERS = {
      data: S, edit: ED ? {state: ST, run, reset, setEditing, areas: AREA} : null,
      root, colsBox, select, setCursor, setCol, applyCols, linked, shown,
      cols: () => COLS.filter((k) => chosen.has(k)),
      sel: () => SEL, cur: () => CUR, rows: ROWS, widths: WID, min: MIN, tip, pinned: () => PIN,
      stand(on) { standing = !!on; applyCols(); },
      resetWidths() { for (const k of COLS) delete WID[k]; store.set('colws', ''); applyCols(); },
      store,
    };
    if (opts.onMount) opts.onMount(handle);
    return handle;
  }

  // ---- on a design page: the Layers view of the Program pane -----------------------------
  // A WHOLE STEP, A STRETCH AT A TIME.  A page keeps where every ion is at every instruction it
  // animates, so a step too long for one page is held a stretch at a time: each stretch is a page
  // that starts with every ion where the stretch before left it (`step.part`: this page's number,
  // the pages, each stretch's first instruction, and for each line of the logical circuit and of
  // the QEC program the instruction of the step it starts at).  The reader is never asked to
  // change page: the step is one bar, and every way of moving through it -- Play, Step, a click
  // on the bar, on a line, on a block -- loads the stretch it needs by itself (`studio`).
  function partOf(S) { const T = S && S.step && S.step.on ? S.step.part : null; return T && T.n > 1 ? T : null; }
  function stepHTML(S) {
    const T = partOf(S);
    if (!T) return '';
    const pc = (x) => (100 * x / Math.max(1, T.total - 1)).toFixed(3) + '%';
    const a = T.first[T.k], b = (T.k + 1 < T.n ? T.first[T.k + 1] : T.total) - 1;
    return '<div class="ly-step" data-hint="layers-whole"><span class="ly-step-t">The whole step' + (T.T_ms ? ', ' + (T.T_ms / 1000).toFixed(2) + ' s' : '') + '</span>' +
           '<div class="ly-step-bar" role="slider" tabindex="0" aria-label="where the animation is in the step" aria-valuemin="1" aria-valuemax="' + T.total +
           '" aria-valuenow="' + (a + 1) + '" title="the whole step, first instruction to last: click or drag to go anywhere in it">' +
           '<i class="ly-step-in" style="left:' + pc(a) + ';width:' + pc(b - a) + '"></i><i class="ly-step-at" style="left:' + pc(a) + '"></i></div>' +
           '<span class="ly-step-n" role="status"></span></div>';
  }

  // the page's own `seek` (the keys, the slider), asked first whether a frame past either end is another page's
  function seekPast(elsewhere) {
    const base = seek;
    // eslint-disable-next-line no-global-assign
    seek = function (i) { if (!elsewhere(i)) return base.apply(this, arguments); };
  }

  function studio(S0) {
    let S = S0, W = null;
    if (S0.hints) Object.assign(window.QCCD_HINTS, S0.hints);      // the same controls, said for this page's programs
    const seg = document.getElementById('pView');
    const pane = document.getElementById('paneP');
    const pHw = document.getElementById('pHw'), pQ = document.getElementById('paneQ');
    if (!seg || !pane || !SRC) return;
    const btn = document.createElement('button');
    btn.id = 'pvlayers';
    btn.setAttribute('data-view', 'layers');
    btn.setAttribute('data-hint', 'layers-view');
    btn.title = S0.view || 'every layer of the co-design, a column each: Hamiltonian, logical circuit, QEC protocols, gates, hardware';
    btn.textContent = 'Layers';
    seg.appendChild(btn);
    const block = document.createElement('div');
    block.className = 'pblock';
    block.id = 'pLayers';
    pane.appendChild(block);

    // the circuit operations each protocol line is for, and the first frame that executes it
    // (of the texts as they stand: an edited text that was checked brings its own)
    let opLine = {}, FIRST = {};
    // A WHOLE STEP ON THE MACHINE.  When the machine programme is one whole step of the logical
    // circuit (`step.on`), every circuit operation has its logical line and its protocol lines, so
    // every frame has them too: the lines of the operations it executes, or carries ions for, and
    // between two of those the lines of the last.  The circuit's position is then the animation's:
    // nothing is walked.  FIRSTLQ is the first frame of each logical line that this page animates.
    let STEP = null, FL = [], FQ = [], FW = [], FIRSTLQ = {}, FIRSTLOW = {};
    // EVERY INSTRUCTION SAYS ITS LINE IN EVERY LAYER (`S.steps`, {instruction: [lines of each layer]}):
    // a page whose programs run at several places at once.  AT is the lines of each frame, START the
    // first frame of each line, HELD the last line each box of a layer (`panes`) had reached.
    let AT = null, START = {}, HELD = [];
    function indexSteps(D) {
      const ids = D.layers.map((l) => l.id), at = {}, held = {};
      AT = []; START = {}; HELD = [];
      for (const k of ids) { START[k] = {}; at[k] = []; }
      const box = {};
      for (const l of D.layers) (l.panes || []).forEach((p, i) => { for (let x = p[0]; x <= p[1]; x++) box[l.id + ':' + x] = l.id + '/' + i; });
      P.frames.forEach((f, i) => {
        const now = D.steps[f.id];
        if (now) ids.forEach((k, j) => {
          if (now[j].length) at[k] = now[j];
          for (const l of now[j]) { if (START[k][l] === undefined) START[k][l] = i; if (box[k + ':' + l]) held[box[k + ':' + l]] = l; }
        });
        AT.push(Object.assign({}, at));
        HELD.push(Object.assign({}, held));
      });
    }
    function step(k, dir) {
      const all = Object.keys(START[k]).map((l) => START[k][l]).sort((a, b) => a - b);
      const to = dir > 0 ? all.find((i) => i > frame) : all.reverse().find((i) => i < frame);
      W.select(null);
      if (to !== undefined) seek(to);
    }
    const lineOfOps = (ops) => { for (const o of ops) if (opLine[o]) return opLine[o]; return 0; };
    function opsOf(f) {
      if (!f || f.id === undefined) return [];
      return SRC.realises[f.id] || (SRC.toward || {})[f.id] || (SRC.after || {})[f.id] || [];
    }
    // an edited text that still is the compiled step keeps the step's parts: its lines may have
    // moved, so they are found again through the circuit operations (the same before and after)
    function carryPart(D) {
      const T0 = S0.step && S0.step.part;
      if (!T0 || !D.step || !D.step.on || D.step.part) return;
      const to = {};
      S0.step.lq.forEach((l, k) => { if (to[l] === undefined) to[l] = D.step.lq[k]; });
      const moved = (m) => { const o = {}; for (const l in m) if (to[l] !== undefined) o[to[l]] = m[l]; return o; };
      const low = {};
      if (S0.step.low && D.step.low) S0.step.low.forEach((l, k) => { if (T0.low && T0.low[l] && low[D.step.low[k]] === undefined) low[D.step.low[k]] = T0.low[l]; });
      D.step.part = Object.assign({}, T0, {lq: moved(T0.lq), low});
    }
    function index(D) {
      carryPart(D);
      opLine = D.op_qec || {};
      AT = null;
      FIRST = {}; FIRSTLQ = {}; FIRSTLOW = {}; FL = []; FQ = []; FW = [];
      if (D.steps) { STEP = null; indexSteps(D); return; }
      STEP = D.step && D.step.on ? D.step : null;
      if (STEP) {
        const at = {}, num = (a, b) => a - b, share = {};
        SRC.ops.forEach((o, k) => { at[o.i] = k; });
        STEP.lq.forEach((l) => { (share[l] = share[l] || [0, 0])[1]++; });
        // an operation is executed in this page when every instruction that performs it is among the page's frames
        const need = {}, got = {};
        for (const id in SRC.realises) for (const o of SRC.realises[id]) { const k = at[o]; if (k !== undefined) need[k] = (need[k] || 0) + 1; }
        let lq = [], qec = [], low = [];
        for (let i = 0; i < P.frames.length; i++) {
          const real = SRC.realises[P.frames[i].id] || [];
          const ops = real.length ? real : opsOf(P.frames[i]);
          const a = new Set(), b = new Set(), c = new Set();
          for (const o of ops) {
            const k = at[o];
            if (k === undefined) continue;
            a.add(STEP.lq[k]);
            for (const l of STEP.sets[STEP.set[k]] || []) b.add(l);
            if (STEP.low) c.add(STEP.low[k]);
          }
          if (a.size) { lq = Array.from(a).sort(num); qec = Array.from(b).sort(num); low = Array.from(c).sort(num); }
          FL.push(lq); FQ.push(qec); FW.push(low);
          for (const o of real) {
            const k = at[o];
            if (k === undefined) continue;
            if (FIRSTLQ[STEP.lq[k]] === undefined) FIRSTLQ[STEP.lq[k]] = i;
            if (STEP.low && FIRSTLOW[STEP.low[k]] === undefined) FIRSTLOW[STEP.low[k]] = i;
            got[k] = (got[k] || 0) + 1;
            if (got[k] === need[k]) share[STEP.lq[k]][0]++;
            for (const l of STEP.sets[STEP.set[k]] || []) if (FIRST[l] === undefined) FIRST[l] = i;
          }
        }
        // a later stretch opens between two operations: until its first one, the lines of that one
        if (STEP.part && STEP.part.k > 0) {
          const f0 = FL.findIndex((x) => x.length);
          for (let i = 0; i < f0; i++) { FL[i] = FL[f0]; FQ[i] = FQ[f0]; FW[i] = FW[f0]; }
        }
        STEP.share = share;       // logical line -> [operations this page's frames execute, operations in the step]
        return;
      }
      for (let i = 0; i < P.frames.length; i++) {
        for (const o of SRC.realises[P.frames[i].id] || []) {
          const ln = opLine[o];
          if (ln && FIRST[ln] === undefined) FIRST[ln] = i;
        }
      }
    }
    function seek(i) { stop(); frame = i; phase = 1; slider.value = String(frame); draw(); }
    // MOVING THROUGH A WHOLE STEP.  The step is one run of instructions, numbered from 0; this
    // page holds a stretch of it, and another stretch is another page.  Nothing here is the
    // reader's to manage: wherever they go in the step, the stretch that holds it is loaded, with
    // the speed and the colouring they had; when Play ran into it, it goes on playing.
    const GO = 'qccd.studio.ly.go';
    const PT = () => (STEP ? partOf({step: STEP}) : null);
    // a frame of this page as an instruction of the step: a later stretch opens on the state
    // after the instruction before its first
    const whole = (f) => { const T = PT(); return T ? T.first[T.k] + f - (T.k ? 1 : 0) : f; };
    let leaving = false, goal = null;
    function leave(to, play) {
      if (leaving) return;
      leaving = true;
      stop();
      try { sessionStorage.setItem(GO, JSON.stringify({play: !!play, speed: speedSel.value, mode: MODE.value})); } catch (e) { /* no store: it opens paused */ }
      syncBar();
      // The step is one visit, whatever the page holds of it: the stretch that is left is
      // replaced, never stacked behind Back.  A page that stayed in the browser's history would
      // stay in its memory too (some 300 MB each), and Back would walk the reader's own moves
      // through the step instead of leaving it.
      location.replace(to);
    }
    // to instruction `n` of the step, shown as executed
    function goWhole(n, play) {
      const T = PT();
      if (!T) return;
      n = Math.max(0, Math.min(T.total - 1, Math.round(n)));
      let k = 0;
      while (k + 1 < T.n && T.first[k + 1] <= n) k++;
      const f = n - T.first[k] + (k ? 1 : 0);
      if (k === T.k) { seek(f); if (play) playBtn.onclick(); return; }
      goal = n;
      leave(T.pages[k] + '#step=' + (f + 1), play);
    }
    // a key that steps past either end of the stretch steps into the one beside it
    seekPast((i) => {
      const T = PT();
      if (!T || PROGRAM_STALE || (i < 0 ? !T.k : i <= lastFrame() || T.k + 1 >= T.n)) return false;
      goWhole(whole(i), false);
      return true;
    });
    // on into the next stretch, playing: it opens on the state this one ends with
    function playOn() { const T = PT(); if (T && T.k + 1 < T.n) leave(T.pages[T.k + 1], true); }
    // to lines of a layer: their first instruction on this page, else where they start in the step
    function toFirst(lines, first, table) {
      const here = lines.map((l) => first[l]).filter((f) => f !== undefined);
      if (here.length) { seek(Math.min.apply(null, here)); return true; }
      const T = PT();
      const far = T && T[table] ? lines.map((l) => T[table][l]).filter(Boolean).sort((a, b) => a[2] - b[2]) : [];
      if (far.length) goWhole(far[0][2], false);
      return far.length > 0;
    }
    const toLines = (lines) => toFirst(lines, FIRSTLQ, 'lq');
    // the animation ran to the last instruction of this stretch: the next one, playing
    function partEnd() {
      const T = PT();
      if (!T || T.k + 1 >= T.n || frame < lastFrame()) { ending = false; return; }
      if (raf) { setTimeout(partEnd, 60); return; }                         // the last instruction is still playing
      ending = false;
      if (phase < 1) return;                                               // paused on it
      playOn();
    }
    // THE STEP'S OWN BAR: where the animation is in the whole step, and a way to anywhere in it
    let fetched = false;
    function syncBar(at) {
      const T = PT(), el = W && W.root.querySelector('.ly-step');
      if (!T || !el) return;
      // on the way to another stretch the mark stands where the reader is going
      const n = at !== undefined ? at : leaving && goal !== null ? goal : Math.max(0, whole(frame)), count = (x) => x.toLocaleString('en-US');
      el.querySelector('.ly-step-at').style.left = (100 * n / Math.max(1, T.total - 1)).toFixed(3) + '%';
      el.querySelector('.ly-step-bar').setAttribute('aria-valuenow', String(n + 1));
      el.classList.toggle('ly-loading', leaving);
      el.querySelector('.ly-step-n').textContent = leaving ? 'loading that stretch of the step…' : 'instruction ' + count(n + 1) + ' of ' + count(T.total);
      // playing towards the end of this stretch: the next one is fetched ahead, so the hop is short
      if (!fetched && raf && T.k + 1 < T.n && frame > 0.8 * lastFrame()) {
        fetched = true;
        const l = document.createElement('link');
        l.rel = 'prefetch'; l.href = T.pages[T.k + 1];
        document.head.appendChild(l);
      }
    }
    function wireBar() {
      const T = PT(), bar = W && W.root.querySelector('.ly-step-bar');
      if (!T || !bar) return;
      bar.addEventListener('pointerdown', (ev) => {
        if (ev.button !== 0 || leaving) return;
        ev.preventDefault();
        bar.setPointerCapture(ev.pointerId);
        const r = bar.getBoundingClientRect();
        const nAt = (e) => Math.round(Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width))) * (T.total - 1));
        let n = nAt(ev);
        syncBar(n);
        const mv = (e) => { n = nAt(e); syncBar(n); };
        const up = () => { bar.removeEventListener('pointermove', mv); goWhole(n, false); syncBar(); };
        bar.addEventListener('pointermove', mv);
        bar.addEventListener('pointerup', up, {once: true});
        bar.addEventListener('pointercancel', () => { bar.removeEventListener('pointermove', mv); syncBar(); }, {once: true});
      });
      bar.addEventListener('keydown', (ev) => {
        const by = {PageUp: -0.05, PageDown: 0.05}[ev.key];
        const to = ev.key === 'Home' ? 0 : ev.key === 'End' ? T.total - 1 : by ? whole(frame) + by * T.total : null;
        if (to === null || leaving) return;
        ev.preventDefault();
        goWhole(to, false);
      });
      syncBar();
    }
    // back from another stretch by the browser's Back: this page is as it was left
    window.addEventListener('pageshow', (ev) => { if (ev.persisted && leaving) { leaving = false; goal = null; syncBar(); } });

    // WHERE THE CIRCUIT IS.  The machine programme of a page animates some blocks of the
    // evolution circuit (today: a round of error correction) and the circuit has more, so the
    // page keeps the circuit's position, block by block.  Play passes every block in turn: a
    // block the machine does not animate is shown for a moment, a block it does has its
    // animation played from the start, then the next -- to the end of one pass of the repeat.
    // That block alone is amber in the circuit, its lines in the logical circuit.  A click on a
    // block moves the circuit there; moving the animation by hand puts the circuit on the next
    // block that is animated, since that is what the stage then shows.
    let ORDER = [], POS = -1, BODY = 0, walk = null, ending = false;
    const DWELL = 1100;
    function order() {
      ORDER = []; BODY = 0; POS = -1;
      if (!S.flow || !S.machine || STEP) return;        // a whole step: the animation is the circuit's position
      for (const nd of S.flow.nodes) {
        if (nd.tag === 'repeat') { BODY = ORDER.length; for (const b of nd.body) ORDER.push(b); } else ORDER.push(nd);
      }
      if (ORDER.some((b) => b.here)) POS = 0; else ORDER = [];
    }
    const animated = () => POS >= 0 && !!ORDER[POS].here;
    const showing = () => POS >= 0 && pane.getAttribute('data-view') === 'layers';
    const atEnd = () => frame >= lastFrame() && phase >= 1;
    function nextAnimated() {
      let i = POS;
      for (let k = 0; k < ORDER.length && !ORDER[i].here; k++) i = i + 1 < ORDER.length ? i + 1 : BODY;
      return i;
    }
    // to the next block; false when that ends a pass of the repeat (the circuit is at its start again)
    function advance() {
      if (POS + 1 < ORDER.length) { POS++; return true; }
      POS = BODY;
      return false;
    }
    function halt() { if (walk) { clearTimeout(walk); walk = null; playBtn.textContent = 'Play'; } }
    function dwell() {
      stop();
      playBtn.textContent = 'Pause';
      refresh(true);
      walk = setTimeout(() => {
        walk = null;
        if (playBtn.textContent !== 'Pause' || !showing()) return;        // the reader stopped it meanwhile
        if (!advance()) { playBtn.textContent = 'Play'; refresh(true); return; }
        arrive();
      }, DWELL);
    }
    function arrive() {
      if (!animated()) { dwell(); return; }
      seek(0);
      refresh(true);
      basePlay();
    }
    // the animation ran to its last frame: the round of this block is over
    function roundEnd() {
      if (!showing() || !animated() || frame < lastFrame()) { ending = false; return; }
      if (raf) { setTimeout(roundEnd, 60); return; }                       // the last frame is still playing
      ending = false;
      if (phase < 1) return;                                               // paused on it
      if (!advance()) { refresh(true); return; }
      arrive();
    }
    function jump(line) {
      if (POS < 0) return;
      const i = ORDER.findIndex((b) => b.lines.indexOf(line) >= 0);
      if (i < 0 || i === POS) return;
      halt();
      if (!ORDER[i].here) stop();
      POS = i;
      refresh(false);
    }
    const basePlay = playBtn.onclick;
    // at the end of a stretch that is not the step's last, every button that goes forward goes on
    // into the next: the step is one run of instructions, whatever the page holds of it
    const more = () => { const T = PT(); return !!T && !raf && !PROGRAM_STALE && P.frames.length > 0 && atEnd() && T.k + 1 < T.n; };
    for (const id of ['step', 'glide', 'phase']) {
      const el = document.getElementById(id), base = el && el.onclick;
      if (base) el.onclick = function () { if (!more()) return base.apply(this, arguments); if (el.blur) el.blur(); return goWhole(whole(lastFrame()) + 1, false); };
    }
    // Reset is the start of the step
    const resetEl = document.getElementById('reset'), baseReset = resetEl && resetEl.onclick;
    if (baseReset) resetEl.onclick = function () { const T = PT(); if (!T || !T.k || PROGRAM_STALE) return baseReset.apply(this, arguments); if (resetEl.blur) resetEl.blur(); return goWhole(0, false); };
    playBtn.onclick = function () {
      if (more()) {                                 // at the end of a stretch: Play is the next one
        if (playBtn.blur) playBtn.blur();
        return playOn();
      }
      if (!showing() || PROGRAM_STALE || !P.frames.length) return basePlay();
      if (playBtn.blur) playBtn.blur();
      if (walk) { const on = playBtn.textContent === 'Pause'; halt(); if (on) return; }     // pause on a block that is not animated
      if (raf || (animated() && !atEnd())) return basePlay();                              // pause, or go on with this round
      if (animated()) advance();                                                           // its round is over: the next block
      arrive();
    };

    const wide = window.innerWidth >= 1700;
    // a machine of several units has layers of its own (`steps`), so it keeps its own columns and widths:
    // the ones chosen on another kind of page would leave it with none of its programs in view
    const KEEP = S0.steps ? 'qccd.studio.ly.net.' : 'qccd.studio.ly.';
    const kept = (k) => { try { return localStorage.getItem(KEEP + k); } catch (e) { return null; } };
    const keep = (k, v) => { try { localStorage.setItem(KEEP + k, v); } catch (e) { /* no store */ } };
    // the left edge of the panel that holds the view: every column grows or shrinks in proportion
    const paneEdge = document.createElement('div');
    paneEdge.className = 'ly-edge ly-pane-edge';
    paneEdge.setAttribute('data-hint', 'layers-width');
    paneEdge.title = 'drag to make the layers wider or narrower (double-click: as they were)';
    const opts = {
      store: KEEP,
      extra: [{id: 'gates', title: 'Gates', el: pQ}, {id: 'hw', title: 'Hardware', el: pHw}],
      // as many columns as leave the machine room to be watched; the bar above shows the rest
      cols: S0.cols ? S0.cols.slice(0, wide ? 9 : window.innerWidth >= 1400 ? 2 : 1) : wide ? ['ham', 'lq', 'qec', 'hw'] : window.innerWidth >= 1400 ? ['lq', 'qec', 'hw'] : ['lq', 'qec'],
      standing: false,
      onStep: step,
      onSelect(layer, line, x) {
        if (AT) { if (START[layer][line] !== undefined) seek(START[layer][line]); return; }
        if (layer === 'qec' && FIRST[line] !== undefined) seek(FIRST[line]);
        else if (layer === 'lq' && STEP) toLines([line]); else if (layer === 'lq') jump(line);
        // a line of the QEC program: the first instruction that performs it; a line no instruction
        // performs (a classical decision, a brace) goes where its logical instruction starts
        else if (layer === 'low' && STEP) { if (!toFirst([line], FIRSTLOW, 'low')) toLines(x.lq || []); }
        else if (layer === 'low' && x.lq && x.lq.length) jump(x.lq[0]);
      },
      // a block of the circuit was clicked: on a whole step, the animation goes to its first instruction
      onBlock(lines) {
        if (STEP) toLines(lines);
      },
      prepare(D) { index(D); },
      onCols(sum) {
        // the pane is its columns and its own margins: what the last drag measured, else 40 px
        const w = Math.min(sum + (+kept('lyx') || 40), Math.round(window.innerWidth * (kept('lyx') ? 0.8 : window.innerWidth < 1400 ? 0.5 : 0.66))) + 'px';
        for (const id of ['progcol', 'dock']) { const el = document.getElementById(id); if (el) el.style.setProperty('--ly-w', w); }
        if (PROG_VIEW === 'layers') { sizeStage(); }
      },
      // the widget draws itself again when an edited text is checked: the Studio's own listings
      // go home first, and what the page keeps of the widget is taken from the new one
      before() { W.stand(false); opts.standing = PROG_VIEW === 'layers'; },
      onMount(h) {
        W = h; S = h.data;
        index(S);
        halt();
        order();
        wireBar();
        refresh(false);
      },
    };
    if (S0.check && S0.edit) {
      // a pipeline's programs: with other texts on show than the published ones, no instruction of
      // the animation has a line in them
      const ask = checker(S0.check, S0.edit.base);
      opts.edit = {layers: S0.edit.layers, run: (req, tell) => {
        const ST = opts.state, first = ST.first.texts;
        return ask(Object.assign({was: ST.S ? ST.S.texts : first}, req), tell).then((S2) => {
          if (S0.edit.layers.every((k) => S2.texts[k] === first[k])) return Object.assign({}, S0, {texts: S2.texts});
          return Object.assign({}, S0, S2, {steps: null, now: null});
        });
      }};
    } else if (S0.check) {
      // the reader may edit the three texts; they are checked against this page's own circuit
      const files = {};
      for (const l of S0.layers) files[l.id] = l.file;
      opts.edit = {layers: ['ham', 'lq', 'qec'],
                   run: checker(S0.check, Object.assign({files, machine: S0.machine, compiled: S0.compiled, note: S0.note || '',
                                           circuit: SRC.ops.map((o) => [o.name, o.q, o.p || []]), op_ids: SRC.ops.map((o) => o.i)},
                                           S0.step ? {step: {registers: S0.step.registers}} : {}))};
    }
    mount(block, S, opts);
    // THE PANEL THAT HOLDS THE VIEW -- the column beside the animation, or the panels while they
    // show the Program pane -- is as wide as the view's columns while the view shows: the width the
    // reader dragged that panel to for a single listing is put aside, and given back when the view
    // goes.  The panel's edge is then this view's grip, in the place of the panel's own.
    const rowEl = document.getElementById('row');
    const panels = () => [document.getElementById('progcol'), document.getElementById('dock')];
    let held = null;
    function holderNow() {
      if (PROG_VIEW !== 'layers' || rowEl.getAttribute('data-layout') === 'narrow') return null;
      const [pc, dk] = panels();
      return PROG_COL ? pc : PANE === 'P' ? dk : null;
    }
    function hold() {
      const el = holderNow();
      if (held && held.el !== el) {
        if (held.w) held.el.style.setProperty('width', held.w, held.p);
        paneEdge.remove();
        rowEl.removeAttribute('data-ly-hold');
        held = null;
      }
      if (el && !held) {
        held = {el, w: el.style.getPropertyValue('width'), p: el.style.getPropertyPriority('width')};
        el.style.removeProperty('width');
        el.appendChild(paneEdge);
        rowEl.setAttribute('data-ly-hold', el.id === 'progcol' ? 'prog' : 'dock');
      }
      if (el) el.setAttribute('data-view', 'layers');
    }
    paneEdge.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || !held) return;
      ev.preventDefault();
      paneEdge.setPointerCapture(ev.pointerId);
      paneEdge.classList.add('on');
      document.body.classList.add('ly-dragx');
      const sh = W.shown(), x0 = ev.clientX;
      const els = sh.map((k) => W.colsBox.querySelector(':scope > [data-layer="' + k + '"]'));
      const px = els.map((el) => el.getBoundingClientRect().width), total = W.colsBox.getBoundingClientRect().width;
      const fs0 = held.el.getBoundingClientRect().width;
      const mv = (e) => {
        const T = Math.max(Math.min(total, 2 * W.min), Math.min(window.innerWidth * 0.85 - (fs0 - total), total - (e.clientX - x0)));
        sh.forEach((k, i) => { W.widths[k] = Math.round(px[i] * T / total); els[i].style.flex = W.widths[k] + ' 1 0px'; });
        for (const el of panels()) if (el) el.style.setProperty('--ly-w', Math.round(fs0 + T - total) + 'px');
        sizeStage();
      };
      const up = () => {
        paneEdge.removeEventListener('pointermove', mv); paneEdge.classList.remove('on'); document.body.classList.remove('ly-dragx');
        W.store.set('lyx', String(Math.round(fs0 - total))); W.store.set('colws', JSON.stringify(W.widths)); syncCursor(true);
      };
      paneEdge.addEventListener('pointermove', mv);
      paneEdge.addEventListener('pointerup', up, {once: true});
      paneEdge.addEventListener('pointercancel', up, {once: true});
    });
    paneEdge.addEventListener('dblclick', () => { W.store.set('lyx', ''); W.resetWidths(); sizeStage(); syncCursor(true); });

    // THE PAIRS ON THE MACHINE (`S.now.ties`): the two ions of every Bell pair joined by a line, from
    // the first attempt to the readout that spends it, and a shared qubit joined to its copy.
    const NS_ = 'http://www.w3.org/2000/svg';
    let tieG = null;
    function paintTies() {
      const svgEl = document.getElementById('svg'), f = P.frames[frame], now = S.now, k = f && now ? now.at[f.id] : undefined;
      const ties = k === undefined || !now.ties || PROGRAM_STALE ? [] : now.ties[k];
      if (!svgEl || (!ties.length && !tieG)) return;
      if (!tieG) { tieG = document.createElementNS(NS_, 'g'); tieG.setAttribute('id', 'lyTies'); }
      if (tieG !== svgEl.lastChild) svgEl.appendChild(tieG);
      while (tieG.childNodes.length > ties.length) tieG.lastChild.remove();
      ties.forEach((t, i) => {
        let g = tieG.childNodes[i];
        if (!g) {
          g = document.createElementNS(NS_, 'g');
          g.appendChild(document.createElementNS(NS_, 'path')); g.appendChild(document.createElementNS(NS_, 'text'));
          tieG.appendChild(g);
        }
        const at = (ion) => { const c = IONP[ion] && IONP[ion].c; return c ? [+c.getAttribute('cx'), +c.getAttribute('cy')] : null; };
        const a = at(t[0]), b = at(t[1]);
        g.setAttribute('class', 'ly-tie ly-tie-' + t[2] + (a && b ? '' : ' ly-off'));
        if (!a || !b) return;
        const px = 1 / ((svgEl.getScreenCTM() || {a: 1}).a || 1), w = Math.max(L.r_ion, 3.4 * px);   // readable at any zoom
        const d = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, up = Math.min(0.22 * d, 9 * w);
        const mx = (a[0] + b[0]) / 2 + (b[1] - a[1]) / d * up, my = (a[1] + b[1]) / 2 - Math.abs(b[0] - a[0]) / d * up;
        g.firstChild.setAttribute('d', 'M' + a + 'Q' + mx + ',' + my + ' ' + b);
        g.style.setProperty('--w', w); g.style.setProperty('--t', Math.max(1.9 * w, 12 * px));
        const x = g.lastChild;
        x.setAttribute('x', (a[0] + b[0]) / 4 + mx / 2); x.setAttribute('y', (a[1] + b[1]) / 4 + my / 2 - 0.6 * w);
        x.textContent = t[3];
      });
    }
    if (S0.now) {
      const baseDraw = draw;
      // eslint-disable-next-line no-global-assign
      draw = function () { const out = baseDraw.apply(this, arguments); paintTies(); return out; };
      const again = () => requestAnimationFrame(paintTies), box = document.getElementById('svg');
      if (box) new MutationObserver(again).observe(box, {attributes: true, attributeFilter: ['viewBox']});
    }

    // the lines of the QEC program that logical lines are lowered to; `only`: the rounds of
    // error correction that end their instructions, by that protocol
    function lowOf(lines, only) {
      const to = S.links && S.links['lq:low'], L = S.layers.find((l) => l.id === 'low'), out = [];
      if (!to || !L) return out;
      for (const l of lines) for (const m of to[l] || []) if (!only || (L.end || {})[m] === only) out.push(m);
      return out;
    }
    function refresh(follow) {
      syncBar();
      if (pane.getAttribute('data-view') !== 'layers') return;
      if (AT) {
        const held = {};
        for (const b in HELD[frame]) (held[b.split('/')[0]] = held[b.split('/')[0]] || []).push(HELD[frame][b]);
        W.setCursor(AT[frame], true, held);
        const el = block.querySelector('.ly-now'), f = P.frames[frame];
        if (el && f && S.now.at[f.id] !== undefined) {
          const ms = S.now.clock && S.now.clock[f.id];
          el.innerHTML = (ms === undefined ? [] : [['Clock', ms.toFixed(3) + ' of ' + S.now.end.toFixed(3) + ' ms']]).concat(S.now.said[S.now.at[f.id]])
            .map((x) => '<b>' + esc(x[0]) + '</b> ' + esc(x[1])).join('<i> · </i>');
        } else if (el && !frame) el.textContent = '';
        return;
      }
      if (STEP) {
        // before the step's first operation: where it starts, the lines that place the spins
        const start = S.flow && S.flow.nodes[0] && S.flow.nodes[0].tag === 'prep' ? S.flow.nodes[0].lines : [];
        W.setCursor({qec: FQ[frame] || [], low: FW[frame] || [], lq: FL[frame] && FL[frame].length ? FL[frame] : start}, follow);
        return;
      }
      const q = lineOfOps(opsOf(P.frames[frame]));
      if (POS < 0) { W.setCursor({qec: q ? [q] : [], low: q ? lowOf(S.here || [], S.compiled) : [], lq: q ? (S.here || []) : []}, follow); return; }
      // the block the circuit is at; the protocol's line, and the rounds that end the block's
      // instructions, only while the machine animates that block
      const on = animated();
      W.setCursor({qec: q && on ? [q] : [], low: lowOf(ORDER[POS].lines, on ? S.compiled : ''), lq: ORDER[POS].lines}, follow);
    }
    const baseSyncWidth = syncProgWidth;
    // eslint-disable-next-line no-global-assign
    syncProgWidth = function () {
      const marks = () => panels().map((el) => el && el.getAttribute('data-view')).join();
      const before = marks();
      baseSyncWidth();
      hold();
      return marks() !== before;
    };
    const baseView = setProgView;
    // eslint-disable-next-line no-global-assign
    setProgView = function (v) {
      if (v !== 'layers') {
        btn.className = '';
        W.stand(false);                 // the Studio's own listings go home
        if (LIVE) keep('view', 'off');  // the reader left the layers: this page opens as they left it
        return baseView(v);
      }
      // the view is this page's: what the reader chose for every other page stays theirs
      let theirs = null;
      try { theirs = localStorage.getItem('qccd.studio.progview'); } catch (e) { theirs = null; }
      baseView('hw');
      try { if (theirs === null) localStorage.removeItem('qccd.studio.progview'); else localStorage.setItem('qccd.studio.progview', theirs); } catch (e) { /* no store */ }
      keep('view', 'on');
      PROG_VIEW = 'layers';
      pane.setAttribute('data-view', 'layers');
      for (const k of ['hw', 'gates', 'both', 'noise']) { const b = document.getElementById('pv' + k); if (b) b.className = ''; }
      btn.className = 'on';
      W.stand(true);
      syncProgWidth();
      sizeStage();
      refresh(true);
      return 'layers';
    };
    btn.addEventListener('click', () => setProgView('layers'));
    window.addEventListener('resize', () => { if (PROG_VIEW === 'layers') { W.applyCols(); sizeStage(); } });
    const baseSync = syncCursor;
    // eslint-disable-next-line no-global-assign
    syncCursor = function (force) {
      const before = lastCur;
      baseSync(force);
      if (raf && !ending && frame >= lastFrame() && PT() && PT().k + 1 < PT().n) { ending = true; setTimeout(partEnd, 0); }
      if (frame !== before && showing()) {
        if (!animated()) { halt(); POS = nextAnimated(); }          // moved by hand: the stage shows an animated block
        else if (raf && frame >= lastFrame() && !ending) { ending = true; setTimeout(roundEnd, 0); }
      }
      if (force || frame !== before) refresh(force ? true : 'moved');
    };
    // a page that carries layers opens on them, unless the reader left them last time; a machine of
    // several units always does, since its programs are what the page is for
    let LIVE = false;
    setTimeout(() => {
      if (S0.steps || kept('view') !== 'off') { setProgView('layers'); syncCursor(true); }
      LIVE = true;
      // the reader came here from another stretch of the step: as they had it, and playing if Play ran on
      let go = null;
      try { go = JSON.parse(sessionStorage.getItem(GO) || 'null'); sessionStorage.removeItem(GO); } catch (e) { go = null; }
      if (go && PT() && !PROGRAM_STALE && !raf) {
        const pick = (sel, v) => { if (sel && [].some.call(sel.options || [], (o) => o.value === v) && sel.value !== v) { sel.value = v; return true; } return false; };
        pick(speedSel, go.speed);
        if (pick(MODE, go.mode)) draw();
        if (go.play) playBtn.onclick();
      }
    }, 0);
    window.LAYERS = {get widget() { return W; }, get FIRST() { return FIRST; }, get FIRSTLQ() { return FIRSTLQ; }, get FIRSTLOW() { return FIRSTLOW; }, get data() { return S; }, seek, lineOfOps, opsOf, get part() { return PT(); },
                     whole, goWhole,
                     get order() { return ORDER; }, get pos() { return POS; }};
  }

  window.QCCDLayers = {mount, checker};
  try {
    if (typeof D !== 'undefined' && D && D.layers && document.getElementById('paneP')) studio(D.layers);
  } catch (e) { if (window.console) console.error('layers', e); }
})();
