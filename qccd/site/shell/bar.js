(function(){
  // this script stands where the bar goes, and says which page it is on (qccd/site/shell/__init__.py)
  var here = document.currentScript, ROOT = here.getAttribute('data-root'), ACTIVE = here.getAttribute('data-active');
  here.insertAdjacentHTML('beforebegin', __BAR__.replace(/__ROOT__/g, ROOT));
  var nav = document.getElementById('sitenav'), q = document.getElementById('siteq'), hits = document.getElementById('sitehits');
  if(!nav || !q || !hits) return;
  var links = nav.querySelectorAll('a[data-part]');
  for(var i = 0; i < links.length; i++) if(links[i].getAttribute('data-part') === ACTIVE) links[i].setAttribute('aria-current', 'page');
  // a menu (Learn, Research): opens on hover and on a press, closes on Escape, on a press elsewhere, and
  // when the pointer has been away from it for a moment.  A menu whose head is a link goes to
  // its page on a press, and lists its other pages on hover or Arrow Down.
  var menus = nav.querySelectorAll('.sn-menu');
  for(var mi = 0; mi < menus.length; mi++) (function(menu){
    var mbtn = menu.querySelector('.sn-mbtn'), shut = 0;
    if(!mbtn) return;
    if(menu.querySelector('a[aria-current="page"]')) menu.setAttribute('data-current', '1');
    var setOpen = function(on){ clearTimeout(shut); menu.setAttribute('data-open', on ? '1' : '0'); mbtn.setAttribute('aria-expanded', on ? 'true' : 'false'); };
    var items = function(){ return menu.querySelectorAll('.sn-drop a'); };
    if(mbtn.tagName === 'BUTTON') mbtn.addEventListener('click', function(ev){ ev.stopPropagation(); setOpen(menu.getAttribute('data-open') !== '1'); });
    mbtn.addEventListener('keydown', function(ev){
      if(ev.key === 'ArrowDown'){ ev.preventDefault(); ev.stopPropagation(); setOpen(true); var a = items(); if(a.length) a[0].focus(); } });
    menu.addEventListener('keydown', function(ev){
      var a = Array.prototype.slice.call(items()), k = a.indexOf(document.activeElement);
      if(ev.key === 'Escape'){ setOpen(false); mbtn.focus(); }
      else if(k >= 0 && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp')){ ev.preventDefault();
        a[(k + (ev.key === 'ArrowDown' ? 1 : a.length - 1)) % a.length].focus(); } });
    menu.addEventListener('mouseenter', function(){ if(window.matchMedia && matchMedia('(hover: hover)').matches) setOpen(true); });
    menu.addEventListener('mouseleave', function(){ clearTimeout(shut); shut = setTimeout(function(){ setOpen(false); }, 250); });
    menu.addEventListener('focusout', function(ev){ if(!menu.contains(ev.relatedTarget)) setOpen(false); });
    document.addEventListener('click', function(ev){ if(!menu.contains(ev.target)) setOpen(false); });
  })(menus[mi]);
  var HITS = [], SEL = 0;
  function score(it, words){
    var hay = (it.t + ' ' + (it.d || '') + ' ' + (it.k || '')).toLowerCase(), s = 0;
    for(var w = 0; w < words.length; w++){
      var at = hay.indexOf(words[w]); if(at < 0) return 0;
      s += (it.t.toLowerCase().indexOf(words[w]) === 0 ? 3 : it.t.toLowerCase().indexOf(words[w]) >= 0 ? 2 : 1);
    }
    return s;
  }
  function render(){
    hits.innerHTML = '';
    if(!HITS.length){ hits.setAttribute('data-open', q.value.trim() ? '1' : '0');
      if(q.value.trim()){ var d = document.createElement('div'); d.className = 'sn-none'; d.textContent = 'nothing matches'; hits.appendChild(d); } return; }
    HITS.forEach(function(it, i){
      var a = document.createElement('a'); a.href = ROOT + it.u; a.setAttribute('data-sel', i === SEL ? '1' : '0');
      var k = document.createElement('span'); k.className = 'sn-k'; k.textContent = it.k || '';
      var b = document.createElement('b'); b.textContent = it.t;
      var s = document.createElement('small'); s.textContent = it.d || '';
      a.appendChild(k); a.appendChild(b); a.appendChild(s); hits.appendChild(a);
    });
    hits.setAttribute('data-open', '1');
  }
  function search(){
    var words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    HITS = []; SEL = 0;
    if(words.length){
      HITS = (window.SITE_INDEX || []).map(function(it){ return [score(it, words), it]; }).filter(function(p){ return p[0] > 0; })
        .sort(function(a, b){ return b[0] - a[0]; }).slice(0, 12).map(function(p){ return p[1]; });
    }
    render();
  }
  // the same document with another hash is a fragment navigation: no reload, `hashchange` fires
  function open(it){ if(it) location.href = ROOT + it.u; }
  q.addEventListener('input', search);
  q.addEventListener('focus', function(){ if(q.value) search(); });
  q.addEventListener('keydown', function(ev){
    if(ev.key === 'ArrowDown' || ev.key === 'ArrowUp'){ ev.preventDefault(); if(!HITS.length) return;
      SEL = (SEL + (ev.key === 'ArrowDown' ? 1 : HITS.length - 1)) % HITS.length; render(); }
    else if(ev.key === 'Enter'){ ev.preventDefault(); open(HITS[SEL]); }
    else if(ev.key === 'Escape'){ q.value = ''; HITS = []; render(); q.blur(); }
  });
  document.addEventListener('click', function(ev){ if(!hits.contains(ev.target) && ev.target !== q){ hits.setAttribute('data-open', '0'); } });
  // Ctrl+K reaches this box on pages that have no search of their own; the studio keeps its own
  if(!document.getElementById('search')){
    document.addEventListener('keydown', function(ev){ if((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k'){ ev.preventDefault(); q.focus(); q.select(); } });
  }
  // what an agent may operate in this bar, in the page's hint table (docs/agent-interface.md)
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, { 'site:search': { t: 'Search the site',
    d: 'type words; the matching pages are listed under the box, and Enter opens the first' },
    'site:learn': { t: 'Learn', d: 'the reference pages: Physics, Machine, Language, Rules, Compilation, Evaluation and Agentic Design; press to list them' },
    'site:architecture': { t: 'Architecture Design', d: 'how a fault-tolerant QCCD computer is laid out at scale: places, roads and a control floor, what a designer decides, and how a design is judged' },
    'site:research': { t: 'Research', d: 'the research sections: Architecture Design, Break Crypto, Fault-tolerant Hamiltonian Simulation and Distributed Computation; press to open the page that lists them, hover to list them here' },
    'site:crypto': { t: 'Break Crypto', d: 'how long a QCCD machine takes to break RSA, elliptic curves and Bitcoin' },
    'site:debug': { t: 'Debug', d: 'step through a program, watch ions and places, and check it against rules; from a Studio page it opens that program' } });
  // Debug, from a Studio page: the debugger opens THIS program at this step (qccd/site/debugpage.py).  The Design
  // page's own work travels through the Studio's autosave, written here first so it is the latest.
  var dbg = document.getElementById('sn-debug');
  if(dbg && window.self === window.top) dbg.addEventListener('click', function(){
    var E = window.EDITOR; if(!E || !E.ready || !E.ready()) return;
    var root; try { root = new URL(ROOT, location.href); } catch(e){ return; }
    var rel = location.pathname.indexOf(root.pathname) === 0 ? location.pathname.slice(root.pathname.length) : '';
    if(!rel || rel.indexOf('debug/') === 0) return;
    var src = rel, step = (typeof frame === 'number') ? frame + 1 : 0;
    try { if(rel === 'studio.html' && ((E.authored && E.authored()) || (E.edits && E.edits().length))){ if(E.autosave) E.autosave(); src = 'design'; } } catch(e){}
    dbg.href = ROOT + 'debug/?src=' + encodeURIComponent(src) + (step > 1 ? '&step=' + step : '');
  });
  window.SITENAV = { search: function(s){ q.value = s; search(); return HITS.slice(); },
    get index(){ return window.SITE_INDEX || []; } };
  // the search index comes after the page: words typed before it is there are looked up when it is
  var index = document.createElement('script');
  index.src = new URL('search.js', here.src).href;
  index.onload = function(){ if(q.value.trim()) search(); };
  document.head.appendChild(index);
})();
