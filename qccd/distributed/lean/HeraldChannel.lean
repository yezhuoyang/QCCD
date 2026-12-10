import NetworkBatch
import Bridge
import FactoryReject

/-! Successful native output, including the probability of exhausting a bounded Bell factory. -/
namespace QCCD.Distributed.HeraldChannel

open Lean QCCD.Dynamic QCCD.OpenQASM NetworkSemantics NetworkCircuit

structure Instrument (d p r : Nat) (gs : List Normalized.Gate) where
  runs : List (NetworkCircuit.Execution d p r gs)
  complete : runs.length = 4^r

/-- An accepted call may select different native programs for each acceptance time
and either Bell sign. Rejection of all attempts yields no successful output. -/
inductive Bank (d p r cap : Nat) (gs : List Normalized.Gate) : Nat → Type
  | ready : Instrument d p r gs → Bank d p r cap gs 0
  | request {n} : (Fin cap → Bool → Bank d p r cap gs n) → Bank d p r cap gs (n+1)

noncomputable def attempts {S : Type} [Zero S] [Add S] [SMul ℂ S] (rate : ℂ) :
    (k : Nat) → (Fin k → S) → S
  | 0, _ => 0
  | k+1, accept => rate • accept 0 + (1-rate) • attempts rate k (fun i ↦ accept i.succ)

theorem attempts_const {S : Type} [AddCommMonoid S] [Module ℂ S] (rate : ℂ)
    (k : Nat) (v : S) : attempts rate k (fun _ ↦ v) = (1-(1-rate)^k) • v := by
  induction k with
  | zero => simp [attempts]
  | succ k ih =>
    rw [attempts, ih, smul_smul, ← add_smul, pow_succ]
    congr 1
    ring

noncomputable def timeoutMass (rate : ℂ) (cap : Nat) : Nat → ℂ
  | 0 => 0
  | n+1 => (1-rate)^cap + attempts rate cap (fun _ ↦ timeoutMass rate cap n)

/-- The first exhausted request stops the circuit. All earlier factories must
have succeeded within budget. -/
theorem first_exhaustion (rate : ℂ) (cap n : Nat) :
    timeoutMass rate cap n = 1-(1-(1-rate)^cap)^n := by
  induction n with
  | zero => simp [timeoutMass]
  | succ n ih =>
    rw [timeoutMass, attempts_const rate cap (timeoutMass rate cap n), ih, smul_eq_mul, pow_succ]
    ring

noncomputable def output {d p r cap gs} (rate : ℂ) (extra : Nat) (env : String → ℝ)
    (b : Quantum.Branch (p+extra)) : {n : Nat} → Bank d p r cap gs n → NetworkReadout.Reg (p+extra)
  | _, .ready instrument =>
    (instrument.runs.flatMap (fun x ↦ (x.raw.foldl (Native.act extra env) [b]).map Quantum.Branch.quantum)).sum
  | _, .request next => attempts rate cap (fun k ↦ (1/2 : ℂ) •
      (output rate extra env b (next k false) + output rate extra env b (next k true)))

/-- For independent fresh attempts with equal sign probabilities, the successful
subchannel on arbitrary entangled data is the ideal circuit times its success probability. -/
theorem successful_channel {d p r cap gs n} (bank : Bank d p r cap gs n) (rate : ℂ)
    (extra : Nat) (env : String → ℝ) (b : Quantum.Branch (p+extra)) (clean : Clean d p b.quantum) :
    output rate extra env b bank = ((1-(1-rate)^cap)^n) • ideal env gs b.quantum := by
  induction bank with
  | ready i => simpa [output] using NetworkBatch.complete_channel i.runs i.complete extra env b clean
  | @request n next ih =>
    simp only [output, ih, ← add_smul, smul_smul]
    rw [attempts_const rate cap ((1/2 * ((1-(1-rate)^cap)^n + (1-(1-rate)^cap)^n) : ℂ) •
      ideal env gs b.quantum), smul_smul, pow_succ]
    congr 1
    ring

/-- Averaging over any finite ensemble of admitted duration-dependent schedules
preserves the same successful subchannel when the ensemble weights sum to one. -/
theorem timing_mixture {d p r cap gs n} (banks : List (ℂ × Bank d p r cap gs n))
    (rate : ℂ) (extra : Nat) (env : String → ℝ) (b : Quantum.Branch (p+extra))
    (clean : Clean d p b.quantum) :
    (banks.map (fun w ↦ w.1 • output rate extra env b w.2)).sum =
      ((banks.map Prod.fst).sum * (1-(1-rate)^cap)^n) • ideal env gs b.quantum := by
  induction banks with
  | nil => simp
  | cons w ws ih =>
    simp only [List.map_cons,List.sum_cons,successful_channel w.2 rate extra env b clean,
      ih,smul_smul,← add_smul,add_mul]

private abbrev Class := Nat × Bool

private def record (run : Json) : Except String (List Class × List Bool × Json) := do
  let mut classes := #[]
  let mut flags := #[]
  let mut jobs := #[]
  for j in (← run.getObjValAs? (List Json) "jobs") do
    let prep ← j.getObjVal? "prep"
    if prep == Json.null then jobs := jobs.push j
    else
      let trials ← prep.getObjValAs? (List Json) "attempts"
      let some last := trials.getLast? | throw "empty factory history"
      let [a,b] ← last.getObjValAs? (List Int) "signs" | throw "missing raw Bell signs"
      let neg ← j.getObjValAs? Bool "negative"
      unless [(-1 : Int),1].contains a && [(-1 : Int),1].contains b && neg == (a != b) do
        throw "native sign differs from the accepted factory signs"
      classes := classes.push (trials.length,neg)
      flags := (flags.push (← j.getObjValAs? Bool "m1")).push (← j.getObjValAs? Bool "m2")
      jobs := jobs.push ((j.setObjVal! "m1" (toJson false)).setObjVal! "m2" (toJson false))
  return (classes.toList, flags.toList, run.setObjVal! "jobs" (toJson jobs))

private def native (w : Json) : Except String Certificate := do
  let c ← NetworkSemantics.checkedFile w
  let run ← w.getObjVal? "circuit"
  if (← run.getObjVal? "machine").getObjValAs? String "routing" == .ok "bridge" then
    let tr ← Bridge.translation run
    if h : tr.lowered.stages.expanded.qubits = c.data ∧ c.data ≤ c.physical ∧ tr.lowered.gates = c.gates then
      return ⟨c.data,c.physical,c.remote,tr.original.gates,Bridge.sourceExecution tr c.execution h.1 h.2.1 h.2.2,
        c.report.setObjVal! "sourceRouting" (Bridge.report tr)⟩
    throw "routed native program differs from original"
  if (run.getObjVal? "routing").isOk then throw "original routing source requires a bridge machine"
  return c

private def bankOf {d p r cap gs} (leaves : Std.HashMap (List Class) (Instrument d p r gs)) :
    (n : Nat) → List Class → Except String (Bank d p r cap gs n)
  | 0, prior => do
    let some i := leaves[prior.reverse]? | throw "missing count/sign history"
    return .ready i
  | n+1, prior => do
    let branches ← (List.finRange cap).mapM fun k ↦ do
      let plus ← bankOf leaves n ((k.val+1,false)::prior)
      let minus ← bankOf leaves n ((k.val+1,true)::prior)
      pure (plus,minus)
    if len : branches.length = cap then
      return .request (fun k sign ↦
        let pair := branches[k.val]'(by rw [len]; exact k.isLt)
        if sign then pair.2 else pair.1)
    throw "invalid retry fanout"

structure CheckedBank where
  first : Certificate
  cap : Nat
  bank : Bank first.data first.physical first.remote cap first.gates first.remote
  sourceRun : Json
  historyCount : Nat
  cases : Array Json

def checkedBank (j : Json) : Except String CheckedBank := do
  let cap ← j.getObjValAs? Nat "attemptLimit"
  if cap == 0 then throw "zero retry budget"
  let histories ← j.getObjValAs? (List (List Json)) "histories"
  let some head := histories.head?.bind List.head? | throw "empty native bank"
  let first ← native head
  let ref ← head.getObjVal? "circuit"
  let mut leaves : Std.HashMap (List Class) (Instrument first.data first.physical first.remote first.gates) := ∅
  let mut cases := #[]
  for ws in histories do
    let some w := ws.head? | throw "empty native history"
    let run ← w.getObjVal? "circuit"
    for key in ["machine","source","routing","sourceGates"] do
      unless (run.getObjVal? key).toOption == (ref.getObjVal? key).toOption do
        throw "histories belong to different machines or source circuits"
    let (key,_,base) ← record run
    unless key.length == first.remote && key.all (fun x ↦ 0 < x.1 && x.1 ≤ cap) &&
        !leaves.contains key do throw "duplicate or out-of-budget history"
    let mut runs := #[]
    let mut seen := #[]
    for item in ws do
      let (_,bits,variant) ← record (← item.getObjVal? "circuit")
      unless variant == base do throw "feedback changed the factory history"
      seen := seen.push bits
      let c ← native item
      if h : c.data = first.data ∧ c.physical = first.physical ∧ c.remote = first.remote ∧ c.gates = first.gates then
        runs := runs.push (show NetworkCircuit.Execution first.data first.physical first.remote first.gates from by
          rw [← h.1, ← h.2.1, ← h.2.2.1, ← h.2.2.2]; exact c.execution)
        cases := cases.push c.report
      else throw "incompatible native registers or source"
    unless seen.toList == NetworkBatch.assignments (2*first.remote) do throw "incomplete native feedback"
    if count : runs.toList.length = 4^first.remote then
      leaves := leaves.insert key ⟨runs.toList,count⟩
    else throw "wrong native branch count"
  let bank ← bankOf (cap := cap) leaves first.remote []
  return ⟨first,cap,bank,ref,histories.length,cases⟩

def verifyFile (j : Json) : Except String Json := do
  let ⟨first,cap,bank,_,historyCount,cases⟩ ← checkedBank j
  let [(a,b),(c,d)] ← j.getObjValAs? (List (Nat × Nat)) "goodFractions" | throw "expected two raw fractions"
  unless 0 < b && a ≤ b && 0 < d && c ≤ d do throw "invalid raw fractions"
  let rate := FactoryProjection.rate ((a : ℚ)/b) ((c : ℚ)/d)
  have _ := FactoryProjection.rate_correct ((a : ℚ)/b) ((c : ℚ)/d)
  have _ := FactoryReject.rejected_spectators (n := first.physical) (gc := (a : ℝ)/b) (gt := (c : ℝ)/d)
  have _ := FactoryReject.exhausted_spectators (n := first.physical) ((a : ℝ)/b) ((c : ℝ)/d)
  have _ := FactoryReject.signed_acceptance ((a : ℝ)/b) ((c : ℝ)/d)
  have _ := successful_channel bank (rate : ℂ)
  have _ := first_exhaustion (rate : ℂ) cap first.remote
  let prob := (1-(1-rate)^cap)^first.remote
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.HeraldChannel.successful_channel"),
    ("factoryTheorem",toJson "QCCD.Distributed.FactoryProjection.rate_correct"),
    ("rejectionTheorem",toJson "QCCD.Distributed.FactoryReject.rejected_spectators"),
    ("isolatedTimeoutTheorem",toJson "QCCD.Distributed.FactoryReject.exhausted_spectators"),
    ("signTheorem",toJson "QCCD.Distributed.FactoryReject.signed_acceptance"),
    ("timeoutTheorem",toJson "QCCD.Distributed.HeraldChannel.first_exhaustion"),
    ("success",toJson (prob.num,prob.den)),("timeout",toJson ((1-prob).num,(1-prob).den)),
    ("remoteCalls",toJson first.remote),("histories",toJson historyCount),("cases",toJson cases)]

end QCCD.Distributed.HeraldChannel

open Lean QCCD.Distributed.HeraldChannel in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_HERALD_CHANNEL" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
