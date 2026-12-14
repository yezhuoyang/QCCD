import JointShuttles
import EndpointRouteSearch
import Mathlib.Data.Finset.Prod

/-! Minimum simultaneous transport events across an ordered native endpoint itinerary. -/
namespace QCCD.Distributed.JointItinerary

open Dynamic Lean
open EndpointRouteSearch (Stage)

structure Task where
  policy : JointShuttles.Policy
  ready : Placement → Bool

abbrev State := Nat × Placement
abbrev Action := Option (List Move)

structure Machine where
  device : Device
  ions : Nat
  bits : Nat
  tasks : List Task

/-- A witness either visits the next ready stage or carries out one reserved, legal packet.
The stage index keeps different future obligations distinct even at the same placement. -/
inductive Step (m : Machine) : State → Action → State → Prop where
  | advance {i p t} : m.tasks[i]? = some t → t.ready p = true →
      Step m (i,p) none (i+1,p)
  | shuttle {i p t ms} : m.tasks[i]? = some t →
      Dynamic.Legal m.device t.policy.rules m.ions m.bits p 0 (.transport ms) →
      JointShuttles.permits t.policy ms = true →
      Step m (i,p) (some ms) (i,Dynamic.nextPlacement m.device p (.transport ms))

def next (m : Machine) : State → List (Action × State)
  | (i,p) => match m.tasks[i]? with
    | none => []
    | some t =>
      (if t.ready p then [(none,(i+1,p))] else []) ++
        (JointShuttles.next t.policy m.device m.ions m.bits p).map fun (ms,dest) ↦
          (some ms,(i,dest))

theorem edge_iff {m s a dest} : (a,dest) ∈ next m s ↔ Step m s a dest := by
  constructor
  · obtain ⟨i,p⟩ := s
    intro h
    cases look : m.tasks[i]? with
    | none => simp [next,look] at h
    | some t =>
      simp only [next,look,List.mem_append] at h
      rcases h with boundary | moved
      · split at boundary
        · rename_i ready
          simp only [List.mem_singleton,Prod.mk.injEq] at boundary
          obtain ⟨rfl,rfl⟩ := boundary
          exact .advance look ready
        · contradiction
      · obtain ⟨⟨ms,pos⟩,edge,eq⟩ := List.mem_map.mp moved
        cases eq
        obtain ⟨legal,allowed,rfl⟩ := JointShuttles.edge_iff.mp edge
        exact .shuttle look legal allowed
  · intro step
    cases step with
    | advance look ready => simp [next,look,ready]
    | shuttle look legal allowed =>
      simp only [next,look,List.mem_append]
      exact Or.inr (List.mem_map.mpr ⟨_,JointShuttles.edge_iff.mpr ⟨legal,allowed,rfl⟩,rfl⟩)

inductive Walk (m : Machine) (initial : Placement) : List Action → State → Prop where
  | nil : Walk m initial [] (0,initial)
  | step {xs s a dest} : Walk m initial xs s → Step m s a dest → Walk m initial (a::xs) dest

theorem walk_iff {m initial xs dest} :
    PlacementSearch.Run (next m) (0,initial) xs dest ↔ Walk m initial xs dest := by
  constructor
  · intro r
    induction r with
    | nil => exact .nil
    | step _ e ih => exact .step ih (edge_iff.mp e)
  · intro r
    induction r with
    | nil => exact .nil
    | step _ e ih => exact .step ih (edge_iff.mpr e)

private theorem lift_segment {m : Machine} {initial i task xs p ys dest}
    (stage : m.tasks[i]? = some task) (prior : Walk m initial ys (i,p))
    (segment : PlacementSearch.Run
      (JointShuttles.next task.policy m.device m.ions m.bits) p xs dest) :
    Walk m initial (xs.map some ++ ys) (i,dest) := by
  induction segment with
  | nil => exact prior
  | step prev edge ih =>
    obtain ⟨legal,allowed,rfl⟩ := JointShuttles.edge_iff.mp edge
    exact .step ih (.shuttle stage legal allowed)

/-- Each segment of an admitted timed program ends at its next required rendezvous.
Segments may contain waits, gates, or feedback and may obey stronger device rules. -/
inductive NativeItinerary (m : Machine) (initial : Placement) (start : Nat) :
    List Action → State → Nat → Prop where
  | nil : NativeItinerary m initial start [] (0,initial) start
  | advance {xs i p begin task rules code dest finish}
      (prior : NativeItinerary m initial start xs (i,p) begin)
      (stage : m.tasks[i]? = some task) (contains : task.policy.rules ⊆ rules)
      (legal : Dynamic.Run m.device rules m.ions m.bits p begin code dest finish)
      (reserved : JointShuttles.respects task.policy code) (ready : task.ready dest = true) :
      NativeItinerary m initial start
        (none :: (code.filterMap JointShuttles.packet?).reverse.map some ++ xs) (i+1,dest) finish

theorem project_native {m initial start xs s finish}
    (native : NativeItinerary m initial start xs s finish) : Walk m initial xs s := by
  induction native with
  | nil => exact .nil
  | advance prior stage contains legal reserved ready ih =>
    have segment := JointShuttles.project_run legal contains reserved
      (.nil (next := JointShuttles.next _ m.device m.ions m.bits))
    simp only [List.append_nil] at segment
    exact .step (lift_segment stage ih segment) (.advance stage ready)

theorem accounting {m initial xs dest} (w : Walk m initial xs dest) :
    xs.length = xs.countP Option.isSome + dest.1 := by
  induction w with
  | nil => rfl
  | step prev step ih =>
    cases step <;> simp_all <;> omega

private def valid (m : Machine) (p : Placement) :=
  PlacementValid m.device.base.geometry (General.circuit m.ions) p

private theorem reachable {m initial xs s} (ok : valid m initial) (w : Walk m initial xs s) :
    s.1 ≤ m.tasks.length ∧ valid m s.2 := by
  induction w with
  | nil => exact ⟨Nat.zero_le _,ok⟩
  | step prev step ih =>
    cases step with
    | advance look _ => exact ⟨(List.getElem?_eq_some_iff.mp look).1,ih.2⟩
    | shuttle _ legal _ => exact ⟨ih.1,legal.1.1.1.2.1⟩

def bound (m : Machine) := (m.tasks.length+1) * m.device.base.geometry.sites.length ^ m.ions

private theorem population {m initial} (ok : valid m initial) (seen : Finset State)
    (reached : ∀ s ∈ seen, ∃ xs, Walk m initial xs s) : seen.card ≤ bound m := by
  let sites := m.device.base.geometry.sites.length
  let states := (Finset.range (m.tasks.length+1)) ×ˢ
    (Finset.univ.image fun f : Fin m.ions → Fin sites ↦ List.ofFn fun i ↦ (f i).val)
  have sub : seen ⊆ states := by
    intro s hs
    obtain ⟨xs,w⟩ := reached s hs
    obtain ⟨index,hp⟩ := reachable ok w
    apply Finset.mem_product.mpr
    refine ⟨Finset.mem_range.mpr (by omega),?_⟩
    have len : s.2.length = m.ions := hp.1
    let f (i : Fin m.ions) : Fin sites :=
      ⟨s.2[i.val]'(by omega),hp.2.1 _ (List.getElem_mem ..)⟩
    refine Finset.mem_image.mpr ⟨f,Finset.mem_univ _,?_⟩
    apply List.ext_getElem
    · simp [len]
    · intro i h₁ h₂
      simp [f]
  apply (Finset.card_le_card sub).trans
  unfold states bound
  rw [Finset.card_product,Finset.card_range]
  apply Nat.mul_le_mul_left
  exact Finset.card_image_le.trans_eq (by simp [sites])

inductive Outcome (m : Machine) (initial : Placement) where
  | routed (rev : List Action) (dest : Placement) (legal : Walk m initial rev (m.tasks.length,dest))
      (optimal : ∀ {other p}, Walk m initial other (m.tasks.length,p) →
        rev.countP Option.isSome ≤ other.countP Option.isSome)
  | unreachable (noRoute : ∀ {xs p}, ¬ Walk m initial xs (m.tasks.length,p))

/-- Solve the entire itinerary from a fixed initial placement. The output minimizes transport
events among all physically admissible stage-respecting packet sequences in this model. -/
def route (m : Machine) (initial : Placement) (ok : valid m initial) : Outcome m initial :=
  match PlacementSearch.search (next m) (0,initial) (fun s ↦ s.1 == m.tasks.length) (bound m) with
  | .found w done best => by
    have walk := walk_iff.mp w.legal
    have index : w.state.1 = m.tasks.length := beq_iff_eq.mp done
    have ends : w.state = (m.tasks.length,w.state.2) := Prod.ext index rfl
    refine .routed w.rev w.state.2 (ends ▸ walk) ?_
    intro xs dest other
    have lb := best (walk_iff.mpr other) (by simp)
    have a := accounting walk
    have b := accounting other
    simp only at b
    omega
  | .impossible absent => .unreachable (fun w ↦ by
      have h := absent (walk_iff.mpr w)
      simp at h)
  | .limit _ many => False.elim (by
      obtain ⟨seen,more,reached⟩ := many
      exact Nat.not_lt_of_ge (population ok seen (fun s hs ↦
        (reached s hs).imp fun _ w ↦ walk_iff.mp w)) more)

/-- The optimality certificate also bounds every timed native execution satisfying the
same reservations and stage order, at any start time. -/
theorem native_lower_bound {m initial} {rev : List Action}
    (best : ∀ {other p}, Walk m initial other (m.tasks.length,p) →
      rev.countP Option.isSome ≤ other.countP Option.isSome)
    {start other p finish} (native : NativeItinerary m initial start other (m.tasks.length,p) finish) :
    rev.countP Option.isSome ≤ other.countP Option.isSome :=
  best (project_native native)

structure Request where
  endpoint : EndpointRouteSearch.Request
  rules : Dynamic.RuleSet
  deriving FromJson

def prepare (r : EndpointRouteSearch.Request) (rules : Dynamic.RuleSet)
    (stage : Stage) : Except String Task := do
  let (visiting,ready) ← show Except String (Option Nat × (Placement → Bool)) from do
    match stage with
    | .visit ion site => return (some ion,fun pos ↦ pos[ion]? == some site)
    | .serve i pins =>
      let some tok := r.source.code[i]? | throw "missing native source token"
      let impls := Fallback.implementations r.device tok
      return (none,fun pos ↦ JointShuttles.meets [pins] pos && impls.any fun impl ↦
        decide (Dynamic.Legal r.device (routingRules rules) r.source.qubits r.source.bits pos 0 impl))
  let ports := r.trips.filterMap (·.sites.head?)
  let work := r.trips.map (·.ion)
  let blocked := (List.range r.source.qubits).flatMap fun ion ↦
    r.device.base.geometry.paths.zipIdx.filterMap fun (p,i) ↦
      if r.noRest.contains p.dst || (visiting != some ion &&
          (work.contains ion || ports.contains p.dst)) then some (⟨ion,i⟩ : Move) else none
  return ⟨⟨routingRules rules,fun _ hr ↦ (List.mem_filter.mp hr).2,blocked⟩,ready⟩

def solve (input : Request) : Except String Json := do
  let r := input.endpoint
  unless decide (DeviceWellFormed r.device) && input.rules.all (ruleWellFormed r.device) do
    throw "invalid native device or rule"
  let stages ← EndpointRouteSearch.stages r
  let tasks ← stages.mapM (prepare r input.rules)
  let m := Machine.mk r.device r.source.qubits r.source.bits tasks
  if ok : PlacementValid r.device.base.geometry (General.circuit r.source.qubits) r.initial then
    let proof := toJson (toString ``route)
    match route m r.initial ok with
    | .unreachable _ => return Json.mkObj [("status","unreachable"),("theorem",proof)]
    | .routed rev dest _ _ =>
      let mut remaining := stages
      let mut groups : Array (Array (List Move)) := #[]
      let mut pending : Array (List Move) := #[]
      let mut lengths : Array Nat := #[]
      let mut length := 0
      for action in rev.reverse do
        match action with
        | some ms =>
          pending := pending.push ms
          length := length + 1
        | none =>
          let stage :: tail := remaining | throw "extra stage boundary"
          remaining := tail
          lengths := lengths.push length
          length := 0
          if let .serve .. := stage then
            groups := groups.push pending
            pending := #[]
      unless remaining.isEmpty && pending.isEmpty && groups.size == r.source.code.length do
        throw "unfinished native itinerary"
      return Json.mkObj [("status","routed"),("initial",toJson r.initial),("final",toJson dest),
        ("transports",toJson groups),("events",toJson (rev.countP Option.isSome)),
        ("stageEvents",toJson lengths),("theorem",proof)]
  else throw "invalid initial native placement"

end QCCD.Distributed.JointItinerary

open Lean QCCD.Distributed.JointItinerary in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_JOINT_ITINERARY" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
