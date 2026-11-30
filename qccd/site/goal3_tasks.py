"""Goal 3 as tasks (board/goal3/tasks/): every case of the newest campaign, and the way to help.

docs/goal3-tasks.md is the contract.  The page reads the official server at load:
`GET /official/v1/campaigns` for the newest campaign (or `?campaign=<id>`), then
`GET /official/v1/campaigns/<cid>` for its cases and their status, and a case's record
(`GET .../cases/<code>/<point>`) when its Record is opened.  Reading is open; writing (a claim, a
result) needs a signed-in person, vouched for with a site grant of purpose "tasks"
(`POST /api/leaderboard/grant`), which is sent as `{"grant": g, ...}` to the official server.

The page stands without the server: it says the server did not answer, and nothing else.
Every control is declared in window.QCCD_HINTS (docs/agent-interface.md), so a person's agent can
take and submit tasks here as the person does; `qccd task ...` does the same from a terminal.

SHARED_JS is the campaign reader both this page and Goal 3's (qccd/site/goal3.py) use: which
campaign is the newest, and one case's status in one shape, whatever optional fields the server
leaves out.
"""

from __future__ import annotations

import json

#: the campaign reader, shared with board/goal3/ (window.QCCD_G3C)
SHARED_JS = r"""
window.QCCD_G3C = (function(){
  function num(v){ v = Number(v); return (v === v && isFinite(v)) ? v : null; }
  // Wilson's 95% interval for k events in n trials
  function wilson(k, n){
    if (!(n > 0)) return [0, 0];
    var z = 1.959963985, p = k / n, d = 1 + z * z / n, c = (p + z * z / (2 * n)) / d,
        h = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d;
    return [Math.max(0, c - h), Math.min(1, c + h)];
  }
  // 1 - (1 - p)^(1/rounds), as qccd.qec.decode.per_round
  function perRound(p, r){ return r > 1 ? (p >= 1 ? 1 : 1 - Math.pow(1 - p, 1 / r)) : p; }
  function names(a){ return (a || []).map(function(x){ return typeof x === 'string' ? x : (x && (x.name || x.by)) || ''; })
    .filter(function(x){ return x; }); }
  // one case's status: {state, shots, errors, pr, lo, hi, who, target, results}
  function status(c){
    var s = c.status, o = (s && typeof s === 'object') ? s : (c.pooled || {});
    var state = String(typeof s === 'string' ? s : (o.state || o.status || c.state || 'unfinished')).toLowerCase();
    if (['finished', 'unfinished', 'disputed'].indexOf(state) < 0) state = 'unfinished';
    var sh = num(o.shots) || 0, e = num(o.errors) || 0, r = num(c.rounds) || 1;
    var pr = num(o.per_round), lo = num(o.per_round_lo), hi = num(o.per_round_hi);
    if (pr == null && sh > 0) { var w = wilson(e, sh); pr = perRound(e / sh, r); lo = perRound(w[0], r); hi = perRound(w[1], r); }
    var t = c.target || {};
    return {state: state, shots: sh, errors: e, pr: pr, lo: lo == null ? pr : lo, hi: hi == null ? pr : hi,
            who: names(o.contributors || c.contributors), results: num(o.results != null ? o.results : o.accepted),
            target: {errors: num(t.errors), max_shots: num(t.max_shots), shard_shots: num(t.shard_shots),
                     min_contributors: num(t.min_contributors) || 2}};
  }
  // the newest of a campaign list ([...] or {campaigns: [...]}): the latest `created`, then the last listed
  function newest(d){
    var list = Array.isArray(d) ? d : ((d && d.campaigns) || []), best = null, bi = -1;
    list.forEach(function(c, i){ var k = String(c.created || c.created_at || '');
      if (!best || k >= String(best.created || best.created_at || '')) { best = c; bi = i; } });
    return best ? (best.id || best.campaign || null) : null;
  }
  function getJSON(url){
    return fetch(url, {headers: {'Accept': 'application/json'}, credentials: 'same-origin'}).then(function(r){
      return r.json().catch(function(){ return {}; }).then(function(d){
        if (!r.ok) { var e = new Error(errText(d, r.status)); e.status = r.status; throw e; } return d; }); });
  }
  function errText(d, status){
    var e = d && (d.error || d.detail || d.reason);
    if (e && typeof e === 'object' && !Array.isArray(e)) e = e.message || JSON.stringify(e);
    if (Array.isArray(e)) e = e.map(function(x){ return (x && x.msg) || String(x); }).join('; ');
    return e ? String(e) : 'HTTP ' + status;
  }
  // the campaign to show: `want`, else the newest; null when the server has none (404 or an empty list)
  function load(api, want){
    var pick = want ? Promise.resolve(want) : getJSON(api + '/campaigns').then(newest, function(e){
      if (e.status === 404) return null; throw e; });
    return pick.then(function(cid){
      if (!cid) return null;
      return getJSON(api + '/campaigns/' + encodeURIComponent(cid)).then(function(m){
        if (!m.id) m.id = cid; return m; });
    });
  }
  return {num: num, wilson: wilson, perRound: perRound, status: status, newest: newest, getJSON: getJSON,
          errText: errText, load: load, names: names};
})();
"""

CSS = """
.g3t .g3t-sum{font:15px/1.5 var(--sans);color:var(--ink);margin:6px 0 4px}
.g3t .g3t-model{font:13px/1.5 var(--sans);color:var(--ink2);margin:0 0 12px}
.g3t .g3t-note{font:14px/1.5 var(--sans);color:var(--ink2);background:var(--card);border:1px solid var(--line);
 border-radius:10px;padding:10px 14px;margin:12px 0}
.g3t .g3t-note.bad{color:#9a3412;border-color:#f1d3c4;background:#fdf6f2}
.g3t .g3t-bar{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:14px 0 6px;font:14px/1.4 var(--sans)}
.g3t .g3t-bar .who{color:var(--ink2);font-size:13px}
.g3t button.g3t-btn,.g3t label.g3t-btn{font:600 13.5px/1 var(--sans);padding:9px 14px;border-radius:999px;cursor:pointer;
 border:1px solid var(--accent);background:var(--accent);color:#fff;white-space:nowrap;display:inline-block}
.g3t .g3t-btn.alt{background:var(--paper);color:var(--accent)}
.g3t .g3t-btn.small{font-size:12.5px;padding:6px 10px}
.g3t .g3t-btn[disabled]{opacity:.55;cursor:default}
.g3t .g3t-btn:focus-visible,.g3t input.g3t-vh:focus-visible+label{outline:2px solid var(--accent);outline-offset:2px}
.g3t input.g3t-vh{position:absolute;width:1px;height:1px;opacity:0;overflow:hidden;clip:rect(0 0 0 0)}
.g3t .g3t-box{border:1px solid #d7e4f6;background:#f6f9fe;border-radius:12px;padding:12px 16px;margin:10px 0;
 font:14px/1.55 var(--sans)}
.g3t .g3t-box h3{font:600 15px/1.3 var(--sans);margin:0 0 6px;color:var(--head)}
.g3t .g3t-box ol{margin:6px 0 0;padding-left:20px}
.g3t .g3t-box li{margin:4px 0}
.g3t .g3t-box pre{margin:6px 0;white-space:pre-wrap;word-break:break-all}
.g3t .g3t-box.ok{border-color:#bfe0cb;background:#f3faf5}
.g3t .g3t-box.bad{border-color:#f1d3c4;background:#fdf6f2}
.g3t .g3t-cmd{display:flex;align-items:flex-start;gap:8px;flex-wrap:wrap}
.g3t .g3t-cmd pre{flex:1 1 320px}
.g3t .g3t-kv{border-collapse:collapse;margin:6px 0;width:auto}
.g3t .g3t-kv th{text-align:left;padding:3px 14px 3px 0;color:var(--ink2);font-weight:500;text-transform:none;letter-spacing:0;font-size:13px}
.g3t .g3t-kv td{padding:3px 0;font-variant-numeric:tabular-nums}
.g3t .g3t-probs{margin:6px 0;color:#9a3412}
.g3t .g3t-warn{margin:6px 0;color:#8a5300}
.g3t .chip{display:inline-flex;align-items:center;gap:5px;font:600 12px/1 var(--sans);padding:4px 8px;border-radius:999px;
 white-space:nowrap;border:1px solid transparent}
.g3t .chip.finished,.g3t .chip.accepted{background:#e9f6ee;color:#17693a;border-color:#bfe0cb}
.g3t .chip.unfinished{background:#eef1f6;color:#3a465c;border-color:#d3dae6}
.g3t .chip.disputed,.g3t .chip.disagrees{background:#fff3e0;color:#8a4b00;border-color:#f0cf9c}
.g3t .chip.rejected{background:#fdecea;color:#a3261b;border-color:#f3c4be}
.g3t table.g3t-cases td{vertical-align:top}
.g3t table.g3t-cases td.case b{display:block;font-weight:600}
.g3t table.g3t-cases td.case small,.g3t table.g3t-cases td small{display:block;color:var(--ink2);font-size:12px}
.g3t td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.g3t .g3t-prog{width:110px;height:5px;border-radius:3px;background:var(--grid);margin:5px 0 0;overflow:hidden}
.g3t .g3t-prog i{display:block;height:100%;background:var(--accent)}
.g3t td.acts{white-space:nowrap}
.g3t td.acts>*{margin:0 6px 6px 0;vertical-align:middle}
.g3t tr.rec>td{background:var(--card);padding:8px 10px 12px}
.g3t table.g3t-rec{margin:4px 0;font-size:12.5px}
.g3t table.g3t-rec td.why{max-width:320px;color:var(--ink2)}
.g3t tr.flash>td{animation:g3tflash 1.6s ease-out}
@keyframes g3tflash{from{background:#fff4c2}to{background:transparent}}
@media (prefers-reduced-motion:reduce){.g3t tr.flash>td{animation:none}}
.g3t details.g3t-how{margin:16px 0 0;font:14px/1.55 var(--sans);color:var(--ink2)}
.g3t details.g3t-how summary{cursor:pointer;color:var(--accent);font-weight:600}
.g3t details.g3t-how dt{font-family:var(--mono);font-size:13px;color:var(--ink);margin-top:6px}
.g3t details.g3t-how dd{margin:2px 0 0 18px}
"""

SCRIPT = r"""
(function(){
  var D = __DATA__, API = D.api, C = window.QCCD_G3C;
  var $ = function(id){ return document.getElementById(id); };
  var ME, CID = null, CAMP = null, CASES = {}, CUR = null, OPEN = {}, RECS = {}, PENDING = null, BUSY = false;
  var SS = '⁰¹²³⁴⁵⁶⁷⁸⁹';
  function H(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function sci(v){ if (v == null || !(v >= 0)) return '–'; if (v === 0) return '0'; var e = Math.floor(Math.log10(v)), m = v / Math.pow(10, e);
    return m.toFixed(2) + '×10' + String(e).replace('-', '⁻').replace(/\d/g, function(d){ return SS[+d]; }); }
  function n(v){ return v == null ? '–' : Number(v).toLocaleString('en-US'); }
  function when(t){
    if (t == null || t === '') return '–';
    var d = typeof t === 'number' ? new Date(t < 1e12 ? t * 1000 : t) : new Date(t);
    if (isNaN(d)) return String(t);
    return d.toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  }
  function enc(id){ return String(id).split('/').map(encodeURIComponent).join('/'); }
  function kitHref(k){ var u = typeof k === 'string' ? k : (k && k.url); if (!u) return null;
    return /^(https?:|\/)/.test(u) ? u : D.goal + u; }      // a manifest's kit url is relative to Goal 3's page
  var WORD = {finished: 'Finished', unfinished: 'Unfinished', disputed: 'Disputed',
              accepted: 'Accepted', rejected: 'Rejected', disagrees: 'Accepted, disagrees'};
  var GLYPH = {finished: '✓', unfinished: '◔', disputed: '!', accepted: '✓', rejected: '✗', disagrees: '≠'};
  function chip(state, title){ var s = H('span', 'chip ' + state); s.appendChild(H('span', null, GLYPH[state] || ''));
    s.lastChild.setAttribute('aria-hidden', 'true'); s.appendChild(document.createTextNode(WORD[state] || state));
    if (title) s.title = title; return s; }
  function hint(el, k){ el.setAttribute('data-hint', k); return el; }
  function button(label, k, cls){ var b = hint(H('button', 'g3t-btn' + (cls ? ' ' + cls : ''), label), k); b.type = 'button'; return b; }

  // ---------------------------------------------------------------- who is reading
  function signIn(){ var s = $('qc-signin'); if (s) s.click(); else location.href = '/'; }
  function setMe(u){ var was = ME; ME = u || null; if (was === undefined || !!was !== !!ME || (was && ME && was.name !== ME.name)) { bar(); table(); } }
  // the site bar says who is signed in; its first word, before it has asked, is not an answer
  window.addEventListener('qccd:me', function(e){ if (e.detail || ME !== undefined) setMe(e.detail); });
  function askMe(){ if (typeof fetch !== 'function') return;
    fetch('/api/me', {credentials: 'same-origin'}).then(function(r){ return r.ok ? r.json() : {user: null}; })
      .then(function(d){ if (ME === undefined || d.user) setMe(d && d.user); }, function(){ if (ME === undefined) setMe(null); }); }

  // writing: a five-minute grant from the site, sent to the official server as {grant: g, ...}
  function post(url, body){
    return fetch(url, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
                       body: JSON.stringify(body || {})}).then(function(r){
      return r.json().catch(function(){ return {}; }).then(function(d){
        if (!r.ok) { var e = new Error(C.errText(d, r.status)); e.status = r.status; e.body = d; throw e; } return d; }); });
  }
  function write(path, body){
    return post('/api/leaderboard/grant', {purpose: 'tasks'}).then(function(d){
      if (!d.grant) throw new Error('the site gave no grant');
      var b = {grant: d.grant}; for (var k in body) b[k] = body[k];
      return post(API + '/campaigns/' + encodeURIComponent(CID) + path, b);
    }, function(e){ if (e.status === 401) { setMe(null); throw new Error('you are not signed in any more'); } throw e; });
  }

  // ---------------------------------------------------------------- your claims (this browser remembers them)
  var KEY = 'qccd.goal3.claims';
  function claims(){ var a = []; try { a = JSON.parse(localStorage.getItem(KEY) || '[]') || []; } catch (e) { a = []; }
    var now = Date.now();
    return a.filter(function(c){ return c && c.campaign === CID && (!c.until || c.until > now); }); }
  function keep(a){ try { localStorage.setItem(KEY, JSON.stringify(a)); } catch (e) {} }
  function remember(c){ var a = claims().filter(function(x){ return String(x.seed) !== String(c.seed); }); a.unshift(c); keep(a.slice(0, 20)); }
  function forget(seed){ keep(claims().filter(function(x){ return String(x.seed) !== String(seed); })); }
  function untilOf(x){ if (x == null) return null; var t = typeof x === 'number' ? (x < 1e12 ? x * 1000 : x) : Date.parse(x); return isNaN(t) ? null : t; }
  function showClaims(){
    var host = $('g3t-claims'); host.textContent = '';
    claims().forEach(function(c, i){
      var box = H('div', 'g3t-box'), k = CASES[c.case] || {};
      box.setAttribute('data-claim', c.case + '#' + c.seed);
      box.appendChild(H('h3', null, (i === 0 && c.fresh ? 'Claimed: ' : 'Your claim: ') + c.case));
      var p = H('p', null, 'Seed ' + c.seed + ', ' + n(c.shots) + ' shots. It is yours until ' + when(c.until) +
        ' (24 hours from the claim); after that the seed goes back to the pool.'); p.style.margin = '0';
      box.appendChild(p);
      var ol = H('ol'), li1 = H('li'), a = H('a', null, 'Download kit');
      a.href = c.kit || '#'; a.setAttribute('download', '');
      li1.appendChild(a); li1.appendChild(document.createTextNode(' (' + c.case + (c.bytes ? ', ' + Math.round(c.bytes / 1024) + ' kB' : '') +
        ') and unzip it. It needs Python with stim, numpy and the decoder its requirements.txt names.'));
      ol.appendChild(li1);
      var li2 = H('li', null, 'In the kit’s folder, run:'), row = H('div', 'g3t-cmd'), pre = H('pre'),
          cmd = 'python run.py --seed ' + c.seed + ' --shots ' + c.shots + ' --result result.json';
      pre.appendChild(H('code', null, cmd)); row.appendChild(pre);
      var cp = button('Copy command', 'goal3tasks:copy', 'alt small');
      cp.onclick = function(){ var done = function(){ cp.textContent = 'Copied'; setTimeout(function(){ cp.textContent = 'Copy command'; }, 1500); };
        try { navigator.clipboard.writeText(cmd).then(done, function(){ cp.textContent = 'Select and copy it'; }); } catch (e) { cp.textContent = 'Select and copy it'; } };
      row.appendChild(cp); li2.appendChild(row); ol.appendChild(li2);
      ol.appendChild(H('li', null, 'Press Submit result and choose the result.json it wrote. The page shows the record at once.'));
      box.appendChild(ol);
      host.appendChild(box);
    });
  }

  // ---------------------------------------------------------------- the bar: sign in, take the next task, submit
  function bar(){
    var host = $('g3t-bar'); host.textContent = '';
    if (!CAMP) return;
    if (ME === undefined) { host.appendChild(H('span', 'who', 'Checking whether you are signed in…')); return; }
    if (!ME) {
      var s = button('Sign in to take tasks', 'goal3tasks:signin'); s.onclick = signIn; host.appendChild(s);
      host.appendChild(H('span', 'who', 'Reading is open to every member. Taking a task and submitting its result are done under your own account.'));
      return;
    }
    var nx = button('Take the next task', 'goal3tasks:next'); nx.id = 'g3t-next';
    nx.onclick = function(){ claim(null, nx); };
    host.appendChild(nx);
    var inp = hint(H('input', 'g3t-vh'), 'goal3tasks:file'); inp.type = 'file'; inp.id = 'g3t-file'; inp.accept = '.json,application/json';
    var lab = H('label', 'g3t-btn alt', 'Submit result'); lab.htmlFor = 'g3t-file';
    inp.onchange = function(){ var f = inp.files && inp.files[0]; inp.value = ''; if (f) readResult(f); };
    host.appendChild(inp); host.appendChild(lab);
    host.appendChild(H('span', 'who', 'Signed in as ' + ME.name + '.'));
  }

  function claim(caseId, btn){
    if (!ME) { signIn(); return; }
    if (BUSY) return; BUSY = true;
    var label = btn.textContent; btn.disabled = true; btn.textContent = 'Claiming…';
    write('/claim', caseId ? {'case': caseId} : {}).then(function(d){
      var c = d.claim || d, k = CASES[c.case] || {}, kit = c.kit || k.kit;
      remember({campaign: CID, 'case': c.case, seed: c.seed, shots: c.shots, kit: kitHref(kit),
                bytes: (kit && kit.bytes) || (k.kit && k.kit.bytes), until: untilOf(c.expires), fresh: true});
      showClaims(); note('');
      var box = document.querySelector('#g3t-claims .g3t-box'); if (box && box.scrollIntoView) box.scrollIntoView({block: 'nearest'});
      refresh(c.case);
    }, function(e){ note('No shard was claimed: ' + e.message + '.', true); })
      .then(function(){ BUSY = false; btn.disabled = false; btn.textContent = label; });
  }

  // ---------------------------------------------------------------- a result file, checked before it is sent
  var HEX = /^[0-9a-f]{64}$/;
  function isInt(v){ return typeof v === 'number' && isFinite(v) && Math.floor(v) === v; }
  function check(r){
    var bad = [], warn = [];
    if (!r || typeof r !== 'object' || Array.isArray(r)) return {bad: ['it is not a JSON object'], warn: []};
    if (r.schema !== 'qccd.goal3_result.v1') bad.push('its schema is ' + JSON.stringify(r.schema) + ', not "qccd.goal3_result.v1"');
    if (typeof r.campaign !== 'string' || !r.campaign) bad.push('it names no campaign');
    if (typeof r['case'] !== 'string' || !/^[^\/\s]+\/[^\/\s]+$/.test(r['case'])) bad.push('its case is not <code>/<point>');
    if (typeof r.stim_sha256 !== 'string' || !HEX.test(r.stim_sha256)) bad.push('its stim_sha256 is not 64 hex digits');
    if (!isInt(r.seed) || r.seed < 0) bad.push('its seed is not a whole number');
    if (!isInt(r.shots) || r.shots <= 0) bad.push('its shots are not a positive whole number');
    if (!isInt(r.errors) || r.errors < 0 || (isInt(r.shots) && r.errors > r.shots)) bad.push('its errors are not a whole number from 0 to its shots');
    if (!r.decoder || typeof r.decoder !== 'object' || typeof r.decoder.name !== 'string') bad.push('it names no decoder');
    if (bad.length) return {bad: bad, warn: warn};
    if (r.campaign !== CID) warn.push('it is for the campaign ' + r.campaign + ', not ' + CID);
    var k = CASES[r['case']];
    if (!k) warn.push('this campaign has no case ' + r['case']);
    else {
      if (k.stim_sha256 && k.stim_sha256 !== r.stim_sha256) warn.push('it sampled a different stim circuit from the case’s');
      if (k.decoder && k.decoder.name && k.decoder.name !== r.decoder.name) warn.push('its decoder is ' + r.decoder.name + ', the case’s is ' + k.decoder.name);
    }
    var mine = claims().filter(function(c){ return String(c.seed) === String(r.seed); })[0];
    if (!mine) warn.push('this browser holds no claim on seed ' + r.seed + ' (fine if you claimed it with qccd task or elsewhere)');
    else if (mine.shots !== r.shots) warn.push('the claim was for ' + n(mine.shots) + ' shots, the result has ' + n(r.shots));
    return {bad: bad, warn: warn};
  }
  function readResult(f){
    var rd = new FileReader();
    rd.onload = function(){ var r; try { r = JSON.parse(String(rd.result)); } catch (e) { r = undefined; }
      preview(f.name, r, r === undefined ? {bad: ['it is not JSON'], warn: []} : check(r)); };
    rd.onerror = function(){ preview(f.name, undefined, {bad: ['it could not be read'], warn: []}); };
    rd.readAsText(f);
  }
  function kv(t, rows){ rows.forEach(function(x){ var tr = H('tr'); tr.appendChild(H('th', null, x[0])); tr.appendChild(H('td', null, x[1])); t.appendChild(tr); }); return t; }
  function preview(name, r, v){
    var host = $('g3t-sub'); host.hidden = false; host.textContent = ''; host.className = 'g3t-box' + (v.bad.length ? ' bad' : '');
    host.appendChild(H('h3', null, 'Submit ' + name + '?'));
    if (v.bad.length) {
      host.appendChild(H('p', 'g3t-probs', 'This is not a Goal 3 result (qccd.goal3_result.v1): ' + v.bad.join('; ') + '. Nothing was sent.'));
    } else {
      var rate = r.shots > 0 ? r.errors / r.shots : null;
      host.appendChild(kv(H('table', 'g3t-kv'), [['campaign', r.campaign], ['case', r['case']], ['seed', String(r.seed)],
        ['shots', n(r.shots)], ['errors', n(r.errors)], ['rate per shot', sci(rate)], ['decoder', r.decoder.name],
        ['stim circuit', r.stim_sha256.slice(0, 12) + '…']]));
      v.warn.forEach(function(w){ host.appendChild(H('p', 'g3t-warn', 'Note: ' + w + '. The server will say whether it accepts it.')); });
    }
    var row = H('div', 'g3t-bar');
    if (!v.bad.length) { var go = button('Send result', 'goal3tasks:send'); go.id = 'g3t-send';
      go.onclick = function(){ send(r, go); }; row.appendChild(go); }
    var no = button(v.bad.length ? 'Close' : 'Cancel', 'goal3tasks:cancel', 'alt'); no.onclick = function(){ host.hidden = true; host.textContent = ''; PENDING = null; };
    row.appendChild(no); host.appendChild(row);
    PENDING = v.bad.length ? null : r;
    if (host.scrollIntoView) host.scrollIntoView({block: 'nearest'});
  }
  function send(r, btn){
    btn.disabled = true; btn.textContent = 'Sending…';
    write('/results', {result: r}).then(function(d){
      var rec = d.record || d;
      shown(r, rec); forget(r.seed); showClaims(); refresh(r['case'], true);
    }, function(e){ btn.disabled = false; btn.textContent = 'Send result';
      var host = $('g3t-sub'), p = H('p', 'g3t-probs', 'Not sent: ' + e.message + '.'); host.appendChild(p); });
  }
  function shown(r, rec){
    var st = verdict(rec), host = $('g3t-sub');
    host.className = 'g3t-box ' + (st === 'rejected' ? 'bad' : 'ok'); host.textContent = '';
    var h = H('h3', null, st === 'rejected' ? 'Stored, and rejected' : 'Stored, and accepted'); host.appendChild(h);
    host.appendChild(H('p', null, st === 'rejected' ? 'The server keeps every result, rejected ones too, in the case’s record:'
                                                  : 'It counts towards ' + (rec['case'] || r['case']) + ' now. Its row in the case’s record:'));
    var t = H('table', 'g3t-rec'); t.appendChild(recHead()); t.appendChild(recRow(rec, r)); host.appendChild(t);
    var row = H('div', 'g3t-bar'), ok = button('Close', 'goal3tasks:cancel', 'alt'); ok.onclick = function(){ host.hidden = true; host.textContent = ''; };
    row.appendChild(ok); host.appendChild(row);
  }

  // ---------------------------------------------------------------- the record of one case
  function verdict(x){
    var s = String(x.state || x.status || x.verdict || (x.accepted === true ? 'accepted' : x.accepted === false ? 'rejected' : '')).toLowerCase();
    if (s !== 'accepted' && s !== 'rejected') s = x.reason || x.why ? 'rejected' : 'accepted';
    if (s === 'accepted' && (x.disagrees === true || x.agrees === false || x.agreement === 'disagrees')) s = 'disagrees';
    return s;
  }
  function recHead(){ var tr = H('tr'); ['who', 'when', 'seed', 'shots', 'errors', 'rate per round (95%)', 'verdict', 'why']
    .forEach(function(s){ tr.appendChild(H('th', null, s)); }); return tr; }
  function recRow(x, fallback, id){
    x = x || {}; fallback = fallback || {};
    var tr = H('tr'), st = verdict(x), k = CASES[x['case'] || fallback['case'] || id] || {}, r = C.num(k.rounds) || 1;
    var sh = C.num(x.shots != null ? x.shots : fallback.shots), e = C.num(x.errors != null ? x.errors : fallback.errors);
    var pr = C.num(x.per_round), lo = C.num(x.per_round_lo), hi = C.num(x.per_round_hi);
    if (pr == null && sh > 0 && e != null) { var w = C.wilson(e, sh); pr = C.perRound(e / sh, r); lo = C.perRound(w[0], r); hi = C.perRound(w[1], r); }
    tr.appendChild(H('td', null, x.by || x.name || x.uploader || (ME && ME.name) || '–'));
    tr.appendChild(H('td', null, when(x.created_at != null ? x.created_at : (x.created || x.at || x.time))));
    tr.appendChild(H('td', 'n', String(x.seed != null ? x.seed : (fallback.seed != null ? fallback.seed : '–'))));
    tr.appendChild(H('td', 'n', n(sh))); tr.appendChild(H('td', 'n', n(e)));
    tr.appendChild(H('td', 'n', pr == null ? '–' : sci(pr) + (hi != null && lo != null ? '  (' + sci(lo) + ' to ' + sci(hi) + ')' : '')));
    var why = x.reason || x.why || (st === 'disagrees' ? 'its 95% interval does not overlap the others’ pooled interval' : '');
    var td = H('td'); td.appendChild(chip(st, why)); tr.appendChild(td);
    tr.appendChild(H('td', 'why', why || (st === 'accepted' ? 'agrees with the rest' : '')));
    return tr;
  }
  function record(id, host){
    host.textContent = ''; host.appendChild(H('p', 'g3t-model', 'Asking the official server for the record…'));
    C.getJSON(API + '/campaigns/' + encodeURIComponent(CID) + '/cases/' + enc(id)).then(function(d){
      RECS[id] = d; drawRecord(id, host);
    }, function(e){ host.textContent = ''; host.appendChild(H('p', 'g3t-probs', 'The official server did not answer (' + e.message + '). The record is kept there; try again later.')); });
  }
  function drawRecord(id, host){
    var d = RECS[id], rs = (d && (d.results || d.record)) || [];
    host.textContent = '';
    if (!rs.length) { host.appendChild(H('p', 'g3t-model', 'No result yet. Claim a shard and be the first.')); return; }
    var acc = rs.filter(function(x){ return verdict(x) !== 'rejected'; }).length;
    host.appendChild(H('p', 'g3t-model', rs.length + (rs.length === 1 ? ' result' : ' results') + ', ' + acc + ' accepted. ' +
      'Every result stays here, accepted or not, with why.'));
    var tw = H('div', 'tw'), t = H('table', 'g3t-rec'); t.appendChild(recHead());
    rs.slice().sort(function(a, b){ return String(b.created_at || b.created || '') < String(a.created_at || a.created || '') ? -1 : 1; })
      .forEach(function(x){ t.appendChild(recRow(x, null, id)); });
    tw.appendChild(t); host.appendChild(tw);
  }

  // ---------------------------------------------------------------- the cases
  function codeOf(k){ return k.code || String(k.id).split('/')[0]; }
  function codes(){
    var have = {}, out = [];
    (CAMP.cases || []).forEach(function(k){ have[codeOf(k)] = 1; });
    D.codes.forEach(function(c){ if (have[c.code]) { out.push(c.code); delete have[c.code]; } });
    return out.concat(Object.keys(have));
  }
  function label(code){ var c = D.codes.filter(function(x){ return x.code === code; })[0]; return c ? c.short : code; }
  function tabs(){
    var host = $('g3t-tabs'); host.textContent = '';
    codes().forEach(function(code){
      var mine = CAMP.cases.filter(function(k){ return codeOf(k) === code; }),
          done = mine.filter(function(k){ return C.status(k).state === 'finished'; }).length;
      var b = hint(H('button', null, label(code) + '  ' + done + '/' + mine.length), 'goal3tasks:code'); b.type = 'button';
      b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', code === CUR ? 'true' : 'false');
      b.title = done + ' of ' + mine.length + ' cases of ' + label(code) + ' finished';
      b.onclick = function(){ CUR = code; if (location.hash !== '#' + code) history.replaceState(null, '', '#' + code); tabs(); table(); };
      host.appendChild(b);
    });
  }
  function table(){
    var host = $('g3t-table'); if (!host || !CAMP) return; host.textContent = '';
    var mine = CAMP.cases.filter(function(k){ return codeOf(k) === CUR; });
    var tw = H('div', 'tw'), t = H('table', 'g3t-cases'), hd = H('tr');
    ['case', 'status', 'progress', 'contributors', 'LER / round (95%)', ''].forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    mine.forEach(function(k){
      var s = C.status(k), tr = H('tr'), td;
      tr.id = 'case-' + k.id; tr.setAttribute('data-case', k.id);
      td = H('td', 'case'); td.appendChild(H('b', null, k.point || k.id));
      td.appendChild(H('small', null, (k.family || '') + (k.ions ? ', ' + k.ions + ' ions' : '') + (k.T_round_ms ? ', ' + (+k.T_round_ms).toFixed(1) + ' ms a round' : '')));
      tr.appendChild(td);
      td = H('td'); td.appendChild(chip(s.state, s.state === 'disputed' ? 'a result disagrees with the rest; the operator looks, nothing is deleted'
        : s.state === 'finished' ? 'enough errors or shots, from enough people, all agreeing' : 'needs more shots or more people')); tr.appendChild(td);
      td = H('td', 'n'); var T = s.target;
      td.appendChild(H('div', null, n(s.errors) + (T.errors ? ' of ' + n(T.errors) : '') + ' errors'));
      td.appendChild(H('small', null, n(s.shots) + (T.max_shots ? ' of ' + n(T.max_shots) : '') + ' shots'));
      var f = Math.min(1, Math.max(T.errors ? s.errors / T.errors : 0, T.max_shots ? s.shots / T.max_shots : 0)),
          pb = H('div', 'g3t-prog'), pi = H('i'); pi.style.width = (100 * f).toFixed(1) + '%'; pb.appendChild(pi);
      pb.setAttribute('role', 'img'); pb.setAttribute('aria-label', Math.round(100 * f) + '% of the target'); td.appendChild(pb);
      tr.appendChild(td);
      td = H('td'); td.appendChild(H('div', null, s.who.length ? s.who.join(', ') : 'nobody yet'));
      td.appendChild(H('small', null, s.who.length + (s.who.length === 1 ? ' person' : ' people') + '; a case needs ' + s.target.min_contributors)); tr.appendChild(td);
      tr.appendChild(H('td', 'n', s.pr == null ? 'no result yet' : sci(s.pr) + '  (' + sci(s.lo) + ' to ' + sci(s.hi) + ')'));
      td = H('td', 'acts');
      var kh = kitHref(k.kit);
      if (kh) { var a = H('a', 'g3-dl', 'Download kit'); a.href = kh; a.setAttribute('download', '');
        a.title = 'The case’s kit: its circuit, machine, hardware program, the fixed noisy stim circuit and run.py'; td.appendChild(a); }
      if (s.state !== 'finished') {
        var cb = button(ME ? 'Claim a shard' : 'Sign in to take tasks', ME ? 'goal3tasks:claim' : 'goal3tasks:signin', 'alt small');
        cb.onclick = ME ? function(){ claim(k.id, cb); } : signIn; td.appendChild(cb);
      }
      var rb = button('Record', 'goal3tasks:record', 'alt small'); rb.setAttribute('aria-expanded', OPEN[k.id] ? 'true' : 'false');
      rb.onclick = function(){ OPEN[k.id] = !OPEN[k.id]; if (OPEN[k.id]) delete RECS[k.id]; table(); };
      td.appendChild(rb); tr.appendChild(td);
      t.appendChild(tr);
      if (OPEN[k.id]) {
        var rr = H('tr', 'rec'), rc = H('td'); rc.colSpan = 6; rr.appendChild(rc); rr.setAttribute('data-record', k.id); t.appendChild(rr);
        rb.setAttribute('aria-controls', 'rec-' + k.id); rc.id = 'rec-' + k.id;
        if (RECS[k.id]) drawRecord(k.id, rc); else record(k.id, rc);
      }
    });
    tw.appendChild(t); host.appendChild(tw);
    var dec = mine[0] && mine[0].decoder && (mine[0].decoder.label || mine[0].decoder.name);
    if (dec) host.appendChild(H('p', 'g3t-model', 'Every case of ' + label(CUR) + ' is decoded by ' + dec + '.'));
  }
  function summary(){
    var cs = CAMP.cases || [], k = {finished: 0, unfinished: 0, disputed: 0}, who = {};
    cs.forEach(function(c){ var s = C.status(c); k[s.state]++; s.who.forEach(function(w){ who[w] = 1; }); });
    var p = $('g3t-sum'); p.textContent = '';
    p.appendChild(H('b', null, CAMP.title || CAMP.id)); p.appendChild(document.createTextNode(': ' + cs.length + ' cases, ' +
      k.finished + ' finished, ' + k.unfinished + ' unfinished, ' + k.disputed + ' disputed; ' +
      Object.keys(who).length + (Object.keys(who).length === 1 ? ' person' : ' people') + ' contributing.'));
    var m = CAMP.model || {}, bits = [CAMP.id];
    if (m.noise) bits.push('noise ' + m.noise); if (m.physics) bits.push('physics ' + m.physics);
    if (m.speed_m_s) bits.push(m.speed_m_s + ' m/s on every rail'); if (CAMP.created) bits.push('published ' + CAMP.created);
    $('g3t-model').textContent = bits.join(' · ');
  }
  function note(text, bad){ var p = $('g3t-note'); p.hidden = !text; p.textContent = text || ''; p.className = 'g3t-note' + (bad ? ' bad' : ''); }
  function render(){
    CASES = {}; (CAMP.cases || []).forEach(function(k){ CASES[k.id] = k; });
    var cs = codes(); if (cs.indexOf(CUR) < 0) CUR = cs[0];
    $('g3t-main').hidden = false; summary(); tabs(); bar(); table(); showClaims();
  }
  // after a claim or a result: the campaign again, and the case's record open
  function refresh(id, open){
    C.load(API, CID).then(function(m){ if (!m) return; CAMP = m;
      // the case it was about, on its own tab, its record open after a result
      if (id) { delete RECS[id]; if (open) OPEN[id] = true; if (CASES[id] || (m.cases || []).some(function(k){ return k.id === id; })) CUR = id.split('/')[0]; }
      render(); flash(id); }, function(){});
  }
  function flash(id){ var tr = id && document.querySelector('tr[data-case="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
    if (tr) { tr.classList.remove('flash'); void tr.offsetWidth; tr.classList.add('flash'); } }
  function fromHash(){
    var h = decodeURIComponent(location.hash.slice(1)); if (!h || !CAMP) return;
    var code = h.split('/')[0]; if (codes().indexOf(code) < 0) return;
    CUR = code; if (CASES[h]) { OPEN[h] = true; }
    tabs(); table();
    if (CASES[h]) { var tr = document.querySelector('tr[data-case="' + h.replace(/"/g, '') + '"]'); if (tr && tr.scrollIntoView) tr.scrollIntoView({block: 'center'}); }
  }
  window.addEventListener('hashchange', fromHash);

  function start(){
    if (typeof fetch !== 'function') { note('This browser cannot ask the official server.', true); return; }
    note('Asking the official server for the campaign…');
    var m = /[?&]campaign=([^&#]+)/.exec(location.search), want = m ? decodeURIComponent(m[1]) : D.campaign;
    C.load(API, want).then(function(c){
      if (!c) { note('No Goal 3 campaign is open yet. When the operator publishes one, its cases are listed here.'); return; }
      CAMP = c; CID = c.id; note(''); render(); fromHash();
    }, function(e){
      note('The official server did not answer (' + e.message + '). The cases and their records are kept there; this page lists them when it answers.', true);
      var again = button('Ask again', 'goal3tasks:retry', 'alt small'); again.style.marginLeft = '10px';
      again.onclick = start; $('g3t-note').appendChild(again);
    });
  }
  askMe(); start();
})();
"""

#: what each control on the page does, for the hover card and the agent (data-hint)
HINTS = {
    "goal3tasks:code": {"t": "Code", "d": "List the cases of this code: each architecture point of the campaign, its status, "
                                          "progress, contributors and pooled rate."},
    "goal3tasks:next": {"t": "Take the next task", "d": "Claim one shard (a seed and a number of shots) of the unfinished case "
                                                        "that most needs one; the page then shows the kit and the command to run."},
    "goal3tasks:claim": {"t": "Claim a shard", "d": "Claim one shard of this case for 24 hours: a seed no one else has, and the "
                                                    "number of shots to sample with it."},
    "goal3tasks:record": {"t": "Record", "d": "Show or hide every result submitted for this case: who, when, seed, shots, errors, "
                                              "rate, and whether it was accepted, rejected or disagrees, with why."},
    "goal3tasks:file": {"t": "Submit result", "d": "Choose the result.json that run.py wrote; the page checks it and shows its "
                                                   "campaign, case, seed, shots and errors before anything is sent."},
    "goal3tasks:send": {"t": "Send result", "d": "Upload the checked result to the official server under your name; the answer "
                                                 "is its stored record, accepted or rejected with the reason."},
    "goal3tasks:cancel": {"t": "Cancel", "d": "Put the chosen result away without sending it (or close the stored record)."},
    "goal3tasks:copy": {"t": "Copy command", "d": "Copy the command that runs this claim's shard in the kit's folder."},
    "goal3tasks:signin": {"t": "Sign in to take tasks", "d": "Open the site's sign-in: claiming a shard and submitting a "
                                                             "result are done under your own qccd.academy account."},
    "goal3tasks:retry": {"t": "Ask again", "d": "Ask the official server for the campaign again."},
}


def _codes() -> list[dict]:
    """Each Goal 3 code's short name, in Goal 3's order (the tabs' labels)."""
    from . import goal3
    try:
        d = goal3.data()
    except Exception:                       # a site build without goals/goal3 still gets the page
        d = None
    return [{"code": c["code"], "short": c["short"], "title": c["title"]} for c in (d or {}).get("codes", [])]


def page(PAGE: str, STYLE: str, *, campaign: str | None = None, codes: list[dict] | None = None) -> str:
    """board/goal3/tasks/index.html.  `campaign` pins one campaign id; by default the page shows
    the newest the server lists."""
    from . import goal3
    data = {"api": "/official/v1", "goal": "../", "campaign": campaign,
            "codes": _codes() if codes is None else codes}
    body = (
        "<h1>Goal 3: tasks</h1>"
        '<p class="sub">Every number on Goal 3 is sampled by people like you: each case is a fixed noisy circuit, '
        "and a task is one piece of its sampling, run on your own computer. A case is finished when at least "
        "two people&rsquo;s results agree.</p>"
        '<p class="g3t-back"><a href="../">&larr; Goal 3: the charts these cases fill</a></p>'
        '<div class="g3 g3t" id="g3t">'
        '<p class="g3t-note" id="g3t-note" role="status">Asking the official server for the campaign&hellip;</p>'
        '<div id="g3t-main" hidden>'
        '<p class="g3t-sum" id="g3t-sum"></p><p class="g3t-model" id="g3t-model"></p>'
        '<div class="g3t-bar" id="g3t-bar"></div>'
        '<div id="g3t-claims" aria-live="polite"></div>'
        '<div class="g3t-box" id="g3t-sub" hidden aria-live="polite"></div>'
        '<div class="g3-tabs" id="g3t-tabs" role="tablist" aria-label="Code"></div>'
        '<div id="g3t-table"></div>'
        "</div>"
        '<details class="g3t-how"><summary>How to do a task, by hand</summary><ol>'
        "<li>Press <b>Take the next task</b> (the unfinished case that most needs a shard), or <b>Claim a shard</b> "
        "on a case you choose. The shard is yours for 24 hours: a seed nobody else has, and a number of shots.</li>"
        "<li><b>Download kit</b>, unzip it, and run the command the page shows in its folder: "
        "<code>python run.py --seed S --shots N --result result.json</code>. It needs Python with stim, numpy and "
        "the case&rsquo;s decoder (the kit&rsquo;s <code>requirements.txt</code>); no QCCD code.</li>"
        "<li>Press <b>Submit result</b> and choose the <code>result.json</code> it wrote. The page shows its "
        "campaign, case, seed, shots and errors before it sends anything, and the stored record after.</li></ol>"
        "<p>You can hold several claims at once, on different computers, and run them in parallel.</p></details>"
        '<details class="g3t-how"><summary>By agent or command line</summary>'
        "<p>Sign in once on your computer, then the <code>qccd</code> command, or your AI agent through it, takes, "
        "runs and submits tasks under your name:</p>"
        "<dl><dt>qccd login</dt><dd>sign this computer in with your qccd.academy account (you allow it on the site)</dd>"
        "<dt>qccd task list</dt><dd>the campaign&rsquo;s cases and their status, as in the table above</dd>"
        "<dt>qccd task next --repeat <i>K</i></dt><dd>claim the case that most needs a shard, download its kit, run it "
        "and submit the result, <i>K</i> times over; <i>K</i> is yours to choose (leave out <code>--repeat</code> for one)</dd>"
        "<dt>qccd task run <i>code</i>/<i>point</i></dt><dd>one shard of the case you name, as the table writes it</dd>"
        "<dt>qccd task submit <i>result.json</i></dt><dd>a result you ran by hand</dd></dl></details>"
        '<details class="g3t-how"><summary>When a case is finished, and what is checked</summary>'
        "<p>Every case samples the same stim circuit, fixed when the operator compiled it; the kit carries its SHA-256. "
        "The server accepts a result only when its circuit is the case&rsquo;s, its seed was claimed by the person "
        "submitting it and not used before, its shots are the claim&rsquo;s, and its decoder is the case&rsquo;s. "
        "Anything else is rejected and still listed in the record, with why.</p>"
        "<p>A case pools its accepted results. It is <b>finished</b> once the pooled errors reach the target (or the "
        "pooled shots the maximum), at least two different people contributed, and no result disagrees. A result "
        "<b>disagrees</b> when its own 95% interval does not overlap the interval of everyone else&rsquo;s results "
        "pooled; the case is then <b>disputed</b> until the operator has looked, and nothing is deleted. Every other "
        "case is <b>unfinished</b>.</p></details>"
        "</div>"
    )
    js = SCRIPT.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    hints = "<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(HINTS) + ");</script>"
    out = PAGE.format(title="Goal 3 tasks - QCCD studio", style=STYLE, extra_css=goal3.CSS + CSS, body=body)
    # the site's wide sheet: a case's row carries six columns and three controls
    out = out.replace("<main>", '<main class="wide">', 1)
    return out.replace("</body>", hints + f"<script>{SHARED_JS}{js}</script></body>", 1)
