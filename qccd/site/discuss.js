// The Discuss page (qccd/site/discuss.py): the list of discussions, one discussion with its
// replies, and the editor a post is written in.  It talks to /api/discuss (comments_api.py).
//
// A post is Markdown.  `QCCD_MD.parse` (discuss_md.js) turns it into a tree and `render` below
// builds every element of it with createElement and textContent: no text a writer typed is
// ever given to the HTML parser.  An equation is drawn by KaTeX (served by this site, loaded
// the first time a post has one); a figure is an upload of this site; a design plays in a
// frame of a Studio page in its own embed mode -- a page of the site by its address, or the
// Design page, sandboxed, handed a snapshot in a message and opening it through the Studio's own
// API (EDITOR.restore; discuss.py's `studio_block` is the listener there).
(function () {
  'use strict';
  var CFG = window.QCCD_DISCUSS || {}, MD = window.QCCD_MD, APP = document.getElementById('dq');
  if (!APP || !MD) return;

  var ROOT = CFG.root || '../';
  var BASE = '/';                                   // the site's root as a path: /rules/ in a post is BASE + rules/
  try { BASE = new URL(ROOT, location.href).pathname; } catch (e) { BASE = '/'; }
  var API = '/api';
  var CATS = CFG.categories || [], POLICY = null, ME = null;
  var COLOURS = ['#2a78d6', '#eb6834', '#1baf7a', '#4a3aa7', '#c0392b', '#0f766e', '#b45309', '#7c3aed', '#be185d', '#3f6212', '#0369a1', '#57534e'];
  var AUTOSAVE = 'qccd.studio.autosave';            // where the Studio keeps the design a reader is working on

  // ------------------------------------------------------------------ small things
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function add(parent) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]); return parent; }
  function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); }
  function store(k, v) {
    try { if (v === undefined) return localStorage.getItem(k); if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) { /* no store */ }
    return null;
  }
  function catOf(key) { for (var i = 0; i < CATS.length; i++) if (CATS[i].key === key) return CATS[i]; return { key: key, title: key, about: '' }; }
  function sitePath(p) { return BASE + String(p).replace(/^\/+/, ''); }

  function api(method, path, body, raw, ctype) {
    var opt = { method: method, credentials: 'same-origin', headers: {} };
    if (raw != null) { opt.body = raw; opt.headers['Content-Type'] = ctype || 'application/octet-stream'; }
    else if (body != null) { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
    return fetch(API + path, opt).then(function (r) {
      return r.text().then(function (t) {
        var d = null;
        try { d = t ? JSON.parse(t) : {}; } catch (e) { d = null; }
        if (!r.ok || d === null) {
          var err = new Error((d && d.error) || (r.status === 413 ? 'that is too large' : 'the service did not answer (' + r.status + ')'));
          err.status = r.status;
          throw err;
        }
        return d;
      });
    });
  }

  // "3 hours ago", with the date itself on hover
  function when(ts) {
    var s = Math.max(0, Date.now() / 1000 - ts), t;
    if (s < 60) t = 'just now';
    else if (s < 3600) t = Math.floor(s / 60) + ' min ago';
    else if (s < 86400) t = Math.floor(s / 3600) + ' h ago';
    else if (s < 86400 * 30) t = Math.floor(s / 86400) + ' d ago';
    else t = new Date(ts * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    var e = el('time', 'dq-when', t);
    e.title = new Date(ts * 1000).toLocaleString();
    e.dateTime = new Date(ts * 1000).toISOString();
    return e;
  }
  function avatar(a, small) {
    var words = String(a.name || '?').trim().split(/\s+/);
    var e = el('span', 'dq-av' + (small ? ' dq-sm' : ''), ((words[0] || '?')[0] + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase());
    e.style.background = COLOURS[(a.color || 0) % COLOURS.length];
    if (a.guest) e.className += ' dq-guest';
    return e;
  }
  function byline(a) {
    var s = el('span', 'dq-by');
    add(s, el('b', null, a.name));
    if (a.admin) add(s, el('span', 'dq-tag dq-admin', 'admin'));
    if (a.guest) { var g = el('span', 'dq-tag', 'visitor'); g.title = 'written without an account, under the name they gave'; add(s, g); }
    return s;
  }

  // a visitor's keys for what they wrote, and the name they write under
  var KEYS = (function () { try { return JSON.parse(store('qccd.discuss.keys') || '{}') || {}; } catch (e) { return {}; } })();
  KEYS.d = KEYS.d || {}; KEYS.r = KEYS.r || {};
  function keep(kind, id, key) { if (!key) return; KEYS[kind][id] = key; store('qccd.discuss.keys', JSON.stringify(KEYS)); }
  function mine(kind, id, author) {
    if (ME && ME.admin) return true;
    if (author && author.id != null) return !!ME && ME.id === author.id;
    return !!KEYS[kind][id];
  }

  // ------------------------------------------------------------------ KaTeX, the first time a post has an equation
  var katexLoading = null;
  function loadKatex() {
    if (window.katex) return Promise.resolve(window.katex);
    if (katexLoading) return katexLoading;
    katexLoading = new Promise(function (ok, no) {
      if (!CFG.katex) return no(new Error('equations are not set up on this copy of the site'));
      var l = document.createElement('link'); l.rel = 'stylesheet'; l.href = CFG.katex + 'katex.min.css';
      document.head.appendChild(l);
      var s = document.createElement('script'); s.src = CFG.katex + 'katex.min.js';
      s.onload = function () { ok(window.katex); };
      s.onerror = function () { katexLoading = null; no(new Error('the equation renderer did not load')); };
      document.head.appendChild(s);
    });
    return katexLoading;
  }
  function typeset(node) {
    var k = window.katex;
    if (!k || !node._tex) return;
    try {
      k.render(node._tex, node, { displayMode: !!node._display, throwOnError: false, trust: false, strict: 'ignore',
                                  maxSize: 20, maxExpand: 300, output: 'htmlAndMathml' });
      node.classList.remove('dq-raw');
    } catch (e) { node.title = String(e && e.message || e); }
  }
  function typesetAll(scope) {
    var list = scope.querySelectorAll('.dq-math.dq-raw');
    if (!list.length) return;
    loadKatex().then(function () { for (var i = 0; i < list.length; i++) typeset(list[i]); }).catch(function () { /* the TeX stays as text */ });
  }

  // ------------------------------------------------------------------ a tree, as elements
  function renderInline(nodes, parent) {
    for (var i = 0; i < nodes.length; i++) {
      var x = nodes[i], e;
      if (typeof x === 'string') { parent.appendChild(document.createTextNode(x)); continue; }
      if (x.t === 'br') parent.appendChild(document.createElement('br'));
      else if (x.t === 'b' || x.t === 'i' || x.t === 's') { e = el(x.t === 'b' ? 'strong' : x.t === 'i' ? 'em' : 's'); renderInline(x.c, e); parent.appendChild(e); }
      else if (x.t === 'code') parent.appendChild(el('code', null, x.text));
      else if (x.t === 'math') {
        e = el(x.display ? 'div' : 'span', 'dq-math dq-raw' + (x.display ? ' dq-display' : ''), x.display ? x.tex : '$' + x.tex + '$');
        e._tex = x.tex; e._display = !!x.display;
        parent.appendChild(e);
      } else if (x.t === 'a') {
        e = el('a');
        var out = /^https?:/i.test(x.href);
        e.href = out || /^(mailto:|#|\/api\/)/i.test(x.href) ? x.href : sitePath(x.href);
        if (out) { e.target = '_blank'; e.rel = 'noopener noreferrer nofollow ugc'; }
        renderInline(x.c, e);
        parent.appendChild(e);
      } else if (x.t === 'img') {
        e = el('img', 'dq-inline');
        e.src = /^\/api\//.test(x.src) ? x.src : sitePath(x.src);
        e.alt = x.alt || ''; e.loading = 'lazy';
        parent.appendChild(e);
      }
    }
  }

  function render(tree, parent) {
    for (var i = 0; i < tree.length; i++) {
      var b = tree[i], e, j;
      if (b.t === 'p') { e = el('p'); renderInline(b.c, e); }
      else if (b.t === 'h') { e = el('h' + Math.min(6, b.level + 2), 'dq-h dq-h' + b.level); renderInline(b.c, e); }
      else if (b.t === 'code') {
        e = el('pre');
        if (b.lang) e.setAttribute('data-lang', b.lang);
        add(e, el('code', null, b.text));
      } else if (b.t === 'quote') { e = el('blockquote'); render(b.c, e); }
      else if (b.t === 'ul' || b.t === 'ol') {
        e = el(b.t);
        if (b.t === 'ol' && b.start > 1) e.start = b.start;
        for (j = 0; j < b.items.length; j++) { var li = el('li'); render(b.items[j], li); e.appendChild(li); }
      } else if (b.t === 'hr') e = el('hr');
      else if (b.t === 'table') {
        e = el('div', 'tw');
        var tb = el('table'), th = el('thead'), tr = el('tr'), body = el('tbody'), c, r;
        for (j = 0; j < b.head.length; j++) { c = el('th'); if (b.align[j]) c.style.textAlign = b.align[j]; renderInline(b.head[j], c); tr.appendChild(c); }
        th.appendChild(tr);
        for (r = 0; r < b.rows.length; r++) {
          tr = el('tr');
          for (j = 0; j < b.rows[r].length; j++) { c = el('td'); if (b.align[j]) c.style.textAlign = b.align[j]; renderInline(b.rows[r][j], c); tr.appendChild(c); }
          body.appendChild(tr);
        }
        add(tb, th, body); e.appendChild(tb);
      } else if (b.t === 'math') {
        e = el('div', 'dq-math dq-display dq-raw', b.tex);
        e._tex = b.tex; e._display = true;
      } else if (b.t === 'figure') {
        e = el('figure', 'dq-fig');
        var a = el('a'), im = el('img');
        im.src = /^\/api\//.test(b.src) ? b.src : sitePath(b.src);
        im.alt = b.alt || ''; im.loading = 'lazy';
        a.href = im.src; a.target = '_blank'; a.rel = 'noopener';
        a.appendChild(im); e.appendChild(a);
        if (b.alt) e.appendChild(el('figcaption', null, b.alt));
      } else if (b.t === 'studio' || b.t === 'design') e = embed(b);
      if (e) parent.appendChild(e);
    }
  }

  // ------------------------------------------------------------------ a design that plays in the post
  //
  // Nothing loads until the reader presses Play: a Studio page is megabytes, and a thread may
  // hold several.  The frame is the page itself in its own embed mode (#embed): the stage and
  // its transport, nothing of this page's.
  // A Studio page keeps the design on it in this browser as it changes (qccd.studio.autosave),
  // and a page of the site playing in a post is a Studio page.  The reader's own unsaved design
  // stays theirs: what a frame in embed mode writes there is put back as it was.  (A stranger's
  // design plays in a sandboxed frame, which has no storage to write to.)
  window.addEventListener('storage', function (ev) {
    if (ev.key !== AUTOSAVE || !ev.url || !/#(.*&)?embed(&|$)/.test(ev.url)) return;
    store(AUTOSAVE, ev.oldValue === undefined ? null : ev.oldValue);
  });

  function embed(b) {
    var box = el('figure', 'dq-embed'), stage = el('div', 'dq-stage'), play = el('button', 'dq-play'), cap = el('figcaption');
    play.type = 'button';
    add(play, el('span', 'dq-tri'), el('b', null, 'Play this design'),
        el('small', null, b.t === 'studio' ? b.src : 'a design made in the Studio'));
    stage.appendChild(play);
    if (b.caption) add(cap, el('span', null, b.caption));
    var size = el('span', 'dq-esize');
    cap.appendChild(size);
    var links = el('span', 'dq-elinks');
    if (b.t === 'studio') {
      var open = el('a', null, 'Open the page');
      open.href = sitePath(b.src) + (b.frag ? '#' + b.frag : '');
      links.appendChild(open);
    } else {
      var dl = el('a', null, 'Download the design');
      dl.href = API + '/discuss/file/' + b.id;
      dl.title = 'a .json file: drop it on the Design page to open it there';
      links.appendChild(dl);
    }
    cap.appendChild(links);
    add(box, stage, cap);
    play.addEventListener('click', function () {
      clear(stage);
      var f = el('iframe', 'dq-frame');
      f.title = b.caption || 'a QCCD design, playing';
      f.setAttribute('allowfullscreen', '');
      if (b.t === 'studio') {
        f.src = sitePath(b.src) + '#embed' + (b.frag ? '&' + b.frag : '');
        stage.appendChild(f);
        return;
      }
      // A design is a stranger's file, and the Studio was written to open its reader's own.  So
      // the Studio that opens it runs apart from this site: a sandboxed frame has an origin of
      // its own, with no cookie, no storage and no way to this page.  The two talk in messages
      // (discuss.py, `studio_block`): ready -> the design -> opened, or why not.
      var note = el('div', 'dq-wait', 'Loading the design…');
      stage.appendChild(note);
      fetch(API + '/discuss/file/' + b.id, { credentials: 'same-origin' }).then(function (r) {
        if (!r.ok) throw new Error(r.status === 404 ? 'this design is no longer on the site' : 'the design did not load (' + r.status + ')');
        return r.text();
      }).then(function (text) {
        var snap = JSON.parse(text);
        if (!snap || snap.kind !== 'qccd.studio') throw new Error('that file is not a Studio design');
        var done = false, timer = setTimeout(function () { fail('The Studio did not start.'); }, 40000);
        function end() { done = true; clearTimeout(timer); window.removeEventListener('message', heard); }
        function fail(why) {
          if (done) return;
          end();
          note.textContent = why; note.className = 'dq-wait dq-bad';
          if (f.parentNode) f.parentNode.removeChild(f);
        }
        function heard(ev) {
          var m = ev.data;
          if (ev.source !== f.contentWindow || !m || m.kind !== 'qccd.discuss.design' || done) return;
          // the frame's origin has no name to address it by; the design is public anyway
          if (m.ready) { f.contentWindow.postMessage({ kind: 'qccd.discuss.open', snap: snap }, '*'); return; }
          if (!m.ok) return fail('This design could not be opened' + (m.why ? ': ' + String(m.why).slice(0, 200) : '.'));
          end();
          if (note.parentNode) note.parentNode.removeChild(note);
          f.style.visibility = 'visible';
          var n = m.machine | 0, k = m.steps | 0;
          size.textContent = n + ' machine statement' + (n === 1 ? '' : 's') + ', ' + k + ' programme step' + (k === 1 ? '' : 's');
        }
        window.addEventListener('message', heard);
        f.setAttribute('sandbox', 'allow-scripts');
        f.style.visibility = 'hidden';
        f.src = sitePath('studio.html') + '#embed';
        stage.appendChild(f);
      }).catch(function (e) { note.textContent = String(e && e.message || e); note.className = 'dq-wait dq-bad'; });
    });
    return box;
  }

  function body(text) {
    var d = el('div', 'dq-body');
    render(MD.parse(text), d);
    typesetAll(d);
    return d;
  }

  // ------------------------------------------------------------------ a dialog
  function dialog(title, wide) {
    var back = el('div', 'dq-back'), box = el('div', 'dq-dlg' + (wide ? ' dq-wide' : '')), head = el('div', 'dq-dhead'), x = el('button', 'dq-x', '×');
    x.type = 'button'; x.setAttribute('aria-label', 'close');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', title);
    add(head, el('b', null, title), x);
    var main = el('div', 'dq-dbody');
    add(box, head, main); back.appendChild(box);
    var last = document.activeElement;
    function close() { document.removeEventListener('keydown', esc, true); if (back.parentNode) back.parentNode.removeChild(back); if (last && last.focus) last.focus(); }
    function esc(ev) { if (ev.key === 'Escape') { ev.stopPropagation(); close(); } }
    x.addEventListener('click', close);
    back.addEventListener('mousedown', function (ev) { if (ev.target === back) close(); });
    document.addEventListener('keydown', esc, true);
    document.body.appendChild(back);
    return { body: main, close: close, box: box };
  }

  // ------------------------------------------------------------------ the editor
  //
  // A textarea, a toolbar that writes Markdown into it, and the post as it will be read, live.
  function editor(opts) {
    var wrap = el('div', 'dq-editor'), bar = el('div', 'dq-bar'), panes = el('div', 'dq-panes');
    var ta = el('textarea', 'dq-ta'), pv = el('div', 'dq-preview dq-body'), msg = el('div', 'dq-emsg');
    ta.placeholder = opts.placeholder || 'Write in Markdown. $x^2$ is an equation; drop or paste a figure.';
    ta.rows = opts.rows || 10;
    ta.spellcheck = true;
    ta.setAttribute('aria-label', opts.label || 'the post, in Markdown');
    var max = (POLICY && POLICY.max_post) || 20000;
    var draftKey = opts.draft ? 'qccd.discuss.draft.' + opts.draft : null;
    if (opts.value) ta.value = opts.value;
    else if (draftKey) ta.value = store(draftKey) || '';

    function say(text, bad) { msg.textContent = text || ''; msg.className = 'dq-emsg' + (bad ? ' dq-bad' : ''); }

    // --- writing into the text
    function wrapSel(before, after, sample) {
      var s = ta.selectionStart, e = ta.selectionEnd, v = ta.value, sel = v.slice(s, e) || sample || '';
      ta.setRangeText(before + sel + after, s, e, 'end');
      ta.setSelectionRange(s + before.length, s + before.length + sel.length);
      ta.focus(); changed();
    }
    function lines(prefix) {
      var s = ta.selectionStart, e = ta.selectionEnd, v = ta.value;
      var a = v.lastIndexOf('\n', s - 1) + 1, b = v.indexOf('\n', e); if (b < 0) b = v.length;
      var n = 0, out = v.slice(a, b).split('\n').map(function (l) { n++; return (typeof prefix === 'function' ? prefix(n) : prefix) + l; }).join('\n');
      ta.setRangeText(out, a, b, 'select');
      ta.focus(); changed();
    }
    // a block goes on lines of its own
    function block(text) {
      var s = ta.selectionStart, v = ta.value;
      var pre = s > 0 && v[s - 1] !== '\n' ? '\n\n' : (s > 1 && v[s - 2] !== '\n' ? '\n' : '');
      var post = v[ta.selectionEnd] === '\n' ? '\n' : '\n\n';
      ta.setRangeText(pre + text + post, s, ta.selectionEnd, 'end');
      ta.focus(); changed();
    }
    function insert(text) { ta.setRangeText(text, ta.selectionStart, ta.selectionEnd, 'end'); ta.focus(); changed(); }

    // --- the toolbar
    function tool(label, title, fn, cls) {
      var b = el('button', 'dq-tool' + (cls ? ' ' + cls : ''), label);
      b.type = 'button'; b.title = title; b.setAttribute('aria-label', title);
      b.addEventListener('click', function () { fn(); });
      bar.appendChild(b);
      return b;
    }
    function sep() { bar.appendChild(el('span', 'dq-sep')); }
    tool('B', 'Bold (Ctrl+B)', function () { wrapSel('**', '**', 'bold'); }, 'dq-tb');
    tool('I', 'Italic (Ctrl+I)', function () { wrapSel('*', '*', 'italic'); }, 'dq-ti');
    tool('H', 'Heading', function () { lines('## '); });
    tool('“ ”', 'Quote', function () { lines('> '); });
    tool('</>', 'Code', function () {
      var sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
      if (sel.indexOf('\n') >= 0 || !sel) block('```\n' + (sel || 'code') + '\n```'); else wrapSel('`', '`');
    }, 'dq-tm');
    tool('• List', 'Bulleted list', function () { lines('- '); });
    tool('1. List', 'Numbered list', function () { lines(function (n) { return n + '. '; }); });
    tool('Table', 'Table', function () { block('| design | ions | time |\n|---|---:|---:|\n| ring | 24 | 3.1 ms |\n| grid | 81 | 2.4 ms |'); });
    sep();
    tool('∑ x²', 'An equation in the line: $ ... $', function () { wrapSel('$', '$', 'p_L = A\\,(p/p_{th})^{(d+1)/2}'); }, 'dq-tm');
    tool('∑ block', 'An equation on its own line: $$ ... $$', function () {
      var sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
      block('$$\n' + (sel || '\\bar n(t) = \\bar n_0 + \\dot{\\bar n}\\, t') + '\n$$');
    }, 'dq-tm');
    sep();
    tool('Link', 'Link (Ctrl+K)', function () { wrapSel('[', '](https://)', 'text'); });
    tool('Cite a page', 'Find a page of this site and cite it', function () { pagePicker(false); }, 'dq-tw');
    tool('Figure', 'Add a figure: PNG, JPEG, GIF or WebP (or paste or drop one)', function () { file.click(); }, 'dq-tw');
    tool('Animation', 'Show a design of this site playing in the post', function () { pagePicker(true); }, 'dq-tw');
    tool('My design', 'Show a design you made in the Studio, playing in the post', designPicker, 'dq-tw');

    var file = el('input'); file.type = 'file'; file.accept = 'image/png,image/jpeg,image/gif,image/webp'; file.hidden = true;
    file.addEventListener('change', function () { if (file.files && file.files[0]) upload(file.files[0]); file.value = ''; });

    // --- a figure: chosen, pasted or dropped
    function upload(f) {
      var lim = (POLICY && POLICY.max_image) || 2097152;
      if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) return say('A figure is a PNG, JPEG, GIF or WebP image. Export an SVG or a PDF page as PNG first.', true);
      if (f.size > lim) return say('That figure is ' + (f.size / 1048576).toFixed(1) + ' MB; a figure is at most ' + (lim / 1048576) + ' MB.', true);
      say('Adding ' + f.name + '…');
      var name = f.name || 'figure';
      api('POST', '/discuss/upload?kind=image&name=' + encodeURIComponent(name), null, f, f.type).then(function (d) {
        block('![' + name.replace(/\.[A-Za-z0-9]+$/, '').replace(/[\[\]]/g, '') + '](' + d.file.url + ')');
        say('The text in the square brackets is the caption.');
      }).catch(function (e) { say(e.status === 401 ? 'Sign in to add a figure.' : 'The figure was not added: ' + e.message, true); });
    }
    ta.addEventListener('paste', function (ev) {
      var items = (ev.clipboardData && ev.clipboardData.items) || [];
      for (var i = 0; i < items.length; i++) if (items[i].kind === 'file' && /^image\//.test(items[i].type)) { ev.preventDefault(); upload(items[i].getAsFile()); return; }
    });
    ta.addEventListener('dragover', function (ev) { if (ev.dataTransfer && Array.prototype.indexOf.call(ev.dataTransfer.types || [], 'Files') >= 0) { ev.preventDefault(); wrap.classList.add('dq-drop'); } });
    ta.addEventListener('dragleave', function () { wrap.classList.remove('dq-drop'); });
    ta.addEventListener('drop', function (ev) {
      wrap.classList.remove('dq-drop');
      var f = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
      if (!f) return;
      ev.preventDefault();
      if (/\.json$/i.test(f.name)) uploadDesign(f, f.name); else upload(f);
    });

    // --- a page of the site: to cite, or to play
    function pagePicker(playing) {
      var d = dialog(playing ? 'Show a design playing' : 'Cite a page of this site', true);
      var q = el('input', 'dq-in'), list = el('div', 'dq-hits'), hint = el('p', 'dq-hint');
      q.type = 'search';
      q.placeholder = playing ? 'search the designs: five-qubit, ring, surface code, T factory…' : 'search every page: a rule, a lesson, a machine, a paper…';
      hint.textContent = playing ? 'Every page of the site that plays a programme on a machine. It will play in your post, in its own frame.'
                                 : 'Every page of the site. Cite puts a link in your post.';
      add(d.body, q, hint, list);
      var idx = (window.SITENAV && window.SITENAV.index) || [], studio = null;
      function rows() {
        var words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean), pool = playing ? (studio || []) : idx;
        var hits = pool.map(function (it) {
          var hay = (it.t + ' ' + (it.d || '') + ' ' + (it.k || it.g || '') + ' ' + it.u).toLowerCase(), s = 0;
          for (var w = 0; w < words.length; w++) { if (hay.indexOf(words[w]) < 0) return null; s += it.t.toLowerCase().indexOf(words[w]) >= 0 ? 2 : 1; }
          return [s, it];
        }).filter(Boolean);
        if (words.length) hits.sort(function (a, b) { return b[0] - a[0]; });
        clear(list);
        if (playing && studio === null) { list.appendChild(el('p', 'dq-hint', 'Loading the list of designs…')); return; }
        if (!hits.length) { list.appendChild(el('p', 'dq-hint', pool.length ? 'Nothing matches.' : 'The list is not on this copy of the site.')); return; }
        hits.slice(0, 40).forEach(function (h) {
          var it = h[1], row = el('div', 'dq-hit'), text = el('div', 'dq-hittext');
          add(text, el('b', null, it.t), el('small', null, (it.d || it.g || '') + (it.d || it.g ? ' · ' : '') + '/' + it.u));
          var isStudio = !!(studio && studioSet[it.u.split('#')[0]]);
          var act = el('div', 'dq-hitact');
          if (!playing) {
            var cite = el('button', 'dq-btn', 'Cite'); cite.type = 'button';
            cite.addEventListener('click', function () {
              var sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
              insert('[' + (sel || it.t).replace(/[\[\]]/g, '') + '](/' + it.u + ')');
              d.close();
            });
            act.appendChild(cite);
          }
          if (playing || isStudio) {
            var pl = el('button', 'dq-btn' + (playing ? ' dq-primary' : ''), playing ? 'Add' : 'Play in post'); pl.type = 'button';
            pl.addEventListener('click', function () { block('{{studio: /' + it.u.split('#')[0] + ' | ' + it.t.replace(/[|{}]/g, ' ') + '}}'); d.close(); });
            act.appendChild(pl);
          }
          add(row, text, act); list.appendChild(row);
        });
        if (hits.length > 40) list.appendChild(el('p', 'dq-hint', (hits.length - 40) + ' more: type another word.'));
      }
      var studioSet = {};
      fetch(ROOT + 'debug/config.json').then(function (r) { if (!r.ok) throw new Error('none'); return r.json(); }).then(function (cfg) {
        studio = (cfg.catalogue || []).filter(function (r) { return r.u && r.u !== 'studio.html'; }).map(function (r) { return { t: r.t, g: r.g, u: r.u }; });
        studio.forEach(function (r) { studioSet[r.u] = 1; });
        rows();
      }).catch(function () { studio = []; rows(); });
      q.addEventListener('input', rows);
      rows();
      q.focus();
    }

    // --- a design of the writer's own: what the Studio has autosaved, or a file it saved
    function uploadDesign(blob, name, close) {
      var lim = (POLICY && POLICY.max_design) || 524288;
      if (blob.size > lim) return say('That design is ' + Math.round(blob.size / 1024) + ' KB; a design is at most ' + Math.round(lim / 1024) + ' KB.', true);
      say('Adding the design…');
      api('POST', '/discuss/upload?kind=design&name=' + encodeURIComponent(name || 'design.json'), null, blob, 'application/json').then(function (d) {
        block('{{design: ' + d.file.id + ' | ' + (name || 'my design').replace(/\.json$/i, '').replace(/[|{}]/g, ' ') + '}}');
        say('The text after the bar is the caption.');
        if (close) close();
      }).catch(function (e) { say(e.status === 401 ? 'Sign in to add a design.' : 'The design was not added: ' + e.message, true); if (close) close(); });
    }
    function designPicker() {
      var d = dialog('Show a design of your own'), saved = null, raw = store(AUTOSAVE);
      try { saved = raw ? JSON.parse(raw) : null; } catch (e) { saved = null; }
      var has = saved && saved.kind === 'qccd.studio';
      var p1 = el('div', 'dq-choice'), p2 = el('div', 'dq-choice');
      add(p1, el('b', null, 'The design open in your Studio'));
      if (has) {
        var n = ((saved.program || {}).calls || []).length, m = (saved.edits || []).length + (saved.geom || []).length;
        add(p1, el('p', 'dq-hint', 'This browser has the design you last worked on in the Design page: ' + m + ' machine statement' + (m === 1 ? '' : 's') +
                   ' and ' + n + ' programme step' + (n === 1 ? '' : 's') + '.'));
        var use = el('button', 'dq-btn dq-primary', 'Use it'); use.type = 'button';
        use.addEventListener('click', function () { uploadDesign(new Blob([raw], { type: 'application/json' }), 'my design.json', d.close); });
        p1.appendChild(use);
      } else {
        var go = el('a', null, 'Open the Design page');
        go.href = ROOT + 'studio.html#design'; go.target = '_blank'; go.rel = 'noopener';
        add(p1, add(el('p', 'dq-hint'), document.createTextNode('Nothing is saved in this browser yet. '), go,
                    document.createTextNode(', build a machine and a programme there, then come back: your work is kept as you go.')));
      }
      add(p2, el('b', null, 'A file the Studio saved'), el('p', 'dq-hint', 'The .json file the Design page writes when you save a design.'));
      var pick = el('input'); pick.type = 'file'; pick.accept = '.json,application/json';
      pick.addEventListener('change', function () { if (pick.files && pick.files[0]) uploadDesign(pick.files[0], pick.files[0].name, d.close); });
      p2.appendChild(pick);
      add(d.body, p1, p2, el('p', 'dq-hint', 'To show a design that is already a page of this site, use Animation instead.'));
    }

    // --- the post as it will be read
    var timer = 0;
    function preview() {
      clear(pv);
      if (!ta.value.trim()) { pv.appendChild(el('p', 'dq-hint', 'The post as it will be read appears here.')); return; }
      render(MD.parse(ta.value), pv);
      typesetAll(pv);
    }
    function changed() {
      clearTimeout(timer);
      timer = setTimeout(function () { preview(); if (draftKey) store(draftKey, ta.value || null); }, 140);
      var left = max - ta.value.length;
      count.textContent = left < 2000 ? left + ' characters left' : '';
      count.className = 'dq-count' + (left < 0 ? ' dq-bad' : '');
      if (opts.onchange) opts.onchange();
    }
    ta.addEventListener('input', changed);
    ta.addEventListener('keydown', function (ev) {
      var mod = ev.ctrlKey || ev.metaKey, k = (ev.key || '').toLowerCase();
      if (mod && k === 'b') { ev.preventDefault(); wrapSel('**', '**', 'bold'); }
      else if (mod && k === 'i') { ev.preventDefault(); wrapSel('*', '*', 'italic'); }
      else if (mod && k === 'k') { ev.preventDefault(); ev.stopPropagation(); wrapSel('[', '](https://)', 'text'); }
      else if (mod && k === 'enter') { ev.preventDefault(); if (opts.onsubmit) opts.onsubmit(); }
      else if (k === 'enter' && !ev.shiftKey && !mod) {
        // a list goes on: the next item's mark is written, and an empty item ends the list
        var s = ta.selectionStart, v = ta.value, a = v.lastIndexOf('\n', s - 1) + 1, line = v.slice(a, s);
        var m = /^(\s*)([-*+]|(\d+)[.)])\s+(.*)$/.exec(line);
        if (m && s === ta.selectionEnd) {
          ev.preventDefault();
          if (!m[4]) ta.setRangeText('', a, s, 'end');
          else ta.setRangeText('\n' + m[1] + (m[3] ? (parseInt(m[3], 10) + 1) + m[2].slice(-1) : m[2]) + ' ', s, s, 'end');
          changed();
        }
      }
    });

    var modes = el('div', 'dq-modes'), count = el('span', 'dq-count');
    ['Write', 'Both', 'Preview'].forEach(function (name) {
      var b = el('button', 'dq-mode', name); b.type = 'button';
      b.addEventListener('click', function () { setMode(name.toLowerCase()); store('qccd.discuss.mode', name.toLowerCase()); });
      modes.appendChild(b);
    });
    function setMode(m) {
      wrap.setAttribute('data-mode', m);
      for (var i = 0; i < modes.children.length; i++) modes.children[i].setAttribute('aria-pressed', modes.children[i].textContent.toLowerCase() === m ? 'true' : 'false');
      if (m !== 'write') preview();
    }
    var head = el('div', 'dq-ehead');
    add(head, modes, bar);
    add(panes, ta, pv);
    var foot = el('div', 'dq-efoot');
    add(foot, msg, count);
    add(wrap, head, panes, foot, file);
    // side by side where there is room for both; a reader's own choice (a click above) is kept
    var room = Math.min(window.innerWidth, document.documentElement.clientWidth || window.innerWidth) >= 1000;
    setMode(opts.compact ? (store('qccd.discuss.mode') === 'both' && room ? 'both' : 'write') : (store('qccd.discuss.mode') || (room ? 'both' : 'write')));
    preview();
    return { el: wrap, value: function () { return ta.value; }, set: function (v) { ta.value = v; changed(); },
             focus: function () { ta.focus(); }, say: say, forget: function () { if (draftKey) store(draftKey, null); },
             quote: function (text) { ta.value += (ta.value && !/\n\n$/.test(ta.value) ? (/\n$/.test(ta.value) ? '\n' : '\n\n') : '') + text.split('\n').map(function (l) { return '> ' + l; }).join('\n') + '\n\n'; changed(); ta.focus(); } };
  }

  // the name a visitor writes under (kept in this browser), or nothing for a member
  function nameField() {
    if (ME) return null;
    var w = el('label', 'dq-field'), i = el('input', 'dq-in');
    i.type = 'text'; i.maxLength = 60; i.placeholder = 'your name'; i.value = store('qccd.discuss.name') || ''; i.autocomplete = 'name';
    add(w, el('span', null, 'Name'), i);
    // a field no person sees: a form filled in by a script fills this one too, and is refused
    var trap = el('input'); trap.type = 'text'; trap.name = 'website'; trap.tabIndex = -1; trap.autocomplete = 'off';
    trap.setAttribute('aria-hidden', 'true'); trap.className = 'dq-trap';
    w.appendChild(trap);
    return { el: w, value: function () { return i.value.trim(); }, trap: function () { return trap.value; },
             keep: function () { store('qccd.discuss.name', i.value.trim() || null); }, focus: function () { i.focus(); } };
  }
  function mayPost() { return !!ME || (POLICY && POLICY.post === 'anyone'); }
  function signIn() { var b = document.getElementById('qc-signin'); if (b) b.click(); }
  function gate(what) {
    var p = el('p', 'dq-gate'), b = el('button', 'dq-btn dq-primary', 'Sign in'); b.type = 'button';
    b.addEventListener('click', signIn);
    add(p, document.createTextNode('Sign in ' + what + '. Accounts are by invitation: ask the site admin for a link. '), b);
    return p;
  }

  // ------------------------------------------------------------------ where the page is
  function query() {
    var out = {}, s = location.search.replace(/^\?/, '').split('&');
    for (var i = 0; i < s.length; i++) { var kv = s[i].split('='); if (kv[0]) out[decodeURIComponent(kv[0])] = decodeURIComponent((kv[1] || '').replace(/\+/g, ' ')); }
    return out;
  }
  function href(q) {
    var parts = [];
    // ?new= with no category is still the new-discussion page
    for (var k in q) if (q[k] != null && (q[k] !== '' || k === 'new')) parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(q[k]));
    return location.pathname + (parts.length ? '?' + parts.join('&') : '');
  }
  function go(q, replace) {
    var u = href(q);
    if (replace) history.replaceState(null, '', u); else history.pushState(null, '', u);
    route();
    window.scrollTo(0, 0);
  }
  function link(a, q) {
    a.href = href(q);
    a.addEventListener('click', function (ev) {
      if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      ev.preventDefault(); go(q);
    });
    return a;
  }
  window.addEventListener('popstate', function () { route(); });

  var SEQ = 0;                                     // a view that was left does not draw over the one that replaced it
  function route() {
    var q = query(), seq = ++SEQ;
    if (q.d && /^\d+$/.test(q.d)) return thread(parseInt(q.d, 10), seq);
    if (q['new'] != null) return compose(q['new'], seq);
    return list(q, seq);
  }
  function failed(e, seq) {
    if (seq !== SEQ) return;
    clear(APP);
    add(APP, el('h1', null, 'Discuss'),
        el('p', 'note', e && e.status === 404 ? 'That discussion is not here: it may have been deleted.'
                                               : 'The discussions could not be loaded: ' + (e && e.message || e) + '. This page needs the site\'s own service, which a copy of the pages does not have.'));
    var back = el('a', null, '← All discussions');
    add(APP, add(el('p'), link(back, {})));
  }
  function title(t) { document.title = (t ? t + ' - ' : '') + 'Discuss - QCCD studio'; }

  // ------------------------------------------------------------------ the list
  function list(q, seq) {
    var path = '/discuss?' + (q.category ? 'category=' + encodeURIComponent(q.category) + '&' : '') + (q.q ? 'q=' + encodeURIComponent(q.q) : '');
    api('GET', path).then(function (d) {
      if (seq !== SEQ) return;
      POLICY = d.policy; CATS = d.categories;
      title('');
      clear(APP);
      var top = el('div', 'dq-top'), h = el('div');
      add(h, el('h1', null, 'Discuss'),
          el('p', 'sub', 'Questions, designs, rules and bugs. A post is Markdown with equations, figures, citations of any page of the site, and designs that play.'));
      var nw = el('a', 'dq-btn dq-primary dq-new', 'New discussion');
      link(nw, { 'new': q.category || '' });
      add(top, h, nw); APP.appendChild(top);

      var chips = el('div', 'dq-chips'), all = el('a', 'dq-chip', 'All');
      if (!q.category) all.setAttribute('aria-current', 'true');
      chips.appendChild(link(all, { q: q.q }));
      CATS.forEach(function (c) {
        var a = el('a', 'dq-chip'); a.title = c.about;
        add(a, document.createTextNode(c.title), c.n ? el('span', null, String(c.n)) : null);
        if (q.category === c.key) a.setAttribute('aria-current', 'true');
        chips.appendChild(link(a, { category: c.key, q: q.q }));
      });
      var find = el('form', 'dq-find'), fi = el('input', 'dq-in');
      fi.type = 'search'; fi.placeholder = 'search the discussions'; fi.value = q.q || ''; fi.setAttribute('aria-label', 'search the discussions');
      find.appendChild(fi);
      find.addEventListener('submit', function (ev) { ev.preventDefault(); go({ category: q.category, q: fi.value.trim() }); });
      add(APP, add(el('div', 'dq-filter'), chips, find));
      if (q.category) APP.appendChild(el('p', 'dq-about', catOf(q.category).about));

      var rows = el('div', 'dq-list');
      APP.appendChild(rows);
      function draw(items) {
        items.forEach(function (x) {
          var row = el('article', 'dq-row'), main = el('div', 'dq-rmain'), t = el('a', 'dq-title', x.title), meta = el('div', 'dq-meta');
          link(t, { d: x.id });
          var cat = el('a', 'dq-cat', catOf(x.category).title);
          link(cat, { category: x.category });
          add(meta, cat, avatar(x.author, true), byline(x.author), when(x.created));
          if (x.active > x.created + 60) add(meta, el('span', 'dq-dot', '·'), document.createTextNode('last reply '), when(x.active));
          var head = el('div', 'dq-rhead');
          if (x.pinned) head.appendChild(el('span', 'dq-tag dq-pin', 'pinned'));
          if (x.closed) head.appendChild(el('span', 'dq-tag', 'closed'));
          head.appendChild(t);
          add(main, head, el('p', 'dq-excerpt', MD.plain(x.excerpt, 180)), meta);
          var n = el('a', 'dq-n' + (x.n_replies ? '' : ' dq-none'));
          add(n, el('b', null, String(x.n_replies)), el('span', null, x.n_replies === 1 ? 'reply' : 'replies'));
          link(n, { d: x.id });
          add(row, main, n); rows.appendChild(row);
        });
      }
      draw(d.discussions);
      if (!d.discussions.length) {
        var none = el('div', 'dq-empty');
        add(none, el('b', null, q.q || q.category ? 'Nothing here yet.' : 'No discussions yet.'),
            el('p', null, q.q ? 'No discussion has those words.' : 'Start the first one: ask a question, or show a design.'));
        rows.appendChild(none);
      }
      var shown = d.discussions.length;
      if (d.total > shown) {
        var more = el('button', 'dq-btn dq-more', 'Show more'); more.type = 'button';
        more.addEventListener('click', function () {
          more.disabled = true;
          api('GET', path + '&offset=' + shown).then(function (m) {
            draw(m.discussions); shown += m.discussions.length; more.disabled = false;
            if (shown >= m.total || !m.discussions.length) more.parentNode.removeChild(more);
          }).catch(function () { more.disabled = false; });
        });
        APP.appendChild(more);
      }
    }).catch(function (e) { failed(e, seq); });
  }

  // ------------------------------------------------------------------ a new discussion
  function compose(cat, seq) {
    function draw() {
      if (seq !== SEQ) return;
      title('New discussion');
      clear(APP);
      var back = el('a', 'dq-backlink', '← All discussions');
      add(APP, add(el('p'), link(back, {})), el('h1', null, 'New discussion'));
      if (!mayPost()) { APP.appendChild(gate('to start a discussion')); return; }
      var form = el('form', 'dq-form'), sel = el('select', 'dq-in'), about = el('p', 'dq-about'), ti = el('input', 'dq-in dq-tin');
      CATS.forEach(function (c) { var o = el('option', null, c.title); o.value = c.key; sel.appendChild(o); });
      if (catOf(cat).about) sel.value = cat;
      var say = function () { about.textContent = catOf(sel.value).about; };
      sel.addEventListener('change', say); say();
      ti.type = 'text'; ti.maxLength = (POLICY && POLICY.max_title) || 140; ti.placeholder = 'a title that says what you are asking or showing';
      ti.value = store('qccd.discuss.draft.title') || '';
      ti.addEventListener('input', function () { store('qccd.discuss.draft.title', ti.value || null); });
      var name = nameField();
      var ed = editor({ draft: 'new', rows: 14, onsubmit: function () { send(); } });
      var submit = el('button', 'dq-btn dq-primary', 'Start the discussion'); submit.type = 'submit';
      var cancel = el('a', 'dq-btn', 'Cancel'); link(cancel, {});
      var row = el('div', 'dq-fields');
      add(row, add(el('label', 'dq-field'), el('span', null, 'Category'), sel), name && name.el);
      add(form, row, about, add(el('label', 'dq-field dq-grow'), el('span', null, 'Title'), ti), ed.el,
          add(el('div', 'dq-actions'), submit, cancel, el('span', 'dq-hint', 'Ctrl+Enter posts. Everyone can read a discussion.')));
      APP.appendChild(form);
      function send() {
        if (submit.disabled) return;
        if (ti.value.trim().length < 4) { ed.say('Give the discussion a title.', true); ti.focus(); return; }
        if (!ed.value().trim()) { ed.say('The post is empty.', true); ed.focus(); return; }
        if (name && name.value().length < 2) { ed.say('Say who you are: a name of at least two characters.', true); name.focus(); return; }
        submit.disabled = true; ed.say('Posting…');
        var b = { category: sel.value, title: ti.value, body: ed.value() };
        if (name) { b.name = name.value(); b.website = name.trap(); }
        api('POST', '/discuss', b).then(function (d) {
          keep('d', d.discussion.id, d.key);
          if (name) name.keep();
          ed.forget(); store('qccd.discuss.draft.title', null);
          go({ d: d.discussion.id }, true);
        }).catch(function (e) { submit.disabled = false; ed.say(e.status === 401 ? 'Sign in to start a discussion.' : e.message, true); });
      }
      form.addEventListener('submit', function (ev) { ev.preventDefault(); send(); });
      (ti.value ? ed : ti).focus();
    }
    if (POLICY) return draw();
    api('GET', '/discuss').then(function (d) { POLICY = d.policy; CATS = d.categories; draw(); }).catch(function (e) { failed(e, seq); });
  }

  // ------------------------------------------------------------------ one discussion
  function post(kind, d, x, redraw, ed) {
    var art = el('article', 'dq-post' + (kind === 'd' ? ' dq-first' : '')), head = el('header', 'dq-phead'), acts = el('span', 'dq-acts');
    art.id = (kind === 'd' ? 'post' : 'reply-' + x.id);
    add(head, avatar(x.author), byline(x.author), when(x.created));
    if (x.edited) { var edm = el('span', 'dq-edited', 'edited'); edm.title = new Date(x.edited * 1000).toLocaleString(); head.appendChild(edm); }
    var slot = el('div');
    slot.appendChild(body(x.body));
    function act(label, fn, title) { var b = el('button', 'dq-act', label); b.type = 'button'; if (title) b.title = title; b.addEventListener('click', fn); acts.appendChild(b); return b; }
    if (ed) act('Quote', function () { ed.quote(x.body); }, 'quote this in your reply');
    if (mine(kind, x.id, x.author)) {
      act('Edit', function () {
        clear(slot);
        var e2 = editor({ value: x.body, rows: 10, compact: kind === 'r', onsubmit: function () { save.click(); } });
        var save = el('button', 'dq-btn dq-primary', 'Save'), cancel = el('button', 'dq-btn', 'Cancel'), ti = null;
        save.type = cancel.type = 'button';
        if (kind === 'd') { ti = el('input', 'dq-in dq-tin'); ti.type = 'text'; ti.value = d.title; ti.maxLength = (POLICY && POLICY.max_title) || 140; slot.appendChild(ti); }
        add(slot, e2.el, add(el('div', 'dq-actions'), save, cancel));
        cancel.addEventListener('click', redraw);
        save.addEventListener('click', function () {
          save.disabled = true;
          var b = { body: e2.value(), key: KEYS[kind][x.id] };
          if (ti) b.title = ti.value;
          api('POST', kind === 'd' ? '/discuss/' + d.id + '/edit' : '/discuss/replies/' + x.id + '/edit', b)
            .then(redraw).catch(function (e) { save.disabled = false; e2.say(e.message, true); });
        });
        e2.focus();
      });
      act('Delete', function () {
        if (!confirm(kind === 'd' ? 'Delete this discussion and every reply under it?' : 'Delete this reply?')) return;
        api('DELETE', kind === 'd' ? '/discuss/' + d.id : '/discuss/replies/' + x.id, { key: KEYS[kind][x.id] })
          .then(function () { if (kind === 'd') go({}, true); else redraw(); }).catch(function (e) { alert(e.message); });
      });
    }
    head.appendChild(acts);
    add(art, head, slot);
    return art;
  }

  function thread(id, seq) {
    function load() {
      api('GET', '/discuss/' + id).then(function (r) {
        if (seq !== SEQ) return;
        var d = r.discussion;
        POLICY = r.policy;
        title(d.title);
        clear(APP);
        var back = el('a', 'dq-backlink', '← All discussions'), cat = el('a', 'dq-cat', catOf(d.category).title);
        link(back, {}); link(cat, { category: d.category });
        var crumbs = add(el('p', 'dq-crumbs'), back, cat);
        if (d.pinned) crumbs.appendChild(el('span', 'dq-tag dq-pin', 'pinned'));
        if (d.closed) crumbs.appendChild(el('span', 'dq-tag', 'closed'));
        add(APP, crumbs, el('h1', 'dq-h1', d.title));

        // an admin pins and closes; the author closes their own
        var adm = el('div', 'dq-admin-row');
        function state(label, b) {
          var btn = el('button', 'dq-act', label); btn.type = 'button';
          btn.addEventListener('click', function () { b.key = KEYS.d[d.id]; api('POST', '/discuss/' + d.id + '/state', b).then(load).catch(function (e) { alert(e.message); }); });
          adm.appendChild(btn);
        }
        if (ME && ME.admin) state(d.pinned ? 'Unpin' : 'Pin to the top', { pinned: !d.pinned });
        if (mine('d', d.id, d.author)) state(d.closed ? 'Reopen' : 'Close to replies', { closed: !d.closed });
        if (adm.firstChild) APP.appendChild(adm);

        var canReply = mayPost() && (!d.closed || (ME && ME.admin)), ed = null, name = null;
        if (canReply) { name = nameField(); ed = editor({ draft: 'reply.' + d.id, rows: 6, compact: true, placeholder: 'Write a reply in Markdown.', onsubmit: function () { send(); } }); }
        APP.appendChild(post('d', d, d, load, ed));
        var n = d.replies.length;
        APP.appendChild(el('h2', 'dq-rcount', n ? n + (n === 1 ? ' reply' : ' replies') : 'No replies yet'));
        d.replies.forEach(function (x) { APP.appendChild(post('r', d, x, load, ed)); });

        var box = el('div', 'dq-reply');
        if (d.closed && !(ME && ME.admin)) box.appendChild(el('p', 'dq-gate', 'This discussion is closed to replies.'));
        else if (!mayPost()) box.appendChild(gate('to reply'));
        else {
          var submit = el('button', 'dq-btn dq-primary', 'Reply'); submit.type = 'button';
          add(box, el('h3', null, 'Your reply'), name && name.el, ed.el, add(el('div', 'dq-actions'), submit, el('span', 'dq-hint', 'Ctrl+Enter posts.')));
          var send = function () {
            if (submit.disabled) return;
            if (!ed.value().trim()) { ed.say('The reply is empty.', true); ed.focus(); return; }
            if (name && name.value().length < 2) { ed.say('Say who you are: a name of at least two characters.', true); name.focus(); return; }
            submit.disabled = true; ed.say('Posting…');
            var b = { body: ed.value() };
            if (name) { b.name = name.value(); b.website = name.trap(); }
            api('POST', '/discuss/' + d.id + '/replies', b).then(function (x) {
              keep('r', x.reply.id, x.key);
              if (name) name.keep();
              ed.forget(); ed.set('');
              load();
            }).catch(function (e) { submit.disabled = false; ed.say(e.status === 401 ? 'Sign in to reply.' : e.message, true); });
          };
          submit.addEventListener('click', send);
        }
        APP.appendChild(box);
        if (location.hash && /^#reply-\d+$/.test(location.hash)) { var at = document.getElementById(location.hash.slice(1)); if (at) at.scrollIntoView(); }
      }).catch(function (e) { failed(e, seq); });
    }
    load();
  }

  // ------------------------------------------------------------------ who is reading
  // the comment layer says when the reader signs in or out; the page is drawn again as theirs
  window.addEventListener('qccd:me', function (ev) {
    var was = ME ? ME.id : null, now = ev.detail ? ev.detail.id : null;
    ME = ev.detail || null;
    if (was !== now) route();
  });
  window.QCCD_DISCUSS_PAGE = { render: render, body: body, route: route, me: function () { return ME; } };
  api('GET', '/me').then(function (d) { ME = d.user || null; }).catch(function () { ME = null; }).then(route);
})();
