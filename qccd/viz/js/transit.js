// WHERE EVERY ION IS WHILE THE MACHINE IS MOVING IT.  One law, two canvases.
//
// This file exists because there were two of them.  The studio stage (the inline script in
// `qccd/viz/render.py`) had grown a careful occupancy model -- slot order carried forward
// across frames, a departing ion interpolating from the slot it leaves to the slot it
// arrives in, and a detour drawn round a trap-mate it has to get past -- and
// `tests/test_viz_js.py` pins two properties of it: no two ion marks ever overlap, and no
// ion jumps at a frame boundary.  The gadget Design canvas (`qccd/gadget/web/core.js`)
// had none of it: every ion was interpolated along its own node path with no reference to
// any other ion, and `app.js::spread` then pushed apart only those whose coordinates
// collided to three decimal places.  Measured on `site/gadgets/demo` before this module
// existed: 41% of sampled instants drew two ions through each other, the worst pair at a
// separation of exactly zero, and 23,496 sideways flicks as that three-decimal test
// switched on and off between one sample and the next -- which is what "the ions jump back
// and forth" looks like from the outside.
//
// So the law lives here and both canvases call it.  Geometry does not: each canvas keeps
// its own, and hands this module six functions (`pos`, `axis`, `slotOffsets`, `edgeLen`,
// `edgePoint`, and the `bow` amplitude).  The studio's rails are bowed quadratics and its
// distances are pixels; the gadget's are straight lines in device units.  Neither fact
// belongs in an occupancy rule.
//
// THE RULE, in four parts.
//
//   1. ORDER IS CARRIED FORWARD, NEVER RE-DERIVED.  `slotOrder` walks the whole programme
//      once, in order: ions that stay keep their place, ions that leave are struck out, and
//      an arrival joins at the END IT ARRIVES FROM.  Re-deriving the order inside a step
//      cannot satisfy both invariants at once -- within a step it must not change (or two
//      ions cross through each other) and across a boundary it must not change either (or
//      an ion jumps a whole slot pitch).
//
//   2. EVERY ION INTERPOLATES ITS SLOT, moving or resting.  A flier goes from (source node,
//      source slot) to (destination node, destination slot); a rester whose trap-mate has
//      just left slides into the room that freed up over the same interval.  One law for
//      the whole stage: nothing on it is pinned to an end state while the other marks move.
//
//   3. AN ION THAT MUST GET PAST ANOTHER GOES ROUND IT.  `passes` answers "which ions
//      cannot reach their slot without crossing another ion's ground?", and those ions are
//      drawn along a detour of `bow` at mid-flight.  It is not decoration: two ions
//      exchanging places inside a trap is a real and expensive event (the corpus prices it
//      as three CX), and one drawn as a straight line through its neighbour would be both
//      an overlap and a lie about the hardware.
//
//   4. PARTNERS TAKE OPPOSITE SIDES.  This is the part the studio did not have.  Its detour
//      was always `-ax.uy, +ax.ux` -- one fixed side -- so two ions exchanging ends of one
//      rail both swung the same way and still met in the middle.  Conflicting ions are
//      grouped, sorted naturally, and given alternating sides, so an exchange is drawn as
//      what it physically is: the two ions passing on opposite sides of the axis and
//      arriving in each other's slot.
//
//   5. A C2LR STEP IS ITS OWN PICTURE (docs/c2lr.md).  On a swap-or-stay lattice one shared
//      waveform plays at every junction, and `step.c2lr` says so.  Two crystals that swap
//      exchange THROUGH their pair's junction, leg -> junction -> partner leg at once, and
//      the bar-crossing detour above cannot draw that: they meet on the junction, where
//      there is no bar to step across.  So each takes its own side of the junction -- the
//      naturally-first one cuts the inside of the corner its pair turns, the other goes
//      round the outside -- by an offset that is greatest on the junction and nothing at
//      either leg centre.  Every crystal that keeps its leg is drawn shifting by the C2LR
//      shift, toward or away from its junction (`step.c2lr.shift`), and back: 1/6 of the
//      leg (62.5 of 375 um, arXiv:2403.00756 p4), which is a third of the way from the
//      leg's centre to the junction.  An enter and an exit need nothing new: they are an
//      arrival and a departure, and the slot order already puts the entering crystal in
//      the well at the end it came in by.
//
//   6. A PHYSICAL SWAP IS TWO IONS GOING ROUND EACH OTHER IN THEIR TRAP.  A `swap`
//      instruction exchanges two neighbours of one chain (`qccd.verify.chains`): neither
//      leaves its trap, so neither is a mover, and their slots change places.  `step.swaps`
//      names the pairs, and each is drawn as a pass -- each ion stepping to its own side of
//      the bar, past the other, and back -- rather than as two marks gliding through each
//      other along the axis.
//
// Nothing here knows about frames, instructions, SVG or canvas.  A `step` is four plain
// objects -- where everything was, where everything ends up, the node path of each ion that
// moves, and the two slot orders -- and `place` answers with a position per ion.

(function (root) {
  "use strict";

  // 'd10' after 'd2', not before it.  Plain lexicographic order changes which slot an ion
  // holds as the population around it changes, which is a jump at a frame boundary.
  function naturalCmp(a, b) {
    return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  }

  // `{place: [ion, ...]}` as `{place: {ion: index}}`: the same order, read rather than
  // searched for.
  function _rankOf(ord) {
    var out = {};
    for (var id in ord) {
      var L = ord[id], r = out[id] = {};
      for (var i = 0; i < L.length; i++) r[L[i]] = i;
    }
    return out;
  }

  // The C2LR shift as a fraction of the leg-centre-to-junction distance: 1/6 of the leg.
  var C2LR_SHIFT = 1 / 3;

  // THE JUNCTION EXCHANGES OF A C2LR STEP: two movers whose walks are A -> J -> B and
  // B -> J -> A.  `{ion: {partner, side, n}}`: the naturally-first of a pair takes `side`
  // +1, toward the inside of the corner (`n`, the bisector of J's two arms), the other -1.
  function _c2lrExchanges(self, step) {
    var out = {};
    if (!step.c2lr) return out;
    var paths = step.paths || {}, by = {}, ion;
    for (ion in paths) {
      var q = paths[ion];
      if (q && q.length === 3) by[q[0] + "\u0000" + q[1] + "\u0000" + q[2]] = ion;
    }
    for (ion in paths) {
      var w = paths[ion];
      if (!w || w.length !== 3) continue;
      var other = by[w[2] + "\u0000" + w[1] + "\u0000" + w[0]];
      if (other === undefined || other === ion) continue;
      var pa = self.pos(w[0]), pj = self.pos(w[1]), pb = self.pos(w[2]);
      if (!pa || !pj || !pb) continue;
      var la = Math.hypot(pa[0] - pj[0], pa[1] - pj[1]), lb = Math.hypot(pb[0] - pj[0], pb[1] - pj[1]);
      if (!(la > 1e-12) || !(lb > 1e-12)) continue;
      var ux = (pa[0] - pj[0]) / la + (pb[0] - pj[0]) / lb, uy = (pa[1] - pj[1]) / la + (pb[1] - pj[1]) / lb;
      var ul = Math.hypot(ux, uy);
      // two arms in line have no inside: the normal of the first one stands in
      var n = ul > 1e-9 ? [ux / ul, uy / ul] : [-(pa[1] - pj[1]) / la, (pa[0] - pj[0]) / la];
      out[ion] = { partner: other, side: naturalCmp(ion, other) < 0 ? 1 : -1, n: n };
    }
    return out;
  }

  function Transit(geom) {
    this.geom = geom || {};
    this._plen = (typeof WeakMap === "function") ? new WeakMap() : null;
  }

  // ---------------------------------------------------------------- geometry adapter

  Transit.prototype.pos = function (id) {
    var p = this.geom.pos ? this.geom.pos(id) : null;
    return (p && isFinite(p[0]) && isFinite(p[1])) ? p : null;
  };
  Transit.prototype.axis = function (id) {
    var a = this.geom.axis ? this.geom.axis(id) : null;
    return (a && (a[0] || a[1])) ? a : [1, 0];
  };
  Transit.prototype.slotOffsets = function (id, k) {
    if (this.geom.slotOffsets) return this.geom.slotOffsets(id, k);
    return { off: new Array(k).fill(0), pitch: 0 };
  };
  Transit.prototype.edgeLen = function (a, b) {
    if (this.geom.edgeLen) return this.geom.edgeLen(a, b);
    var p = this.pos(a), q = this.pos(b);
    return (p && q) ? Math.hypot(q[0] - p[0], q[1] - p[1]) : 0;
  };
  Transit.prototype.edgePoint = function (a, b, u) {
    if (this.geom.edgePoint) return this.geom.edgePoint(a, b, u);
    var p = this.pos(a), q = this.pos(b);
    if (!p || !q) return null;
    return { x: p[0] + (q[0] - p[0]) * u, y: p[1] + (q[1] - p[1]) * u };
  };
  Transit.prototype.bow = function () {
    return +(this.geom.bow || 0);
  };

  // WHICH PLACE A NODE IS, which is not always which node it is.  A device may put two
  // distinct nodes at one coordinate -- the BB72 memory leaf does it twelve times, two
  // ancilla traps to a point -- and ions standing on them are drawn at the same spot.
  // Occupancy is about the PICTURE, so it is grouped by place: `site(id)` returns the node
  // that stands for the coordinate, and two co-located traps share one slot stack.  The
  // default is the identity, which is what every shipped studio architecture wants (none
  // of the nine has a repeated position), and the adapter overrides it where the geometry
  // needs it.  Paths are NOT mapped through this: a rail joins real nodes.
  Transit.prototype.site = function (id) {
    return this.geom.site ? (this.geom.site(id) || id) : id;
  };

  // HOW FAR A TRAP'S OWN BUSINESS REACHES: half the drawn length of its site bar.  This
  // is the scale the detour tapers over, and it is not the slot pitch -- a capacity-4 trap
  // on `cyclone_base` is 0.88 g long against a lattice step of g, so its ions are still
  // inside their own trap a quarter of the way to the next one, while its slot pitch is
  // 0.22 g.  Tapering on the pitch switched the detour off exactly where an ion leaving
  // that trap has to get past the one standing in the outer slot.
  Transit.prototype.span = function (id) {
    return this.geom.span ? (+this.geom.span(id) || 0) : 0;
  };

  // HALF THE THICKNESS OF THE SITE BAR -- how far ACROSS its own trap an ion may go.
  // The detour that lets two ions get past each other has to happen somewhere, and the
  // somewhere is inside the trap: a bar is `site_t` thick (0.199 g in the shipped
  // layout), so half of that is the whole of the room there is.  Going further draws an
  // ion outside the capsule it is supposed to be confined in, which is what "when ions
  // swap they should not jump outside the site" means.
  Transit.prototype.across = function (id) {
    return this.geom.across ? (+this.geom.across(id) || 0) : 0;
  };

  // The same question for a RAIL, which is the metal between the traps.  A rail is
  // narrower than a site bar -- it carries one ion at a time and has no stack to arrange
  // -- so out between the traps there is almost no room to step aside, and there is no
  // need for any: ions are single file on a rail and `r5_no_exchange` forbids two of
  // them trading places along one.
  Transit.prototype.railAcross = function () {
    return this.geom.rail ? (+this.geom.rail || 0) : 0;
  };

  // HOW MUCH ROOM ACROSS THE METAL THERE IS WHERE THIS ION IS STANDING.  Inside its own
  // bar, half the bar's thickness; out on the rail, half the rail's.  The step between
  // them is ramped at slope one -- the confinement narrows no faster than the ion
  // travels -- so an ion leaving its trap is walked back to the centre line rather than
  // snapped to it.
  Transit.prototype.roomAcross = function (x, y, ends) {
    var best = this.railAcross();
    for (var i = 0; i < ends.length; i++) {
      var S = ends[i];
      if (!S) continue;
      var nd = S.axisNode || S.node, a = this.across(nd);
      if (!(a > best)) continue;
      var p = this.pos(nd);
      if (!p) continue;
      var ax = this.axis(nd), h = this.span(nd);
      var along = Math.abs((x - p[0]) * ax[0] + (y - p[1]) * ax[1]);
      var out = along - h;                       // how far past the end of the bar
      var room = out <= 0 ? a : (out < a - best ? a - out : best);
      if (room > best) best = room;
    }
    return best;
  };

  // ------------------------------------------------------- a point along a node path

  // BY ARC LENGTH, not by hop count.  Spreading `t` uniformly over the HOPS of a path
  // makes an ion crossing a 3-unit segment and then a 1-unit one spend half the step on
  // each: a constant-velocity shuttle drawn at two different speeds, visibly lurching at
  // the join.  The hop lengths are the DRAWN lengths (a bow's arc where the canvas bows
  // its rails), summed once per path and cached.
  Transit.prototype.hopLengths = function (path) {
    var rec = this._plen && this._plen.get(path);
    if (rec) return rec;
    var segs = [], total = 0;
    for (var i = 0; i + 1 < path.length; i++) {
      var d = this.edgeLen(path[i], path[i + 1]);
      segs.push(d); total += d;
    }
    rec = { segs: segs, total: total };
    if (this._plen) this._plen.set(path, rec);
    return rec;
  };

  Transit.prototype.pointOnPath = function (path, t) {
    if (!path || !path.length) return null;
    if (path.length === 1) {
      var n = this.pos(path[0]);
      return n ? { x: n[0], y: n[1], a: null, b: null, u: 0 } : null;
    }
    var u = Math.min(Math.max(t, 0), 1), H = this.hopLengths(path), i, local;
    if (H.total <= 1e-9) {
      // every hop is a point (a device drawn at zero scale): fall back to hop-uniform
      var span = (path.length - 1) * u;
      i = Math.min(Math.floor(span), path.length - 2); local = span - i;
    } else {
      var d = H.total * u; i = 0;
      while (i < H.segs.length - 1 && d > H.segs[i]) { d -= H.segs[i]; i++; }
      local = H.segs[i] > 1e-9 ? Math.min(1, d / H.segs[i]) : 0;
    }
    var q = this.edgePoint(path[i], path[i + 1], local);
    if (!q) {
      var m = this.pos(path[i]) || this.pos(path[i + 1]);
      return m ? { x: m[0], y: m[1], a: null, b: null, u: 0 } : null;
    }
    // a hop with no rail under it is not a hop: the ion is parked on the node it was on,
    // and nothing downstream may treat it as travelling along a segment
    if (q.norail) return { x: q.x, y: q.y, a: null, b: null, u: 0, norail: true,
                           hop: i, hops: path.length - 1 };
    // `s` / `left` are the ARC travelled and the arc remaining, in drawn units.  The slot
    // offsets are shed and taken up over those, not over `t`: a bar has a length and that
    // length is how far an ion has to slide to get out of its stack.
    var done = 0;
    for (var k = 0; k < i; k++) done += H.segs[k];
    done += (H.segs[i] || 0) * local;
    return { x: q.x, y: q.y, a: path[i], b: path[i + 1], u: local,
             hop: i, hops: path.length - 1, s: done, left: H.total - done };
  };

  // A point at ARC `arc` along the path, in drawn units -- beyond either end, continued
  // along the rail's own tangent there, which is the direction of the bar an ion is
  // arriving in or leaving from.  `s` / `left` are clamped to the path.
  Transit.prototype.pointAtArc = function (path, arc) {
    var H = this.hopLengths(path);
    if (!path || path.length < 2 || !(H.total > 1e-9)) return this.pointOnPath(path, 0);
    if (arc >= 0 && arc <= H.total) return this.pointOnPath(path, arc / H.total);
    var end = arc > H.total;
    var q = this.pointOnPath(path, end ? 1 : 0);
    if (!q) return q;
    var tg = this.tangentAt(path, end), over = end ? arc - H.total : arc;
    return { x: q.x + tg[0] * over, y: q.y + tg[1] * over, a: q.a, b: q.b, u: q.u,
             hop: q.hop, hops: q.hops, s: end ? H.total : 0, left: end ? 0 : H.total };
  };

  // The unit direction of travel at the start (`atEnd` false) or the end of a path.
  Transit.prototype.tangentAt = function (path, atEnd) {
    var a = atEnd ? path[path.length - 2] : path[0], b = atEnd ? path[path.length - 1] : path[1];
    var p0 = this.edgePoint(a, b, atEnd ? 0.98 : 0), p1 = this.edgePoint(a, b, atEnd ? 1 : 0.02);
    var dx, dy;
    if (p0 && p1 && !p0.norail && !p1.norail) { dx = p1.x - p0.x; dy = p1.y - p0.y; }
    else {
      var P0 = this.pos(a), P1 = this.pos(b);
      if (!P0 || !P1) return [1, 0];
      dx = P1[0] - P0[0]; dy = P1[1] - P0[1];
    }
    var L = Math.hypot(dx, dy);
    return L > 1e-12 ? [dx / L, dy / L] : [1, 0];
  };

  // ------------------------------------------------------------------- slot order

  // A WALKER, because the whole programme is more than anyone is looking at.
  //
  // The order at step k depends on every step before it, so it cannot be computed for one
  // instant in isolation -- but it does not have to be computed for the WHOLE op before
  // the first frame either.  `orderWalker(steps).at(k)` extends the walk to k and no
  // further, so opening a view 12% of the way into an op costs 12% of the walk and
  // playing it forward pays the rest a step at a time.  Computing all of it up front is
  // what put a visible hitch on the gadget's top level, where sixteen leaf instances
  // prepare their masters on the frame you first open it.
  //
  // `slotOrder(steps)` is the whole walk, which is what a renderer that is about to draw
  // every frame anyway (`tools/make_gif.py`) and every test wants.
  Transit.prototype.orderWalker = function (steps) {
    var self = this, out = [], done = 0;
    var cur = {}, where = {}, nWhere = 0;
    var posOf = {}, axOf = {}, siteOf = {};
    var siteFor = function (id) {
      var s = siteOf[id];
      return s === undefined ? (siteOf[id] = self.site(id)) : s;
    };
    var posFor = function (id) {
      var p = posOf[id];
      return p === undefined ? (posOf[id] = self.pos(id)) : p;
    };
    var axFor = function (id) {
      var a = axOf[id];
      return a === undefined ? (axOf[id] = self.axis(id)) : a;
    };
    // `steps` is an array, or `{length, get(i)}` for a caller that would rather build a
    // step's tables when the walk reaches it than build all of them up front.
    var count = steps.length;
    var stepAt = (typeof steps.get === "function")
      ? function (i) { return steps.get(i); }
      : function (i) { return steps[i]; };
    function advance(upto) {
      for (; done <= upto && done < count; done++) {
        var st = stepAt(done) || {};
        var ps = st.paths || {}, pos = st.pos || {}, was = st.before || {};
        // ONE pass over `pos`, which is the only O(ions) thing left: it decides where
        // everyone is, which places changed, and -- IN `pos` ORDER, which is what makes
        // this identical to the straightforward version -- who arrived.  Everything after
        // it is proportional to the handful of places an instruction actually disturbs.
        var now = {}, dirty = {}, arrived = [], nNow = 0, ion, at, p;
        for (ion in pos) {
          at = siteFor(pos[ion]);
          if (!posFor(at)) continue;          // a node the device no longer has
          now[ion] = at; nNow++;
          if (where[ion] !== at) {
            dirty[at] = 1;
            arrived.push(ion);
            if (where[ion] !== undefined) dirty[where[ion]] = 1;
          }
        }
        // an ion that LEFT the stage also disturbs the place it was in.  Only possible
        // when the population shrank, so the scan is skipped in the common case.
        if (nNow !== nWhere) for (ion in where) if (now[ion] === undefined) dirty[where[ion]] = 1;
        var next = {};
        for (p in cur) if (dirty[p] === undefined) next[p] = cur[p];
        var rebuilt = {};
        for (p in dirty) {
          var old = cur[p] || [], keep = [];
          for (var j = 0; j < old.length; j++) if (now[old[j]] === p) keep.push(old[j]);
          rebuilt[p] = keep;
        }
        // A CHAIN ARRIVES IN THE ORDER IT TRAVELLED.  Ions that come from one place into
        // one place together are a chain in one well: the one in FRONT goes deepest, so the
        // one behind still joins at the end they came in by.  Taken in `pos` order instead,
        // the leader was pushed to the outside and the pair arrived swapped -- the two
        // passing through each other half-way, which no detour is drawn for because
        // nothing in the programme asks them to pass.  Every other arrival keeps `pos`
        // order, so nothing that was not a chain changes.
        if (arrived.length > 1) {
          var gFirst = {}, meta = [];
          for (var a0 = 0; a0 < arrived.length; a0++) {
            var io = arrived[a0], at0 = now[io];
            var s0 = (ps[io] && ps[io][0]);
            if (s0 === undefined) s0 = was[io];
            var sp = s0 === undefined ? undefined : siteFor(s0);
            var key = at0 + "\u0000" + sp;
            if (gFirst[key] === undefined) gFirst[key] = a0;
            var lead = 0, ls = sp !== undefined ? cur[sp] : null;
            if (ls && ls.length > 1) {
              var ix = ls.indexOf(io), po = posFor(at0), pf = posFor(sp), axs = axFor(s0);
              if (ix >= 0 && po && pf) {
                lead = (ix - (ls.length - 1) / 2) *
                       ((po[0] - pf[0]) * axs[0] + (po[1] - pf[1]) * axs[1]);
              }
            }
            meta.push({ ion: io, g: gFirst[key], lead: lead, k: a0 });
          }
          meta.sort(function (x, y) { return (x.g - y.g) || (y.lead - x.lead) || (x.k - y.k); });
          arrived = meta.map(function (m) { return m.ion; });
        }
        for (var a = 0; a < arrived.length; a++) {
          ion = arrived[a]; at = now[ion];
          var src = (ps[ion] && ps[ion][0]);
          if (src === undefined) src = was[ion];
          if (src === undefined) src = pos[ion];
          var n = posFor(at), o = posFor(siteFor(src)), ax = axFor(at);
          var d = o ? (o[0] - n[0]) * ax[0] + (o[1] - n[1]) * ax[1] : 0;
          if (d < 0) rebuilt[at].unshift(ion); else rebuilt[at].push(ion);
        }
        for (p in rebuilt) if (rebuilt[p].length) next[p] = rebuilt[p];
        out.push(next); cur = next; where = now; nWhere = nNow;
      }
    }
    return {
      at: function (k) {
        if (k < 0) return {};
        advance(k);
        return out[k] || {};
      },
      all: function () { advance(count - 1); return out; },
    };
  };

  // `steps` is `[{before, pos, paths}]` for the whole programme, in order.  The return is
  // one `{node: [ion, ...]}` per step: the order ions occupy each PLACE at the end of it.
  //
  // The whole walk, for a caller that is going to draw every frame anyway
  // (`tools/make_gif.py`) or that is asserting something about all of them (the tests).
  // A canvas should use `orderWalker` and pay for the part it is showing.
  Transit.prototype.slotOrder = function (steps) {
    return this.orderWalker(steps).all();
  };

  // ------------------------------------------------------ who has to get past whom

  // Every unordered pair of ions that cannot both hold a straight line through this step.
  // Four kinds, all of which the picture must draw as a detour rather than a glide:
  //
  //   exchange  A ends where B began and B ends where A began -- they trade places
  //   leave     A exits its trap towards a side a trap-mate is staying on -- or through
  //             the MIDDLE of its bar, past the stayers between its slot and the middle
  //   arrive    A enters a trap past a resident already between it and its own slot --
  //             or through the middle, past the residents between the middle and its slot
  //   cross     A and B both leave one trap (or both enter one) by opposite ends, each
  //             past the other
  //   over      A's path runs THROUGH a node a resting ion holds for the whole step
  //
  // Each pair carries the NODE it meets in, fourth: the bar they step aside across.
  //
  // THE TWO THAT WERE MISSING are how two ions traded places in one trap with neither
  // stepping aside, found by `tests/swap_visible.mjs` asking the drawing rather than this
  // list.  Entering or leaving through the middle of a bar (`cyclone_base`'s vertical rails
  // meet its horizontal bars there) has no side to read along the bar, so it was treated as
  // passing nobody; and two ions leaving one trap by opposite ends pass each other with
  // nobody STAYING, which is what `leave` looked for (`torus4x4`, `T3_3h`).
  //
  // `kinds` is returned as well as `side` so a caller can report what it drew.
  Transit.prototype.passes = function (step, ranks) {
    var self = this;
    var was = step.before || {}, pos = step.pos || {}, paths = step.paths || {};
    var ordStart = step.ordStart || {}, ordEnd = step.ordEnd || {};
    var pairs = [], seen = {};
    // `ranks` is `{start, end}`, each `{place: {ion: index}}`.  `_prep` has already built
    // them; a caller that has not (the tests, the parity harness) gets them built here.
    // Without them `blockedBy` was `list.indexOf` around `resident.indexOf`, which is
    // O(k^2) per mover -- 5,000 operations per ion in a trap of capacity 72, 144 movers,
    // and the single most expensive thing this file did.
    var rank = ranks || { start: _rankOf(ordStart), end: _rankOf(ordEnd) };
    // a C2LR junction exchange is drawn by its own rule (part 5), not as a pass
    var xc = _c2lrExchanges(self, step);

    function add(a, b, kind, at) {
      if (xc[a] && xc[a].partner === b) return;
      var swap = naturalCmp(a, b) > 0;
      var lo = swap ? b : a, hi = swap ? a : b;
      var k = lo + "\u0000" + hi;
      if (seen[k]) return;
      seen[k] = kind;
      pairs.push([lo, hi, kind, at]);
    }
    // who in `list` sits between index `at` and the middle of it (the middle included,
    // `at` not), among `among` -- the ions an ion entering or leaving through the middle of
    // its bar goes past
    function towardMiddle(list, at, among) {
      var out = [];
      if (at === undefined || list.length < 2) return out;
      var mid = (list.length - 1) / 2;
      for (var k = 0; k < list.length; k++) {
        if (k === at) continue;
        var between = at < mid ? (k > at && k <= mid) : (k < at && k >= mid);
        if (between && among[list[k]] !== undefined) out.push(list[k]);
      }
      return out;
    }
    // is `other` leaving `place` for (or arriving in it from) the far side of `dir`?
    function opposite(other, place, dir, leaving) {
      var q = paths[other];
      if (!q || q.length < 2) return false;
      var a = self.site(q[0]), b = self.site(q[q.length - 1]);
      if (a === b || (leaving ? a : b) !== place) return false;
      return side(place, leaving ? b : a) * dir < 0;
    }

    // which side of `here` is `there` on, measured along the site's own axis
    function side(here, there) {
      var n = self.pos(here), o = self.pos(there), ax = self.axis(here);
      return (n && o) ? (o[0] - n[0]) * ax[0] + (o[1] - n[1]) * ax[1] : 0;
    }
    // is anyone in `list` between `ion` and the end it is heading for, who is in `resident`?
    // `at` is the ion's index in `list` and `resident` is a membership map: both are reads
    // rather than searches, which is what keeps this linear.
    function blockedBy(list, at, dir, resident) {
      var out = [];
      if (at === undefined || list.length < 2 || !dir) return out;
      for (var k = 0; k < list.length; k++) {
        if (k === at) continue;
        if ((dir > 0 ? k > at : k < at) && resident[list[k]] !== undefined) out.push(list[k]);
      }
      return out;
    }

    // who sits where at the start, and -- INDEXED, not searched -- where each mover ends.
    // The exchange test was a loop over every other mover, which is O(movers^2) and the
    // stage runs it once per animation frame: 144 ions in a rigid rotation is 20,000
    // comparisons 60 times a second for an answer that one lookup gives.
    var atStart = {}, endsAt = {};
    for (var ion0 in was) {
      var s0 = self.site(was[ion0]);
      (atStart[s0] || (atStart[s0] = [])).push(ion0);
    }
    for (var ion1 in paths) {
      var q1 = paths[ion1];
      if (!q1 || q1.length < 2) continue;
      var e1 = self.site(q1[q1.length - 1]);
      (endsAt[e1] || (endsAt[e1] = [])).push(ion1);
    }

    // -- a physical swap (part 6): two neighbours of one trap exchange slots where they stand
    var swaps = step.swaps || [];
    for (var sw = 0; sw < swaps.length; sw++) {
      var sa = swaps[sw][0], sb = swaps[sw][1];
      if (pos[sa] === undefined || pos[sb] === undefined || self.site(pos[sa]) !== self.site(pos[sb])) continue;
      add(sa, sb, "swap", pos[sa]);
    }

    for (var ion in paths) {
      var path = paths[ion];
      if (!path || path.length < 2) continue;
      var from = self.site(path[0]), to = self.site(path[path.length - 1]);
      if (from === to) continue;

      // -- exchange: someone else ends where this one began, and began where it ends
      var back = endsAt[from] || [];
      for (var bi = 0; bi < back.length; bi++) {
        var other = back[bi];
        if (other === ion) continue;
        var op = paths[other];
        if (op && self.site(op[0]) === to) add(ion, other, "exchange", path[0]);
      }

      // -- leaving: does anyone STAY BEHIND on the side it exits towards -- or, out
      // through the middle of the bar, between its slot and the middle?  And does anyone
      // on that side leave by the OTHER end?
      var dOut = side(from, to), lOut = ordStart[from] || [], kOut = (rank.start[from] || {})[ion];
      var outs = dOut ? blockedBy(lOut, kOut, dOut, rank.end[from] || {})
                      : towardMiddle(lOut, kOut, rank.end[from] || {});
      for (var i1 = 0; i1 < outs.length; i1++) add(ion, outs[i1], "leave", pos[outs[i1]]);
      var beyond = dOut ? blockedBy(lOut, kOut, dOut, rank.start[from] || {}) : [];
      for (var i4 = 0; i4 < beyond.length; i4++) {
        if (opposite(beyond[i4], from, dOut, true)) add(ion, beyond[i4], "cross", path[0]);
      }

      // -- arriving: is anyone ALREADY THERE between the end it enters by and its slot --
      // or, in through the middle, between the middle and its slot?  And does anyone
      // settling on that side come in by the OTHER end?
      var dIn = side(to, from), lIn = ordEnd[to] || [], kIn = (rank.end[to] || {})[ion];
      var ins = dIn ? blockedBy(lIn, kIn, dIn, rank.start[to] || {})
                    : towardMiddle(lIn, kIn, rank.start[to] || {});
      for (var i2 = 0; i2 < ins.length; i2++) add(ion, ins[i2], "arrive", pos[ins[i2]]);
      var before_ = dIn ? blockedBy(lIn, kIn, dIn, rank.end[to] || {}) : [];
      for (var i5 = 0; i5 < before_.length; i5++) {
        if (opposite(before_[i5], to, dIn, false)) add(ion, before_[i5], "cross", path[path.length - 1]);
      }

      // -- passing OVER a node someone is holding for the whole step.  This is the case
      // the studio never tested for: its `mustPass` looked only at the two ENDS of the
      // walk, so an ion crossing a trap that another ion sits in the whole time was drawn
      // gliding straight over it.  On a lattice that is the common case, because a route
      // from one trap to another runs through the traps in between.
      for (var h = 1; h < path.length - 1; h++) {
        var at3 = self.site(path[h]), held = atStart[at3] || [];
        for (var i3 = 0; i3 < held.length; i3++) {
          var occ = held[i3];
          if (occ === ion) continue;
          // only a RESTING ion is passed over; one that is itself leaving this node is
          // getting out of the way, and the two are a convoy rather than a conflict
          if (self.site(pos[occ]) === at3) add(ion, occ, "over", pos[occ]);
        }
      }
    }

    // ---- which side of the axis each one goes round on.
    //
    // A RESTING ion is never given a detour -- it is drawn in its slot, and `place` sends
    // it down the other branch entirely -- so the side of a mover that has to get past a
    // stationary trap-mate is free, and it keeps the +1 the studio has always used.  What
    // is NOT free is two ions that are BOTH moving and both have to get past each other:
    // a single fixed side sent them round the same way and they met in the middle anyway,
    // which is the defect this part exists to fix.  So the alternation runs over the
    // mover-only subgraph, and everything else keeps the old side.
    var side_ = {};
    for (var p = 0; p < pairs.length; p++) {
      side_[pairs[p][0]] = 1; side_[pairs[p][1]] = 1;
    }
    // BY PLACE, as everywhere else in this function.  Comparing the raw node ids instead
    // says an ion shuffling between two traps at one coordinate is "moving", and it is not
    // -- the loop above skipped it for exactly that reason (`if (from === to) continue`).
    // The two implementations disagreed here and nowhere else: the Python twin asked about
    // the place, this asked about the node, and an ion in that position came out bowed on
    // one side in the browser and the other in a GIF of the same programme.  Reachable
    // whenever such an ion is the partner in somebody else's conflict;
    // `tests/test_transit_parity.py::colocated_mover` is that case, and it failed.
    var moves = function (i) {
      var q = paths[i];
      return !!(q && q.length > 1 && self.site(q[0]) !== self.site(q[q.length - 1]));
    };
    var adj = {};
    for (var p2 = 0; p2 < pairs.length; p2++) {
      var a2 = pairs[p2][0], b2 = pairs[p2][1];
      if (!moves(a2) || !moves(b2)) continue;
      (adj[a2] || (adj[a2] = [])).push(b2);
      (adj[b2] || (adj[b2] = [])).push(a2);
    }
    var keys = Object.keys(adj).sort(naturalCmp), done = {};
    for (var ki = 0; ki < keys.length; ki++) {
      if (done[keys[ki]]) continue;
      // one component, gathered breadth-first from its naturally-first member, then sorted
      // so the assignment does not depend on the order the pairs were found in
      var comp = [], queue = [keys[ki]];
      done[keys[ki]] = 1;
      while (queue.length) {
        var cur = queue.shift();
        comp.push(cur);
        var nb = adj[cur] || [];
        for (var n2 = 0; n2 < nb.length; n2++) if (!done[nb[n2]]) { done[nb[n2]] = 1; queue.push(nb[n2]); }
      }
      comp.sort(naturalCmp);
      for (var c = 0; c < comp.length; c++) side_[comp[c]] = (c % 2 === 0) ? 1 : -1;
    }
    // WHICH IONS ARE TRADING ENDS OF ONE RUN.  Every other conflict is about a trap and
    // can be drawn inside it; an exchange is two ions moving in opposite directions along
    // the same metal, and there is no position on that metal where they are not in each
    // other's way.  It is also a step R5 refuses -- "no two ions exchange positions along
    // one segment in a single step" -- so on a verified programme this set is empty, and
    // where it is not, going round is the only honest picture.
    var exch_ = {};
    for (var pe = 0; pe < pairs.length; pe++) {
      if (pairs[pe][2] === "exchange") { exch_[pairs[pe][0]] = 1; exch_[pairs[pe][1]] = 1; }
    }
    return { pairs: pairs, side: side_, kinds: seen, exchange: exch_ };
  };

  // ------------------------------------------------------------------- placement

  // Where every ion is drawn at `t` in [0, 1] of one step.
  //
  //   step.before   {ion: node} at the start      step.pos     {ion: node} at the end
  //   step.paths    {ion: [node, ...]} for movers step.t       0..1 through the step
  //   step.ordStart {node: [ion, ...]}            step.ordEnd  {node: [ion, ...]}
  //   step.rest     true to pin everything to its end state (the studio's `phase === 1`)
  //   step.swaps    [[ion, ion], ...] the pairs a physical swap exchanges in place (part 6)
  //
  // Returns `{live, flying, occStart, occEnd, passes}`:
  //   live[ion]     {x, y, fly, tt, pitchA, pitchB, swap, tight}  for a mover
  //                 {x, y, fly: false, node, pitch}               for a rester
  //   flying[ion]   the raw point on the path, carrying `{a, b, u}`: which hop it is on
  // EVERYTHING IN A STEP THAT DOES NOT DEPEND ON `t`, worked out once.
  //
  // The step's combinatorics -- who is at which place, in what order, in which slot, and
  // who has to get past whom -- are the same at every instant of it; only the positions
  // move.  Recomputing them per instant is what made this 95x slower than the code it
  // replaced on a trap of capacity 72: `Array.indexOf` inside a sort comparator is O(k)
  // per comparison, and `slotOffsets` was rebuilding a 72-element array twice per ion.
  // KEYED ON THE STEP, NOT ON THE LAST CALL.  A one-entry memo looks sufficient -- an
  // animation advances smoothly and asks for the same step many times -- and it is, for
  // one device on screen.  The gadget's top level draws sixteen leaf instances per frame
  // out of ONE `LeafSim` per master, each at its own instruction, so a single slot is
  // evicted by the next instance and every one of them pays the full derivation: 12 ms
  // per frame became 75 ms.  A WeakMap on `step.pos` -- an object both callers hold for
  // the life of a step -- gives every instance its own entry and lets the whole thing be
  // collected with the programme.  The other four references are still checked, so a
  // caller that rebuilds its tables without rebuilding `pos` gets a correct miss.
  Transit.prototype._prep = function (step) {
    var cache = this._prepCache ||
      (this._prepCache = (typeof WeakMap === "function") ? new WeakMap() : null);
    var m = cache ? (step.pos && cache.get(step.pos)) : this._memo;
    if (m && m.before === step.before && m.pos === step.pos && m.paths === step.paths &&
        m.ordStart === step.ordStart && m.ordEnd === step.ordEnd && m.c2lr === step.c2lr &&
        m.swaps === step.swaps) return m;
    var self = this;
    var pos = step.pos || {}, paths = step.paths || {};
    var ordStart = step.ordStart || {}, ordEnd = step.ordEnd || {};
    var srcOf = {}, dstOf = {}, occS = {}, occ = {}, srcNode = {}, dstNode = {};
    for (var ion in pos) {
      var path = paths[ion];
      // the PLACE each end is, not the node: two traps at one coordinate are one stack
      var a = self.site(path ? path[0] : pos[ion]);
      var b = self.site(path ? path[path.length - 1] : pos[ion]);
      if (!self.pos(a) || !self.pos(b)) continue;
      srcOf[ion] = a; dstOf[ion] = b;
      srcNode[ion] = path ? path[0] : pos[ion];
      dstNode[ion] = path ? path[path.length - 1] : pos[ion];
      (occS[a] || (occS[a] = [])).push(ion);
      (occ[b] || (occ[b] = [])).push(ion);       // occupancy at the END of the step
    }
    // ONE key for both lists -- the precomputed order.  Using different keys at the two
    // ends lets the order invert mid-step, and two ions swapping slots then pass straight
    // through each other.  The rank is read out of a map rather than searched for, which
    // is the same order by a cheaper route.
    var rS = _rankOf(ordStart), rE = _rankOf(ordEnd);
    var sortBy = function (tbl, ranks) {
      for (var id in tbl) {
        var r = ranks[id] || {};
        tbl[id].sort(function (x, y) {
          var ix = r[x], iy = r[y];
          return ((ix === undefined ? 1e9 : ix) - (iy === undefined ? 1e9 : iy))
            || naturalCmp(x, y);
        });
      }
    };
    sortBy(occS, rS); sortBy(occ, rE);

    // one slot table per (place, population), not one per ion
    var slots = {};
    var slotsFor = function (id, k) {
      var key = id + "\u0000" + k;
      return slots[key] || (slots[key] = self.slotOffsets(id, k));
    };
    // THE STACK BELONGS TO THE PLACE, THE DIRECTION BELONGS TO THE NODE.
    //
    // Grouping by place is what lets two traps at one coordinate share a slot stack, and
    // that is right.  Taking the slot AXIS from the place's representative is not: on a
    // device that piles several nodes on one point -- `28_tanner_own` has 168 such groups,
    // 1,440 nodes at 834 positions -- the representative can be any of them, and its axis
    // points along its own rail rather than the one this ion is riding.  `K68_70` is
    // represented by `K27_111`, whose axis is [0.817, 0.577]; that was exactly the
    // direction of a 0.19 g stray on an ion with no conflict and no detour.  So the
    // number of slots and the pitch come from the place, and the direction from the ion's
    // own node.
    var slotAt = function (place, node, list, at) {
      var k = list.length, s = slotsFor(place, k), ax = self.axis(node), o = s.off[at] || 0;
      return { ox: ax[0] * o, oy: ax[1] * o, pitch: k > 1 ? s.pitch : 0,
               node: place, axisNode: node };
    };
    var A = {}, B = {};
    for (var p1 in occS) for (var i1 = 0; i1 < occS[p1].length; i1++) {
      var a1 = occS[p1][i1];
      A[a1] = slotAt(p1, srcNode[a1], occS[p1], i1);
    }
    for (var p2 in occ) for (var i2 = 0; i2 < occ[p2].length; i2++) {
      var b2 = occ[p2][i2];
      B[b2] = slotAt(p2, dstNode[b2], occ[p2], i2);
    }

    var rec = {
      before: step.before, pos: step.pos, paths: step.paths,
      ordStart: step.ordStart, ordEnd: step.ordEnd, c2lr: step.c2lr, swaps: step.swaps,
      xc: _c2lrExchanges(self, step),
      srcOf: srcOf, dstOf: dstOf, occS: occS, occ: occ, A: A, B: B,
      pass: self.passes(step, { start: rS, end: rE }),
    };
    if (cache && step.pos) cache.set(step.pos, rec); else this._memo = rec;
    return rec;
  };

  Transit.prototype.place = function (step) {
    var self = this;
    var paths = step.paths || {};
    var ordStart = step.ordStart || {}, ordEnd = step.ordEnd || {};
    var t = Math.min(1, Math.max(0, +step.t || 0));
    var rest = !!step.rest;
    var P = this._prep(step);
    var srcOf = P.srcOf, occS = P.occS, occ = P.occ, pass = P.pass;
    // A STEP IN WHICH NOBODY MOVES IS ONE PICTURE, whatever instant of it is asked for: no
    // ion has a path, a swap or a C2LR shift, nobody passes anybody, and every ion's slot at
    // the end of the step is its slot at the start, to the bit -- so the blend between the
    // two is the slot itself, at every `t` and for `rest` either way.  A gate, a readout or
    // a cooling step on 10,000 ions was placed again for every frame of its animation (60 to
    // 100 ms each); it is placed once.
    //
    // THE GEOMETRY IS THE CALLER'S AND MAY MOVE UNDER AN UNCHANGED STEP (the editor drags a
    // trap, the true-scale toggle rescales the drawing), so the answer is kept together
    // with where every occupied place stood when it was worked out, and is given again only
    // while each of them still stands there.  Nobody writes to what `place` returns.
    if (P.still === undefined) {
      var still = !step.c2lr && !step.swaps && !pass.pairs.length, ik;
      if (still) for (ik in paths) { if (paths[ik]) { still = false; break; } }
      if (still) for (ik in srcOf) {
        var sa = P.A[ik], sb = P.B[ik];
        if (sa.node !== sb.node || sa.ox !== sb.ox || sa.oy !== sb.oy ||
            sa.pitch !== sb.pitch) { still = false; break; }
      }
      P.still = still;
    }
    if (P.still) {
      var stood = P.stillPlaces || (P.stillPlaces = Object.keys(occS));
      var at0 = P.stillAt || (P.stillAt = new Float64Array(2 * stood.length));
      var same = !!P.stillOut;
      for (var sj = 0; sj < stood.length; sj++) {
        var sp0 = self.pos(stood[sj]), sx = sp0 ? sp0[0] : NaN, sy = sp0 ? sp0[1] : NaN;
        if (at0[2 * sj] !== sx || at0[2 * sj + 1] !== sy) {
          same = false; at0[2 * sj] = sx; at0[2 * sj + 1] = sy;
        }
      }
      if (same) return P.stillOut;
    }
    var live = {}, flying = {}, base;
    var bow0 = self.bow();
    // OVER HOW MUCH ARC AN END'S SLOT OFFSET IS TAKEN UP.
    //
    // A slot offset lies along its own trap's BAR, so adding it never changes how far the
    // ion is from the bar's centre LINE -- that distance is the rail's own, and the ion
    // is inside the capsule exactly while the rail is within half a thickness of the
    // line.  Which depends entirely on the angle between the two.
    //
    // A rail that leaves ALONG the bar (a chain, a ring: the common case) never leaves the
    // line at all, and the offset may be taken up over the whole bar.  A rail that leaves
    // ACROSS it -- `cyclone_base` does, a vertical rail into a horizontal bar -- departs
    // the line as fast as the ion travels, so the offset may only be taken up over the
    // last half-thickness, or the ion cuts the corner of the T and is drawn on neither.
    // `across / sin(rail, bar)` is both at once, and everything in between.
    var rampAt = function (node, toward) {
      var a = self.across(node);
      if (!(a > 0)) return 0;                       // no bar: the plain blend, below
      var sp = self.span(node), p = self.pos(node), o = self.pos(toward);
      if (!p || !o) return a;
      var dx = o[0] - p[0], dy = o[1] - p[1], d = Math.hypot(dx, dy);
      if (!(d > 1e-9)) return a;
      var ax = self.axis(node);
      var sin = Math.abs((dx * ax[1] - dy * ax[0]) / d);
      var r = sin > 1e-6 ? a / sin : (sp || a);
      if (r < a) r = a;
      if (sp > 0 && r > sp) r = sp;
      return r;
    };

    // How much of each end's slot offset applies at this point of the walk.  The frame
    // boundaries are exact: at t=0 the source weight is 1, at t=1 the destination weight
    // is 1, whatever the ramps are.
    var slotWeights = function (q, tt, rampA, rampB) {
      if (!q || q.s === undefined) return [1 - tt, tt];
      // A ramp of zero is "no bar to slide along", not "no offset": a junction has no
      // slots, so its weight is moot, and a geometry that supplies no `across` at all
      // wants the plain blend.  Either way the ends stay exact.
      var wa = rampA > 1e-9 ? 1 - Math.min(1, q.s / rampA) : 1 - tt;
      var wb = rampB > 1e-9 ? 1 - Math.min(1, q.left / rampB) : tt;
      if (tt <= 0) { wa = 1; wb = 0; } else if (tt >= 1) { wa = 0; wb = 1; }
      // two ramps longer than the rail between them overlap, and an ion cannot be a
      // whole slot offset into both at once
      else if (wa + wb > 1) wb = 1 - wa;
      return [wa, wb];
    };

    // ---- pass one: where every ion is before anybody gets out of anybody's way.  A
    // function of the instant, because which side a pair goes round is decided by looking
    // at the whole step (`sides`, below), not at this one moment of it.
    var baseAt = function (t) {
    var base = {};
    for (var i1 in srcOf) {
      var p1 = paths[i1], A1 = P.A[i1], B1 = P.B[i1];
      if (p1 && !rest) {
        var q0 = self.pointOnPath(p1, t);
        if (!q0 || !isFinite(q0.x)) continue;
        // THE SLOT OFFSET BELONGS TO THE TRAP, NOT TO THE WALK.
        //
        // A1's offset lies along the SOURCE trap's axis and B1's along the DESTINATION
        // trap's, and those are different directions whenever the walk turns a corner.
        // Blending them linearly over the whole walk therefore puts the ion off BOTH
        // rails in the middle of it -- measured at 0.21 g on `28_tanner_own`, eleven
        // lattice units from the nearest junction, on an ion with no conflict and no
        // detour at all.
        //
        // So each offset is taken up WITHIN THE BAR IT BELONGS TO, measured in arc over
        // a ramp that is as long as the bar keeps the rail -- see `rampAt`.
        //
        // BUT THE PART OF IT THAT LIES ALONG THE RAIL IS CARRIED, NOT SHED.  Two ions in
        // one well move together, and a chain in a moving well keeps its spacing along the
        // direction it moves.  Shedding the whole offset put both of them on the rail's
        // centre, on top of each other -- `centres_apart: 0` on a ring144 rotation with
        // two ions in one trap, 7 frames of it (`tests/test_studio.py`'s census).  So the
        // along-rail part becomes a shift in ARC POSITION, interpolated from the source
        // slot's to the destination's -- on the metal the whole way, and the spacing kept
        // -- and only what is left (the sideways part, and the chord a bow does not
        // follow) is ramped in and out within the bars.  Both ends are exact: at t=0 the
        // ion is at its source slot and at t=1 at its destination slot, to the bit.
        var tA = self.tangentAt(p1, false), tB = self.tangentAt(p1, true);
        var aA = A1.ox * tA[0] + A1.oy * tA[1], aB = B1.ox * tB[0] + B1.oy * tB[1];
        var tot = self.hopLengths(p1).total;
        var q1 = self.pointAtArc(p1, tot * t + aA + (aB - aA) * t) || q0;
        var e0 = self.pointAtArc(p1, aA), e1 = self.pointAtArc(p1, tot + aB);
        var qs = self.pointOnPath(p1, 0), qe = self.pointOnPath(p1, 1);
        // what the carried arc does not reach: the rest of each end's slot offset,
        // measured from the very points the ends are drawn at
        var rAx = (qs && e0) ? qs.x + A1.ox - e0.x : A1.ox, rAy = (qs && e0) ? qs.y + A1.oy - e0.y : A1.oy;
        var rBx = (qe && e1) ? qe.x + B1.ox - e1.x : B1.ox, rBy = (qe && e1) ? qe.y + B1.oy - e1.y : B1.oy;
        var w1 = slotWeights(q1, t,
                             rampAt(A1.axisNode || A1.node, p1[1]),
                             rampAt(B1.axisNode || B1.node, p1[p1.length - 2]));
        // the two ends in exactly the arithmetic they always had, so a frame boundary is
        // continuous to the bit and not merely to within rounding
        if (t <= 0) base[i1] = { x: q0.x + A1.ox, y: q0.y + A1.oy, fly: true, q: q0, u: t };
        else if (t >= 1) base[i1] = { x: q0.x + B1.ox, y: q0.y + B1.oy, fly: true, q: q0, u: t };
        else base[i1] = { x: q1.x + rAx * w1[0] + rBx * w1[1],
                          y: q1.y + rAy * w1[0] + rBy * w1[1], fly: true, q: q1, u: t };
        // where it stands at the two ends of the step, for the detour's clearance
        if (qs && qe) {
          base[i1].s0x = qs.x + A1.ox; base[i1].s0y = qs.y + A1.oy;
          base[i1].s1x = qe.x + B1.ox; base[i1].s1y = qe.y + B1.oy;
        }
      } else {
        var pa1 = self.pos(A1.node), pb1 = self.pos(B1.node);
        if (!pa1 || !pb1) continue;
        var u1 = rest ? 1 : t;
        base[i1] = { x: (pa1[0] + A1.ox) + ((pb1[0] + B1.ox) - (pa1[0] + A1.ox)) * u1,
                     y: (pa1[1] + A1.oy) + ((pb1[1] + B1.oy) - (pa1[1] + A1.oy)) * u1,
                     fly: false, u: u1,
                     s0x: pa1[0] + A1.ox, s0y: pa1[1] + A1.oy,
                     s1x: pb1[0] + B1.ox, s1y: pb1[1] + B1.oy };
      }
    }
    // PART 5: on a C2LR step, a pair exchanging through a junction takes its own sides of
    // it, and a crystal keeping its leg makes its shift and comes back.  Both are zero at
    // t = 0 and t = 1, so a frame boundary is exact; `rest` pins everyone as it always did.
    if (step.c2lr && !rest) {
      var r5 = 0.31 * bow0, sh = step.c2lr.shift || {};
      for (var i5 in base) {
        var b5 = base[i5], x5 = P.xc[i5];
        if (b5.fly && x5) {
          var w5 = paths[i5], H5 = self.hopLengths(w5), d5 = H5.total * t, g0 = H5.segs[0];
          var off = d5 <= g0 ? (g0 > 1e-12 ? (g0 - d5) / g0 : 0)
                             : (H5.segs[1] > 1e-12 ? (d5 - g0) / H5.segs[1] : 0);
          if (off > 1) off = 1;
          var k5 = x5.side * r5 * (1 - off * off);
          b5.x += k5 * x5.n[0]; b5.y += k5 * x5.n[1];
        } else if (!b5.fly && sh[i5]) {
          var pn = self.pos(P.A[i5].node), pj5 = self.pos(sh[i5][0]);
          var bump = Math.max(0, Math.min(1, 3 * t, 3 * (1 - t)));
          if (pn && pj5 && bump > 0) {
            var f5 = sh[i5][1] * C2LR_SHIFT * bump;
            b5.x += f5 * (pj5[0] - pn[0]); b5.y += f5 * (pj5[1] - pn[1]);
          }
        }
      }
    }
    return base;
    };
    base = baseAt(t);

    // ---- who each ion has to get past, as a list it can measure itself against
    var partners = {};
    for (var pp = 0; pp < pass.pairs.length; pp++) {
      var a0 = pass.pairs[pp][0], b0 = pass.pairs[pp][1];
      (partners[a0] || (partners[a0] = [])).push(b0);
      (partners[b0] || (partners[b0] = [])).push(a0);
    }

    // THE DETOUR IS EXACTLY AS BIG AS IT HAS TO BE, AND NOT ONE PIXEL MORE.
    //
    // An ion is carried by the electrodes under the rail it is riding, so a picture that
    // puts one BESIDE the rail draws a motion the machine cannot make.  At a junction --
    // where mid-flight of a two-hop walk lands precisely on the corner -- that reads as
    // the ion cutting across the junction instead of entering it and turning, which is
    // exactly what was reported against `board/bb144/22_planar12_own_a72`: measured at
    // 0.62 g clear of the metal beside J0_6, the whole of `swap_bow`, because the
    // amplitude peaked at mid-flight no matter what was or was not there to avoid.
    //
    // The detour cannot simply go -- without it, 213 frames of `cyclone_base`'s odd-even
    // sort draw one ion through another -- so it is DERIVED rather than shaped.  `clear`
    // is the centre distance two marks need in order not to intersect.  An ion already
    // that far from everything it has to pass needs no detour and is drawn on the rail;
    // one that is closer is lifted by exactly the amount that restores `clear`, which is
    // sqrt(clear^2 - d^2), the perpendicular leg of the triangle.
    //
    // It needs no ramp to vanish at the ends of the walk, because it vanishes on its own:
    // an ion begins and finishes in its own slot, a slot pitch from its neighbour, and a
    // slot pitch is already `clear` -- so the lift is zero there and the mark lands where
    // the next frame expects it.  And nothing rests at a junction, which has no capacity
    // at all, so a crossing has nothing to get past and is drawn on the metal.
    // HOW FAR APART TWO MARKS HAVE TO BE, and it must be LESS than a slot pitch or the
    // detour never switches off: an ion resting in its own slot is one pitch from its
    // neighbour, so a `clear` above that lifts it where it stands and it drops back at
    // the frame boundary -- a 13.7 px jump, measured, which is the teleport this whole
    // module exists to prevent.  A mark in a stack is 0.44 of the pitch, so two of them
    // need 0.88; 0.95 clears that and still stops short of the pitch itself.  Where there
    // is no stack to measure, the marks are whatever the canvas draws them and `bow`
    // already carries that number (it is 1.9 times the two radii).
    var clearOf = function (pitch) { return pitch > 0 ? 0.95 * pitch : 0.62 * bow0; };

    // A PASS IS TWO IONS GOING ROUND EACH OTHER, AND BOTH OF THEM MOVE.
    //
    // Lifting only the ion in flight left the one it was getting past on the centre line,
    // so the whole of the room came out of one side of the bar.  On `cyclone_base`'s
    // odd-even sort the pair went by 0.058 g apart, both marks shrank to specks (radii
    // 0.026 and 0.013 g) to fit, and the swap read as two ions sliding THROUGH each other
    // -- which is how a collaborator described it.  Two ions exchanging places in a trap
    // turn about their middle: each steps off the line to its own side, they go past, and
    // they step back.  So the need is shared -- each of the pair takes HALF the
    // perpendicular leg, on opposite sides -- and the two marks have the whole thickness
    // of the bar between them rather than half of it.
    var need = {}, raw = {}, cause = {}, meet = {};
    for (var pp2 = 0; pp2 < pass.pairs.length; pp2++) {
      var ia = pass.pairs[pp2][0], ib = pass.pairs[pp2][1], at2 = pass.pairs[pp2][3];
      var ma = base[ia], mb = base[ib];
      // a pass takes an ion in flight, or two swapping places in their trap (part 6); `rest`
      // pins everybody and nobody gets past anybody
      if (!ma || !mb || !(ma.fly || mb.fly || pass.pairs[pp2][2] === "swap")) continue;
      // PER PAIR, on the WIDER of the two traps.  A mark is 0.44 of its own slot pitch,
      // so the room two of them need is set by the bigger one; measuring only the
      // mover's trap let an ion slip past a neighbour standing in a roomier one and be
      // drawn through it -- 1.9% of instants on `tcx72`, which the Design canvas's own
      // stage test caught.  Two ions that rest a pitch apart are in the SAME trap and
      // share the pitch, so taking the larger cannot lift either of them where they stand.
      var clear = clearOf(Math.max(P.A[ia].pitch || 0, P.B[ia].pitch || 0,
                                   P.A[ib].pitch || 0, P.B[ib].pitch || 0));
      // AND NEVER MORE THAN THE PAIR IS APART AT EITHER END OF THE STEP.  Where they
      // stand is where they were drawn at rest, so a clearance wider than that lifts an
      // ion at t=0 and drops it at t=1 -- a jump at the frame boundary.  The pair's wider
      // pitch made exactly that happen: `c65` in tcx72's 72-ion trap, 2.66 px from its
      // partner, which is leaving for a trap with a wider pitch, was lifted 1.08 px where
      // it stood (`tests/census.mjs` on `tcx72.cx`).  A detour bounded by both ends is
      // zero at both ends by construction -- for the ion standing still as much as for
      // the one moving.
      if (ma.s0x !== undefined && mb.s0x !== undefined) {
        clear = Math.min(clear,
                         Math.hypot(ma.s0x - mb.s0x, ma.s0y - mb.s0y),
                         Math.hypot(ma.s1x - mb.s1x, ma.s1y - mb.s1y));
      }
      if (!(clear > 0)) continue;
      var d = Math.hypot(ma.x - mb.x, ma.y - mb.y);
      if (d >= clear) continue;
      // how far into the pass the pair is: 0 at arm's length, 1 side by side -- and the
      // perpendicular leg that restores `clear`, halved, for a geometry with no bar
      var pr = Math.sqrt(Math.max(0, 1 - (d * d) / (clear * clear)));
      var h = 0.5 * clear * pr;
      if (!(need[ia] >= pr)) { need[ia] = pr; cause[ia] = ib; meet[ia] = at2; }
      if (!(need[ib] >= pr)) { need[ib] = pr; cause[ib] = ia; meet[ib] = at2; }
      if (!(raw[ia] >= h)) raw[ia] = h;
      if (!(raw[ib] >= h)) raw[ib] = h;
    }

    // AND NEVER OFF THE METAL.  Whatever the arithmetic asks for, the ion stays on the
    // electrodes it is being carried by: half a bar's thickness inside its trap, half a
    // rail's out between them.  An ion drawn beside its trap is drawn where no well
    // exists, which is the second thing reported from the site -- "when ions swap, they
    // shouldn't jump outside the site".
    //
    // The base position is already on the metal by construction (each slot offset is
    // taken up within its own bar, see `slotWeights`), so capping the LIFT caps the whole
    // excursion.  And only the lift gives way: an ion with nothing to pass is left exactly
    // where it is, so no frame boundary can snap.  Where the cap leaves two marks too
    // close for their size, it is the MARKS that shrink (`room`, below).
    //
    // HALF the room, not all of it, because the mark has to fit in the other half.  A
    // mark is 0.44 of its slot pitch and a bar is `site_t` thick, which on the shipped
    // layout makes a resting mark very nearly as wide as its own bar is deep: an ion
    // lifted the full half-thickness is inside the bar by its centre and outside it by
    // its whole radius.  So the lift takes half the half-width and `room` holds the mark
    // to the rest -- and with BOTH of the pair stepping aside, that is two marks of half
    // a bar's thickness side by side across it, which is as large as two can be drawn
    // inside it.
    //
    // WHICH SIDE.  The ion in flight goes to the side `passes` gave it, which is what
    // keeps the two of an exchange apart.  The ion it is getting past goes to the OTHER
    // side of it, and that is a statement about the pair rather than about either ion's
    // own axis: an axis has no preferred sign, so "the opposite normal" can point the
    // same way.  Where the two bars are square to each other there is no other side to
    // speak of, and it steps straight away from the ion going by.
    //
    // A SWAP IS SHOWN AT ONE SIZE.  The leg that restores `clear` is proportional to the
    // slot pitch, so a pair passing in a crowded trap stepped aside by a fraction of what a
    // pair in a roomy one did -- 0.029 g in `stationary_chain`'s long trap against 0.050 g
    // everywhere else, which is two ions sliding through each other to the eye.  So where
    // there is a bar, the pair goes to the same place every time: half its half-thickness
    // at the moment they are side by side, tapering to nothing at arm's length along the
    // same curve the leg follows.  It is still zero at both ends of the step (a pair is at
    // least `clear` apart there), so no frame boundary can snap.
    //
    // WHICH SIDE IS DECIDED ONCE PER STEP, FROM WHERE THE PAIR ACTUALLY GOES BY.  The side
    // `passes` alternates is a label, and it was applied whatever the geometry said: on
    // `24_cylinder12_own_a72` a trap's bar is tilted 22 degrees while the rail its ion leaves
    // by runs at 9, so the leaver already goes by on one side of the ion it passes -- and was
    // sent to the other, and the two lifts carried them across each other diagonally, 0.025 g
    // apart at radius 0.011 (482 such passes on that board).  So the step is looked at as a
    // whole: at the instant each pair is closest, which side of its partner each ion is on,
    // across its own bar.  Once per step, so a side can never change in the middle of one
    // and nobody jumps; and where a pair is exactly in line (the common case, a trap on its
    // own rail) there is no side to read, and the alternation stands.
    var lift = {}, order = [], io3, sides = null;
    for (io3 in need) if (base[io3].fly) order.push(io3);
    for (io3 in need) if (!base[io3].fly) order.push(io3);
    // ACROSS THE BAR THEY MEET IN, which is the pair's node and not either ion's own
    // source: an ion arriving round a corner met its partner in the trap it arrived in, and
    // stepping aside across the trap it came from is stepping along the one it is in.
    var normalOf = function (ion, at) {
      var S = P.A[ion], a = self.axis(at !== undefined ? at : (S.axisNode || S.node));
      return [-a[1], a[0]];
    };
    var sidesOfStep = function () {
      if (P.sides) return P.sides;
      var out = {}, sum = {}, looks = [];
      for (var sk = 1; sk < 16; sk++) looks.push(baseAt(sk / 16));
      for (var pq = 0; pq < pass.pairs.length; pq++) {
        var ea = pass.pairs[pq][0], eb = pass.pairs[pq][1], bi = -1, bd = Infinity;
        for (var si = 0; si < looks.length; si++) {
          var xa = looks[si][ea], xb = looks[si][eb];
          if (!xa || !xb) continue;
          var dd = Math.hypot(xa.x - xb.x, xa.y - xb.y);
          if (dd < bd) { bd = dd; bi = si; }
        }
        if (bi < 0) continue;
        var at4 = pass.pairs[pq][3], XA = looks[bi][ea], XB = looks[bi][eb];
        var na = normalOf(ea, at4), nb = normalOf(eb, at4);
        var ka = ea + "\u0000" + at4, kb = eb + "\u0000" + at4;
        sum[ka] = (sum[ka] || 0) + na[0] * (XA.x - XB.x) + na[1] * (XA.y - XB.y);
        sum[kb] = (sum[kb] || 0) + nb[0] * (XB.x - XA.x) + nb[1] * (XB.y - XA.y);
      }
      var eps = 1e-6 * Math.max(1, bow0);
      for (var es in sum) if (Math.abs(sum[es]) > eps) out[es] = sum[es] > 0 ? 1 : -1;
      if (!rest) P.sides = out;
      return out;
    };
    for (var k3 = 0; k3 < order.length; k3++) {
      var ion3 = order[k3], m3 = base[ion3], S3 = P.A[ion3];
      var q3 = m3.q || m3;
      var at3 = meet[ion3];
      var lim3 = self.roomAcross(q3.x !== undefined ? q3.x : q3[0],
                                 q3.y !== undefined ? q3.y : q3[1],
                                 [S3, P.B[ion3], at3 !== undefined ? { node: at3 } : null]);
      var h3 = lim3 > 0 ? 0.5 * lim3 * need[ion3] : raw[ion3];
      if (!(h3 > 0)) continue;
      var n3 = normalOf(ion3, at3), nx = n3[0], ny = n3[1], s3 = 1;
      if (!sides) sides = sidesOfStep();
      var sk3 = ion3 + "\u0000" + at3;
      if (sides[sk3] !== undefined) s3 = sides[sk3];
      else if (m3.fly) s3 = pass.side[ion3] || 1;
      else {
        var c3 = cause[ion3], v3 = lift[c3], o3 = base[c3];
        var dot = v3 ? (nx * v3[0] + ny * v3[1]) / v3[2] : 0;
        if (Math.abs(dot) > 0.5) s3 = dot > 0 ? -1 : 1;
        else if (o3 && nx * (m3.x - o3.x) + ny * (m3.y - o3.y) < 0) s3 = -1;
      }
      lift[ion3] = [nx * s3 * h3, ny * s3 * h3, h3, lim3];
    }

    for (var ion2 in base) {
      var me = base[ion2], A = P.A[ion2], B = P.B[ion2];
      var mates = partners[ion2], up = lift[ion2], xch = P.xc[ion2];
      if (xch) mates = (mates || []).concat([xch.partner]);
      var bx = up ? up[0] : 0, by = up ? up[1] : 0, room = 0;
      // A MARK IS NEVER WIDER THAN HALF THE SPACE IT IS IN, and the space is measured
      // against every ion around it rather than only the ones `passes` calls partners,
      // and to where each of them is DRAWN -- stepped aside or not.
      //
      // Both of the first two matter, and each came from a picture.  BOTH SIDES: the ion
      // being got past is as much of the pair as the one getting past it, and leaving it
      // at full size while the mover shrank is how two marks 0.118 g apart came to have
      // radii of 0.097 and 0.053 -- the drawing asked one of them to make all the room.
      // EVERY NEIGHBOUR: an ion entering a trap through the middle of its bar is not
      // passing anybody, so `passes` pairs it with nobody, and it is still drawn through
      // the stack that is already in there -- `cyclone_base` enters S36 across the bar,
      // and at the moment the mark reaches the centre line it is 4.6 px from the ion in
      // the inner slot and 4.2 px wide.  So the gap is measured against the stacks at
      // both ends of the walk as well.  An ion at rest among its own trap-mates sits a
      // pitch from each, and 0.45 of a pitch is what it is drawn at anyway, so this
      // costs nothing where there is nothing going on.
      //
      // It is also what keeps a flier no bigger than the gap it is going through.  A
      // flier's mark is sized by interpolating between the stack it leaves and the stack
      // it arrives in, so an ion leaving a 71-ion trap for an EMPTY one is drawn growing
      // to full size while it is still threading its old neighbours -- radius 0.005 to
      // 0.068 against a gap of 0.011, which swallows thirteen of them.
      var nbrs = {}, nb;
      if (mates) for (nb = 0; nb < mates.length; nb++) nbrs[mates[nb]] = 1;
      var lsA = occS[A.node] || [], lsB = occ[B.node] || [];
      for (nb = 0; nb < lsA.length; nb++) nbrs[lsA[nb]] = 1;
      for (nb = 0; nb < lsB.length; nb++) nbrs[lsB[nb]] = 1;
      delete nbrs[ion2];
      var gap = Infinity;
      for (var mj in nbrs) {
        var o2 = base[mj], u2 = lift[mj];
        if (!o2) continue;
        gap = Math.min(gap, Math.hypot(me.x + bx - o2.x - (u2 ? u2[0] : 0),
                                       me.y + by - o2.y - (u2 ? u2[1] : 0)));
      }
      if (isFinite(gap)) room = 0.45 * gap;
      // and inside the metal, alongside the lift that has already been taken out of it
      if (up && up[3] > 0) room = Math.min(room || up[3], up[3] - up[2]);
      if (me.fly) {
        // `swap` says THIS ION IS THREADING PAST ANOTHER, so the drawing knows not to let
        // it swell to full radius on the way: a mark that has to fit through a gap does
        // not also get bigger.  It is a fact about the step, not about how much lateral
        // room the drawing happened to give it.
        var tight = ((ordStart[A.node] || []).length > 1) || ((ordEnd[B.node] || []).length > 1);
        live[ion2] = { x: me.x + bx, y: me.y + by, fly: true, tt: t,
                       pitchA: A.pitch, pitchB: B.pitch,
                       swap: !!(mates && mates.length), tight: tight, lifted: !!up,
                       room: room };
        flying[ion2] = me.q;
      } else {
        // A resting ion interpolates its slot too.  Its site's POPULATION changes during
        // the step -- an ion leaving frees a slot and the one staying behind shifts into
        // the middle -- so pinning it to the end-state slot makes it jump the moment the
        // step begins, straight into the ion still departing.
        live[ion2] = { x: me.x + bx, y: me.y + by, fly: false, node: B.node, room: room,
                       pitch: (A.pitch && B.pitch) ? A.pitch + (B.pitch - A.pitch) * me.u
                                                   : (B.pitch || A.pitch) };
      }
    }
    var placed = { live: live, flying: flying, occStart: occS, occEnd: occ, passes: pass };
    if (P.still) P.stillOut = placed;
    return placed;
  };

  // Published on `globalThis`, the way `engine.js` publishes `QCCD`, and NOT on `window`
  // alone: under `tests/shim.mjs` the page's scripts run inside one `new Function`, where
  // `window` is a stub object and a bare `QCCDTransit` resolves against `globalThis`.  A
  // module that reached only `window` was invisible to the page that inlines it, which is
  // a whole harness reporting `QCCDTransit is not defined`.
  var api = { Transit: Transit, naturalCmp: naturalCmp };
  if (typeof globalThis !== "undefined") globalThis.QCCDTransit = api;
  if (root && root !== globalThis) root.QCCDTransit = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
