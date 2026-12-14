import RelayPlacementCost

/-! Bell demand of the routed source before the first optical observation. -/
namespace QCCD.Distributed.RelayDemand

open Lean Circuit PairPlacement RelayCost

def stream (m : Machine) (gs : List Circuit.Gate) : List (Circuit.Gate × Bool) :=
  gs.map fun g ↦ (g, (edgeOf g).any (crossing m.homes))

open private job_charge from PairPlacement in
/-- Every admitted execution of the plan uses a Bell pair at exactly the predicted gates. -/
theorem accepted_stream {m gs js} (ok : accept m gs js = true) :
    stream m gs = js.map (fun j ↦ (j.gate, j.prep.isSome)) := by
  rw [← (accepted ok).2.1]
  unfold stream
  rw [List.map_map]
  apply List.map_congr_left
  intro j hj
  obtain ⟨i, hi, eq⟩ := List.getElem_of_mem hj
  have row : (j, i) ∈ js.zipIdx :=
    List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [hi, eq])
  exact congrArg (j.gate, ·) (job_charge (List.all_eq_true.mp (accepted ok).2.2.1 _ row))

/-- Optical distances also bound a structural four-sweep route before its jobs exist. -/
theorem plan_bound {m labels} (design : designOK m = true) (ok : validLabels m labels = true)
    (routes : List Route) (legal : routes.all (allows m) = true) :
    ((routes.map Prod.fst).map (gateBound m labels)).sum ≤
      charge (routes.flatMap word) m.homes := by
  induction routes with
  | nil => simp [charge]
  | cons r rs ih =>
    obtain ⟨head, tail⟩ := Bool.and_eq_true_iff.mp legal
    simpa [charge] using Nat.add_le_add (gate_bound design ok r head) (ih tail)

def verifyFile (packet : Json) : Except String Json := do
  let plan ← packet.getObjVal? "plan"
  let version ← plan.getObjValAs? String "format"
  unless ["qccd.distributed-plan.v1", "qccd.distributed-plan.v2", "qccd.distributed-plan.v3"].contains version &&
      (← plan.getObjValAs? String "status") == "planned" && (plan.getObjVal? "jobs").isOk == false do
    throw "expected a pre-herald relay plan"
  let pathsReport ← BridgePath.verifyFile plan
  let sourceText ← (← plan.getObjVal? "routing").getObjValAs? String "source"
  unless sourceText == (← packet.getObjValAs? String "source") do throw "different original relay circuit"
  let src ← EndpointSemantics.normalizedGates sourceText true
  let m ← plan.getObjValAs? Machine "machine"
  let gates ← plan.getObjValAs? (List Circuit.Gate) "sourceGates"
  let lowered ← EndpointSemantics.normalizedGates (← plan.getObjValAs? String "source") true
  let canonical := EndpointProjection.program m.homes.length 0
    (gates.flatMap fun g ↦ EndpointProjection.statements g g.wires)
  unless (← EndpointSemantics.normalizedGates canonical).signature == lowered.signature do
    throw "planned gates differ from the parsed relay lowering"
  let es := OpticalCut.interactions src.gates
  let labels ← packet.getObjValAs? Labels "levels"
  let paths ← pathsReport.getObjValAs? (List (List Nat)) "wirePaths"
  let routes := es.zip (paths.map fun p ↦ p.tail.dropLast)
  if h : designOK m = true ∧ validLabels m labels = true ∧ routes.map Prod.fst = es ∧
      routes.all (allows m) = true ∧ gates.filterMap edgeOf = routes.flatMap word then
    have _ : (es.map (gateBound m labels)).sum ≤ charge (gates.filterMap edgeOf) m.homes := by
      simpa only [h.2.2.1, ← h.2.2.2.2] using plan_bound h.1 h.2.1 routes h.2.2.2.1
    let bounds := es.map (gateBound m labels)
    let planned := charge (gates.filterMap edgeOf) m.homes
    let width := src.stages.expanded.qubits
    let (globalBound, reason) := if cheap : m.capacity.all (· ≤ 1) = true ∧
        RelayPlacementCost.separates m labels = true ∧
        es.all (fun e ↦ e.1 < width && e.2 < width && e.1 != e.2) = true ∧ es.length = planned then
      let _ := fun hs ↦ @RelayPlacementCost.unit_seat_bound {m with homes := hs} labels
        h.2.1 cheap.1 cheap.2.1
      (es.length, toString ``RelayPlacementCost.unit_seat_bound)
      else (RelayPlacementCost.search m labels es width [] planned, toString ``RelayPlacementCost.any_homes)
    return Json.mkObj [("theorem", toJson (toString ``accepted_stream)),
      ("pathTheorem", ← pathsReport.getObjVal? "pathTheorem"),
      ("channelTheorem", ← pathsReport.getObjVal? "theorem"),
      ("plannedPairs", toJson planned), ("lowerBound", toJson bounds.sum),
      ("attained", toJson (bounds.sum == planned)), ("fixedTheorem", toJson (toString ``plan_bound)),
      ("gateLowerBounds", toJson bounds), ("wirePaths", toJson paths),
      ("allHomes", Json.mkObj [("lowerBound", toJson globalBound),
        ("attained", toJson (globalBound == planned)), ("theorem", toJson reason)])]
  throw "invalid relay placement, distance labels or structural route"

end QCCD.Distributed.RelayDemand

open Lean QCCD.Distributed.RelayDemand in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RELAY_DEMAND" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
