import EndpointClock
import QCCD.Dynamic.Hardware

/-! Replay timestamped endpoint instructions at their device calibrations. The archive
clock is in ns and QCCDCert device calibrations are in µs. Scaling every operand keeps
comparisons, addition and truncated subtraction exact even between whole device ticks. -/
namespace QCCD.Distributed.DeviceSchedule

open Lean QCCD.Dynamic

def baseAt (f : Dynamic.Frame) (t : Nat) : QCCD.Native.NatExpr → Nat
  | .start => t
  | .finish => t + 1000*f.duration
  | .add a b => baseAt f t a + baseAt f t b
  | .sub a b => baseAt f t a - baseAt f t b
  | e => 1000 * evalBase f e

def exprAt (f : Dynamic.Frame) (t : Nat) : Dynamic.NatExpr → Nat
  | .base e => baseAt f t e
  | .add a b => exprAt f t a + exprAt f t b
  | .sub a b => exprAt f t a - exprAt f t b
  | e => 1000 * evalNat f e

def ruleAt (f : Dynamic.Frame) (t : Nat) : Dynamic.Rule → Bool
  | .le a b => exprAt f t a ≤ exprAt f t b
  | .eq a b => exprAt f t a == exprAt f t b
  | .and a b => ruleAt f t a && ruleAt f t b
  | .or a b => ruleAt f t a || ruleAt f t b
  | .not a => !ruleAt f t a
  | .implies a b => !ruleAt f t a || ruleAt f t b

theorem base_tick (f : Dynamic.Frame) (e : QCCD.Native.NatExpr) :
    baseAt f (1000*f.start) e = 1000 * evalBase f e := by
  induction e <;> simp_all [baseAt,evalBase,Nat.mul_add,Nat.mul_sub]

theorem expr_tick (f : Dynamic.Frame) (e : Dynamic.NatExpr) :
    exprAt f (1000*f.start) e = 1000 * evalNat f e := by
  induction e <;> simp_all [exprAt,evalNat,base_tick,Nat.mul_add,Nat.mul_sub]

theorem rule_tick (f : Dynamic.Frame) (r : Dynamic.Rule) :
    ruleAt f (1000*f.start) r = Dynamic.evalRule f r := by
  induction r <;> simp_all [ruleAt,Dynamic.evalRule,expr_tick]

structure Hardware where
  module : Nat
  device : Device
  rules : Dynamic.RuleSet
  qubits : Nat
  bits : Nat
  deriving FromJson

def LegalAt (h : Hardware) (pos : Placement) (ins : HardwareInstruction) (t : Nat) :=
  CoreLegal h.device h.qubits h.bits pos ins ∧
    h.rules.all (ruleAt (Dynamic.stepFrame h.device pos ins (t/1000)) t) = true ∧
    h.rules.all (ruleAt (Dynamic.stepFrame h.device pos (Dynamic.realize h.device false ins) (t/1000)) t) = true

instance (h pos ins t) : Decidable (LegalAt h pos ins t) := by unfold LegalAt; infer_instance

/-- On an integral device tick, admission is exactly the original QCCDCert predicate,
including its test of the disabled realization of each guarded instruction. -/
theorem legal_tick (h : Hardware) (pos : Placement) (ins : HardwareInstruction) (t : Nat) :
    LegalAt h pos ins (1000*t) ↔ Dynamic.Legal h.device h.rules h.qubits h.bits pos t ins := by
  have eqn (i : HardwareInstruction) (r : Dynamic.Rule) :
      ruleAt (Dynamic.stepFrame h.device pos i t) (1000*t) r = Dynamic.evalRule (Dynamic.stepFrame h.device pos i t) r :=
    rule_tick (Dynamic.stepFrame h.device pos i t) r
  simp [LegalAt,Dynamic.Legal,Dynamic.RulesHold,List.all_eq_true,eqn,evalRule_correct]

abbrev Period := Nat × Nat

/-- Native lane semantics allows gaps between instructions, and preserves the actual
placement through them. The second component of a period is its duration in ns. -/
inductive Scheduled (h : Hardware) : Placement → Nat → List HardwareInstruction → List Period → Prop
  | nil (pos t) : Scheduled h pos t [] []
  | cons {pos previous ins tail t duration times}
      (order : previous ≤ t) (calibrated : duration = 1000*instructionDuration h.device ins)
      (legal : LegalAt h pos ins t)
      (next : Scheduled h (Dynamic.nextPlacement h.device pos ins) (t+duration) tail times) :
      Scheduled h pos previous (ins::tail) ((t,duration)::times)

def checkLane (h : Hardware) (pos : Placement) (previous : Nat) :
    (code : List HardwareInstruction) → (times : List Period) →
    Except String (PLift (Scheduled h pos previous code times))
  | [], [] => return ⟨.nil pos previous⟩
  | ins::tail, (t,duration)::times => do
    if order : previous ≤ t then
      if calibrated : duration = 1000*instructionDuration h.device ins then
        if legal : LegalAt h pos ins t then
          let later ← checkLane h (Dynamic.nextPlacement h.device pos ins) (t+duration) tail times
          return ⟨.cons order calibrated legal later.down⟩
        throw s!"module {h.module} violates its device rules at {t} ns"
      throw s!"module {h.module} has an incorrect calibrated duration at {t} ns"
    throw s!"overlapping native instructions on module {h.module}"
  | _, _ => throw "the native lane and device clock have different instruction counts"

def checkCase (j : Json) : Except String Nat := do
  let clock ← j.getObjValAs? EndpointClock.Clock "clock"
  let _ ← EndpointClock.timeline clock
  let mut total := 0
  let mut owners := #[]
  for ep in (← j.getObjValAs? (List Json) "endpoints") do
    let h ← ep.getObjValAs? Hardware "hardware"
    unless !owners.contains h.module do throw "duplicate module on the device clock"
    owners := owners.push h.module
    let raw ← ep.getObjValAs? HardwareExecution "execution"
    unless InitialLegal h.device h.rules h.qubits raw.initial do throw "invalid native initial state"
    let lane := (clock.nodes.zip clock.starts).filter fun (e,_) ↦
      e.module == some h.module && !(["init","cool"].contains e.kind)
    for ((e,_),i) in lane.zipIdx do
      unless e.instruction == some (i+1) && e.key == s!"local/{h.module}/{i+1}" do
        throw "device clock instruction does not match the native lane"
    let _ ← checkLane h raw.initial 0 raw.instructions (lane.map fun (e,t) ↦ (t,e.ns))
    total := total + raw.instructions.length
  unless clock.nodes.all (fun e ↦ e.module.all owners.contains) do throw "clock has an unknown module"
  return total

def verifyFile (j : Json) : Except String Json := do
  let cases ← j.getObjValAs? (List Json) "cases"
  let counts ← cases.mapM checkCase
  return Json.mkObj [("predicate",toJson "QCCD.Distributed.DeviceSchedule.Scheduled"),
    ("tickTheorem",toJson "QCCD.Distributed.DeviceSchedule.legal_tick"),("instructions",toJson counts)]

end QCCD.Distributed.DeviceSchedule

open Lean QCCD.Distributed.DeviceSchedule in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_DEVICE_SCHEDULE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
