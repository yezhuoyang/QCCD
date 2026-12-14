import RoutedHandoff

/-! Check the physical round trips on the very devices and clocks used in the native
source theorem. Factory admission needs only the Bell insertion packet. Arbitrary
endpoint pulse angles are interpreted by NetworkCircuit. -/
namespace QCCD.Distributed.LayoutNetwork

open Lean

structure Roles where
  ports : List String
  storage : Option String := none
  gate : String
  deriving FromJson

private def routes (w : Json) : Except String Json := do
  let run ← w.getObjVal? "circuit"
  let machine ← run.getObjVal? "machine"
  let homes ← machine.getObjValAs? (List Nat) "homes"
  let capacities ← machine.getObjValAs? (List Nat) "slots"
  let roles ← machine.getObjValAs? (List Roles) "endpoints"
  unless roles.length == capacities.length do throw "endpoint layouts do not cover machine"
  let jobData ← run.getObjValAs? (List Json) "jobs"
  let mut used := []
  for j in jobData do
    let prep ← j.getObjVal? "prep"
    if prep == Json.null then continue
    let g ← j.getObjValAs? PulseOrder.Gate "gate"
    let pair ← prep.getObjValAs? (List Nat) "slots"
    unless g.wires.length == 2 && pair.length == 2 do throw "invalid remote gate slot assignment"
    for (wire,slot) in g.wires.zip pair do
      let some owner := homes[wire]? | throw "invalid data home"
      used := (owner,slot) :: used
  if (← machine.getObj?).contains "reservedWorkPorts" then
    let reserved ← machine.getObjValAs? (List (List Nat)) "reservedWorkPorts"
    unless reserved.length == capacities.length do throw "incomplete work-port allocation"
    for (row, owner) in reserved.zipIdx do
      if homes.contains owner then used := row.map (owner,·) ++ used
  let slots := used.eraseDups.mergeSort
  let layout : RawExecution.Layout := ⟨homes,slots⟩
  let clock ← w.getObjVal? "clock"
  let nodes ← clock.getObjValAs? (List RoutedHandoff.ClockEvent) "nodes"
  let mut packets := #[]
  for e in nodes do
    let mut ops := []
    if e.kind == "factory" then
      let some id := e.job | throw "factory lacks a job"
      let some j := jobData[id]? | throw "factory job out of range"
      let pair ← RawExecution.pair layout j
      for (owner,ion) in [pair.1,pair.2] do
        let some (actual,slot) := slots[ion-homes.length]? | throw "unbound factory ion"
        let some spec := roles[owner]? | throw "missing endpoint layout"
        let some port := spec.ports[slot]? | throw "missing factory output port"
        unless owner == actual && e.locks.contains s!"site/{owner}/{port}" do
          throw "optical attempt does not reserve its declared output port"
      ops ← RawExecution.factory layout j
    packets := packets.push (toJson (⟨e.key,ops⟩ : PulseOrder.Packet))
  let mut devices := #[]
  let mut ends := #[]
  let mut sites := #[]
  for ep in (← w.getObjValAs? (List Json) "endpoints") do
    let h ← ep.getObjValAs? RoutedHandoff.Hardware "hardware"
    let raw ← ep.getObjValAs? QCCD.Dynamic.HardwareExecution "execution"
    let some spec := roles[h.module]? | throw "module missing its physical layout"
    let some capacity := capacities[h.module]? | throw "module missing its slot count"
    unless capacity ≤ spec.ports.length && spec.ports.Nodup && h.storage == spec.storage.toList do
      throw "device storage or slot capacity differs from its declared layout"
    let ports := (slots.filter (fun p ↦ p.1 == h.module)).map Prod.snd
    let residents := homes.count h.module
    unless raw.initial.length == residents + ports.length do throw "wrong endpoint register width"
    for (slot, i) in ports.zipIdx do
      let some address := raw.initial[residents+i]? | throw "missing parked work ion"
      let some site := h.device.base.geometry.sites[address]? | throw "missing physical port site"
      unless slot < capacity && spec.ports[slot]? == some site.name do
        throw "work ion does not start at its assigned physical port"
    devices := devices.push h
    ends := ends.push (⟨h.module, raw⟩ : RawExecution.Endpoint)
    sites := sites.push (Json.mkObj [("module",toJson h.module),("ports",toJson spec.ports),
      ("gateSites",toJson [spec.gate])])
  let branch := Json.mkObj [("work",toJson slots),("packets",toJson packets),
    ("starts",← clock.getObjVal? "starts"),
    ("clock",(clock.setObjVal! "circuit" run).setObjVal! "layout" (toJson sites))]
  let schedule ← FactoryHandoff.admitSchedule ends.toList branch
  RoutedHandoff.verifyRoutes devices.toList ends.toList schedule branch

def verifyFile (w : Json) : Except String Json := do
  let cases ← if (w.getObjVal? "sourceRun").isOk then w.getObjValAs? (List Json) "cases" else pure [w]
  return Json.mkObj [("cases",toJson (← cases.mapM routes)),
    ("theorem",toJson "QCCD.Distributed.RoutedHandoff.routed_delivery_sound")]

end QCCD.Distributed.LayoutNetwork

open Lean QCCD.Distributed.LayoutNetwork in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_LAYOUT_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
