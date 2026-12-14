import FactoryPortCheck

/-! Bind the constrained port allocation to every arm of an installed controller. -/
namespace QCCD.Distributed.InstalledPorts

open Lean

abbrev Lease := Nat × Nat

def permitted (rows : List (List Nat)) (use : Lease) : Bool :=
  (rows[use.1]?.getD []).contains use.2

/-- Repeated blocks and feedback-dependent selections can only issue certified leases. -/
theorem issued_ports {requested reachable : List (List Nat)} {library : List (List Lease)}
    (checked : ∀ arm ∈ library, ∀ use ∈ arm, permitted requested use && permitted reachable use)
    (path : List (List Lease)) (installed : ∀ arm ∈ path, arm ∈ library)
    (use : Lease) (issued : use ∈ path.flatten) :
    use.2 ∈ requested[use.1]?.getD [] ∧ use.2 ∈ reachable[use.1]?.getD [] := by
  obtain ⟨arm, present, member⟩ := List.mem_flatten.mp issued
  simpa [permitted] using Bool.and_eq_true_iff.mp (checked arm (installed arm present) use member)

private def checkArm (machine : Json) (m : Circuit.Machine) (reserved : List (List Nat))
    (allocations : List Json) (eps : List FactoryPortCapacity.Endpoint) (arm : Json) :
    Except String (List Lease) := do
  let run ← arm.getObjVal? "circuit"
  unless (← run.getObjVal? "machine") == machine do throw "native arm uses a different machine"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let mut leases := #[]
  for j in jobs do
    if let some p := j.prep then
      let [c,t] := j.gate.wires | throw "Bell request needs two data addresses"
      let some a := m.homes[c]? | throw "missing control module"
      let some b := m.homes[t]? | throw "missing target module"
      unless a != b do throw "Bell request has co-located operands"
      leases := (leases.push (a,p.slots.1)).push (b,p.slots.2)
  let mut owners := #[]
  for endpoint in (← arm.getObjValAs? (List Json) "endpoints") do
    let hw ← endpoint.getObjVal? "hardware"
    let owner ← hw.getObjValAs? Nat "module"
    owners := owners.push owner
    let some alloc := allocations[owner]? | throw "missing module allocation"
    let some ep := eps[owner]? | throw "missing endpoint"
    let geom ← (← (← hw.getObjVal? "device").getObjVal? "base").getObjVal? "geometry"
    let slots := reserved[owner]?.getD []
    unless ep.ports.isEmpty do
      unless geom == (← alloc.getObjVal? "nativeGeometry") do
        throw "port journeys belong to a different native device"
    let sites ← (← geom.getObjValAs? (List Json) "sites").mapM (·.getObjValAs? String "name")
    let ports ← slots.mapM fun i ↦ ep.ports[i]?.elim (.error "unknown parked port") pure
    unless sites.Nodup && ports.all sites.contains do throw "parked site absent from native geometry"
    let entry ← (← endpoint.getObjVal? "execution").getObjValAs? (List Nat) "initial"
    let n := m.homes.count owner
    let work := ports.map sites.idxOf
    unless entry.length == n + work.length && entry.Nodup && entry.drop n == work &&
        (entry.take n).all (fun i ↦ sites[i]?.any (fun site ↦ (ep.residentSites.getD sites).contains site)) do
      throw "native work register differs from the requested parked sites"
  unless owners.toList.mergeSort == m.homes.eraseDups.mergeSort do
    throw "native arm omits or repeats a resident module"
  return leases.toList

def verifyFile (input : Json) : Except String Json := do
  let machine ← input.getObjVal? "machine"
  let m ← fromJson? (α := Circuit.Machine) machine
  unless Circuit.designOK m do throw "invalid distributed machine"
  let reserved ← machine.getObjValAs? (List (List Nat)) "reservedWorkPorts"
  unless reserved == (← input.getObjValAs? (List (List Nat)) "requested") do
    throw "installed work register differs from the requested allocation"
  let layoutMachine ← if (machine.getObjVal? "endpoints").isOk then pure machine else
    pure (machine.setObjVal! "endpoints" (← input.getObjVal? "resolvedEndpoints"))
  let (some rows, reports) ← FactoryPortCapacity.checkLayouts (input.setObjVal! "machine" layoutMachine) m
    | throw "missing endpoint floorplans"
  let eps ← layoutMachine.getObjValAs? (List FactoryPortCapacity.Endpoint) "endpoints"
  let allocations ← input.getObjValAs? (List Json) "portAllocations"
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  unless !banks.isEmpty && banks.all (fun b ↦ !b.isEmpty) do throw "missing installed feedback arm"
  let arms ← banks.flatten.mapM (checkArm machine m reserved allocations eps)
  let reachable := rows.toList.map FactoryPortCapacity.Allocation.slots
  if checked : ∀ arm ∈ arms, ∀ use ∈ arm, permitted reserved use && permitted reachable use then
    have _ := issued_ports checked
    return Json.mkObj [("theorem",toJson (toString ``issued_ports)),("portAllocations",toJson reports),
      ("arms",toJson arms.length),("issuedEndpoints",toJson (arms.map List.length).sum)]
  throw "Bell request uses an unreserved or unreachable output port"

end QCCD.Distributed.InstalledPorts

open Lean QCCD.Distributed.InstalledPorts in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_INSTALLED_PORTS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
