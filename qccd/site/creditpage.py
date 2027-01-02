"""How credit is given for work done on the site."""

from __future__ import annotations

from .shell import PAGE, STYLE

CREDIT_CSS = """
.cr{width:100%;border-collapse:collapse;margin:10px 0 0}
.cr th{text-align:left;font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;color:var(--ink3);font-weight:700;padding:0 10px 8px 0}
.cr td{padding:10px 10px 10px 0;border-top:1px solid var(--grid);vertical-align:middle}
.cr td.n{font-variant-numeric:tabular-nums;text-align:right;padding-right:18px}
.cr .who{display:flex;align-items:center;gap:10px;font-weight:600;color:var(--head)}
.cr .av{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;
 color:#fff;font:600 11px/1 var(--sans);flex:0 0 auto}
.cr .tot{font-size:19px;font-weight:600;color:var(--head)}
.cr .gone{color:var(--ink3);font-weight:400;font-size:12px;margin-left:6px}
.crbar{display:flex;height:7px;border-radius:4px;overflow:hidden;background:var(--grid);min-width:90px}
.crbar i{display:block;height:100%} .crbar .a{background:#0b7a4b} .crbar .o{background:#d59a00}
.crkey{font-family:var(--sans);font-size:12px;color:var(--ink2);margin:14px 0 0}
.crkey i{display:inline-block;width:9px;height:9px;border-radius:2px;margin:0 5px 0 14px;vertical-align:0}
.crkey i:first-child{margin-left:0}
.crlist{list-style:none;padding:0;margin:10px 0 0;font-family:var(--sans)}
.crlist li{border-top:1px solid var(--grid);padding:10px 0;display:flex;gap:12px;align-items:flex-start;font-size:13px}
.crlist .b{flex:1 1 auto;min-width:0} .crlist .b p{margin:3px 0 0;color:var(--ink);white-space:pre-wrap;word-wrap:break-word}
.crlist small{color:var(--ink3)} .crlist .tag{font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;font-weight:700;
 padding:2px 8px;border-radius:10px;white-space:nowrap;flex:0 0 auto}
.crlist .tag.a{background:#e6f4ec;color:#0b7a4b} .crlist .tag.o{background:#fff3e0;color:#b26a00}
"""


def credit_page() -> str:
    """Who has read the site closely enough to say something about it.

    The numbers come from `/api/credit`, an append-only ledger in the comments database:
    one row per comment, written when it is posted and marked rather than deleted when the
    comment is dealt with.  So addressing a comment clears it off the page it was pinned to
    and never off this one."""
    body = r"""<h1>Credit</h1>
<p class="sub">Who has read this site closely enough to say something about it. A comment counts
once, when it is posted. Addressing one takes it off the page it was pinned to and never off
this page &mdash; the record of having noticed the thing is the part worth keeping.</p>
<div id="crmsg" class="note">Sign in from the bar above to see this.</div>
<div id="crbody" hidden>
  <h2 id="people">Who has commented</h2>
  <table class="cr"><thead><tr><th>Collaborator</th><th class="n">Comments</th>
    <th>Addressed &middot; still open</th><th>Latest</th></tr></thead><tbody id="crpeople"></tbody></table>
  <p class="crkey"><i style="background:#0b7a4b"></i>addressed &mdash; dealt with and taken off the page
    <i style="background:#d59a00"></i>still on the page</p>
  <h2 id="every">Every comment, newest first</h2>
  <ul class="crlist" id="critems"></ul>
</div>
<script>
(function(){
  if(typeof fetch !== 'function') return;
  var PAL = ['#2a78d6','#d64545','#1baf7a','#eb6834','#4a3aa7','#c2308a','#0e9aa7','#8a6d1e','#5b8c1e','#b5471b','#6b4fbb','#2f7f6e'];
  function el(t, c, x){ var e = document.createElement(t); if(c) e.className = c; if(x != null) e.textContent = x; return e; }
  function initials(n){ var w = String(n || '?').trim().split(/\s+/).filter(Boolean);
    return ((w[0] || '?')[0] + (w.length > 1 ? w[w.length - 1][0] : '')).toUpperCase(); }
  function when(t){ if(!t) return ''; var d = new Date(t * 1000);
    try { return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }); }
    catch(e){ return d.toISOString().slice(0, 10); } }
  // ask who we are first: a signed-out reader then gets the message without a refused
  // request, which would otherwise be a console error on an ordinary visit to this page
  fetch('/api/me', { credentials: 'same-origin' }).then(function(r){
    return r.ok ? r.json() : { user: null };
  }).then(function(m){
    if(!m || !m.user) throw new Error('sign-in');
    return fetch('/api/credit', { credentials: 'same-origin' });
  }).then(function(r){
    if(r.status === 401) throw new Error('sign-in');
    if(!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }).then(function(d){
    document.getElementById('crmsg').hidden = true;
    document.getElementById('crbody').hidden = false;
    var tb = document.getElementById('crpeople');
    d.people.forEach(function(p){
      var tr = el('tr');
      var td = el('td'), who = el('div', 'who');
      var av = el('span', 'av', initials(p.name)); av.style.background = PAL[(p.color || 0) % PAL.length];
      who.appendChild(av); who.appendChild(el('span', null, p.name));
      if(p.gone) who.appendChild(el('span', 'gone', 'account closed'));
      td.appendChild(who); tr.appendChild(td);
      var n = el('td', 'n'); n.appendChild(el('span', 'tot', String(p.total))); tr.appendChild(n);
      var bt = el('td'), bar = el('div', 'crbar');
      var a = el('i', 'a'), o = el('i', 'o');
      a.style.width = (100 * p.addressed / (p.total || 1)) + '%';
      o.style.width = (100 * p.open / (p.total || 1)) + '%';
      bar.appendChild(a); bar.appendChild(o);
      bar.title = p.addressed + ' addressed, ' + p.open + ' still open';
      bt.appendChild(bar); tr.appendChild(bt);
      tr.appendChild(el('td', null, when(p.last)));
      tb.appendChild(tr);
    });
    var ul = document.getElementById('critems');
    d.items.forEach(function(it){
      var li = el('li');
      var tag = el('span', 'tag ' + (it.removed ? 'a' : 'o'), it.removed ? 'addressed' : 'open');
      var b = el('div', 'b');
      b.appendChild(el('small', null, it.name + ' \u00b7 ' + when(it.created) + ' \u00b7 ' + it.page));
      b.appendChild(el('p', null, it.text));
      li.appendChild(tag); li.appendChild(b);
      ul.appendChild(li);
    });
    if(!d.people.length){
      document.getElementById('crbody').hidden = true;
      var m = document.getElementById('crmsg');
      m.hidden = false; m.textContent = 'Nobody has commented yet.';
    }
  }).catch(function(e){
    var m = document.getElementById('crmsg');
    m.textContent = (e && e.message === 'sign-in')
      ? 'Sign in from the bar above to see this.'
      : 'The credit list could not be loaded: ' + (e && e.message);
  });
})();
</script>"""
    return PAGE.format(title="Credit - QCCD studio", style=STYLE, extra_css=CREDIT_CSS, body=body)
