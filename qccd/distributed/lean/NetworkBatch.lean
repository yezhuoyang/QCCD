import NetworkSemantics

/-! Exhaustive feedback for a fixed placement, source circuit, and accepted factory history. -/
namespace QCCD.Distributed.NetworkBatch

open Lean
open QCCD.Dynamic QCCD.OpenQASM NetworkCircuit NetworkSemantics

def assignments : Nat → List (List Bool)
  | 0 => [[]]
  | n+1 => [false,true].flatMap fun b ↦ (assignments n).map (b :: ·)

theorem covers {n : Nat} {seen : List (List Bool)} (full : seen = assignments n)
    (flags : List Bool) (width : flags.length = n) : flags ∈ seen := by
  subst seen
  subst n
  induction flags with
  | nil => simp [assignments]
  | cons b bs ih => cases b <;> simp [assignments, ih]

private def history (run : Json) : Except String (Json × List Bool) := do
  let mut jobs := #[]
  let mut flags := #[]
  for j in (← run.getObjValAs? (List Json) "jobs") do
    if (← j.getObjVal? "prep") == Json.null then jobs := jobs.push j
    else
      flags := (flags.push (← j.getObjValAs? Bool "m1")).push (← j.getObjValAs? Bool "m2")
      jobs := jobs.push ((j.setObjVal! "m1" (toJson false)).setObjVal! "m2" (toJson false))
  return (run.setObjVal! "jobs" (toJson jobs), flags.toList)

private def common (c first : Certificate) :
    Except String (NetworkCircuit.Execution first.data first.physical first.remote first.gates) :=
  if same : c.data = first.data ∧ c.physical = first.physical ∧ c.remote = first.remote ∧ c.gates = first.gates then
    .ok (by rw [← same.1, ← same.2.1, ← same.2.2.1, ← same.2.2.2]; exact c.execution)
  else .error "feedback branches differ in register layout, remote count or source gates"

/-- Summing the actual native outputs after hiding private detector and message bits
gives the original circuit's density matrix, conditional on this factory history. -/
theorem complete_channel {d p r : Nat} {gs : List Normalized.Gate} (runs : List (NetworkCircuit.Execution d p r gs))
    (allBranches : runs.length = 4^r) (extra : Nat) (env : String → ℝ) (b : Quantum.Branch (p+extra))
    (clean : Clean d p b.quantum) :
    (runs.flatMap (fun run ↦ (run.raw.foldl (Native.act extra env) [b]).map Quantum.Branch.quantum)).sum =
      ideal env gs b.quantum := by
  have sum_eq (xs : List (NetworkCircuit.Execution d p r gs)) :
      (xs.flatMap (fun run ↦ (run.raw.foldl (Native.act extra env) [b]).map Quantum.Branch.quantum)).sum =
        xs.length • ((1/4 : ℂ)^r • ideal env gs b.quantum) := by
    induction xs with
    | nil => simp
    | cons x xs ih =>
      simp only [List.flatMap_cons, x.quantum extra env b clean, List.singleton_append,
        List.sum_cons, ih, List.length_cons, add_nsmul, one_nsmul, add_comm]
  rw [sum_eq, allBranches, ← Nat.cast_smul_eq_nsmul ℂ, smul_smul]
  push_cast
  rw [← mul_pow, show (4 : ℂ) * (1/4) = 1 by norm_num, one_pow, one_smul]

def verifyFile (j : Json) : Except String Json := do
  let (baseline,original) ← history (← j.getObjVal? "sourceRun")
  let cases ← j.getObjValAs? (List Json) "cases"
  unless cases.length == 2^original.length do throw "incomplete feedback enumeration"
  let mut seen := #[]
  let mut certs := #[]
  for w in cases do
    let (same,flags) ← history (← w.getObjVal? "circuit")
    unless same == baseline do throw "feedback branch changed the circuit, design or factory history"
    seen := seen.push flags
    certs := certs.push (← NetworkSemantics.checkedFile w)
  if full : seen.toList = assignments original.length then
    have _ := covers full
    let some first := certs[0]? | throw "empty feedback instrument"
    let runs ← certs.toList.mapM (common · first)
    if count : runs.length = 4^first.remote then
      have _ := complete_channel runs count
      return Json.mkObj [("coverageTheorem",toJson "QCCD.Distributed.NetworkBatch.covers"),
        ("channelTheorem",toJson "QCCD.Distributed.NetworkBatch.complete_channel"),
        ("feedbackBits",toJson original.length),("cases",toJson (certs.map (·.report)))]
    throw "branch count differs from the number required for a complete native channel"
  throw "missing, duplicated or reordered feedback assignment"

end QCCD.Distributed.NetworkBatch

open Lean QCCD.Distributed.NetworkBatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NETWORK_BATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
