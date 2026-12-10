import EndpointProjection
import Mathlib.Data.List.Sublists

namespace QCCD.Distributed.LocalFeedback

open Lean Circuit EndpointProjection
open QCCD.Dynamic.TimeOrder (byStart insert)

abbrev Row := Job × Nat
abbrev Line := Option Nat × String
abbrev Outcomes := Nat → Bool

def assign (a : Outcomes) (e : Row) : Row :=
  ({e.1 with negative := a (3*e.2), m1 := a (3*e.2+1), m2 := a (3*e.2+2)}, e.2)

def specialize (jobs : List Job) (a : Outcomes) :=
  jobs.zipIdx.map fun e ↦ (assign a e).1

private theorem indexed (jobs : List Job) (a : Outcomes) (i : Nat) :
    ((jobs.zipIdx i).map fun e ↦ (assign a e).1).zipIdx i =
      (jobs.zipIdx i).map (assign a) := by
  induction jobs generalizing i with
  | nil => simp
  | cons j js ih => simp only [List.zipIdx_cons,List.map_cons,ih]; rfl

private def start (e : Row) := e.1.startNs

private theorem insert_map (a : Outcomes) (e : Row) (es : List Row) :
    insert start (assign a e) (es.map (assign a)) = (insert start e es).map (assign a) := by
  induction es with
  | nil => rfl
  | cons h t ih =>
    have same (x : Row) : start (assign a x) = start x := rfl
    simp only [List.map_cons,Dynamic.TimeOrder.insert,same]
    split <;> simp [ih]

private theorem order_map (a : Outcomes) (es : List Row) :
    byStart start (es.map (assign a)) = (byStart start es).map (assign a) := by
  induction es with
  | nil => rfl
  | cons e es ih => simp [byStart,ih,insert_map]

private theorem slot_invariant (m : Machine) (jobs : List Job) (a : Outcomes) (owner : Nat) :
    usedSlots m (specialize jobs a) owner = usedSlots m jobs owner := by
  have same : activeSlots m (specialize jobs a) owner = activeSlots m jobs owner := by
    unfold activeSlots specialize
    congr 2
    conv_rhs => arg 2; rw [← List.zipIdx_map_fst 0 jobs]
    simp only [List.filterMap_map]
    rfl
  simp only [usedSlots, same]

def guardKey (id : Nat) : RemoteCX.Op → Option Nat
  | .normalizeZ => some (3*id)
  | .correctX => some (3*id+1)
  | .correctZ => some (3*id+2)
  | _ => none

def emit (a : Outcomes) (line : Line) : List String :=
  if line.1.all a then [line.2] else []

def fragment (residents slots : List Nat) (e : Row) : List Line :=
  let j := e.1
  match j.prep, j.gate.wires.filter residents.contains with
  | _, [] => []
  | none, wires => (statements j.gate (wires.map residents.idxOf)).map (none, ·)
  | some p, wire :: _ =>
    let control := j.gate.wires.head? == some wire
    let bit := slots.idxOf (if control then p.slots.1 else p.slots.2)
    RemoteCX.protocol.flatMap fun op ↦
      (onEndpoint control (assign (fun _ ↦ true) e).1 (residents.idxOf wire)
        (residents.length + bit) bit op).map (guardKey e.2 op, ·)

private def actual (residents slots : List Nat) (e : Row) : List EndpointProjection.Command :=
  let j := e.1
  let id := e.2
  match j.prep, j.gate.wires.filter residents.contains with
  | _, [] => []
  | none, wires => (statements j.gate (wires.map residents.idxOf)).map (⟨id,·,none⟩)
  | some p, wire :: _ =>
    let control := j.gate.wires.head? == some wire
    let bit := slots.idxOf (if control then p.slots.1 else p.slots.2)
    RemoteCX.protocol.flatMap fun op ↦
      let needed := match op with
        | .correctX | .coupleB | .hadamardB | .readB => some "m1"
        | .correctZ => some "m2"
        | _ => none
      (onEndpoint control j (residents.idxOf wire) (residents.length + bit) bit op).map (⟨id,·,needed⟩)

private theorem remote_text (c : Bool) (e : Row) (a : Outcomes) (d n bit : Nat) (op : RemoteCX.Op) :
    ((onEndpoint c (assign (fun _ ↦ true) e).1 d n bit op).map (guardKey e.2 op, ·)).flatMap
      (emit a) = onEndpoint c (assign a e).1 d n bit op := by
  cases c <;> cases op <;> simp [onEndpoint,guardKey,emit,assign,observed]

private theorem fragment_text (rs ss : List Nat) (e : Row) (a : Outcomes) :
    (fragment rs ss e).flatMap (emit a) = (actual rs ss (assign a e)).map (·.text) := by
  have gate : (assign a e).1.gate = e.1.gate := rfl
  have prep : (assign a e).1.prep = e.1.prep := rfl
  unfold fragment actual
  cases h : e.1.prep <;> cases w : e.1.gate.wires.filter rs.contains <;>
    simp [gate,prep,h,w,statements,List.flatMap_assoc,List.map_flatMap,List.map_map,emit,
      Function.comp_def]
  apply congrArg (List.flatMap · RemoteCX.protocol)
  funext op
  apply remote_text _ e a

def residents (m : Machine) (owner : Nat) :=
  (List.range m.homes.length).filter fun i ↦ m.homes[i]? == some owner

def body (m : Machine) (jobs : List Job) (owner : Nat) :=
  (byStart start jobs.zipIdx).flatMap (fragment (residents m owner) (usedSlots m jobs owner))

def render (m : Machine) (jobs : List Job) (owner : Nat) (a : Outcomes) :=
  let bits := (usedSlots m jobs owner).length
  program (m.homes.count owner + bits) bits ((body m jobs owner).flatMap (emit a))

theorem projection (m : Machine) (jobs : List Job) (owner : Nat) (a : Outcomes) :
    render m jobs owner a = endpoint m (specialize jobs a) owner := by
  unfold render endpoint
  rw [slot_invariant]
  apply congrArg (program _ _)
  change ((byStart start jobs.zipIdx).flatMap _).flatMap _ =
    ((byStart start (specialize jobs a).zipIdx).flatMap
      (actual (residents m owner) (usedSlots m (specialize jobs a) owner))).map _
  rw [slot_invariant,specialize,indexed,order_map]
  simp [List.flatMap_assoc,List.map_flatMap,List.flatMap_map,fragment_text]

def keys (lines : List Line) := (lines.filterMap Prod.fst).eraseDups

theorem restrict_outcomes (lines : List Line) (a : Outcomes) :
    lines.flatMap (emit (fun k ↦ ((keys lines).filter a).contains k)) = lines.flatMap (emit a) := by
  apply congrArg List.flatten
  apply List.map_congr_left
  intro x hx
  obtain ⟨k,s⟩ := x
  cases k with
  | none => rfl
  | some k =>
    have mem : k ∈ keys lines := by
      simpa [keys] using (List.mem_filterMap.mpr ⟨(some k,s),hx,rfl⟩ : k ∈ lines.filterMap Prod.fst)
    by_cases yes : a k = true <;> simp [emit,mem,yes]

/-- Looking up precisely the true keys for this module yields the ordinary endpoint source
for the same global readouts. -/
theorem select_source (m : Machine) (js : List Job) (owner : Nat) (a : Outcomes) :
    render m js owner ((keys (body m js owner)).filter a).contains =
      endpoint m (specialize js a) owner := by
  rw [← projection]
  unfold render
  rw [restrict_outcomes]

/-- Every joint assignment selects a locally enumerated program. Every listed program is
realized by extending its local assignment to the whole network. -/
theorem exact_sources (m : Machine) (js : List Job) (owner : Nat) (source : String) :
    (∃ a, endpoint m (specialize js a) owner = source) ↔
    ∃ picks ∈ (keys (body m js owner)).sublists, render m js owner picks.contains = source := by
  constructor
  · rintro ⟨a,rfl⟩
    refine ⟨(keys (body m js owner)).filter a,List.mem_sublists.mpr List.filter_sublist,?_⟩
    exact select_source m js owner a
  · rintro ⟨p,_,h⟩
    exact ⟨p.contains,(projection m js owner _).symm.trans h⟩

/-- Checking any module-local obligation on the tables is equivalent to checking it on
every module under every joint assignment. Assignments may include shared readouts. -/
theorem all_branches (m : Machine) (js : List Job) (P : Nat → String → Prop) :
    (∀ a owner, owner ∈ modules m js → P owner (endpoint m (specialize js a) owner)) ↔
    ∀ owner ∈ modules m js, ∀ picks ∈ (keys (body m js owner)).sublists,
      P owner (render m js owner picks.contains) := by
  constructor
  · intro all owner mem picks hp
    obtain ⟨a,e⟩ := (exact_sources m js owner _).mpr ⟨picks,hp,rfl⟩
    rw [← e]
    exact all a owner mem
  · intro tables a owner mem
    obtain ⟨p,hp,e⟩ := (exact_sources m js owner _).mp ⟨a,rfl⟩
    rw [← e]
    exact tables owner mem p hp

structure Input where
  machine : Machine
  jobs : List Job
  limit : Nat
  deriving FromJson

def solve (r : Input) : Except String Json := do
  let mut tables := #[]
  for m in modules r.machine r.jobs do
    let lines := body r.machine r.jobs m
    let ks := keys lines
    if 2^ks.length > r.limit then throw s!"module {m} needs {2^ks.length} local outcomes (limit {r.limit})"
    let bits := (usedSlots r.machine r.jobs m).length
    let rows := ks.sublists.map fun p ↦ Json.mkObj [("trueKeys",toJson p),
      ("source",toJson (program (r.machine.homes.count m + bits) bits (lines.flatMap (emit p.contains))))]
    tables := tables.push (Json.mkObj [("module",toJson m),("keys",toJson ks),("rows",toJson rows)])
  return Json.mkObj [("modules",toJson tables),("theorem",toJson (toString ``exact_sources)),
    ("selectionTheorem",toJson (toString ``select_source)),("allBranchesTheorem",toJson (toString ``all_branches))]

end QCCD.Distributed.LocalFeedback

open Lean QCCD.Distributed.LocalFeedback in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_LOCAL_FEEDBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= solve)).compress
