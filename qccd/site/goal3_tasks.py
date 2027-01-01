"""The study's joint-contribution tasks (board/goal3/tasks/): every case of its experiments, and the way to help.

The study is "Co-Designing Fault-Tolerant QCCD Quantum Memories under Realistic Noise and Shuttling"
(qccd/site/paper.py; Goal 3 in the code).  Its numbers are sampled jointly, and each open campaign of the
official server is one experiment of it (`EXPERIMENTS`, by the campaign's kind): the page lists them as
cards at its top and shows one at a time.  The noise experiment (kind `noise_ladder`) is taken in levels,
coarse to fine (`goal3_ladder.levels`): the uniform baselines, one factor at a time, compiled again, the
shuttling speed; a level with no case in the campaign is not offered.  A level filters the cases, and Take the next task and Claim a level work on the lowest
level that still needs shards (the user, 2026-12-12: the hierarchical analysis of what each part of the
noise model does to each architecture is "part of the joint-contribution task").

docs/goal3-tasks.md is the contract.  The page reads the official server at load:
`GET /official/v1/campaigns` for the newest campaign (or `?campaign=<id>`), then
`GET /official/v1/campaigns/<cid>` for its cases and their status, and a case's submissions
(`GET .../cases/<code>/<point>`) when its Submit is pressed: the case's submit box first, then every
result it has, accepted or not.  The page says where to submit in three places: under its top
buttons, in each claim's steps, and in the command-line fold-out.  Reading is open; writing (a claim, a
result) needs a signed-in person, vouched for with a site grant of purpose "tasks"
(`POST /api/leaderboard/grant`), which is sent as `{"grant": g, ...}` to the official server.

The page stands without the server: it says the server did not answer, and nothing else.
Every control is declared in window.QCCD_HINTS (docs/agent-interface.md), so a person's agent can
take and submit tasks here as the person does; `qccd task ...` does the same from a terminal.

SHARED_JS is the campaign reader both this page and Goal 3's (qccd/site/goal3.py) use: which
campaign is the newest, and one case's status in one shape, whatever optional fields the server
leaves out.  It also knows PEOPLE: the contributors whose results both pages draw in a colour of
their own.

Many at once (2026-12-05: "there are 231 cases for each gate set; it would be easier to submit all
results at once"): "Claim every case" claims one shard of every case in the chosen gate set in one
request (`POST .../claims`); the batch is kept in this browser with two downloads, claims.json and
run_all.py (qccd/site/goal3_run_all.py), which fetches every kit and runs every shard; "Submit
results" then takes any number of result files, checks each here and sends them together
(`POST .../results/batch`), and lists what the server said of each.
"""

from __future__ import annotations

import json
from pathlib import Path

#: contributors whose results Goal 3 and this page draw in a colour of their own, by the name the official
#: server gives them (the account's).  The user, 2026-12-05: "Yuewen is using RZZ gate set with Leakage
#: error, please use different color to show his results".  The colour is the name's dot and the
#: points' fill; a name itself stays in the text's colour, and a key line says what the colour means.
PEOPLE = {"Yuewen": {"colour": "#dc7000", "note": "RZZ gate set with leakage error"}}

#: the study's experiments, by the kind of campaign that samples them (or by a campaign's own name): what the page calls each (a
#: campaign's own title is the operator's, fixed when it was published), the research question it answers
#: (qccd/site/paper.py) and where the study's page draws it
EXPERIMENTS = {
    "goal3": {"n": 1, "rq": "RQ1", "name": "Every architecture under the full error model",
              "what": "Each code on each architecture point, sampled under the paper's whole error model: the time "
                      "per round and the logical error rate the study's charts compare.",
              "href": "../#results"},
    "noise_ladder": {"n": 2, "rq": "RQ2", "name": "What each part of the noise model does to each architecture",
                     "what": "Every case again with the noise model taken apart: the uniform baselines, the full "
                             "model with one factor switched off at a time, and the cases compiled again.",
                     "href": "../#gap"},
    # runs added to a published campaign are a small campaign of their own, named by its id (`expOf`)
    "goal3-ladder-helios": {"n": 2, "rq": "RQ2", "add": True, "name": "Helios without heat, added to Experiment 2",
                            "what": "Helios compiled again without transport heat and without any heat: the runs "
                                    "Helios's own cooling rule had kept out.",
                            "href": "../#gap"},
    # the noise runs of a revision's cases (goals/goal3/ladder_campaign.py build --revises), named by its whole id:
    # its name is the added campaign's above, whose words are not its own
    "goal3-ladder-helios@2": {"n": 2, "rq": "RQ2", "add": True, "name": "The noise runs of Helios compiled again",
                              "what": "The five Helios cases compiled by the validated scheduler, taken apart as "
                                      "every other case is: one factor switched off at a time, and four other "
                                      "shuttling speeds.",
                              "href": "../#gap"},
    # cases of Experiment 1's campaign compiled again (qccd/official/campaigns.py, REVISIONS): the charts draw each
    # in the place of the case it revises.  The words are the user's to change, and are held here once
    "revision": {"n": 1, "rq": "RQ1", "add": True, "name": "Cases of Experiment 1 compiled again",
                 "what": "Cases of the leaderboard's campaign compiled again by another compiler. The study's "
                         "charts draw each in the place of the case it revises, which stays on the page.",
                 "href": "../#results"},
    # published experiments compiled and sampled here (qccd/official/campaigns.py, REPRODUCTIONS).  The name is
    # the user's (2026-12-25) and is held here once: the study's page takes its group's heading from it.  It
    # answers no research question of the paper and is no numbered experiment (`plain`): the pages print its
    # name alone; `n` only places it after the two
    "reproduction": {"n": 3, "rq": "", "plain": True, "name": "Reproduced experiments",
                     "what": "Published experiments run again here, each beside the value its paper measured on a "
                             "real machine.",
                     "href": "../#reproduced"},
}

#: the campaign reader, shared with board/goal3/ (window.QCCD_G3C)
_SHARED_JS = r"""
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
  // a pool's status (campaigns.pool: the case's reference variant, or any one variant):
  // {state, shots, errors, pr, lo, hi, who, accepted, target}
  function statusOf(o, c){
    var rate = o.rate || {}, t = o.target || c.target || {};
    var state = ['finished', 'unfinished', 'disputed'].indexOf(o.status) >= 0 ? o.status : 'unfinished';
    var pr = num(rate.per_round);
    return {state: state, shots: num(o.shots) || 0, errors: num(o.errors) || 0, pr: pr,
            lo: pr == null ? null : num(rate.per_round_lo), hi: pr == null ? null : num(rate.per_round_hi),
            who: (o.contributors || []).slice(), accepted: num(o.accepted) || 0,
            target: {errors: num(t.errors), max_shots: num(t.max_shots), shard_shots: num(t.shard_shots),
                     min_contributors: num(t.min_contributors) || 2}};
  }
  // a case's status is its reference variant's: MS with the case's own decoder
  function status(c){ return statusOf(c.pool || {}, c); }
  // canonical JSON (sorted keys), as the variant key compares decoder settings
  function canon(v){
    if (Array.isArray(v)) return '[' + v.map(canon).join(',') + ']';
    if (v && typeof v === 'object') return '{' + Object.keys(v).sort().map(function(k){ return JSON.stringify(k) + ':' + canon(v[k]); }).join(',') + '}';
    return JSON.stringify(v === undefined ? null : v);
  }
  var DEC = {pymatching: 'PyMatching', bposd: 'BP-OSD', beam: 'Beam search'};
  function shipped(name){ return Object.prototype.hasOwnProperty.call(DEC, name); }
  function decName(d){ d = d || {}; return shipped(d.name) ? DEC[d.name] : (d.name || '?'); }
  // "PyMatching 2.4.0", and its settings when it has any
  function decLabel(d, settings){ d = d || {};
    var s = decName(d) + (d.version ? ' ' + d.version : ''), c = d.config && Object.keys(d.config).length ? canon(d.config) : '';
    return settings !== false && c ? s + ' ' + c : s; }
  // a case's variants (docs/goal3-tasks.md, Variants), as the server lists them under the case: every
  // gate set and decoder that has results, the reference variants first (MS with the case's own decoder
  // and settings, any version), each {vid, key, gate_set, decoder, reference, st, zip}.  A variant's vid
  // is the hash of its key alone, so one variant has one vid on every case.  With no result yet, the
  // case's reference stands for itself (no vid, no zip).  The server marks every version of the reference
  // decoder `reference` but pools only the one with the most shots: that one is the reference here, and
  // any other version is `old` (listed last, not counted: its results stay on the server).
  function variants(c){
    var p = c.pool || {}, out = [], refs = [];
    (p.variants || []).forEach(function(v){
      var x = {vid: v.vid, key: v.vid, gate_set: v.gate_set, decoder: v.decoder || {}, reference: !!v.reference,
               st: statusOf(v, c), zip: v.zip || null};
      (x.reference ? refs : out).push(x);
    });
    refs = refs.map(function(x, i){ return [x, i]; })
      .sort(function(a, b){ return (b[0].st.shots - a[0].st.shots) || (a[1] - b[1]); }).map(function(a){ return a[0]; });
    var ref = refs.shift() || {vid: null, key: 'ref', gate_set: 'ms', decoder: c.decoder || {}, reference: true, st: status(c), zip: null};
    refs.forEach(function(x){ x.reference = false; x.old = true; x.newer = newerVersion(x.decoder.version, ref.decoder.version); });
    return [ref].concat(out, refs);
  }
  // true when version a is later than b ("2.4.0" against "2.3.1"), compared number by number
  function newerVersion(a, b){
    var x = String(a || '').split(/[.+-]/), y = String(b || '').split(/[.+-]/);
    for (var i = 0; i < Math.max(x.length, y.length); i++) {
      var p = parseInt(x[i], 10), q = parseInt(y[i], 10);
      if (isNaN(p) || isNaN(q)) { if (x[i] !== y[i]) return String(x[i] || '') > String(y[i] || ''); continue; }
      if (p !== q) return p > q;
    }
    return false;
  }
  // the server's own paths (/v1/...) as this site serves them (/official/v1/...)
  function served(api, path){ return path ? api.replace(/\/v1$/, '') + path : null; }
  // GET /v1/campaigns lists the newest first; the latest created_at wins in any case, an open
  // campaign before a closed one (a closed one is shown only when no campaign is open)
  function newest(d){
    var best = null;
    function later(c){ return !best || (!c.closed && best.closed) ||
      (!!c.closed === !!best.closed && (num(c.created_at) || 0) > (num(best.created_at) || 0)); }
    ((d && d.campaigns) || []).forEach(function(c){ if (later(c)) best = c; });
    return best ? best.id : null;
  }
  function getJSON(url){
    return fetch(url, {headers: {'Accept': 'application/json'}, credentials: 'same-origin'}).then(function(r){
      return r.json().catch(function(){ return {}; }).then(function(d){
        if (!r.ok) { var e = new Error(errText(d, r.status)); e.status = r.status; throw e; } return d; }); });
  }
  function errText(d, status){
    // the official server's {error: {code, message}}, the site's {error: "..."}, FastAPI's {detail}
    var e = d && (d.error || d.detail);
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
      // {campaign, manifest, cases: [{id, status, shots, errors, rate, contributors, ...}]}: one object,
      // the manifest's fields, and each manifest case with its pool beside it
      return getJSON(api + '/campaigns/' + encodeURIComponent(cid)).then(function(d){
        var m = d.manifest || {}, pools = {}, out = {};
        (d.cases || []).forEach(function(x){ pools[x.id] = x; });
        for (var k in m) out[k] = m[k];
        out.id = d.campaign || m.id || cid;
        out.closed = !!d.closed; out.closed_reason = d.closed_reason || '';
        out.cases = (m.cases || []).map(function(c){ var x = {}; for (var j in c) x[j] = c[j]; x.pool = pools[c.id] || {}; return x; });
        return out; });
    });
  }
  // Every open campaign of the given kinds, the newest first, each as `load` gives one: the study's page draws
  // the board's campaign, the campaigns that add cases to it, and the reproductions, as one study.  `list` is
  // the server's list of every campaign (the progress bar's).  A server from before kinds lists one kind:
  // then the newest campaign alone, as `load` picks it.
  function loadOpen(api, kinds){
    return getJSON(api + '/campaigns?kind=all').then(function(d){
      var open = ((d && d.campaigns) || []).filter(function(c){ return !c.closed && kinds.indexOf(c.kind || 'goal3') >= 0; });
      open.sort(function(a, b){ return (num(b.created_at) || 0) - (num(a.created_at) || 0); });
      return Promise.all(open.map(function(c){
        return load(api, c.id).then(function(m){ if (m) m.kind = m.kind || c.kind || 'goal3'; return m; }, function(){ return null; }); }))
        .then(function(ms){ return {list: d, open: ms.filter(function(m){ return m && !m.closed; })}; });
    }, function(e){
      if (e.status !== 400 && e.status !== 404) throw e;
      return load(api, null).then(function(m){ if (m) m.kind = m.kind || 'goal3'; return {list: null, open: m && !m.closed ? [m] : []}; });
    });
  }
  // people drawn in a colour of their own (PEOPLE in qccd/site/goal3_tasks.py): a name keeps the text's
  // colour, with a dot of the person's colour beside it, and a key line says what the colour means
  var PEOPLE = __PEOPLE__;
  function person(name){ return Object.prototype.hasOwnProperty.call(PEOPLE, name) ? PEOPLE[name] : null; }
  function dot(name){ var p = person(name), d = document.createElement('i'); d.className = 'g3-pdot';
    d.style.background = p.colour; d.setAttribute('aria-hidden', 'true'); d.title = name + ': ' + p.note; return d; }
  // names, comma-separated, each marked person's with its dot; `none` when there are none
  function whoEl(names, none, tag){
    var s = document.createElement(tag || 'span'); names = names || [];
    if (!names.length) { s.textContent = none == null ? 'nobody yet' : none; return s; }
    names.forEach(function(nm, i){ if (i) s.appendChild(document.createTextNode(', ')); s.appendChild(document.createTextNode(nm));
      if (person(nm)) s.appendChild(dot(nm)); });
    return s;
  }
  // how a point pooled from `names` is marked: null, or {colour, who, all: every contributor is marked}
  function markOf(names){ var ps = (names || []).filter(person); if (!ps.length) return null;
    return {colour: person(ps[0]).colour, who: ps[0], all: ps.length === names.length}; }
  // the key: one line per marked person among `names` (hidden when there is none)
  function legendEl(names){
    var seen = {}, out = document.createElement('p'); out.className = 'g3-plegend';
    (names || []).forEach(function(nm){ if (!person(nm) || seen[nm]) return; seen[nm] = 1;
      var s = document.createElement('span'); s.appendChild(dot(nm)); s.appendChild(document.createTextNode(nm + ': ' + person(nm).note));
      out.appendChild(s); });
    out.hidden = !Object.keys(seen).length; return out;
  }
  // the study's experiments, by a campaign's kind (EXPERIMENTS in qccd/site/goal3_tasks.py)
  var EXPS = __EXPERIMENTS__;
  // a campaign's words: its whole id's, else its name's (the id before @), else its kind's
  function expOf(c){ var id = String((c && c.id) || ''); return EXPS[id] || EXPS[id.split('@')[0]] || EXPS[(c && c.kind) || 'goal3'] || EXPS.goal3; }
  // what a page calls a campaign's experiment: its number and name, or the name alone (`plain`)
  function expLabel(c){ var x = expOf(c); return x.plain ? x.name : 'Experiment ' + x.n + ' · ' + x.name; }
  // the experiments in their order, runs added to one after it, then the newest first
  function byExp(a, b){ var x = expOf(a), y = expOf(b); return x.n - y.n || (x.add ? 1 : 0) - (y.add ? 1 : 0) || (num(b.created_at) || 0) - (num(a.created_at) || 0); }
  function el(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function count(v){ return Number(v).toLocaleString('en-US'); }
  // a share as the bar's words: one decimal under 10%, so a start shows as more than "0%"
  function pct(done, tot){ var v = tot ? 100 * done / tot : 0; return (v > 0 && v < 10 ? v.toFixed(1) : String(Math.round(v))) + '%'; }
  // a bar: `done` of `tot` finished, and after them, lighter, `more`: the cases whose results reached the
  // target from one person and wait only for a second (the server's `reached`)
  function meter(done, tot, label, more){
    var f = tot ? Math.min(1, Math.max(0, done / tot)) : 0, g = tot ? Math.min(1 - f, Math.max(0, (more || 0) / tot)) : 0,
        b = el('div', 'g3p-bar'), i = el('i');
    i.style.width = (100 * f).toFixed(2) + '%'; if (!f) i.style.minWidth = '0';
    b.setAttribute('role', 'progressbar'); b.setAttribute('aria-valuemin', '0'); b.setAttribute('aria-valuemax', String(tot));
    b.setAttribute('aria-valuenow', String(done)); b.setAttribute('aria-label', label);
    b.title = count(done) + ' of ' + count(tot) + ' finished (' + pct(done, tot) + ')' +
      (g ? '; ' + count(more) + ' more wait only for a second person (' + pct(more, tot) + ')' : '');
    b.appendChild(i);
    if (g) { var w = el('i', 'w'); w.style.width = (100 * g).toFixed(2) + '%'; b.appendChild(w);
      b.setAttribute('aria-valuetext', count(done) + ' finished, ' + count(more) + ' more waiting for a second person'); }
    return b;
  }
  // The main progress bar at the top of the study's pages (the user, 2026-12-13: "A main progress bar at
  // top: How many percentage data points have been completed").  A data point is a case of an open
  // campaign: one code on one architecture point under one noise model.  `list` is GET /v1/campaigns?kind=all;
  // `tasks` is the Tasks page from here (a line an experiment, each a link to its cases), or null on that page.
  // A case whose results reached the target from one person is not finished, but the bar shows it, lighter,
  // with its own count (the project lead, 2026-12-13: "you should also show the progress change if only one
  // person make submission"): the campaign's `reached`.
  function overall(host, list, tasks){
    var open = ((list && list.campaigns) || []).filter(function(c){ return !c.closed && num(c.cases) > 0; });
    // the study's data points are its numbered experiments': a campaign beside the study (a reproduction of a
    // published experiment, `plain`) keeps a line of its own below and is no part of the study's count
    var study = open.filter(function(c){ return !expOf(c).plain; });
    host.textContent = ''; host.hidden = !study.length; if (!study.length) return;
    open.sort(byExp);
    var tot = 0, done = 0, bad = 0, wait = 0;
    study.forEach(function(c){ var k = c.counts || {}; tot += num(c.cases) || 0; done += num(k.finished) || 0; bad += num(k.disputed) || 0;
      wait += num(c.reached) || 0; });
    var h = el('p', 'g3p-h'); h.appendChild(el('b', null, pct(done, tot)));
    h.appendChild(el('span', null, 'of the study’s data points are finished: ' + count(done) + ' of ' + count(tot)));
    if (tasks != null) { var go = el('a', null, 'Take a case →'); go.href = tasks; h.appendChild(go); }
    host.appendChild(h);
    if (wait) { var hw = el('p', 'g3p-h g3p-w'); hw.appendChild(el('b', null, '+' + pct(wait, tot)));
      hw.appendChild(el('span', null, 'have reached their target from one person and wait only for a second: ' + count(wait)));
      host.appendChild(hw); }
    host.appendChild(meter(done, tot, 'Data points finished, all experiments', wait));
    if (tasks != null && open.length > 1) open.forEach(function(c){
      var x = expOf(c), k = c.counts || {}, t = num(c.cases) || 0, d = num(k.finished) || 0, r = num(c.reached) || 0,
          row = el('div', 'g3p-row');
      var a = el('a', null, expLabel(c)); a.href = tasks + '?campaign=' + encodeURIComponent(c.id);
      row.appendChild(a); row.appendChild(el('span', 'n', count(d) + ' of ' + count(t) + ' · ' + pct(d, t) +
        (r ? ' · ' + count(r) + ' waiting for a second person' : '')));
      row.appendChild(meter(d, t, 'Data points finished, ' + (x.plain ? x.name : 'experiment ' + x.n), r)); host.appendChild(row); });
    host.appendChild(el('p', 'g3p-note', 'A data point is one case: a code on an architecture point under one noise model. ' +
      'It is finished once its pooled results hold enough logical errors, from at least two people who agree.' +
      (wait ? ' The lighter part of the bar is the cases that reached their target from one person: one agreeing result ' +
              'from anyone else finishes each.' : '') +
      (bad ? ' ' + count(bad) + (bad === 1 ? ' is' : ' are') + ' disputed.' : '')));
  }
  return {num: num, wilson: wilson, perRound: perRound, status: status, statusOf: statusOf, variants: variants,
          expOf: expOf, expLabel: expLabel, byExp: byExp, overall: overall, loadOpen: loadOpen,
          canon: canon, served: served, shipped: shipped, decName: decName, decLabel: decLabel,
          newest: newest, getJSON: getJSON, errText: errText, load: load,
          person: person, whoEl: whoEl, markOf: markOf, legendEl: legendEl};
})();
"""
SHARED_JS = _SHARED_JS.replace("__PEOPLE__", json.dumps(PEOPLE)).replace("__EXPERIMENTS__", json.dumps(EXPERIMENTS))

CSS = """
.g3t .g3t-camp{font:13px/1.5 var(--sans);color:var(--ink2);margin:0 0 8px}
.g3t .g3t-exps{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;margin:10px 0 8px}
.g3t button.g3t-exp,.g3t button.g3t-lv{all:unset;box-sizing:border-box;cursor:pointer;display:flex;flex-direction:column;
 border:1px solid var(--line);background:var(--paper);color:var(--ink2);font-family:var(--sans)}
.g3t button.g3t-exp{gap:6px;padding:14px 16px;border-radius:12px;font-size:14px;line-height:1.45}
.g3t button.g3t-lv{gap:3px;padding:8px 12px;border-radius:10px;font-size:12.5px;line-height:1.3;flex:1 1 170px;max-width:260px}
.g3t button.g3t-exp:hover,.g3t button.g3t-lv:hover{border-color:var(--accent)}
.g3t button.g3t-exp:focus-visible,.g3t button.g3t-lv:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3t button.g3t-exp[aria-pressed="true"],.g3t button.g3t-lv[aria-pressed="true"]{border-color:var(--accent);
 box-shadow:inset 0 0 0 1px var(--accent);background:var(--soft)}
.g3t .g3t-exp .k{font:700 11px/1 var(--sans);letter-spacing:.08em;text-transform:uppercase;color:#a8611a}
.g3t .g3t-exp b{font:600 16px/1.3 var(--sans);color:var(--head)}
.g3t .g3t-exp .c,.g3t .g3t-lv small{color:var(--ink);font-variant-numeric:tabular-nums}
.g3t .g3t-exp .c{font-size:12.5px;margin-top:auto}
.g3t .g3t-lv b{font:600 13.5px/1.3 var(--sans);color:var(--head)}
.g3t .g3t-exp .g3t-prog,.g3t .g3t-lv .g3t-prog{width:100%;margin:2px 0 0}
.g3t .g3t-lvrow{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 6px}
.g3t .g3t-rule{border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;background:var(--paper);
 padding:12px 18px 12px 16px;margin:12px 0 14px;font:14.5px/1.55 var(--sans);color:var(--ink)}
.g3t .g3t-rule h3{font:600 16px/1.3 var(--sans);color:var(--head);margin:0 0 4px}
.g3t .g3t-rule p{margin:4px 0}
.g3t .g3t-rule ol{margin:6px 0 8px;padding-left:22px}
.g3t .g3t-rule li{margin:5px 0}
.g3t .g3t-rule p.g3t-goal{border-top:1px solid var(--line);padding-top:8px;margin-top:8px}
.g3t .g3t-rule p.g3t-goal span.below{color:#8a4b00;font-weight:600}
.g3t h2.g3t-h{font:600 18px/1.3 var(--sans);color:var(--head);margin:18px 0 4px}
/* a reproduction's recorded rows: one block an experiment */
.g3t .g3t-rec h3{font:600 16px/1.3 var(--sans);color:var(--head);margin:18px 0 4px}
.g3t .g3t-rec h4{font:600 14.5px/1.3 var(--sans);color:var(--head);margin:0 0 4px}
.g3t .g3t-recbox{border:1px solid var(--line);border-radius:10px;background:var(--paper);padding:12px 14px;margin:12px 0;scroll-margin-top:70px}
.g3t p.g3t-recnote{font-size:13.5px;line-height:1.5;margin:6px 0;max-width:86ch}
.g3t table.g3t-rect td.recw{max-width:300px;font-size:12.5px}
.g3t table.g3t-rect td small{display:block}
.g3t ul.g3t-recw{font-size:13px;line-height:1.5;margin:8px 0;padding-left:20px;max-width:96ch}
.g3t p.g3t-recdl{font-size:13px;margin:8px 0 0}
.g3t p.g3t-recdl a{margin-right:6px}
.g3t table.g3t-cases td.case small.g3t-lvtag{color:#a8611a;font-weight:600}
.g3t .g3t-camp select{font:inherit;max-width:100%}
.g3t table.g3t-cases td.case small.g3t-lad{color:var(--ink)}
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
.g3t .g3t-prog{display:flex;width:110px;height:5px;border-radius:3px;background:var(--grid);margin:5px 0 0;overflow:hidden}
.g3t .g3t-prog i{display:block;flex:none;height:100%;background:var(--accent)}
.g3t .g3t-prog i.w{opacity:.38}
.g3t td.acts{white-space:normal;min-width:210px;max-width:270px}
.g3t td.acts>*{margin:0 6px 6px 0;vertical-align:middle}
.g3t td.rate{white-space:nowrap}
.g3t td.rate small{display:block;color:var(--ink2);font-size:12px}
.g3t td.why small{display:block;color:var(--ink2);font-size:12px;margin-top:3px;white-space:normal}
.g3t td.acts small.g3t-warn{display:block;white-space:normal;font-size:11.5px;margin:2px 0 0}
.g3t tr.flash>td{animation:g3tflash 1.6s ease-out}
@keyframes g3tflash{from{background:#fff4c2}to{background:transparent}}
@media (prefers-reduced-motion:reduce){.g3t tr.flash>td{animation:none}}
.g3t details.g3t-how{margin:16px 0 0;font:14px/1.55 var(--sans);color:var(--ink2)}
.g3t details.g3t-how summary{cursor:pointer;color:var(--accent);font-weight:600}
.g3t details.g3t-how dt{font-family:var(--mono);font-size:13px;color:var(--ink);margin-top:6px}
.g3t details.g3t-how dd{margin:2px 0 0 18px}
.g3t .g3t-remind{font:13.5px/1.5 var(--sans);color:var(--ink);margin:2px 0 10px;padding:6px 10px;border-left:3px solid var(--accent);
 background:var(--soft);border-radius:0 6px 6px 0}
.g3t .g3t-step3 .g3t-btn{margin-left:6px;vertical-align:middle}
.g3t .g3t-casesub{margin:2px 0 12px;background:#fff}
.g3t .g3t-casesub h3{margin-bottom:4px}
.g3t .g3t-box h4,.g3t h4.g3t-subh{font:600 14px/1.3 var(--sans);margin:8px 0 4px;color:var(--head)}
.g3t h4.g3t-stored.ok{color:#17693a}.g3t h4.g3t-stored.bad{color:#a3261b}
.g3t tr.panel>td{background:var(--card);padding:8px 10px 12px}
.g3t table.g3t-subs{margin:4px 0;font-size:12.5px}
.g3t table.g3t-subs td.why{max-width:260px;color:var(--ink2)}
.g3t table.g3t-subs td.dec{max-width:220px}
.g3t td.dec small,.g3t table.g3t-vars td small{display:block;color:var(--ink2);font-size:12px;max-width:320px;overflow-wrap:anywhere}
.g3t select.g3t-gs{font:13px var(--sans);padding:5px 6px;border:1px solid var(--line);border-radius:8px;background:var(--paper);max-width:180px}
.g3t label.g3t-gsl{font:13.5px var(--sans);color:var(--ink2)}
.g3t ul.g3t-decs{margin:4px 0 0;padding-left:18px;font-size:13px}
.g3t ul.g3t-decs li{margin:3px 0}
.g3t tr.variants>td{padding:0 10px 10px 18px;border-bottom:1px solid var(--line)}
.g3t table.g3t-vars{margin:0;font-size:12.5px;background:var(--card);border-radius:8px}
.g3t table.g3t-vars th{font-size:10.5px}
.g3t table.g3t-vars tr.old td{color:var(--ink2)}
.g3t .g3t-oldtg{margin:6px 0 0;padding:2px 8px;font:12px var(--sans);color:var(--ink2);background:none;border:1px solid var(--line);border-radius:6px;cursor:pointer}
.g3t .g3t-ref{display:inline-block;margin-left:6px;font:600 11px/1 var(--sans);padding:3px 6px;border-radius:999px;
 background:var(--soft);color:var(--accent);border:1px solid #c9d8f0}
.g3t form.g3t-form fieldset{border:1px solid var(--line);border-radius:10px;padding:8px 14px 12px;margin:8px 0;background:var(--paper)}
.g3t form.g3t-form legend{font:600 14px var(--sans);color:var(--head);padding:0 6px}
.g3t .g3t-fixed{margin:2px 0 8px;font-size:13px;color:var(--ink2)}
.g3t label.g3t-f,.g3t div.g3t-f{display:grid;grid-template-columns:190px minmax(0,1fr);gap:4px 12px;align-items:start;margin:6px 0}
.g3t .g3t-f .l,.g3t .g3t-kinds .l{font-size:13px;color:var(--ink);padding-top:5px}
.g3t .g3t-f small{grid-column:2;color:var(--ink2);font-size:12px}
.g3t .g3t-f input,.g3t .g3t-f textarea,.g3t .g3t-f select{font:13px var(--sans);padding:6px 8px;border:1px solid #cfd3dc;border-radius:8px;
 background:#fff;color:var(--ink);width:100%;max-width:520px}
.g3t .g3t-f textarea{font-family:var(--mono);font-size:12.5px}
.g3t .g3t-f label.g3t-btn{justify-self:start}
.g3t .g3t-other{border-top:1px dashed var(--line);margin-top:8px;padding-top:4px}
.g3t .g3t-kinds{display:grid;grid-template-columns:190px auto auto 1fr;gap:12px;align-items:center;margin:6px 0}
.g3t .g3t-radio{font-size:13px;white-space:nowrap}
.g3t ul.g3t-probs{margin:6px 0;padding-left:18px;color:#9a3412;font-size:13px}
.g3t .g3t-scroll{max-height:380px;overflow:auto;border:1px solid var(--line);border-radius:8px;background:#fff;margin:8px 0}
.g3t .g3t-scroll table{margin:0}
.g3t .g3t-box details{margin:6px 0}
.g3t .g3t-box details summary{cursor:pointer;color:var(--ink2)}
.g3t .g3t-dls{margin:4px 0}
.g3t .g3t-dls .g3t-btn{margin:0 6px 4px 0}
@media (max-width:640px){.g3t label.g3t-f,.g3t div.g3t-f{grid-template-columns:1fr}.g3t .g3t-f small{grid-column:1}
 .g3t .g3t-kinds{grid-template-columns:1fr}}
"""

SCRIPT = r"""
(function(){
  var D = __DATA__, API = D.api, C = window.QCCD_G3C;
  var $ = function(id){ return document.getElementById(id); };
  var ME, CID = null, CAMP = null, CASES = {}, CUR = null, OPEN = {}, SUBS = {}, SHOWOLD = {}, BUSY = false;
  // the level shown of a campaign taken in levels (0: every level)
  var LEVEL = 0, LVOF = {};
  (D.levels || []).forEach(function(L){ L.steps.forEach(function(s){ LVOF[s] = L.n; }); });
  var SS = '⁰¹²³⁴⁵⁶⁷⁸⁹';
  function H(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function sci(v){ if (v == null || !(v >= 0)) return '–'; if (v === 0) return '0'; var e = Math.floor(Math.log10(v)), m = v / Math.pow(10, e);
    return m.toFixed(2) + '×10' + String(e).replace('-', '⁻').replace(/\d/g, function(d){ return SS[+d]; }); }
  function n(v){ return v == null ? '–' : Number(v).toLocaleString('en-US'); }
  // the server's times are Unix seconds (created_at, expires)
  function when(t){
    if (t == null) return '–';
    var d = new Date(t * 1000);
    return d.toLocaleString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  }
  function enc(id){ return String(id).split('/').map(encodeURIComponent).join('/'); }
  // a manifest's kit.url is relative to Goal 3's page (the server refuses any other)
  function kitHref(k){ return k && k.url ? D.goal + k.url : null; }
  var WORD = {finished: 'Finished', unfinished: 'Unfinished', disputed: 'Disputed',
              accepted: 'Accepted', rejected: 'Rejected', disagrees: 'Accepted, disagrees'};
  var GLYPH = {finished: '✓', unfinished: '◔', disputed: '!', accepted: '✓', rejected: '✗', disagrees: '≠'};
  function chip(state, title){ var s = H('span', 'chip ' + state); s.appendChild(H('span', null, GLYPH[state] || ''));
    s.lastChild.setAttribute('aria-hidden', 'true'); s.appendChild(document.createTextNode(WORD[state] || state));
    if (title) s.title = title; return s; }
  function hint(el, k){ el.setAttribute('data-hint', k); return el; }
  // a rate per round, its 95% interval on a second line (the tables keep to the sheet)
  function rateTd(pr, lo, hi, none){ var td = H('td', 'n rate');
    if (pr == null) { td.textContent = none || '–'; return td; }
    td.appendChild(document.createTextNode(sci(pr))); td.appendChild(H('small', null, sci(lo) + ' to ' + sci(hi))); return td; }
  function button(label, k, cls){ var b = hint(H('button', 'g3t-btn' + (cls ? ' ' + cls : ''), label), k); b.type = 'button'; return b; }

  // ---------------------------------------------------------------- who is reading
  function signIn(){ var s = $('qc-signin'); if (s) s.click(); else location.href = '/'; }
  function setMe(u){ var was = ME; ME = u || null; if (was === undefined || !!was !== !!ME || (was && ME && was.name !== ME.name)) { bar(); table(); drawBatch(); } }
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
  // every campaign's claims are kept (the experiments are worked on side by side); the page shows this one's.
  // A claim is its campaign, case and seed: two cases' first shards carry the same seed.
  function allClaims(){ var a = []; try { a = JSON.parse(localStorage.getItem(KEY) || '[]') || []; } catch (e) { a = []; }
    var now = Date.now();
    return a.filter(function(c){ return c && c.campaign && (!c.until || c.until > now); }); }
  function claims(){ return allClaims().filter(function(c){ return c.campaign === CID; }); }
  function keep(a){ try { localStorage.setItem(KEY, JSON.stringify(a)); } catch (e) {} }
  function sameClaim(x, id, seed){ return x.campaign === CID && x['case'] === id && String(x.seed) === String(seed); }
  function remember(c){ var a = allClaims().filter(function(x){ return !sameClaim(x, c['case'], c.seed); }); a.unshift(c); keep(a.slice(0, 60)); }
  function forget(id, seed){ keep(allClaims().filter(function(x){ return !sameClaim(x, id, seed); })); }
  function untilOf(x){ return x == null ? null : x * 1000; }
  // where to submit, said wherever a person might wonder
  var REMIND = 'Ran a task? Submit its result.json here: press Submit results above (one file, or every file of a batch at once), ' +
    'or Submit on the case’s row.';

  // ---------------------------------------------------------------- gate sets: chosen when claiming
  function gsLabel(g){ var x = D.gate_sets[g]; return x ? x.label : String(g); }
  function gsName(g){ var x = D.gate_sets[g]; return x ? x.name : String(g); }
  // a case's circuit and kit in one gate set (the manifest's gate_sets; a manifest without them has MS only)
  function gsOf(k, g){ if (k.gate_sets) return k.gate_sets[g] || null; return g === 'ms' ? {stim_sha256: k.stim_sha256, kit: k.kit} : null; }
  function gsWhyNot(k, g){ return (k.gate_sets_refused || {})[g] || 'the operator has no ' + gsName(g) + ' compile of this case'; }
  var GSEL = {};                                     // the gate set chosen for a claim, by case ('' = Take the next task)
  function gsSelect(k, key, hintKey, onchange){
    var sel = hint(H('select', 'g3t-gs'), hintKey), want = GSEL[key] || 'ms';
    Object.keys(D.gate_sets).forEach(function(g){
      var o = H('option', null, gsLabel(g)); o.value = g;
      if (k && !gsOf(k, g)) { o.disabled = true; o.textContent = gsLabel(g) + ' — not for this case: ' + gsWhyNot(k, g); }
      sel.appendChild(o);
    });
    if (k && !gsOf(k, want)) want = 'ms';
    sel.value = want;
    sel.onchange = function(){ GSEL[key] = sel.value; if (onchange) onchange(sel.value); };
    return sel;
  }

  // ---------------------------------------------------------------- your claims
  // the decoders run.py runs, and a person's own
  function decoderHelp(k){
    var ul = H('ul', 'g3t-decs'), own = (k.decoder || {}).name;
    [['pymatching', 'PyMatching'], ['bposd', 'BP-OSD (ldpc: product-sum BP, OSD-CS; its settings on the command line, as the kit’s README.md says)'],
     ['beam', 'Beam search (IonQ’s; set QCCD_BEAM_DECODER to its code)']].forEach(function(d){
      var li = H('li'); li.appendChild(H('code', null, '--decoder ' + d[0]));
      li.appendChild(document.createTextNode(' ' + d[1] + (d[0] === own ? ': this case’s own decoder, the reference' : '')));
      ul.appendChild(li);
    });
    var li = H('li'); li.appendChild(H('code', null, '--decoder-module FILE.py:FACTORY --decoder-name NAME --decoder-version VERSION'));
    li.appendChild(document.createTextNode(' your own decoder on circuit.stim (FILE, FACTORY, NAME and VERSION are yours to name). ' +
      'The Submit form then asks what it is, a link, and its source, so that anyone can run it again.'));
    ul.appendChild(li);
    return ul;
  }
  function showClaims(){
    var host = $('g3t-claims'); host.textContent = '';
    claims().forEach(function(c, i){
      var box = H('div', 'g3t-box'), k = CASES[c.case] || {}, gs = c.gate_set || 'ms';
      box.setAttribute('data-claim', c.case + '#' + c.seed);
      box.appendChild(H('h3', null, (i === 0 && c.fresh ? 'Claimed: ' : 'Your claim: ') + c.case + ', gate set ' + gsLabel(gs)));
      var p = H('p', null, 'Seed ' + c.seed + ', ' + n(c.shots) + ' shots. It is yours until ' + when(c.until / 1000) +
        ' (24 hours from the claim); after that the seed goes back to the pool.'); p.style.margin = '0';
      box.appendChild(p);
      var ol = H('ol'), li1 = H('li'), a = H('a', null, 'Download kit');
      a.href = c.kit || '#'; a.setAttribute('download', '');
      li1.appendChild(a); li1.appendChild(document.createTextNode(' (' + c.case + ', ' + gsName(gs) + (c.bytes ? ', ' + Math.round(c.bytes / 1024) + ' kB' : '') +
        ') and unzip it. It needs Python with stim, numpy and the decoder its requirements.txt names; a case whose ' +
        'noise model leaks (qccd-noise@8 and later) also needs Clifft, on Python 3.12 or newer (requirements.txt names it).'));
      ol.appendChild(li1);
      var li2 = H('li', null, 'In the kit’s folder, run:'), row = H('div', 'g3t-cmd'), pre = H('pre'),
          cmd = c.command || 'python run.py --seed ' + c.seed + ' --shots ' + c.shots + ' --result result.json';
      pre.appendChild(H('code', null, cmd)); row.appendChild(pre);
      var cp = button('Copy command', 'goal3tasks:copy', 'alt small');
      cp.onclick = function(){ var done = function(){ cp.textContent = 'Copied'; setTimeout(function(){ cp.textContent = 'Copy command'; }, 1500); };
        try { navigator.clipboard.writeText(cmd).then(done, function(){ cp.textContent = 'Select and copy it'; }); } catch (e) { cp.textContent = 'Select and copy it'; } };
      row.appendChild(cp); li2.appendChild(row);
      li2.appendChild(H('div', 'g3t-model', 'With any decoder: add one of these to the command (without one, run.py uses the case’s own):'));
      li2.appendChild(decoderHelp(k));
      ol.appendChild(li2);
      var li3 = H('li', 'g3t-step3', REMIND + ' '), sb = button('Submit', 'goal3tasks:submit', 'small');
      sb.title = 'Open ' + c.case + '’s row: its submit form, and its submissions';
      sb.onclick = function(){ openCase(c.case); }; li3.appendChild(sb); ol.appendChild(li3);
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
    if (CAMP.closed) {
      host.appendChild(H('span', 'who', 'This campaign is closed to new claims: ' + (CAMP.closed_reason || 'the operator closed it') +
        '. Its cases and every submission stay readable.'));
      return;
    }
    var nx = button('Take the next task', 'goal3tasks:next'); nx.id = 'g3t-next';
    // in levels, the page chooses: the level shown, or the lowest that still needs a shard
    nx.onclick = function(){ if (leveled()) claimNext(nx); else claim(null, nx); };
    if (leveled()) nx.title = LEVEL ? 'One shard of the case of Level ' + LEVEL + ' that most needs one'
      : 'One shard of the case that most needs one, in the lowest level that is not finished';
    host.appendChild(nx);
    var lab = H('label', 'g3t-gsl', 'Gate set ');
    lab.appendChild(gsSelect(null, '', 'goal3tasks:gateset', function(v){ if (ASK) { ASK = v; drawBatch(); } })); host.appendChild(lab);
    var all = button(leveled() ? 'Claim a level' : 'Claim every case', 'goal3tasks:claimall', 'alt'); all.id = 'g3t-all';
    all.title = leveled() ? 'One shard of every unfinished case of a level in the gate set chosen (' + D.batch + ' at most), claimed at once'
      : 'One shard of every case in the gate set chosen, claimed at once, to run together and submit together';
    all.onclick = function(){ ASK = GSEL[''] || 'ms'; drawBatch(); var b = $('g3t-batch'); if (b && b.scrollIntoView) b.scrollIntoView({block: 'nearest'}); };
    host.appendChild(all);
    host.appendChild(picker('g3t-file', 'goal3tasks:file', 'Submit results', 'g3t-btn alt', '', true));
    host.appendChild(H('span', 'who', 'Signed in as ' + ME.name + '.'));
  }
  // a file picker behind a button-like label; `want` is the case a row's form takes ('' for any); `many`
  // takes any number of files: one opens its case's form, several are sent together (readMany)
  function picker(id, key, text, cls, want, many){
    var f = document.createDocumentFragment(), inp = hint(H('input', 'g3t-vh'), key), lab = H('label', cls, text);
    inp.type = 'file'; inp.id = id; inp.accept = '.json,application/json'; lab.htmlFor = id; if (many) inp.multiple = true;
    inp.onchange = function(){ var fs = [].slice.call(inp.files || []); inp.value = '';
      if (fs.length > 1) readMany(fs); else if (fs[0]) readResult(fs[0], want); };
    f.appendChild(inp); f.appendChild(lab); return f;
  }

  function claim(caseId, btn){
    if (!ME) { signIn(); return; }
    if (BUSY) return; BUSY = true;
    var gs = GSEL[caseId || ''] || 'ms', label = btn.textContent; btn.disabled = true; btn.textContent = 'Claiming…';
    var body = {gate_set: gs}; if (caseId) body['case'] = caseId;
    write('/claim', body).then(function(c){
      // the claim itself: {claim (its id), case, seed, shots, expires, gate_set, kit, command, ...}
      var g = c.gate_set || gs, k = CASES[c.case] || {}, kit = c.kit || (gsOf(k, g) || {}).kit;
      remember({campaign: CID, 'case': c.case, seed: c.seed, shots: c.shots, gate_set: g, kit: kitHref(kit), bytes: kit && kit.bytes,
                command: c.command, until: untilOf(c.expires), fresh: true});
      showClaims(); note('');
      var box = document.querySelector('#g3t-claims .g3t-box'); if (box && box.scrollIntoView) box.scrollIntoView({block: 'nearest'});
      refresh(c.case);
    }, function(e){ note('No shard was claimed: ' + e.message + '.', true); })
      .then(function(){ BUSY = false; btn.disabled = false; btn.textContent = label; });
  }

  // ---------------------------------------------------------------- a campaign taken in levels (the noise experiment)
  // a case's level: the lowest level any of its steps is on (one circuit can stand for several steps)
  function levelOf(k){ var ss = (k.ladder && k.ladder.steps) || [], best = 0;
    ss.forEach(function(s){ var v = LVOF[s]; if (v && (!best || v < best)) best = v; }); return best; }
  function leveled(){ return !!CAMP && CAMP.kind === 'noise_ladder' && (D.levels || []).length > 0; }
  function inLevel(k){ return !LEVEL || !leveled() || k._lv === LEVEL; }
  function levelName(lv){ var L = (D.levels || []).filter(function(x){ return x.n === lv; })[0]; return L ? 'Level ' + lv + ' (' + L.title + ')' : 'every level'; }
  // the cases of a level a claim from here may take: unfinished, with a circuit in the gate set, not already
  // claimed from this browser.  The neediest first: the fewest people, then the fewest shots, then one code
  // after another (each code's first such case before any code's second), so no code waits for the others.
  function needy(gs, lv){
    var held = {}, rank = {};
    claims().forEach(function(c){ held[c['case']] = 1; });
    batches().forEach(function(b){ b.claims.forEach(function(c){ held[c['case']] = 1; }); });
    // a case's place among its code's cases of the level, whatever their state: a case taken keeps its place
    return CAMP.cases.map(function(k, i){ return {k: k, i: i, s: C.status(k)}; })
      .filter(function(x){ return x.k._lv === lv && gsOf(x.k, gs); })
      .map(function(x){ x.r = rank[x.k.code] = (rank[x.k.code] || 0) + 1; return x; })
      .filter(function(x){ return x.s.state === 'unfinished' && !held[x.k.id]; })
      .sort(function(a, b){ return a.s.who.length - b.s.who.length || a.s.shots - b.s.shots || a.r - b.r || a.i - b.i; })
      .map(function(x){ return x.k; });
  }
  // the level to work on: the one shown, else the lowest that still has such a case (0: none has)
  function workLevel(gs){
    if (LEVEL) return LEVEL;
    for (var i = 0; i < D.levels.length; i++) if (needy(gs, D.levels[i].n).length) return D.levels[i].n;
    return 0;
  }
  function claimNext(btn){
    var gs = GSEL[''] || 'ms', lv = workLevel(gs), pick = lv ? needy(gs, lv)[0] : null;
    if (!pick) { note('No unfinished case of ' + levelName(LEVEL) + ' needs a ' + gsName(gs) + ' shard from you now' +
      (LEVEL ? ': choose another level.' : '.'), true); return; }
    GSEL[pick.id] = gs; claim(pick.id, btn);
  }
  function levels(){
    var host = $('g3t-levels'); if (!host) return; host.textContent = ''; host.hidden = !leveled(); if (!leveled()) return;
    var row = H('div', 'g3t-lvrow'); row.setAttribute('role', 'group'); row.setAttribute('aria-label', 'Level');
    [{n: 0, title: 'Every level'}].concat(D.levels).forEach(function(L){
      var mine = CAMP.cases.filter(function(k){ return !L.n || k._lv === L.n; }),
          done = mine.filter(function(k){ return C.status(k).state === 'finished'; }).length;
      if (L.n && !mine.length) return;               // a level this campaign has no case of (one built before it)
      var b = hint(H('button', 'g3t-lv'), 'goal3tasks:level'); b.type = 'button'; b.setAttribute('data-level', String(L.n));
      b.setAttribute('aria-pressed', LEVEL === L.n ? 'true' : 'false');
      b.appendChild(H('b', null, (L.n ? 'Level ' + L.n + ' · ' : '') + L.title));
      b.appendChild(H('small', null, n(done) + ' of ' + n(mine.length) + ' cases finished'));
      b.appendChild(progress(mine.length ? done / mine.length : 0));
      if (L.about) b.title = L.about;
      b.onclick = function(){ LEVEL = L.n; ASK = null; levels(); tabs(); bar(); table(); drawBatch(); };
      row.appendChild(b);
    });
    host.appendChild(row);
    var cur = D.levels.filter(function(x){ return x.n === LEVEL; })[0];
    host.appendChild(H('p', 'g3t-model', cur ? cur.about
      : 'The levels go from the coarsest question to the finest. They are filled in order: Take the next task takes the lowest level that still needs a shard.'));
  }
  // the criterion's first condition and the goal, with this campaign's own numbers: its target of logical errors
  // (and the interval that count gives, 1.96 / sqrt(F) of the rate) and its cases' shot caps
  function rule(){
    var el = $('g3t-rule-data'), g = $('g3t-rule-goal'); if (!el || !g || !CAMP) return;
    var es = {}, lo = Infinity, hi = 0;
    (CAMP.cases || []).forEach(function(k){ var t = k.target || {};
      if (t.errors > 0) es[t.errors] = 1;
      if (t.max_shots > 0) { lo = Math.min(lo, t.max_shots); hi = Math.max(hi, t.max_shots); } });
    var E = Object.keys(es).map(Number).sort(function(a, b){ return a - b; });
    if (!E.length || !hi) return;
    var pct = function(F){ return Math.round(100 * 1.959963984540054 / Math.sqrt(F)); };
    el.textContent = 'Its pooled logical errors reach ' + (E.length === 1 ? n(E[0]) : n(E[0]) + ' to ' + n(E[E.length - 1])) +
      ', where the rate is known to within ±' + pct(E[0]) + '%. A case whose rate is too low to count that many stops at its cap of pooled shots instead (' +
      (lo === hi ? n(lo) : n(lo) + ' to ' + n(hi)) + ' shots here).';
    var below = E[0] < D.goal_errors;
    g.className = below ? 'below' : '';
    g.textContent = below ? 'This run of the experiment was published with a target of ' + n(E[0]) + ' logical errors (±' + pct(E[0]) +
      '%), below the goal.' : 'This experiment’s target is the goal: ' + n(E[0]) + ' logical errors a case.';
  }
  // a small bar: the share `f` finished and, lighter after it, the share `g` waiting only for a second person
  function progress(f, g){ var pb = H('div', 'g3t-prog'), pi = H('i'); f = Math.min(1, Math.max(0, f)); g = Math.min(1 - f, Math.max(0, g || 0));
    pi.style.width = (100 * f).toFixed(1) + '%'; pb.appendChild(pi);
    if (g) { var pw = H('i', 'w'); pw.style.width = (100 * g).toFixed(1) + '%'; pb.appendChild(pw); }
    pb.setAttribute('role', 'img');
    pb.setAttribute('aria-label', Math.round(100 * f) + '% finished' + (g ? ', ' + Math.round(100 * g) + '% waiting for a second person' : ''));
    return pb; }

  // ---------------------------------------------------------------- many at once: one shard of every case in a gate set
  // (docs/goal3-tasks.md, Many at once).  A batch is kept in this browser with its two files: claims.json
  // (every claim, its seed, shots and kit) and run_all.py, which downloads every kit and runs every shard.
  var BKEY = 'qccd.goal3.batches', BMEM = null, ASK = null;
  function allBatches(){ if (BMEM) return BMEM; try { return JSON.parse(localStorage.getItem(BKEY) || '[]') || []; } catch (e) { return []; } }
  function batches(){ var now = Date.now();
    return allBatches().filter(function(b){ return b && b.campaign === CID && (b.claims || []).length && (!b.until || b.until > now); }); }
  // `a`: this campaign's batches; another campaign's stay as they are
  function keepBatches(a){ var now = Date.now();
    a = a.concat(allBatches().filter(function(b){ return b && b.campaign !== CID && (b.claims || []).length && (!b.until || b.until > now); }));
    try { localStorage.setItem(BKEY, JSON.stringify(a)); BMEM = null; } catch (e) { BMEM = a; } }
  // the cases a batch passed over, counted by why
  function passedOver(sk){
    var by = {}, W = {already_claimed: 'already claimed by you', gate_set_unavailable: 'without a circuit in this gate set',
                      rate_limited: 'over a limit'};
    (sk || []).forEach(function(x){ var w = W[x.code] || x.code || 'refused'; by[w] = (by[w] || 0) + 1; });
    return Object.keys(by).map(function(w){ return by[w] + ' ' + w; }).join(', ');
  }
  function drawBatch(){
    var host = $('g3t-batch'); if (!host) return; host.textContent = '';
    if (!CAMP) return;
    if (ASK && ME && !CAMP.closed) host.appendChild(askBox(ASK));
    batches().forEach(function(b){ host.appendChild(batchBox(b)); });
  }
  // Claim every case asks first: how many shards, for how long, and what comes after
  function askBox(gs){
    var box = H('div', 'g3t-box'), lv = leveled() ? workLevel(gs) : 0, every = leveled() ? (lv ? needy(gs, lv) : []) : null,
        ks = every ? every.slice(0, D.batch) : CAMP.cases.filter(function(k){ return gsOf(k, gs); });
    box.setAttribute('data-ask', gs);
    var after = 'The page then gives you claims.json and run_all.py, which download every kit and run every shard on your computer; ' +
      'you submit the results together.';
    if (every) {
      // a level at a time: its unfinished cases, the neediest first, as many as one request takes
      box.setAttribute('data-level', String(lv));
      box.appendChild(H('h3', null, ks.length ? 'Claim one shard of every unfinished case of ' + levelName(lv) + ' in ' + gsLabel(gs) + '?'
        : 'No case of ' + levelName(LEVEL) + ' needs a ' + gsName(gs) + ' shard from you now'));
      box.appendChild(H('p', null, ks.length ? every.length + ' unfinished ' + (every.length === 1 ? 'case' : 'cases') + ' of this level ' +
        (every.length === 1 ? 'has' : 'have') + ' a ' + gsName(gs) + ' circuit and no claim from this browser' +
        (every.length > ks.length ? '; one request takes ' + D.batch + ', the neediest first (claim again for the rest)' : '') +
        ': that is ' + ks.length + ' seeds, each yours for 24 hours. ' + after
        : 'Every case with a ' + gsName(gs) + ' circuit is finished, disputed, or already claimed from this browser.'));
    } else {
      box.appendChild(H('h3', null, 'Claim one shard of every case in ' + gsLabel(gs) + '?'));
      box.appendChild(H('p', null, ks.length + ' of the campaign’s ' + CAMP.cases.length + ' cases have a ' + gsName(gs) + ' circuit: that is ' +
        ks.length + ' seeds, each yours for 24 hours (a case you already hold a ' + gsName(gs) + ' claim on is passed over). ' + after));
    }
    var row = H('div', 'g3t-bar'), go = button('Claim ' + ks.length + ' shards', 'goal3tasks:claimall-go'), no = button('Cancel', 'goal3tasks:cancel', 'alt');
    go.id = 'g3t-all-go'; go.disabled = !ks.length;
    go.onclick = function(){ claimAll(gs, go, every ? ks.map(function(k){ return k.id; }) : null); };
    no.onclick = function(){ ASK = null; drawBatch(); };
    row.appendChild(go); row.appendChild(no); box.appendChild(row);
    return box;
  }
  function claimAll(gs, btn, ids){
    if (!ME) { signIn(); return; }
    if (BUSY) return; BUSY = true;
    btn.disabled = true; btn.textContent = 'Claiming…';
    // `ids`: the cases named (a level's); without them, every case of the campaign in the gate set
    write('/claims', ids ? {gate_set: gs, cases: ids} : {gate_set: gs}).then(function(d){
      // {campaign, gate_set, claims: [claim_task's own], skipped: [{case, code, reason}]}
      var cs = (d.claims || []).map(function(c){ var k = c.kit || {};
        return {'case': c['case'], seed: c.seed, shots: c.shots, gate_set: c.gate_set || gs, expires: c.expires,
                kit: {sha256: k.sha256, bytes: k.bytes, url: k.url, download: k.download,
                      download_url: k.download ? new URL(C.served(API, k.download), location.href).href : null}}; });
      ASK = null;
      if (cs.length) {
        keepBatches([{campaign: CID, gate_set: d.gate_set || gs, at: Date.now(), claims: cs, skipped: d.skipped || [],
                      until: Math.max.apply(null, cs.map(function(c){ return untilOf(c.expires) || 0; }))}].concat(batches()).slice(0, 6));
        note('');
      } else note('No shard was claimed: the cases were ' + passedOver(d.skipped) + '.', true);
      drawBatch();
      var box = document.querySelector('#g3t-batch .g3t-box'); if (box && box.scrollIntoView) box.scrollIntoView({block: 'nearest'});
      refresh();
    }, function(e){ note('No shard was claimed: ' + e.message + '.', true); drawBatch(); })
      .then(function(){ BUSY = false; });
  }
  function batchName(b){ var d = new Date(b.at), p = function(v){ return ('0' + v).slice(-2); };
    return 'claims-' + b.gate_set + '-' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()) + '.json'; }
  // the batch as run_all.py reads it: each claim with its kit's full address
  function claimsFile(b){
    return JSON.stringify({schema: 'qccd.goal3_claims.v1', campaign: b.campaign, gate_set: b.gate_set,
      server: new URL(API.replace(/\/v1$/, ''), location.href).href.replace(/\/$/, ''), claims: b.claims, skipped: b.skipped}, null, 1) + '\n';
  }
  function save(name, text, type){
    var u = URL.createObjectURL(new Blob([text], {type: type})), a = H('a'); a.href = u; a.download = name;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(function(){ URL.revokeObjectURL(u); }, 5000);
  }
  function batchBox(b){
    var box = H('div', 'g3t-box'), gs = b.gate_set, name = batchName(b);
    box.setAttribute('data-batch', String(b.at));
    box.appendChild(H('h3', null, 'Your batch: ' + b.claims.length + (b.claims.length === 1 ? ' shard' : ' shards') + ' in ' + gsLabel(gs)));
    var p = H('p', null, 'Claimed ' + when(b.at / 1000) + '; every seed is yours until ' + when(b.until / 1000) + '. ' +
      n(b.claims.reduce(function(t, c){ return t + (c.shots || 0); }, 0)) + ' shots in all.'); p.style.margin = '0';
    box.appendChild(p);
    if ((b.skipped || []).length) {
      var det = H('details'); det.appendChild(H('summary', null, b.skipped.length + ' cases passed over: ' + passedOver(b.skipped)));
      var ul = H('ul', 'g3t-decs'); b.skipped.forEach(function(x){ ul.appendChild(H('li', null, x['case'] + ': ' + x.reason)); });
      det.appendChild(ul); box.appendChild(det);
    }
    var ol = H('ol'), li1 = H('li', null, 'Save both files in one folder:'), dl = H('div', 'g3t-dls');
    var d1 = button('Download ' + name, 'goal3tasks:batch-claims', 'alt small'), d2 = button('Download run_all.py', 'goal3tasks:batch-script', 'alt small');
    d1.onclick = function(){ save(name, claimsFile(b), 'application/json'); };
    d2.onclick = function(){ save('run_all.py', D.run_all, 'text/x-python'); };
    dl.appendChild(d1); dl.appendChild(d2); li1.appendChild(dl); ol.appendChild(li1);
    var li2 = H('li', null, 'In that folder, run:'), row = H('div', 'g3t-cmd'), pre = H('pre'), cmd = 'python run_all.py ' + name;
    pre.appendChild(H('code', null, cmd)); row.appendChild(pre); li2.appendChild(row);
    li2.appendChild(H('div', 'g3t-model', 'It downloads each case’s kit (checking its SHA-256), runs every shard with its own seed and writes ' +
      'each result into results/. Add --jobs 4 to run four at a time, and any of run.py’s decoder options after -- (as in -- --decoder bposd). ' +
      'Stopped? Run it again: it skips the shards already done. Each kit needs Python with stim, numpy and its decoder.'));
    ol.appendChild(li2);
    ol.appendChild(H('li', 'g3t-step3', 'Then submit every result at once: press Submit results above and choose all the files in results/ ' +
      '(or run qccd task submit results/).'));
    box.appendChild(ol);
    var row2 = H('div', 'g3t-bar'), fg = button('Forget this batch', 'goal3tasks:batch-forget', 'alt small');
    fg.title = 'Remove it from this browser; its claims stay yours on the server until they expire';
    fg.onclick = function(){ keepBatches(batches().filter(function(x){ return x.at !== b.at; })); drawBatch(); };
    row2.appendChild(fg); box.appendChild(row2);
    return box;
  }
  // results the server accepted: their claims are done, in the claim list and in every batch
  function dropSeeds(rs){
    if (!rs.length) return;
    var gone = {}; rs.forEach(function(r){ gone[r['case'] + '#' + r.seed] = 1; });
    keep(allClaims().filter(function(c){ return c.campaign !== CID || !gone[c['case'] + '#' + c.seed]; }));
    keepBatches(batches().map(function(b){ var x = {}; for (var k in b) x[k] = b[k];
      x.claims = b.claims.filter(function(c){ return !gone[c['case'] + '#' + c.seed]; }); return x; })
      .filter(function(b){ return b.claims.length; }));
  }

  // ---------------------------------------------------------------- many result files, sent together
  var MANY = null, PKG = {pymatching: 'pymatching', bposd: 'ldpc', beam: 'beam'};
  function readText(f){ return new Promise(function(ok){ var rd = new FileReader();
    rd.onload = function(){ ok(String(rd.result)); }; rd.onerror = function(){ ok(null); }; rd.readAsText(f); }); }
  function readMany(fs){
    Promise.all(fs.map(readText)).then(function(texts){
      var seen = {};
      MANY = {items: fs.map(function(f, i){
        var t = texts[i], r; try { r = t == null ? undefined : JSON.parse(t); } catch (e) { r = undefined; }
        var why = t == null ? ['it could not be read'] : r === undefined ? ['it is not JSON'] : check(r, '').bad.slice();
        if (!why.length && r.campaign !== CID) why.push('it is a result of the campaign ' + r.campaign + ', and this page submits to ' + CID);
        if (!why.length) { var key = r['case'] + '#' + r.seed;
          if (seen[key]) why.push('it repeats ' + seen[key] + ': the same case and seed'); else seen[key] = f.name; }
        return {name: f.name, raw: r, r: why.length ? null : completed(r), why: why};
      }), desc: '', url: '', out: null, err: ''};
      drawMany(); var h = $('g3t-many'); if (h && h.scrollIntoView) h.scrollIntoView({block: 'nearest'});
    });
  }
  // what run.py may leave out, filled in as `qccd task submit` fills it: the gate set (the claim's for that seed,
  // else the case's gate set whose circuit the file sampled), a shipped decoder's version, {} for no settings
  function completed(r){
    r = JSON.parse(JSON.stringify(r)); var k = CASES[r['case']], d = r.decoder;
    if (!r.gate_set) { var c = claimFor(r['case'], r.seed);
      if (c) r.gate_set = c.gate_set || 'ms';
      else Object.keys(D.gate_sets).forEach(function(g){ var x = gsOf(k, g); if (!r.gate_set && x && x.stim_sha256 === r.stim_sha256) r.gate_set = g; }); }
    if (d && typeof d === 'object') {
      if (!d.version && PKG[d.name]) { var v = (r.versions || {})[PKG[d.name]]; if (v) d.version = v; }
      if (d.config == null) d.config = {};
    }
    return r;
  }
  function claimFor(id, seed){ var hit = null;
    batches().concat([{claims: claims()}]).forEach(function(b){ b.claims.forEach(function(c){
      if (!hit && c['case'] === id && String(c.seed) === String(seed)) hit = c; }); });
    return hit; }
  // a decoder of the person's own that does not say what it is or where it lives: asked once for all
  function lacks(r){ var d = r.decoder || {}; return !!d.name && !C.shipped(d.name) && (!d.description || !d.url); }
  function drawMany(){
    var host = $('g3t-many'); if (!host) return; host.textContent = ''; host.hidden = !MANY; if (!MANY) return;
    var M = MANY; host.className = 'g3t-box';
    if (M.out) { manyOut(host, M); return; }
    var ok = M.items.filter(function(x){ return x.r; }), ask = ok.filter(function(x){ return lacks(x.r); }), off = M.items.length - ok.length;
    host.appendChild(H('h3', null, 'Submit ' + M.items.length + ' results at once?'));
    host.appendChild(H('p', null, ok.length + ' ready to send' + (off ? '; ' + off + ' refused here, and not sent (why is in the last column)' : '') +
      '. Nothing is sent before you press Send. The server checks each result on its own, as it checks one, and keeps every one, accepted or not.'));
    if (ask.length) {
      var names = {}; ask.forEach(function(x){ names[x.r.decoder.name] = 1; });
      var fs = H('div', 'g3t-form');
      fs.appendChild(H('p', 'g3t-model', ask.length + ' of them ran a decoder of your own (' + Object.keys(names).join(', ') +
        ') and do not say what it is or where to find it: say it once, for all of them.'));
      var de = input('goal3tasks:m-desc', M.desc, {area: 1, rows: 2}); de.oninput = function(){ M.desc = de.value; update(); };
      fs.appendChild(field('What it is (required)', de, 'one or two sentences'));
      var ur = input('goal3tasks:m-url', M.url, {type: 'url', placeholder: 'https://'}); ur.oninput = function(){ M.url = ur.value; update(); };
      fs.appendChild(field('Link to its code or paper (required)', ur));
      host.appendChild(fs);
    }
    var tw = H('div', 'tw g3t-scroll'), t = H('table', 'g3t-subs'), hd = H('tr');
    ['file', 'case', 'gate set', 'decoder', 'seed', 'shots', 'errors', 'checked here'].forEach(function(x){ hd.appendChild(H('th', null, x)); });
    t.appendChild(hd);
    M.items.forEach(function(x){
      var tr = H('tr'), r = x.r || (x.raw && typeof x.raw === 'object' && !Array.isArray(x.raw) ? x.raw : {});
      tr.setAttribute('data-file', x.name);
      tr.appendChild(H('td', null, x.name));
      tr.appendChild(H('td', null, typeof r['case'] === 'string' ? r['case'] : '–'));
      tr.appendChild(H('td', null, typeof r.gate_set === 'string' ? gsName(r.gate_set) : '–'));
      tr.appendChild(H('td', null, r.decoder && typeof r.decoder === 'object' ? C.decLabel(r.decoder, false) : '–'));
      tr.appendChild(H('td', 'n', isInt(r.seed) ? String(r.seed) : '–'));
      tr.appendChild(H('td', 'n', isInt(r.shots) ? n(r.shots) : '–')); tr.appendChild(H('td', 'n', isInt(r.errors) ? n(r.errors) : '–'));
      tr.appendChild(H('td', 'why', x.r ? 'ready' : 'not sent: ' + x.why.join('; ')));
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    var probs = H('ul', 'g3t-probs'); host.appendChild(probs);
    var row = H('div', 'g3t-bar'), go = button('Send ' + ok.length + (ok.length === 1 ? ' result' : ' results'), 'goal3tasks:send-many');
    go.id = 'g3t-send-many'; go.onclick = function(){ sendMany(go); };
    var no = button('Cancel', 'goal3tasks:cancel', 'alt'); no.onclick = function(){ MANY = null; drawMany(); };
    row.appendChild(go); row.appendChild(no); host.appendChild(row);
    function update(){ var ps = [];
      if (!ok.length) ps.push('none of these files can be sent');
      if (ask.length && !M.desc.trim()) ps.push('say what your decoder is, in a sentence or two');
      if (ask.length && !/^https?:\/\/\S+$/.test(M.url.trim())) ps.push('give a link to its code or paper (http or https)');
      probs.textContent = ''; ps.forEach(function(x){ probs.appendChild(H('li', null, x)); });
      probs.hidden = !ps.length; go.disabled = !!ps.length; go.title = ps.length ? 'Not yet: ' + ps.join('; ') : ''; }
    update();
  }
  // the decoder files the results carry, each sent once (sources, by SHA-256); a text two results disagree on stays with each
  function lean(rs){
    var texts = {}, clash = {}, sources = {}, any = false;
    rs.forEach(function(r){ var s = (r.decoder || {}).source;
      if (s && s.kind === 'file' && typeof s.text === 'string' && HEX.test(s.sha256 || '')) {
        if (texts[s.sha256] != null && texts[s.sha256] !== s.text) clash[s.sha256] = 1;
        texts[s.sha256] = s.text; } });
    Object.keys(texts).forEach(function(h){ if (!clash[h]) { sources[h] = texts[h]; any = true; } });
    rs = rs.map(function(r){ var s = (r.decoder || {}).source;
      if (!(s && s.kind === 'file' && sources[s.sha256] != null)) return r;
      var c = JSON.parse(JSON.stringify(r)); delete c.decoder.source.text; return c; });
    return any ? {results: rs, sources: sources} : {results: rs};
  }
  function sendMany(btn){
    var M = MANY, items = M.items.filter(function(x){ return x.r; });
    if (!items.length || BUSY) return; BUSY = true;
    var rs = items.map(function(x){ var r = JSON.parse(JSON.stringify(x.r)), d = r.decoder;
      if (lacks(r)) { if (!d.description) d.description = M.desc.trim(); if (!d.url) d.url = M.url.trim(); }
      return r; });
    var recs = [], starts = [];
    for (var i = 0; i < rs.length; i += D.batch) starts.push(i);
    btn.disabled = true; btn.textContent = 'Sending…';
    // at most D.batch results a request (the server's MAX_BATCH), one request after another
    starts.reduce(function(prev, at){ return prev.then(function(){
      btn.textContent = 'Sending ' + Math.min(at + D.batch, rs.length) + ' of ' + rs.length + '…';
      return write('/results/batch', lean(rs.slice(at, at + D.batch))).then(function(d){
        (d.records || []).forEach(function(rec){ recs[at + rec.index] = rec; }); }); }); }, Promise.resolve())
      .then(function(){ finish(''); }, function(e){ finish(e.message); });
    function finish(err){
      BUSY = false; M.err = err;
      M.out = items.map(function(x, j){ return {name: x.name, r: x.r,
        rec: recs[j] || {status: 'not_submitted', reason: err ? 'the sending stopped: ' + err : 'not sent', 'case': x.r['case']}}; });
      dropSeeds(M.out.filter(function(o){ return o.rec.status === 'accepted'; }).map(function(o){ return o.r; }));
      drawMany(); showClaims(); drawBatch(); refresh();
    }
  }
  // what the server said of each: the ones not accepted first
  function manyOut(host, M){
    var k = {accepted: 0, rejected: 0, error: 0, not_submitted: 0};
    M.out.forEach(function(o){ k[o.rec.status] = (k[o.rec.status] || 0) + 1; });
    host.className = 'g3t-box ' + (k.accepted === M.out.length ? 'ok' : 'bad');
    host.appendChild(H('h3', null, 'Sent ' + (M.out.length - k.not_submitted) + ' of ' + M.out.length + ' results: ' + k.accepted + ' accepted, ' +
      k.rejected + ' rejected' + (k.error ? ', ' + k.error + ' not taken' : '') + (k.not_submitted ? ', ' + k.not_submitted + ' not sent' : '')));
    host.appendChild(H('p', null, 'Each one the server took is listed under its case’s Submit, accepted or not, with why; the accepted ones count ' +
      'towards their cases now.' + (M.err ? ' The sending stopped: ' + M.err + '.' : '')));
    var tw = H('div', 'tw g3t-scroll'), t = H('table', 'g3t-subs'), hd = H('tr');
    ['file', 'case', 'gate set', 'seed', 'verdict, and why'].forEach(function(x){ hd.appendChild(H('th', null, x)); });
    t.appendChild(hd);
    M.out.slice().sort(function(a, b){ return (a.rec.status === 'accepted') - (b.rec.status === 'accepted'); }).forEach(function(o){
      var tr = H('tr'), rec = o.rec, td = H('td', 'why');
      tr.setAttribute('data-file', o.name);
      tr.appendChild(H('td', null, o.name)); tr.appendChild(H('td', null, o.r['case']));
      tr.appendChild(H('td', null, gsName(o.r.gate_set || 'ms'))); tr.appendChild(H('td', 'n', String(o.r.seed)));
      if (rec.status === 'accepted' || rec.status === 'rejected') {
        var st = verdict(rec), why = st === 'rejected' ? (rec.reasons || []).join('; ') : (AGREE[rec.agreement] || '');
        td.appendChild(chip(st, why)); if (why) td.appendChild(H('small', null, why));
      } else { td.appendChild(H('span', null, rec.status === 'error' ? 'not taken' : 'not sent')); td.appendChild(H('small', null, rec.reason || '')); }
      tr.appendChild(td); t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    var row = H('div', 'g3t-bar'), cl = button('Close', 'goal3tasks:cancel', 'alt');
    cl.onclick = function(){ MANY = null; drawMany(); }; row.appendChild(cl); host.appendChild(row);
  }

  // ---------------------------------------------------------------- a result file, checked before it is sent
  var HEX = /^[0-9a-f]{64}$/;
  function isInt(v){ return typeof v === 'number' && isFinite(v) && Math.floor(v) === v; }
  // what stops a file at once: not a result, or a result for another case than the form's
  function check(r, want){
    var bad = [];
    if (!r || typeof r !== 'object' || Array.isArray(r)) return {bad: ['it is not a JSON object'], schema: true};
    if (r.schema !== 'qccd.goal3_result.v1') bad.push('its schema is ' + JSON.stringify(r.schema) + ', not "qccd.goal3_result.v1"');
    if (typeof r.campaign !== 'string' || !r.campaign) bad.push('it names no campaign');
    if (typeof r['case'] !== 'string' || !/^[^\/\s]+\/[^\/\s]+$/.test(r['case'])) bad.push('its case is not <code>/<point>');
    if (typeof r.stim_sha256 !== 'string' || !HEX.test(r.stim_sha256)) bad.push('its stim_sha256 is not 64 hex digits');
    if (!isInt(r.seed) || r.seed < 0) bad.push('its seed is not a whole number');
    if (!isInt(r.shots) || r.shots <= 0) bad.push('its shots are not a positive whole number');
    if (!isInt(r.errors) || r.errors < 0 || (isInt(r.shots) && r.errors > r.shots)) bad.push('its errors are not a whole number from 0 to its shots');
    if (r.decoder != null && typeof r.decoder !== 'object') bad.push('its decoder is not an object');
    if (bad.length) return {bad: bad, schema: true};
    if (want && r['case'] !== want) return {bad: ['it is a result for ' + r['case'] + ', not for ' + want +
      ': submit it on that case’s row, or with Submit result at the top']};
    if (!CASES[r['case']]) return {bad: ['this campaign (' + CID + ') has no case ' + r['case']]};
    return {bad: []};
  }
  // the form, one per case: the file, then what the person ran
  var FORM = {}, PREV = {}, STORED = {}, HOSTS = {};
  function readResult(f, want){
    var rd = new FileReader();
    rd.onload = function(){
      var r; try { r = JSON.parse(String(rd.result)); } catch (e) { r = undefined; }
      var v = r === undefined ? {bad: ['it is not JSON'], schema: true} : check(r, want);
      if (v.bad.length) { PREV[want] = {name: f.name, v: v}; delete STORED[want]; drawSub(want); scrollTo_(want); return; }
      // a good file opens its case's form, wherever it was chosen
      var id = r['case']; delete PREV[want]; if (!want) drawSub('');
      FORM[id] = formFrom(f.name, r); delete STORED[id];
      if (want) { drawSub(id); scrollTo_(id); } else openCase(id);
    };
    rd.onerror = function(){ PREV[want] = {name: f.name, v: {bad: ['it could not be read'], schema: true}}; drawSub(want); };
    rd.readAsText(f);
  }
  function scrollTo_(key){ var h = subHost(key); if (h && h.scrollIntoView) h.scrollIntoView({block: 'nearest'}); }
  // the form's fields, filled from the file where it says them
  function formFrom(name, r){
    var k = CASES[r['case']], d = r.decoder || {}, src = d.source || {}, gs = r.gate_set;
    if (!gs) Object.keys(D.gate_sets).forEach(function(g){ var x = gsOf(k, g); if (x && x.stim_sha256 === r.stim_sha256) gs = g; });
    return {name: name, r: r, gs: gs || 'ms', dec: !d.name ? (k.decoder || {}).name || 'pymatching' : C.shipped(d.name) ? d.name : 'other',
            ver: d.version || ((r.versions || {})[d.name] || ''), cfg: JSON.stringify(d.config || {}),
            oname: C.shipped(d.name) ? '' : (d.name || ''), odesc: d.description || '', ourl: d.url || '',
            kind: src.kind === 'pip' ? 'pip' : src.kind === 'file' ? 'file' : '', req: src.requirement || '', entry: src.entry || '',
            file: src.kind === 'file' && src.text ? {filename: src.filename, sha256: src.sha256, text: src.text, bytes: src.text.length} : null};
  }
  function subHost(key){ return key ? HOSTS[key] : $('g3t-sub'); }
  function kv(t, rows){ rows.forEach(function(x){ var tr = H('tr'); tr.appendChild(H('th', null, x[0])); tr.appendChild(H('td', null, x[1])); t.appendChild(tr); }); return t; }
  // what is wrong with the form against its file and its case: each problem a sentence; none, and it can be sent
  function problems(F){
    var r = F.r, k = CASES[r['case']], d = r.decoder || {}, out = [], g = gsOf(k, F.gs);
    if (!g) out.push('this case has no ' + gsName(F.gs) + ' circuit: ' + gsWhyNot(k, F.gs));
    else if (g.stim_sha256 !== r.stim_sha256) out.push('the file sampled another circuit than this case’s in the ' + gsName(F.gs) + ' gate set');
    if (r.gate_set && r.gate_set !== F.gs) out.push('the file says gate set ' + gsName(r.gate_set) + ', the form ' + gsName(F.gs));
    var nm = F.dec === 'other' ? F.oname.trim() : F.dec;
    if (!nm) out.push('name your decoder');
    else if (F.dec === 'other' && C.shipped(nm)) out.push(nm + ' is one of the decoders run.py ships: choose it in the list');
    if (d.name && nm && d.name !== nm) out.push('the file says decoder ' + d.name + ', the form ' + nm);
    if (!F.ver.trim()) out.push('give the decoder’s version');
    else if (d.version && d.version !== F.ver.trim()) out.push('the file says version ' + d.version + ', the form ' + F.ver.trim());
    var cfg = null; try { cfg = JSON.parse(F.cfg || '{}'); } catch (e) { cfg = undefined; }
    if (!cfg || typeof cfg !== 'object' || Array.isArray(cfg)) out.push('the settings are not a JSON object');
    else if (d.config && C.canon(d.config) !== C.canon(cfg)) out.push('the file’s decoder settings are ' + C.canon(d.config) + ', the form’s ' + C.canon(cfg));
    if (F.dec === 'other') {
      if (!F.odesc.trim()) out.push('say what your decoder is, in a sentence or two');
      if (!/^https?:\/\/\S+$/.test(F.ourl.trim())) out.push('give a link to its code or paper (http or https)');
      if (!F.kind) out.push('give its source: a published package, or a file');
      else if (F.kind === 'pip') {
        if (!F.req.trim()) out.push('give the package’s pip requirement (as in somedecoder==1.2.3)');
        if (!/^[A-Za-z_][\w.]*:[A-Za-z_]\w*$/.test(F.entry.trim())) out.push('give its factory as module:function (as in somedecoder.qccd:make)');
      } else {
        if (!F.file) out.push('choose its .py file');
        else if (F.file.bytes > 1048576) out.push('its file is over 1 MB');
        if (!/^[A-Za-z_]\w*:[A-Za-z_]\w*$/.test(F.entry.trim())) out.push('give its factory as file_stem:function (as in my_decoder:make)');
      }
      var s = d.source;
      if (s && s.kind && F.kind && s.kind !== F.kind) out.push('the file’s decoder source is a ' + (s.kind === 'pip' ? 'package' : 'file') + ', the form’s a ' + (F.kind === 'pip' ? 'package' : 'file'));
      else if (s && s.kind === 'file' && s.sha256 && F.file && s.sha256 !== F.file.sha256) out.push('the file names a decoder source with another SHA-256 than the .py chosen here');
    }
    return out;
  }
  // the result as it is sent: the file, with what the form says it ran written into it
  function built(F){
    var r = JSON.parse(JSON.stringify(F.r)), nm = F.dec === 'other' ? F.oname.trim() : F.dec;
    r.gate_set = F.gs;
    r.decoder = {name: nm, version: F.ver.trim(), config: JSON.parse(F.cfg || '{}')};
    if (F.dec === 'other') {
      r.decoder.description = F.odesc.trim(); r.decoder.url = F.ourl.trim();
      r.decoder.source = F.kind === 'pip' ? {kind: 'pip', requirement: F.req.trim(), entry: F.entry.trim()}
        : {kind: 'file', filename: F.file.filename, entry: F.entry.trim(), sha256: F.file.sha256, text: F.file.text};
    }
    return r;
  }
  function field(label, el, note){ var w = H('label', 'g3t-f'); w.appendChild(H('span', 'l', label)); w.appendChild(el);
    if (note) w.appendChild(H('small', null, note)); return w; }
  function input(key, value, attrs){ var e = hint(H(attrs && attrs.area ? 'textarea' : 'input'), key); e.value = value || '';
    for (var a in (attrs || {})) if (a !== 'area') e.setAttribute(a, attrs[a]); return e; }
  // the form in a case's box; a change of shape (decoder Other, source kind) draws it again, any other only the problems
  function formInto(host, id){
    var F = FORM[id], r = F.r, k = CASES[id], m = CAMP.model || {};
    var form = H('form', 'g3t-form'); form.setAttribute('novalidate', ''); form.onsubmit = function(e){ e.preventDefault(); };
    var s1 = H('fieldset'); s1.appendChild(H('legend', null, '1. Your result.json'));
    s1.appendChild(kv(H('table', 'g3t-kv'), [['file', F.name], ['campaign', r.campaign], ['case', r['case']], ['seed', String(r.seed)], ['shots', n(r.shots)],
      ['errors', n(r.errors)], ['rate per shot', sci(r.errors / r.shots)], ['stim circuit', r.stim_sha256.slice(0, 12) + '…']]));
    s1.appendChild(picker('g3t-file-' + id.replace(/\W/g, '-'), 'goal3tasks:casefile', 'Choose another result.json', 'g3t-btn alt small', id));
    form.appendChild(s1);
    var s2 = H('fieldset'); s2.appendChild(H('legend', null, '2. What you ran'));
    s2.appendChild(H('p', 'g3t-fixed', 'Fixed by the task: the circuit, the machine, ' + (m.speed_m_s || 4) + ' m/s, ' + (m.noise || 'qccd-noise@3') +
      '. Yours to choose: the gate set and the decoder.'));
    var gs = gsSelect(k, 'form:' + id, 'goal3tasks:f-gateset', function(v){ F.gs = v; update(); }); gs.value = F.gs; GSEL['form:' + id] = F.gs;
    s2.appendChild(field('Gate set', gs, 'must be the one the file was run with'));
    var dec = hint(H('select'), 'goal3tasks:f-decoder');
    [['pymatching', 'PyMatching'], ['bposd', 'BP-OSD'], ['beam', 'Beam search'], ['other', 'Other: your own decoder']].forEach(function(x){
      var o = H('option', null, x[1]); o.value = x[0]; dec.appendChild(o); });
    dec.value = F.dec; dec.onchange = function(){ F.dec = dec.value; redraw(); };
    s2.appendChild(field('Decoder', dec, (k.decoder || {}).name ? 'this case’s own is ' + C.decName(k.decoder) + ' (the reference)' : null));
    var ver = input('goal3tasks:f-version', F.ver, {placeholder: 'as in 2.4.0'}); ver.oninput = function(){ F.ver = ver.value; update(); };
    s2.appendChild(field('Version', ver));
    var cfg = input('goal3tasks:f-config', F.cfg, {area: 1, rows: 2, spellcheck: 'false'}); cfg.oninput = function(){ F.cfg = cfg.value; update(); };
    s2.appendChild(field('Settings (JSON)', cfg, '{} for none; BP-OSD’s as run.py wrote them'));
    if (F.dec === 'other') {
      var oth = H('div', 'g3t-other');
      var on = input('goal3tasks:f-name', F.oname, {placeholder: 'yours to name'}); on.oninput = function(){ F.oname = on.value; update(); };
      oth.appendChild(field('Name', on));
      var od = input('goal3tasks:f-desc', F.odesc, {area: 1, rows: 2}); od.oninput = function(){ F.odesc = od.value; update(); };
      oth.appendChild(field('What it is (required)', od, 'one or two sentences'));
      var ou = input('goal3tasks:f-url', F.ourl, {type: 'url', placeholder: 'https://'}); ou.oninput = function(){ F.ourl = ou.value; update(); };
      oth.appendChild(field('Link to its code or paper (required)', ou));
      var kinds = H('div', 'g3t-kinds'); kinds.appendChild(H('span', 'l', 'Its source (required), so anyone can run it again'));
      [['pip', 'a published package'], ['file', 'a file']].forEach(function(x){
        var w = H('label', 'g3t-radio'), rb = hint(H('input'), 'goal3tasks:f-srckind'); rb.type = 'radio'; rb.name = 'kind-' + id; rb.value = x[0];
        rb.checked = F.kind === x[0]; rb.onchange = function(){ F.kind = x[0]; redraw(); };
        w.appendChild(rb); w.appendChild(document.createTextNode(' ' + x[1])); kinds.appendChild(w); });
      oth.appendChild(kinds);
      if (F.kind === 'pip') {
        var rq = input('goal3tasks:f-pipreq', F.req, {placeholder: 'somedecoder==1.2.3'}); rq.oninput = function(){ F.req = rq.value; update(); };
        oth.appendChild(field('pip requirement', rq));
      }
      if (F.kind === 'file') {
        var fi = hint(H('input', 'g3t-vh'), 'goal3tasks:f-srcfile'), fl = H('label', 'g3t-btn alt small', F.file ? 'Choose another .py' : 'Choose its .py file');
        fi.type = 'file'; fi.accept = '.py,text/x-python'; fi.id = 'g3t-src-' + id.replace(/\W/g, '-'); fl.htmlFor = fi.id;
        fi.onchange = function(){ var x = fi.files && fi.files[0]; fi.value = ''; if (x) readSource(x, id); };
        var w2 = H('div', 'g3t-f'); w2.appendChild(H('span', 'l', 'Its .py file (at most 1 MB)')); w2.appendChild(fi); w2.appendChild(fl);
        if (F.file) w2.appendChild(H('small', null, F.file.filename + ', ' + n(F.file.bytes) + ' bytes, SHA-256 ' + F.file.sha256.slice(0, 16) + '…'));
        oth.appendChild(w2);
      }
      if (F.kind) {
        var en = input('goal3tasks:f-entry', F.entry, {placeholder: F.kind === 'pip' ? 'somedecoder.qccd:make' : 'my_decoder:make'});
        en.oninput = function(){ F.entry = en.value; update(); };
        oth.appendChild(field('Its factory', en, 'takes the experiment’s stim.DetectorErrorModel and returns the decoder'));
      }
      s2.appendChild(oth);
    }
    form.appendChild(s2);
    var probs = H('ul', 'g3t-probs'); form.appendChild(probs);
    if (F.err) form.appendChild(H('p', 'g3t-probs', 'Not sent: ' + F.err + '.'));
    var row = H('div', 'g3t-bar'), go = button('Send result', 'goal3tasks:send'); go.onclick = function(){ send(id, go); };
    var no = button('Cancel', 'goal3tasks:cancel', 'alt'); no.onclick = function(){ delete FORM[id]; drawSub(id); };
    row.appendChild(go); row.appendChild(no); form.appendChild(row);
    host.appendChild(form);
    function update(){ var ps = problems(F); probs.textContent = '';
      ps.forEach(function(x){ probs.appendChild(H('li', null, x)); });
      probs.hidden = !ps.length; go.disabled = !!ps.length; go.title = ps.length ? 'Not yet: ' + ps.join('; ') : ''; }
    function redraw(){ drawSub(id); }
    update();
  }
  // the decoder's own file: its text, its size and its SHA-256, computed here
  function readSource(f, id){
    var F = FORM[id];
    if (f.size > 1048576) { F.file = {filename: f.name, bytes: f.size, sha256: '', text: ''}; drawSub(id); return; }
    f.arrayBuffer().then(function(buf){
      return crypto.subtle.digest('SHA-256', buf).then(function(h){
        var hex = Array.prototype.map.call(new Uint8Array(h), function(b){ return ('0' + b.toString(16)).slice(-2); }).join('');
        F.file = {filename: f.name, bytes: buf.byteLength, sha256: hex, text: new TextDecoder('utf-8').decode(buf)};
        if (!F.entry) F.entry = f.name.replace(/\.py$/, '') + ':make';
        drawSub(id);
      });
    }, function(){ F.err = 'its file could not be read'; drawSub(id); });
  }
  function drawSub(key){
    var host = subHost(key); if (!host) return;
    var P = PREV[key], S = STORED[key];
    host.textContent = '';
    if (!key) { host.hidden = !P; host.className = 'g3t-box bad'; }
    else { host.className = 'g3t-box g3t-casesub'; host.appendChild(H('h3', null, 'Submit your result for ' + key)); }
    if (S) storedInto(host, S);
    if (P) refusalInto(host, key, P);
    else if (key && FORM[key]) formInto(host, key);
    else if (key) {
      if (!ME) { host.appendChild(H('p', 'g3t-model', 'Submitting is done under your own account.'));
        var si = button('Sign in to take tasks', 'goal3tasks:signin', 'small'); si.onclick = signIn; host.appendChild(si); }
      else {
        host.appendChild(H('p', 'g3t-model', (S ? 'Another one? ' : '') + 'Choose the result.json that run.py (or your own decoder) wrote for a shard of ' + key +
          '; the form then asks what you ran: the gate set and the decoder.'));
        host.appendChild(picker('g3t-file-' + key.replace(/\W/g, '-'), 'goal3tasks:casefile', 'Choose result.json', 'g3t-btn small', key));
      }
    }
  }
  function refusalInto(host, key, P){
    host.appendChild(H(key ? 'h4' : 'h3', null, 'Submit ' + P.name + '?'));
    host.appendChild(H('p', 'g3t-probs', (P.v.schema ? 'This is not a result file of the study (qccd.goal3_result.v1): ' : 'Not here: ') +
      P.v.bad.join('; ') + '. Nothing was sent.'));
    var row = H('div', 'g3t-bar'), no = button('Close', 'goal3tasks:cancel', 'alt');
    no.onclick = function(){ delete PREV[key]; drawSub(key); }; row.appendChild(no); host.appendChild(row);
  }
  function send(id, btn){
    var F = FORM[id]; if (problems(F).length) return;
    var r = built(F);
    btn.disabled = true; btn.textContent = 'Sending…';
    write('/results', {result: r}).then(function(rec){
      // the stored submission: {id, status, reasons, agreement, by, seed, ..., result}
      delete FORM[id]; STORED[id] = rec; drawSub(id); forget(r['case'], r.seed);
      if (rec.status === 'accepted') dropSeeds([r]);
      showClaims(); drawBatch(); refresh(r['case'], true);
    }, function(e){ F.err = e.message; drawSub(id); });
  }
  function storedInto(host, rec){
    var st = verdict(rec);
    host.appendChild(H('h4', 'g3t-stored ' + (st === 'rejected' ? 'bad' : 'ok'), st === 'rejected' ? 'Stored, and rejected' : 'Stored, and accepted'));
    host.appendChild(H('p', null, st === 'rejected' ? 'The server keeps every submission, rejected ones too, with why:'
                                                  : 'It counts towards ' + rec['case'] + ' now:'));
    var tw = H('div', 'tw'), t = H('table', 'g3t-subs'); t.appendChild(subHead()); t.appendChild(subRow(rec)); tw.appendChild(t); host.appendChild(tw);
  }

  // ---------------------------------------------------------------- one case's submissions
  // a stored result: {status: accepted|rejected, reasons, agreement: agrees|disagrees|untested, by, seed, ..., result}
  function verdict(x){ return x.status === 'rejected' ? 'rejected' : x.agreement === 'disagrees' ? 'disagrees' : 'accepted'; }
  var AGREE = {agrees: 'agrees with the rest',
               disagrees: 'its 95% interval does not overlap the interval of everyone else’s results pooled',
               untested: 'not judged yet: the other results hold too few errors to judge it against'};
  // a decoder in a cell: name, version and settings; a custom one its description, link and source
  function decoderCell(d){
    var td = H('td', 'dec'); d = d || {};
    td.appendChild(H('div', null, C.decLabel(d, false)));
    if (d.config && Object.keys(d.config).length) td.appendChild(H('small', null, C.canon(d.config)));
    if (!C.shipped(d.name) && d.name) {
      if (d.description) td.appendChild(H('small', null, d.description));
      var links = H('small', 'links');
      if (d.url) { var a = H('a', null, 'link'); a.href = d.url; a.target = '_blank'; a.rel = 'noopener nofollow'; links.appendChild(a); }
      var s = d.source || {};
      if (s.url) { var b = H('a', null, 'source'); b.href = C.served(API, s.url); b.target = '_blank'; b.rel = 'noopener';
        if (links.firstChild) links.appendChild(document.createTextNode(' · ')); links.appendChild(b); }
      else if (s.kind === 'pip') { if (links.firstChild) links.appendChild(document.createTextNode(' · ')); links.appendChild(document.createTextNode('pip ' + s.requirement)); }
      td.appendChild(links);
    }
    return td;
  }
  function subHead(){ var tr = H('tr'); ['who', 'when', 'gate set', 'decoder', 'seed', 'shots', 'errors', 'rate per round (95%)', 'verdict, and why']
    .forEach(function(s){ tr.appendChild(H('th', null, s)); }); return tr; }
  function subRow(x){
    // a result's own rate, per round as the case counts rounds, with Wilson's interval
    var tr = H('tr'), st = verdict(x), k = CASES[x['case']] || {}, r = C.num(k.rounds) || 1, res = x.result || {};
    var sh = C.num(x.shots), e = C.num(x.errors), pr = null, lo = null, hi = null;
    if (sh > 0 && e != null && e >= 0 && e <= sh) { var w = C.wilson(e, sh); pr = C.perRound(e / sh, r); lo = C.perRound(w[0], r); hi = C.perRound(w[1], r); }
    var by = H('td'); by.appendChild(C.whoEl(x.by ? [x.by] : [], '–')); tr.appendChild(by);
    tr.appendChild(H('td', null, when(x.created_at)));
    tr.appendChild(H('td', null, gsName(x.gate_set || res.gate_set || 'ms')));
    tr.appendChild(decoderCell(x.decoder || res.decoder));
    tr.appendChild(H('td', 'n', x.seed == null ? '–' : String(x.seed)));
    tr.appendChild(H('td', 'n', n(sh))); tr.appendChild(H('td', 'n', n(e)));
    tr.appendChild(rateTd(pr, lo, hi));
    // the verdict, and under it why
    var why = st === 'rejected' ? (x.reasons || []).join('; ') : (AGREE[x.agreement] || '');
    var td = H('td', 'why'); td.appendChild(chip(st, why)); if (why) td.appendChild(H('small', null, why)); tr.appendChild(td);
    return tr;
  }
  function loadSubs(id, host){
    host.textContent = ''; host.appendChild(H('p', 'g3t-model', 'Asking the official server for its submissions…'));
    C.getJSON(API + '/campaigns/' + encodeURIComponent(CID) + '/cases/' + enc(id)).then(function(d){
      SUBS[id] = d; drawSubs(id, host);
    }, function(e){ host.textContent = ''; host.appendChild(H('p', 'g3t-probs', 'The official server did not answer (' + e.message + '). The submissions are kept there; try again later.')); });
  }
  function drawSubs(id, host){
    var rs = SUBS[id].results || [], acc = rs.filter(function(x){ return x.status === 'accepted'; }).length;
    host.textContent = '';
    host.appendChild(H('h4', 'g3t-subh', 'Submissions (' + rs.length + ', ' + acc + ' accepted)'));
    if (!rs.length) { host.appendChild(H('p', 'g3t-model', 'None yet. Claim a shard and be the first.')); return; }
    host.appendChild(H('p', 'g3t-model', 'Every submission stays here, accepted or not, with who sent it, the gate set and the decoder it ran, and why.'));
    var tw = H('div', 'tw'), t = H('table', 'g3t-subs'); t.appendChild(subHead());
    rs.slice().sort(function(a, b){ return (b.created_at || 0) - (a.created_at || 0); })
      .forEach(function(x){ t.appendChild(subRow(x)); });
    tw.appendChild(t); host.appendChild(tw);
  }
  // a case's row opened: its submit form first, its submissions under it
  function openCase(id){
    if (!CASES[id]) return;
    CUR = id.split('/')[0]; OPEN[id] = true; if (!inLevel(CASES[id])) { LEVEL = 0; levels(); } tabs(); table();
    var b = subHost(id); if (b && b.scrollIntoView) b.scrollIntoView({block: 'start'});
  }

  // ---------------------------------------------------------------- a case's variants: its gate sets and decoders
  function variantZip(id, v){ return v.zip ? C.served(API, v.zip) : kitHref((gsOf(CASES[id], v.gate_set) || {}).kit); }
  function variantsRow(k, vs){
    var tr = H('tr', 'variants'), td = H('td'); td.colSpan = 6; tr.appendChild(td); tr.setAttribute('data-variants', k.id);
    var t = H('table', 'g3t-vars'), hd = H('tr');
    ['variant: gate set · decoder', 'LER / round (95%)', 'status', 'contributors', ''].forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    var olds = vs.filter(function(v){ return v.old; }), shown = !!SHOWOLD[k.id];
    vs.forEach(function(v){
      var r = H('tr', v.old ? 'old' : null), c1 = H('td'), s = v.st, d = v.decoder || {};
      r.setAttribute('data-variant', v.vid || 'ref');
      if (v.old && !shown) r.hidden = true;
      c1.appendChild(H('b', null, gsName(v.gate_set) + ' · ' + C.decLabel(d, false)));
      if (v.reference) c1.appendChild(H('span', 'g3t-ref', 'reference'));
      if (v.old) c1.appendChild(H('small', 'g3t-old', (v.newer ? 'a later' : 'an older') + ' version of the reference decoder: not counted'));
      if (d.config && Object.keys(d.config).length) c1.appendChild(H('small', null, C.canon(d.config)));
      if (!C.shipped(d.name) && d.description) c1.appendChild(H('small', null, d.description));
      if (!C.shipped(d.name) && (d.url || (d.source || {}).url)) {
        var ln = H('small', 'links');
        if (d.url) { var la = H('a', null, 'link'); la.href = d.url; la.target = '_blank'; la.rel = 'noopener nofollow'; ln.appendChild(la); }
        if ((d.source || {}).url) { var lb = H('a', null, 'source'); lb.href = C.served(API, d.source.url); lb.target = '_blank'; lb.rel = 'noopener';
          if (ln.firstChild) ln.appendChild(document.createTextNode(' · ')); ln.appendChild(lb); }
        c1.appendChild(ln);
      }
      r.appendChild(c1);
      r.appendChild(rateTd(s.pr, s.lo, s.hi, 'no result yet'));
      var c3 = H('td'); c3.appendChild(chip(s.state)); r.appendChild(c3);
      var c4 = H('td'); c4.appendChild(C.whoEl(s.who)); r.appendChild(c4);
      var c5 = H('td', 'acts'), href = variantZip(k.id, v);
      if (href) { var a = H('a', 'g3-dl', 'Download and reproduce'); a.href = href; a.setAttribute('download', '');
        a.title = 'This variant’s kit: the ' + gsName(v.gate_set) + ' circuit, run.py, ' + (C.shipped(d.name) ? 'the decoder settings' : 'the decoder’s source') +
          ', and REPRODUCE.md with every contributor’s seeds and the command for each';
        c5.appendChild(a); }
      if (!C.shipped(d.name) && d.name) c5.appendChild(H('small', 'g3t-warn', 'contains code written by ' + (s.who.join(', ') || 'its submitter') + '; read it before running'));
      r.appendChild(c5);
      t.appendChild(r);
    });
    td.appendChild(t);
    if (olds.length) {
      // other versions of the reference decoder: folded, since only the reference counts
      var ob = hint(H('button', 'g3t-oldtg', (shown ? 'Hide ' : 'Show ') + olds.length + ' other version' + (olds.length === 1 ? '' : 's') +
        ' of ' + C.decName(olds[0].decoder) + ', not counted'), 'goal3tasks:oldversions');
      ob.type = 'button'; ob.setAttribute('aria-expanded', shown ? 'true' : 'false');
      ob.title = 'Results run with another version of the case’s own decoder. The case’s number is the reference alone; these stay on the official server.';
      ob.onclick = function(){ SHOWOLD[k.id] = !SHOWOLD[k.id]; table(); };
      td.appendChild(ob);
    }
    return tr;
  }

  // ---------------------------------------------------------------- the cases
  function codeOf(k){ return k.code; }
  function codes(){
    var have = {}, out = [];
    (CAMP.cases || []).forEach(function(k){ have[codeOf(k)] = 1; });
    D.codes.forEach(function(c){ if (have[c.code]) { out.push(c.code); delete have[c.code]; } });
    return out.concat(Object.keys(have));
  }
  // a code's short name: the study's own, or the one a campaign gives its own codes (a reproduction's `codes`)
  function label(code){ var c = D.codes.filter(function(x){ return x.code === code; })[0], m = ((CAMP && CAMP.codes) || {})[code];
    return c ? c.short : m && m.short ? m.short : code; }
  function tabs(){
    var host = $('g3t-tabs'); host.textContent = '';
    codes().forEach(function(code){
      var mine = CAMP.cases.filter(function(k){ return codeOf(k) === code && inLevel(k); }),
          done = mine.filter(function(k){ return C.status(k).state === 'finished'; }).length;
      var b = hint(H('button', null, label(code) + '  ' + done + '/' + mine.length), 'goal3tasks:code'); b.type = 'button';
      b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', code === CUR ? 'true' : 'false');
      b.title = done + ' of ' + mine.length + ' cases of ' + label(code) + (leveled() && LEVEL ? ' on Level ' + LEVEL : '') +
        ' finished (their reference variant)';
      b.onclick = function(){ CUR = code; if (location.hash !== '#' + code) history.replaceState(null, '', '#' + code); tabs(); table(); };
      host.appendChild(b);
    });
  }
  function table(){
    var host = $('g3t-table'); if (!host || !CAMP) return; host.textContent = '';
    var mine = CAMP.cases.filter(function(k){ return codeOf(k) === CUR && inLevel(k); });
    var tw = H('div', 'tw'), t = H('table', 'g3t-cases'), hd = H('tr');
    ['case', 'status', 'progress', 'contributors', 'LER / round (95%)', ''].forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    mine.forEach(function(k){
      // the row is the case's reference variant: MS with the case's own decoder
      var s = C.status(k), tr = H('tr'), td, vs = C.variants(k);
      tr.id = 'case-' + k.id; tr.setAttribute('data-case', k.id);
      td = H('td', 'case'); td.appendChild(H('b', null, k.point));
      td.appendChild(H('small', null, k.family + ', ' + k.ions + ' ions' + (k.T_round_ms ? ', ' + (+k.T_round_ms).toFixed(1) + ' ms a round' : '')));
      td.appendChild(H('small', null, 'reference: MS · ' + C.decName(k.decoder)));
      // a noise-ladder case: the noise it samples, every step of the ladder that comes to this one circuit
      if (k.ladder) td.appendChild(H('small', 'g3t-lad', 'noise: ' + (k.ladder.labels || k.ladder.steps || []).join(' = ')));
      if (k._lv && !LEVEL) td.appendChild(H('small', 'g3t-lvtag', 'Level ' + k._lv));
      tr.appendChild(td);
      td = H('td'); td.appendChild(chip(s.state, s.state === 'disputed' ? 'a result disagrees with the rest; the operator looks, nothing is deleted'
        : s.state === 'finished' ? 'enough errors or shots, from enough people, all agreeing' : 'needs more shots or more people')); tr.appendChild(td);
      td = H('td', 'n'); var T = s.target;
      td.appendChild(H('div', null, n(s.errors) + ' of ' + n(T.errors) + ' errors'));
      td.appendChild(H('small', null, n(s.shots) + ' of ' + n(T.max_shots) + ' shots'));
      var f = Math.min(1, Math.max(s.errors / T.errors, s.shots / T.max_shots)),
          pb = H('div', 'g3t-prog'), pi = H('i'); pi.style.width = (100 * f).toFixed(1) + '%'; pb.appendChild(pi);
      pb.setAttribute('role', 'img'); pb.setAttribute('aria-label', Math.round(100 * f) + '% of the target'); td.appendChild(pb);
      tr.appendChild(td);
      td = H('td'); td.appendChild(C.whoEl(s.who, null, 'div'));
      td.appendChild(H('small', null, s.who.length + (s.who.length === 1 ? ' person' : ' people') + '; a case needs ' + s.target.min_contributors)); tr.appendChild(td);
      tr.appendChild(rateTd(s.pr, s.lo, s.hi, 'no result yet'));
      td = H('td', 'acts');
      var kit = H('a', 'g3-dl', 'Download kit'); kit.setAttribute('download', '');
      var setKit = function(g){ var x = gsOf(k, g); kit.href = kitHref((x || gsOf(k, 'ms')).kit);
        kit.title = 'The case’s ' + gsName(g) + ' kit: its circuit, machine, hardware program, the fixed noisy stim circuit and run.py'; };
      setKit(GSEL[k.id] && gsOf(k, GSEL[k.id]) ? GSEL[k.id] : 'ms'); td.appendChild(kit);
      if (CAMP.closed) {
        /* a closed campaign takes no claims: its kits and submissions stay readable */
      } else if (ME) {
        var gs = gsSelect(k, k.id, 'goal3tasks:gateset', setKit); gs.setAttribute('aria-label', 'Gate set to claim ' + k.id + ' in');
        td.appendChild(gs);
        var cb = button('Claim a shard', 'goal3tasks:claim', 'alt small'); cb.onclick = function(){ claim(k.id, cb); }; td.appendChild(cb);
      } else { var sb2 = button('Sign in to take tasks', 'goal3tasks:signin', 'alt small'); sb2.onclick = signIn; td.appendChild(sb2); }
      var rb = button('Submit', 'goal3tasks:submit', 'alt small'); rb.setAttribute('aria-expanded', OPEN[k.id] ? 'true' : 'false');
      rb.title = 'Submit a result.json for ' + k.id + ', and see every submission it has';
      rb.onclick = function(){ OPEN[k.id] = !OPEN[k.id]; if (OPEN[k.id]) delete SUBS[k.id]; table(); };
      td.appendChild(rb); tr.appendChild(td);
      t.appendChild(tr);
      // the variants the server lists, the reference marked
      if ((k.pool.variants || []).length) t.appendChild(variantsRow(k, vs));
      if (OPEN[k.id]) {
        var pr = H('tr', 'panel'), pc = H('td'); pc.colSpan = 6; pr.appendChild(pc); pr.setAttribute('data-panel', k.id); t.appendChild(pr);
        rb.setAttribute('aria-controls', 'panel-' + k.id); pc.id = 'panel-' + k.id;
        var sb = H('div'); sb.setAttribute('data-submit', k.id); pc.appendChild(sb);
        var list = H('div', 'g3t-list'); pc.appendChild(list);
        HOSTS[k.id] = sb; drawSub(k.id);
        if (SUBS[k.id]) drawSubs(k.id, list); else loadSubs(k.id, list);
      }
    });
    tw.appendChild(t); host.appendChild(tw);
    var dec = mine[0] && (mine[0].decoder.label || mine[0].decoder.name);
    if (dec) host.appendChild(H('p', 'g3t-model', 'Each case’s row is its reference variant: the MS gate set with its own decoder (' + label(CUR) + ': ' + dec + '). ' +
      'Every other gate set and decoder anyone ran is listed under the case, with its own rate, status and people.'));
  }
  function summary(){
    var cs = CAMP.cases || [], k = {finished: 0, unfinished: 0, disputed: 0}, who = {}, rec = (CAMP.recorded || []).length;
    cs.forEach(function(c){ var s = C.status(c); k[s.state]++; s.who.forEach(function(w){ who[w] = 1; }); });
    var p = $('g3t-sum'); p.textContent = '';
    p.appendChild(H('b', null, expName(CAMP)));
    // a campaign of recorded rows alone has no case to take
    p.appendChild(document.createTextNode(': ' + (cs.length || !rec ? n(cs.length) + ' cases, ' +
      n(k.finished) + ' finished, ' + n(k.unfinished) + ' unfinished, ' + n(k.disputed) + ' disputed; ' +
      Object.keys(who).length + (Object.keys(who).length === 1 ? ' person' : ' people') + ' contributing.' : '') +
      (rec ? (cs.length ? ' ' : '') + n(rec) + ' recorded rows, which nobody takes.' : '')));
    var m = CAMP.model || {}, bits = [CAMP.id];
    if (m.noise) bits.push('noise ' + m.noise); if (m.physics) bits.push('physics ' + m.physics);
    if (m.speed_m_s) bits.push(m.speed_m_s + ' m/s on every rail'); if (CAMP.created) bits.push('published ' + CAMP.created);
    if (CAMP.closed) bits.push('closed: ' + (CAMP.closed_reason || 'the operator closed it'));
    $('g3t-model').textContent = bits.join(' · ');
    // the people drawn in a colour of their own, when they contribute here
    var lg = C.legendEl(Object.keys(who)); lg.id = 'g3t-people'; $('g3t-people').replaceWith(lg);
  }
  // the study's experiments: one for each kind of campaign (EXPERIMENTS in qccd/site/goal3_tasks.py).  The
  // page names an experiment itself; a campaign's id says which run of it this is.
  var expOf = C.expOf;
  function expName(c){ return C.expLabel(c); }
  // every campaign the server keeps: the open ones as cards, one an experiment, to switch between (one page
  // each); the closed ones, still readable, in a list under them
  function experiments(){
    C.getJSON(API + '/campaigns?kind=all').then(function(d){
      var cs = (d && d.campaigns) || [], host = $('g3t-exps'), old = $('g3t-camp'), sel = $('g3t-camp-sel');
      if (!host || !old || !sel) return;
      C.overall($('g3-progress'), d, null);
      var open = cs.filter(function(c){ return !c.closed; }), shut = cs.filter(function(c){ return c.closed; });
      open.sort(C.byExp);
      host.textContent = '';
      open.forEach(function(c){
        var x = expOf(c), k = c.counts || {}, tot = C.num(c.cases) || 0, done = C.num(k.finished) || 0, wait = C.num(c.reached) || 0;
        var b = hint(H('button', 'g3t-exp'), 'goal3tasks:experiment'); b.type = 'button';
        b.setAttribute('data-campaign', c.id); b.setAttribute('aria-pressed', c.id === CID ? 'true' : 'false');
        if (!x.plain) b.appendChild(H('span', 'k', 'Experiment ' + x.n + ' · ' + x.rq));
        b.appendChild(H('b', null, x.name)); b.appendChild(H('span', 'w', x.what));
        var rec = C.num(c.recorded) || 0;
        b.appendChild(H('span', 'c', (tot || !rec ? n(done) + ' of ' + n(tot) + ' cases finished' + (k.disputed ? ', ' + n(k.disputed) + ' disputed' : '') +
          (wait ? ', ' + n(wait) + ' waiting for a second person' : '') : '') + (rec ? (tot ? ', ' : '') + n(rec) + ' recorded rows' : '') + ' · ' + c.id));
        if (tot || !rec) b.appendChild(progress(tot ? done / tot : 0, tot ? wait / tot : 0));
        b.title = c.id === CID ? 'Its tasks are listed below' : 'List its tasks';
        b.onclick = function(){ if (c.id !== CID) location.href = location.pathname + '?campaign=' + encodeURIComponent(c.id); };
        host.appendChild(b);
      });
      host.hidden = !open.length;
      sel.textContent = ''; sel.setAttribute('data-hint', 'goal3tasks:campaign');
      var first = H('option', null, shut.length + (shut.length === 1 ? ' closed run' : ' closed runs')); first.value = ''; sel.appendChild(first);
      shut.forEach(function(c){
        var o = H('option', null, c.id + ': ' + (expOf(c).plain ? expOf(c).name : 'Experiment ' + expOf(c).n) + ', closed'); o.value = c.id;
        if (c.id === CID) o.selected = true; sel.appendChild(o); });
      sel.onchange = function(){ if (sel.value) location.href = location.pathname + '?campaign=' + encodeURIComponent(sel.value); };
      old.hidden = !shut.length;
    }, function(){});
  }
  // A reproduction's RECORDED ROWS (qccd/official/campaigns.py): rates one person sampled on one computer, kept
  // in the manifest.  They are no cases: nothing here claims, submits or pools.  One block an experiment, its
  // id `rec-<code>` (the study's page links a row to it): the rows, what each rests on, and the files that
  // repeat it.
  function recKey(r){ return r.code; }
  var RECAT = false;
  function recorded(){
    var host = $('g3t-rec'), rows = (CAMP && CAMP.recorded) || []; if (!host) return;
    host.textContent = ''; host.hidden = !rows.length; if (!rows.length) return;
    host.appendChild(H('h3', null, 'Recorded results'));
    host.appendChild(H('p', 'g3t-model', 'These rows are not open to take. Each is a rate one person sampled on one computer, ' +
      'kept as recorded: nobody claims a shard of it and nothing is pooled into it. Its files hold the circuits and the ' +
      'script that samples them, to run it again.'));
    (CAMP.notes || []).forEach(function(t){ host.appendChild(H('p', 'g3t-recnote', t)); });
    var order = [], by = {};
    rows.forEach(function(r){ if (!by[recKey(r)]) { by[recKey(r)] = []; order.push(recKey(r)); } by[recKey(r)].push(r); });
    order.forEach(function(code){
      var mine = by[code], d = ((CAMP.codes || {})[code]) || {}, box = H('div', 'g3t-recbox'); box.id = 'rec-' + code;
      box.appendChild(H('h4', null, (d.title || code) + ' · ' + code));
      if (d.about) box.appendChild(H('p', 'g3t-model', d.about));
      var pubs = Array.isArray(d.published) ? d.published : d.published ? [d.published] : [];
      var tw = H('div', 'tw'), t = H('table', 'g3t-cases g3t-rect'), hd = H('tr');
      ['row', 'noise model', 'rate here (95%)', 'measured', 'shots', 'shots rejected', 'how it was made'].forEach(function(x){ hd.appendChild(H('th', null, x)); });
      t.appendChild(hd);
      mine.forEach(function(r){
        var tr = H('tr'), td = H('td', 'case'), P = pubs.filter(function(x){ return pubs.length < 2 || x.label === r.label; })[0];
        td.appendChild(H('b', null, r.point + (r.label ? ', ' + r.label : '')));
        td.appendChild(H('small', null, r.family + ', ' + r.ions + ' ions' + (r.T_round_ms ? ', ' + (+r.T_round_ms).toFixed(1) + ' ms a round' : '')));
        tr.appendChild(td);
        td = H('td', null, r.noise);
        if (r.two_qubit_error) td.appendChild(H('small', null, 'two-qubit gate error ' + sci(r.two_qubit_error)));
        tr.appendChild(td);
        tr.appendChild(rateTd(r.value, r.lo, r.hi));
        if (P) { td = rateTd(P.value, P.lo, P.hi); td.title = P.what; var sm = H('small'), a = H('a', null, P.source), u = /^arXiv:(.+)$/.exec(P.source);
          if (u) { a.href = 'https://arxiv.org/abs/' + u[1]; a.target = '_blank'; a.rel = 'noopener'; } sm.appendChild(a); td.appendChild(sm); tr.appendChild(td); }
        else tr.appendChild(H('td'));
        td = H('td', 'n', n(r.shots)); td.appendChild(H('small', null, 'a circuit, ' + r.circuits + (r.circuits === 1 ? ' circuit' : ' circuits')));
        td.appendChild(H('small', null, r.computers === 1 ? 'one computer, ' + r.when : r.computers + ' computers, ' + r.when)); tr.appendChild(td);
        td = H('td', 'n', r.rejected != null ? Math.round(100 * r.rejected) + '%' : '');
        if (r.rejected_measured != null) td.appendChild(H('small', null, 'measured: ' + Math.round(100 * r.rejected_measured) + '%'));
        tr.appendChild(td);
        td = H('td', 'recw'); td.appendChild(H('b', null, r.schedule));
        (r.notes || []).forEach(function(x){ td.appendChild(H('small', null, x)); });
        tr.appendChild(td); t.appendChild(tr);
      });
      tw.appendChild(t); box.appendChild(tw);
      // what every row of the experiment shares, once: the schedule, the estimator, the decoder, the files
      var seen = {}, ul = H('ul', 'g3t-recw');
      function once(label, text){ if (!text || seen[label + text]) return; seen[label + text] = 1; var li = H('li'); li.appendChild(H('b', null, label + ': ')); li.appendChild(document.createTextNode(text)); ul.appendChild(li); }
      mine.forEach(function(r){ once('Schedule', r.schedule_about); once('Rate', r.estimator); once('Decoder', r.decoder); });
      box.appendChild(ul);
      var files = {}, fp = H('p', 'g3t-recdl');
      mine.forEach(function(r){ (r.files || []).forEach(function(f){ if (files[f.url]) return; files[f.url] = 1;
        var a = H('a', 'g3-dl', 'Download ' + String(f.url).split('/').pop()); a.href = kitHref(f); a.setAttribute('download', '');
        a.title = f.what + ' (' + (f.bytes / 1e3).toFixed(0) + ' KB)'; fp.appendChild(a); fp.appendChild(H('span', null, ' ' + f.what)); }); });
      box.appendChild(fp); host.appendChild(box);
    });
    // a link to one experiment's block, from the study's page: once, and again while the page above it is
    // still filling in (the experiments' cards arrive later), unless the reader has scrolled meanwhile
    var h = decodeURIComponent(location.hash.slice(1)), at = /^rec-/.test(h) ? document.getElementById(h) : null;
    if (at && at.scrollIntoView && !RECAT) { RECAT = true;
      var moved = false, stop = function(){ moved = true; };
      ['wheel', 'touchstart', 'keydown', 'pointerdown'].forEach(function(e){ window.addEventListener(e, stop, {once: true, passive: true}); });
      [0, 500, 1500].forEach(function(ms){ setTimeout(function(){
        var b = document.getElementById(h); if (b && !moved) b.scrollIntoView({block: 'start', behavior: 'instant'}); }, ms); }); }
  }
  function note(text, bad){ var p = $('g3t-note'); p.hidden = !text; p.textContent = text || ''; p.className = 'g3t-note' + (bad ? ' bad' : ''); }
  function render(){
    CASES = {}; (CAMP.cases || []).forEach(function(k){ CASES[k.id] = k; k._lv = levelOf(k); });
    var cs = codes(); if (cs.indexOf(CUR) < 0) CUR = cs[0];
    // a campaign of recorded rows alone: nothing to claim, so no rule, no buttons and no table of cases
    var none = !(CAMP.cases || []).length;
    ['finished', 'g3t-levels', 'g3t-bar', 'g3t-remind', 'g3t-batch', 'g3t-claims', 'g3t-tabs', 'g3t-table'].forEach(function(id){
      var e = $(id); if (e) e.style.display = none ? 'none' : ''; });
    $('g3t-main').hidden = false; summary();
    if (!none) { rule(); levels(); tabs(); bar(); table(); showClaims(); drawBatch(); }
    recorded();
  }
  // after a claim or a result: the campaign again, and the case's row open
  function refresh(id, open){
    C.load(API, CID).then(function(m){ if (!m) return; CAMP = m;
      // the case it was about, on its own tab, its row open after a result
      if (id) { delete SUBS[id]; if (open) OPEN[id] = true; if (CASES[id] || (m.cases || []).some(function(k){ return k.id === id; })) CUR = id.split('/')[0];
        if (LEVEL && CASES[id] && CASES[id]._lv !== LEVEL) LEVEL = 0; }
      render(); flash(id); }, function(){});
  }
  function flash(id){ var tr = id && document.querySelector('tr[data-case="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
    if (tr) { tr.classList.remove('flash'); void tr.offsetWidth; tr.classList.add('flash'); } }
  function fromHash(){
    var h = decodeURIComponent(location.hash.slice(1)); if (!h || !CAMP) return;
    var code = h.split('/')[0]; if (codes().indexOf(code) < 0) return;
    CUR = code; if (CASES[h]) { OPEN[h] = true; if (!inLevel(CASES[h])) { LEVEL = 0; levels(); } }
    tabs(); table();
    if (CASES[h]) { var tr = document.querySelector('tr[data-case="' + h.replace(/"/g, '') + '"]'); if (tr && tr.scrollIntoView) tr.scrollIntoView({block: 'center'}); }
  }
  window.addEventListener('hashchange', fromHash);

  function start(){
    if (typeof fetch !== 'function') { note('This browser cannot ask the official server.', true); return; }
    note('Asking the official server for the campaign…');
    var m = /[?&]campaign=([^&#]+)/.exec(location.search), want = m ? decodeURIComponent(m[1]) : D.campaign;
    C.load(API, want).then(function(c){
      if (!c) { note('No campaign is open yet. When the operator publishes one, its cases are listed here.'); experiments(); return; }
      CAMP = c; CID = c.id; note(''); render(); fromHash(); experiments();
    }, function(e){
      note('The official server did not answer (' + e.message + '). The cases and their submissions are kept there; this page lists them when it answers.', true);
      var again = button('Ask again', 'goal3tasks:retry', 'alt small'); again.style.marginLeft = '10px';
      again.onclick = start; $('g3t-note').appendChild(again);
    });
  }
  askMe(); start();
})();
"""

#: what each control on the page does, for the hover card and the agent (data-hint)
HINTS = {
    "goal3tasks:experiment": {"t": "Experiment", "d": "List this experiment's tasks. Experiment 1 samples every "
                                                      "architecture point under the full error model; Experiment 2 "
                                                      "samples each again with the noise model taken apart, in four "
                                                      "levels. Both take the same download, claim and submit."},
    "goal3tasks:level": {"t": "Level", "d": "List the cases of this level of the noise experiment, and make Take the next "
                                            "task and Claim a level work on it: 1 the uniform baselines, 2 one factor at a "
                                            "time, 3 compiled again. Every level: the lowest one "
                                            "that still needs shards is worked on first."},
    "goal3tasks:campaign": {"t": "Closed runs", "d": "Open an earlier run of an experiment that is closed to new claims: "
                                                    "its cases, kits and every submission stay readable."},
    "goal3tasks:code": {"t": "Code", "d": "List the cases of this code: each architecture point of the campaign, its status, "
                                          "progress, contributors and pooled rate."},
    "goal3tasks:next": {"t": "Take the next task", "d": "Claim one shard (a seed and a number of shots) of the unfinished case "
                                                        "that most needs one; the page then shows the kit and the command to run. "
                                                        "In the noise experiment it is a case of the level shown, or of the "
                                                        "lowest level that is not finished."},
    "goal3tasks:claim": {"t": "Claim a shard", "d": "Claim one shard of this case for 24 hours: a seed no one else has, and the "
                                                    "number of shots to sample with it."},
    "goal3tasks:oldversions": {"t": "Other versions of the decoder", "d": "Show or hide the results this case has from "
                                                                 "another version of its own decoder. The case is counted by "
                                                                 "the reference alone (the version with the most shots); "
                                                                 "these stay on the official server, not counted."},
    "goal3tasks:submit": {"t": "Submit", "d": "Open this case's row: its submit form (a result.json, then the gate set and "
                                              "decoder you ran), and under it every submission it has (who, when, gate set, "
                                              "decoder, seed, shots, errors, rate, accepted, rejected or disagrees, and why). "
                                              "Pressed again, it closes."},
    "goal3tasks:casefile": {"t": "Choose result.json", "d": "Choose the result.json that run.py wrote for a shard of this case; "
                                                            "the form fills from it and asks what you ran (gate set, decoder). A "
                                                            "file for another case is refused with why, and nothing is sent "
                                                            "before you press Send result."},
    "goal3tasks:file": {"t": "Submit results", "d": "Choose one result.json, or many at once (every file in a batch's results/ "
                                                    "folder). One file opens its case's submit form, filled from the file; "
                                                    "several are checked here and listed, each ready or refused with why. "
                                                    "Nothing is sent before you press Send."},
    "goal3tasks:claimall": {"t": "Claim every case", "d": "Ask to claim one shard of every case in the gate set chosen beside "
                                                          "it (a case you already hold a claim on in that gate set is passed "
                                                          "over); nothing is claimed before you confirm. In the noise "
                                                          "experiment (Claim a level) it is every unfinished case of one "
                                                          "level, 500 at most."},
    "goal3tasks:claimall-go": {"t": "Claim the shards", "d": "Claim them in one request: each case a seed of its own and the "
                                                             "claim's shots, each yours for 24 hours. The page then keeps the "
                                                             "batch, with its claims file and run_all.py to download."},
    "goal3tasks:batch-claims": {"t": "Download the claims file", "d": "This batch's claims as one JSON file: every case's seed, "
                                                                      "shots and kit (its address and SHA-256), which "
                                                                      "run_all.py reads."},
    "goal3tasks:batch-script": {"t": "Download run_all.py", "d": "A Python script (standard library only) that reads the claims "
                                                                 "file, downloads and checks every kit, runs every shard with "
                                                                 "its seed and writes each result into results/. Run again, it "
                                                                 "skips the shards already done."},
    "goal3tasks:batch-forget": {"t": "Forget this batch", "d": "Remove the batch from this browser; its claims stay yours on the "
                                                               "server until they expire."},
    "goal3tasks:send-many": {"t": "Send results", "d": "Upload every result checked here together (500 to a request); the "
                                                       "server checks and keeps each on its own, and the page lists each "
                                                       "one's verdict and why."},
    "goal3tasks:m-desc": {"t": "What it is (many results)", "d": "One or two sentences on what your own decoder does, written "
                                                                 "into every result that ran it and does not say (required)."},
    "goal3tasks:m-url": {"t": "Link (many results)", "d": "A link to your own decoder's code or paper, written into every "
                                                          "result that ran it and does not say (required)."},
    "goal3tasks:send": {"t": "Send result", "d": "Upload the checked result to the official server under your name; the answer "
                                                 "is the stored submission, accepted or rejected with the reason."},
    "goal3tasks:cancel": {"t": "Cancel", "d": "Put the chosen result away without sending it ."},
    "goal3tasks:copy": {"t": "Copy command", "d": "Copy the command that runs this claim's shard in the kit's folder."},
    "goal3tasks:signin": {"t": "Sign in to take tasks", "d": "Open the site's sign-in: claiming a shard and submitting a "
                                                             "result are done under your own qccd.academy account."},
    "goal3tasks:retry": {"t": "Ask again", "d": "Ask the official server for the campaign again."},
    "goal3tasks:gateset": {"t": "Gate set", "d": "The gate set to claim a shard in: MS (R, VZ, MS) or RZZ (R, VZ, RZZ). Each "
                                                 "has its own compiled circuit and kit; one a case has no compile in is "
                                                 "disabled, with why."},
    "goal3tasks:f-gateset": {"t": "Gate set (the form)", "d": "The gate set the result was run in; it must be the file's, "
                                                              "and the file's circuit must be the case's in that gate set."},
    "goal3tasks:f-decoder": {"t": "Decoder (the form)", "d": "The decoder that decoded the shots: PyMatching, BP-OSD, Beam "
                                                             "search, or Other (your own; it then needs a name, what it is, a "
                                                             "link and its source)."},
    "goal3tasks:f-version": {"t": "Version (the form)", "d": "The decoder's version, as in 2.4.0; it must be the file's "
                                                             "where the file says one."},
    "goal3tasks:f-config": {"t": "Settings (the form)", "d": "The decoder's settings as a JSON object ({} for none); they must "
                                                             "be the file's where the file says them."},
    "goal3tasks:f-name": {"t": "Name (the form)", "d": "Your own decoder's name: yours to choose."},
    "goal3tasks:f-desc": {"t": "What it is (the form)", "d": "One or two sentences on what your own decoder does (required)."},
    "goal3tasks:f-url": {"t": "Link (the form)", "d": "A link to your decoder's code or paper (required)."},
    "goal3tasks:f-srckind": {"t": "Its source (the form)", "d": "How others get your decoder: a published package (a pip "
                                                                "requirement and a factory) or one .py file uploaded with the "
                                                                "result."},
    "goal3tasks:f-pipreq": {"t": "pip requirement (the form)", "d": "The package and version pip installs, as in "
                                                                    "somedecoder==1.2.3."},
    "goal3tasks:f-srcfile": {"t": "Its .py file (the form)", "d": "Your decoder's Python file, at most 1 MB; the page reads it "
                                                                  "and its SHA-256 and sends it with the result, so the server "
                                                                  "can put it in the variant's reproduction zip."},
    "goal3tasks:f-entry": {"t": "Its factory (the form)", "d": "module:function that takes the experiment's "
                                                               "stim.DetectorErrorModel and returns the decoder, as in "
                                                               "my_decoder:make."},
}


#: the most results one request carries (qccd/official/campaigns.py MAX_BATCH)
BATCH = 500


def run_all_script() -> str:
    """run_all.py, as the page hands it out with a batch's claims file."""
    return (Path(__file__).with_name("goal3_run_all.py")).read_text(encoding="utf-8")


def _levels() -> list[dict]:
    """The noise experiment's levels (goal3_ladder.levels); none when this build has no ladder."""
    from . import goal3_ladder
    try:
        return goal3_ladder.levels()
    except Exception:                       # a site build without the evaluation library still gets the page
        return []


def _codes() -> list[dict]:
    """Each of the study's codes by its short name, in the study page's order (the tabs' labels)."""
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
    from ..ir import gate_sets
    from ..qec import precision
    data = {"api": "/official/v1", "goal": "../", "campaign": campaign,
            "codes": _codes() if codes is None else codes, "gate_sets": gate_sets.labels(),
            "batch": BATCH, "run_all": run_all_script(), "levels": _levels(),
            "goal_errors": precision.COMPARE_ERRORS}
    goal_pct = round(100 * precision.half_width(precision.COMPARE_ERRORS))
    half_pct = round(100 * precision.half_width(precision.SHARD_ERRORS))
    import html as _html
    from . import paper
    body = (
        '<p class="g3-kick"><a href="../../">QEC</a> &rsaquo; <a href="../../memory/#studies">QEC Memory</a> '
        '&middot; Joint contribution</p>'
        "<h1>Joint-contribution tasks</h1>"
        f'<p class="sub">Every number of the study <a href="../">{_html.escape(paper.TITLE)}</a> is sampled by people '
        "like you: each case is a fixed noisy circuit, and a task is one piece of its sampling, run on your own "
        f"computer. A case is finished once it rests on enough logical errors (the goal is &plusmn;{goal_pct}%: "
        f"{precision.COMPARE_ERRORS} of them), from at least two people, whose results agree.</p>"
        '<div class="g3p" id="g3-progress" hidden></div>'
        '<div class="g3 g3t" id="g3t">'
        '<h2 class="g3t-h" id="experiments">Experiments</h2>'
        '<div class="g3t-exps" id="g3t-exps" role="group" aria-label="Experiments" hidden></div>'
        '<p class="g3t-camp" id="g3t-camp" hidden><label>Earlier runs: <select id="g3t-camp-sel" '
        'data-hint="goal3tasks:campaign"></select></label></p>'
        '<p class="g3t-note" id="g3t-note" role="status">Asking the official server for the campaign&hellip;</p>'
        '<div id="g3t-main" hidden>'
        '<h2 class="g3t-h" id="tasks">Tasks</h2>'
        '<p class="g3t-sum" id="g3t-sum"></p><p class="g3t-model" id="g3t-model"></p>'
        '<p class="g3-plegend" id="g3t-people" hidden></p>'
        # the criterion, in sight above the cases (the user, 2026-12-12: "make it very clear on the website")
        '<div class="g3t-rule" id="finished"><h3>When is a case finished?</h3>'
        "<p>A case is <b>finished</b> when all three of these hold for its pooled, accepted results:</p>"
        '<ol><li><b>Enough data.</b> <span id="g3t-rule-data">Its pooled logical errors reach the target, or its '
        "pooled shots reach the case&rsquo;s cap.</span></li>"
        "<li><b>Two people.</b> At least two different people contributed accepted results.</li>"
        "<li><b>Agreement.</b> No result disagrees: each result&rsquo;s own 95% interval overlaps the interval of "
        "everyone else&rsquo;s results pooled. A case with a result that disagrees is <b>disputed</b> until the "
        "operator has looked; nothing is deleted.</li></ol>"
        f'<p class="g3t-goal"><b>The goal is &plusmn;{goal_pct}%, which needs {precision.COMPARE_ERRORS} logical '
        "errors.</b> A rate&rsquo;s 95% interval is set by the logical errors it rests on, not by the shots: with F "
        f"errors it is about 1.96/&radic;F of the rate either way, so {precision.SHARD_ERRORS} errors give "
        f"&plusmn;{half_pct}% and {precision.COMPARE_ERRORS} give &plusmn;{goal_pct}%. Two designs are compared only "
        'when both rest on that many. <span id="g3t-rule-goal"></span></p></div>'
        '<div id="g3t-levels" hidden></div>'
        '<div class="g3t-bar" id="g3t-bar"></div>'
        # where a result goes, always in sight under the buttons that make one
        '<p class="g3t-remind" id="g3t-remind">Ran a task? Submit its <code>result.json</code> here: press '
        "<b>Submit results</b> above (one file, or every file of a batch at once), or <b>Submit</b> on the "
        "case&rsquo;s row.</p>"
        '<div id="g3t-batch" aria-live="polite"></div>'
        '<div id="g3t-claims" aria-live="polite"></div>'
        '<div class="g3t-box" id="g3t-many" hidden aria-live="polite"></div>'
        '<div class="g3t-box" id="g3t-sub" hidden aria-live="polite"></div>'
        '<div class="g3-tabs" id="g3t-tabs" role="tablist" aria-label="Code"></div>'
        '<div id="g3t-table"></div>'
        '<div class="g3t-rec" id="g3t-rec" hidden></div>'
        "</div>"
        '<details class="g3t-how"><summary>How to do a task, by hand</summary><ol>'
        "<li>Choose a <b>Gate set</b> (MS or RZZ: each has its own compiled circuit) and press <b>Take the next task</b> "
        "(the unfinished case that most needs a shard), or <b>Claim a shard</b> on a case you choose. The shard is yours "
        "for 24 hours: a seed nobody else has, and a number of shots.</li>"
        "<li><b>Download kit</b>, unzip it, and run the command the page shows in its folder: "
        "<code>python run.py --seed S --shots N --result result.json</code>. It needs Python with stim, numpy and "
        "the case&rsquo;s decoder (the kit&rsquo;s <code>requirements.txt</code>; a case whose noise model leaks, "
        "<code>qccd-noise@8</code> and later, also Clifft, on Python 3.12 or newer); no QCCD code. Any decoder will do: "
        "<code>--decoder pymatching</code>, <code>bposd</code> or <code>beam</code>, or your own with "
        "<code>--decoder-module</code>. The circuit and the noise model are the task&rsquo;s and never change.</li>"
        "<li>Press <b>Submit results</b> and choose the <code>result.json</code> it wrote. The page shows its "
        "campaign, case, seed, shots and errors before it sends anything, and the stored submission after. <b>Submit</b> on a case&rsquo;s row does the "
        "same for that case, with its submissions under it.</li></ol>"
        "<p>You can hold several claims at once, on different computers, and run them in parallel.</p>"
        "<p><b>The noise experiment, level by level.</b> Experiment 2 is taken in levels: the uniform baselines, "
        "then the full model with one factor switched off at a time, then the cases compiled again. Choose a <b>Level</b> to list its cases; <b>Take the next task</b> and "
        "<b>Claim a level</b> then work on that level, or with <b>Every level</b> on the lowest one that still "
        "needs shards.</p>"
        "<p><b>Many at once.</b> Choose a gate set and press <b>Claim every case</b>: one shard of every case that has "
        "a circuit in it, each yours for 24 hours. The page then gives you two files, the claims and "
        "<code>run_all.py</code>; in a folder holding both, <code>python run_all.py claims-&hellip;.json</code> downloads "
        "every kit, checks it, runs every shard and writes each result into <code>results/</code> (stopped, it picks "
        "up where it was; <code>--jobs 4</code> runs four at a time). Then press <b>Submit results</b> and choose all "
        "of them: the page checks each, sends them together and lists what the server said of each.</p></details>"
        '<details class="g3t-how"><summary>By agent or command line</summary>'
        "<p>Sign in once on your computer, then the <code>qccd</code> command, or your AI agent through it, takes, "
        "runs and submits tasks under your name:</p>"
        "<dl><dt>qccd login</dt><dd>sign this computer in with your qccd.academy account (you allow it on the site)</dd>"
        "<dt>qccd task list</dt><dd>the campaign&rsquo;s cases and their status, as in the table above</dd>"
        "<dt>qccd task &hellip; --campaign <i>id</i></dt><dd>any of these commands on another experiment: its "
        "campaign&rsquo;s id is on its card (without it, Experiment 1)</dd>"
        "<dt>qccd task next --repeat <i>K</i></dt><dd>claim the case that most needs a shard, download its kit, run it "
        "and submit the result, <i>K</i> times over; <i>K</i> is yours to choose (leave out <code>--repeat</code> for one)</dd>"
        "<dt>qccd task run <i>code</i>/<i>point</i></dt><dd>one shard of the case you name, as the table writes it</dd>"
        "<dt>qccd task run --all [--gate-set rzz]</dt><dd>one shard of every case in the gate set: claimed at once, "
        "each kit run on this computer, every result submitted together</dd>"
        "<dt>qccd task claim --all [--gate-set rzz]</dt><dd>the claims alone, to run by hand (their seeds are kept "
        "under <code>~/.qccd/tasks/claims</code>; <code>run_all.py</code> from this page runs them too)</dd>"
        "<dt>qccd task submit <i>result.json</i> &hellip;</dt><dd>results you ran by hand: one file, several, or a "
        "folder of them, sent at once</dd></dl>"
        "<p><code>qccd task next</code> submits by itself; a <code>result.json</code> you ran by hand: "
        "<code>qccd task submit result.json</code>, or <b>Submit</b> on this page.</p></details>"
        '<details class="g3t-how"><summary>What is checked in a result, and when a case is finished</summary>'
        "<p>Every case samples the same stim circuit, fixed when the operator compiled it; the kit carries its SHA-256. "
        "The server accepts a result only when its circuit is the case&rsquo;s, its seed was claimed by the person "
        "submitting it and not used before, its shots are the claim&rsquo;s, and its decoder is the case&rsquo;s. "
        "Anything else is rejected and still listed among the case&rsquo;s submissions, with why.</p>"
        "<p>A case pools its accepted results, and is <b>finished</b> by the three conditions "
        '<a href="#finished">above the cases</a>: enough logical errors (or the cap of shots), at least two different '
        "people, and no result that disagrees. A result <b>disagrees</b> when its own 95% interval does not overlap "
        "the interval of everyone else&rsquo;s results pooled; the case is then <b>disputed</b> until the operator has "
        "looked, and nothing is deleted. Every other case is <b>unfinished</b>. The status on a case&rsquo;s row is "
        "its reference variant&rsquo;s: the MS gate set with the case&rsquo;s own decoder.</p></details>"
        "</div>"
    )
    js = SCRIPT.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    hints = "<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(HINTS) + ");</script>"
    out = PAGE.format(title="Joint-contribution tasks - QCCD studio", style=STYLE, extra_css=goal3.CSS + CSS, body=body)
    # the site's wide sheet: a case's row carries six columns and three controls
    out = out.replace("<main>", '<main class="wide">', 1)
    return out.replace("</body>", hints + f"<script>{SHARED_JS}{js}</script></body>", 1)
