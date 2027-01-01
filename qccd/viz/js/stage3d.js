// THE 3D STAGE: the same machine and the same programme as the SVG stage, drawn as a stack
// of layers you can turn.  docs/PLAN-3d.md.
//
// ONE POSITION LAW.  This file computes no ion position.  `draw()` asks `TRANSIT.place`
// where every ion is, draws the SVG marks, and then hands the same answer here
// (`STAGE3D.frame`).  What this file adds is where a LAYER is: on the SVG a machine built
// in layers is one panel a layer, side by side (`L.panels`); here each panel is slid back
// over the others and lifted to its own height.  So an ion's place in its layer is the SVG
// mark's place in its panel, exactly, and the two stages cannot disagree about where an ion
// is -- only about how the layers are laid out.  `fold` is that one number: 0 is the SVG
// picture seen from above (panels side by side, everything flat), 1 is the stack.
//
// ONE PICTURE.  A layer here is the flat stage's own drawing of it, and nothing else: the
// marks `buildStatic` put in the SVG (rails, electrodes, sites with their slot rings,
// junctions, names, the layer's frame) are painted onto the layer's plane as they are, so a
// trap, a junction and a rail look in 3D exactly as they do in 2D, and a change to how the
// flat stage draws one is a change here too.  What moves is drawn with the flat stage's
// marks as well, laid in the layer's plane: an ion is its disc with its white outline, at
// the radius and in the colour `draw()` gave it; the well under a mover, the laser's spot
// and beam, the tie of an entangler, the disc under a site in play and the electrodes lit
// under a moving ion are the same shapes in the same colours.  Nothing is lit or shaded: a
// colour on this stage is a colour of the page's palette (`C`), unchanged.
//
// TWO PARTS.  `describe()` and `ions()` are pure: page data in, plain records out.  They
// run under the Node shim with no canvas, and the tests read them.  Everything below
// "the renderer" owns the three.js objects and copies those records into instanced meshes;
// it knows nothing about frames, rules or ions beyond the records.
//
// A RISER IS A RAIL.  It is drawn with a rail's width and a rail's colour, standing up.
//
// COST.  One textured plane a layer (and, near, a sharper one over the part in view) and one instanced mesh for each kind of moving mark, so
// a frame is about a dozen draw calls whatever the machine's size.  Nothing is drawn while
// nothing changes: the loop runs only while the programme plays, the camera moves or an
// animation is in flight.  The WebGL context is made when 3D is first shown and released
// when it is hidden, because a browser allows a page only a handful.
(function () {
'use strict';

var T = globalThis.QCCDTHREE || null;       // the vendored three.js build; null without it

// ----------------------------------------------------------------------------- state
var S = {
  on: false,          // is the 3D stage the one being shown
  fold: 1,            // 0: panels side by side and flat (the SVG picture); 1: the stack
  spacing: 1,         // the reader's multiplier on the distance between layers
  only: -1,           // the one layer shown at full strength, or -1 for all
  why: ''             // why 3D cannot be shown, when it cannot
};
var R = null;         // the renderer's objects, while a WebGL context is held
var LAST = null;      // the last frame `draw()` handed over, so a rebuild can redraw it
// WHAT ANOTHER SCRIPT OF THE PAGE ADDS TO THE STAGE (js/parts.js, the names of a machine's
// parts).  `under()` gives groups of the flat stage's drawing to paint into the layers'
// pictures, under the sites; `tags(push)` writes words over a frame, `push({text, x, y, z,
// px, ink, keep})` at a point of the flat stage in layer z, `px` their size on the screen;
// they are written in the order given, and one that would cover a word already written is
// left out unless it says `keep` (the names of nested or stacked parts give way so);
// `point(x, y, k)` is told which point of layer k's picture the pointer is over, nearest
// layer first, until it answers true, and `point(null)` when it is over none.
var EXT = { under: null, tags: null, point: null };

// ----------------------------------------------------------------------- pure geometry
// Stage units are the SVG's user units, with y turned over (the SVG's y runs down the
// page, and here z is up and the eye is on the -y side).

function panels() {
  var P = (typeof L !== 'undefined' && L && L.panels) ? L.panels : null;
  if (!P || !P.length) return [{ x: 0, y: 0 }];
  return P.map(function (p) { return { x: p[0] * L.sx, y: p[1] * L.sy }; });
}
function layerOf(id) { var n = nodeById[id]; return (n && n.z) ? n.z : 0; }
function layerName(k) { return (k >= 0 && k < 26) ? String.fromCharCode(65 + k) : 'L' + k; }

// The distance between two layers, before the reader's multiplier.  Not to scale and not
// meant to be: on the die it is tens of micrometres under millimetres of trap, and a riser
// drawn that short would not be seen.  A fraction of the machine's own extent, held
// between two and ten lattice steps.
function layerGap() {
  var b = bounds(true), ext = Math.max(b.x1 - b.x0, b.y1 - b.y0), g = L.g || 1;
  return Math.min(10 * g, Math.max(2 * g, 0.16 * ext)) * S.spacing;
}
// How far above its layer's picture an ion's mark lies: a hair, so that the mark is drawn
// over the picture and stays in its slot from every side.  (It was an ion radius once, a
// bead floating over the trap; seen at an angle the bead stood beside its slot, which the
// flat stage never shows.)
function lift() { return Math.max(0.3, 0.02 * (L.g || 1)); }

// where a point of panel `panel`, drawn at (x, y) on the SVG, stands at layer height `zf`
// (a layer index, fractional on a riser)
function place3(x, y, panel, zf, up, fold) {
  var P = panels(), p = P[panel] || P[0];
  return [x - p.x * fold, -(y - p.y * fold), zf * layerGap() * fold + (up || 0)];
}

// the drawn extent of every layer: in its own panel (`stacked` false) or slid back over
// the others (`stacked` true)
function bounds(stacked) {
  var P = panels(), x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (var i = 0; i < A.nodes.length; i++) {
    var n = A.nodes[i], p = P[n.z || 0] || P[0];
    var x = px(n) - (stacked ? p.x : 0), y = py(n) - (stacked ? p.y : 0);
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  if (!(x0 <= x1)) { x0 = y0 = 0; x1 = y1 = 1; }
  return { x0: x0, y0: y0, x1: x1, y1: y1 };
}

// THE STATIC SCENE, as records.  Everything is in SVG coordinates of the part's own panel;
// `k` is its layer.  The renderer puts each layer's parts in a group and moves the group.
function describe() {
  var out = { layers: [], rails: [], sites: [], juncs: [], risers: [] };
  var P = panels(), k, i;
  for (k = 0; k < P.length; k++) {
    out.layers.push({ k: k, name: layerName(k), x0: Infinity, y0: Infinity,
                      x1: -Infinity, y1: -Infinity, nodes: 0 });
  }
  for (i = 0; i < A.nodes.length; i++) {
    var n = A.nodes[i], x = px(n), y = py(n), lay = out.layers[n.z || 0] || out.layers[0];
    lay.nodes++;
    if (x < lay.x0) lay.x0 = x; if (x > lay.x1) lay.x1 = x;
    if (y < lay.y0) lay.y0 = y; if (y > lay.y1) lay.y1 = y;
    if (n.kind === 'junction' || (n.cap || 0) === 0) {
      out.juncs.push({ id: n.id, k: lay.k, x: x, y: y, h: L.r_junc,
                       colour: n.corner ? C.corner : C.junction, deg: n.deg });
    } else {
      var ax = AXIS[n.id] || { ux: 1, uy: 0 };
      out.sites.push({ id: n.id, k: lay.k, x: x, y: y, len: siteLen(n.cap), t: L.site_t,
                       ang: Math.atan2(ax.uy, ax.ux), colour: zoneColour(n.zone), cap: n.cap });
    }
  }
  for (i = 0; i < A.segments.length; i++) {
    var sg = A.segments[i], I = SEGINFO[sg.id];
    var a = nodeById[sg.a], b = nodeById[sg.b];
    if (!a || !b) continue;
    if (sg.riser) { out.risers.push({ id: sg.id, a: sg.a, b: sg.b, w: L.sw_rail, colour: C.rail }); continue; }
    if (!I || I.len < 1e-6) continue;
    var role = ROLE[sg.id] || 'rail', thin = role === 'compute';
    var w = thin ? L.sw_thin : L.sw_rail, colour = C[role] || C.rail;
    // a bowed rail is a curve; ten straight pieces of it are indistinguishable at any zoom
    // the stage reaches, and they are evaluated on the SAME curve the ion rides
    var pieces = I.cp ? 10 : 1, q0 = bezPoint(I, 0);
    for (var j = 1; j <= pieces; j++) {
      var q1 = bezPoint(I, j / pieces);
      out.rails.push({ id: sg.id, k: a.z || 0, x: (q0.x + q1.x) / 2, y: (q0.y + q1.y) / 2,
                       len: Math.hypot(q1.x - q0.x, q1.y - q0.y),
                       ang: Math.atan2(q1.y - q0.y, q1.x - q0.x), w: w, colour: colour });
      q0 = q1;
    }
  }
  return out;
}

// THE IONS OF ONE FRAME, as records.  `live` and `flying` are `TRANSIT.place`'s own answer,
// as `draw()` got it.  `panel` is the panel the SVG mark is drawn in and `zf` the layer
// height: the same number at rest and inside a layer, and part way between two on a riser.
function ions(live, flying, f, stt) {
  var out = [];
  for (var ion in live) {
    var pt = live[ion], q = flying ? flying[ion] : null, p = IONP[ion] || {};
    var panel, zf, riser = false;
    if (q && q.a && q.b && layerOf(q.a) !== layerOf(q.b)) {
      var la = layerOf(q.a), lb = layerOf(q.b);
      riser = true;
      zf = la + (lb - la) * q.u;
      panel = q.u < 0.5 ? la : lb;                 // the panel the SVG mark is drawn in
    } else {
      panel = (q && q.a) ? layerOf(q.a)
        : layerOf(pt.node !== undefined && pt.node !== null ? pt.node : stt.pos[ion]);
      zf = panel;
    }
    // THE FLAT STAGE'S OWN MARK: the radius, the outline's width and the colour `draw()` has
    // just given the ion's disc, whether its well is shown, and the label it carries (its
    // whole name above it, or its number inside it), where `draw()` put it
    var r = p.r3 || L.r_rest, on = p.on || {}, at = p.at || {}, tag = null;
    if (on.h === true && at.h) {
      tag = { text: ion, x: +at.h.x, y: +at.h.y, size: +at.h['font-size'], halo: true };
    } else if (on.t === true && at.t) {
      tag = { text: ion.replace(/^[da]/, ''), x: +at.t.x, y: +at.t.y, size: +at.t['font-size'], halo: false };
    }
    out.push({ ion: ion, x: pt.x, y: pt.y, panel: panel, zf: zf, riser: riser,
               r: r, sw: (p.sw !== undefined ? p.sw : Math.min(L.sw_halo || 0, 0.45 * r)),
               fly: !!pt.fly, well: on.w === true, beam: p.b3 || null, tag: tag,
               colour: ionColour(ion, f, stt) });
  }
  return out;
}

// where each ion of a frame stands in the stack: `{ion: [X, Y, Z]}` at `fold` (1 unless
// given).  The tests compare this with the SVG marks; nothing else needs it.
function positions(live, flying, f, stt, fold) {
  var out = {}, list = ions(live, flying, f, stt), up = lift();
  fold = fold === undefined ? 1 : fold;
  for (var i = 0; i < list.length; i++) {
    var d = list[i];
    out[d.ion] = place3(d.x, d.y, d.panel, d.zf, up, fold);
  }
  return out;
}

// ------------------------------------------------------------------------ the renderer
function available() {
  if (!T) { S.why = 'this page was built without the 3D stage'; return false; }
  if (typeof document === 'undefined' || !document.createElement) { S.why = 'no document'; return false; }
  var c = document.createElement('canvas');
  if (!c || typeof c.getContext !== 'function') { S.why = 'this browser has no canvas'; return false; }
  return true;
}

var M4 = T ? new T.Matrix4() : null, V3 = T ? new T.Vector3() : null,
    SC = T ? new T.Vector3() : null, Q4 = T ? new T.Quaternion() : null,
    ZAX = T ? new T.Vector3(0, 0, 1) : null, XAX = T ? new T.Vector3(1, 0, 0) : null,
    COL = T ? new T.Color() : null, PALE = T ? new T.Color(0xf7f8fb) : null;

// A FLAT COLOUR, AND NOTHING ELSE.  No light falls on this stage, so what a mark is given
// is what is seen: the palette's colour, as on the flat stage.  `over` marks lie in a
// layer's plane with others and are told apart by depth offset alone, never by height, so
// nothing stands beside the place it marks: `over` > 0 is drawn under an ion's disc (a
// well, a laser's spot), `over` < 0 over one (the disc's fill over its outline).
function flat(opacity, over) {
  var o = { color: 0xffffff, side: T.DoubleSide };
  if (opacity !== undefined && opacity < 1) { o.transparent = true; o.opacity = opacity; o.depthWrite = false; }
  if (over) { o.polygonOffset = true; o.polygonOffsetFactor = 2 * over; o.polygonOffsetUnits = 8 * over; }
  return new T.MeshBasicMaterial(o);
}
function instanced(geo, material, n, parent, order) {
  var m = new T.InstancedMesh(geo, material, Math.max(1, n));
  m.count = n; m.frustumCulled = false; if (order) m.renderOrder = order; parent.add(m);
  return m;
}
function setColour(mesh, i, css) { mesh.setColorAt(i, COL.set(css || '#888888')); }

function start() {
  var host = document.getElementById('stage3d');
  if (!host) { S.why = 'this page has no 3D stage'; return false; }
  var renderer;
  try {
    renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  } catch (e) { S.why = 'this browser could not start WebGL'; return false; }
  renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  renderer.domElement.className = 's3canvas';
  host.insertBefore(renderer.domElement, host.firstChild);
  // the labels of the flat stage (an ion's name, a full trap's count), written over the
  // picture where the camera puts them
  var text = document.createElement('canvas');
  text.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none';
  host.insertBefore(text, renderer.domElement.nextSibling);
  var scene = new T.Scene();
  var camera = new T.PerspectiveCamera(30, 1, 1, 100000); camera.up.set(0, 0, 1);
  var controls = new T.OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true; controls.dampingFactor = 0.14;
  controls.zoomToCursor = true;
  R = { pic: null, sheets: [], farAt: null, farS: 0, movedAt: 0, resting: 0, eyeWas: '',
        host: host, renderer: renderer, scene: scene, camera: camera, controls: controls, text: text,
        root: new T.Group(), groups: [], mats: [], labels: [], rects: [], tags: [], raf: 0, dirty: true,
        anim: null, ionCap: 0, padCap: 0, geo: {}, epoch: 0 };
  scene.add(R.root);
  controls.addEventListener('change', kick);
  R.onResize = function () { resize(); kick(); };
  if (typeof ResizeObserver === 'function') { R.ro = new ResizeObserver(R.onResize); R.ro.observe(host); }
  else globalThis.addEventListener('resize', R.onResize);
  renderer.domElement.addEventListener('pointermove', hover);
  renderer.domElement.addEventListener('pointerleave', function () { tip(null); if (EXT.point) EXT.point(null); });
  renderer.domElement.addEventListener('dblclick', function () { view('corner', true); });
  renderer.domElement.addEventListener('webglcontextlost', function (e) { e.preventDefault(); off(true); });
  R.geo.box = new T.BoxGeometry(1, 1, 1);
  R.geo.disc = new T.CircleGeometry(1, 40);
  R.geo.tile = new T.PlaneGeometry(1, 1);
  buildStatic3();
  resize();
  return true;
}

function dropMaterial(m) {
  if (!m) return;
  if (m.map && m.map.dispose) m.map.dispose();
  if (m.dispose) m.dispose();
}
function stop() {
  if (!R) return;
  R.epoch++;                                  // a picture still loading finds the stage gone
  if (R.raf) cancelAnimationFrame(R.raf);
  if (R.resting) clearTimeout(R.resting);
  if (R.ro) R.ro.disconnect(); else globalThis.removeEventListener('resize', R.onResize);
  R.controls.dispose();
  R.scene.traverse(function (o) {
    if (o.geometry && o.geometry.dispose) o.geometry.dispose();
    dropMaterial(o.material);
  });
  for (var k in R.geo) R.geo[k].dispose();
  R.renderer.dispose();
  // give the context back NOW: a page of several embedded stages must not hold one each
  if (R.renderer.forceContextLoss) R.renderer.forceContextLoss();
  if (R.renderer.domElement.parentNode) R.renderer.domElement.parentNode.removeChild(R.renderer.domElement);
  if (R.text.parentNode) R.text.parentNode.removeChild(R.text);
  for (var i = 0; i < R.labels.length; i++) if (R.labels[i].parentNode) R.labels[i].parentNode.removeChild(R.labels[i]);
  R = null;
}

function clearRoot() {
  var kids = R.root.children.slice();
  for (var i = 0; i < kids.length; i++) {
    R.root.remove(kids[i]);
    kids[i].traverse(function (o) {
      dropMaterial(o.material);
      if (o.userData && o.userData.own && o.geometry) o.geometry.dispose();
    });
  }
  for (var j = 0; j < R.labels.length; j++) if (R.labels[j].parentNode) R.labels[j].parentNode.removeChild(R.labels[j]);
  R.groups = []; R.mats = []; R.labels = []; R.rects = []; R.tags = []; R.ionCap = 0; R.padCap = 0;
}

// ---------------------------------------------------- a layer's picture: the SVG's own
// The part of the flat stage a layer's picture is: what its frame encloses, on a machine of
// several layers (the frame `buildStatic` draws, its line included); on a machine in one
// plane, its nodes and a margin.
function frameOf(lay) {
  var g = L.g || 1, many = panels().length > 1;
  var m = many ? 0.62 * g + Math.max(1, L.sw_node || 1) : 1.6 * g;
  return { x: lay.x0 - m, y: lay.y0 - m, w: (lay.x1 - lay.x0) + 2 * m, h: (lay.y1 - lay.y0) + 2 * m };
}

// every attribute of an element, and how to put them back
function keep(el, undo) {
  var was = {}, i;
  for (i = 0; i < el.attributes.length; i++) was[el.attributes[i].name] = el.attributes[i].value;
  undo.push(function () {
    var now = [], j;
    for (j = 0; j < el.attributes.length; j++) now.push(el.attributes[j].name);
    for (j = 0; j < now.length; j++) if (!(now[j] in was)) el.removeAttribute(now[j]);
    for (var k in was) if (el.getAttribute(k) !== was[k]) el.setAttribute(k, was[k]);
  });
}

// THE MACHINE, NOT THE MOMENT.  `draw()` lights the electrodes under a moving ion, restrokes
// a site in play and a rail over its capacity, and writes how full a large trap is; those
// are the frame's, and a picture taken with them would keep them for ever.  So the picture
// is taken with every such mark at rest -- put there by the page's own functions, and put
// back as it was before anything is seen -- and what a frame lights is drawn each frame.
function atRest(take) {
  var undo = [], out = null;
  try {
    if (typeof lastHot !== 'undefined' && typeof padIdle === 'function') {
      lastHot.forEach(function (q) {
        var lit = q._lit; keep(q.el, undo); undo.push(function () { q._lit = lit; }); padIdle(q);
      });
    }
    if (typeof lastSegHot !== 'undefined' && typeof segIdle === 'function') {
      lastSegHot.forEach(function (sid) { if (SEGEL[sid]) { keep(SEGEL[sid], undo); segIdle(sid); } });
    }
    if (typeof lastMark !== 'undefined' && typeof markSite === 'function') {
      lastMark.forEach(function (id) {
        var e = NODEEL[id]; if (e && e.el) { keep(e.el, undo); markSite(id, false, false); }
      });
    }
    if (typeof CAPTXT !== 'undefined') {
      for (var id in CAPTXT) { keep(CAPTXT[id], undo); CAPTXT[id].setAttribute('display', 'none'); }
    }
    out = take();
  } catch (e) { out = null; }
  for (var i = undo.length - 1; i >= 0; i--) { try { undo[i](); } catch (e2) { /* the mark is gone */ } }
  return out;
}

// the flat stage's drawing of the machine, as text: the groups `buildStatic` filled, in the
// order the SVG paints them, with what they refer to.  null where there is none to take
// (the shim, a page whose stage is not an SVG), and the layers are then drawn from records.
//
// EVERY MARK WITH THE PLACE IT TAKES.  A group comes as its opening tag and its marks, each
// with the box it covers in the drawing's units, so that a layer is painted from its own marks
// (`bodyOf`) and not from those of every layer: a machine of 37 layers used to have its whole
// drawing read 37 times, and its upper layers stood bare for a quarter of a minute.
function picture() {
  var svg = (typeof document !== 'undefined' && document.getElementById) ? document.getElementById('svg') : null;
  if (!svg || typeof XMLSerializer === 'undefined' || typeof Image === 'undefined') return null;
  var groups;
  try { groups = [gMetal, gLoop, gSeg, gElec].concat(EXT.under ? (EXT.under() || []) : [], [gNode]); } catch (e) { return null; }
  var marks = 0, i;
  for (i = 0; i < groups.length; i++) marks += groups[i].getElementsByTagName('*').length;
  if (!marks || marks > 900000) return null;
  return atRest(function () {
    var ser = new XMLSerializer(), head = '', defs = svg.getElementsByTagName('defs'), out = [], j;
    for (i = 0; i < defs.length; i++) head += ser.serializeToString(defs[i]);
    for (i = 0; i < groups.length; i++) {
      var shell = ser.serializeToString(groups[i].cloneNode(false)), cut = shell.lastIndexOf('/>');
      var open = cut > 0 && cut === shell.length - 2 ? shell.slice(0, cut) + '>' : shell.slice(0, shell.lastIndexOf('</'));
      var set = { open: open, marks: [] }, m = null, kids = groups[i].children;
      try { m = groups[i].getScreenCTM().inverse(); } catch (e) { m = null; }
      for (j = 0; j < kids.length; j++) set.marks.push([ser.serializeToString(kids[j]), boxOf(kids[j], m)]);
      out.push(set);
    }
    var font = '';
    try { font = globalThis.getComputedStyle(svg).fontFamily || ''; } catch (e) { font = ''; }
    return { head: head, groups: out, ns: svg.namespaceURI, font: font.replace(/"/g, "'").replace(/[<>&]/g, '') };
  });
}

// the box a mark covers, in its group's units: [x0, y0, x1, y1], or null when it cannot be read
// (nothing is laid out), and the mark is then painted wherever it is asked for.  `m` undoes the
// view.  A stroke lies half outside its shape, so the box is given its width all round.
function boxOf(el, m) {
  var r = null, sw = 0;
  try { r = el.getBoundingClientRect(); } catch (e) { r = null; }
  if (!r || !m || !(r.width > 0 || r.height > 0)) return null;
  var xs = [], ys = [], cs = [[r.left, r.top], [r.right, r.top], [r.left, r.bottom], [r.right, r.bottom]], i;
  for (i = 0; i < 4; i++) {
    xs.push(m.a * cs[i][0] + m.c * cs[i][1] + m.e); ys.push(m.b * cs[i][0] + m.d * cs[i][1] + m.f);
  }
  sw = Math.max(+el.getAttribute('stroke-width') || 0, 0.12 * (L.g || 1));
  return [Math.min.apply(null, xs) - sw, Math.min.apply(null, ys) - sw,
          Math.max.apply(null, xs) + sw, Math.max.apply(null, ys) + sw];
}
// the marks that touch the rectangle `f`, as the text of a picture
function bodyOf(pic, f) {
  var out = [pic.head], i, j, x1 = f.x + f.w, y1 = f.y + f.h;
  for (i = 0; i < pic.groups.length; i++) {
    var q = pic.groups[i], n = out.length;
    out.push(q.open);
    for (j = 0; j < q.marks.length; j++) {
      var b = q.marks[j][1];
      if (!b || (b[0] <= x1 && b[2] >= f.x && b[1] <= y1 && b[3] >= f.y)) out.push(q.marks[j][0]);
    }
    if (out.length === n + 1) out.pop(); else out.push('</g>');
  }
  return out.join('');
}

function mostPixels() {
  try { return Math.min(8192, R.renderer.capabilities.maxTextureSize || 4096); } catch (e) { return 4096; }
}
// how many pixels a unit of the drawing gets: enough for a site to be read (four a unit where
// sites are tens of units apart), fewer where that would be more than the graphics card takes
// or than is worth holding for all the layers together
function pictureScale(w, h) {
  var n = Math.max(1, R.desc.layers.length), all = Math.min(2.4e7, 6.4e7 / n);
  return Math.max(0.01, Math.min(Math.max(4, 160 / (L.g || 40)), mostPixels() / Math.max(w, h), Math.sqrt(all / (w * h))));
}

// how the flat stage draws at `s` pixels a unit: the strokes of a very large machine seen from
// afar have a least width on the screen (the page's `farCss`)
function farLook(s) { return typeof farCss === 'function' ? farCss(s) : ''; }

// a layer's ground is a tint so faint that one is hardly seen.  Side by side on the flat stage
// they stay so; one above another they add up, and thirty of them seen from the top were a dark
// disc.  More than four share the tint of four.
function groundLook() {
  var n = R.desc.layers.length;
  return n > 4 ? '.lay-ground{fill-opacity:' + Math.max(0.0025, 0.1 / n).toFixed(4) + '}' : '';
}

// the rectangle `f` of the flat stage's drawing, `s` pixels a unit, as a texture: `got(tex)` a
// moment later, or `got(null)` when this browser will not make it.  THE SAME LOOK AT EVERY
// DISTANCE: the smaller pictures the graphics card shows from farther off are each what the
// flat stage draws at that size, not the large one shrunk, wherever the two differ.
function paint(pic, f, s, got) {
  var epoch = R.epoch, body = bodyOf(pic, f), done = [];
  var W = Math.max(2, Math.round(f.w * s)), H = Math.max(2, Math.round(f.h * s));
  var shrunk = function (cv, w, h) {
    var c = document.createElement('canvas'); c.width = w; c.height = h;
    var x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(cv, 0, 0, w, h);
    return c;
  };
  var next = function (cv) {
    if (!cv) { got(null); return; }
    done.push(cv);
    var n = done.length, w = Math.max(1, W >> n), h = Math.max(1, H >> n);
    if (farLook(s / (1 << (n - 1))) === '' && farLook(1e-6) === '') { finish(); return; }
    if (cv.width === 1 && cv.height === 1) { finish(); return; }
    var css = farLook(s / (1 << n));
    if (css === farLook(s / (1 << (n - 1))) || w < 24 || h < 24) next(shrunk(cv, w, h));
    else raster(pic, f, w, h, css, body, epoch, next);
  };
  var finish = function () { got(textureOf(done)); };
  raster(pic, f, W, H, farLook(s), body, epoch, next);
}
// a texture of canvases, the largest first; one alone is shrunk by the graphics card
function textureOf(cvs) {
  var tex = new T.CanvasTexture(cvs[0]);
  tex.colorSpace = T.SRGBColorSpace;
  tex.anisotropy = R.renderer.capabilities.getMaxAnisotropy ? R.renderer.capabilities.getMaxAnisotropy() : 1;
  if (cvs.length > 1) { tex.mipmaps = cvs; tex.generateMipmaps = false; }
  return tex;
}
// the rectangle `f` as a canvas of W by H pixels, `got(null)` when it cannot be had
function raster(pic, f, W, H, css, body, epoch, got) {
  var ground = groundLook();
  var xml = '<svg xmlns="' + pic.ns + '" width="' + W + '" height="' + H + '" viewBox="' +
            [f.x, f.y, f.w, f.h].join(' ') + '" preserveAspectRatio="none"' + (pic.font ? ' font-family="' + pic.font + '"' : '') +
            '>' + (css + ground ? '<style>' + ground + css + '</style>' : '') + body + '</svg>';
  var img = new Image(), url = null, tried = false;
  var lost = function () {
    if (url) { URL.revokeObjectURL(url); url = null; }
    if (!R || R.epoch !== epoch) return;
    if (!tried) { tried = true; img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(xml); return; }
    got(null);
  };
  img.onload = function () {
    if (url) { URL.revokeObjectURL(url); url = null; }
    if (!R || R.epoch !== epoch) return;
    var cv;
    try {
      cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      cv.getContext('2d').drawImage(img, 0, 0, W, H);
    } catch (e) { tried = true; lost(); return; }
    got(cv);
  };
  img.onerror = lost;
  try {
    url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }));
    img.src = url;
  } catch (e) { url = null; tried = true; img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(xml); }
}
function sheetMaterial(tex) {
  var pm = new T.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, side: T.DoubleSide });
  pm.userData.base = 1; pm.userData.sheet = true;
  return pm;
}
// the part `q` of the picture whose whole is `f`, laid where it belongs in its layer's plane
function sheet(f, q, pm, g) {
  var geo = new T.PlaneGeometry(1, 1), uv = geo.attributes.uv, i;
  for (i = 0; i < uv.count; i++) {
    uv.setXY(i, (q.x - f.x + uv.getX(i) * q.w) / f.w, 1 - (q.y - f.y + (1 - uv.getY(i)) * q.h) / f.h);
  }
  var m = new T.Mesh(geo, pm); m.userData.own = true;
  m.position.set(q.x + q.w / 2, -(q.y + q.h / 2), 0); m.scale.set(q.w, q.h, 1);
  g.add(m);
  return m;
}

var FIRST_LOOK = 640;     // pixels along the longer side of a layer's first picture
// one layer's plane, painted.  The image is made off the page and arrives a moment later;
// until then the layer has its ions and nothing under them.
function paintLayer(k, lay, g, mats, pic, parts) {
  var f = frameOf(lay), s = pictureScale(f.w, f.h), first = FIRST_LOOK / Math.max(f.w, f.h);
  var lay1 = function (tex, at) {
    var sh = R.sheets[k];
    if (sh) { sh.pm.map.dispose(); sh.pm.map = tex; sh.pm.needsUpdate = true; sh.s = at; sharpenSoon(); }
    else {
      var pm = sheetMaterial(tex);
      mats.push(pm);
      R.sheets[k] = { f: f, s: at, g: g, mats: mats, pm: pm, whole: [sheet(f, f, pm, g)], near: null, want: '' };
    }
    layoutLayers();
  };
  var full = function () {
    paint(pic, f, s, function (tex) {
      if (tex) { lay1(tex, s); return; }
      if (!R.sheets[k]) { drawnLayer(k, lay, g, mats, parts); layoutLayers(); }
    });
  };
  // a very large machine opens seen whole: every layer gets the small picture that view needs
  // before any layer gets its large one, which takes seconds
  if (farLook(1e-6) === '' || first >= s / 2) { full(); return; }
  raster(pic, f, Math.max(2, Math.round(f.w * first)), Math.max(2, Math.round(f.h * first)), farLook(first),
         bodyOf(pic, f), R.epoch, function (cv) { if (cv) lay1(textureOf([cv]), first); full(); });
}

// AS SHARP AS THE FLAT STAGE, HOWEVER NEAR.  The flat stage is a drawing and is sharp at every
// zoom; a layer here is a picture of it, which is not.  So when the eye comes to rest nearer than
// the picture is good for, the part of the layer in view is painted again at the pixels it takes
// on the screen, and stands in for that part of the picture (the picture is cut there, or a mark
// that lets the plane through would be painted twice).
var SHARP_LAYERS = 4, SHARP_REST = 220;
function seenOf(sh, k) {
  var w = R.host.clientWidth || 1, h = R.host.clientHeight || 1, N = 32, at = R.groups[k].position;
  var x0 = 1e18, y0 = 1e18, x1 = -1e18, y1 = -1e18, near = 1e18, f = sh.f, i, j;
  for (i = 0; i <= N; i++) for (j = 0; j <= N; j++) {
    var x = f.x + f.w * i / N, y = f.y + f.h * j / N;
    V3.set(x + at.x, -y + at.y, at.z).applyMatrix4(R.camera.matrixWorldInverse);
    var depth = -V3.z; if (!(depth > 0)) continue;
    V3.applyMatrix4(R.camera.projectionMatrix);
    if (Math.abs(V3.x) > 1.15 || Math.abs(V3.y) > 1.15) continue;
    near = Math.min(near, depth);
    x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
  }
  // between two points of the grid when the eye is nearer than its cells: the middle of the view
  RAY.setFromCamera(PT.set(0, 0), R.camera);
  var o = RAY.ray.origin, d = RAY.ray.direction, t = d.z ? (at.z - o.z) / d.z : -1;
  if (t > 0) {
    var cx = o.x + t * d.x - at.x, cy = -(o.y + t * d.y - at.y);
    if (cx > f.x && cx < f.x + f.w && cy > f.y && cy < f.y + f.h) {
      near = Math.min(near, t); x0 = Math.min(x0, cx); x1 = Math.max(x1, cx); y0 = Math.min(y0, cy); y1 = Math.max(y1, cy);
    }
  }
  if (!(near < 1e18)) return null;
  // out to the edge of the view, and no farther than the picture
  var reach = 1.3 * near * Math.tan(R.camera.fov * Math.PI / 360) * Math.max(1, w / h);
  var ex = Math.min(f.w / N, 2 * reach), ey = Math.min(f.h / N, 2 * reach);
  x0 = Math.max(f.x, x0 - ex); y0 = Math.max(f.y, y0 - ey);
  x1 = Math.min(f.x + f.w, x1 + ex); y1 = Math.min(f.y + f.h, y1 + ey);
  if (!(x1 > x0 && y1 > y0)) return null;
  var dpr = Math.min(globalThis.devicePixelRatio || 1, 2);
  return { f: { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }, need: (h / 2) / Math.tan(R.camera.fov * Math.PI / 360) / near * dpr, near: near };
}
function dropNear(sh) {
  if (!sh || !sh.near) return;
  sh.g.remove(sh.near.mesh); sh.near.mesh.geometry.dispose(); dropMaterial(sh.near.pm);
  var i = sh.mats.indexOf(sh.near.pm); if (i >= 0) sh.mats.splice(i, 1);
  sh.near = null; cutWhole(sh, null);
}
// the layer's whole picture, without the rectangle `q`
function cutWhole(sh, q) {
  var f = sh.f, i, P = q ? [
    { x: f.x, y: f.y, w: f.w, h: q.y - f.y }, { x: f.x, y: q.y + q.h, w: f.w, h: f.y + f.h - q.y - q.h },
    { x: f.x, y: q.y, w: q.x - f.x, h: q.h }, { x: q.x + q.w, y: q.y, w: f.x + f.w - q.x - q.w, h: q.h }] : [f];
  for (i = 0; i < sh.whole.length; i++) { sh.g.remove(sh.whole[i]); sh.whole[i].geometry.dispose(); }
  sh.whole = [];
  for (i = 0; i < P.length; i++) if (P[i].w > 1e-6 && P[i].h > 1e-6) sh.whole.push(sheet(f, P[i], sh.pm, sh.g));
}
function sharpen() {
  if (!R || !S.on || R.anim || !R.pic || S.fold !== 1) return;
  var list = [], k;
  for (k = 0; k < R.groups.length; k++) {
    var sh = R.sheets[k]; if (!sh) continue;
    var v = (S.only >= 0 && S.only !== k) ? null : seenOf(sh, k);
    if (v && v.need > 1.25 * sh.s) list.push({ sh: sh, v: v }); else { sh.want = ''; dropNear(sh); }
  }
  list.sort(function (a, b) { return a.v.near - b.v.near; });
  list.forEach(function (d, i) {
    var sh = d.sh, f = d.v.f;
    if (i >= SHARP_LAYERS) { sh.want = ''; dropNear(sh); return; }
    var s = Math.min(d.v.need, mostPixels() / Math.max(f.w, f.h), Math.sqrt(1.2e7 / (f.w * f.h)));
    if (s < 1.25 * sh.s) { sh.want = ''; dropNear(sh); return; }
    // what is already there serves while it covers the view and is sharp enough
    var n = sh.near, e = 1e-6 * sh.f.w;
    if (n && n.f.x <= f.x + e && n.f.y <= f.y + e && n.f.x + n.f.w >= f.x + f.w - e && n.f.y + n.f.h >= f.y + f.h - e && n.s >= 0.8 * s) return;
    var want = [f.x, f.y, f.w, f.h, s].join(' ');
    if (sh.want === want) return;
    sh.want = want;
    paint(R.pic, f, s, function (tex) {
      if (sh.want !== want || !tex) { if (tex) tex.dispose(); return; }
      dropNear(sh);
      var pm = sheetMaterial(tex);
      sh.mats.push(pm);
      sh.near = { f: f, s: s, pm: pm, mesh: sheet(f, f, pm, sh.g) };
      cutWhole(sh, f); layoutLayers();
    });
  });
}
// how far off the eye is, in pixels a unit of the drawing where it looks, by half octaves: what
// moves on the stage and what stands up in it is drawn for that, as the flat stage's ions are
function farFrom() {
  if (typeof isFar !== 'function' || !isFar()) return;
  var s = (R.host.clientHeight || 1) / 2 / Math.tan(R.camera.fov * Math.PI / 360) / eye().dist;
  var at = Math.round(2 * Math.log2(Math.max(1e-9, s)));
  if (at === R.farAt) return;
  R.farAt = at; R.farS = Math.pow(2, at / 2);
  layoutLayers(); refresh();
}
function sharpenSoon() {
  if (!R || R.resting) return;
  R.resting = setTimeout(function () {
    if (!R) return;
    R.resting = 0;
    if (performance.now() - R.movedAt < SHARP_REST) { sharpenSoon(); return; }
    sharpen();
  }, SHARP_REST);
}

// A LAYER DRAWN FROM RECORDS, where its picture cannot be had: a rail a bar in its role's
// colour, a site a bar in its zone's, a junction a square, flat and unlit like the rest.
// It says where everything is and not how the flat stage draws it; the picture does that.
function drawnLayer(k, lay, g, mats, parts) {
  var i, d, pad = 1.1 * (L.g || 1);
  var pm = flat(0.05); pm.color.set(C.navy || '#1e2761'); pm.userData.base = 0.05;
  var plane = new T.Mesh(R.geo.tile, pm);
  plane.position.set((lay.x0 + lay.x1) / 2, -(lay.y0 + lay.y1) / 2, 0);
  plane.scale.set((lay.x1 - lay.x0) + 2 * pad, (lay.y1 - lay.y0) + 2 * pad, 1);
  g.add(plane); mats.push(pm);
  var mr = flat(1, 3), ms = flat(0.62, 2), mj = flat(1, 1);
  mr.userData.base = 1; ms.userData.base = 0.62; mj.userData.base = 1;
  mr.userData.solid = true; mj.userData.solid = true;
  mats.push(mr, ms, mj);
  var rails = instanced(R.geo.tile, mr, parts.rails.length, g);
  for (i = 0; i < parts.rails.length; i++) {
    d = parts.rails[i];
    Q4.setFromAxisAngle(ZAX, -d.ang);
    M4.compose(V3.set(d.x, -d.y, 0), Q4, SC.set(d.len, d.w, 1));
    rails.setMatrixAt(i, M4); setColour(rails, i, d.colour);
  }
  var sites = instanced(R.geo.tile, ms, parts.sites.length, g, 1);
  for (i = 0; i < parts.sites.length; i++) {
    d = parts.sites[i];
    Q4.setFromAxisAngle(ZAX, -d.ang);
    M4.compose(V3.set(d.x, -d.y, 0), Q4, SC.set(d.len, d.t, 1));
    sites.setMatrixAt(i, M4); setColour(sites, i, d.colour);
  }
  var juncs = instanced(R.geo.tile, mj, parts.juncs.length, g);
  for (i = 0; i < parts.juncs.length; i++) {
    d = parts.juncs[i];
    M4.compose(V3.set(d.x, -d.y, 0), Q4.identity(), SC.set(2 * d.h, 2 * d.h, 1));
    juncs.setMatrixAt(i, M4); setColour(juncs, i, d.colour);
  }
  [rails, sites, juncs].forEach(function (m) {
    m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true;
  });
  if (R.desc.layers.length > 1) {
    var tag = document.createElement('div');
    tag.className = 's3label'; tag.textContent = 'layer ' + lay.name;
    R.host.appendChild(tag); R.labels.push(tag); tag._k = k;
  }
}

// the machine itself: built when the stage starts and again whenever the page rebuilds its
// own static picture (an edit, a relayout, the true-scale switch)
function buildStatic3() {
  if (!R) return;
  clearRoot();
  R.epoch++;
  R.sheets = [];
  var D = describe(), k, i;
  R.desc = D;
  var per = D.layers.map(function () { return { rails: [], sites: [], juncs: [] }; });
  for (i = 0; i < D.rails.length; i++) (per[D.rails[i].k] || per[0]).rails.push(D.rails[i]);
  for (i = 0; i < D.sites.length; i++) (per[D.sites[i].k] || per[0]).sites.push(D.sites[i]);
  for (i = 0; i < D.juncs.length; i++) (per[D.juncs[i].k] || per[0]).juncs.push(D.juncs[i]);
  var pic = R.pic = picture();
  try { R.font = pic && pic.font ? pic.font : 'sans-serif'; } catch (e) { R.font = 'sans-serif'; }
  for (k = 0; k < D.layers.length; k++) {
    var g = new T.Group(), lay = D.layers[k], mats = [];
    R.root.add(g); R.groups.push(g); R.mats.push(mats);
    R.rects.push(lay.nodes ? frameOf(lay) : null);
    if (!lay.nodes) continue;
    if (pic) paintLayer(k, lay, g, mats, pic, per[k]); else drawnLayer(k, lay, g, mats, per[k]);
  }
  // risers: rails that stand up.  Their ends move with the layers, so they are placed in
  // `layoutLayers`, not here.
  R.mRiser = instanced(R.geo.box, flat(1), D.risers.length, R.root);
  for (i = 0; i < D.risers.length; i++) setColour(R.mRiser, i, D.risers[i].colour);
  if (R.mRiser.instanceColor) R.mRiser.instanceColor.needsUpdate = true;
  // what a frame draws: the ions and the marks of what is being done to them
  MOVING.forEach(function (key) { R[key] = null; });
  R.mPadPeak = null; R.mPadRamp = null;
  growIons(64); growPads(32);
  layoutLayers();
  if (LAST) frame(LAST.live, LAST.flying, LAST.f, LAST.stt);
}

// The marks of a frame, each the flat stage's: [what it is called here, its shape, how
// opaque, where in the layer's order it lies (under an ion's disc > 0, over it < 0), the
// order it is painted in among those that let the picture through]
var MARKS = [
  ['mHalo', 'disc', 0.5, 3, 1],       // the disc under a site in play
  ['mWell', 'disc', 0.16, 3, 2],      // the well under an ion being moved
  ['mSpot', 'disc', 0.26, 2, 3],      // the laser's spot under the ion it addresses
  ['mLink', 'tile', 0.5, 2, 4],       // the tie between the two ions of an entangler
  ['mBeam', 'tile', 0.72, 2, 5],      // the beam reaching the spot
  ['mRing', 'disc', 1, 0, 0],         // an ion: its white outline ...
  ['mIon', 'disc', 1, -1, 0]          // ... and its disc, over it
];
var MOVING = MARKS.map(function (m) { return m[0]; });

function growIons(n) {
  if (n <= R.ionCap) return;
  var cap = Math.max(64, 1 << Math.ceil(Math.log(n) / Math.LN2));
  MARKS.forEach(function (m) {
    var key = m[0];
    if (R[key]) { R.root.remove(R[key]); R[key].material.dispose(); }
    R[key] = instanced(R.geo[m[1]], flat(m[2], m[3]), cap, R.root, m[4]);
    R[key].instanceMatrix.setUsage(T.DynamicDrawUsage); R[key].count = 0;
    R[key].instanceColor = new T.InstancedBufferAttribute(new Float32Array(cap * 3), 3);
    R[key].instanceColor.setUsage(T.DynamicDrawUsage);
  });
  R.ionCap = cap;
}
// the electrodes a frame lights: at the peak of the ramp, and either side of it
function growPads(n) {
  if (n <= R.padCap) return;
  var cap = Math.max(32, 1 << Math.ceil(Math.log(n) / Math.LN2));
  [['mPadPeak', 0.95], ['mPadRamp', 0.55]].forEach(function (m) {
    if (R[m[0]]) { R.root.remove(R[m[0]]); R[m[0]].material.dispose(); }
    R[m[0]] = instanced(R.geo.tile, flat(m[1], 4), cap, R.root, 1);
    R[m[0]].material.color.set(C.dc_hot || '#f79009');
    R[m[0]].instanceMatrix.setUsage(T.DynamicDrawUsage); R[m[0]].count = 0;
  });
  R.padCap = cap;
}

// a flat stroke (a unit square, stretched and turned) from point a to point b, `w` wide
function strokeBetween(mesh, i, a, b, w) {
  var dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2], len = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1e-6;
  Q4.setFromUnitVectors(XAX, V3.set(dx / len, dy / len, dz / len));
  M4.compose(V3.set((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2), Q4, SC.set(len, w, 1));
  mesh.setMatrixAt(i, M4);
}
// the layer whose picture holds the point (x, y) of the flat stage
function layerAt(x, y) {
  for (var k = 0; k < R.rects.length; k++) {
    var f = R.rects[k];
    if (f && x >= f.x && x <= f.x + f.w && y >= f.y && y <= f.y + f.h) return k;
  }
  return 0;
}

// where the layers are: each layer's group is slid and lifted, the risers are stretched
// between their two ends, and a layer the reader has not picked is drawn faint
function layoutLayers() {
  if (!R) return;
  var P = panels(), gap = layerGap(), D = R.desc, k, i;
  for (k = 0; k < R.groups.length; k++) {
    var p = P[k] || P[0];
    R.groups[k].position.set(-p.x * S.fold, p.y * S.fold, k * gap * S.fold);
    var dim = (S.only >= 0 && S.only !== k) ? 0.16 : 1;
    for (i = 0; i < R.mats[k].length; i++) {
      var m = R.mats[k][i], base = m.userData.base === undefined ? 1 : m.userData.base;
      m.opacity = base * dim;
      if (m.userData.solid) { m.transparent = (base * dim) < 1; m.depthWrite = (base * dim) >= 1; }
      m.needsUpdate = true;
    }
  }
  var w = L.sw_rail || 1;
  if (R.farS && typeof farWidth === 'function') w = farWidth(w, 1.0, 0.5, R.farS);
  for (i = 0; i < D.risers.length; i++) {
    var r = D.risers[i], a = nodeById[r.a], b = nodeById[r.b];
    var pa = place3(px(a), py(a), a.z || 0, a.z || 0, 0, S.fold);
    var pb = place3(px(b), py(b), b.z || 0, b.z || 0, 0, S.fold);
    var dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
    var len = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1e-6;
    // a rail as wide as a rail from every side, turned to run from one end to the other
    Q4.setFromUnitVectors(XAX, SC.set(dx / len, dy / len, dz / len));
    M4.compose(V3.set((pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2, (pa[2] + pb[2]) / 2), Q4, SC.set(len, w, w));
    R.mRiser.setMatrixAt(i, M4);
  }
  R.mRiser.instanceMatrix.needsUpdate = true;
  R.mRiser.material.opacity = S.fold; R.mRiser.material.transparent = S.fold < 1;
  R.mRiser.material.needsUpdate = true;
  kick();
}

// ONE FRAME.  Called by `draw()` with what it has just drawn on the SVG.
function frame(live, flying, f, stt) {
  LAST = { live: live, flying: flying, f: f || {}, stt: stt || { pos: {}, q: {} } };
  if (!R || !S.on) return;
  var list = ions(live, flying, LAST.f, LAST.stt), n = list.length, i, d, at = {}, up = lift();
  growIons(n);
  var nSpot = 0, nBeam = 0, nWell = 0, tags = [];
  for (i = 0; i < n; i++) {
    d = list[i];
    if (R.farS && typeof farRadius === 'function') d.r = farRadius(d.r, R.farS);
    var p = place3(d.x, d.y, d.panel, d.zf, up, S.fold);
    at[d.ion] = p;
    var faint = S.only >= 0 && Math.round(d.zf) !== S.only;
    // the disc as the SVG strokes it: the outline half outside the radius and half inside
    var ro = d.r + d.sw / 2, ri = Math.max(0.05, d.r - d.sw / 2);
    M4.compose(V3.set(p[0], p[1], p[2]), Q4.identity(), SC.set(ro, ro, 1));
    R.mRing.setMatrixAt(i, M4);
    COL.set(C.ion_stroke || '#ffffff'); R.mRing.setColorAt(i, COL);
    M4.compose(V3.set(p[0], p[1], p[2]), Q4.identity(), SC.set(ri, ri, 1));
    R.mIon.setMatrixAt(i, M4);
    COL.set(d.colour || '#475467'); if (faint) COL.lerp(PALE, 0.7);
    R.mIon.setColorAt(i, COL);
    if (d.well) {
      M4.compose(V3.set(p[0], p[1], p[2]), Q4.identity(), SC.set(L.well_rx || d.r, L.well_ry || d.r, 1));
      R.mWell.setMatrixAt(nWell, M4); R.mWell.setColorAt(nWell, COL.set(C.anc || '#6366f1')); nWell++;
    }
    if (d.beam) {
      // the spot under the ion and the beam onto it, from up and left in the layer's own
      // plane, as on the flat stage: "a laser is pointed here", not a ray trace
      var rs = d.r * 2.05, far = rs * 2.6;
      M4.compose(V3.set(p[0], p[1], p[2]), Q4.identity(), SC.set(rs, rs, 1));
      R.mSpot.setMatrixAt(nSpot, M4); R.mSpot.setColorAt(nSpot, COL.set(d.beam)); nSpot++;
      strokeBetween(R.mBeam, nBeam, place3(d.x - far, d.y - far, d.panel, d.zf, up, S.fold),
                    place3(d.x - rs * 0.62, d.y - rs * 0.62, d.panel, d.zf, up, S.fold), Math.max(1.1, d.r * 0.34));
      R.mBeam.setColorAt(nBeam, COL.set(d.beam)); nBeam++;
    }
    if (d.tag && d.tag.size > 0 && !faint) {
      tags.push({ text: d.tag.text, at: place3(d.tag.x, d.tag.y, d.panel, d.zf, up, S.fold), size: d.tag.size,
                  ink: d.tag.halo ? (C.ink || '#1f2937') : (C.ion_stroke || '#ffffff'), halo: d.tag.halo, align: 'center' });
    }
  }
  // one laser across two ions: tie the pair together, as the SVG does
  var nLink = 0, ops = (LAST.f.acts && LAST.f.acts.length) ? LAST.f.acts : (LAST.f.pairs || []), rad = {};
  if (LAST.f.type === 'gate') {
    for (i = 0; i < n; i++) rad[list[i].ion] = list[i].r;
    for (i = 0; i < ops.length; i++) {
      if (ops[i].length > 1 && at[ops[i][0]] && at[ops[i][1]] && nLink < R.ionCap) {
        strokeBetween(R.mLink, nLink, at[ops[i][0]], at[ops[i][1]], Math.max(1.3, (rad[ops[i][0]] || 1) * 0.55));
        R.mLink.setColorAt(nLink, COL.set(C.beam_two || '#c2308a')); nLink++;
      }
    }
  }
  // the sites in play
  var nHalo = 0, sites = LAST.f.sites || [];
  for (i = 0; i < sites.length && nHalo < R.ionCap; i++) {
    var sn = nodeById[sites[i]]; if (!sn) continue;
    var hp = place3(px(sn), py(sn), sn.z || 0, sn.z || 0, up, S.fold);
    M4.compose(V3.set(hp[0], hp[1], hp[2]), Q4.identity(), SC.set(L.r_active || 1, L.r_active || 1, 1));
    R.mHalo.setMatrixAt(nHalo, M4); R.mHalo.setColorAt(nHalo, COL.set(C.active || '#f6c34a')); nHalo++;
  }
  R.mRing.count = n; R.mIon.count = n; R.mWell.count = nWell; R.mSpot.count = nSpot; R.mBeam.count = nBeam;
  R.mLink.count = nLink; R.mHalo.count = nHalo;
  MOVING.forEach(function (key) {
    R[key].instanceMatrix.needsUpdate = true; R[key].instanceColor.needsUpdate = true;
  });
  // the electrodes this frame lights under the ions it moves: the flat stage's own, read off it
  var hot = (typeof lastHot !== 'undefined' && lastHot) ? lastHot : [], nPeak = 0, nRamp = 0;
  growPads(hot.length);
  for (i = 0; i < hot.length; i++) {
    var q = hot[i], e = q.el; if (!e || !e.getAttribute) continue;
    var pw = +e.getAttribute('width'), ph = +e.getAttribute('height');
    var turn = /rotate\(\s*(-?[\d.eE+-]+)/.exec(e.getAttribute('transform') || '');
    var kq = layerAt(q.cx, q.cy), pp = place3(q.cx, q.cy, kq, kq, up, S.fold);
    if (!(pw > 0 && ph > 0)) continue;
    Q4.setFromAxisAngle(ZAX, -(turn ? +turn[1] : 0) * Math.PI / 180);
    M4.compose(V3.set(pp[0], pp[1], pp[2]), Q4, SC.set(pw, ph, 1));
    if (q._lit === 2) R.mPadPeak.setMatrixAt(nPeak++, M4); else R.mPadRamp.setMatrixAt(nRamp++, M4);
  }
  R.mPadPeak.count = nPeak; R.mPadRamp.count = nRamp;
  R.mPadPeak.instanceMatrix.needsUpdate = true; R.mPadRamp.instanceMatrix.needsUpdate = true;
  // how full a large trap is: the figure the flat stage writes past the end of its bar
  if (typeof CAPTXT !== 'undefined') {
    for (var id in CAPTXT) {
      var ct = CAPTXT[id], cn = nodeById[id];
      if (!ct || !cn || !ct.getAttribute || ct.getAttribute('display') === 'none') continue;
      if (S.only >= 0 && (cn.z || 0) !== S.only) continue;
      tags.push({ text: ct.textContent, at: place3(+ct.getAttribute('x'), +ct.getAttribute('y'), cn.z || 0, cn.z || 0, up, S.fold),
                  size: +ct.getAttribute('font-size'), ink: ct.getAttribute('fill') || '#1f2937', halo: true, align: 'left' });
    }
  }
  var over = [];
  if (EXT.tags) {
    EXT.tags(function (t) {
      var z = t.z || 0;
      if (S.only >= 0 && z !== S.only) return;
      over.push({ text: String(t.text), at: place3(t.x, t.y, z, z, up, S.fold), px: t.px || 12, size: 0,
                  ink: t.ink || (C.ink || '#1f2937'), halo: true, align: 'center', over: true, keep: !!t.keep });
    });
  }
  R.ionList = list; R.ionAt = at; R.tags = tags; R.over = over;
  kick();
}

// --------------------------------------------------------------------- camera and loop
function resize() {
  if (!R) return;
  var w = R.host.clientWidth || 800, h = R.host.clientHeight || 500;
  R.renderer.setSize(w, h, false);
  R.camera.aspect = w / h; R.camera.updateProjectionMatrix();
  R.dirty = true;
}
// the stack's centre and the radius of a sphere that holds it
function extent() {
  var b = bounds(true), n = panels().length, top = (n - 1) * layerGap();
  var cx = (b.x0 + b.x1) / 2, cy = -(b.y0 + b.y1) / 2, cz = top / 2;
  var rx = (b.x1 - b.x0) / 2, ry = (b.y1 - b.y0) / 2, rz = top / 2 + 2 * (L.g || 1);
  return { c: [cx, cy, cz], r: Math.sqrt(rx * rx + ry * ry + rz * rz) + 1.5 * (L.g || 1) };
}
// How far off the eye stands, looking along -d at the stack's centre, for every corner of
// the stack to be in the picture: the nearest that keeps the eight corners of its box (the
// layers' frames, from the lowest layer to the highest) inside the middle of the stage, clear
// of the step's card above and the stage's own bar below.  A sphere round the stack was the
// measure once, and a stack of flat layers fills little of its sphere.
function fitDistance(c, d) {
  var b = bounds(true), top = (panels().length - 1) * layerGap(), m = 0.9 * (L.g || 1);
  var tv = Math.tan(R.camera.fov * Math.PI / 360), th = tv * R.camera.aspect;
  // the eye's own axes: f the way it looks, r to its right, u up the picture (z is up)
  var f = [-d[0], -d[1], -d[2]];
  var r = [f[1], -f[0], 0], rl = Math.sqrt(r[0] * r[0] + r[1] * r[1]) || 1; r = [r[0] / rl, r[1] / rl, 0];
  var u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
  var xs = [b.x0 - m, b.x1 + m], ys = [-(b.y0 - m), -(b.y1 + m)], zs = [0, top], dist = 0;
  for (var i = 0; i < 2; i++) for (var j = 0; j < 2; j++) for (var k = 0; k < 2; k++) {
    var q = [xs[i] - c[0], ys[j] - c[1], zs[k] - c[2]];
    var x = q[0] * r[0] + q[1] * r[1] + q[2] * r[2], y = q[0] * u[0] + q[1] * u[1] + q[2] * u[2],
        z = q[0] * f[0] + q[1] * f[1] + q[2] * f[2];
    dist = Math.max(dist, Math.abs(x) / (0.94 * th) - z, Math.abs(y) / (0.74 * tv) - z);
  }
  return dist;
}
// the corner view looks down on the layers more than along them: a layer is a flat picture,
// and seen from low down a flat picture is a line
var DIRS = { corner: [-0.36, -0.62, 0.78], top: [0, -0.0015, 1], front: [0, -1, 0.34] };
function pose(kind) {
  var e = extent(), d = DIRS[kind] || DIRS.corner;
  var len = Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
  d = [d[0] / len, d[1] / len, d[2] / len];
  var dist = fitDistance(e.c, d);
  return { t: e.c, p: [e.c[0] + d[0] * dist, e.c[1] + d[1] * dist, e.c[2] + d[2] * dist] };
}
// the pose from which the flat scene looks exactly as the SVG does: straight down on the
// part of the picture the viewBox shows
function svgPose() {
  var vb = (globalThis.VIEW && VIEW.vb) ? VIEW.vb() : { x: 0, y: 0, w: L.W, h: L.H };
  var w = R.host.clientWidth || 800, h = R.host.clientHeight || 500;
  var scale = Math.min(w / vb.w, h / vb.h), seen = h / scale;          // `meet`: letterboxed
  var half = R.camera.fov * Math.PI / 360, dist = (seen / 2) / Math.tan(half);
  var t = [vb.x + vb.w / 2, -(vb.y + vb.h / 2), 0];
  return { t: t, p: [t[0], t[1] - dist * 0.0015, t[2] + dist] };
}
function setPose(po) {
  R.camera.position.set(po.p[0], po.p[1], po.p[2]);
  R.controls.target.set(po.t[0], po.t[1], po.t[2]);
  R.camera.near = Math.max(0.5, extent().r / 400); R.camera.far = extent().r * 60;
  R.camera.updateProjectionMatrix();
  R.controls.update(); R.dirty = true;
}
function mix(a, b, e) { return [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e]; }
function still() {
  try { return !!(globalThis.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches); }
  catch (e) { return false; }
}
// move the camera from where it is to a pose, and the layers from one fold to another
function animate(to, fold, ms, done) {
  var from = { p: [R.camera.position.x, R.camera.position.y, R.camera.position.z],
               t: [R.controls.target.x, R.controls.target.y, R.controls.target.z] };
  var f0 = S.fold;
  if (still() || !(ms > 0)) { S.fold = fold; layoutLayers(); refresh(); setPose(to); if (done) done(); kick(); return; }
  R.anim = { t0: performance.now(), ms: ms, step: function (x) {
    var e = x * x * (3 - 2 * x);
    S.fold = f0 + (fold - f0) * e; layoutLayers(); refresh();
    setPose({ p: mix(from.p, to.p, e), t: mix(from.t, to.t, e) });
  }, done: done };
  kick();
}
function refresh() { if (LAST) frame(LAST.live, LAST.flying, LAST.f, LAST.stt); }
function view(kind, smooth) {
  if (!R) return;
  if (smooth) animate(pose(kind), 1, 450); else { setPose(pose(kind)); kick(); }
}

// THE EYE'S OWN VERBS: what a held key does while the page is presented (js/present.js).
// Each is callable without an Event, as the flat stage's zoom is, so a harness can call it.
// `move` goes across the machine, by fractions of what is in view: forward is the way the eye
// looks, laid flat on the layers, so from straight above it is the top of the picture.
// `orbit` turns the eye about the point it looks at (radians: round the machine, and up over
// it), never under the lowest layer.  `dolly` brings the eye nearer (k < 1) or takes it back.
function eye() {
  var p = R.camera.position, t = R.controls.target;
  var d = [p.x - t.x, p.y - t.y, p.z - t.z];
  return { t: [t.x, t.y, t.z], d: d, dist: Math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) || 1 };
}
function eyeTo(t, d) {
  R.controls.target.set(t[0], t[1], t[2]);
  R.camera.position.set(t[0] + d[0], t[1] + d[1], t[2] + d[2]);
  R.controls.update(); R.dirty = true; kick();
  return camera();
}
function move(right, forward) {
  if (!R || R.anim) return null;
  var e = eye(), fx = -e.d[0], fy = -e.d[1], fl = Math.sqrt(fx * fx + fy * fy);
  if (fl < 1e-9 * e.dist) { fx = 0; fy = 1; fl = 1; }
  fx /= fl; fy /= fl;
  var seen = 2 * e.dist * Math.tan(R.camera.fov * Math.PI / 360);
  var dx = (fy * right + fx * forward) * seen, dy = (-fx * right + fy * forward) * seen;
  return eyeTo([e.t[0] + dx, e.t[1] + dy, e.t[2]], e.d);
}
function orbit(round, over) {
  if (!R || R.anim) return null;
  var e = eye(), az = Math.atan2(e.d[1], e.d[0]) + (round || 0);
  var el = Math.asin(Math.max(-1, Math.min(1, e.d[2] / e.dist))) + (over || 0);
  el = Math.max(0.03, Math.min(Math.PI / 2 - 0.0015, el));
  return eyeTo(e.t, [e.dist * Math.cos(el) * Math.cos(az), e.dist * Math.cos(el) * Math.sin(az), e.dist * Math.sin(el)]);
}
function dolly(k) {
  if (!R || R.anim || !(k > 0)) return null;
  var e = eye(), r = extent().r, dist = Math.max(r / 150, Math.min(r * 40, e.dist * k)), s = dist / e.dist;
  return eyeTo(e.t, [e.d[0] * s, e.d[1] * s, e.d[2] * s]);
}
// where the eye is and what it looks at, as one value a caller can put back
function camera() {
  if (!R) return null;
  var p = R.camera.position, t = R.controls.target;
  return { p: [p.x, p.y, p.z], t: [t.x, t.y, t.z] };
}

function kick() {
  if (!R || R.raf) return;
  R.raf = requestAnimationFrame(tick);
}
function tick(now) {
  if (!R) return;
  R.raf = 0;
  var busy = false;
  if (R.anim) {
    var x = Math.min(1, (now - R.anim.t0) / R.anim.ms);
    R.anim.step(x); busy = true;
    if (x >= 1) { var d = R.anim.done; R.anim = null; if (d) d(); }
  }
  if (R && R.controls.update()) busy = true;            // true while damping still moves it
  if (!R) return;
  R.renderer.render(R.scene, R.camera);
  R.frames = (R.frames || 0) + 1;
  placeLabels();
  writeTags();
  R.dirty = false;
  var eyeNow = R.camera.matrixWorld.elements.join(' ') + S.only + ' ' + S.spacing;
  if (eyeNow !== R.eyeWas) { R.eyeWas = eyeNow; R.movedAt = performance.now(); sharpenSoon(); farFrom(); }
  if (busy) kick();                                     // otherwise the loop stops here
}

function project(p) {
  V3.set(p[0], p[1], p[2]).project(R.camera);
  var w = R.host.clientWidth || 1, h = R.host.clientHeight || 1;
  return [(V3.x + 1) / 2 * w, (1 - V3.y) / 2 * h, V3.z];
}
function placeLabels() {
  var D = R.desc;
  for (var i = 0; i < R.labels.length; i++) {
    var tag = R.labels[i], lay = D.layers[tag._k];
    var g = R.groups[tag._k].position;
    var s = project([lay.x0 + g.x - 0.9 * (L.g || 1), -(lay.y1) + g.y - 0.9 * (L.g || 1), g.z]);
    tag.style.left = s[0] + 'px'; tag.style.top = s[1] + 'px';
    tag.style.opacity = String(Math.min(1, Math.max(0, S.fold * 1.4 - 0.2)) * ((S.only >= 0 && S.only !== tag._k) ? 0.35 : 1));
  }
}
// THE LABELS OF THE FLAT STAGE, where the camera puts them: the same words, in the same
// ink on the same white edge, at the size the drawing gives them seen from this far.  They
// face the reader, as writing must; one too small to read is left out, as the flat stage
// leaves its labels out when zoomed away.
function writeTags() {
  var cv = R.text; if (!cv || !cv.getContext) return;
  var w = R.host.clientWidth || 1, h = R.host.clientHeight || 1, dpr = Math.min(globalThis.devicePixelRatio || 1, 2);
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  var cx = cv.getContext('2d'); if (!cx) return;
  cx.setTransform(dpr, 0, 0, dpr, 0, 0); cx.clearRect(0, 0, w, h);
  // the frame's own labels, left out where there are too many to read, and then the words
  // another script wrote over it, which keep their size on the screen
  var tags = R.tags || [];
  if (tags.length > 4000) tags = [];
  if (R.over && R.over.length) tags = tags.concat(R.over);
  if (!tags.length) return;
  var k = (h / 2) / Math.tan(R.camera.fov * Math.PI / 360);
  cx.textBaseline = 'middle'; cx.lineJoin = 'round';
  var written = [];     // where the words of another script stand, so that a later one gives way
  for (var i = 0; i < tags.length; i++) {
    var t = tags[i];
    V3.set(t.at[0], t.at[1], t.at[2]).applyMatrix4(R.camera.matrixWorldInverse);
    var depth = -V3.z; if (!(depth > 0)) continue;
    var size = t.px ? t.px : t.size * k / depth; if (!(size >= 5.5)) continue;
    var s = project(t.at);
    if (s[0] < -40 || s[1] < -20 || s[0] > w + 40 || s[1] > h + 20) continue;
    cx.font = '700 ' + size.toFixed(1) + 'px ' + (R.font || 'sans-serif');
    cx.textAlign = t.align;
    if (t.over) {
      var tw = (cx.measureText ? cx.measureText(t.text).width : t.text.length * 0.6 * size) / 2 + 2, th = 0.62 * size;
      var covered = false;
      for (var j = 0; j < written.length && !covered; j++) {
        var o = written[j];
        covered = s[0] - tw < o[2] && s[0] + tw > o[0] && s[1] - th < o[3] && s[1] + th > o[1];
      }
      if (covered && !t.keep) continue;
      written.push([s[0] - tw, s[1] - th, s[0] + tw, s[1] + th]);
    }
    if (t.halo) { cx.lineWidth = size * 0.28; cx.strokeStyle = '#ffffff'; cx.strokeText(t.text, s[0], s[1]); }
    cx.fillStyle = t.ink; cx.fillText(t.text, s[0], s[1]);
  }
}

// which ion is under the pointer
var RAY = T ? new T.Raycaster() : null, PT = T ? new T.Vector2() : null;
function tip(text, x, y) {
  var el = document.getElementById('s3tip'); if (!el) return;
  if (!text) { el.style.display = 'none'; return; }
  el.textContent = text; el.style.display = 'block'; el.style.left = (x + 14) + 'px'; el.style.top = (y + 12) + 'px';
}
// the point of each layer's picture under the pointer, nearest the eye first: where the ray
// from the eye meets the layer's plane, in the flat stage's own coordinates (the inverse of
// `place3`), kept when it lies inside the layer's picture
function pointed() {
  var P = panels(), o = RAY.ray.origin, d = RAY.ray.direction, out = [], k;
  if (!d.z) return out;
  for (k = 0; k < R.groups.length; k++) {
    var f = R.rects[k]; if (!f) continue;
    if (S.only >= 0 && S.only !== k) continue;
    var g = R.groups[k].position, t = (g.z - o.z) / d.z; if (!(t > 0)) continue;
    var p = P[k] || P[0], x = o.x + t * d.x + p.x * S.fold, y = -(o.y + t * d.y) + p.y * S.fold;
    if (x >= f.x && x <= f.x + f.w && y >= f.y && y <= f.y + f.h) out.push({ t: t, x: x, y: y, k: k });
  }
  out.sort(function (a, b) { return a.t - b.t; });
  return out;
}
function hover(e) {
  if (!R || !R.mRing || R.anim) return;
  var b = R.renderer.domElement.getBoundingClientRect();
  PT.set((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1);
  RAY.setFromCamera(PT, R.camera);
  if (EXT.point) {
    var at = pointed(), took = false;
    for (var i = 0; i < at.length && !took; i++) took = !!EXT.point(at[i].x, at[i].y, at[i].k);
    if (!took) EXT.point(null);
  }
  if (R.mRing.count > 20000) return;
  var hit = RAY.intersectObject(R.mRing, false)[0];
  if (hit && R.ionList && R.ionList[hit.instanceId]) {
    var d = R.ionList[hit.instanceId], where = LAST.stt.pos[d.ion];
    tip(d.ion + (d.riser ? ' · on a riser' : (d.fly ? ' · moving' : '')) + (where ? ' · ' + where : '') +
        (panels().length > 1 ? ' · layer ' + layerName(Math.round(d.zf)) : ''), e.clientX - b.left, e.clientY - b.top);
  } else tip(null);
}

// ------------------------------------------------------------------- the switch itself
function mark() {
  var c = document.getElementById('canvas'), b = document.getElementById('t3d'), h = document.getElementById('stage3d');
  if (c) { if (S.on) c.setAttribute('data-3d', '1'); else c.removeAttribute('data-3d'); }
  if (h) { if (S.on) h.setAttribute('data-on', '1'); else h.removeAttribute('data-on'); }
  if (b) { b.setAttribute('aria-pressed', S.on ? 'true' : 'false'); b.className = S.on ? 'tgl on' : 'tgl'; }
}
function on() {
  if (S.on) return true;
  if (!available() || !start()) { mark(); return false; }
  S.on = true; S.fold = 0; mark();
  resize(); layoutLayers();
  // the page drew its first frame before this script existed: ask it for one now, so the
  // ions are on the stage the moment it opens
  if (LAST) refresh(); else if (typeof draw === 'function') draw();
  // open on the SVG's own picture, then turn it into the stack: the reader sees which
  // panel became which layer
  setPose(svgPose());
  animate(pose('corner'), 1, 850);
  return true;
}
function off(now) {
  if (!S.on) return;
  var finish = function () { S.on = false; stop(); mark(); };
  if (now || !R) { finish(); return; }
  animate(svgPose(), 0, 420, finish);
}
function toggle() { if (S.on) off(false); else on(); return S.on; }

function wire() {
  if (typeof document === 'undefined' || !document.getElementById) return;
  var b = document.getElementById('t3d'), host = document.getElementById('stage3d');
  if (!b || !host) return;
  if (!available()) { b.disabled = true; b.title = 'the 3D stage cannot be shown: ' + S.why; return; }
  b.onclick = function () { if (!toggle() && !S.on && S.why) { b.disabled = true; b.title = 'the 3D stage cannot be shown: ' + S.why; } };
  var q = function (id) { return document.getElementById(id); };
  if (q('s3top')) q('s3top').onclick = function () { view('top', true); };
  if (q('s3corner')) q('s3corner').onclick = function () { view('corner', true); };
  if (q('s3front')) q('s3front').onclick = function () { view('front', true); };
  if (q('s3gap')) q('s3gap').oninput = function () { S.spacing = Number(this.value) || 1; layoutLayers(); refresh(); };
  var sel = q('s3only');
  if (sel) {
    var n = panels().length;
    if (n < 2) {
      // one layer: nothing to space and nothing to pick
      if (q('s3layers')) q('s3layers').style.display = 'none';
      if (q('s3gap') && q('s3gap').parentNode) q('s3gap').parentNode.style.display = 'none';
    } else {
      if (q('s3note')) q('s3note').textContent = 'Layer spacing is not to scale. ' + q('s3note').textContent;
      for (var k = 0; k < n; k++) { var o = document.createElement('option'); o.value = String(k); o.textContent = 'layer ' + layerName(k); sel.appendChild(o); }
      sel.onchange = function () { S.only = Number(this.value); layoutLayers(); refresh(); };
    }
  }
  if (q('s3png')) q('s3png').onclick = function () {
    if (!R) return;
    R.renderer.render(R.scene, R.camera);                 // the buffer is only valid this tick
    writeTags();
    var a = document.createElement('a'), shot = R.renderer.domElement;
    try {                                                 // the picture with its labels on it
      var both = document.createElement('canvas'); both.width = shot.width; both.height = shot.height;
      var cx = both.getContext('2d');
      cx.drawImage(shot, 0, 0); cx.drawImage(R.text, 0, 0, both.width, both.height);
      shot = both;
    } catch (e) { shot = R.renderer.domElement; }
    a.download = ((typeof A !== 'undefined' && A.name) || 'machine') + '-3d.png';
    a.href = shot.toDataURL('image/png'); a.click();
  };
}

globalThis.STAGE3D = {
  // the switch
  available: available, on: on, off: off, toggle: toggle, isOn: function () { return S.on; },
  why: function () { return S.why; },
  // what the page calls
  frame: frame, rebuild: function () { if (R) { buildStatic3(); kick(); } },
  // what another script of the page adds: {under, tags, point} (see EXT)
  ext: EXT,
  view: view, wire: wire,
  // the eye's own verbs (the Present mode's keys): across the machine, round it, nearer
  move: move, orbit: orbit, dolly: dolly, camera: camera,
  setCamera: function (po) { if (!R || !po) return null; R.anim = null; setPose(po); kick(); return camera(); },
  // the pure half, for the tests and for anything that wants the scene as data
  describe: describe, ions: ions, positions: positions, place3: place3, panels: panels,
  // the frame `draw()` last handed over: {live, flying, f, stt}, or null before the first
  last: function () { return LAST; },
  layerGap: layerGap, lift: lift,
  state: function () { return { on: S.on, fold: S.fold, spacing: S.spacing, only: S.only,
                                context: !!R, frames: R ? (R.frames || 0) : 0,
                                calls: R ? R.renderer.info.render.calls : 0,
                                // how many layers carry the flat stage's own picture
                                painted: R ? R.mats.filter(function (m) { return m.some(function (x) { return x.userData.sheet; }); }).length : 0,
                                animating: !!(R && R.anim) }; },
  setFold: function (f) { S.fold = f; if (R) { layoutLayers(); refresh(); } },
  setSpacing: function (v) { S.spacing = v; if (R) { layoutLayers(); refresh(); } },
  setOnly: function (k) { S.only = k; if (R) { layoutLayers(); refresh(); } }
};
})();
