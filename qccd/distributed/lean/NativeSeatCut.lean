import DirectPlacement
import OpticalCutBinding
import FactoryPortCapacity

/-! Upper bounds on static entry capacity and live remote ports in a native QCCD register. -/
namespace QCCD.Distributed.NativeSeatCut

open Lean FactoryPortCapacity

/-- Any entry respecting the advertised capacity and the factory allocation fits the
remaining resident traps. Here seats already excludes parked work ions. -/
theorem residents_le {ports seats used : Finset String} {n cap : Nat}
    (nominal : n ≤ cap) (fits : Fits ports seats n used) : n ≤ min cap seats.card :=
  le_min nominal (fits.2.trans (Finset.card_le_card Finset.sdiff_subset))

/-- Even a differently allocated bank cannot provide a remote port when this bound is zero. -/
theorem ports_le {ports seats used : Finset String} {n least : Nat}
    (fits : Fits ports seats n used) (lower : least ≤ n) :
    used.card ≤ portBound ports seats least :=
  (bounds id (show Fits ports seats least used from ⟨fits.1, lower.trans fits.2⟩)).1

/-- Relays may add residents. At a participating module at least one is needed, and all
source wires not accommodated by the other modules' seats must also reside here. -/
theorem minimum_occupancy {width residents other available : Nat} (live : 1 ≤ residents)
    (placed : width ≤ residents + other) (fits : other ≤ available) :
    max 1 (width - available) ≤ residents := by omega

/-- When the projected port count vanishes, an entry containing a work port is impossible
at every turnout of the static placement search, including placements with extra relay ions. -/
theorem no_remote_entry {ports seats used : Finset String} {width n other available : Nat}
    (live : 1 ≤ n) (placed : width ≤ n + other) (room : other ≤ available)
    (zero : portBound ports seats (max 1 (width - available)) = 0)
    (work : used.Nonempty) : ¬ Fits ports seats n used := by
  intro fits
  have bound := ports_le fits (minimum_occupancy live placed room)
  have positive := Finset.card_pos.mpr work
  omega

private def residentSites (ep : Json) : Except String (Option (List String)) := do
  if (← ep.getObj?).contains "residentSites" then
    return some (← ep.getObjValAs? (List String) "residentSites")
  let .ok arch := ep.getObjVal? "architecture" | return none
  let .ok graph := arch.getObjVal? "geometry" | return none
  if !(graph.getObjVal? "nodes").isOk || !(graph.getObjVal? "segments").isOk then return none
  let segments ← (← graph.getObjValAs? (List Json) "segments").mapM
    (·.getObjValAs? (String × String) "ends")
  let ends := segments.flatMap fun (a,b) ↦ [a,b]
  let nodes ← graph.getObjValAs? (List Json) "nodes"
  let sites ← nodes.filterMapM fun node ↦ do
    let id ← node.getObjValAs? String "id"
    let kind := (node.getObjValAs? String "kind").toOption.getD "site"
    return if kind == "site" && ends.count id < 3 then some id else none
  let gate ← ep.getObjValAs? String "gate"
  unless gate ∈ sites do throw "the gate is absent from the embedded resting sites"
  return some sites

private structure Inventory where
  cap : Nat
  ports : Finset String
  seats : Option (Finset String)

private def inventory (ep : Json) (capacity count : Nat) (parked : Option (List Nat)) :
    Except String Inventory := do
  let ports ← ep.getObjValAs? (List String) "ports"
  unless ports.Nodup && count ≤ ports.length do throw "invalid installed port inventory"
  let indices := parked.getD []
  unless indices.Nodup && indices.all (· < count) do throw "invalid parked work port"
  let fixed := (indices.filterMap (ports[·]?)).toFinset
  let active := if parked.isSome then fixed else (ports.take count).toFinset
  if let some sites ← residentSites ep then
    unless sites.Nodup do throw "duplicate resident traps"
    let seats := sites.toFinset \ fixed
    return ⟨min capacity seats.card, active, some seats⟩
  return ⟨capacity, active, none⟩

def verifyFile (packet : Json) : Except String Json := do
  let raw ← packet.getObjVal? "machine"
  let fixed := (← raw.getObj?).contains "homes"
  let m ← fromJson? (α := Circuit.Machine)
    (if fixed then raw else raw.setObjVal! "homes" (toJson ([] : List Nat)))
  let source ← packet.getObjValAs? String "source"
  let width := (← EndpointSemantics.normalizedGates source true).stages.expanded.qubits
  unless Circuit.designOK m && (!fixed || m.homes.length == width) do throw "invalid source placement"
  let endpoints ← if (← raw.getObj?).contains "endpoints" then raw.getObjValAs? (List Json) "endpoints"
    else pure (m.slots.map fun n ↦ Json.mkObj [("ports", toJson ((List.range n).map toString))])
  let parked ← if (← raw.getObj?).contains "reservedWorkPorts" then
    some <$> raw.getObjValAs? (List (List Nat)) "reservedWorkPorts" else pure none
  unless endpoints.length == m.capacity.length && parked.all (·.length == endpoints.length) do
    throw "incomplete native trap inventory"
  let rows ← endpoints.zipIdx.mapM fun (ep,i) ↦
    inventory ep (m.capacity[i]?.getD 0) (m.slots[i]?.getD 0) (parked.bind (·[i]?))
  let caps := rows.map Inventory.cap
  let total := caps.sum
  let slots := rows.zipIdx.map fun (r,i) ↦
    let least := max 1 (if fixed then m.homes.count i else width - (total - r.cap))
    match r.seats with
    | none => r.ports.card
    | some seats => portBound r.ports seats least
  let reason ← packet.getObjValAs? String "obstruction"
  let result ← if reason == "fixed-seats" then do
    unless fixed && caps.zipIdx.any (fun (cap,i) ↦ cap < m.homes.count i) do
      throw "the fixed data ions fit the submitted resident traps"
    pure (Json.mkObj [("status","infeasible"),("theorem",toJson (toString ``residents_le))])
  else if reason == "optical" then do
    let fields ← raw.getObj?
    let projected := ((Json.obj ((fields.erase "factoryLanes").erase "reservedWorkPorts")).setObjVal!
      "capacity" (toJson caps)).setObjVal! "slots" (toJson slots)
    let cut ← packet.getObjVal? "cut"
    let checked := ((cut.setObjVal! "machine" projected).setObjVal! "source" (toJson source))
      |>.setObjVal! "fixedHomes" (toJson fixed)
    match ← cut.getObjValAs? String "format" with
    | "qccd.direct-placement-cut.v1" => DirectPlacement.verifyFile checked
    | "qccd.optical-cut.v1" => OpticalCutBinding.verifyFile checked
    | _ => throw "unknown native optical obstruction"
  else throw "unknown native seat obstruction"
  return result.setObjVal! "residentCapacity" (toJson caps)
    |>.setObjVal! "portUpperBounds" (toJson slots)
    |>.setObjVal! "portTheorem" (toJson (toString ``ports_le))

end QCCD.Distributed.NativeSeatCut

open Lean QCCD.Distributed.NativeSeatCut in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_SEAT_CUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
