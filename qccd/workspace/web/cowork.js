// qccd/workspace/web/cowork.js -- the LIVE layer of a Studio page served by a workspace.
//
// Injected by `qccd/workspace/service.py` AFTER `render_html` wrote the stock page, so the
// studio's own sources (render.py, editor.js, engine.js) are untouched and their
// self-containment scan still holds for every static page.  Everything here talks to
// the one workspace service on this page's own origin.
//
// What it does, and the rule it keeps for each:
//  * SYNC.  The page's record lists (EDITOR.geom/seed/post/edits/program) are diffed against
//    the last revision the service confirmed; a difference becomes ONE change set
//    (`studio_sync`) with `expected_revision`.  The service validates it with the Python
//    toolchain -- the same applier an agent's edit goes through -- and either commits it or
//    refuses it (protected entity, invalid design, conflict); a refusal puts the page back
//    to the service's revision and says why.  Nothing is last-writer-wins.
//  * LIVE.  Server-sent events carry every commit; a remote commit that only appends
//    records is applied as one EDITOR.transaction (the view holds), anything else is a
//    full EDITOR.restore of the head.  Missed events (a `gap`) mean a fresh snapshot.
//  * PROMPTS.  A prompt is anchored at Send: the selection, a picked object, a lasso, a
//    point, a program row, a metric, a frame, sketches in DIAGRAM coordinates with the
//    viewport they were drawn in, a manual demonstration.  The service freezes that into
//    an immutable context snapshot and queues the delivery to the connected agent.
//  * TRUTH.  "committed", "rendered", "presented", "queued", "accepted", "uncertain" are
//    different words on this page because they are different facts.
//
//  * CHAT.  By default the dock is one conversation with the agent (buildChat); the tabs
//    with sessions, threads, activity and results are the debug view.
//  * PAGES.  The agent may operate the page it is talking about, through a fixed set of
//    actions (pageact.js: read, scroll, highlight, click, fill, press, navigate, step,
//    open_lesson), never by running script.  In Studio they run here; on a website page
//    (mode `page`: this chat is a frame from the workspace inside the mirrored page, see
//    mirror.py) the frame passes them to the page by postMessage, and whatever the page
//    answers is data, not authority.
//
// All text that came from anyone (labels, prompts, agent replies) is set with
// textContent, never innerHTML.

(function () {
'use strict';
var CFG = JSON.parse(document.getElementById('qccd-live-config').textContent);
if ((CFG.mode === 'run' || CFG.mode === 'compare') && window.self !== window.top) return;   // a frame of the side-by-side view
var ED = globalThis.EDITOR || null;
var PAGE = CFG.mode === 'page';
var S = {
  csrf: null, view: null, branch: 'main', rev: null, synced: null, inflight: false,
  restoring: false, needRefresh: false, mine: Object.create(null), cursor: 0, es: null,
  connected: false, sessions: [], prompts: [], promptById: Object.create(null), target: null,
  follow: true, tab: 'agent', tool: null, anchors: [], sketches: [], demo: null, draftId: null,
  draftTimer: null, mode: localGet('qccd.live.mode') || 'propose', steer: false,
  protected: Object.create(null), lastTouched: [], highlight: [], agentMsgs: [], history: [],
  jobs: [], subs: [], board: null, lastViewPatch: 0, viewDirty: true, openPrompt: null,
  paired: false, lastError: null, compile: null,
  // the native gate set the panel's compiles lower to (qccd/ir/gate_sets.py); ms, the default, is sent as no parameter
  gateSet: localGet('qccd.compile.gate_set') === 'rzz' ? 'rzz' : 'ms',
  // the chat view (default) vs the debug view (tabs)
  debug: localGet('qccd.live.debug') === '1' || /[?&]debug(=1)?(&|$)/.test(location.search.slice(1)),
  conv: [], working: [], pending: null, codex: null, claude: null, cursorAgent: null, connecting: false, branches: [], convTimer: null,
  lastSel: '', selOff: false, convScrolled: false,
  // conversations: the list is open (`chats`), a new chat not yet started (`newChat`), which
  // conversation's draft the box holds (`convFor`), the unsent message saved as you type, and the
  // person's settings (`agent_files`: may the agent write files in this folder)
  chats: false, chatList: [], newChat: false, convFor: null, adopted: false, sending: false, switching: 0,
  chatDraft: { key: null, id: null, timer: null }, settings: { agent_files: 'read' },
  // the page this chat is about (a website page, or Studio itself)
  page: PAGE ? { url: CFG.page || '/web/', site: CFG.site } : null, pageDoing: null
};
var NS = 'http://www.w3.org/2000/svg';

function localGet(k) { try { return globalThis.localStorage && localStorage.getItem(k); } catch (e) { return null; } }
function localSet(k, v) { try { if (globalThis.localStorage) localStorage.setItem(k, v); } catch (e) { /* none */ } }
function sessGet(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } }
function sessSet(k, v) { try { sessionStorage.setItem(k, v); } catch (e) { /* none */ } }

// ------------------------------------------------------------------ DOM (text-safe)
function h(tag, attrs, kids) {
  var el = document.createElement(tag);
  attrs = attrs || {};
  for (var k in attrs) {
    if (!Object.prototype.hasOwnProperty.call(attrs, k)) continue;
    var v = attrs[k];
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') el.textContent = String(v);
    else if (k === 'on') { for (var ev in v) el.addEventListener(ev, v[ev]); }
    else if (k === 'cls') el.className = v;
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  (kids || []).forEach(function (c) {
    if (c === null || c === undefined || c === false) return;
    el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
  });
  return el;
}
function J(x) { return JSON.stringify(x); }
function rid(p) { return p + '-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36); }
function strip(rec) {
  var o = {};
  for (var k in rec) if (k !== 'meta' && k !== '_report') o[k] = rec[k];
  return o;
}
function N(rec) { return J(strip(rec)); }

// ------------------------------------------------------------------ transport
function api(method, path, body) {
  var headers = { 'Content-Type': 'application/json' };
  if (S.csrf) headers['X-QCCD-CSRF'] = S.csrf;
  if (S.view) headers['X-QCCD-View'] = S.view;
  return fetch(path, { method: method, headers: headers, credentials: 'same-origin',
                       body: body === undefined ? undefined : J(body) })
    .then(function (r) {
      return r.text().then(function (t) {
        var d = null;
        try { d = t ? JSON.parse(t) : null; } catch (e) { d = { error: { code: 'bad_json', message: t.slice(0, 200) } }; }
        return { ok: r.ok, status: r.status, data: d, error: (d && d.error) || null };
      });
    }, function (e) { return { ok: false, status: 0, data: null, error: { code: 'network', message: String(e) } }; });
}

// ------------------------------------------------------------------ notices
function notice(msg, kind, action) {
  var box = document.getElementById('qcl-notice');
  if (!box) { box = h('div', { id: 'qcl-notice' }); document.body.appendChild(box); }
  var t = h('div', { cls: 'qcl-toast' + (kind === 'bad' ? ' bad' : '') }, [h('span', { text: msg })]);
  if (action) t.appendChild(h('button', { cls: 'qcl-btn', text: action.label, on: { click: function () { action.run(); t.remove(); } } }));
  t.appendChild(h('button', { cls: 'qcl-btn', text: '×', on: { click: function () { t.remove(); } } }));
  box.appendChild(t);
  while (box.children.length > 4) box.removeChild(box.firstChild);
  setTimeout(function () { if (t.parentNode) t.remove(); }, action ? 20000 : 7000);
}

// ------------------------------------------------------------------ local state + diff
function localState() {
  return {
    geom: ED.geom(), seed: ED.seed(), post: ED.post(),
    edits: ED.edits().map(function (r) { var o = strip(r); if (r.meta) o.meta = r.meta; return o; }),
    program: ED.program().map(function (r) { return { method: r.method, args: r.args || [], kwargs: r.kwargs || {} }; })
  };
}
function docState(doc) {
  return { geom: doc.geom || [], seed: doc.seed || null, post: doc.post || [], edits: doc.edits || [],
           program: ((doc.program || {}).calls) || [] };
}
function diffOps(cur, base) {
  if (!base) return null;
  var op = { type: 'studio_sync' }, i;
  var baseChanged = J(cur.geom) !== J(base.geom) || J(cur.seed) !== J(base.seed) || J(cur.post) !== J(base.post);
  if (baseChanged) {
    op.base = { geom: cur.geom, seed: cur.seed, post: cur.post };
    op.append = cur.edits.map(strip);
  } else {
    i = 0;
    while (i < cur.edits.length && i < base.edits.length && N(cur.edits[i]) === N(base.edits[i])) i++;
    if (i < base.edits.length) op.remove = base.edits.slice(i).map(strip);
    if (i < cur.edits.length) op.append = cur.edits.slice(i).map(function (r) {
      var o = strip(r); if (r.meta) o.meta = { group: r.meta.group, label: r.meta.label, src: r.meta.src }; return o; });
  }
  if (J(cur.program) !== J(base.program)) op.program = cur.program;
  return (op.base || op.remove || op.append || op.program) ? op : null;
}
function summarize(op) {
  var bits = [];
  if (op.base) bits.push('new machine');
  if (op.remove) bits.push('took back ' + op.remove.length + ' edit' + (op.remove.length > 1 ? 's' : ''));
  if (op.append) bits.push(op.append.length + ' edit' + (op.append.length > 1 ? 's' : '') + ' in Studio');
  if (op.program) bits.push('program');
  return bits.join(', ');
}

// ------------------------------------------------------------------ sync (page -> service)
function sync() {
  if (CFG.mode !== 'design' || !S.paired || S.inflight || S.restoring || S.synced === null) return;
  if (S.agentHold) return;                 // an agent's verb is drawing: its records are the agent's (syncAs)
  if (ED.dragging && ED.dragging()) return;
  var cur = localState();
  var op = diffOps(cur, S.synced);
  if (!op) { if (S.needRefresh) refreshHead(); return; }
  S.inflight = true;
  var req = rid('ui');
  S.mine[req] = true;
  api('POST', '/api/change-sets', { branch: S.branch, expected_revision: S.rev, request_id: req, mode: 'apply',
                                    rebase: 'if_disjoint', summary: summarize(op), operations: [op] })
    .then(function (r) {
      S.inflight = false;
      if (r.ok && (r.data.status === 'committed' || r.data.status === 'noop')) {
        S.synced = cur;
        S.rev = r.data.revision;
        S.viewDirty = true;
        if (r.data.rebased_onto !== null && r.data.rebased_onto !== undefined) S.needRefresh = true;
        if (S.needRefresh) refreshHead();
        renderStatus();
        return;
      }
      var e = r.error || {};
      var why = e.code === 'protected'
        ? 'Not applied: ' + ((e.detail && e.detail.violations || []).map(function (v) { return v.key; }).join(', ')) +
          ' is protected. Unprotect it first.'
        : e.code === 'conflict' ? 'Your edit conflicted with a newer change (' + e.message + '). Studio shows the current design.'
        : 'Not applied: ' + (e.message || e.code || 'the service refused the edit');
      notice(why, 'bad');
      refreshHead(true);
    });
}

// the person's own edits first, so they stay the person's: resolves once nothing is left to sync
function flushSync() {
  return new Promise(function (resolve) {
    var t0 = Date.now();
    (function tick() {
      if (!S.inflight && (S.synced === null || !diffOps(localState(), S.synced) || Date.now() - t0 > 6000)) { resolve(); return; }
      if (!S.inflight) sync();
      setTimeout(tick, 80);
    })();
  });
}
// what an agent's page action drew, committed as THAT agent's change set (service.change_set checks
// that the action is running on this page and records the agent, with the agent's protection limits)
function syncAs(actionId, label) {
  var cur = localState(), op = diffOps(cur, S.synced);
  if (!op) return Promise.resolve({ ok: true, data: { status: 'noop' } });
  S.inflight = true;
  return api('POST', '/api/change-sets', { branch: S.branch, expected_revision: S.rev, request_id: rid('agent'), mode: 'apply',
                                           rebase: 'if_disjoint', summary: label, operations: [op],
                                           by_page_action: actionId })
    .then(function (r) {
      S.inflight = false;
      if (r.ok && (r.data.status === 'committed' || r.data.status === 'noop')) {
        S.synced = cur; S.rev = r.data.revision; S.viewDirty = true; renderStatus();
        return r;
      }
      refreshHead(true);                    // refused: the canvas goes back to the design as it is
      return r;
    });
}

// ------------------------------------------------------------------ service -> page
function loadHead() {
  return api('GET', '/api/design?branch=' + encodeURIComponent(S.branch)).then(function (r) {
    if (!r.ok) { S.lastError = r.error; renderStatus(); return false; }
    applyHead(r.data, true);
    return true;
  });
}
function applyHead(doc, full) {
  var ws = doc.qccd_workspace || {};
  var copy = {};
  for (var k in doc) if (k !== 'qccd_workspace') copy[k] = doc[k];
  var head = docState(copy);
  S.protected = Object.create(null);
  var prot = ((ws.constraints || {}).protected) || {};
  for (var key in prot) S.protected[key] = prot[key];
  S.restoring = true;
  var done = false;
  var local = localState();
  // THE CHEAP PATH: the head only appended records to what this page already holds.
  if (!full && S.synced && J(head.geom) === J(local.geom) && J(head.seed) === J(local.seed) &&
      J(head.post) === J(local.post) && head.edits.length >= local.edits.length) {
    var prefix = true;
    for (var i = 0; i < local.edits.length; i++) if (N(head.edits[i]) !== N(local.edits[i])) { prefix = false; break; }
    if (prefix) {
      var extra = head.edits.slice(local.edits.length).map(strip);
      var ok = true;
      if (extra.length) {
        var t = ED.transaction(extra, 'agent change r' + ws.revision);
        ok = !!(t && t.ok);
      }
      if (ok && J(head.program) !== J(local.program)) ED.setProgram(head.program);
      done = ok;
    }
  }
  if (!done) {
    var res = ED.restore(copy);
    if (!res.ok) notice('Studio could not draw revision ' + ws.revision + ': ' +
                        ((res.problems || [])[0] || {}).message, 'bad');
  }
  S.synced = docState(copy);
  S.rev = ws.revision;
  S.restoring = false;
  S.viewDirty = true;
  paintOverlay();
  renderStatus();
}
function refreshHead(full) {
  // always a promise: an agent's commit that lands while the page's own edit is being saved used to
  // throw on `.then` here and skip the history and the agent's highlight (a live run, 2026-09-24)
  if (S.inflight) { S.needRefresh = true; return Promise.resolve(); }
  S.needRefresh = false;
  return api('GET', '/api/design?branch=' + encodeURIComponent(S.branch)).then(function (r) {
    if (r.ok) applyHead(r.data, !!full);
  });
}

// ------------------------------------------------------------------ events
function openEvents() {
  if (S.es) { try { S.es.close(); } catch (e) { /* ignore */ } }
  var es = new EventSource('/api/events?cursor=' + S.cursor + '&view=' + encodeURIComponent(S.view || ''));
  S.es = es;
  es.onopen = function () { S.connected = true; S.esRetry = 0; renderStatus(); };
  es.onerror = function () {
    S.connected = false; renderStatus();
    // the browser retries a dropped stream itself, but gives up for good on an HTTP error
    // (a service restarting answers 503/401 for a moment): reopen with a backoff
    if (es.readyState === 2 && S.es === es) {
      S.esRetry = Math.min((S.esRetry || 0) + 1, 6);
      setTimeout(function () { if (S.es === es) openEvents(); }, 500 * Math.pow(2, S.esRetry));
    }
  };
  function on(type, fn) { es.addEventListener(type, function (m) {
    var e = null; try { e = JSON.parse(m.data); } catch (x) { return; }
    if (m.lastEventId) S.cursor = +m.lastEventId;
    try { fn(e); } catch (x) { console.error('qccd live', type, x); }
  }); }
  on('hello', function () { S.connected = true; renderStatus(); });
  on('gap', function () { notice('Studio missed some updates; reloading the current design.'); refreshHead(true); refreshAll(); });
  on('design.committed', function (e) {
    if (e.branch !== S.branch) return;
    var p = e.payload || {};
    if (S.mine[p.request_id]) { delete S.mine[p.request_id]; return; }
    S.lastTouched = (p.touched || []).filter(function (k) { return k.indexOf('node:') === 0 || k.indexOf('segment:') === 0; });
    var who = (p.actor || {}).kind === 'agent' ? 'The agent' : ((p.actor || {}).id === 'cli' ? 'The terminal' : 'Another tab');
    if (S.rev !== null && e.revision !== S.rev + 1) S.needRefresh = true;
    refreshHead().then(function () {
      if (S.follow) { reveal(S.lastTouched); flash(S.lastTouched); }
      // the agent's work, all of it, in view (pageact.js keepInView): a design it grew past the edge,
      // the decoder its programme sends to
      if (S.follow && (p.actor || {}).kind === 'agent' && window.QCCD_PAGE && window.QCCD_PAGE.keepInViewSoon)
        window.QCCD_PAGE.keepInViewSoon();
      if ((p.actor || {}).kind === 'agent') showAgentWork(S.lastTouched, shortName((p.actor || {}).label || (p.actor || {}).id),
                                                          'r' + e.revision + ' ' + (p.summary || p.diff_summary || 'changed the design'));
      else if (S.debug) notice(who + ' committed r' + e.revision + ': ' + (p.summary || p.diff_summary || ''), null,
                  { label: 'Show', run: function () { flash(S.lastTouched); } });
    });
    loadHistory();
    if (B.open) { if (B.commitTimer) clearTimeout(B.commitTimer); B.commitTimer = setTimeout(loadBoard, 600); }
  });
  ['prompt.sent', 'comment.posted', 'reply.posted', 'work.updated', 'delivery.updated', 'prompt.linked'].forEach(function (t) {
    on(t, function (e) {
      var p = e.payload || {};
      if (!S.debug) loadConvSoon();
      if (t === 'reply.posted' && (p.author || {}).kind === 'agent' && S.debug) {
        notice('Agent replied on ' + p.prompt_id + ': ' + String(p.text || '').slice(0, 120), null,
               { label: 'Open', run: function () { openThread(p.prompt_id); } });
      }
      loadPrompts();
    });
  });
  ['session.updated', 'session.stopped', 'session.deleted', 'view.updated', 'agent.turn'].forEach(function (t) {
    on(t, function () { loadSessions(); });
  });
  on('settings.updated', function () { loadSettings(); });
  on('agent.message', function (e) {
    S.agentMsgs.push({ at: e.ts, text: (e.payload || {}).text, session: (e.payload || {}).session_id });
    if (S.agentMsgs.length > 30) S.agentMsgs.shift();
    if (S.tab === 'activity') renderBody();
  });
  on('agent.approval_requested', function (e) {
    notice('The agent asked for an approval in its own terminal (' + ((e.payload || {}).method || '') + ').');
  });
  ['job.updated', 'submission.updated', 'snapshot.created'].forEach(function (t) { on(t, function (e) {
    var p = e.payload || {};
    if (!S.debug) loadConvSoon();
    if (t === 'job.updated' && p.kind === 'compile' && p.status === 'succeeded') S.compile = p.job_id;
    if (t === 'job.updated' && p.job_id && (!p.kind || p.kind === 'run')) trackRun(p);   // only a run has a program page
    loadResults();
  }); });
  on('branch.created', function () { if (S.debug) renderBody(); else loadBranches(); });
  // the official leaderboard: a request moved on, or this computer signed in or out
  ['publication.updated', 'account.updated'].forEach(function (t) { on(t, function (e) {
    var p = e.payload || {};
    if (!S.debug) loadConvSoon();
    if (B.open) loadBoard();
    // an agent's request that passed its test waits for the person: say so wherever they are looking
    if (t === 'publication.updated' && p.state === 'awaiting_person' && p.publication_id && !PAGE) {
      api('GET', '/api/publications/' + encodeURIComponent(p.publication_id)).then(function (r) {
        if (!r.ok || r.data.state !== 'awaiting_person') return;
        notice((r.data.requested_by === 'agent' ? 'The agent asks to submit ' : 'Ready to submit ') + r.data.design + ' to ' +
               r.data.board + (r.data.credit ? ' as ' + r.data.credit : '') + '.', null,
               { label: 'Review', run: function () { openBoard(r.data.board_id); } });
      });
    }
  }); });
  on('present', function (e) { present(e.payload || {}, e.branch); });
  on('page.action', function (e) { pageAction(e.payload || {}); });
}

// ------------------------------------------------------------------ overlay (pins, flashes, sketches)
function overlay() {
  var svg = document.getElementById('svg');
  if (!svg) return null;
  var g = document.getElementById('qcl-ov');
  if (!g || g.parentNode !== svg) {
    g = document.createElementNS(NS, 'g');
    g.setAttribute('id', 'qcl-ov');
    g.setAttribute('pointer-events', 'none');
    svg.appendChild(g);
  }
  return g;
}
function L() { return ED && ED.layout ? ED.layout() : null; }
function toUser(x, y) { var l = L(); return { x: l.ox + x * l.sx, y: l.oy + y * l.sy }; }
function toLattice(ux, uy) { var l = L(); return { x: (ux - l.ox) / l.sx, y: (uy - l.oy) / l.sy }; }
function nodePos(id) {
  var st = ED.state();
  var n = st && st.device && st.device.nodes && st.device.nodes[id];
  if (!n) return null;
  return { x: +QCCD.unbox(n.pos[0]), y: +QCCD.unbox(n.pos[1]) };
}
function keyPos(key) {
  var i = key.indexOf(':'), kind = key.slice(0, i), id = key.slice(i + 1);
  if (kind === 'node') return nodePos(id);
  if (kind === 'segment') {
    var st = ED.state(), s = st && st.device && st.device.segments && st.device.segments[id];
    if (!s) return null;
    var a = nodePos(s.a), b = nodePos(s.b);
    return a && b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : null;
  }
  return null;
}
function el(tag, attrs) {
  var e = document.createElementNS(NS, tag);
  for (var k in attrs) e.setAttribute(k, attrs[k]);
  return e;
}
function paintOverlay() {
  var g = overlay();
  if (!g) return;
  while (g.firstChild) g.removeChild(g.firstChild);
  var l = L();
  if (!l) return;
  var r = Math.max(4, (l.g || 20) * 0.35);
  // protected entities: a lock ring
  Object.keys(S.protected).forEach(function (k) {
    var p = keyPos(k); if (!p) return;
    var u = toUser(p.x, p.y);
    g.appendChild(el('circle', { cx: u.x, cy: u.y, r: r * 1.35, fill: 'none', stroke: '#7c5bfa',
                                 'stroke-width': Math.max(1.5, r * 0.18), 'stroke-dasharray': r * 0.5 + ' ' + r * 0.3 }));
  });
  // highlights (agent presentation / flashes)
  S.highlight.forEach(function (k) {
    var p = keyPos(k); if (!p) return;
    var u = toUser(p.x, p.y);
    g.appendChild(el('circle', { cx: u.x, cy: u.y, r: r * 1.8, fill: 'rgba(246,195,74,.25)', stroke: '#e8890c',
                                 'stroke-width': Math.max(1.5, r * 0.2) }));
  });
  // prompt pins
  S.prompts.forEach(function (p, idx) {
    if (!p.anchors || !p.anchors.length || p.work === 'resolved' || p.work === 'cancelled') return;
    var pos = anchorCentroid(p.anchors);
    if (!pos) return;
    var u = toUser(pos.x, pos.y);
    var col = p.work === 'ready_for_review' ? '#12a150' : p.work === 'working' ? '#e8890c' : '#1e2761';
    g.appendChild(el('path', { d: 'M' + u.x + ',' + u.y + ' l' + (-r) + ',' + (-2.2 * r) + ' a' + r + ',' + r + ' 0 1 1 ' + 2 * r + ',0 z',
                               fill: col, stroke: '#fff', 'stroke-width': Math.max(1, r * 0.15) }));
  });
  // sketches of the composer (not yet sent)
  S.sketches.forEach(function (s) { drawSketch(g, s, '#c2308a'); });
  S.anchors.forEach(function (a) {
    if (a.kind === 'region' && a.lasso) drawSketch(g, { kind: 'lasso', points: a.lasso }, '#2a78d6');
    if (a.kind === 'point' && a.pos) {
      var u2 = toUser(a.pos[0], a.pos[1]);
      g.appendChild(el('circle', { cx: u2.x, cy: u2.y, r: r * 0.6, fill: '#2a78d6' }));
    }
  });
}
function drawSketch(g, s, color) {
  if (!s.points || s.points.length < 1) return;
  var d = s.points.map(function (p, i) { var u = toUser(p[0], p[1]); return (i ? 'L' : 'M') + u.x + ',' + u.y; }).join(' ');
  if (s.kind === 'lasso') d += ' Z';
  var l = L(), w = Math.max(1.5, (l.g || 20) * 0.08);
  g.appendChild(el('path', { d: d, fill: s.kind === 'lasso' ? 'rgba(42,120,214,.08)' : 'none', stroke: color,
                             'stroke-width': w, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
  if (s.kind === 'arrow' && s.points.length >= 2) {
    var a = s.points[s.points.length - 2], b = s.points[s.points.length - 1];
    var ua = toUser(a[0], a[1]), ub = toUser(b[0], b[1]);
    var ang = Math.atan2(ub.y - ua.y, ub.x - ua.x), k = w * 5;
    g.appendChild(el('path', { d: 'M' + ub.x + ',' + ub.y + ' L' + (ub.x - k * Math.cos(ang - 0.45)) + ',' + (ub.y - k * Math.sin(ang - 0.45)) +
                               ' M' + ub.x + ',' + ub.y + ' L' + (ub.x - k * Math.cos(ang + 0.45)) + ',' + (ub.y - k * Math.sin(ang + 0.45)),
                               stroke: color, 'stroke-width': w, fill: 'none', 'stroke-linecap': 'round' }));
  }
}
function anchorCentroid(anchors) {
  var pts = [];
  anchors.forEach(function (a) {
    (a.keys || (a.key ? [a.key] : [])).concat(a.entities_inside || []).forEach(function (k) { var p = keyPos(k); if (p) pts.push(p); });
    if (a.pos) pts.push({ x: a.pos[0], y: a.pos[1] });
  });
  if (!pts.length) return null;
  var x = 0, y = 0;
  pts.forEach(function (p) { x += p.x; y += p.y; });
  return { x: x / pts.length, y: y / pts.length };
}
function flash(keys) {
  S.highlight = (keys || []).slice(0, 200);
  paintOverlay();
  setTimeout(function () { S.highlight = []; paintOverlay(); }, 4000);
}
// FOLLOW: widen the view just enough to show `keys`, keeping what is already on screen.
// The page's own `VB` / `applyVB` (render.py) are top-level bindings of the stock page;
// if a future page does not have them, following degrades to a flash, never an error.
function reveal(keys) {
  if (typeof VB === 'undefined' || typeof applyVB !== 'function') return false;
  var xs = [], ys = [];
  (keys || []).forEach(function (k) { var p = keyPos(k); if (p) { var u = toUser(p.x, p.y); xs.push(u.x); ys.push(u.y); } });
  if (!xs.length) return false;
  var l = L(), pad = Math.max(10, (l && l.g || 20) * 1.5);
  var x0 = Math.min.apply(null, xs) - pad, x1 = Math.max.apply(null, xs) + pad;
  var y0 = Math.min.apply(null, ys) - pad, y1 = Math.max.apply(null, ys) + pad;
  if (x0 >= VB.x && x1 <= VB.x + VB.w && y0 >= VB.y && y1 <= VB.y + VB.h) return false;
  var nx0 = Math.min(VB.x, x0), ny0 = Math.min(VB.y, y0);
  var nx1 = Math.max(VB.x + VB.w, x1), ny1 = Math.max(VB.y + VB.h, y1);
  var w = nx1 - nx0, hgt = ny1 - ny0, aspect = VB.w / Math.max(1e-9, VB.h);
  if (w / hgt > aspect) { var nh = w / aspect; ny0 -= (nh - hgt) / 2; hgt = nh; }
  else { var nw = hgt * aspect; nx0 -= (nw - w) / 2; w = nw; }
  VB.x = nx0; VB.y = ny0; VB.w = w; VB.h = hgt;
  applyVB();
  paintOverlay();
  return true;
}

// ------------------------------------------------------------------ capture (pick / lasso / point / sketch)
function selectionKeys() {
  if (!ED || !ED.selection) return [];
  return (ED.selection() || []).map(function (s) {
    return (s.kind === 'site' || s.kind === 'junction' || s.kind === 'node' ? 'node:' : s.kind + ':') + s.id;
  });
}
function setTool(tool) {
  S.tool = (S.tool === tool) ? null : tool;
  var cap = document.getElementById('qcl-capture');
  if (cap) cap.remove();
  if (S.tool && (S.tool === 'lasso' || S.tool === 'point' || S.tool === 'arrow' || S.tool === 'stroke' || S.tool === 'pick')) {
    var host = document.getElementById('canvas');
    if (host) {
      cap = h('div', { id: 'qcl-capture', title: 'Esc to cancel' });
      host.appendChild(cap);
      var pts = null;
      cap.addEventListener('pointerdown', function (e) {
        e.preventDefault(); e.stopPropagation();
        var m = ED.toModel(e.clientX, e.clientY), lp = toLattice(m.x, m.y);
        if (S.tool === 'point') { addPoint(lp, m); setTool(null); return; }
        if (S.tool === 'pick') { pickAt(m, lp); setTool(null); return; }
        pts = [[lp.x, lp.y]];
        cap.setPointerCapture(e.pointerId);
      });
      cap.addEventListener('pointermove', function (e) {
        if (!pts) return;
        var m = ED.toModel(e.clientX, e.clientY), lp = toLattice(m.x, m.y);
        var last = pts[pts.length - 1];
        if (Math.abs(last[0] - lp.x) + Math.abs(last[1] - lp.y) > 0.02) pts.push([lp.x, lp.y]);
        S.preview = { kind: S.tool === 'lasso' ? 'lasso' : S.tool, points: pts };
        paintOverlay(); var g = overlay(); if (g) drawSketch(g, S.preview, '#e8890c');
      });
      cap.addEventListener('pointerup', function () {
        if (!pts) return;
        var done = pts; pts = null; S.preview = null;
        if (S.tool === 'lasso') addLasso(done);
        else if (done.length >= 2) addSketch(S.tool, done);
        setTool(null);
      });
    }
  }
  renderBody();
}
function addPoint(lp, m) {
  var near = [];
  var hit = ED.hit(m.x, m.y, true);
  if (hit && hit.id) near.push(hitKey(hit));
  addAnchor({ kind: 'point', pos: [round(lp.x), round(lp.y)], near: near, viewport: viewport() });
}
function pickAt(m, lp) {
  var hit = ED.hit(m.x, m.y, true);
  if (hit && hit.id) addAnchor({ kind: 'entity', key: hitKey(hit) });
  else addAnchor({ kind: 'point', pos: [round(lp.x), round(lp.y)], near: [], viewport: viewport() });
}
function hitKey(hit) {
  return (hit.kind === 'site' || hit.kind === 'junction' ? 'node:' : hit.kind + ':') + hit.id;
}
function addLasso(poly) {
  var st = ED.state(), inside = [], nodes = (st && st.device && st.device.nodes) || {}, segs = (st && st.device && st.device.segments) || {};
  var inNode = Object.create(null);
  for (var id in nodes) {
    var p = nodePos(id);
    if (p && pip(p, poly)) { inside.push('node:' + id); inNode[id] = true; }
  }
  for (var sid in segs) if (inNode[segs[sid].a] && inNode[segs[sid].b]) inside.push('segment:' + sid);
  var xs = poly.map(function (q) { return q[0]; }), ys = poly.map(function (q) { return q[1]; });
  addAnchor({ kind: 'region', lasso: poly.map(function (q) { return [round(q[0]), round(q[1])]; }),
              bbox: [round(Math.min.apply(null, xs)), round(Math.min.apply(null, ys)),
                     round(Math.max.apply(null, xs)), round(Math.max.apply(null, ys))],
              entities_inside: inside, viewport: viewport() });
}
function pip(p, poly) {
  var c = false;
  for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    var xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
    if (((yi > p.y) !== (yj > p.y)) && (p.x < (xj - xi) * (p.y - yi) / ((yj - yi) || 1e-12) + xi)) c = !c;
  }
  return c;
}
function addSketch(kind, pts) {
  S.sketches.push({ kind: kind, points: pts.map(function (q) { return [round(q[0]), round(q[1])]; }), viewport: viewport() });
  paintOverlay(); saveDraftSoon(); renderBody();
}
function addAnchor(a) {
  S.anchors.push(a);
  paintOverlay(); saveDraftSoon(); renderBody();
}
function round(x) { return Math.round(x * 1000) / 1000; }
function viewport() {
  var vb = (window.VIEW && window.VIEW.vb) ? window.VIEW.vb() : null;
  var l = L();
  return { vb: vb, layout: l ? { ox: l.ox, oy: l.oy, sx: l.sx, sy: l.sy } : null,
           units: 'diagram: lattice units; vb: stage user units' };
}
// program/listing rows and panel fields: semantic identifiers, not pixels
document.addEventListener('click', function (e) {
  if (S.tool !== 'pick') return;
  var t = e.target;
  if (t && t.closest && (t.closest('#qcl-dock') || t.closest('#qcl-capture'))) return;
  for (var n = t, depth = 0; n && depth < 10; n = n.parentNode, depth++) {
    if (n._ref) {
      var r = n._ref;
      if (r.kind === 'instr') addAnchor({ kind: 'instruction', instr_id: r.id, frame: r.i, run: CFG.snapshot_id || null });
      else addAnchor({ kind: 'entity', key: (r.kind === 'site' || r.kind === 'junction' ? 'node' : r.kind) + ':' + r.id });
      e.preventDefault(); e.stopPropagation(); setTool(null); return;
    }
    if (n.getAttribute && n.getAttribute('data-id') && n.getAttribute('data-k')) {
      var k = n.getAttribute('data-k');
      addAnchor({ kind: 'entity', key: (k === 'site' || k === 'junction' ? 'node' : k) + ':' + n.getAttribute('data-id') });
      e.preventDefault(); e.stopPropagation(); setTool(null); return;
    }
    if (n.getAttribute && n.getAttribute('data-hint')) {
      var pane = n.closest ? n.closest('section,aside,[id^="pane"]') : null;
      var hint = n.getAttribute('data-hint');
      addAnchor(hint.indexOf('rule:') === 0 ? { kind: 'diagnostic', rule: hint.slice(5) }
                : { kind: 'field', panel: pane && pane.id || 'page', field: hint, value: (n.textContent || '').trim().slice(0, 120) });
      e.preventDefault(); e.stopPropagation(); setTool(null); return;
    }
  }
  var sec = t && t.closest ? t.closest('section,aside,[id]') : null;
  addAnchor({ kind: 'panel', panel: (sec && sec.id) || 'page', text: ((t && t.textContent) || '').trim().slice(0, 120) });
  e.preventDefault(); e.stopPropagation(); setTool(null);
}, true);
document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && S.tool) { setTool(null); } }, true);

// ------------------------------------------------------------------ prompts
function body() {
  return { text: (document.getElementById('qcl-text') || {}).value || S.textCache || '',
           intent: S.mode === 'ask' ? 'question' : (S.mode === 'apply' ? 'apply_change' : 'propose_change'),
           mode: S.mode, anchors: S.anchors.slice(), sketches: S.sketches.slice(),
           demonstration: S.demo && S.demo.after !== undefined ?
             { before_revision: S.demo.before, after_revision: S.demo.after, targets: S.demo.targets } : undefined,
           steer: S.steer || undefined };
}
function saveDraftSoon() {
  if (S.draftTimer) clearTimeout(S.draftTimer);
  S.draftTimer = setTimeout(saveDraft, 800);
}
function saveDraft() {
  S.draftTimer = null;
  var b = body();
  if (!b.text && !b.anchors.length && !b.sketches.length) return Promise.resolve();
  return api('POST', '/api/prompts/draft', { prompt_id: S.draftId, body: b }).then(function (r) {
    if (r.ok) S.draftId = r.data.prompt_id;
  });
}
function send(opts) {
  opts = opts || {};
  if (opts.text !== undefined) S.textCache = opts.text;
  var ta = document.getElementById('qcl-text');
  if (ta && opts.text !== undefined && S.debug) ta.value = opts.text;
  if (opts.mode) S.mode = opts.mode;
  if (opts.anchors) S.anchors = opts.anchors.slice();
  if (opts.sketches) S.sketches = opts.sketches.slice();
  if (opts.comment) S.mode = 'comment';
  var b = body();
  if (S.mode === 'comment') { b.intent = 'comment'; b.mode = 'propose'; }
  if (!b.text.trim()) { notice('Write what you want first.', 'bad'); return Promise.resolve(null); }
  if (!b.anchors.length) b.anchors = [{ kind: 'workspace' }];
  var sel = selectionKeys();
  var ctx = { design_revision: CFG.mode === 'design' ? S.rev : undefined, selection: sel, viewport: viewport(),
              frame: (typeof frame === 'number') ? frame : null,
              displayed_run: CFG.snapshot_id || null, target_session: S.target || undefined,
              panel: S.tab, page: pageInfo() };
  var req = rid('send');
  return api('POST', '/api/prompts/send', { prompt_id: S.draftId || undefined, body: b, view_id: S.view,
                                            context: ctx, request_id: req })
    .then(function (r) {
      if (!r.ok) { notice('Not sent: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
      var d = r.data;
      S.draftId = null; S.anchors = []; S.sketches = []; S.demo = null; S.textCache = ''; S.steer = false;
      if (ta) ta.value = '';
      var how = d.delivery ? 'queued for ' + sessionLabel(d.delivery.session_id) : (d.status === 'posted' ? 'posted as a comment' : 'saved; no agent is connected');
      if (S.debug) notice('Prompt ' + d.prompt_id + ' v' + d.version + ' sent at r' + d.design_revision + ' - ' + how + '.');
      S.mode = localGet('qccd.live.mode') || 'propose';
      paintOverlay(); loadPrompts(); renderBody();
      return d;
    });
}
function openThread(pid) { S.openPrompt = pid; S.tab = 'prompts'; renderTabs(); renderBody(); }
function editPrompt(p) {
  // a NEW version: the sent one stays exactly as it was delivered
  S.draftId = p.prompt_id;
  var sent = p.latest_sent || p.latest;
  S.anchors = (sent.body.anchors || []).filter(function (a) { return a.kind !== 'workspace'; }).map(function (a) {
    var o = {}; for (var k in a) if (k !== 'resolved' && k !== 'missing') o[k] = a[k]; return o; });
  S.sketches = (sent.body.sketches || []).slice();
  S.textCache = sent.body.text;
  S.mode = sent.body.mode || 'propose';
  S.tab = 'compose'; renderTabs(); renderBody();
  var ta = document.getElementById('qcl-text'); if (ta) ta.value = S.textCache;
}

// ------------------------------------------------------------------ presentation
function present(p, branch) {
  if (p.view_id && p.view_id !== S.view) return;
  // open_branch IS about another design: it used to be dropped here, so an agent could never bring the
  // design it had just made onto the person's screen (2026-09-24)
  if (!p.view_id && branch && branch !== S.branch && p.action !== 'compare' && p.action !== 'open_run' &&
      p.action !== 'open_branch' && p.action !== 'open_board') return;
  var t = p.target || {};
  function doit() {
    if (!ED && (p.action === 'highlight' || p.action === 'select' || p.action === 'select_frame')) return;
    if (p.action === 'highlight' || p.action === 'select') {
      if (p.action === 'select') ED.select((t.keys || []).map(function (k) {
        var i = k.indexOf(':'), kind = k.slice(0, i); return { kind: kind === 'node' ? 'site' : kind, id: k.slice(i + 1) }; }));
      reveal(t.keys || []);
      flash(t.keys || []);
    } else if (p.action === 'open_prompt') openThread(t.prompt_id);
    else if (p.action === 'select_frame' && typeof seek === 'function') seek(+t.frame || 0, {});
    else if (!S.debug && (p.action === 'compare' || p.action === 'open_run')) {
      var url = p.action === 'compare' ? '/compare?runs=' + (t.runs || []).map(encodeURIComponent).join(',')
                                       : runURL(t.run_id || '', t.animate);   // it plays by itself, or opens at the result
      loadConvSoon();
      // like a person showing you: the tab you are looking at opens it
      if (document.visibilityState === 'visible') goTo(url);
      else notice(p.action === 'compare' ? 'The agent put two runs side by side.' : 'The agent has a run for you to watch.', null,
                  { label: 'Open', run: function () { goTo(url); } });
    }
    else if (p.action === 'open_result' || p.action === 'compare') { S.tab = 'results'; renderTabs(); loadResults(); }
    else if (p.action === 'reveal_diagnostic') { S.tab = 'results'; renderTabs(); loadResults(); flash(t.keys || []); }
    else if (p.action === 'open_board') openBoard(t.board || null);
    else if (p.action === 'open_branch') {
      // the Studio switches to that design, under its name, as the person would from the header
      var to = t.branch || branch || 'main';
      loadBranches().then(function () { return switchDraft(to); }).then(function () {
        if (window.QCCD_PAGE && window.QCCD_PAGE.keepInViewSoon) window.QCCD_PAGE.keepInViewSoon();
        notice('Now showing ' + draftName(S.branch) + (p.note ? ': ' + p.note : '') + '.');
      });
    }
  }
  var outcome;
  if (S.follow) { doit(); outcome = 'displayed'; }
  else { notice('The agent wants to show you: ' + (p.note || p.action), null, { label: 'Show', run: doit }); outcome = 'notified'; }
  api('POST', '/api/views/' + encodeURIComponent(S.view) + '/presented', { presentation_id: p.presentation_id, outcome: outcome });
}

// ------------------------------------------------------------------ loaders
function loadSessions() {
  var got = api('GET', '/api/sessions').then(function (r) {
    if (!r.ok) return;
    S.sessions = r.data.sessions || [];
    return api('GET', '/api/views').then(function (v) {
      var mine = ((v.data || {}).views || []).filter(function (x) { return x.id === S.view; })[0];
      // while the person switches conversation, their choice is the truth: a read that left before
      // the switch reached the service would put the page back where it was
      if (mine && !S.switching) {
        if (mine.target_session) S.newChat = false;
        S.target = mine.target_session; S.follow = mine.follow_agent;
      }
      renderStatus(); if (S.tab === 'agent' || S.tab === 'compose') renderBody();
      if (S.debug) return;
      if (!S.adopted) {
        // a reload comes back to the conversation this browser was in (a new chat included); a page
        // with none goes on with the one used last
        S.adopted = true;
        var want = localGet(convMemo());
        if (want === 'new') return newChat();
        if (want && want !== S.target && S.sessions.some(function (x) { return x.id === want; })) return openChat(want);
        if (!S.target) return adoptLatest();
      }
      if (convKey() !== S.convFor) loadConvSoon();
      if (S.chats) loadChats();
    });
  });
  S.firstSessions = S.firstSessions || got;
  return got;
}
function loadPrompts() {
  return api('GET', '/api/prompts?limit=100').then(function (r) {
    if (!r.ok) return;
    S.prompts = r.data.prompts || [];
    paintOverlay(); renderStatus();
    if (S.tab === 'prompts') renderBody();
  });
}
function loadHistory() {
  return api('GET', '/api/history?branch=' + encodeURIComponent(S.branch) + '&limit=25').then(function (r) {
    if (r.ok) S.history = r.data.history || [];
    if (S.tab === 'activity') renderBody();
  });
}
function loadResults() {
  var boards = S.boards ? Promise.resolve(null) : api('GET', '/api/boards');
  return boards.then(function (bs) {
    if (bs && bs.ok) { S.boards = bs.data.boards || []; if (!S.pickBoard && S.boards.length) S.pickBoard = S.boards[0].title; }
    return Promise.all([api('GET', '/api/jobs?limit=15'),
                        api('GET', '/api/leaderboard' + (S.pickBoard ? '?board=' + encodeURIComponent(S.pickBoard) : ''))]);
  }).then(function (rs) {
    if (rs[0].ok) S.jobs = rs[0].data.jobs || [];
    if (rs[1].ok) S.board = rs[1].data;
    if (S.tab === 'results') renderBody();
  });
}
function refreshAll() { loadSessions(); loadPrompts(); loadHistory(); loadResults(); loadSettings(); }
function loadSettings() { return api('GET', '/api/settings').then(function (r) { if (r.ok && r.data) S.settings = r.data; }); }
function sessionLabel(sid) {
  var s = S.sessions.filter(function (x) { return x.id === sid; })[0];
  return s ? (s.label || s.client) : 'no agent';
}
function capabilityText(s) {
  if (s.mode === 'appserver' && s.client === 'claude') return 'automatic: each message runs Claude Code in one conversation; stop supported';
  if (s.mode === 'appserver' && s.client === 'cursor') return 'automatic: each message is one Cursor run in the same chat; stop supported';
  if (s.mode === 'appserver') return 'automatic: starts a turn in the Codex thread; steer and stop supported';
  if (s.mode === 'channel') return 'automatic push to Claude Code (unacknowledged until the agent reads it); no steer or stop';
  if (s.mode === 'pull') return 'reduced: the agent sees prompts only when it next reads its context';
  return s.mode;
}

// ------------------------------------------------------------------ the dock
function buildDock() {
  if (!S.debug) return buildChat();
  var dock = h('div', { id: 'qcl-dock', cls: localGet('qccd.live.min') === '1' ? 'qcl-min' : '' }, [
    h('div', { cls: 'qcl-head' }, [
      h('span', { id: 'qcl-live', cls: 'qcl-dot' }),
      h('b', { text: 'QCCD live' }),
      h('span', { id: 'qcl-rev', cls: 'qcl-chip', text: '...' }),
      h('span', { id: 'qcl-agent', cls: 'qcl-chip', text: 'no agent' }),
      h('span', { cls: 'qcl-sp' }),
      h('button', { cls: 'qcl-btn', text: 'Chat', title: 'back to the conversation', on: { click: function () { setDebug(false); } } }),
      h('button', { cls: 'qcl-btn', text: '–', title: 'minimise', on: { click: function () {
        dock.classList.toggle('qcl-min'); localSet('qccd.live.min', dock.classList.contains('qcl-min') ? '1' : '0'); } } })
    ]),
    h('div', { cls: 'qcl-tabs', id: 'qcl-tabs' }),
    h('div', { cls: 'qcl-body', id: 'qcl-body' })
  ]);
  document.body.appendChild(dock);
  renderTabs(); renderBody();
}
var TABS = [['compose', 'Prompt'], ['prompts', 'Threads'], ['agent', 'Agent'], ['activity', 'Activity'], ['results', 'Results']];
function renderTabs() {
  var t = document.getElementById('qcl-tabs');
  if (!t) return;
  while (t.firstChild) t.removeChild(t.firstChild);
  TABS.forEach(function (x) {
    t.appendChild(h('button', { cls: S.tab === x[0] ? 'on' : '', text: x[1], on: { click: function () {
      S.tab = x[0]; if (x[0] !== 'prompts') S.openPrompt = null; renderTabs(); renderBody();
      if (x[0] === 'results') loadResults(); if (x[0] === 'activity') loadHistory(); } } }));
  });
}
function renderStatus() {
  if (!S.debug) { renderChatHead(); return; }
  var d = document.getElementById('qcl-live');
  if (d) d.className = 'qcl-dot ' + (S.connected ? 'on' : 'off');
  var r = document.getElementById('qcl-rev');
  if (r) {
    r.textContent = CFG.mode === 'run' ? 'run ' + CFG.snapshot_id + ' (immutable)'
      : (S.rev === null ? 'loading' : ('r' + S.rev + (S.inflight ? ' saving' : '') + (S.connected ? '' : ' offline')));
    r.className = 'qcl-chip' + (S.connected ? '' : ' bad');
  }
  var a = document.getElementById('qcl-agent');
  if (a) {
    var s = S.sessions.filter(function (x) { return x.id === S.target; })[0];
    a.textContent = s ? (s.label || s.client) + ' · ' + s.status + (s.write_fence ? ' · stopped' : '') : 'no agent connected';
    a.className = 'qcl-chip ' + (!s ? 'warn' : (s.status === 'connected' && !s.write_fence ? 'ok' : 'bad'));
  }
}
function renderBody() {
  if (!S.debug) { renderChips(); return; }
  var b = document.getElementById('qcl-body');
  if (!b) return;
  while (b.firstChild) b.removeChild(b.firstChild);
  ({ compose: renderCompose, prompts: renderPrompts, agent: renderAgent, activity: renderActivity,
     results: renderResults })[S.tab](b);
}
function btn(text, fn, cls, title) { return h('button', { cls: 'qcl-btn ' + (cls || ''), text: text, title: title, on: { click: fn } }); }

// ------------------------------------------------------------------ the native gate set (qccd/ir/gate_sets.py: GATE_SETS, ENTANGLER)
// the option's values, the default first: [value, label, entangling pulse]
var GATE_SETS = [['ms', 'MS (R, VZ, MS) · default', 'MS'], ['rzz', 'RZZ (R, VZ, RZZ) · Quantinuum', 'RZZ']];
// a compile's params in the chosen set: the default is no parameter, so the job is the one it always was
function withGateSet(params) {
  if (S.gateSet !== 'ms') params.gate_set = S.gateSet;
  return params;
}
function gateSetWords(gs) {
  gs = gs || 'ms';
  var x = GATE_SETS.filter(function (g) { return g[0] === gs; })[0];
  return 'gate set ' + (x ? gs + ' (R, VZ, ' + x[2] + ')' : gs);
}
// the jobs that compile a program in a gate set (qccd/workspace/results.py JOB_RUNNERS): each says
// which, the default as plainly as RZZ (a job that names none runs in ms)
var GATE_SET_JOBS = ['compile', 'run', 'submit', 'ler'];
function gateSetChip(gs) { return h('span', { cls: 'qcl-chip', 'data-gate-set': gs || 'ms', text: gateSetWords(gs) }); }
function gateSetPick(id) {
  return h('select', { id: id || 'qcl-gateset', cls: 'qcl-sel',
                       title: 'the native gate set Compile only, Submit and Test on this board lower the board\'s circuit to: MS (R, VZ and the entangling pulse MS; the default) ' +
                              'or RZZ (R, VZ and the entangling pulse RZZ = exp(-i theta/2 Z(x)Z); Quantinuum\'s set). QCCDCert, the verified ' +
                              'compiler, lowers to MS only, so a program in RZZ is compiled by qccdc_cli (or the C2LR router on a C2LR lattice)',
                       on: { change: function (e) { S.gateSet = e.target.value; localSet('qccd.compile.gate_set', S.gateSet); renderBody(); renderBoard(); } } },
           GATE_SETS.map(function (g) { var o = h('option', { value: g[0], text: g[1] }); if (g[0] === S.gateSet) o.selected = true; return o; }));
}

function renderCompose(b) {
  var ta = h('textarea', { id: 'qcl-text', cls: 'qcl-ta', placeholder: 'What should change here? ("Use this structure here, but keep these gate zones")' });
  ta.value = S.textCache || '';
  ta.addEventListener('input', function () { S.textCache = ta.value; saveDraftSoon(); });
  b.appendChild(ta);
  var modes = h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-note', text: 'The agent may:' })]);
  [['ask', 'Ask (answer only)'], ['propose', 'Propose (candidate)'], ['apply', 'Apply locally']].forEach(function (m) {
    modes.appendChild(btn(m[1], function () { S.mode = m[0]; renderBody(); }, S.mode === m[0] ? 'on' : ''));
  });
  modes.appendChild(btn('Comment only', function () { S.mode = 'comment'; renderBody(); }, S.mode === 'comment' ? 'on' : '',
                        'a remark or preference; never sent to the agent as a request'));
  if (S.mode !== 'comment' && S.mode !== (localGet('qccd.live.mode') || 'propose')) {
    modes.appendChild(btn('make default', function () { localSet('qccd.live.mode', S.mode); renderBody(); }, '',
                          'new prompts start in this mode'));
  }
  b.appendChild(modes);
  b.appendChild(h('div', { cls: 'qcl-row' }, [
    btn('+ Selection', function () {
      var keys = selectionKeys();
      if (!keys.length) { notice('Select something on the stage first.'); return; }
      addAnchor(keys.length === 1 ? { kind: 'entity', key: keys[0] } : { kind: 'entity_group', keys: keys });
    }, '', 'anchor to what is selected now'),
    btn('Pick', function () { setTool('pick'); }, S.tool === 'pick' ? 'on' : '', 'click any object, program row, field or metric'),
    btn('Lasso', function () { setTool('lasso'); }, S.tool === 'lasso' ? 'on' : '', 'draw around a region'),
    btn('Point', function () { setTool('point'); }, S.tool === 'point' ? 'on' : '', 'mark an empty place'),
    btn('Arrow', function () { setTool('arrow'); }, S.tool === 'arrow' ? 'on' : ''),
    btn('Sketch', function () { setTool('stroke'); }, S.tool === 'stroke' ? 'on' : ''),
    btn('Frame', function () {
      var f = (typeof frame === 'number') ? frame : 0, fr = (typeof P !== 'undefined' && P.frames && P.frames[f]) || null;
      addAnchor({ kind: 'event', frame: f, instr_id: fr ? fr.id : null, run: CFG.snapshot_id || null });
    }, '', 'the simulation step on screen')
  ]));
  var demo = S.demo;
  b.appendChild(h('div', { cls: 'qcl-row' }, [
    CFG.mode !== 'design' ? null :
    (!demo ? btn('Demonstrate...', function () { S.demo = { before: S.rev }; renderBody();
                  notice('Make the change by hand now, then press "Done demonstrating".'); },
                 '', 'edit by hand, then ask the agent to apply the same change elsewhere')
     : demo.after === undefined ? btn('Done demonstrating (r' + demo.before + ' → r' + S.rev + ')', function () {
                  S.demo.after = S.rev; S.demo.targets = selectionKeys(); renderBody(); saveDraftSoon(); }, 'on',
                  'the current selection becomes the targets to apply it to')
     : h('span', { cls: 'qcl-chip', text: 'demonstration r' + demo.before + '→r' + demo.after + ', ' + (demo.targets || []).length + ' targets' })),
    S.demo ? btn('×', function () { S.demo = null; renderBody(); }) : null
  ]));
  var chips = h('div', { cls: 'qcl-row' });
  S.anchors.forEach(function (a, i) {
    chips.appendChild(h('span', { cls: 'qcl-chip', text: anchorText(a) }, [
      h('button', { cls: 'qcl-btn', text: '×', on: { click: function () { S.anchors.splice(i, 1); paintOverlay(); renderBody(); } } })]));
  });
  S.sketches.forEach(function (s, i) {
    chips.appendChild(h('span', { cls: 'qcl-chip', text: s.kind + ' (' + s.points.length + ' pts)' }, [
      h('button', { cls: 'qcl-btn', text: '×', on: { click: function () { S.sketches.splice(i, 1); paintOverlay(); renderBody(); } } })]));
  });
  if (!S.anchors.length && !S.sketches.length) chips.appendChild(h('span', { cls: 'qcl-note', text: 'No anchor yet: the whole workspace.' }));
  b.appendChild(chips);
  var tgt = S.sessions.filter(function (x) { return x.id === S.target; })[0];
  b.appendChild(h('div', { cls: 'qcl-note', text: tgt ? 'To: ' + (tgt.label || tgt.client) + ' - ' + capabilityText(tgt)
                                                   : 'No agent is connected: the prompt will wait in the queue.' }));
  if (tgt && tgt.mode === 'appserver') {
    var cb = h('input', { type: 'checkbox' }); cb.checked = !!S.steer;
    cb.addEventListener('change', function () { S.steer = cb.checked; });
    b.appendChild(h('label', { cls: 'qcl-row qcl-note' }, [cb, ' Correction: steer the turn that is running now']));
  }
  b.appendChild(h('div', { cls: 'qcl-row' }, [
    btn(S.draftId ? 'Send (new version)' : 'Send', function () { send(); }, 'pri'),
    btn('Protect selection', function () { protect(selectionKeys()); }, '', 'an enforced constraint: nobody can change these until a person unprotects them'),
    btn('Unprotect selection', function () { unprotect(selectionKeys()); })
  ]));
}
function anchorText(a) {
  if (a.kind === 'entity') return a.key;
  if (a.kind === 'entity_group') return a.keys.length + ' entities';
  if (a.kind === 'region') return 'region: ' + (a.entities_inside || []).length + ' inside';
  if (a.kind === 'point') return 'point (' + a.pos[0] + ', ' + a.pos[1] + ')';
  if (a.kind === 'instruction') return 'instruction #' + a.instr_id;
  if (a.kind === 'event') return 'frame ' + a.frame;
  if (a.kind === 'field') return a.field;
  if (a.kind === 'diagnostic') return 'rule ' + a.rule;
  if (a.kind === 'metric') return 'metric ' + a.name;
  return a.kind + (a.panel ? ' ' + a.panel : '');
}
function protect(keys) {
  if (!keys.length) { notice('Select what to protect first.'); return; }
  api('POST', '/api/change-sets', { branch: S.branch, expected_revision: S.rev, request_id: rid('protect'), mode: 'apply',
                                    summary: 'protect ' + keys.join(', '), operations: [{ type: 'protect', keys: keys }] })
    .then(function (r) { if (!r.ok) notice('Not protected: ' + (r.error || {}).message, 'bad'); else refreshHead(); });
}
function unprotect(keys) {
  if (!keys.length) { notice('Select what to unprotect first.'); return; }
  api('POST', '/api/change-sets', { branch: S.branch, expected_revision: S.rev, request_id: rid('unprotect'), mode: 'apply',
                                    summary: 'unprotect ' + keys.join(', '), operations: [{ type: 'unprotect', keys: keys }] })
    .then(function (r) { if (!r.ok) notice('Not unprotected: ' + (r.error || {}).message, 'bad'); else refreshHead(); });
}

function renderPrompts(b) {
  if (S.openPrompt) return renderThread(b, S.openPrompt);
  if (!S.prompts.length) { b.appendChild(h('div', { cls: 'qcl-note', text: 'No prompts yet.' })); return; }
  S.prompts.forEach(function (p) {
    b.appendChild(h('div', { cls: 'qcl-item', on: { click: function () { openThread(p.prompt_id); } } }, [
      h('div', { text: p.text || '(no text)' }),
      h('div', { cls: 'qcl-row' }, [
        h('span', { cls: 'qcl-chip', text: p.prompt_id + ' v' + p.version }),
        h('span', { cls: 'qcl-chip', text: p.kind === 'comment' ? 'comment' : (p.mode || '') }),
        p.delivery ? h('span', { cls: 'qcl-chip ' + ({ accepted: 'ok', failed: 'bad', uncertain: 'warn' }[p.delivery] || ''), text: 'delivery: ' + p.delivery }) : null,
        p.work ? h('span', { cls: 'qcl-chip ' + ({ ready_for_review: 'ok', cancelled: 'bad', working: 'warn' }[p.work] || ''), text: 'work: ' + p.work }) : null,
        p.replies ? h('span', { cls: 'qcl-chip', text: p.replies + ' repl' + (p.replies > 1 ? 'ies' : 'y') }) : null
      ])
    ]));
  });
}
function renderThread(b, pid) {
  b.appendChild(btn('← all threads', function () { S.openPrompt = null; renderBody(); }));
  var box = h('div', {}, [h('div', { cls: 'qcl-note', text: 'loading ' + pid })]);
  b.appendChild(box);
  api('GET', '/api/prompts/' + encodeURIComponent(pid)).then(function (r) {
    while (box.firstChild) box.removeChild(box.firstChild);
    if (!r.ok) { box.appendChild(h('div', { text: (r.error || {}).message })); return; }
    var p = r.data, sent = p.latest_sent || p.latest;
    box.appendChild(h('div', { cls: 'qcl-label', text: pid + ' · ' + (sent.body.mode || '') + ' · v' + sent.version }));
    p.versions.forEach(function (v) {
      box.appendChild(h('div', { cls: 'qcl-reply' }, [
        h('div', { cls: 'qcl-meta', text: 'v' + v.version + ' · ' + v.status + (v.body.design_revision !== undefined ? ' at r' + v.body.design_revision : '') }),
        h('div', { text: v.body.text || '' }),
        h('div', { cls: 'qcl-row' }, (v.body.anchors || []).map(function (a) {
          return h('span', { cls: 'qcl-chip' + ((a.missing || []).length ? ' warn' : ''), text: anchorText(a) + ((a.missing || []).length ? ' (missing now)' : ''),
                             on: { click: function () { flash((a.keys || (a.key ? [a.key] : [])).concat(a.entities_inside || [])); } } });
        }))
      ]));
    });
    if (p.deliveries.length) {
      var dl = p.deliveries[p.deliveries.length - 1];
      box.appendChild(h('div', { cls: 'qcl-note', text: 'delivery ' + dl.id + ': ' + dl.state + (dl.detail ? ' - ' + dl.detail : '') +
                                                      (dl.last_error ? ' (' + dl.last_error + ')' : '') }));
    }
    box.appendChild(h('div', { cls: 'qcl-note', text: 'work: ' + ((p.work || {}).state || 'none') }));
    p.replies.forEach(function (x) {
      box.appendChild(h('div', { cls: 'qcl-reply ' + (x.author.kind === 'agent' ? 'agent' : '') }, [
        h('div', { cls: 'qcl-meta', text: (x.author.kind === 'agent' ? 'Agent' + (x.author.label ? ' (' + x.author.label + ')' : '') : 'You') +
                                          (x.body.work_state ? ' · ' + x.body.work_state : '') }),
        h('div', { text: x.body.text })
      ]));
    });
    p.links.forEach(function (l) {
      box.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-chip', text: l.kind + ' ' + l.ref }),
        l.kind === 'change_set' ? btn('show', function () {
          api('GET', '/api/change-sets/' + l.ref).then(function (c) { if (c.ok) flash(c.data.touched || []); }); }) : null,
        l.kind === 'submission' ? btn('result', function () { S.tab = 'results'; renderTabs(); loadResults(); }) : null]));
    });
    var reply = h('textarea', { cls: 'qcl-ta', placeholder: 'Reply in this thread (a remark, not a new request)' });
    box.appendChild(reply);
    box.appendChild(h('div', { cls: 'qcl-row' }, [
      btn('Reply', function () {
        if (!reply.value.trim()) return;
        api('POST', '/api/prompts/' + pid + '/reply', { text: reply.value }).then(function () { renderBody(); });
      }),
      btn('Edit & resend', function () { editPrompt(p); }),
      btn('Resolve', function () { api('POST', '/api/prompts/' + pid + '/state', { state: 'resolved' }).then(loadPrompts); }),
      btn('Cancel', function () { api('POST', '/api/prompts/' + pid + '/state', { state: 'cancelled' }).then(loadPrompts); }),
      sent.body.target_session ? btn('Stop agent', function () { stopAgent(sent.body.target_session, pid); }) : null
    ]));
  });
}
function stopAgent(sid, pid) {
  api('POST', '/api/sessions/' + encodeURIComponent(sid) + '/stop', { prompt_id: pid || undefined, reason: 'stopped from Studio' })
    .then(function (r) {
      if (!r.ok) { notice('Stop failed: ' + (r.error || {}).message, 'bad'); return; }
      var i = r.data.interrupt || {};
      notice('Agent writes are stopped. ' + (i.interrupted ? 'The running turn was interrupted.' :
             'Interrupt: ' + (i.message || (i.supported ? 'nothing to interrupt' : 'not supported by this runtime'))) +
             ' Changes already committed stay (undo them in Activity).');
      loadSessions();
    });
}
function renderAgent(b) {
  var fl = h('input', { type: 'checkbox' }); fl.checked = !!S.follow;
  fl.addEventListener('change', function () {
    S.follow = fl.checked;
    api('PATCH', '/api/views/' + encodeURIComponent(S.view), { follow_agent: S.follow });
  });
  b.appendChild(h('label', { cls: 'qcl-row' }, [fl, ' Follow agent (move the view when it presents something)']));
  b.appendChild(h('div', { cls: 'qcl-label', text: 'Agent sessions for this workspace' }));
  if (!S.sessions.length) b.appendChild(h('div', { cls: 'qcl-note', text: 'None. Run `qccd agent connect --client codex` or `--client cursor` (or start Claude Code with the QCCD channel) in this project.' }));
  S.sessions.forEach(function (s) {
    var isT = s.id === S.target;
    b.appendChild(h('div', { cls: 'qcl-item' }, [
      h('div', { cls: 'qcl-row' }, [
        h('span', { cls: 'qcl-dot ' + (s.status === 'connected' ? (s.write_fence ? 'busy' : 'on') : 'off') }),
        h('b', { text: (s.label || s.client) }),
        h('span', { cls: 'qcl-chip', text: s.client + ' / ' + s.mode }),
        h('span', { cls: 'qcl-chip', text: s.status }),
        s.write_fence ? h('span', { cls: 'qcl-chip bad', text: 'stopped' }) : null
      ]),
      h('div', { cls: 'qcl-note', text: capabilityText(s) }),
      s.runtime_ref ? h('div', { cls: 'qcl-mono', text: 'thread ' + s.runtime_ref }) : null,
      s.bridge && s.bridge.active_turn ? h('div', { cls: 'qcl-note', text: 'turn running: ' + s.bridge.active_turn }) : null,
      h('div', { cls: 'qcl-row' }, [
        isT ? h('span', { cls: 'qcl-chip ok', text: 'prompts from this tab go here' })
            : btn('Send prompts here', function () {
                api('PATCH', '/api/views/' + encodeURIComponent(S.view), { target_session: s.id }).then(loadSessions); }),
        s.write_fence ? btn('Resume', function () { api('POST', '/api/sessions/' + s.id + '/resume', {}).then(loadSessions); })
                      : btn('Stop', function () { stopAgent(s.id); })
      ])
    ]));
  });
  var tid = h('input', { cls: 'qcl-sel', placeholder: 'existing Codex thread id (blank: new thread)' });
  var url = h('input', { cls: 'qcl-sel', placeholder: 'app server ws://127.0.0.1:PORT (blank: start one)' });
  b.appendChild(h('div', { cls: 'qcl-label', text: 'Connect Codex' }));
  b.appendChild(h('div', { cls: 'qcl-row' }, [tid]));
  b.appendChild(h('div', { cls: 'qcl-row' }, [url]));
  b.appendChild(h('div', { cls: 'qcl-row' }, [btn('Connect', function () {
    var body = tid.value.trim() ? { thread_id: tid.value.trim() } : { start_thread: true };
    if (url.value.trim()) body.url = url.value.trim();
    api('POST', '/api/sessions/codex/connect', body).then(function (r) {
      if (!r.ok) { notice('Codex: ' + (r.error || {}).message, 'bad'); return; }
      notice(r.data.note + '. Attach your terminal: ' + r.data.attach);
      loadSessions();
    });
  })]));
}
function renderActivity(b) {
  b.appendChild(h('div', { cls: 'qcl-label', text: 'Change sets (newest first)' }));
  S.history.forEach(function (c) {
    b.appendChild(h('div', { cls: 'qcl-item' }, [
      h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-chip', text: 'r' + c.revision }),
        h('span', { cls: 'qcl-chip ' + ((c.actor || {}).kind === 'agent' ? 'warn' : ''), text: ((c.actor || {}).kind === 'agent' ? 'agent' : 'person') + ((c.actor || {}).label ? ' · ' + c.actor.label : '') }),
        c.status === 'undone' ? h('span', { cls: 'qcl-chip bad', text: 'undone' }) : null,
        c.origin_prompt_id ? h('span', { cls: 'qcl-chip', text: c.origin_prompt_id }) : null]),
      h('div', { text: c.summary || c.diff_summary || '' }),
      h('div', { cls: 'qcl-row' }, [
        btn('Show', function () { flash(c.touched || []); }),
        c.status === 'committed' && !c.undo_of ? btn('Undo this change', function () {
          api('POST', '/api/change-sets/' + c.change_set_id + '/undo', { request_id: rid('undo') }).then(function (r) {
            if (!r.ok) notice('Cannot undo: ' + (r.error || {}).message, 'bad'); else notice('Undone as r' + r.data.revision + '.');
            loadHistory();
          }); }) : null])
    ]));
  });
  if (S.agentMsgs.length) {
    b.appendChild(h('div', { cls: 'qcl-label', text: 'Agent messages (streamed from its session)' }));
    S.agentMsgs.slice().reverse().forEach(function (m) { b.appendChild(h('div', { cls: 'qcl-reply agent', text: m.text })); });
  }
}
function renderResults(b) {
  // a leaderboard, by its title: any design can be submitted to any of them
  var pick = h('select', { cls: 'qcl-sel', title: 'the leaderboard', on: { change: function (e) { S.pickBoard = e.target.value; loadResults(); } } },
               (S.boards || []).map(function (x) { var o = h('option', { value: x.title, text: x.title }); if (x.title === S.pickBoard) o.selected = true; return o; }));
  b.appendChild(h('div', { cls: 'qcl-row' }, [
    h('span', { cls: 'qcl-note', text: 'Leaderboard' }), pick,
    btn('Submit ' + draftName(S.branch) + ' to this board', function () {
      api('POST', '/api/submissions', withGateSet({ design: S.branch, board: S.pickBoard, profile: 'reference', request_id: rid('sub') })).then(function (r) {
        if (!r.ok) { notice('Not submitted: ' + (r.error || {}).message, 'bad'); return; }
        notice('Submitting ' + r.data.design + ' to ' + r.data.board + ': compiling its circuit onto the design, then grading. ' +
               'It appears below when graded (a local result, not published).');
        loadResults(); }); }, 'pri',
        'compile this board\'s circuit onto the design, adopt the program, freeze it and grade it with the reference evaluator')
  ]));
  b.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-note', text: 'Gate set' }), gateSetPick()]));
  if (S.gateSet !== 'ms')
    b.appendChild(h('div', { id: 'qcl-gateset-note', cls: 'qcl-note', text: 'RZZ: QCCDCert, the verified compiler, lowers to MS only, ' +
      'so a program in RZZ is compiled by qccdc_cli (or the C2LR router), never by QCCDCert. Compile only, Submit and Test on ' +
      'this board all compile in RZZ, and the entry is listed with its gate set.' }));
  b.appendChild(h('div', { cls: 'qcl-row' }, [
    btn('Compile only', function () {
      api('POST', '/api/jobs', { kind: 'compile', params: withGateSet({ branch: S.branch, board: S.pickBoard }), request_id: rid('compile') }).then(function (r) {
        if (!r.ok) notice('Not compiled: ' + ((r.error || {}).message || 'error'), 'bad');
        loadResults(); }); },
        '', 'run the real compiler on this board\'s circuit for this revision, in the gate set chosen above'),
    btn('Adopt compiled program', adoptCompiled, '', 'make the last successful compile the design\'s final program'),
    btn('Validate (draft)', function () { api('POST', '/api/jobs', { kind: 'evaluate', params: { branch: S.branch, profile: 'draft', board: S.pickBoard }, request_id: rid('val') }).then(loadResults); })
  ]));
  if (S.jobs.length) {
    b.appendChild(h('div', { cls: 'qcl-label', text: 'Jobs' }));
    S.jobs.forEach(function (j) {
      b.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-chip ' + ({ succeeded: 'ok', failed: 'bad', internal_error: 'bad', running: 'warn' }[j.status] || ''), text: j.kind + ' ' + j.status }),
        (j.gate_set || GATE_SET_JOBS.indexOf(j.kind) >= 0) ? gateSetChip(j.gate_set) : null,
        h('span', { cls: 'qcl-note', text: (j.summary || ((j.progress || {}).message) || '') }),
        (j.status === 'running' || j.status === 'queued') ? btn('Cancel', function () { api('POST', '/api/jobs/' + j.job_id + '/cancel', {}).then(loadResults); }) : null]));
    });
  }
  var bd = S.board;
  if (!bd) return;
  b.appendChild(h('div', { cls: 'qcl-label' }, ['Local leaderboard · ' + (bd.board || '') + ' · ranked by ' + bd.rank_by + ' ', h('span', { cls: 'qcl-local', text: 'Local results - not published' })]));
  bd.rows.forEach(function (s) {
    var m = s.metrics || {};
    b.appendChild(h('div', { cls: 'qcl-item' }, [
      h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-chip', text: s.design || draftName(s.branch) }), h('span', { cls: 'qcl-chip', text: 'r' + s.revision }),
        h('span', { cls: 'qcl-chip ' + (s.eligible ? 'ok' : (s.status === 'grading' ? 'warn' : 'bad')), text: s.status }),
        s.gate_set || s.status !== 'grading' ? gateSetChip(s.gate_set) : null,
        s.stale ? h('span', { cls: 'qcl-chip warn', text: 'stale: the design changed since' }) : h('span', { cls: 'qcl-chip ok', text: 'current' })]),
      h('div', { cls: 'qcl-note', text: Object.keys(m).map(function (k) { return k + ' ' + (typeof m[k] === 'number' ? (+m[k]).toPrecision(5) : m[k]); }).join(' · ') }),
      h('div', { cls: 'qcl-row' }, [
        btn('Report', function () { showReport(s.submission_id); }),
        btn('Open run view', function () { window.open('/run/' + encodeURIComponent(s.snapshot_id), '_blank', 'noopener'); }),
        s.eligible ? btn('Review publication', function () { review(s.submission_id); }) : null])
    ]));
  });
}
function adoptCompiled() {
  api('GET', '/api/jobs?limit=30').then(function (r) {
    var j = ((r.data || {}).jobs || []).filter(function (x) { return x.kind === 'compile' && x.status === 'succeeded'; })[0];
    if (!j) { notice('No successful compile yet.', 'bad'); return; }
    api('GET', '/api/jobs/' + j.job_id).then(function (d) {
      var op = ((d.data || {}).result || {}).adopt_with;
      if (!op) { notice('That compile has nothing to adopt.', 'bad'); return; }
      api('POST', '/api/change-sets', { branch: S.branch, expected_revision: S.rev, request_id: rid('adopt'), mode: 'apply',
                                        summary: 'adopt compiled program (' + j.job_id + ')', operations: [op] })
        .then(function (c) { if (!c.ok) notice('Not adopted: ' + (c.error || {}).message, 'bad'); else { notice('Final program adopted at r' + c.data.revision + '.'); refreshHead(); } });
    });
  });
}
function showReport(sub) {
  api('GET', '/api/submissions/' + encodeURIComponent(sub)).then(function (r) {
    if (!r.ok) return;
    var s = r.data, rep = s.report || {};
    var box = h('div', {}, [h('b', { text: 'Report for ' + sub + ' ' }), h('span', { cls: 'qcl-local', text: 'Local result - not published' }),
      h('div', { cls: 'qcl-note', text: 'revision r' + s.snapshot.revision + (s.stale ? ' (stale relative to the editor)' : '') + ' · bundle ' + s.snapshot.bundle_digest }),
      h('div', { cls: 'qcl-note', text: 'evaluator ' + ((rep.evaluator || {}).name || '') + ' ' + ((rep.evaluator || {}).version || '') + ' · profile ' + (rep.profile || '') + (rep.stages ? ' · ' + gateSetWords(rep.gate_set) : '') })]);
    var tb = h('table', { cls: 'qcl-table' }, [h('tr', {}, [h('th', { text: 'stage' }), h('th', { text: 'status' }), h('th', { text: 'coverage' })])]);
    (rep.stages || []).forEach(function (st) {
      tb.appendChild(h('tr', {}, [h('td', { text: st.id + (st.required ? ' *' : '') }), h('td', { text: st.status }), h('td', { text: st.coverage })]));
    });
    box.appendChild(tb);
    box.appendChild(h('div', { cls: 'qcl-label', text: 'Eligibility: ' + ((rep.eligibility || {}).eligible ? 'eligible' : 'not eligible') }));
    ((rep.eligibility || {}).reasons || []).forEach(function (x) { box.appendChild(h('div', { cls: 'qcl-note', text: x })); });
    if ((rep.diagnostics || []).length) {
      box.appendChild(h('div', { cls: 'qcl-label', text: 'Diagnostics' }));
      rep.diagnostics.slice(0, 50).forEach(function (d) {
        box.appendChild(h('div', { cls: 'qcl-item', on: { click: function () {
          if (d.entities) flash(d.entities);
          if (d.instructions && d.instructions.length) window.open('/run/' + encodeURIComponent(s.snapshot.id) + '#instr=' + d.instructions[0], '_blank', 'noopener');
        } } }, [h('div', { cls: 'qcl-mono', text: d.id + ' [' + d.severity + '] ' + (d.instructions ? 'instr ' + d.instructions.join(',') : '') }), h('div', { text: d.message })]));
      });
    }
    box.appendChild(h('div', { cls: 'qcl-row' }, [btn('Open run view', function () { window.open('/run/' + encodeURIComponent(s.snapshot.id), '_blank', 'noopener'); }),
                                                  btn('Close', function () { m.remove(); })]));
    var m = h('div', { cls: 'qcl-modal', on: { click: function (e) { if (e.target === m) m.remove(); } } }, [box]);
    document.body.appendChild(m);
  });
}
function review(sub) {
  var vis = 'public';
  api('POST', '/api/publish/prepare', { submission_id: sub, visibility: vis }).then(function (r) {
    if (!r.ok) { notice((r.error || {}).message, 'bad'); return; }
    var rv = r.data;
    var sel = h('select', { cls: 'qcl-sel' }, [h('option', { value: 'public', text: 'public' }), h('option', { value: 'unlisted', text: 'unlisted' }), h('option', { value: 'private', text: 'private' })]);
    var box = h('div', {}, [h('b', { text: 'Publish exactly this bundle?' }),
      h('div', { cls: 'qcl-note', text: 'to the leaderboard ' + (rv.board || '') }),
      h('div', { cls: 'qcl-mono', text: 'bundle fingerprint ' + rv.bundle_digest })]);
    rv.files.forEach(function (f) { box.appendChild(h('div', { cls: 'qcl-mono', text: f.path + '  ' + f.bytes + ' B  ' + f.digest })); });
    box.appendChild(h('div', { cls: 'qcl-note', text: 'Excluded: ' + rv.excluded.join(', ') + '. The official server re-grades it independently.' }));
    box.appendChild(h('div', { cls: 'qcl-row' }, ['Visibility ', sel]));
    var out = h('div', { cls: 'qcl-note' });
    box.appendChild(h('div', { cls: 'qcl-row' }, [btn('Approve this digest', function () {
      api('POST', '/api/publish/approve', { submission_id: sub, bundle_digest: rv.bundle_digest, params: { visibility: sel.value } })
        .then(function (a) {
          out.textContent = a.ok ? 'Approved (' + a.data.approval_id + '). Upload it from a terminal: qccd publish --approval ' + a.data.approval_id + ' --server <url>'
                                 : 'Not approved: ' + (a.error || {}).message;
        });
    }, 'pri'), btn('Close', function () { m.remove(); })]));
    box.appendChild(out);
    var m = h('div', { cls: 'qcl-modal' }, [box]);
    document.body.appendChild(m);
  });
}

// ------------------------------------------------------------------ the official leaderboard (the Leaderboard panel)
//
// "Submit to Leaderboard", in the Studio's head, opens the Leaderboard panel: pick one of the boards
// qccd.academy ranks, see its official ranking live (with who submitted each design), test the
// design on the board (the full reference grade, on this computer), and submit it -- only once the
// test passed, and only signed in to qccd.academy, whose account the leaderboard then credits.
// `/studio?board=<task>` (the website's "Try your own design") opens the Studio focused on one board.
// The panel is the PERSON's (data-qccd-private): the agent opens it (qccd_present open_board) and
// asks to submit (qccd_submit_official), and the person presses Submit, in the panel or on the card.
var B = { open: false, board: null, data: null, timer: null, loading: false, signinWin: null, name: null, vis: 'public',
          rules: '', rulesView: 'board', catalog: null };

function boardParam() {
  var m = /[?&]board=([^&#]+)/.exec(location.search || '');
  return m ? decodeURIComponent(m[1].replace(/\+/g, ' ')) : null;
}
function lbButton() {
  if (PAGE || CFG.mode !== 'design' || document.getElementById('qcl-lbbtn')) return;
  var grips = document.querySelector('.head .grips');
  if (!grips) return;
  var b = h('button', { id: 'qcl-lbbtn', type: 'button', 'data-qccd-private': '1', 'aria-expanded': 'false',
                        title: 'Test this design on a leaderboard, and submit it to qccd.academy under your name',
                        text: 'Submit to Leaderboard', on: { click: function () { B.open ? closeBoard() : openBoard(B.board); } } });
  grips.insertBefore(b, grips.firstChild);
}
function openBoard(board) {
  if (PAGE) { goTo('/studio' + (board ? '?board=' + encodeURIComponent(board) : '')); return Promise.resolve(); }
  B.open = true;
  if (board !== undefined && board !== null) { B.board = board; B.name = null; }
  var btn0 = document.getElementById('qcl-lbbtn'); if (btn0) btn0.setAttribute('aria-expanded', 'true');
  S.viewDirty = true;
  renderBoard();
  return loadBoard();
}
function closeBoard() {
  B.open = false;
  var p = document.getElementById('qcl-board'); if (p) p.remove();
  var btn0 = document.getElementById('qcl-lbbtn'); if (btn0) btn0.setAttribute('aria-expanded', 'false');
  if (B.timer) { clearTimeout(B.timer); B.timer = null; }
  S.viewDirty = true;
}
function loadBoard() {
  if (!B.open) return Promise.resolve();
  B.loading = true;
  var q = '/api/board-view?design=' + encodeURIComponent(S.branch) + (B.board ? '&board=' + encodeURIComponent(B.board) : '') +
          (B.rulesView === 'all' ? '&rules=all' : '');
  if (!B.catalog) api('GET', '/api/rules').then(function (r) { if (r.ok) { B.catalog = r.data; renderBoard(); } });
  return api('GET', q).then(function (r) {
    B.loading = false;
    if (r.ok) {
      B.data = r.data;
      if (r.data.board) B.board = r.data.board.id;          // a title or short name becomes the board's id
    } else B.data = { error: (r.error || {}).message || 'the Leaderboard could not be read' };
    renderBoard(); scheduleBoard();
  });
}
function scheduleBoard() {
  if (B.timer) clearTimeout(B.timer);
  if (!B.open) return;
  var d = B.data || {}, busy = (d.test && d.test.state === 'running') ||
    ((d.account || {}).signin) || (d.publications || []).some(function (p) {
      var o = p.official || {};
      return p.state === 'testing' || p.state === 'uploading' ||
             (p.state === 'uploaded' && (['eligible', 'ineligible'].indexOf(o.status) < 0 ||
                                        (o.status === 'eligible' && p.visibility === 'public' && !o.rank)));
    });
  B.timer = setTimeout(loadBoard, busy ? 2500 : 30000);
}
function fmtVal(v, unit) {
  if (typeof v !== 'number') return '–';
  var s = Math.abs(v) >= 100 ? v.toFixed(1) : (Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(3));
  return s + (unit ? ' ' + unit : '');
}
function fmtDay(t) { try { return t ? new Date(t * 1000).toISOString().slice(0, 10) : ''; } catch (e) { return ''; } }
function signIn() {
  // the page on qccd.academy must open from the click itself, or a browser blocks it as a pop-up
  var w = null;
  try { w = window.open('about:blank', '_blank'); } catch (e) { w = null; }
  return api('POST', '/api/account/signin', {}).then(function (r) {
    if (!r.ok) { if (w) w.close(); notice('Could not start signing in: ' + ((r.error || {}).message || 'error'), 'bad'); return; }
    var url = r.data.verify_url;
    if (w) { try { w.opener = null; w.location.href = url; } catch (e) { w = null; } }
    if (!w) notice('Open this page to sign in: ' + url, null, { label: 'Open', run: function () { window.open(url, '_blank', 'noopener'); } });
    B.signinWin = url;
    loadBoard(); loadConvSoon();
  });
}
function signOut() {
  if (!window.confirm('Sign this computer out of qccd.academy? Its key is revoked; what you submitted stays on the leaderboard.')) return;
  api('POST', '/api/account/signout', {}).then(function () { loadBoard(); loadConvSoon(); });
}
function testOnBoard() {
  if (!B.board) return;
  var body = withGateSet({ design: S.branch, board: B.board, profile: 'reference', request_id: rid('test') });
  if (B.rules) body.rules = B.rules;                     // a rule set of the design's own; none: the board's
  api('POST', '/api/submissions', body).then(function (r) {
    if (!r.ok) { notice('Not tested: ' + ((r.error || {}).message || 'error'), 'bad'); return; }
    loadBoard();
  });
}
function submitToBoard() {
  var d = B.data || {}, name = document.getElementById('qcl-bname');
  api('POST', '/api/publications', { design: S.branch, board: B.board, visibility: B.vis,
                                     display_name: name ? name.value : null }).then(function (r) {
    if (!r.ok) { notice('Not submitted: ' + ((r.error || {}).message || 'error'), 'bad'); return; }
    notice('Submitting ' + ((d.design || {}).name || 'the design') + ' to ' + ((d.board || {}).title || 'the board') +
           ' as ' + (r.data.credit || 'you') + '. The server grades it again, then it appears on the leaderboard.');
    loadBoard(); loadConvSoon();
  });
}
function confirmPublication(pid, fromCard) {
  api('POST', '/api/publications/' + encodeURIComponent(pid) + '/confirm', {}).then(function (r) {
    if (!r.ok) { notice('Not submitted: ' + ((r.error || {}).message || 'error'), 'bad'); return; }
    notice('Submitting as ' + (r.data.credit || 'you') + '.');
    loadBoard(); loadConvSoon();
  });
}
function declinePublication(pid) {
  api('POST', '/api/publications/' + encodeURIComponent(pid) + '/decline', {}).then(function () { loadBoard(); loadConvSoon(); });
}
function newFromStarter() {
  var bd = (B.data || {}).board || {}, st = bd.starter;
  if (!st || !st.generator) return;
  saveAsDraft().then(function (made) {
    if (!made) return;
    return switchDraft(made.name).then(function () {
      return api('POST', '/api/change-sets', { branch: made.name, expected_revision: S.rev, request_id: rid('starter'), mode: 'apply',
                                               summary: 'start from the ' + bd.title + ' board\'s starting machine',
                                               operations: [{ type: 'construct', generator: st.generator, params: st.params || {},
                                                              name: st.name || 'design' }] });
    }).then(function (c) {
      if (c && !c.ok) notice('Not started: ' + ((c.error || {}).message || 'error'), 'bad');
      refreshHead(true); loadBoard();
    });
  });
}
// an entry under rules of its own (or with physics numbers the board lacks), in a few words
function ownNote(c) {
  if (!c || c.board) return '';
  var r = c.rules || {}, p = c.physics || {}, bits = [];
  if (r.declared) bits.push('rules: ' + (r.set || 'its own'));
  if ((r.drops || []).length) bits.push('drops ' + r.drops.join(', '));
  if ((r.replaces || []).length) bits.push('rewrites ' + r.replaces.join(', '));
  if ((r.adds || []).length) bits.push('adds ' + r.adds.join(', '));
  if (!r.declared && (r.breaks || []).length) bits.push('breaks ' + r.breaks.join(', '));
  if ((p.added || []).length) bits.push('own physics: ' + p.added.map(function (x) {
    return x.replace(/^primitives\./, '').replace('.curve_by_degree.', ' degree '); }).join(', '));
  return bits.join(' · ');
}
// the rule sets a design can be tested and entered under: the board's, the website's, the workspace's
function rulesPick() {
  var cat = B.catalog || {}, opts = [h('option', { value: '', text: 'The board\'s rules' })];
  (cat.shipped || []).forEach(function (x) {
    if (x.name !== cat.board) opts.push(h('option', { value: x.name, text: x.name + ' · ' + (x.title || '') })); });
  (cat.workspace || []).forEach(function (x) {
    opts.push(h('option', { value: x.file, text: x.file + (x.error ? ' (cannot be read)' : x.title ? ' · ' + x.title : ''),
                            disabled: x.error ? 'disabled' : null, title: x.error || '' })); });
  opts.forEach(function (o) { if (o.value === B.rules) o.selected = true; });
  return h('select', { id: 'qcl-brules', cls: 'qcl-sel',
                       title: 'the rule set the design is tested and entered under: the board\'s own, a set the website ships, or a .rules file in this workspace (rules/). An entry under rules other than the board\'s is listed with every entry, tagged, behind the board\'s own ranking',
                       on: { change: function (e) { B.rules = e.target.value; } } }, opts);
}
// one request to publish, as the panel and the chat card both say it
function pubLine(p) {
  var o = p.official || {};
  if (p.state === 'testing') return 'Testing it on the board first…';
  if (p.state === 'test_failed') return 'Did not pass the test: ' + (p.error || 'see the report');
  if (p.state === 'awaiting_person') return p.signed_in ? 'Passed the test. Waiting for you to submit it as ' + p.credit + '.'
                                                        : 'Passed the test. Sign in to qccd.academy to submit it under your name.';
  if (p.state === 'uploading') return 'Uploading…';
  if (p.state === 'declined') return 'Not submitted.';
  if (p.state === 'failed') return 'Not submitted: ' + (p.error || 'no reason given');
  if (o.unreachable && !o.status) return 'Uploaded; the server cannot be reached to say more right now.';
  if (o.status === 'eligible') return p.visibility === 'private' ? 'Graded eligible by the server (private: not on the leaderboard).'
    : (o.rank ? 'On the leaderboard: #' + o.rank + ' of ' + o.of : 'Graded eligible by the server') +
      (typeof o.rank_value === 'number' ? ' · ' + (o.rank_by ? o.rank_by + ' ' : '') + fmtVal(o.rank_value, o.unit) : '') +
      (o.by ? ' · by ' + o.by : '');
  if (o.status === 'ineligible') return 'The server graded it not eligible' + ((o.reasons || []).length ? ': ' + o.reasons.join('; ') : '') + '.';
  return 'Submitted as ' + (o.by || p.credit || 'you') + '. The server is grading it…';
}
function pubActions(p) {
  if (p.state !== 'awaiting_person') return [];
  if (!p.signed_in) return [btn('Sign in to qccd.academy', signIn, 'pri', 'your name is shown with what you submit'),
                           btn('Not now', function () { declinePublication(p.publication_id); }, 'qcl-link')];
  return [btn('Submit as ' + p.credit, function () { confirmPublication(p.publication_id); }, 'pri',
              'upload exactly this graded design to qccd.academy; the server grades it again'),
          btn('Not now', function () { declinePublication(p.publication_id); }, 'qcl-link')];
}
function renderBoard() {
  var old = document.getElementById('qcl-board');
  if (!B.open) { if (old) old.remove(); return; }
  var d = B.data || {}, bd = d.board, acct = d.account || {};
  var panel = h('div', { id: 'qcl-board', 'data-qccd-private': '1', role: 'dialog', 'aria-label': 'Leaderboard' });
  panel.appendChild(h('div', { cls: 'qcl-bhead' }, [h('b', { text: 'Leaderboard' }),
    h('span', { cls: 'qcl-note', text: bd ? 'qccd.academy, live' : 'pick a board' }), h('span', { cls: 'qcl-sp' }),
    btn('×', closeBoard, 'qcl-x', 'close the Leaderboard panel')]));
  var body = h('div', { cls: 'qcl-bbody' });
  panel.appendChild(body);
  if (d.error) body.appendChild(h('div', { cls: 'qcl-warnbox', text: d.error }));
  var boards = d.boards || [];
  // the board: a picker over the boards qccd.academy ranks
  var pick = h('select', { id: 'qcl-bpick', cls: 'qcl-sel', title: 'the leaderboard (a circuit and what it ranks)',
                           on: { change: function (e) { B.board = e.target.value || null; B.name = null; B.data = Object.assign({}, B.data, { board: null }); loadBoard(); } } },
               [h('option', { value: '', text: 'Choose a board…' })].concat(boards.map(function (x) {
                 var o = h('option', { value: x.id, text: x.title + (x.on_server ? '' : ' (not on qccd.academy yet)') });
                 if (bd && x.id === bd.id) o.selected = true;
                 return o; })));
  body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Board' }), pick]));
  if (!bd) {
    if (!boards.length && B.loading) body.appendChild(h('div', { cls: 'qcl-note', text: 'Loading the boards…' }));
    boards.forEach(function (x) {
      body.appendChild(h('button', { cls: 'qcl-bpickrow', type: 'button', on: { click: function () { B.board = x.id; loadBoard(); } } }, [
        h('b', { text: x.title }), h('span', { cls: 'qcl-note', text: ' ranked by ' + x.rank_by + (x.on_server ? '' : ' · not on qccd.academy yet') })]));
    });
    if (d.server_error) body.appendChild(h('div', { cls: 'qcl-note', text: 'qccd.academy did not answer: ' + d.server_error }));
    swapBoard(old, panel);
    return;
  }
  body.appendChild(h('div', { cls: 'qcl-bdesc', text: bd.description || '' }));
  body.appendChild(h('div', { cls: 'qcl-note', text: 'Ranked by ' + bd.rank_by + (bd.unit ? ' (' + bd.unit + ')' : '') + ', ' +
    (bd.better === 'high' ? 'higher' : 'lower') + ' is better.' }));
  if (!bd.on_server) body.appendChild(h('div', { cls: 'qcl-warnbox', text: 'qccd.academy does not rank this board yet: you can test on it here, but not submit.' }));
  else if (!bd.same_edition) body.appendChild(h('div', { cls: 'qcl-warnbox', text: 'qccd.academy ranks another edition of this board: update QCCD to submit to it.' }));

  // 1. your design, tested on the board
  var t = d.test, des = d.design || {};
  body.appendChild(h('div', { cls: 'qcl-bsec', text: '1 · Your design' }));
  body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Design' }),
    h('b', { text: des.name || draftName(S.branch) }), h('span', { cls: 'qcl-note', text: 'r' + (des.revision !== undefined ? des.revision : '?') + ' · switch designs in the chat\'s design menu' })]));
  // the native gate set Test on this board compiles the board's circuit to (the same choice as the Results tab's)
  body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Gate set' }), gateSetPick('qcl-bgateset')]));
  var line, cls = '';
  if (!t) line = 'Not tested on this board yet.';
  else if (t.state === 'running') { line = 'Testing: ' + (t.progress || 'compiling the board\'s circuit onto the design') + '…'; cls = 'busy'; }
  else if (t.eligible) {
    line = 'Passed every check' + (t.rules ? ' under ' + t.rules.name : '') + ', ' + gateSetWords(t.gate_set) + ': ' + fmtVal(t.value, t.unit) +
      (t.would_rank ? ' · would place #' + t.would_rank + ' of ' + t.of + ' on the official board' : '');
    if (t.listed_with === 'all') line += ' · listed with every entry, not among the board\'s own (' + ownNote(t.conformance) + ')';
    cls = 'ok';
  } else { line = 'Did not pass' + (t.rules ? ' under ' + t.rules.name : '') + ', ' + gateSetWords(t.gate_set) + ((t.reasons || []).length ? ': ' + t.reasons.join('; ') : '') + '.'; cls = 'bad'; }
  body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Rules' }), rulesPick()]));
  body.appendChild(h('div', { id: 'qcl-btest', cls: 'qcl-bstatus ' + cls, text: line }));
  body.appendChild(h('div', { cls: 'qcl-row' }, [
    btn(t && t.state !== 'running' ? 'Test again' : 'Test on this board', testOnBoard, t && t.eligible ? '' : 'pri',
        'compile this board\'s circuit onto the design with the reference compiler, and grade it with every check the server runs (rules, the Lean certificate, semantics)'),
    bd.starter && bd.starter.generator ? btn('New design from the board\'s starting machine', newFromStarter, 'qcl-link',
        'a new design (you name it) holding a machine that passes this board: ' + bd.starter.generator) : null]));
  if (t && t.state === 'running') body.lastChild.firstChild.disabled = true;

  // 2. submit, signed in
  body.appendChild(h('div', { cls: 'qcl-bsec', text: '2 · Submit to qccd.academy' }));
  if (acct.signed_in) {
    body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Signed in' }), h('b', { text: acct.name }),
      btn('Sign out', signOut, 'qcl-link')]));
    body.appendChild(h('div', { cls: 'qcl-note', text: 'The leaderboard shows this name with what you submit.' }));
  } else if (acct.signin) {
    body.appendChild(h('div', { cls: 'qcl-bstatus busy', text: 'Waiting for you to press Allow on qccd.academy (the page shows ' +
                               acct.signin.code + ')…' }));
    body.appendChild(h('div', { cls: 'qcl-row' }, [btn('Open the page again', function () { window.open(acct.signin.verify_url, '_blank', 'noopener'); }, 'qcl-link'),
      btn('Cancel', function () { api('POST', '/api/account/signin/cancel', {}).then(loadBoard); }, 'qcl-link')]));
  } else {
    body.appendChild(h('div', { cls: 'qcl-note', text: (acct.problem ? acct.problem + '. ' : '') +
      'Submitting needs your qccd.academy account: the leaderboard credits each design to the person who submitted it. ' +
      'Sign in on the site; your password never passes through this computer.' + ((acct.last_signin || {}).state === 'denied' ? ' (The last sign-in was not allowed.)' : '') }));
    body.appendChild(h('div', { cls: 'qcl-row' }, [btn('Sign in to qccd.academy', signIn, 'pri', 'opens qccd.academy: sign in there and press Allow')]));
  }
  var passed = !!(t && t.eligible), can = passed && acct.signed_in && bd.on_server && bd.same_edition;
  if (B.name === null) B.name = des.name || '';
  var nameIn = h('input', { id: 'qcl-bname', cls: 'qcl-in', type: 'text', maxlength: '80', value: B.name,
                            title: 'the name shown on the leaderboard: anything you like (default: the design\'s own name)',
                            on: { input: function (e) { B.name = e.target.value; } } });
  var vis = h('select', { cls: 'qcl-sel', title: 'public: on the leaderboard with your name; private: graded, only you see it',
                          on: { change: function (e) { B.vis = e.target.value; } } },
              [['public', 'public, on the leaderboard'], ['private', 'private, only you']].map(function (o) {
                var x = h('option', { value: o[0], text: o[1] }); if (o[0] === B.vis) x.selected = true; return x; }));
  body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Shown as' }), nameIn, vis]));
  var sent = t && t.publication;
  var why = !passed ? 'Test the design on this board first: only a design that passes can be submitted.'
          : sent ? (sent.state === 'awaiting_person' ? 'The agent already asked to submit it: answer below.'
                                                     : 'Submitted. Change the design and test it again to submit a new version.')
          : !acct.signed_in ? 'Sign in first.' : !bd.on_server || !bd.same_edition ? 'qccd.academy cannot take this board yet.' : '';
  if (sent) can = false;
  var sb = btn(sent && sent.state !== 'awaiting_person' ? 'Submitted' : (acct.signed_in ? 'Submit as ' + acct.name : 'Submit'), submitToBoard,
               'pri qcl-bsubmit', why || 'upload exactly this graded design; the server grades it again, then lists it');
  sb.id = 'qcl-bsubmit';
  if (!can) sb.disabled = true;
  body.appendChild(h('div', { cls: 'qcl-row' }, [sb, why ? h('span', { cls: 'qcl-note', text: why }) : null]));
  (d.publications || []).slice(0, 6).forEach(function (p) {
    body.appendChild(h('div', { cls: 'qcl-bpub ' + p.state, 'data-publication': p.publication_id }, [
      h('div', {}, [h('b', { text: p.display_name || p.design }), h('span', { cls: 'qcl-note', text: ' · ' + fmtDay(p.created_at) +
        (p.requested_by === 'agent' ? ' · asked by the agent' : '') })]),
      h('div', { cls: 'qcl-note', text: pubLine(p) }), h('div', { cls: 'qcl-row' }, pubActions(p))]));
  });

  // 3. the official ranking, live
  var off = d.official || {}, rows = off.rows || [];
  var mine = {}; (d.publications || []).forEach(function (p) { if ((p.official || {}).submission_id) mine[p.official.submission_id] = true; });
  body.appendChild(h('div', { cls: 'qcl-bsec', text: '3 · The official ranking' }));
  var cnt = off.counts || {}, others = (cnt.all || 0) - (cnt.board || 0);
  if (others > 0 || B.rulesView === 'all') {
    var rv = h('select', { id: 'qcl-brview', cls: 'qcl-sel', title: 'which entries: those that keep the board\'s rules, or every entry, each under the rules it declared',
                           on: { change: function (e) { B.rulesView = e.target.value; loadBoard(); } } },
               [['board', 'the board\'s rules (' + (cnt.board || 0) + ')'], ['all', 'any rules, each tagged (' + (cnt.all || 0) + ')']].map(function (o) {
                 var x = h('option', { value: o[0], text: o[1] }); if (o[0] === B.rulesView) x.selected = true; return x; }));
    body.appendChild(h('div', { cls: 'qcl-row' }, [h('span', { cls: 'qcl-blabel', text: 'Rules' }), rv]));
  }
  if (off.error) body.appendChild(h('div', { cls: 'qcl-note', text: 'qccd.academy did not answer: ' + off.error }));
  else if (!rows.length) body.appendChild(h('div', { cls: 'qcl-note', text: 'Nobody has submitted to this board yet: the first eligible design is #1.' }));
  else {
    var tb = h('table', { cls: 'qcl-btable' }, [h('tr', {}, ['#', 'design', 'by', 'gate set', bd.rank_by, 'date'].map(function (c) { return h('th', { text: c }); }))]);
    rows.forEach(function (r, i) {
      var own = ownNote(r.conformance);
      tb.appendChild(h('tr', { cls: mine[r.id] ? 'mine' : '' }, [h('td', { text: String(i + 1) }),
        h('td', { text: (r.display_name || '–') + (own ? ' (own rules)' : ''), title: own }),
        h('td', { text: r.by || '–' }), h('td', { 'data-gate-set': r.gate_set || 'ms', text: gateSetWords(r.gate_set).replace(/^gate set /, '') }),
        h('td', { cls: 'n', text: fmtVal(r.rank_value) }), h('td', { text: fmtDay(r.created_at) })]));
    });
    body.appendChild(tb);
  }
  var site = String(d.server || '').replace(/\/official\/?$/, '');
  body.appendChild(h('div', { cls: 'qcl-note' }, [h('a', { href: site + '/board/#' + String(bd.id).split('@')[0], target: '_blank', rel: 'noopener',
                                                          text: 'This board on qccd.academy, with the study\'s own entries ↗' })]));
  swapBoard(old, panel);
}
function swapBoard(old, panel) {
  var keep = old ? old.querySelector('.qcl-bbody') : null, top = keep ? keep.scrollTop : 0;
  var focus = document.activeElement && document.activeElement.id === 'qcl-bname';
  if (old) old.replaceWith(panel); else document.body.appendChild(panel);
  var nb = panel.querySelector('.qcl-bbody'); if (nb) nb.scrollTop = top;
  if (focus) { var i = document.getElementById('qcl-bname'); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }
}
function publicationCard(it) {
  var st = it.state, ok = st === 'uploaded' && (it.official || {}).status === 'eligible';
  var bad = st === 'failed' || st === 'test_failed' || (it.official || {}).status === 'ineligible';
  return h('div', { cls: 'qcl-card pub ' + (ok ? 'ok' : bad ? 'bad' : 'busy'), 'data-publication': it.publication_id }, [
    h('div', { cls: 'qcl-card-t', text: (it.design || 'The design') + ' to the ' + (it.board || '') + ' leaderboard' +
                                       (it.credit ? ', as ' + it.credit : '') }),
    h('div', { cls: 'qcl-card-s', text: pubLine(it) }),
    h('div', { cls: 'qcl-row' }, pubActions(it).concat([PAGE ? null : btn('Leaderboard', function () { openBoard(it.board_id); }, 'qcl-link')]))]);
}
// a Goal 3 task the agent started: it waits here for the person to sign in (only they can), then
// follows itself from the claim to the server's record
function taskCard(it) {
  var busy = it.status === 'queued' || it.status === 'running', ok = it.status === 'succeeded';
  var s = it.signin, line, acts = [];
  if (busy && s && s.signed_in) line = 'Signed in as ' + (s.name || 'you') + ': starting the task…';
  else if (busy && s && s.pending) {
    line = 'Waiting for you to press Allow on qccd.academy (the page shows ' + s.pending.code + '). The task starts by itself once you do.';
    acts.push(btn('Open the page again', function () { window.open(s.pending.verify_url, '_blank', 'noopener'); }, 'qcl-link'));
  } else if (busy && s) {
    line = 'Goal 3 results are credited to your qccd.academy account, and this computer is not signed in. ' +
           'Sign in once (press Allow on qccd.academy); the task then starts by itself.';
    acts.push(btn('Sign in to qccd.academy', signIn, 'pri', 'opens qccd.academy: sign in there and press Allow; your password never passes through this computer'));
  } else line = busy ? (it.progress || 'waiting for a worker') + '…' : (it.summary || it.status);
  if (busy) acts.push(btn('Cancel', function () {
    api('POST', '/api/jobs/' + encodeURIComponent(it.job_id) + '/cancel', {}).then(function () { loadConvSoon(); });
  }, 'qcl-link'));
  return h('div', { cls: 'qcl-card task ' + (ok ? 'ok' : busy ? 'busy' : 'bad'), 'data-job': it.job_id }, [
    h('div', { cls: 'qcl-card-t', text: 'Goal 3 task' }),
    h('div', { cls: 'qcl-card-s', text: line }),
    (it.lines || []).length ? h('div', { cls: 'qcl-card-s qcl-mono', text: it.lines.join('\n') }) : null,
    acts.length ? h('div', { cls: 'qcl-row' }, acts) : null]);
}

// ------------------------------------------------------------------ chat (the default view)
//
// One conversation, like talking to a colleague: the person's messages, the agent's own
// messages, a typing indicator while it works, and small cards for what it DID (a change
// with Undo, a run with its time, a side-by-side comparison).  One box to write in; the
// current selection goes with the message; "+" points at things (lasso, point, arrow,
// sketch, show an edit) or locks parts.  Sessions, deliveries, threads, activity and
// results are the debug view (the "..." menu).  If no agent is connected, sending starts
// a conversation with the agent the person chose, or the one installed (agentChoice).
function agentSession() {
  return S.sessions.filter(function (x) { return x.id === S.target; })[0] || null;
}
function shortName(n) {
  n = String(n || 'Agent');
  if (/^agent:/.test(n)) return 'Agent';                 // an agent without a named session
  if (/codex/i.test(n)) return 'Codex';
  if (/claude/i.test(n)) return 'Claude';
  if (/cursor/i.test(n)) return 'Cursor';
  return n;
}
function isWorking() { return S.working.some(function (w) { return w.state === 'working'; }); }
function draftName(n) {
  // what the person calls the design (its title), else the main design / its short name
  var b = (S.branches || []).filter(function (x) { return x.name === n; })[0];
  if (b && b.display) return b.display;
  return n === 'main' ? 'Main design' : String(n).replace(/^cand\//, '');
}

function buildChat() {
  var min = localGet('qccd.live.min') === '1';
  var ta = h('textarea', { id: 'qcl-text', cls: 'qcl-input', rows: '1', placeholder: 'Message the agent…',
                           'aria-label': 'message the agent' });
  ta.value = S.textCache || '';
  ta.addEventListener('input', function () {
    S.textCache = ta.value; grow(ta); renderSendButton(); chatDraftSoon();
    if (ta.value.trim()) warmOnTyping();
  });
  ta.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); chatSend(); }
  });
  var dock = h('div', { id: 'qcl-dock', cls: 'qcl-chat' + (min ? ' qcl-min' : '') }, [
    h('div', { cls: 'qcl-head' }, [
      h('span', { id: 'qcl-live', cls: 'qcl-dot' }),
      h('b', { id: 'qcl-who', text: 'Agent' }),
      h('button', { id: 'qcl-model', cls: 'qcl-btn qcl-modelbtn', title: 'the model and how hard it thinks',
                    on: { click: function (e) { e.stopPropagation(); toggleMenu('model'); } } }),
      PAGE ? h('span', { id: 'qcl-sub', cls: 'qcl-sub' }) : null,
      h('span', { cls: 'qcl-sp' }),
      PAGE ? null : h('select', { id: 'qcl-draft', cls: 'qcl-draftsel', title: 'the design you are working on',
                                  'aria-label': 'design', on: { change: onDraftPick } }),
      h('button', { id: 'qcl-chats', cls: 'qcl-btn qcl-chatsbtn', text: 'Chats',
                    title: 'your conversations: start a new one, go back to an earlier one, rename or delete',
                    on: { click: function (e) { e.stopPropagation(); closeMenu(); toggleChats(); } } }),
      h('button', { id: 'qcl-more', cls: 'qcl-btn qcl-icon', text: '⋯', title: 'more',
                    on: { click: function (e) { e.stopPropagation(); toggleMenu('more'); } } }),
      h('button', { cls: 'qcl-btn qcl-icon', text: '–', title: 'minimise', on: { click: function () {
        dock.classList.toggle('qcl-min'); localSet('qccd.live.min', dock.classList.contains('qcl-min') ? '1' : '0');
        if (CFG.framed) toParent({ qccd: 'size', min: dock.classList.contains('qcl-min') }); } } })
    ]),
    PAGE ? null : h('div', { id: 'qcl-sub', cls: 'qcl-sub qcl-subline' }),
    h('div', { id: 'qcl-conv', cls: 'qcl-conv', 'aria-live': 'polite' }),
    h('div', { cls: 'qcl-composer' }, [
      h('div', { id: 'qcl-chips', cls: 'qcl-chips' }),
      ta,
      h('div', { cls: 'qcl-cbar' }, [
        h('button', { id: 'qcl-plus', cls: 'qcl-btn qcl-icon', text: '+',
                      title: PAGE ? 'point at something on the page' :
                             'point at something (lasso, point, arrow, sketch), show an edit, or lock parts',
                      on: { click: function (e) { e.stopPropagation(); toggleMenu('plus'); } } }),
        h('span', { id: 'qcl-tip', cls: 'qcl-note' }),
        h('span', { cls: 'qcl-sp' }),
        h('button', { id: 'qcl-send', cls: 'qcl-btn pri qcl-send', text: 'Send', on: { click: function () {
          if (isWorking() && !ta.value.trim()) chatStop(); else chatSend(); } } })
      ])
    ])
  ]);
  if (CFG.framed) toParent({ qccd: 'size', min: min });   // the page remembers its own, which may differ
  dock.appendChild(h('div', { cls: 'qcl-grip', title: 'drag to resize' }));
  document.body.appendChild(dock);
  movable(dock);
  renderConv(); renderChips(); renderChatHead(); renderDrafts();
}
// the chat moves out of the way: drag its header; resize it from the corner.  In a website page
// the chat is a frame, and the page moves the frame (mirror.js).
function movable(dock) {
  var head = dock.querySelector('.qcl-head'), grip = dock.querySelector('.qcl-grip');
  if (!CFG.framed) {
    try { var r = JSON.parse(localGet('qccd.dock.rect') || 'null');
          if (r && r.x >= 0 && r.y >= 0 && r.x < innerWidth - 80 && r.y < innerHeight - 40) place(r); } catch (e) { /* none */ }
  }
  // the Debug panel opens at the right edge: the chat steps left of it while it is open (pageact.js)
  var clear = !CFG.framed && window.QCCD_PAGE && QCCD_PAGE.keepClearOfDebug ? QCCD_PAGE.keepClearOfDebug(dock)
                                                                           : { placed: function () {}, fit: function () {} };
  function place(r) {
    dock.style.left = r.x + 'px'; dock.style.top = r.y + 'px'; dock.style.right = 'auto'; dock.style.bottom = 'auto';
    // less than the corner allows (300 x 220) is a folded header's size, which older code saved: not the person's
    if (r.w >= 300) dock.style.width = r.w + 'px';
    if (r.h >= 220) { dock.style.height = r.h + 'px'; dock.style.maxHeight = 'none'; }
  }
  function drag(el, onDelta) {
    el.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || (e.target.closest && e.target.closest('button, select, input, textarea, a'))) return;
      e.preventDefault();
      var x0 = e.screenX, y0 = e.screenY;
      el.setPointerCapture(e.pointerId);
      function mv(ev) { onDelta(ev.screenX - x0, ev.screenY - y0); x0 = ev.screenX; y0 = ev.screenY; }
      function up() { el.removeEventListener('pointermove', mv); el.removeEventListener('pointerup', up);
                      el.removeEventListener('pointercancel', up); if (CFG.framed) toParent({ qccd: 'moved' }); else { clear.placed(); save(); } }
      el.addEventListener('pointermove', mv); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
    });
  }
  function save() {
    // folded, the dock is only its header: keep the size the person gave the open chat
    var r = dock.getBoundingClientRect(), folded = dock.classList.contains('qcl-min');
    localSet('qccd.dock.rect', J({ x: Math.round(r.left), y: Math.round(r.top),
                                   w: folded ? Math.round(parseFloat(dock.style.width)) || 0 : Math.round(r.width),
                                   h: folded ? Math.round(parseFloat(dock.style.height)) || 0 : Math.round(r.height) }));
  }
  drag(head, function (dx, dy) {
    if (CFG.framed) { toParent({ qccd: 'move', dx: dx, dy: dy }); return; }
    var r = dock.getBoundingClientRect();
    place({ x: Math.max(0, Math.min(innerWidth - 80, r.left + dx)), y: Math.max(0, Math.min(innerHeight - 40, r.top + dy)) });
  });
  drag(grip, function (dx, dy) {
    if (CFG.framed) { toParent({ qccd: 'resize', dw: dx, dh: dy }); return; }
    var r = dock.getBoundingClientRect();
    place({ x: r.left, y: r.top, w: Math.max(300, r.width + dx), h: Math.max(220, r.height + dy) });
  });
  head.addEventListener('dblclick', function (e) {
    if (e.target.closest && e.target.closest('button, select')) return;
    if (CFG.framed) { toParent({ qccd: 'home' }); return; }
    localSet('qccd.dock.rect', ''); dock.style.cssText = '';
    clear.placed(); clear.fit();
  });
}
document.addEventListener('click', function () { closeMenu(); });
function grow(ta) { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 160) + 'px'; }
function tip(t) { var e = document.getElementById('qcl-tip'); if (e) e.textContent = t || ''; }

function closeMenu() { var m = document.getElementById('qcl-menu'); if (m) m.remove(); }
function toggleMenu(which) {
  var had = document.getElementById('qcl-menu');
  closeMenu();
  if (had && had.getAttribute('data-which') === which) return;
  var s = agentSession();
  if (which === 'model') return modelMenu();
  var items = PAGE ? (which === 'plus' ? [
      ['Point at something on the page', pickOnPage],
      [S.selOff ? 'Send the text you selected on the page with the message' : 'Do not send the selected text',
       function () { S.selOff = !S.selOff; renderChips(); }]
    ] : [
      [(animateRuns() ? '✓ ' : '') + 'Play runs as animations (off: open them at the result)', function () {
        localSet('qccd.runs.animate', animateRuns() ? '0' : '1');
        notice(animateRuns() ? 'Runs open playing.' : 'Runs open at their result, without the animation.'); }],
      S.codex ? ['New conversation with Codex', function () { newChat('codex'); }] : null,
      S.claude ? ['New conversation with Claude', function () { newChat('claude'); }] : null,
      S.cursorAgent ? ['New conversation with Cursor', function () { newChat('cursor'); }] : null,
      s ? ['Stop the agent', chatStop] : null,
      filesItem(),
      null,
      ['Open your Studio (the design you work on)', function () { goTo('/studio'); }],
      ['Trace: what the agent did, step by step', openTrace],
      ['Debug view (sessions, threads, activity, results)', function () { setDebug(true); }]
    ]) : which === 'plus' ? [
      ['Lasso a region', function () { setTool('lasso'); }],
      ['Point at a place', function () { setTool('point'); }],
      ['Draw an arrow', function () { setTool('arrow'); }],
      ['Sketch freehand', function () { setTool('stroke'); }],
      [!S.demo ? 'Show an edit (make it by hand, then ask)' : (S.demo.after === undefined ? 'Done showing the edit'
                                                                                          : 'Forget the shown edit'), demoToggle],
      null,
      ['Lock the selected parts (nobody may change them)', function () { protect(selectionKeys()); }],
      ['Unlock the selected parts', function () { unprotect(selectionKeys()); }]
    ] : [
      [(S.follow ? '✓ ' : '') + 'Follow the agent (move the view when it shows something)', function () {
        QCCD_LIVE.setFollow(!S.follow); }],
      [(animateRuns() ? '✓ ' : '') + 'Play runs as animations (off: open them at the result)', function () {
        localSet('qccd.runs.animate', animateRuns() ? '0' : '1');
        notice(animateRuns() ? 'Runs open playing.' : 'Runs open at their result, without the animation.'); }],
      S.codex ? ['New conversation with Codex', function () { newChat('codex'); }] : null,
      S.claude ? ['New conversation with Claude', function () { newChat('claude'); }] : null,
      S.cursorAgent ? ['New conversation with Cursor', function () { newChat('cursor'); }] : null,
      s ? ['Stop the agent', chatStop] : null,
      filesItem(),
      null,
      CFG.web_url ? ['Open the website with this agent', function () { window.open(CFG.web_url, '_blank', 'noopener'); }] : null,
      CFG.mode === 'run' || CFG.mode === 'compare' ? ['Back to your Studio (the design)', function () { goTo('/studio'); }] : null,
      ['Trace: what the agent did, step by step', openTrace],
      ['Debug view (sessions, threads, activity, results)', function () { setDebug(true); }]
    ];
  var m = h('div', { id: 'qcl-menu', cls: 'qcl-menu ' + (which === 'plus' ? 'up' : 'down'), 'data-which': which,
                     on: { click: function (e) { e.stopPropagation(); } } });
  items.forEach(function (it) {
    if (it === null) { m.appendChild(h('div', { cls: 'qcl-sep' })); return; }
    if (!it) return;
    m.appendChild(h('button', { cls: 'qcl-mi', text: it[0], on: { click: function () { closeMenu(); it[1](); } } }));
  });
  document.getElementById('qcl-dock').appendChild(m);
}
function demoToggle() {
  if (!S.demo) { S.demo = { before: S.rev }; tip('Make the edit by hand now, then choose "Done showing the edit" under +.'); }
  else if (S.demo.after === undefined) { S.demo.after = S.rev; S.demo.targets = selectionKeys(); tip(''); }
  else { S.demo = null; tip(''); }
  renderChips();
}

// what goes with the next message
function renderChips() {
  var box = document.getElementById('qcl-chips');
  if (!box) return;
  while (box.firstChild) box.removeChild(box.firstChild);
  var sel = selectionKeys();
  S.lastSel = sel.join(',');
  var quote = PAGE && S.page && S.page.selection;
  if (quote && !S.selOff) {
    box.appendChild(chipX('“' + (quote.length > 60 ? quote.slice(0, 58) + '…' : quote) + '”',
                          function () { S.selOff = true; renderChips(); }, 'the text you selected on the page goes with your message'));
  }
  if (sel.length && !S.selOff) {
    box.appendChild(chipX(sel.length === 1 ? sel[0].replace(/^[a-z]+:/, '') + ' (selected)' : sel.length + ' selected parts',
                          function () { S.selOff = true; renderChips(); }, 'the current selection goes with your message'));
  }
  S.anchors.forEach(function (a, i) {
    box.appendChild(chipX(anchorText(a), function () { S.anchors.splice(i, 1); paintOverlay(); renderChips(); }));
  });
  S.sketches.forEach(function (sk, i) {
    box.appendChild(chipX(sk.kind === 'stroke' ? 'sketch' : sk.kind, function () { S.sketches.splice(i, 1); paintOverlay(); renderChips(); }));
  });
  if (S.demo) {
    box.appendChild(chipX(S.demo.after === undefined ? 'showing an edit: make it now' : 'edit shown: r' + S.demo.before + ' → r' + S.demo.after,
                          function () { S.demo = null; renderChips(); }));
  }
  if (S.tool) tip({ lasso: 'Draw around a region on the canvas. Esc cancels.', point: 'Click a place on the canvas.',
                    arrow: 'Drag an arrow on the canvas.', stroke: 'Sketch on the canvas.', pick: 'Click anything.' }[S.tool] || '');
  else if (!S.demo || S.demo.after !== undefined) tip('');
  box.style.display = box.children.length ? '' : 'none';
}
function chipX(text, onX, title) {
  return h('span', { cls: 'qcl-chip', title: title || '' }, [text,
    h('button', { cls: 'qcl-x', text: '×', title: 'remove', on: { click: onX } })]);
}

// sending, starting an agent, stopping it
function chatSend(textArg) {
  var ta = document.getElementById('qcl-text');
  var text = String(textArg !== undefined ? textArg : (ta ? ta.value : '')).trim();
  if (!text) return Promise.resolve(null);
  var sel = selectionKeys(), anchors = S.anchors.slice();
  if (sel.length && !S.selOff) anchors.unshift(sel.length === 1 ? { kind: 'entity', key: sel[0] } : { kind: 'entity_group', keys: sel });
  if (PAGE && S.page && S.page.selection && !S.selOff) anchors.unshift({ kind: 'page', url: S.page.url, quote: S.page.selection });
  var wasWorking = isWorking();
  // the saved draft of this message becomes the message itself
  if (S.chatDraft.timer) { clearTimeout(S.chatDraft.timer); S.chatDraft.timer = null; }
  var draft = { key: S.chatDraft.key, id: S.chatDraft.key === convKey() ? S.chatDraft.id : null };
  S.chatDraft = { key: null, id: null, timer: null };
  S.pending = text; S.sending = true;
  if (ta) { ta.value = ''; grow(ta); }
  S.textCache = '';
  if (S.chats) toggleChats(false);
  renderConv(); renderSendButton();
  return (PAGE ? refreshPage() : Promise.resolve()).then(ensureAgent).then(function () {
    var s = agentSession();
    if (s && s.write_fence) return api('POST', '/api/sessions/' + encodeURIComponent(s.id) + '/resume', {}).then(loadSessions);
  }).then(function () {
    var s = agentSession();
    S.steer = !!(wasWorking && s && s.mode === 'appserver' && s.client === 'codex');   // a Claude or Cursor run takes the next message after it
    if (draft.id) S.draftId = draft.id;
    return send({ text: text, mode: 'apply', anchors: anchors });
  }).then(function (d) {
    S.sending = false;
    if (!d) { S.pending = null; S.chatDraft = { key: draft.key, id: draft.id, timer: null }; if (ta) { ta.value = text; grow(ta); } renderConv(); return null; }
    S.selOff = false; renderChips();
    return loadConv().then(function () { return d; });
  }, function (e) {
    // the service restarting, the agent failing to start: never lose what the person typed
    S.sending = false;
    S.chatDraft = { key: draft.key, id: draft.id, timer: null };
    S.pending = null;
    if (ta && !ta.value) { ta.value = text; grow(ta); }
    renderConv(); renderSendButton();
    notice('Not sent (' + String((e && e.message) || e).slice(0, 160) + '): your message is back in the box.', 'bad');
    return null;
  });
}
function ensureAgent() {
  // a page just opened does not know yet which conversation it is in: a message sent in that moment
  // started a second agent beside the one already running
  return (S.firstSessions || loadSessions()).then(ensureNow);
}
function ensureNow() {
  var s = agentSession();
  if (s && (s.status === 'connected' || s.mode === 'pull' || s.mode === 'channel')) return Promise.resolve(s);
  if (S.ensuring) return S.ensuring;            // one start at a time: typing began it, the send joins it
  var go;
  if (s && s.mode === 'appserver') {
    // this conversation's agent stopped (the person had left it, or the service restarted): it goes
    // on, on the same thread; if it cannot, the message starts a new conversation and says so
    go = api('POST', '/api/sessions/' + encodeURIComponent(s.id) + '/open', { view_id: S.view }).then(function (r) {
      if (r.ok && r.data && r.data.resumed !== false) return loadSessions();
      notice('That conversation could not go on here' + (r.data && r.data.why ? ' (' + r.data.why + ')' : '')
             + ', so your message starts a new one.', 'bad');
      S.newChat = true; S.target = null;
      return startAgent();
    });
  } else {
    var live = !S.newChat && !s ? S.sessions.filter(function (x) { return x.status === 'connected'; })[0] : null;
    go = live ? api('PATCH', '/api/views/' + encodeURIComponent(S.view), { target_session: live.id }).then(loadSessions)
      : startAgent();
  }
  var done = function (x) { S.ensuring = null; return x; };
  S.ensuring = go.then(done, function (e) { S.ensuring = null; throw e; });
  return S.ensuring;
}
function startAgent() {
  return (S.codex === null ? loadAgents() : Promise.resolve())
    .then(function () { var k = agentChoice(); return k ? connectAgent(k) : null; });
}
// the person started typing and no agent is connected yet: start it now, so the message does not
// wait for the agent's start-up (~9 s for Claude Code with the QCCD tools; typing takes longer)
function warmOnTyping() {
  if (S.warmed || agentSession() || S.connecting) return;
  S.warmed = true;
  ensureAgent().catch(function () { S.warmed = false; });
}
function loadAgents() {
  return api('GET', '/api/agents').then(function (r) {
    S.codex = !!(r.ok && r.data.codex_available); S.claude = !!(r.ok && r.data.claude_available);
    S.cursorAgent = !!(r.ok && r.data.cursor_available);   // not S.cursor: that is the event stream's position
    S.installed = (r.ok && r.data.installed) || [];
  });
}
// which agent the chat starts: the one the person last chose, else the one `qccd agent install`
// set up in this workspace, else whichever is on this computer
function agentChoice() {
  var pref = localGet('qccd.agent'), inst = S.installed || [];
  if (pref === 'claude' && S.claude) return 'claude';
  if (pref === 'codex' && S.codex) return 'codex';
  if (pref === 'cursor' && S.cursorAgent) return 'cursor';
  if (inst.length === 1 && S[inst[0]]) return inst[0];
  return S.codex ? 'codex' : (S.claude ? 'claude' : (S.cursorAgent ? 'cursor' : null));
}
function agentTitle(k) { return k === 'claude' ? 'Claude' : (k === 'cursor' ? 'Cursor' : 'Codex'); }
// which agent the chat is about: the connected one, else the one it will start
function agentKind() {
  var s = agentSession();
  return s ? (s.client === 'claude' || s.client === 'cursor' ? s.client : 'codex') : agentChoice();
}
// the trace viewer (trace.js), at this conversation's latest request
function openTrace() {
  var s = agentSession();
  window.open(location.origin + '/trace' + (s ? '?session=' + encodeURIComponent(s.id) : ''), '_blank', 'noopener');
}
function modelPref(kind) { try { return JSON.parse(localGet('qccd.model.' + kind) || '{}') || {}; } catch (e) { return {}; } }
function modelOf(kind) {
  var s = agentSession();
  var set = s && s.client === kind ? ((s.capabilities || {}).settings || {}) : {};
  var p = modelPref(kind);
  return { model: set.model !== undefined ? set.model : (p.model || ''), effort: set.effort !== undefined ? set.effort : (p.effort || '') };
}
function modelLabel(kind) {
  var m = modelOf(kind), cat = (S.models || {})[kind] || {}, name = '';
  (cat.models || []).forEach(function (x) { if (x.id === m.model) name = x.label; });
  return (name || (m.model ? m.model : 'default model')) + (m.effort ? ' · ' + m.effort : '');
}
function setModel(kind, change) {
  var cur = modelOf(kind), next = { model: change.model !== undefined ? change.model : cur.model,
                                    effort: change.effort !== undefined ? change.effort : cur.effort };
  localSet('qccd.model.' + kind, J(next));
  var s = agentSession();
  var done = s && s.client === kind
    ? api('POST', '/api/sessions/' + encodeURIComponent(s.id) + '/settings', next).then(function (r) {
        if (!r.ok) notice('Not changed: ' + ((r.error || {}).message || 'error'), 'bad'); return loadSessions(); })
    : Promise.resolve();
  return done.then(renderChatHead);
}
function modelMenu() {
  var kind = agentKind();
  if (!kind) { notice('No agent is installed: install Codex, Claude Code or Cursor first.'); return; }
  var go = function () {
    var cat = (S.models || {})[kind] || {}, cur = modelOf(kind);
    var m = h('div', { id: 'qcl-menu', cls: 'qcl-menu down', 'data-which': 'model', on: { click: function (e) { e.stopPropagation(); } } });
    m.appendChild(h('div', { cls: 'qcl-mh', text: agentTitle(kind) + ': model' }));
    (cat.models || []).forEach(function (x) {
      m.appendChild(h('button', { cls: 'qcl-mi', text: (x.id === cur.model ? '✓ ' : '') + x.label + (x.note ? ' — ' + x.note : ''),
                                  on: { click: function () { closeMenu(); setModel(kind, { model: x.id }); } } }));
    });
    // Cursor lists its models only when signed in: say why the list is short
    if (cat.error) m.appendChild(h('div', { cls: 'qcl-note', text: agentTitle(kind) + ' did not list its models: ' + String(cat.error).slice(0, 200) }));
    var efforts = cat.efforts || [];
    (cat.models || []).forEach(function (x) { if (x.id === cur.model && x.efforts) efforts = x.efforts; });
    if (efforts.length) {
      m.appendChild(h('div', { cls: 'qcl-sep' }));
      m.appendChild(h('div', { cls: 'qcl-mh', text: 'Thinking' }));
      [''].concat(efforts).forEach(function (e) {
        m.appendChild(h('button', { cls: 'qcl-mi', text: (e === cur.effort ? '✓ ' : '') +
                                    (e || (kind === 'claude' ? 'default (medium: fastest measured)' : 'the model\'s default')),
                                    on: { click: function () { closeMenu(); setModel(kind, { effort: e }); } } }));
      });
    }
    m.appendChild(h('div', { cls: 'qcl-note', text: 'Applies from your next message.' }));
    document.getElementById('qcl-dock').appendChild(m);
  };
  if (S.models && S.models[kind]) go();
  else api('GET', '/api/agents/models').then(function (r) { if (r.ok) S.models = r.data; go(); });
}
function connectCodex() { return connectAgent('codex'); }
function connectAgent(kind) {
  S.connecting = kind; renderChatHead(); renderConv();
  // nobody can answer an approval prompt from Studio: no agent is ever asked -- Codex runs with
  // approval `never`, Claude with `dontAsk` and no shell, Cursor headless (what needs an approval is
  // refused) with no shell -- and each changes the design only through the QCCD tools.  Files: each
  // only reads, unless the person turned on "Let the agent save files in this folder" (`files:
  // 'workspace'`: Codex's sandbox follows that setting, turn by turn); qccd_export saves either way
  var pick = modelPref(kind);
  var req = kind === 'claude' ? api('POST', '/api/sessions/claude/connect', { label: 'Claude', model: pick.model || undefined,
                                                                             effort: pick.effort || undefined })
    : kind === 'cursor' ? api('POST', '/api/sessions/cursor/connect', { label: 'Cursor', model: pick.model || undefined })
    : api('POST', '/api/sessions/codex/connect', { start_thread: true, label: 'Codex', approval_policy: 'never',
                                                   files: 'workspace',
                                                   turn_overrides: { model: pick.model || undefined, effort: pick.effort || undefined } });
  return req.then(function (r) {
    S.connecting = false;
    if (!r.ok) { notice('Could not start ' + agentTitle(kind) + ': ' + ((r.error || {}).message || 'error'), 'bad'); renderChatHead(); return null; }
    S.newChat = false;
    return api('PATCH', '/api/views/' + encodeURIComponent(S.view), { target_session: r.data.session.id }).then(loadSessions);
  });
}
function chatStop() {
  var s = agentSession();
  if (!s) return;
  var w = S.working.filter(function (x) { return x.state === 'working'; })[0];
  stopAgent(s.id, w && w.prompt_id);
}
function renderSendButton() {
  var b = document.getElementById('qcl-send'), ta = document.getElementById('qcl-text');
  if (!b || !ta) return;
  var stop = isWorking() && !ta.value.trim();
  b.textContent = stop ? 'Stop' : 'Send';
  b.className = 'qcl-btn qcl-send ' + (stop ? 'stop' : 'pri');
}
function renderChatHead() {
  var s = agentSession(), who = document.getElementById('qcl-who'), sub = document.getElementById('qcl-sub'),
      dot = document.getElementById('qcl-live');
  if (!who) return;
  who.textContent = s ? shortName(s.label || s.client) : 'Agent';
  var cb = document.getElementById('qcl-chats');
  if (cb) cb.classList.toggle('on', !!S.chats);
  var mb = document.getElementById('qcl-model'), kind = agentKind();
  if (mb) { mb.textContent = kind ? modelLabel(kind) + ' ▾' : ''; mb.style.display = kind ? '' : 'none'; }
  // a chosen model is named as its agent names it (the list comes once, on demand)
  if (kind && modelOf(kind).model && !(S.models && S.models[kind]) && !S.modelsAsked) {
    S.modelsAsked = true;
    api('GET', '/api/agents/models').then(function (r) { if (r.ok) { S.models = r.data; renderChatHead(); } });
  }
  var t, cls;
  if (S.unpaired) { t = 'not paired'; cls = 'off'; }
  else if (!S.connected) { t = 'offline: reconnecting'; cls = 'off'; }
  else if (S.connecting) { t = 'starting ' + agentTitle(S.connecting) + '…'; cls = 'busy'; }
  else if (!s) { t = agentChoice() ? agentTitle(agentChoice()) + ' starts when you send' : 'no agent connected'; cls = ''; }
  else if (isWorking()) { t = 'working…'; cls = 'busy'; }
  else if (s.write_fence) { t = 'stopped'; cls = 'off'; }
  else if (s.mode === 'pull') { t = 'checks when you ask it'; cls = 'on'; }
  else if (s.status === 'connected') { t = 'ready'; cls = 'on'; }
  else { t = s.status; cls = 'off'; }
  sub.textContent = t;
  dot.className = 'qcl-dot ' + cls;
  renderSendButton();
}

// drafts: the workspace's branches
function loadBranches() {
  return api('GET', '/api/branches').then(function (r) {
    if (!r.ok) return;
    S.branches = (r.data.branches || []).filter(function (b) { return b.name === 'main' || (b.status || 'open') === 'open'; });
    renderDrafts();
  });
}
function renderDrafts() {
  var sel = document.getElementById('qcl-draft');
  if (!sel) return;
  while (sel.firstChild) sel.removeChild(sel.firstChild);
  var names = S.branches.map(function (b) { return b.name; });
  if (names.indexOf('main') < 0) names.unshift('main');
  if (names.indexOf(S.branch) < 0) names.push(S.branch);
  names.forEach(function (n) { sel.appendChild(h('option', { value: n, text: draftName(n) })); });
  sel.appendChild(h('option', { value: '__save', text: 'Save as a new design…' }));
  sel.appendChild(h('option', { value: '__rename', text: 'Rename this design…' }));
  sel.value = S.branch;
}
function onDraftPick(e) {
  var v = e.target.value;
  if (v === '__save') { e.target.value = S.branch; saveAsDraft(); return; }
  if (v === '__rename') { e.target.value = S.branch; renameDesign(); return; }
  switchDraft(v);
}
function saveAsDraft(name) {
  name = name || window.prompt('Name the new design (anything you like):', '');
  if (!name || !String(name).trim()) return Promise.resolve(null);
  name = String(name).trim();
  return api('POST', '/api/branches', { title: name, source: S.branch }).then(function (r) {
    if (!r.ok) { notice('Not saved: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
    notice('Saved as "' + name + '". You are still on ' + draftName(S.branch) + '.');
    return loadBranches().then(function () { return r.data; });
  });
}
function renameDesign() {
  var name = window.prompt('A new name for ' + draftName(S.branch) + ':', draftName(S.branch));
  if (!name || !String(name).trim()) return Promise.resolve(null);
  return api('POST', '/api/branches/rename', { design: S.branch, title: String(name).trim() }).then(function (r) {
    if (!r.ok) { notice('Not renamed: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
    return loadBranches();
  });
}
function switchDraft(name) {
  if (!name || name === S.branch) return Promise.resolve(true);
  var t0 = Date.now();
  return new Promise(function (resolve) {
    (function waitSync() {                              // finish saving the page's edits to the old draft first
      if (S.inflight && Date.now() - t0 < 5000) { setTimeout(waitSync, 100); return; }
      sync();
      S.branch = name; S.rev = null; S.synced = null;
      api('PATCH', '/api/views/' + encodeURIComponent(S.view), { branch: name }).then(function () {
        return loadHead();
      }).then(function () { loadHistory(); renderDrafts(); renderChatHead(); if (B.open) { B.name = null; loadBoard(); } resolve(true); });
    })();
  });
}

// the conversation
function loadConvSoon() {
  if (S.convTimer) clearTimeout(S.convTimer);
  S.convTimer = setTimeout(loadConv, 200);
}
// WHICH CONVERSATION THIS CHAT SHOWS: the session its page talks to; `new` before a new chat's
// agent has started; '' for what was sent while no agent was connected
function convKey() { return S.target || (S.newChat ? 'new' : ''); }
function convMemo() { return 'qccd.conv.' + (CFG.workspace_id || ''); }
function loadConv() {
  // not before the page has decided which conversation it is in (`adopted`, in loadSessions): a new
  // tab's view starts on the service's default, and showing that first would also remember it
  if (!S.adopted) return Promise.resolve();
  var key = convKey();
  return api('GET', '/api/conversation?limit=40&session=' + encodeURIComponent(key)).then(function (r) {
    if (!r.ok || convKey() !== key) return;
    S.conv = r.data.items || [];
    S.working = r.data.working || [];
    if (!S.sending) S.pending = null;
    if (S.convFor !== key) {
      S.convFor = key; fillDraft(key, r.data.draft);
      if (key) localSet(convMemo(), key);
    }
    renderConv(); renderChatHead();
  });
}

// ------------------------------------------------------------------ conversations
// The list (Chats in the header): a new chat, every earlier conversation by its name or its first
// message, open one to go on with it, rename it, delete it (Undo brings it back).  What you were
// writing stays with its conversation: saved as you type, there again when you come back.
function loadChats() {
  return api('GET', '/api/conversations').then(function (r) {
    if (!r.ok) return;
    S.chatList = r.data.conversations || [];
    if (S.chats) renderConv();
  });
}
function toggleChats(open) {
  S.chats = open === undefined ? !S.chats : !!open;
  var dock = document.getElementById('qcl-dock');
  if (dock) dock.classList.toggle('qcl-chatlist', S.chats);
  renderConv(); renderChatHead();
  return S.chats ? loadChats() : Promise.resolve();
}
// a page opens on the conversation used last (a reload or a restart goes on with it), or on the new
// chat whose first message the person was writing
function adoptLatest() {
  return api('GET', '/api/conversations').then(function (r) {
    if (!r.ok) return loadConv();
    S.chatList = r.data.conversations || [];
    if (r.data.new_chat_draft) { S.newChat = true; return loadConv(); }
    var last = S.chatList.filter(function (c) { return c.session_id && c.status !== 'closed'; })[0];
    return last ? openChat(last.session_id) : loadConv();
  });
}
function clearComposer() {
  var ta = document.getElementById('qcl-text');
  if (ta) { ta.value = ''; grow(ta); }
  S.textCache = ''; S.chatDraft = { key: null, id: null, timer: null };
  renderSendButton();
}
function leaveConv() {
  return saveChatDraft().then(function () {
    clearComposer();
    S.conv = []; S.working = []; S.pending = null; S.convFor = null; S.warmed = false;
    toggleChats(false);
  });
}
function openChat(sid) {
  if ((sid || '') === (S.target || '') && !S.newChat) return toggleChats(false);
  S.switching++;
  return leaveConv().then(function () {
    S.newChat = false; S.target = sid || null;
    renderConv(); renderChatHead();
    var go = sid ? api('POST', '/api/sessions/' + encodeURIComponent(sid) + '/open', { view_id: S.view })
                 : api('PATCH', '/api/views/' + encodeURIComponent(S.view), { target_session: null });
    return go.then(function (r) {
      S.switching--;
      if (!r.ok) notice('Could not open that conversation: ' + ((r.error || {}).message || 'error'), 'bad');
      else if (r.data && r.data.resumed === false && r.data.why) {
        notice('You can read this conversation, but its agent cannot go on here (' + r.data.why + '). '
               + 'Your next message starts a new one.', 'bad');
      }
      return loadSessions().then(loadConv);
    });
  });
}
function newChat(kind) {
  if (kind) localSet('qccd.agent', kind);
  S.switching++;
  return leaveConv().then(function () {
    S.newChat = true; S.target = null;
    renderConv(); renderChatHead();
    return api('PATCH', '/api/views/' + encodeURIComponent(S.view), { target_session: null })
      .then(function () { S.switching--; return loadSessions(); }).then(loadConv)
      .then(function () { var ta = document.getElementById('qcl-text'); if (ta) ta.focus(); });
  });
}
function renameChat(c, title) {
  var t = title !== undefined ? title : window.prompt('A name for this conversation:', c.title);
  if (t === null || t === undefined) return Promise.resolve(null);
  return api('POST', '/api/sessions/' + encodeURIComponent(c.session_id) + '/rename', { title: t }).then(function (r) {
    if (!r.ok) notice('Not renamed: ' + ((r.error || {}).message || 'error'), 'bad');
    return loadChats();
  });
}
function deleteChat(c) {
  var cur = c.session_id === S.target;
  return api('POST', '/api/sessions/' + encodeURIComponent(c.session_id) + '/delete', {}).then(function (r) {
    if (!r.ok) { notice('Not deleted: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
    notice('Deleted "' + c.title + '".', null, { label: 'Undo', run: function () { restoreChat(c, cur); } });
    if (cur) { clearComposer(); S.newChat = true; S.target = null; S.conv = []; S.working = []; S.convFor = null; S.warmed = false; }
    return loadSessions().then(loadChats);
  });
}
function restoreChat(c, reopen) {
  return api('POST', '/api/sessions/' + encodeURIComponent(c.session_id) + '/restore', {}).then(function (r) {
    if (!r.ok) { notice('Not restored: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
    return reopen ? openChat(c.session_id) : loadChats();
  });
}
function ago(ts) {
  var s = Math.max(0, Date.now() / 1000 - (+ts || 0));
  if (s < 60) return 'just now';
  if (s < 3600) return Math.floor(s / 60) + ' min ago';
  if (s < 86400) return Math.floor(s / 3600) + ' h ago';
  if (s < 7 * 86400) return Math.floor(s / 86400) + (s < 2 * 86400 ? ' day ago' : ' days ago');
  return new Date(ts * 1000).toLocaleDateString();
}
function renderChats(box) {
  box.appendChild(h('div', { cls: 'qcl-chats-h' }, [
    h('b', { text: 'Conversations' }), h('span', { cls: 'qcl-sp' }),
    h('button', { cls: 'qcl-btn pri', text: 'New chat', title: 'start a new conversation with the agent',
                  on: { click: function () { newChat(); } } })]));
  if (!S.chatList.length) box.appendChild(h('div', { cls: 'qcl-note', text: 'No conversations yet: your first message starts one.' }));
  S.chatList.forEach(function (c) {
    var cur = !S.newChat && (c.session_id || '') === (S.target || '');
    var who = /^(codex|claude|cursor)$/.test(c.client || '') ? agentTitle(c.client) : (c.client ? shortName(c.label) : null);
    var meta = [who, c.messages + (c.messages === 1 ? ' message' : ' messages'),
                ago(c.last_at), c.working ? 'working' : null, c.draft ? 'unsent draft' : null].filter(Boolean).join(' · ');
    var acts = c.session_id ? h('span', { cls: 'qcl-chat-act' }, [
      h('button', { cls: 'qcl-btn qcl-link', text: 'Rename', on: { click: function (e) { e.stopPropagation(); renameChat(c); } } }),
      h('button', { cls: 'qcl-btn qcl-link', text: 'Delete', on: { click: function (e) { e.stopPropagation(); deleteChat(c); } } })
    ]) : null;
    box.appendChild(h('div', { cls: 'qcl-chat-row' + (cur ? ' cur' : ''), role: 'button', tabindex: '0',
                               title: cur ? 'the conversation you are in' : 'open this conversation and go on with it',
                               on: { click: function () { openChat(c.session_id); },
                                     keydown: function (e) { if (e.key === 'Enter') openChat(c.session_id); } } }, [
      h('div', { cls: 'qcl-chat-main' }, [h('div', { cls: 'qcl-chat-t', text: c.title }), h('div', { cls: 'qcl-note', text: meta })]),
      acts]));
  });
}

// the message you are writing is kept with its conversation as you type
function fillDraft(key, d) {
  S.chatDraft = { key: key, id: d ? d.prompt_id : null, timer: null };
  var ta = document.getElementById('qcl-text');
  if (!ta || S.sending || !d || !d.text || ta.value.trim()) return;
  ta.value = d.text; S.textCache = d.text; grow(ta); renderSendButton();
}
function chatDraftSoon() {
  if (S.chatDraft.timer) clearTimeout(S.chatDraft.timer);
  S.chatDraft.timer = setTimeout(function () { saveChatDraft(); }, 700);
}
function saveChatDraft(leaving) {
  var d = S.chatDraft;
  if (d.timer) { clearTimeout(d.timer); d.timer = null; }
  var ta = document.getElementById('qcl-text'), text = ta ? ta.value : '', key = convKey();
  if (d.key !== key) { d.key = key; d.id = null; }
  if (S.debug || (!d.id && !text.trim())) return Promise.resolve();
  var payload = { prompt_id: d.id || undefined, body: { text: text, draft_for: key } };
  if (leaving) {                          // the page is going away: one request that outlives it
    try { fetch('/api/prompts/draft', { method: 'POST', keepalive: true, credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json', 'X-QCCD-CSRF': S.csrf, 'X-QCCD-View': S.view },
                body: J(payload) }); } catch (e) { /* best effort */ }
    return Promise.resolve();
  }
  return api('POST', '/api/prompts/draft', payload).then(function (r) {
    if (r.ok && S.chatDraft === d && d.key === key) d.id = r.data.prompt_id;
  });
}

// what the agent may do with files in this folder: read (and save into exports/ when asked), or write
function toggleFiles() {
  var next = S.settings.agent_files === 'write' ? 'read' : 'write';
  return api('POST', '/api/settings', { agent_files: next }).then(function (r) {
    if (!r.ok) { notice('Not changed: ' + ((r.error || {}).message || 'error'), 'bad'); return null; }
    S.settings = r.data;
    notice(next === 'write'
      ? 'The agent may now create and change files in this workspace folder (never its database). From your next message.'
      : 'The agent reads files only. When you ask, it still saves a design or a run into the exports folder.');
    return r.data;
  });
}
function filesItem() {
  return [(S.settings.agent_files === 'write' ? '✓ ' : '') + 'Let the agent save files in this folder', toggleFiles];
}
function renderConv() {
  var box = document.getElementById('qcl-conv');
  if (!box) return;
  var atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  while (box.firstChild) box.removeChild(box.firstChild);
  if (S.chats) { renderChats(box); box.scrollTop = 0; return; }
  if (!S.conv.length && !S.pending && !S.connecting) { box.appendChild(emptyState()); return; }
  var lastWho = null, runs = {}, subs = {};
  S.conv.forEach(function (it) { if (it.type === 'run') runs[it.run_id] = true; });
  S.conv.forEach(function (it) {
    if (it.type === 'run_view' && runs[it.run_id]) return;
    if (it.type === 'submission' && it.submission_id) {        // its submit job and its record: one card
      if (subs[it.submission_id]) return;
      subs[it.submission_id] = true;
    }
    var n = convItem(it, lastWho);
    if (n) box.appendChild(n);
    if (it.type === 'agent') lastWho = shortName(it.author);
    else if (it.type === 'user' || it.type === 'person') lastWho = 'you';
  });
  if (S.pending) box.appendChild(h('div', { cls: 'qcl-msg you pending' }, [h('div', { cls: 'qcl-bubble' }, [txt(S.pending)])]));
  if (isWorking() || S.pending || S.connecting) {
    box.appendChild(h('div', { cls: 'qcl-typing' }, [h('i'), h('i'), h('i'), h('em', { text: ' ' + workingText() })]));
  }
  if (atBottom || !S.convScrolled) box.scrollTop = box.scrollHeight;
  S.convScrolled = true;
}
function workingText() {
  var run = S.conv.filter(function (i) { return i.type === 'run' && (i.status === 'running' || i.status === 'queued'); }).pop();
  var s = agentSession();
  if (S.connecting) return 'starting ' + agentTitle(S.connecting);
  if (S.pageDoing && Date.now() - S.pageDoing.at < 4000) return S.pageDoing.text;
  if (run) return run.progress || ('running ' + (run.program || 'a program'));
  if (!s) return isWorking() ? 'the agent is working' : (agentChoice() ? 'starting ' + agentTitle(agentChoice()) : 'waiting for an agent to connect');
  if (s.mode === 'pull') return 'waiting until you ask ' + shortName(s.label || s.client) + ' to check';
  return shortName(s.label || s.client) + ' is working';
}
function emptyState() {
  if (PAGE) return pageEmptyState();
  var ex = ['Compile and run the BB code on this design, and tell me the bottleneck',
            'Save this design as a draft called A',
            'Run the BB code on the main design and on draft A, and show them side by side'];
  var fb = B.open && B.data && B.data.board;
  if (fb) ex = ['Make a design that would place first on ' + fb.title + ', and test it on the board',
                'Why is the current #1 on ' + fb.title + ' fast? Compare it with my design',
                'Test this design on ' + fb.title + ' and submit it to the leaderboard'];
  return h('div', { cls: 'qcl-empty' }, [
    h('div', { cls: 'qcl-empty-t', text: 'Ask the agent about this design.' }),
    h('div', { cls: 'qcl-note', text: 'Select parts on the canvas and they go with your message. The agent can change the ' +
                                      'design, compile and run programs on it, and compare drafts.' })
  ].concat(ex.map(function (t) {
    return h('button', { cls: 'qcl-ex', text: t, on: { click: function () {
      var ta = document.getElementById('qcl-text'); ta.value = t; S.textCache = t; grow(ta); ta.focus(); renderSendButton(); } } });
  })));
}
function convItem(it, lastWho) {
  if (it.type === 'user' || it.type === 'person') {
    var extra = [it.context ? 'with ' + it.context : '', it.branch && it.branch !== 'main' ? 'on ' + draftName(it.branch) : '']
      .filter(Boolean).join(' · ');
    if (it.page && (!PAGE || it.page !== (S.page || {}).title)) extra = [extra, 'on ' + it.page].filter(Boolean).join(' · ');
    return h('div', { cls: 'qcl-msg you' }, [h('div', { cls: 'qcl-bubble' }, [txt(it.text)]),
                                            extra ? h('div', { cls: 'qcl-ctx', text: extra }) : null]);
  }
  if (it.type === 'agent') {
    var name = shortName(it.author);
    return h('div', { cls: 'qcl-msg agent' }, [lastWho === name ? null : h('div', { cls: 'qcl-who', text: name }),
                                              h('div', { cls: 'qcl-bubble' }, md(it.text))]);
  }
  if (it.type === 'change') {
    var undone = it.status === 'undone';
    return h('div', { cls: 'qcl-event' }, [
      h('span', { cls: 'qcl-evtxt', text: (undone ? 'Undone: ' : 'Changed the design') +
        (it.revision !== undefined && it.revision !== null ? ' (r' + it.revision + ')' : '') +
        (it.branch && it.branch !== 'main' ? ' on ' + draftName(it.branch) : '') + (it.summary ? ': ' + it.summary : '') }),
      btn('Show', function () { showChange(it.change_set_id); }, 'qcl-link'),
      !undone ? btn('Undo', function () { undoChange(it.change_set_id); }, 'qcl-link') : null]);
  }
  if (it.type === 'run') {
    var ok = it.status === 'succeeded', busy = it.status === 'running' || it.status === 'queued';
    return h('div', { cls: 'qcl-card' }, [
      h('div', { cls: 'qcl-card-t', text: (it.program || 'program') + (it.design || it.draft ? ' on ' + (it.design || it.draft) : '') }),
      h('div', { cls: 'qcl-card-s', text: busy ? ((it.progress || 'running') + '…')
                                             : (ok ? (it.total_ms !== null && it.total_ms !== undefined ? it.total_ms + ' ms per round' : 'done')
                                                   : 'did not run: ' + (it.summary || it.status)) }),
      ok && it.view ? btn('Watch it run', function () { window.open(it.view, '_blank', 'noopener'); }, 'qcl-link') : null]);
  }
  if (it.type === 'submission') return submissionCard(it);
  if (it.type === 'publication') return publicationCard(it);
  if (it.type === 'task') return taskCard(it);
  if (it.type === 'compare') {
    return h('div', { cls: 'qcl-card cmp' }, [h('div', { cls: 'qcl-card-t', text: 'Side by side' }),
      it.verdict ? h('div', { cls: 'qcl-card-s', text: it.verdict }) : null,
      btn('Open side by side', function () { window.open(it.view, '_blank', 'noopener'); }, 'pri')]);
  }
  if (it.type === 'run_view') {
    return h('div', { cls: 'qcl-event' }, [h('span', { cls: 'qcl-evtxt', text: 'A run to watch' }),
      btn('Open', function () { window.open(it.view, '_blank', 'noopener'); }, 'qcl-link')]);
  }
  if (it.type === 'site_comment') {
    // on the site, as the person: open the page at that thread (the comment layer scrolls to ?c=)
    var where = String(it.page || '/'), url = (CFG.framed && CFG.parent_origin ? CFG.parent_origin + '/web' :
                (CFG.web_url ? CFG.web_url.replace(/\/web\/$/, '/web') : '/web')) + where + '?c=' + encodeURIComponent(it.thread);
    return h('div', { cls: 'qcl-card' }, [
      h('div', { cls: 'qcl-card-t', text: (it.kind === 'reply' ? 'Replied' : 'Commented') + ' as ' + (it.as || 'you') + ' on ' + where }),
      h('div', { cls: 'qcl-card-s', text: String(it.text || '').replace(/\n\n\u2014 via .*$/, '').slice(0, 220) }),
      h('a', { cls: 'qcl-btn qcl-link', href: url, target: CFG.framed ? '_top' : '_blank', rel: 'noopener', text: 'Show on the page' })]);
  }
  if (it.type === 'notice') {
    return h('div', { cls: 'qcl-event qcl-warn' }, [h('span', { cls: 'qcl-evtxt', text: it.text })]);
  }
  if (it.type === 'job') {
    return h('div', { cls: 'qcl-event' }, [h('span', { cls: 'qcl-evtxt', text: (it.kind === 'compile' ? 'Compiled' : it.kind) + ': ' + (it.summary || it.status) })]);
  }
  return null;
}
// a submission follows itself here, from its compile to the grade's verdict: nobody has to wait on it
function submissionCard(it) {
  var st = it.state, line;
  if (st === 'running') line = (it.progress || 'waiting for a worker') + '…';
  else if (st === 'eligible') line = 'Eligible' + (it.metric ? ' · ' + it.metric.name + ' ' + it.metric.value + (it.metric.unit ? ' ' + it.metric.unit : '') : '');
  else if (st === 'ineligible') line = 'Not eligible' + ((it.reasons || []).length ? ': ' + it.reasons.join('; ') : '');
  else if (st === 'cancelled') line = 'Cancelled';
  else line = 'Did not finish: ' + (it.why || 'no reason given');
  var mins = function (s) { s = Math.max(0, Math.round(s)); return s < 90 ? s + ' s' : Math.round(s / 60) + ' min'; };
  var when = it.finished && it.started ? 'took ' + mins(it.finished - it.started)
           : (st === 'running' && it.started ? 'started ' + new Date(it.started * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) +
                                               ' · its verdict appears here' : '');
  return h('div', { cls: 'qcl-card sub ' + (st === 'eligible' ? 'ok' : st === 'running' ? 'busy' : 'bad'), 'data-submission': it.submission_id || '' }, [
    h('div', { cls: 'qcl-card-t', text: (it.design || 'The design') + ' submitted to ' + (it.board || 'a leaderboard') }),
    h('div', { cls: 'qcl-card-s', text: line }),
    h('div', { cls: 'qcl-note', text: [it.label, when].filter(Boolean).join(' · ') }),
    st !== 'running' ? btn('Results', function () { S.tab = 'results'; renderTabs(); loadResults(); }, 'qcl-link') : null]);
}
function showChange(csid) {
  api('GET', '/api/change-sets/' + encodeURIComponent(csid)).then(function (c) {
    if (c.ok) { reveal(c.data.touched || []); flash(c.data.touched || []); }
  });
}
function undoChange(csid) {
  api('POST', '/api/change-sets/' + encodeURIComponent(csid) + '/undo', { request_id: rid('undo') }).then(function (r) {
    if (!r.ok) notice('Cannot undo: ' + ((r.error || {}).message || 'error'), 'bad');
    loadConv();
  });
}
// agent text: a little markdown (bold, code, links, lists, headings, tables), always as
// DOM nodes built from text -- never innerHTML
function md(text) {
  var out = [], list = null, table = null, code = null;
  String(text || '').split('\n').forEach(function (ln) {
    if (/^\s*```/.test(ln)) {                       // a fenced code block, verbatim
      if (code) { code = null; return; }
      code = h('code', {}); out.push(h('pre', { cls: 'qcl-code' }, [code])); list = null; table = null;
      return;
    }
    if (code) { code.appendChild(document.createTextNode((code.firstChild ? '\n' : '') + ln)); return; }
    var quote = /^\s*>\s?(.*)$/.exec(ln);
    if (quote) { list = null; table = null; out.push(h('div', { cls: 'qcl-quote' }, inline(quote[1]))); return; }
    if (/^\s*\|.*\|\s*$/.test(ln)) {
      var cells = ln.trim().slice(1, -1).split('|').map(function (c) { return c.trim(); });
      list = null;
      if (cells.every(function (c) { return /^:?-{2,}:?$/.test(c); })) {       // the header rule
        if (table) table.setAttribute('data-head', '1');
        return;
      }
      if (!table) { table = h('table', { cls: 'qcl-mdt' }); out.push(table); }
      var head = !table.firstChild;
      table.appendChild(h('tr', {}, cells.map(function (c) { return h(head ? 'th' : 'td', {}, inline(c)); })));
      return;
    }
    table = null;
    var ul = /^\s*[-*•]\s+(.*)$/.exec(ln), ol = /^\s*\d+[.)]\s+(.*)$/.exec(ln);
    if (ul || ol) {
      if (!list || list.tagName.toLowerCase() !== (ul ? 'ul' : 'ol')) { list = h(ul ? 'ul' : 'ol', {}); out.push(list); }
      list.appendChild(h('li', {}, inline((ul || ol)[1])));
      return;
    }
    list = null;
    if (!ln.trim()) { out.push(h('div', { cls: 'qcl-gap' })); return; }
    var hd = /^#{1,4}\s+(.*)$/.exec(ln);
    out.push(h('div', { cls: hd ? 'qcl-h' : '' }, inline(hd ? hd[1] : ln)));
  });
  return out;
}
function inline(s) {
  var parts = [], re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\)|\*[^*\s][^*]*\*)/g, last = 0, m;
  while ((m = re.exec(s))) {
    if (m.index > last) parts.push(document.createTextNode(s.slice(last, m.index)));
    var t = m[0];
    if (t[0] === '[') {
      var lk = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(t);
      // only this site's own paths or web links become links; a website path opens in the
      // page this chat sits in
      if (CFG.framed && CFG.parent_origin && /^\/web(\/|$)/.test(lk[2])) parts.push(h('a', { href: CFG.parent_origin + lk[2], target: '_top', text: lk[1] }));
      else parts.push(/^(\/[^\/]|https?:\/\/)/.test(lk[2])
        ? h('a', { href: lk[2], target: '_blank', rel: 'noopener', text: lk[1] }) : document.createTextNode(lk[1]));
    } else if (t[0] === '`') parts.push(h('code', { text: t.slice(1, -1) }));
    else if (t.slice(0, 2) === '**') parts.push(h('b', { text: t.slice(2, -2) }));
    else parts.push(h('i', { text: t.slice(1, -1) }));
    last = m.index + t.length;
  }
  if (last < s.length) parts.push(document.createTextNode(s.slice(last)));
  return parts;
}
function txt(s) {
  var d = h('div', {});
  String(s || '').split('\n').forEach(function (l, i) { if (i) d.appendChild(h('br')); d.appendChild(document.createTextNode(l)); });
  return d;
}
function setDebug(on) {
  S.debug = !!on;
  localSet('qccd.live.debug', S.debug ? '1' : '0');
  closeMenu();
  var d = document.getElementById('qcl-dock');
  if (d) d.remove();
  buildDock();
  refreshAll();
  if (!S.debug) { loadConv(); loadBranches(); }
}

// ------------------------------------------------------------------ pages: the agent's hands on the UI
//
// Studio runs the agent's page actions itself (window.QCCD_PAGE from pageact.js).  A website
// page's chat is a frame: it asks the page, which is another origin, by postMessage, and
// only its own parent window at the configured origin can answer.
var parentCalls = Object.create(null);
function toParent(msg) { if (CFG.framed && CFG.parent_origin && window.parent !== window) window.parent.postMessage(msg, CFG.parent_origin); }
function askParent(kind, extra, ms) {
  if (!CFG.framed || !CFG.parent_origin) return Promise.resolve({ ok: false, error: 'no page around this chat' });
  var id = rid('m');
  return new Promise(function (resolve) {
    var t = setTimeout(function () { delete parentCalls[id]; resolve({ ok: false, error: 'the page did not answer' }); }, ms || 15000);
    parentCalls[id] = function (m) { clearTimeout(t); resolve(m); };
    var msg = { qccd: kind, id: id };
    for (var k in (extra || {})) msg[k] = extra[k];
    toParent(msg);
  });
}
function listenToPage() {
  window.addEventListener('message', function (e) {
    if (e.source !== window.parent || e.origin !== CFG.parent_origin) return;
    var m = e.data || {};
    if (m.qccd === 'result' && parentCalls[m.id]) { var f = parentCalls[m.id]; delete parentCalls[m.id]; f(m); }
    else if (m.qccd === 'page' && m.context) { setPage(m.context); }
    else if (m.qccd === 'draft' && typeof m.text === 'string') { draftForAgent(m.text); }
  });
}
// The Debug panel's "Review with my agent" (qccd/debug/panel/debug.js): its request is written into
// the composer, unfolded and focused, and the person sends it.  A page never sends for them -- on
// the website mirror the page is another, untrusted origin.
function draftForAgent(text) {
  var dock = document.getElementById('qcl-dock'), ta = document.getElementById('qcl-text');
  if (!ta) return false;
  if (dock && dock.classList.contains('qcl-min')) {
    dock.classList.remove('qcl-min'); localSet('qccd.live.min', '0');
    if (CFG.framed) toParent({ qccd: 'size', min: false });
  }
  ta.value = String(text || '').slice(0, 4000); S.textCache = ta.value;
  grow(ta); renderSendButton(); ta.focus();
  return true;
}
if (!CFG.framed) window.QCCD_AGENT_DRAFT = draftForAgent;
// the Debug panel's "Run agent review" opens this workspace's review page and hands it the program
// (debug.js, review.js); the person signs in and runs it there
if (!CFG.framed) window.QCCD_AGENT_REVIEW_URL = '/review/new';
function setPage(ctx) {
  var before = J(S.page || {});
  S.page = { url: ctx.url || (S.page || {}).url, title: ctx.title, kind: ctx.kind, selection: ctx.selection,
             in_view: ctx.in_view, site: CFG.site };
  if (J(S.page) !== before) { if (!ctx.selection) S.selOff = false; S.viewDirty = true; renderChips(); }
}
function refreshPage() {
  return askParent('context', null, 1500).then(function (m) { if (m && m.ok && m.result) setPage(m.result); });
}
function pageInfo() {
  if (PAGE) return S.page;
  if (CFG.mode === 'run' && CFG.run_id) return { url: location.pathname, title: document.title, kind: 'run' };
  if (CFG.mode === 'compare') return { url: location.pathname + location.search, title: document.title, kind: 'comparison' };
  if (CFG.mode !== 'design') return null;
  return { url: location.pathname, title: document.title, kind: 'studio' };
}
// go to one of the workspace's own pages in the tab the person is looking at; from a website
// page (this chat is a frame) the page itself goes, when asked by this frame
// A RUN OPENS PLAYING, or at its result: the agent's `animate` (false when the person wants designs
// tried as fast as possible) and the person's own choice in the chat menu, which wins
function animateRuns() { return localGet('qccd.runs.animate') !== '0'; }
function runURL(jid, animate) {
  return '/runview/' + encodeURIComponent(jid) + (animate !== false && animateRuns() ? '#play' : '#result');
}
function goTo(path) {
  if (CFG.framed) toParent({ qccd: 'navigate', url: location.origin + path });
  else location.assign(path);
}

// ------------------------------------------------------------------ the agent's work, shown where it happens
// a design change: the cursor at the changed parts, saying what changed
function showAgentWork(keys, who, caption) {
  if (!window.QCCD_PAGE || !window.QCCD_PAGE.point) return;
  var svg = document.getElementById('svg'), xs = [], ys = [];
  if (!svg || !svg.getScreenCTM) return;
  (keys || []).slice(0, 200).forEach(function (k) {
    var q = keyPos(k); if (!q) return;
    var u = toUser(q.x, q.y), pt = svg.createSVGPoint(); pt.x = u.x; pt.y = u.y;
    var s = pt.matrixTransform(svg.getScreenCTM()); xs.push(s.x); ys.push(s.y);
  });
  var r = svg.getBoundingClientRect();
  var x = xs.length ? xs.reduce(function (a, b) { return a + b; }) / xs.length : r.left + r.width / 2;
  var y = ys.length ? ys.reduce(function (a, b) { return a + b; }) / ys.length : r.top + r.height / 2;
  window.QCCD_PAGE.point(x, y, who, String(caption || '').slice(0, 90));
}
// a run: the program appears while it compiles, then the run's own page opens
var RUNS = Object.create(null);
function trackRun(p) {
  var jid = p.job_id, known = RUNS[jid];
  if (known === 'other') return;
  if (!known) {
    RUNS[jid] = 'asking';
    api('GET', '/api/runs/' + encodeURIComponent(jid) + '/program').then(function (r) {
      if (!r.ok) { RUNS[jid] = 'other'; return; }
      RUNS[jid] = r.data;
      runPanel(jid, p);
    });
    return;
  }
  if (known !== 'asking') runPanel(jid, p);
}
function runPanel(jid, p) {
  var info = RUNS[jid];
  if (CFG.framed || CFG.mode === 'run' || CFG.mode === 'compare') {
    // the chat's run card shows the progress here; a finished run still opens in this tab
    if (p.status === 'succeeded' && S.follow && document.visibilityState === 'visible')
      setTimeout(function () { goTo(runURL(jid, info.animate)); }, 1500);
    return;
  }
  var box = document.getElementById('qcl-runpanel');
  if (!box || box.getAttribute('data-run') !== jid) {
    if (box) box.remove();
    var qasm = String(info.qasm || '').split('\n');
    box = h('div', { id: 'qcl-runpanel', 'data-run': jid, 'data-qccd-private': '' }, [
      h('div', { cls: 'qcl-rp-t', text: (info.agent ? shortName(info.agent) + ' is running ' : 'Running ') + info.name +
                                         ' on ' + (info.design || info.draft) + ', ' + gateSetWords(info.gate_set) }),
      h('div', { id: 'qcl-rp-s', cls: 'qcl-rp-s', text: 'loading the program' }),
      h('div', { cls: 'qcl-rp-l', text: 'the program (' + qasm.length + ' lines of OpenQASM)' }),
      h('pre', { cls: 'qcl-rp-q', text: qasm.slice(0, 80).join('\n') + (qasm.length > 80 ? '\n…' : '') }),
      h('div', { cls: 'qcl-row' }, [btn('Hide', function () { box.remove(); }, 'qcl-link')])
    ]);
    document.body.appendChild(box);
  }
  var st = document.getElementById('qcl-rp-s');
  if (p.status === 'running' || p.status === 'queued') { if (p.message) st.textContent = p.message + '…'; return; }
  if (p.status === 'succeeded') {
    var anim = info.animate !== false && animateRuns();
    st.textContent = anim ? 'compiled and replayed: opening the run so you can watch it'
                          : 'compiled and replayed: opening its result';
    box.classList.add('done');
    if (S.follow && document.visibilityState === 'visible') setTimeout(function () { goTo(runURL(jid, info.animate)); }, 1500);
    else box.appendChild(btn(anim ? 'Watch it run' : 'Open the result', function () { goTo(runURL(jid, info.animate)); }, 'pri'));
    return;
  }
  if (p.status) { st.textContent = 'the run ' + p.status + ' (the chat says why)'; box.classList.add('bad');
                  setTimeout(function () { if (box.parentNode) box.remove(); }, 20000); }
}
function pickOnPage() {
  tip('Click something on the page. Esc cancels.');
  askParent('pick', null, 120000).then(function (m) {
    tip('');
    if (!m || !m.ok || !m.result) return;
    var el = m.result;
    addAnchor({ kind: 'page', url: (S.page || {}).url, element: { ref: el.ref, tag: el.tag, text: el.text, section: el.section } });
  });
}
var PAGE_VERBS = { read: 'reading the page', scroll: 'scrolling the page', highlight: 'pointing at something',
                   click: 'pressing a control', fill: 'typing', press: 'pressing a key',
                   navigate: 'opening another page', step: 'stepping the animation', open_lesson: 'opening a lesson', debug: 'debugging the program',
                   studio: 'working in the Studio', wait: 'pausing', comments: 'reading the comments',
                   comment: 'writing a comment', reply: 'replying to a comment', resolve: 'marking a comment addressed' };
function pageAction(p) {
  if (!p.action_id || p.view_id !== S.view) return;
  if (p.expires_at && Date.now() / 1000 > p.expires_at) return;
  S.pageDoing = { text: PAGE_VERBS[p.action] || p.action, at: Date.now() };
  if (!S.debug) renderConv();
  var done = function (r) {
    r = r || { ok: false, error: 'no answer' };
    api('POST', '/api/page-actions/' + encodeURIComponent(p.action_id) + '/result',
        { ok: !!r.ok, result: r.ok ? r.result : undefined, error: r.ok ? undefined : (r.error || 'refused') });
  };
  var who = shortName((p.actor || {}).label || (p.actor || {}).id);
  if (CFG.framed) { askParent('act', { action: p.action, args: p.args || {}, who: who }, 28000).then(done); return; }
  if (!window.QCCD_PAGE) { done({ ok: false, error: 'this page has no page actions' }); return; }
  window.QCCD_DESIGN_PAGE = CFG.mode === 'design';        // the workspace's design: its edits go through change sets
  var verb = (p.args || {}).verb, V = (((window.QCCD_INTERFACE || {}).verbs) || {})[verb];
  if (CFG.mode === 'design' && p.action === 'studio' && V && (V.kind === 'design' || V.kind === 'program')) {
    // the agent draws on the person's design: their pending edits first, then the verb, then its records
    // as the agent's change set -- visible on the canvas, attributed, undoable
    var label = who + ': ' + verb + (V.does ? ' (' + V.does.slice(0, 60) + ')' : '');
    flushSync().then(function () {
      S.agentHold = true;
      return window.QCCD_PAGE.act(p.action, p.args || {}, who);
    }).then(function (r) {
      if (!r || !r.ok || (r.result && r.result.ok === false)) {
        S.agentHold = false; refreshHead(true);
        done(r && r.ok ? { ok: false, error: verb + ' refused: ' + JSON.stringify((r.result || {}).result || {}).slice(0, 300) } : r);
        return;
      }
      return syncAs(p.action_id, label).then(function (cs) {
        S.agentHold = false;
        if (cs.ok) {
          r.result = r.result || {};
          r.result.change_set = { status: cs.data.status, design: cs.data.branch, revision: cs.data.revision,
                                  change_set_id: cs.data.change_set_id,
                                  diagnostics: cs.data.diagnostics, summary: cs.data.summary };
          done(r);
        } else {
          var e = cs.error || {};
          done({ ok: false, error: 'the Studio drew it, but it was not committed (' + (e.code || '') + '): ' + (e.message || '') });
        }
      });
    }, function (e) { S.agentHold = false; refreshHead(true); done({ ok: false, error: String(e && e.message || e) }); });
    return;
  }
  window.QCCD_PAGE.act(p.action, p.args || {}, who).then(done, function (e) { done({ ok: false, error: String(e && e.message || e) }); });
}
function pageEmptyState() {
  var k = (S.page || {}).kind || 'page', ex;
  if (/studio/.test(k)) ex = ['What does this lesson teach? Step me through it', 'Explain what happens at the current step'];
  else if (k === 'rules') ex = ['Explain rule R7, and show me its failing example', 'Which rules limit how fast ions can move?'];
  else if (/leaderboard/.test(k)) ex = ['Which design is fastest here, and why?', 'Compare the top two designs on this board'];
  else if (k === 'course index') ex = ['Which lesson should I start with?', 'Open the first lesson on junctions'];
  else ex = ['Summarize this page', 'What should I read next?'];
  return h('div', { cls: 'qcl-empty' }, [
    h('div', { cls: 'qcl-empty-t', text: 'Ask about this page.' }),
    h('div', { cls: 'qcl-note', text: 'The agent reads the page you are on and can point at things, scroll, step ' +
                                      'animations and open other pages. Select text and it goes with your message. ' +
                                      'It can also work on your own design, in your Studio.' })
  ].concat(ex.map(function (t) {
    return h('button', { cls: 'qcl-ex', text: t, on: { click: function () {
      var ta = document.getElementById('qcl-text'); ta.value = t; S.textCache = t; grow(ta); ta.focus(); renderSendButton(); } } });
  })));
}

// ------------------------------------------------------------------ view state reporting
function reportView() {
  if (!S.view || !S.paired) return;
  var now = Date.now();
  if (!S.viewDirty && now - S.lastViewPatch < 20000) return;
  if (now - S.lastViewPatch < 1500) return;
  S.lastViewPatch = now; S.viewDirty = false;
  api('PATCH', '/api/views/' + encodeURIComponent(S.view), {
    rendered_revision: CFG.mode === 'design' ? S.rev : null, selection: selectionKeys().slice(0, 100),
    viewport: viewport(), frame: (typeof frame === 'number') ? frame : null,
    displayed_run: CFG.snapshot_id || null, page: pageInfo(), board: B.open ? B.board : null });
}

// ------------------------------------------------------------------ boot
function pair() {
  var m = /[#&]pair=([A-Za-z0-9_-]+)/.exec(location.hash || '');
  var p = m ? api('POST', '/api/pair', { code: m[1] }) : Promise.resolve(null);
  return p.then(function (r) {
    if (m) history.replaceState(null, '', location.pathname + location.search);
    if (r && !r.ok) notice('Pairing failed: ' + (r.error || {}).message, 'bad');
    return api('GET', '/api/whoami');
  }).then(function (w) {
    if (!w.ok || !w.data.csrf) {
      S.unpaired = true;
      document.body.appendChild(h('div', { id: 'qcl-unpaired' }, (PAGE ? [
        h('b', { text: 'This browser is not paired with your workspace yet.' }),
        h('div', { text: 'In the workspace folder, run `qccd web`. It opens the website paired in your default ' +
                         'browser, and prints a pairing link: to use this browser, paste that link here.' })] : [
        h('b', { text: 'This Studio page is not paired with the workspace.' }),
        h('div', { text: 'In the workspace folder, run `qccd studio` and paste the link it prints here (or open ' +
                         'it in this browser). Edits here are not saved to the workspace.' })]).concat([pairForm()])));
      renderChatHead();
      return false;
    }
    S.csrf = w.data.csrf; S.paired = true;
    return true;
  });
}
// pair this browser from a link or code the person pastes: the one `qccd web` / `qccd studio`
// printed in their terminal.  The code is what a `#pair=` link carries; it works once, for five
// minutes, so pasting it here is no more than opening that link in this browser.
function pairForm() {
  var input = h('input', { id: 'qcl-pair-code', type: 'text', placeholder: 'paste the link or code',
                           autocomplete: 'off', spellcheck: 'false' });
  var msg = h('div', { cls: 'qcl-pair-msg' });
  var go = function () {
    var v = String(input.value || '').trim(), m = /pair=([A-Za-z0-9_-]+)/.exec(v);
    var code = m ? m[1] : (/^[A-Za-z0-9_-]{8,}$/.test(v) ? v : '');
    if (!code) { msg.textContent = 'That is not a pairing link: copy the whole link with #pair= in it.'; return; }
    msg.textContent = 'Pairing…';
    api('POST', '/api/pair', { code: code }).then(function (r) {
      if (r.ok) { msg.textContent = 'Paired.'; location.reload(); return; }
      msg.textContent = ((r.error || {}).message || 'Pairing failed') + '.';
    });
  };
  input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); go(); } });
  return h('div', { cls: 'qcl-pair' }, [h('div', { cls: 'qcl-pair-row' }, [input,
    h('button', { type: 'button', text: 'Pair', on: { click: go } })]), msg]);
}
function registerView() {
  var key = 'qccd.view.' + CFG.workspace_id;
  var vid = sessGet(key);
  var go = function () {
    return api('POST', '/api/views', { branch: S.branch, page: pageInfo(),
                                       label: CFG.mode === 'run' ? 'run ' + CFG.snapshot_id : (PAGE ? 'Website' : 'Studio') }).then(function (r) {
      if (r.ok) { S.view = r.data.id; sessSet(key, S.view); S.target = r.data.target_session; S.follow = r.data.follow_agent; }
    });
  };
  if (!vid) return go();
  S.view = vid;
  return api('PATCH', '/api/views/' + encodeURIComponent(vid), { branch: S.branch, closed: false, page: pageInfo() }).then(function (r) {
    if (!r.ok) return go();
    S.target = r.data.target_session; S.follow = r.data.follow_agent;
  });
}
function boot() {
  if (PAGE) listenToPage();
  buildDock();
  pair().then(function (ok) {
    if (!ok) return;
    return registerView().then(function () {
      // where the events are read from, taken before the design is: a change that lands between the two is
      // then told again, where the other order lost it and left the page a revision behind
      return api('GET', '/api/context').then(function (c) {
        if (c.ok) S.cursor = c.data.cursor || 0;
        if (CFG.mode === 'design') return loadHead().then(function () {
          lbButton();
          var fb = boardParam();                  // the website's "Try your own design": one board, in focus
          if (fb) openBoard(fb).then(function () { if (!S.debug) renderConv(); });
        });
        if (PAGE) return refreshPage();
        if (ED && ED.setViewOnly) ED.setViewOnly(true);
        var m = /[#&]instr=(\d+)/.exec(location.hash || '');
        if (m && typeof seek === 'function' && P && P.frames) {
          for (var i = 0; i < P.frames.length; i++) if (P.frames[i].id === +m[1]) { seek(i, {}); break; }
        }
      });
    }).then(function () {
      return api('GET', '/api/whoami').then(function (w) {
        if (!w.ok) return;
        openEvents(); refreshAll();
        if (!S.debug) { loadConv(); loadBranches();
          loadAgents().then(function () { renderChatHead(); renderConv(); }); }
      });
    });
  });
  setInterval(function () {
    try {
      sync(); reportView(); if (!document.getElementById('qcl-ov')) paintOverlay();
      if (!S.debug && selectionKeys().join(',') !== S.lastSel) { S.selOff = false; renderChips(); }
    } catch (e) { console.error('qccd live tick', e); }
  }, 400);
  window.addEventListener('pagehide', function () {
    if (S.view && S.csrf) saveChatDraft(true);
    if (S.view && S.csrf) {
      try { fetch('/api/views/' + encodeURIComponent(S.view), { method: 'PATCH', keepalive: true, credentials: 'same-origin',
             headers: { 'Content-Type': 'application/json', 'X-QCCD-CSRF': S.csrf, 'X-QCCD-View': S.view },
             body: J({ closed: true }) }); } catch (e) { /* best effort */ }
    }
  });
}

// the harness and the browser driver read and drive the layer through this, never the DOM
window.QCCD_LIVE = {
  state: function () { return { rev: S.rev, view: S.view, connected: S.connected, paired: S.paired, inflight: S.inflight,
    anchors: S.anchors.slice(), sketches: S.sketches.slice(), target: S.target, follow: S.follow, sessions: S.sessions,
    prompts: S.prompts, protected: Object.keys(S.protected), highlight: S.highlight.slice(), mode: S.mode, demo: S.demo,
    synced_edits: S.synced ? S.synced.edits.length : null, cursor: S.cursor }; },
  send: send, setTool: setTool, addAnchor: addAnchor, addSketch: addSketch, addLasso: addLasso,
  api: api, runURL: runURL,
  reveal: reveal,
  disconnect: function () { if (S.es) S.es.close(); S.es = null; S.connected = false; renderStatus(); },
  reconnect: function () { openEvents(); },
  selectionKeys: selectionKeys, refreshHead: refreshHead, sync: sync, protect: protect, unprotect: unprotect,
  demoStart: function () { S.demo = { before: S.rev }; }, demoEnd: function (targets) {
    S.demo.after = S.rev; S.demo.targets = targets || selectionKeys(); },
  setFollow: function (on) { S.follow = !!on; return api('PATCH', '/api/views/' + encodeURIComponent(S.view), { follow_agent: S.follow }); },
  setMode: function (m) { S.mode = m; }, openThread: openThread, stop: stopAgent,
  // the chat
  chat: function () { return { debug: S.debug, items: S.conv.slice(), working: S.working.slice(), pending: S.pending,
                               branch: S.branch, branches: S.branches.map(function (b) { return b.name; }),
                               agent: (agentSession() || {}).id || null, codex: S.codex, claude: S.claude,
                               cursor: S.cursorAgent }; },
  chatSend: chatSend, loadConv: loadConv, setDebug: setDebug, switchDraft: switchDraft, saveAsDraft: saveAsDraft,
  // conversations
  chats: function () { return { open: S.chats, list: S.chatList.slice(), newChat: S.newChat, target: S.target,
                                key: convKey(), draft: S.chatDraft.id, settings: S.settings }; },
  toggleChats: toggleChats, loadChats: loadChats, newChat: newChat, openChat: openChat, saveChatDraft: saveChatDraft,
  renameChat: function (sid, title) { return renameChat({ session_id: sid }, title); },
  deleteChat: function (sid) { return deleteChat(S.chatList.filter(function (c) { return c.session_id === sid; })[0] || { session_id: sid, title: sid }); },
  restoreChat: function (sid, reopen) { return restoreChat({ session_id: sid }, reopen); }, toggleFiles: toggleFiles,
  page: function () { return S.page; }, refreshPage: refreshPage,
  // the Leaderboard panel
  board: function () { return { open: B.open, board: B.board, data: B.data }; },
  openBoard: openBoard, closeBoard: closeBoard, loadBoard: loadBoard, testOnBoard: testOnBoard, submitToBoard: submitToBoard,
  confirmPublication: confirmPublication, signIn: signIn
};

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
})();
