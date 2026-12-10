import NetworkRetiming
import SequenceBudget
import EndpointSemantics
import Mathlib.Data.List.MinMax

/-! Compare verified native schedules across hardware designs at one Bell service bound. -/
namespace QCCD.Distributed.NativeCodesign

open Lean

abbrev Arm := SequenceBudget.Arm NetworkRetiming.Resource

structure Candidate where
  index : Nat
  blocks : List (List Arm)
  populated : ∀ b ∈ blocks, b ≠ []

def Candidate.worst (c : Candidate) := (c.blocks.map SequenceBudget.peak).sum

/-- The selected machine attains its bound. Every bounded run on it finishes within
the attainable worst time of each competing machine's installed schedule. -/
theorem minimax {cs : List Candidate} {chosen : Candidate}
    (pick : chosen ∈ cs.argmin Candidate.worst) :
    chosen ∈ cs ∧ SequenceBudget.Runtime chosen.blocks chosen.worst ∧
      ∀ c ∈ cs, SequenceBudget.Runtime c.blocks c.worst ∧
        ∀ t, SequenceBudget.Runtime chosen.blocks t → t ≤ c.worst := by
  refine ⟨List.argmin_mem pick, SequenceBudget.attain _ chosen.populated, ?_⟩
  intro c hc
  refine ⟨SequenceBudget.attain _ c.populated, ?_⟩
  intro t ht
  have lower : chosen.worst ≤ c.worst := List.le_of_mem_argmin (f := Candidate.worst) hc pick
  exact (SequenceBudget.runtime_le ht).trans lower

private def arm (bound : Nat) (clock : EndpointClock.Clock) : Except String Arm := do
  let rows ← NetworkRetiming.clockRows clock
  let code := rows.map NetworkRetiming.Row.command
  let high := fun _ ↦ bound
  return ⟨code, high, SequenceBudget.physical code high, rfl⟩

private def candidate (source : EndpointSemantics.UnitarySource) (bound idx : Nat)
    (j : Json) : Except String Candidate := do
  let parsed ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  unless parsed.stages.expanded.qubits == source.stages.expanded.qubits &&
         parsed.gates == source.gates do
    throw "candidate implements a different source circuit or register"
  unless (← j.getObjValAs? Nat "bellBoundNs") == bound do
    throw "candidate has a different Bell service bound"
  let banks ← j.getObjValAs? (List (List EndpointClock.Clock)) "clocks"
  let timing ← banks.mapM fun clocks ↦ clocks.mapM (arm bound)
  let order ← j.getObjValAs? (List Nat) "order"
  let blocks ← order.mapM fun k ↦ timing[k]?.elim (throw "absent native bank") pure
  if h : ∀ b ∈ blocks, b ≠ [] then
    let c : Candidate := ⟨idx, blocks, h⟩
    unless c.worst == (← j.getObjValAs? Nat "worstBlockSumNs") do
      throw "recorded optimum differs from the bounded native clocks"
    return c
  throw "empty native feedback table"

def verifyFile (j : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let bound ← j.getObjValAs? Nat "bellBoundNs"
  let inputs ← j.getObjValAs? (List Json) "designs"
  let cs ← inputs.zipIdx.mapM fun (v, i) ↦ candidate source bound i v
  match h : cs.argmin Candidate.worst with
  | none => throw "empty machine design set"
  | some best =>
    have member : best ∈ cs.argmin Candidate.worst := h
    have _ := minimax member
    return Json.mkObj [("selected", toJson best.index), ("worstNs", toJson best.worst),
      ("designWorstNs", toJson (cs.map Candidate.worst)), ("bellBoundNs", toJson bound),
      ("theorem", toJson (toString ``minimax))]

end QCCD.Distributed.NativeCodesign

open Lean QCCD.Distributed.NativeCodesign in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_CODESIGN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
