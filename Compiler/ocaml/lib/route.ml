(* Pass 3 -- routing: get the operands of every gate into one trap, legally.

   This is prioritised planning with a space-time reservation table: ions are routed one
   at a time, in priority order, each by A* over `(trap, cycle)` states, and each
   reserving the resources its path consumes so later ions plan around it.  Waiting in
   place is an action, which is what makes it complete enough to be useful and what keeps
   it deadlock-free within a layer.

   {1 The reservation table IS the rule set}

   The point of listing the constraints here rather than emitting moves and hoping is that
   every one of them corresponds to a rule the verifier will independently re-check:

     occupancy of a trap   <= its capacity                                        R1
     transits of a junction in one cycle <= 1                                     R2
     participants on a segment in one cycle <= its capacity                       R3
     one movement class per cycle                                                 R4
     all moves along one named loop in one cycle share a signed delta             R4d
     never (u->v) together with (v->u) on one segment                             R5
     an ion participates at most once per cycle                                   R8

   R4d is the one that makes this hardware different from ordinary multi-agent
   pathfinding, and it is also the one the verifier is *silent* about on a loop-free
   broadcast device (`Compiler/PLAN.md` §6).  The router therefore enforces it from the
   declared control plane rather than inheriting it, and says so.

   {1 Layers}

   Gates are executed in DAG layers.  Within a layer the reservation table is built fresh:
   ions not involved are static obstacles, involved ions are routed, and each holds its
   destination from arrival to the end of the layer.  That gives up cross-layer
   pipelining -- which is exactly what `Compiler/PLAN.md` C4 and C5 exist to recover, and
   what the SAT oracle will measure this against. *)

exception Unroutable of string

type move = { ion : string; src : string; dst : string; via : string list }
type cycle = { moves : move list }

type layer_plan = {
  cycles : cycle list;
  arrivals : (string * string) list;  (* ion, where it ended up *)
  (* The number of TIME SLOTS the reservation table used, before a slot carrying several
     waveforms was split into one instruction each.  `cycles` is what the machine runs;
     `slots` is the MAPF makespan, and it is the only one of the two the SAT oracle is
     solving the same problem as -- reporting the split count as the heuristic's makespan
     would turn a uniformity split into an apparent optimality gap. *)
  slots : int;
}

(* ------------------------------------------------------------------ loop actions *)

(* The action signature R4d judges: moving along a named path is one conveyor
   instruction, `"L0:+1"`, and one channel can only carry one of them per cycle.  A hop
   whose endpoints are not adjacent on a common loop has no signature and no verdict --
   which is exactly why the router must not treat "no verdict" as "no constraint".

   The step is counted in SLOTS (`Arch.slots`): a hop round a junction corner -- slot, bend,
   slot -- is one slot along the loop, the same motion as a straight hop, so it is `L0:+1`
   too and takes the same lock.  The verifier agrees: R4d (`path_actions`) reads that move
   off its rail out of the slot, one node along the loop.  A loop with no bend has every
   node as a slot, and this is the node index it always was. *)
type action = { loop : string; delta : int }

let loop_index (a : Arch.t) =
  let tbl = Hashtbl.create 8 in
  List.iter
    (fun (l : Arch.loop) ->
      let slots = Arch.slots a l in
      let idx = Hashtbl.create (List.length slots) in
      List.iteri (fun i n -> Hashtbl.replace idx n i) slots;
      Hashtbl.replace tbl l.lid (idx, List.length slots, l.closed))
    a.loops;
  tbl

let action_of (li : (string, (string, int) Hashtbl.t * int * bool) Hashtbl.t) src dst :
    action option =
  Hashtbl.fold
    (fun lid (idx, n, closed) acc ->
      match acc with
      | Some _ -> acc
      | None -> (
        match (Hashtbl.find_opt idx src, Hashtbl.find_opt idx dst) with
        | Some i, Some j ->
          let raw = j - i in
          let d = if closed then ((raw + n + (n / 2)) mod n) - (n / 2) else raw in
          if abs d = 1 then Some { loop = lid; delta = d } else None
        | _ -> None))
    li None

(* ------------------------------------------- R22: one cycle is one waveform

   Under broadcast control a cycle IS a waveform, played at every site at once, so the
   participants of one `simd` instruction must all be doing the same thing.  `qccd/verify`
   states that as R22 and decides it with `motion_signature`; what follows is the same
   function written here, and the router splits a time slot into one instruction per
   distinct signature so that the compiler and the verifier agree by construction rather
   than by luck.

   The signature is per HOP, not per move: a grid move crosses two segments through a
   junction and the verifier labels both of them.  Keep the three cases and the order
   they are tried in identical to the Python -- along a named loop, across a spur, else
   the lab-frame direction -- because a signature that differs in a single label is a
   cycle the verifier splits and the compiler did not. *)

let sig_eps = 1e-6

(* `HOP_ANGLE_TIE` and `math.degrees` in `rules.py`: the nudge that keeps an angle at
   exactly x.5 degrees from being rounded by the last bit of whichever libm's `atan2`, and
   the radians-to-degrees factor folded once, as CPython and the browser fold it. *)
let hop_angle_tie = 1e-9

let rad_to_deg = 180.0 /. Float.pi

type sigctx = {
  sarch : Arch.t;
  seg_by_id : (string, Arch.segment) Hashtbl.t;
  loop_seq : (string, string array) Hashtbl.t;
  (* the named paths that are CLOSED: only a step along one of those is labelled by its
     loop alone (see `hop_label`) *)
  closed_loops : (string, unit) Hashtbl.t;
  on_loop : (string, unit) Hashtbl.t;
  (* node off every named path -> how many rails join it to a node on one
     (`rails_to_loop` in `rules.py`).  A spur's off-path end has exactly one; a chord
     between two path nodes has two, and is labelled by direction, not as a spur. *)
  loop_rails : (string, int) Hashtbl.t;
  (* (src, dst) -> signature.  `hop_free` asks for this inside the A* inner loop, and a
     directed hop's `via` is fixed by `Traps.build` (one hop per ordered pair), so the
     answer never changes and is worth keeping.  Recomputing it per expanded state turned
     a two-minute compile into a twenty-minute one. *)
  hop_sig : (string * string, string) Hashtbl.t;
}

let sigctx (a : Arch.t) : sigctx =
  let seg_by_id = Hashtbl.create (List.length a.segments) in
  List.iter (fun (s : Arch.segment) -> Hashtbl.replace seg_by_id s.sid s) a.segments;
  let loop_seq = Hashtbl.create 8 in
  let closed_loops = Hashtbl.create 8 in
  let on_loop = Hashtbl.create 64 in
  List.iter
    (fun (l : Arch.loop) ->
      Hashtbl.replace loop_seq l.lid (Array.of_list l.nodes);
      if l.closed then Hashtbl.replace closed_loops l.lid ();
      List.iter (fun n -> Hashtbl.replace on_loop n ()) l.nodes)
    a.loops;
  let loop_rails = Hashtbl.create 64 in
  let bump n =
    Hashtbl.replace loop_rails n (1 + Option.value ~default:0 (Hashtbl.find_opt loop_rails n))
  in
  List.iter
    (fun (s : Arch.segment) ->
      let ia = Hashtbl.mem on_loop s.a and ib = Hashtbl.mem on_loop s.b in
      if ia && not ib then bump s.b else if ib && not ia then bump s.a)
    a.segments;
  { sarch = a; seg_by_id; loop_seq; closed_loops; on_loop; loop_rails;
    hop_sig = Hashtbl.create 1024 }

(* `stationary_chain` declares `control.model = "direct"` -- every electrode is its own
   channel, so a cycle may legitimately ask two ions to do different things and R22 does
   not apply.  Splitting there would inflate the schedule to satisfy a rule that is not
   being checked.  The same holds on any device when the rule set has no R22 (`Rules`). *)
let control_model (a : Arch.t) =
  if not !Rules.uniform_motion then "direct"   (* the rule set has no R22 *)
  else
    match Arch.mem "control" a.raw with
    | Some c -> Arch.str_or "model" "simd_classes" c
    | None -> "simd_classes"

let index_in (seq : string array) (x : string) =
  let r = ref None in
  Array.iteri (fun i n -> if !r = None && n = x then r := Some i) seq;
  !r

(* The lab-frame direction of one hop (`direction_label` in `rules.py`): `+x`, `-y` or `0`
   along an axis, and off an axis the signs and the angle in whole degrees, `+x+y@30`.
   The signs alone let a hop at 30 degrees and one at 60 share a waveform (issue #19);
   the router must label at least as finely as the verifier, so it labels identically. *)
let direction_label (c : sigctx) src dst =
  let p id =
    match Arch.node c.sarch id with
    | Some (n : Arch.node) -> (n.pos, n.z)
    | None -> ((0.0, 0.0), 0.0)
  in
  let (ax, ay), az = p src and (bx, by), bz = p dst in
  let dx = bx -. ax and dy = by -. ay and dz = bz -. az in
  let flat =
    let sx = if dx > sig_eps then "+x" else if dx < -.sig_eps then "-x" else "" in
    let sy = if dy > sig_eps then "+y" else if dy < -.sig_eps then "-y" else "" in
    if sx = "" || sy = "" then (if sx = "" && sy = "" then "0" else sx ^ sy)
    else begin
      let deg = Float.atan2 dy dx *. rad_to_deg in
      let deg = if deg < 0.0 then deg +. 360.0 else deg in
      let r = int_of_float (Float.floor (deg +. 0.5 +. hop_angle_tie)) in
      Printf.sprintf "%s%s@%d" sx sy (if r >= 360 then r - 360 else r)
    end
  in
  (* a hop up or down a riser is [+z] / [-z]; see [direction_label] in rules.py *)
  if dz > sig_eps || dz < -.sig_eps then
    (if dz > 0.0 then "+z" else "-z") ^ (if flat = "0" then "" else flat)
  else flat

(* Is this hop along a riser: are its two ends in different layers?  ([layer_of] in
   device.py compares [z] exactly, and so does this.) *)
let is_riser_hop (c : sigctx) src dst =
  match (Arch.node c.sarch src, Arch.node c.sarch dst) with
  | Some (a : Arch.node), Some (b : Arch.node) -> a.z <> b.z
  | _ -> false

(* The Python labels a step along an OPEN path by its lab-frame direction alone, and a
   step along a closed loop by the loop.  This labels the open-path step by both,
   `P0:+1/+x` (or `P0:+1/+x+y@30` on a slanted path).
   It must never be COARSER than the verifier's label -- two hops the verifier calls
   different must be different here too, or the router puts them in one cycle and R22
   fails -- and it must not change the programmes already published.  The path's own
   step alone was coarser: on a path with a corner, as the Studio's sketch draws, `P0:+1`
   is `+x` before the corner and `+y` after it, and the router played both in one cycle.
   The direction alone would merge two parallel straight rails that the router has always
   kept apart, changing every ladder programme; with both, a straight path splits exactly
   as it did and a bent one splits where the verifier does. *)
let hop_label (c : sigctx) (seg : Arch.segment) src dst =
  (* A riser first, as in rules.py: a hop between two layers is [+z] or [-z] whatever
     stands at its ends, and is never a dock. *)
  if is_riser_hop c src dst then direction_label c src dst else
  let along =
    match seg.loop with
    | None -> None
    | Some lid -> (
      match Hashtbl.find_opt c.loop_seq lid with
      | None -> None
      | Some seq -> (
        match (index_in seq src, index_in seq dst) with
        | Some i, Some j ->
          let k = Array.length seq in
          let d = (((j - i) mod k) + k) mod k in
          let d = if d <= k / 2 then d else d - k in
          if Hashtbl.mem c.closed_loops lid then Some (Printf.sprintf "%s:%+d" lid d)
          else Some (Printf.sprintf "%s:%+d/%s" lid d (direction_label c src dst))
        | _ -> None))
  in
  match along with
  | Some l -> l
  | None -> (
    (* A spur only when its off-path end has ONE rail to the path: a trap between two
       path nodes is a chord, and labelling it as a spur gave the trips J1->T->J2 and
       J2->T->J1 one waveform (issue #18). *)
    let spur =
      if seg.loop <> None then None
      else
        let s_on = Hashtbl.mem c.on_loop src and d_on = Hashtbl.mem c.on_loop dst in
        if s_on = d_on then None
        else if Hashtbl.find_opt c.loop_rails (if s_on then dst else src) <> Some 1 then None
        else Some (if s_on then "spur:inward" else "spur:outward")
    in
    match spur with Some l -> l | None -> direction_label c src dst)

(* Is this hop the rail INTO a bend of the closed loop it runs along (`enters_bend` in
   `rules.py`)?  A move round a junction corner is slot -> bend -> slot, one step along the
   loop like a straight hop, and R22 reads it so: the rail into the bend adds no label and
   the rail out of it carries the loop step, `L0:+1`.  Only on a CLOSED loop, where a hop is
   labelled by its loop step; a lab-frame label names the direction of every rail. *)
let enters_bend (c : sigctx) (seg : Arch.segment) src dst =
  Arch.is_bend c.sarch dst
  &&
  match seg.loop with
  | Some lid when Hashtbl.mem c.closed_loops lid -> (
    match Hashtbl.find_opt c.loop_seq lid with
    | Some seq -> index_in seq dst <> None && index_in seq src <> None
    | None -> false)
  | _ -> false

(* The waveform one move needs: the instruction's class, then a label per segment the ion
   crosses, in the order it crosses them -- less the rail into a bend (`enters_bend`).
   `via` is ordered from the source, which is how `qccd/verify/replay.py` walks it, so the
   two label the same hops in the same order. *)
let via_signature (c : sigctx) ~(cls : string) ~(src : string) ~(via : string list) =
  let at = ref src in
  let labels =
    List.filter_map
      (fun sid ->
        match Hashtbl.find_opt c.seg_by_id sid with
        | None -> Some "?"
        | Some (s : Arch.segment) ->
          let nxt = if s.a = !at then s.b else s.a in
          let l = if enters_bend c s !at nxt then None else Some (hop_label c s !at nxt) in
          at := nxt;
          l)
      via
  in
  Printf.sprintf "%s %s" cls (String.concat "," labels)

(* The class the router emits.  Named once so the signature the reservation table locks
   and the signature `split_slot` groups by cannot drift apart. *)
let shuttle_cls = "shuttle"

(* The signature of one directed trap-to-trap hop, memoised. *)
let hop_signature (c : sigctx) (src : string) (h : Traps.hop) =
  match Hashtbl.find_opt c.hop_sig (src, h.dst) with
  | Some s -> s
  | None ->
    let s = via_signature c ~cls:shuttle_cls ~src ~via:h.via in
    Hashtbl.replace c.hop_sig (src, h.dst) s;
    s

let move_signature (c : sigctx) ~(cls : string) (m : move) =
  let via =
    match m.via with
    | [] -> (
      match
        List.find_opt
          (fun (s : Arch.segment) ->
            (s.a = m.src && s.b = m.dst) || (s.b = m.src && s.a = m.dst))
          c.sarch.segments
      with
      | Some (s : Arch.segment) -> [ s.sid ]
      | None -> [])
    | v -> v
  in
  via_signature c ~cls ~src:m.src ~via

(* Split one time slot into uniform cycles -- the safety net, not the mechanism.

   The reservation table now locks one waveform per cycle during the search, so every
   slot this sees should already hold exactly one signature and this should be the
   identity.  It stays because a signature computed two ways is a signature that can
   drift, and because a slot that somehow arrives mixed is better emitted as several
   legal cycles than as one illegal one.

   If it ever does have work to do: a slot with k waveforms is k machine cycles, and the
   order between them is not free -- a group that arrives where another group is still
   standing needs that group to leave first, or the intermediate state overflows the
   trap.  So the groups are offered in signature order and the first one that fits the
   capacities AS THEY STAND is committed, which is vacate-before-arrive exactly when
   capacity is what binds.  A cyclic dependency (a rotation of full traps, whichever
   direction goes first overfills the other) has no legal order at all; that residue is
   what made the post-hoc pass fail R1 on two lattice entries, and it is the reason the
   signature moved into the reservation table. *)
let split_slot (a : Arch.t) (c : sigctx) ~(cls : string) ~(occ : (string, int) Hashtbl.t)
    (ms : move list) : move list list =
  let groups =
    List.fold_left
      (fun acc m ->
        let s = move_signature c ~cls m in
        match List.assoc_opt s acc with
        | Some r ->
          r := m :: !r;
          acc
        | None -> acc @ [ (s, ref [ m ]) ])
      [] ms
    |> List.map (fun (s, r) -> (s, List.rev !r))
    |> List.sort (fun (x, _) (y, _) -> compare x y)
  in
  let get t k = try Hashtbl.find t k with Not_found -> 0 in
  let apply t g =
    List.iter
      (fun (m : move) ->
        Hashtbl.replace t m.src (get t m.src - 1);
        Hashtbl.replace t m.dst (get t m.dst + 1))
      g
  in
  let fits g =
    let scratch = Hashtbl.copy occ in
    apply scratch g;
    List.for_all (fun (m : move) -> get scratch m.dst <= Arch.eff_capacity a m.dst) g
  in
  let rec go remaining acc =
    match remaining with
    | [] -> List.rev acc
    | _ -> (
      match List.find_opt (fun (_, g) -> fits g) remaining with
      | Some (s, g) ->
        apply occ g;
        go (List.filter (fun (s2, _) -> s2 <> s) remaining) (g :: acc)
      | None ->
        (* no order avoids the overlap; emit the rest in signature order *)
        List.iter (fun (_, g) -> apply occ g) remaining;
        List.rev_append acc (List.map snd remaining))
  in
  (* The net catching something means the table and this disagree about what one
     waveform is, which is a bug in one of them and not a thing to fix silently. *)
  (match groups with
  | _ :: _ :: _ when Sys.getenv_opt "QCCDC_DEBUG" <> None ->
    Printf.eprintf "  [route] slot needs %d waveforms after the reservation lock: %s
"
      (List.length groups)
      (String.concat " | " (List.map fst groups))
  | _ -> ());
  match groups with
  | [] -> []
  | [ (_, g) ] ->
    apply occ g;
    [ g ]
  | _ -> go groups []

(* ------------------------------------------------------------------ reservations *)

type resv = {
  occ : (string * int, int) Hashtbl.t;
  junc : (string * int, int) Hashtbl.t;
  seg : (string * int, int) Hashtbl.t;
  edge : (string * string * int, unit) Hashtbl.t;
  act : (string * int, int) Hashtbl.t;
  (* R22, reserved rather than repaired: cycle t -> the one waveform committed to it.
     Splitting a finished plan can only serialise what the router already decided, and on
     a full lattice the groups of a rotation are a dependency cycle -- whichever goes
     first overfills a trap, so no serialisation is legal and R1 fails.  Holding the
     signature in the table instead makes the slot uniform DURING the search: an ion
     whose hop plays a different waveform is simply not free to move this cycle, and A*
     does what it already does with any other blocked cycle, which is wait. *)
  wave : (int, string) Hashtbl.t;
  (* false on a `control.model = "direct"` device, where R22 does not apply and locking
     the slot would cost cycles to satisfy a rule nobody checks *)
  uniform : bool;
  horizon : int;
  (* R4's all-or-nothing, reserved rather than repaired (`Arch.tied_classes`).  A site
     here is driven, with others, by a channel that has no per-site switch, so in a cycle
     in which any of its class moves along the path, every one of them that holds an ion
     must move.  The router keeps that by construction with two rules:

       - an ion never WAITS on a tied site -- it is on one only in transit, so in every
         cycle every ion on the class is moving, and all along one loop with one delta
         (the `act` lock), which is the one waveform R4 asks for;
       - a class on which an ion RESTS for the plan (a static ion, or one whose goal it
         already is) is closed: nothing departs from or enters it, because its resting
         ion would have to idle while its channel-mates move.

     Empty on every device whose channels have switches, and then nothing below changes. *)
  tied : (string, int) Hashtbl.t;
  frozen : (int, unit) Hashtbl.t;
}

let bump tbl k n =
  Hashtbl.replace tbl k (n + try Hashtbl.find tbl k with Not_found -> 0)

let count tbl k = try Hashtbl.find tbl k with Not_found -> 0

(* `Arch.tied_classes`, memoised per document: the router asks for it once per layer and
   per priority order, and the answer never changes. *)
let tied_memo : (string, (string, int) Hashtbl.t) Hashtbl.t = Hashtbl.create 4

let tied_of (a : Arch.t) =
  let k = a.name ^ "\x00" ^ a.sha256 in
  match Hashtbl.find_opt tied_memo k with
  | Some t -> t
  | None ->
    let t = Arch.tied_classes a in
    Hashtbl.replace tied_memo k t;
    t

let is_tied (r : resv) s = Hashtbl.mem r.tied s

(* Is `s` on a class that nothing may leave or enter in this plan? *)
let closed (r : resv) s =
  match Hashtbl.find_opt r.tied s with
  | Some k -> Hashtbl.mem r.frozen k
  | None -> false

let fresh ?(tied = Hashtbl.create 1) ~uniform horizon =
  {
    occ = Hashtbl.create 256;
    junc = Hashtbl.create 256;
    seg = Hashtbl.create 256;
    edge = Hashtbl.create 256;
    act = Hashtbl.create 64;
    wave = Hashtbl.create 64;
    uniform;
    horizon;
    tied;
    frozen = Hashtbl.create 4;
  }

(* Can `ion` sit at `site` at time `t`?  Capacity is the R1 bound. *)
let site_free (a : Arch.t) (r : resv) site t =
  count r.occ (site, t) < Arch.eff_capacity a site

(* Can `ion` take `hop` departing at time `t` (arriving at `t+1`)? *)
let hop_free (a : Arch.t) (li : _) (c : sigctx) (r : resv) src (h : Traps.hop) t =
  site_free a r h.dst (t + 1)
  (* R4's tied channels: never into or out of a closed class, and out of a tied site only
     ALONG a path -- a move off the path is not one the conveyor's waveform makes *)
  && (Hashtbl.length r.tied = 0
     || ((not (closed r src)) && (not (closed r h.dst))
        && ((not (is_tied r src)) || action_of li src h.dst <> None)))
  && ((not r.uniform)
     ||
     match Hashtbl.find_opt r.wave t with
     | None -> true
     | Some w -> String.equal w (hop_signature c src h))
  && List.for_all (fun j -> count r.junc (j, t) < 1) h.junctions
  && List.for_all
       (fun s ->
         let cap =
           match List.find_opt (fun (sg : Arch.segment) -> sg.sid = s) a.segments with
           | Some sg -> sg.seg_capacity
           | None -> 1
         in
         count r.seg (s, t) < cap)
       h.via
  && (not (Hashtbl.mem r.edge (h.dst, src, t)))
  &&
  match action_of li src h.dst with
  | None -> true
  | Some act -> (
    match Hashtbl.find_opt r.act (act.loop, t) with
    | None -> true
    | Some d -> d = act.delta)

let reserve_hop (li : _) (c : sigctx) (r : resv) src (h : Traps.hop) t =
  bump r.occ (h.dst, t + 1) 1;
  List.iter (fun j -> bump r.junc (j, t) 1) h.junctions;
  List.iter (fun s -> bump r.seg (s, t) 1) h.via;
  Hashtbl.replace r.edge (src, h.dst, t) ();
  (* the first ion to move in cycle t chooses its waveform; every later one matches it
     or waits, so the slot is uniform by the time it is emitted *)
  if r.uniform && not (Hashtbl.mem r.wave t) then
    Hashtbl.replace r.wave t (hop_signature c src h);
  match action_of li src h.dst with
  | None -> ()
  | Some act -> Hashtbl.replace r.act (act.loop, t) act.delta

(* An ion that is not moving occupies its trap for the whole layer. *)
let reserve_static (r : resv) site from_t =
  for t = from_t to r.horizon do
    bump r.occ (site, t) 1
  done

(* ------------------------------------------------------------------ space-time A* *)

type step = { at : string; t : int; hop : Traps.hop option; parent : int }

(* The open set, ordered exactly as the list it replaces was.

   The frontier used to be a list: O(n) to find the minimum, O(n) to remove it, and the
   node store grew by `Array.append`, which is O(n) per push.  All three are fine at a
   horizon of fifty and none of them is at four hundred, and locking one waveform per
   cycle is precisely what pushes the horizon there -- a layer that has to wait for its
   waveform explores the wait states of every trap.  The key is `(f, -index)` so that the
   minimum is the same state the list scan used to pick: lowest f, and among equal f the
   most recently pushed. *)
module Open = Set.Make (struct
  type t = int * int

  let compare = compare
end)

(* Returns the hops PAIRED WITH THE CYCLE THEY DEPART IN, and the arrival time.
   Returning a bare hop list would throw away every wait the reservation table just
   computed, and the caller would re-index the hops by list position -- which is exactly
   the bug that let two ions cross one segment in opposite directions in one cycle, in a
   router whose whole point is that it cannot. *)
let plan_one (a : Arch.t) (t : Traps.t) (d : Traps.dists) (li : _) (c : sigctx)
    (r : resv) ~(ion : string) ~(src : string) ~(goal : string) :
    ((int * Traps.hop) list * int) option =
  ignore ion;
  let h_of s = match Traps.dist d s goal with Some k -> k | None -> 1_000_000 in
  (* an ion that came to rest on a tied site would idle while its channel-mates move *)
  if h_of src >= 1_000_000 || is_tied r goal then None
  else begin
    let dummy = { at = ""; t = 0; hop = None; parent = -1 } in
    let store = ref (Array.make 256 dummy) in
    let n_nodes = ref 0 in
    let push s =
      let cap = Array.length !store in
      if !n_nodes = cap then begin
        let bigger = Array.make (2 * cap) dummy in
        Array.blit !store 0 bigger 0 cap;
        store := bigger
      end;
      !store.(!n_nodes) <- s;
      incr n_nodes
    in
    let nodes i = (!store).(i) in
    push { at = src; t = 0; hop = None; parent = -1 };
    let seen = Hashtbl.create 256 in
    Hashtbl.replace seen (src, 0) ();
    (* a priority queue over f = t + h; the state space is (traps × horizon) *)
    let frontier = ref (Open.singleton (h_of src, 0)) in
    let answer = ref None in
    while !answer = None && not (Open.is_empty !frontier) do
      let ((_, i) as top) = Open.min_elt !frontier in
      frontier := Open.remove top !frontier;
      let i = -i in
      let cur = nodes i in
      (* Arriving is not enough: the ion PARKS at its goal for the rest of the layer, so
         the goal must have room at every later cycle too.  Checking only the arrival
         instant lets an ion settle into a trap another ion is still going to transit --
         which is how three ions ended up in a capacity-2 trap while every individual
         check passed. *)
      let can_park () =
        let ok = ref true in
        for tt = cur.t to r.horizon do
          if not (site_free a r goal tt) then ok := false
        done;
        !ok
      in
      if cur.at = goal && can_park () then answer := Some i
      else if cur.t < r.horizon then begin
        (* wait -- never on a tied site: an ion is on one only in transit *)
        if
          site_free a r cur.at (cur.t + 1)
          && (not (Hashtbl.mem seen (cur.at, cur.t + 1)))
          && not (is_tied r cur.at)
        then begin
          Hashtbl.replace seen (cur.at, cur.t + 1) ();
          push { at = cur.at; t = cur.t + 1; hop = None; parent = i };
          frontier :=
            Open.add (cur.t + 1 + h_of cur.at, -(!n_nodes - 1)) !frontier
        end;
        (* hop *)
        List.iter
          (fun (h : Traps.hop) ->
            if
              (not (Hashtbl.mem seen (h.dst, cur.t + 1)))
              && hop_free a li c r cur.at h cur.t
            then begin
              Hashtbl.replace seen (h.dst, cur.t + 1) ();
              push { at = h.dst; t = cur.t + 1; hop = Some h; parent = i };
              frontier := Open.add (cur.t + 1 + h_of h.dst, -(!n_nodes - 1)) !frontier
            end)
          (Traps.neighbours t cur.at)
      end
    done;
    match !answer with
    | None ->
      if Sys.getenv_opt "QCCDC_DEBUG" <> None then begin
        Printf.eprintf "  [route] %s %s->%s: explored %d states, horizon %d
" ion src
          goal !n_nodes r.horizon;
        let cap = Arch.eff_capacity a goal in
        for tt = 0 to min 6 r.horizon do
          Printf.eprintf "    t=%d occ(%s)=%d/%d act=%s
" tt goal (count r.occ (goal, tt))
            cap
            (String.concat ","
               (Hashtbl.fold
                  (fun (l, t2) dd acc ->
                    if t2 = tt then Printf.sprintf "%s:%+d" l dd :: acc else acc)
                  r.act []))
        done
      end;
      None
    | Some i ->
      let rec unwind j acc =
        let n = nodes j in
        if n.parent < 0 then acc
        else unwind n.parent ((n.t - 1, n.hop) :: acc)
      in
      let steps = unwind i [] in
      (* Commit what the path consumes, walking it forward so the departure trap of each
         hop is known exactly rather than reconstructed.  Waiting reserves occupancy too:
         an ion parked mid-route still fills a slot in its trap, and forgetting that is
         how a router produces a schedule that R1 rejects. *)
      let cur = ref src in
      List.iter
        (fun (t0, hop) ->
          match hop with
          | None -> bump r.occ (!cur, t0 + 1) 1
          | Some (h : Traps.hop) ->
            reserve_hop li c r !cur h t0;
            cur := h.dst)
        steps;
      let arrive = (nodes i).t in
      (* the final hop already reserved the arrival cycle, so parking starts after it;
         reserving from `arrive` would double-count the ion in its own trap *)
      reserve_static r goal (if steps = [] then arrive else arrive + 1);
      Some
        ( List.filter_map
            (fun (t0, h) -> match h with Some hh -> Some (t0, hh) | None -> None)
            steps,
          arrive )
  end

(* ------------------------------------------------------------------ a layer *)

(* `targets` gives, for each ion that must move, where it must end up.  Every other ion
   stands still and is an obstacle.  Returns the cycles, in order. *)
let plan_with ?(hold = false) ?deferred (a : Arch.t) (t : Traps.t) (d : Traps.dists)
    ~(pos : (string, string) Hashtbl.t)
    ~(targets : (string * string) list) ~(horizon : int) ~(ordered : (string * string) list)
    ~(uniform : bool) ~(strict : bool) : layer_plan =
  let li = loop_index a in
  let ctx = sigctx a in
  let r = fresh ~tied:(tied_of a) ~uniform horizon in
  let moving = List.map fst targets in
  Hashtbl.iter
    (fun ion site -> if not (List.mem ion moving) then reserve_static r site 0)
    pos;
  (* a class on which an ion rests for the whole plan is closed to every mover; decided
     before anyone is planned, or an earlier ion could cross a class a later one freezes *)
  if Hashtbl.length r.tied > 0 then
    Hashtbl.iter
      (fun ion site ->
        let resting =
          (not (List.mem ion moving))
          || List.exists (fun (i, g) -> i = ion && g = site) targets
        in
        match Hashtbl.find_opt r.tied site with
        | Some k when resting -> Hashtbl.replace r.frozen k ()
        | _ -> ())
      pos;
  (* The movers occupy their start at t=0.  With `hold`, each holds its start for the whole
     plan until its own turn comes (below), as an ion that is not moving does.

     Without it, an ion planned early may route THROUGH the trap of a mover planned later,
     at t=1, as though that mover had already gone; when the later mover's turn comes it
     can neither stay where it is nor leave, and A* gives up after one or two states.  On a
     bivariate-bicycle round on a junction lattice (BB72: 144 ions, 112 of them moving in
     its first layer) every priority order, placement and trap order failed that way
     (2026-12-03).  Holding the starts means every mover can at least wait where it is; the
     price is that an early ion may not pass through a full trap whose ions leave later,
     which is why only `plan_pieces` holds them, where an ion that finds no path waits for
     the next piece (`deferred`). *)
  List.iter
    (fun (ion, _) ->
      if hold then reserve_static r (Hashtbl.find pos ion) 0
      else bump r.occ (Hashtbl.find pos ion, 0) 1)
    targets;

  let per_ion = Hashtbl.create 16 in
  List.iter
    (fun (ion, goal) ->
      let src = Hashtbl.find pos ion in
      if src = goal then begin
        (* An operand ALREADY at the meeting trap still occupies it.  It is in `targets`,
           so the static loop skipped it, and with no path to commit it reserved nothing
           -- leaving its trap invisible and letting later ions pile in past capacity.
           That is how three ions ended up in a capacity-2 trap. *)
        if not hold then reserve_static r goal 0;   (* held already, for the whole plan *)
        Hashtbl.replace per_ion ion ([], 0)
      end
      else begin
        (* held until now: from t=1 on, the path committed below says where it is *)
        if hold then for tt = 1 to r.horizon do bump r.occ (src, tt) (-1) done;
        match (plan_one a t d li ctx r ~ion ~src ~goal, deferred) with
        | Some (hops, arrive), _ ->
          Hashtbl.replace per_ion ion (hops, arrive)
        | None, Some later when hold ->
          (* `deferred` (`plan_pieces`): it stays where it is for this whole plan, held as
             it was until its turn, and goes in a later piece *)
          for tt = 1 to r.horizon do bump r.occ (src, tt) 1 done;
          later := (ion, goal) :: !later
        | None, _ ->
          raise
            (Unroutable
               (Printf.sprintf "%s cannot reach %s from %s within %d cycles" ion goal src
                  horizon))
      end)
    ordered;

  (* Lay the hops out at THEIR OWN cycle.  A hop departing at layer-local time t0 goes in
     slot t0 -- never at its position in the ion's hop list, which is a different number
     the moment the ion waits for anything. *)
  let span = Hashtbl.fold (fun _ (_, arrive) acc -> max acc arrive) per_ion 0 in
  let cycles = Array.make (max span 0) [] in
  Hashtbl.iter
    (fun ion (hops, _) ->
      let at = ref (Hashtbl.find pos ion) in
      List.iter
        (fun (t0, (h : Traps.hop)) ->
          cycles.(t0) <- { ion; src = !at; dst = h.dst; via = h.via } :: cycles.(t0);
          at := h.dst)
        hops)
    per_ion;
  let arrivals =
    Hashtbl.fold
      (fun ion (hops, _) acc ->
        let final =
          List.fold_left (fun _ (_, (h : Traps.hop)) -> h.dst) (Hashtbl.find pos ion) hops
        in
        (ion, final) :: acc)
      per_ion []
  in
  let slots =
    Array.to_list cycles |> List.map List.rev |> List.filter (fun m -> m <> [])
  in
  (* One cycle is one waveform (R22).  Whether the SPLIT runs is a property of the
     DEVICE -- only a `control.model = "direct"` machine may play two waveforms at once
     -- and not of `r.uniform`, which says merely whether the search had the lock on.
     Tying the two together is how the lock-off rung of `plan_layer` once emitted mixed
     slots and failed R22 outright. *)
  let out =
    if control_model a = "direct" then List.map (fun ms -> { moves = ms }) slots
    else begin
      let occ = Hashtbl.create 64 in
      Hashtbl.iter
        (fun _ site ->
          Hashtbl.replace occ site
            (1 + (try Hashtbl.find occ site with Not_found -> 0)))
        pos;
      let acc = ref [] in
      List.iter
        (fun ms ->
          List.iter
            (fun g -> acc := { moves = g } :: !acc)
            (split_slot a ctx ~cls:shuttle_cls ~occ ms))
        slots;
      List.rev !acc
    end
  in
  (* Replay the plan and check occupancy against R1 before handing it back.
     The reservation table is meant to guarantee this, but a table and the plan derived
     from it are two different objects, and only one of them is what the machine runs.
     Checking the plan itself is what turns a reservation bug from a rule failure three
     stages downstream into an exception here, naming the trap.

     It replays the EMITTED cycles, not the time slots.  A slot that only simultaneity
     could execute -- four groups rotating through full traps, whichever goes first
     overfills the next -- is legal as a slot and illegal as the cycles it is emitted as,
     and that residue is exactly what the post-hoc pass shipped and R1 then caught.
     Failing here instead hands the layer back to `plan_layer`, which has three more
     priority orders and a bigger horizon to try. *)
  let live = Hashtbl.copy pos in
  List.iteri
    (fun k (cy : cycle) ->
      List.iter (fun (m : move) -> Hashtbl.replace live m.ion m.dst) cy.moves;
      let occ = Hashtbl.create 32 in
      Hashtbl.iter
        (fun _ site ->
          Hashtbl.replace occ site (1 + (try Hashtbl.find occ site with Not_found -> 0)))
        live;
      Hashtbl.iter
        (fun site n ->
          let cap = Arch.eff_capacity a site in
          if n > cap then
            raise
              (Unroutable
                 (Printf.sprintf
                    "plan is illegal: after layer-cycle %d, %s holds %d ions (capacity                      %d): %s [targets: %s]"
                    k site n cap
                    (String.concat ","
                       (Hashtbl.fold
                          (fun i s2 acc -> if s2 = site then i :: acc else acc)
                          live []))
                    (String.concat ","
                       (List.map (fun (i, g) -> i ^ "->" ^ g) targets)))))
        occ)
    (if strict then out else List.map (fun ms -> { moves = ms }) slots);
  { cycles = out; arrivals; slots = List.length slots }

(* ------------------------------------------------------------------ instances
 *
 * A routing sub-problem, serialised for the SAT oracle.
 *
 * The graph travels WITH the instance rather than being rebuilt on the other side.  That
 * is the whole point: an optimality gap measured against a solver that reconstructed the
 * trap graph slightly differently is not a gap, it is two different problems.  So the
 * hops, the capacities, the junctions each hop crosses and the R4d action signature of
 * every directed hop are all written out explicitly, and the solver reads what the router
 * actually used. *)

let instance_json (a : Arch.t) (t : Traps.t) ~(pos : (string, string) Hashtbl.t)
    ~(targets : (string * string) list) ~(horizon : int) ~(heuristic : int) : Yojson.Safe.t
    =
  let li = loop_index a in
  let hops =
    List.concat_map
      (fun src ->
        List.map
          (fun (h : Traps.hop) ->
            let act =
              match action_of li src h.dst with
              | None -> `Null
              | Some x -> `List [ `String x.loop; `Int x.delta ]
            in
            `Assoc
              [
                ("from", `String src);
                ("to", `String h.dst);
                ("via", `List (List.map (fun v -> `String v) h.via));
                ("junctions", `List (List.map (fun j -> `String j) h.junctions));
                ("action", act);
              ])
          (Traps.neighbours t src))
      t.sites
  in
  `Assoc
    [
      ("arch", `String a.name);
      ( "capacity",
        `Assoc (List.map (fun s -> (s, `Int (Arch.eff_capacity a s))) t.sites) );
      ( "segment_capacity",
        `Assoc
          (List.map (fun (sg : Arch.segment) -> (sg.sid, `Int sg.seg_capacity)) a.segments)
      );
      ("hops", `List hops);
      ("start", `Assoc (Hashtbl.fold (fun i s acc -> (i, `String s) :: acc) pos []));
      ("targets", `Assoc (List.map (fun (i, g) -> (i, `String g)) targets));
      ("horizon", `Int horizon);
      ("heuristic_makespan", `Int heuristic);
    ]

(* Priority order is not a detail on a closed loop.

   Prioritised planning routes ions one at a time, and an ion that reaches its goal PARKS
   there for the rest of the layer.  Park it on the short arc between another ion and its
   goal and that ion has to go the long way round -- on `h2_racetrack` the SAT oracle
   caught exactly this: 43 cycles where 5 suffice, because one order happened to block
   the other ion.  No single order avoids it, so several are tried and the best kept.

   The lower bound is what makes this cheap: the moment a plan matches it, it is optimal
   and the rest of the orders are not attempted.

   What is compared is the number of EMITTED cycles, after the uniformity split -- one
   waveform each -- and not the number of time slots.  Those are the cycles the machine
   runs, so an order that needs one more slot but leaves every slot uniform beats an
   order that packs four directions into three.  It also means the early exit almost
   never fires on a lattice, where a slot rarely holds one waveform; all four orders are
   tried, and the best is the one with the fewest waveforms. *)
let plan_orders (a : Arch.t) (t : Traps.t) (d : Traps.dists) ~(pos : (string, string) Hashtbl.t)
    ~(targets : (string * string) list) ~(horizon : int) ~(uniform : bool) ~(strict : bool)
    : layer_plan =
  let reach (i, g) =
    match Traps.dist d (Hashtbl.find pos i) g with Some x -> x | None -> 0
  in
  let lower = List.fold_left (fun acc tg -> max acc (reach tg)) 0 targets in
  let by cmp = List.sort cmp targets in
  let orders =
    [
      by (fun x y -> compare (reach y) (reach x));  (* furthest first *)
      by (fun x y -> compare (reach x) (reach y));  (* nearest first *)
      targets;                                      (* as the gates named them *)
      List.rev targets;
    ]
  in
  let best = ref None in
  let last_err = ref None in
  (try
     List.iter
       (fun ordered ->
         match plan_with a t d ~pos ~targets ~horizon ~ordered ~uniform ~strict with
         | p ->
           let n = List.length p.cycles in
           (match !best with
           | Some (bn, _) when bn <= n -> ()
           | _ -> best := Some (n, p));
           if n <= lower then raise Exit
         | exception Unroutable m -> last_err := Some m)
       orders
   with Exit -> ());
  match !best with
  | Some (_, p) -> p
  | None -> (
    match !last_err with
    | Some m -> raise (Unroutable m)
    | None -> raise (Unroutable "no priority order produced a plan"))

(* Leavers before arrivals: `order` with every ion put after the movers that leave its goal
   (a depth-first topological order; a cycle of traps, each waiting on the next, is broken
   where the order meets it).  With the starts held (`plan_with ~hold`) an ion can park
   only where nobody yet unplanned still stands, so a trap's leavers must be planned before
   its arrivals. *)
let vacate_first ~(pos : (string, string) Hashtbl.t) (targets : (string * string) list) order =
  let leavers = Hashtbl.create 64 in
  List.iter
    (fun (i, g) ->
      let s = Hashtbl.find pos i in
      if s <> g then Hashtbl.add leavers s (i, g))
    targets;
  let state = Hashtbl.create 64 and out = ref [] in
  let rec visit ((i, g) as tg) =
    if not (Hashtbl.mem state i) then begin
      Hashtbl.replace state i ();
      List.iter (fun ((j, _) as y) -> if j <> i then visit y) (Hashtbl.find_all leavers g);
      out := tg :: !out
    end
  in
  List.iter visit order;
  List.rev !out

(* A layer in PIECES, one after another in time -- the last rung, for a layer no single
   prioritised plan can carry.  Measured on BB72's bivariate-bicycle round on a junction
   lattice (2026-12-03): 112 to 144 of its 144 ions move in every layer, and no priority
   order, placement or rotation routed the first.

   Each piece is one prioritised plan in which every mover holds its start until its turn
   (`plan_with ~hold`), so that it can always wait where it is.  A mover that finds no path
   is not a failure but DEFERRED: it stays where it is for the whole piece, an obstacle like
   any idle ion, and the next piece starts where this one ended with the deferred ions
   alone to move.  Of the four priority orders each piece keeps the one that defers fewest
   ions, then the one with fewest cycles.

   A piece that moves nobody, even with the horizon doubled, means the ions left are WALLED
   IN: on a lattice a full trap is a wall, and the walls are ions that do not move this
   layer -- idle ones, and pairs already at their meeting trap.  So the next piece MAKES
   WAY first: along each stuck ion's way to its goal crossing the fewest full traps, one ion
   of every full trap steps aside into the nearest empty trap it can reach.  It goes back
   once every mover has arrived, and not before: stepping back while the ion it made way
   for is still stuck walls that ion in again.  Every ion steps back, idle or not: an
   operand already at its meeting trap is not among the targets (nothing has to move it),
   and its gate needs it there -- an idle ion left where it stepped aside was a gate's
   operand missing (2026-12-03).  A wall made of stuck ions alone is left for them to
   clear.  If making way moves nobody either, or the layer runs past `max_pieces`, the
   layer is refused -- and at once if a mover is bound for a trap that ions staying there
   already fill, which no piece can change (`never`).

   The plan handed back is the pieces' cycles end to end, with every target's final trap
   as its arrival, which is what `Stages.check_transport` replays; every other ion ends the
   layer where it began it. *)
let plan_pieces (a : Arch.t) (t : Traps.t) (d : Traps.dists)
    ~(pos : (string, string) Hashtbl.t) ~(targets : (string * string) list) ~(horizon : int)
    ~(uniform : bool) ~(strict : bool) : layer_plan =
  let max_pieces = 64 in
  let start = pos in
  let pos = Hashtbl.copy pos in
  let movers left = List.filter (fun (i, g) -> Hashtbl.find pos i <> g) left in
  let reach (i, g) = match Traps.dist d (Hashtbl.find pos i) g with Some x -> x | None -> 0 in
  let piece ?(first = []) left h =
    let by cmp = List.sort cmp left in
    let lead o = first @ List.filter (fun x -> not (List.mem x first)) o in
    let orders =
      [
        by (fun x y -> compare (reach y) (reach x));
        by (fun x y -> compare (reach x) (reach y));
        left;
        List.rev left;
      ]
    in
    List.fold_left
      (fun best order ->
        let later = ref [] in
        match
          plan_with ~hold:true ~deferred:later a t d ~pos ~targets:left ~horizon:h
            ~ordered:(vacate_first ~pos left (lead order)) ~uniform ~strict
        with
        | p -> (
          let k = List.length !later and n = List.length p.cycles in
          match best with
          | Some (bk, bn, _, _) when bk < k || (bk = k && bn <= n) -> best
          | _ -> Some (k, n, p, List.rev !later))
        | exception Unroutable _ -> best)
      None orders
  in
  (* where every ion that stepped aside came from: it goes back there once every mover is
     where it is going, and not before -- stepping back while the ion it made way for is
     still stuck walls that ion in again, and the two would take turns until `max_pieces` *)
  let home = Hashtbl.create 64 in
  (* Who steps aside for the ions in `left`, and to where: [ion, refuge].

     For each stuck ion, its way to its goal crossing the fewest full traps; for each full
     trap on it, one ion that is neither stuck nor has stepped aside already this layer (or
     two ions would take turns stepping aside for each other), bound for the nearest empty
     trap it can reach.  It reaches it through traps with room and no stuck ion's goal: a
     goal fills up, and a refuge behind one is a pocket the ion could not leave to go back.
     A wall with no such ion or no such refuge is a trap the way must go round: the way is
     sought again without it, up to `tries` times. *)
  let make_way left =
    let tries = 6 in
    let occ = Hashtbl.create 256 and at = Hashtbl.create 256 in
    Hashtbl.iter
      (fun i s ->
        bump occ s 1;
        Hashtbl.add at s i)
      pos;
    let full s = count occ s >= Arch.eff_capacity a s in
    let is_tied_site s = Hashtbl.mem (tied_of a) s in
    let stuck = Hashtbl.create 64 and wanted = Hashtbl.create 64 in
    List.iter
      (fun (i, g) ->
        Hashtbl.replace stuck i ();
        Hashtbl.replace wanted g ())
      left;
    (* the way from `src` to `goal` that crosses the fewest full traps and none of `round`
       (Dijkstra, a full trap other than the goal costing one), as the traps on it *)
    let way round src goal =
      let module Q = Set.Make (struct
        type t = int * string

        let compare = compare
      end) in
      let best = Hashtbl.create 256 and parent = Hashtbl.create 256 in
      Hashtbl.replace best src 0;
      let q = ref (Q.singleton (0, src)) and found = ref false in
      while (not !found) && not (Q.is_empty !q) do
        let ((c, s) as top) = Q.min_elt !q in
        q := Q.remove top !q;
        if s = goal then found := true
        else if c = Hashtbl.find best s then
          List.iter
            (fun (h : Traps.hop) ->
              if not (Hashtbl.mem round h.dst) then begin
                let c' = c + if h.dst <> goal && full h.dst then 1 else 0 in
                match Hashtbl.find_opt best h.dst with
                | Some b when b <= c' -> ()
                | _ ->
                  Hashtbl.replace best h.dst c';
                  Hashtbl.replace parent h.dst s;
                  q := Q.add (c', h.dst) !q
              end)
            (Traps.neighbours t s)
      done;
      if not !found then None
      else
        let rec back s acc =
          if s = src then acc else back (Hashtbl.find parent s) (s :: acc)
        in
        Some (back goal [])
    in
    let on_way = Hashtbl.create 256 and taken = Hashtbl.create 64 in
    let refuge w =
      let seen = Hashtbl.create 64 and q = Queue.create () and found = ref None in
      Hashtbl.replace seen w ();
      Queue.add w q;
      while !found = None && not (Queue.is_empty q) do
        let s = Queue.pop q in
        List.iter
          (fun (h : Traps.hop) ->
            let x = h.dst in
            if !found = None && not (Hashtbl.mem seen x) && not (Hashtbl.mem wanted x) then begin
              Hashtbl.replace seen x ();
              if
                count occ x = 0 && Arch.eff_capacity a x >= 1
                && (not (Hashtbl.mem on_way x)) && (not (Hashtbl.mem taken x))
                && not (is_tied_site x)
              then found := Some x
              else if not (full x) then Queue.add x q
            end)
          (Traps.neighbours t s)
      done;
      !found
    in
    let movable w =
      List.find_opt
        (fun i -> (not (Hashtbl.mem stuck i)) && not (Hashtbl.mem home i))
        (Hashtbl.find_all at w)
    in
    (* the evictions that clear one stuck ion's way, committed only if every wall on it
       clears; else the first wall that does not is gone round *)
    let clear (i, g) =
      let round = Hashtbl.create 8 in
      let rec attempt k =
        if k <= 0 then []
        else
          match way round (Hashtbl.find pos i) g with
          | None -> []
          | Some path ->
            List.iter (fun s -> Hashtbl.replace on_way s ()) path;
            let rec walls acc = function
              | [] -> Ok (List.rev acc)
              | s :: rest when s = g || not (full s) -> walls acc rest
              | s :: rest -> (
                match movable s with
                | Some e when not (List.mem_assoc e acc) -> (
                  match refuge s with
                  | Some r ->
                    Hashtbl.replace taken r ();
                    walls ((e, r) :: acc) rest
                  | None -> Error (s, acc))
                | _ -> Error (s, acc))
            in
            match walls [] path with
            | Ok evict -> evict
            | Error (s, acc) ->
              List.iter (fun (_, r) -> Hashtbl.remove taken r) acc;
              List.iter (fun x -> Hashtbl.remove on_way x) path;
              Hashtbl.replace round s ();
              attempt (k - 1)
      in
      attempt tries
    in
    List.concat_map clear left
  in
  let rec go left h cycles slots n_pieces =
    let left = movers left in
    let debug = Sys.getenv_opt "QCCDC_DEBUG" <> None in
    let refuse why =
      raise
        (Unroutable
           (Printf.sprintf "%d of %d movers find no path in piece %d, within %d cycles%s"
              (List.length left) (List.length targets) (n_pieces + 1) h why))
    in
    let advance (p : layer_plan) =
      List.iter (fun (i, s) -> Hashtbl.replace pos i s) p.arrivals
    in
    let back =
      if left <> [] then []
      else
        Hashtbl.fold (fun i w acc -> if Hashtbl.find pos i <> w then (i, w) :: acc else acc) home []
        |> List.sort compare
    in
    (* the movers that can never park: their goal is full of ions that stay where they are,
       or of movers that can never leave it (a fixpoint).  Nothing a piece or a step aside
       does changes that, so the layer is refused at once rather than after every piece has
       tried -- an undock bound for a home other ions have since filled is the usual one, and
       its caller keeps the ions where they are (2026-12-03) *)
    let never =
      let moving = Hashtbl.create 64 in
      List.iter (fun (i, g) -> Hashtbl.replace moving i g) left;
      let stays = Hashtbl.create 64 in
      let rec fix () =
        let grew = ref false in
        List.iter
          (fun (i, g) ->
            if not (Hashtbl.mem stays i) then begin
              let held =
                Hashtbl.fold
                  (fun j s n ->
                    if s = g && ((not (Hashtbl.mem moving j)) || Hashtbl.mem stays j) then n + 1
                    else n)
                  pos 0
              in
              if held >= Arch.eff_capacity a g then begin
                Hashtbl.replace stays i ();
                grew := true
              end
            end)
          left;
        if !grew then fix ()
      in
      fix ();
      Hashtbl.length stays
    in
    if never > 0 then
      refuse (Printf.sprintf ", %d of them bound for a trap full of ions that stay" never)
    else if left = [] && back = [] then begin
      if debug then
        Printf.eprintf "  [route] layer planned in %d pieces, %d cycles (%d movers)\n" n_pieces
          (List.fold_left (fun acc c -> acc + List.length c) 0 cycles)
          (List.length (List.filter (fun (i, g) -> Hashtbl.find start i <> g) targets));
      {
        cycles = List.concat (List.rev cycles);
        arrivals = List.map (fun (i, _) -> (i, Hashtbl.find pos i)) targets;
        slots;
      }
    end
    else if left = [] then go back horizon cycles slots n_pieces
    else if n_pieces >= max_pieces then refuse (Printf.sprintf " (%d pieces)" max_pieces)
    else
      match piece left h with
      | Some (k, _, p, later) when k < List.length left ->
        advance p;
        go later horizon (p.cycles :: cycles) (slots + p.slots) (n_pieces + 1)
      | _ when h = horizon -> go left (2 * h) cycles slots n_pieces
      | _ -> (
        let evict = make_way left in
        if evict = [] then refuse ", and nothing walling them in can step aside"
        else
          let ts = evict @ left in
          match piece ~first:evict ts h with
          | Some (k, _, p, later) when k < List.length ts ->
            List.iter
              (fun (i, _) ->
                if not (Hashtbl.mem home i) then Hashtbl.replace home i (Hashtbl.find pos i))
              evict;
            advance p;
            if debug then
              Printf.eprintf "  [route] piece %d makes way: %d of %d ions step aside for %d\n"
                (n_pieces + 1)
                (List.length (List.filter (fun (i, _) -> not (List.mem_assoc i later)) evict))
                (List.length evict) (List.length left);
            go
              (List.filter (fun (i, _) -> not (List.mem_assoc i evict)) later)
              horizon (p.cycles :: cycles) (slots + p.slots) (n_pieces + 1)
          | _ -> refuse ", and making way moved nobody")
  in
  go targets horizon [] 0 0

(* Rung 4 of `plan_layer`, routing a layer in pieces, is on only while this is set: by
   `Compile.run_pieces` and nothing else. *)
let pieces = ref false

(* Four ways to plan a layer, hardest constraint first.

   Locking one waveform per cycle costs cycles -- an ion whose hop plays a different
   waveform from the one this slot already carries waits for the next -- and on a lattice
   carrying 216 ions it can cost a layer its plan outright: with the movers planned one
   at a time, the early cycles fill up with other ions' waveforms and a late ion runs out
   of horizon before it runs out of road.  That is a real limit of prioritised planning,
   not of the rule, and the answer is to fall back rather than to fail:

     1. the waveform lock on, with the horizon doubled once if the layer needs it
     2. the lock off, so the layer is scheduled by conflict as it always was, and
        `split_slot` uniformises the slots afterwards -- STRICT, so a slot whose groups
        cannot be ordered legally is rejected here and another priority order is tried
     3. the lock off and the residue tolerated, which is what this router did before R22

     4. in pieces (`plan_pieces`), in place of rung 3, and only when `pieces` is set: by
        `Compile.run_pieces`, `qccdc compile`'s very last fallback, after the split rung

   Rungs 1 and 2 both guarantee R1 on the emitted cycles, because `plan_with ~strict`
   replays them.  Rung 3 exists so that a layer no arrangement can make both uniform and
   legal still produces a programme -- reported by the verifier rather than lost.  Rung 4
   is strict too, every piece of it, so where it is on a tolerated residue is not needed.
   It is off unless asked for: a circuit that compiled before compiles to the same program,
   and seven Goal 3 lattice points (surface7 and hgp58) compile today only through the
   split rung, which a layer routed in pieces earlier would pre-empt (2026-12-03).

   The horizon is raised ON DEMAND rather than set high to begin with: the A* state space
   is (traps x horizon), so a horizon sized for the worst layer would be paid by every
   easy one. *)
let plan_layer ?(tolerate = true) (a : Arch.t) (t : Traps.t) (d : Traps.dists)
    ~(pos : (string, string) Hashtbl.t) ~(targets : (string * string) list) ~(horizon : int) :
    layer_plan =
  let try_rung ~uniform ~strict ~doublings =
    let rec go h tries =
      match plan_orders a t d ~pos ~targets ~horizon:h ~uniform ~strict with
      | p -> p
      | exception Unroutable m ->
        if tries <= 0 then raise (Unroutable m) else go (2 * h) (tries - 1)
    in
    go horizon doublings
  in
  let fell_back rung m =
    if Sys.getenv_opt "QCCDC_DEBUG" <> None then
      Printf.eprintf "  [route] layer falls back to rung %d (%d movers): %s
" rung
        (List.length targets) m
  in
  let in_pieces m =
    fell_back 4 m;
    let lock = control_model a <> "direct" in
    plan_pieces a t d ~pos ~targets ~horizon ~uniform:lock ~strict:lock
  in
  if control_model a = "direct" then
    match try_rung ~uniform:false ~strict:false ~doublings:0 with
    | p -> p
    | exception Unroutable m when !pieces -> in_pieces m
  else
    match try_rung ~uniform:true ~strict:true ~doublings:1 with
    | p -> p
    | exception Unroutable m1 -> (
      fell_back 2 m1;
      match try_rung ~uniform:false ~strict:true ~doublings:1 with
      | p -> p
      | exception Unroutable m2 when !pieces -> in_pieces m2
      | exception Unroutable m2 ->
        (* `~tolerate:false` (the compiler's split rung): a caller that can route fewer ions
           instead would rather be told than handed a plan the verifier rejects *)
        if not tolerate then raise (Unroutable m2);
        fell_back 3 m2;
        try_rung ~uniform:false ~strict:false ~doublings:0)
