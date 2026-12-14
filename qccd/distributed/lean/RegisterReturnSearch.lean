import EndpointRouteSearch

/-! Shortest return routes for a fixed native register before a pending endpoint token. -/
namespace QCCD.Distributed.RegisterReturnSearch

open Lean Dynamic EndpointRouteSearch

/-- Repeated compiled blocks that restore the register can be concatenated in any order. -/
theorem closed_runs (dev : Device) (start : Placement) (blocks : List (List HardwareInstruction))
    (closed : ∀ code ∈ blocks, finalPlacement dev start code = start) :
    finalPlacement dev start blocks.flatten = start := by
  induction blocks with
  | nil => rfl
  | cons code rest ih =>
    rw [List.flatten_cons, finalPlacement_append, closed code List.mem_cons_self]
    exact ih (fun other h ↦ closed other (List.mem_cons_of_mem _ h))

structure Query where
  device : Device
  source : PulseProgram
  start : Placement
  goal : Placement
  noRest : List Nat
  parked : List Nat
  deriving FromJson

private def searchStages (r : Request) (ss : List Stage) (goal : Placement) : Except String Json := do
  if hf : Fits r r.initial then
    if hs : pending r ss = r.source.code then
      match route r ss hf hs with
      | .unreachable _ => return Json.mkObj [("status","unreachable"),
          ("theorem",toJson (toString ``EndpointRouteSearch.route))]
      | .routed rev native _ _ =>
        let (groups,tail) := partition rev.reverse
        unless tail.isEmpty && groups.length == r.source.code.length &&
            finalPlacement r.device r.initial native.code == goal do
          throw "return shuttles differ from the requested final register"
        return Json.mkObj [("status","routed"),("transports",toJson (groups.map fun ms ↦ ms.map fun m ↦ [m])),
          ("theorem",toJson (toString ``EndpointRouteSearch.route))]
  throw "invalid return source or initial placement"

/-- Search the full delivery itinerary with the final token pinned to the entry register. -/
def itinerary (r : Request) : Except String Json := do
  let original ← stages r
  let pins := (List.range r.source.qubits).zip r.initial
  match original.reverse with
  | [] => searchStages r [] r.initial
  | .serve i required :: rest =>
    searchStages r (rest.reverse ++ [.serve i (required ++ pins)]) r.initial
  | _ => throw "return itinerary needs a final endpoint token"

/-- Require every ion to be home when the endpoint issues the next real pulse or readout. -/
def solve (q : Query) : Except String Json := do
  let n := q.source.qubits
  let sites := q.device.base.geometry.sites
  let valid := fun (pos : Placement) ↦ pos.length == n &&
    pos.all (fun s ↦ s < sites.length && !q.noRest.contains s) &&
    sites.zipIdx.all (fun (s,i) ↦ pos.count i ≤ s.capacity)
  unless valid q.start && valid q.goal && q.source.code.length == 1 && q.parked.Nodup &&
      q.parked.all (fun i ↦ i < n && q.start[i]? == q.goal[i]?) do
    throw "invalid register return or parked work ion"
  let trips := q.parked.map fun ion ↦ (⟨ion,[q.start[ion]!]⟩ : Trip)
  let r : Request := ⟨q.device,q.source,q.start,q.noRest,trips,[]⟩
  let ss := [Stage.serve 0 ((List.range n).zip q.goal)]
  let result ← searchStages r ss q.goal
  if (← result.getObjValAs? String "status") == "unreachable" then return result
  let [packets] ← result.getObjValAs? (List (List (List Move))) "transports"
    | throw "the return route needs one terminal token"
  return Json.mkObj [("status","routed"),("moves",toJson packets.flatten),
    ("theorem",toJson (toString ``EndpointRouteSearch.route))]

def checkClosed (banks : List (List Json)) : Except String Json := do
  unless !banks.isEmpty && banks.all (!·.isEmpty) do throw "missing return controllers"
  let mut count := 0
  for bank in banks do
    for arm in bank do
      let endpoints ← arm.getObjValAs? (List Json) "endpoints"
      for ep in endpoints do
        let dev ← (← ep.getObjVal? "hardware").getObjValAs? Device "device"
        let run ← ep.getObjValAs? HardwareExecution "execution"
        unless finalPlacement dev run.initial run.instructions == run.initial do
          throw "a return controller leaves ions away from their entry traps"
      count := count + 1
  return Json.mkObj [("theorem",toJson (toString ``closed_runs)),("blocks",toJson banks.length),
    ("signedPrograms",toJson count)]

def verify (j : Json) : Except String Json := do
  if (j.getObjVal? "banks").isOk then checkClosed (← j.getObjValAs? (List (List Json)) "banks")
  else if (j.getObjVal? "itinerary").isOk then itinerary (← j.getObjValAs? Request "itinerary")
  else solve (← fromJson? j)

end QCCD.Distributed.RegisterReturnSearch

open Lean QCCD.Distributed.RegisterReturnSearch in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_REGISTER_RETURN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind verify)).compress
