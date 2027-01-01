"""The Update History page: the update log of every change on `main`, newest first (qccd/history).

Each update shows what it changed, why, when (UTC) and who: the person, never an AI agent.  A
reader narrows the list by keyword (`#k=Noise%20model` links straight to one strand), by
contributor, or by words.  The page is written whole, so it reads without its script; the
script only hides what a filter leaves out.
"""

from __future__ import annotations

import html
import json
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote

from ..history import log as hlog

__all__ = ["page", "CSS"]

CSS = """
.hist-tools{font-family:var(--sans);display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:4px 0 12px}
.hist-tools input,.hist-tools select{font:14px var(--sans);padding:6px 10px;border:1px solid #cfceca;border-radius:8px;background:#fff}
.hist-tools input{flex:1 1 220px}
.hist-kw{font-family:var(--sans);display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.hist-kw button{font:12.5px var(--sans);border:1px solid var(--line);background:var(--card);color:var(--ink2);
 border-radius:999px;padding:3px 10px;cursor:pointer}
.hist-kw button[aria-pressed="true"]{background:var(--soft);border-color:var(--accent);color:var(--accent)}
.hist-kw button i{font-style:normal;color:var(--ink3);margin-left:4px}
.hist-count{font:13px var(--sans);color:var(--ink3);margin:0 0 6px}
.hist-day{font:600 13px var(--sans);color:var(--ink3);margin:22px 0 6px;text-transform:uppercase;letter-spacing:.04em}
.hist-u{font-family:var(--sans);background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin:0 0 8px}
.hist-u .hd{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;font-size:12.5px;color:var(--ink3)}
.hist-u .hd .who{color:var(--ink2);font-weight:600}
.hist-u .hd a.c{font-family:var(--mono);font-size:12px}
.hist-u .kw{font-size:11.5px;background:var(--soft);color:var(--accent);border-radius:999px;padding:1px 8px;cursor:pointer;border:0}
.hist-u .what{font-size:15px;color:var(--ink);margin:4px 0 2px}
.hist-u .why{font-size:14px;color:var(--ink2);margin:0}
.hist-u .why b{color:var(--ink3);font-weight:500}
.hist-u[data-src="auto"] .what::after{content:" (from its message)";color:var(--ink3);font-size:12px}
.hist-how pre{white-space:pre-wrap}
"""

JS = r"""
(function(){
  var q = document.getElementById('histq'), who = document.getElementById('histwho'),
      count = document.getElementById('histcount'), kwbar = document.getElementById('histkw');
  var items = Array.prototype.slice.call(document.querySelectorAll('.hist-u')),
      days = Array.prototype.slice.call(document.querySelectorAll('.hist-day'));
  var picked = {};
  function fromHash(){
    picked = {};
    var m = /(?:^|&)k=([^&]*)/.exec(location.hash.slice(1));
    if(m) decodeURIComponent(m[1]).split('|').forEach(function(k){ if(k) picked[k] = 1; });
  }
  function toHash(){
    var ks = Object.keys(picked);
    var h = ks.length ? '#k=' + encodeURIComponent(ks.join('|')) : ' ';
    history.replaceState(null, '', h === ' ' ? location.pathname + location.search : h);
  }
  function apply(){
    var words = q.value.toLowerCase().split(/\s+/).filter(Boolean), w = who.value, ks = Object.keys(picked), n = 0;
    items.forEach(function(el){
      var mine = el.getAttribute('data-k').split('|'), hay = el.textContent.toLowerCase();
      var ok = (!w || el.getAttribute('data-c').split('|').indexOf(w) >= 0)
        && ks.every(function(k){ return mine.indexOf(k) >= 0; })
        && words.every(function(x){ return hay.indexOf(x) >= 0; });
      el.hidden = !ok; if(ok) n++;
    });
    days.forEach(function(d){
      var el = d.nextElementSibling, any = false;
      while(el && !el.classList.contains('hist-day')){ if(!el.hidden) any = true; el = el.nextElementSibling; }
      d.hidden = !any;
    });
    Array.prototype.forEach.call(kwbar.querySelectorAll('button'), function(b){
      b.setAttribute('aria-pressed', picked[b.getAttribute('data-k')] ? 'true' : 'false'); });
    count.textContent = n === items.length ? items.length + ' updates' : n + ' of ' + items.length + ' updates';
  }
  function toggle(k){ if(picked[k]) delete picked[k]; else picked[k] = 1; toHash(); apply(); }
  kwbar.addEventListener('click', function(ev){ var b = ev.target.closest('button'); if(b) toggle(b.getAttribute('data-k')); });
  document.addEventListener('click', function(ev){
    var t = ev.target.closest('.hist-u .kw'); if(!t) return;
    picked = {}; picked[t.getAttribute('data-k')] = 1; toHash(); apply(); window.scrollTo(0, 0); });
  q.addEventListener('input', apply); who.addEventListener('change', apply);
  window.addEventListener('hashchange', function(){ fromHash(); apply(); });
  fromHash(); apply();
})();
"""


def _utc(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def _card(e: dict, repo: str) -> str:
    t = _utc(e["time"])
    kws = "".join(f'<button class="kw" type="button" data-k="{html.escape(k)}">{html.escape(k)}</button>'
                  for k in e["keywords"])
    why = f'<p class="why"><b>Why</b> {html.escape(e["why"])}</p>' if e["why"] else ""
    return (f'<article class="hist-u" id="u-{e["commit"][:10]}" data-k="{html.escape("|".join(e["keywords"]))}" '
            f'data-c="{html.escape("|".join(hlog.contributors(e["contributor"])))}" data-src="{e["source"]}">'
            f'<div class="hd"><span class="who">{html.escape(e["contributor"])}</span>'
            f'<time datetime="{t.isoformat()}">{t:%H:%M} UTC</time>{kws}'
            f'<a class="c" href="{repo}/commit/{e["commit"]}" title="{html.escape(e["subject"])}">{e["commit"][:8]}</a></div>'
            f'<p class="what">{html.escape(e["what"])}</p>{why}</article>')


def page(PAGE: str, STYLE: str, repo: str, entries: list[dict] | None = None) -> str:
    entries = hlog.history() if entries is None else entries
    known = hlog.load_keywords()
    counts = Counter(k for e in entries for k in e["keywords"])
    # a joint contribution counts for each of its people, and the filter finds it under each
    people = Counter(p for e in entries for p in hlog.contributors(e["contributor"]))
    chips = "".join(f'<button type="button" data-k="{html.escape(k)}" aria-pressed="false" title="{html.escape(about)}">'
                    f'{html.escape(k)}<i>{counts[k]}</i></button>' for k, about in known.items() if counts[k])
    options = "".join(f'<option value="{html.escape(p)}">{html.escape(p)} ({n})</option>' for p, n in people.most_common())
    body = ["<h1>Update History</h1>",
            '<p class="sub">Every change to the project, newest first: what it changed, why, when, and who made it. '
            "Pick a keyword to follow one strand, for instance every change to the "
            f'<a href="#k={quote("Noise model")}">noise model</a>.</p>',
            f'<div class="hist-tools"><input id="histq" type="search" placeholder="words in an update" '
            f'aria-label="search the updates"><select id="histwho" aria-label="contributor">'
            f'<option value="">every contributor</option>{options}</select></div>',
            f'<div class="hist-kw" id="histkw" aria-label="keywords">{chips}</div>',
            '<p class="hist-count" id="histcount" aria-live="polite"></p>']
    day = None
    for e in entries:
        d = _utc(e["time"]).date()
        if d != day:
            day = d
            body.append(f'<h3 class="hist-day">{d:%A %d %B %Y}</h3>')
        body.append(_card(e, repo))
    body.append('<section class="hist-how"><h2 id="how">How an update is logged</h2>'
                "<p>Every pull request's description carries three short lines, and it is not merged without them. "
                "The contributor is the person who made the change; when an AI agent did the typing, "
                "it is the person who used it.</p>"
                f"<pre><code>{html.escape(hlog.TEMPLATE)}</code></pre>"
                f'<p>The keywords: {", ".join(html.escape(k) for k in known)}.</p></section>')
    body.append(f"<script>{JS}</script>")
    return PAGE.format(title="Update History - QCCD studio", style=STYLE, extra_css=CSS, body="\n".join(body))


def data(entries: list[dict] | None = None) -> str:
    """The history as JSON, for agents and scripts (history/updates.json)."""
    entries = hlog.history() if entries is None else entries
    keep = ("commit", "time", "contributor", "keywords", "why", "what", "source")
    return json.dumps([{k: e[k] for k in keep} for e in entries], ensure_ascii=False, indent=0)
