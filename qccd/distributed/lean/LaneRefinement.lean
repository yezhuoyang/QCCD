import EarliestIssue
import NativeClock
import FactoryResources

/-! Compare a native timetable with the same operations and a shared factory resource. -/
namespace QCCD.Distributed.LaneRefinement

open QCCD.Dynamic.Parallel

variable {Fine Coarse : Type}

/-- Identify physical resources while keeping operation durations and global barriers. -/
def merge (group : Fine → Coarse) (e : Event Fine) : Event Coarse :=
  ⟨e.resources.map group, e.duration, e.global⟩

private theorem conflict {group : Fine → Coarse} {a b : Event Fine} :
    Conflict a b → Conflict (merge group a) (merge group b) := by
  rintro (h | h | ⟨r, ha, hb⟩)
  · exact Or.inl h
  · exact Or.inr (Or.inl h)
  · exact Or.inr (Or.inr ⟨group r, List.mem_map.mpr ⟨r, ha, rfl⟩,
      List.mem_map.mpr ⟨r, hb, rfl⟩⟩)

/-- Retain the fine resource identities and assign their coarse clock starts. -/
private def timedBy [DecidableEq Coarse] (group : Fine → Coarse) (s : State Coarse) :
    List (Event Fine) → List (Event Fine × Nat)
  | [] => []
  | e :: es =>
    let step' := step s (merge group e)
    (e, step'.1) :: timedBy group step'.2 es

private theorem operations [DecidableEq Coarse] (g : Fine → Coarse) (s : State Coarse)
    (es : List (Event Fine)) :
    (timedBy g s es).map Prod.fst = es := by
  induction es generalizing s with
  | nil => rfl
  | cons e es ih => simp [timedBy, ih]

private theorem coarse_run [DecidableEq Coarse] (g : Fine → Coarse) (s : State Coarse)
    (es : List (Event Fine)) :
    (timedBy g s es).map (fun (e,t) ↦ (merge g e, t)) = run s (es.map (merge g)) := by
  induction es generalizing s with
  | nil => rfl
  | cons e es ih => simp [timedBy, run, ih]

/-- On any fixed issue order, splitting shared resources can only advance the QCCDCert starts.
    Every other resource, every operation duration and each barrier are preserved by the map.
    The statement applies pointwise to every choice of factory preparation times. -/
theorem split_starts [DecidableEq Fine] [DecidableEq Coarse] (g : Fine → Coarse)
    (es : List (Event Fine)) :
    List.Forall₂ (· ≤ ·) ((run ⟨[],0,0⟩ es).map Prod.snd)
      ((run ⟨[],0,0⟩ (es.map (merge g))).map Prod.snd) := by
  let s : State Coarse := ⟨[],0,0⟩
  have feasible := run_exclusive (es.map (merge g)) s
  rw [← coarse_run g s es, List.pairwise_map] at feasible
  have legal : (timedBy g s es).Pairwise
      (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2) :=
    feasible.imp (fun {a b} h c ↦ h (conflict c))
  have early := RetryClock.run_earliest _ legal
  rw [operations] at early
  rw [← coarse_run g s es]
  simpa [List.map_map, Function.comp_def] using early

open Lean NativeClock

/-- Share only the preparation locks of this module. Dependency edges and other devices retain
    their original identities, including optical channels and individual output ports. -/
def shared (lanes : FactoryResources.Lanes) (owner ports : Nat) : NativeClock.Resource → NativeClock.Resource
  | .edge a b => .edge a b
  | .physical name => .physical (if (List.range ports).any (fun p ↦
      FactoryResources.lock lanes owner p == name) then FactoryResources.lock none owner 0 else name)

theorem native_split_starts {nodes : List Node} {clock : List (Event NativeClock.Resource × Nat)}
    (ok : compileClock nodes = some clock) (lanes : FactoryResources.Lanes) (owner ports : Nat) :
    List.Forall₂ (· ≤ ·) (clock.map Prod.snd)
      ((run ⟨[],0,0⟩ ((nodes.map (event nodes)).map (merge (shared lanes owner ports)))).map
        Prod.snd) := by
  unfold compileClock at ok
  split at ok
  · cases ok
    exact split_starts _ _
  · contradiction

def verifyFile (j : Json) : Except String Json := do
  let certificate ← j.getObjVal? "clock"
  let machine ← j.getObjVal? "machine"
  let slots ← machine.getObjValAs? (List Nat) "slots"
  let lanes ← match machine.getObjVal? "factoryLanes" with
    | .ok v => some <$> fromJson? (α := List (List Nat)) v
    | .error _ => pure none
  unless FactoryResources.valid lanes slots do throw "factory lane rows differ from installed ports"
  let owner ← j.getObjValAs? Nat "owner"
  let some ports := slots[owner]? | throw "unknown QCCD module"
  let nodes ← certificate.getObjValAs? (List Node) "nodes"
  let claimed ← certificate.getObjValAs? (List Nat) "starts"
  match ok : compileClock nodes with
  | none => throw "native events are not in dependency order"
  | some clock =>
    have _ := native_split_starts ok lanes owner ports
    unless clock.map Prod.snd == claimed do throw "installed clock differs from QCCDCert issue times"
    let coarse := run ⟨[],0,0⟩ ((nodes.map (event nodes)).map (merge (shared lanes owner ports)))
    let endTick := fun (rows : List (Event NativeClock.Resource × Nat)) ↦
      rows.foldl (fun t e ↦ max t (e.2 + e.1.duration)) 0
    return Json.mkObj [("theorem", toJson (toString ``native_split_starts)), ("module", toJson owner),
      ("installedFinishNs", toJson (endTick clock)), ("sharedFinishNs", toJson (endTick coarse)),
      ("installedStarts", toJson claimed), ("sharedStarts", toJson (coarse.map Prod.snd))]

end QCCD.Distributed.LaneRefinement

open Lean QCCD.Distributed.LaneRefinement in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_SHARING" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
