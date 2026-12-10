import NativeCoverSearch
import NetworkRetiming
import SequenceBudget

/-! Run the complete cover search on placements and prices obtained from native execution. -/
namespace QCCD.Distributed.NativeCoverInput

open Lean QCCD.Dynamic QCCD.Dynamic.Independence

private def sourceOf (arm : Json) : Except String String := do
  let run ← arm.getObjVal? "circuit"
  if let .ok route := run.getObjVal? "routing" then return ← route.getObjValAs? String "source"
  run.getObjValAs? String "source"

private def installation (arm : Json) : Except String (Json × List Json) := do
  let machine ← (← arm.getObjVal? "circuit").getObjVal? "machine"
  let endpoints ← arm.getObjValAs? (List Json) "endpoints"
  return (machine, ← endpoints.mapM (·.getObjVal? "hardware"))

private def checkFamily (ref : Json × List Json) (arms : List Json) : Except String Unit := do
  let some first := arms.head? | throw "empty native feedback table"
  let jobsOf := fun (arm : Json) ↦ do (← arm.getObjVal? "circuit").getObjValAs? (List Circuit.Job) "jobs"
  let shape := fun (j : Circuit.Job) ↦ (j.gate, j.prep.map (·.slots))
  let jobs ← jobsOf first
  let count := 8 ^ (jobs.filter (·.prep.isSome)).length
  unless arms.length == count do throw "incomplete signed feedback table"
  let keys ← arms.mapM fun arm ↦ do
    unless (← installation arm) == ref do throw "installed hardware or register changes between native arms"
    let issued ← jobsOf arm
    unless issued.map shape == jobs.map shape do throw "signed arm changes the gate or port requests"
    return issued.foldl (init := 0) fun k j ↦ if j.prep.isSome then
      8*k + 4*j.negative.toNat + 2*j.m1.toNat + j.m2.toNat else k
  unless keys.mergeSort == List.range count do throw "missing or duplicate signed feedback outcome"

private def armData (arm : Json) (cap : Option Nat) :
    Except String (PlacementCover.Position × PlacementCover.Position × Nat) := do
  let endpoints ← arm.getObjValAs? (List Json) "endpoints"
  let positions ← endpoints.mapM fun ep ↦ do
    let hw ← ep.getObjValAs? EndpointSemantics.Hardware "hardware"
    let code ← ep.getObjValAs? HardwareExecution "execution"
    return (code.initial, finalPlacement hw.device code.initial code.instructions)
  let rows ← NetworkRetiming.clockRows (← arm.getObjValAs? EndpointClock.Clock "clock")
  let durations := rows.filterMap fun r ↦ r.command.factory.map fun j ↦ (j,r.node.ns)
  let price := SequenceBudget.physical (rows.map NetworkRetiming.Row.command)
    fun j ↦ cap.getD ((durations.lookup j).getD 0)
  return (positions.map Prod.fst, positions.map Prod.snd, price)

private def readBank (width key : Nat) (arms : List Json) (cap : Option Nat) :
    Except String PlacementCover.Entry := do
  let first :: rest := arms | throw "empty native feedback table"
  let source ← sourceOf first
  let parsed ← EndpointSemantics.normalizedGates source true
  unless parsed.stages.expanded.qubits == width do throw "native block and source have different data widths"
  let (entry, exitSite, initialPrice) ← armData first cap
  let mut exits := [exitSite]
  let mut price := initialPrice
  for arm in rest do
    unless (← sourceOf arm) == source do throw "signed arms implement different source blocks"
    let (start, finish, ticks) ← armData arm cap
    unless start == entry do throw "signed arms of a native block disagree on the initial ion placement"
    unless exits.contains finish do exits := finish :: exits
    price := max price ticks
  return ⟨key, parsed.gates, price, entry, exits⟩

def verifyFile (j : Json) : Except String Json := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let banks ← j.getObjValAs? (List (List Json)) "banks"
  let cap ← if (j.getObjVal? "bellBoundNs").isOk then some <$> j.getObjValAs? Nat "bellBoundNs"
    else pure none
  if let some first := banks.head?.bind List.head? then
    let physical ← installation first
    for bank in banks do checkFamily physical bank
  let lib ← banks.zipIdx.mapM fun (rows,k) ↦ readBank src.stages.expanded.qubits k rows cap
  let spliced := lib.head?.any fun first ↦ lib.any fun b ↦
    b.entry != first.entry || b.exits.any (· != b.entry)
  return (NativeCoverSearch.plan src.gates lib).setObjVal! "physicalSplices" (toJson spliced)

end QCCD.Distributed.NativeCoverInput

open Lean QCCD.Distributed.NativeCoverInput in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_COVER_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
