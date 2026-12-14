import CircuitClockBinding
import FactoryPortCheck
import EndpointSemantics

namespace QCCD.Distributed.CircuitClock
open Lean Circuit

structure Choice where
  id : Nat
  slots : Option (Nat × Nat)
  deriving FromJson

structure Candidate where
  policy : String
  prefetch : Bool
  choices : List Choice
  deriving FromJson

private def binding (m : Machine) (banks : Option (Array FactoryPortCapacity.Allocation))
    (gs : Array Circuit.Gate) (choice : Choice) : Except String (Placed m) := do
  let some g := gs[choice.id]? | throw "unknown source gate in issue order"
  let p ← bindGate m g choice.slots
  if let some rows := banks then
    if let .remoteCX a b sa sb _ := p.service then
      unless (rows[a]?.any (·.slots.contains sa)) && (rows[b]?.any (·.slots.contains sb)) do
        throw "gate requests a port outside the seated allocation"
  return p

private def horizon (rs : List Row) := rs.foldl (fun t r ↦ max t (r.gateNs+r.call.gateNs)) 0

private def stamp (d : Nat → Nat) (r : Row) : Json := Json.arr #[
  toJson r.call.id, (if r.call.remote then toJson r.beginNs else Json.null),
  (if r.call.remote then toJson (r.beginNs + d r.call.id) else Json.null),
  toJson r.gateNs,toJson (r.gateNs + r.call.gateNs)]

private def referenceJob (g : Circuit.Gate) : Job := ⟨g,0,0,none,false,false,false⟩

private def evaluate (m : Machine) (banks : Option (Array FactoryPortCapacity.Allocation))
    (gs : List Circuit.Gate) (p : Candidate)
    (mean : Nat) (observed : Option (Array Job)) : Except String (Nat × Json × List Json) := do
  let placed ← p.choices.mapM (binding m banks gs.toArray)
  let calls := (placed.zip p.choices).map fun (g,c) ↦ g.call c.id
  if p.policy == "on-demand" || p.policy == "source-prefetch" then
    unless p.choices.map Choice.id == List.range gs.length && placed.map Placed.source == gs do
      throw "source-order baseline changed the input sequence"
  let original := Dynamic.TimeOrder.byStart Call.id calls
  unless original.map Call.id == List.range gs.length do throw "issue order omits or repeats source gates"
  let home := fun q ↦ m.homes[q]?.getD 0
  let ref := fun i ↦ referenceJob (gs[i]?.getD ⟨"",[]⟩)
  if bound : ∀ c ∈ calls, ∀ q ∈ (ref c.id).gate.wires, Circuit.Resource.compute (home q) ∈ c.compute then
    if ord : calls.Pairwise (fun (a b : Call) ↦ touches (ref a.id) (ref b.id) = true → a.id < b.id) then
      if same : original.map (fun c ↦ (ref c.id).gate) = gs then
        have _correct := issue_all_branches (jobs := ref) (home := home) bound ord same
        let forecast := issue (fun _ ↦ mean) p.prefetch ⟨[],0,0⟩ calls
        let predicted := horizon forecast
        let mut report := Json.mkObj [("policy",toJson p.policy),("predictedNs",toJson predicted)]
        if let some js := observed then
          let d := fun i ↦ ((js[i]?.bind Job.prep).map (fun x ↦ (x.attempts.map Attempt.durationNs).sum)).getD 0
          let actual := issue d p.prefetch ⟨[],0,0⟩ calls
          report := report.setObjVal! "realizedNs" (toJson (horizon actual))
          return (predicted, report, actual.map (stamp d))
        return (predicted, report, forecast.map (stamp (fun _ ↦ mean)))
      else throw "dispatch order changed source gates"
    else throw "dispatch reverses gates on a shared wire"
  else throw "a data wire lacks its compute reservation"

def verifyFile (j : Json) : Except String Json := do
  let m ← j.getObjValAs? Machine "machine"
  let gs ← j.getObjValAs? (List Circuit.Gate) "sourceGates"
  unless designOK m do throw "invalid distributed machine"
  let (banks, allocations) ← FactoryPortCapacity.checkLayouts j m
  let canonical := EndpointProjection.program m.homes.length 0
    (gs.flatMap fun g ↦ EndpointProjection.statements g g.wires)
  let named ← EndpointSemantics.normalizedGates canonical
  let supplied ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  unless named.signature = supplied.signature do throw "source QASM differs from dispatch gates"
  let mean ← j.getObjValAs? Nat "pairNs"
  let candidates ← j.getObjValAs? (List Candidate) "candidates"
  let profiles := [("on-demand",false),("source-prefetch",true),("critical-prefetch",true),("searched-prefetch",true)]
  unless candidates.map (fun p ↦ (p.policy,p.prefetch)) == profiles && mean > 0 do throw "invalid policy comparison"
  let jobs ← j.getObjValAs? (Option (Array Job)) "jobs"
  if let some js := jobs then
    unless accept m gs js.toList do throw "completed circuit has an invalid resource or gate schedule"
  let values ← candidates.mapM fun p ↦ evaluate m banks gs p mean jobs
  let some winner := values.argmin Prod.fst | throw "no feasible candidate"
  let name ← winner.2.1.getObjValAs? String "policy"
  let estimates := values.map Prod.fst
  unless estimates.all (winner.1 ≤ ·) do throw "selected policy exceeds another candidate"
  if let some js := jobs then
    let some selected := candidates.find? (·.policy == name) | throw "unknown selected policy"
    let declared := selected.choices.map fun c ↦ Id.run do
      let some row := js[c.id]? | return Json.null
      if row.prep.map Prep.slots != c.slots then return Json.null
      return Json.arr #[toJson c.id,toJson (row.prep.map Prep.beginNs),toJson (row.prep.map Prep.readyNs),
        toJson row.startNs,toJson row.endNs]
    unless declared == winner.2.2 do throw "completed jobs differ from the synthesized clock"
  return Json.mkObj [("policy",toJson name),("predictedNs",toJson winner.1),("portAllocations",toJson allocations),
    ("comparison",toJson (values.map (·.2.1))),("rows",toJson winner.2.2),
    ("constructionTheorem",toJson (toString ``canonical_correct)),
    ("sourceTheorem",toJson (toString ``issue_all_branches)),("leaseTheorem",toJson (toString ``issue_exclusive)),
    ("deliveryTheorem",toJson (toString ``ready_before_gate)),("earliestTheorem",toJson (toString ``issue_earliest))]

end QCCD.Distributed.CircuitClock

open Lean QCCD.Distributed.CircuitClock in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CIRCUIT_CLOCK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress


