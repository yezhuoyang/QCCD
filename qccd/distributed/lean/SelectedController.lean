import FactoryPortfolio
import RoutedSequence

namespace QCCD.Distributed.SelectedController

open Lean NativeSequence RoutedSequence CodesignSubmission

/-- The banks of the chosen controller realize the original quantum channel. Every signed
arm fits its submitted machine, and every bounded execution finishes within the minimum
finite cost among the submitted designs. -/
theorem selected_program {source requested costs} (program : Program source)
    (arms : List SynthesizedMachine.Design) {winner : Nat × Nat}
    (installed : ∀ a ∈ arms, SynthesizedMachine.Fits source.stages.expanded.qubits requested a)
    (pick : winner ∈ (eligible costs).argmin Prod.snd) (priced : cost program.blocks = winner.2) :
    Implements program.blocks source ∧
    (∀ a ∈ arms, SynthesizedMachine.Fits source.stages.expanded.qubits requested a) ∧
    costs[winner.1]? = some (some (cost program.blocks)) ∧
    (∀ t, SequenceBudget.Runtime (program.blocks.map Bank.timing) t →
      t ≤ winner.2 ∧ ∀ i other, (some other, i) ∈ costs.zipIdx → t ≤ other) := by
  obtain ⟨hit, lower⟩ := selected_minimum pick
  refine ⟨program.correct, installed, priced ▸ List.mem_zipIdx_iff_getElem?.mp hit, ?_⟩
  intro t runtime
  have le : t ≤ cost program.blocks := by
    simpa [cost, Bank.finishNs, List.map_map, Function.comp_def] using
      SequenceBudget.runtime_le runtime
  rw [priced] at le
  exact ⟨le, fun i other mem ↦ le.trans (lower i other mem)⟩

/-- These witnesses survive decoding, so soundness can be stated about a successful file check. -/
structure Choice (source : EndpointSemantics.UnitarySource) where
  program : Program source
  requested : SynthesizedMachine.Design
  arms : List SynthesizedMachine.Design
  costs : List (Option Nat)
  winner : Nat × Nat
  installed : ∀ a ∈ arms, SynthesizedMachine.Fits source.stages.expanded.qubits requested a
  minimum : winner ∈ (eligible costs).argmin Prod.snd
  priced : cost program.blocks = winner.2
  rankingTheorem : String

open private ideal_order from NetworkCircuit in
/-- Disjoint-wire exchanges preserve the implemented channel for arbitrary native feedback. -/
theorem reordered_channel {source issued : EndpointSemantics.UnitarySource} {d p}
    {blocks : List (Bank d p)}
    (order : QCCD.Dynamic.TimeOrder.Commutes NetworkCircuit.Independent source.gates issued.gates)
    (correct : Implements blocks issued) : Implements blocks source := by
  intro sign service extra env initial clean
  exact (correct sign service extra env initial clean).trans (ideal_order env order initial.quantum).symm

private def linkRanked (source : EndpointSemantics.UnitarySource) (native : Json) :
    Except String (Program source) := do
  if !(native.getObjVal? "sourceOrder").isOk || (native.getObjVal? "routedProgram").isOk then
    return ← linkOriginal source native
  let issued ← EndpointSemantics.normalizedGates (← native.getObjValAs? String "source") true
  unless source.stages.expanded.qubits == issued.stages.expanded.qubits do
    throw "independent ordering changed the register width"
  let some ⟨order⟩ := NetworkProtocol.reorderWith NetworkCircuit.Independent source.gates issued.gates
    | throw "issued controller changes an original wire dependency"
  let linked ← linkOriginal issued native
  return ⟨_, _, linked.blocks, reordered_channel order linked.correct,
    linked.report.setObjVal! "theorem" (toJson (toString ``reordered_channel))⟩

def read (source : EndpointSemantics.UnitarySource) (packet : Json) :
    Except String (Choice source) := do
  let ranked ← if (packet.getObjVal? "template").isOk then FactoryPortfolio.verifyFile packet
    else RailSeatSubmission.verifyFile packet
  let costs ← ranked.getObjValAs? (List (Option Nat)) "costs"
  match h : (eligible costs).argmin Prod.snd with
  | none => throw "no feasible controller to certify"
  | some w =>
    unless (← ranked.getObjValAs? Nat "selectedInput") == w.1 &&
        (← ranked.getObjValAs? Nat "worstNs") == w.2 do throw "inconsistent native ranking"
    let entries ← packet.getObjValAs? (List Json) "inputs"
    let some entry := entries[w.1]? | throw "selected input is absent"
    let schedule ← entry.getObjVal? "schedule"
    let native ← packet.getObjVal? "program"
    let original := if (native.getObjVal? "routedProgram").isOk then native
      else (native.getObjVal? "sourceOrder").toOption.getD native
    let bound ← packet.getObjValAs? Nat "bellBoundNs"
    unless (← native.getObjValAs? Nat "bellBoundNs") == bound &&
        (← original.getObjVal? "source") == (← schedule.getObjVal? "source") &&
        (← native.getObjVal? "order") == (← schedule.getObjVal? "order") do
      throw "exported controller differs from the ranked source, bound or block order"
    let rows ← native.getObjValAs? (List (List Json)) "banks"
    let clocks ← rows.mapM fun bank ↦ bank.mapM (·.getObjVal? "clock")
    unless toJson clocks == (← schedule.getObjVal? "clocks") do
      throw "exported controller clocks differ from the selected design"
    let machine ← schedule.getObjVal? "machine"
    let machines ← rows.flatten.mapM fun arm ↦ do (← arm.getObjVal? "circuit").getObjVal? "machine"
    unless !machines.isEmpty && machines.all (· == machine) do
      throw "exported controller uses a different installed machine"
    let requested ← SynthesizedMachine.decode (← PlacedSubmission.proposal
      (← entry.getObjVal? "machine") (← packet.getObjValAs? Bool "minimizeRelayPairs"))
    let arms ← machines.mapM SynthesizedMachine.decode
    if installed : ∀ a ∈ arms, SynthesizedMachine.Fits source.stages.expanded.qubits requested a then
      let program ← linkRanked source native
      if price : cost program.blocks = w.2 then
        return ⟨program, requested, arms, costs, w, installed, h, price,
          ← ranked.getObjValAs? String "theorem"⟩
      throw "ranked price differs from the checked pulse controller"
    throw "exported hardware differs from the selected proposal"

def Choice.report {source} (c : Choice source) : Json :=
  Json.mkObj [("theorem", toJson (toString ``selected_program)),
    ("channelTheorem", (c.program.report.getObjVal? "theorem").toOption.getD .null),
    ("rankingTheorem", toJson c.rankingTheorem), ("selectedInput", toJson c.winner.1),
    ("worstNs", toJson (cost c.program.blocks)), ("signedBranches", toJson (8^count c.program.blocks)),
    ("installedArms", toJson c.arms.length)]

def parseSource (packet : Json) : Except String EndpointSemantics.UnitarySource := do
  EndpointSemantics.normalizedGates (← packet.getObjValAs? String "source") true

def verifyFile (packet : Json) : Except String Json := do
  let source ← parseSource packet
  return (← read source packet).report

/-- Every successful invocation on a JSON packet yields an actual installed controller for
its parsed input. Its quantum channel is correct for all reference states with clean work
ions, and its bounded runtimes do not exceed the price of any finite candidate. -/
theorem accepted {packet receipt} (ok : verifyFile packet = .ok receipt) :
    ∃ (s : EndpointSemantics.UnitarySource) (c : Choice s),
      parseSource packet = .ok s ∧ read s packet = .ok c ∧ receipt = c.report ∧
      Implements c.program.blocks s ∧
      (∀ a ∈ c.arms, SynthesizedMachine.Fits s.stages.expanded.qubits c.requested a) ∧
      c.costs[c.winner.1]? = some (some (cost c.program.blocks)) ∧
      ∀ t, SequenceBudget.Runtime (c.program.blocks.map Bank.timing) t →
        t ≤ c.winner.2 ∧ ∀ i other, (some other, i) ∈ c.costs.zipIdx → t ≤ other := by
  cases hs : parseSource packet with
  | error e => simp [verifyFile, hs, Bind.bind, Except.bind] at ok
  | ok s =>
    cases hc : read s packet with
    | error e => simp [verifyFile, hs, hc, Bind.bind, Except.bind] at ok
    | ok c =>
      have eq : c.report = receipt := by
        simpa [verifyFile, hs, hc, Bind.bind, Except.bind, Pure.pure, Except.pure] using ok
      exact ⟨s, c, rfl, hc, eq.symm, selected_program c.program c.arms c.installed c.minimum c.priced⟩

end QCCD.Distributed.SelectedController

open Lean QCCD.Distributed.SelectedController in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SELECTED_CONTROLLER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
