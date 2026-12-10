import SelectedController

namespace QCCD.Distributed.ControllerPortfolio

open Lean NativeSequence RoutedSequence SelectedController CodesignSubmission

/-- Check the complete pulse bank on this particular input machine against the original
source. The separate whole-submission checker validates the certificates on cut rows. -/
def candidate (s : EndpointSemantics.UnitarySource) (packet input : Json) :
    Except String (Option (Choice s)) := do
  match (input.getObjVal? "schedule").toOption, (input.getObjVal? "program").toOption with
  | some _, some program =>
    let single := Json.mkObj [("inputs", toJson [input]), ("program", program),
      ("source", ← packet.getObjVal? "source"), ("bellBoundNs", ← packet.getObjVal? "bellBoundNs"),
      ("minimizeRelayPairs", ← packet.getObjVal? "minimizeRelayPairs")]
    return some (← SelectedController.read s single)
  | none, none =>
    let _ ← input.getObjVal? "cut"
    return none
  | _, _ => throw "each ranked schedule needs its complete native pulse controller"

structure Row (s : EndpointSemantics.UnitarySource) (packet : Json) where
  input : Json
  compiled : Option (Choice s)
  checked : candidate s packet input = .ok compiled

def Row.price {s packet} (r : Row s packet) : Option Nat :=
  r.compiled.map fun c ↦ cost c.program.blocks

def checkRows (s : EndpointSemantics.UnitarySource) (packet : Json) (inputs : List Json) :
    Except String {rs : List (Row s packet) // rs.map Row.input = inputs} := do
  match inputs with
  | [] => return ⟨[], rfl⟩
  | input :: tail =>
    match h : candidate s packet input with
    | .error e => throw e
    | .ok c =>
      let rest ← checkRows s packet tail
      return ⟨⟨input, c, h⟩ :: rest.val, congrArg (input :: ·) rest.property⟩

def rank (packet : Json) : Except String Json :=
  if (packet.getObjVal? "template").isOk then FactoryPortfolio.verifyFile packet
  else RailSeatSubmission.verifyFile packet

def templateSlots (packet : Json) : Except String (List Nat) := do
  (← packet.getObjVal? "template").getObjValAs? (List Nat) "slots"

def wiring (input : Json) : Option (List (List Nat)) := do
  let m ← (input.getObjVal? "machine").toOption
  (m.getObjValAs? (List (List Nat)) "factoryLanes").toOption

def CoversWirings {s packet} (rs : List (Row s packet)) : Prop :=
  ∀ slots budget, templateSlots packet = .ok slots → packet.getObjValAs? Nat "budget" = .ok budget →
    ∀ lanes, FactoryBudget.Fits slots budget lanes → ∃ r ∈ rs, wiring r.input = some lanes

def checkCoverage {s packet} (rs : List (Row s packet)) :
    Except String (PLift (CoversWirings rs)) := do
  match hs : templateSlots packet with
  | .error _ => return ⟨fun _ _ eq ↦ by rw [hs] at eq; contradiction⟩
  | .ok slots =>
    match hb : packet.getObjValAs? Nat "budget" with
    | .error e => throw e
    | .ok budget =>
      if aligned : rs.map (fun r ↦ wiring r.input) =
          (FactoryBudget.wirings slots budget).map some then
        return ⟨by
          intro ns n heq beq lanes fit
          obtain rfl : slots = ns := Except.ok.inj (hs.symm.trans heq)
          obtain rfl : budget = n := Except.ok.inj (hb.symm.trans beq)
          have member := List.mem_map_of_mem (f := some) (FactoryBudget.complete fit)
          rw [← aligned] at member
          exact List.mem_map.mp member⟩
      throw "ranked programs do not cover the complete factory wiring family"

structure Portfolio (s : EndpointSemantics.UnitarySource) (packet : Json) where
  rows : List (Row s packet)
  covers : packet.getObjValAs? (List Json) "inputs" = .ok (rows.map Row.input)
  ranking : Json
  verifiedRanking : rank packet = .ok ranking
  agrees : ranking.getObjValAs? (List (Option Nat)) "costs" = .ok (rows.map Row.price)
  coverage : CoversWirings rows

def read (s : EndpointSemantics.UnitarySource) (packet : Json) :
    Except String (Portfolio s packet) := do
  match result : rank packet with
  | .error e => throw e
  | .ok ranked =>
    match hi : packet.getObjValAs? (List Json) "inputs",
          hc : ranked.getObjValAs? (List (Option Nat)) "costs" with
    | .ok inputs, .ok costs =>
      let rows ← checkRows s packet inputs
      if agrees : costs = rows.val.map Row.price then
        let coverage ← checkCoverage rows.val
        return ⟨rows.val, hi.trans (congrArg Except.ok rows.property.symm),
          ranked, result, agrees ▸ hc, coverage.down⟩
      throw "ranked costs differ from the independently checked native programs"
    | .error e, _ | _, .error e => throw e

def Portfolio.winner {s packet} (p : Portfolio s packet) : Option (Nat × Nat) :=
  (eligible (p.rows.map Row.price)).argmin Prod.snd

/-- A portfolio with no winner contains no finite controller at any input index. -/
theorem no_controller {s packet} (p : Portfolio s packet) (h : p.winner = none)
    {i : Nat} {r : Row s packet} (atIndex : p.rows[i]? = some r) : r.compiled = none := by
  cases hc : r.compiled with
  | none => rfl
  | some c =>
    exact False.elim (all_cut h i (cost c.program.blocks)
      (List.mem_zipIdx_iff_getElem?.mpr (by simp [List.getElem?_map, atIndex, Row.price, hc])))

/-- The winner is an actual implementation at its submitted index. Its bounded executions
finish within every other compiled controller's certified worst-case block sum. -/
theorem optimal {s packet} (p : Portfolio s packet) {w} (h : w ∈ p.winner) :
    ∃ (r : Row s packet) (c : Choice s),
      p.rows[w.1]? = some r ∧ r.compiled = some c ∧ cost c.program.blocks = w.2 ∧
      Implements c.program.blocks s ∧
      ∀ t, SequenceBudget.Runtime (c.program.blocks.map Bank.timing) t →
        t ≤ w.2 ∧ ∀ (i : Nat) (other : Row s packet) (d : Choice s),
          p.rows[i]? = some other → other.compiled = some d → t ≤ cost d.program.blocks := by
  obtain ⟨found, lower⟩ := selected_minimum h
  have atIndex := List.mem_zipIdx_iff_getElem?.mp found
  rw [List.getElem?_map] at atIndex
  cases hr : p.rows[w.1]? with
  | none => simp [hr] at atIndex
  | some r =>
    cases hc : r.compiled with
    | none => simp [hr, Row.price, hc] at atIndex
    | some c =>
      have price : cost c.program.blocks = w.2 := by simpa [hr, Row.price, hc] using atIndex
      refine ⟨r, c, rfl, hc, price, c.program.correct, ?_⟩
      intro t runtime
      have bound : t ≤ cost c.program.blocks := by
        simpa [cost, Bank.finishNs, List.map_map, Function.comp_def] using
          SequenceBudget.runtime_le runtime
      rw [price] at bound
      refine ⟨bound, fun i other d hi hd ↦ bound.trans (lower i _ ?_)⟩
      apply List.mem_zipIdx_iff_getElem?.mpr
      simp [List.getElem?_map, hi, Row.price, hd]

def Portfolio.report {s packet} (p : Portfolio s packet) : Json :=
  Json.mkObj [("theorem", toJson (if p.winner.isSome then toString ``optimal
    else toString ``no_controller)),
    ("selectedInput", toJson (p.winner.map Prod.fst)), ("worstNs", toJson (p.winner.map Prod.snd)),
    ("costs", toJson (p.rows.map Row.price)), ("controllers", toJson (p.rows.map fun row ↦
      row.compiled.map fun c ↦ Json.mkObj [("installedArms", toJson c.arms.length),
        ("signedBranches", toJson (8^count c.program.blocks))]))]

def verifyFile (packet : Json) : Except String Json := do
  let s ← parseSource packet
  return (← read s packet).report

/-- File-level soundness includes every finite candidate, with its own hardware and the
same parsed source circuit. Index alignment includes every certified cut. -/
theorem accepted {packet receipt} (ok : verifyFile packet = .ok receipt) :
    ∃ (s : EndpointSemantics.UnitarySource) (p : Portfolio s packet),
      parseSource packet = .ok s ∧ read s packet = .ok p ∧
      receipt = p.report ∧
      packet.getObjValAs? (List Json) "inputs" = .ok (p.rows.map Row.input) ∧
      CoversWirings p.rows ∧
      ∀ (r : Row s packet) (c : Choice s), r ∈ p.rows → r.compiled = some c →
        candidate s packet r.input = .ok (some c) ∧ Implements c.program.blocks s ∧
        ∀ a ∈ c.arms, SynthesizedMachine.Fits s.stages.expanded.qubits c.requested a := by
  cases hs : parseSource packet with
  | error e => simp [verifyFile, hs, Bind.bind, Except.bind] at ok
  | ok s =>
    cases hp : read s packet with
    | error e => simp [verifyFile, hs, hp, Bind.bind, Except.bind] at ok
    | ok p =>
      have eq : p.report = receipt := by
        simpa [verifyFile, hs, hp, Bind.bind, Except.bind, Pure.pure, Except.pure] using ok
      exact ⟨s, p, rfl, hp, eq.symm, p.covers, p.coverage, fun r c _ hc ↦
        ⟨hc ▸ r.checked, c.program.correct, c.installed⟩⟩

end QCCD.Distributed.ControllerPortfolio

open Lean QCCD.Distributed.ControllerPortfolio in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CONTROLLER_PORTFOLIO" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
