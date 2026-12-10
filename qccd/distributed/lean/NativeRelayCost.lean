import RelayPlacementCost
import NetworkRetiming
import SynthesizedMachine

/-! Match Bell-factory instructions in the linked native clocks to the certified relay jobs. -/
namespace QCCD.Distributed.NativeRelayCost

open Lean Circuit

abbrev Shape := List (Circuit.Gate × Bool)

def shape (jobs : List Job) : Shape := jobs.map fun j ↦ (j.gate, j.prep.isSome)

def requests (offset : Nat) : Shape → List Nat
  | [] => []
  | (_, prep) :: ops =>
    let rest := requests (offset + 1) ops
    if prep then offset :: rest else rest

private theorem shifted (offset start : Nat) (ops : Shape) :
    (requests start ops).map (offset + ·) = requests (offset + start) ops := by
  induction ops generalizing start with
  | nil => rfl
  | cons op ops ih => cases h : op.2 <;> simp [requests, h, ih, Nat.add_assoc]

private theorem requests_append (offset : Nat) (a b : Shape) :
    requests offset (a ++ b) = requests offset a ++ requests (offset + a.length) b := by
  induction a generalizing offset with
  | nil => simp [requests]
  | cons op ops ih =>
    have clock : offset + 1 + ops.length = offset + (ops.length + 1) := by omega
    cases h : op.2 <;> simp [requests, h, ih, clock]

theorem count_requests (jobs : List Job) (offset : Nat) :
    (requests offset (shape jobs)).length = jobs.countP (fun j ↦ j.prep.isSome) := by
  induction jobs generalizing offset with
  | nil => rfl
  | cons j js ih => cases h : j.prep.isSome <;> simp [shape, requests, h] at ih ⊢ <;> simp [ih]

structure Bank where
  ops : Shape
  arms : List (List Nat)
  valid : ∀ r ∈ arms, r.Perm (requests 0 ops)

/-- Pick any installed arm when its block issues. Factory clocks can issue independent
requests in a different order. Repeated blocks get distinct global job addresses. -/
inductive Issues : Nat → List Bank → List Nat → Prop
  | nil {k} : Issues k [] []
  | cons {k b bs r tail} (arm : r ∈ b.arms) (rest : Issues (k + b.ops.length) bs tail) :
      Issues k (b :: bs) (r.map (k + ·) ++ tail)

theorem issued_jobs {k bs actual} (execution : Issues k bs actual) :
    actual.Perm (requests k (bs.flatMap Bank.ops)) := by
  induction execution with
  | nil => exact List.Perm.refl _
  | @cons k b bs r tail arm _ ih =>
    have head := (b.valid r arm).map (k + ·)
    rw [shifted,Nat.add_zero] at head
    simpa [requests_append] using head.append ih

/-- Every native history consumes one accepted pair per certified logical preparation
at the same global job address, for any composition of covered blocks. -/
theorem every_history {jobs bs actual} (matchesSource : bs.flatMap Bank.ops = shape jobs)
    (execution : Issues 0 bs actual) :
    actual.Perm (requests 0 (shape jobs)) ∧ actual.length = jobs.countP (fun j ↦ j.prep.isSome) := by
  have perm := issued_jobs execution
  rw [matchesSource] at perm
  exact ⟨perm, perm.length_eq.trans (count_requests jobs 0)⟩

private def readBank (design : SynthesizedMachine.Design) (width : Nat) (rows : List Json) :
    Except String Bank := do
  let some first := rows.head? | throw "empty native relay bank"
  let gs := shape (← (← first.getObjVal? "circuit").getObjValAs? (List Job) "jobs")
  let arms ← rows.mapM fun row ↦ do
    let run ← row.getObjVal? "circuit"
    let installed ← SynthesizedMachine.decode (← run.getObjVal? "machine")
    unless SynthesizedMachine.Fits width design installed && design.homes == installed.homes do
      throw "signed native arm uses different relay homes or hardware"
    unless shape (← run.getObjValAs? (List Job) "jobs") == gs do
      throw "signed native arm changes the routed gate or preparation stream"
    let clock ← NetworkRetiming.clockRows (← row.getObjValAs? EndpointClock.Clock "clock")
    return clock.filterMap (·.command.factory)
  if ok : ∀ r ∈ arms, r.Perm (requests 0 gs) then return ⟨gs,arms,ok⟩
  throw "native clock has missing, duplicate or misaddressed Bell requests"

def verifyFile (packet : Json) : Except String Json := do
  let bound ← RelayPlacementCost.verifyFile packet
  let run ← packet.getObjVal? "run"
  let source ← (← run.getObjVal? "routing").getObjValAs? String "source"
  unless (← packet.getObjValAs? String "source") == source do throw "different original relay circuit"
  let design ← SynthesizedMachine.decode (← run.getObjVal? "machine")
  let lib ← (← packet.getObjValAs? (List (List Json)) "banks").mapM
    (readBank design (design.homes.getD []).length)
  let order ← packet.getObjValAs? (List Nat) "order"
  let bs ← order.mapM fun i ↦ lib[i]?.elim (throw "absent native relay block") pure
  let jobs ← run.getObjValAs? (List Job) "jobs"
  if eq : bs.flatMap Bank.ops = shape jobs then
    have _ := fun actual ↦ @every_history jobs bs actual eq
    let ids := requests 0 (shape jobs)
    unless ids.length == (← bound.getObjValAs? Nat "scheduledPairs") do throw "different Bell demand"
    return (bound.setObjVal! "nativeTheorem" (toJson (toString ``every_history)))
      |>.setObjVal! "nativeRequestJobs" (toJson ids)
      |>.setObjVal! "checkedNativeArms" (toJson (lib.map (·.arms.length)).sum)
  throw "native block cover differs from the certified lowered relay jobs"

end QCCD.Distributed.NativeRelayCost

open Lean QCCD.Distributed.NativeRelayCost in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_RELAY_COST" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
