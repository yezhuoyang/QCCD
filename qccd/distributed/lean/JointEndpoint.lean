import EndpointRouteSearch
import JointShuttles

/-! Route each native delivery waypoint and pulse rendezvous by minimum shuttle-event count. -/
namespace QCCD.Distributed.JointEndpoint

open Dynamic Lean
open EndpointRouteSearch (Stage)

structure Request where
  endpoint : EndpointRouteSearch.Request
  rules : Dynamic.RuleSet
  deriving FromJson

private def blocked (r : EndpointRouteSearch.Request) (visiting : Option Nat) : List Move :=
  let ports := r.trips.filterMap (·.sites.head?)
  let work := r.trips.map (·.ion)
  (List.range r.source.qubits).flatMap fun ion ↦
    r.device.base.geometry.paths.zipIdx.filterMap fun (p,i) ↦
      if r.noRest.contains p.dst || (visiting != some ion &&
          (work.contains ion || ports.contains p.dst)) then some ⟨ion,i⟩ else none

/-- Only the current delivery ion can leave its parking place. A gate stage may move
resident data ions to any calibration that can issue the actual token with its required pins. -/
def solve (input : Request) : Except String Json := do
  let r := input.endpoint
  let d := r.device
  let q := r.source.qubits
  let bits := r.source.bits
  unless decide (DeviceWellFormed d) && input.rules.all (ruleWellFormed d) do
    throw "invalid native device or rule"
  let stages ← EndpointRouteSearch.stages r
  let rules := routingRules input.rules
  let mut pos := r.initial
  let mut stagesDone := 0
  let mut lengths : Array Nat := #[]
  let mut groups : Array (List (List Move)) := #[]
  let mut pending : List (List Move) := []
  for stage in stages do
    let (visiting,goal) ← show Except String (Option Nat × (Placement → Bool)) from do
      match stage with
      | .visit ion site => return (some ion,fun p ↦ p[ion]? == some site)
      | .serve i pins =>
        let some tok := r.source.code[i]? | throw "missing source pulse"
        let impls := Fallback.implementations d tok
        return (none,fun p ↦ JointShuttles.meets [pins] p &&
          impls.any (fun impl ↦ decide (Dynamic.Legal d rules q bits p 0 impl)))
    let policy : JointShuttles.Policy :=
      ⟨rules,fun _ hr ↦ (List.mem_filter.mp hr).2,blocked r visiting⟩
    if ok : PlacementValid d.base.geometry (General.circuit q) pos then
      let bound := d.base.geometry.sites.length ^ q
      match JointShuttles.route policy d q bits pos goal bound ok with
      | .routed batches dest _ _ _ _ =>
        pos := dest
        lengths := lengths.push batches.length
        pending := pending ++ batches
        if let .serve .. := stage then
          groups := groups.push pending
          pending := []
      | .unreachable _ =>
        return Json.mkObj [("status","stage-unreachable"),("stage",toJson stagesDone),
          ("placement",toJson pos),("theorem",toJson (toString ``JointShuttles.route))]
      | .limited _ h => return False.elim (Nat.lt_irrefl _ h)
    else throw "invalid placement in the endpoint itinerary"
    stagesDone := stagesDone+1
  unless pending.isEmpty && groups.size == r.source.code.length do throw "unfinished itinerary"
  return Json.mkObj [("status","routed"),("initial",toJson r.initial),("transports",toJson groups),
    ("events",toJson lengths.toList.sum),("stageEvents",toJson lengths),("final",toJson pos),
    ("theorem",toJson (toString ``JointShuttles.route))]

end QCCD.Distributed.JointEndpoint

open Lean QCCD.Distributed.JointEndpoint in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_JOINT_ENDPOINT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
