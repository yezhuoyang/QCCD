(function(){
  // A static page anywhere (file://, the test shim, an embedded example inside an iframe)
  // gets nothing from this: no widget, no requests.
  if(typeof window === 'undefined' || typeof document === 'undefined' || typeof location === 'undefined') return;
  if(typeof fetch !== 'function' || !window.addEventListener || !document.querySelector) return;
  if(!/^https?:$/.test(location.protocol)) return;
  try { if(window.top !== window.self) return; } catch(e){ return; }
  if(/(^|&)embed(&|$)/.test((location.hash || '').replace(/^#/, ''))) return;

  var API = '/api';
  var PAGE = location.pathname.replace(/index\.html$/, '');
  if(window.QCCD_MIRROR){
    // a workspace's own copy of the site (qccd/workspace/mirror.py) shows it under /web/; a note is
    // kept under the site's own address, and the person's agent reaches it through this hook
    PAGE = PAGE.replace(/^\/web(?=\/)/, '');
    window.QCCD_COMMENTS_HOOK = function(){ return { api: api, describe: describe, resolveAnchor: resolve, reload: load,
      me: function(){ return ME; }, page: function(){ return PAGE; }, threads: function(){ return THREADS; } }; };
  }
  var PALETTE = ['#2a78d6','#d64545','#1baf7a','#eb6834','#4a3aa7','#c2308a','#0e9aa7','#8a6d1e','#5b8c1e','#b5471b','#6b4fbb','#2f7f6e'];
  var ME = null, THREADS = [], NODES = {}, DRAFT = null, PLACING = false, HIDDEN = false, LAYER = null, NAV = null, HINT = null, MENU = null;
  // addressed notes stay on the page, quietly, until a reader asks for them to go away
  var HIDEDONE = false;
  var FOLDED = {}, MOVED = {};
  var BAR = 40;                                      // the site bar, sticky at the top of every page
  try { HIDDEN = localStorage.getItem('qc-hidden') === '1'; } catch(e){}
  try { HIDEDONE = localStorage.getItem('qc-hidedone') === '1'; } catch(e){}
  try { FOLDED = JSON.parse(localStorage.getItem('qc-fold:' + PAGE) || '{}') || {}; } catch(e){ FOLDED = {}; }
  try { MOVED = JSON.parse(localStorage.getItem('qc-move:' + PAGE) || '{}') || {}; } catch(e){ MOVED = {}; }

  // ---- the API -------------------------------------------------------------------------
  function api(method, path, body){
    var opt = { method: method, credentials: 'same-origin', headers: {} };
    if(body !== undefined){ opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    return fetch(API + path, opt).then(function(r){
      return r.text().then(function(t){
        var d = null; try { d = t ? JSON.parse(t) : null; } catch(e){}
        if(!r.ok){ var err = new Error((d && d.error) || ('HTTP ' + r.status)); err.status = r.status; err.body = d; throw err; }
        return d;
      });
    });
  }

  // ---- small helpers -------------------------------------------------------------------
  function el(tag, cls, text){ var e = document.createElement(tag); if(cls) e.className = cls; if(text != null) e.textContent = text; return e; }
  function colour(u){ return PALETTE[((u && u.color) || 0) % PALETTE.length]; }
  function initials(name){
    var w = String(name || '?').trim().split(/\s+/).filter(Boolean);
    return ((w[0] || '?')[0] + (w.length > 1 ? w[w.length - 1][0] : '')).toUpperCase();
  }
  function avatar(u, small){ var a = el('span', 'qc-av' + (small ? ' qc-sm' : ''), initials(u && u.name)); a.style.background = colour(u); a.title = (u && u.name) || ''; return a; }
  function when(t){
    var d = new Date(t * 1000), now = new Date();
    var o = { month: 'short', day: 'numeric' };
    if(d.getFullYear() !== now.getFullYear()) o.year = 'numeric';
    try { return d.toLocaleDateString(undefined, o) + ' ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }); } catch(e){ return d.toISOString().slice(0, 16); }
  }
  function cssEscape(s){ return (window.CSS && CSS.escape) ? CSS.escape(s) : String(s).replace(/([^\w-])/g, '\\$1'); }
  function stopKeys(node){ ['keydown', 'keyup', 'keypress'].forEach(function(k){ node.addEventListener(k, function(ev){ ev.stopPropagation(); }); }); }
  function canDelete(owner){ return !!ME && (ME.admin || (owner && owner.id === ME.id)); }
  function saveFold(){ try { localStorage.setItem('qc-fold:' + PAGE, JSON.stringify(FOLDED)); } catch(e){} }
  function saveMoved(){ try { localStorage.setItem('qc-move:' + PAGE, JSON.stringify(MOVED)); } catch(e){} }
  // an eye, and the same eye struck through: drawn, so they need no icon font
  var EYE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYE_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/><path d="M4 4l16 16"/></svg>';

  // ---- the bar widget ------------------------------------------------------------------
  function mountNav(){
    NAV = el('span'); NAV.id = 'qcnav';
    var nav = document.getElementById('sitenav');
    if(nav) nav.appendChild(NAV); else { NAV.className = 'qc-float'; document.body.appendChild(NAV); }
    stopKeys(NAV);
    document.addEventListener('click', function(ev){ if(MENU && !MENU.contains(ev.target) && !(ev.target.id === 'qc-me' || (ev.target.closest && ev.target.closest('#qc-me')))) closeMenu(); });
    renderNav();
  }
  // A courtesy, not the guard: what is marked data-perm is shown to a reader granted that
  // permission (the web server refuses the page itself to anyone else), and the page is told.
  function showGranted(){
    var old = document.querySelectorAll('a[data-granted]'), i;
    for(i = 0; i < old.length; i++) old[i].parentNode.removeChild(old[i]);
    var bar = document.getElementById('sitenav'), menu = document.querySelector('#sitenav .sn-drop');
    var links = (ME && ME.links) || [];
    for(i = 0; bar && i < links.length; i++){
      // the accounts service names the page and its words; this file names neither
      var a = document.createElement('a'), here = location.pathname.indexOf(links[i].href) === 0;
      a.href = links[i].href; a.setAttribute('data-granted', '1'); a.textContent = links[i].title;
      if(links[i].part) a.setAttribute('data-part', links[i].part);
      if(here) a.setAttribute('aria-current', 'page');
      // a line of the menu the service names (the menu whose head is that place of the bar); else a place of
      // its own in the bar, before the place the service names; else a line of the Learn menu
      var head = links[i].menu ? bar.querySelector('.sn-menu > .sn-mbtn[data-part="' + links[i].menu + '"]') : null;
      var into = head ? head.parentNode.querySelector('.sn-drop') : null;
      var at = !into && links[i].bar ? bar.querySelector('a[data-part="' + links[i].bar + '"]') : null;
      if(at && at.parentNode === bar){ a.title = links[i].note || ''; bar.insertBefore(a, at); continue; }
      if(!into) into = menu;
      if(!into) continue;
      var s = document.createElement('small');
      a.setAttribute('role', 'menuitem'); s.textContent = links[i].note || ''; a.appendChild(s);
      into.appendChild(a);
      if(here && head) head.parentNode.setAttribute('data-current', '1');
    }
    try { window.dispatchEvent(new CustomEvent('qccd:me', { detail: ME })); } catch(e) {}
  }
  function renderNav(){
    showGranted();
    if(!NAV) return;
    var kept = MENU; closeMenu(); NAV.innerHTML = '';       // an open menu is put back: the bar is drawn again whenever notes arrive
    if(!ME){
      var s = el('button', 'qc-btn', 'Sign in'); s.id = 'qc-signin'; s.type = 'button';
      s.title = 'Sign in to read and leave comments'; s.addEventListener('click', function(){ openAuth('login'); });
      NAV.appendChild(s); fitNav(); return;
    }
    var add = el('button', 'qc-btn' + (PLACING ? ' qc-on' : ' qc-primary')); add.id = 'qc-add'; add.type = 'button';
    if(PLACING) add.textContent = 'Click a spot…';
    else { add.appendChild(document.createTextNode('+')); add.appendChild(el('span', 'qc-lbl', ' Comment')); }
    add.title = PLACING ? 'Press Escape to stop' : 'Pin a comment to any spot on this page';
    add.addEventListener('click', function(){ setPlacing(!PLACING); });
    NAV.appendChild(add);
    // in the bar, not in the menu: notes cover the page they are about, and the way to get
    // them off it should be one press away, on every page, whatever the window's width
    var hide = el('button', 'qc-btn'); hide.id = 'qc-hide'; hide.type = 'button';
    hide.innerHTML = HIDDEN ? EYE : EYE_OFF;
    hide.appendChild(el('span', 'qc-lbl', HIDDEN ? 'Show comments' : 'Hide comments'));
    hide.setAttribute('data-hidden', HIDDEN ? '1' : '0');
    hide.setAttribute('aria-label', HIDDEN ? 'Show comments' : 'Hide comments');
    hide.title = HIDDEN ? 'Comments are hidden on every page. Click to show them again.'
                        : 'Hide every comment, on this page and every other, until you click again';
    hide.addEventListener('click', function(){ setHidden(!HIDDEN); });
    NAV.appendChild(hide);
    var n = THREADS.length, ndone = THREADS.filter(function(t){ return !!t.resolved; }).length;
    if(n && !HIDDEN){
      var open = n - ndone;
      var c = el('span'); c.id = 'qc-count';
      c.setAttribute('data-long', ndone ? open + ' open · ' + ndone + ' addressed' : n + (n === 1 ? ' comment' : ' comments'));
      c.setAttribute('data-short', ndone ? open + ' open' : String(n));
      c.title = ndone ? open + ' open and ' + ndone + ' marked addressed, of the ' + n + ' notes on this page' : 'Comments pinned on this page';
      NAV.appendChild(c);
    }
    var me = el('button'); me.id = 'qc-me'; me.type = 'button'; me.title = ME.name + ' · ' + ME.email;
    me.appendChild(avatar(ME)); me.appendChild(el('b', null, ME.name));
    me.addEventListener('click', function(ev){ ev.stopPropagation(); MENU ? closeMenu() : openMenu(); });
    NAV.appendChild(me);
    if(kept){ MENU = kept; NAV.appendChild(kept); }
    fitNav();
  }
  function setHidden(on){
    HIDDEN = !!on; try { localStorage.setItem('qc-hidden', HIDDEN ? '1' : '0'); } catch(e){}
    if(HIDDEN) setPlacing(false);
    applyHidden(); renderNav(); schedule();
  }
  // Step the bar down until it fits the window: 0 everything, 1 no name, 2 icons only and a
  // short count, 3 the places in the bar closer together, 4 closer still with a narrower
  // search box, 5 no search box, 6 no count either.  Measured, not guessed from a width, because the bar's
  // contents differ from page to page.
  function fitNav(){
    var bar = document.getElementById('sitenav');
    if(!NAV || !bar || NAV.parentNode !== bar) return;
    var c = document.getElementById('qc-count');
    for(var k = 0; k <= 6; k++){
      NAV.setAttribute('data-fit', String(k < 3 ? k : k < 6 ? 3 : 4));
      bar.classList.toggle('qc-tight', k >= 3);
      bar.classList.toggle('qc-tight2', k >= 4);
      bar.classList.toggle('qc-tight3', k >= 5);
      if(c) c.textContent = c.getAttribute(k >= 2 ? 'data-short' : 'data-long');
      if(bar.scrollWidth <= bar.clientWidth + 1) break;
    }
  }
  function closeMenu(){ if(MENU && MENU.parentNode) MENU.parentNode.removeChild(MENU); MENU = null; }
  function openMenu(){
    closeMenu();
    MENU = el('div', 'qc-menu'); MENU.id = 'qc-menu';
    MENU.appendChild(el('div', 'qc-who', ME.name + '\n' + ME.email + (ME.admin ? ' · admin' : '')));
    function item(label, fn, id){ var b = el('button', null, label); b.type = 'button'; if(id) b.id = id; b.addEventListener('click', function(){ closeMenu(); fn(); }); MENU.appendChild(b); }
    item(HIDEDONE ? 'Show addressed notes' : 'Hide addressed notes', function(){
      HIDEDONE = !HIDEDONE; try { localStorage.setItem('qc-hidedone', HIDEDONE ? '1' : '0'); } catch(e){}
      renderAll();
    }, 'qc-toggle-done');
    item('Open every note on this page', function(){ FOLDED = {}; saveFold(); renderAll(); });
    item('Put every note back on its spot', function(){ MOVED = {}; saveMoved(); for(var k in NODES) NODES[k].off = NODES[k].pinOff = null; place(); }, 'qc-putback');
    if(ME.admin) item('All comments on the site', openAdmin, 'qc-admin');
    if(ME.admin) item('Readers and invitations', openPeople, 'qc-people-btn');
    item('Credit: who has commented', function(){ location.href = '/credit/'; }, 'qc-credit');
    item('Change password', openPassword, 'qc-passwd');
    item('Sign out', signOut, 'qc-signout');
    NAV.appendChild(MENU);
  }
  function signOut(){
    api('POST', '/logout').catch(function(){}).then(function(){ ME = null; THREADS = []; setPlacing(false); clearLayer(); renderNav(); });
  }

  // ---- the sign-in / create-account dialog ---------------------------------------------
  var MODAL = null;
  function closeModal(){ if(MODAL && MODAL.parentNode) MODAL.parentNode.removeChild(MODAL); MODAL = null; }
  function modal(){
    closeModal();
    MODAL = el('div', 'qc-modal');
    var dlg = el('div', 'qc-dlg'); MODAL.appendChild(dlg);
    MODAL.addEventListener('click', function(ev){ if(ev.target === MODAL) closeModal(); });
    MODAL.addEventListener('keydown', function(ev){ if(ev.key === 'Escape'){ ev.stopPropagation(); closeModal(); } });
    stopKeys(MODAL);
    document.body.appendChild(MODAL);
    return dlg;
  }
  function field(dlg, id, label, type, placeholder, autocomplete){
    var l = el('label', null, label); l.htmlFor = id; dlg.appendChild(l);
    var i = el('input'); i.id = id; i.type = type; i.placeholder = placeholder || ''; if(autocomplete) i.autocomplete = autocomplete; i.required = true;
    dlg.appendChild(i); return i;
  }
  // `inv` is {token, email, name}: an invitation the admin made, read back from the link.
  // There is no other way into the register form -- nobody signs themselves up.
  function openAuth(mode, after, inv){
    var reg = mode === 'register';
    if(reg && !inv) return;
    var dlg = modal(); dlg.id = 'qc-auth'; dlg.setAttribute('data-mode', mode);
    dlg.appendChild(el('h2', null, reg ? 'Accept your invitation' : 'Sign in'));
    dlg.appendChild(el('p', 'qc-sub', reg ? 'This link was sent to ' + inv.email + '. Choose a password and the account is yours; your name and avatar appear on the comments you pin.'
                                          : 'Comments on the site are visible to signed-in readers.'));
    var form = el('form'); dlg.appendChild(form);
    var name = reg ? field(form, 'qc-name', 'Your name', 'text', 'as it should appear on your comments', 'name') : null;
    if(reg && inv.name) name.value = inv.name;
    var email = field(form, 'qc-email', 'Email', reg ? 'text' : 'email', 'you@example.org', 'email');
    if(reg){ email.value = inv.email; email.readOnly = true; email.title = 'The invitation is for this address'; }
    var pass = field(form, 'qc-pass', 'Password', 'password', reg ? 'at least 8 characters' : '', reg ? 'new-password' : 'current-password');
    if(reg) pass.minLength = 8;
    var err = el('p', 'qc-err'); err.id = 'qc-auth-err'; form.appendChild(err);
    var row = el('div', 'qc-row'); form.appendChild(row);
    if(reg){
      var back = el('button', 'qc-link', 'I already have an account'); back.type = 'button'; back.id = 'qc-switch';
      back.addEventListener('click', function(){ openAuth('login', after); });
      row.appendChild(back);
    } else {
      row.appendChild(el('span', 'qc-note', 'The site is by invitation.'));
    }
    row.appendChild(el('span', 'qc-sp'));
    var ok = el('button', 'qc-btn qc-primary', reg ? 'Create account' : 'Sign in'); ok.type = 'submit'; ok.id = 'qc-submit'; row.appendChild(ok);
    form.addEventListener('submit', function(ev){
      ev.preventDefault(); err.textContent = ''; ok.disabled = true;
      var body = reg ? { token: inv.token, name: name.value.trim(), password: pass.value }
                     : { email: email.value.trim(), password: pass.value };
      api('POST', reg ? '/register' : '/login', body).then(function(d){
        ME = d.user; closeModal(); renderNav(); load(); if(after) after();
      }).catch(function(e){ ok.disabled = false; err.textContent = e.message; });
    });
    (reg ? (inv.name ? pass : name) : email).focus();
  }
  function say(title, text){
    var dlg = modal(); dlg.id = 'qc-say';
    dlg.appendChild(el('h2', null, title));
    dlg.appendChild(el('p', 'qc-sub', text));
    var row = el('div', 'qc-row'); dlg.appendChild(row); row.appendChild(el('span', 'qc-sp'));
    var ok = el('button', 'qc-btn qc-primary', 'OK'); ok.type = 'button'; ok.id = 'qc-say-ok';
    ok.addEventListener('click', closeModal); row.appendChild(ok); ok.focus();
  }

  // ---- arriving on an invitation link --------------------------------------------------
  // The link is <site>/?invite=<token>.  The token is read once and then taken out of the
  // address bar and the history, so a shared screenshot or a back button does not carry it.
  function inviteToken(){
    var m = /[?&]invite=([A-Za-z0-9_\-]+)/.exec(location.search || '');
    return m ? m[1] : null;
  }
  function dropInviteFromUrl(){
    try {
      var q = (location.search || '').replace(/([?&])invite=[^&]*&?/, '$1').replace(/[?&]$/, '');
      history.replaceState(null, '', location.pathname + (q === '?' ? '' : q) + (location.hash || ''));
    } catch(e){}
  }
  function openInvite(token){
    api('GET', '/invite?token=' + encodeURIComponent(token)).then(function(d){
      if(ME) return say('You are already signed in', 'This invitation is for ' + d.invite.email + ', and you are signed in as ' + ME.email + '. Sign out first to use it.');
      openAuth('register', null, { token: token, email: d.invite.email, name: d.invite.name });
    }).catch(function(e){ say('This invitation', e.message); });
  }
  function openPassword(){
    var dlg = modal(); dlg.id = 'qc-pw';
    dlg.appendChild(el('h2', null, 'Change password'));
    var form = el('form'); dlg.appendChild(form);
    var old = field(form, 'qc-old', 'Current password', 'password', '', 'current-password');
    var nw = field(form, 'qc-new', 'New password', 'password', 'at least 8 characters', 'new-password'); nw.minLength = 8;
    var err = el('p', 'qc-err'); form.appendChild(err);
    var row = el('div', 'qc-row'); form.appendChild(row);
    var cancel = el('button', 'qc-link', 'Cancel'); cancel.type = 'button'; cancel.addEventListener('click', closeModal);
    row.appendChild(cancel); row.appendChild(el('span', 'qc-sp'));
    var ok = el('button', 'qc-btn qc-primary', 'Change'); ok.type = 'submit'; row.appendChild(ok);
    form.addEventListener('submit', function(ev){
      ev.preventDefault(); err.textContent = ''; ok.disabled = true;
      api('POST', '/password', { old: old.value, new: nw.value }).then(function(){ closeModal(); })
        .catch(function(e){ ok.disabled = false; err.textContent = e.message; });
    });
    old.focus();
  }
  // ---- the admin's panel: who is in, and who has been asked in -------------------------
  function openPeople(){
    var dlg = modal(); dlg.id = 'qc-people'; dlg.className += ' qc-wide';
    dlg.appendChild(el('h2', null, 'Readers and invitations'));
    var sub = el('p', 'qc-sub', 'Loading\u2026'); dlg.appendChild(sub);

    var form = el('form'); dlg.appendChild(form);
    var line = el('div', 'qc-inline'); form.appendChild(line);
    function cell(id, label, type, ph){ var d = el('div'); line.appendChild(d); return field(d, id, label, type, ph); }
    var email = cell('qc-inv-email', 'Invite an email address', 'email', 'them@university.edu');
    var name = cell('qc-inv-name', 'Their name (optional)', 'text', 'Ada Lovelace'); name.required = false;
    var go = el('div', 'qc-go'); line.appendChild(go);
    go.appendChild(el('label', null, '\u00a0'));
    var send = el('button', 'qc-btn qc-primary', 'Invite'); send.type = 'submit'; send.id = 'qc-invite'; go.appendChild(send);
    var note = field(form, 'qc-inv-note', 'A line of your own in the message (optional)', 'text', 'why you are asking them'); note.required = false;
    var err = el('p', 'qc-err'); err.id = 'qc-invite-err'; form.appendChild(err);
    var okmsg = el('p', 'qc-ok'); okmsg.id = 'qc-invite-ok'; form.appendChild(okmsg);
    var linkbox = el('div'); form.appendChild(linkbox);

    dlg.appendChild(el('p', 'qc-h3', 'Invitations'));
    var ilist = el('ul', 'qc-list'); ilist.id = 'qc-invites'; dlg.appendChild(ilist);
    dlg.appendChild(el('p', 'qc-h3', 'Accounts'));
    var ulist = el('ul', 'qc-list'); ulist.id = 'qc-users'; dlg.appendChild(ulist);
    var row = el('div', 'qc-row'); dlg.appendChild(row); row.appendChild(el('span', 'qc-sp'));
    var close = el('button', 'qc-btn', 'Close'); close.type = 'button'; close.addEventListener('click', closeModal); row.appendChild(close);

    function showLink(link){
      linkbox.innerHTML = '';
      linkbox.appendChild(el('div', 'qc-linkbox', link));
      var r = el('div', 'qc-row'); linkbox.appendChild(r);
      var copy = el('button', 'qc-btn', 'Copy the link'); copy.type = 'button'; copy.id = 'qc-copy-link';
      copy.addEventListener('click', function(){
        try { navigator.clipboard.writeText(link).then(function(){ copy.textContent = 'Copied'; }); } catch(e){ copy.textContent = 'Select it and copy'; }
      });
      r.appendChild(copy); r.appendChild(el('span', 'qc-sp'));
    }
    function two(t, head, tail){ t.appendChild(el('div', null, head)); t.appendChild(el('small', null, tail)); }
    function refresh(){
      return api('GET', '/admin/people').then(function(d){
        var waiting = (d.invites || []).filter(function(i){ return !i.accepted && !i.expired; }).length;
        sub.textContent = d.users.length + (d.users.length === 1 ? ' account' : ' accounts') + ', ' +
          waiting + ' invitation' + (waiting === 1 ? '' : 's') + ' waiting. ' +
          (d.mail ? 'Invitations are mailed from the server.' : 'No mail relay is configured on the server, so send the link yourself.');
        ilist.innerHTML = '';
        if(!d.invites.length) ilist.appendChild(el('li', null, 'Nobody has been invited yet.'));
        d.invites.forEach(function(iv){
          var li = el('li'); li.setAttribute('data-email', iv.email);
          var t = el('div', 'qc-t'); li.appendChild(t);
          two(t, iv.email, (iv.name ? iv.name + ' \u00b7 ' : '') +
              (iv.accepted ? 'joined ' + when(iv.accepted)
                           : iv.expired ? 'expired ' + when(iv.expires)
                           : (iv.sent ? 'mailed ' + when(iv.sent) : 'not mailed') + ' \u00b7 good until ' + when(iv.expires)));
          li.appendChild(el('span', 'qc-tag' + (iv.accepted ? '' : iv.expired ? ' qc-bad' : ' qc-warn'),
                            iv.accepted ? 'joined' : iv.expired ? 'expired' : 'waiting'));
          if(!iv.accepted){
            var again = el('button', 'qc-btn', 'Invite again'); again.type = 'button';
            again.addEventListener('click', function(){ email.value = iv.email; name.value = iv.name || ''; invite(); });
            li.appendChild(again);
            var drop = el('button', 'qc-btn', 'Withdraw'); drop.type = 'button';
            drop.addEventListener('click', function(){
              if(!confirm('Withdraw the invitation to ' + iv.email + '? Their link stops working.')) return;
              api('DELETE', '/admin/invites/' + iv.id).then(refresh).catch(function(e){ alert(e.message); });
            });
            li.appendChild(drop);
          }
          ilist.appendChild(li);
        });
        ulist.innerHTML = '';
        d.users.forEach(function(u){
          var li = el('li'); li.setAttribute('data-email', u.email);
          li.appendChild(avatar(u));
          var t = el('div', 'qc-t'); li.appendChild(t);
          two(t, u.name, u.email + ' \u00b7 joined ' + when(u.created));
          if(u.admin) li.appendChild(el('span', 'qc-tag', 'admin'));
          else if(!u.access) li.appendChild(el('span', 'qc-tag qc-bad', 'closed'));
          if(!u.admin){
            var b = el('button', 'qc-btn', u.access ? 'Close account' : 'Let back in'); b.type = 'button';
            b.addEventListener('click', function(){
              if(u.access && !confirm('Close the account of ' + u.name + '? They are signed out at once, and cannot sign in again until you let them back.')) return;
              api('POST', '/admin/users/' + u.id + '/access', { allow: !u.access }).then(refresh).catch(function(e){ alert(e.message); });
            });
            li.appendChild(b);
          }
          ulist.appendChild(li);
        });
      }).catch(function(e){ sub.textContent = e.message; });
    }
    function invite(){
      err.textContent = ''; okmsg.textContent = ''; linkbox.innerHTML = ''; send.disabled = true;
      api('POST', '/admin/invites', { email: email.value.trim(), name: name.value.trim(), note: note.value.trim(), send: true })
        .then(function(d){
          send.disabled = false; email.value = ''; name.value = ''; note.value = '';
          okmsg.textContent = d.sent
            ? 'The invitation was mailed to ' + d.invite.email + '. It is good for 14 days.'
            : 'The invitation for ' + d.invite.email + ' was made but not mailed (' + (d.mail_error || 'no mail relay') + '). Send this link yourself:';
          showLink(d.link);
          refresh();
        })
        .catch(function(e){ send.disabled = false; err.textContent = e.message; });
    }
    form.addEventListener('submit', function(ev){ ev.preventDefault(); invite(); });
    refresh();
    email.focus();
  }

  function openAdmin(){
    var dlg = modal(); dlg.id = 'qc-all'; dlg.className += ' qc-wide';
    dlg.appendChild(el('h2', null, 'All comments'));
    var sub = el('p', 'qc-sub', 'Loading…'); dlg.appendChild(sub);
    var list = el('ul', 'qc-list'); dlg.appendChild(list);
    var row = el('div', 'qc-row'); dlg.appendChild(row); row.appendChild(el('span', 'qc-sp'));
    var close = el('button', 'qc-btn', 'Close'); close.type = 'button'; close.addEventListener('click', closeModal); row.appendChild(close);
    api('GET', '/admin/threads').then(function(d){
      var ths = d.threads || [];
      sub.textContent = ths.length ? (ths.length + ' thread' + (ths.length === 1 ? '' : 's') + ' on the site, newest first. Open one to see it in place; delete removes the whole thread.') : 'No comments anywhere yet.';
      ths.forEach(function(th){
        var li = el('li'); li.setAttribute('data-id', th.id);
        li.appendChild(avatar(th.user));
        var t = el('div', 'qc-t');
        var a = el('a', null, ((th.anchor && th.anchor.title) || th.page) + ' '); a.href = th.page + '?c=' + th.id; a.title = th.page;
        t.appendChild(a);
        t.appendChild(el('small', null, th.user.name + ' · ' + when(th.created) + ' · ' + th.comments.length + (th.comments.length === 1 ? ' message' : ' messages')));
        t.appendChild(el('p', null, (th.comments[0] ? th.comments[0].text : '').slice(0, 240)));
        li.appendChild(t);
        var del = el('button', 'qc-btn', 'Delete'); del.type = 'button';
        del.addEventListener('click', function(){
          if(!confirm('Delete this thread and its ' + th.comments.length + ' message(s)?')) return;
          api('DELETE', '/threads/' + th.id).then(function(){ li.parentNode.removeChild(li); if(th.page === PAGE) load(); }).catch(function(e){ alert(e.message); });
        });
        li.appendChild(del);
        list.appendChild(li);
      });
    }).catch(function(e){ sub.textContent = e.message; });
  }

  // ---- the layer: pins and chat boxes in the document ----------------------------------
  function mountLayer(){
    LAYER = document.createElement('qccd-comments'); LAYER.id = 'qc-layer';
    stopKeys(LAYER);
    document.body.appendChild(LAYER);
    applyHidden();
  }
  function applyHidden(){ if(LAYER) LAYER.hidden = !!HIDDEN; }
  function clearLayer(){ LAYER.innerHTML = ''; NODES = {}; DRAFT = null; renderNav(); }

  // Where a thread sits: the element the reader clicked (by id, else by its tag path from
  // the nearest id), and how far into it.  The text and the layer offsets are fallbacks
  // for a page that has changed underneath.
  function describe(target, cx, cy){
    var e = target;
    while(e && e !== document.body){ var r = e.getBoundingClientRect(); if(r.width > 0 && r.height > 0) break; e = e.parentElement; }
    if(!e || e === document.documentElement) e = document.body;
    var path = [], n = e;
    while(n && n !== document.body && n !== document.documentElement){
      if(n.id && !/^\d/.test(n.id) && document.getElementById(n.id) === n){ path.unshift('#' + cssEscape(n.id)); n = null; break; }
      var k = 1, s = n.previousElementSibling;
      while(s){ if(s.tagName === n.tagName) k++; s = s.previousElementSibling; }
      path.unshift(n.tagName.toLowerCase() + ':nth-of-type(' + k + ')');
      n = n.parentElement;
    }
    if(n === document.body) path.unshift('body');
    var R = e.getBoundingClientRect(), L = LAYER.getBoundingClientRect();
    return { sel: path.join(' > '), tag: e.tagName.toLowerCase(), text: (e.textContent || '').trim().slice(0, 80),
             ox: +((cx - R.left) / R.width).toFixed(4), oy: +((cy - R.top) / R.height).toFixed(4),
             dx: Math.round(cx - L.left), dy: Math.round(cy - L.top), hash: location.hash || '', title: document.title };
  }
  function resolve(a){
    var e = null;
    if(a && a.sel){ try { e = document.querySelector(a.sel); } catch(err){ e = null; } }
    if(e && a.tag && e.tagName.toLowerCase() !== a.tag) e = null;
    if(e && LAYER.contains(e)) e = null;
    if(!e && a && a.text && a.tag){
      var c = document.getElementsByTagName(a.tag);
      for(var i = 0; i < c.length; i++){ if(!LAYER.contains(c[i]) && (c[i].textContent || '').trim().slice(0, 80) === a.text){ e = c[i]; break; } }
    }
    return e;
  }
  // a point inside a panel that scrolled it out of view is not drawn over the panel's edge
  function clipped(e, vx, vy){
    var p = e.parentElement;
    while(p && p !== document.body){
      var cs = getComputedStyle(p), o = cs.overflow + cs.overflowX + cs.overflowY;
      if(/auto|scroll|hidden/.test(o)){ var r = p.getBoundingClientRect(); if(vx < r.left - 1 || vx > r.right + 1 || vy < r.top - 1 || vy > r.bottom + 1) return true; }
      p = p.parentElement;
    }
    return false;
  }
  function pointOf(node){
    var a = node.anchor || {}, L = LAYER.getBoundingClientRect();
    if(!node.el || !node.el.isConnected) node.el = resolve(a);
    if(node.el){
      var r = node.el.getBoundingClientRect();
      if(r.width > 0 || r.height > 0){
        var vx = r.left + (a.ox || 0) * r.width, vy = r.top + (a.oy || 0) * r.height;
        return { x: vx - L.left, y: vy - L.top, ok: true, hide: clipped(node.el, vx, vy) };
      }
      return { x: 0, y: 0, ok: false, hide: true };
    }
    return { x: a.dx || 0, y: a.dy || 0, ok: false, hide: false, approx: true };
  }
  function layout(node){
    var p = pointOf(node), L = LAYER.getBoundingClientRect();
    node.pin.style.display = node.box.style.display = p.hide ? 'none' : '';
    if(p.hide) return;
    // The highest a pin or a box may sit: under the site bar at the top of the DOCUMENT.
    // This was the top of the window, which put a note the reader had scrolled past back
    // on the screen with its header (and every control in it) underneath the bar.
    var doc0 = -L.top - window.scrollY, top = doc0 + BAR + 8;
    node.pin.classList.toggle('qc-approx', !!p.approx);
    // the whole note, pin and all, carried off its spot by dragging the pin -- the offset
    // is from the anchor, so it still follows that paragraph through a scroll or a reflow
    if(node.pinOff){
      var vwp = document.documentElement.clientWidth;
      p.x = Math.min(Math.max(p.x + node.pinOff[0], 8 - L.left), Math.max(8 - L.left, vwp - 38 - L.left));
      p.y = Math.max(p.y + node.pinOff[1], top + 30);
    }
    node.pin.style.left = p.x + 'px'; node.pin.style.top = p.y + 'px';
    if(node.box.classList.contains('qc-fold')) return;
    var vw = document.documentElement.clientWidth, bw = node.box.offsetWidth || 290, bh = node.box.offsetHeight || 120;
    var vx = p.x + L.left;
    var bx = (vx + 36 + bw + 8 <= vw) ? p.x + 36 : Math.max(8 - L.left, p.x - 8 - bw);
    var by = p.y - 30;
    // where the reader dragged the box to, relative to its pin
    if(node.off){ bx += node.off[0]; by += node.off[1]; }
    var docH = Math.max(document.documentElement.scrollHeight, document.documentElement.clientHeight);
    bx = Math.min(Math.max(bx, 8 - L.left), Math.max(8 - L.left, vw - bw - 8 - L.left));
    by = Math.max(by, top);
    // and the lowest: the end of the document.  (This counted the scroll twice, so on a
    // scrolled page a note near the end jumped far below it and back on alternate passes.)
    if(by + bh + 8 > doc0 + docH) by = Math.max(top, doc0 + docH - bh - 8);
    node.box.style.left = bx + 'px'; node.box.style.top = by + 'px';
  }
  // Two handles, two offsets, both from the anchor rather than absolute, so a note that
  // has been pulled about goes on belonging to its paragraph through a scroll or a reflow.
  // Dragging the header (`off`) moves the box and leaves the pin on the words it marks;
  // dragging the pin (`pinOff`) carries the whole note, which is the only thing there is
  // to take hold of once the note is folded down to it.  Double-clicking the header, or
  // the menu item, puts both back.
  function draggable(node, handle, key){
    if(key === 'off') handle.title = 'Drag to move this note; double-click to put it back';
    handle.addEventListener('pointerdown', function(ev){
      if(ev.button !== 0 || (ev.target.closest && ev.target.closest('button'))) return;
      ev.preventDefault(); ev.stopPropagation();
      var sx = ev.clientX, sy = ev.clientY, base = (node[key] || [0, 0]).slice(), moved = false;
      handle.classList.add('qc-dragging');
      try { handle.setPointerCapture(ev.pointerId); } catch(e){}
      function move(e2){
        node[key] = [base[0] + (e2.clientX - sx), base[1] + (e2.clientY - sy)];
        moved = moved || Math.abs(e2.clientX - sx) > 2 || Math.abs(e2.clientY - sy) > 2;
        layout(node);
      }
      function up(){
        handle.classList.remove('qc-dragging');
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', up);
        handle.removeEventListener('pointercancel', up);
        if(!moved) return;
        // the click that follows this pointerup would fold the note; it was a drag
        node.dragged = true;
        setTimeout(function(){ node.dragged = false; }, 0);
        remember(node);
      }
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', up);
      handle.addEventListener('pointercancel', up);
    });
    if(key !== 'off') return;
    handle.addEventListener('dblclick', function(ev){
      if(ev.target.closest && ev.target.closest('button')) return;
      putBack(node); layout(node);
    });
  }
  function putBack(node){ node.off = node.pinOff = null; remember(node); }
  function restore(node, id){
    var m = MOVED[id] || [];                         // [box dx, box dy, pin dx, pin dy]
    node.off = (m[0] || m[1]) ? [m[0] || 0, m[1] || 0] : null;
    node.pinOff = (m[2] || m[3]) ? [m[2], m[3]] : null;
  }
  function remember(node){
    if(node.id == null) return;                      // a draft is moved, but not remembered
    var b = node.off || [0, 0], q = node.pinOff || [0, 0];
    if(b[0] || b[1] || q[0] || q[1]) MOVED[node.id] = [b[0], b[1], q[0], q[1]];
    else delete MOVED[node.id];
    saveMoved();
  }
  var raf = false;
  function place(){ raf = false; if(!LAYER) return; for(var id in NODES) layout(NODES[id]); if(DRAFT) layout(DRAFT); }
  function schedule(){ if(raf) return; raf = true; (window.requestAnimationFrame || setTimeout)(place, 16); }

  function msgRow(th, c){
    var row = el('div', 'qc-msg'); row.setAttribute('data-cid', c.id);
    row.appendChild(avatar(c.user, true));
    var b = el('div', 'qc-bub'); b.style.setProperty('--qc', colour(c.user));
    var n = el('div', 'qc-n'); n.appendChild(el('b', null, c.user.name)); n.appendChild(el('span', null, when(c.created))); b.appendChild(n);
    b.appendChild(el('p', null, c.text));
    if(canDelete(c.user)){
      var d = el('button', 'qc-del', 'delete'); d.type = 'button'; d.title = 'Delete this message';
      d.addEventListener('click', function(){
        api('DELETE', '/comments/' + c.id).then(function(r){ if(r.gone) removeThread(th.id); else { th.comments = th.comments.filter(function(x){ return x.id !== c.id; }); renderThread(th); } })
          .catch(function(e){ alert(e.message); });
      });
      b.appendChild(d);
    }
    row.appendChild(b);
    return row;
  }
  function detachThread(id){
    // the pin and the box leave the page; the thread stays in THREADS, so a view filter
    // can put it back without reloading
    var n = NODES[id]; if(n){ if(n.pin.parentNode) LAYER.removeChild(n.pin); if(n.box.parentNode) LAYER.removeChild(n.box); delete NODES[id]; }
  }
  function removeThread(id){
    THREADS = THREADS.filter(function(t){ return t.id !== id; });
    detachThread(id);
    renderNav();
  }
  function renderThread(th){
    var node = NODES[th.id];
    if(!node){
      node = NODES[th.id] = { id: th.id, anchor: th.anchor, el: null, pin: el('div', 'qc-pin'),
                              box: el('div', 'qc-box') };
      restore(node, th.id);
      node.pin.setAttribute('data-id', th.id); node.box.setAttribute('data-id', th.id);
      node.pin.addEventListener('click', function(){ if(node.dragged) return; toggleFold(th.id); });
      draggable(node, node.pin, 'pinOff');
      LAYER.appendChild(node.pin); LAYER.appendChild(node.box);
    }
    var c = colour(th.user);
    node.pin.style.setProperty('--qc', c); node.pin.textContent = initials(th.user.name);
    node.pin.title = th.user.name + ' · ' + when(th.created)
                   + (th.resolved ? ' · addressed'
                        + (th.resolved.by ? ' by ' + th.resolved.by.name : '') : '')
                   + (FOLDED[th.id] ? ' · click to open it' : ' · click to fold it')
                   + ' · drag to move it';
    node.box.style.setProperty('--qc', c);
    node.box.classList.toggle('qc-fold', !!FOLDED[th.id]);
    node.pin.classList.toggle('qc-done', !!th.resolved);
    node.box.classList.toggle('qc-done', !!th.resolved);
    node.box.innerHTML = '';
    var head = el('div', 'qc-head'); head.appendChild(avatar(th.user));
    head.appendChild(el('b', null, th.user.name)); head.appendChild(el('small', null, when(th.created)));
    var done = !!th.resolved;
    var mark = el('button', 'qc-x qc-resolve' + (done ? ' qc-on' : ''), '✓'); mark.type = 'button';
    mark.id = 'qc-resolve-' + th.id;
    mark.title = done ? 'Addressed — click to reopen it' : 'Mark this as addressed';
    mark.addEventListener('click', function(){
      mark.disabled = true;
      api('POST', '/threads/' + th.id + '/resolve', { resolved: !done }).then(function(d){
        var i = THREADS.map(function(t){ return t.id; }).indexOf(th.id);
        if(i >= 0) THREADS[i] = d.thread;
        // a note just marked addressed folds itself out of the way; reopening shows it again
        if(d.thread.resolved) FOLDED[th.id] = 1; else delete FOLDED[th.id];
        saveFold();
        renderAll();
      }).catch(function(e){ mark.disabled = false; alert(e.message); });
    });
    head.appendChild(mark);
    var fold = el('button', 'qc-x', '–'); fold.type = 'button'; fold.id = 'qc-fold-' + th.id;
    fold.title = 'Minimise this note to its pin (click the pin to open it again)';
    fold.addEventListener('click', function(){ toggleFold(th.id); }); head.appendChild(fold);
    if(canDelete(th.user)){
      var del = el('button', 'qc-x qc-delthread', '×'); del.type = 'button'; del.title = ME.admin && th.user.id !== ME.id ? 'Delete this thread (admin)' : 'Delete this thread';
      del.addEventListener('click', function(){
        if(!confirm('Delete this thread' + (th.comments.length > 1 ? ' and its ' + th.comments.length + ' messages' : '') + '?')) return;
        api('DELETE', '/threads/' + th.id).then(function(){ removeThread(th.id); }).catch(function(e){ alert(e.message); });
      });
      head.appendChild(del);
    }
    draggable(node, head, 'off');
    node.box.appendChild(head);
    if(th.resolved){
      node.box.appendChild(el('div', 'qc-done-note', '✓ Addressed'
        + (th.resolved.by ? ' by ' + th.resolved.by.name : '') + ' · ' + when(th.resolved.at)));
    }
    var msgs = el('div', 'qc-msgs'); th.comments.forEach(function(cm){ msgs.appendChild(msgRow(th, cm)); }); node.box.appendChild(msgs);
    var reply = el('div', 'qc-reply');
    var ta = el('textarea', 'qc-ta'); ta.placeholder = 'Reply…'; ta.rows = 1; reply.appendChild(ta);
    var send = el('button', 'qc-btn qc-primary qc-send', 'Reply'); send.type = 'button'; reply.appendChild(send);
    function post(){
      var text = ta.value.trim(); if(!text) return; send.disabled = true;
      api('POST', '/threads/' + th.id + '/comments', { text: text }).then(function(d){ th.comments.push(d.comment); renderThread(th); schedule(); })
        .catch(function(e){ send.disabled = false; alert(e.message); });
    }
    send.addEventListener('click', post);
    ta.addEventListener('keydown', function(ev){ if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); post(); } });
    ta.addEventListener('input', function(){ ta.style.height = 'auto'; ta.style.height = Math.min(140, ta.scrollHeight) + 'px'; schedule(); });
    node.box.appendChild(reply);
    layout(node);
  }
  function toggleFold(id){ if(FOLDED[id]) delete FOLDED[id]; else FOLDED[id] = 1; saveFold(); var th = THREADS.filter(function(t){ return t.id === id; })[0]; if(th) renderThread(th); }
  function renderAll(){
    for(var id in NODES){ if(!THREADS.some(function(t){ return String(t.id) === String(id); })) removeThread(+id); }
    THREADS.forEach(function(th){
      if(HIDEDONE && th.resolved){ detachThread(th.id); return; }
      renderThread(th);
    });
    renderNav(); schedule();
  }

  // ---- placing a new one ---------------------------------------------------------------
  function setPlacing(on){
    PLACING = !!on;
    document.body.classList.toggle('qc-placing', PLACING);
    if(PLACING && !HINT){ HINT = el('div', 'qc-hint', 'Click where the comment should go · Esc cancels'); HINT.id = 'qc-hintbar'; document.body.appendChild(HINT); }
    if(!PLACING && HINT){ document.body.removeChild(HINT); HINT = null; }
    renderNav();
  }
  function ours(t){ return !!(t && t.closest && (t.closest('#qcnav') || t.closest('#qc-layer') || t.closest('.qc-modal') || t.closest('.qc-menu'))); }
  function swallow(ev){ if(!PLACING || ours(ev.target)) return; ev.stopPropagation(); if(ev.type !== 'pointerdown' && ev.type !== 'mousedown') ev.preventDefault(); }
  ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'dblclick'].forEach(function(k){ document.addEventListener(k, swallow, true); });
  document.addEventListener('click', function(ev){
    if(!PLACING || ours(ev.target)) return;
    ev.preventDefault(); ev.stopPropagation();
    var a = describe(ev.target, ev.clientX, ev.clientY);
    setPlacing(false);
    openDraft(a);
  }, true);
  document.addEventListener('keydown', function(ev){
    if(ev.key === 'Escape'){ if(PLACING) setPlacing(false); if(DRAFT) closeDraft(); }
  }, true);
  function closeDraft(){ if(!DRAFT) return; if(DRAFT.pin.parentNode) LAYER.removeChild(DRAFT.pin); if(DRAFT.box.parentNode) LAYER.removeChild(DRAFT.box); DRAFT = null; }
  function openDraft(anchor){
    closeDraft();
    var c = colour(ME);
    DRAFT = { anchor: anchor, el: null, pin: el('div', 'qc-pin'), box: el('div', 'qc-box qc-draft') };
    DRAFT.pin.style.setProperty('--qc', c); DRAFT.pin.textContent = initials(ME.name);
    DRAFT.box.style.setProperty('--qc', c); DRAFT.box.id = 'qc-draft';
    var head = el('div', 'qc-head'); head.appendChild(avatar(ME)); head.appendChild(el('b', null, ME.name)); head.appendChild(el('small', null, 'new comment'));
    draggable(DRAFT, head, 'off');
    draggable(DRAFT, DRAFT.pin, 'pinOff');
    var x = el('button', 'qc-x', '×'); x.type = 'button'; x.title = 'Cancel'; x.addEventListener('click', closeDraft); head.appendChild(x);
    DRAFT.box.appendChild(head);
    var reply = el('div', 'qc-reply');
    var ta = el('textarea', 'qc-ta'); ta.id = 'qc-draft-text'; ta.placeholder = 'What is wrong here, or what should change?'; ta.rows = 3; reply.appendChild(ta);
    var send = el('button', 'qc-btn qc-primary', 'Post'); send.type = 'button'; send.id = 'qc-post'; reply.appendChild(send);
    function post(){
      var text = ta.value.trim(); if(!text) return; send.disabled = true;
      api('POST', '/threads', { page: PAGE, anchor: anchor, text: text }).then(function(d){
        closeDraft(); THREADS.push(d.thread); renderThread(d.thread); renderNav(); schedule();
      }).catch(function(e){ send.disabled = false; alert(e.message); });
    }
    send.addEventListener('click', post);
    ta.addEventListener('keydown', function(ev){ if(ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)){ ev.preventDefault(); post(); } });
    DRAFT.box.appendChild(reply);
    LAYER.appendChild(DRAFT.pin); LAYER.appendChild(DRAFT.box);
    if(HIDDEN) setHidden(false);
    layout(DRAFT);
    ta.focus();
  }

  // ---- loading -------------------------------------------------------------------------
  function load(){
    if(!ME) return;
    return api('GET', '/threads?page=' + encodeURIComponent(PAGE)).then(function(d){
      THREADS = d.threads || []; renderAll();
      var m = /[?&]c=(\d+)/.exec(location.search);
      if(m){ var id = +m[1]; if(FOLDED[id]){ delete FOLDED[id]; saveFold(); } var th = THREADS.filter(function(t){ return t.id === id; })[0];
             if(th){ renderThread(th); try { NODES[id].box.scrollIntoView({ block: 'center' }); } catch(e){} } }
    }).catch(function(e){ if(e.status === 401){ ME = null; renderNav(); } });
  }
  function start(){
    mountNav(); mountLayer();
    window.addEventListener('resize', schedule);
    window.addEventListener('resize', fitNav);
    window.addEventListener('load', fitNav);
    if(document.fonts && document.fonts.ready) document.fonts.ready.then(fitNav);
    // other layers put their own controls in the bar after this one (the Agent button)
    var bar = document.getElementById('sitenav');
    if(bar && window.MutationObserver){ try { new MutationObserver(fitNav).observe(bar, { childList: true }); } catch(e){} }
    document.addEventListener('scroll', schedule, true);
    window.addEventListener('load', schedule);
    document.addEventListener('load', schedule, true);
    ['pointerup', 'keyup', 'transitionend', 'animationend'].forEach(function(k){ document.addEventListener(k, schedule, true); });
    document.addEventListener('wheel', schedule, { capture: true, passive: true });
    window.addEventListener('hashchange', schedule);
    if(window.ResizeObserver){ try { new ResizeObserver(schedule).observe(document.body); } catch(e){} }
    if(document.fonts && document.fonts.ready) document.fonts.ready.then(schedule);
    setInterval(schedule, 1000);
    var invited = inviteToken();
    if(invited) dropInviteFromUrl();
    api('GET', '/me').then(function(d){ ME = d && d.user; renderNav(); load(); if(invited) openInvite(invited); })
      .catch(function(){ /* no accounts service behind this copy of the page: nothing to show */ if(NAV && NAV.parentNode) NAV.parentNode.removeChild(NAV); NAV = null;
                         var b = document.getElementById('sitenav'); if(b) { b.classList.remove('qc-tight'); b.classList.remove('qc-tight2'); b.classList.remove('qc-tight3'); } });
  }
  window.QCCOMMENTS = {
    state: function(){ return { me: ME, placing: PLACING, hidden: HIDDEN, page: PAGE,
                                threads: THREADS.map(function(t){ var n = NODES[t.id]; return { id: t.id, n: t.comments.length, anchor: t.anchor, point: n ? pointOf(n) : null,
                                                         folded: !!FOLDED[t.id], moved: (n && n.off) || null, movedPin: (n && n.pinOff) || null,
                                                         resolved: t.resolved || null,
                                                         shown: !!(n && n.box.offsetParent) }; }) }; },
    reload: load, place: place, invite: openInvite, people: openPeople
  };
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
