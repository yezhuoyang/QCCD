import HeraldChannel
import OpticalRetry

/-! The successful native channel with heterogeneous optical-link calibrations. -/
namespace QCCD.Distributed.HeraldDesign

open Lean QCCD.Dynamic QCCD.OpenQASM NetworkCircuit NetworkSemantics HeraldChannel OpticalRetry

/-- A request uses the matching portion of the checked native bank. The raw optical
phase may vary between attempts and requests while it is common to the two raw pairs. -/
noncomputable def output {d p r cap gs} (extra : Nat) (env : String → ℝ)
    (b : Quantum.Branch (p+extra)) : {n : Nat} → Bank d p r cap gs n →
    (Fin n → Calibration cap) → (Fin n → Nat → OpticalRetry.Phase) → NetworkReadout.Reg (p+extra)
  | _, .ready instrument, _, _ =>
    (instrument.runs.flatMap (fun x ↦ (x.raw.foldl (Native.act extra env) [b]).map
      Quantum.Branch.quantum)).sum
  | _, .request next, plan, phase =>
    trials (plan 0) (plan 0).tries.val (fun i ↦ phase 0 i.val) fun i minus ↦
      let available : Fin cap := ⟨i.val, Nat.lt_of_lt_of_le i.isLt (Nat.le_of_lt_succ (plan 0).tries.isLt)⟩
      output extra env b (next available minus) (fun j ↦ plan j.succ) (fun j ↦ phase j.succ)

/-- Summing actual raw readout weights and QCCDCert feedback programs gives the
source output times the product of the separately calibrated request probabilities. -/
theorem native_channel {d p r cap gs n} (bank : Bank d p r cap gs n)
    (plan : Fin n → Calibration cap) (phase : Fin n → Nat → OpticalRetry.Phase)
    (extra : Nat) (env : String → ℝ) (b : Quantum.Branch (p+extra)) (clean : Clean d p b.quantum) :
    output extra env b bank plan phase = (probability n plan : ℂ) • ideal env gs b.quantum := by
  induction bank with
  | ready i =>
    simpa [output,probability] using NetworkBatch.complete_channel i.runs i.complete extra env b clean
  | @request n next ih =>
    simp only [output,ih,complete_trials,smul_smul,probability,Calibration.success]
    push_cast
    rfl

structure LinkProfile where
  a : Nat
  b : Nat
  goodFractions : List (Nat × Nat)
  attempts : Nat
  deriving FromJson

private def calibration (cap : Nat) (l : LinkProfile) : Except String (Calibration cap) := do
  let [(a,b),(c,d)] := l.goodFractions | throw "two raw-pair fractions required"
  unless b > 0 && d > 0 && a ≤ b && c ≤ d do throw "raw-pair fraction outside [0,1]"
  if bound : l.attempts < cap+1 then
    return ⟨(a : ℚ)/b,(c : ℚ)/d,⟨l.attempts,bound⟩⟩
  throw "retry allocation exceeds the compiled native bank"

structure Profile (cap n : Nat) where
  size : Nat
  design : Fin size → Calibration cap
  owner : Fin n → Fin size
  requests : List (Nat × (Nat × Nat))

def readProfile (checked : CheckedBank) (profiles : List LinkProfile) :
    Except String (Profile checked.cap checked.first.remote) := do
  let edges := profiles.map (fun l ↦ (l.a,l.b))
  unless edges.Nodup && profiles.all (fun l ↦ l.a < l.b) do throw "invalid optical link profile"
  let configs ← profiles.mapM (calibration checked.cap)
  let m ← checked.sourceRun.getObjValAs? Circuit.Machine "machine"
  let jobs ← checked.sourceRun.getObjValAs? (List Circuit.Job) "jobs"
  let requests ← (jobs.zipIdx.filter (fun (job,_) ↦ job.prep.isSome)).mapM fun (job,id) ↦ do
    let [q,r] := job.gate.wires | throw "invalid remote CNOT"
    let some a := m.homes[q]? | throw "missing control home"
    let some b := m.homes[r]? | throw "missing target home"
    return (id,(min a b,max a b))
  let used := requests.map Prod.snd
  unless edges.all used.contains do throw "unused optical link profile"
  let owners ← used.mapM fun edge ↦ do
    let some pos := edges.zipIdx.lookup edge | throw "missing optical link profile"
    if h : pos < configs.length then return (⟨pos,h⟩ : Fin configs.length)
    throw "link calibration missing"
  if len : owners.length = checked.first.remote then
    return ⟨configs.length, fun i ↦ configs[i], fun i ↦ owners[i.val]'(by rw [len]; exact i.isLt),
      requests⟩
  throw "retry allocation differs from the native remote call count"

def verifyFile (j : Json) : Except String Json := do
  let checked ← checkedBank (← j.getObjVal? "witness")
  let p ← readProfile checked (← j.getObjValAs? (List LinkProfile) "links")
  let config := fun i ↦ p.design (p.owner i)
  have _ := native_channel checked.bank config
  let prob := probability checked.first.remote config
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.HeraldDesign.native_channel"),
    ("requests",toJson p.requests),("success",toJson (prob.num,prob.den)),
    ("timeout",toJson ((1-prob).num,(1-prob).den))]

end QCCD.Distributed.HeraldDesign

open Lean QCCD.Distributed.HeraldDesign in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_HERALD_DESIGN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
