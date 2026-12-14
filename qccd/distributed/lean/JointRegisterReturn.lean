import JointItinerary

/-! Shortest simultaneous shuttle itineraries that can issue the final token at entry. -/
namespace QCCD.Distributed.JointRegisterReturn

open Lean Dynamic JointItinerary
open EndpointRouteSearch (Stage)

/-- Every complete walk of this machine restores the register, including an empty program. -/
theorem restores {m : Machine} {initial : Placement}
    (terminal : ∀ i t, m.tasks[i]? = some t → i + 1 = m.tasks.length →
      ∀ p, t.ready p = true → p = initial)
    {xs s} (w : Walk m initial xs s) (done : s.1 = m.tasks.length) : s.2 = initial := by
  cases w with
  | nil => rfl
  | step prev step =>
    cases step with
    | advance look ready => exact terminal _ _ look done _ ready
    | shuttle look legal permitted =>
      have bound := (List.getElem?_eq_some_iff.mp look).1
      simp only at done
      omega

private def pin (initial : Placement) (count i : Nat) (task : Task) : Task :=
  { task with ready := fun p ↦ task.ready p && (i + 1 != count || p == initial) }

private def pinLast (initial : Placement) (tasks : List Task) : List Task :=
  tasks.mapIdx (pin initial tasks.length)

private theorem last_pinned (initial : Placement) (tasks : List Task) :
    ∀ i t, (pinLast initial tasks)[i]? = some t → i + 1 = (pinLast initial tasks).length →
      ∀ p, t.ready p = true → p = initial := by
  intro i t look len p ready
  simp only [pinLast, List.length_mapIdx] at len
  simp only [pinLast, List.getElem?_mapIdx] at look
  obtain ⟨old, _, rfl⟩ := Option.map_eq_some_iff.mp look
  simpa [pin, len] using (Bool.and_eq_true_iff.mp ready).2

/-- The same device and stages, with closure required at the last native rendezvous. -/
def closeMachine (m : Machine) (initial : Placement) : Machine :=
  { m with tasks := pinLast initial m.tasks }

private theorem relaxStep {m initial s a dest} (step : JointItinerary.Step (closeMachine m initial) s a dest) :
    JointItinerary.Step m s a dest := by
  cases step with
  | advance look ready =>
    simp only [closeMachine, pinLast, List.getElem?_mapIdx] at look
    obtain ⟨t, orig, rfl⟩ := Option.map_eq_some_iff.mp look
    exact .advance orig (Bool.and_eq_true_iff.mp ready).1
  | shuttle look legal allowed =>
    simp only [closeMachine, pinLast, List.getElem?_mapIdx] at look
    obtain ⟨t, orig, rfl⟩ := Option.map_eq_some_iff.mp look
    exact .shuttle orig legal allowed

private theorem liftStep {m initial s a dest} (step : JointItinerary.Step m s a dest)
    (closed : dest.1 = m.tasks.length → dest.2 = initial) :
    JointItinerary.Step (closeMachine m initial) s a dest := by
  cases step with
  | @advance i p t look ready =>
    apply JointItinerary.Step.advance (t := pin initial m.tasks.length i t)
    · simp [closeMachine, pinLast, look]
    · by_cases h : i + 1 = m.tasks.length
      · simpa [pin, ready, h] using (show p = initial from closed h)
      · simp [pin, ready, h]
  | @shuttle i p t ms look legal allowed =>
    apply JointItinerary.Step.shuttle (t := pin initial m.tasks.length i t)
    · simp [closeMachine, pinLast, look]
    · exact legal
    · exact allowed

/-- Pinning the last rendezvous admits exactly the original packet walks that, upon
completion, have the entry placement. Both directions preserve every packet and stage. -/
theorem exact_walk {m : Machine} {initial xs s} :
    Walk (closeMachine m initial) initial xs s ↔
      Walk m initial xs s ∧ (s.1 = m.tasks.length → s.2 = initial) := by
  constructor
  · intro walk
    refine ⟨?_, fun done ↦ restores (last_pinned initial m.tasks) walk (by
      simpa [closeMachine, pinLast] using done)⟩
    induction walk with
    | nil => exact .nil
    | step _ edge ih => exact .step ih (relaxStep edge)
  · rintro ⟨walk, closed⟩
    induction walk with
    | nil => exact .nil
    | step prev edge ih =>
      apply Walk.step (ih ?_) (liftStep edge closed)
      cases edge with
      | advance look _ | shuttle look _ _ =>
        exact fun done ↦ False.elim (Nat.ne_of_lt (List.getElem?_eq_some_iff.mp look).1 done)

/-- The certified cost bounds every closed timed native itinerary on the original machine. -/
theorem native_minimum {m : Machine} {initial : Placement} {rev : List Action}
    (best : ∀ {other p}, Walk (closeMachine m initial) initial other
      ((closeMachine m initial).tasks.length, p) →
        rev.countP Option.isSome ≤ other.countP Option.isSome)
    {start other finish}
    (native : NativeItinerary m initial start other (m.tasks.length, initial) finish) :
    rev.countP Option.isSome ≤ other.countP Option.isSome := by
  have original := project_native native
  have pinned := exact_walk.mpr ⟨original, fun _ ↦ rfl⟩
  exact best (by simpa [closeMachine, pinLast] using pinned)

def solve (input : JointItinerary.Request) : Except String Json := do
  let r := input.endpoint
  unless decide (DeviceWellFormed r.device) && input.rules.all (ruleWellFormed r.device) do
    throw "invalid native device or rule"
  let stages ← EndpointRouteSearch.stages r
  if let some (.visit ..) := stages.getLast? then throw "return needs a final native token"
  let tasks ← stages.mapM (prepare r input.rules)
  let base : Machine := ⟨r.device,r.source.qubits,r.source.bits,tasks⟩
  let m := closeMachine base r.initial
  if ok : PlacementValid r.device.base.geometry (General.circuit r.source.qubits) r.initial then
    let theoremName := toJson (toString ``JointItinerary.route)
    match route m r.initial ok with
    | .unreachable _ => return Json.mkObj [("status","unreachable"),("theorem",theoremName)]
    | .routed rev dest legal _ =>
      let endpoint : { p : Placement // p = r.initial } :=
        ⟨dest, restores (last_pinned r.initial tasks) legal rfl⟩
      let mut remaining := stages
      let mut packets : Array (List Move) := #[]
      let mut groups : Array (Array (List Move)) := #[]
      let mut lengths : Array Nat := #[]
      let mut count := 0
      for action in rev.reverse do
        match action with
        | some moves =>
          packets := packets.push moves
          count := count + 1
        | none =>
          let stage :: tail := remaining | throw "extra stage boundary"
          remaining := tail
          lengths := lengths.push count
          count := 0
          if let .serve .. := stage then
            groups := groups.push packets
            packets := #[]
      unless remaining.isEmpty && packets.isEmpty && groups.size == r.source.code.length do
        throw "unfinished return itinerary"
      return Json.mkObj [("status","routed"),("initial",toJson r.initial),
        ("final",toJson endpoint.val),("events",toJson (rev.countP Option.isSome)),
        ("transports",toJson groups),("stageEvents",toJson lengths),("theorem",theoremName),
        ("returnTheorem",toJson (toString ``restores)),
        ("itineraryTheorem",toJson (toString ``exact_walk)),
        ("nativeMinimum",toJson (toString ``native_minimum))]
  else throw "invalid initial native placement"

end QCCD.Distributed.JointRegisterReturn

open Lean QCCD.Distributed.JointRegisterReturn in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_JOINT_REGISTER_RETURN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
