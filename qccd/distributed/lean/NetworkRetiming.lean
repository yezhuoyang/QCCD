import DeviceRetiming
import EarliestIssue
import ProtocolTiming

/-! Project QCCDCert's earliest shared-resource schedule onto each calibrated device.
The factory duration function is universally quantified after binding the native lanes. -/
namespace QCCD.Distributed.NetworkRetiming

open Lean QCCD.Dynamic QCCD.Dynamic.Parallel RetryClock DeviceRetiming

abbrev Resource := String ⊕ (String × String)

private instance : Hashable Resource where
  hash
    | .inl lock => mixHash 0 (hash lock)
    | .inr edge => mixHash 1 (hash edge)

structure Row where
  node : EndpointClock.Event
  command : Command Resource

def owner (r : Row) : Option Nat :=
  if ["init", "cool"].contains r.node.kind then none else r.node.module

def lock (h : DeviceSchedule.Hardware) : Resource := .inl s!"lane/{h.module}"

def events (d : Nat → Nat) (rows : List Row) := rows.map fun r ↦ timed d r.command

def periods (h : DeviceSchedule.Hardware) (rows : List Row) (clock : List (Event Resource × Nat)) :
    List DeviceSchedule.Period :=
  (rows.zip clock).filterMap fun (r,e,t) ↦
    if owner r = some h.module then some (t,e.duration) else none

/-- The filtered issue order is the calibrated native lane, with its module lock on
every instruction. Only factory commands can have their duration replaced. -/
inductive Bound (h : DeviceSchedule.Hardware) : List Row → List HardwareInstruction → Prop
  | nil : Bound h [] []
  | skip {r rs code} (other : owner r ≠ some h.module) (tail : Bound h rs code) :
      Bound h (r::rs) code
  | take {r rs ins code} (own : owner r = some h.module)
      (reserved : lock h ∈ r.command.base.resources) (fixed : r.command.factory = none)
      (cal : r.command.base.duration = 1000 * instructionDuration h.device ins)
      (tail : Bound h rs code) : Bound h (r::rs) (ins::code)

private theorem ordered_from {h rows code} (binding : Bound h rows code) (d : Nat → Nat)
    (s : State Resource) (previous : Event Resource × Nat) (held : lock h ∈ previous.1.resources)
    (covered : Covers s previous) :
    Ordered h (previous.2 + previous.1.duration) code (periods h rows (run s (events d rows))) := by
  induction binding generalizing s previous with
  | nil => exact .nil _
  | @skip r rs code other _ ih =>
    simpa [events,run,periods,other] using
      ih (step s (timed d r.command)).2 previous held (covers_step_mono _ _ _ covered)
  | @take r rs ins code own reserved fixed cal _ ih =>
    let e := timed d r.command
    have mine : lock h ∈ e.resources := reserved
    have duration : e.duration = 1000 * instructionDuration h.device ins := by
      simpa [e,timed,fixed] using cal
    have afterPrev := step_respects s e previous covered (.inr (.inr ⟨_,held,mine⟩))
    have later := ih (step s e).2 (e,(step s e).1) mine (covers_step_self s e)
    change Ordered h _ _ (periods h (r::rs) ((e,(step s e).1)::run (step s e).2 (events d rs)))
    simp only [periods,List.zip_cons_cons,List.filterMap_cons,own,if_true] at later ⊢
    rw [duration] at later ⊢
    exact .cons afterPrev later

/-- For any factory durations, the one shared clock respects all resource conflicts,
starts each command as early as any feasible clock for this order, and sends legal
instruction times to every bound endpoint whose device rules passed the retiming check. -/
theorem compiled_clock (rows : List Row) (d : Nat → Nat) :
    let clock := run ⟨[],0,0⟩ (events d rows)
    clock.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2) ∧
    (∀ other : List (Event Resource × Nat), other.map Prod.fst = events d rows →
      other.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2) →
      List.Forall₂ (· ≤ ·) (clock.map Prod.snd) (other.map Prod.snd)) ∧
    ∀ h pos code, Bound h rows code → Stable h pos 0 code →
      DeviceSchedule.Scheduled h pos 0 code (periods h rows clock) := by
  refine ⟨run_exclusive _ _, ?_, ?_⟩
  · intro other same feasible
    rw [← same]
    exact run_earliest other feasible
  · intro h pos code bound safe
    let initial : Event Resource × Nat := (⟨[lock h],0,false⟩,0)
    exact scheduled_of_retiming safe (Nat.le_refl 0)
      (ordered_from bound d ⟨[],0,0⟩ initial (by simp [initial]) (by simp [Covers,initial]))

def checkBound (h : DeviceSchedule.Hardware) (index : Nat) : (rows : List Row) →
    (code : List HardwareInstruction) → Except String (PLift (Bound h rows code))
  | [], [] => return ⟨.nil⟩
  | [], _::_ => throw s!"module {h.module} has missing clock instructions"
  | r::rs, code => do
    if own : owner r = some h.module then
      let ins::tail := code | throw s!"module {h.module} has an extra clock instruction"
      unless r.node.key == s!"local/{h.module}/{index}" && r.node.instruction == some index do
        throw s!"module {h.module} instruction {index} differs from the issue order"
      if reserved : r.command.base.resources.any (fun k ↦ decide (k = lock h)) then
        if fixed : r.command.factory = none then
          if cal : r.command.base.duration = 1000 * instructionDuration h.device ins then
            let rest ← checkBound h (index+1) rs tail
            have member : lock h ∈ r.command.base.resources := by
              obtain ⟨k,hk,eqn⟩ := List.any_eq_true.mp reserved
              exact (of_decide_eq_true eqn) ▸ hk
            return ⟨.take own member fixed cal rest.down⟩
        throw s!"module {h.module} instruction {index} has a variable or uncalibrated duration"
      throw s!"module {h.module} instruction {index} is missing its lane lock"
    else
      let rest ← checkBound h index rs code
      return ⟨.skip own rest.down⟩

/-- Elaborate the shared physical issue plan and check its nominal QCCDCert start times. -/
def clockRows (c : EndpointClock.Clock) : Except String (List Row) := do
  let _ ← EndpointClock.timeline c
  let rows : List Row ← c.nodes.mapM fun n ↦ do
    let resources := n.locks.map Sum.inl ++ n.parents.map (fun k ↦ Sum.inr (k,n.key)) ++
      (c.nodes.filter fun child ↦ child.parents.contains n.key).map (fun child ↦ Sum.inr (n.key,child.key))
    let factory ← if n.kind = "factory" then do
      let some job := n.job | throw "factory without a job"
      pure (some job)
    else pure none
    return (⟨n,⟨⟨resources,n.ns,false⟩,factory,n.kind == "done"⟩⟩ : Row)
  let factories : List (Nat × Nat) := rows.filterMap fun r ↦ r.command.factory.map fun job ↦ (job,r.node.ns)
  unless (factories.map Prod.fst).Nodup do throw "duplicate factory job on the network clock"
  let d := fun job ↦ (factories.lookup job).getD 0
  let clock := run ⟨[],0,0⟩ (events d rows)
  unless clock.map Prod.snd == c.starts do throw "declared starts differ from the QCCDCert clock"
  return rows

def checkCase (j : Json) : Except String Json := do
  let c ← j.getObjValAs? EndpointClock.Clock "clock"
  let rows ← clockRows c
  let mut modules := #[]
  for ep in (← j.getObjValAs? (List Json) "endpoints") do
    let h ← ep.getObjValAs? DeviceSchedule.Hardware "hardware"
    let raw ← ep.getObjValAs? HardwareExecution "execution"
    unless !modules.contains h.module do throw "repeated module on the network clock"
    let _ ← checkBound h 1 rows raw.instructions
    modules := modules.push h.module
  unless c.nodes.all (fun e ↦ e.module.all modules.contains) do throw "unbound clock module"
  let prerequisites ← ProtocolTiming.check j c.nodes (rows.map Row.command)
  return Json.mkObj [("modules",toJson modules),("factoryJobs",toJson (rows.filterMap (·.command.factory))),
    ("commands",toJson rows.length),("prerequisites",toJson prerequisites)]

end QCCD.Distributed.NetworkRetiming

open Lean QCCD.Distributed.NetworkRetiming in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NETWORK_RETIMING" then
    let doc ← IO.ofExcept (Json.parse (← IO.FS.readFile path))
    let cases ← IO.ofExcept (doc.getObjValAs? (List Json) "cases")
    let results ← IO.ofExcept (cases.mapM checkCase)
    IO.println (Json.mkObj [("theorem",toJson "QCCD.Distributed.NetworkRetiming.compiled_clock"),
      ("protocolTheorem",toJson "QCCD.Distributed.ProtocolTiming.admitted_order"),
      ("cases",toJson results)]).compress
