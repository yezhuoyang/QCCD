// qccd/viz/engine.js -- THE CLIENT-SIDE ENGINE.  One file, no build step, no bundler.
//
// WHAT THIS IS
// ------------
// A mirror, in JavaScript, of the parts of the Python toolchain the page must be able to
// re-run *after the user edits the architecture in the browser*: the six geometry
// generators, `compute_layout`, the architecture command interpreter, the hardware
// recount and the re-pricer.  The user asked to edit the machine by dragging on the stage
// and by typing in a side editor, with the picture and the price both updating live and
// client-side.  There is no server and no Pyodide, so the engine has to be here.
//
// WHY THAT IS DANGEROUS, AND WHAT IS DONE ABOUT IT
// ------------------------------------------------
// Layout was deliberately moved OUT of JS into Python (`qccd/viz/layout.py`) so it could
// be tested.  Putting a copy back reintroduces two-implementations-of-one-truth, and this
// codebase has already been bitten hard by exactly that: a JS operand renderer and a
// Python one disagreed, the program filter searched text the user could not see, and
// 3,830 of 3,830 rows came out wrong.
//
// So this file does not ship without `tests/test_engine_parity.py`, which runs BOTH
// implementations over the same multi-thousand-device corpus and diffs every scalar at
// TOLERANCE ZERO -- not 1e-9, zero.  That bar is reachable because `layout.py` was first
// rewritten to use only operations IEEE-754 specifies identically in CPython and V8
// (`+ - * /`, `sqrt`, `min`, `max`, `floor`, `ceil`, comparisons, a total-order sort); see
// the "portable arithmetic" block there and `_hyp` / `_fsum` / `_q` below, which are its
// exact counterparts.  Any epsilon in that test would hide a defect rather than absorb
// noise; needing one is itself the alarm that a non-portable idiom crept back.
//
// THE SAME BYTES SHIP AND ARE TESTED
// ----------------------------------
// `qccd/viz/render.py` inlines this file verbatim at `__ENGINE__`, and `tests/parity.mjs`
// loads it with `new Function(src)()` -- the idiom `tests/census.mjs` already uses on the
// whole page.  `test_engine_parity.py::test_the_page_inlines_this_exact_engine` asserts
// the file's bytes appear byte-for-byte in every emitted page, so "two copies" is
// structurally impossible rather than conventionally avoided.
//
// COST, HONESTLY
// --------------
// It adds tens of KB to a ~760 KB page and replaces a 539-byte `layout` blob.  This is not
// a byte saving.  It buys interactivity: a full re-generate plus re-layout of the shipped
// ring is well under a millisecond in JS against ~21 ms in CPython, so the same algorithm
// on the far side of an IPC would blow a 60 fps frame budget on five of the nine shipped
// devices before the first byte moved.
//
// It must also keep passing `render.py`'s FORBIDDEN scan, which rejects anything that
// could make the page reach the network -- network calls, external script or stylesheet
// references, remote images, CSS imports -- ANYWHERE in the emitted file, including inside
// a comment.  That is deliberate: a scanner that tried to tell a mention from a use would
// be a parser.  So this file names none of those tokens, and page emission fails at build
// time if one appears.  See `FORBIDDEN` in render.py for the list.

'use strict';

var QCCD = (function () {
'use strict';

// =====================================================================================
// 0. PORTABLE ARITHMETIC -- the exact counterparts of layout.py's `_hyp`/`_fsum`/`_q`
// =====================================================================================
//
// Each of these replaces an idiom whose natural JS translation is WRONG.  All three were
// measured against CPython, not reasoned about.

var _P10 = [];
for (var _i10 = 0; _i10 < 13; _i10++) _P10.push(Math.pow(10, _i10));

// `sqrt(dx*dx+dy*dy)`, never `Math.hypot`.  CPython's `math.hypot` and V8's `Math.hypot`
// are both under 1 ulp but miss in OPPOSITE directions, so `Math.hypot` is a strictly
// worse mirror of `math.hypot` than this is.  `*`, `+` and `sqrt` are correctly rounded
// and identically specified by IEEE-754 in both runtimes, so this form is reproducible bit
// for bit.
function _hyp(dx, dy) { return Math.sqrt(dx * dx + dy * dy); }

// Left-to-right accumulation.  CPython >= 3.12 gives the builtin `sum()` Neumaier
// compensation, which NO JS `for` loop reproduces: on a 160-node ring the `_bows` centroid
// came out 128000.0 in Python against 127999.99999999999 here, the collinear tie-break saw
// -0.0 on one side and -1.14e-13 on the other, and one spur bowed INTO the loop it exists
// to route around.  A sign flip, not an ulp.  layout.py uses the same explicit loop.
function _fsum(vals) {
  var a = 0.0;
  for (var i = 0; i < vals.length; i++) a += vals[i];
  return a;
}

// `floor(v*10^nd + 0.5)/10^nd`.  Python's `round()` is half-to-EVEN on the exact binary
// value; `Number(v.toFixed(nd))` is half-away-from-zero and `Math.round` is half-up and
// also disagrees on negatives (`round(-1.5) == -2`, `Math.round(-1.5) == -1`).  Ties are
// reachable and occurred unprompted: `round(24.28125, 4)` is 24.2812 against a toFixed of
// "24.2813", on `sx`, `sy` and `g`.  layout.py quantizes with this same form.
function _q(v, nd) {
  if (nd === undefined || nd === null) return Math.floor(v + 0.5);
  var s = _P10[nd];
  return Math.floor(v * s + 0.5) / s;
}

// Coordinates outside this are refused on ingest, in BOTH languages.  `_hyp` overflows
// above ~1e154 where `hypot` would not; real device coordinates are O(1..1e3), but a drag
// editor accepts whatever a text field contains, and refusing at a boundary nine orders
// clear of the failure is better than returning Infinity from a layout.
var COORD_MAX = 1e6;

function EngineError(msg) {
  var e = Error.call(this, msg);
  this.message = msg; this.name = 'EngineError';
  if (Error.captureStackTrace) Error.captureStackTrace(this, EngineError);
  else this.stack = e.stack;
}
EngineError.prototype = Object.create(Error.prototype);
EngineError.prototype.constructor = EngineError;

function ExpansionError(msg) { EngineError.call(this, msg); this.name = 'ExpansionError'; }
ExpansionError.prototype = Object.create(EngineError.prototype);
ExpansionError.prototype.constructor = ExpansionError;

function EditError(msg, code, method, index) {
  EngineError.call(this, msg);
  this.name = 'EditError'; this.code = code || 'error';
  this.method = method || null; this.index = index === undefined ? null : index;
}
EditError.prototype = Object.create(EngineError.prototype);
EditError.prototype.constructor = EditError;

function _coord(v, what) {
  var f = Number(v);
  if (!isFinite(f)) throw new EngineError(what + ' is not a finite number: ' + v);
  if (Math.abs(f) > COORD_MAX) {
    throw new EngineError(
      what + ' = ' + f + ' is outside +/-1e+06; the layout measures distances as ' +
      'sqrt(dx*dx+dy*dy) so it can be reproduced exactly in the browser, and that form ' +
      'is only exact well inside this range');
  }
  return f;
}

// A total order over [x, y] pairs matching Python's tuple comparison.  `Array.sort()` with
// no comparator is LEXICOGRAPHIC ON STRINGS -- `[0,10,5].sort()` is `[0,10,5]` -- which is
// the single most common way a numeric port goes silently wrong.  Both sorts are stable
// (ES2019+ and CPython), so equal pairs keep declaration order identically.
function _cmpPt(p, q) {
  return p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : p[1] < q[1] ? -1 : p[1] > q[1] ? 1 : 0;
}
function _cmpNum(a, b) { return a < b ? -1 : a > b ? 1 : 0; }
function _cmpStr(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

// =====================================================================================
// 1. pyRepr -- Python's repr() for a number, in JS
// =====================================================================================
//
// The side editor round-trips SOURCE TEXT, and `String(v)` disagrees with `repr(v)` on
// about a tenth of all doubles -- never in the digits, always in the framing.  If this is
// skipped or half-applied, the listing's own emit -> exec -> structural-diff round trip
// reports phantom edits and the user cannot tell a formatting artefact from a real change.
//
//   1.0    -> "1.0"     an integral FLOAT keeps its .0
//   -0.0   -> "-0.0"    String(-0) is "0"
//   1e-7   -> "1e-07"   signed, at least two exponent digits
//   1e-5   -> "1e-05"   Python switches to exponent at decpt <= -4 or > 16;
//   1e16   -> "1e+16"   JS switches at 1e-6 / 1e21
//
// Built on `toExponential()`, which the spec guarantees is the shortest round-tripping
// form -- the same digits CPython's repr picks.
//
// JS has ONE number type and Python has two, and the schema cares (`capacity`, `degree`
// and the degree-curve keys are `{"type": "integer"}`).  So a value that must print as a
// float carries a tag: `PyFloat` boxes it, `pyRepr` unboxes it.  Everything that came out
// of a `.arch.json` float field is boxed at ingest, which is what keeps `length=1.0` from
// re-emitting as `length=1`.
function PyFloat(v) { this.v = Number(v); }
PyFloat.prototype.valueOf = function () { return this.v; };
PyFloat.prototype.toJSON = function () { return this.v; };
function isPyFloat(v) { return v instanceof PyFloat; }
function unbox(v) { return v instanceof PyFloat ? v.v : v; }

function pyRepr(v) {
  if (v instanceof PyFloat) return _pyFloatRepr(v.v);
  if (v === null || v === undefined) return 'None';
  if (typeof v === 'boolean') return v ? 'True' : 'False';
  if (typeof v === 'string') return _pyStrRepr(v);
  if (typeof v === 'number') {
    if (v !== v) return 'nan';
    if (!isFinite(v)) return v > 0 ? 'inf' : '-inf';
    if (Number.isInteger(v) && !Object.is(v, -0)) return String(v);
    return _pyFloatRepr(v);
  }
  if (Array.isArray(v)) return '[' + v.map(pyRepr).join(', ') + ']';
  if (v instanceof Map) {
    var ps = [];
    v.forEach(function (val, k) { ps.push(pyRepr(k) + ': ' + pyRepr(val)); });
    return '{' + ps.join(', ') + '}';
  }
  if (typeof v === 'object') {
    var qs = [];
    for (var k in v) if (Object.prototype.hasOwnProperty.call(v, k)) qs.push(pyRepr(k) + ': ' + pyRepr(v[k]));
    return '{' + qs.join(', ') + '}';
  }
  return String(v);
}

// Python's `repr()` for a string: SINGLE quotes by default, double when the string
// contains a single quote and no double.  This is the form that appears inside Python
// ERROR MESSAGES, and the parity harness diffs error text character for character -- a
// mirror that refuses the same things for differently-worded reasons is a mirror the user
// cannot trust to explain itself.  It is deliberately NOT the same function as `lit`,
// which is the listing emitter's `_lit` and json-dumps a string in DOUBLE quotes.
function _pyStrRepr(s) {
  var q = (s.indexOf("'") >= 0 && s.indexOf('"') < 0) ? '"' : "'";
  var out = q;
  for (var i = 0; i < s.length; i++) {
    var c = s[i], code = s.charCodeAt(i);
    if (c === q || c === '\\') out += '\\' + c;
    else if (c === '\n') out += '\\n';
    else if (c === '\r') out += '\\r';
    else if (c === '\t') out += '\\t';
    else if (code < 0x20 || code === 0x7f) out += '\\x' + ('0' + code.toString(16)).slice(-2);
    else out += c;
  }
  return out + q;
}

// `json.dumps(s, ensure_ascii=False)` -- the listing emitter's `_lit` for strings.  Always
// double quotes on output even though the parser accepts single, which is what lets the
// render(parse(x)) === x byte comparison hold.  The corpus really contains section signs
// and en dashes, so non-ASCII passes through unescaped.
function _pyStr(s) {
  var out = '"';
  for (var i = 0; i < s.length; i++) {
    var c = s[i], code = s.charCodeAt(i);
    if (c === '"') out += '\\"';
    else if (c === '\\') out += '\\\\';
    else if (c === '\n') out += '\\n';
    else if (c === '\r') out += '\\r';
    else if (c === '\t') out += '\\t';
    // `json.dumps` has short forms for these two and the `code < 0x20` fallback below
    // does not, so without them the writer emitted `"A<U+0008>B"` where Python writes
    // `"A\bB"` -- a mismatch on every string carrying a backspace or a form feed.
    else if (c === '\b') out += '\\b';
    else if (c === '\f') out += '\\f';
    else if (code < 0x20) out += '\\u' + ('000' + code.toString(16)).slice(-4);
    else out += c;
  }
  return out + '"';
}

function _pyFloatRepr(x) {
  if (x !== x) return 'nan';
  if (!isFinite(x)) return x > 0 ? 'inf' : '-inf';
  if (Object.is(x, -0)) return '-0.0';
  if (x === 0) return '0.0';
  var neg = x < 0, a = Math.abs(x);
  var es = a.toExponential();
  var m = /^(\d)(?:\.(\d+))?e([+-]\d+)$/.exec(es);
  var digits = m[1] + (m[2] || '');
  var decpt = parseInt(m[3], 10) + 1;   // CPython's decimal point position
  var out;
  if (decpt <= -4 || decpt > 16) {
    // repr(1e-7) is '1e-07', NOT '1.0e-07': a single significant digit carries no
    // fractional part at all in the exponential branch, unlike the fixed one.
    var frac = digits.length > 1 ? '.' + digits.slice(1) : '';
    var e = decpt - 1, sign = e < 0 ? '-' : '+', mag = String(Math.abs(e));
    out = digits[0] + frac + 'e' + sign + (mag.length < 2 ? '0' + mag : mag);
  } else if (decpt <= 0) {
    out = '0.' + _rep('0', -decpt) + digits;
  } else if (decpt >= digits.length) {
    out = digits + _rep('0', decpt - digits.length) + '.0';
  } else {
    out = digits.slice(0, decpt) + '.' + digits.slice(decpt);
  }
  return neg ? '-' + out : out;
}
function _rep(s, n) { var o = ''; for (var i = 0; i < n; i++) o += s; return o; }

// =====================================================================================
// 2. THE LAYOUT MIRROR -- qccd/viz/layout.py, function for function
// =====================================================================================

var W_MAX = 1600.0, W_MIN = 280.0, H_MAX = 900.0, H_MIN = 132.0;
var PAD_A = 2.2, PAD_B = 10.0;
var PITCH_CAP = 72.0, K_ANISO = 12.0, ISO_ASPECT = 2.0;
// theme.GEOMETRY, the one home for the deck's measured shape ratios.  These are ALSO
// shipped in the page payload as `D.layout_consts`, and the parity test asserts the two
// agree, so a constant changed in Python and forgotten here fails BY NAME rather than
// looking like an algorithm difference at the far end of a fixed point.
var GEOM = { ION_D_FRAC: 0.13, ION_D_FRAC_ACTIVE: 0.175,
             RAIL_W_FRAC: 0.083, RUNG_W_FRAC: 0.065 };
var K_ION = GEOM.ION_D_FRAC_ACTIVE + 0.065;
var K_REST = GEOM.ION_D_FRAC;
var R_ION_MAX = 26.0, R_ION_MIN = 3.0;
var _EPS = 1e-9;

// Exact minimum nearest-neighbour distance: x-sweep with the standard early break.
// Coincident points are SKIPPED rather than returning 0 -- two nodes at one position is a
// device-authoring question, and returning 0 would collapse every derived size.  Which is
// also why the editor refuses a drop onto another node outright: `g` would silently get
// measured off the NEXT pair and `2*r_ion < g` would stop meaning what it says.
function minNearestNeighbour(pts) {
  var n = pts.length;
  if (n < 2) return 0.0;
  var order = pts.slice().sort(_cmpPt);
  var best = Infinity;
  for (var a = 0; a < n; a++) {
    var xi = order[a][0], yi = order[a][1];
    for (var b = a + 1; b < n; b++) {
      var dx = order[b][0] - xi;
      if (dx >= best) break;
      var d = _hyp(dx, order[b][1] - yi);
      if (_EPS < d && d < best) best = d;
    }
  }
  return isFinite(best) ? best : 0.0;
}

function _latticeStep(vals) {
  var set = new Set();
  for (var i = 0; i < vals.length; i++) set.add(_q(vals[i], 9));
  var uniq = Array.from(set).sort(_cmpNum);
  if (uniq.length < 2) return 0.0;
  var m = Infinity;
  for (var j = 0; j + 1 < uniq.length; j++) {
    var d = uniq[j + 1] - uniq[j];
    if (d < m) m = d;
  }
  return m;
}

// Above the cap `g` is an APPROXIMATION, and it is only reproducible because the sample is
// a strided slice in NODE DECLARATION ORDER on both sides.  Verified bit-exact at 6,001 /
// 9,000 / 20,000 nodes; keep a >6,000-node case in the parity corpus permanently, because
// any future change to how `render.py` orders `nodes` breaks it silently for large devices
// only.
function _sample(pts, cap) {
  cap = cap === undefined ? 6000 : cap;
  if (pts.length <= cap) return pts;
  var stride = pts.length / cap, out = [];
  for (var i = 0; i < cap; i++) out.push(pts[Math.trunc(i * stride)]);
  return out;
}

// `ts` is `[nm_per_unit_x, nm_per_unit_y]` and turns on TRUE SCALE: `sx:sy` is forced to
// that ratio, so one screen pixel is the same number of nanometres on both axes and an
// angle read off the drawing is the angle the metal actually makes.  Mirrors
// `layout.py::_fit`'s `ts` argument exactly, including the early return.
function _fit(dx, dy, ux, uy, pad, iso, ts) {
  var availW = Math.max(W_MAX - 2 * pad, 80.0);
  var availH = Math.max(H_MAX - 2 * pad, 80.0);
  var sx = dx > _EPS ? availW / dx : Infinity;
  var sy = dy > _EPS ? availH / dy : Infinity;
  if (ux > _EPS) sx = Math.min(sx, PITCH_CAP / ux);
  if (uy > _EPS) sy = Math.min(sy, PITCH_CAP / uy);
  if (!isFinite(sx) && !isFinite(sy)) { sx = PITCH_CAP; sy = PITCH_CAP; }
  else if (!isFinite(sx)) { sx = sy; }
  else if (!isFinite(sy)) { sy = sx; }
  if (ts) {
    // the largest (sx, sy) in the ratio nx:ny that fits inside the pair above
    var kts = Math.min(sx / ts[0], sy / ts[1]);
    return [kts * ts[0], kts * ts[1]];
  }
  if (iso) { var mn = Math.min(sx, sy); sx = mn; sy = mn; }
  else {
    // These two lines are order-INDEPENDENT, which is worth stating because it looks like
    // they would not be: once one clamp binds, the clamped value is K_ANISO times the
    // other, so K_ANISO times IT is K_ANISO^2 times the other and the second clamp can
    // never bind.  Checked over 200,000 random (sx, sy) pairs: zero disagreements.  The
    // parity harness's mutation set therefore does NOT include swapping them -- a mutation
    // that provably changes nothing would be a mutation guard that proves nothing.
    sy = Math.min(sy, K_ANISO * sx);
    sx = Math.min(sx, K_ANISO * sy);
  }
  return [sx, sy];
}

// `int(cap or 0)` in Python -> Math.trunc, which truncates toward zero.  Math.floor would
// differ on a negative capacity, which a side editor can produce.  The PAGE used to
// compute this inline with no truncation at all, and `pad_tiling` was never mirrored at
// all -- the page tiled pads at 0.34*g while layout.pad_tiling derived k from 0.50*g.
// Both are in here now precisely so the parity diff covers the parts that had drifted
// rather than certifying the parts that were already fine.
function siteLength(cap, g) {
  var m = Math.max(1, Math.min(Math.trunc(cap || 0), 6));
  return Math.min(0.88 * g, (0.30 + 0.15 * m) * g);
}

function padTiling(length, g) {
  if (length <= _EPS || g <= _EPS) return [0, 0.0, 0.0];
  var k = Math.max(1, Math.min(12, Math.floor(length / (0.50 * g) + 0.5)));
  var pitch = length / k;
  return [k, pitch, 0.72 * pitch];
}

function _pointSegment(p, a, b) {
  var dx = b[0] - a[0], dy = b[1] - a[1];
  var l2 = dx * dx + dy * dy;
  if (l2 < 1e-18) return [_hyp(p[0] - a[0], p[1] - a[1]), 0.0];
  var u = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2;
  var t = Math.max(0.0, Math.min(1.0, u));
  var qx = a[0] + t * dx, qy = a[1] + t * dy;
  var h = Math.sqrt(l2);
  var nx = -dy / h, ny = dx / h;
  return [_hyp(p[0] - qx, p[1] - qy), (p[0] - a[0]) * nx + (p[1] - a[1]) * ny, u];
}

// Segments that would otherwise be drawn straight THROUGH a node they do not touch.  This
// is the least-exercised surface in the whole layout -- it returns {} for seven of the
// nine shipped devices -- and every divergence worse than 2 ulp the parity harness found
// was in here.  The fuzz and drag buckets of the corpus are what cover it; do not let
// anyone trim the corpus to "the devices we ship".
function _bows(nodes, segments, pos, posOrder, g, pad, clearance, need) {
  if (g <= _EPS || posOrder.length === 0) return {};
  var xs = [], ys = [], i;
  for (i = 0; i < posOrder.length; i++) { xs.push(posOrder[i][0]); ys.push(posOrder[i][1]); }
  var cx = _fsum(xs) / posOrder.length;
  var cy = _fsum(ys) / posOrder.length;
  var amount = Math.min(0.9 * g, Math.max(need, pad - clearance));
  // Only a node within 0.55 g of a rail can bend it, so a rail looks at the nodes drawn in
  // the cells of a grid its box (that much wider, and a hair more) touches -- in declaration
  // order, because the first strict minimum wins.  `layout.py::_bows` does the same.
  var clear = 0.55 * g, reach = clear * 1.001 + 1e-9, cells = new Map(), all = [], k, key, p;
  for (k = 0; k < nodes.length; k++) {
    all.push(k);
    p = pos.get(nodes[k].id);
    if (p === undefined) continue;
    key = Math.floor(p[0] / g) + ',' + Math.floor(p[1] / g);
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(k);
  }
  var out = {};
  for (var si = 0; si < segments.length; si++) {
    var s = segments[si], sid = s.id;
    var a = pos.get(s.a), b = pos.get(s.b);
    if (sid === undefined || sid === null || a === undefined || b === undefined) continue;
    if (_hyp(b[0] - a[0], b[1] - a[1]) <= _EPS) continue;
    var c0 = Math.floor((Math.min(a[0], b[0]) - reach) / g), c1 = Math.floor((Math.max(a[0], b[0]) + reach) / g);
    var r0 = Math.floor((Math.min(a[1], b[1]) - reach) / g), r1 = Math.floor((Math.max(a[1], b[1]) + reach) / g);
    var near = all;                              // a rail across the whole drawing: read them all
    if ((c1 - c0 + 1) * (r1 - r0 + 1) <= nodes.length) {
      near = [];
      for (var c = c0; c <= c1; c++) for (var r = r0; r <= r1; r++) {
        var here = cells.get(c + ',' + r);
        if (here) for (k = 0; k < here.length; k++) near.push(here[k]);
      }
      near.sort(function (x, y) { return x - y; });
    }
    var worst = null;
    for (var ni = 0; ni < near.length; ni++) {
      var n = nodes[near[ni]];
      if (n.id === s.a || n.id === s.b) continue;
      var r = _pointSegment(pos.get(n.id), a, b);
      // only a node the rail would run THROUGH bends it (Python: `u <= 1e-6 or u >= 1 - 1e-6`)
      if (r[2] <= 1e-6 || r[2] >= 1.0 - 1e-6) continue;
      // strict `<`: the winner is the FIRST strict minimum in node DECLARATION order,
      // exactly as Python's `worst is None or d < worst[0]`.  Comparing sets, or sorting
      // the candidates, would pass a device that then lays out differently.
      if (r[0] < clear && (worst === null || r[0] < worst[0])) worst = r;
    }
    if (worst === null) continue;
    var sign;
    if (Math.abs(worst[1]) > 1e-6) {
      sign = worst[1] > 0 ? -1.0 : 1.0;
    } else {
      var h = _hyp(b[0] - a[0], b[1] - a[1]);
      var nx = -(b[1] - a[1]) / h, ny = (b[0] - a[0]) / h;
      var mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
      sign = ((mx - cx) * nx + (my - cy) * ny) >= 0 ? 1.0 : -1.0;
    }
    out[String(sid)] = _q(sign * amount, 3);
  }
  return out;
}

// `compute_layout(nodes, segments)` -- 39 scalars plus `bows`.  `{raw: true}` skips the
// output quantizer; the parity test diffs BOTH modes, because quantization masked 3,539 of
// 3,569 real divergences in the measured run and a round-only harness would have shrugged
// at 99% of the drift.
var TRUE_G_UNITS = 1.0;              // layout.py TRUE_G_UNITS
function computeLayout(nodes, segments, opts) {
  segments = segments || [];
  var raw = !!(opts && opts.raw);
  var R = raw ? function (v) { return v; } : _q;
  // TRUE SCALE, or not -- `layout.py`'s `true_scale` / `unit_nm` pair, same refusal rule:
  // a non-positive or non-finite nm-per-unit cannot mean anything, so it is ignored and
  // `true_scale` comes back false rather than the page claiming a scale it did not get.
  // A HELD VIEW -- `layout.py`'s `hold`, same refusal rule.  `(sx, sy, ox, oy)` the
  // caller insists on: the fit is not recomputed, so an edit cannot move what is already
  // on the screen.  Everything else still derives from the held scale.
  var hd = null;
  if (opts && opts.hold) {
    var hsx = Number(opts.hold[0]), hsy = Number(opts.hold[1]);
    var hox = Number(opts.hold[2]), hoy = Number(opts.hold[3]);
    if (isFinite(hsx) && isFinite(hsy) && isFinite(hox) && isFinite(hoy) &&
        hsx > 0.0 && hsy > 0.0) hd = [hsx, hsy, hox, hoy];
  }
  var ts = null;
  if (opts && opts.true_scale && opts.unit_nm) {
    var tsx = Number(opts.unit_nm[0]), tsy = Number(opts.unit_nm[1]);
    if (isFinite(tsx) && isFinite(tsy) && tsx > 0.0 && tsy > 0.0) ts = [tsx, tsy];
  }
  var pts = [], i;
  for (i = 0; i < nodes.length; i++) {
    var nd = nodes[i];
    var lbl = nd.id === undefined ? '?' : nd.id;
    pts.push([_coord(nd.x, 'node ' + lbl + ' x'), _coord(nd.y, 'node ' + lbl + ' y')]);
  }
  if (pts.length === 0) pts = [[0.0, 0.0]];
  var x0 = pts[0][0], x1 = pts[0][0], y0 = pts[0][1], y1 = pts[0][1];
  for (i = 1; i < pts.length; i++) {
    if (pts[i][0] < x0) x0 = pts[i][0];
    if (pts[i][0] > x1) x1 = pts[i][0];
    if (pts[i][1] < y0) y0 = pts[i][1];
    if (pts[i][1] > y1) y1 = pts[i][1];
  }
  var dx = x1 - x0, dy = y1 - y0;
  var xsOnly = [], ysOnly = [];
  for (i = 0; i < pts.length; i++) { xsOnly.push(pts[i][0]); ysOnly.push(pts[i][1]); }
  var ux = _latticeStep(xsOnly), uy = _latticeStep(ysOnly);
  var sample = _sample(pts);
  var gd = minNearestNeighbour(sample);
  if (gd <= _EPS) gd = Math.max(dx, dy) || 1.0;

  var axisAligned = true;
  var byId = new Map();
  for (i = 0; i < nodes.length; i++) byId.set(nodes[i].id, [Number(nodes[i].x), Number(nodes[i].y)]);
  for (i = 0; i < segments.length; i++) {
    var pa = byId.get(segments[i].a), pb = byId.get(segments[i].b);
    if (pa === undefined || pb === undefined) continue;
    if (Math.abs(pa[0] - pb[0]) > _EPS && Math.abs(pa[1] - pb[1]) > _EPS) {
      axisAligned = false; break;
    }
  }
  // `1/ISO_ASPECT <= dx/dy <= ISO_ASPECT` written out.  A chained comparison in JS parses
  // as `(0.5 <= r) <= 2`, a boolean coerced to 0/1, which is ALWAYS TRUE.  Silent.
  // Python short-circuits before evaluating `dx/dy`, so the guards come first here too.
  var ratio = dx / dy;
  var iso = (!axisAligned) || dy <= _EPS || dx <= _EPS ||
            ((1.0 / ISO_ASPECT) <= ratio && ratio <= ISO_ASPECT);

  var pad = 24.0, sx = 0.0, sy = 0.0, g = 0.0, f;
  // FIVE passes then one final refit.  Do NOT add a convergence early-exit: it is five
  // passes plus a refit, and any early break changes `pad`.
  for (var it = 0; it < 5; it++) {
    if (hd) { sx = hd[0]; sy = hd[1]; } else { f = _fit(dx, dy, ux, uy, pad, iso, ts); sx = f[0]; sy = f[1]; }
    g = minNearestNeighbour(_scale(sample, sx, sy));
    if (g <= _EPS) g = gd * Math.max(sx, sy);
    g = _trueCap(g, sx, sy, ts);
    var r0 = Math.min(R_ION_MAX, Math.max(Math.min(R_ION_MIN, 0.45 * g), K_ION * g));
    var r1 = Math.min(r0, Math.max(Math.min(1.6, 0.30 * g), K_REST * g));
    var bowNeed = r0 + r1 + 3.0;
    var padNeed = Math.max(0.30 * g + 0.10 * g, r0) + bowNeed;
    pad = Math.ceil(Math.max(PAD_A * r0 + PAD_B, padNeed));
  }
  if (hd) { sx = hd[0]; sy = hd[1]; } else { f = _fit(dx, dy, ux, uy, pad, iso, ts); sx = f[0]; sy = f[1]; }
  g = minNearestNeighbour(_scale(sample, sx, sy));
  if (g <= _EPS) g = gd * Math.max(sx, sy);
  g = _trueCap(g, sx, sy, ts);

  // a held view may be of a drawing made larger (`_fullSize`): its box is the drawing's own
  var w = _q(dx * sx + 2 * pad), h = _q(dy * sy + 2 * pad);
  var W = hd && w > 2 * W_MAX ? Math.max(W_MIN, w) : Math.min(W_MAX, Math.max(W_MIN, w));
  var H = hd && h > 2 * H_MAX ? Math.max(H_MIN, h) : Math.min(H_MAX, Math.max(H_MIN, h));
  var ox, oy;
  if (hd) { ox = hd[2]; oy = hd[3]; }
  else { ox = (W - dx * sx) / 2.0 - x0 * sx; oy = (H - dy * sy) / 2.0 - y0 * sy; }

  var rIon = Math.min(R_ION_MAX, Math.max(Math.min(R_ION_MIN, 0.45 * g), K_ION * g));
  var rRest = Math.min(rIon, Math.max(Math.min(1.6, 0.30 * g), K_REST * g));
  // `pos` is a Map, never a plain object: JS object keys that look like integers reorder
  // to ascending numeric, and `pos.values()` order is the centroid's summation order and
  // the `_bows` tie-break.
  var pos = new Map(), posOrder = [], seen = [];
  for (i = 0; i < nodes.length; i++) {
    var nn = nodes[i];
    var p = [ox + Number(nn.x) * sx, oy + Number(nn.y) * sy];
    if (pos.has(nn.id)) { posOrder[seen.indexOf(nn.id)] = p; }
    else { seen.push(nn.id); posOrder.push(p); }
    pos.set(nn.id, p);
  }

  var lay = {
    sx: R(sx, 4), sy: R(sy, 4),
    ox: R(ox, 4), oy: R(oy, 4),
    x0: x0, y0: y0, x1: x1, y1: y1,
    W: Math.trunc(W), H: Math.trunc(H), pad: Math.trunc(pad),
    wide: !!(H > 0 && W / H >= 3.0),
    g: R(g, 4), gd: R(gd, 6),
    ux: R(ux, 6), uy: R(uy, 6),
    iso: !!iso, axis_aligned: !!axisAligned,
    true_scale: !!ts,
    n: nodes.length
  };
  _marks(lay, g, R);
  lay.bows = _bows(nodes, segments, pos, posOrder, g, pad,
                   Math.max(rIon, 0.30 * g + 0.10 * g) + 2.0,
                   rIon + rRest + 3.0);
  return hd ? lay : _fullSize(lay, R);      // an edit never moves what is on the screen
}

// every mark of the stage, from `g`: `layout.py::_marks`
function _marks(lay, g, R) {
  var rIon = Math.min(R_ION_MAX, Math.max(Math.min(R_ION_MIN, 0.45 * g), K_ION * g));
  var rRest = Math.min(rIon, Math.max(Math.min(1.6, 0.30 * g), K_REST * g));
  var siteT = GEOM.RAIL_W_FRAC * 2.4 * g;
  var m = {
    r_ion: R(rIon, 3),
    r_rest: R(rRest, 3),
    swap_bow: R(Math.min(0.62 * g, 1.9 * (rIon + rRest)), 3),
    r_junc: R(0.30 * g, 3),
    r_active: R(0.46 * g, 3),
    site_t: R(siteT, 3),
    site_max: R(0.88 * g, 3),
    slot_r: R(0.085 * g, 3),
    sw_rail: R(Math.max(1.2, GEOM.RAIL_W_FRAC * g), 3),
    sw_thin: R(Math.max(1.0, GEOM.RUNG_W_FRAC * g), 3),
    sw_halo: R(Math.max(0.7, 0.055 * g), 3),
    sw_node: R(Math.max(1.0, 0.05 * g), 3),
    sw_loop: R(Math.max(3.0, 0.44 * g), 3),
    well_rx: R(0.44 * g, 3),
    well_ry: R(0.30 * g, 3),
    pad_pitch: R(0.34 * g, 3),
    pad_t: R(0.20 * g, 3),
    pad_off: R(0.30 * g, 3),
    labels: !!(rIon >= 11.0)
  };
  for (var k in m) lay[k] = m[k];
}

// A DRAWING IS MADE AT THE STUDIO'S SIZE: one whose sites come out less than G_THIN apart is made
// larger until they are G_FULL apart, so its marks keep their proportions.  `layout.py::full_size`,
// which says why, is the twin.
var G_THIN = 5.0, G_FULL = 40.0;
function _fullSize(lay, R) {
  if (!(lay.g > 0.0 && lay.g < G_THIN)) return lay;
  var k = G_FULL / lay.g, i;
  lay.sx = R(lay.sx * k, 4); lay.sy = R(lay.sy * k, 4);
  lay.ox = R(lay.ox * k, 4); lay.oy = R(lay.oy * k, 4);
  lay.W = Math.trunc(lay.W * k); lay.H = Math.trunc(lay.H * k); lay.pad = Math.trunc(lay.pad * k);
  lay.g = G_FULL;
  _marks(lay, G_FULL, R);
  for (i in lay.bows) lay.bows[i] = R(lay.bows[i] * k, 3);
  return lay;
}

// AT TRUE SCALE A MARK IS NEVER WIDER THAN ONE LATTICE UNIT.  Every mark is a fraction of
// `g`, the nearest-neighbour distance on screen, so two sites placed far apart were drawn
// several pitches long while the electrodes beside them stayed their real size (reported
// on the studio, 2026-10-03: "the sites are really large compared to the DC electrodes").
// `layout.py::_true_cap` is the twin.
function _trueCap(g, sx, sy, ts) {
  if (!ts) return g;
  var unit = Math.min(sx, sy) * TRUE_G_UNITS;
  return (unit > _EPS && g > unit) ? unit : g;
}

function _scale(pts, sx, sy) {
  var out = [];
  for (var i = 0; i < pts.length; i++) out.push([pts[i][0] * sx, pts[i][1] * sy]);
  return out;
}

// The drawing-shape adapter: a wire device (id-keyed maps) -> the [{id,x,y}] /
// [{id,a,b}] arrays `compute_layout` takes.  Order is preserved because order is what
// `_bows` and `_sample` depend on.
function layoutOf(dev, opts) {
  var d = drawnOf(dev), lay = computeLayout(d.nodes, d.segments, opts);
  if (d.panels) lay.panels = d.panels;       // `render.py::_with_panels`
  return lay;
}

// PANELS -- `layout.py::panel_offsets`, the same operations in the same order.
//
// A machine built in layers is drawn on the flat stage as one panel a layer.  Every layer
// keeps its own (x, y); the panels are set apart along one axis so that no layer is drawn
// over another, and `computeLayout` then lays the shifted nodes out like any planar
// machine.  The 3-D stage slides the panels back over one another (`js/stage3d.js`).
var PANEL_ASPECT = 16.0 / 9.0, PANEL_GAP_STEPS = 2.0, PANEL_GAP_FRAC = 0.15;
function panelOffsets(xs, ys, nLayers) {
  var n = Math.trunc(nLayers), out = [], k;
  if (n < 2) return [[0.0, 0.0]];
  if (!xs.length) { for (k = 0; k < n; k++) out.push([0.0, 0.0]); return out; }
  var x0 = xs[0], x1 = xs[0], y0 = ys[0], y1 = ys[0], i;
  for (i = 1; i < xs.length; i++) {
    if (xs[i] < x0) x0 = xs[i]; if (xs[i] > x1) x1 = xs[i];
    if (ys[i] < y0) y0 = ys[i]; if (ys[i] > y1) y1 = ys[i];
  }
  var w = x1 - x0, h = y1 - y0;
  var ux = _latticeStep(xs), uy = _latticeStep(ys);
  var step = ux > _EPS ? ux : (uy > _EPS ? uy : 1.0);
  var gapX = Math.max(PANEL_GAP_STEPS * (ux > _EPS ? ux : step), PANEL_GAP_FRAC * w);
  var gapY = Math.max(PANEL_GAP_STEPS * (uy > _EPS ? uy : step), PANEL_GAP_FRAC * h);
  // the whole picture, panels across the page and panels down it
  var acrossW = n * w + (n - 1) * gapX, acrossH = h > _EPS ? h : step;
  var downW = w > _EPS ? w : step, downH = n * h + (n - 1) * gapY;
  var ra = acrossW / acrossH, rd = downW / downH;
  var fa = ra > PANEL_ASPECT ? ra / PANEL_ASPECT : PANEL_ASPECT / ra;
  var fd = rd > PANEL_ASPECT ? rd / PANEL_ASPECT : PANEL_ASPECT / rd;
  var pitch;
  if (fa <= fd) { pitch = w + gapX; for (k = 0; k < n; k++) out.push([k * pitch, 0.0]); }
  else { pitch = h + gapY; for (k = 0; k < n; k++) out.push([0.0, k * pitch]); }
  return out;
}

// WHERE A MACHINE IS DRAWN, as the flat stage draws it: `render.py::build_view_model`'s
// node and segment lists.  On a planar machine that is its own (x, y).  On one built in
// layers each node is at its (x, y) plus its layer's panel offset and carries its layer
// as `z`, and a riser is left out of the segments the fit is computed from -- its two ends
// are in two panels, and it has no drawn length.
//   { nodes: [{id, x, y[, z]}], segments: [{id, a, b}], panels: [[dx, dy], ...] | null,
//     riser: {segment id: true}, layers: layersOf(dev) }
function drawnOf(dev) {
  var lay = layersOf(dev), nodes = [], segments = [], riser = {}, panels = null, nid, sid, p;
  if (lay) {
    var xs = [], ys = [];
    for (nid in dev.nodes) if (own(dev.nodes, nid)) {
      p = dev.nodes[nid].pos;
      xs.push(Number(unbox(p[0]))); ys.push(Number(unbox(p[1])));
    }
    panels = panelOffsets(xs, ys, lay.n);
  }
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    p = dev.nodes[nid].pos;
    var x = Number(unbox(p[0])), y = Number(unbox(p[1]));
    if (lay) {
      var k = lay.of[nid];
      nodes.push({ id: nid, x: x + panels[k][0], y: y + panels[k][1], z: k });
    } else nodes.push({ id: nid, x: x, y: y });
  }
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var s = dev.segments[sid];
    if (lay && lay.of[s.a] !== lay.of[s.b]) { riser[sid] = true; continue; }
    segments.push({ id: sid, a: s.a, b: s.b });
  }
  return { nodes: nodes, segments: segments, panels: panels, riser: riser, layers: lay };
}
function own(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

// =====================================================================================
// 3. THE GENERATORS -- qccd/arch/generators.py
// =====================================================================================
//
// Six functions, ~200 lines of pure integer arithmetic, producing the SAME wire shape
// `qccd/arch/edit.py::device_to_wire` produces -- one wire format in the whole project,
// so nothing needs an adapter.
//
// ORDER IS PART OF THE ANSWER, not an implementation detail.  `Device.to_json` emits
// dict-insertion order, the exported `.arch.json` is byte-compared, and `_bows`'s centroid
// is an order-dependent float sum whose winner is "first strict minimum in declaration
// order".  Comparing sets would pass a device that then lays out differently, so the
// parity test diffs the ORDERED node / segment / loop lists field by field.
//
// Errors carry Python's exact message text, so the editor's error strip says what
// `python -m qccd` would say.

function _node(id, x, y, kind, zone, cap, labels, z) {
  // plain numbers, not PyFloat boxes: `pos` is `tuple(float)` in Python and `length` is a
  // float, so there is no ambiguity to carry, and a box here would travel into edit.js's
  // reports and serialize as {"v": ...}.  The tag lives only where the ambiguity is real.
  // A node of a machine built in layers has a third coordinate, its layer's z.
  return { id: id, pos: z === undefined ? [Number(x), Number(y)] : [Number(x), Number(y), Number(z)],
           kind: kind || 'site',
           cap: cap || 0, zone: zone === undefined ? null : zone,
           labels: labels || [], capacity_explicit: false };
}
function _seg(id, a, b, length, cap, loop, labels) {
  return { id: id, a: a, b: b, length: Number(length === undefined ? 1.0 : length),
           cap: cap === undefined ? 1 : cap, loop: loop === undefined ? null : loop,
           labels: labels || [] };
}
function _loop(id, nodes, closed, kind, note) {
  return { id: id, nodes: nodes, closed: !!closed, kind: kind,
           note: note === undefined ? null : note };
}
function _dev(nodes, segments, loops, generator, params) {
  return { nodes: nodes, segments: segments, loops: loops,
           generator: generator, params: params };
}

// `isinstance(True, int)` is True in Python but `typeof true === 'boolean'` in JS, so
// `ladder(w, rungs=True)` takes the INT branch in Python and would take the array branch
// here.  Obscure, but reachable from a side editor where the user typed `True`.
function _isPyInt(v) {
  if (typeof v === 'boolean') return true;
  return typeof v === 'number' && Number.isInteger(v);
}
function _asInt(v) { return typeof v === 'boolean' ? (v ? 1 : 0) : Math.trunc(Number(v)); }

function _ringSlots(width, height) {
  if (width < 2 || height < 2) throw new ExpansionError('ring needs width >= 2 and height >= 2');
  var slots = [], x, y;
  for (x = 0; x < width; x++) slots.push(['top', x, 0.0]);
  for (y = 1; y < height - 1; y++) slots.push(['right', width - 1, y]);
  for (x = width - 1; x >= 0; x--) slots.push(['bottom', x, height - 1]);
  for (y = height - 2; y > 0; y--) slots.push(['left', 0.0, y]);
  return slots;
}

function ring(width, height, verticals, kw) {
  height = height === undefined || height === null ? 2 : height;
  verticals = verticals === undefined || verticals === null ? 0 : verticals;
  kw = kw || {};
  var siteZone = kw.site_zone === undefined ? 'data' : kw.site_zone;
  var ancillaZone = kw.ancilla_zone === undefined ? 'trap' : kw.ancilla_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  var loopId = kw.loop_id === undefined ? 'L0' : kw.loop_id;
  var dockOffset = kw.dock_offset === undefined ? 0 : kw.dock_offset;
  var corners = kw.corners === undefined ? 'site' : kw.corners;

  // `corners="junction"` is the square trap as it is built (Ke Sun, reader report
  // 2026-10-03): the four corners are bare junctions J0..J3, clockwise from the top left,
  // and the traps stand only on the sides.  The walk starts at the first trap after the
  // top-left corner, so slot 0 is S0, and the loop runs THROUGH the corners -- a bend
  // (`bendsOf`) that one slot of rotation carries an ion round and no ion stops on.
  if (corners !== 'site' && corners !== 'junction') {
    throw new ExpansionError("corners must be 'site' or 'junction', got " + pyRepr(corners));
  }
  var perimeter = _ringSlots(width, height), walk, slots, cornerId = {}, pi;
  if (corners === 'junction') {
    if (width < 3) {
      throw new ExpansionError('a ring with junction corners needs width >= 3, so its ' +
                               'top and bottom sides hold a trap');
    }
    var farX = width - 1, farY = height - 1;
    cornerId['0,0'] = 'J0'; cornerId[farX + ',0'] = 'J1';
    cornerId[farX + ',' + farY] = 'J2'; cornerId['0,' + farY] = 'J3';
    walk = perimeter.slice(1).concat(perimeter.slice(0, 1));
    slots = [];
    for (pi = 0; pi < walk.length; pi++) {
      if (!own(cornerId, walk[pi][1] + ',' + walk[pi][2])) slots.push(walk[pi]);
    }
  } else {
    walk = slots = perimeter;
  }
  var capacity = slots.length;
  if (verticals < 0) throw new ExpansionError('verticals must be >= 0');
  if (verticals && capacity % verticals) {
    throw new ExpansionError(
      verticals + ' verticals do not divide ' + capacity + ' slots evenly; ' +
      'the deck spaces docks uniformly around the loop');
  }
  var spacing = verticals ? Math.floor(capacity / verticals) : 0;
  // `dock_offset` turns the whole dock pattern around the loop.  It exists because slot 0
  // is a CORNER: on a loop of height >= 3 a corner dock's spur lies along the side rail
  // and fails DRC, and an offset that keeps every dock on a straight costs nothing in the
  // transport model (`Codesign/findings/q06`).  Python validates it against one spacing,
  // in the same words, before it builds anything.
  if (dockOffset < 0 || (spacing && dockOffset >= spacing)) {
    throw new ExpansionError(
      'dock_offset must be in [0, ' + spacing + ') -- one dock spacing -- got ' +
      dockOffset);
  }
  var dockSlots = new Set();
  for (var i = 0; i < verticals; i++) dockSlots.add((dockOffset + i * spacing) % capacity);

  var midX = (width - 1) / 2.0, midY = (height - 1) / 2.0;
  var nodes = {}, segments = {}, s;
  for (s = 0; s < slots.length; s++) {
    var labels = [slots[s][0]];
    if (dockSlots.has(s)) labels.push('dock');
    nodes['S' + s] = _node('S' + s, slots[s][1], slots[s][2], 'site', siteZone, 0, labels);
  }
  // Python's dict literal order: J0, J1, J2, J3
  var cornerKeys = Object.keys(cornerId);
  for (pi = 0; pi < cornerKeys.length; pi++) {
    var jid = cornerId[cornerKeys[pi]], jxy = cornerKeys[pi].split(',');
    nodes[jid] = _node(jid, Number(jxy[0]), Number(jxy[1]), 'junction', undefined, 0, ['corner']);
  }
  // the loop walks every perimeter node in order: the slots, and the corner junctions
  // between them when the corners are junctions
  var siteId = {}, order = [];
  for (s = 0; s < slots.length; s++) siteId[slots[s][1] + ',' + slots[s][2]] = 'S' + s;
  for (pi = 0; pi < walk.length; pi++) {
    var wk = walk[pi][1] + ',' + walk[pi][2];
    order.push(own(cornerId, wk) ? cornerId[wk] : siteId[wk]);
  }
  for (s = 0; s < order.length; s++) {
    segments['E' + s] = _seg('E' + s, order[s], order[(s + 1) % order.length], 1.0, segCap,
                             loopId, ['rail']);
  }
  var docks = Array.from(dockSlots).sort(_cmpNum);
  for (var di = 0; di < docks.length; di++) {
    s = docks[di];
    var side = slots[s][0], x = slots[s][1], y = slots[s][2];
    // the spur runs inward, perpendicular to the side the dock sits on, to the mid-line.
    // At a CORNER slot the inward direction runs ALONG the end-cap rail -- the dock would
    // sit on the rail, at 0 degrees to it (R20, R21) -- so a corner's spur runs outward
    // instead, perpendicular to its row, over the same length.
    var corner = (x === 0.0 || x === width - 1) && (y === 0.0 || y === height - 1);
    var ax, ay;
    if (corner) {
      ax = x;
      ay = side === 'top' ? -midY : (height - 1) + midY;
    } else {
      ax = (side === 'top' || side === 'bottom') ? x : midX;
      ay = (side === 'top' || side === 'bottom') ? midY : y;
    }
    nodes['A' + s] = _node('A' + s, ax, ay, 'site', ancillaZone, 0, ['spur_trap']);
    segments['V' + s] = _seg('V' + s, 'S' + s, 'A' + s,
                             Math.abs(ax - x) + Math.abs(ay - y), segCap, null, ['spur']);
  }
  var loops = {};
  loops[loopId] = _loop(loopId, order, true, 'ring',
    'the rigid-rotation orbit; one movement template shifts every ion on it');
  var params = {
    width: width, height: height, verticals: verticals, site_zone: siteZone,
    ancilla_zone: ancillaZone, segment_capacity: segCap, loop_id: loopId,
    dock_offset: dockOffset };
  // only a junction-cornered ring says so: a document written before the option expands
  // to exactly the device, params included, that it always did
  if (corners === 'junction') params.corners = corners;
  return _dev(nodes, segments, loops, 'ring', params);
}

// `round(x, 6)` -- Python's, not a scale-and-round.  Python rounds the DECIMAL expansion
// of the double; scaling by 1e6 first rounds a product that has already lost the bit that
// decides the case.  `toFixed` renders that same decimal expansion, so it is the faithful
// mirror.  (The half-way rule differs -- Python is half-even, `toFixed` half-up -- but a
// double whose expansion terminates in ...5 at the 7th place cannot come out of `cos`.)
function _pyRound6(x) { return Number(Number(x).toFixed(6)); }

// `cylinder(a, b)`: the torus grid drawn as a chip.  `grid(..., periodic=True)` is not
// planar and cannot be fabricated as drawn; this is the same graph with the fewest
// crossings there is -- `b` concentric rings of `a` traps joined by `a` radial spokes, so
// the x-direction wraps for free and nothing crosses (`Codesign/findings/q06k`).
function cylinder(a, b, kw) {
  kw = kw || {};
  var wrapSpokes = kw.wrap_spokes === undefined ? false : !!kw.wrap_spokes;
  var declareLoops = kw.declare_loops === undefined ? false : !!kw.declare_loops;
  var siteZone = kw.site_zone === undefined ? 'trap' : kw.site_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  var r0 = kw.r0 === undefined ? 2.0 : kw.r0;
  var pitch = kw.pitch === undefined ? 1.0 : kw.pitch;
  if (a < 3 || b < 2) throw new ExpansionError('cylinder needs a >= 3 and b >= 2');
  var nodes = {}, segments = {}, loops = {}, i, j;

  function at(i, j) {
    var r = r0 + j * pitch, th = 2 * Math.PI * i / a;
    return [_pyRound6(r * Math.cos(th)), _pyRound6(r * Math.sin(th))];
  }
  function site(tid, pos) {
    nodes[tid] = _node(tid, pos[0], pos[1], 'site', siteZone, 0, ['trap']);
  }
  function link(sid, u, v, length, loop) {
    segments[sid] = _seg(sid, u, v, length === undefined ? 0.5 : length, segCap,
                         loop === undefined ? null : loop, []);
  }

  for (i = 0; i < a; i++) for (j = 0; j < b; j++) {
    var jp = at(i, j);
    nodes['J' + i + '_' + j] = _node('J' + i + '_' + j, jp[0], jp[1], 'junction',
                                     undefined, 0, ['lattice']);
  }
  // the rings: closed loops, one trap per wire
  for (j = 0; j < b; j++) {
    var lid = 'R' + j, tag = declareLoops ? lid : null, order = [];
    for (i = 0; i < a; i++) {
      var tid = 'T' + i + '_' + j + 'h';
      site(tid, at(i + 0.5, j));
      link(tid + '.a', 'J' + i + '_' + j, tid, 0.5, tag);
      link(tid + '.b', tid, 'J' + ((i + 1) % a) + '_' + j, 0.5, tag);
      order.push('J' + i + '_' + j, tid);
    }
    if (declareLoops) loops[lid] = _loop(lid, order, true, 'ring');
  }
  // the spokes: open, one trap per ring gap
  for (i = 0; i < a; i++) for (j = 0; j < b - 1; j++) {
    var sid = 'T' + i + '_' + j + 'v';
    site(sid, at(i, j + 0.5));
    link(sid + '.a', 'J' + i + '_' + j, sid);
    link(sid + '.b', sid, 'J' + i + '_' + (j + 1));
  }
  if (wrapSpokes) {
    // outer ring back to inner, between spokes i and i+1, crossing rings 1..b-2 on the
    // wire T{i}_{r}h -- inserted between that wire's junction and its trap.  A crossing IS
    // a degree-4 node in a surface trap, and R18 charges it as a junction.
    for (i = 0; i < a; i++) {
      var wid = 'T' + i + '_' + (b - 1) + 'v';
      site(wid, at(i + 0.5, b - 0.5));
      var chain = ['J' + i + '_' + (b - 1), wid];
      for (var r = b - 2; r > 0; r--) {
        var xid = 'X' + i + '_' + r, xp = at(i + 0.5, r + 0.02);
        nodes[xid] = _node(xid, xp[0], xp[1], 'junction', undefined, 0, ['crossing']);
        // split the ring wire's first segment J -> T into J -> X -> T.  `delete` first,
        // exactly as Python's `segments.pop`: re-adding a popped key puts it at the END
        // of the mapping in both languages, and segment ORDER is observable.
        var w = 'T' + i + '_' + r + 'h', oldLoop = segments[w + '.a'].loop;
        delete segments[w + '.a'];
        link(w + '.a', 'J' + i + '_' + r, xid, 0.5, oldLoop);
        link(w + '.x', xid, w, 0.5, oldLoop);
        if (own(loops, 'R' + r)) {
          var lp = loops['R' + r], nl = lp.nodes.slice();
          nl.splice(nl.indexOf(w), 0, xid);
          // assignment to an EXISTING key keeps its place in both languages
          loops['R' + r] = _loop(lp.id, nl, true, 'ring');
        }
        chain.push(xid);
      }
      chain.push('J' + i + '_0');
      for (var k = 0; k < chain.length - 1; k++) {
        link(wid + '.' + k, chain[k], chain[k + 1]);
      }
    }
  }
  return _dev(nodes, segments, loops, 'cylinder', {
    a: a, b: b, wrap_spokes: wrapSpokes, declare_loops: declareLoops,
    site_zone: siteZone, segment_capacity: segCap, r0: r0, pitch: pitch });
}

function grid(a, b, kw) {
  kw = kw || {};
  var siteZone = kw.site_zone === undefined ? 'trap' : kw.site_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  // `spacing` is why this generator is fabricable at all.  At the default 1 the trap sits
  // at the midpoint of a wire, 112.5 um from each flanking junction in the shipped
  // technology, inside BOTH of their 180 um keep-outs, so every trap gets zero control
  // electrodes (`Codesign/findings/q06i`).  At `spacing = s` the wire carries `s - 1`
  // traps at unit offsets and the nearest is a full lattice unit from a junction.
  var spacing = kw.spacing === undefined ? 1 : kw.spacing;
  // `periodic` closes both directions -- the torus the BB code lives on.  It is drawn,
  // not fabricable: the wrap wires run past the last column and row and a die would have
  // to fold them.  `cylinder` is the planar drawing of the same graph.
  var periodic = kw.periodic === undefined ? false : !!kw.periodic;
  if (a < 2 || b < 2) throw new ExpansionError('grid needs a >= 2 and b >= 2');
  if (spacing < 1) throw new ExpansionError('grid needs spacing >= 1');
  var nodes = {}, segments = {}, i, j;
  for (i = 0; i < a; i++) for (j = 0; j < b; j++) {
    nodes['J' + i + '_' + j] = _node('J' + i + '_' + j, i * spacing, j * spacing,
                                     'junction', undefined, 0, ['lattice']);
  }
  // The traps on one junction-to-junction wire, in order, then the chain of hops.  A wire
  // carrying ONE trap keeps the baseline's bare id and the baseline's `.a` / `.b` segment
  // names, so spacing 1 and spacing 2 are the same graph under the same names and a
  // programme compiled against the unbuildable baseline replays on the buildable stretch.
  function addWire(tag, u, v, at) {
    var offs = [], k;
    if (spacing === 1) offs.push(0.5);
    else for (k = 1; k < spacing; k++) offs.push(k);
    var ids = [];
    for (k = 0; k < offs.length; k++) {
      var tid = offs.length === 1 ? 'T' + tag : 'T' + tag + '_' + k;
      var xy = at(offs[k]);
      nodes[tid] = _node(tid, xy[0], xy[1], 'site', siteZone, 0, ['trap']);
      ids.push(tid);
    }
    var run = [u].concat(ids, [v]);
    var step = spacing === 1 ? 0.5 : 1.0;
    var names = [];
    if (run.length === 3) names = ['a', 'b'];
    else for (k = 0; k < run.length - 1; k++) names.push(String(k));
    for (k = 0; k < run.length - 1; k++) {
      var sid = 'T' + tag + '.' + names[k];
      segments[sid] = _seg(sid, run[k], run[k + 1], step, segCap, null, []);
    }
  }
  var ai = periodic ? a : a - 1, bj = periodic ? b : b - 1;
  for (i = 0; i < ai; i++) for (j = 0; j < b; j++) {
    addWire(i + '_' + j + 'h', 'J' + i + '_' + j, 'J' + ((i + 1) % a) + '_' + j,
            (function (i, j) {
              return function (o) { return [i * spacing + o, j * spacing]; };
            })(i, j));
  }
  for (i = 0; i < a; i++) for (j = 0; j < bj; j++) {
    addWire(i + '_' + j + 'v', 'J' + i + '_' + j, 'J' + i + '_' + ((j + 1) % b),
            (function (i, j) {
              return function (o) { return [i * spacing, j * spacing + o]; };
            })(i, j));
  }
  return _dev(nodes, segments, {}, 'grid',
              { a: a, b: b, site_zone: siteZone, segment_capacity: segCap,
                spacing: spacing, periodic: periodic });
}

function chain(n, kw) {
  kw = kw || {};
  var siteZone = kw.site_zone === undefined ? 'trap' : kw.site_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  var pathId = kw.path_id === undefined ? 'P0' : kw.path_id;
  if (n < 1) throw new ExpansionError('chain needs n >= 1');
  var nodes = {}, segments = {}, seq = [], i;
  for (i = 0; i < n; i++) {
    nodes['C' + i] = _node('C' + i, i, 0.0, 'site', siteZone, 0, ['trap']);
    seq.push('C' + i);
  }
  for (i = 0; i < n - 1; i++) {
    segments['E' + i] = _seg('E' + i, 'C' + i, 'C' + (i + 1), 1.0, segCap,
                             n > 1 ? pathId : null, ['rail']);
  }
  var loops = {};
  if (n > 1) {
    loops[pathId] = _loop(pathId, seq, false, 'path',
      'open register: no rigid rotation, so no single movement template');
  }
  return _dev(nodes, segments, loops, 'chain',
              { n: n, site_zone: siteZone, segment_capacity: segCap, path_id: pathId });
}

function ladder(width, rungs, highways, kw) {
  rungs = rungs === undefined ? null : rungs;
  highways = highways === undefined || highways === null ? 0 : highways;
  kw = kw || {};
  var siteZone = kw.site_zone === undefined ? 'data' : kw.site_zone;
  var highwayZone = kw.highway_zone === undefined ? 'trap' : kw.highway_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  if (width < 2) throw new ExpansionError('ladder needs width >= 2');
  if (highways !== 0 && highways !== 1 && highways !== 2) {
    throw new ExpansionError('ladder supports 0, 1 or 2 highways');
  }
  var rungX = [], x;
  if (rungs === null) { for (x = 0; x < width; x++) rungX.push(x); }
  else if (_isPyInt(rungs)) {
    var step = _asInt(rungs);
    if (step < 1) throw new ExpansionError('rung spacing must be >= 1');
    for (x = 0; x < width; x += step) rungX.push(x);
  } else {
    var st = new Set();
    for (var ri = 0; ri < rungs.length; ri++) st.add(Math.trunc(Number(rungs[ri])));
    rungX = Array.from(st).sort(_cmpNum);
  }
  for (var k = 0; k < rungX.length; k++) {
    if (!(0 <= rungX[k] && rungX[k] < width)) {
      throw new ExpansionError('rung position ' + rungX[k] + ' is outside the ladder');
    }
  }
  var nodes = {}, segments = {}, loops = {}, i;
  // nodes INTERLEAVED T{x}, B{x} per x; segments interleaved ET{x}, EB{x} per x
  for (x = 0; x < width; x++) {
    nodes['T' + x] = _node('T' + x, x, 1.0, 'site', siteZone, 0, ['top', 'rail']);
    nodes['B' + x] = _node('B' + x, x, 0.0, 'site', siteZone, 0, ['bottom', 'rail']);
  }
  for (x = 0; x < width - 1; x++) {
    segments['ET' + x] = _seg('ET' + x, 'T' + x, 'T' + (x + 1), 1.0, segCap, 'TOP', ['rail']);
    segments['EB' + x] = _seg('EB' + x, 'B' + x, 'B' + (x + 1), 1.0, segCap, 'BOTTOM', ['rail']);
  }
  for (i = 0; i < rungX.length; i++) {
    x = rungX[i];
    segments['R' + x] = _seg('R' + x, 'B' + x, 'T' + x, 1.0, segCap, null, ['rung', 'compute']);
  }
  var tSeq = [], bSeq = [];
  for (x = 0; x < width; x++) { tSeq.push('T' + x); bSeq.push('B' + x); }
  loops.TOP = _loop('TOP', tSeq, false, 'path', 'upper rail');
  loops.BOTTOM = _loop('BOTTOM', bSeq, false, 'path', 'lower rail');

  var lanes = [];
  if (highways >= 1) lanes.push(['HT', 2.0, 'T', 'top']);
  if (highways >= 2) lanes.push(['HB', -1.0, 'B', 'bottom']);
  for (var li = 0; li < lanes.length; li++) {
    var prefix = lanes[li][0], y = lanes[li][1], rail = lanes[li][2], side = lanes[li][3];
    var hSeq = [];
    for (x = 0; x < width; x++) {
      nodes[prefix + x] = _node(prefix + x, x, y, 'site', highwayZone, 0, ['highway', side]);
      hSeq.push(prefix + x);
    }
    for (x = 0; x < width - 1; x++) {
      // `loop: prefix` -- the field a first port dropped, which the ordered structural
      // diff caught on 150 of 1500 fuzz cases.  A set comparison would have passed it.
      segments['E' + prefix + x] = _seg('E' + prefix + x, prefix + x, prefix + (x + 1),
                                        1.0, segCap, prefix, ['highway']);
    }
    for (i = 0; i < rungX.length; i++) {
      x = rungX[i];
      segments['L' + prefix + x] = _seg('L' + prefix + x, rail + x, prefix + x, 1.0,
                                        segCap, null, ['onramp']);
    }
    loops[prefix] = _loop(prefix, hSeq, false, 'path', side + ' shuttling highway');
  }
  return _dev(nodes, segments, loops, 'ladder',
              { width: width, rungs: rungX, highways: highways, site_zone: siteZone,
                highway_zone: highwayZone, segment_capacity: segCap });
}

function racetrack(straight, kw) {
  kw = kw || {};
  var siteZone = kw.site_zone === undefined ? 'trap' : kw.site_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  var loopId = kw.loop_id === undefined ? 'L0' : kw.loop_id;
  var dev = ring(straight, 2, 0,
                 { site_zone: siteZone, segment_capacity: segCap, loop_id: loopId });
  return _dev(dev.nodes, dev.segments, dev.loops, 'racetrack',
              { straight: straight, site_zone: siteZone, segment_capacity: segCap,
                loop_id: loopId });
}

function dualLoop(width, couplings, kw) {
  couplings = couplings === undefined ? null : couplings;
  kw = kw || {};
  var dataZone = kw.data_zone === undefined ? 'data' : kw.data_zone;
  var ancillaZone = kw.ancilla_zone === undefined ? 'trap' : kw.ancilla_zone;
  var segCap = kw.segment_capacity === undefined ? 1 : kw.segment_capacity;
  var corners = kw.corners === undefined ? 'site' : kw.corners;
  if (corners !== 'site' && corners !== 'junction') {
    throw new ExpansionError("corners must be 'site' or 'junction', got " + pyRepr(corners));
  }
  if (width < (corners === 'junction' ? 3 : 2)) {
    throw new ExpansionError(corners === 'site' ? 'dual_loop needs width >= 2'
      : 'a dual_loop with junction corners needs width >= 3, so its sides hold a trap');
  }
  var couplingX = [], x;
  if (couplings === null) couplingX = [];
  else if (_isPyInt(couplings)) {
    var step = _asInt(couplings);
    if (step) { for (x = 0; x < width; x += step) couplingX.push(x); }
  } else {
    var st = new Set();
    for (var ci = 0; ci < couplings.length; ci++) st.add(Math.trunc(Number(couplings[ci])));
    couplingX = Array.from(st).sort(_cmpNum);
  }
  var nodes = {}, segments = {}, loops = {};
  var plan = [['D', dataZone, 1.0, 2.0, 'data', 'inner'],
              ['A', ancillaZone, 0.0, 3.0, 'outer_ring', 'outer']];
  // The outer loop's end caps run vertically at x = 0 and x = width - 1, exactly where the
  // inner loop's end nodes sit: drawn straight, the cap passed THROUGH DT0 and DB0 (R21).
  // The inner racetrack is the shorter one, so its two end columns are inset by half a
  // slot; the ids, the loop order and every coupling in between are untouched, and a
  // coupling at an end column now runs a half-slot diagonal.
  function innerX(tag, x) {
    if (tag !== 'D') return x;
    if (x === 0) return 0.5;
    if (x === width - 1) return (width - 1) - 0.5;
    return x;
  }
  // `corners="junction"`: each loop's four end nodes are bare junctions, DJ0..DJ3 and
  // AJ0..AJ3 clockwise from the top left, as `ring` does -- traps only on the long sides,
  // the walk starting at the first trap after the top-left corner, and no coupling on a
  // corner (Python refuses it before building anything, in these words)
  var ends = {};
  if (corners === 'junction') {
    for (var ce = 0; ce < couplingX.length; ce++) {
      if (couplingX[ce] === 0 || couplingX[ce] === width - 1) {
        throw new ExpansionError('a coupling may not land on a junction corner: keep it off ' +
                                 'x = 0 and x = ' + (width - 1));
      }
    }
    ends[0] = ['J0', 'J3'];
    ends[width - 1] = ['J1', 'J2'];
  }
  for (var pi = 0; pi < plan.length; pi++) {
    var tag = plan[pi][0], zone = plan[pi][1], yTop = plan[pi][2], yBot = plan[pi][3];
    var label = plan[pi][4], side = plan[pi][5];
    var order = [], nid;
    for (x = 0; x < width; x++) {
      if (own(ends, x)) {
        nid = tag + ends[x][0];
        nodes[nid] = _node(nid, innerX(tag, x), yTop, 'junction', undefined, 0, ['corner', side]);
      } else {
        nid = tag + 'T' + x;
        nodes[nid] = _node(nid, innerX(tag, x), yTop, 'site', zone, 0, [label, side, 'top']);
      }
      order.push(nid);
    }
    for (x = width - 1; x >= 0; x--) {
      if (own(ends, x)) {
        nid = tag + ends[x][1];
        nodes[nid] = _node(nid, innerX(tag, x), yBot, 'junction', undefined, 0, ['corner', side]);
      } else {
        nid = tag + 'B' + x;
        nodes[nid] = _node(nid, innerX(tag, x), yBot, 'site', zone, 0, [label, side, 'bottom']);
      }
      order.push(nid);
    }
    // start the walk at the first trap after the top-left corner, as `ring` does
    if (corners === 'junction') order = order.slice(1).concat(order.slice(0, 1));
    for (var i = 0; i < order.length; i++) {
      var j = (i + 1) % order.length;
      segments['E' + tag + i] = _seg('E' + tag + i, order[i], order[j], 1.0, segCap,
                                     tag, ['rail']);
    }
    loops[tag] = _loop(tag, order, true, 'ring', label + ' loop');
  }
  for (var k = 0; k < couplingX.length; k++) {
    x = couplingX[k];
    segments['C' + x] = _seg('C' + x, 'DT' + x, 'AT' + x, 1.0, segCap, null, ['coupling']);
  }
  var params = { width: width, couplings: couplingX, data_zone: dataZone,
                 ancilla_zone: ancillaZone, segment_capacity: segCap };
  if (corners === 'junction') params.corners = corners;
  return _dev(nodes, segments, loops, 'dual_loop', params);
}

// `_gen_defaults` in Python uses `inspect.signature` -- pure reflection.  Re-declaring it
// in JS would be a mirror with nothing to check it against, so the DEFAULTS are shipped as
// data in the page payload and only the positional shape lives here.
var GENERATORS = {
  cylinder: function (p) { return cylinder(p.a, p.b, p); },
  ring: function (p) { return ring(p.width, p.height, p.verticals, p); },
  grid: function (p) { return grid(p.a, p.b, p); },
  chain: function (p) { return chain(p.n, p); },
  ladder: function (p) { return ladder(p.width, p.rungs, p.highways, p); },
  racetrack: function (p) { return racetrack(p.straight, p); },
  dual_loop: function (p) { return dualLoop(p.width, p.couplings, p); }
};

var _GEN_REQUIRED = { cylinder: ['a', 'b'], ring: ['width'], grid: ['a', 'b'],
                      chain: ['n'], ladder: ['width'], racetrack: ['straight'],
                      dual_loop: ['width'] };
var _GEN_KNOWN = {
  cylinder: ['a', 'b', 'wrap_spokes', 'declare_loops', 'site_zone', 'segment_capacity',
             'r0', 'pitch'],
  ring: ['width', 'height', 'verticals', 'site_zone', 'ancilla_zone', 'segment_capacity',
         'loop_id', 'dock_offset', 'corners'],
  grid: ['a', 'b', 'site_zone', 'segment_capacity', 'spacing', 'periodic'],
  chain: ['n', 'site_zone', 'segment_capacity', 'path_id'],
  ladder: ['width', 'rungs', 'highways', 'site_zone', 'highway_zone', 'segment_capacity'],
  racetrack: ['straight', 'site_zone', 'segment_capacity', 'loop_id'],
  dual_loop: ['width', 'couplings', 'data_zone', 'ancilla_zone', 'segment_capacity', 'corners']
};

function generatorNames() { return Object.keys(GENERATORS).sort(_cmpStr); }

// `expand_generator(name, params, zone_types)`.  Refuses an unknown generator by name and
// an undeclared zone, with Python's exact wording -- a browser that silently accepted what
// the toolchain rejects would price an architecture that cannot be built, which is the
// worst failure available here.
function expandGenerator(name, params, zoneTypes) {
  if (name === 'explicit') {
    throw new ExpansionError(
      "geometry.generator is 'explicit' but the document carries no `nodes`");
  }
  var fn = GENERATORS[name];
  if (!fn) {
    throw new ExpansionError('unknown generator ' + pyRepr(name) +
                             ' (have: ' + generatorNames().join(', ') + ')');
  }
  var kwargs = {};
  for (var k in params) if (own(params, k)) kwargs[k] = unbox(params[k]);
  if (zoneTypes) {
    var zk = ['site_zone', 'ancilla_zone'];
    for (var i = 0; i < zk.length; i++) {
      if (own(kwargs, zk[i]) && !own(zoneTypes, kwargs[zk[i]])) {
        throw new ExpansionError('geometry.params.' + zk[i] + ' = ' +
                                 pyRepr(kwargs[zk[i]]) + ' is not a declared zone type');
      }
    }
  }
  // Python raises `TypeError` inside the generator and `expand_generator` re-wraps it as
  // `generator 'ring': ...`; mirror the two reachable cases -- an unknown keyword and a
  // missing required argument.
  var known = _GEN_KNOWN[name], req = _GEN_REQUIRED[name], kk;
  for (kk in kwargs) if (own(kwargs, kk) && known.indexOf(kk) < 0) {
    throw new ExpansionError('generator ' + pyRepr(name) + ': ' + name +
                             '() got an unexpected keyword argument ' + pyRepr(kk));
  }
  for (var r = 0; r < req.length; r++) {
    if (!own(kwargs, req[r])) {
      throw new ExpansionError('generator ' + pyRepr(name) + ': ' + name +
                               "() missing 1 required positional argument: " +
                               pyRepr(req[r]));
    }
  }
  return fn(kwargs);
}

// =====================================================================================
// 4. GRAPH ARITHMETIC AND THE HARDWARE RECOUNT
// =====================================================================================
//
// Integer arithmetic throughout, so parity here is exact equality with no float question
// at all.  This is the part that runs on every pointermove during a drag: 3 ms on the
// shipped ring, which is what makes the DAC / junction / degree-histogram contrast live
// rather than a thing you get after letting go.

function degrees(dev) {
  var deg = new Map(), nid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) deg.set(nid, 0);
  for (var sid in dev.segments) if (own(dev.segments, sid)) {
    var s = dev.segments[sid];
    if (!deg.has(s.a)) throw new ExpansionError('segment ' + pyRepr(sid) + ' names unknown node ' + pyRepr(s.a));
    if (!deg.has(s.b)) throw new ExpansionError('segment ' + pyRepr(sid) + ' names unknown node ' + pyRepr(s.b));
    deg.set(s.a, deg.get(s.a) + 1);
    deg.set(s.b, deg.get(s.b) + 1);
  }
  return deg;
}

function junctionNodes(dev) {
  var deg = degrees(dev), out = [];
  deg.forEach(function (d, nid) { if (d >= 3) out.push(nid); });
  return out.sort(_cmpStr);
}

// THE BENDS -- `Device.is_bend`: a bare junction where only two rails meet, the corner of a
// junction-cornered ring (`ring(corners="junction")`).  No ion stops on one, so a loop's
// SLOTS are its nodes less its bends (`Device.loop_slots`) and one slot of rotation carries
// an ion round any bend between two slots (`Device.slot_walk`).  A bare junction where
// three or more rails meet is NOT a bend: `cylinder(declare_loops=True)` loops have always
// stopped ions on theirs.  No design before junction corners has a bend on a loop, so on
// every one of them the slots are the loop's nodes exactly.
//
// `bendsOf(dev)`: {node id: true} for every bend, the set the re-pricer, the lowerer and
// the stage read (`makeModel(..., {bends})`).
var NO_BENDS = {};
function bendsOf(dev, deg) {
  deg = deg || degrees(dev);
  var out = {};
  for (var nid in dev.nodes) if (own(dev.nodes, nid)) {
    if (dev.nodes[nid].kind === 'junction' && deg.get(nid) === 2) out[nid] = true;
  }
  return out;
}
// `Device.loop_slots(lid)`, from the loop's node list and a bend set
function slotsOf(seq, bends) {
  var out = [];
  for (var i = 0; i < seq.length; i++) if (!own(bends, seq[i])) out.push(seq[i]);
  return out;
}
function loopSlots(dev, lid, bends) {
  return slotsOf(dev.loops[lid].nodes, bends || bendsOf(dev));
}
// `Device.slot_walk`, from index `i` of the loop's node list `seq` (a slot): the nodes one
// slot of rotation in direction `step` carries the ion through, both ends included.  It
// always ends, because it starts on a slot and the walk comes back round to it.
function _slotWalkAt(seq, bends, i, step) {
  var k = seq.length, out = [seq[i]], j = i;
  for (;;) {
    j = ((j + step) % k + k) % k;
    out.push(seq[j]);
    if (!own(bends, seq[j])) return out;
  }
}
function slotWalk(seq, bends, src, step) {
  var i = seq.indexOf(src);
  if (i < 0) throw new EngineError(pyRepr(src) + ' is not on the loop');
  return _slotWalkAt(seq, bends, i, step >= 0 ? 1 : -1);
}
// The node path of every ion one rotation of `delta` slots carries, from `place` (ion ->
// node): {ion: [node, ...]}, the bends on the way included -- what the stage draws an ion
// along, so a corner hop runs src -> corner -> dst on the rails and never a chord.  An ion
// off the loop, or on a bend, is not carried.
function rotationPaths(seq, bends, place, delta) {
  var out = {}, idx = {}, i, step = delta >= 0 ? 1 : -1, n = Math.abs(delta);
  for (i = 0; i < seq.length; i++) idx[seq[i]] = i;
  for (var ion in place) if (own(place, ion)) {
    var at = idx[place[ion]];
    if (at === undefined || own(bends, place[ion])) continue;
    var path = [seq[at]];
    for (var h = 0; h < n; h++) {
      var wk = _slotWalkAt(seq, bends, at, step);
      for (var w = 1; w < wk.length; w++) path.push(wk[w]);
      at = idx[wk[wk.length - 1]];
    }
    out[ion] = path;
  }
  return out;
}

function degreeHistogram(dev) {
  var deg = degrees(dev), hist = {};
  deg.forEach(function (d) { hist[d] = (hist[d] || 0) + 1; });
  return hist;
}

function totalCapacity(dev) {
  var t = 0;
  for (var nid in dev.nodes) if (own(dev.nodes, nid)) t += Math.trunc(dev.nodes[nid].cap || 0);
  return t;
}

// `build_control_plane` materialises one ChannelGroup per channel -- a direct plane on 168
// sites is 5,376 objects.  The page must not build them, so this counts the groups the
// same construction WOULD produce, arithmetic term for arithmetic term, including the
// `add()` guard that skips an empty member set.
function _channelGroups(dev, control) {
  var spec = (control && control.channels) || {};
  if (!_nonEmpty(spec)) return null;
  var grouping = String(spec.grouping === undefined ? 'direct' : spec.grouping);
  var sites = [];
  for (var nid in dev.nodes) if (own(dev.nodes, nid) && dev.nodes[nid].kind === 'site') sites.push(nid);
  var rawRoles = spec.roles === undefined ? ['linear'] : spec.roles;
  var roleCounts = {};
  if (Array.isArray(rawRoles)) {
    var per = Math.trunc(Number(spec.channels_per_role === undefined ? 1 : spec.channels_per_role));
    for (var i = 0; i < rawRoles.length; i++) roleCounts[String(rawRoles[i])] = per;
  } else {
    for (var rk in rawRoles) if (own(rawRoles, rk)) roleCounts[String(rk)] = Math.trunc(Number(rawRoles[rk]));
  }
  var pair = Math.trunc(Number(spec.differential === undefined ? 1 : spec.differential));
  var roles = Object.keys(roleCounts);
  var groups = 0, r;

  function add(role, nMembers) {
    if (!nMembers) return;              // `if not members: return` -- an empty set adds none
    groups += (roleCounts[role] === undefined ? 1 : roleCounts[role]) * pair;
  }
  if (grouping === 'broadcast') {
    for (r = 0; r < roles.length; r++) add(roles[r], sites.length);
  } else if (grouping === 'direct') {
    for (r = 0; r < roles.length; r++) for (var s = 0; s < sites.length; s++) add(roles[r], 1);
  } else if (grouping === 'row' || grouping === 'column' || grouping === 'row_column') {
    var axes = grouping === 'row' ? [1] : grouping === 'column' ? [0] : [0, 1];
    for (var ai = 0; ai < axes.length; ai++) {
      var buckets = new Map();
      for (var si = 0; si < sites.length; si++) {
        // `round(pos[axis], 6)` in Python is half-to-even; use the portable quantizer, and
        // note the two agree on every coordinate a device actually carries.
        var key = _q(Number(unbox(dev.nodes[sites[si]].pos[axes[ai]])), 6);
        buckets.set(key, (buckets.get(key) || 0) + 1);
      }
      for (r = 0; r < roles.length; r++) {
        buckets.forEach(function (count) { add(roles[r], count); });
      }
    }
  } else if (grouping === 'explicit') {
    var ex = spec.explicit || [];
    groups = ex.length;
  } else {
    throw new EngineError('unknown channel grouping ' + pyRepr(grouping) +
                          '; have: broadcast, direct, row, column, row_column, explicit');
  }
  return { grouping: grouping, groups: groups, n_sites: sites.length };
}

// EACH LAYER HAS A BROADCAST OF ITS OWN (`build_control_plane`): on a machine built in
// layers every channel group is split by layer, so the count is, group by group, the
// number of layers its members stand in.  The planar count above is what one layer gets;
// this re-runs it on each layer's own sites and adds.
function _channelGroupsLayered(dev, control) {
  var lay = layersOf(dev);
  if (!lay || lay.n < 2) return _channelGroups(dev, control);
  var spec = (control && control.channels) || {};
  if (!_nonEmpty(spec)) return null;
  var total = null, k, nid;
  for (k = 0; k < lay.n; k++) {
    var sub = { nodes: {}, segments: {}, loops: {} }, some = false;
    for (nid in dev.nodes) if (own(dev.nodes, nid) && lay.of[nid] === k) { sub.nodes[nid] = dev.nodes[nid]; some = true; }
    if (!some) continue;
    var ctl = control;
    if (String(spec.grouping === undefined ? 'direct' : spec.grouping) === 'explicit') {
      // an explicit map lists its members: a channel counts once for every layer it reaches
      var ex = (spec.explicit || []).filter(function (e) {
        return (e.drives || []).some(function (d) { return own(sub.nodes, d); });
      });
      ctl = Object.assign({}, control, { channels: Object.assign({}, spec, { explicit: ex }) });
    }
    var one = _channelGroups(sub, ctl);
    if (!one) continue;
    if (!total) total = { grouping: one.grouping, groups: 0, n_sites: 0 };
    total.groups += one.groups;
    total.n_sites += one.n_sites;
  }
  return total;
}

function _nonEmpty(o) {
  if (!o) return false;
  for (var k in o) if (own(o, k)) return true;
  return false;
}

// `hardware_report(arch)`.  Counts only -- the prose `notes` stay Python-side, because a
// mirrored sentence is a mirror with no oracle.
//
// NOTE THE TWO DEFINITIONS OF "JUNCTION" INSIDE ONE PYTHON FUNCTION, faithfully mirrored:
// the reported `n_junctions` and the `max_junctions` budget check use `junction_nodes`
// (degree >= 3, which is 24 on the shipped ring), while the electrode count comes from
// `ControlPlane.n_junctions`, which is `kind == "junction"` (0 on that same ring).  A
// mirror that picks one is wrong on the other, and a human reviewer nods straight past it;
// the numeric diff is what caught it.
function hardwareReport(dev, control, budget, name) {
  control = control || {}; budget = budget || {};
  var wiring = control.wiring || {};
  var scheme = String(wiring.scheme === undefined ? 'direct' : wiring.scheme);
  var perTrap = _int(wiring.electrodes_per_trap, 24);
  var perJunction = _int(wiring.electrodes_per_junction, 48);
  var shimPerDac = _int(wiring.shim_per_dac, 1) || 1;
  var compPerCell = _int(wiring.compensation_electrodes_per_trap, 8);

  var traps = [], kindJunctions = [], nid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    if (dev.nodes[nid].kind === 'site') traps.push(nid); else kindJunctions.push(nid);
  }
  var junctionIds = junctionNodes(dev);                  // degree >= 3
  var eTrap = traps.length * perTrap;
  var eJunction = junctionIds.length * perJunction;
  var electrodes = eTrap + eJunction;
  var switches = electrodes * 2;

  var plane = _channelGroupsLayered(dev, control);
  var broadcast, compDacs, dacs;
  if (plane) {
    // the DECLARED plane: electrodes and switches come from the plane's own fields, where
    // `n_junctions` means kind == "junction"
    var planeWiring = {
      electrodes_per_site: _int(wiring.electrodes_per_trap, 0),
      electrodes_per_junction: _int(wiring.electrodes_per_junction, 0),
      compensation_per_site: _int(wiring.compensation_electrodes_per_trap, 0),
      demux: _int(wiring.shim_per_dac, 1) || 1,
      switch_per_site: (control.channels && control.channels.switch_per_site !== undefined)
        ? !!control.channels.switch_per_site : true
    };
    broadcast = plane.groups;
    var totalComp = plane.n_sites * planeWiring.compensation_per_site;
    compDacs = planeWiring.demux ? Math.ceil(totalComp / planeWiring.demux) : totalComp;
    dacs = broadcast + compDacs;
    electrodes = plane.n_sites * (planeWiring.electrodes_per_site + planeWiring.compensation_per_site)
               + kindJunctions.length * planeWiring.electrodes_per_junction;
    switches = planeWiring.switch_per_site ? electrodes * 2 : 0;
  } else if (scheme === 'wise' || scheme === 'broadcast_groups') {
    broadcast = _int(wiring.dacs_dynamic, 0);
    var compensation = traps.length * compPerCell;
    compDacs = shimPerDac ? Math.ceil(compensation / shimPerDac) : compensation;
    dacs = broadcast + compDacs;
  } else {
    broadcast = 0;
    compDacs = electrodes;
    dacs = electrodes;
  }

  var over = [];
  if (own(budget, 'max_dacs') && dacs > Math.trunc(Number(budget.max_dacs))) {
    over.push('dacs ' + dacs + ' > max_dacs ' + _pyNum(budget.max_dacs));
  }
  if (own(budget, 'max_junctions') && junctionIds.length > Math.trunc(Number(budget.max_junctions))) {
    over.push('junctions ' + junctionIds.length + ' > max_junctions ' + _pyNum(budget.max_junctions));
  }
  var hist = degreeHistogram(dev), sortedHist = {};
  Object.keys(hist).map(Number).sort(_cmpNum).forEach(function (d) { sortedHist[d] = hist[d]; });
  return {
    name: name === undefined ? '' : name,
    scheme: scheme,
    n_traps: traps.length,
    n_junctions: junctionIds.length,
    n_segments: Object.keys(dev.segments).length,
    trapping_zones: traps.length,
    total_capacity: totalCapacity(dev),
    degree_histogram: sortedHist,
    electrodes: electrodes,
    switches: switches,
    dacs: dacs,
    dacs_broadcast: broadcast,
    dacs_compensation: compDacs,
    dacs_per_trap: traps.length ? dacs / traps.length : 0.0,
    over_budget: over
  };
}

function _int(v, dflt) {
  if (v === undefined || v === null) return dflt;
  return Math.trunc(Number(unbox(v)));
}
// budget values print in the message exactly as Python's f-string would
function _pyNum(v) { var u = unbox(v); return Number.isInteger(u) ? String(u) : String(u); }

// `format(x, "g")` -- Python's %g, which is NOT `String(x)`.  R20 prints the declared
// minimum rail angle with `{min_ang:g}` and the value is a FLOAT on the Python side even
// when the document wrote an integer, so `60.0` has to print as "60" and `62.5` as "62.5".
// Six significant digits, trailing zeros stripped, exponent form outside [1e-4, 1e6).
function _pyG(x, prec) {
  prec = prec === undefined ? 6 : prec;
  var v = Number(x);
  if (v !== v) return 'nan';
  if (!isFinite(v)) return v > 0 ? 'inf' : '-inf';
  if (v === 0) return Object.is(v, -0) ? '-0' : '0';
  var e = parseInt(v.toExponential(prec - 1).split('e')[1], 10);
  var s, m;
  if (e < -4 || e >= prec) {
    m = v.toExponential(prec - 1).split('e');
    s = m[0];
    if (s.indexOf('.') >= 0) s = s.replace(/0+$/, '').replace(/\.$/, '');
    var ex = Math.abs(e);
    return s + 'e' + (e < 0 ? '-' : '+') + (ex < 10 ? '0' : '') + ex;
  }
  s = v.toFixed(Math.max(0, prec - 1 - e));
  if (s.indexOf('.') >= 0) s = s.replace(/0+$/, '').replace(/\.$/, '');
  return s;
}

// =====================================================================================
// 5. THE COMMAND INTERPRETER -- the twelve methods `architecture_listing` emits
// =====================================================================================
//
// The architecture IS ALREADY a structured command list.  `ArchLine.call` carries
// `{method, args, kwargs}` and a stable `target`, and every shipped architecture is
// exactly twelve distinct methods: blank, describe, set_zone, set_control, declare_class,
// set_wiring, set_curve, set_degree_curve, set_primitive, set_heating, set_species,
// set_budget.  Three more arrive the moment anything is edited: move_site,
// set_site_capacity, set_segment_length.  Plus the explicit-geometry builder verbs.
//
// So the interpreter is a WHITELIST DISPATCHER, not an evaluator.  `apply` takes a record
// and mutates a state; there is no `eval`, and nothing in the grammar can name a property.
// The Python side (`qccd/arch/edit.py::apply_call`) is not a re-implementation of
// `Machine` -- it dispatches INTO `Machine` -- so only this half can drift, and the parity
// test replays every shipped listing through both and diffs the resulting documents.
//
// THE VOCABULARY IS COMPUTED, NOT LISTED.  `test_engine_parity.py` builds the expected set
// from `{line.call.method for arch in ALL_ARCHS for line in listing(arch).lines}` and
// compares it to `methods()`.  Add a thirteenth method to `listing.py` and that test goes
// red NAMING the method, before any numeric diff runs.

// THE VOCABULARY IS THE DISPATCHER.  It used to be three hand-written arrays beside a
// fourth hand-written object (`CALLS`), and they disagreed: `SEED_METHODS` advertised
// `from_template`, `CALLS` implemented neither it nor `from_device`, and `renderStmt`
// carried a THIRD list that omitted `from_template` and so rendered it as a mutate.
// `methods()` feeds the "(have: ...)" text of BOTH refusal messages, so the engine
// refused a verb using a list that named it.  Deriving the advertised set from the
// dispatched set makes "advertised implies dispatchable" true by construction rather
// than by a test -- and re-hard-coding the list is invisible to every differential
// bucket, so construction is the only place it can be enforced.
var KIND = {
  blank: 'seed', blank_device: 'seed', from_device: 'seed', from_template: 'seed',
  DeviceBuilder: 'build', 'd.site': 'build', 'd.junction': 'build',
  'd.segment': 'build', 'd.loop': 'build'
};
function _kindOf(method) { return own(KIND, method) ? KIND[method] : 'mutate'; }
function _methodsOfKind(kind) {
  var out = [];
  for (var m in CALLS) if (own(CALLS, m) && _kindOf(m) === kind) out.push(m);
  return out.sort(_cmpStr);
}
function methods() { return Object.keys(CALLS).sort(_cmpStr); }

// The template registry: `{stem: [call records]}`, handed over by the page (`D.templates`)
// or the parity harness.  Same contract as `setSchema`: the engine keeps no copy of its
// own, so a template can never drift from the `.arch.json` it was read out of.
var TEMPLATES = null;
// What an un-named `template=` resolves to.  NOT a literal: `qccd/api.py` owns the value
// (`DEFAULT_TEMPLATE`, used by `_template_doc`) and ships it in the page's data blob, the
// same way the schema and the generator defaults travel.  A stem written down here would
// be one more hand-copied constant, which is the shape of bug this file keeps deleting.
var TEMPLATE_DEFAULT = null;

function setTemplates(map, dflt) {
  if (map === null || map === undefined) { TEMPLATES = null; TEMPLATE_DEFAULT = null; return; }
  if (typeof map !== 'object') {
    throw new EngineError('setTemplates needs {stem: [call records]} as produced by ' +
                          'qccd/arch/listing.py template_records()');
  }
  TEMPLATES = map;
  TEMPLATE_DEFAULT = dflt === undefined || dflt === null ? null : String(dflt);
}
function templateNames() { return TEMPLATES ? Object.keys(TEMPLATES).sort(_cmpStr) : []; }
function templateDefault() { return TEMPLATE_DEFAULT; }

// `str(template or DEFAULT_TEMPLATE)`, with the default supplied rather than remembered.
function _templateKey(v) {
  if (v !== undefined && v !== null && String(v) !== '') return String(v);
  if (TEMPLATE_DEFAULT === null) {
    throw new EditError(
      'this page was emitted without a default template, so an un-named `template=` ' +
      'cannot be resolved; name one of: ' + (templateNames().join(', ') || '(none)'),
      'unknown_template', 'from_template');
  }
  return TEMPLATE_DEFAULT;
}

// Replay a template's declaring records onto a fresh state.  A template the page does not
// carry is refused as a fact about the DATA -- naming what IS registered -- never as a
// fact about the verb, which is what `'from_template' is not an editable method` used to
// claim while `methods()` listed it.
function _applyTemplate(key, name) {
  if (!TEMPLATES || !own(TEMPLATES, key)) {
    throw new EditError(
      'unknown template ' + pyRepr(key) + ' (this page carries: ' +
      (templateNames().join(', ') || '(none)') + ')', 'unknown_template', 'from_template');
  }
  var st = _blankState(name); st.seeded = true;
  var recs = TEMPLATES[key] || [];
  for (var i = 0; i < recs.length; i++) st = applyCall(st, recs[i]);
  st.name = name;
  st.description = null;
  st.provenance = {};
  return st;
}

function _blankState(name) {
  return { seeded: false,
           name: name === undefined ? 'custom' : name, description: null, provenance: {},
           device: null, zone_types: {},
           primitives: { curves: {}, degree_curves: {}, scalars: {} },
           control: {}, heating: {}, species: {}, budget: {},
           builder: null };
}

function _zoneBlock(zones) {
  var out = {};
  if (!zones) return out;
  if (Array.isArray(zones)) {
    for (var i = 0; i < zones.length; i++) out[String(zones[i])] = { capacity: 1 };
  } else {
    for (var k in zones) if (own(zones, k)) out[String(k)] = _shallow(zones[k]);
  }
  return out;
}
function _shallow(o) {
  var d = {};
  for (var k in o) if (own(o, k)) d[k] = o[k];
  return d;
}
function _isPlainObject(v) {
  // must match Python's `isinstance(v, Mapping)`: TRUE for object literals, FALSE for
  // arrays.  An array assigned over an array REPLACES, it does not concatenate.
  return v !== null && typeof v === 'object' && !Array.isArray(v) && !(v instanceof PyFloat);
}

// `resolve_capacities` (device.py).  Note `if cap and cap != node.capacity`: a zone
// capacity of ZERO is silently skipped, so `set_zone(z, capacity=0)` leaves every site on
// its old capacity and the document still saves clean.  That is faithfully mirrored, and
// separately LINTED, because nothing in R1-R18 notices it.
function resolveCapacities(st) {
  if (!st.device) return st;
  for (var nid in st.device.nodes) if (own(st.device.nodes, nid)) {
    var n = st.device.nodes[nid];
    if (n.kind !== 'site' || n.zone === null || n.zone === undefined) continue;
    if (n.capacity_explicit) continue;
    var z = st.zone_types[n.zone];
    var cap = Math.trunc(Number((z && z.capacity) || 0));
    if (cap && cap !== n.cap) n.cap = cap;
  }
  return st;
}

function _requireDevice(st, method) {
  if (!st.device) {
    throw new EditError('no geometry yet: ' + method + ' needs a Machine.blank(...) first',
                        'no_device', method);
  }
}

function _curvePoints(points, table, source) {
  var pts = [];
  for (var i = 0; i < points.length; i++) {
    var p = points[i], rec;
    if (Array.isArray(p)) {
      rec = { us: new PyFloat(_finite(p[0], 'a curve point us', 'set_curve')),
              quanta: new PyFloat(_finite(p[1], 'a curve point quanta', 'set_curve')),
              table: table, source: source };
    } else {
      // `{"table": table, "source": source, **dict(p)}` -- the point's OWN table/source
      // override the call-level defaults.  Python coerces us/quanta to float in the tuple
      // branch only; `api.py` was fixed to coerce in both, because JS has no int/float
      // distinction and could not otherwise reproduce `5` vs `5.0` in the exported JSON.
      rec = { table: table, source: source };
      for (var k in p) if (own(p, k)) rec[k] = p[k];
      rec.us = new PyFloat(_finite(rec.us, 'a curve point us', 'set_curve'));
      rec.quanta = new PyFloat(_finite(rec.quanta, 'a curve point quanta', 'set_curve'));
    }
    pts.push(rec);
  }
  return pts;
}


// THE SEAL GUARD.  `Machine.blank_device` / `Machine.from_device` hand the device to
// `Architecture.from_json`, which runs, IN THIS ORDER: the dangling-reference guard the
// constructor applies before it serializes; check(doc) against ARCH_SCHEMA;
// Device.from_json; resolve_capacities; check_structure; the undeclared-zone check.
// Nothing in this file ran ANY of that, so every device Python refuses -- 403 of 403 in
// the build corpus -- was built here without complaint, priced, drawn and exported into a
// file Python would not load.  Both mirrors already shipped (`QCCD.validateDocument`,
// `QCCDEdit.checkStructure`); this is the call site they never had.
//
// The ORDER is the contract, not a detail: a device with both a bad id and a dangling
// endpoint must be refused by the same one of the two on both sides, or the error index
// and the message disagree while the verdict agrees -- which is exactly the shape of
// agreement a verdict-only comparison waves through.
function _sealDevice(st, name) {
  var dev = st.device, nid, sid, lid, i;
  if (!dev || !dev.nodes) {
    throw new EditError("geometry.generator is 'explicit' but the document carries no `nodes`",
                        'ExpansionError', 'blank_device');
  }
  // 1. dangling references -- `Device.to_json` computes `all_corners`, which walks every
  //    loop and reads `nodes[nxt].pos`, so this is what `_geometry_of` refuses first.
  var dangling = [];
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var sg = dev.segments[sid];
    if (!(sg.a in dev.nodes)) dangling.push("segment '" + sid + "': unknown endpoint '" + sg.a + "'");
    if (!(sg.b in dev.nodes)) dangling.push("segment '" + sid + "': unknown endpoint '" + sg.b + "'");
  }
  for (lid in dev.loops) if (own(dev.loops, lid)) {
    var lp = dev.loops[lid];
    for (i = 0; i < lp.nodes.length; i++) {
      if (!(lp.nodes[i] in dev.nodes)) {
        dangling.push("loop '" + lid + "': unknown node '" + lp.nodes[i] + "'");
      }
    }
  }
  if (dangling.length) {
    throw new EditError(dangling.length + " structural error(s) in '" + name + "':\n  " +
                        dangling.join('\n  '), 'ExpansionError', 'blank_device');
  }
  // 2. the schema, which is where an empty node list, a bad id and an out-of-range
  //    capacity are all caught -- `check(doc)` is the first thing `from_json` does.
  var doc = serialize(st);
  var v = validateDocument(doc, SCHEMA);
  if (v.length) {
    throw new EditError(v.length + ' schema error(s):\n  ' + v.join('\n  '),
                        'ValidationError', 'blank_device');
  }
  // 3. `check_structure` plus the undeclared-zone check `Architecture.from_json` runs
  //    beside it.  One list, one count, one message -- exactly as Python assembles it.
  var errs = globalThis.QCCDEdit.checkStructure(dev);
  var zs = [], have = [];
  for (var z in st.zone_types) if (own(st.zone_types, z)) have.push(z);
  have.sort(_cmpStr);
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    var nz = dev.nodes[nid].zone;
    if (nz !== null && nz !== undefined && !own(st.zone_types, nz)) {
      zs.push("node '" + nid + "': no zone type '" + nz + "' is declared (have: " +
              (have.join(', ') || 'none') + ")");
    }
  }
  errs = errs.concat(zs);
  if (errs.length) {
    throw new EditError(errs.length + " structural error(s) in '" + name + "':\n  " +
                        errs.join('\n  '), 'ExpansionError', 'blank_device');
  }
  return st;
}

var CALLS = {

  // -- seeds ------------------------------------------------------------------------
  blank: function (st, args, kw) {
    var generator = args[0];
    if (generator === undefined) {
      // The defect this interpreter was built on: `listing.py` emitted the geometry
      // statement with `args: []`, so the generator name survived only in `target`, and
      // replaying the STRUCTURED form raised TypeError on 9 of 9 shipped architectures.
      // The listing now puts it in `args`; refusing loudly here is what keeps it there.
      throw new EditError(
        "Machine.blank() needs the generator name as its first positional argument; " +
        "the listing record must carry it in `args`, not only in `target`",
        'missing_generator', 'blank');
    }
    var params = {}, name = 'custom', zones = [];
    for (var k in kw) if (own(kw, k)) {
      if (k === 'name') name = String(kw[k]);
      else if (k === 'zones') zones = kw[k];
      else params[k] = kw[k];
    }
    var fresh = _blankState(name);
    fresh.zone_types = _zoneBlock(zones);
    fresh.device = expandGenerator(String(generator), params, fresh.zone_types);
    return resolveCapacities(fresh);
  },

  blank_device: function (st, args, kw) {
    if (!st.builder) {
      throw new EditError('blank_device needs a DeviceBuilder to have been built first',
                          'no_builder', 'blank_device');
    }
    var fresh = _blankState(kw.name === undefined ? 'custom' : String(kw.name));
    fresh.zone_types = _zoneBlock(kw.zones || _zonesOfDevice(st.builder));
    // DEEP COPY, then keep the builder: `Machine.blank_device` calls `builder.build()`,
    // which copies, and `apply_call` returns `(machine, builder)` -- so in Python the
    // builder survives a seed AND does not see `resolve_capacities`.  Aliasing the two
    // here made a second seed price the first seed's resolved capacities.
    fresh.device = _deep(st.builder);
    fresh.builder = st.builder;
    return _sealDevice(resolveCapacities(fresh),
                       kw.name === undefined ? 'custom' : String(kw.name));
  },

  // `Machine.<generator>(..., template=...)`, i.e. `api.py::Machine._gen`: take a
  // template's zone types, primitive curves and control block, then expand the geometry
  // ON TOP of them -- the order matters, because a generator cannot place a site in a
  // zone that does not exist at expansion time.
  //
  // Python reads `arch/<stem>.arch.json` off disk.  A browser has no filesystem, so the
  // page hands the engine each template AS THE RECORDS THAT DECLARE IT and this replays
  // them onto a fresh state.  That is deliberately not a second document deserializer:
  // the template is expressed in the one language both halves already agree on, and the
  // parity bucket replays the same records through `apply_program` on the Python side.
  from_template: function (st, args, kw) {
    var gen = args[0] === undefined ? kw.generator : args[0];
    if (gen === undefined || gen === null) {
      throw new EditError('a template seed needs its generator name in `args`',
                          'missing_generator', 'from_template');
    }
    var fresh = _applyTemplate(_templateKey(kw.template),
                               kw.name === undefined ? String(gen) : String(kw.name));
    var params = {};
    for (var k in kw) if (own(kw, k) && k !== 'name' && k !== 'template' && k !== 'generator') {
      params[k] = kw[k];
    }
    fresh.device = expandGenerator(String(gen), params, fresh.zone_types);
    return resolveCapacities(fresh);
  },

  from_device: function (st, args, kw) {
    if (!st.builder) {
      throw new EditError('from_device needs a DeviceBuilder to have been built first',
                          'no_builder', 'from_device');
    }
    var fresh = _applyTemplate(_templateKey(kw.template),
                               kw.name === undefined ? 'custom' : String(kw.name));
    fresh.device = _deep(st.builder);
    fresh.builder = st.builder;
    return _sealDevice(resolveCapacities(fresh),
                       kw.name === undefined ? 'custom' : String(kw.name));
  },

  DeviceBuilder: function (st, args, kw) {
    st.builder = _dev({}, {}, {}, args[0] === undefined ? 'explicit' : String(args[0]),
                      _shallow(kw));
    return st;
  },
  'd.site': function (st, args, kw) { return _dBuild(st, args, kw, 'site'); },
  'd.junction': function (st, args, kw) {
    // `DeviceBuilder.junction(id, *pos, labels=())` -- there is no `zone` and no
    // `capacity`, and Python raises TypeError on either.  Refuse with the same words.
    for (var _k in kw) if (own(kw, _k) && _k !== 'labels') {
      throw new EditError("DeviceBuilder.junction() got an unexpected keyword argument '" +
                          _k + "'", 'TypeError', 'd.junction');
    }
    return _dBuild(st, args, kw, 'junction');
  },
  'd.segment': function (st, args, kw) {
    _builder(st, 'd.segment');
    st.builder.segments[String(args[0])] = _seg(
      String(args[0]), String(args[1]), String(args[2]),
      kw.length === undefined ? 1.0 : _finite(kw.length, 'a segment length', 'd.segment'),
      kw.capacity === undefined ? 1
        : Math.trunc(_finite(kw.capacity, 'a segment capacity', 'd.segment')),
      kw.loop === undefined ? null : kw.loop,
      kw.labels ? kw.labels.slice() : []);
    return st;
  },
  'd.loop': function (st, args, kw) {
    _builder(st, 'd.loop');
    st.builder.loops[String(args[0])] = _loop(
      String(args[0]), (args[1] || []).slice(),
      kw.closed === undefined ? true : !!kw.closed,
      kw.kind === undefined ? 'ring' : String(kw.kind),
      kw.note === undefined ? null : kw.note);
    return st;
  },

  // -- the twelve retuning methods ---------------------------------------------------

  describe: function (st, args, kw) {
    var d = args[0] === undefined ? '' : String(args[0]);
    st.description = d ? d : null;      // an EMPTY STRING becomes null, as in Python
    for (var k in kw) if (own(kw, k)) st.provenance[k] = kw[k];
    return st;
  },

  set_zone: function (st, args, kw) {
    var zone = String(args[0]);
    // twin of `Machine.set_zone`: a capacity below 1 is refused, not stored and ignored
    var cap = own(kw, 'capacity') ? unbox(kw.capacity) : undefined;
    if (typeof cap === 'number' && cap < 1) {
      throw new EditError('a zone type must be able to hold at least one ion', 'zone_cap_lt_1', 'set_zone');
    }
    // an UNKNOWN zone is created with {capacity: 1} and then updated -- no error
    if (!own(st.zone_types, zone)) st.zone_types[zone] = { capacity: 1 };
    for (var k in kw) if (own(kw, k)) st.zone_types[zone][k] = kw[k];
    return resolveCapacities(st);
  },

  set_site_capacity: function (st, args, kw) {
    _requireDevice(st, 'set_site_capacity');
    var capacity = Math.trunc(_finite(args[1], 'a site capacity', 'set_site_capacity'));
    if (capacity < 1) {
      throw new EditError('a site must be able to hold at least one ion',
                          'cap_lt_1', 'set_site_capacity');
    }
    var names = typeof args[0] === 'string' ? [args[0]] : args[0];
    for (var i = 0; i < names.length; i++) {
      var nid = String(names[i]);
      if (!own(st.device.nodes, nid)) {
        throw new EditError('no such site ' + pyRepr(nid) + ' on ' + st.name,
                            'no_such_site', 'set_site_capacity');
      }
      if (st.device.nodes[nid].kind !== 'site') {
        throw new EditError(pyRepr(nid) + ' is a junction; it holds no ions',
                            'not_a_site', 'set_site_capacity');
      }
      st.device.nodes[nid].cap = capacity;
      st.device.nodes[nid].capacity_explicit = true;
    }
    return st;
  },

  set_segment_length: function (st, args, kw) {
    _requireDevice(st, 'set_segment_length');
    var length = _finite(args[1], 'a segment length', 'set_segment_length');
    if (!(length > 0)) {
      throw new EditError('a segment must have positive length',
                          'length_lte_0', 'set_segment_length');
    }
    var names = typeof args[0] === 'string' ? [args[0]] : args[0];
    for (var i = 0; i < names.length; i++) {
      var sid = String(names[i]);
      if (!own(st.device.segments, sid)) {
        throw new EditError('no such segment ' + pyRepr(sid) + ' on ' + st.name,
                            'no_such_segment', 'set_segment_length');
      }
      st.device.segments[sid].length = new PyFloat(length);
    }
    return st;
  },

  move_site: function (st, args, kw) {
    _requireDevice(st, 'move_site');
    var nid = String(args[0]);
    if (!own(st.device.nodes, nid)) {
      throw new EditError('no such node ' + pyRepr(nid) + ' on ' + st.name,
                          'no_such_node', 'move_site');
    }
    var pos = [];
    for (var i = 1; i < args.length; i++) pos.push(_coord(unbox(args[i]), 'position'));
    // a drag moves a node INSIDE its layer: (x, y) given to a node of a machine built in
    // layers keeps the node's z (`Machine.move_site`)
    var was = st.device.nodes[nid].pos;
    if (pos.length === 2 && was.length === 3) pos.push(was[2]);
    st.device.nodes[nid].pos = pos;
    return st;
  },

  set_curve: function (st, args, kw) {
    var name = String(args[0]);
    var table = kw.table === undefined ? 'local' : String(kw.table);
    var source = kw.source === undefined ? null : kw.source;
    st.primitives.curves[name] = _curvePoints(args[1] || [], table, source);
    return st;
  },

  set_degree_curve: function (st, args, kw) {
    var name = String(args[0]);
    var degree = Math.trunc(Number(unbox(args[1])));
    var table = kw.table === undefined ? 'local' : String(kw.table);
    var source = kw.source === undefined ? null : kw.source;
    // MERGES into the existing degree map; it does not replace the whole thing
    if (!own(st.primitives.degree_curves, name)) st.primitives.degree_curves[name] = {};
    st.primitives.degree_curves[name][degree] = _curvePoints(args[2] || [], table, source);
    return st;
  },

  set_primitive: function (st, args, kw) {
    var name = String(args[0]);
    if (!own(st.primitives.scalars, name)) st.primitives.scalars[name] = {};
    for (var k in kw) if (own(kw, k)) st.primitives.scalars[name][k] = kw[k];
    return st;
  },

  declare_class: function (st, args, kw) {
    var cid = String(args[0]);
    var classes = st.control.classes ? _shallow(st.control.classes) : {};
    var extra = [], old = classes.extra || [];
    for (var i = 0; i < old.length; i++) if (old[i].id !== cid) extra.push(old[i]);
    // RE-DECLARATION MOVES THE CLASS TO THE END AND REPLACES IT WHOLESALE -- no field
    // merge, so a re-declared class loses any field the new call does not name.  That
    // ordering is user-visible in the emitted Python and is diffed byte for byte.
    var rec = { id: cid };
    for (var k in kw) if (own(kw, k)) rec[k] = kw[k];
    extra.push(rec);
    classes.extra = extra;
    st.control.classes = classes;
    return st;
  },

  set_control: function (st, args, kw) {
    for (var k in kw) if (own(kw, k)) {
      // ONE LEVEL DEEP.  A wholesale replacement would destroy the `extra` list
      // `declare_class` maintains, which is why `listing.py` emits set_control BEFORE the
      // declare_class block.
      if (_isPlainObject(kw[k]) && _isPlainObject(st.control[k])) {
        var merged = _shallow(st.control[k]);
        for (var j in kw[k]) if (own(kw[k], j)) merged[j] = kw[k][j];
        st.control[k] = merged;
      } else {
        st.control[k] = kw[k];
      }
    }
    return st;
  },

  set_wiring: function (st, args, kw) {
    var w = st.control.wiring ? _shallow(st.control.wiring) : {};
    for (var k in kw) if (own(kw, k)) w[k] = kw[k];
    st.control.wiring = w;
    return st;
  },

  set_heating: function (st, args, kw) { return _mergeBlock(st, 'heating', kw); },
  set_species: function (st, args, kw) { return _mergeBlock(st, 'species', kw); },
  set_budget: function (st, args, kw) { return _mergeBlock(st, 'budget', kw); }
};

function _mergeBlock(st, block, kw) {
  for (var k in kw) if (own(kw, k)) st[block][k] = kw[k];
  return st;
}
function _builder(st, method) {
  if (!st.builder) throw new EditError(method + ' needs a DeviceBuilder first', 'no_builder', method);
}
function _dBuild(st, args, kw, kind) {
  _builder(st, 'd.' + kind);
  var nid = String(args[0]);
  // TWO, OR THREE.  (x, y) is a node of a planar machine and (x, y, z) a node of one built
  // in layers; `DeviceBuilder.site` takes both and refuses one coordinate, which this
  // mirror would read as NaN.  Refuse it here, at the same statement and in the same words.
  if (args.length - 1 !== 2 && args.length - 1 !== 3) {
    throw new EditError('DeviceBuilder.' + kind + '(' + pyRepr(nid) + ', ...) needs ' +
                        'two coordinates (x, y) or three (x, y, z), got ' + (args.length - 1),
                        'ExpansionError', 'd.' + kind);
  }
  var n = _node(nid, _finite(args[1], 'an x coordinate', 'd.' + kind),
                _finite(args[2], 'a y coordinate', 'd.' + kind), kind,
                kw.zone === undefined ? null : kw.zone,
                kw.capacity === undefined ? 0
                  : Math.trunc(_finite(kw.capacity, 'a site capacity', 'd.' + kind)),
                kw.labels ? kw.labels.slice() : [],
                args.length - 1 === 3 ? _finite(args[3], 'a z coordinate', 'd.' + kind) : undefined);
  // `capacity_explicit=bool(capacity)` in `DeviceBuilder.site` -- a capacity of ZERO
  // means INHERIT, not "explicitly zero", and a NEGATIVE one is explicit (bool(-2) is
  // True), which is what lets the schema refuse it rather than the zone quietly
  // overwriting it.  Keying on the kwarg being PRESENT made `d.site(..., capacity=0)`
  // keep capacity 0 through `resolve_capacities` and then fail `check_structure`, on a
  // statement Python accepts; keying on `> 0` let a negative capacity be resolved away.
  if (n.cap !== 0) n.capacity_explicit = true;
  st.builder.nodes[nid] = n;
  return st;
}
function _zonesOfDevice(dev) {
  var set = new Set();
  for (var nid in dev.nodes) if (own(dev.nodes, nid)) {
    var z = dev.nodes[nid].zone;
    if (z !== null && z !== undefined) set.add(z);
  }
  return Array.from(set).sort(_cmpStr);
}

// `apply(state, {method, args, kwargs})` -- pure in the sense that it never touches the
// caller's state; the state is deep-copied on entry so a refused statement leaves the
// last good architecture on the stage rather than a half-applied one.
function applyCall(state, call) { return _applyOn(state, call, false); }
// `owned`: the caller holds the only reference to `state` and drops it if the statement is
// refused, so the statement may write into it.  `applyProgram` replays a listing that way: a
// copy per statement is a copy of the whole machine per node, which on a machine of thousands
// of traps is most of a page's start.
function _applyOn(state, call, owned) {
  var method = call && call.method;
  // A PROGRAMME STATEMENT IS REFUSED BY MESSAGE, never skipped.  Silence is the enemy this
  // whole page is built against: a `p.rotate(-3)` quietly dropped from an architecture
  // replay would leave the user with a programme they wrote and a page that does not run
  // it, and nothing anywhere would say so.
  if (call && (call.lane === 'prog' || call.lane === 'progseed')) {
    throw new EditError(
      pyRepr(method) + ' is a programme statement, not an architecture edit; it belongs ' +
      'in the programme lane (`p.` verbs: ' + programMethods().join(', ') + ')',
      'wrong_lane', method);
  }
  var fn = own(CALLS, method) ? CALLS[method] : null;
  if (!fn) {
    throw new EditError(pyRepr(method) + ' is not an editable method (have: ' +
                        methods().join(', ') + ')', 'unknown_method', method);
  }
  var st = state ? (owned ? state : cloneState(state)) : _blankState();
  // `apply_call` refuses a MUTATE verb when `machine is None`; nothing here did, so
  // `set_zone` before any seed built a zero-node architecture in the browser and raised
  // `no_machine` in Python.  NOT keyed on `st.device`: `_applyTemplate` legitimately
  // replays a template's own `set_zone` records onto a device-less state, because in
  // Python a template is a DOCUMENT off disk and never crosses `apply_call` at all.
  if (_kindOf(method) === 'mutate' && !st.seeded) {
    throw new EditError('no geometry yet: ' + method + ' needs a Machine.blank(...) first',
                        'no_machine', method);
  }
  var out = fn(st, (call.args || []).slice(), call.kwargs || {});
  if (_kindOf(method) === 'seed') out.seeded = true;
  return out;
}

function applyProgram(calls) {
  var st = null;
  for (var i = 0; i < calls.length; i++) {
    try {
      st = _applyOn(st, calls[i], true);
    } catch (err) {
      return { error: { code: err.code || 'error', method: (calls[i] || {}).method,
                        index: i, message: err.message } };
    }
  }
  return { ok: st };
}

function cloneState(st) {
  return {
    seeded: !!st.seeded,
    name: st.name, description: st.description, provenance: _deep(st.provenance),
    device: st.device ? _deep(st.device) : null,
    zone_types: _deep(st.zone_types), primitives: _deep(st.primitives),
    control: _deep(st.control), heating: _deep(st.heating),
    species: _deep(st.species), budget: _deep(st.budget),
    builder: st.builder ? _deep(st.builder) : null
  };
}
function _deep(v) {
  if (v === null || v === undefined) return v;
  if (v instanceof PyFloat) return new PyFloat(v.v);
  if (Array.isArray(v)) { var a = []; for (var i = 0; i < v.length; i++) a.push(_deep(v[i])); return a; }
  if (typeof v === 'object') {
    var o = {};
    for (var k in v) if (own(v, k)) o[k] = _deep(v[k]);
    return o;
  }
  return v;
}

// =====================================================================================
// 6. SERIALIZE -- Architecture.to_json(expanded=True), key for key
// =====================================================================================

// THE SCHEMA IS DATA, NOT CODE.  `qccd/arch/schema.py::export_schema()` puts the whole
// `ARCH_SCHEMA` dict -- every enum, every array bound, every id pattern, and the version
// string -- into the page's data blob, and `setSchema` hands it to this file at startup.
// Nothing about the schema is written down in JavaScript.
//
// This replaces `var SCHEMA_VERSION = '0.2'`, which was a hand-copied constant: exactly
// the second-source-of-truth this codebase keeps getting bitten by.  A version bump in
// schema.py now reaches the browser by rebuilding the page and cannot be forgotten,
// because there is nothing left to forget.
var SCHEMA = null;
function setSchema(s) {
  if (!s || !s.root || typeof s.version !== 'string') {
    throw new EngineError(
      'setSchema needs {version, root} as produced by qccd/arch/schema.py export_schema(); ' +
      'the engine keeps no copy of the schema and cannot validate or serialize without it');
  }
  SCHEMA = s;
  return SCHEMA;
}
function schema() { return SCHEMA; }
function schemaVersion() {
  if (!SCHEMA) throw new EngineError('no schema loaded: call QCCD.setSchema(D.schema) first');
  return SCHEMA.version;
}

// ---------------------------------------------------------------- the validator
//
// A line-for-line mirror of `qccd/arch/schema.py::_walk`, MESSAGE TEXT INCLUDED --
// `tests/test_engine_parity.py`'s `schema` bucket walks thousands of documents (the nine
// shipped architectures, their expanded forms, and ten families of one-token mutation)
// through BOTH walkers and diffs the error lists at tolerance zero.  A mirror that
// refuses different things, or refuses the same things with different words, is not a
// mirror.

function _schemaTypename(v) {
  if (v === null || v === undefined) return 'null';
  if (typeof v === 'boolean') return 'boolean';
  // `Number.isFinite`, not `typeof`: NaN and +-Infinity are `typeof 'number'` and would
  // pass the walker in memory, then become the `null` the walker correctly refuses only
  // after `JSON.stringify`.  A document that validates and then serializes into one that
  // does not is the worst of both.
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return 'non-finite number';
    // Above 1e21 `JSON.stringify` switches to exponential notation and `json.loads` reads
    // the result back as a Python FLOAT, so an integral JS number stops being an integer
    // the moment it crosses the blob.  Reporting it as 'integer' here let
    // `set_site_capacity("S0", 1e308)` pass every browser check and then be refused by
    // Python with "expected integer, got number".  `schema.py::_numtext` already carries
    // this divergence in its MESSAGE text; it was missing from the TYPE test.
    if (Number.isInteger(v) && Math.abs(v) < 1e21) return 'integer';
    return 'number';
  }
  if (typeof v === 'string') return 'string';
  if (Array.isArray(v)) return 'array';
  if (typeof v === 'object') return 'object';
  return typeof v;
}

// `qccd/arch/schema.py::_numtext`, character for character.  See its docstring: JSON has
// one number type, so Python's int/float distinction cannot survive the blob, and the
// message is written so that it does not need to.
function _schemaNum(x) {
  if (typeof x === 'boolean') return String(x);
  // `abs < 1e16` is Python's guard, not decoration: above it `str(int(f))` and `repr(f)`
  // diverge (`-1.2345678901234568e+20` against `-123456789012345680000`) and JS's
  // `String` follows the WRONG one of the two.  The schema-bucket corpus plants numbers
  // on both sides of that line for exactly this reason.
  if (Number.isInteger(x) && Math.abs(x) < 1e16) return String(x);
  return _pyFloatRepr(x);
}

// Python's `re.match` anchors at the START and not at the end.  Every pattern in the
// schema carries its own anchors, but one that did not must behave identically on both
// sides, so the start anchor is applied here rather than assumed.
function _schemaMatch(pat, str) { return new RegExp('^(?:' + pat + ')').test(str); }

function _schemaWalk(value, spec, path, errors) {
  var kind = spec.type, i, k;
  if (kind === 'any') return;
  if (kind === 'null') {
    if (value !== null && value !== undefined) {
      errors.push(path + ': expected null, got ' + _schemaTypename(value));
    }
    return;
  }
  if (kind === 'union') {
    for (i = 0; i < spec.options.length; i++) {
      var trial = [];
      _schemaWalk(value, spec.options[i], path, trial);
      if (!trial.length) return;
    }
    var opts = [];
    for (i = 0; i < spec.options.length; i++) opts.push(spec.options[i].type);
    errors.push(path + ': matched none of the allowed forms (' + opts.join(', ') +
                '); got ' + _schemaTypename(value));
    return;
  }
  if (kind === 'boolean') {
    if (typeof value !== 'boolean') {
      errors.push(path + ': expected boolean, got ' + _schemaTypename(value));
    }
    return;
  }
  if (kind === 'integer') {
    // `_schemaTypename` is the authority on what counts as an integer HERE, because it
    // knows what survives the JSON round trip: `Number.isInteger(1e308)` is true, but
    // `JSON.stringify` writes `1e+308` and Python reads that back as a float, so the
    // browser passed a document Python then refused. Testing `Number.isInteger` directly
    // reintroduced exactly the divergence the typename function exists to model.
    if (_schemaTypename(value) !== 'integer') {
      errors.push(path + ': expected integer, got ' + _schemaTypename(value));
      return;
    }
    if (own(spec, 'min') && value < spec.min) {
      errors.push(path + ': ' + _schemaNum(value) + ' is below the minimum ' + _schemaNum(spec.min));
    }
    if (own(spec, 'max') && value > spec.max) {
      errors.push(path + ': ' + _schemaNum(value) + ' is above the maximum ' + _schemaNum(spec.max));
    }
    return;
  }
  if (kind === 'number') {
    if (typeof value !== 'number') {
      errors.push(path + ': expected number, got ' + _schemaTypename(value));
      return;
    }
    if (own(spec, 'min') && value < spec.min) {
      errors.push(path + ': ' + _schemaNum(value) + ' is below the minimum ' + _schemaNum(spec.min));
    }
    if (own(spec, 'max') && value > spec.max) {
      errors.push(path + ': ' + _schemaNum(value) + ' is above the maximum ' + _schemaNum(spec.max));
    }
    return;
  }
  if (kind === 'string') {
    if (typeof value !== 'string') {
      errors.push(path + ': expected string, got ' + _schemaTypename(value));
      return;
    }
    if (spec.enum && spec.enum.indexOf(value) < 0) {
      var allowed = [];
      for (i = 0; i < spec.enum.length; i++) allowed.push(pyRepr(spec.enum[i]));
      errors.push(path + ': ' + pyRepr(value) + ' is not one of ' + allowed.join(', '));
    }
    if (spec.pattern && !_schemaMatch(spec.pattern, value)) {
      errors.push(path + ': ' + pyRepr(value) + ' does not match ' + spec.pattern);
    }
    return;
  }
  if (kind === 'array') {
    if (!Array.isArray(value)) {
      errors.push(path + ': expected array, got ' + _schemaTypename(value));
      return;
    }
    if (own(spec, 'min') && value.length < spec.min) {
      errors.push(path + ': needs at least ' + spec.min + ' item(s), has ' + value.length);
    }
    if (own(spec, 'max') && value.length > spec.max) {
      errors.push(path + ': allows at most ' + spec.max + ' item(s), has ' + value.length);
    }
    if (spec.items) {
      for (i = 0; i < value.length; i++) {
        _schemaWalk(value[i], spec.items, path + '[' + i + ']', errors);
      }
    }
    return;
  }
  if (kind === 'map') {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      errors.push(path + ': expected object, got ' + _schemaTypename(value));
      return;
    }
    for (k in value) if (own(value, k)) {
      if (spec.keys && !_schemaMatch(spec.keys, String(k))) {
        errors.push(path + ': key ' + pyRepr(String(k)) + ' does not match ' + spec.keys);
      }
      _schemaWalk(value[k], spec.values, path + '.' + k, errors);
    }
    return;
  }
  if (kind === 'object') {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      errors.push(path + ': expected object, got ' + _schemaTypename(value));
      return;
    }
    var props = spec.props || {}, req = spec.required || [];
    for (i = 0; i < req.length; i++) {
      if (!own(value, req[i])) errors.push(path + ': missing required key ' + pyRepr(req[i]));
    }
    var allowExtra = !!spec.additional;
    for (k in value) if (own(value, k)) {
      if (own(props, k)) _schemaWalk(value[k], props[k], path + '.' + k, errors);
      else if (!allowExtra) {
        var near = Object.keys(props).sort(_cmpStr).slice(0, 8).join(', ');
        errors.push(path + ': unknown key ' + pyRepr(k) + ' (known keys: ' + near + ')');
      }
    }
    return;
  }
  throw new EngineError('unhandled schema node type ' + pyRepr(kind) + ' at ' + path);
}

// `qccd/arch/schema.py::validate_document`.  Returns the error list; it never throws for
// a bad DOCUMENT -- only for a missing SCHEMA, which is a wiring fault, not a user error.
function validateDocument(doc, sch) {
  sch = sch || SCHEMA;
  if (!sch || !sch.root) {
    throw new EngineError(
      'validateDocument needs the schema shipped from qccd/arch/schema.py; the page ' +
      'carries it at D.schema and this file keeps no copy of its own');
  }
  var errors = [];
  _schemaWalk(doc, sch.root, '$', errors);
  if (doc !== null && typeof doc === 'object' && !Array.isArray(doc)) {
    var v = doc.schema_version;
    if (typeof v === 'string' && v !== sch.version) {
      errors.push('$.schema_version: ' + pyRepr(v) + ' but this build speaks ' + pyRepr(sch.version));
    }
  }
  return errors;
}

function serialize(st, opts) {
  opts = opts || {};
  var doc = { name: st.name, schema_version: schemaVersion() };
  if (st.description) doc.description = st.description;
  if (_nonEmpty(st.provenance)) doc.provenance = _json(st.provenance);
  doc.geometry = _json(deviceToJson(st.device));
  doc.zone_types = _json(st.zone_types);
  if (_nonEmpty(st.control)) doc.control = _json(st.control);
  doc.primitives = _json(primitivesToJson(st.primitives));
  if (_nonEmpty(st.heating)) doc.heating = _json(st.heating);
  if (_nonEmpty(st.species)) doc.species = _json(st.species);
  if (_nonEmpty(st.budget)) doc.budget = _json(st.budget);
  return doc;
}

// A JSON document has ONE number type, so the PyFloat boxes are stripped here.  They exist
// only so the TEXT surface can tell `length=1.0` from `capacity=1` -- the schema does care
// (`capacity`, `degree` and the degree-curve keys are `{"type": "integer"}`) and `_lit`
// re-emits floats with their `.0`.  Keeping the tag out of the serialized document is what
// lets the two sides be compared with a plain JSON canonicaliser.
function _json(v) {
  if (v instanceof PyFloat) return v.v;
  if (v === null || v === undefined) return v;
  if (Array.isArray(v)) { var a = []; for (var i = 0; i < v.length; i++) a.push(_json(v[i])); return a; }
  if (typeof v === 'object') {
    var o = {};
    for (var k in v) if (own(v, k)) o[k] = _json(v[k]);
    return o;
  }
  return v;
}

function deviceToJson(dev) {
  if (!dev) return { generator: 'explicit', params: {}, nodes: [] };
  var corners = allCorners(dev), ce = cornerEndpoints(dev), deg = degrees(dev);
  // ONE ordered array, mirroring `Device.to_json`.  The sites/junctions split it
  // replaces could not record an order, and `grid` interleaves -- so a round trip
  // reordered the device, which moves `layout._bows`' centroid and can flip a bow sign.
  var nodes = [], nid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    var n = dev.nodes[nid];
    var d = { id: nid, pos: n.pos.slice(), kind: n.kind };
    if (n.kind === 'site' || n.cap) d.capacity = Math.trunc(n.cap || 0);
    if (n.capacity_explicit) d.capacity_explicit = true;
    if (n.zone !== null && n.zone !== undefined) d.zone_type = n.zone;
    if (n.labels && n.labels.length) d.labels = n.labels.slice();
    d.degree = deg.get(nid);
    d.corner = corners.has(nid);
    nodes.push(d);
  }
  var out = { generator: dev.generator, params: _deep(dev.params), nodes: nodes };
  out.segments = [];
  for (var sid in dev.segments) if (own(dev.segments, sid)) {
    var s = dev.segments[sid];
    var sj = { id: sid, ends: [s.a, s.b], length: s.length,
               capacity: Math.trunc(s.cap), loop: s.loop === undefined ? null : s.loop };
    if (s.labels && s.labels.length) sj.labels = s.labels.slice();
    sj.corner_endpoints = ce.get(sid) || 0;
    out.segments.push(sj);
  }
  var loops = [];
  for (var lid in dev.loops) if (own(dev.loops, lid)) {
    var l = dev.loops[lid];
    var lj = { id: lid, kind: l.kind, nodes: l.nodes.slice(), closed: !!l.closed };
    if (l.note) lj.note = l.note;
    loops.push(lj);
  }
  if (loops.length) out.loops = loops;
  return out;
}

function primitivesToJson(prims) {
  var out = {}, name, k;
  for (name in prims.curves) if (own(prims.curves, name)) {
    out[name] = { curve: prims.curves[name].map(_pointToJson) };
  }
  for (name in prims.degree_curves) if (own(prims.degree_curves, name)) {
    if (!own(out, name)) out[name] = {};
    var by = {}, degs = Object.keys(prims.degree_curves[name]).map(Number).sort(_cmpNum);
    for (var i = 0; i < degs.length; i++) {
      by[String(degs[i])] = prims.degree_curves[name][degs[i]].map(_pointToJson);
    }
    out[name].curve_by_degree = by;
  }
  for (name in prims.scalars) if (own(prims.scalars, name)) {
    if (!own(out, name)) out[name] = {};
    for (k in prims.scalars[name]) if (own(prims.scalars[name], k)) {
      out[name][k] = prims.scalars[name][k];
    }
  }
  return out;
}
function _pointToJson(p) {
  var d = { us: p.us, quanta: p.quanta, table: p.table === undefined ? 'qccdsim_jones' : p.table };
  if (p.source !== undefined && p.source !== null) d.source = p.source;
  if (p.label !== undefined && p.label !== null) d.label = p.label;
  return d;
}

// =====================================================================================
// 7. RE-PRICING -- extending the page's existing accumulator, not replacing it
// =====================================================================================
//
// The page ALREADY replays client-side: `applyFrame` accumulates per-ion n-bar from the
// architecture's own curve constants and reports out loud when it disagrees with the
// exported `checksum`.  That is the precedent for client-side pricing, so this extends it
// rather than inventing a second mechanism.
//
// What is added: the constants are now RE-DERIVED from the (possibly edited) architecture
// instead of baked, and cost / depth / us are accumulated alongside the quanta.  That buys
// a parity check for FREE and with zero extra payload: Python already ships `f.cost` and
// `f.steps` on every frame, so the engine recomputes them and diffs frame by frame -- on
// the deck page that is 1,579 independent comparison points, and totals-only agreement is
// explicitly not enough because a compensating error inside the programme cancels.
//
// WHAT IS DELIBERATELY NOT MIRRORED: routing and compilation (`qccd/compile/*`), the rule
// engine R2..R18 (~750 lines over a CycleView with occupancy history and drivability), and
// the control-plane drivability map.  A green rule badge for a check that did not run is
// worse than no badge, so after an edit every rule except the structural one is shown
// struck through and labelled stale, with the exact re-verify command.

// `min(pts, key=...)` is FIRST-WINS on a tie, so the comparison must be strict `<`.
// `<=` would silently pick the LAST tied point, and two points that tie on `us` but not on
// `quanta` are exactly what a two-table curve contains.
function pickPoint(points, policy) {
  policy = policy || {};
  var table = policy.table === undefined ? 'qccdsim_jones' : policy.table;
  var objective = policy.objective || 'fastest';
  var pts = points;
  if (table !== null && table !== undefined) {
    var restricted = [];
    for (var i = 0; i < points.length; i++) if (points[i].table === table) restricted.push(points[i]);
    if (restricted.length) pts = restricted;
  }
  if (!pts.length) throw new EngineError('operating-point policy selected no curve point');
  var key;
  if (objective === 'fastest') key = function (p) { return [num(p.us), num(p.quanta)]; };
  else if (objective === 'coolest') key = function (p) { return [num(p.quanta), num(p.us)]; };
  else if (objective === 'balanced') {
    var usRef = Infinity, qRef = Infinity, j;
    for (j = 0; j < pts.length; j++) usRef = Math.min(usRef, num(pts[j].us));
    for (j = 0; j < pts.length; j++) if (num(pts[j].quanta) > 0) qRef = Math.min(qRef, num(pts[j].quanta));
    if (!usRef) usRef = 1.0;
    if (!isFinite(qRef) || !qRef) qRef = 1.0;
    key = function (p) { return [num(p.us) / usRef + num(p.quanta) / qRef, num(p.us)]; };
  } else throw new EngineError('unknown operating-point objective ' + pyRepr(objective));
  var best = pts[0], bk = key(best);
  for (var k = 1; k < pts.length; k++) {
    var kk = key(pts[k]);
    if (kk[0] < bk[0] || (kk[0] === bk[0] && kk[1] < bk[1])) { best = pts[k]; bk = kk; }
  }
  return best;
}
function num(v) { return Number(unbox(v)); }

// STRICT coercion, mirroring Python's `float()` / `int()`, which RAISE on a value that is
// not a number.  `Number("abc")` is NaN and `typeof NaN === 'number'`, so a typed value
// passed every downstream guard -- `NaN < 1` is false, so even an explicit `if (x < 1)
// throw` did not fire -- and `JSON.stringify` turned it into `null`.  The page then
// reported zero problems and handed over a document Python refuses.  Refuse it here, at
// the same point Python does.
function _finite(v, what, method) {
  var n = Number(unbox(v));
  if (!Number.isFinite(n)) {
    throw new EditError(
      'could not convert ' + pyRepr(unbox(v)) + ' to a number for ' + what +
      '; a non-finite value serializes as null and the toolchain refuses the file',
      'not_a_number', method);
  }
  return n;
}


function _charge(cost, depth, us, quanta) {
  return { cost: cost, depth: depth, us: us, q: quanta || {} };
}
// `then`: cost/depth/us/quanta ALL ADD.
function _then(a, b) {
  var q = {}, k;
  for (k in a.q) if (own(a.q, k)) q[k] = a.q[k];
  for (k in b.q) if (own(b.q, k)) q[k] = (q[k] || 0) + b.q[k];
  return _charge(a.cost + b.cost, a.depth + b.depth, a.us + b.us, q);
}
// `overlapping`: cost ADDS, depth and us take the MAX, quanta ADD.  Swapping this with
// `then` changes runtime by about 20% and nothing else, so no counter looks obviously
// wrong -- which is why the per-frame diff exists.
function _overlap(a, b) {
  var q = {}, k;
  for (k in a.q) if (own(a.q, k)) q[k] = a.q[k];
  for (k in b.q) if (own(b.q, k)) q[k] = (q[k] || 0) + b.q[k];
  return _charge(a.cost + b.cost, Math.max(a.depth, b.depth), Math.max(a.us, b.us), q);
}

// `DeckModel.move` / `CorrectedModel.move`.  `opts` mirrors `res.model`, which the page
// already ships: {kind, corner_hops, junction_min_degree, length_scaling, pitch}.
function makeModel(prims, deg, ce, segs, opts) {
  opts = opts || {};
  var kind = opts.kind || 'corrected';
  var cornerHops = opts.corner_hops === undefined ? (kind === 'deck' ? 3 : 1) : opts.corner_hops;
  var minDeg = opts.junction_min_degree === undefined ? 3 : opts.junction_min_degree;
  var lengthScaling = !!opts.length_scaling;
  var pitch = opts.pitch === undefined ? 1.0 : opts.pitch;
  var policy = opts.policy || { table: 'qccdsim_jones', objective: 'fastest' };
  var cache = {};
  function pt(name) {
    if (own(cache, name)) return cache[name];
    var c = prims.curves[name];
    if (!c) throw new EngineError('architecture declares no `' + name + '` curve');
    return (cache[name] = pickPoint(c, policy));
  }
  var jcache = {};
  function jpoint(d) {
    if (d < minDeg) return null;
    if (own(jcache, d)) return jcache[d];
    var c = junctionCurveAt(prims.degree_curves.junction_cross, d);
    if (!c) {
      throw new EngineError('a degree-' + d + ' node is on a transport path but the ' +
                            'architecture prices no junction_cross at degree ' + d);
    }
    return (jcache[d] = pickPoint(c, policy));
  }
  // `CostModel.gate/cool/measure/reset`.  The BASE class returns an empty Charge and
  // `DeckModel` inherits it -- the deck's unit is routing operations, not time -- so the
  // deck model prices these at zero while the corrected model prices them from the
  // primitive scalars.  Leaving them out entirely (as a first cut did) lost one step on
  // every gate and every cool: the transport numbers were perfect and the total was 7%
  // short, which is precisely why the per-frame diff exists.
  function scalar(name) {
    var v = prims.scalars[name];
    if (!v) throw new EngineError('architecture declares no `' + name + '` primitive');
    return v;
  }
  function nonTransport(type, gateName, single) {
    if (kind === 'deck') return _charge(0, 0, 0, {});
    // `CostModel.gate_1q`: a single-qubit gate is priced from `1q_gate`, never from
    // `ms_gate` -- a VZ from `z_gate` where the device declares one, else as three
    // pulses (`Z_AS_PULSES`).  Pricing every gate frame at `ms_gate` charged each
    // 10 us rotation of a reproduced TISCC round 2,000 us (thread 44).
    if (type === 'gate' && single) {
      if (gateName === 'VZ') {
        if (own(prims.scalars, 'z_gate')) return _charge(0, 1, num(scalar('z_gate').us), {});
        return _charge(0, 1, 3 * num(scalar('1q_gate').us), {});
      }
      return _charge(0, 1, num(scalar('1q_gate').us), {});
    }
    if (type === 'gate') {
      if (gateName === 'SWAP') {
        var sw = scalar('gate_swap'), ms = scalar('ms_gate');
        return _charge(0, 1, num(sw.gates) * num(ms.us), {});
      }
      return _charge(0, 1, num(scalar('ms_gate').us), {});
    }
    return _charge(0, 1, num(scalar(type).us), {});
  }

  return {
    kind: kind,
    _deg: deg,
    _segs: segs,          // `_moveEntails` reads each route's rails off it
    // the device's bends (`bendsOf`): a rotation carries an ion round one and never stops
    // it there.  A caller that passes none prices every loop node as a slot -- exactly
    // right on every design with no bend, and WRONG on one that has (ions would stop on
    // its corners), so every caller passes `bends: Q.bendsOf(dev)`
    _bends: opts.bends || NO_BENDS,
    _anomalousPerUs: (opts.include_anomalous === false || kind === 'deck')
      ? 0 : (opts.anomalous_per_ms || 0) / 1000.0,
    nonTransport: nonTransport,
    // `Primitives.scalar`, or null where the machine declares none of that name: a re-cool and a
    // following step are played only on a machine that prices them (`recool`, `train_follow`)
    scalarOf: function (name) { return own(prims.scalars, name) ? prims.scalars[name] : null; },
    // `CostModel.swap` / `CorrectedModel.swap`: one `swap` instruction of `n` pairs, a physical
    // swap in each of `n` traps -- one waveform, so one swap's time however many traps play it,
    // and its heat (channel `swap`) on each ion of every pair.  The deck counts one operation a
    // pair and one step.
    swap: function (n) {
      if (kind === 'deck') return _charge(n, 1, 0, {});
      if (!prims.curves.ion_swap) {
        throw new EngineError('architecture prices no physical swap (`ion_swap`), and a swap ' +
                              'instruction needs one');
      }
      var p = pt('ion_swap');
      return _charge(n, 1, num(p.us), { swap: num(p.quanta) });
    },
    // the C2LR device this model prices (`c2lrContext`), or null: a swap-or-stay step is
    // expanded from the device, so a model with no device cannot price one
    _c2lr: opts.c2lr || null,
    // `CostModel.c2lr_step` / `CorrectedModel.c2lr_step`: [mover, stayer] for one step.  ONE
    // waveform, so its time is the primitive's however many move, on a channel of its own;
    // the deck's unit is routing operations, one per mover, as the base class counts it
    c2lrStep: function (step) {
      if (kind === 'deck') return [_charge(1, 1, 0, {}), _charge(0, 1, 0, {})];
      var spec = scalar(step), us = num(spec.us), moved, stayed;
      if (step === 'swap_or_stay') {
        moved = num(spec.quanta_swap); stayed = num(spec.quanta_stay);
      } else {
        var q0 = num(spec.quanta);
        moved = own(spec, 'quanta_reverse') ? num(spec.quanta_reverse) : q0;
        stayed = own(spec, 'quanta_stay') ? num(spec.quanta_stay) : q0;
      }
      return [_charge(1, 1, us, { c2lr: moved }), _charge(0, 1, us, { c2lr: stayed })];
    },
    // `c2lr_gate`: [merge, split] around a two-qubit gate on the two crystals of one leg
    c2lrGate: function () {
      if (kind === 'deck') return [_charge(0, 0, 0, {}), _charge(0, 0, 0, {})];
      var m = pt('merge'), sp = pt('split');
      return [_charge(1, 1, num(m.us), { split_merge: num(m.quanta) }),
              _charge(1, 1, num(sp.us), { split_merge: num(sp.quanta) })];
    },
    move: function (segId, src, dst, entails) {
      var corner = (ce.get(segId) || 0) === 2;
      if (kind === 'deck') {
        var hops = corner ? cornerHops : 1;
        return _charge(hops, hops, 0, {});
      }
      var shuttle = pt('shuttle_segment');
      var h;
      if (corner) h = cornerHops;
      // `max(1, round(length/pitch))` -- Python's round is HALF TO EVEN.  Reachable from a
      // numeric field or a drag that lands on a half pitch: at length 2.5 the half-up form
      // gives 3 rather than 2, which is a 0.58% cost error and completely invisible.
      else if (lengthScaling && pitch > 0) h = Math.max(1, _pyRound(num(segs[segId].length) / pitch));
      else h = 1;
      var us = num(shuttle.us) * h;
      // `shuttle_speed`: the machine says its speed and its segments their real lengths
      // (`qccd/arch/speed.py::at_speed`), so each rail takes its own length over the speed
      var sp = prims.scalars.shuttle_speed;
      if (sp) {
        var len = segs[segId].length;
        us = num(len === undefined ? 1.0 : len) * num(sp.um_per_length) / num(sp.speed_m_s);
      }
      var ch = _charge(h, 1, us, { shuttle: num(shuttle.quanta) * h });
      var jp = jpoint(deg.get(dst) || 0);
      if (jp) {
        var jc = _charge(1, 1, num(jp.us), { junction: num(jp.quanta) });
        // `junction_adds_time` (qccd-physics@8): the crossing's time ADDS to the rail's, as the
        // paper's table says; one step, as when the two overlap
        if (sp && sp.junction_adds_time) {
          var o = _overlap(ch, jc);
          ch = _charge(o.cost, o.depth, ch.us + jc.us, o.q);
        } else ch = _overlap(ch, jc);
      }
      for (var i = 0; i < (entails || []).length; i++) {
        var w = entails[i];
        if (w !== 'split' && w !== 'merge') {
          throw new EngineError('movement class entails unknown primitive ' + pyRepr(w));
        }
        var p = pt(w);
        ch = _then(ch, _charge(1, 1, num(p.us), { split_merge: num(p.quanta) }));
      }
      return ch;
    }
  };
}

// A gate frame is single-qubit when an operand is one ion -- `replay.py`'s test,
// `iter_operands(instr)` holding a 1-tuple, read off the frame's `acts`.  A frame from
// before `acts` existed carries `pairs` only and is priced as it always was.
function _singleQubit(f) {
  var a = f.acts;
  if (f.type !== 'gate' || !a) return false;
  for (var i = 0; i < a.length; i++) if (a[i].length === 1) return true;
  return false;
}

// Python's `round()` -- HALF TO EVEN.  `Math.round` is half-up and also disagrees on
// negatives.  This is the same trap `_q` covers for the layout, in the pricing path.
function _pyRound(x) {
  var f = Math.floor(x), d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return (f % 2 === 0) ? f : f + 1;
}

// ------------------------------------------------------------------ chain order
//
// `qccd.verify.chains`, rule for rule: where in its trap each ion stands, step by step.  The
// order is part of a programme's meaning -- a broadcast laser reaches one chain position a step
// (R34), an ion leaves a chain only from the end facing the rail it leaves by (R42, R14) -- so
// the pricing walk keeps it for the rules, and the stage draws every trap in it, so that what is
// drawn and what is judged cannot disagree.  Read the Python for the reasons; this is a
// transcription, held to it by tests/test_engine_parity.py and tests/test_eval_parity.py.
//
//   position 1      the end toward the previous node of the loop a site is a slot of; on any
//                   other site the end with the smaller coordinate along its rails' main axis
//   init            a site's ions in the order the placement lists them, from position 1
//   swap            two neighbours of one chain exchange places (a physical swap): the only
//                   change of order in place
//   leaving         by the end facing the rail left on; a train goes nearest-that-end first
//   arriving        at the end facing the rail arrived by; a train keeps its order
var CHAIN_EPS = 1e-9;
// The laser operands of a frame (`chains.laser_operands`): a pulse's pairs or ions, a readout's
// or reset's ions, one array each; none for a frame change (VZ, I) or any other frame.
var NO_PULSE = { VZ: 1, I: 1 };
function laserOperands(f) {
  if (f.type === 'gate') {
    if (own(NO_PULSE, String(f.gate))) return [];
    if (f.acts) return f.acts.map(function (a) { return a.slice(); });
    return (f.pairs || []).map(function (p) { return p.slice(); });
  }
  if (f.type === 'measure' || f.type === 'reset') return (f.ions || []).map(function (i) { return [i]; });
  return [];
}
// `chains.frames`: site -> {rail: 0 or 1}, which end of the site each of its rails meets, 0
// being position 1's.  `dev` is the engine's device ({nodes: {id: {kind, pos}}, segments:
// {id: {a, b}}, loops: {id: {nodes, closed}}}); `flat`, if given, names rails whose two ends
// are to be read as one point (a riser, drawn across two panels of a layered machine).
function chainFrames(dev, flat) {
  var inc = {}, nid, sid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) inc[nid] = [];
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var sg = dev.segments[sid];
    if (own(inc, sg.a)) inc[sg.a].push(sid);
    if (own(inc, sg.b) && sg.b !== sg.a) inc[sg.b].push(sid);
  }
  function xy(n) { var p = dev.nodes[n].pos; return [num(p[0]), p.length > 1 ? num(p[1]) : 0.0]; }
  function other(s, n) { var g = dev.segments[s]; return g.a === n ? g.b : g.a; }
  var slotOf = {};
  for (var lid in dev.loops) if (own(dev.loops, lid)) {
    var lp = dev.loops[lid], ns = lp.nodes, k = ns.length;
    for (var i = 0; i < k; i++) {
      if ((lp.closed || (0 < i && i < k - 1)) && !own(slotOf, ns[i])) {
        slotOf[ns[i]] = [ns[((i - 1) % k + k) % k], ns[(i + 1) % k]];
      }
    }
  }
  var out = {};
  for (nid in dev.nodes) {
    if (!own(dev.nodes, nid) || dev.nodes[nid].kind !== 'site') continue;
    var here = xy(nid), vec = {}, keys = [];
    inc[nid].forEach(function (s) {
      var t = (flat && flat[s]) ? here : xy(other(s, nid));
      if (!own(vec, s)) keys.push(s);
      vec[s] = [t[0] - here[0], t[1] - here[1]];
    });
    var ends = {};
    if (own(slotOf, nid)) {
      var prev = slotOf[nid][0], nxt = slotOf[nid][1], a = xy(prev), b = xy(nxt);
      var axis = [b[0] - a[0], b[1] - a[1]];
      if (Math.abs(axis[0]) <= CHAIN_EPS && Math.abs(axis[1]) <= CHAIN_EPS) axis = [1.0, 0.0];
      keys.forEach(function (s) {
        var o = other(s, nid), d = vec[s];
        ends[s] = o === prev ? 0 : o === nxt ? 1 : (d[0] * axis[0] + d[1] * axis[1] < 0 ? 0 : 1);
      });
      out[nid] = ends;
      continue;
    }
    var sx = 0, sy = 0;
    keys.forEach(function (s) { sx += Math.abs(vec[s][0]); sy += Math.abs(vec[s][1]); });
    var alongX = sx >= sy;
    keys.forEach(function (s) {
      var d = vec[s], main = alongX ? d[0] : d[1], side = alongX ? d[1] : d[0];
      ends[s] = Math.abs(main) > CHAIN_EPS ? (main < 0 ? 0 : 1) : (side < 0 ? 0 : 1);
    });
    out[nid] = ends;
  }
  return out;
}
// Which way position 1 lies from each site, in the device's own coordinates: the direction the
// frame above measures its ends along, toward its 0 end.  The stage turns this into which end of
// a drawn trap is position 1.  `flat` as for `chainFrames`.
function chainHeads(dev, flat) {
  var out = {}, nid;
  var slotOf = {};
  for (var lid in dev.loops) if (own(dev.loops, lid)) {
    var lp = dev.loops[lid], ns = lp.nodes, k = ns.length;
    for (var i = 0; i < k; i++) {
      if ((lp.closed || (0 < i && i < k - 1)) && !own(slotOf, ns[i])) {
        slotOf[ns[i]] = [ns[((i - 1) % k + k) % k], ns[(i + 1) % k]];
      }
    }
  }
  function xy(n) { var p = dev.nodes[n].pos; return [num(p[0]), p.length > 1 ? num(p[1]) : 0.0]; }
  var sums = {};
  for (var sid in dev.segments) if (own(dev.segments, sid)) {
    var g = dev.segments[sid];
    if (flat && flat[sid]) continue;
    [[g.a, g.b], [g.b, g.a]].forEach(function (e) {
      if (!own(dev.nodes, e[0]) || !own(dev.nodes, e[1])) return;
      var p = xy(e[0]), q = xy(e[1]), s = sums[e[0]] || (sums[e[0]] = [0, 0]);
      s[0] += Math.abs(q[0] - p[0]); s[1] += Math.abs(q[1] - p[1]);
    });
  }
  for (nid in dev.nodes) {
    if (!own(dev.nodes, nid) || dev.nodes[nid].kind !== 'site') continue;
    if (own(slotOf, nid)) {
      var a = xy(slotOf[nid][0]), b = xy(slotOf[nid][1]), ax = [b[0] - a[0], b[1] - a[1]];
      if (Math.abs(ax[0]) <= CHAIN_EPS && Math.abs(ax[1]) <= CHAIN_EPS) ax = [1.0, 0.0];
      out[nid] = [-ax[0], -ax[1]];
    } else {
      var sm = sums[nid] || [0, 0];
      out[nid] = sm[0] >= sm[1] ? [-1.0, 0.0] : [0.0, -1.0];
    }
  }
  return out;
}
// `chains.plan_rounds`: each site's swaps, in its order, packed into broadcast steps of one pair
// of positions each.  `seqs` is {site: [[ion at k, ion at k+1, k], ...]}, `order` its sites in
// the order Python's dict holds them.
function planRounds(seqs, order) {
  var head = {}, out = [];
  order = order || Object.keys(seqs);
  order.forEach(function (s) { head[s] = 0; });
  for (;;) {
    var ready = {}, ks = [];
    order.forEach(function (s) {
      if (head[s] < seqs[s].length) {
        var k = seqs[s][head[s]][2];
        if (!own(ready, k)) { ready[k] = []; ks.push(k); }
        ready[k].push(s);
      }
    });
    if (!ks.length) return out;
    var best = ks[0];
    ks.forEach(function (k) {
      if (ready[k].length > ready[best].length || (ready[k].length === ready[best].length && k < best)) best = k;
    });
    out.push(ready[best].map(function (s) { return seqs[s][head[s]]; }));
    ready[best].forEach(function (s) { head[s]++; });
  }
}
function Chains(dev, frame) {
  this.frame = frame || chainFrames(dev); this.order = {}; this.at = {};
}
Chains.prototype.start = function (placement) {
  for (var ion in placement) if (own(placement, ion)) {
    var site = placement[ion], old = own(this.at, ion) ? this.at[ion] : null;
    if (old !== null) {
      var ch = this.order[old]; ch.splice(ch.indexOf(ion), 1);
      if (!ch.length) delete this.order[old];
    }
    (own(this.order, site) ? this.order[site] : (this.order[site] = [])).push(ion);
    this.at[ion] = site;
  }
};
Chains.prototype.chain = function (site) { return own(this.order, site) ? this.order[site].slice() : []; };
Chains.prototype.position = function (ion) {
  if (!own(this.at, ion)) return null;
  return this.order[this.at[ion]].indexOf(ion) + 1;
};
// [chain length, [positions, sorted]] for a laser to reach `ions`, or null if they are not all
// in one site's chain
Chains.prototype.pattern = function (ions) {
  var site = null;
  for (var i = 0; i < ions.length; i++) {
    var s = own(this.at, ions[i]) ? this.at[ions[i]] : null;
    if (s === null || (site !== null && s !== site)) return null;
    site = s;
  }
  if (site === null) return null;
  var chain = this.order[site];
  return [chain.length, ions.map(function (x) { return chain.indexOf(x) + 1; }).sort(function (a, b) { return a - b; })];
};
Chains.prototype.end = function (site, rail) {
  var ends = own(this.frame, site) ? this.frame[site] : {};
  return rail !== null && rail !== undefined && own(ends, rail) ? ends[rail] : 1;
};
// One `swap` instruction; returns what is wrong, in Python's words (empty if nothing).  A pair of
// two ions in one chain is exchanged even when they are not neighbours.
Chains.prototype.swap = function (pairs, at) {
  var problems = [], sites = {}, want = (at || []).map(Number);
  if (want.length && (want.length !== 2 || want[1] !== want[0] + 1)) {
    problems.push('swap at ' + pyRepr(want) + ': a swap exchanges two neighbouring positions k, k+1');
    want = [];
  }
  for (var p = 0; p < pairs.length; p++) {
    var a = pairs[p][0], b = pairs[p][1];
    var sa = own(this.at, a) ? this.at[a] : null, sb = own(this.at, b) ? this.at[b] : null;
    if (sa === null || sb === null || sa !== sb) {
      problems.push('swap ' + a + ',' + b + ': the two ions are not in one chain');
      continue;
    }
    if (own(sites, sa)) problems.push('swap ' + a + ',' + b + ': a second pair in ' + sa + "'s chain in one swap");
    sites[sa] = 1;
    var chain = this.order[sa], i = chain.indexOf(a), j = chain.indexOf(b);
    if (Math.abs(i - j) !== 1) {
      problems.push('swap ' + a + ',' + b + ': they stand at positions ' + (i + 1) + ' and ' + (j + 1) +
                    ' of ' + sa + ', not next to each other');
    } else if (want.length && (Math.min(i, j) + 1 !== want[0] || Math.max(i, j) + 1 !== want[1])) {
      problems.push('swap ' + a + ',' + b + ': they stand at positions ' + (Math.min(i, j) + 1) + ',' +
                    (Math.max(i, j) + 1) + ' of ' + sa + ', not at ' + want[0] + ',' + want[1]);
    }
    chain[i] = b; chain[j] = a;
  }
  return problems;
};
// The trains of one step's moves, each move [ion, src, dst, first rail, last rail], keyed by
// (source, first rail) in the order Python's dict would hold them
function _trains(self, moves, held) {
  var trains = {}, keys = [], listed = {};
  for (var i = 0; i < moves.length; i++) {
    var m = moves[i];
    if (m[1] === m[2] || own(listed, m[0])) continue;
    if (held && (own(self.at, m[0]) ? self.at[m[0]] : null) !== m[1]) continue;
    listed[m[0]] = 1;
    var key = m[1] + '\u0000' + m[3];
    if (!own(trains, key)) { trains[key] = []; keys.push(key); }
    trains[key].push(m);
  }
  return { trains: trains, keys: keys };
}
// `chains.exits`: {site: [[ion at k, ion at k+1, k], ...]} -- the swaps that bring every leaving
// ion to the end it leaves by -- and the sites in the order they were met.  Changes nothing.
Chains.prototype.exits = function (moves) {
  var self = this, out = {}, sites = [], work = {}, s;
  for (s in this.order) if (own(this.order, s)) work[s] = this.order[s].slice();
  var tr = _trains(this, moves, true);
  tr.keys.forEach(function (key) {
    var group = tr.trains[key], src = group[0][1], first = group[0][3];
    var chain = work[src], end = self.end(src, first), leaving = {};
    var ions = group.map(function (m) { return m[0]; });
    ions.forEach(function (i) { leaving[i] = 1; });
    var ranked = ions.map(function (ion, j) {
      var k = chain.indexOf(ion);
      return [end === 0 ? k : chain.length - 1 - k, j, ion];
    }).sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; });
    ranked.forEach(function (r, rank) {
      var ion = r[2], target = end === 0 ? rank : chain.length - 1 - rank;
      var k = chain.indexOf(ion), step = k > target ? -1 : 1;
      while (k !== target) {
        var j = k + step;
        if (own(leaving, chain[j])) break;
        var lo = Math.min(k, j);
        if (!own(out, src)) { out[src] = []; sites.push(src); }
        out[src].push([chain[lo], chain[lo + 1], lo + 1]);
        var t = chain[k]; chain[k] = chain[j]; chain[j] = t;
        k = j;
      }
    });
  });
  return { swaps: out, sites: sites };
};
// `chains.move`: one step's moves, each [ion, src, dst, first rail, last rail].  Returns
// {fromInside: [ion, ...], at: {ion: [position left, position joined]}}.
Chains.prototype.move = function (moves) {
  var self = this, inside = [], at = {}, atKeys = [];
  var tr = _trains(this, moves, false), arriving = [];
  tr.keys.forEach(function (key) {
    var group = tr.trains[key], src = group[0][1], first = group[0][3];
    var chain = own(self.order, src) ? self.order[src] : [];
    var end = self.end(src, first), leaving = {};
    group.forEach(function (m) { leaving[m[0]] = 1; });
    function dist(i) { var k = chain.indexOf(i); return end === 0 ? k : chain.length - 1 - k; }
    var order = group.filter(function (m) { return chain.indexOf(m[0]) >= 0; })
                     .map(function (m, j) { return [dist(m[0]), j, m]; })
                     .sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; })
                     .map(function (x) { return x[2]; });
    order.forEach(function (m, rank) {
      var ion = m[0], k = chain.indexOf(ion), edge = end === 0 ? rank : chain.length - 1 - rank;
      if (!own(at, ion)) atKeys.push(ion);
      at[ion] = [k + 1, null];
      if (k === edge) return;
      var blockers = chain.slice(Math.min(k, edge), Math.max(k, edge) + 1);
      if (blockers.some(function (b) { return !own(leaving, b); })) inside.push(ion);
    });
    order.forEach(function (m, rank) { arriving.push([rank, arriving.length, m]); });
    var r = order.length;
    group.forEach(function (m) { if (chain.indexOf(m[0]) < 0) arriving.push([r++, arriving.length, m]); });
    order.forEach(function (m) {
      var k = chain.indexOf(m[0]);
      if (k >= 0) chain.splice(k, 1);
      delete self.at[m[0]];
    });
    if (!chain.length) delete self.order[src];
  });
  arriving.sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; }).forEach(function (a) {
    var m = a[2], ion = m[0], dst = m[2], last = m[4];
    var stale = own(self.at, ion) ? self.at[ion] : null;
    delete self.at[ion];
    if (stale !== null && own(self.order, stale) && self.order[stale].indexOf(ion) >= 0) {
      self.order[stale].splice(self.order[stale].indexOf(ion), 1);
      if (!self.order[stale].length) delete self.order[stale];
    }
    var chain = own(self.order, dst) ? self.order[dst] : (self.order[dst] = []);
    if (self.end(dst, last) === 0) chain.unshift(ion); else chain.push(ion);
    self.at[ion] = dst;
  });
  atKeys.forEach(function (ion) { at[ion][1] = self.position(ion); });
  return { fromInside: inside, at: at };
};
// a copy of every chain, {site: [ion, ...]} from position 1
Chains.prototype.snapshot = function () {
  var out = {};
  for (var s in this.order) if (own(this.order, s)) out[s] = this.order[s].slice();
  return out;
};

// Re-price the shipped frames against the CURRENT architecture.  This is the extension of
// `applyFrame`: same walk, same order, now also accumulating cost / depth / us and
// re-deriving the constants instead of reading baked ones.
//
// Accumulation ORDER is load-bearing: frames in list order, and within a frame the moves
// in the order the frame lists them.  Deviating turns exact agreement into 1e-12 noise and
// hides the next real bug under a tolerance.
function priceFrames(frames, loops, model, classes, opts) {
  opts = opts || {};
  // `onCycle(win)` is called once per MACHINE CYCLE with the SAME window the pricing walk
  // is using -- exactly what `replay(on_cycle=...)` does in Python, and for exactly the
  // same reason: a panel and a verifier that derive occupancy separately will eventually
  // disagree, and the one that is wrong is the one nobody is testing.  `win` is REUSED
  // across cycles; retaining it is a bug.
  var onCycle = opts.onCycle || null;
  // `onFrame(fi, frame, pos, occ, q)` is called at the START of every frame, before it is
  // priced, with the live state (copy what you keep): what `replay(probe=...)` gives Python,
  // and what js/evaluate.js reads each step's starting state from.
  var onFrame = opts.onFrame || null;
  var w = opts.window || null;
  var pos = {}, q = {}, life = {}, occ = {};
  var over = {}, overJ = {};          // incremental over-capacity sets -- see _occSet
  var cap = {}, nid;
  if (onCycle && w) {
    for (nid in w.dev.nodes) if (own(w.dev.nodes, nid)) cap[nid] = w.dev.nodes[nid].cap;
  }
  // `gate` too: Python's ReplayResult carries five components and a mirror that
  // omits one reports `undefined` where the reference reports 0.
  var comp = { shuttle: 0, junction: 0, split_merge: 0, gate: 0, anomalous: 0 };
  var totals = { cost: 0, steps: 0, us: 0 };
  var perFrame = [], transits = 0;
  var peak = { v: 0.0, ion: null };
  var warnings = [];
  var work = 0, workCap = opts.workCap || 0;
  var EMPTY = {};      // shared, never written: the transit map of a cycle with none
  // the conveyors and their dead ends, for `_moveEntails`' dock test (`conveyor_nodes`)
  var onLoop = _conveyorNodes(loops, model._segs || {});
  var loopRails = _spurRails(onLoop, model._segs || {});
  // ON A C2LR DEVICE the two-crystal state of every leg is followed through the whole
  // programme (C1), as `replay` follows it, and each cycle hands the rules its account of
  // the legs (`w.c2lr`, the twin of `CycleView.c2lr`).  null on every other device, where
  // nothing below changes.
  var c2cx = model._c2lr || null;
  var trk = (c2cx && c2cx.on && c2cx.geo) ? new C2LRTracker(c2cx) : null;
  var c2lrNow = null, assumed = [];
  // BACKGROUND COOLING (`Instruction.background`, docs/tsir.md; `bg` in replay.py).  A
  // background cooling starts and the clock does not wait: the frames after it run while it
  // lasts, and the next barrier closes it -- there the clock waits for what is left of the
  // cooling's time, and there the cooling takes effect (the n-bar of its ions is reset).  `bg`
  // is the one open, or null; `bgNow` is what the next cycle hands the rules (`w.background`,
  // the twin of `CycleView.background`).  Nothing here runs for a programme without one.
  var bg = null, bgNow = null;
  function _bgClosedBy(from) {
    for (var bi = from + 1; bi < frames.length; bi++) {
      if (frames[bi].type === 'barrier') return frames[bi].id === undefined ? bi : frames[bi].id;
    }
    return null;
  }
  // this cycle's account of the cooling it runs under (`_under`, replay.py): what it does that
  // the cooling does not allow -- reach an ion being cooled, or a site one of them stands in
  function _bgUnder(type, ions, nodes, what) {
    var problems = [], hit = {}, at = {}, i, any = false;
    for (i = 0; i < ions.length; i++) if (own(bg.ions, ions[i])) { hit[ions[i]] = true; any = true; }
    if (any) {
      problems.push(what + ' reaches ' + Object.keys(hit).sort(_cmpStr).slice(0, 4).join(', ') +
                    ', which cooling #' + bg.id + ' is still cooling in the background');
    } else {
      for (i = 0; i < nodes.length; i++) if (own(bg.sites, nodes[i])) { at[nodes[i]] = true; any = true; }
      if (any) {
        problems.push(what + ' enters ' + Object.keys(at).sort(_cmpStr).slice(0, 4).join(', ') +
                      ', where cooling #' + bg.id + ' is still cooling an ion in the background');
      }
    }
    if (type === 'cool') {
      problems.push('a cooling starts before a barrier has closed the background cooling #' + bg.id);
    }
    return { role: 'under', cool: bg.id, ions: bg.ions, sites: bg.sites, closedBy: bg.closedBy,
             problems: problems, waited: 0, lasted: 0 };
  }
  // close the open background cooling after the clock waited `wait` us for it (`_close`)
  function _bgClose(wait) {
    _anom(model, pos, q, life, comp, wait, peak);
    for (var ion in bg.ions) if (own(bg.ions, ion)) q[ion] = 0;
    return bg.elapsed + wait;
  }
  // THE ORDER INSIDE EVERY CHAIN (`Chains`, the twin of the replay's), kept wherever there is a
  // device to read it on: each cycle hands the rules what it did to the order (`w.chain`, the
  // twin of `CycleView.chain`) -- the ions that left a chain from inside it, which R14 judges.
  var chn = opts.chains || (w && w.dev ? new Chains(w.dev) : null), chainNow = null;
  function _chainMove(mv) {
    if (!chn) return;
    var got = chn.move(mv), inside = {};
    for (var ci = 0; ci < got.fromInside.length; ci++) inside[got.fromInside[ci]] = true;
    chainNow = { inside: inside, at: got.at, problems: [] };
  }
  function _observe(before, instr) {
    if (!trk) return;
    var st0 = trk.observe(before, pos, instr);
    if (onCycle) c2lrNow = _c2lrFacts(trk, st0, before);
  }
  // the ions of `pairs` whose two crystals share a C2LR leg, sorted (`in_leg`, replay.py): a gate
  // or a swap on them is merge, the gate or the swap, split
  function _inLeg(pairs) {
    var seen = {}, out = [];
    for (var i = 0; i < pairs.length; i++) {
      var s0 = pos[pairs[i][0]];
      if (s0 === undefined || s0 !== pos[pairs[i][1]] || !own(trk.legs, s0)) continue;
      for (var j = 0; j < 2; j++) {
        if (!own(seen, pairs[i][j])) { seen[pairs[i][j]] = true; out.push(pairs[i][j]); }
      }
    }
    return out.sort(_cmpStr);
  }

  // Overwrite pool slot `i`, growing the pool only when a cycle is wider than any before.
  // `entails` is what R14 judges (the class's declaration); `priced` what the move is charged
  // (`move_entails`' first half), which is what the evaluation's `entails(o)` reads.
  function _pool(win, i, ion, src, dst, seg, ent, priced) {
    var m = win.moves[i];
    if (m === undefined) { m = { ion: 0, src: 0, dst: 0, seg: 0, entails: null, priced: null };
                           win.moves[i] = m; }
    m.ion = ion; m.src = src; m.dst = dst; m.seg = seg; m.entails = ent; m.priced = priced || null;
  }

  // ONE occupancy write, and the two over-sets follow it.  Python re-reports an
  // over-capacity node EVERY cycle it stays over, so R1 has to see the whole set and not
  // only the nodes this cycle touched -- an incremental set keeps that O(1) per change
  // instead of O(nodes) per cycle.
  var nOver = 0, nOverJ = 0;
  function _occSet(n, d) {
    var v = (occ[n] || 0) + d;
    if (v <= 0) delete occ[n]; else occ[n] = v;
    if (!onCycle) return;
    var c = cap[n] === undefined ? 0 : cap[n];
    var was = own(over, n);
    if (v > c) { if (!was) { over[n] = true; nOver++; } }
    else if (was) { delete over[n]; nOver--; }
    var wasJ = own(overJ, n);
    if (v > 1 && w.deg(n) >= 3) { if (!wasJ) { overJ[n] = true; nOverJ++; } }
    else if (wasJ) { delete overJ[n]; nOverJ--; }
  }

  // an ion INTRODUCED by this cycle is R8's "new" half; nothing removes an ion, so the
  // "lost" half is empty by construction and the mirror says so rather than guessing.
  // Only a `moves` frame can introduce one -- a rotation moves the ions that are already
  // placed -- so the scan is done there rather than over every ion of every cycle.
  var NONE = [];
  function _fire(f, fid, type, cls, mode, nmoves, participants, posBefore, occBefore,
                 quanta, tr, added) {
    var facts = c2lrNow, chained = chainNow, under = bgNow;
    c2lrNow = null; chainNow = null; bgNow = null;
    if (!onCycle) return;
    // a transport cycle that runs while a background cooling lasts: its movers, and every
    // node a resolved move leaves or reaches
    if (under === null && bg !== null && type === 'simd') {
      var bgNodes = [];
      for (var bn = 0; bn < nmoves; bn++) bgNodes.push(w.moves[bn].src, w.moves[bn].dst);
      under = _bgUnder(type, participants, bgNodes, 'a transport step');
    }
    w.background = under;
    // what this cycle did to the order inside the chains, or null: R14's
    w.chain = chained;
    w.f = f; w.id = fid; w.type = type; w.cls = cls; w.mode = mode;
    // what this cycle did to a C2LR device's legs, or null: the C rules' and the exemption's
    w.c2lr = facts;
    w.nmv = nmoves; w.participants = participants;
    w.posBefore = posBefore; w.pos = pos;
    w.added = added;
    w.occBefore = occBefore; w.occ = occ;
    w.quanta = quanta; w.transits = tr;
    // `Object.keys` on an empty object still allocates; over-capacity is the exception
    // rather than the rule, so the empty case reuses one array.
    w.over = nOver ? Object.keys(over) : NONE;
    w.overJ = nOverJ ? Object.keys(overJ) : NONE;
    onCycle();
  }

  // A STEP THAT FOLLOWS (`meta.train`, docs/tsir.md; `leader` and `train` in replay.py).  One
  // ion's move directly after another ion's, through a junction: its ion sets off one following
  // time (`primitives.train_follow`) after the ion of the frame before it did, from the site next
  // behind and along that ion's own route, so the two are on the move together and the clock
  // advances only by what this step ends later than that one.  `lead` is the frame before, where
  // that was one ion's move (`{start, nodes}`), and `led` what this frame leaves the next; both
  // are null on every other frame, and nothing here runs for a programme without the note.
  var lead = null, led = null;
  // what the clock advances by for the following step `fid` of `ion` along `nodes` (null: it is
  // not one ion's move), whose own move takes `ownUs`; the refusals are replay.py's sentences
  function _follow(fid, ion, nodes, ownUs) {
    var tf = model.scalarOf ? model.scalarOf('train_follow') : null;
    if (!tf) {
      throw new EngineError('instruction ' + fid + ': a following step (meta.train) needs a ' +
                            'machine that prices one (primitives.train_follow)');
    }
    if (lead === null || nodes === null) {
      throw new EngineError('instruction ' + fid + ": a following step is one ion's move, directly " +
                            "after another ion's");
    }
    var same = nodes.length - 1 <= lead.nodes.length, crosses = false, k;
    for (k = 1; same && k < nodes.length; k++) same = nodes[k] === lead.nodes[k - 1];
    if (!same) {
      throw new EngineError('instruction ' + fid + ': ' + ion + ' follows only an ion that set off ' +
                            "from the next site, along that ion's own route and no further");
    }
    for (k = 1; k < nodes.length - 1; k++) if (deg(model, nodes[k]) >= 3) crosses = true;
    if (!crosses) throw new EngineError('instruction ' + fid + ': a following step crosses a junction');
    // never sooner than this ion's own first rail takes: the ion ahead has then left that rail's
    // far end, whatever the pitch of the sites the train stood in
    var gap = Math.max(num(tf.us),
                       model.move(_between(model, nodes[0], nodes[1]), nodes[0], nodes[1], []).us);
    var setsOff = lead.start + gap;
    led = { start: setsOff, nodes: nodes };
    return Math.max(0, setsOff + ownUs - totals.us);
  }

  for (var fi = 0; fi < frames.length; fi++) {
    var f = frames[fi];
    var fid = f.id === undefined ? fi : f.id;
    var fc = 0, fd = 0, fus = 0;
    // a step that follows is led by the transport frame directly before it, and by no other
    lead = led; led = null;
    // A RECORDED SHARED CLOCK (`recorded_advance`, replay.py): the step lasts until the next one
    // starts, and that is how long every ion on the machine warms.
    var timed = f.advance !== undefined;
    if (onFrame) onFrame(fi, f, pos, occ, q);
    if (f.type === 'init') {
      if (bg !== null) {
        throw new EngineError('instruction ' + fid + ': an init under the background cooling #' +
                              bg.id + ', which no barrier has closed yet');
      }
      var placedBefore = trk ? _shallow(pos) : null;
      for (var k in f.place) if (own(f.place, k)) {
        // a later `init` that re-places an ion must VACATE the node it was on, or the
        // occupancy counters leak a phantom ion no later cycle can clear and R1/R2/R13
        // start reading corrupted occupancies
        if (own(pos, k)) _occSet(pos[k], -1);
        pos[k] = f.place[k]; q[k] = f.quanta && own(f.quanta, k) ? f.quanta[k] : 0;
        if (!own(life, k)) life[k] = 0;       // what it was given before it was placed again stays
        if (q[k] > peak.v) { peak.v = q[k]; peak.ion = k; }
        _occSet(f.place[k], +1);
      }
      if (trk) trk.init(placedBefore, pos);
      if (chn) chn.start(f.place);
      // NO CycleView: `replay.py` records an `init` cycle and `continue`s before the rule
      // pass, so a mirror that judged it would report violations Python never can.
    } else if (f.type === 'gate' || f.type === 'measure' || f.type === 'reset' ||
               f.type === 'cool') {
      // THE QUANTA PHASE.  `quanta_at_start` is snapshotted BEFORE this cycle's own charge
      // and before its anomalous term, because R7 asks what the ions are at GATE TIME.
      // Reading `q` after `_anom` disagrees by one cycle's background heating -- invisible
      // in every total, and R7's budget is 1.0 against arrivals at 22.5.
      // C2LR: the two crystals of a leg sit in two wells after an enter (C1), so a gate on
      // them is merge, MS, split.  The merge's heat lands BEFORE the n-bar is read, because
      // that is the n-bar the MS gate sees -- the one R7 bounds -- and the split's after it.
      var inLeg = null, mg = null;
      if (trk && f.type === 'gate' && !_singleQubit(f)) {
        inLeg = _inLeg(f.pairs || []);
        if (inLeg.length) {
          try { mg = model.c2lrGate(); } catch (err) { mg = null; warnings.push(err.message); }
          // merged by the cool before it (`c2lr_merged`, replay.py): MS and split only
          if (mg && f.c2lr_merged) mg = [_charge(0, 0, 0, {}), mg[1]];
        }
        if (mg) for (var lm = 0; lm < inLeg.length; lm++) _deposit(q, life, comp, inLeg[lm], mg[0].q, peak);
      }
      var qStart = null;
      if (onCycle && f.type === 'gate') {
        qStart = {};
        var gp = f.pairs || [];
        for (var gi = 0; gi < gp.length; gi++) {
          qStart[gp[gi][0]] = q[gp[gi][0]] || 0;
          qStart[gp[gi][1]] = q[gp[gi][1]] || 0;
        }
      }
      var ch0;
      try { ch0 = model.nonTransport(f.type, f.gate, _singleQubit(f)); }
      catch (err) { ch0 = _charge(0, 1, 0, {}); warnings.push(err.message); }
      if (f.type === 'cool' && f.recool) {
        // A RE-COOL (`meta.recool`, docs/tsir.md; replay.py): the short cooling a machine gives a
        // crystal it has just shifted.  It names its ions, is no background cooling, takes the
        // machine's re-cool time, and only a machine that prices it (`primitives.recool`) plays
        // it.  Which ions may be re-cooled is a rule's business (HS8).
        var rc = model.scalarOf ? model.scalarOf('recool') : null;
        if (!rc) {
          throw new EngineError('instruction ' + fid + ': a re-cool (meta.recool) needs a machine ' +
                                'that prices one (primitives.recool)');
        }
        if (!(f.ions && f.ions.length) || f.broadcast || f.background) {
          throw new EngineError('instruction ' + fid + ': a re-cool names its ions, and is neither a ' +
                                'broadcast nor a background cooling');
        }
        ch0 = _charge(0, 1, num(rc.us), {});
      }
      if (f.type === 'cool' && f.c2lr_merge) {
        // a merging cool (replay.py, `c2lr_merge`): the next gate's merge, then the cool
        var mc = null;
        try { mc = model.c2lrGate(); } catch (err) { warnings.push(err.message); }
        if (mc) ch0 = _charge(mc[0].cost + ch0.cost, mc[0].depth + ch0.depth, mc[0].us + ch0.us, ch0.q);
      }
      if (mg) {
        ch0 = _charge(mg[0].cost + ch0.cost + mg[1].cost, mg[0].depth + ch0.depth + mg[1].depth,
                      mg[0].us + ch0.us + mg[1].us, ch0.q);
        for (var ls = 0; ls < inLeg.length; ls++) _deposit(q, life, comp, inLeg[ls], mg[1].q, peak);
      }
      // a background cooling opens here unless one is open already (then it is an ordinary
      // cooling under that one, which R0 refuses)
      var opening = false;
      if (f.type === 'cool' && f.background) {
        if (!(f.ions && f.ions.length)) {
          throw new EngineError('instruction ' + fid + ': a background cooling names its ions');
        }
        if (f.c2lr_merge) {
          throw new EngineError('instruction ' + fid + ': a merging cool (c2lr_merge) cannot be a ' +
                                'background cooling');
        }
        if (timed) {
          throw new EngineError('a programme with a recorded clock cannot hold a background cooling: ' +
                                'its times are stated, and a background cooling\'s are computed');
        }
        opening = bg === null;
      }
      fc += ch0.cost; fd += ch0.depth;
      if (!opening) {                       // the clock does not wait for a background cooling
        fus += ch0.us;
        _anom(model, pos, q, life, comp, timed ? 0 : fus, peak);
      }
      if (f.type === 'cool' && !opening) {
        // a cool zeroes the RUNNING n-bar, which is what drives `peak`, but never the
        // lifetime deposit, which is what the checksum sums.  Two accumulators, easy to
        // conflate, and only a per-ion diff catches the conflation.
        var ions = (f.ions && f.ions.length) ? f.ions : Object.keys(pos);
        for (var ci = 0; ci < ions.length; ci++) q[ions[ci]] = 0;
      }
      var opened = null;
      if (opening) {
        // open from here: it takes effect at its barrier, and lasts at least its own time
        var bgIons = {}, bgSites = {}, bgProblems = [], bgBy = _bgClosedBy(fi);
        for (var bq = 0; bq < f.ions.length; bq++) {
          bgIons[f.ions[bq]] = true;
          if (own(pos, f.ions[bq])) bgSites[pos[f.ions[bq]]] = true;
        }
        if (bgBy === null) bgProblems.push('a background cooling that no barrier closes before the programme ends');
        opened = { id: fid, ions: bgIons, sites: bgSites, closedBy: bgBy, us: ch0.us, elapsed: 0 };
        bgNow = { role: 'opens', cool: fid, ions: bgIons, sites: bgSites, closedBy: bgBy,
                  problems: bgProblems, waited: 0, lasted: 0 };
      } else if (bg !== null) {
        bg.elapsed += fus;
        var bgTouch = (f.ions && f.ions.length) ? f.ions : [];
        if (!bgTouch.length && f.type === 'gate') {
          var bgOps = (f.acts && f.acts.length) ? f.acts : (f.pairs || []);
          bgTouch = [];
          for (var bo = 0; bo < bgOps.length; bo++) for (var bp = 0; bp < bgOps[bo].length; bp++) bgTouch.push(bgOps[bo][bp]);
        }
        if (!bgTouch.length && f.type === 'cool') bgTouch = Object.keys(pos);
        bgNow = _bgUnder(f.type, bgTouch, NONE, f.type);
      }
      // NOTHING MOVED, so pos_before IS pos and occ_before IS occ.
      _observe(pos, { id: fid, type: f.type, cls: f.cls, template: false });
      _fire(f, fid, f.type, f.cls === undefined ? null : f.cls,
            f.mode === undefined ? null : f.mode, 0, NONE, pos, occ,
            qStart === null ? q : qStart, EMPTY, NONE);
      if (opened !== null) bg = opened;
    } else if (f.type === 'barrier' && bg !== null) {
      // THE BARRIER THAT CLOSES A BACKGROUND COOLING (replay.py).  The clock waits here until
      // the cooling has lasted the machine's cooling time (nothing, if what ran under it took
      // longer), every ion warms through the wait as through any other, and then the cooling
      // takes effect.  A cycle of its own: the rules, the noise and the page see the wait.
      var bgWait = Math.max(0, bg.us - bg.elapsed);
      var qWait = onCycle ? _shallow(q) : null;
      var bgLasted = _bgClose(bgWait);
      fus += bgWait;
      bgNow = { role: 'closes', cool: bg.id, ions: bg.ions, sites: bg.sites, closedBy: fid,
                problems: [], waited: bgWait, lasted: bgLasted };
      bg = null;
      _fire(f, fid, 'barrier', null, null, 0, NONE, pos, occ, qWait, EMPTY, NONE);
    } else if (f.type === 'swap') {
      // A PHYSICAL SWAP (`replay.py`): each pair, two neighbouring ions of one chain, exchange
      // places.  Nobody changes site; where in the chain is the chain order's.  One waveform:
      // the step lasts one swap, each ion of every pair takes its heat, and the n-bar the rules
      // see is the one at its start, as for a gate.  C2LR: two crystals sharing a leg sit in two
      // wells (C1), so a swap there is merge, swap, split, as a gate there is merge, MS, split.
      var sp = f.pairs || [], swIons = [], qSw = {};
      for (var swi = 0; swi < sp.length; swi++) {
        for (var swj = 0; swj < 2; swj++) {
          if (!own(pos, sp[swi][swj])) {
            throw new EngineError('instruction ' + fid + ': swap names unplaced ion ' + pyRepr(sp[swi][swj]));
          }
        }
        // a pair that is not two neighbours of one chain (two sites, say) is R0's to judge
        swIons.push(sp[swi][0], sp[swi][1]);
      }
      var chSw, swLeg = trk ? _inLeg(sp) : [], swMg = null;
      try { chSw = model.swap(sp.length); }
      catch (err) { throw new EngineError('instruction ' + fid + ': ' + err.message); }
      if (swLeg.length) {
        try { swMg = model.c2lrGate(); } catch (err) { swMg = null; warnings.push(err.message); }
      }
      if (swMg) for (var swm = 0; swm < swLeg.length; swm++) _deposit(q, life, comp, swLeg[swm], swMg[0].q, peak);
      for (var swq = 0; swq < swIons.length; swq++) qSw[swIons[swq]] = q[swIons[swq]] || 0;
      for (var swk = 0; swk < swIons.length; swk++) _deposit(q, life, comp, swIons[swk], chSw.q, peak);
      if (swMg) {
        chSw = _charge(swMg[0].cost + chSw.cost + swMg[1].cost, swMg[0].depth + chSw.depth + swMg[1].depth,
                       swMg[0].us + chSw.us + swMg[1].us, chSw.q);
        for (var sws = 0; sws < swLeg.length; sws++) _deposit(q, life, comp, swLeg[sws], swMg[1].q, peak);
      }
      fc += chSw.cost; fd += chSw.depth; fus += chSw.us;
      _anom(model, pos, q, life, comp, timed ? 0 : fus, peak);
      if (bg !== null) { bg.elapsed += fus; bgNow = _bgUnder('swap', swIons, NONE, 'swap'); }
      if (chn) chainNow = { inside: {}, at: {}, problems: chn.swap(sp, f.at || []) };
      _observe(pos, { id: fid, type: 'swap', cls: null, template: false, pairs: sp });
      _fire(f, fid, 'swap', null, null, 0, swIons, pos, occ, qSw, EMPTY, NONE);
    } else if (f.type === 'simd') {
      // `entails` is read from the CLASS TABLE, not from the frame: after
      // `declare_class("dock", entails=[])` the baked list on the frame is a lie.
      var ent = f.entails || [];
      if (f.cls && classes && own(classes, f.cls) && classes[f.cls].entails) {
        ent = classes[f.cls].entails;
      }
      // a step that follows is one ion's move (`_follow`): a C2LR step, a rotation of no slot
      // and a cycle of no ion are refused as one
      if (f.train === 'follow' && (f.c2lr || (f.shift ? Number(f.shift[1]) === 0 : !f.moves))) {
        _follow(fid, null, null, 0);
      }
      if (f.c2lr) {
        // A C2LR STEP, expanded HERE from the template's bits and the device -- never from
        // the frame's `moves`, which are what the stage draws -- and priced as one primitive
        // per step: `replay.py`'s template branch, line for line.
        var kindC = f.c2lr.kind;
        if (!trk) {
          throw new EngineError('instruction ' + fid + ': a ' + kindC + ' step needs a C2LR ' +
                                'machine; ' + (c2cx ? c2cx.why
                                  : 'the page priced it with no machine to expand it on'));
        }
        var cBefore = _shallow(pos), ex = trk.expand(fid, c2lrTemplate(f), pos), pr;
        try { pr = model.c2lrStep(kindC); }
        catch (err) {
          throw new EngineError('instruction ' + fid + ': ' + err.message +
                                '; the machine prices no ' + kindC + ' step');
        }
        var mc = pr[0], sc = pr[1], cst = ex.step, cParts = cst.participants;
        var cPb = {}, cOb = {}, cTr = {}, cWp = [], cN = 0, cCost = 0, ck;
        if (cst.assumed) {
          assumed.push('instruction ' + fid + ': swap-or-stay ' + cst.variation.label + ' -- two ' +
                       'pairs crossing one junction at once, not demonstrated in ' +
                       'arXiv:2403.00756 (assumed)');
        }
        for (ck = 0; ck < cParts.length; ck++) {
          var cp = cParts[ck], cj = cp.junction;
          cCost += mc.cost;
          if (deg(model, cj) >= 3) transits++;
          if (onCycle) {
            _pool(w, cN++, cp.ion, cp.src, cj, cp.via[0], NONE, NONE);
            _pool(w, cN++, cp.ion, cj, cp.dst, cp.via[1], NONE, NONE);
            cTr[cj] = (cTr[cj] || 0) + 1;
            cWp.push(cp.ion);
            cPb[cp.ion] = cp.src;
            var cNodes = [cp.src, cj, cp.dst];
            for (var cq = 0; cq < 3; cq++) {
              if (cOb[cNodes[cq]] === undefined) cOb[cNodes[cq]] = occ[cNodes[cq]] || 0;
            }
          }
        }
        // one waveform: the step lasts the primitive's time even if nothing moves, and
        // every other crystal on the device plays it too (C9)
        var cUs = Math.max(mc.us, sc.us), cD = Math.max(mc.depth, sc.depth);
        if (kindC === 'reorder_or_not') cCost = mc.cost * cst.reversed.length;
        for (ck = 0; ck < cParts.length; ck++) { _occSet(pos[cParts[ck].ion], -1); pos[cParts[ck].ion] = cParts[ck].dst; }
        for (ck = 0; ck < cParts.length; ck++) _occSet(cParts[ck].dst, +1);
        // the deposit order is `replay`'s `per_ion_charge`: the movers in leg order, then
        // every other crystal in id order -- for reorder-or-not every crystal in id order,
        // the turned ones charged the primitive's own number
        if (kindC === 'reorder_or_not') {
          var revd = _c2lrKeys(cst.reversed.reduce(function (o, x) { o[x] = 1; return o; }, {}));
          for (ck = 0; ck < cst.stayers.length; ck++) {
            _deposit(q, life, comp, cst.stayers[ck], own(revd, cst.stayers[ck]) ? mc.q : sc.q, peak);
          }
        } else {
          for (ck = 0; ck < cParts.length; ck++) _deposit(q, life, comp, cParts[ck].ion, mc.q, peak);
          for (ck = 0; ck < cst.stayers.length; ck++) _deposit(q, life, comp, cst.stayers[ck], sc.q, peak);
        }
        _anom(model, pos, q, life, comp, timed ? 0 : cUs, peak);
        fc += cCost; fd += cD; fus += cUs;
        if (bg !== null) bg.elapsed += cUs;
        work += cN + 1;
        if (onCycle) c2lrNow = _c2lrFacts(trk, cst, cBefore);
        _chainMove(cParts.map(function (cp) { return [cp.ion, cp.src, cp.dst, cp.via[0], cp.via[1]]; }));
        _fire(f, fid, 'simd', f.cls === undefined ? null : f.cls,
              f.mode === undefined ? null : f.mode, cN, cWp, cPb, cOb, q, cTr, NONE);
      } else if (f.shift) {
        var loop = f.shift[0], delta = f.shift[1], seq = loops[loop];
        if (!seq) { warnings.push('frame ' + fi + ' shifts unknown loop ' + loop); }
        else if (Number(delta) === 0) {
          // a zero-hop rotation is a real (if degenerate) cycle: Python returns one empty
          // sub-cycle so its claims are still exposed to the rules rather than waved
          // through by an instruction that produced no trace at all
          _observe(pos, { id: fid, type: 'simd', cls: f.cls, template: true });
          _fire(f, fid, 'simd', f.cls === undefined ? null : f.cls,
                f.mode === undefined ? null : f.mode, 0, NONE, pos, occ, q, EMPTY, NONE);
        } else {
          var kk = seq.length, step = delta >= 0 ? 1 : -1, idx = {};
          for (var si = 0; si < seq.length; si++) idx[seq[si]] = si;
          // A BEND IS NOT A STOP (`Device.shift_map` moves SLOTS): an ion on a slot rides to
          // the next slot, round any bend between -- `Device.slot_walk`, src -> bend -> dst,
          // priced as the multi-segment move it is, one charge per rail -- and an ion an
          // `init` put ON a bend is not on any slot and stays where it is.  A loop with no
          // bend (every design before junction corners) takes exactly the one-rail path it
          // always took.
          var bends = model._bends || NO_BENDS;
          // |delta| = n is n SEPARATE CYCLES, each with its own max depth and duration.
          for (var h = 0; h < Math.abs(delta); h++) {
            var subC = 0, subD = 0, subUs = 0;
            var subBefore = trk ? _shallow(pos) : null;
            var ionIds = Object.keys(pos).sort(_cmpStr);   // participants sorted by ion id
            var moved = {}, wParts = [], pb = {}, ob = {}, nmv = 0, sTr = EMPTY;
            // the cycle's participants first, so what each one splits and merges can be
            // read off all of them (`move_entails`), then priced in the same order
            var sParts = [], sRoutes = [], sWalks = [];
            for (var ij = 0; ij < ionIds.length; ij++) {
              var src1 = pos[ionIds[ij]], i1 = idx[src1];
              if (i1 === undefined || own(bends, src1)) continue;
              var wk1 = _slotWalkAt(seq, bends, i1, step), d1 = wk1[wk1.length - 1];
              sParts.push([ionIds[ij], src1, d1]);
              if (wk1.length === 2) { sRoutes.push([_between(model, src1, d1)]); sWalks.push(null); }
              else {
                var rt1 = [];
                for (var wi = 1; wi < wk1.length; wi++) rt1.push(_between(model, wk1[wi - 1], wk1[wi]));
                sRoutes.push(rt1); sWalks.push(wk1);
              }
            }
            var sEnt = _moveEntails(ent, sParts, occ, sRoutes, model._segs, onLoop, loopRails);
            _chainMove(sParts.map(function (sp1, k1) {
              return [sp1[0], sp1[1], sp1[2], sRoutes[k1][0], sRoutes[k1][sRoutes[k1].length - 1]];
            }));
            for (var ii = 0; ii < sParts.length; ii++) {
              var ion = sParts[ii][0], dstNode = sParts[ii][2], segId = sRoutes[ii][0];
              var entI = sEnt[ii][0], judgedI = sEnt[ii][1], wk = sWalks[ii], ch;
              moved[ion] = dstNode;
              if (wk === null) {
                ch = model.move(segId, pos[ion], dstNode, entI);
                if (deg(model, dstNode) >= 3) transits++;
              } else {
                // along the walk the charges compose SEQUENTIALLY, entails once on the first
                // rail -- the `moves` branch below, and `replay`'s route loop, exactly
                ch = _charge(0, 0, 0, {});
                for (var wj = 1; wj < wk.length; wj++) {
                  ch = _then(ch, model.move(sRoutes[ii][wj - 1], wk[wj - 1], wk[wj],
                                            wj === 1 ? entI : []));
                  if (deg(model, wk[wj]) >= 3) transits++;
                }
              }
              subC += ch.cost; subD = Math.max(subD, ch.depth); subUs = Math.max(subUs, ch.us);
              _deposit(q, life, comp, ion, ch.q, peak);
              if (onCycle) {
                if (wk === null) {
                  _pool(w, nmv++, ion, pos[ion], dstNode, segId, judgedI, entI);
                } else {
                  // one resolved move per rail, and every node passed THROUGH (the bend) is
                  // a transit -- what `CycleView.moves` / `.transits` hold in Python
                  if (sTr === EMPTY) sTr = {};
                  for (var wm = 1; wm < wk.length; wm++) {
                    _pool(w, nmv++, ion, wk[wm - 1], wk[wm], sRoutes[ii][wm - 1], judgedI, entI);
                    if (wm < wk.length - 1) sTr[wk[wm]] = (sTr[wk[wm]] || 0) + 1;
                    if (ob[wk[wm]] === undefined) ob[wk[wm]] = occ[wk[wm]] || 0;
                  }
                }
                wParts.push(ion);
                pb[ion] = pos[ion];
                if (ob[pos[ion]] === undefined) ob[pos[ion]] = occ[pos[ion]] || 0;
                if (ob[dstNode] === undefined) ob[dstNode] = occ[dstNode] || 0;
              }
            }
            // a rotation of one slot that carries one ion is one ion's move: it may lead a
            // train, and may follow one (`_follow`)
            var oneS = (Math.abs(delta) === 1 && sParts.length === 1 && !timed)
              ? (sWalks[0] || [sParts[0][1], sParts[0][2]]) : null;
            if (f.train === 'follow') {
              subUs = _follow(fid, sParts.length === 1 ? sParts[0][0] : null, oneS, subUs);
            } else if (oneS !== null) led = { start: totals.us, nodes: oneS };
            for (var m in moved) if (own(moved, m)) {
              _occSet(pos[m], -1);
              pos[m] = moved[m];
            }
            for (var m2 in moved) if (own(moved, m2)) _occSet(moved[m2], +1);
            _anom(model, pos, q, life, comp, timed ? 0 : subUs, peak);
            fc += subC; fd += subD; fus += subUs;
            if (bg !== null) bg.elapsed += subUs;
            work += nmv + 1;
            if (workCap && work > workCap) {
              throw new EngineError('this programme is too large to rule-check in the ' +
                'browser (' + work + ' resolved moves past a cap of ' + workCap +
                '); run `python -m qccd run` instead of reporting a number that was not computed');
            }
            // TRANSPORT reads POST-cycle quanta, unlike a gate.
            _observe(subBefore, { id: fid, type: 'simd', cls: f.cls, template: true });
            _fire(f, fid, 'simd', f.cls === undefined ? null : f.cls,
                  f.mode === undefined ? null : f.mode, nmv, wParts, pb, ob, q, sTr,
                  NONE);
          }
        }
      } else if (f.moves) {
        var wParts2 = [], pb2 = {}, ob2 = {}, tr2 = {}, nmv2 = 0;
        var movBefore = trk ? _shallow(pos) : null;
        var origPos = {}, finalPos = {}, mv;
        // OCCUPANCY IS SNAPSHOTTED BEFORE ANYTHING MOVES and applied after everything
        // has: `replay.py` computes every charge, then decrements every source, then
        // increments every destination.  Recording `occ_before` lazily as each move was
        // priced would let an earlier move in the same cycle change what a later one
        // reads, and R1's roadblock test compares exactly those two numbers.
        if (onCycle) {
          for (var oi = 0; oi < f.moves.length; oi++) {
            var op = f.moves[oi][1];
            for (var oj = 0; oj < op.length; oj++) {
              if (ob2[op[oj]] === undefined) ob2[op[oj]] = occ[op[oj]] || 0;
            }
          }
        }
        // what each move splits and merges is read off the whole cycle before any is priced
        // (`move_entails`), against the occupancy before anything moved
        var mParts = [], mRoutes = [];
        for (var mj = 0; mj < f.moves.length; mj++) {
          var pth = f.moves[mj][1], rt = [];
          for (var pj = 1; pj < pth.length; pj++) rt.push(_between(model, pth[pj - 1], pth[pj]));
          mParts.push([f.moves[mj][0], pth[0], pth[pth.length - 1]]);
          mRoutes.push(rt);
        }
        var mEnt = _moveEntails(ent, mParts, occ, mRoutes, model._segs, onLoop, loopRails);
        _chainMove(mParts.map(function (mp, k2) {
          var r2 = mRoutes[k2];
          return [mp[0], mp[1], mp[2], r2.length ? r2[0] : null, r2.length ? r2[r2.length - 1] : null];
        }));
        for (var mi = 0; mi < f.moves.length; mi++) {
          var ionb = f.moves[mi][0], path = f.moves[mi][1], entM = mEnt[mi][0], judgedM = mEnt[mi][1];
          // TWO LEVELS OF COMPOSITION, and getting them the wrong way round is invisible
          // in the cost and wrong in the steps.  ALONG one ion's route the charges compose
          // SEQUENTIALLY (`then`: cost, depth and us all add -- the ion really does
          // traverse the second segment after the first).  ACROSS the ions of one cycle
          // they compose in PARALLEL: cost sums, but depth and duration take the MAX,
          // because a SIMD cycle is one batched machine operation.  Flattening both into a
          // single max over every segment of every ion gave the RIGHT cost and the wrong
          // steps -- a correct-looking total hiding an incorrect one, which is exactly the
          // shape a totals-only check waves through.
          var charge = _charge(0, 0, 0, {});
          for (var pi = 1; pi < path.length; pi++) {
            var sid = _between(model, path[pi - 1], path[pi]);
            // entails once per MOVE, on the FIRST segment of a multi-segment route: one
            // dock is one split plus one merge however long the spur is.
            charge = _then(charge, model.move(sid, path[pi - 1], path[pi],
                                              pi === 1 ? entM : []));
            // a junction TRANSIT is ENTERING a node of degree >= 3, not traversing a
            // segment; the two differ by a factor of three on the shipped ring.
            if (deg(model, path[pi]) >= 3) transits++;
            if (onCycle) {
              _pool(w, nmv2++, ionb, path[pi - 1], path[pi], sid, judgedM, entM);
              // every node the path ENTERED except the last is passed THROUGH, and a site
              // with no room to spare there is a roadblock (R1)
              if (pi < path.length - 1) tr2[path[pi]] = (tr2[path[pi]] || 0) + 1;
            }
          }
          fc += charge.cost;
          fd = Math.max(fd, charge.depth);
          fus = Math.max(fus, charge.us);
          _deposit(q, life, comp, ionb, charge.q, peak);
          if (onCycle) {
            wParts2.push(ionb);
            if (!own(pb2, ionb)) pb2[ionb] = own(pos, ionb) ? pos[ionb] : undefined;
          }
          if (!own(origPos, ionb)) origPos[ionb] = own(pos, ionb) ? pos[ionb] : null;
          finalPos[ionb] = path[path.length - 1];
          pos[ionb] = path[path.length - 1];
        }
        // keyed by ION: a programme that lists one ion twice in a cycle is illegal (R8
        // reports it), but it must not be able to corrupt the occupancy counters on the
        // way to being reported.
        for (mv in origPos) if (own(origPos, mv)) {
          if (origPos[mv] !== null) _occSet(origPos[mv], -1);
        }
        for (mv in finalPos) if (own(finalPos, mv)) _occSet(finalPos[mv], +1);
        // one ion's move may lead a train, and may follow one (`_follow`): the clock, the
        // background heating and a background cooling's time all read what the step ADDS
        var oneM = (f.moves.length === 1 && !timed) ? f.moves[0][1] : null;
        if (f.train === 'follow') {
          fus = _follow(fid, f.moves.length === 1 ? f.moves[0][0] : null, oneM, fus);
        } else if (oneM !== null) led = { start: totals.us, nodes: oneM };
        _anom(model, pos, q, life, comp, timed ? 0 : fus, peak);
        if (bg !== null) bg.elapsed += fus;
        work += nmv2 + 1;
        if (workCap && work > workCap) {
          throw new EngineError('this programme is too large to rule-check in the ' +
            'browser (' + work + ' resolved moves past a cap of ' + workCap +
            '); run `python -m qccd run` instead of reporting a number that was not computed');
        }
        var added2 = [];
        for (var a2 in pb2) if (own(pb2, a2) && pb2[a2] === undefined) added2.push(a2);
        _observe(movBefore, { id: fid, type: 'simd', cls: f.cls, template: false });
        _fire(f, fid, 'simd', f.cls === undefined ? null : f.cls,
              f.mode === undefined ? null : f.mode, nmv2, wParts2, pb2, ob2, q, tr2,
              added2);
      } else {
        // a simd cycle with no template and no participants is still a cycle
        _observe(pos, { id: fid, type: 'simd', cls: f.cls, template: false });
        _fire(f, fid, 'simd', f.cls === undefined ? null : f.cls,
              f.mode === undefined ? null : f.mode, 0, NONE, pos, occ, q, EMPTY, NONE);
      }
    }
    if (timed) { fus = f.advance; _anom(model, pos, q, life, comp, fus, peak); }
    totals.cost += fc; totals.steps += fd; totals.us += fus;
    perFrame.push([fc, fd, fus]);
  }
  if (bg !== null) {
    // never closed (R0 says so on the cooling itself): the programme's end closes it, after
    // the rest of its time
    var endWait = Math.max(0, bg.us - bg.elapsed);
    _bgClose(endWait);
    totals.us += endWait;
    bg = null;
  }
  return { totals: totals, comp: comp, perFrame: perFrame, life: life, q: q,
           transits: transits, peak: peak.v, peakIon: peak.ion, warnings: warnings,
           occ: occ, pos: pos, assumed: assumed,
           chains: chn ? chn.snapshot() : null };
}
// What one cycle hands the C rules: the tracker's step, and the state before it in full
// (`CycleView.pos_before` / `occ_before`, which C1, C5 and C7 judge when nothing judged it
// yet).  Built only when the rules are listening.
function _c2lrFacts(trk, s, before) {
  var ob = {};
  for (var ion in before) if (own(before, ion)) ob[before[ion]] = (ob[before[ion]] || 0) + 1;
  s.posBefore = before; s.occBefore = ob; s.legs = trk.geo.legs; s.legSet = trk.legs;
  return s;
}
// `peak` is the peak of the RUNNING n-bar -- the accumulator a cool ZEROES -- and NOT of
// the lifetime deposit, which is what the checksum sums.  Two accumulators, and conflating
// them is invisible in every total: on the shipped deck programme the lifetime maximum is
// 1,805 quanta and the real peak is 55.17.  Python tracks it inside its own `_bump`, so
// this does too rather than snapshotting once per frame.
function _deposit(q, life, comp, ion, quanta, peak) {
  var t = 0;
  for (var k in quanta) if (own(quanta, k)) {
    t += quanta[k];
    comp[k] = (comp[k] || 0) + quanta[k];
  }
  q[ion] = (q[ion] || 0) + t;
  life[ion] = (life[ion] || 0) + t;
  if (q[ion] > peak.v) { peak.v = q[ion]; peak.ion = ion; }
}

function deg(model, nid) {
  var d = model._deg ? model._deg.get(nid) : 0;
  return d === undefined ? 0 : d;
}

// R17: the background term is deposited on EVERY PLACED ION every cycle with a non-zero
// duration -- including ions that never moved, and including gate, cool, measure and reset
// cycles.  It therefore depends on getting the cycle DURATION exactly right, which means a
// `us` bug shows up twice.
function _anom(model, pos, q, life, comp, us, peak) {
  var rate = model._anomalousPerUs || 0;
  if (!rate || !us) return;
  var d = rate * us;
  for (var ion in pos) if (own(pos, ion)) {
    q[ion] = (q[ion] || 0) + d;
    life[ion] = (life[ion] || 0) + d;
    comp.anomalous = (comp.anomalous || 0) + d;
    if (q[ion] > peak.v) { peak.v = q[ion]; peak.ion = ion; }
  }
}

// The segment joining two nodes, by id.  Attached to the model so the lookup table is
// built once per re-price rather than once per move.
function _between(model, a, b) {
  var s = model._pair[a + '>' + b];
  if (s === undefined) {
    throw new EngineError('no segment between ' + pyRepr(a) + ' and ' + pyRepr(b));
  }
  return s;
}

// `replay.py::move_entails`, line for line: what each move of one cycle splits and merges,
// from what it DOES (#16, #17) -- the class's own list, then a hop across a spur (a dock,
// whatever the class is called), then the chains: ions left behind or going elsewhere are a
// split, ions staying or arriving from elsewhere at the destination are a merge.  Ions that
// leave one site for one destination together are a chain moving whole.  `parts[k]` is
// `[ion, src, dst]`, `routes[k]` its segment ids, `occ` the occupancy BEFORE the cycle and
// `onLoop` the set of nodes on a named loop or path.  Returns `[priced, judged]` per move:
// what it is charged, and what R14 judges -- the class's own list, as before #16 (#22).
function _moveEntails(declared, parts, occ, routes, segs, onLoop, rails) {
  var leaving = {}, arriving = {}, together = {}, out = [], k, i;
  function ordered(need) {
    var e = declared.slice();
    if (need.split && declared.indexOf('split') < 0) e.push('split');
    if (need.merge && declared.indexOf('merge') < 0) e.push('merge');
    return e;
  }
  for (k = 0; k < parts.length; k++) {
    var s0 = parts[k][1], d0 = parts[k][2], key0 = s0 + '>' + d0;
    leaving[s0] = (leaving[s0] || 0) + 1;
    arriving[d0] = (arriving[d0] || 0) + 1;
    together[key0] = (together[key0] || 0) + 1;
  }
  for (k = 0; k < parts.length; k++) {
    var src = parts[k][1], dst = parts[k][2], need = {};
    if (src !== dst) {
      var n = together[src + '>' + dst];
      if ((occ[src] || 0) > n) need.split = true;
      if ((occ[dst] || 0) - (leaving[dst] || 0) > 0 || arriving[dst] > n) need.merge = true;
      var r = routes[k];
      for (i = 0; i < r.length; i++) {
        var sg = segs[r[i]];
        // a SPUR: the off-path end is a dead end, one rail to the path (R22's `_loopRails`);
        // a chord across two path nodes is a translation, not a dock (#18)
        if (sg.loop == null && own(onLoop, sg.a) !== own(onLoop, sg.b) &&
            (rails[own(onLoop, sg.a) ? sg.b : sg.a] || 0) === 1) {
          need.split = need.merge = true;
          break;
        }
      }
    }
    out.push([ordered(need), declared.slice()]);
  }
  return out;
}

// `rules.conveyor_nodes`: every node of a loop its rails close -- as many rails carry the
// loop's id as it has nodes; an open path of k nodes has k - 1.  Read off the rails, as the
// replay does, because `loops` here is bare node lists.  A hop from one of these to a dead
// end is a dock; off an open path it is transport (`_moveEntails`).
function _conveyorNodes(loops, segs) {
  var count = {}, out = {}, sid, lid, i;
  for (sid in segs) if (own(segs, sid)) {
    var l = segs[sid].loop;
    if (l != null) count[l] = (count[l] || 0) + 1;
  }
  for (lid in loops) if (own(loops, lid)) {
    var nodes = loops[lid];
    if (nodes.length > 2 && (count[lid] || 0) >= nodes.length) {
      for (i = 0; i < nodes.length; i++) out[nodes[i]] = true;
    }
  }
  return out;
}

// `rails_to_loop` against `conv`, for every node off it: 1 is a dead end, a spur
function _spurRails(conv, segs) {
  var r = {};
  for (var sid in segs) if (own(segs, sid)) {
    var s = segs[sid], ia = own(conv, s.a), ib = own(conv, s.b);
    if (ia && !ib) r[s.b] = (r[s.b] || 0) + 1;
    else if (ib && !ia) r[s.a] = (r[s.a] || 0) + 1;
  }
  return r;
}

function pairIndex(dev) {
  var out = {};
  for (var sid in dev.segments) if (own(dev.segments, sid)) {
    var s = dev.segments[sid];
    out[s.a + '>' + s.b] = sid;
    out[s.b + '>' + s.a] = sid;
  }
  return out;
}

// =====================================================================================
// 7b. C2LR SWAP-OR-STAY -- `qccd/arch/c2lr.py` and `qccd/verify/c2lr.py`, line for line
// =====================================================================================
//
// A C2LR device (docs/c2lr.md, arXiv:2403.00756) moves its crystals by direction bits and
// one shared junction waveform, so a step's routes are the DEVICE's matching and never the
// programme's.  The browser has to expand a step itself, for three reasons: a programme
// written here has no Python expansion to draw (`_c2lrLower`), the re-pricer charges one
// primitive per step and has to know who moved (`priceFrames`), and R2/R3/R5/R22 exempt a
// step only BECAUSE its routes came from the device.  A frame's `moves` are drawing data;
// an exemption keyed on them would be one a programme could claim by writing them.  So the
// twin expands from the template's bits and the device, as `C2LRTracker.expand` does, and
// `tests/test_engine_parity.py` compares the two on every C2LR programme in its corpus.
//
// The legs' two-crystal state (C1) is a fact about the whole history, so the tracker is
// carried through every frame of a walk, exactly as the replay carries its one.

//: The four single diagonals the paper demonstrates, and the proposal's two-pair steps.
var C2LR_DIAGONALS = ['WS', 'WN', 'ES', 'EN'];
var C2LR_PAIRINGS = { P1: [['W', 'S'], ['N', 'E']], P2: [['W', 'N'], ['S', 'E']] };
var C2LR_TEMPLATES = ['swap_or_stay', 'reorder_or_not'];
//: `qccd.ir.tsir.TEMPLATE_KINDS`, for the refusal that names them
var C2LR_TEMPLATE_KINDS = ['loop_shift', 'swap_or_stay', 'reorder_or_not'];
var C2LR_OPPOSITE = { W: 'E', E: 'W', N: 'S', S: 'N' };
var C2LR_EPS = 1e-6;

// `NotC2LR`: the device is not a C2LR lattice, so a swap-or-stay step has no matching on it
function NotC2LR(msg) { EngineError.call(this, msg); this.name = 'NotC2LR'; }
NotC2LR.prototype = Object.create(EngineError.prototype);
NotC2LR.prototype.constructor = NotC2LR;

function _c2lrDir(dx, dy) {
  if (Math.abs(dy) <= C2LR_EPS && Math.abs(dx) > C2LR_EPS) return dx > 0 ? 'E' : 'W';
  // y grows down the page: N is the smaller y
  if (Math.abs(dx) <= C2LR_EPS && Math.abs(dy) > C2LR_EPS) return dy > 0 ? 'S' : 'N';
  return null;
}

// `variation_of`: the step type a template names, with C1's comparison key and its label
function c2lrVariation(tpl) {
  var v;
  if (tpl.diagonal !== undefined && tpl.diagonal !== null) {
    v = { form: 'diagonal', diagonal: String(tpl.diagonal), parity: null, pairing: null };
  } else {
    var cb = tpl.checkerboard || {};
    v = { form: 'checkerboard', diagonal: null, parity: Math.trunc(Number(unbox(cb.parity))),
          pairing: String(cb.pairing) };
  }
  v.key = v.form + '|' + v.diagonal + '|' + v.parity + '|' + v.pairing;
  v.assumed = v.form === 'checkerboard';
  v.label = v.form === 'diagonal' ? v.diagonal
          : 'checkerboard ' + v.pairing + ' at parity ' + v.parity;
  v.arms = v.form === 'diagonal' ? [[v.diagonal[0], v.diagonal[1]]]
         : (C2LR_PAIRINGS[v.pairing] || []);
  return v;
}

// `_build`: the lattice read off the device, or the reason it is not one -- the same
// sentence `qccd.arch.c2lr` says, because the page's refusal says what Python would
function _c2lrBuild(dev) {
  var legs = [], junctions = [], nid, sid, i;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    (dev.nodes[nid].kind === 'site' ? legs : junctions).push(nid);
  }
  legs.sort(_cmpStr); junctions.sort(_cmpStr);
  if (!legs.length) throw new NotC2LR('the machine has no legs: no site to hold a crystal');
  var inc = {};
  for (nid in dev.nodes) if (own(dev.nodes, nid)) inc[nid] = [];
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var sg = dev.segments[sid];
    inc[sg.a].push(sid); inc[sg.b].push(sid);
  }
  var pos = {};
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    var p = dev.nodes[nid].pos;
    pos[nid] = [Number(p[0]), p.length > 1 ? Number(p[1]) : 0.0];
  }
  var arm = {}, ends = {}, rail = {};
  for (i = 0; i < junctions.length; i++) arm[junctions[i]] = {};
  for (i = 0; i < legs.length; i++) {
    var leg = legs[i], segs = inc[leg];
    if (segs.length !== 2) {
      throw new NotC2LR('leg ' + leg + ' has ' + segs.length + " rails; a leg is a wire's " +
                        'centre, joined to the two junctions it lies between');
    }
    var here = {}, order = [];
    for (var k = 0; k < 2; k++) {
      var s = dev.segments[segs[k]], j = s.a === leg ? s.b : s.a;
      if (dev.nodes[j].kind === 'site') {
        throw new NotC2LR('leg ' + leg + ' is joined to ' + j + ", another site; a leg's " +
                          'rails end at junctions');
      }
      var d = _c2lrDir(pos[leg][0] - pos[j][0], pos[leg][1] - pos[j][1]);
      if (d === null) throw new NotC2LR('leg ' + leg + ' is not on an axis through junction ' + j);
      if (own(arm[j], d)) {
        throw new NotC2LR('junction ' + j + ' has two ' + d + ' legs (' + arm[j][d] + ' and ' +
                          leg + ')');
      }
      arm[j][d] = leg;
      if (!own(here, j)) order.push(j);
      here[j] = d;
      rail[leg + '>' + j] = segs[k];
    }
    if (order.length !== 2 || C2LR_OPPOSITE[here[order[0]]] !== here[order[1]]) {
      var j1 = order[0], j2 = order.length > 1 ? order[1] : order[0];
      throw new NotC2LR('leg ' + leg + ' is not between its junctions ' + j1 + ' and ' + j2 +
                        ': it is their ' + here[j1] + ' and ' + here[j2] + ' arm (a ' +
                        'wrap-around wire is not a leg)');
    }
    ends[leg] = { order: order, arm: here };
  }
  for (i = 0; i < junctions.length; i++) {
    var js = inc[junctions[i]];
    for (var q = 0; q < js.length; q++) {
      var t = dev.segments[js[q]], o = t.a === junctions[i] ? t.b : t.a;
      if (dev.nodes[o].kind !== 'site') {
        throw new NotC2LR('junction ' + junctions[i] + ' is joined straight to another ' +
                          'junction; every wire of a C2LR lattice carries a leg');
      }
    }
  }
  // the checkerboard: (r + c) mod 2 by the junctions' ranks along each axis, and only if
  // every leg then joins two colours
  var xs = {}, ys = {}, xl = [], yl = [];
  for (i = 0; i < junctions.length; i++) {
    var x6 = _pyRound6(pos[junctions[i]][0]), y6 = _pyRound6(pos[junctions[i]][1]);
    if (!own(xs, x6)) { xs[x6] = true; xl.push(x6); }
    if (!own(ys, y6)) { ys[y6] = true; yl.push(y6); }
  }
  xl.sort(_cmpNum); yl.sort(_cmpNum);
  var rx = {}, ry = {};
  for (i = 0; i < xl.length; i++) rx[xl[i]] = i;
  for (i = 0; i < yl.length; i++) ry[yl[i]] = i;
  var colour = {};
  for (i = 0; i < junctions.length; i++) {
    var jn = junctions[i];
    colour[jn] = (rx[_pyRound6(pos[jn][0])] + ry[_pyRound6(pos[jn][1])]) % 2;
  }
  for (i = 0; i < legs.length; i++) {
    var e = ends[legs[i]].order;
    if (colour[e[0]] === colour[e[1]]) { colour = null; break; }
  }
  var legSet = {};
  for (i = 0; i < legs.length; i++) legSet[legs[i]] = true;
  return { legs: legs, legSet: legSet, junctions: junctions, arm: arm, ends: ends,
           rail: rail, colour: colour, _pairs: {} };
}

// `C2LRGeometry.pairs`: leg -> [the junction it is paired at, its partner leg] under `v`
function c2lrPairs(geo, v) {
  if (own(geo._pairs, v.key)) return geo._pairs[v.key];
  if (v.form === 'checkerboard' && geo.colour === null) {
    throw new NotC2LR('this lattice has no checkerboard colouring: some leg joins two ' +
                      'junctions of the same colour');
  }
  var out = {};
  for (var i = 0; i < geo.junctions.length; i++) {
    var j = geo.junctions[i];
    if (v.form === 'checkerboard' && geo.colour[j] !== v.parity) continue;
    var arms = geo.arm[j] || {};
    for (var k = 0; k < v.arms.length; k++) {
      var la = arms[v.arms[k][0]], lb = arms[v.arms[k][1]];
      if (la === undefined || lb === undefined) continue;
      out[la] = [j, lb];
      out[lb] = [j, la];
    }
  }
  return (geo._pairs[v.key] = out);
}

// `C2LRGeometry.junction_of`: the end at which `leg` is one of the variation's arms -- what
// the page draws a stayer's shift against
function c2lrJunctionOf(geo, leg, v) {
  if (v.form === 'checkerboard' && geo.colour === null) return null;
  if (!own(geo.ends, leg)) return null;
  var names = {};
  for (var k = 0; k < v.arms.length; k++) { names[v.arms[k][0]] = true; names[v.arms[k][1]] = true; }
  var e = geo.ends[leg];
  for (var i = 0; i < e.order.length; i++) {
    var j = e.order[i];
    if (v.form === 'checkerboard' && geo.colour[j] !== v.parity) continue;
    if (own(names, e.arm[j])) return j;
  }
  return null;
}

// `declared`: what the device's `control.c2lr` block offers
function c2lrDeclared(control) {
  var b = (control && control.c2lr) || {};
  var list = function (v, dflt) { return (v === undefined ? dflt : v).map(function (x) { return String(x); }); };
  return { diagonals: list(b.diagonals, C2LR_DIAGONALS), checkerboard: list(b.checkerboard, []),
           assumed: list(b.assumed, ['checkerboard']),
           shared_signals: b.shared_signals, inputs_per_leg: b.inputs_per_leg,
           switches_per_leg: b.switches_per_leg };
}

function isC2LR(control) {
  return !!control && own(control, 'model') && _pyStrOf(control.model) === 'c2lr';
}

// Everything a walk needs to know about one device, built once: whether it declares C2LR
// control, its lattice (or why it has none), what it offers, and its class table.  `null`
// geometry with a reason is a device that declares C2LR and is not a lattice.  Cached on
// the device OBJECT, as `qccd.arch.c2lr` caches by identity: the editor re-derives the
// device on every edit, so a stale entry can never be read.
var _C2LR_CACHE = (typeof WeakMap === 'function') ? new WeakMap() : null;
function c2lrContext(dev, control, name, classes) {
  var label = pyRepr(name === undefined || name === null ? 'device' : String(name));
  if (!isC2LR(control)) {
    var model = control && own(control, 'model') ? _pyStrOf(control.model) : 'simd_classes';
    return { on: false, geo: null, offer: null, classes: classes || {},
             why: 'machine ' + label + ' does not declare C2LR control (control.model is ' +
                  pyRepr(model) + ", not 'c2lr')" };
  }
  var hit = _C2LR_CACHE ? _C2LR_CACHE.get(dev) : null;
  if (!hit) {
    try { hit = { geo: _c2lrBuild(dev), why: null }; }
    catch (err) {
      if (!(err instanceof NotC2LR)) throw err;
      hit = { geo: null, why: err.message };
    }
    if (_C2LR_CACHE) _C2LR_CACHE.set(dev, hit);
  }
  return { on: true, geo: hit.geo, offer: c2lrDeclared(control), classes: classes || {},
           why: hit.why === null ? 'it is one' : 'machine ' + label + ': ' + hit.why };
}

// `template_problems`, for the two C2LR kinds: the template's SHAPE (C2)
function c2lrShape(tpl, participants) {
  var kind = tpl.kind;
  if (C2LR_TEMPLATES.indexOf(kind) < 0) {
    return ['unknown movement template kind ' + pyRepr(kind === undefined ? null : kind) +
            ' (known: ' + C2LR_TEMPLATE_KINDS.join(', ') + ')'];
  }
  var out = [], allowed = kind === 'swap_or_stay'
    ? { kind: 1, diagonal: 1, checkerboard: 1, toward: 1 } : { kind: 1, reverse: 1 };
  var extra = [];
  for (var k in tpl) if (own(tpl, k) && !own(allowed, k)) extra.push(k);
  extra.sort(_cmpStr);
  if (extra.length) {
    out.push('a ' + kind + ' template carries ' + extra.map(pyRepr).join(', ') +
             '; its only per-crystal choice is the list it names (C2)');
  }
  if (participants && participants.length) {
    out.push('a ' + kind + " step lists its own participants; its routes are the machine's " +
             "matching, never the programme's (C2)");
  }
  var ions = function (v, what) {
    if (!Array.isArray(v) || !v.every(function (x) { return typeof x === 'string'; })) {
      return ['`' + what + '` must be a list of ion names'];
    }
    var dup = [];
    for (var i = 0; i < v.length; i++) {
      if (v.indexOf(v[i]) !== v.lastIndexOf(v[i]) && dup.indexOf(v[i]) < 0) dup.push(v[i]);
    }
    dup.sort(_cmpStr);
    return dup.length ? ['`' + what + '` names ' + pyRepr(dup[0]) + ' twice'] : [];
  };
  if (kind === 'reorder_or_not') return out.concat(ions(tpl.reverse === undefined ? [] : tpl.reverse, 'reverse'));
  var hasD = tpl.diagonal !== undefined && tpl.diagonal !== null;
  var hasC = tpl.checkerboard !== undefined && tpl.checkerboard !== null;
  if (hasD === hasC) {
    out.push('a swap_or_stay template names exactly one of `diagonal` and `checkerboard`');
  } else if (hasD && C2LR_DIAGONALS.indexOf(tpl.diagonal) < 0) {
    out.push('diagonal ' + pyRepr(tpl.diagonal) + ' is not one of ' + C2LR_DIAGONALS.join(', '));
  } else if (hasC) {
    var cb = tpl.checkerboard, keys = _isPlainObject(cb) ? Object.keys(cb).sort(_cmpStr) : null;
    if (!keys || keys.join(',') !== 'pairing,parity') {
      out.push('`checkerboard` is {"parity": 0 | 1, "pairing": "P1" | "P2"}');
    } else {
      var par = unbox(cb.parity);
      if (typeof par === 'boolean' || (par !== 0 && par !== 1)) {
        out.push('checkerboard parity ' + pyRepr(cb.parity) + ' is not 0 or 1');
      }
      if (cb.pairing !== 'P1' && cb.pairing !== 'P2') {
        out.push('checkerboard pairing ' + pyRepr(cb.pairing) + ' is not P1 or P2');
      }
    }
  }
  return out.concat(ions(tpl.toward === undefined ? [] : tpl.toward, 'toward'));
}

// The template a frame carries, without the drawing's `shift`: what the programme wrote.
function c2lrTemplate(f) {
  var t = {};
  for (var k in f.c2lr) if (own(f.c2lr, k) && k !== 'shift') t[k] = _deep(f.c2lr[k]);
  return t;
}

function _c2lrSorted(o) { return Object.keys(o).sort(_cmpStr); }
function _c2lrKeys(o) {
  var out = {};
  for (var k in o) if (own(o, k)) out[k] = true;
  return out;
}

// `C2LRTracker`: the two-crystal state of every leg, followed through a programme.
//   near     crystal -> the junction it is nearer, for a crystal sharing its leg
//   entered  crystal -> [variation key, junction, leg, label] of the enter that put it in
function C2LRTracker(cx) {
  this.cx = cx; this.geo = cx.geo; this.legs = cx.geo.legSet;
  this.near = {}; this.entered = {}; this.fresh = true;
}
C2LRTracker.prototype.save = function () {
  return { near: _shallow(this.near), entered: _shallow(this.entered), fresh: this.fresh };
};
C2LRTracker.prototype.restore = function (s) {
  this.near = s.near; this.entered = s.entered; this.fresh = s.fresh;
};
C2LRTracker.prototype.contents = function (pos) {
  var out = {};
  for (var ion in pos) if (own(pos, ion)) {
    var s = pos[ion];
    if (own(this.legs, s)) (out[s] || (out[s] = [])).push(ion);
  }
  for (var l in out) if (own(out, l)) out[l].sort(_cmpStr);
  return out;
};
// the legs C1's exception covers now: two crystals, exactly one of which entered by an enter
C2LRTracker.prototype.excepted = function (pos) {
  var c = this.contents(pos), out = {};
  for (var leg in c) if (own(c, leg)) {
    if (c[leg].length !== 2) continue;
    var rec = 0;
    for (var i = 0; i < 2; i++) {
      var e = this.entered[c[leg][i]];
      if (e && e[2] === leg) rec++;
    }
    if (rec === 1) out[leg] = true;
  }
  return out;
};
C2LRTracker.prototype.settle = function (pos) {
  var c = this.contents(pos), ion, leg;
  for (ion in this.near) if (own(this.near, ion)) {
    leg = pos[ion];
    if (!own(c, leg) || c[leg].length < 2) delete this.near[ion];
  }
  for (ion in this.entered) if (own(this.entered, ion)) {
    leg = pos[ion];
    if (this.entered[ion][2] !== leg || !own(c, leg) || c[leg].length < 2) delete this.entered[ion];
  }
};
C2LRTracker.prototype.exitProblems = function (leaving, before, v, how) {
  var out = [], exc = this.excepted(before), ions = _c2lrSorted(leaving);
  for (var i = 0; i < ions.length; i++) {
    var ion = ions[i], leg = leaving[ion];
    if (!own(exc, leg)) continue;
    var rec = this.entered[ion];
    if (!rec || rec[2] !== leg) {
      out.push(ion + ' leaves leg ' + leg + ' by ' + how + ', but ' + leg + ' holds two ' +
               'crystals and ' + ion + ' is not the one that entered it: only the crystal ' +
               'that entered may leave (C1)');
    } else if (v === null || rec[0] !== v.key) {
      out.push(ion + ' entered leg ' + leg + ' by ' + rec[3] + ' and leaves it by ' + how +
               '; it must leave by the step type it entered by (C1)');
    }
  }
  return out;
};
// `observe`: a cycle that is not a C2LR template.  `instr` is `{id, type, cls, template}`
// (`template` true for a rotation) or null for a re-placement.
C2LRTracker.prototype.observe = function (before, after, instr) {
  if (instr && instr.type === 'swap' && instr.pairs) this.swap(instr.pairs);
  var excB = this.excepted(before), moved = [], ion;
  for (ion in before) if (own(before, ion) && after[ion] !== before[ion]) moved.push(ion);
  var c1 = [], c2 = [];
  if (instr) {
    var what = 'a plain ' + (instr.cls ? instr.cls : 'move') + ' step', leaving = {};
    for (var i = 0; i < moved.length; i++) {
      if (own(this.legs, before[moved[i]])) leaving[moved[i]] = before[moved[i]];
    }
    c1 = this.exitProblems(leaving, before, null, what);
    if (instr.type === 'simd' && !instr.template && _c2lrClass(this.cx, instr.cls)) {
      c2.push('a ' + instr.cls + " step lists its own routes; a C2LR step's only per-leg " +
              "choice is the direction bit, and its routes are the machine's (C2)");
    }
  }
  for (var m = 0; m < moved.length; m++) { delete this.near[moved[m]]; delete this.entered[moved[m]]; }
  this.settle(after);
  var check = this.fresh;
  this.fresh = instr === null;
  return _c2lrStep({ c1: c1, c2: c2, excBefore: excB, excAfter: this.excepted(after),
                     checkBefore: check });
};
C2LRTracker.prototype.init = function (before, after) { this.observe(before, after, null); };
// `swap`: a `swap` instruction, each pair two crystals sharing a leg, trade ends.  The one that
// now stands at the end an enter came in by takes over that enter's record, so it is the one C1
// lets leave, by the step type of the enter (an exit after a swap completes the trade).
C2LRTracker.prototype.swap = function (pairs) {
  for (var i = 0; i < pairs.length; i++) {
    var a = pairs[i][0], b = pairs[i][1];
    var na = own(this.near, a) ? this.near[a] : null, nb = own(this.near, b) ? this.near[b] : null;
    if (na !== null || nb !== null) {
      delete this.near[a]; delete this.near[b];
      if (nb !== null) this.near[a] = nb;
      if (na !== null) this.near[b] = na;
    }
    var ea = own(this.entered, a), eb = own(this.entered, b);
    if (ea && !eb) { this.entered[b] = this.entered[a]; delete this.entered[a]; }
    else if (eb && !ea) { this.entered[a] = this.entered[b]; delete this.entered[b]; }
  }
};

function _c2lrClass(cx, cls) {
  if (!cls) return false;
  if (C2LR_TEMPLATES.indexOf(cls) >= 0) return true;
  var c = cx.classes && own(cx.classes, cls) ? cx.classes[cls] : null;
  return !!c && _pyStrOf(c.type === undefined ? null : c.type) === 'c2lr';
}

function _c2lrStep(o) {
  var s = { kind: 'other', variation: null, participants: [], movers: [], stayers: [],
            reversed: [], heated: null, c1: [], c2: [], c6: [], excBefore: {}, excAfter: {},
            checkBefore: false };
  for (var k in o) if (own(o, k)) s[k] = o[k];
  s.exchange = s.kind === 'swap_or_stay';
  s.template = C2LR_TEMPLATES.indexOf(s.kind) >= 0;
  s.assumed = !!(s.variation && s.variation.assumed);
  return s;
}

C2LRTracker.prototype._inLeg = function (id, ion, pos, what) {
  if (!own(pos, ion)) {
    throw new EngineError('instruction ' + id + ': ' + what + ' names ' + ion + ', which is not placed');
  }
  var site = pos[ion];
  if (!own(this.legs, site)) {
    throw new EngineError('instruction ' + id + ': ' + what + ' names ' + ion + ', which is at ' +
                          site + ', not in a leg; a C2LR step shifts crystals in legs');
  }
  return site;
};

// `expand`: a C2LR template at positions `pos` -> `{step, after}`.  Throws EngineError,
// worded as the replay's ReplayError, for a step that cannot execute.
C2LRTracker.prototype.expand = function (id, tpl, pos) {
  var bad = c2lrShape(tpl, []);
  if (bad.length) throw new EngineError('instruction ' + id + ': ' + bad[0]);
  var kind = tpl.kind, ion, i;
  var check = this.fresh;
  this.fresh = false;
  var excB = this.excepted(pos);
  if (kind === 'reorder_or_not') {
    var rev = (tpl.reverse || []).map(String);
    for (i = 0; i < rev.length; i++) this._inLeg(id, rev[i], pos, 'reorder_or_not');
    return { step: _c2lrStep({ kind: kind, reversed: rev, stayers: _c2lrSorted(pos),
                               heated: _c2lrKeys(pos), excBefore: excB, excAfter: excB,
                               checkBefore: check }),
             after: _shallow(pos) };
  }
  var v = c2lrVariation(tpl), pairs;
  try { pairs = c2lrPairs(this.geo, v); }
  catch (err) { throw new EngineError('instruction ' + id + ': ' + err.message); }
  var offer = this.cx.offer, c6 = [], c1 = [];
  if (v.form === 'diagonal' && offer.diagonals.indexOf(v.diagonal) < 0) {
    c6.push('the machine does not offer diagonal ' + v.diagonal + ' (it offers ' +
            (offer.diagonals.join(', ') || 'none') + ') (C6)');
  }
  if (v.form === 'checkerboard' && offer.checkerboard.indexOf(v.pairing) < 0) {
    c6.push('the machine does not offer the checkerboard pairing ' + v.pairing + ' (it offers ' +
            (offer.checkerboard.join(', ') || 'none') + ') (C6)');
  }
  var contents = this.contents(pos), toward = {}, bits = (tpl.toward || []).map(String);
  for (i = 0; i < bits.length; i++) {
    ion = bits[i];
    var leg = this._inLeg(id, ion, pos, 'swap_or_stay'), pair = pairs[leg];
    if (pair === undefined) {
      c6.push(ion + ' is shifted toward a junction from leg ' + leg + ', which has no partner ' +
              'under ' + v.label + " (the machine's edge); a crystal there can only stay (C6)");
      continue;
    }
    if ((contents[leg] || []).length > 1 && this.near[ion] !== pair[0]) {
      c1.push(ion + ' cannot shift toward ' + pair[0] + ': leg ' + leg + ' holds two crystals ' +
              'and the one nearer ' + pair[0] + ' is in the way (C1)');
      continue;
    }
    toward[leg] = ion;
  }
  // the exchange: at every pair, the crystal toward the junction in one leg crosses to the
  // other, leg -> junction -> partner leg, along the device's own two rails
  var moves = [], where = {}, legs = _c2lrSorted(toward);
  for (i = 0; i < legs.length; i++) {
    var l = legs[i], who = toward[l], jp = pairs[l];
    moves.push({ ion: who, src: l, dst: jp[1], junction: jp[0],
                 via: [this.geo.rail[l + '>' + jp[0]], this.geo.rail[jp[1] + '>' + jp[0]]] });
    where[who] = jp;
  }
  var after = _shallow(pos), leavers = {};
  for (i = 0; i < moves.length; i++) { after[moves[i].ion] = moves[i].dst; leavers[moves[i].ion] = moves[i].src; }
  c1 = c1.concat(this.exitProblems(leavers, pos, v, 'swap-or-stay ' + v.label));
  var nc = this.contents(after);
  for (i = 0; i < moves.length; i++) { delete this.near[moves[i].ion]; delete this.entered[moves[i].ion]; }
  for (i = 0; i < moves.length; i++) {
    var mv = moves[i], j = where[mv.ion][0], into = where[mv.ion][1], here = nc[into] || [];
    if (here.length > 2) {
      c1.push('leg ' + into + ' would hold ' + here.length + ' crystals after ' + mv.ion +
              ' enters it (C1: at most two, and two only between an enter and its exit)');
    } else if (here.length === 2) {
      var other = here[0] === mv.ion ? here[1] : here[0];
      this.near[mv.ion] = j;
      if (!own(where, other)) {
        // an ENTER: the crystal joins one that stayed
        this.entered[mv.ion] = [v.key, j, into, 'swap-or-stay ' + v.label];
        var e = this.geo.ends[into].order, far = e[0] !== j ? e[0] : e[1];
        if (!own(this.near, other)) this.near[other] = far;
      }
    }
  }
  this.settle(after);
  var movers = moves.map(function (x) { return x.ion; }).sort(_cmpStr), isMover = {}, stay = [];
  for (i = 0; i < movers.length; i++) isMover[movers[i]] = true;
  var all = _c2lrSorted(pos);
  for (i = 0; i < all.length; i++) if (!own(isMover, all[i])) stay.push(all[i]);
  return { step: _c2lrStep({ kind: kind, variation: v, participants: moves, movers: movers,
                             stayers: stay, heated: _c2lrKeys(pos), c1: c1, c6: c6, excBefore: excB,
                             excAfter: this.excepted(after), checkBefore: check }),
           after: after };
};

// `frame_view`'s `shift`: every crystal that keeps a leg to itself through a swap-or-stay
// step, as [the junction its C2LR shift is measured from, +1 toward | -1 away]
function c2lrShift(geo, step, tpl, before, after) {
  var out = {}, nb = {}, na = {}, ion, toward = {};
  if (step.kind !== 'swap_or_stay' || !step.variation) return out;
  for (ion in before) if (own(before, ion)) nb[before[ion]] = (nb[before[ion]] || 0) + 1;
  for (ion in after) if (own(after, ion)) na[after[ion]] = (na[after[ion]] || 0) + 1;
  var bits = tpl.toward || [];
  for (var b = 0; b < bits.length; b++) toward[String(bits[b])] = true;
  for (var i = 0; i < step.stayers.length; i++) {
    ion = step.stayers[i];
    var leg = before[ion];
    if (!own(geo.legSet, leg) || after[ion] !== leg) continue;
    if (nb[leg] !== 1 || na[leg] !== 1) continue;
    var j = c2lrJunctionOf(geo, leg, step.variation);
    if (j !== null) out[ion] = [j, own(toward, ion) ? 1 : -1];
  }
  return out;
}

// THE LOWERER'S WALK: `qccd.verify.c2lr.walk`, which `page_steps` draws a programme from.
// Positions alone, through every frame the lowerer emits, so an authored swap-or-stay
// frame carries the same `moves` and `shift` a Python-built page would.  Like
// `page_steps`, it stops expanding at the first step that cannot execute: the replay
// refuses the programme there and nothing after it has a position to be drawn from.
function _c2lrWalker(ctx) {
  var cx = ctx.c2lr;
  if (!cx || !cx.on || !cx.geo) return null;
  return ctx._walk || (ctx._walk = { pos: {}, trk: new C2LRTracker(cx), dead: false });
}
function _c2lrInit(ctx, place) {
  var w = _c2lrWalker(ctx);
  if (!w || w.dead) return;
  var before = _shallow(w.pos);
  for (var k in place) if (own(place, k)) w.pos[k] = place[k];
  w.trk.init(before, w.pos);
}
function _c2lrRotate(ctx, loop, delta, cls) {
  var w = _c2lrWalker(ctx);
  if (!w || w.dead) return;
  var before = _shallow(w.pos), lp = ctx.dev.loops[loop];
  if (lp && delta) {
    // by SLOTS, as `qccd.verify.c2lr` walks `Device.shift_map`
    var seq = slotsOf(lp.nodes, bendsOf(ctx.dev)), k = seq.length, step = delta > 0 ? 1 : -1;
    var idx = {}, i;
    for (i = 0; i < k; i++) idx[seq[i]] = i;
    for (var h = 0; h < Math.abs(delta); h++) {
      var next = {};
      for (var ion in w.pos) if (own(w.pos, ion)) {
        var at = idx[w.pos[ion]];
        next[ion] = at === undefined ? w.pos[ion] : seq[((at + step) % k + k) % k];
      }
      w.pos = next;
    }
  }
  w.trk.observe(before, w.pos, { type: 'simd', cls: cls, template: true });
}
function _c2lrMoves(ctx, cls, moves) {
  var w = _c2lrWalker(ctx);
  if (!w || w.dead) return;
  var before = _shallow(w.pos);
  for (var i = 0; i < moves.length; i++) {
    var path = moves[i][1];
    w.pos[moves[i][0]] = path[path.length - 1];
  }
  w.trk.observe(before, w.pos, { type: 'simd', cls: cls, template: false });
}
// a swap-or-stay or reorder-or-not statement: its frame, expanded where the walk can
function _c2lrLower(ctx, cls, tpl) {
  var f = { type: 'simd', cls: cls, mode: 'inter', moves: [], entails: [], c2lr: _deep(tpl) };
  var w = _c2lrWalker(ctx);
  if (!w || w.dead) return f;
  var before = w.pos, got;
  try { got = w.trk.expand(ctx.idSeq, tpl, before); }
  catch (err) { w.dead = true; return f; }
  var parts = got.step.participants;
  for (var i = 0; i < parts.length; i++) {
    f.moves.push([parts[i].ion, [parts[i].src, parts[i].junction, parts[i].dst]]);
  }
  if (tpl.kind === 'swap_or_stay') f.c2lr.shift = c2lrShift(w.trk.geo, got.step, tpl, before, got.after);
  w.pos = got.after;
  return f;
}

// THE RULES THE BROWSER CHECKS ON A C2LR DEVICE, from the facts `priceFrames` put on the
// window (`w.c2lr`, the twin of `CycleView.c2lr`).  Silent on every other device, where the
// window carries none.  C3 and C4 hold by construction, and are run anyway, as in Python.
function _c1(w) {
  var s = w.c2lr;
  if (!s) return [];
  var legs = s.legs, out = [], i;
  var judge = function (occ, ok, when) {
    for (var k = 0; k < legs.length; k++) {
      var n = occ[legs[k]] || 0;
      if (n > 1 && !own(ok, legs[k])) {
        out.push(_v('C1', w.id, 'leg ' + legs[k] + ' holds ' + n + ' crystals ' + when +
                    ', but a leg holds one, or two only between a swap-or-stay enter and its exit'));
      }
    }
  };
  var ob = s.occBefore;
  if (s.checkBefore) judge(ob, s.excBefore, 'before the step');
  if (w.type === 'simd' && w.nmv) {
    var during = {}, both = {};
    for (i = 0; i < legs.length; i++) {
      var l = legs[i];
      during[l] = Math.max(ob[l] || 0, w.occ[l] || 0) + (w.transits[l] || 0);
    }
    for (var a in s.excBefore) if (own(s.excBefore, a)) both[a] = true;
    for (var b in s.excAfter) if (own(s.excAfter, b)) both[b] = true;
    judge(during, both, 'during the step');
  }
  judge(w.occ, s.excAfter, 'after the step');
  for (i = 0; i < s.c1.length; i++) out.push(_v('C1', w.id, s.c1[i]));
  return out;
}
function _c2(w) {
  var s = w.c2lr;
  return s ? s.c2.map(function (m) { return _v('C2', w.id, m); }) : [];
}
function _c3(w) { return []; }
function _c4(w) { return []; }
function _c2lrRest(w, rule, test, say) {
  var s = w.c2lr, out = [];
  if (!s) return out;
  var states = s.checkBefore ? [[s.posBefore, 'before']] : [];
  states.push([w.pos, 'after']);
  for (var k = 0; k < states.length; k++) {
    var pos = states[k][0], ions = _c2lrSorted(pos);
    for (var i = 0; i < ions.length; i++) {
      if (test(pos[ions[i]])) out.push(_v(rule, w.id, say(ions[i], pos[ions[i]], states[k][1])));
    }
  }
  return out;
}
function _c5(w) {
  var s = w.c2lr;
  return _c2lrRest(w, 'C5', function (site) { return !own(s ? s.legSet : {}, site); },
                   function (ion, site, when) {
                     return 'crystal ' + ion + ' rests at ' + site + ' ' + when + ' the step, ' +
                            'which is not a leg; every crystal ends a step at a leg centre'; });
}
function _c6(w) {
  var s = w.c2lr;
  if (!s || !s.exchange) return [];
  var out = s.c6.map(function (m) { return _v('C6', w.id, m); });
  var forms = w.c2lrForms;
  if (forms && s.variation && forms.indexOf(s.variation.form) < 0) {
    out.push(_v('C6', w.id, 'a ' + s.variation.form + ' step (' + s.variation.label + '), which ' +
                'this rule set does not allow (it allows ' +
                (forms.slice().sort(_cmpStr).join(', ') || 'none') + '): the two-pair ' +
                'checkerboard steps were not demonstrated in arXiv:2403.00756'));
  }
  return out;
}
function _c7(w) {
  return _c2lrRest(w, 'C7', function (site) { return w.deg(site) >= 3; },
                   function (ion, site, when) {
                     return 'crystal ' + ion + ' rests on junction ' + site + ' ' + when + ' the step'; });
}
function _c9(w) {
  var s = w.c2lr;
  if (!s || !s.template) return [];
  var missed = [];
  for (var ion in s.posBefore) if (own(s.posBefore, ion) && !own(s.heated, ion)) missed.push(ion);
  if (!missed.length) return [];
  missed.sort(_cmpStr);
  return [_v('C9', w.id, missed.length + " crystal(s) not heated by the step's waveform (e.g. " +
             pyRepr(missed.slice(0, 4)) + ')')];
}

// C10, once per programme: `c2lr_document_violations`
function c2lrDocumentViolations(cx) {
  if (!cx || !cx.on) return [];
  if (!cx.geo) {
    return [_v('C10', -1, 'the machine declares C2LR control but is not a lattice of legs: ' + cx.why)];
  }
  var d = cx.offer, out = [], sig = unbox(d.shared_signals);
  if (typeof sig === 'boolean' || typeof sig !== 'number' || !Number.isInteger(sig) || sig < 1) {
    out.push(_v('C10', -1, "the machine's control.c2lr declares no number of shared analog " +
                           'signals (shared_signals)'));
  }
  var each = [['inputs_per_leg', 'digital input'], ['switches_per_leg', 'switch']];
  for (var i = 0; i < each.length; i++) {
    // `d.get(key) != 1`, where Python's True and 1.0 both equal 1
    var v = unbox(d[each[i][0]]);
    if (!(v === 1 || v === true)) {
      out.push(_v('C10', -1, "the machine's control.c2lr gives each leg " +
                             pyRepr(d[each[i][0]]) + ' ' + each[i][1] +
                             '(s) (' + each[i][0] + "); C2LR's per-leg control is exactly one"));
    }
  }
  return out;
}

//: C2LR's rules as the browser checks them, apart from `RULE_FNS` on purpose: those are
//: the 21 every page lists and badges, and these judge one kind of device only.  C8 is
//: recorded from the primitive and C10 is the document's; `render.py::BROWSER_C2LR_SET`
//: is asserted equal to this.
var C2LR_RULE_FNS = { C1: _c1, C2: _c2, C3: _c3, C4: _c4, C5: _c5, C6: _c6, C7: _c7, C9: _c9 };
var C2LR_RULE_CONSTRUCTED = ['C8', 'C10'];
function mirroredC2LRRules() {
  return Object.keys(C2LR_RULE_FNS).concat(C2LR_RULE_CONSTRUCTED).sort(_cmpStr);
}

// Structural checks that must run BEFORE pricing, because Python is silent on some of
// them and parity therefore cannot catch them.  The worst is the last: `Architecture.
// entails` swallows a KeyError and returns (), so dropping a movement class reprices the
// whole programme -- half the docking heat vanishes, runtime falls 14% -- with NO error
// anywhere in the stack.  A page that only diffed against Python would agree, confidently,
// with a wrong number.
function validateProgram(dev, frames, classes) {
  var out = [], seen = {}, loopOk = {}, fi, i, vBends = null;
  var pair = pairIndex(dev);
  // WHERE EVERY ION IS, walked alongside the structural checks.  `replay.py` REFUSES a
  // participant that is not where it says it is -- "instruction 2: ion d1 declared at T1
  // but is at T2" -- and stops, so no rule ever runs and no number is produced.  Without
  // this the browser priced such a programme happily (cost 5, steps 6) for something
  // Python cannot execute at all, and the stage animated an ion teleporting.  It is a
  // STRUCTURAL break, so the price refuses and the stage freezes off the same array.
  var pos = {};
  for (fi = 0; fi < frames.length; fi++) {
    var f = frames[fi];
    if (f.type === 'init') {
      for (var ion in f.place) if (own(f.place, ion)) {
        if (!own(dev.nodes, f.place[ion])) {
          _bump(out, seen, { kind: 'unknown_node', instr: f.id === undefined ? fi : f.id,
                             ion: ion, node: f.place[ion] });
        }
        pos[ion] = f.place[ion];
      }
    }
    if (f.type !== 'simd') continue;
    if (f.cls && classes && !own(classes, f.cls)) {
      _bump(out, seen, { kind: 'unknown_class', instr: f.id === undefined ? fi : f.id,
                         cls: f.cls });
    }
    if (f.shift) {
      var lid = f.shift[0];
      // the positions have to follow the rotation, or the NEXT frame's declared source
      // is compared against where the ion was three cycles ago
      if (own(dev.loops, lid)) {
        // by SLOTS (`Device.shift_map`): a bend is passed, never landed on
        var sq = slotsOf(dev.loops[lid].nodes, vBends || (vBends = bendsOf(dev))), kk = sq.length;
        var dl = Math.trunc(Number(f.shift[1]));
        if (kk && dl) {
          var ix = {};
          for (var qi = 0; qi < kk; qi++) ix[sq[qi]] = qi;
          var next = {};
          for (var ion2 in pos) if (own(pos, ion2)) {
            var at = ix[pos[ion2]];
            if (at !== undefined) next[ion2] = sq[((at + dl) % kk + kk) % kk];
          }
          for (var ion3 in next) if (own(next, ion3)) pos[ion3] = next[ion3];
        }
      }
      if (!own(dev.loops, lid)) {
        _bump(out, seen, { kind: 'missing_loop', instr: f.id === undefined ? fi : f.id, loop: lid });
      } else if (Number(f.shift[1]) !== 0 && !own(loopOk, lid)) {
        // A rigid rotation shuttles across EVERY segment of the ring, so a shift needs
        // the ring to still BE a ring: `Device.shift_map` raises "loop is open; a rigid
        // shift is undefined" on an open one, and walks the wrap-around pair on a closed
        // one.  Nothing in the browser said so.  The `no_segment` check above ran only on
        // `moves` frames and `loopLengths` compares node COUNTS, so cutting a rail left
        // the count identical and the structural check completely silent -- measured on
        // cyclone_base, every one of E0..E7 escaped here and surfaced only as a
        // `price_error` thrown from inside the cost model, while the stage flew all 72
        // ions across a rail that was gone.
        //
        // A delta of 0 moves nothing and is legal over an open path, so it is not a break.
        // Memoised per loop id: `repriceNow` runs on every keystroke in the side editor
        // and a 1,975-frame deck programme over a 144-node ring would otherwise do ~284k
        // pair lookups each time.
        loopOk[lid] = true;
        var seq = dev.loops[lid].nodes;
        // `remove_segment` OPENS a loop by rotating the sequence so the cut lands at the
        // wrap, so an open loop's missing join is exactly `seq[last] -> seq[0]`.  Naming
        // that pair makes the message say what the cost model would have thrown.
        if (dev.loops[lid].closed === false) {
          _bump(out, seen, { kind: 'loop_broken', instr: f.id === undefined ? fi : f.id,
                             loop: lid, src: seq[seq.length - 1], dst: seq[0] });
        }
        for (i = 0; i < seq.length; i++) {
          var u = seq[i], v = seq[(i + 1) % seq.length];
          if (pair[u + '>' + v] === undefined) {
            _bump(out, seen, { kind: 'loop_broken', instr: f.id === undefined ? fi : f.id,
                               loop: lid, src: u, dst: v });
          }
        }
      }
    } else if (f.moves) {
      for (i = 0; i < f.moves.length; i++) {
        var mion = f.moves[i][0], path = f.moves[i][1];
        for (var p = 0; p < path.length; p++) {
          if (!own(dev.nodes, path[p])) {
            _bump(out, seen, { kind: 'unknown_node', instr: f.id === undefined ? fi : f.id,
                               ion: mion, node: path[p] });
          } else if (p > 0 && pair[path[p - 1] + '>' + path[p]] === undefined) {
            _bump(out, seen, { kind: 'no_segment', instr: f.id === undefined ? fi : f.id,
                               ion: mion, src: path[p - 1], dst: path[p] });
          }
        }
        if (own(pos, mion) && path.length && pos[mion] !== path[0]) {
          _bump(out, seen, { kind: 'declared_elsewhere',
                             instr: f.id === undefined ? fi : f.id,
                             ion: mion, src: path[0], dst: pos[mion] });
        }
        if (path.length) pos[mion] = path[path.length - 1];
      }
    }
  }
  return out;
}
function _bump(out, seen, rec) {
  var key = rec.kind + '|' + (rec.node || '') + '|' + (rec.cls || '') + '|' +
            (rec.loop || '') + '|' + (rec.src || '') + '|' + (rec.dst || '');
  if (own(seen, key)) { seen[key].count++; return; }
  rec.count = 1;
  seen[key] = rec;
  out.push(rec);
}

// A loop whose LENGTH changed still shifts, and produces different numbers with no error
// at all.  Recording the length at load and refusing to price a shift over a resized loop
// is the only thing that catches it.
function loopLengths(dev) {
  var out = {};
  for (var lid in dev.loops) if (own(dev.loops, lid)) out[lid] = dev.loops[lid].nodes.length;
  return out;
}

// =====================================================================================
// 8. THE TEXT SURFACE -- a strict subset of the emitted Python, parsed and re-rendered
// =====================================================================================
//
// The user asked to PROGRAM the architecture, so the side editor's language is the same
// Python `architecture_listing` already emits.  What you type is exactly what `m.source()`
// prints and exactly what `rebuild()` execs: copy the panel, paste into a .py, run it.
// Neither a form nor a JSON editor can say that.
//
// It is a GRAMMAR WITH NO EXPRESSION PRODUCTION, not `eval` with a blocklist.  There is no
// attribute access, no operator, no arithmetic, no comprehension, no control flow; `dict(
// ... )` is the only callable in value position and method names are checked against the
// whitelist AT PARSE TIME, so an unknown method is a red mark at a column rather than a
// runtime surprise.
//
//   program   := (statement | COMMENT | BLANK)*
//   statement := 'm' '=' 'Machine' '.' NAME '(' args ')'      -- seed
//              | 'm' '.' NAME '(' args ')'                    -- edit
//              | 'd' '=' 'DeviceBuilder' '(' args ')'         -- build
//              | 'd' '.' NAME '(' args ')'
//   args      := [ arg (',' arg)* [','] ]
//   arg       := NAME '=' value | '**' object | value
//   value     := STRING | NUMBER | 'True' | 'False' | 'None' | array | object | dictcall
//
// A logical line continues while bracket depth > 0 -- Python's own rule, and what admits
// the multi-line `set_curve(name, [\n dict(...),\n ...\n])` the emitter produces.
// STRING accepts ' and " on input (be generous to a human typing) but render() ALWAYS
// emits ", matching json.dumps.  Superset in, strict subset out: that is what lets the
// byte-for-byte `render(parse(x)) === x` assertion hold.

// ONE escape table, read by `tokenize` and written by `_pyStr`.  It used to be two open
// ternary chains ending in `: e` and `else if (code < 0x20)`, so the two halves named
// DIFFERENT sets and neither said so: `"A\bB"` was read as `AbB` and written as
// `"A<U+0008>B"` where `json.dumps` writes `"A\bB"`, `"A\x41B"` was read as `Ax41B`, and
// `"A\uZZZZB"` became a NUL because `String.fromCharCode(NaN)` is NUL.  All silent.
// Prose pasted out of a PDF carries form feeds and every `note=` / `source=` / `describe`
// field is free text, so this is reachable, and `render(parse(x)) === x` provably cannot
// hold while the two disagree.
var _ESC = { 'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f',
             '\\': '\\', '"': '"', "'": "'" };

function tokenize(src, line0) {
  var toks = [], i = 0, line = line0, col = 1;
  while (i < src.length) {
    var c = src[i];
    if (c === ' ' || c === '\t' || c === '\r') { i++; col++; continue; }
    if (c === '\n') { i++; line++; col = 1; continue; }
    if (c === '#') { while (i < src.length && src[i] !== '\n') i++; continue; }
    var start = { line: line, col: col };
    if (c === '"' || c === "'") {
      var quote = c, out = ''; i++; col++;
      while (i < src.length && src[i] !== quote) {
        if (src[i] === '\\') {
          var e = src[i + 1];
          if (e === 'u') {
            var hex = src.substr(i + 2, 4);
            if (!/^[0-9a-fA-F]{4}$/.test(hex)) {
              throw _perr(start, 'bad \\u escape: ' + JSON.stringify('\\u' + hex));
            }
            out += String.fromCharCode(parseInt(hex, 16));
            i += 6; col += 6;
          } else if (own(_ESC, e)) {
            out += _ESC[e]; i += 2; col += 2;
          } else {
            // REFUSING is safe precisely because `render()` provably emits only the
            // closed json.dumps set, so no emitted listing can contain one.  Falling
            // through to `: e` swallowed the backslash and mistranslated the character,
            // which is a whole class of silent corruption rather than two members of it.
            throw _perr(start, 'unknown escape ' + JSON.stringify('\\' + (e === undefined ? '' : e)) +
                        '; the emitter produces only \\\\ \\" \\b \\f \\n \\r \\t and \\uXXXX');
          }
        } else { out += src[i]; i++; col++; }
      }
      if (i >= src.length) throw _perr(start, 'unterminated string');
      i++; col++;
      toks.push({ t: 'str', v: out, at: start });
      continue;
    }
    if (/[0-9]/.test(c) || (c === '-' && /[0-9.]/.test(src[i + 1] || ''))) {
      var m = /^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?/.exec(src.slice(i));
      var text = m[0];
      i += text.length; col += text.length;
      var isFloat = /[.eE]/.test(text);
      var val = Number(text);
      if (!isFinite(val)) throw _perr(start, 'number is not finite: ' + text);
      toks.push({ t: 'num', v: isFloat ? new PyFloat(val) : val, at: start });
      continue;
    }
    if (/[A-Za-z_]/.test(c)) {
      var w = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i))[0];
      i += w.length; col += w.length;
      toks.push({ t: 'name', v: w, at: start });
      continue;
    }
    if ('()[]{},=:*.'.indexOf(c) >= 0) {
      if (c === '*' && src[i + 1] === '*') { toks.push({ t: 'op', v: '**', at: start }); i += 2; col += 2; continue; }
      toks.push({ t: 'op', v: c, at: start }); i++; col++;
      continue;
    }
    // `inf` / `nan` are rejected by the NUMBER rule because they are not JSON and the
    // emitter must never produce them either; anything else here is a real syntax error.
    throw _perr(start, 'unexpected character ' + JSON.stringify(c));
  }
  return toks;
}
function _perr(at, msg) {
  var e = new EditError(msg, 'syntax', null);
  e.line = at.line; e.col = at.col;
  return e;
}

// Split source into LOGICAL lines: a physical line continues while bracket depth > 0, and
// a `#` starts a comment that runs to end of line (never inside a string).
function logicalLines(src) {
  var lines = src.split('\n'), out = [], buf = null, depth = 0, startLine = 0;
  for (var i = 0; i < lines.length; i++) {
    var text = lines[i];
    if (buf === null) { buf = text; startLine = i + 1; } else { buf += '\n' + text; }
    depth += _depthDelta(text);
    if (depth <= 0) { out.push({ line: startLine, text: buf }); buf = null; depth = 0; }
  }
  if (buf !== null) out.push({ line: startLine, text: buf });
  return out;
}
function _depthDelta(text) {
  var d = 0, q = null;
  for (var i = 0; i < text.length; i++) {
    var c = text[i];
    if (q) { if (c === '\\') i++; else if (c === q) q = null; continue; }
    if (c === '"' || c === "'") { q = c; continue; }
    if (c === '#' || (c === '/' && text[i + 1] === '/')) break;
    if (c === '(' || c === '[' || c === '{') d++;
    if (c === ')' || c === ']' || c === '}') d--;
  }
  return d;
}

function parse(src) {
  var stmts = [], errors = [], arch = [], prog = [], seed = null;
  var rows = logicalLines(src);
  for (var r = 0; r < rows.length; r++) {
    var row = rows[r];
    if (!row.text.trim() || /^\s*(#|\/\/)/.test(row.text)) continue;
    try {
      var st = _parseStatement(row.text, row.line);
      stmts.push(st);
      if (st.lane === 'prog') prog.push(st);
      else if (st.lane === 'progseed') seed = st;
      else arch.push(st);
    } catch (err) {
      errors.push({ line: err.line || row.line, col: err.col || 1,
                    message: err.message, text: row.text });
    }
  }
  // ONE text pane, ONE parse, TWO whitelists.  `stmts` keeps every statement in source
  // order so `renderProgram(parse(x).stmts) === x` still holds byte for byte on a mixed
  // document; `arch` and `prog` are the two views the appliers take.
  return { stmts: stmts, errors: errors, arch: arch, prog: prog, progSeed: seed };
}

// THE PARAMETERS OF A CALL-FORM STATEMENT, written as Python's signatures have them: `x`
// required, `x=` optional, `*pos` any number by position, `*` keyword-only from here on, `**`
// any other keyword.  A record holds its leading arguments by position and the rest by
// keyword, and the interpreter reads it so; text may name any of them.  The parser therefore
// binds a call the way Python does.  Without it `m.set_curve("split", points=[...])` set an
// EMPTY curve, and `m.move_site("S0", x=1.0, y=2.0)` left the site with no position, both
// without a word.  tests/test_engine_parity.py compares the table with `inspect.signature`.
var CALL_PARAMS = {
  blank: 'generator * name= zones= **', DeviceBuilder: 'generator= **',
  chain: 'n * name= template= **', dual_loop: 'width couplings= * name= template= **',
  grid: 'a b * name= template= **', ladder: 'width rungs= highways= * name= template= **',
  racetrack: 'straight * name= template= **', ring: 'width height= verticals= * name= template= **',
  'd.site': 'id *pos zone= labels= capacity=', 'd.junction': 'id *pos labels=',
  'd.segment': 'id a b * loop= labels= length= capacity=', 'd.loop': 'id nodes * closed= kind= note=',
  describe: 'description= **', set_zone: 'zone **', set_site_capacity: 'sites capacity',
  set_segment_length: 'segments length', move_site: 'site *pos',
  set_curve: 'primitive points table= source=', set_degree_curve: 'primitive degree points table= source=',
  set_primitive: 'primitive **', declare_class: 'class_id **', set_control: '**', set_wiring: '**',
  set_heating: '**', set_species: '**', set_budget: '**'
};
var PROGRAM_PARAMS = {
  init: 'placement quanta= **', fill: 'loop= prefix= **', rotate: 'delta loop= cls= **',
  simd: 'cls moves mode= **', move: 'ion src dst via= cls= **', shuttle: 'ion path cls= **',
  gate: 'name pairs sites= **', cool: 'ions= * background= **', measure: 'ions **', reset: 'ions **',
  barrier: '**', decode: 'ions= **', claim: '**', swap: 'pairs at **',
  swap_or_stay: 'diagonal= toward= * checkerboard= cls= **', reorder_or_not: 'reverse= * cls= **'
};
function _params(spec) {
  var out = { names: [], required: 0, only: [], star: false, any: false }, only = false;
  spec.split(' ').forEach(function (w) {
    var optional = w.slice(-1) === '=', name = optional ? w.slice(0, -1) : w;
    if (w === '**') out.any = true;
    else if (w[0] === '*') { only = true; out.star = w !== '*'; }
    else if (only) out.only.push(name);
    else { out.names.push(name); if (!optional) out.required++; }
  });
  return out;
}
// `keep`: how many arguments the record holds by position; one beyond them goes by its name
function _bindCall(spec, what, call, keep) {
  var p = _params(spec), args = call.args.slice(), kw = {}, k, i;
  function refuse(why) { throw new EditError(what + '() ' + why, 'TypeError', what); }
  if (args.length > p.names.length && !p.star) refuse('got too many positional arguments');
  if (!p.star) args.splice(keep).forEach(function (v, j) { kw[p.names[keep + j]] = v; });
  for (k in call.kwargs) if (own(call.kwargs, k)) {
    if (own(kw, k)) refuse('got multiple values for argument ' + pyRepr(k));
    kw[k] = call.kwargs[k];
  }
  for (i = 0; i < p.names.length; i++) {
    var n = p.names[i];
    if (i < args.length) { if (own(kw, n)) refuse('got multiple values for argument ' + pyRepr(n)); }
    else if (own(kw, n)) { if (i === args.length && i < keep) { args.push(kw[n]); delete kw[n]; } }
    else if (i < p.required) refuse('is missing a required argument: ' + pyRepr(n));
  }
  for (k in kw) if (own(kw, k) && !p.any && p.names.indexOf(k) < 0 && p.only.indexOf(k) < 0) {
    refuse('got an unexpected keyword argument ' + pyRepr(k));
  }
  return { args: args, kwargs: kw };
}

function _parseStatement(text, line) {
  // QCCDCert's target-code syntax (`transport a0:S0->S1[shuttle];` ...), the form every
  // programme is printed in; the `p.verb(...)` call form below is still accepted
  var tw = /^\s*([A-Za-z_]+)(\s|;|$)/.exec(text);
  if (tw && own(TT_KEYWORDS, tw[1])) return parseTargetStatement(text, line);
  // a machine is written in QCCDCert's hardware declarations (`site S0[2] at (0.0, 0.0);`)
  if (tw && own(HW_KEYWORDS, tw[1])) return parseHardwareStatement(text, line);
  var toks = tokenize(text, line), p = { toks: toks, i: 0 };
  var method = null, seed = false;
  // TWO NEW PRODUCTIONS AND NO NEW VALUE FORM.  Every literal shape a programme statement
  // needs -- nested lists, string-keyed objects, negative ints -- already parses; the only
  // thing missing was the receiver.  Deliberately NO `with` and no indented suites:
  // `logicalLines` joins physical lines on BRACKET DEPTH ALONE, which is Python's own rule
  // and exactly what admits the multi-line `set_curve(name, [\n dict(...),\n])` the
  // emitter produces.  Adding indentation tracking would put a second, competing
  // line-joining rule in the same function, and `render(parse(x)) === x` is its first
  // casualty.  `p.simd(cls, moves)` is the flat form of `with p.cycle(...)`, and it exists
  // in `qccd/api.py` so the text means the same thing when it is pasted into a `.py`.
  if (_isName(p, 'p') && _peekOp(p, 1) === '=') {
    _take(p); _take(p);
    var powner = _expectName(p);
    _expectOp(p, '.');
    var pmeth = _expectName(p);
    if (powner !== 'm' || pmeth !== 'program') {
      throw _perr(toks[0].at, 'only `p = m.program(...)` opens a programme');
    }
    var pcall = _parseArgs(p, 'program');
    if (p.i < toks.length) throw _perr(toks[p.i].at, 'trailing input after the statement');
    return { method: 'program', args: pcall.args, kwargs: pcall.kwargs,
             lane: 'progseed', text: text, line: line };
  }
  if (_isName(p, 'p') && _peekOp(p, 1) === '.') {
    _take(p); _take(p);
    var pv = _expectName(p);
    if (!own(PCALLS, pv)) {
      throw _perr(toks[p.i - 1].at, pyRepr(pv) + ' is not a program method (have: ' +
                  programMethods().join(', ') + ')');
    }
    var pargs = _parseArgs(p, pv);
    if (p.i < toks.length) throw _perr(toks[p.i].at, 'trailing input after the statement');
    pargs = _bindCall(PROGRAM_PARAMS[pv], pv, pargs, Infinity);
    return { method: pv, args: pargs.args, kwargs: pargs.kwargs,
             lane: 'prog', text: text, line: line };
  }
  if (_isName(p, 'm') && _peekOp(p, 1) === '=') {
    _take(p); _take(p);
    var owner = _expectName(p);
    _expectOp(p, '.');
    method = _expectName(p);
    seed = true;
    if (owner !== 'Machine') throw _perr(toks[0].at, 'only Machine.* seeds a program, not ' + owner);
  } else if (_isName(p, 'd') && _peekOp(p, 1) === '=') {
    _take(p); _take(p);
    method = _expectName(p);
    if (method !== 'DeviceBuilder') throw _perr(toks[0].at, 'only DeviceBuilder builds a machine');
  } else if (_isName(p, 'm') && _peekOp(p, 1) === '.') {
    _take(p); _take(p);
    method = _expectName(p);
  } else if (_isName(p, 'd') && _peekOp(p, 1) === '.') {
    _take(p); _take(p);
    method = 'd.' + _expectName(p);
  } else {
    throw _perr(toks.length ? toks[0].at : { line: line, col: 1 },
                'a line must be a hardware declaration (hardware, site, junction, rail, loop, ' +
                'zone, class, curve, control, ...) or a programme instruction');
  }
  // `m = Machine.ring(width=72, ..., template="ring144_24v")` is the TEXT `listing.py`
  // emits for a template seed, while the record it emits beside it says
  // `{"method":"from_template","args":["ring"]}`.  The grammar never knew the text form,
  // so `render(parse(x)) === x` was untestable on 3 of the 4 listing shapes and parsing a
  // template listing died at `'ring' is not an editable method`.  One rewrite, no new
  // production: a generator name in seed position IS a template seed.
  if (seed && !own(CALLS, method) && own(GENERATORS, method)) {
    var tcall = _parseArgs(p, 'from_template');
    if (p.i < toks.length) throw _perr(toks[p.i].at, 'trailing input after the statement');
    if (own(CALL_PARAMS, method)) tcall = _bindCall(CALL_PARAMS[method], method, tcall, 0);
    return { method: 'from_template', args: [method].concat(tcall.args),
             kwargs: tcall.kwargs, lane: 'arch', text: text, line: line };
  }
  if (!own(CALLS, method)) {
    throw _perr(toks[p.i - 1].at, pyRepr(method) + ' is not an editable method (have: ' +
                methods().join(', ') + ')');
  }
  var call = _parseArgs(p, method);
  if (p.i < toks.length) throw _perr(toks[p.i].at, 'trailing input after the statement');
  if (own(CALL_PARAMS, method)) {
    // the required arguments and a lone optional one (`describe`, `DeviceBuilder`) are read by
    // position, a curve's `table` and `source` by name
    call = _bindCall(CALL_PARAMS[method], method, call, Math.max(1, _params(CALL_PARAMS[method]).required));
  }
  return { method: method, args: call.args, kwargs: call.kwargs,
           lane: _kindOf(method) === 'build' ? 'build' : 'arch', text: text, line: line };
}

// exactly the five tokens `d` `.` `build` `(` `)`, and nothing that merely starts that way
function _isDBuild(p) {
  var t = p.toks;
  return !!(t[p.i] && t[p.i].t === 'name' && t[p.i].v === 'd' &&
            t[p.i + 1] && t[p.i + 1].t === 'op' && t[p.i + 1].v === '.' &&
            t[p.i + 2] && t[p.i + 2].t === 'name' && t[p.i + 2].v === 'build' &&
            t[p.i + 3] && t[p.i + 3].t === 'op' && t[p.i + 3].v === '(' &&
            t[p.i + 4] && t[p.i + 4].t === 'op' && t[p.i + 4].v === ')');
}

function _parseArgs(p, method) {
  _expectOp(p, '(');
  var args = [], kwargs = {};
  while (!_isOp(p, ')')) {
    if (_isOp(p, '**')) {
      _take(p);
      var obj = _parseValue(p);
      for (var k in obj) if (own(obj, k)) kwargs[k] = obj[k];
    } else if (p.toks[p.i] && p.toks[p.i].t === 'name' && _peekOp(p, 1) === '=') {
      var key = _take(p).v; _take(p);
      kwargs[key] = _parseValue(p);
    } else if (_isDBuild(p) && (method === 'blank_device' || method === 'from_device')) {
      // `m = Machine.blank_device(d.build(), name=...)` is the text every explicit-mode
      // listing seals with, while the record beside it carries `args: []` -- the builder
      // is threaded through the interpreter's own state, not through the argument list.
      // Without this the parser died at `'d' is not a value` and NO explicit listing
      // parsed at all.  It is five literal tokens, not an expression production, and it
      // is restricted to the two verbs that take a builder so `m.describe(d.build())`
      // stays the syntax error it is.
      p.i += 5;
    } else {
      if (_nonEmpty(kwargs)) {
        throw _perr(p.toks[p.i].at, 'positional argument after keyword argument');
      }
      args.push(_parseValue(p));
    }
    if (_isOp(p, ',')) { _take(p); continue; }
    break;
  }
  _expectOp(p, ')');
  return { args: args, kwargs: kwargs };
}

function _parseValue(p) {
  var t = p.toks[p.i];
  if (!t) throw _perr({ line: 0, col: 0 }, 'expected a value');
  if (t.t === 'str' || t.t === 'num') { _take(p); return t.v; }
  if (t.t === 'name') {
    if (t.v === 'True') { _take(p); return true; }
    if (t.v === 'False') { _take(p); return false; }
    if (t.v === 'None') { _take(p); return null; }
    if (t.v === 'dict') {
      _take(p); _expectOp(p, '(');
      var o = {};
      while (!_isOp(p, ')')) {
        var k = _expectName(p); _expectOp(p, '=');
        o[k] = _parseValue(p);
        if (_isOp(p, ',')) { _take(p); continue; }
        break;
      }
      _expectOp(p, ')');
      return o;
    }
    throw _perr(t.at, pyRepr(t.v) + ' is not a value; the grammar has no names in value ' +
                      'position except True, False, None and dict(...)');
  }
  if (_isOp(p, '[')) {
    _take(p);
    var arr = [];
    while (!_isOp(p, ']')) {
      arr.push(_parseValue(p));
      if (_isOp(p, ',')) { _take(p); continue; }
      break;
    }
    _expectOp(p, ']');
    return arr;
  }
  if (_isOp(p, '{')) {
    _take(p);
    var d = {};
    while (!_isOp(p, '}')) {
      var kt = p.toks[p.i];
      if (!kt || kt.t !== 'str') throw _perr(kt ? kt.at : t.at, 'object keys must be strings');
      _take(p); _expectOp(p, ':');
      d[kt.v] = _parseValue(p);
      if (_isOp(p, ',')) { _take(p); continue; }
      break;
    }
    _expectOp(p, '}');
    return d;
  }
  throw _perr(t.at, 'expected a value, got ' + JSON.stringify(String(t.v)));
}

function _take(p) { return p.toks[p.i++]; }
function _isName(p, v) { var t = p.toks[p.i]; return !!t && t.t === 'name' && t.v === v; }
function _isOp(p, v) { var t = p.toks[p.i]; return !!t && t.t === 'op' && t.v === v; }
function _peekOp(p, k) { var t = p.toks[p.i + k]; return t && t.t === 'op' ? t.v : null; }
function _expectName(p) {
  var t = p.toks[p.i];
  if (!t || t.t !== 'name') throw _perr(t ? t.at : { line: 0, col: 0 }, 'expected a name');
  p.i++; return t.v;
}
function _expectOp(p, v) {
  var t = p.toks[p.i];
  if (!t || t.t !== 'op' || t.v !== v) {
    throw _perr(t ? t.at : { line: 0, col: 0 }, "expected '" + v + "'");
  }
  p.i++;
}

// `_lit` / `_kwd` from listing.py, mirrored.  A key that is not an identifier forces the
// `**{...}` form, which is what the corpus's non-identifier zone names need.
// `_lit` in listing.py: json.dumps for strings (DOUBLE quotes), repr for everything else.
// Deliberately NOT the same function as `pyRepr`, which is Python's repr and single-quotes
// a string -- the two differ on exactly the surface the byte-comparison covers.
function lit(v) {
  if (typeof v === 'string') return _pyStr(v);
  if (Array.isArray(v)) return '[' + v.map(lit).join(', ') + ']';
  if (v !== null && typeof v === 'object' && !(v instanceof PyFloat)) {
    var ps = [];
    for (var k in v) if (own(v, k)) ps.push(lit(k) + ': ' + lit(v[k]));
    return '{' + ps.join(', ') + '}';
  }
  return pyRepr(v);
}
function kwd(d) {
  var keys = [], k;
  for (k in d) if (own(d, k)) keys.push(k);
  var nonIdent = false;
  for (var i = 0; i < keys.length; i++) if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(keys[i])) nonIdent = true;
  if (nonIdent) return '**' + lit(d);
  var parts = [];
  for (i = 0; i < keys.length; i++) parts.push(keys[i] + '=' + lit(d[keys[i]]));
  return parts.join(', ');
}

// Render one statement back to source.
function renderStmt(s) {
  var method = s.method, args = s.args || [], kw = s.kwargs || {};
  // The programme lane renders through the SAME `lit`/`kwd`, so the round-trip assertion
  // is one assertion over a mixed document rather than two over two.
  if (s.lane === 'prog') return renderProgramStmt(s);
  if (s.lane === 'progseed') {
    var pp = [];
    for (var pi = 0; pi < args.length; pi++) pp.push(lit(args[pi]));
    var ptail = kwd(kw);
    if (ptail) pp.push(ptail);
    return 'p = m.program(' + pp.join(', ') + ')';
  }
  // every machine record is written as a QCCDCert hardware declaration; the call form
  // below is kept only for a record of a shape the declarations do not write
  var hw = hwStatementText(s);
  if (hw !== null) return hw;
  // `from_template` renders as the GENERATOR's name, as `listing.py::_call_form` does:
  // `m = Machine.ring(width=72)`, for `Machine` has no method called `from_template`
  if (method === 'from_template') {
    var targs = [];
    for (var t = 1; t < args.length; t++) targs.push(lit(args[t]));
    var ttail = kwd(kw);
    if (ttail) targs.push(ttail);
    return 'm = Machine.' + String(args[0]) + '(' + targs.join(', ') + ')';
  }
  var parts = [];
  for (var a = 0; a < args.length; a++) parts.push(lit(args[a]));
  var tail = kwd(kw);
  if (tail) parts.push(tail);
  var sig = parts.join(', ');
  // the two device seals take the builder through the interpreter's state, so their
  // records carry `args: []` while their text carries `d.build()`
  if (method === 'blank_device' || method === 'from_device') {
    return 'm = Machine.' + method + '(d.build()' + (sig ? ', ' + sig : '') + ')';
  }
  if (_kindOf(method) === 'seed') return 'm = Machine.' + method + '(' + sig + ')';
  if (method === 'DeviceBuilder') return 'd = DeviceBuilder(' + sig + ')';
  if (method.indexOf('d.') === 0) return method + '(' + sig + ')';
  return 'm.' + method + '(' + sig + ')';
}

function renderProgram(stmts) {
  var rows = [];
  for (var i = 0; i < stmts.length; i++) rows.push(renderStmt(stmts[i]));
  return rows.join('\n') + '\n';
}

// =====================================================================================
// 8b. A MACHINE AS QCCDCert HARDWARE DECLARATIONS -- `qccd/arch/hardware_text.py`'s twin
// =====================================================================================
//
// QCCDCert writes a machine as declarations: `hardware Primer; site S[1]; path p0:S->J->G
// channel 0 waveform 0 duration 2;`.  A studio machine is written the same way, extended
// with what it also states: `site S0[2] at (0.0, 0.0) zone trap;`, `junction J0 at (..);`,
// `rail E0:S0--J0 length 0.5;`, `loop L0:S0,S1 closed true kind ring;`, `zone trap
// capacity 2 gate true;`, `class dock type shift orbit spurs;`, `curve split [ {...} ];`.
// Each declaration is one call record, the record `applyProgram` already runs, so nothing
// here is a new verb.  `tests/test_hardware_text.py` holds this and the Python module to
// the same text.  The old `m.verb(...)` form is still read (`_parseStatement`).
var HW_KEYWORD_OF = {
  blank: 'hardware', from_template: 'hardware', blank_device: 'hardware',
  from_device: 'hardware', DeviceBuilder: 'geometry', 'd.site': 'site',
  'd.junction': 'junction', 'd.segment': 'rail', 'd.loop': 'loop', move_site: 'move',
  describe: 'describe', set_zone: 'zone', set_site_capacity: 'capacity',
  set_segment_length: 'length', set_curve: 'curve', set_degree_curve: 'curve',
  set_primitive: 'primitive', declare_class: 'class', set_control: 'control',
  set_wiring: 'wiring', set_heating: 'heating', set_species: 'species', set_budget: 'budget'
};
var _HW_PLAIN = {
  describe: ['describe', 1], zone: ['set_zone', 1], capacity: ['set_site_capacity', 2],
  length: ['set_segment_length', 2], primitive: ['set_primitive', 1],
  'class': ['declare_class', 1], control: ['set_control', 0], wiring: ['set_wiring', 0],
  heating: ['set_heating', 0], species: ['set_species', 0], budget: ['set_budget', 0]
};
var _HW_PLAIN_OF = {};
(function () { for (var k in _HW_PLAIN) if (own(_HW_PLAIN, k)) _HW_PLAIN_OF[_HW_PLAIN[k][0]] = [k, _HW_PLAIN[k][1]]; })();
var HW_KEYWORDS = {};
(function () { for (var k in HW_KEYWORD_OF) if (own(HW_KEYWORD_OF, k)) HW_KEYWORDS[HW_KEYWORD_OF[k]] = true; })();
var _HW_IDENT = /^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$/;
var _HW_RESERVED = { 'true': true, 'false': true, 'none': true };

function _hwName(s) {
  s = String(s);
  return _HW_IDENT.test(s) && !own(_HW_RESERVED, s) ? s : _pyStr(s);
}
function _isInt(v) { return typeof v === 'number' && Number.isInteger(v); }
function hwValue(v) {
  if (v instanceof PyFloat) return _pyFloatRepr(v.v);
  if (v === null || v === undefined) return 'none';
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  if (typeof v === 'string') return _hwName(v);
  if (typeof v === 'number') return pyRepr(v);
  if (Array.isArray(v)) return '[' + v.map(hwValue).join(', ') + ']';
  if (typeof v === 'object') {
    var ps = [];
    for (var k in v) if (own(v, k)) ps.push(_hwName(k) + ': ' + hwValue(v[k]));
    return '{' + ps.join(', ') + '}';
  }
  return String(v);
}
function _hwFields(kw, skip) {
  var out = '';
  for (var k in kw) if (own(kw, k) && !(skip && skip.indexOf(k) >= 0)) out += ' ' + _hwName(k) + ' ' + hwValue(kw[k]);
  return out;
}
function _hwPos(p) { return '(' + p.map(hwValue).join(', ') + ')'; }
function _hwPoints(pts) {
  if (!pts.length) return '[]';
  return '[\n' + pts.map(function (p) { return '    ' + hwValue(p); }).join(',\n') + '\n]';
}

// One call record as a declaration, or null for a shape the declaration form does not
// write (that record is then shown in the call form).  `statement_text`, term for term.
function hwStatementText(s) {
  var method = String(s.method || ''), args = s.args || [], kw = s.kwargs || {};
  var head;
  if (method === 'blank' || method === 'from_template') {
    if (args.length !== 1 || (method === 'from_template') !== own(kw, 'template') ||
        String(args[0]) === 'geometry') return null;
    head = own(kw, 'name') ? 'hardware ' + _hwName(kw.name) + ' ' : 'hardware ';
    return head + 'from ' + _hwName(args[0]) + _hwFields(kw, ['name']) + ';';
  }
  if (method === 'blank_device' || method === 'from_device') {
    if (args.length || (method === 'from_device') !== own(kw, 'template')) return null;
    head = own(kw, 'name') ? 'hardware ' + _hwName(kw.name) + ' ' : 'hardware ';
    return head + 'from geometry' + _hwFields(kw, ['name']) + ';';
  }
  if (method === 'DeviceBuilder') {
    if (args.length > 1) return null;
    return 'geometry ' + _hwName(args.length ? args[0] : 'explicit') + _hwFields(kw) + ';';
  }
  if (method === 'd.site') {
    if (args.length < 2 || (own(kw, 'capacity') && !_isInt(kw.capacity))) return null;
    var cap = unbox(kw.capacity) ? '[' + kw.capacity + ']' : '';
    var rest = {};
    for (var k in kw) if (own(kw, k) && (k !== 'capacity' || !unbox(kw[k]))) rest[k] = kw[k];
    return 'site ' + _hwName(args[0]) + cap + ' at ' + _hwPos(args.slice(1)) + _hwFields(rest) + ';';
  }
  if (method === 'd.junction') {
    if (args.length < 2) return null;
    return 'junction ' + _hwName(args[0]) + ' at ' + _hwPos(args.slice(1)) + _hwFields(kw) + ';';
  }
  if (method === 'd.segment') {
    if (args.length !== 3) return null;
    return 'rail ' + _hwName(args[0]) + ':' + _hwName(args[1]) + '--' + _hwName(args[2]) + _hwFields(kw) + ';';
  }
  if (method === 'd.loop') {
    if (args.length !== 2 || !Array.isArray(args[1])) return null;
    return 'loop ' + _hwName(args[0]) + ':' + args[1].map(_hwName).join(',') + _hwFields(kw) + ';';
  }
  if (method === 'move_site') {
    if (args.length < 2 || _nonEmpty(kw)) return null;
    return 'move ' + _hwName(args[0]) + ' to ' + _hwPos(args.slice(1)) + ';';
  }
  if (method === 'set_curve') {
    if (args.length !== 2 || !Array.isArray(args[1])) return null;
    return 'curve ' + _hwName(args[0]) + ' ' + _hwPoints(args[1]) + _hwFields(kw) + ';';
  }
  if (method === 'set_degree_curve') {
    if (args.length !== 3 || !_isInt(args[1]) || !Array.isArray(args[2])) return null;
    return 'curve ' + _hwName(args[0]) + ' degree ' + args[1] + ' ' + _hwPoints(args[2]) + _hwFields(kw) + ';';
  }
  if (own(_HW_PLAIN_OF, method)) {
    var word = _HW_PLAIN_OF[method][0], n = _HW_PLAIN_OF[method][1];
    if (args.length !== n) return null;
    return word + args.map(function (a) { return ' ' + hwValue(a); }).join('') + _hwFields(kw) + ';';
  }
  return null;
}

var _HW_TOKEN = /\s+|\/\/[^\n]*|"(?:[^"\\]|\\.)*"|-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*|--|->|[()\[\]{},:;@]/y;

function _hwTokens(text, line) {
  var out = [], i = 0, ln = line, col = 1;
  while (i < text.length) {
    _HW_TOKEN.lastIndex = i;
    var m = _HW_TOKEN.exec(text);
    var at = { line: ln, col: col };
    if (!m) throw _perr(at, 'unexpected character ' + JSON.stringify(text[i]));
    var w = m[0], c = w[0];
    if (/^\s/.test(w) || w.slice(0, 2) === '//') {
      // whitespace and comments
    } else if (c === '"') {
      var v;
      try { v = JSON.parse(w); } catch (e) { throw _perr(at, 'bad string ' + w); }
      out.push({ t: 'str', v: v, at: at });
    } else if (/^-?[0-9.]/.test(w) && w !== '--' && w !== '->') {
      out.push({ t: 'num', v: /[.eE]/.test(w) ? new PyFloat(Number(w)) : Number(w), at: at });
    } else if (/^[A-Za-z_]/.test(w)) {
      out.push({ t: 'name', v: w, at: at });
    } else {
      out.push({ t: 'op', v: w, at: at });
    }
    for (var j = 0; j < w.length; j++) { if (w[j] === '\n') { ln++; col = 1; } else col++; }
    i += w.length;
  }
  return out;
}

function _HwP(text, line) { this.t = _hwTokens(text, line); this.i = 0; this.line = line; }
_HwP.prototype.peek = function (k) { return this.t[this.i + (k || 0)] || null; };
_HwP.prototype.at = function () {
  var t = this.peek();
  return t ? t.at : (this.t.length ? this.t[this.t.length - 1].at : { line: this.line, col: 1 });
};
_HwP.prototype.isOp = function (v) { var t = this.peek(); return !!t && t.t === 'op' && t.v === v; };
_HwP.prototype.isWord = function (v) { var t = this.peek(); return !!t && t.t === 'name' && t.v === v; };
_HwP.prototype.op = function (v) {
  if (!this.isOp(v)) throw _perr(this.at(), "expected '" + v + "'");
  this.i++;
};
_HwP.prototype.word = function (v) {
  if (!this.isWord(v)) throw _perr(this.at(), "expected '" + v + "'");
  this.i++;
};
_HwP.prototype.name = function () {
  var t = this.peek();
  if (t && (t.t === 'str' || (t.t === 'name' && !own(_HW_RESERVED, t.v)))) { this.i++; return t.v; }
  throw _perr(this.at(), 'expected a name');
};
_HwP.prototype.value = function () {
  var t = this.peek();
  if (t && (t.t === 'num' || t.t === 'str')) { this.i++; return t.v; }
  if (t && t.t === 'name') {
    this.i++;
    return t.v === 'true' ? true : t.v === 'false' ? false : t.v === 'none' ? null : t.v;
  }
  if (this.isOp('[')) {
    this.i++;
    var arr = [];
    while (!this.isOp(']')) {
      arr.push(this.value());
      if (!this.isOp(',')) break;
      this.i++;
    }
    this.op(']');
    return arr;
  }
  if (this.isOp('{')) {
    this.i++;
    var rec = {};
    while (!this.isOp('}')) {
      var k = this.name();
      this.op(':');
      rec[k] = this.value();
      if (!this.isOp(',')) break;
      this.i++;
    }
    this.op('}');
    return rec;
  }
  throw _perr(this.at(), 'expected a value');
};
_HwP.prototype.pos = function () {
  this.op('(');
  var out = [this.value()];
  while (this.isOp(',')) { this.i++; out.push(this.value()); }
  this.op(')');
  return out;
};
_HwP.prototype.fields = function () {
  var kw = {};
  while (!this.isOp(';') && this.peek()) {
    var k = this.name();
    if (own(kw, k)) throw _perr(this.at(), 'field ' + pyRepr(k) + ' given twice');
    kw[k] = this.value();
  }
  return kw;
};
_HwP.prototype.end = function () {
  this.op(';');
  if (this.peek()) throw _perr(this.at(), "one declaration per line: trailing input after ';'");
};

// One declaration -> its call record, with the lane `_parseStatement` gives the call form.
function parseHardwareStatement(text, line) {
  var p = new _HwP(text, line), first = p.peek();
  if (!first || first.t !== 'name' || !own(HW_KEYWORDS, first.v)) {
    throw _perr(p.at(), JSON.stringify(first ? String(first.v) : '') + ' is not a hardware declaration');
  }
  p.i++;
  var word = first.v, method, args = [], kw, k;
  if (word === 'hardware') {
    var name = p.isWord('from') ? null : p.name();
    p.word('from');
    var gen = p.name();
    var f = p.fields();
    kw = {};
    if (gen === 'geometry') {
      method = own(f, 'template') ? 'from_device' : 'blank_device';
      if (name !== null) kw.name = name;
      for (k in f) if (own(f, k)) kw[k] = f[k];
    } else {
      method = own(f, 'template') ? 'from_template' : 'blank';
      args = [gen];
      // the record keeps `name` after the generator parameters, then `zones` / `template`
      var last = method === 'blank' ? 'zones' : 'template';
      for (k in f) if (own(f, k) && (name === null || k !== last)) kw[k] = f[k];
      if (name !== null) {
        kw.name = name;
        if (own(f, last)) kw[last] = f[last];
      }
    }
  } else if (word === 'geometry') {
    method = 'DeviceBuilder'; args = [p.name()]; kw = p.fields();
  } else if (word === 'site' || word === 'junction') {
    method = 'd.' + word;
    var sid = p.name(), cap = null;
    if (word === 'site' && p.isOp('[')) {
      p.i++;
      var c = p.value();
      if (!_isInt(c)) throw _perr(p.at(), "a site's capacity is a whole number");
      cap = c;
      p.op(']');
    }
    p.word('at');
    args = [sid].concat(p.pos());
    kw = p.fields();
    if (cap !== null) kw.capacity = cap;
  } else if (word === 'rail') {
    method = 'd.segment';
    var rid = p.name();
    p.op(':');
    var a = p.name();
    p.op('--');
    args = [rid, a, p.name()];
    kw = p.fields();
  } else if (word === 'loop') {
    method = 'd.loop';
    var lid = p.name();
    p.op(':');
    var nodes = [p.name()];
    while (p.isOp(',')) { p.i++; nodes.push(p.name()); }
    args = [lid, nodes];
    kw = p.fields();
  } else if (word === 'move') {
    method = 'move_site';
    var mid = p.name();
    p.word('to');
    args = [mid].concat(p.pos());
    kw = {};
  } else if (word === 'curve') {
    var prim = p.name();
    if (p.isWord('degree')) {
      p.i++;
      var deg = p.value();
      if (!_isInt(deg)) throw _perr(p.at(), 'a degree is a whole number');
      method = 'set_degree_curve'; args = [prim, deg, p.value()];
    } else {
      method = 'set_curve'; args = [prim, p.value()];
    }
    kw = p.fields();
  } else {
    method = _HW_PLAIN[word][0];
    for (var n = 0; n < _HW_PLAIN[word][1]; n++) args.push(p.value());
    kw = p.fields();
  }
  p.end();
  return { method: method, args: args, kwargs: kw,
           lane: _kindOf(method) === 'build' ? 'build' : 'arch', text: text, line: line };
}

// =====================================================================================
// 9. LINTS -- the things everything accepts and nothing complains about
// =====================================================================================
//
// Measured, not guessed.  Each of these is legal to every setter, passes `check()`, and is
// almost always a mistake:
//
//  * `set_zone(z, capacity=0)` is ACCEPTED, saves clean, and is then silently SKIPPED by
//    `resolve_capacities` (`if cap and cap != node.capacity`), so the zone says 0 and its
//    sites keep their old number, with nothing complaining anywhere in the stack.
//  * `declare_class("x", orbit="NOSUCHLOOP")` is accepted, `architecture_violations`
//    returns [], and the class simply has no participants.
//  * a declared-but-unused zone type is harmless and worth saying out loud.
//
// And the ONE state-free rule check that does exist -- R11/R18: every node the graph made
// a junction must be priceable at its degree.  It is pure, cheap and fully client-side,
// and it is exactly the check a geometry edit needs.  Everything else in `rules.py` takes
// a CycleView built from a PROGRAM, so it cannot run on an architecture edit at all.
function architectureViolations(st) {
  if (!st.device) return [];
  var out = [], deg = degrees(st.device);
  var dc = (st.primitives.degree_curves || {}).junction_cross || {};
  // ONE PER JUNCTION NODE, not one per distinct degree.  `rules.py:architecture_violations`
  // walks `dev.junction_nodes` and emits a Violation for each; deduping by degree here
  // reported 2 where Python reported 77 on grid9x9 and deck_unit_cell.  The verdict agreed
  // -- both said "illegal" -- which is exactly why a verdict-only comparison called it
  // agreement, and why this bucket compares the whole enumeration.
  var ids = junctionNodes(st.device);
  for (var i = 0; i < ids.length; i++) {
    var nid = ids[i], d = deg.get(nid);
    if (!junctionCurveAt(dc, d)) {
      out.push({ rule: 'R11', node: nid, degree: d,
                 message: 'node ' + nid + ' has degree ' + d + ' but the architecture ' +
                          'prices no junction_cross at degree ' + d });
    }
  }
  return out;
}

// ------------------------------------------------------- R19 / R20 / R21: the drawing
//
// The SECOND family of state-free checks, and the only one that judges the picture rather
// than the wiring: `qccd/verify/rules.py::geometry_violations`, mirrored term for term.
// It needs no programme and no technology -- three node positions and a segment list are
// the whole input -- which is exactly why it belongs beside `architectureViolations`: it
// is the check a geometry EDIT wants, and the editor has nothing else to offer while the
// canvas is empty of ions.
//
// KEPT SEPARATE FROM `architectureViolations` ON PURPOSE.  That function has a Python
// oracle of its own (`architecture_violations`, R11's structural half) and the parity
// harness diffs the two enumerations directly; folding a second rule family into its
// return value would make that bucket compare R11-against-R11-plus-geometry and fail for
// a reason that is not a defect.  `_report` and `lint` call both.
//
// ORDER IS PART OF THE ANSWER, exactly as it is for R11: Python walks `sorted(dev.nodes)`
// for the degree and angle passes, `sorted(dev.segments)` for the planarity passes, and
// the incidence list in SEGMENT DECLARATION ORDER for the i<j rail pairs.  The parity
// bucket compares the sorted message multiset, so a different pair order inside one node
// would still agree -- but a different PAIRING would not, and `(segs[i], segs[j])` is
// printed in the message.
var RAIL_EPS = 1e-6;
var DEFAULT_MAX_JUNCTION_DEGREE = 6;
// `curves.FALLBACK_DEGREE`: a junction of five or six rails the device does not price
// crosses at the X-junction's price (no shipped table measures one)
var JUNCTION_FALLBACK = { 5: 4, 6: 4 };
function junctionCurveAt(dc, d) {
  if (!dc) return null;
  if (own(dc, d)) return dc[d];
  return own(JUNCTION_FALLBACK, d) && own(dc, JUNCTION_FALLBACK[d]) ? dc[JUNCTION_FALLBACK[d]] : null;
}
var DEFAULT_MIN_RAIL_ANGLE_DEG = 60.0;
//: `math.degrees(x)` is `x * radToDeg` with the constant folded once, not `x * 180 / pi`.
var RAD_TO_DEG = 180.0 / Math.PI;

// `geometry_limits`: the document's own numbers, else the defaults (6 rails, 60 degrees).
function geometryLimits(st) {
  var b = (st && st.budget) || {};
  return {
    maxDeg: own(b, 'max_junction_degree')
      ? Math.trunc(Number(unbox(b.max_junction_degree))) : DEFAULT_MAX_JUNCTION_DEGREE,
    minAng: own(b, 'min_rail_angle_deg')
      ? Number(unbox(b.min_rail_angle_deg)) : DEFAULT_MIN_RAIL_ANGLE_DEG
  };
}

// `_xy(pos)`: a 1-D device declares one coordinate and the second is 0.0.
function _xyOf(pos) {
  return [Number(unbox(pos[0])), pos.length > 1 ? Number(unbox(pos[1])) : 0.0];
}

// `Device.dim` / `Device.layers` / `Device.layer_of`.  A machine built in layers has three
// coordinates a node; a layer is a distinct z, lowest first, and distinct means EXACTLY
// distinct (a declared number naming a layer, compared as Python compares it: no rounding).
// `null` on a planar machine, which is every machine written before layers.
//   { z: [z0, z1, ...], of: {node id: layer index}, n: how many layers }
function layersOf(dev) {
  var nid, p, any = false, seen = {}, zs = [];
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    p = dev.nodes[nid].pos;
    if (p.length > 2) {
      any = true;
      var z = Number(unbox(p[2])) + 0.0, key = String(z);
      if (!own(seen, key)) { seen[key] = true; zs.push(z); }
    }
  }
  if (!any) return null;
  zs.sort(_cmpNum);
  var rank = {}, of = {}, i;
  for (i = 0; i < zs.length; i++) rank[String(zs[i])] = i;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    p = dev.nodes[nid].pos;
    of[nid] = p.length > 2 ? rank[String(Number(unbox(p[2])) + 0.0)] : 0;
  }
  return { z: zs, of: of, n: zs.length };
}
// `Device.layer_name`: A, B, C, ... from the lowest.
function layerName(k) { return (k >= 0 && k < 26) ? String.fromCharCode(65 + k) : 'L' + k; }

// `Device.incidence`: node id -> incident segment ids IN DECLARATION ORDER.  A self-loop
// lands twice, by construction, which is also how `Device.degree` counts it.
function _incidence(dev) {
  var inc = {}, nid, sid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) inc[nid] = [];
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var s = dev.segments[sid];
    if (own(inc, s.a)) inc[s.a].push(sid);
    if (own(inc, s.b)) inc[s.b].push(sid);
  }
  return inc;
}

function _otherEnd(seg, nid) { return seg.a === nid ? seg.b : seg.a; }

// `rail_angle_deg`.  `lay` is `layersOf(dev)`: on a machine built in layers a riser is
// vertical (R21), so its angles are stated, not computed from z -- see `rules.py`.
function _railAngleDeg(dev, nid, segA, segB, lay) {
  if (lay) {
    var oa = _otherEnd(dev.segments[segA], nid), ob = _otherEnd(dev.segments[segB], nid);
    var ra = lay.of[oa] !== lay.of[nid], rb = lay.of[ob] !== lay.of[nid];
    if (ra || rb) {
      if (!(ra && rb)) return 90.0;
      return ((lay.of[oa] > lay.of[nid]) !== (lay.of[ob] > lay.of[nid])) ? 180.0 : 0.0;
    }
  }
  var o = _xyOf(dev.nodes[nid].pos);
  var a = _xyOf(dev.nodes[_otherEnd(dev.segments[segA], nid)].pos);
  var b = _xyOf(dev.nodes[_otherEnd(dev.segments[segB], nid)].pos);
  var ax = a[0] - o[0], ay = a[1] - o[1], bx = b[0] - o[0], by = b[1] - o[1];
  var la = Math.hypot(ax, ay), lb = Math.hypot(bx, by);
  if (la === 0.0 || lb === 0.0) return 0.0;
  var c = (ax * bx + ay * by) / (la * lb);
  c = c > 1.0 ? 1.0 : c < -1.0 ? -1.0 : c;
  return Math.acos(c) * RAD_TO_DEG;
}

// `_point_on_segment`: strictly inside, never at an end.
function _pointOnSegment(p, a, b) {
  var abx = b[0] - a[0], aby = b[1] - a[1];
  var apx = p[0] - a[0], apy = p[1] - a[1];
  var l2 = abx * abx + aby * aby;
  if (l2 === 0.0) return false;
  var cross = abx * apy - aby * apx;
  if (Math.abs(cross) > RAIL_EPS * Math.sqrt(l2)) return false;
  var t = (apx * abx + apy * aby) / l2;
  return RAIL_EPS < t && t < 1.0 - RAIL_EPS;
}

// `_segments_cross`: an interior crossing of BOTH, so touching at an end and running
// collinear are not crossings here -- the shared-node case is excluded by the caller and
// collinear overlap is caught as a node on a rail.
function _orient3(p, q, r) {
  return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
}
function _segmentsCross(a, b, c, d) {
  var o1 = _orient3(a, b, c), o2 = _orient3(a, b, d);
  var o3 = _orient3(c, d, a), o4 = _orient3(c, d, b);
  return ((o1 > RAIL_EPS && o2 < -RAIL_EPS) || (o1 < -RAIL_EPS && o2 > RAIL_EPS)) &&
         ((o3 > RAIL_EPS && o4 < -RAIL_EPS) || (o3 < -RAIL_EPS && o4 > RAIL_EPS));
}

// `geometry_violations(arch)`.  `{rule, node|segment, message}`, with the message a
// byte-for-byte copy of Python's f-string -- the parity bucket compares the multiset of
// message STRINGS, so a paraphrase is a failure and not a style difference.
function geometryViolations(st) {
  if (!st || !st.device) return [];
  var dev = st.device, out = [], lim = geometryLimits(st);
  var maxDeg = lim.maxDeg, minAng = lim.minAng, inc = _incidence(dev);
  // R21 on a machine built in layers reads "rails lie in layers": see `rules.py`.
  var lay = layersOf(dev);
  var nids = [], sids = [], pos = {}, nid, sid, i, j, k;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) { nids.push(nid); pos[nid] = _xyOf(dev.nodes[nid].pos); }
  for (sid in dev.segments) if (own(dev.segments, sid)) sids.push(sid);
  nids.sort(_cmpStr);
  sids.sort(_cmpStr);

  for (k = 0; k < nids.length; k++) {
    nid = nids[k];
    var segs = inc[nid], d = segs.length;
    if (d > maxDeg) {
      out.push({ rule: 'R19', node: nid,
                 message: 'node ' + nid + ' has degree ' + d + ', but a junction on this ' +
                          'machine may join at most ' + maxDeg +
                          ' rails (budget.max_junction_degree)' });
    }
    for (i = 0; i < segs.length; i++) {
      for (j = i + 1; j < segs.length; j++) {
        var ang = _railAngleDeg(dev, nid, segs[i], segs[j], lay);
        // R20_TOL_DEG in rules.py: a corner drawn at the limit is stored a hair under it
        if (ang < minAng - 1e-3) {
          out.push({ rule: 'R20', node: nid,
                     message: 'rails ' + segs[i] + ' and ' + segs[j] + ' meet at ' + nid +
                              ' at ' + ang.toFixed(1) + ' degrees, less than the ' +
                              _pyG(minAng) + ' degrees the machine requires ' +
                              '(budget.min_rail_angle_deg)' });
        }
      }
    }
  }

  // BOUNDING BOXES FIRST, and only against what shares a cell of a uniform grid about one
  // rail long (`rules._Cells`).  The grid hands over a superset of the pairs whose boxes
  // meet, in the order the full scan visited them, so the box reject below decides exactly
  // what it always did: 22,000 rails are 250 million pairs and a few dozen that could meet.
  var boxes = {};
  for (i = 0; i < sids.length; i++) {
    var sg = dev.segments[sids[i]], pa = pos[sg.a], pb = pos[sg.b];
    boxes[sids[i]] = [Math.min(pa[0], pb[0]) - RAIL_EPS, Math.min(pa[1], pb[1]) - RAIL_EPS,
                      Math.max(pa[0], pb[0]) + RAIL_EPS, Math.max(pa[1], pb[1]) + RAIL_EPS];
  }
  var riser = {};
  for (i = 0; i < sids.length; i++) {
    var sr = dev.segments[sids[i]];
    riser[sids[i]] = !!lay && lay.of[sr.a] !== lay.of[sr.b];
  }
  if (lay) {
    for (i = 0; i < sids.length; i++) {
      sid = sids[i];
      if (!riser[sid]) continue;
      var rs = dev.segments[sid], qa = pos[rs.a], qb = pos[rs.b];
      if (Math.abs(qa[0] - qb[0]) > RAIL_EPS || Math.abs(qa[1] - qb[1]) > RAIL_EPS) {
        out.push({ rule: 'R21', segment: sid,
                   message: 'rail ' + sid + ' (' + rs.a + '-' + rs.b + ') joins layers ' +
                            layerName(lay.of[rs.a]) + ' and ' + layerName(lay.of[rs.b]) +
                            ' but is not vertical; a rail lies in one layer or rises ' +
                            'straight up to the next' });
      } else if (Math.abs(lay.of[rs.a] - lay.of[rs.b]) !== 1) {
        out.push({ rule: 'R21', segment: sid,
                   message: 'rail ' + sid + ' (' + rs.a + '-' + rs.b + ') joins layers ' +
                            layerName(lay.of[rs.a]) + ' and ' + layerName(lay.of[rs.b]) +
                            ', which are not adjacent; a riser joins a layer to the next one' });
      }
    }
  }
  var size = 1.0, c, r, key, cell;
  if (sids.length) {
    var lox = Infinity, loy = Infinity, hix = -Infinity, hiy = -Infinity, sum = 0.0;
    for (i = 0; i < sids.length; i++) {
      var bq = boxes[sids[i]];
      if (bq[0] < lox) lox = bq[0];
      if (bq[1] < loy) loy = bq[1];
      if (bq[2] > hix) hix = bq[2];
      if (bq[3] > hiy) hiy = bq[3];
      sum += Math.max(bq[2] - bq[0], bq[3] - bq[1]);
    }
    size = Math.max(sum / sids.length, Math.max(hix - lox, hiy - loy) / 1024, 1e-3);
  }
  var nodesIn = new Map(), railsIn = new Map();
  for (k = 0; k < nids.length; k++) {
    key = Math.floor(pos[nids[k]][0] / size) + ',' + Math.floor(pos[nids[k]][1] / size);
    cell = nodesIn.get(key);
    if (cell) cell.push(k); else nodesIn.set(key, [k]);
  }
  // the cells a box touches: [c0, r0, c1, r1]
  var span = {};
  for (i = 0; i < sids.length; i++) {
    var bs = boxes[sids[i]];
    var sp = span[sids[i]] = [Math.floor(bs[0] / size), Math.floor(bs[1] / size),
                              Math.floor(bs[2] / size), Math.floor(bs[3] / size)];
    for (c = sp[0]; c <= sp[2]; c++) for (r = sp[1]; r <= sp[3]; r++) {
      key = c + ',' + r;
      cell = railsIn.get(key);
      if (cell) cell.push(i); else railsIn.set(key, [i]);
    }
  }
  var near, q, seen;
  for (i = 0; i < sids.length; i++) {
    sid = sids[i];
    if (riser[sid]) continue;
    var s1 = dev.segments[sid], bx = boxes[sid], sq = span[sid];
    near = [];
    for (c = sq[0]; c <= sq[2]; c++) for (r = sq[1]; r <= sq[3]; r++) {
      cell = nodesIn.get(c + ',' + r);
      if (cell) for (q = 0; q < cell.length; q++) near.push(cell[q]);
    }
    near.sort(_cmpNum);
    for (q = 0; q < near.length; q++) {
      nid = nids[near[q]];
      if (nid === s1.a || nid === s1.b) continue;
      if (lay && lay.of[nid] !== lay.of[s1.a]) continue;
      var p = pos[nid];
      if (p[0] < bx[0] || p[0] > bx[2] || p[1] < bx[1] || p[1] > bx[3]) continue;
      if (_pointOnSegment(p, pos[s1.a], pos[s1.b])) {
        out.push({ rule: 'R21', segment: sid,
                   message: 'rail ' + sid + ' (' + s1.a + '-' + s1.b +
                            ') passes through node ' + nid + ', which it does not end at; ' +
                            'a rail may only meet a node it is joined to' });
      }
    }
  }
  for (i = 0; i < sids.length; i++) {
    var ida = sids[i], sa = dev.segments[ida], ba = boxes[ida];
    if (riser[ida]) continue;
    var sw = span[ida];
    near = []; seen = {};
    for (c = sw[0]; c <= sw[2]; c++) for (r = sw[1]; r <= sw[3]; r++) {
      cell = railsIn.get(c + ',' + r);
      if (cell) for (q = 0; q < cell.length; q++) {
        j = cell[q];
        if (j > i && seen[j] !== true) { seen[j] = true; near.push(j); }
      }
    }
    near.sort(_cmpNum);
    for (q = 0; q < near.length; q++) {
      j = near[q];
      var idb = sids[j], sb = dev.segments[idb];
      if (riser[idb]) continue;
      if (sa.a === sb.a || sa.a === sb.b || sa.b === sb.a || sa.b === sb.b) continue;
      if (lay && lay.of[sa.a] !== lay.of[sb.a]) continue;
      var bb = boxes[idb];
      if (bb[0] > ba[2] || bb[2] < ba[0] || bb[1] > ba[3] || bb[3] < ba[1]) continue;
      if (_segmentsCross(pos[sa.a], pos[sa.b], pos[sb.a], pos[sb.b])) {
        out.push({ rule: 'R21', segment: ida,
                   message: 'rails ' + ida + ' (' + sa.a + '-' + sa.b + ') and ' + idb +
                            ' (' + sb.a + '-' + sb.b + ') cross without a junction; ' +
                            'rails may only cross at a node they share' });
      }
    }
  }
  return out;
}

// `str(x)` for the values an orbit can hold.  Python does `str(spec.get("orbit", "any"))`
// unconditionally, so `orbit: null` becomes the string `"None"` -- which matches nothing,
// and must keep matching nothing -- while a MISSING key becomes `"any"`.
function _pyStrOf(v) {
  if (v === null || v === undefined) return 'None';
  if (v === true) return 'True';
  if (v === false) return 'False';
  return String(unbox(v));
}

// `class_participants` (listing.py), mirrored.
//
// This used to be a re-derivation that flattened Python's control flow, and the flattening
// changed the ANSWER, not just its order.  Python makes FOUR ordered probes -- exact
// label over segments, exact over nodes, singular over segments, singular over nodes --
// and sorts every result.  The old mirror made two (segments taking both spellings at
// once, then nodes taking only the exact one, unsorted), so:
//   * `orbit: "docks"` on ring144_24v gave 0 participants where Python gives 24, because
//     the segment pass consumed the singular spelling and could never fall through to the
//     node probe.  A cardinality difference, not an ordering one: `lint()` reads
//     `.length` and so raised `class_no_participants` where Python's `_orbit_warnings`
//     does not;
//   * a class declared with NO orbit key gave 0 where Python gives every site (168 on
//     ring144_24v) -- one click away in the editor's declare_class form;
//   * `"any"` and the node-label branch returned `for..in` insertion order, which differs
//     from Python's `sorted()` on 8 of the 9 shipped architectures.
// So mirror the control flow, not the outcome.
function classParticipants(st, clsId) {
  if (!st.device) return [];
  var cls = null, extra = ((st.control.classes || {}).extra) || [], i;
  for (i = 0; i < extra.length; i++) if (extra[i].id === clsId) cls = extra[i];
  if (!cls) return [];
  var orbit = own(cls, 'orbit') ? _pyStrOf(cls.orbit) : 'any';
  // a loop's SLOTS (`class_participants`): a junction corner is passed, never a participant
  if (own(st.device.loops, orbit)) return slotsOf(st.device.loops[orbit].nodes, bendsOf(st.device));
  var nid, sid, out = [];
  if (orbit === 'any') {
    for (nid in st.device.nodes) {
      if (own(st.device.nodes, nid) && st.device.nodes[nid].kind === 'site') out.push(nid);
    }
    return out.sort(_cmpStr);
  }
  // Python's 2-tuple `(orbit, orbit[:-1] if orbit.endswith("s") else orbit)`, duplicate
  // and all -- a second identical probe is a no-op, so the duplicate is harmless and
  // reproducing it is cheaper than reasoning about when it matters.
  var labels = [orbit, /s$/.test(orbit) ? orbit.slice(0, -1) : orbit];
  for (var li = 0; li < labels.length; li++) {
    var label = labels[li], ends = [];
    for (sid in st.device.segments) if (own(st.device.segments, sid)) {
      if ((st.device.segments[sid].labels || []).indexOf(label) >= 0) {
        ends.push(st.device.segments[sid].a); ends.push(st.device.segments[sid].b);
      }
    }
    if (ends.length) return Array.from(new Set(ends)).sort(_cmpStr);
    var ns = [];
    for (nid in st.device.nodes) if (own(st.device.nodes, nid)) {
      if ((st.device.nodes[nid].labels || []).indexOf(label) >= 0) ns.push(nid);
    }
    if (ns.length) return ns.sort(_cmpStr);
  }
  return [];
}

function lint(st) {
  var out = [], z, nid;
  if (!st.device) return out;
  for (z in st.zone_types) if (own(st.zone_types, z)) {
    var cap = Number(unbox(st.zone_types[z].capacity));
    if (cap === 0) {
      out.push({ code: 'zone_capacity_zero', target: 'zone:' + z,
                 message: 'zone ' + pyRepr(z) + ' declares capacity 0, which ' +
                          'resolve_capacities skips: its sites keep their old capacity ' +
                          'and nothing in R1-R18 notices the disagreement' });
    } else if (cap < 0) {
      out.push({ code: 'zone_capacity_negative', target: 'zone:' + z,
                 message: 'zone ' + pyRepr(z) + ' declares capacity ' + cap +
                          '; the schema requires >= 1 and this will be refused on save' });
    }
  }
  var used = {};
  for (nid in st.device.nodes) if (own(st.device.nodes, nid)) {
    var zt = st.device.nodes[nid].zone;
    if (zt) used[zt] = 1;
  }
  for (z in st.zone_types) if (own(st.zone_types, z) && !own(used, z)) {
    out.push({ code: 'zone_unused', target: 'zone:' + z,
               message: 'zone type ' + pyRepr(z) + ' is declared but no site uses it' });
  }
  var extra = ((st.control.classes || {}).extra) || [];
  for (var i = 0; i < extra.length; i++) {
    if (!classParticipants(st, extra[i].id).length) {
      out.push({ code: 'class_no_participants', target: 'class:' + extra[i].id,
                 message: 'movement class ' + pyRepr(extra[i].id) + ' has no participants: ' +
                          'its orbit ' + pyRepr(extra[i].orbit === undefined ? null : extra[i].orbit) +
                          ' matches no loop, label or site' });
    }
  }
  var v = architectureViolations(st);
  for (i = 0; i < v.length; i++) {
    out.push({ code: 'R11', target: 'site:' + v[i].node, message: '[R11] ' + v[i].message });
  }
  // R19/R20/R21 ride here too: they are state-free in the same sense R11 is, and a
  // geometry edit is the ONLY thing that can create or clear one of them.
  var g = geometryViolations(st);
  for (i = 0; i < g.length; i++) {
    out.push({ code: g[i].rule,
               target: g[i].node ? 'site:' + g[i].node : 'seg:' + g[i].segment,
               message: '[' + g[i].rule + '] ' + g[i].message });
  }
  return out;
}

// =====================================================================================
// 10. EXPORTS
// =====================================================================================
//
// `allCorners` / `cornerEndpoints` are NOT reimplemented here.  `qccd/viz/js/edit.js`
// already mirrors them and already has a differential test against Python; a second copy
// in this file would be a THIRD implementation of the same truth, which is the exact
// mistake this engine exists to avoid.  edit.js is inlined before engine.js in the page
// and loaded before it in the harness.
function _edit() {
  var E = (typeof globalThis !== 'undefined') ? globalThis.QCCDEdit : null;
  if (!E) {
    throw new EngineError(
      'qccd/viz/js/edit.js must be loaded before qccd/viz/engine.js: the engine ' +
      'delegates degree / corner / corner_endpoints to it rather than keeping a second ' +
      'copy of code that already has a parity test');
  }
  return E;
}
function allCorners(dev) { return _edit().allCorners(dev); }
function cornerEndpoints(dev) {
  var raw = _edit().cornerEndpoints(dev), m = new Map();
  for (var k in raw) if (own(raw, k)) m.set(k, raw[k]);
  return m;
}

// =====================================================================================
// 11. THE PROGRAM LANE -- authoring, lowering, and the two projections of a record list
// =====================================================================================
//
// A program is a list of `{method, args, kwargs}` records, EXACTLY like the architecture.
// That is not an analogy, it is the same mechanism: one applier, one whitelist, one text
// surface, and `render(parse(x)) === x` byte for byte on both.
//
//     ARCH:  [{method:"move_site", args:["S5",3.5,0.0], kwargs:{}}, ...]
//     PROG:  [{method:"init",      args:[{d0:"S3"}],     kwargs:{}}, ...]
//
// FRAMES AND TSIR ARE TWO PROJECTIONS OF THE RECORDS, never of each other.  A frame
// carries a NODE PATH; a TSIR participant carries `via` SEGMENT IDS; and the map from a
// path back to segments is ambiguous on a multigraph.  Converting frames to TSIR would be
// a lossy inverse dressed as a conversion, so both projections read the records.
//
// `frames` is byte-for-byte the shape `qccd/viz/render.py` builds from a replayed TSIR --
// same keys, same order -- which is what makes this lane free: `priceFrames`,
// `validateProgram`, `checkFrames`, `pathsOf` and the stage need ZERO changes to consume
// an authored program.

//: The authoring vocabulary.  Mirrors `qccd.api.PROGRAM_METHODS`, which is itself derived
//: from `Program`'s public methods -- and `tests/test_engine_parity.py` asserts the two
//: sets are equal, so the parser cannot advertise a verb the lowerer lacks.  That drift is
//: invisible to every differential bucket, because Python would never emit the verb.
var PCALLS = {
  init: _pInit, fill: _pFill, rotate: _pRotate, simd: _pSimd, move: _pMove,
  shuttle: _pShuttle, gate: _pGate, cool: _pCool, measure: _pMeasure, reset: _pReset,
  barrier: _pBarrier, decode: _pDecode, claim: _pClaim,
  swap_or_stay: _pSwapOrStay, reorder_or_not: _pReorderOrNot, swap: _pSwap
};
function programMethods() { return Object.keys(PCALLS).sort(_cmpStr); }

// `Program.<verb>` raises ValueError/KeyError BEFORE any replay for these; the browser
// reproduces the message text because the page's standard is that its error strip says
// what `python -m qccd` would say.
function ProgError(msg, code) {
  var e = new EngineError(msg);
  e.name = 'ProgramError';
  e.code = code || 'ValueError';
  return e;
}

function _pctx(dev, loops, opts) {
  opts = opts || {};
  return {
    dev: dev, loops: loops || {}, name: opts.name || 'device',
    classes: opts.classes || {}, defaultLoop: opts.defaultLoop || null,
    pair: pairIndex(dev), frames: [], claims: {}, ids: [],
    idSeq: opts.idSeq === undefined ? 0 : Math.trunc(Number(opts.idSeq)), call: 0,
    // on a C2LR device, the device's lattice: a swap-or-stay statement is lowered to the
    // moves the device's matching gives it, which needs where every crystal is (`_c2lrWalker`)
    c2lr: opts.control === undefined || opts.control === null ? null
        : c2lrContext(dev, opts.control, opts.name, opts.classes), _walk: null
  };
}

// `Machine.default_loop`: the first CLOSED loop, else the first loop, else a refusal.
function _defaultLoop(ctx) {
  if (ctx.defaultLoop && own(ctx.loops, ctx.defaultLoop)) return ctx.defaultLoop;
  var lid, first = null;
  for (lid in ctx.loops) if (own(ctx.loops, lid)) {
    if (first === null) first = lid;
    if (ctx.dev.loops[lid] && ctx.dev.loops[lid].closed) return lid;
  }
  if (first !== null) return first;
  throw ProgError(ctx.name + ' has no transport loop');
}

function _nextId(ctx) { var i = ctx.idSeq; ctx.idSeq = i + 1; return i; }

function _emitFrame(ctx, f) {
  f.id = _nextId(ctx);
  f.call = ctx.call;
  ctx.frames.push(f);
  ctx.ids.push(f.id);
  return f;
}

// THE TWO NOTES THE REPLAY TIMES A STEP BY (docs/tsir.md): `train` on a transport step (it
// follows the step before it) and `recool` on a cooling (the machine's short re-cool).  Python
// keeps every keyword of a call as the instruction's meta and its page's frames keep these two
// (`render.py`); so does the frame the statement just emitted.
function _timedNotes(ctx, kw) {
  var f = ctx.frames[ctx.frames.length - 1];
  if (own(kw, 'train')) f.train = unbox(kw.train);
  if (own(kw, 'recool')) f.recool = unbox(kw.recool);
}

// `arch.entails(cls)` read from the LIVE class table, never baked.  `render.py` bakes it
// at emit time, and after `declare_class("dock", entails=[])` the baked list is a lie --
// the engine already reads the table when pricing, and lowering re-runs on every
// architecture edit, so an authored programme's `entails` can never go stale.
function _entailsOf(ctx, cls) {
  if (!cls || !own(ctx.classes, cls)) return [];
  var e = ctx.classes[cls].entails;
  return e ? e.slice() : [];
}

function _pInit(ctx, args, kw) {
  var place = args[0] === undefined ? (kw.placement || {}) : args[0], unknown = [], ion;
  var quanta = (args[1] === undefined ? kw.quanta : args[1]) || {}, warm = {}, frame;
  for (ion in place) if (own(place, ion)) {
    if (!own(ctx.dev.nodes, place[ion])) unknown.push(place[ion]);
  }
  if (unknown.length) {
    throw ProgError('no such node(s) on ' + ctx.name + ': ' +
                    pyRepr(unknown.slice(0, 5)));
  }
  var p = {};
  for (ion in place) if (own(place, ion)) p[ion] = String(place[ion]);
  frame = { type: 'init', cls: null, mode: null, place: p };
  // the heat an ion starts with, for the ions that have some (`init d0@S0 | d0=0.5;`)
  for (ion in p) if (own(quanta, ion) && unbox(quanta[ion])) warm[ion] = unbox(quanta[ion]);
  if (_nonEmpty(warm)) frame.quanta = warm;
  _emitFrame(ctx, frame);
  _c2lrInit(ctx, p);
}

function _pFill(ctx, args, kw) {
  var loop = args[0] === undefined ? (kw.loop === undefined ? null : kw.loop) : args[0];
  loop = (loop === null || loop === undefined) ? _defaultLoop(ctx) : String(loop);
  if (!own(ctx.loops, loop)) throw ProgError(String(loop), 'KeyError');
  var prefix = args[1] === undefined ? (kw.prefix === undefined ? 'd' : String(kw.prefix))
                                     : String(args[1]);
  // one ion on every SLOT (`Program.fill`): a bend holds no ion
  var nodes = slotsOf(ctx.loops[loop], bendsOf(ctx.dev)), place = {};
  for (var i = 0; i < nodes.length; i++) place[prefix + i] = nodes[i];
  _pInit(ctx, [place], {});
}

function _pRotate(ctx, args, kw) {
  var delta = Math.trunc(Number(unbox(args[0] === undefined ? kw.delta : args[0])));
  var loop = args[1] === undefined ? (kw.loop === undefined ? null : kw.loop) : args[1];
  loop = (loop === null || loop === undefined) ? _defaultLoop(ctx) : String(loop);
  if (!own(ctx.dev.loops, loop)) {
    throw ProgError('no loop ' + pyRepr(loop) + ' on ' + ctx.name);
  }
  if (!ctx.dev.loops[loop].closed && delta) {
    throw ProgError('loop ' + pyRepr(loop) + ' is open; a rigid rotation is undefined');
  }
  var cls = args[2] === undefined ? (kw.cls === undefined ? null : kw.cls) : args[2];
  // THE DIRECTION IS IN THE CLASS NAME AND NOWHERE ELSE.  Both `rotate_cw` and
  // `rotate_ccw` declare `entails: ()`, so every total, every per-ion quantum and
  // `validateProgram` are blind to getting this wrong -- measured: identical cost, steps,
  // us and per-ion n-bar under a planted `cls: "rotate_cw"`.  Python is not blind
  // (`MNEMONIC_BY_CLASS`, `prog.templates()` and `Instruction.cls` all differ), which is
  // why the `prog` parity bucket diffs FRAMES field by field rather than totals.
  cls = (cls === null || cls === undefined) ? (delta >= 0 ? 'rotate_cw' : 'rotate_ccw')
                                            : String(cls);
  _emitFrame(ctx, { type: 'simd', cls: cls, mode: 'inter', shift: [loop, delta],
                    kind: 'rotate', hops: Math.abs(delta) });
  _timedNotes(ctx, kw);
  _c2lrRotate(ctx, loop, delta, cls);
}

// `via` (segment ids) -> the node path a frame carries.  `render.py::_node_path` walks
// `segments[sid].other(node)`; the refusal when a segment is not incident is an AUTHORING
// error, not a reason to fall back to `[src, dst]` -- a silent fallback would price a
// route the machine cannot drive.
function _nodePath(ctx, ion, src, dst, via) {
  if (!via || !via.length) return [String(src), String(dst)];
  var path = [String(src)], node = String(src);
  for (var i = 0; i < via.length; i++) {
    var sid = String(via[i]), s = ctx.dev.segments[sid];
    if (!s) throw ProgError(sid, 'KeyError');
    if (s.a === node) node = s.b;
    else if (s.b === node) node = s.a;
    else {
      throw ProgError('segment ' + pyRepr(sid) + ' is not incident on ' + pyRepr(node) +
                      ', so the route of ' + pyRepr(ion) + ' does not connect');
    }
    path.push(node);
  }
  if (node !== String(dst)) {
    throw ProgError('the route of ' + pyRepr(ion) + ' ends at ' + pyRepr(node) +
                    ' but was declared to end at ' + pyRepr(String(dst)));
  }
  return path;
}

function _cycleFrame(ctx, cls, mode, items) {
  if (mode !== 'intra' && mode !== 'inter') {
    throw ProgError("mode must be 'intra' or 'inter', not " + pyRepr(mode) + ' (R4b)');
  }
  if (!items || !items.length) {
    throw ProgError('cycle ' + pyRepr(cls) + ' moves nothing');
  }
  var moves = [], declared = [];
  for (var i = 0; i < items.length; i++) {
    var it = items[i];
    moves.push([String(it[0]), _nodePath(ctx, it[0], it[1], it[2], it[3])]);
    // WHAT THE STATEMENT DECLARED, kept beside what it lowered to.  A move with no `via`
    // is `via=()` in Python and the TSIR omits the key; re-deriving it from the node path
    // would write a `via` the author never wrote, and the exported file would differ from
    // a Python-built one on a programme that is otherwise identical.
    declared.push(it[3] === undefined || it[3] === null ? null : it[3].map(String));
  }
  _emitFrame(ctx, { type: 'simd', cls: String(cls), mode: mode, moves: moves,
                    entails: _entailsOf(ctx, String(cls)), _via: declared });
  _c2lrMoves(ctx, String(cls), moves);
}

// `Program.swap_or_stay`: one C2LR step, the bits and nothing else.  The shape is refused
// here, in Python's words; the expansion is the device's (`_c2lrLower`).
function _pSwapOrStay(ctx, args, kw) {
  var diagonal = args[0] === undefined ? (kw.diagonal === undefined ? null : kw.diagonal) : args[0];
  var toward = args[1] === undefined ? (kw.toward === undefined ? [] : kw.toward) : args[1];
  var cb = kw.checkerboard === undefined ? null : kw.checkerboard;
  var cls = kw.cls === undefined ? 'swap_or_stay' : String(kw.cls);
  var tpl = { kind: 'swap_or_stay' };
  if (cb !== null) {
    if (!own(cb, 'parity')) throw ProgError('parity', 'KeyError');
    if (!own(cb, 'pairing')) throw ProgError('pairing', 'KeyError');
    tpl.checkerboard = { parity: Math.trunc(Number(unbox(cb.parity))), pairing: _pyStrOf(cb.pairing) };
  } else {
    tpl.diagonal = diagonal === null ? null : unbox(diagonal);
  }
  tpl.toward = (toward || []).map(_pyStrOf);
  var bad = c2lrShape(tpl, []);
  if (bad.length) throw ProgError(bad[0]);
  _emitFrame(ctx, _c2lrLower(ctx, cls, tpl));
}

// `Program.reorder_or_not`: the listed crystals' wells turn 180 degrees, in place
function _pReorderOrNot(ctx, args, kw) {
  var reverse = args[0] === undefined ? (kw.reverse === undefined ? [] : kw.reverse) : args[0];
  var cls = kw.cls === undefined ? 'reorder_or_not' : String(kw.cls);
  var tpl = { kind: 'reorder_or_not', reverse: (reverse || []).map(_pyStrOf) };
  var bad = c2lrShape(tpl, []);
  if (bad.length) throw ProgError(bad[0]);
  _emitFrame(ctx, _c2lrLower(ctx, cls, tpl));
}

function _pSimd(ctx, args, kw) {
  var cls = args[0] === undefined ? kw.cls : args[0];
  var moves = args[1] === undefined ? (kw.moves || []) : args[1];
  var mode = args[2] === undefined ? (kw.mode === undefined ? 'inter' : kw.mode) : args[2];
  _cycleFrame(ctx, cls, String(mode), moves.map(function (mv) { return _routeMove(ctx, mv); }));
  _timedNotes(ctx, kw);
}

// A move written by its sites -- `[ion, [src, ..., dst]]`, QCCDCert's route `src->...->dst`
// (qccd/ir/target_text.py) -- becomes `[ion, src, dst, rails]` for the machine at hand.
function _routeMove(ctx, mv) {
  if (!Array.isArray(mv) || !Array.isArray(mv[1])) return mv;
  var path = mv[1].map(String), via = [];
  for (var h = 0; h + 1 < path.length; h++) {
    var sid = ctx.pair[path[h] + '>' + path[h + 1]];
    if (sid === undefined) {
      throw ProgError('no segment between ' + pyRepr(path[h]) + ' and ' +
                      pyRepr(path[h + 1]), 'KeyError');
    }
    via.push(sid);
  }
  return [mv[0], path[0], path[path.length - 1], via];
}

function _pMove(ctx, args, kw) {
  var ion = args[0] === undefined ? kw.ion : args[0];
  var src = args[1] === undefined ? kw.src : args[1];
  var dst = args[2] === undefined ? kw.dst : args[2];
  var via = args[3] === undefined ? (kw.via === undefined ? null : kw.via) : args[3];
  var cls = args[4] === undefined ? (kw.cls === undefined ? 'shuttle' : kw.cls) : args[4];
  _cycleFrame(ctx, cls, 'inter', [[ion, src, dst, via]]);
  _timedNotes(ctx, kw);
}

function _pShuttle(ctx, args, kw) {
  var ion = String(args[0] === undefined ? kw.ion : args[0]);
  var path = args[1] === undefined ? (kw.path || []) : args[1];
  var cls = args[2] === undefined ? (kw.cls === undefined ? 'shuttle' : kw.cls) : args[2];
  var stops = [], idx = {}, i;
  for (i = 0; i < path.length; i++) {
    var nid = String(path[i]);
    if (!own(ctx.dev.nodes, nid)) throw ProgError(nid, 'KeyError');
    idx[nid] = i;
    if (ctx.dev.nodes[nid].kind === 'site') stops.push(nid);
  }
  for (i = 0; i + 1 < stops.length; i++) {
    var a = stops[i], b = stops[i + 1];
    var hop = path.slice(idx[a], idx[b] + 1).map(String), via = [];
    for (var h = 0; h + 1 < hop.length; h++) {
      var sid = ctx.pair[hop[h] + '>' + hop[h + 1]];
      if (sid === undefined) {
        throw ProgError('no segment between ' + pyRepr(hop[h]) + ' and ' +
                        pyRepr(hop[h + 1]), 'KeyError');
      }
      via.push(sid);
    }
    _cycleFrame(ctx, cls, 'inter', [[ion, a, b, via]]);
  }
}

function _pGate(ctx, args, kw) {
  var name = String(args[0] === undefined ? kw.name : args[0]);
  var pairs = args[1] === undefined ? (kw.pairs || []) : args[1];
  var sites = args[2] === undefined ? (kw.sites === undefined ? [] : kw.sites) : args[2];
  var pp = [];
  for (var i = 0; i < pairs.length; i++) pp.push([String(pairs[i][0]), String(pairs[i][1])]);
  _emitFrame(ctx, { type: 'gate', cls: null, mode: 'intra', pairs: pp,
                    sites: (sites || []).map(String), gate: name });
}

// `Program.cool`.  `background=True` is a BACKGROUND COOLING (docs/tsir.md): it starts here, the
// statements after it run while it lasts, and the next `barrier` closes it.  It names its ions,
// and the refusal is Python's sentence.
function _pCool(ctx, args, kw) {
  var ions = args[0] === undefined ? (kw.ions === undefined ? null : kw.ions) : args[0];
  var list = (ions || []).map(String);
  var frame = { type: 'cool', cls: null, mode: null, broadcast: !list.length, ions: list };
  if (unbox(kw.background)) {
    if (!list.length) throw ProgError('a background cooling names its ions');
    frame.background = true;
  }
  _emitFrame(ctx, frame);
  _timedNotes(ctx, kw);
}

function _pMeasure(ctx, args, kw) {
  var ions = (args[0] === undefined ? (kw.ions || []) : args[0]).map(String);
  _emitFrame(ctx, { type: 'measure', cls: null, mode: null, ions: ions });
}

// `Program.swap`: a physical swap, each pair two neighbours of one chain, every pair at the
// same two chain positions `at` (k, k+1); refused in Python's words before any replay
function _pSwap(ctx, args, kw) {
  var pairs = args[0] === undefined ? (kw.pairs || []) : args[0];
  var at = args[1] === undefined ? (kw.at || []) : args[1];
  if (!pairs.length || pairs.some(function (p) { return !p || p.length !== 2; })) {
    throw ProgError('a swap names pairs of two ions, each two neighbours of one chain');
  }
  var k = at.map(function (x) { return Math.trunc(Number(unbox(x))); });
  if (k.length !== 2 || k[1] !== k[0] + 1 || k[0] < 1) {
    throw ProgError('a swap exchanges two neighbouring chain positions k, k+1, not ' + pyRepr(k));
  }
  var pp = pairs.map(function (p) { return [String(p[0]), String(p[1])]; });
  _emitFrame(ctx, { type: 'swap', cls: null, mode: null, pairs: pp, at: k });
  var w = _c2lrWalker(ctx);
  if (w && !w.dead) w.trk.swap(pp);       // who is near which end, and who may leave (C1)
}

function _pReset(ctx, args, kw) {
  var ions = (args[0] === undefined ? (kw.ions || []) : args[0]).map(String);
  _emitFrame(ctx, { type: 'reset', cls: null, mode: null, ions: ions });
}

function _pBarrier(ctx, args, kw) {
  _emitFrame(ctx, { type: 'barrier', cls: null, mode: null });
}

// `Program.decode`: call the decoder on the outcomes of `ions` -- by default every ion
// measured since the last decode, in the order they were last measured.  Classical: no
// ion moves and it costs no machine time, so pricing gives it the zero every unpriced
// type gets.  The default is walked off the frames already emitted, exactly as
// `Program._undecoded` walks the instructions, and the refusal is Python's sentence.
function _pDecode(ctx, args, kw) {
  var given = args[0] === undefined ? kw.ions : args[0];
  var ions;
  if (given === undefined || given === null) {
    var out = [];
    for (var i = ctx.frames.length - 1; i >= 0; i--) {
      var f = ctx.frames[i];
      if (f.type === 'decode') break;
      if (f.type !== 'measure') continue;
      var fi = f.ions || [];
      for (var j = fi.length - 1; j >= 0; j--) {
        if (out.indexOf(String(fi[j])) < 0) out.push(String(fi[j]));
      }
    }
    ions = out.reverse();
  } else {
    ions = given.map(String);
  }
  if (!ions.length) {
    throw ProgError('nothing to decode: no ion has been measured since the last decode',
                    'ValueError');
  }
  _emitFrame(ctx, { type: 'decode', cls: null, mode: null, ions: ions });
}

// `claim` emits NO frame -- it is R9's subject, an assertion about what the replay should
// produce.  The browser records it and the report says whether it was checked.
function _pClaim(ctx, args, kw) {
  for (var k in kw) if (own(kw, k)) ctx.claims[k] = unbox(kw[k]);
}

// ---------------------------------------------------------------- provenance mirror
//
// `qccd/ir/provenance.py::_jsonable` summarizes any mapping or sequence over
// `_MAX_ITEMS = 32` rather than copying it, and truncates any other repr at
// `_MAX_REPR = 120`.  MEASURED: `p.fill("L0")` on ring144_24v logs
// `args: {"placement": "<144 entries>"}`, not 144 pairs.  A JS log that wrote the full
// mapping would produce an exported `.tsir.json` that differs from a Python-built one for
// precisely the programmes anyone runs.
var PROV_MAX_ITEMS = 32, PROV_MAX_REPR = 120;

function _provArg(v, depth) {
  depth = depth || 0;
  if (v === null || v === true || v === false) return v;
  if (typeof v === 'number' || typeof v === 'string') return v;
  if (v instanceof PyFloat) return v.v;
  if (Array.isArray(v)) {
    if (depth >= 2 || v.length > PROV_MAX_ITEMS) return '<' + v.length + ' items>';
    var a = [];
    for (var i = 0; i < v.length; i++) a.push(_provArg(v[i], depth + 1));
    return a;
  }
  if (typeof v === 'object') {
    var keys = Object.keys(v);
    if (depth >= 2 || keys.length > PROV_MAX_ITEMS) return '<' + keys.length + ' entries>';
    var o = {};
    for (var j = 0; j < keys.length; j++) o[keys[j]] = _provArg(v[keys[j]], depth + 1);
    return o;
  }
  return String(v).slice(0, PROV_MAX_REPR);
}

//: The positional parameter names of each verb, so a call record logs `{"placement": ...}`
//: rather than `{"0": ...}` -- the same names `@_traced` reads off the Python signature.
var PARG_NAMES = {};
(function () { for (var v in PROGRAM_PARAMS) if (own(PROGRAM_PARAMS, v)) PARG_NAMES[v] = _params(PROGRAM_PARAMS[v]).names; })();

function lowerProgram(stmts, dev, loops, opts) {
  opts = opts || {};
  var ctx = _pctx(dev, loops, opts);
  var prov = { version: schemaVersion(), level: 'calls', root: '',
               sites: [], calls: [] };
  var errors = [];
  for (var i = 0; i < stmts.length; i++) {
    var s = stmts[i] || {};
    var method = String(s.method || '');
    if (s.lane && s.lane !== 'prog') {
      errors.push({ i: i, code: 'wrong_lane', method: method,
                    message: pyRepr(method) + ' is an architecture statement; ' +
                             'a programme is written with `p.` verbs (have: ' +
                             programMethods().join(', ') + ')' });
      continue;
    }
    if (!own(PCALLS, method)) {
      errors.push({ i: i, code: 'unknown_method', method: method,
                    message: pyRepr(method) + ' is not a program method (have: ' +
                             programMethods().join(', ') + ')' });
      continue;
    }
    var args = (s.args || []).slice(), kw = s.kwargs || {};
    // the call log entry FIRST, so a frame emitted by this statement points at it
    ctx.call = prov.calls.length;
    var names = PARG_NAMES[method] || [], logged = {}, k;
    for (k = 0; k < args.length; k++) {
      if (names[k]) logged[names[k]] = _provArg(args[k]);
    }
    for (k in kw) if (own(kw, k)) logged[k] = _provArg(kw[k]);
    var site = prov.sites.length;
    prov.sites.push({ file: '<authored>', line: s.line === undefined ? i + 1 : s.line,
                      text: s.text === undefined ? renderProgramStmt(s) : s.text,
                      func: 'program' });
    prov.calls.push({ op: method, site: site, args: logged });
    var before = ctx.frames.length;
    var walked = ctx._walk ? { pos: _shallow(ctx._walk.pos), trk: ctx._walk.trk.save(),
                               dead: ctx._walk.dead } : null;
    try {
      PCALLS[method](ctx, args, kw);
    } catch (err) {
      // roll the statement's partial frames back: a refused statement must leave the
      // programme as it was, exactly as a refused architecture edit does -- the C2LR walk
      // included, which a refused shuttle may already have advanced
      ctx.frames.length = before;
      ctx.ids.length = before;
      if (walked) {
        ctx._walk.pos = walked.pos; ctx._walk.trk.restore(walked.trk); ctx._walk.dead = walked.dead;
      } else if (ctx._walk) ctx._walk = null;
      // `str(KeyError(x))` is `repr(x)`, not `x` -- Python's own message carries the
      // quotes, and an error strip that dropped them would print a sentence the toolchain
      // never says.
      errors.push({ i: i, code: err.code || 'ValueError', method: method,
                    message: err.code === 'KeyError' ? pyRepr(err.message) : err.message });
    }
  }
  return { frames: ctx.frames, prov: prov, errors: errors, idSeq: ctx.idSeq,
           claims: ctx.claims, ids: ctx.ids };
}

// ---------------------------------------------------------------- TSIR projection
//
// `TSIR.to_json()`'s exact shape, so the file the browser downloads is the file
// `TSIR.load` reads.  Built from the RECORDS, not from the frames: a frame carries a node
// path and a participant carries `via` segment ids, and the path -> segments direction is
// ambiguous on a multigraph.
function programToTsir(stmts, dev, loops, opts) {
  opts = opts || {};
  var low = lowerProgram(stmts, dev, loops, opts);
  var instructions = framesToInstructions(low.frames, dev, opts.classes || {});
  var doc = {
    version: schemaVersion(),
    name: opts.name === undefined ? 'authored' : String(opts.name),
    arch_spec: opts.archSpec === undefined ? '' : String(opts.archSpec),
    instructions: instructions,
    metrics: _deep(low.claims),
    meta: { prov: low.prov },
    id_seq: low.idSeq
  };
  return { doc: doc, errors: low.errors, frames: low.frames, prov: low.prov };
}

//: The frame -> Instruction inversion.  `moves:[[ion,path]]` becomes
//: `participants:[{ion,src,dst,via}]` with `via` resolved through `pairIndex`, and
//: `shift:[loop,delta]` becomes `template:{kind:"loop_shift",loop,delta}`.  Every other
//: field is a rename.  Used by BOTH `programToTsir` (authored) and `framesToTsir` (the
//: escape hatch for a page whose programme came from Python).
function framesToInstructions(frames, dev, classes) {
  var pair = pairIndex(dev), out = [];
  for (var i = 0; i < frames.length; i++) {
    var f = frames[i], d = { type: f.type, id: f.id === undefined ? i : f.id };
    if (f.cls !== null && f.cls !== undefined) d['class'] = f.cls;
    if (f.mode !== null && f.mode !== undefined) d.mode = f.mode;
    if (f.shift) {
      d.template = { kind: 'loop_shift', loop: f.shift[0], delta: Math.trunc(Number(f.shift[1])) };
    }
    // a C2LR step is its template and nothing else: its `moves` are the device's expansion,
    // drawn, and a participant written back would be a route the replay refuses (C2)
    if (f.c2lr) d.template = c2lrTemplate(f);
    if (f.moves && f.moves.length && !f.c2lr) {
      var parts = [];
      for (var m = 0; m < f.moves.length; m++) {
        var ion = f.moves[m][0], path = f.moves[m][1], via = [];
        // an AUTHORED frame remembers what its statement declared; a frame that arrived
        // from Python does not, so its route is re-derived from the node path
        var decl = f._via ? f._via[m] : undefined;
        if (decl !== undefined) via = decl === null ? [] : decl.slice();
        else for (var h = 0; h + 1 < path.length; h++) {
          var sid = pair[path[h] + '>' + path[h + 1]];
          if (sid === undefined) {
            throw new EngineError('no segment between ' + pyRepr(path[h]) + ' and ' +
                                  pyRepr(path[h + 1]) + ', so this frame cannot be ' +
                                  'written back as a TSIR participant');
          }
          via.push(sid);
        }
        // `Participant.to_json` writes `from` / `to`, not `src` / `dst`; the dataclass
        // field names and the wire names differ and `TSIR.from_json` reads the WIRE ones.
        var p = { ion: ion, from: path[0], to: path[path.length - 1] };
        if (via.length) p.via = via;
        parts.push(p);
      }
      d.participants = parts;
    }
    if (f.gate) d.gate = f.gate;
    if (f.pairs && f.pairs.length) d.pairs = f.pairs.map(function (x) { return x.slice(); });
    if (f.ions && f.ions.length) d.ions = f.ions.slice();
    if (f.sites && f.sites.length) d.sites = f.sites.slice();
    if (f.broadcast) d.broadcast = true;
    if (f.background) d.background = true;
    if (f.at && f.at.length) d.at = f.at.slice();
    if (f.place) d.placement = _shallow(f.place);
    if (f.place) {
      var q = {};
      for (var k in f.place) if (own(f.place, k)) q[k] = f.quanta && own(f.quanta, k) ? f.quanta[k] : 0.0;
      d.quanta = q;
    }
    var meta = {};
    if (f.kind !== undefined) meta.kind = f.kind;
    if (f.hops !== undefined) meta.hops = f.hops;
    if (f.call !== undefined) meta.call = f.call;
    // the two notes the replay TIMES a step by (docs/tsir.md)
    if (f.train !== undefined) meta.train = f.train;
    if (f.recool !== undefined) meta.recool = f.recool;
    if (_nonEmpty(meta)) d.meta = meta;
    out.push(d);
  }
  return out;
}

function framesToTsir(frames, dev, classes, name, archSpec) {
  return { version: schemaVersion(), name: String(name || 'exported'),
           arch_spec: String(archSpec || ''),
           instructions: framesToInstructions(frames, dev, classes || {}),
           metrics: {}, meta: {},
           id_seq: frames.length ? Math.max.apply(null,
             frames.map(function (f, i) { return f.id === undefined ? i : f.id; })) + 1 : 0 };
}

// ---------------------------------------------------------------- the text surface
//
// `p.NAME(args)`, built on the SAME `lit()` / `kwd()` the architecture lane uses, so
// `renderProgramSource(parse(x).prog) === x` byte for byte holds by construction rather
// than by a second emitter that happens to agree.
// A programme statement is printed in QCCDCert's target-code syntax, extended for the
// studio (`init d0@S0;`, `transport a0:S0->J0->S1[shuttle];`, `rotate L0 +1;`,
// `gate CX d0,a0 @S0;`, `readout a0;`, `pump a0;`, `cool;` ...).  This is the mirror of
// `qccd/ir/target_text.py::call_text`, and tests/test_target_text.py holds the two to the
// same text.  The old `p.verb(...)` form still parses (`_parseStatement`); it is no longer
// printed.
function _ttLit(v) {
  if (typeof v === 'string' && /^[A-Za-z_][A-Za-z0-9_.†'\-]*$/.test(v)) return v;
  return JSON.stringify(v);
}
function _ttIons(xs) { return (xs || []).map(String).join(','); }
function _ttMeta(kw, skip) {
  var out = [], k;
  for (k in kw) if (own(kw, k) && (skip || []).indexOf(k) < 0) out.push(k + '=' + _ttLit(kw[k]));
  return out.length ? ' with ' + out.join(', ') : '';
}
function _ttArg(args, kw, i, name, dflt) {
  if (args.length > i && args[i] !== undefined) return args[i];
  if (own(kw, name)) { var v = kw[name]; delete kw[name]; return v; }
  return dflt;
}
function _ttMove(mv, cls) {
  var c = cls ? '[' + cls + ']' : '';
  if (mv.length === 2 && Array.isArray(mv[1])) return mv[0] + ':' + mv[1].map(String).join('->') + c;
  var via = mv.length > 3 ? mv[3] : null;
  return mv[0] + ':' + mv[1] + '->' + mv[2] + c + (via && via.length ? ' along (' + via.join(',') + ')' : '');
}
function renderProgramStmt(s) {
  var a = (s.args || []).slice(), kw = {}, k;
  for (k in (s.kwargs || {})) if (own(s.kwargs, k)) kw[k] = s.kwargs[k];
  var m = s.method, t;
  if (m === 'init') {
    var place = _ttArg(a, kw, 0, 'placement', {}), quanta = _ttArg(a, kw, 1, 'quanta', null), ps = [];
    for (k in place) if (own(place, k)) ps.push(k + '@' + place[k]);
    t = 'init ' + ps.join(', ');
    if (quanta) { var qs = []; for (k in quanta) if (own(quanta, k)) qs.push(k + '=' + _ttLit(quanta[k])); t += ' | ' + qs.join(', '); }
    return t + _ttMeta(kw) + ';';
  }
  if (m === 'move' || m === 'simd') {
    var cls, moves, mode;
    if (m === 'move') {
      var ion = _ttArg(a, kw, 0, 'ion'), src = _ttArg(a, kw, 1, 'src'), dst = _ttArg(a, kw, 2, 'dst');
      var via = _ttArg(a, kw, 3, 'via', null);
      cls = _ttArg(a, kw, 4, 'cls', 'shuttle'); mode = _ttArg([], kw, 9, 'mode', 'inter');
      moves = [[ion, src, dst, via]];
    } else {
      cls = _ttArg(a, kw, 0, 'cls'); moves = _ttArg(a, kw, 1, 'moves', []); mode = _ttArg(a, kw, 2, 'mode', 'inter');
    }
    // a cycle that moves no ion still names its class: `transport [shuttle];`
    t = 'transport ' + (moves.length ? moves.map(function (mv) { return _ttMove(mv, cls); }).join(', ')
                                     : '[' + cls + ']');
    if (mode !== 'inter') t += ' mode ' + mode;
    return t + _ttMeta(kw) + ';';
  }
  if (m === 'shuttle') {
    var sion = _ttArg(a, kw, 0, 'ion'), path = _ttArg(a, kw, 1, 'path', []), scls = _ttArg(a, kw, 2, 'cls', 'shuttle');
    return 'shuttle ' + sion + ':' + path.map(String).join('->') + (scls !== 'shuttle' ? '[' + scls + ']' : '') + _ttMeta(kw) + ';';
  }
  if (m === 'rotate') {
    var d = _ttArg(a, kw, 0, 'delta'), loop = _ttArg(a, kw, 1, 'loop', null), rcls = _ttArg(a, kw, 2, 'cls', null);
    return 'rotate ' + (loop ? loop + ' ' : '') + (d >= 0 ? '+' : '-') + Math.abs(d) + (rcls ? ' [' + rcls + ']' : '') + _ttMeta(kw) + ';';
  }
  if (m === 'gate') {
    var name = _ttArg(a, kw, 0, 'name'), pairs = _ttArg(a, kw, 1, 'pairs', []), sites = _ttArg(a, kw, 2, 'sites', null);
    var gops = [], gn = Math.max(pairs.length, sites ? sites.length : 0);
    for (var gi = 0; gi < gn; gi++) {
      var who = gi < pairs.length ? _ttIons(pairs[gi]) : '', at = sites && sites[gi] ? '@' + sites[gi] : '';
      gops.push([who, at].filter(function (x) { return x; }).join(' '));
    }
    return 'gate ' + name + ' ' + gops.join(' / ') + _ttMeta(kw) + ';';
  }
  if (m === 'measure' || m === 'reset' || m === 'decode' || m === 'cool') {
    var word = { measure: 'readout', reset: 'pump', decode: 'decode', cool: 'cool' }[m];
    var ions = _ttArg(a, kw, 0, 'ions', null);
    // `cool d0,a0 in background;`: the statements after it run while it lasts
    var inBg = m === 'cool' && own(kw, 'background') ? unbox(kw.background) : false;
    if (m === 'cool') delete kw.background;
    return word + (ions && ions.length ? ' ' + _ttIons(ions) : '') + (inBg ? ' in background' : '') + _ttMeta(kw) + ';';
  }
  if (m === 'barrier') return 'barrier' + _ttMeta(kw) + ';';
  if (m === 'fill') {
    var floop = _ttArg(a, kw, 0, 'loop', null), prefix = _ttArg(a, kw, 1, 'prefix', 'd');
    return 'fill' + (floop ? ' ' + floop : '') + (prefix !== 'd' ? ' prefix ' + prefix : '') + _ttMeta(kw) + ';';
  }
  if (m === 'claim') {
    var cs = []; for (k in kw) if (own(kw, k)) cs.push(k + '=' + _ttLit(kw[k]));
    return 'claim ' + cs.join(', ') + ';';
  }
  if (m === 'swap_or_stay') {
    var diag = _ttArg(a, kw, 0, 'diagonal', null), toward = _ttArg(a, kw, 1, 'toward', []);
    var cb = own(kw, 'checkerboard') ? kw.checkerboard : undefined; delete kw.checkerboard;
    return 'swap_or_stay' + (diag ? ' ' + diag : '') + (toward && toward.length ? ' toward ' + _ttIons(toward) : '')
      + (cb !== undefined && cb !== null ? ' checkerboard ' + JSON.stringify(cb) : '') + _ttMeta(kw) + ';';
  }
  if (m === 'reorder_or_not') {
    var rev = _ttArg(a, kw, 0, 'reverse', []);
    return 'reorder_or_not' + (rev && rev.length ? ' ' + _ttIons(rev) : '') + _ttMeta(kw) + ';';
  }
  if (m === 'swap') {
    var spairs = _ttArg(a, kw, 0, 'pairs', []), sat = _ttArg(a, kw, 1, 'at', []);
    return 'swap ' + spairs.map(_ttIons).join(' / ') + ' at ' + sat.map(String).join(',') + _ttMeta(kw) + ';';
  }
  // a verb the target syntax has no word for keeps the call form
  var parts = [], i;
  for (i = 0; i < (s.args || []).length; i++) parts.push(lit(s.args[i]));
  var kws = kwd(s.kwargs || {});
  if (kws) parts.push(kws);
  return 'p.' + s.method + '(' + parts.join(', ') + ')';
}

// ---- the parser of the target syntax: the mirror of target_text.py::parse_call
var TT_KEYWORDS = { init: 'init', transport: 'simd', shuttle: 'shuttle', rotate: 'rotate',
  gate: 'gate', readout: 'measure', pump: 'reset', cool: 'cool', barrier: 'barrier',
  decode: 'decode', fill: 'fill', claim: 'claim', swap_or_stay: 'swap_or_stay',
  reorder_or_not: 'reorder_or_not', swap: 'swap' };
function _ttSplit(s, sep) {
  var out = [], depth = 0, cur = '', i, ch;
  for (i = 0; i < s.length; i++) {
    ch = s.charAt(i);
    if ('([{'.indexOf(ch) >= 0) depth++;
    else if (')]}'.indexOf(ch) >= 0) depth--;
    if (ch === sep && depth === 0) { out.push(cur); cur = ''; } else cur += ch;
  }
  out.push(cur);
  return out.map(function (x) { return x.trim(); }).filter(function (x) { return x.length; });
}
function _ttUnlit(s) { s = s.trim(); try { return JSON.parse(s); } catch (e) { return s; } }
function _ttPerr(line, msg) { var e = new Error(msg); e.line = line; e.col = 1; return e; }
function _ttMoveParse(text, line) {
  var mm = /^\s*([^:\s]+)\s*:\s*([^\[\s]+?)\s*(?:\[\s*([^\]]+?)\s*\])?\s*(?:along\s+\(?([^)\s]+)\)?)?\s*$/.exec(text);
  if (!mm) throw _ttPerr(line, 'a move is `ion:site->site[class]`, not ' + JSON.stringify(text));
  var nodes = mm[2].split('->').map(function (x) { return x.trim(); });
  if (nodes.length < 2) throw _ttPerr(line, 'a route names at least two sites');
  if (mm[4]) {
    if (nodes.length !== 2) throw _ttPerr(line, 'a move `along` rails names only its two ends');
    return { mv: [mm[1], nodes[0], nodes[1], mm[4].split(',')], cls: mm[3] || null };
  }
  return { mv: [mm[1], nodes], cls: mm[3] || null };
}
function parseTargetStatement(text, line) {
  var s = text.replace(/\/\/.*$/, '').trim();
  if (s.charAt(s.length - 1) === ';') s = s.slice(0, -1).trim();
  var sp = s.indexOf(' '), word = sp < 0 ? s : s.slice(0, sp), rest = sp < 0 ? '' : s.slice(sp + 1);
  if (!own(TT_KEYWORDS, word)) throw _ttPerr(line, JSON.stringify(word) + ' is not a statement');
  var meta = {}, wm = /\swith\s+(.*)$/.exec(' ' + rest);
  if (wm) {
    rest = (' ' + rest).slice(0, wm.index).trim();
    _ttSplit(wm[1], ',').forEach(function (it) { var j = it.indexOf('='); meta[it.slice(0, j).trim()] = _ttUnlit(it.slice(j + 1)); });
  }
  rest = rest.trim();
  var method = TT_KEYWORDS[word], args = [], kw = meta, m2;
  if (word === 'init') {
    var bar = rest.indexOf('|'), placeTxt = bar < 0 ? rest : rest.slice(0, bar), place = {};
    _ttSplit(placeTxt, ',').forEach(function (it) { var j = it.indexOf('@'); place[it.slice(0, j).trim()] = it.slice(j + 1).trim(); });
    args = [place];
    if (bar >= 0) {
      var q = {}; _ttSplit(rest.slice(bar + 1), ',').forEach(function (it) { var j = it.indexOf('='); q[it.slice(0, j).trim()] = _ttUnlit(it.slice(j + 1)); });
      args.push(q);
    }
  } else if (word === 'transport') {
    var mode = 'inter'; m2 = /\s+mode\s+(\S+)$/.exec(rest);
    if (m2) { mode = m2[1]; rest = rest.slice(0, m2.index); }
    var empty = /^\[\s*(\S+?)\s*\]$/.exec(rest.trim());
    if (empty) {
      args = [empty[1], []];
    } else {
      var parsed = _ttSplit(rest, ',').map(function (x) { return _ttMoveParse(x, line); });
      var classes = {}; parsed.forEach(function (p) { classes[String(p.cls)] = 1; });
      if (Object.keys(classes).length > 1) throw _ttPerr(line, 'one transport, one movement class (R4)');
      args = [parsed[0].cls || 'shuttle', parsed.map(function (p) { return p.mv; })];
    }
    if (mode !== 'inter') kw.mode = mode;
  } else if (word === 'shuttle') {
    var pm = _ttMoveParse(rest, line);
    if (pm.mv.length !== 2) throw _ttPerr(line, 'a shuttle names its route by sites');
    args = [pm.mv[0], pm.mv[1]];
    if (pm.cls && pm.cls !== 'shuttle') kw.cls = pm.cls;
  } else if (word === 'rotate') {
    m2 = /^(?:(\S+)\s+)?([+-]\d+)(?:\s*\[\s*(\S+?)\s*\])?$/.exec(rest);
    if (!m2) throw _ttPerr(line, '`rotate [loop] +k` turns a loop k slots');
    args = [parseInt(m2[2], 10)];
    if (m2[1] || m2[3]) args.push(m2[1] || null);
    if (m2[3]) args.push(m2[3]);
  } else if (word === 'gate') {
    var gsp = rest.indexOf(' '), name = gsp < 0 ? rest : rest.slice(0, gsp), ops = gsp < 0 ? '' : rest.slice(gsp + 1);
    var pairs = [], sites = [], any = false;
    ops.split('/').map(function (x) { return x.trim(); }).filter(function (x) { return x; }).forEach(function (op) {
      var at = op.indexOf('@'), who = at < 0 ? op : op.slice(0, at), site = at < 0 ? '' : op.slice(at + 1).trim();
      var gions = who.split(',').map(function (x) { return x.trim(); }).filter(function (x) { return x; });
      if (gions.length) pairs.push(gions);
      sites.push(site || null); if (site) any = true;
    });
    args = [name, pairs]; if (any) args.push(sites);
  } else if (word === 'readout' || word === 'pump' || word === 'decode' || word === 'cool' || word === 'reorder_or_not') {
    if (word === 'cool' && /(?:^|\s)in\s+background$/.test(rest)) {
      // `cool d0,a0 in background;`: a background cooling, closed by the next `barrier;`
      rest = rest.replace(/(?:^|\s+)in\s+background$/, '');
      var kwb = { background: true }, kb;
      for (kb in kw) if (own(kw, kb)) kwb[kb] = kw[kb];
      kw = kwb;
    }
    var ions = rest.split(',').map(function (x) { return x.trim(); }).filter(function (x) { return x; });
    args = ions.length ? [ions] : [];
  } else if (word === 'fill') {
    m2 = /^(?:(?!prefix\b)(\S+))?\s*(?:prefix\s+(\S+))?$/.exec(rest) || [];
    args = m2[1] ? [m2[1]] : [];
    if (m2[2]) args = [m2[1] || null, m2[2]];
  } else if (word === 'claim') {
    _ttSplit(rest, ',').forEach(function (it) { var j = it.indexOf('='); kw[it.slice(0, j).trim()] = _ttUnlit(it.slice(j + 1)); });
  } else if (word === 'swap') {
    // `swap a,b / c,d at k,k+1;`: the pairs, and the two chain positions every pair exchanges
    m2 = /^(.*?)\s+at\s+(\d+)\s*,\s*(\d+)$/.exec(rest);
    if (!m2) throw _ttPerr(line, '`swap a,b / c,d at k,k+1` exchanges neighbours at chain positions k and k+1');
    args = [m2[1].split('/').map(function (x) { return x.trim(); }).filter(function (x) { return x; })
                 .map(function (op) { return op.split(',').map(function (x) { return x.trim(); }).filter(function (x) { return x; }); }),
            [parseInt(m2[2], 10), parseInt(m2[3], 10)]];
  } else if (word === 'swap_or_stay') {
    m2 = /^(?:(?!toward\b|checkerboard\b)(\S+))?\s*(?:toward\s+(\S+))?\s*(?:checkerboard\s+(.+))?$/.exec(rest) || [];
    args = [m2[1] || null]; if (m2[2]) args.push(m2[2].split(','));
    if (m2[3]) kw.checkerboard = _ttUnlit(m2[3]);
  }
  return { method: method, args: args, kwargs: kw, lane: 'prog', text: text, line: line, syntax: 'qccdcert' };
}

function renderProgramSource(stmts) {
  var out = [];
  for (var i = 0; i < stmts.length; i++) out.push(renderProgramStmt(stmts[i]));
  return out.join('\n') + (out.length ? '\n' : '');
}

// =====================================================================================
// 12. THE BROWSER RULE SET -- one walk, two surfaces
// =====================================================================================
//
// `qccd/verify/rules.py` has 27 rules.  Four of them -- `architecture_violations` (R11's
// structural half) and `geometry_violations` (R19-R21) -- are state-free and judge the
// DRAWING alone; every other one needs a `CycleView` built from a replay.
// `priceFrames` ALREADY IS that replay: it carries `pos` (every ion's site), `q`
// (running n-bar), `life` (lifetime deposit) and per-frame cost/steps/us, and it is
// parity-checked against Python at 349,424 comparisons and zero mismatches.
//
// So this is NOT a second replay.  `priceFrames` gained an `onCycle` hook and hands the
// SAME window object to the rule pass that it uses for pricing -- which is exactly what
// `replay(on_cycle=...)` does on the Python side, and for exactly the same reason: a panel
// and a verifier that derive occupancy separately WILL eventually disagree, and the one
// that is wrong is the one nobody is testing.
//
// THREE THINGS THAT ARE LOAD-BEARING AND WERE MEASURED WRONG IN A PROTOTYPE:
//
//  1. R1/R2/R8 RUN ON GATE, COOL, MEASURE AND RESET CYCLES TOO.  Python builds a
//     `CycleView` for every instruction, not only transport ones.  A transport-only mirror
//     reported 864 where Python reported 1,728 -- with the VERDICT identical both times --
//     and would report "R1 passed" on a programme made entirely of gates, which is
//     precisely the programme a user writing a first test programme produces.
//
//  2. R1 ENUMERATES EVERY OVER-CAPACITY NODE, not only ones that gained an ion this
//     cycle.  Python re-reports a node every cycle it stays over capacity.  Same 864 vs
//     1,728, different cause.  Maintained here as an incremental over-set so it stays
//     O(moves) rather than O(nodes) per cycle.
//
//  3. THE QUANTA PHASE.  `replay.py` snapshots `quanta_at_start` BEFORE a non-transport
//     cycle's own charge and anomalous term, but uses POST-cycle quanta for transport.  A
//     mirror that reads `q` after `_anom` on the gate frame disagrees by one cycle's
//     background heating -- invisible in every total, and R7's budget is 1.0 quanta
//     against arrivals at 22.5, so it flips verdicts.
//
// THE PARITY BUCKET COMPARES COUNTS AND MESSAGE MULTISETS, NEVER VERDICTS.  `engine.js`
// already carries the reason in `architectureViolations`: deduping by degree reported 2
// where Python reported 77, "the verdict agreed -- both said illegal -- which is exactly
// why a verdict-only comparison called it agreement."

//: The rules this file dispatches.  DERIVED FROM THE DISPATCHER, never a hand list: a rule
//: that is advertised-but-undispatchable, or dispatchable-but-unadvertised, is impossible
//: rather than merely tested against.  `render.py::BROWSER_SET` is asserted equal to this.
var RULE_FNS = {
  R1: _r1, R2: _r2, R3: _r3, R4: _r4, R4b: _r4b, R5: _r5, R6: _r6, R6b: _r6b,
  R7: _r7, R8: _r8, R11: _r11, R12: _r12, R13: _r13, R14: _r14, R22: _r22
};
//: Checked BY CONSTRUCTION rather than by a per-cycle function, exactly as
//: `qccd/verify/__init__.py` marks them: R17's background term is deposited by `_anom` on
//: every cycle with a duration (and is bit-compared in the pricing bucket), R18 is enforced
//: by `makeModel.jpoint`, which THROWS for a degree the architecture cannot price, and R7c
//: is a program-level check over the whole frame list.
//:
//: R19/R20/R21 join them for the same reason and with the same obligation: they are
//: state-free, they are reported through `geometryViolations` rather than a per-cycle
//: function, and `_report` folds their counts into `by_rule` exactly as it already folds
//: R11's structural half -- so a rule that is advertised here and never counted anywhere
//: would still be caught by the parity bucket's per-rule count comparison.
var RULE_CONSTRUCTED = ['R7c', 'R17', 'R18', 'R19', 'R20', 'R21'];
function mirroredRules() {
  return Object.keys(RULE_FNS).concat(RULE_CONSTRUCTED).sort(_cmpStr);
}

function _v(rule, id, message) { return { rule: rule, instr_id: id, message: message }; }

// ------------------------------------------------------------------------ the rules

function _r1(w) {
  var out = [], i;
  // EVERY over-capacity site, not only the ones this cycle touched.
  for (i = 0; i < w.over.length; i++) {
    var nid = w.over[i];
    out.push(_v('R1', w.id, 'site ' + nid + ' holds ' + w.occ[nid] + ' ions but capacity is ' +
                w.cap[nid] + '; a rebalance must be scheduled explicitly'));
  }
  for (var tn in w.transits) if (own(w.transits, tn)) {
    var node = w.dev.nodes[tn];
    if (!node || node.kind !== 'site') continue;      // a junction holds no ions; R2 governs it
    var ob = w.occBefore[tn] === undefined ? (w.occ[tn] || 0) : w.occBefore[tn];
    var resident = Math.max(ob, w.occ[tn] || 0);
    if (resident + w.transits[tn] > node.cap) {
      out.push(_v('R1', w.id, 'ROADBLOCK: ' + w.transits[tn] + ' ion(s) transit site ' + tn +
                  ', which already holds ' + resident + ' of its ' + node.cap +
                  '; there is no room to pass through and the route must go around or wait'));
    }
  }
  return out;
}

function _r2(w) {
  var out = [], i;
  for (i = 0; i < w.overJ.length; i++) {
    var nid = w.overJ[i];
    out.push(_v('R2', w.id, 'junction ' + nid + ' (degree ' + w.deg(nid) + ') holds ' +
                w.occ[nid] + ' ions'));
  }
  // two ions entering one junction in a cycle is illegal too -- except in a swap-or-stay
  // step, whose crossings are the device's exchange (`_c2lrExchange`)
  var entering = {};
  for (i = 0; i < (_c2lrExchange(w) ? 0 : w.nmv); i++) {
    var m = w.moves[i];
    if (w.deg(m.dst) >= 3) entering[m.dst] = (entering[m.dst] || 0) + 1;
  }
  for (var d in entering) if (own(entering, d)) {
    if (entering[d] > 1) {
      out.push(_v('R2', w.id, entering[d] + ' ions cross junction ' + d + ' in one cycle'));
    }
  }
  return out;
}

// `device_exchange`: is this cycle a C2LR swap-or-stay step, whose routes THIS walk derived
// from the device's matching?  R2's crossing half, R3, R5 and R22 do not judge it -- two
// crystals cross one junction and pass on its two rails by design.  Keyed on `w.c2lr`,
// which `priceFrames` alone sets, so the same exchange written as plain moves is judged.
function _c2lrExchange(w) { return !!(w.c2lr && w.c2lr.exchange); }

function _r3(w) {
  if (_c2lrExchange(w)) return [];
  var use = {}, out = [], i;
  for (i = 0; i < w.nmv; i++) {
    var sid = w.moves[i].seg;
    use[sid] = (use[sid] || 0) + 1;
  }
  for (var s in use) if (own(use, s)) {
    var cap = w.dev.segments[s].cap;
    if (use[s] > cap) {
      out.push(_v('R3', w.id, 'segment ' + s + ' carries ' + use[s] +
                  ' ions but capacity is ' + cap));
    }
  }
  return out;
}

function _r4(w) {
  if (w.type !== 'simd') return [];
  var out = [], declared = false, k;
  for (k in w.classes) if (own(w.classes, k)) { declared = true; break; }
  if (w.cls !== null && w.cls !== undefined && declared && !own(w.classes, w.cls)) {
    out.push(_v('R4', w.id, 'movement class ' + pyRepr(w.cls) +
                ' is not declared by the architecture'));
  }
  if (1 > w.maxSimd) {
    out.push(_v('R4', w.id, 'cycle uses 1 class but the limit is ' + w.maxSimd));
  }
  return out;
}

function _r4b(w) {
  var out = [];
  if (w.type === 'simd') {
    if (w.mode !== 'intra' && w.mode !== 'inter') {
      out.push(_v('R4b', w.id, 'transport cycle has mode ' + pyRepr(w.mode === undefined ? null : w.mode)));
    }
    if ((w.f.pairs && w.f.pairs.length) || w.f.gate) {
      out.push(_v('R4b', w.id, 'a cycle carries both transport and gates: intra- and ' +
                  'inter-trap control pathways are distinct and cannot overlap'));
    }
  }
  // a background cooling (`w.background`): what overlaps it in time and may not
  if (w.background) {
    for (var i = 0; i < w.background.problems.length; i++) out.push(_v('R4b', w.id, w.background.problems[i]));
  }
  return out;
}

function _r5(w) {
  // A TWO-BIT DIRECTION MASK PER SEGMENT.  Bit 0 is a->b, bit 1 is b->a, and an exchange
  // is both bits set -- the same answer a set of (src, dst) string keys gives, at a
  // fraction of the cost.  This runs once per move of every cycle: 648,000 evaluations on
  // the shipped deck programme, where the difference between building a string key and
  // OR-ing an integer is most of the rule pass.  No machine is exempt (R44): two ions trade
  // places only by a swap instruction, never by passing on a rail.
  var dir = w._dir, out = [], i, m, sid;
  for (sid in dir) if (own(dir, sid)) delete dir[sid];
  for (i = 0; i < w.nmv; i++) {
    m = w.moves[i];
    var bit = w.dev.segments[m.seg].a === m.src ? 1 : 2;
    dir[m.seg] = (dir[m.seg] || 0) | bit;
  }
  for (sid in dir) if (own(dir, sid)) {
    if (dir[sid] === 3) {
      out.push(_v('R5', w.id, 'ions exchange positions across segment ' + sid +
                  ' in one step'));
    }
  }
  return out;
}

// `Architecture.can(node, capability)`: False when the node has no zone type, else the
// zone's flag.  Python RAISES when the zone type is not declared -- which is why the
// loader now refuses such a document outright, so this can never be reached with one.
function _can(w, site, capability) {
  var n = w.dev.nodes[site];
  if (!n || n.zone === null || n.zone === undefined) return false;
  var z = w.zoneTypes[n.zone];
  if (!z) return false;
  // a two-ion gate: a zone that gates gates both kinds unless it says `gate2: false`
  if (capability === 'gate2') return !!z.gate && !!(z.gate2 === undefined || z.gate2 === null ? z.gate : z.gate2);
  return !!z[capability];
}

// `CycleView.gate_sites()`: the REPLAYED positions of the operands, then the declared
// `sites`.  Derived from where the ions actually are, not from what the programme claims
// about itself -- a check driven by a claim can be switched off by omitting the claim.
function _gateSites(w) {
  var out = [], i, j, pr = w.f.pairs || [];
  for (i = 0; i < pr.length; i++) {
    for (j = 0; j < 2; j++) {
      var site = w.posBefore[pr[i][j]];
      if (site !== undefined && out.indexOf(site) < 0) out.push(site);
    }
  }
  var sites = w.f.sites || [];
  for (i = 0; i < sites.length; i++) if (out.indexOf(sites[i]) < 0) out.push(sites[i]);
  return out;
}

function _r6(w) {
  var out = [], i, site;
  if (w.type === 'gate') {
    var gs = _gateSites(w);
    for (i = 0; i < gs.length; i++) {
      if (!_can(w, gs[i], 'gate')) {
        var n = w.dev.nodes[gs[i]];
        out.push(_v('R6', w.id, 'gate at ' + gs[i] + ' whose zone type ' +
                    pyRepr(n && n.zone !== undefined ? n.zone : null) + ' has gate=false'));
      }
    }
    // a two-ion gate needs a zone that runs two-ion gates (`gate2`)
    var pr = w.f.pairs || [], seen = [], j, s2;
    for (i = 0; i < pr.length; i++) for (j = 0; j < 2; j++) {
      s2 = w.posBefore[pr[i][j]];
      if (s2 !== undefined && seen.indexOf(s2) < 0) seen.push(s2);
    }
    for (i = 0; i < seen.length; i++) {
      if (_can(w, seen[i], 'gate') && !_can(w, seen[i], 'gate2')) {
        var n2 = w.dev.nodes[seen[i]];
        out.push(_v('R6', w.id, 'two-ion gate at ' + seen[i] + ' whose zone type ' +
                    pyRepr(n2 && n2.zone !== undefined ? n2.zone : null) + ' has gate2=false'));
      }
    }
  } else if (w.type === 'measure' || w.type === 'reset') {
    var ions = w.f.ions || [];
    for (i = 0; i < ions.length; i++) {
      site = w.posBefore[ions[i]];
      if (site === undefined) out.push(_v('R6', w.id, w.type + ' on unplaced ion ' + ions[i]));
      else if (!_can(w, site, 'spam')) {
        out.push(_v('R6', w.id, w.type + ' at ' + site + ': no spam capability'));
      }
    }
  } else if (w.type === 'cool') {
    var cs = (w.f.ions && w.f.ions.length) ? w.f.ions : Object.keys(w.posBefore);
    for (i = 0; i < cs.length; i++) {
      site = w.posBefore[cs[i]];
      if (site === undefined) out.push(_v('R6', w.id, 'cool on unplaced ion ' + cs[i]));
      else if (!_can(w, site, 'cool')) {
        out.push(_v('R6', w.id, 'cool at ' + site + ': no cool capability'));
      }
    }
    // a background cooling only where the machine declares one (`background_cool`)
    if (w.background && w.background.role === 'opens') {
      var un = Object.keys(w.background.sites).filter(function (s) { return !_can(w, s, 'background_cool'); })
                     .sort(_cmpStr);
      if (un.length) {
        out.push(_v('R6', w.id, 'a background cooling in ' + un.slice(0, 4).join(', ') + ': the machine ' +
                    'declares no background cooling there (a zone type\'s `background_cool`)'));
      }
    }
  }
  return out;
}

function _r6b(w) {
  if (w.type !== 'gate') return [];
  var out = [], declared = (w.f.sites || []).slice(), pr = w.f.pairs || [];
  for (var i = 0; i < pr.length; i++) {
    var a = pr[i][0], b = pr[i][1];
    var sa = w.posBefore[a], sb = w.posBefore[b];
    if (sa === undefined || sb === undefined) {
      out.push(_v('R6b', w.id, 'gate on unplaced ion(s) ' + a + ', ' + b));
      continue;
    }
    if (sa !== sb) {
      out.push(_v('R6b', w.id, '2Q gate on ' + a + '@' + sa + ' and ' + b + '@' + sb +
                  ': not co-located'));
    } else if (declared.length && declared.indexOf(sa) < 0) {
      var uniq = [];
      for (var d = 0; d < declared.length; d++) if (uniq.indexOf(declared[d]) < 0) uniq.push(declared[d]);
      out.push(_v('R6b', w.id, 'gate on ' + a + ',' + b + ' happens at ' + sa +
                  ' but the instruction declares ' + pyRepr(uniq.slice().sort(_cmpStr))));
    }
  }
  return out;
}

function _r7(w) {
  if (w.type !== 'gate') return [];
  var out = [], budget = w.gateBudget, pr = w.f.pairs || [];
  for (var i = 0; i < pr.length; i++) {
    for (var j = 0; j < 2; j++) {
      var ion = pr[i][j], n = w.quanta[ion] || 0.0;
      if (n > budget) {
        out.push(_v('R7', w.id, 'ion ' + ion + ' enters a 2Q gate at n-bar=' +
                    _q(n, 3).toFixed(3) + ' > ' + _pyFloatRepr(budget) +
                    '; a cooling operation must precede it'));
      }
    }
  }
  return out;
}

function _r8(w) {
  var out = [], ion, i;
  // THE ION SET may not change outside load/unload.  `w.posBefore` is SPARSE on a
  // transport cycle -- it holds only the ions that moved, because copying every ion's
  // position once per cycle is 648k property copies on the shipped deck programme and
  // buys nothing: no cycle can REMOVE an ion, so "lost" is empty by construction and
  // "new" is exactly the set `priceFrames` saw a move introduce.
  if (w.added && w.added.length) {
    out.push(_v('R8', w.id, 'ion set changed outside load/unload (lost ' + pyRepr([]) +
                ', new ' + pyRepr(w.added.slice().sort(_cmpStr).slice(0, 5)) + ')'));
  }
  var once = {};
  for (i = 0; i < w.participants.length; i++) {
    var p = w.participants[i];
    once[p] = (once[p] || 0) + 1;
  }
  for (ion in once) if (own(once, ion)) {
    // a swap's pairs are counted as a transport's participants: an ion in two pairs of one
    // swap would stand in two places of its chain at once
    if (once[ion] > 1 && w.type === 'swap') {
      out.push(_v('R8', w.id, 'ion ' + ion + ' is in ' + once[ion] + ' pairs of one swap'));
    } else if (once[ion] > 1) {
      out.push(_v('R8', w.id, 'ion ' + ion + ' is a participant ' + once[ion] +
                  ' times in one cycle; the ion->site map would not be a function'));
    }
  }
  // the declared origin is the FIRST resolved hop's source, not the last: a participant
  // whose route crosses several segments produces several moves and the intermediate
  // nodes are not where the ion started
  var origin = {};
  for (i = 0; i < w.nmv; i++) {
    if (!own(origin, w.moves[i].ion)) origin[w.moves[i].ion] = w.moves[i].src;
  }
  for (ion in w.posBefore) if (own(w.posBefore, ion)) {
    var was = w.posBefore[ion], now = w.pos[ion];
    if (was === undefined) continue;      // introduced this cycle; not in `pos_before`
    if (now === was) continue;
    if (!own(origin, ion)) {
      out.push(_v('R8', w.id, 'ion ' + ion + ' moved ' + was + ' -> ' + now +
                  ' with no participant'));
    } else if (origin[ion] !== was) {
      out.push(_v('R8', w.id, 'ion ' + ion + ' declared from ' + origin[ion] +
                  ' but was at ' + was));
    }
  }
  return out;
}

function _r11(w) {
  var perLoop = {}, out = [], i;
  for (i = 0; i < w.nmv; i++) {
    var m = w.moves[i], loop = w.dev.segments[m.seg].loop;
    if (loop === null || loop === undefined) continue;
    var seq = w.dev.loops[loop].nodes, k = seq.length;
    var idx = w.loopIdx[loop] || (w.loopIdx[loop] = _indexOfSeq(seq));
    var delta = ((idx[m.dst] - idx[m.src]) % k + k) % k;
    (perLoop[loop] || (perLoop[loop] = {}))[delta] = true;
  }
  for (var lid in perLoop) if (own(perLoop, lid)) {
    var deltas = Object.keys(perLoop[lid]).map(Number).sort(_cmpNum);
    if (deltas.length > 1) {
      out.push(_v('R11', w.id, 'ions move along loop ' + lid + ' by ' + pyRepr(deltas) +
                  ' in one cycle; shuttling is unidirectional per path'));
    }
  }
  return out;
}
function _indexOfSeq(seq) {
  var idx = {};
  for (var i = 0; i < seq.length; i++) idx[seq[i]] = i;
  return idx;
}

function _r12(w) {
  if (w.type !== 'gate') return [];
  var per = {}, out = [], pr = w.f.pairs || [];
  for (var i = 0; i < pr.length; i++) {
    var site = w.posBefore[pr[i][0]];
    if (site !== undefined) per[site] = (per[site] || 0) + 1;
  }
  for (var s in per) if (own(per, s)) {
    if (per[s] > 1) {
      out.push(_v('R12', w.id, per[s] + ' gates in trap ' + s +
                  ' in one cycle; intra-trap parallelism is 1'));
    }
  }
  return out;
}

function _r13(w) {
  if (w.type !== 'gate') return [];
  var out = [], gs = _gateSites(w), seen = {};
  for (var i = 0; i < gs.length; i++) {
    if (own(seen, gs[i])) continue;
    seen[gs[i]] = true;
    var occ = w.occBefore[gs[i]] === undefined ? (w.occ[gs[i]] || 0) : w.occBefore[gs[i]];
    if (occ > w.chainLimit) {
      out.push(_v('R13', w.id, '2Q gate in a chain of ' + occ + ' ions at ' + gs[i] +
                  '; gate time degrades sharply above ~' + w.chainLimit));
    }
  }
  return out;
}

// `r14_split_at_edge`: an ion splits out of its chain only from the end facing the rail it
// leaves by, read from the chain order the pricing walk keeps (`w.chain`).
function _r14(w) {
  var out = [], inside = w.chain ? w.chain.inside : null, seen = {};
  if (!inside) return out;
  for (var i = 0; i < w.nmv; i++) {
    var m = w.moves[i];
    if (m.entails.indexOf('split') < 0 || !own(inside, m.ion) || own(seen, m.ion)) continue;
    seen[m.ion] = true;
    out.push(_v('R14', w.id, 'ion ' + m.ion + ' splits from inside its chain at ' + m.src +
                ': an ion stands between it and the end it leaves by, and no swap brought it there'));
  }
  return out;
}

// `loop_node_set(dev)`, cached on the window: the device cannot change inside one
// `evaluate`, and rebuilding the set once per cycle is 3,861 walks of every loop on the
// shipped deck programme for an answer that never moves.
function _onLoopSet(w) {
  var s = w._onLoop;
  if (s) return s;
  s = w._onLoop = {};
  for (var lid in w.dev.loops) if (own(w.dev.loops, lid)) {
    var ns = w.dev.loops[lid].nodes;
    for (var i = 0; i < ns.length; i++) s[ns[i]] = true;
  }
  return s;
}

// `rails_to_loop(dev, on_loop, node)` for every node at once, cached on the window like
// `_onLoopSet`: node id -> how many rails join it to a node on a named path.  Only nodes
// OFF every path are counted, which are the only ones `_hopLabel` asks about.  A spur's
// off-path end has exactly one; a chord between two path nodes has two and is no spur.
function _loopRails(w) {
  var r = w._loopRails;
  if (r) return r;
  var on = _onLoopSet(w), segs = w.dev.segments;
  r = w._loopRails = {};
  for (var sid in segs) if (own(segs, sid)) {
    var s = segs[sid], ia = own(on, s.a), ib = own(on, s.b);
    if (ia && !ib) r[s.b] = (r[s.b] || 0) + 1;
    else if (ib && !ia) r[s.a] = (r[s.a] || 0) + 1;
  }
  return r;
}

//: `HOP_ANGLE_TIE`: see `rules.py`.  V8's `Math.atan2` is its own fdlibm port, not the
//: libm Python and OCaml call, so an angle at exactly x.5 degrees must not be decided by
//: the last bit.
var HOP_ANGLE_TIE = 1e-9;

// `direction_label(dx, dy)`: `+x`, `-y` or `0` along an axis, `+x+y@30` off one -- the
// angle in whole degrees counter-clockwise from +x, in [0, 360), rounded `floor(x + 0.5)`
// after the tie nudge.  Python's `% 360` on a floor that can reach 360 is the `>= 360`.
function _directionLabel(dx, dy, dz) {
  // a hop up or down a riser is `+z` / `-z`; see `rules.py::direction_label`
  if (dz !== undefined && (dz > RAIL_EPS || dz < -RAIL_EPS)) {
    var flat = _directionLabel(dx, dy);
    return (dz > 0.0 ? '+z' : '-z') + (flat === '0' ? '' : flat);
  }
  var sx = dx > RAIL_EPS ? '+x' : dx < -RAIL_EPS ? '-x' : '';
  var sy = dy > RAIL_EPS ? '+y' : dy < -RAIL_EPS ? '-y' : '';
  if (!sx || !sy) return (sx + sy) || '0';
  var deg = Math.atan2(dy, dx) * RAD_TO_DEG;
  if (deg < 0.0) deg += 360.0;
  var r = Math.floor(deg + 0.5 + HOP_ANGLE_TIE);
  if (r >= 360) r -= 360;
  return sx + sy + '@' + r;
}

// `hop_label(dev, on_loop, src, dst, seg)`: a named path gives `L0:+1`, a rail that leaves
// a path for a dead end gives `spur:inward` / `spur:outward`, and everything else falls
// back to the lab-frame direction.  The fall-through order is Python's and is load-bearing:
// a segment that NAMES a loop it is not actually on skips the spur branch entirely, and a
// chord (an off-path trap with two rails to the path) skips it too.
function _layersW(w) {
  if (w._lay === undefined) w._lay = layersOf(w.dev);
  return w._lay;
}
function _hopLabel(w, m) {
  var dev = w.dev, seg = dev.segments[m.seg];
  // A riser first: a hop between two layers is `+z` or `-z` whatever stands at its ends,
  // and is never a dock (`rules.py::hop_label`).
  var lay = _layersW(w);
  if (lay && lay.of[m.src] !== lay.of[m.dst]) {
    var pa = dev.nodes[m.src].pos, pb = dev.nodes[m.dst].pos;
    return _directionLabel(Number(unbox(pb[0])) - Number(unbox(pa[0])),
                           Number(unbox(pb[1])) - Number(unbox(pa[1])),
                           Number(unbox(pb[2])) - Number(unbox(pa[2])));
  }
  var loop = seg.loop === undefined ? null : seg.loop;
  // CLOSED loops only -- see `rules.py::hop_label`.  A rotation is one waveform whose ions
  // move in different lab-frame directions; an open path's step is a plain translation, and
  // two parallel rails shifted the same way are one waveform.
  if (loop !== null && own(dev.loops, loop) && dev.loops[loop].closed) {
    var seq = dev.loops[loop].nodes;
    var idx = w.loopIdx[loop] || (w.loopIdx[loop] = _indexOfSeq(seq));
    if (own(idx, m.src) && own(idx, m.dst)) {
      var k = seq.length, d = ((idx[m.dst] - idx[m.src]) % k + k) % k;
      if (d > Math.floor(k / 2)) d -= k;
      return loop + ':' + (d < 0 ? '-' : '+') + Math.abs(d);
    }
  }
  var on = _onLoopSet(w);
  if (loop === null && own(on, m.src) !== own(on, m.dst) &&
      _loopRails(w)[own(on, m.src) ? m.dst : m.src] === 1) {
    return own(on, m.src) ? 'spur:inward' : 'spur:outward';
  }
  var a = _xyOf(dev.nodes[m.src].pos), b = _xyOf(dev.nodes[m.dst].pos);
  return _directionLabel(b[0] - a[0], b[1] - a[1]);
}

// `rules.enters_bend(dev, src, dst, seg)`: is this hop the rail INTO a bend of the CLOSED
// loop it runs along?  A bend is passed inside one slot move, never stopped on, so the move
// round a junction corner is slot -> bend -> slot, and its motion is one step along the loop
// like a straight hop's.  No design before junction corners has a bend, so this is false on
// every one of them and R22 reads them exactly as before.
function _entersBend(w, m) {
  var bends = w._bends || (w._bends = bendsOf(w.dev));
  if (!own(bends, m.dst)) return false;
  var seg = w.dev.segments[m.seg], loop = seg.loop === undefined ? null : seg.loop;
  if (loop === null || !own(w.dev.loops, loop) || !w.dev.loops[loop].closed) return false;
  var idx = w.loopIdx[loop] || (w.loopIdx[loop] = _indexOfSeq(w.dev.loops[loop].nodes));
  return own(idx, m.dst) && own(idx, m.src);
}

// R22: one transport cycle is one waveform.
//
// ONE PASS OVER THE MOVES, not one per ion.  `motion_signature(v, ion)` re-scans every
// move of the cycle for each ion, which is O(ions x moves) -- fine for the oracle, fatal
// here: a 144-ion rotation is 20,736 label computations per cycle and the shipped deck
// programme has 3,861 of them.  Grouping the hops by ion in a single walk gives the SAME
// per-ion hop list in the SAME order, because Python's list comprehension preserves move
// order and filters by ion.
function _r22(w) {
  if (w.type !== 'simd' || !w.nmv || w.directControl) return [];
  if (_c2lrExchange(w)) return [];        // one waveform by construction; see `_c2lrExchange`
  var ions = [], hops = {}, i, ion;
  for (i = 0; i < w.nmv; i++) {
    ion = w.moves[i].ion;
    if (!own(hops, ion)) { hops[ion] = []; ions.push(ion); }
    hops[ion].push(i);
  }
  if (ions.length <= 1) return [];
  var cls = w.cls || 'shuttle', seen = {}, sigs = [], sigOf = {};
  for (i = 0; i < ions.length; i++) {
    var idxs = hops[ions[i]], labels = [];
    for (var j = 0; j < idxs.length; j++) {
      // the rail INTO a bend adds no label (`motion_signature`): a slot move round a junction
      // corner is one step along the loop, labelled by the rail out of the bend
      if (!_entersBend(w, w.moves[idxs[j]])) labels.push(_hopLabel(w, w.moves[idxs[j]]));
    }
    var sig = cls + ' ' + labels.join(',');
    sigOf[ions[i]] = sig;
    if (!own(seen, sig)) { seen[sig] = true; sigs.push(sig); }
  }
  // EACH LAYER HAS A BROADCAST OF ITS OWN (`rules.py::r22_uniform_motion`): one cycle is
  // one waveform PER LAYER, and an ion on a riser is in both of its layers' cycles.
  var lay = _layersW(w);
  if (lay && lay.n > 1) {
    var movers = {}, order = [], out = [], k;
    for (i = 0; i < w.nmv; i++) {
      var mv = w.moves[i], ls = [lay.of[mv.src]];
      if (lay.of[mv.dst] !== lay.of[mv.src]) ls.push(lay.of[mv.dst]);
      for (k = 0; k < ls.length; k++) {
        if (!own(movers, ls[k])) { movers[ls[k]] = []; order.push(ls[k]); }
        if (movers[ls[k]].indexOf(mv.ion) < 0) movers[ls[k]].push(mv.ion);
      }
    }
    order.sort(_cmpNum);
    for (k = 0; k < order.length; k++) {
      var mine = movers[order[k]], ss = {}, sl = [];
      for (i = 0; i < mine.length; i++) {
        if (!own(ss, sigOf[mine[i]])) { ss[sigOf[mine[i]]] = true; sl.push(sigOf[mine[i]]); }
      }
      if (sl.length <= 1) continue;
      sl.sort(_cmpStr);
      out.push(_v('R22', w.id, 'in layer ' + layerName(order[k]) + ', ' + mine.length +
                  ' ions move in ' + sl.length + ' different ways in one cycle (' + sl[0] +
                  ' and ' + sl[1] + '); one cycle is one waveform a layer, so unlike ' +
                  'motions in one layer need ' + sl.length + ' cycles'));
    }
    return out;
  }
  if (sigs.length <= 1) return [];
  sigs.sort(_cmpStr);
  return [_v('R22', w.id, ions.length + ' ions move in ' + sigs.length +
             ' different ways in one cycle (' + sigs[0] + ' and ' + sigs[1] +
             '); one cycle is one waveform, so unlike motions need ' + sigs.length +
             ' cycles')];
}

// ------------------------------------------------------------------ the cycle window
//
// ONE object, REUSED across cycles.  Retaining it is a bug -- say so here rather than in a
// comment nobody reads at the call site.  Materialising 3,860 real snapshots is what makes
// Python's own rule pass cost 3.4 s; this pass is measured at ~22 ms on the same programme,
// which is 8-14% of the pricing walk that already runs inside the existing 180 ms debounce.
function _controlModel(ctx) {
  var c = (ctx.state && ctx.state.control) || ctx.control || {};
  return own(c, 'model') ? _pyStrOf(c.model) : 'simd_classes';
}

function _makeChecker(dev, loops, classes, ctx) {
  ctx = ctx || {};
  var cap = {}, nid;
  for (nid in dev.nodes) if (own(dev.nodes, nid)) cap[nid] = dev.nodes[nid].cap;
  var w = {
    dev: dev, loops: loops || {}, classes: classes || {}, cap: cap,
    zoneTypes: ctx.zone_types || {},
    maxSimd: ctx.max_simd === undefined ? 1 : Math.trunc(Number(ctx.max_simd)),
    gateBudget: ctx.gate_threshold === undefined || ctx.gate_threshold === null ||
                !(Number(ctx.gate_threshold) > 0) ? Infinity : Number(ctx.gate_threshold),
    chainLimit: ctx.chain_limit === undefined ? 15 : Math.trunc(Number(ctx.chain_limit)),
    // R22 is about BROADCAST control, so a directly-addressed plane opts out of it
    // entirely -- `str(arch.control.get("model", "simd_classes")) == "direct"`, with the
    // MISSING key defaulting to `simd_classes` and an explicit null stringifying to
    // "None", which is not "direct" either.
    directControl: _controlModel(ctx) === 'direct',
    loopIdx: {}, id: 0, type: null, cls: null, mode: null, f: null,
    // `moves` is a POOL: `nmv` says how much of it this cycle uses, and the entries are
    // overwritten rather than reallocated.  The shipped deck programme resolves 648,000
    // moves, and one object literal each was measured as the single largest cost in the
    // whole rule pass -- larger than any rule.  Every rule reads `w.nmv`, never
    // `w.moves.length`, and a rule that read the length would silently judge the previous
    // cycle's tail as well.
    moves: [], nmv: 0,
    participants: [], posBefore: {}, pos: {}, occBefore: {}, occ: {},
    quanta: {}, transits: {}, over: [], overJ: [], deg: null, added: [],
    // scratch, REUSED across cycles.  One object per rule per cycle is what a
    // 3,861-cycle programme cannot afford; retaining any of it is a bug.
    _dir: {},
    // `loop_node_set(dev)`, built on first use and then constant: the device cannot
    // change inside one `evaluate`, so R22 walks the loops once rather than per cycle.
    _onLoop: null,
    // `rails_to_loop` per off-path node, built on first use for the same reason
    _loopRails: null,
    // the device's bends (`bendsOf`), for R22's `enters_bend`; built on first use
    _bends: null,
    // on a C2LR device, what this cycle did to the legs (set by `priceFrames`), and the
    // forms the rule set allows (`c2lr_forms`; `c2lr-demonstrated` allows the diagonals)
    c2lr: null, c2lrForms: ctx.c2lr_forms || null
  };
  var violations = [], byRule = {}, only = ctx.rules || null;
  var table = {}, r0;
  for (r0 in RULE_FNS) if (own(RULE_FNS, r0)) table[r0] = RULE_FNS[r0];
  // C2LR's rules judge one kind of device and are dispatched only there
  if (ctx._c2lr && ctx._c2lr.on) {
    for (r0 in C2LR_RULE_FNS) if (own(C2LR_RULE_FNS, r0)) table[r0] = C2LR_RULE_FNS[r0];
  }
  var names = Object.keys(table);
  if (only) names = names.filter(function (r) { return only.indexOf(r) >= 0; });
  return {
    window: w,
    violations: violations,
    byRule: byRule,
    judge: function () {
      for (var i = 0; i < names.length; i++) {
        var vs = table[names[i]](w);
        for (var j = 0; j < vs.length; j++) {
          violations.push(vs[j]);
          byRule[vs[j].rule] = (byRule[vs[j].rule] || 0) + 1;
        }
      }
    }
  };
}

//: A guard, not a degradation.  Every per-cycle structure above is O(moves) with hoisted
//: indexes, but a from-scratch device is the point of this tool and nothing bounds its
//: size.  Above this cycle x move product the pass REFUSES -- in the same voice as
//: "price unavailable" -- rather than quietly running for a minute.
var RULE_WORK_CAP = 40000000;

function evaluate(dev, frames, loops, model, classes, ctx) {
  ctx = ctx || {};
  // the device's C2LR context is the model's, so the rules and the price read one lattice
  if (ctx._c2lr === undefined) {
    ctx = _shallow(ctx);
    ctx._c2lr = model._c2lr || null;
  }
  var chk = _makeChecker(dev, loops, classes, ctx);
  var w = chk.window;
  w.deg = function (n) { return deg(model, n); };
  var priced;
  try {
    priced = priceFrames(frames, loops, model, classes, { onCycle: chk.judge, window: w,
                                                          workCap: RULE_WORK_CAP });
  } catch (err) {
    return { price: null, rules: _report(chk, frames, null, ctx, err.message) };
  }
  return { price: priced, rules: _report(chk, frames, priced, ctx, null) };
}

function checkFrames(dev, frames, loops, model, classes, ctx) {
  return evaluate(dev, frames, loops, model, classes, ctx).rules;
}

// R7c is PROGRAM-LEVEL, not per-cycle: gates anywhere and no cool anywhere.  The rule that
// catches "the designer deleted the cooling".
function _r7c(frames, priced, modelsHeating) {
  if (!modelsHeating) return [];
  var pairs = 0, cools = 0;
  for (var i = 0; i < frames.length; i++) {
    if (frames[i].type === 'gate') pairs += (frames[i].pairs || []).length;
    if (frames[i].type === 'cool') cools++;
  }
  if (!pairs || cools) return [];
  return [_v('R7c', -1, pairs + ' two-qubit gates and no cooling operation anywhere; ' +
             'peak n-bar reaches ' + _q(priced ? priced.peak : 0, 1).toFixed(1) + ' quanta')];
}

function _report(chk, frames, priced, ctx, fatal) {
  var byRule = {}, k;
  for (k in chk.byRule) if (own(chk.byRule, k)) byRule[k] = chk.byRule[k];
  var violations = chk.violations.slice();
  var checked = mirroredRules(), skipped = {}, partial = {}, vacuous = {};

  // R7c, then R11's structural half -- which `RuleReport.by_rule()` counts under R11
  // alongside the per-cycle half, so the mirror must add it in the same bucket or the
  // count is short by exactly the number of unpriceable junctions.
  if (ctx.state) {
    var av = architectureViolations(ctx.state);
    for (var a = 0; a < av.length; a++) {
      violations.push(_v('R11', -1, av[a].message));
      byRule.R11 = (byRule.R11 || 0) + 1;
    }
    // ...and R19/R20/R21, which `verify()` extends the report with in exactly the same
    // place and with the same instruction id of -1: they belong to the DRAWING, not to
    // any one cycle.  Each keeps its own bucket, unlike R11's two halves.
    var gv = geometryViolations(ctx.state);
    for (var g = 0; g < gv.length; g++) {
      violations.push(_v(gv[g].rule, -1, gv[g].message));
      byRule[gv[g].rule] = (byRule[gv[g].rule] || 0) + 1;
    }
  }
  var r7c = _r7c(frames, priced, ctx.models_heating !== false);
  for (var c = 0; c < r7c.length; c++) {
    violations.push(r7c[c]);
    byRule.R7c = (byRule.R7c || 0) + 1;
  }
  // C2LR's rules, on a C2LR device only: checked there, C10 from the document, C8 recorded
  // from the primitive -- `verify()`'s own treatment, in the same words
  var notes = {};
  if (ctx._c2lr && ctx._c2lr.on) {
    checked = checked.concat(mirroredC2LRRules()).sort(_cmpStr);
    var c10 = c2lrDocumentViolations(ctx._c2lr);
    for (var c1i = 0; c1i < c10.length; c1i++) {
      violations.push(c10[c1i]);
      byRule.C10 = (byRule.C10 || 0) + 1;
    }
    var sos = ctx.state && ctx.state.primitives && ctx.state.primitives.scalars
      ? ctx.state.primitives.scalars.swap_or_stay : null;
    var com = sos && own(sos, 'com_mhz') ? sos.com_mhz : null;
    if (com === null || com === undefined) {
      skipped.C8 = "the machine's swap_or_stay primitive records no COM frequency";
    } else {
      partial.C8 = 'recorded, not decided: the primitive holds the COM mode at ' +
                   _pyFloatRepr(num(com)) + ' MHz during a shift';
    }
    if (priced && priced.assumed && priced.assumed.length) notes.assumed = priced.assumed.slice();
  }
  if (ctx.models_heating === false) {
    skipped.R7c = 'cooling legality is only meaningful once heating is modelled';
    skipped.R17 = 'this cost model does not model elapsed time';
    checked = checked.filter(function (r) { return r !== 'R7c' && r !== 'R17'; });
  }

  // WHAT THIS PAGE CANNOT CHECK, enumerated with its reason.  Silence is not acceptable
  // and neither is a green tick: an un-run rule is a THIRD state.
  skipped.R4d = 'the channel-membership map has to be rebuilt from the edited wiring; ' +
                'the browser does not decide which channel drives which site, so R4d is checked when the page is built';
  skipped.R7b = 'no architecture declares a per-zone duty-cycle budget, so there is ' +
                'nothing to check anywhere -- the checker cannot decide R7b either';
  skipped.R9 = "the programme's cost and step claims describe the machine this page was " +
               'built for, not this one; after an edit the only honest verdict is "not ' +
               'applicable"';
  skipped.R10 = 'needs the source circuit: the proved checker holds the programme to its ' +
                'certificate, and the tableau composes its pulses back into that circuit; ' +
                'the page carries no circuit, only compiled output';
  skipped.R23 = 'whether an ion rests on a junction is judged against the room off the ' +
                'junctions, counted as the compiler counts it, and the loops the programme ' +
                'rotates; that is not carried into the browser yet, so R23 is checked when the page is built';
  skipped.R16 = 'gate error against n-bar is not computed in the browser, so R16 is ' +
                'checked when the page is built';
  partial.R15 = 'quanta are composed additively here, which R15 says is an upper bound; ' +
                'the interference term needs a secular-phase model the corpus does not supply';
  vacuous['R4-concurrency'] = 'no instruction carries t0/t1, so nothing overlaps in time ' +
                              'and the concurrency half of R4 judged nothing';

  var failed = {}, i;
  for (i = 0; i < violations.length; i++) failed[violations[i].rule] = true;
  var failedList = Object.keys(failed).sort(_cmpStr);
  var passed = checked.filter(function (r) { return !own(failed, r) && !own(skipped, r); });
  return {
    passed: passed, failed: failedList, partial: partial, skipped: skipped,
    violations: violations.length, by_rule: byRule, messages: violations,
    checked: checked.slice(), vacuous: vacuous, scope: 'browser',
    warnings: priced ? (priced.warnings || []) : [],
    fatal: fatal, notes: notes
  };
}

// The zone types the sites actually carry.  The UI must refuse to price while this is not
// a subset of the declared `zone_types`: `Architecture.can` RAISES there rather than
// returning False, so R6 cannot run at all -- and "0 violations" for a check that never
// executed is exactly the claim this project forbids.
function zonesInUse(dev) {
  var set = {}, out = [];
  if (!dev) return out;
  for (var nid in dev.nodes) if (own(dev.nodes, nid)) {
    var z = dev.nodes[nid].zone;
    if (z !== null && z !== undefined && !own(set, z)) { set[z] = true; out.push(z); }
  }
  return out.sort(_cmpStr);
}

// =====================================================================================
// 13. FROM-SCRATCH GEOMETRY -- blaming the right statement, and exploding to explicit
// =====================================================================================

// WHICH STATEMENT DID THE USER GET WRONG?
//
// Every builder refusal lands at the SEED's index: `d.site("0S", ...)` succeeds silently
// and the `ValidationError` arrives at `blank_device` with a schema path
// (`$.geometry.nodes[0].id`).  A design tool cannot highlight the offending gesture from
// that, and no better MESSAGE fixes it -- the information is simply not there.
//
// Re-running `applyProgram(GEOM.slice(0, k+1) ++ [SEED])` for increasing `k` and reporting
// the first `k` at which the seal starts failing gives the statement that actually caused
// it, at the cost of one replay per statement on a graph a human drew.  It runs only when
// something is already broken.
function buildProblems(calls) {
  var full = applyProgram(calls);
  if (!full.error) return [];
  var seedAt = -1, i;
  for (i = 0; i < calls.length; i++) {
    if (_kindOf((calls[i] || {}).method) === 'seed') seedAt = i;
  }
  var err = full.error;
  var blamed = err.index;
  // a refusal that already lands on a BUILD statement is its own blame
  if (seedAt >= 0 && err.index === seedAt) {
    var seed = calls[seedAt];
    for (i = 0; i < seedAt; i++) {
      if (_kindOf((calls[i] || {}).method) !== 'build') continue;
      var prefix = calls.slice(0, i + 1).concat([seed]);
      var r = applyProgram(prefix);
      if (r.error) { blamed = i; break; }
    }
  }
  return [{ i: blamed, code: err.code, method: (calls[blamed] || {}).method || err.method,
            message: err.message, at_seed: err.index }];
}

// `qccd/arch/listing.py::_emit_geometry`'s EXPLICIT branch, as call records.
//
// This is what makes the eleven rebuild-only geometry fields -- a site's zone and labels,
// a segment's capacity, loop and labels, and all five loop fields -- editable in place
// with ZERO new verbs: the device becomes `DeviceBuilder` + every `d.site`/`d.junction` +
// every `d.segment` + every `d.loop` + a seal, and each of those fields is then one
// statement to rewrite.  Four new verbs would have been four methods x two
// implementations x a listing emitter x a parity bucket each, and would have weakened the
// invariant that makes "advertised implies dispatchable" true by construction.
//
// IRREVERSIBLE, and the caller must say so: after this the device no longer reproduces
// from its generator (`Device.reproducible_from_generator()` is False forever) and
// `to_json(expanded=False)` writes the expanded form from then on.
function explicitStatements(dev, opts) {
  opts = opts || {};
  var out = [], nid, sid, lid;
  out.push({ method: 'DeviceBuilder', args: [dev.generator], kwargs: _deep(dev.params) });
  for (nid in dev.nodes) if (own(dev.nodes, nid)) {
    var n = dev.nodes[nid], kw = {};
    if (n.zone !== null && n.zone !== undefined) kw.zone = n.zone;
    if (n.labels && n.labels.length) kw.labels = n.labels.slice();
    if (n.capacity_explicit) kw.capacity = Math.trunc(n.cap);
    out.push({ method: n.kind === 'site' ? 'd.site' : 'd.junction',
               args: [nid].concat(n.pos.map(function (c) { return new PyFloat(unbox(c)); })),
               kwargs: kw });
  }
  for (sid in dev.segments) if (own(dev.segments, sid)) {
    var sg = dev.segments[sid], skw = {};
    if (sg.loop) skw.loop = sg.loop;
    if (sg.labels && sg.labels.length) skw.labels = sg.labels.slice();
    if (Number(unbox(sg.length)) !== 1.0) skw.length = new PyFloat(unbox(sg.length));
    if (Math.trunc(sg.cap) !== 1) skw.capacity = Math.trunc(sg.cap);
    out.push({ method: 'd.segment', args: [sid, sg.a, sg.b], kwargs: skw });
  }
  for (lid in dev.loops) if (own(dev.loops, lid)) {
    var lp = dev.loops[lid];
    out.push({ method: 'd.loop', args: [lid, lp.nodes.slice()],
               kwargs: { closed: !!lp.closed, kind: lp.kind,
                         note: lp.note === undefined ? null : lp.note } });
  }
  out.push({ method: opts.template ? 'from_device' : 'blank_device', args: [],
             kwargs: { name: opts.name === undefined ? 'custom' : String(opts.name),
                       template: opts.template === undefined ? null : opts.template } });
  return out;
}

// ======================================================== COMPONENT VARIANTS
//
// The browser half of `qccd/arch/variants.py`.  It is deliberately the dumbest code in
// this file: it indexes an array, deep-copies, and performs exactly three operations --
//
//     mul    x = coefficient * value        one IEEE multiply
//     set    x = value                      substitution, no arithmetic
//     text   s = prefix + String(v) + suffix
//
// -- because everything that decides the SHAPE of a component (which records exist, what
// their local ids are, what a loop's walk is) was computed by Python across an enumerated
// grid and interned into `pool`.  Nothing here re-implements a factory, and there is no
// arithmetic for a mirror to get wrong: `*` is a single correctly-rounded IEEE operation
// specified identically in CPython and V8, which is exactly the property `cos`/`sin` did
// not have when a 1-ulp difference flipped a segment's bow.
//
// It lives in engine.js rather than editor.js on purpose: `tests/parity.mjs` imports this
// file directly, and `test_the_page_inlines_this_exact_engine` proves these bytes are the
// page's bytes -- so the differential harness runs against the shipped resolver with no
// DOM anywhere.
function _vPathGet(o, path) {
  for (var i = 0; i < path.length; i++) o = o[path[i]];
  return o;
}
function _vPathSet(o, path, v) {
  for (var i = 0; i < path.length - 1; i++) o = o[path[i]];
  o[path[path.length - 1]] = v;
}
function _vClone(x) { return JSON.parse(JSON.stringify(x)); }

// Mixed radix over `dims`, in the order Python declared them -- the same order
// `variants._row` walks, which is what keeps the two indexings from transposing.
function variantRow(vb, sel) {
  var ix = 0, i, j;
  if (!vb || !vb.grid) return null;
  for (i = 0; i < vb.dims.length; i++) {
    var d = vb.dims[i], vals = d.values, at = -1;
    var v = (sel && sel[d.param] !== undefined && sel[d.param] !== null)
      ? sel[d.param] : vals[0];
    for (j = 0; j < vals.length; j++) if (vals[j] === v) { at = j; break; }
    if (at < 0) return null;
    ix = ix * vals.length + at;
  }
  return vb.grid[ix] || null;
}

function _vApply(obj, slots, values) {
  if (!slots) return;
  for (var i = 0; i < slots.length; i++) {
    var s = slots[i], p = s[0], path = s[1], op = s[2];
    if (!values || values[p] === undefined || values[p] === null) continue;
    var v = values[p];
    if (op === 'mul') _vPathSet(obj, path, _vPathGet(obj, path) * v);
    else if (op === 'set') _vPathSet(obj, path, v);
    else if (op === 'text') _vPathSet(obj, path, s[3][0] + String(v) + s[3][1]);
    else throw new EngineError('unknown component slot op ' + JSON.stringify(op));
  }
}

// `{records, pins, requires, blurb}` -- the same four keys `variants.resolve` returns.
function resolveVariant(vb, sel, slots) {
  var row = variantRow(vb, sel);
  if (!row) throw new EngineError('no such component variant: ' + JSON.stringify(sel));
  var plan = row[0], i;
  var spec = { records: [],
               pins: _vClone(vb.pins_pool[row[1]]),
               requires: _vClone(vb.req_pool[row[2]]),
               blurb: vb.blurbs[row[3]] };
  for (i = 0; i < plan.length; i++) {
    // A DEEP COPY PER RECORD. The pool is shared across every variant and every
    // instance; mutating it in place would make one component's pitch change another's.
    var rec = _vClone(vb.pool[plan[i]]);
    _vApply(rec, vb.slotsets[vb.poolslots[plan[i]]], slots);
    spec.records.push(rec);
  }
  _vApply(spec, vb.topslots, slots);
  return spec;
}

// WHAT THE PAGE MAY DRAW, decided from shipped numbers rather than a bound retyped here.
// `computeLayout` throws above COORD_MAX, and `renderPalette` is not inside `paint()`'s
// try/catch -- so an unrefused value does not merely draw badly, it aborts the rest of
// the bar and keeps doing so, because the offending value persists.
var VARIANT_MIN_GAP = 1e-6;
function variantGuard(vb, sel, slots) {
  var row = variantRow(vb, sel);
  if (!row) {
    return { code: 'no_variant',
             message: 'no such variant: ' + JSON.stringify(sel || {}) };
  }
  var bounds = row[4] || {}, constmax = row[5] || 0, p;
  if (Math.abs(constmax) > COORD_MAX) {
    return { code: 'out_of_range',
             message: 'this variant is already ' + constmax + ' across, past the '
                    + COORD_MAX + ' the layout can measure' };
  }
  for (p in bounds) {
    if (!Object.prototype.hasOwnProperty.call(bounds, p)) continue;
    var v = (slots && slots[p] !== undefined && slots[p] !== null) ? Number(slots[p]) : 1;
    if (!isFinite(v)) {
      return { code: 'out_of_range', message: p + ' must be a finite number' };
    }
    var b = bounds[p];
    if (b.cmax * Math.abs(v) > COORD_MAX) {
      return { code: 'out_of_range',
               message: p + ' = ' + v + ' puts a node at ' + (b.cmax * Math.abs(v))
                      + ', past the ' + COORD_MAX + ' the layout can measure' };
    }
    if (v === 0 && b.cmax > 0) {
      return { code: 'out_of_range',
               message: p + ' = 0 would put every node of this part at one point' };
    }
    if (b.cmin > 0 && b.cmin * Math.abs(v) < VARIANT_MIN_GAP) {
      return { code: 'out_of_range',
               message: p + ' = ' + v + ' collapses the part below the '
                      + VARIANT_MIN_GAP + ' the lattice can resolve' };
    }
  }
  return null;
}

// INTEGERS ONLY, and that is the point: pin node ids depend on the enumerated dims and
// on nothing else, so a placed instance can record its variant without ever writing a
// float -- and float formatting can therefore never drift across the two languages.
function variantLabel(name, vb, sel) {
  var parts = [], i;
  if (vb && vb.dims) {
    for (i = 0; i < vb.dims.length; i++) {
      var d = vb.dims[i];
      var v = (sel && sel[d.param] !== undefined && sel[d.param] !== null)
        ? sel[d.param] : d.values[0];
      parts.push(d.param + '=' + String(Math.round(Number(v))));
    }
  }
  return 'cmpvar:' + name + (parts.length ? ':' + parts.join(',') : '');
}

// The inverse: `{name, sel}` from a label a stamp wrote, or null.
function parseVariantLabel(label) {
  var s = String(label || '');
  if (s.slice(0, 7) !== 'cmpvar:') return null;
  var rest = s.slice(7), c = rest.indexOf(':');
  var name = c < 0 ? rest : rest.slice(0, c);
  var sel = {};
  if (c >= 0) {
    var parts = rest.slice(c + 1).split(',');
    for (var i = 0; i < parts.length; i++) {
      var kv = parts[i].split('=');
      if (kv.length === 2) sel[kv[0]] = parseInt(kv[1], 10);
    }
  }
  return { name: name, sel: sel };
}

// ================================================== AN ARCHITECTURE DOCUMENT, AS RECORDS
//
// Opening a `.arch.json` used to DESTROY it: `snapshotOf` built a seed `from_device` with
// a `document=` kwarg that `from_device` does not implement -- it builds from
// `st.builder`, which nothing had filled -- so the import reported success with an empty
// problem list and a canvas of zero nodes.
//
// The fix is not a second document parser.  `splitListing` already shows what the page
// does with an architecture: it replays the CALL RECORDS Python's `listing.py` emits.
// This produces the same KIND of thing straight from the document, in the vocabulary the
// interpreter already implements -- `blank`/`blank_device`, `d.site`, `set_zone`,
// `set_control`, `set_curve`, `set_primitive` -- so there is no new verb, no new state
// shape, and nothing for a mirror to drift from.
//
// It is emphatically NOT a mirror of `listing.py`.  That module is 942 lines because it
// also writes prose, picks a baseline device and elides default parameters to make a
// READABLE listing.  None of that is needed to rebuild an architecture: these records
// only have to REPLAY to the same document, and `test_import_export.py` asserts exactly
// that -- `serialize(replay(documentStatements(doc))) === doc` for every shipped
// architecture.  That fixed point is the specification, and it does not require this
// function to agree with `listing.py` about anything.
//
// Two orderings are load-bearing:
//   * the seal carries `zones` as NAMES, because a generator cannot place a site in a
//     zone that does not exist at expansion time; `set_zone` then retunes each one after
//     the seal, which is legal for a zone that already exists and is why `listing.py`
//     splits it the same way.
//   * `declare_class` and `set_wiring` come from inside the control block but are their
//     own verbs, so they are emitted before the plain `set_control` merges.
function documentStatements(doc) {
  if (!doc || typeof doc !== 'object' || !doc.geometry) {
    throw new EditError('not an architecture document: no `geometry` section',
                        'not_a_document', 'documentStatements');
  }
  var out = [], g = doc.geometry || {}, i, k;
  var zones = doc.zone_types || {};
  // IN DECLARATION ORDER, NOT SORTED. `serialize` writes `zone_types` in the order the
  // zones were declared, so sorting the names here rebuilds the same five zones under a
  // different key order and the file no longer matches itself after a reopen.
  var zoneNames = [];
  for (k in zones) if (own(zones, k)) zoneNames.push(k);
  var name = doc.name === undefined || doc.name === null ? 'imported' : String(doc.name);

  var explicit = g.nodes && g.nodes.length;
  if (explicit) {
    out.push({ method: 'DeviceBuilder', args: [g.generator || 'explicit'],
               kwargs: _deep(g.params || {}) });
    for (i = 0; i < g.nodes.length; i++) {
      var n = g.nodes[i], nkw = {};
      if (n.zone_type !== undefined && n.zone_type !== null) nkw.zone = n.zone_type;
      if (n.labels && n.labels.length) nkw.labels = n.labels.slice();
      // ONLY WHEN EXPLICIT. `resolve_capacities` fills a site's capacity from its zone,
      // and re-stating a derived capacity would make it explicit on the way back out --
      // which is a different document, and one `capacity_explicit` exists to distinguish.
      if (n.capacity_explicit) nkw.capacity = Math.trunc(n.capacity);
      out.push({ method: n.kind === 'junction' ? 'd.junction' : 'd.site',
                 args: [n.id].concat(n.pos.map(function (c) { return new PyFloat(c); })),
                 kwargs: nkw });
    }
    for (i = 0; i < (g.segments || []).length; i++) {
      var s = g.segments[i], skw = {};
      if (s.loop) skw.loop = s.loop;
      if (s.labels && s.labels.length) skw.labels = s.labels.slice();
      if (Number(s.length) !== 1.0) skw.length = new PyFloat(s.length);
      if (Math.trunc(s.capacity) !== 1) skw.capacity = Math.trunc(s.capacity);
      out.push({ method: 'd.segment', args: [s.id, s.ends[0], s.ends[1]], kwargs: skw });
    }
    for (i = 0; i < (g.loops || []).length; i++) {
      var l = g.loops[i];
      out.push({ method: 'd.loop', args: [l.id, l.nodes.slice()],
                 kwargs: { closed: !!l.closed, kind: l.kind,
                           note: l.note === undefined ? null : l.note } });
    }
    out.push({ method: 'blank_device', args: [],
               kwargs: { name: name, zones: zoneNames.slice() } });
  } else {
    var bkw = {};
    for (k in (g.params || {})) if (own(g.params, k)) bkw[k] = _deep(g.params[k]);
    bkw.name = name;
    bkw.zones = zoneNames.slice();
    out.push({ method: 'blank', args: [g.generator], kwargs: bkw });
  }

  if (doc.description) {
    out.push({ method: 'describe', args: [String(doc.description)], kwargs: {} });
  }
  for (i = 0; i < zoneNames.length; i++) {
    out.push({ method: 'set_zone', args: [zoneNames[i]],
               kwargs: _deep(zones[zoneNames[i]]) });
  }

  // IN THE DOCUMENT'S OWN KEY ORDER. `serialize` writes `control` in the order the keys
  // were added, so emitting `set_wiring` first -- or sorting -- rebuilds the same block
  // with its keys shuffled. Every value survives that, and the file still diffs against
  // itself on every reopen, which is its own kind of broken.
  var ctrl = doc.control || {};
  for (k in ctrl) if (own(ctrl, k)) {
    if (k === 'wiring') {
      out.push({ method: 'set_wiring', args: [], kwargs: _deep(ctrl.wiring) });
      continue;
    }
    // `classes` goes through `set_control` like every other key, INCLUDING the declared
    // ones -- they live under `classes.extra`, and `set_control` stores the block whole.
    // Synthesising `declare_class` calls instead would mean reproducing that merge
    // exactly, on a path no shipped document exercises, to arrive at the same value.
    var one = {};
    one[k] = _deep(ctrl[k]);
    out.push({ method: 'set_control', args: [], kwargs: one });
  }

  var prims = doc.primitives || {};
  for (k in prims) if (own(prims, k)) {
    var p = prims[k], scal = {}, any = false, pk;
    for (pk in p) if (own(p, pk)) {
      if (pk === 'curve') {
        out.push({ method: 'set_curve', args: [k, _deep(p.curve)], kwargs: {} });
      } else if (pk === 'curve_by_degree') {
        var degs = [];
        for (var dk in p.curve_by_degree) if (own(p.curve_by_degree, dk)) degs.push(dk);
        degs.sort(function (a, b) { return Number(a) - Number(b); });
        for (i = 0; i < degs.length; i++) {
          out.push({ method: 'set_degree_curve',
                     args: [k, Number(degs[i]), _deep(p.curve_by_degree[degs[i]])],
                     kwargs: {} });
        }
      } else { scal[pk] = _deep(p[pk]); any = true; }
    }
    if (any) out.push({ method: 'set_primitive', args: [k], kwargs: scal });
  }

  if (_nonEmpty(doc.heating)) {
    out.push({ method: 'set_heating', args: [], kwargs: _deep(doc.heating) });
  }
  if (_nonEmpty(doc.species)) {
    out.push({ method: 'set_species', args: [], kwargs: _deep(doc.species) });
  }
  if (_nonEmpty(doc.budget)) {
    out.push({ method: 'set_budget', args: [], kwargs: _deep(doc.budget) });
  }
  return out;
}

var API = {
  ENGINE: 'qccd-engine/1',
  // portable arithmetic, exported so a test can prove they are the ones in use
  _q: _q, _hyp: _hyp, _fsum: _fsum, _pyRound: _pyRound, COORD_MAX: COORD_MAX,
  PyFloat: PyFloat, pyFloat: function (v) { return new PyFloat(v); }, unbox: unbox,
  pyRepr: pyRepr, lit: lit, kwd: kwd,
  // layout
  computeLayout: computeLayout, layoutOf: layoutOf,
  panelOffsets: panelOffsets, drawnOf: drawnOf,
  minNearestNeighbour: minNearestNeighbour, siteLength: siteLength, padTiling: padTiling,
  pointSegment: _pointSegment,
  LAYOUT_CONSTS: { W_MAX: W_MAX, W_MIN: W_MIN, H_MAX: H_MAX, H_MIN: H_MIN,
                   PAD_A: PAD_A, PAD_B: PAD_B, PITCH_CAP: PITCH_CAP, K_ANISO: K_ANISO,
                   ISO_ASPECT: ISO_ASPECT, K_ION: K_ION, K_REST: K_REST,
                   R_ION_MAX: R_ION_MAX, R_ION_MIN: R_ION_MIN,
                   ION_D_FRAC: GEOM.ION_D_FRAC, ION_D_FRAC_ACTIVE: GEOM.ION_D_FRAC_ACTIVE,
                   RAIL_W_FRAC: GEOM.RAIL_W_FRAC, RUNG_W_FRAC: GEOM.RUNG_W_FRAC },
  // generators
  GENERATORS: GENERATORS, expandGenerator: expandGenerator, generators: generatorNames,
  ring: ring, grid: grid, chain: chain, ladder: ladder, racetrack: racetrack,
  dual_loop: dualLoop,
  // graph + hardware
  degrees: degrees, junctionNodes: junctionNodes, degreeHistogram: degreeHistogram,
  totalCapacity: totalCapacity, hardwareReport: hardwareReport,
  allCorners: allCorners, cornerEndpoints: cornerEndpoints,
  // bends and slots -- `Device.is_bend` / `loop_slots` / `slot_walk`
  bendsOf: bendsOf, slotsOf: slotsOf, loopSlots: loopSlots, slotWalk: slotWalk,
  rotationPaths: rotationPaths,
  // schema -- SHIPPED as data by qccd/arch/schema.py::export_schema(); no copy here
  setSchema: setSchema, schema: schema, schemaVersion: schemaVersion,
  validateDocument: validateDocument,
  // interpreter
  methods: methods, apply: applyCall, applyProgram: applyProgram, cloneState: cloneState,
  serialize: serialize, deviceToJson: deviceToJson, resolveCapacities: resolveCapacities,
  blankState: _blankState,
  // derived over CALLS, so they cannot name a verb the dispatcher does not have
  get SEED_METHODS() { return _methodsOfKind('seed'); },
  get MUTATE_METHODS() { return _methodsOfKind('mutate'); },
  get BUILD_METHODS() { return _methodsOfKind('build'); },
  setTemplates: setTemplates, templates: templateNames,
  templateDefault: templateDefault,
  // text surface
  CALL_PARAMS: CALL_PARAMS, PROGRAM_PARAMS: PROGRAM_PARAMS, parse: parse, render: renderStmt, renderProgram: renderProgram, tokenize: tokenize,
  hwStatementText: hwStatementText, parseHardwareStatement: parseHardwareStatement,
  HW_KEYWORDS: HW_KEYWORDS,
  // the programme lane -- authoring, lowering, and the two projections of a record list
  get PROGRAM_METHODS() { return programMethods(); },
  lowerProgram: lowerProgram, programToTsir: programToTsir, framesToTsir: framesToTsir,
  framesToInstructions: framesToInstructions,
  renderProgramStmt: renderProgramStmt, renderProgramSource: renderProgramSource,
  // pricing
  pickPoint: pickPoint, makeModel: makeModel, priceFrames: priceFrames, moveEntails: _moveEntails,
  Chains: Chains, chainFrames: chainFrames, chainHeads: chainHeads, planRounds: planRounds,
  laserOperands: laserOperands,
  conveyorNodes: _conveyorNodes, spurRails: _spurRails,
  pairIndex: pairIndex, validateProgram: validateProgram, loopLengths: loopLengths,
  // lint
  lint: lint, architectureViolations: architectureViolations,
  geometryViolations: geometryViolations, geometryLimits: geometryLimits,
  layersOf: layersOf, layerName: layerName,
  classParticipants: classParticipants, zonesInUse: zonesInUse,
  // the browser rule set -- 21 of the 28, derived from the dispatcher and never listed
  get MIRRORED_RULES() { return mirroredRules(); },
  // C2LR swap-or-stay -- the device's matching, the step, its rules (section 7b)
  get MIRRORED_C2LR_RULES() { return mirroredC2LRRules(); },
  c2lrContext: c2lrContext, c2lrVariation: c2lrVariation, c2lrPairs: c2lrPairs,
  c2lrJunctionOf: c2lrJunctionOf, c2lrShape: c2lrShape, c2lrTemplate: c2lrTemplate,
  C2LRTracker: C2LRTracker, isC2LR: isC2LR, C2LR_TEMPLATES: C2LR_TEMPLATES,
  checkFrames: checkFrames, evaluate: evaluate, RULE_WORK_CAP: RULE_WORK_CAP,
  // component variants -- the browser half of arch/variants.py
  resolveVariant: resolveVariant, variantRow: variantRow, variantGuard: variantGuard,
  variantLabel: variantLabel, parseVariantLabel: parseVariantLabel,
  VARIANT_MIN_GAP: VARIANT_MIN_GAP,
  // from-scratch geometry
  sealDevice: _sealDevice, buildProblems: buildProblems,
  explicitStatements: explicitStatements,
  documentStatements: documentStatements,
  // errors
  EngineError: EngineError, ExpansionError: ExpansionError, EditError: EditError,
  NotC2LR: NotC2LR
};

if (typeof module !== 'undefined' && module.exports) module.exports = API;
if (typeof globalThis !== 'undefined') globalThis.QCCD = API;

return API;
})();
