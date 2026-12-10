import RoundResources
import RelayDemand
import SynthesizedMachine

namespace QCCD.Distributed.PlannedRelayRounds

open Lean

def verifyFile (packet : Json) : Except String Json := do
  let rounds ← RoundResources.verifyFile packet
  let placement ← packet.getObjVal? "relayDemand"
  let plan ← placement.getObjVal? "plan"
  let bridge ← packet.getObjVal? "routedProgram"
  unless (← packet.getObjVal? "machine") == (← plan.getObjVal? "machine") &&
      (← packet.getObjVal? "originalSource") == (← placement.getObjVal? "source") &&
      (← bridge.getObjVal? "source") == (← plan.getObjVal? "source") &&
      (← bridge.getObjVal? "routing") == (← plan.getObjVal? "routing") do
    throw "rounds belong to a different planned route or machine"
  let demand ← RelayDemand.verifyFile placement
  let routing ← plan.getObjVal? "routing"
  let submitted ← packet.getObjVal? "inputMachine"
  -- Bridge lowering and the pair objective can be selected by the compiler invocation.
  let mut proposal := submitted.setObjVal! "routing" (toJson "bridge")
  let mut searched := false
  if let .ok search := routing.getObjVal? "placement" then
    let initial ← search.getObjValAs? (Option (List Nat)) "inputHomes"
    unless initial == (← SynthesizedMachine.decode submitted).homes do
      throw "planned search starts from different initial homes"
    if (search.getObjValAs? String "objective").toOption == some "bell-pairs" then
      proposal := proposal.setObjVal! "relayPlacementObjective" (toJson "bell-pairs")
    searched := true
  let design ← SynthesizedMachine.decode proposal
  let target ← SynthesizedMachine.decode (← plan.getObjVal? "machine")
  let src ← EndpointSemantics.normalizedGates (← packet.getObjValAs? String "originalSource") true
  unless decide (SynthesizedMachine.Fits src.stages.expanded.qubits
      (if searched then {design with homes := none} else design) target) do
    throw "planned relay hardware differs from the submitted machine"
  let calls ← rounds.getObjValAs? (List Nat) "roundCalls"
  unless calls.sum == (← demand.getObjValAs? Nat "plannedPairs") do
    throw "rounds and plan disagree on remote calls"
  return rounds.setObjVal! "preHeraldRelay" demand

end QCCD.Distributed.PlannedRelayRounds

open Lean QCCD.Distributed.PlannedRelayRounds in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PLANNED_RELAY_ROUNDS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
