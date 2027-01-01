(function(){
  if(typeof document === 'undefined' || !document.querySelector) return;
  var main = document.querySelector('main');
  if(!main) return;

  // ---- code: one face, and the words that carry the meaning in their own colour -------
  var KW = {
    py: 'from import def class return None True False and or not in is for while if else with as lambda',
    qasm: 'OPENQASM include qreg creg gate opaque barrier measure reset if',
    tsir: 'init cool shuttle gate measure reset swap split merge rotate barrier op idle',
    json: 'true false null'
  };
  function guess(t){
    if(/^\s*OPENQASM|\bqreg\b|\bcreg\b/.test(t)) return 'qasm';
    if(/^\s*[[{]/.test(t)) return 'json';
    if(/^\s*(from|import|def|class)\s/m.test(t)) return 'py';
    if(/^#\d+\s/m.test(t) || /\b(shuttle|init|cool)\b/.test(t)) return 'tsir';
    return '';
  }
  var RX_HASH = /(#[^\n]*|\/\/[^\n]*)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(\b\d+(?:\.\d+)?(?:e[-+]?\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)/g;
  var RX_PLAIN = /(\/\/[^\n]*)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(#\d+|\b\d+(?:\.\d+)?(?:e[-+]?\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)/g;
  function paint(el){
    var text = el.textContent, lang = guess(text), words = ' ' + (KW[lang] || '') + ' ';
    var rx = (lang === 'py' || lang === '') ? RX_HASH : RX_PLAIN;
    rx.lastIndex = 0;
    var frag = document.createDocumentFragment(), i = 0, m;
    while((m = rx.exec(text))){
      if(m.index > i) frag.appendChild(document.createTextNode(text.slice(i, m.index)));
      var cls = m[1] ? 'tk-c' : m[2] ? 'tk-s' : m[3] ? 'tk-n'
              : (m[4] && words.indexOf(' ' + m[4] + ' ') >= 0 ? 'tk-k' : '');
      if(cls){ var sp = document.createElement('span'); sp.className = cls; sp.textContent = m[0]; frag.appendChild(sp); }
      else frag.appendChild(document.createTextNode(m[0]));
      i = m.index + m[0].length;
    }
    if(i < text.length) frag.appendChild(document.createTextNode(text.slice(i)));
    el.textContent = '';
    el.appendChild(frag);
  }
  Array.prototype.forEach.call(main.querySelectorAll('pre'), function(pre){
    var el = (pre.children.length === 1 && pre.firstElementChild.tagName === 'CODE') ? pre.firstElementChild : pre;
    if(el.children.length) return;                    // already marked up by whoever wrote it
    if(el.textContent.length > 20000) return;
    paint(el);
  });

  // ---- the contents rail, built from the page's own headings --------------------------
  var items = [];
  Array.prototype.forEach.call(main.querySelectorAll('h2,h3'), function(h){
    var id = h.id;
    if(!id){ var q = h.parentElement; if(q && q !== main && q.id && q.firstElementChild === h) id = q.id; }
    if(!id) return;
    var c = h.querySelector('code'), t;
    if(c) t = c.textContent || '';
    else { var k = h.cloneNode(true), an = k.querySelector('.anchor'); if(an) an.parentNode.removeChild(an); t = k.textContent || ''; }
    t = t.replace(/\s+/g, ' ').trim();
    if(!t) return;
    if(t.length > 44) t = t.slice(0, 43) + '…';
    items.push({ id: id, t: t, lvl: h.tagName === 'H3' ? 3 : 2 });
  });
  if(items.length < 3) return;                        // not a page anyone needs a map of

  var nav = document.createElement('nav');
  nav.id = 'sitetoc'; nav.setAttribute('aria-label', 'on this page');
  var lbl = document.createElement('p'); lbl.className = 'tc-l'; lbl.textContent = 'On this page';
  nav.appendChild(lbl);
  items.forEach(function(it){
    var a = document.createElement('a');
    a.href = '#' + it.id; a.textContent = it.t; a.title = it.t;
    if(it.lvl === 3) a.className = 'tc-3';
    nav.appendChild(a);
  });
  document.body.appendChild(nav);

  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  nav.addEventListener('click', function(ev){
    var a = ev.target && ev.target.closest ? ev.target.closest('a') : null;
    if(!a || !nav.contains(a)) return;
    var t = document.getElementById(a.getAttribute('href').slice(1));
    if(!t) return;
    ev.preventDefault();
    t.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
    try { history.replaceState(null, '', a.getAttribute('href')); } catch(e){}
  });

  var RAIL = 218, GAP = 26, cardW = 0;
  function measure(){
    main.style.marginLeft = ''; main.style.marginRight = '';
    cardW = main.offsetWidth;
    place();
  }
  function place(){
    var room = window.innerWidth - (cardW + RAIL + GAP);
    if(room < 34 || window.innerWidth < 1160){
      nav.style.display = 'none';
      main.style.marginLeft = ''; main.style.marginRight = '';
      return;
    }
    var left = Math.round(room / 2);
    nav.style.display = '';
    nav.style.left = left + 'px';
    main.style.marginLeft = (left + RAIL + GAP) + 'px';
    main.style.marginRight = '0';
  }
  var on = null;
  function spy(){
    var y = window.scrollY + 120, cur = items[0].id;
    for(var i = 0; i < items.length; i++){
      var e = document.getElementById(items[i].id);
      if(e && e.getBoundingClientRect().top + window.scrollY <= y) cur = items[i].id;
    }
    if(cur === on) return;
    on = cur;
    Array.prototype.forEach.call(nav.getElementsByTagName('a'), function(a){
      var base = a.className.replace(/\s*tc-on/, '');
      a.className = base + (a.getAttribute('href') === '#' + cur ? ' tc-on' : '');
    });
  }
  var tick = false;
  function frame(){ tick = false; spy(); }
  function ask(){ if(tick) return; tick = true; (window.requestAnimationFrame || setTimeout)(frame, 16); }
  window.addEventListener('scroll', ask, { passive: true });
  window.addEventListener('resize', function(){ measure(); ask(); });
  if(window.ResizeObserver){ try { new ResizeObserver(function(){ measure(); }).observe(document.body); } catch(e){} }
  measure();
  spy();
})();
