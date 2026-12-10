import PlacementSearch
import QCCD.Dynamic.FallbackRouter
import Mathlib.Data.Finset.Prod

namespace QCCD.Distributed.EndpointRouteSearch

open Dynamic Lean

structure Trip where
  ion : Nat
  sites : List Nat
  deriving FromJson

structure Request where
  device : Device
  source : PulseProgram
  initial : Placement
  noRest : List Nat
  trips : List Trip
  waypoints : List (Nat × Nat)
  deriving FromJson

inductive Stage where
  | visit (ion site : Nat)
  | serve (index : Nat) (pins : List (Nat × Nat))
  deriving DecidableEq

/-- Compile the delivery obligations in source order. A reset returns the work ion through
storage to its output port before the pump. Other work ions remain parked. -/
def stages (r : Request) : Except String (List Stage) := do
  let q := r.source.qubits
  let hw := r.device.base.geometry
  let siteOK := fun s ↦ s < hw.sites.length && !r.noRest.contains s
  unless r.initial.length == q && r.initial.all siteOK &&
      hw.sites.zipIdx.all (fun (s,i) ↦ r.initial.count i ≤ s.capacity) &&
      (r.trips.map Trip.ion).Nodup && r.trips.all (fun t ↦
        t.ion < q && 2 ≤ t.sites.length && t.sites.head? == r.initial[t.ion]? && t.sites.all siteOK) &&
      r.waypoints.all (fun (ion,s) ↦ ion < q && siteOK s) do throw "invalid initial placement or itinerary"
  if !r.waypoints.isEmpty && r.source.code.isEmpty then throw "waypoints need a consuming source token"
  let mut plan := r.waypoints.map fun (ion,s) ↦ Stage.visit ion s
  let mut active : List Nat := []
  for (tok,i) in r.source.code.zipIdx do
    let mut pins := []
    for ion in Fallback.operands tok do
      if let some t := r.trips.find? (·.ion == ion) then
        if let .reset .. := tok then
          unless active.contains ion do throw "return before delivery"
          plan := plan ++ (t.sites.dropLast.reverse.map (Stage.visit ion))
          active := active.erase ion
        else if !active.contains ion then
          plan := plan ++ (t.sites.tail.map (Stage.visit ion))
          active := ion :: active
        let site := if active.contains ion then t.sites.getLast? else t.sites.head?
        pins := (ion,site.getD 0) :: pins
    plan := plan ++ [.serve i pins]
  unless active.isEmpty do throw "work ion missing its return and reset"
  return plan

abbrev State := List Stage × Placement

inductive Action where
  | move (m : Move)
  | visit
  | issue (instruction : HardwareInstruction)

def Action.native : Action → List HardwareInstruction
  | .move m => [.transport [m]]
  | .visit => []
  | .issue i => [i]

def Action.shuttle : Action → Bool
  | .move _ => true
  | _ => false

def pending (r : Request) (ss : List Stage) := ss.filterMap fun s ↦
  match s with
  | .visit .. => none
  | .serve i _ => r.source.code[i]?

structure Edge (r : Request) (s : State) where
  action : Action
  dest : State
  core : CoreExecution r.device r.source s.2 action.native
  finalPos : finalPlacement r.device s.2 action.native = dest.2
  projects : hardwareProject action.native ++ pending r dest.1 = pending r s.1
  suffix : dest.1 <:+ s.1
  progress : dest.1.length + (if action.shuttle then 0 else 1) = s.1.length
  noIdles : eraseIdles action.native = action.native
  scalar : expandBroadcasts action.native = action.native

private def visitEdge (r : Request) (rest : List Stage) (pos : Placement) (ion site : Nat) :
    List (Edge r (.visit ion site :: rest,pos)) :=
  if pos[ion]? == some site then
    [⟨.visit,(rest,pos),.nil _,rfl,rfl,⟨[.visit ion site],rfl⟩,rfl,rfl,rfl⟩] else []

private def serveEdge (r : Request) (rest : List Stage) (pos : Placement) (i : Nat)
    (pins : List (Nat × Nat)) : List (Edge r (.serve i pins :: rest,pos)) := Id.run do
  unless pins.all (fun (q,s) ↦ pos[q]? == some s) do return []
  match tokenEq : r.source.code[i]? with
  | none => return []
  | some tok =>
    for impl in (Fallback.implementations r.device tok).attach do
      if h : CoreLegal r.device r.source.qubits r.source.bits pos impl.val then
        have facts := Fallback.implementation_facts r.device impl.property
        return [⟨.issue impl.val,(rest,pos),.cons h (.nil _),
          by simp [Action.native,finalPlacement,facts.2.2.2],
          by simp [Action.native,hardwareProject,pending,tokenEq,facts.1],⟨[.serve i pins],rfl⟩,
          rfl,facts.2.1,facts.2.2.1⟩]
  return []

private def moves (r : Request) (ss : List Stage) (pos : Placement) (visiting : Option Nat) :
    List (Edge r (ss,pos)) :=
  let work := r.trips.map Trip.ion
  let ports := r.trips.filterMap (·.sites.head?)
  let hw := r.device.base.geometry
  (List.range r.source.qubits).flatMap fun q ↦ Id.run do
    if work.contains q && visiting != some q then return []
    return hw.paths.zipIdx.filterMap fun (p,i) ↦ Id.run do
      if pos[q]? != some p.src || r.noRest.contains p.dst ||
          (!work.contains q && visiting != some q && ports.contains p.dst) ||
          hw.broadcasts.any (fun b ↦ b.mandatory && b.channel == p.channel) then return none
      let m : Move := ⟨q,i⟩
      if h : CoreLegal r.device r.source.qubits r.source.bits pos (.transport [m]) then
        return some ⟨.move m,(ss,Dynamic.nextPlacement r.device pos (.transport [m])),
          .cons h (.nil _),rfl,rfl,⟨[],rfl⟩,rfl,rfl,rfl⟩
      return none

def edges (r : Request) : (s : State) → List (Edge r s)
  | ([],_) => []
  | (.visit ion site :: rest,pos) => visitEdge r rest pos ion site ++
      moves r (.visit ion site :: rest) pos (some ion)
  | (.serve i pins :: rest,pos) => serveEdge r rest pos i pins ++
      moves r (.serve i pins :: rest) pos none

def Fits (r : Request) (pos : Placement) :=
  pos.length = r.source.qubits ∧ ∀ x ∈ pos, x < r.device.base.geometry.sites.length

instance (r : Request) (pos : Placement) : Decidable (Fits r pos) :=
  inferInstanceAs (Decidable (_ ∧ _))

def next (r : Request) (s : State) :=
  ((edges r s).filter (fun e ↦ decide (Fits r e.dest.2))).map fun e ↦ (e.action,e.dest)

/-- Every path through the search composes actual QCCDCert core executions. From a finished
state its hardware projection is exactly the source pulse stream specified at the start. -/
theorem run_sound {r : Request} {s t : State} {rev}
    (run : PlacementSearch.Run (next r) s rev t) :
    let code := rev.reverse.flatMap Action.native
    CoreExecution r.device r.source s.2 code ∧ finalPlacement r.device s.2 code = t.2 ∧
      hardwareProject code ++ pending r t.1 = pending r s.1 := by
  induction run with
  | nil => exact ⟨.nil _,rfl,rfl⟩
  | step prev edge ih =>
    obtain ⟨e,_,eq⟩ := List.mem_map.mp edge
    cases eq
    obtain ⟨core,last,proj⟩ := ih
    simp only [List.reverse_cons,List.flatMap_append,List.flatMap_singleton]
    refine ⟨core.append (last ▸ e.core),?_,?_⟩
    · rw [finalPlacement_append,last,e.finalPos]
    · rw [hardwareProject_append,List.append_assoc,e.projects,proj]

theorem accounting {r : Request} {s t : State} {rev}
    (run : PlacementSearch.Run (next r) s rev t) :
    let code := rev.reverse.flatMap Action.native
    rev.length + t.1.length = rev.countP Action.shuttle + s.1.length ∧
      eraseIdles code = code ∧ expandBroadcasts code = code := by
  induction run with
  | nil => exact ⟨by simp,rfl,rfl⟩
  | step prev edge ih =>
    obtain ⟨e,_,eq⟩ := List.mem_map.mp edge
    cases eq
    obtain ⟨count,waits,broadcasts⟩ := ih
    have progress := e.progress
    simp only [List.reverse_cons,List.flatMap_append,List.flatMap_singleton]
    refine ⟨?_,by rw [eraseIdles_append,waits,e.noIdles],
      by rw [expandBroadcasts_append,broadcasts,e.scalar]⟩
    cases h : e.action.shuttle <;> simp [h] at progress ⊢ <;> omega

private def positions (sites : Nat) : Nat → Finset Placement
  | 0 => {[]}
  | n+1 => ((Finset.range sites) ×ˢ positions sites n).image fun p ↦ p.1 :: p.2

private theorem position_mem {sites} (pos : Placement) (all : ∀ x ∈ pos, x < sites) :
    pos ∈ positions sites pos.length := by
  induction pos with
  | nil => simp [positions]
  | cons x xs ih =>
    apply Finset.mem_image.mpr
    exact ⟨(x,xs),Finset.mem_product.mpr ⟨Finset.mem_range.mpr (all x List.mem_cons_self),
      ih (fun k h ↦ all k (List.mem_cons_of_mem _ h))⟩,rfl⟩

private theorem position_bound (sites n : Nat) : (positions sites n).card ≤ sites ^ n := by
  induction n with
  | zero => simp [positions]
  | succ n ih =>
    apply Finset.card_image_le.trans
    rw [Finset.card_product,Finset.card_range,pow_succ,Nat.mul_comm]
    exact Nat.mul_le_mul_right _ ih

def stateBound (r : Request) (ss : List Stage) :=
  (ss.length+1) * r.device.base.geometry.sites.length ^ r.source.qubits

def stateSpace (r : Request) (ss : List Stage) : Finset State :=
  ((Finset.range (ss.length+1)).image ss.drop) ×ˢ
    positions r.device.base.geometry.sites.length r.source.qubits

theorem stateSpace_bound (r : Request) (ss : List Stage) :
    (stateSpace r ss).card ≤ stateBound r ss := by
  unfold stateSpace stateBound
  rw [Finset.card_product]
  exact Nat.mul_le_mul (Finset.card_image_le.trans_eq (Finset.card_range _)) (position_bound ..)

theorem stateSpace_mem {r : Request} {ss : List Stage} {start s xs}
    (fits : Fits r start) (run : PlacementSearch.Run (next r) (ss,start) xs s) :
    s ∈ stateSpace r ss := by
  have legal {t ys} (steps : PlacementSearch.Run (next r) (ss,start) ys t) :
      t.1 <:+ ss ∧ Fits r t.2 := by
    induction steps with
    | nil => exact ⟨⟨[],rfl⟩,fits⟩
    | step prev edge ih =>
      obtain ⟨e,he,eq⟩ := List.mem_map.mp edge
      cases eq
      exact ⟨e.suffix.trans ih.1,of_decide_eq_true (List.mem_filter.mp he).2⟩
  obtain ⟨⟨pre,hpre⟩,hp⟩ := legal run
  apply Finset.mem_product.mpr
  constructor
  · apply Finset.mem_image.mpr
    refine ⟨pre.length,Finset.mem_range.mpr ?_,?_⟩
    · rw [← hpre,List.length_append]
      omega
    · simp [← hpre]
  · rw [← hp.1]
    exact position_mem _ hp.2

private theorem population_bound (r : Request) (ss : List Stage) (fits : Fits r r.initial)
    (seen : Finset State) (reached : ∀ s ∈ seen, ∃ xs, PlacementSearch.Run (next r) (ss,r.initial) xs s) :
    seen.card ≤ stateBound r ss :=
  (Finset.card_le_card (fun s hs ↦ (reached s hs).elim (fun _ path ↦ stateSpace_mem fits path))).trans
    (stateSpace_bound r ss)

inductive Outcome (r : Request) (ss : List Stage) where
  | routed (rev : List Action) (native : Dynamic.Routed r.device r.source r.initial r.source.code)
      (code : native.code = rev.reverse.flatMap Action.native)
      (shortest : ∀ {other pos}, PlacementSearch.Run (next r) (ss,r.initial) other ([],pos) →
        rev.countP Action.shuttle ≤ other.countP Action.shuttle)
  | unreachable (noRoute : ∀ {other pos}, ¬ PlacementSearch.Run (next r) (ss,r.initial) other ([],pos))

/-- For every finite endpoint and well-formed initial placement, construct a shortest
single-ion transport realization of the itinerary, or prove no itinerary execution exists. -/
def route (r : Request) (ss : List Stage) (fits : Fits r r.initial)
    (source : pending r ss = r.source.code) : Outcome r ss :=
  match PlacementSearch.search (next r) (ss,r.initial) (fun s ↦ s.1.isEmpty) (stateBound r ss) with
  | .found w done best => by
    obtain ⟨core,_,proj⟩ := run_sound w.legal
    obtain ⟨count,noIdles,scalar⟩ := accounting w.legal
    have empty : w.state.1 = [] := List.isEmpty_iff.mp done
    rw [empty] at proj count
    simp [pending] at proj
    refine .routed w.rev ⟨_,core,?_,noIdles,scalar⟩ rfl ?_
    · exact proj.trans source
    · intro other pos run
      have lower := best run rfl
      have eq := (accounting run).1
      simp only [List.length_nil,Nat.add_zero] at count eq
      omega
  | .impossible impossible => .unreachable (fun run ↦ Bool.noConfusion (impossible run))
  | .limit _ many => False.elim (by
      obtain ⟨seen,more,reached⟩ := many
      exact Nat.not_lt_of_ge (population_bound r ss fits seen reached) more)

/-- QCCDCert takes one group of transports before each token. A marker separates
groups, including empty groups for tokens that can execute in place. -/
private def mark : Action → Option (Option Move)
  | .move m => some (some m)
  | .issue _ => some none
  | .visit => none

def partition : List Action → List (List Move) × List Move
  | [] => ([],[])
  | a :: rest =>
    let (groups,tail) := partition rest
    match a,groups with
    | .visit,_ => (groups,tail)
    | .issue _,_ => ([] :: groups,tail)
    | .move m,[] => ([],m :: tail)
    | .move m,g :: gs => ((m :: g) :: gs,tail)

private def readGroups (p : List (List Move) × List Move) :=
  p.1.flatMap (fun g ↦ g.map some ++ [none]) ++ p.2.map some

private theorem partition_preserves (acts : List Action) :
    readGroups (partition acts) = acts.filterMap mark := by
  induction acts with
  | nil => rfl
  | cons a rest ih =>
    cases eq : partition rest with
    | mk gs tail =>
      cases a <;> cases gs <;> simp [partition,eq,mark,readGroups,List.append_assoc] at ih ⊢ <;> simp [ih]

def solve (r : Request) : Except String Json := do
  let ss ← stages r
  let ⟨source⟩ ← show Except String (PLift (pending r ss = r.source.code)) from
    if h : pending r ss = r.source.code then .ok ⟨h⟩ else .error "itinerary differs from source pulses"
  let ⟨fits⟩ ← show Except String (PLift (Fits r r.initial)) from
    if h : Fits r r.initial then .ok ⟨h⟩ else .error "invalid starting sites"
  match route r ss fits source with
  | .routed rev _ _ _ =>
    let (groups,tail) := partition rev.reverse
    unless tail.isEmpty do throw "route has transport after its final token"
    let plan := groups.map fun g ↦ g.map fun m ↦ [m]
    return Json.mkObj [("status","routed"),("initial",toJson r.initial),("transports",toJson plan),
      ("moves",toJson (plan.map List.length).sum),("theorem",toJson (toString ``route))]
  | .unreachable _ => return Json.mkObj [("status","unreachable"),("theorem",toJson (toString ``route))]

end QCCD.Distributed.EndpointRouteSearch

open Lean QCCD.Distributed.EndpointRouteSearch in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_ENDPOINT_ROUTE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= solve)).compress
