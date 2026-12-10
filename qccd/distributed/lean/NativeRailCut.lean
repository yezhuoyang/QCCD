import DirectPlacement
import TransportCut

namespace QCCD.Distributed.NativeRailCut

open Lean

/-- A port can only deliver through storage if both native journeys can occur.
This exclusion quantifies over QCCDCert programs, schedules and calibrations. -/
theorem blocked_delivery {hw : Hardware} {side : Nat → Bool} {p s g : Nat}
    (closed : TransportCut.Closed hw side) (cut : side p ≠ side s ∨ side s ≠ side g) :
    TransportCut.Impossible hw p s ∨ TransportCut.Impossible hw s g :=
  cut.elim (fun h ↦ Or.inl (TransportCut.impossible_of_cut closed h))
    (fun h ↦ Or.inr (TransportCut.impossible_of_cut closed h))

private def endpoint (ep boundary : Json) (slots : Nat) (fixed : Option (List Nat)) :
    Except String Json := do
  let geo ← (← ep.getObjVal? "architecture").getObjVal? "geometry"
  let ids ← (← geo.getObjValAs? (List Json) "nodes").mapM (·.getObjValAs? String "id")
  let rails ← (← geo.getObjValAs? (List Json) "segments").mapM (·.getObjValAs? (String × String) "ends")
  let gate ← ep.getObjValAs? String "gate"
  let store ← ep.getObjValAs? String "storage"
  let ports ← ep.getObjValAs? (List String) "ports"
  let inside ← boundary.getObjValAs? (List String) "gateSide"
  let part := inside.toFinset
  unless slots ≤ ports.length && ports.Nodup && ids.Nodup && gate ∈ part &&
      inside.all ids.contains && (gate :: store :: ports).all ids.contains &&
      rails.all (fun (a,b) ↦ ids.contains a && ids.contains b &&
        decide (a ∈ part) == decide (b ∈ part)) do throw "cut crosses or misidentifies the declared rails"
  let hw ← boundary.getObjValAs? Hardware "nativeGeometry"
  let names := hw.sites.map Site.name
  unless names.Nodup && (gate :: store :: ports).all names.contains do throw "missing native endpoint"
  let active := fixed.getD (List.range slots)
  unless !active.isEmpty && active.Nodup && active.all (· < slots) do throw "invalid active rail ports"
  let side := fun i ↦ names[i]?.any (fun name ↦ decide (name ∈ part))
  if closed : ∀ path ∈ hw.paths, side path.src = side path.dst then
    let legs ← active.mapM fun slot ↦ do
      let some port := ports[slot]? | throw "missing port"
      let p := names.idxOf port
      let s := names.idxOf store
      let g := names.idxOf gate
      if h : side p ≠ side s ∨ side s ≠ side g then
        have _ := blocked_delivery closed h
        return if side p != side s then (port,store) else (store,gate)
      else throw "an active port can remain on the gate side of this cut"
    return Json.mkObj [("slots",toJson active),("blockedJourneys",toJson legs)]
  else throw "cut crosses a native transport path"

/-- Only optical service is removed. Local data seats, logical operations and other modules
stay available to the placement checker, even on a module with inaccessible storage. -/
def project (machine : Json) (cut : Json) : Except String (Json × List Json) := do
  let eps ← machine.getObjValAs? (Array Json) "endpoints"
  let mut slots ← machine.getObjValAs? (Array Nat) "slots"
  let parked ← if (← machine.getObj?).contains "reservedWorkPorts" then
    some <$> machine.getObjValAs? (Array (List Nat)) "reservedWorkPorts" else pure none
  unless eps.size == slots.size && parked.all (·.size == slots.size) do throw "incomplete endpoint inventory"
  let rows ← cut.getObjValAs? (List Json) "boundaries"
  if rows.isEmpty then throw "missing rail cut"
  let mut result := #[]
  for row in rows do
    let i ← row.getObjValAs? Nat "module"
    let some ep := eps[i]? | throw "missing cut endpoint"
    let some n := slots[i]? | throw "missing cut slot count"
    let cert ← endpoint ep row n (parked.bind (·[i]?))
    slots := slots.set! i 0
    result := result.push (cert.setObjVal! "module" (toJson i))
  let fields ← machine.getObj?
  return ((Json.obj (((fields.erase "factoryLanes").erase "reservedWorkPorts").erase "endpoints")).setObjVal!
    "slots" (toJson slots), result.toList)

def verifyFile (packet : Json) : Except String Json := do
  let (projected,rows) ← project (← packet.getObjVal? "machine") packet
  let cut ← packet.getObjVal? "cut"
  let nested := ((cut.setObjVal! "machine" projected).setObjVal! "source" (← packet.getObjVal? "source"))
    |>.setObjVal! "fixedHomes" (toJson (projected.getObjVal? "homes").isOk)
  let result ← match ← cut.getObjValAs? String "format" with
    | "qccd.direct-placement-cut.v1" => DirectPlacement.verifyFile nested
    | "qccd.optical-cut.v1" => OpticalCutBinding.verifyFile nested
    | _ => throw "unknown optical obstruction"
  unless (← result.getObjValAs? String "status") == "infeasible" do throw "unproved rail obstruction"
  return result.setObjVal! "railCuts" (toJson rows) |>.setObjVal! "transportTheorem" (toJson (toString ``blocked_delivery))

end QCCD.Distributed.NativeRailCut

open Lean QCCD.Distributed.NativeRailCut in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_RAIL_CUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
