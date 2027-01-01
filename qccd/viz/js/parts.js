// js/parts.js -- THE PARTS OF A LARGE MACHINE, NAMED ON THE PICTURE.
//
// A machine of thousands of ions is not read ion by ion.  It is made of parts that each have
// one job: a block that holds logical qubits, a block that prepares resource states for the
// rotations, the ancillas that measure the checks, the lanes and rails that only carry ions.
// A page built with `render_html(parts=...)` knows which ions and which sites belong to which
// part, and which statements of a listing above the circuit (the logical circuit) act on it.
//
// With the mode on (the button "Logical labels"), the stage draws every part in the colour of
// its role with its name on it, and a dock under the stage holds the legend, the parts and the
// listing.  Point at a part -- on the picture, in 3D, or at its name in the dock -- and it is
// lit while the rest fades, and its statements are lit in the listing.  Point at a statement
// and the parts it acts on are lit.  Click to keep a part lit.  While the animation plays, the
// parts the step on screen acts on are marked, and the listing follows the line being played.
//
// The data (`D.parts`, checked in Python by `render._check_parts`):
//   {v, roles?: [{id, name, color, about}], listing?: {layer} | {title, lines: [text]},
//    parts: [{id, label, short?, title?, role, outline?: "box"|"none", anchor?: "top"|"center",
//             ions?: [ion], nodes?: [node id],
//             groups?: [{role, name?, ions?: [ion], nodes?: [node id]}],
//             spans?: [[line, col0, col1], ...]}]}        (line from 1, columns from 0, col1 excluded)
//
// This file draws with the page's own layout (px, py, siteLen, AXIS, L) and colours ions through
// the page's own `ionColour`, so the ion canvas of a large machine and the 3-D stage follow.
// It has a stamp of its own (`render.parts_stamp`), like the 3-D stage and the Layers view: a
// page without parts does not carry it and is byte for byte what it was.
(function () {
  'use strict';
  if (typeof D === 'undefined' || !D || !D.parts || !D.parts.parts) return;
  var P = D.parts;
  var doc = document;
  var esc = function (s) { return String(s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); };

  // what every control of the mode does, declared where the control is made (the agent
  // interface: a control without its sentence does not ship)
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, {
    'parts': {t: 'Logical labels',
              d: 'Name the parts of the machine on the picture: which block holds which logical qubits, which blocks ' +
                 'prepare resource states, which ions are ancillas, which lanes only carry ions. Each part is drawn in ' +
                 'the colour of its role, and a dock under the stage lists the parts beside the logical circuit. ' +
                 'Point at a part to light it and its statements; off by default, remembered.'},
    'parts:part': {t: 'A part of the machine',
                   d: 'Point at it to light this part on the picture and its statements in the listing. Click to keep ' +
                      'it lit; click again, or press Escape, to let go.'},
    'parts:role': {t: 'A role',
                   d: 'What a part is for. Point at it to light every part of this role; click to keep them lit.'},
    'parts:line': {t: 'A statement of the listing',
                   d: 'Point at it to light the parts of the machine it acts on. Click to keep them lit.'},
    'parts:label': {t: 'A part\'s name on the picture',
                    d: 'The name of the part drawn under it. Point at it to light the part; click to keep it lit.'},
    'parts:clear': {t: 'Let go', d: 'Stop keeping a part lit.'},
    'parts:follow': {t: 'Follow the animation',
                     d: 'While on, the listing scrolls to the line the machine is executing as the animation plays.'}
  });

  // ---------------------------------------------------------------- the data, indexed
  var DEFAULT_ROLES = [
    {id: 'data', name: 'Logical qubit block', color: '#0072B2', about: 'holds logical qubits of the computation'},
    {id: 'factory', name: 'Resource-state factory', color: '#D55E00', about: 'prepares the resource states that rotations and non-Clifford gates consume'},
    {id: 'ancilla', name: 'Ancilla', color: '#7b8794', about: 'measures checks; holds no logical information'},
    {id: 'transport', name: 'Transport', color: '#009E73', about: 'lanes, rails and ions that only carry ions between parts'},
    {id: 'other', name: 'Other', color: '#CC79A7', about: ''}
  ];
  var ROLE = {}, ROLE_ORDER = [];
  DEFAULT_ROLES.concat(P.roles || []).forEach(function (r) {
    if (!ROLE[r.id]) ROLE_ORDER.push(r.id);
    ROLE[r.id] = Object.assign({}, ROLE[r.id] || {}, r);
  });
  var role = function (id) { return ROLE[id] || ROLE.other; };

  var PARTS = P.parts.map(function (p, i) {
    var groups = (p.groups || []).slice();
    if ((p.ions && p.ions.length) || (p.nodes && p.nodes.length)) groups.unshift({role: p.role, ions: p.ions || [], nodes: p.nodes || []});
    return {i: i, id: p.id, label: p.label || p.id, short: p.short || p.label || p.id, title: p.title || '', role: p.role,
            outline: p.outline || 'none', anchor: p.anchor || 'top', groups: groups, spans: p.spans || []};
  });
  var ION = {}, NODE = {};                 // ion / node id -> {p: part index, role}
  PARTS.forEach(function (p) {
    p.groups.forEach(function (g) {
      (g.ions || []).forEach(function (q) { ION[q] = {p: p.i, role: g.role || p.role}; });
      (g.nodes || []).forEach(function (n) { NODE[n] = {p: p.i, role: g.role || p.role}; });
    });
  });
  var byId = {}; PARTS.forEach(function (p) { byId[p.id] = p.i; });

  // ---------------------------------------------------------------- the state
  var KEY = 'qccd.studio.parts';
  var S = {on: false, hot: -1, pin: -1, role: null, pinRole: null, follow: true, acting: {}};
  try { S.on = localStorage.getItem(KEY) === '1'; } catch (e) { S.on = false; }
  if (typeof location !== 'undefined' && /(^|[#&])labels(&|$)/.test(String(location.hash || ''))) S.on = true;
  // which parts are lit: a set of part indices, or null for none in particular
  function lit() {
    if (S.hot >= 0) return single(S.hot);
    if (S.role) return ofRole(S.role);
    if (S.spanHot) return S.spanHot;
    if (S.pin >= 0) return single(S.pin);
    if (S.pinRole) return ofRole(S.pinRole);
    if (S.pinSpan) return S.pinSpan;
    return null;
  }
  // what stays lit when the pointer is elsewhere (the 3-D stage's pictures show this)
  function keptLit() { return S.pin >= 0 ? single(S.pin) : (S.pinRole ? ofRole(S.pinRole) : (S.pinSpan || null)); }
  function single(i) { var o = {}; o[i] = 1; return o; }
  function ofRole(r) {
    var o = {};
    PARTS.forEach(function (p) { if (p.role === r || p.groups.some(function (g) { return g.role === r; })) o[p.i] = 1; });
    return o;
  }

  // ---------------------------------------------------------------- colours
  function rgb(hex) { var h = hex.replace('#', ''); return [parseInt(h.substr(0, 2), 16), parseInt(h.substr(2, 2), 16), parseInt(h.substr(4, 2), 16)]; }
  function mix(hex, to, t) {
    var a = rgb(hex), b = rgb(to);
    return 'rgb(' + Math.round(a[0] + (b[0] - a[0]) * t) + ',' + Math.round(a[1] + (b[1] - a[1]) * t) + ',' + Math.round(a[2] + (b[2] - a[2]) * t) + ')';
  }
  var PALE = '#e9ecf0';
  // THE ION'S COLOUR IN THE MODE: its role's, faded while another part is lit.  The page's own
  // function decides in the noisy mode and in the heat mode, whose colours mean something else.
  var baseColour = ionColour;
  ionColour = function (ion, f, stt, noisy, hot) {
    if (!S.on) return baseColour(ion, f, stt, noisy, hot);
    if (noisy === undefined) { noisy = doc.body.getAttribute('data-noise') === '1'; hot = (typeof MODE !== 'undefined' && MODE.value === 'heat'); }
    if (noisy || hot) return baseColour(ion, f, stt, noisy, hot);
    var o = ION[ion], L_ = lit();
    if (!o) return L_ ? PALE : '#c3cad3';
    var c = role(o.role).color;
    return (L_ && !L_[o.p]) ? mix(c, PALE, 0.82) : c;
  };

  // ---------------------------------------------------------------- the flat stage
  var gUnder = el('g', {id: 'partsUnder'}), gOver = el('g', {id: 'partsOver'});
  gHilite.appendChild(gUnder); gTop.appendChild(gOver);
  var PAINTED = null;                     // the layout the marks were made for
  function boxOf(p) {
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, top = null, n = 0;
    p.groups.forEach(function (g) {
      (g.nodes || []).forEach(function (id) {
        var nd = NB[id]; if (!nd) return;
        var x = px(nd), y = py(nd); n++;
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        if (!top || y < top.y) top = {x: x, y: y};
      });
    });
    return n ? {x0: x0, y0: y0, x1: x1, y1: y1, top: top} : null;
  }
  // THE OUTLINE OF A PART THAT HAS NO BOX: the convex outline of its sites (a ring's own circle, a
  // lane's, a row of traps as a line), shown while the part is lit
  function hullOf(ids) {
    var pts = [], seen = {};
    ids.forEach(function (id) { var n = NB[id]; if (!n) return; var x = px(n), y = py(n), k = x + ',' + y; if (!seen[k]) { seen[k] = 1; pts.push([x, y]); } });
    if (pts.length < 3) return pts;
    pts.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    var cross = function (o, a, b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); };
    var lo = [], up = [], i;
    for (i = 0; i < pts.length; i++) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], pts[i]) <= 0) lo.pop(); lo.push(pts[i]); }
    for (i = pts.length - 1; i >= 0; i--) { while (up.length >= 2 && cross(up[up.length - 2], up[up.length - 1], pts[i]) <= 0) up.pop(); up.push(pts[i]); }
    lo.pop(); up.pop();
    return lo.concat(up);
  }
  var NB = {};
  function indexNodes() { NB = {}; for (var i = 0; i < A.nodes.length; i++) NB[A.nodes[i].id] = A.nodes[i]; }
  // one screen pixel in the drawing's units
  function unitPerPx() {
    try { var m = svg.getScreenCTM(); if (m && m.a) return 1 / Math.abs(m.a); } catch (e) { /* no layout */ }
    return 1;
  }
  var GRID = null, CELL = 1;
  function paint(force) {
    var key = S.on ? [A.nodes.length, L.g, L.sx, L.sy, L.ox, L.oy].join('|') : '';
    if (!force && key === PAINTED) return;
    PAINTED = key;
    while (gUnder.firstChild) gUnder.removeChild(gUnder.firstChild);
    while (gOver.firstChild) gOver.removeChild(gOver.firstChild);
    GRID = null;
    if (!S.on) return;
    indexNodes();
    CELL = 2 * (L.g || 1); GRID = {};
    PARTS.forEach(function (p) {
      var g = el('g', {'data-part': p.id}), pad = 1.3 * (L.g || 1);
      p.box = boxOf(p);
      if (p.box && p.outline === 'box') {
        var b = p.box, c = role(p.role).color;
        g.appendChild(el('rect', {x: b.x0 - pad, y: b.y0 - pad, width: b.x1 - b.x0 + 2 * pad, height: b.y1 - b.y0 + 2 * pad, rx: pad,
          fill: c, 'fill-opacity': 0.05, stroke: c, 'stroke-width': 2.2 * L.sw_node, 'stroke-opacity': 0.75, 'data-box': '1'}));
      }
      p.groups.forEach(function (gr) {
        var c = role(gr.role || p.role).color;
        (gr.nodes || []).forEach(function (id) {
          var n = NB[id]; if (!n) return;
          var x = px(n), y = py(n);
          if (n.kind === 'junction') {
            g.appendChild(el('circle', {cx: x, cy: y, r: 1.5 * L.site_t, fill: c, 'fill-opacity': 0.30}));
          } else {
            var ax = AXIS[n.id] || {ux: 1, uy: 0}, len = siteLen(n.cap) + 1.6 * L.site_t, h = 3.2 * L.site_t;
            g.appendChild(el('rect', {x: x - len / 2, y: y - h / 2, width: len, height: h, rx: h / 2, fill: c, 'fill-opacity': 0.30,
              transform: 'rotate(' + (Math.atan2(ax.uy, ax.ux) * 180 / Math.PI) + ' ' + x + ' ' + y + ')'}));
          }
          var k = Math.floor(x / CELL) + ',' + Math.floor(y / CELL);
          (GRID[k] || (GRID[k] = [])).push([x, y, p.i]);
        });
      });
      p.halo = null;
      if (p.outline !== 'box') {
        var hull = hullOf(p.groups[0] && p.groups[0].nodes && p.groups[0].nodes.length ? p.groups[0].nodes : [].concat.apply([], p.groups.map(function (gr) { return gr.nodes || []; })));
        if (hull.length > 1) {
          p.halo = el('path', {d: 'M' + hull.map(function (h) { return h[0].toFixed(1) + ' ' + h[1].toFixed(1); }).join('L') + (hull.length > 2 ? 'Z' : ''),
            fill: 'none', stroke: role(p.role).color, 'stroke-width': 3.5, 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke',
            display: 'none', 'data-halo': '1'});
          g.appendChild(p.halo);
        }
      }
      gUnder.appendChild(g); p.g = g;
      if (p.box) {
        var t = el('text', {'data-part': p.id, 'data-hint': 'parts:label', 'text-anchor': p.anchor === 'corner' ? 'start' : 'middle',
                            'paint-order': 'stroke', stroke: '#ffffff', 'stroke-linejoin': 'round', fill: mix(role(p.role).color, '#000000', 0.25),
                            'font-weight': 700, style: 'cursor:pointer;pointer-events:auto'});
        t.textContent = p.label;
        t.addEventListener('pointerenter', function () { hot(p.i); });
        t.addEventListener('pointerleave', function () { hot(-1); });
        t.addEventListener('click', function (e) { e.stopPropagation(); pin(p.i); });
        gOver.appendChild(t); p.t = t;
      }
    });
    restyle();
  }
  // the names keep a size on the screen, whatever the zoom.  Two names never lie over one
  // another: a part that is lit is named first and in full, then the blocks and the factories,
  // then what only carries ions; a name that would cover one already written takes its short
  // form, and is left out when that does not fit either (its part is still in the dock)
  var RANK = {data: 0, factory: 1, ancilla: 2, other: 3, transport: 4};
  function sizeLabels() {
    if (!S.on) return;
    var u = unitPerPx(), fs = 12.5 * u, L_ = lit(), placed = [];
    var order = PARTS.filter(function (p) { return p.t && p.box; }).sort(function (a, b) {
      var la = L_ && L_[a.i] ? 0 : 1, lb = L_ && L_[b.i] ? 0 : 1;
      return (la - lb) || ((RANK[a.role] === undefined ? 3 : RANK[a.role]) - (RANK[b.role] === undefined ? 3 : RANK[b.role])) || (a.i - b.i);
    });
    var clash = function (r) { return placed.some(function (o) { return r.x0 < o.x1 && r.x1 > o.x0 && r.y0 < o.y1 && r.y1 > o.y0; }); };
    order.forEach(function (p) {
      var b = p.box, w = (b.x1 - b.x0) + 2.6 * (L.g || 1), x, y, isLit = !!(L_ && L_[p.i]);
      if (p.anchor === 'center') { x = (b.x0 + b.x1) / 2; y = (b.y0 + b.y1) / 2 + 0.35 * fs; }
      else { x = p.outline === 'box' ? (b.x0 + b.x1) / 2 : b.top.x; y = (p.outline === 'box' ? b.y0 - 1.3 * (L.g || 1) - 0.45 * fs : b.top.y - 1.6 * L.site_t - 0.30 * fs); }
      var rect = function (t) { var tw = t.length * 0.60 * fs; return {x0: x - tw / 2, x1: x + tw / 2, y0: y - 0.95 * fs, y1: y + 0.30 * fs}; };
      var text = '', tries = isLit ? [p.label] : (p.label.length * 0.60 * fs <= Math.max(w, 9 * fs) ? [p.label, p.short] : [p.short]);
      for (var k = 0; k < tries.length && !text; k++) if (isLit || !clash(rect(tries[k]))) text = tries[k];
      if (text) placed.push(rect(text));
      if (p.t.textContent !== text) p.t.textContent = text;
      p.t.setAttribute('x', x); p.t.setAttribute('y', y);
      p.t.setAttribute('font-size', fs); p.t.setAttribute('stroke-width', 0.28 * fs);
    });
  }
  // what is lit and what fades: one attribute a part, so pointing costs no redrawing of marks
  function restyle(kept) {
    if (!S.on) return;
    var L_ = kept ? keptLit() : lit();
    PARTS.forEach(function (p) {
      if (p.g) p.g.setAttribute('opacity', !L_ ? 1 : (L_[p.i] ? 1 : 0.22));
      if (p.g && p.outline !== 'box') {
        var strong = !!(L_ && L_[p.i]);
        p.g.setAttribute('data-lit', strong || S.acting[p.i] ? '1' : '');
        if (p.halo) {
          p.halo.setAttribute('display', strong || S.acting[p.i] ? 'inline' : 'none');
          p.halo.setAttribute('stroke-width', strong ? 3.5 : 1.6);
          p.halo.setAttribute('stroke-opacity', strong ? 0.9 : 0.55);
        }
      }
      if (p.g && p.g.firstChild && p.g.firstChild.getAttribute && p.g.firstChild.getAttribute('data-box')) {
        p.g.firstChild.setAttribute('stroke-width', ((L_ && L_[p.i]) || S.acting[p.i] ? 4.4 : 2.2) * L.sw_node);
        p.g.firstChild.setAttribute('fill-opacity', (L_ && L_[p.i]) ? 0.14 : (S.acting[p.i] ? 0.10 : 0.05));
      }
      if (p.t) p.t.setAttribute('opacity', !L_ ? 1 : (L_[p.i] ? 1 : 0.35));
    });
    if (!kept) sizeLabels();
  }

  // which part is under the pointer: the part of the nearest of its sites within reach, else the
  // smallest outlined part the pointer is inside
  function partAt(clientX, clientY) {
    if (!GRID) return -1;
    var pt = svg.createSVGPoint ? svg.createSVGPoint() : null, ctm = svg.getScreenCTM ? svg.getScreenCTM() : null;
    if (!pt || !ctm) return -1;
    pt.x = clientX; pt.y = clientY;
    return partNear(pt.matrixTransform(ctm.inverse()));
  }
  function partNear(m) {
    if (!GRID) return -1;
    var reach = 1.25 * (L.g || 1), best = -1, bd = reach * reach;
    var cx = Math.floor(m.x / CELL), cy = Math.floor(m.y / CELL);
    for (var i = -1; i <= 1; i++) for (var j = -1; j <= 1; j++) {
      var cell = GRID[(cx + i) + ',' + (cy + j)]; if (!cell) continue;
      for (var k = 0; k < cell.length; k++) {
        var dx = cell[k][0] - m.x, dy = cell[k][1] - m.y, d = dx * dx + dy * dy;
        if (d < bd) { bd = d; best = cell[k][2]; }
      }
    }
    if (best >= 0) return best;
    var area = Infinity, pad = 1.3 * (L.g || 1);
    PARTS.forEach(function (p) {
      if (!p.box || p.outline !== 'box') return;
      var b = p.box;
      if (m.x < b.x0 - pad || m.x > b.x1 + pad || m.y < b.y0 - pad || m.y > b.y1 + pad) return;
      var a = (b.x1 - b.x0) * (b.y1 - b.y0);
      if (a < area) { area = a; best = p.i; }
    });
    return best;
  }
  var moveRaf = 0, lastMove = null;
  svg.addEventListener('pointermove', function (e) {
    if (!S.on) return;
    lastMove = e;
    if (moveRaf) return;
    moveRaf = requestAnimationFrame(function () { moveRaf = 0; if (lastMove && !lastMove.buttons) hot(partAt(lastMove.clientX, lastMove.clientY)); });
  });
  svg.addEventListener('pointerleave', function () { lastMove = null; if (S.on) hot(-1); });
  // a click on a part keeps it lit (a drag of the picture is not a click)
  var downAt = null;
  svg.addEventListener('pointerdown', function (e) { downAt = [e.clientX, e.clientY]; });
  svg.addEventListener('click', function (e) {
    if (!S.on || !downAt || Math.abs(e.clientX - downAt[0]) + Math.abs(e.clientY - downAt[1]) > 5) return;
    var i = partAt(e.clientX, e.clientY);
    if (i >= 0) pin(i); else if (S.pin >= 0 || S.pinRole || S.pinSpan) letGo();
  });

  // ---------------------------------------------------------------- lighting
  var drawRaf = 0;
  function relight() {
    restyle(); dockLight();
    if (drawRaf) return;
    drawRaf = requestAnimationFrame(function () { drawRaf = 0; try { draw(); } catch (e) { /* no frame yet */ } });
  }
  // pointing at a part brings its statements and its name in the dock into view
  function hot(i) { if (S.hot === i) return; S.hot = i; relight(); say(); if (i >= 0) { scrollToPart(i); showChip(i); } }
  function pin(i) {
    S.pinRole = null; S.pinSpan = null;
    S.pin = (S.pin === i) ? -1 : i;
    relight(); say(); repicture();
    if (S.pin >= 0) scrollToPart(S.pin);
  }
  function roleHot(r) { if (S.role === r) return; S.role = r; relight(); say(); }
  function rolePin(r) { S.pin = -1; S.pinSpan = null; S.pinRole = (S.pinRole === r) ? null : r; relight(); say(); repicture(); }
  function letGo() { S.pin = -1; S.pinRole = null; S.pinSpan = null; relight(); say(); repicture(); }
  doc.addEventListener('keydown', function (e) { if (S.on && e.key === 'Escape' && (S.pin >= 0 || S.pinRole || S.pinSpan)) letGo(); });

  // ---------------------------------------------------------------- the dock under the stage
  var dock = doc.createElement('div');
  dock.id = 'partsDock'; dock.className = 'pt-dock'; dock.style.display = 'none';
  dock.setAttribute('aria-label', 'the parts of the machine');
  var LIST = listing();
  function listing() {
    var src = P.listing || {};
    if (src.lines) return {title: src.title || 'Listing', lines: src.lines.map(function (t) { return [['', String(t)]]; }), here: null, layer: null};
    var lay = D.layers && D.layers.layers ? D.layers.layers.filter(function (x) { return x.id === (src.layer || 'lq'); })[0] : null;
    if (!lay) return null;
    return {title: lay.title + (lay.file ? ' · ' + lay.file : ''), lines: lay.lines, here: D.layers.here || null, layer: lay.id};
  }
  // a line as pieces: the layer's own coloured words, cut where a part's statement begins or ends
  function lineHtml(ln, toks) {
    var spans = SPANS[ln] || [], cuts = {}, out = '', col = 0, open = -1;
    spans.forEach(function (s, k) { cuts[s.c0] = 1; cuts[s.c1] = 1; });
    var at = function (c) { for (var k = 0; k < spans.length; k++) if (c >= spans[k].c0 && c < spans[k].c1) return k; return -1; };
    var piece = function (cls, text, c) {
      var k = at(c);
      if (k !== open) {
        if (open >= 0) out += '</span>';
        if (k >= 0) out += '<span class="pt-st" data-hint="parts:line" data-st="' + ln + ':' + k + '" tabindex="0">';
        open = k;
      }
      // the words keep the Layers view's own colours (js/layers.css, on every page with layers)
      out += cls ? '<span class="' + (cls.indexOf('tg-') === 0 ? 'ly-tg ly-k-' + esc(cls.slice(3)) : 'ly-t-' + esc(cls)) + '">' + esc(text) + '</span>' : esc(text);
    };
    (toks || []).forEach(function (tk) {
      var cls = tk[0], text = String(tk[1]), from = 0;
      for (var c = 1; c <= text.length; c++) {
        if (c === text.length || cuts[col + c]) { piece(cls, text.slice(from, c), col + from); from = c; }
      }
      col += text.length;
    });
    if (open >= 0) out += '</span>';
    return out;
  }
  var SPANS = {};                         // line -> [{c0, c1, parts: {i: 1}}]
  PARTS.forEach(function (p) {
    p.spans.forEach(function (s) {
      var row = SPANS[s[0]] || (SPANS[s[0]] = []), hit = null;
      for (var k = 0; k < row.length; k++) if (row[k].c0 === s[1] && row[k].c1 === s[2]) hit = row[k];
      if (!hit) { hit = {c0: s[1], c1: s[2], parts: {}}; row.push(hit); }
      hit.parts[p.i] = 1;
    });
  });
  Object.keys(SPANS).forEach(function (ln) { SPANS[ln].sort(function (a, b) { return a.c0 - b.c0; }); });

  function buildDock() {
    var counts = {};
    PARTS.forEach(function (p) { counts[p.role] = (counts[p.role] || 0) + 1; });
    var roles = ROLE_ORDER.filter(function (r) { return ofRoleAny(r); });
    var legend = roles.map(function (r) {
      var R = role(r);
      return '<button type="button" class="pt-role" data-role="' + esc(r) + '" data-hint="parts:role" title="' + esc(R.about || R.name) + '">' +
             '<i style="background:' + esc(R.color) + '"></i>' + esc(R.name) + (counts[r] ? ' <b>' + counts[r] + '</b>' : '') + '</button>';
    }).join('');
    var chips = PARTS.map(function (p) {
      return '<button type="button" class="pt-chip" data-part="' + p.i + '" data-hint="parts:part" title="' + esc(p.title || p.label) + '" style="--pt:' +
             esc(role(p.role).color) + '">' + esc(p.short) + '</button>';
    }).join('');
    var list = '';
    if (LIST) {
      var here = {}; (LIST.here || []).forEach(function (n) { here[n] = 1; });
      list = '<div class="pt-list-h"><b>' + esc(LIST.title) + '</b><label class="pt-follow"><input type="checkbox" id="ptFollow" data-hint="parts:follow" checked>follow the animation</label></div>' +
             '<div class="pt-list" id="ptList">' + LIST.lines.map(function (toks, k) {
               var ln = k + 1;
               return '<div class="pt-ln' + (here[ln] ? ' pt-here' : '') + '" data-line="' + ln + '"><span class="pt-no">' + ln + '</span><code>' + (lineHtml(ln, toks) || ' ') + '</code></div>';
             }).join('') + '</div>';
    }
    dock.innerHTML =
      '<div class="pt-head"><span class="pt-legend">' + legend + '</span>' +
      '<button type="button" class="pt-clear" id="ptClear" data-hint="parts:clear" style="display:none">let go</button></div>' +
      '<p class="pt-say" id="ptSay" aria-live="polite"></p>' +
      '<div class="pt-chips" id="ptChips">' + chips + '</div>' + list;
  }
  function ofRoleAny(r) { return PARTS.some(function (p) { return p.role === r || p.groups.some(function (g) { return g.role === r; }); }); }
  function q(id) { return doc.getElementById(id); }
  function each(sel, fn) { var a = dock.querySelectorAll ? dock.querySelectorAll(sel) : []; for (var i = 0; i < a.length; i++) fn(a[i]); }
  function spanParts(key) { var m = String(key).split(':'), row = SPANS[m[0]] || []; return row[+m[1]] ? row[+m[1]].parts : null; }
  function dockLight() {
    if (!S.on) return;
    var L_ = lit();
    each('.pt-chip', function (b) {
      var i = +b.getAttribute('data-part');
      b.setAttribute('data-lit', L_ && L_[i] ? '1' : (L_ ? '0' : ''));
      b.setAttribute('data-act', S.acting[i] ? '1' : '');
      b.setAttribute('aria-pressed', String(S.pin === i));
    });
    each('.pt-role', function (b) { b.setAttribute('aria-pressed', String(S.pinRole === b.getAttribute('data-role'))); });
    each('.pt-st', function (s) {
      var ps = spanParts(s.getAttribute('data-st')), on = false;
      if (L_ && ps) for (var i in ps) if (L_[i]) { on = true; break; }
      s.setAttribute('data-lit', on ? '1' : '');
    });
    var c = q('ptClear'); if (c) c.style.display = (S.pin >= 0 || S.pinRole || S.pinSpan) ? '' : 'none';
  }
  // one sentence on what is lit
  function say() {
    var e = q('ptSay'); if (!e) return;
    var i = S.hot >= 0 ? S.hot : (S.role || S.spanHot ? -1 : S.pin), text = '';
    if (i >= 0) {
      var p = PARTS[i], R = role(p.role), ions = 0, nodes = 0;
      p.groups.forEach(function (g) { ions += (g.ions || []).length; nodes += (g.nodes || []).length; });
      text = '<b style="color:' + esc(mix(R.color, '#000000', 0.2)) + '">' + esc(p.label) + '</b> · ' + esc(R.name) + (p.title ? ' · ' + esc(p.title) : '') +
             ' · ' + ions + ' ions, ' + nodes + ' sites' + (p.spans.length ? ' · ' + p.spans.length + ' statement' + (p.spans.length === 1 ? '' : 's') + ' of the listing' : '') +
             (S.acting[i] ? ' · <i>acted on by the step on screen</i>' : '');
    } else if (S.role || S.pinRole) {
      var r = role(S.role || S.pinRole); text = '<b>' + esc(r.name) + '</b>' + (r.about ? ' · ' + esc(r.about) : '');
    } else {
      var n = Object.keys(S.acting).length;
      text = n ? 'The step on screen acts on ' + n + ' part' + (n === 1 ? '' : 's') + ': ' +
                 Object.keys(S.acting).slice(0, 8).map(function (k) { return esc(PARTS[k].short); }).join(', ') + (n > 8 ? ', …' : '')
               : 'Point at a part of the machine, or at a statement.';
    }
    e.innerHTML = text;
  }
  // a part's statements: the first of those the programme on this page runs, else its first
  function scrollToPart(i) {
    var sp = PARTS[i].spans, list = q('ptList'); if (!sp.length || !list || !LIST) return;
    var here = {}, s = sp[0];
    (LIST.here || []).forEach(function (n) { here[n] = 1; });
    for (var k = 0; k < sp.length; k++) if (here[sp[k][0]]) { s = sp[k]; break; }
    scrollToLine(s[0]);
  }
  function showChip(i) {
    var row = q('ptChips'); if (!row || !row.querySelector) return;
    var c = row.querySelector('.pt-chip[data-part="' + i + '"]'); if (!c) return;
    var x = c.offsetLeft - row.offsetLeft;
    if (x < row.scrollLeft || x + c.offsetWidth > row.scrollLeft + row.clientWidth) row.scrollLeft = Math.max(0, x - row.clientWidth / 3);
  }
  function scrollToLine(ln) {
    var list = q('ptList'); if (!list || !list.querySelector) return;
    var row = list.querySelector('.pt-ln[data-line="' + ln + '"]'); if (!row) return;
    // where the line is in the listing's own scroll, whatever the listing is positioned against
    var top = row.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
    if (top < list.scrollTop + 4 || top > list.scrollTop + list.clientHeight - 28) list.scrollTop = Math.max(0, top - list.clientHeight / 3);
  }
  dock.addEventListener('mouseover', function (e) {
    var t = e.target && e.target.closest ? e.target : null; if (!t) return;
    var chip = t.closest('.pt-chip'), rl = t.closest('.pt-role'), st = t.closest('.pt-st');
    if (chip) hot(+chip.getAttribute('data-part'));
    else if (rl) roleHot(rl.getAttribute('data-role'));
    else if (st) { var ps = spanParts(st.getAttribute('data-st')); if (S.spanHot !== ps) { S.spanHot = ps; relight(); } }
  });
  dock.addEventListener('mouseout', function (e) {
    var t = e.target && e.target.closest ? e.target : null; if (!t) return;
    if (t.closest('.pt-chip')) hot(-1);
    else if (t.closest('.pt-role')) roleHot(null);
    else if (t.closest('.pt-st')) { S.spanHot = null; relight(); }
  });
  dock.addEventListener('click', function (e) {
    var t = e.target && e.target.closest ? e.target : null; if (!t) return;
    var chip = t.closest('.pt-chip'), rl = t.closest('.pt-role'), st = t.closest('.pt-st');
    if (chip) pin(+chip.getAttribute('data-part'));
    else if (rl) rolePin(rl.getAttribute('data-role'));
    else if (st) { var key = st.getAttribute('data-st'), ps = spanParts(key); S.pin = -1; S.pinRole = null; S.pinSpan = (S.pinKey === key && S.pinSpan) ? null : ps; S.pinKey = key; relight(); say(); repicture(); }
    else if (t.closest('#ptClear')) letGo();
    else if (t.id === 'ptFollow') S.follow = !!t.checked;
  });

  // ---------------------------------------------------------------- the frame on screen
  // the parts the step acts on (the ions of its circuit operations), and the listing's line
  var lastFrame = -2;
  function onFrame() {
    if (!S.on) return;
    var fr = null;
    try { fr = D.program.frames[frame]; } catch (e) { fr = null; }
    if (!fr || fr.id === lastFrame) { return; }
    lastFrame = fr.id;
    var acting = {}, lines = {};
    try {
      var ops = (typeof SRC !== 'undefined' && SRC) ? (SRC.realises[fr.id] || (SRC.toward || {})[fr.id] || (SRC.after || {})[fr.id] || []) : [];
      var step = D.layers && D.layers.step;
      for (var a = 0; a < ops.length; a++) {
        var op = SRC.ops[ops[a]]; if (!op) continue;
        for (var b = 0; b < op.q.length; b++) { var o = ION['q' + op.q[b]]; if (o) acting[o.p] = 1; }
        if (step && step.lq && LIST && LIST.layer === 'lq' && step.lq[ops[a]] !== undefined) lines[step.lq[ops[a]]] = 1;
      }
    } catch (e) { /* a page without a circuit */ }
    S.acting = acting;
    restyle(); dockLight();
    each('.pt-ln', function (r) { r.setAttribute('data-cur', lines[r.getAttribute('data-line')] ? '1' : ''); });
    var first = Object.keys(lines)[0];
    if (first && S.follow && S.hot < 0 && !S.spanHot) scrollToLine(first);
    if (S.hot < 0) say();
  }
  var baseSync = syncCursor;
  syncCursor = function (a) { baseSync(a); try { paint(false); onFrame(); } catch (e) { if (window.console) console.error('parts', e); } };

  // ---------------------------------------------------------------- the 3-D stage
  // The stage draws what the flat stage drew (it copies the picture), so the parts' colours
  // lie under the sites there too; the names are written where the camera puts them, and
  // pointing at an ion lights its part.
  // A page may carry the stage itself or load it from beside the page (a website serves it
  // once for all its pages), and then it arrives after this script: so the hooks are set at
  // the first moment the stage is there, not only now.
  var staged = false;
  function stage3d() {
    if (staged || !globalThis.STAGE3D || !STAGE3D.ext) return;
    staged = true;
    // the colours under the sites, as they are with nothing pointed at: a layer's picture
    // is made once, so pointing lights the ions and the names there and a click the picture
    STAGE3D.ext.under = function () {
      if (!S.on) return [];
      restyle(true); setTimeout(function () { restyle(); }, 0);
      return [gUnder];
    };
    STAGE3D.ext.tags = function (push) {
      if (!S.on) return;
      // in the flat stage's order (sizeLabels): what is lit, then blocks before factories
      // before the rest; the stage leaves out a name that would cover one written before it
      var L_ = lit(), rank = function (p) { return RANK[p.role] === undefined ? 3 : RANK[p.role]; };
      PARTS.slice().sort(function (a, b) { return (rank(a) - rank(b)) || (a.i - b.i); }).forEach(function (p) {
        if (!p.box || (L_ && !L_[p.i])) return;
        var b = p.box, mid = p.anchor === 'center' || p.outline === 'box';
        push({text: (L_ || PARTS.length <= 12) ? p.label : p.short, x: mid ? (b.x0 + b.x1) / 2 : b.top.x,
              y: p.anchor === 'center' ? (b.y0 + b.y1) / 2 : b.y0 - 1.4 * (L.g || 1), z: p.zs,
              px: L_ ? 14 : 12, ink: mix(role(p.role).color, '#000000', 0.25), keep: !!L_});
      });
    };
    STAGE3D.ext.point = function (x, y) {
      if (!S.on) return false;
      if (x === null || x === undefined) { hot(-1); return false; }
      var i = partNear({x: x, y: y});
      if (i < 0) return false;
      hot(i); return true;
    };
  }
  var rebuildT = 0;
  function repicture() {
    stage3d();
    if (!(globalThis.STAGE3D && STAGE3D.isOn && STAGE3D.isOn())) return;
    clearTimeout(rebuildT);
    rebuildT = setTimeout(function () { try { STAGE3D.rebuild(); } catch (e) { /* no stage */ } }, 60);
  }
  // the layer a part's sites lie in (a part that spans layers is named in its lowest)
  PARTS.forEach(function (p) {
    var z = null;
    p.groups.forEach(function (g) { (g.nodes || []).forEach(function (id) { var n = nodeById[id]; if (n && (z === null || (n.z || 0) < z)) z = n.z || 0; }); });
    p.zs = z === null ? 0 : z;
  });

  // ---------------------------------------------------------------- the switch
  var btn = doc.createElement('button');
  btn.id = 'tParts'; btn.type = 'button'; btn.className = 'tgl';
  btn.setAttribute('data-hint', 'parts'); btn.setAttribute('aria-pressed', 'false');
  btn.title = 'name the parts of the machine: logical qubit blocks, resource-state factories, ancillas, transport';
  btn.textContent = 'Logical labels';
  function set(on) {
    S.on = on === undefined ? !S.on : !!on;
    try { localStorage.setItem(KEY, S.on ? '1' : '0'); } catch (e) { /* no store */ }
    btn.className = 'tgl' + (S.on ? ' on' : ''); btn.setAttribute('aria-pressed', S.on ? 'true' : 'false');
    dock.style.display = S.on ? '' : 'none';
    if (!S.on) { S.hot = -1; S.pin = -1; S.role = S.pinRole = null; S.spanHot = S.pinSpan = null; }
    lastFrame = -2;
    paint(true); dockLight(); say();
    try { draw(); } catch (e) { /* no frame yet */ }
    repicture();
    return state();
  }
  function state() {
    return {on: S.on, parts: PARTS.length, hot: S.hot >= 0 ? PARTS[S.hot].id : null, pinned: S.pin >= 0 ? PARTS[S.pin].id : null,
            acting: Object.keys(S.acting).map(function (k) { return PARTS[k].id; }),
            lit: (function () { var L_ = lit(); return L_ ? Object.keys(L_).map(function (k) { return PARTS[k].id; }) : []; })()};
  }
  btn.onclick = function () { set(); };

  function mount() {
    var after = q('gsLegend') || q('tGateSites') || q('tLabels');
    if (after && after.parentNode) after.parentNode.insertBefore(btn, after.nextSibling);
    else { var bar = q('stagebar'); if (bar) bar.appendChild(btn); }
    var bar2 = q('stagebar');
    if (bar2 && bar2.parentNode) bar2.parentNode.insertBefore(dock, bar2.nextSibling);
    buildDock();
    stage3d();
    if (!staged && window.addEventListener) window.addEventListener('load', stage3d);
    try { new MutationObserver(function () { sizeLabels(); }).observe(svg, {attributes: true, attributeFilter: ['viewBox']}); } catch (e) { /* the shim */ }
    if (window.addEventListener) window.addEventListener('resize', function () { sizeLabels(); });
    if (S.on) set(true);
  }

  window.PARTS = {set: set, state: state, hot: function (id) { hot(id === null || id === undefined ? -1 : byId[id]); return state(); },
                  pin: function (id) { pin(byId[id]); return state(); }, letGo: function () { letGo(); return state(); },
                  partAt: function (x, y) { var i = partAt(x, y); return i >= 0 ? PARTS[i].id : null; },
                  // where a part's name stands on the page, for a pointer or a test to go to
                  where: function (id) {
                    var p = PARTS[byId[id]]; if (!p || !p.box || !svg.getScreenCTM) return null;
                    var n = null; p.groups.forEach(function (g) { if (!n && g.nodes && g.nodes.length) n = nodeById[g.nodes[0]]; });
                    if (!n) return null;
                    var pt = svg.createSVGPoint(); pt.x = px(n); pt.y = py(n); pt = pt.matrixTransform(svg.getScreenCTM());
                    return {x: pt.x, y: pt.y};
                  },
                  get parts() { return PARTS.map(function (p) { return {id: p.id, label: p.label, role: p.role}; }); }};
  try { mount(); } catch (e) { if (window.console) console.error('parts', e); }
})();
