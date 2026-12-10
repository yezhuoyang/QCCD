import DirectSubmission
import SynthesizedMachine

/-! Bind hardware proposals to the installed machines after searching data homes. -/
namespace QCCD.Distributed.PlacedSubmission

open Lean

structure Cost where
  input : Nat
  pairs : Nat
  time : Nat
  deriving DecidableEq

def dominates (a b : Cost) : Bool :=
  a.pairs ≤ b.pairs && a.time ≤ b.time && (a.pairs < b.pairs || a.time < b.time)

def frontier (cs : List Cost) : List Cost :=
  cs.filter fun c ↦ !(cs.any fun other ↦ dominates other c)

/-- The reported alternatives are exactly the submitted finite schedules for which no other
schedule improves one resource without worsening the other. Tied designs both qualify. -/
theorem frontier_exact {cs : List Cost} {c : Cost} :
    c ∈ frontier cs ↔ c ∈ cs ∧ ∀ d ∈ cs, dominates d c = false := by
  simp [frontier]

structure Bank where
  counts : List Nat
  demand : Nat
  checked : ∀ n ∈ counts, n = demand

/-- For any list of signed choices (including repeated banks), sum the actual request counts. -/
theorem signed_demand {bs : List Bank} {ns : List Nat}
    (run : List.Forall₂ (fun n (b : Bank) ↦ n ∈ b.counts) ns bs) :
    ns.sum = (bs.map Bank.demand).sum := by
  induction run with
  | nil => rfl
  | cons mem _ ih => simp [Bank.checked _ _ mem, ih]

private def bank (clocks : List EndpointClock.Clock) : Except String Bank := do
  let counts ← clocks.mapM fun clock ↦ do
    let rows ← NetworkRetiming.clockRows clock
    return rows.countP (·.command.factory.isSome)
  let some demand := counts.head? | throw "empty native feedback bank"
  if eq : ∀ n ∈ counts, n = demand then return ⟨counts, demand, eq⟩
  throw "factory demand differs across signed native arms"

private def demand (schedule : Json) : Except String Nat := do
  let banks ← (← schedule.getObjValAs? (List (List EndpointClock.Clock)) "clocks").mapM bank
  let order ← schedule.getObjValAs? (List Nat) "order"
  let used ← order.mapM fun k ↦ banks[k]?.elim (throw "absent signed bank") pure
  have _ := @signed_demand used
  return (used.map Bank.demand).sum

/-- The global placement search releases data homes and selects the four-sweep routing profile. -/
def proposal (machine : Json) (search : Bool) : Except String Json := do
  if !search then return machine
  let fields ← machine.getObj?
  return ((Json.obj (fields.erase "homes")).setObjVal! "routing" "bridge").setObjVal!
    "relayPlacementObjective" "bell-pairs"

def verifyFile (packet : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← packet.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let search ← packet.getObjValAs? Bool "minimizeRelayPairs"
  let mut cases := #[]
  let mut homes := #[]
  let mut pairs : Array (Option Nat) := #[]
  let mut costs := #[]
  for (entry, i) in (← packet.getObjValAs? (List Json) "inputs").zipIdx do
    let design ← proposal (← entry.getObjVal? "machine") search
    if let .ok schedule := entry.getObjVal? "schedule" then
      let original ← SynthesizedMachine.decode design
      let native ← SynthesizedMachine.decode (← schedule.getObjVal? "machine")
      unless SynthesizedMachine.Fits width original native do
        throw "installed native hardware or fixed homes differ from the submitted proposal"
      homes := homes.push (toJson ((native.homes.getD []).take width))
      let n ← demand schedule
      pairs := pairs.push (some n)
      costs := costs.push (⟨i,n,← schedule.getObjValAs? Nat "worstBlockSumNs"⟩ : Cost)
    else
      homes := homes.push Json.null
      pairs := pairs.push none
    cases := cases.push (entry.setObjVal! "machine" design)
  let checked ← DirectSubmission.verifyFile (packet.setObjVal! "inputs" (.arr cases))
  let _ := @frontier_exact costs.toList
  return checked.setObjVal! "installedDataHomes" (.arr homes)
    |>.setObjVal! "bellPairs" (toJson pairs)
    |>.setObjVal! "paretoInputs" (toJson ((frontier costs.toList).map Cost.input))
    |>.setObjVal! "frontierTheorem" (toJson (toString ``frontier_exact))

end QCCD.Distributed.PlacedSubmission

open Lean QCCD.Distributed.PlacedSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PLACED_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
