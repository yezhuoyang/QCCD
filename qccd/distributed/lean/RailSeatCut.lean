import NativeRailCut
import NativeSeatCut

namespace QCCD.Distributed.RailSeatCut
open Lean FactoryPortCapacity

/-- Any subset of a physical work register that actually delivers Bell ions
obeys the seat bound on the remaining reachable ports. The installed work
register can include parked ions that never deliver. -/
theorem delivered_ports_le {α : Type} [DecidableEq α] {ports seats work used blocked : Finset α}
    {n least : Nat} {hw : Hardware} {site : α → Nat} {store gate : Nat}
    (room : Fits ports seats n work) (allocated : used ⊆ work) (lower : least ≤ n)
    (excluded : ∀ p ∈ blocked, TransportCut.Impossible hw (site p) store ∨ TransportCut.Impossible hw store gate)
    (delivers : ∀ p ∈ used, ¬ TransportCut.Impossible hw (site p) store ∧ ¬ TransportCut.Impossible hw store gate) :
    used.card ≤ portBound (ports \ blocked) seats least := by
  have remaining : seats \ work ⊆ seats \ used := by
    intro p hp
    obtain ⟨seat,free⟩ := Finset.mem_sdiff.mp hp
    exact Finset.mem_sdiff.mpr ⟨seat, fun assigned ↦ free (allocated assigned)⟩
  have fits : Fits (ports \ blocked) seats least used := by
    refine ⟨?_, lower.trans (room.2.trans (Finset.card_le_card remaining))⟩
    intro p hp
    exact Finset.mem_sdiff.mpr ⟨room.1 (allocated hp), fun hb ↦
      (excluded p hb).elim (delivers p hp).1 (delivers p hp).2⟩
  exact (bounds id fits).1

/-- Check the closed boundary for each removed physical port, then project only
the data used by the seat checker. The original machine remains the simulation target. -/
def project (machine cut : Json) : Except String (Json × List Json) := do
  let mut eps ← machine.getObjValAs? (Array Json) "endpoints"
  let mut slots ← machine.getObjValAs? (Array Nat) "slots"
  let rows ← cut.getObjValAs? (List Json) "boundaries"
  let parked ← if (← machine.getObj?).contains "reservedWorkPorts" then
    some <$> machine.getObjValAs? (Array (List Nat)) "reservedWorkPorts" else pure none
  unless eps.size == slots.size && parked.all (·.size == slots.size) do throw "incomplete entry inventory"
  let mut mask : Array (List Nat) := Array.replicate slots.size []
  let mut isolated := #[]
  for row in rows do
    let i ← row.getObjValAs? Nat "module"
    let some ep := eps[i]? | throw "missing endpoint"
    let some count := slots[i]? | throw "missing slot count"
    let blocked ← row.getObjValAs? (List Nat) "blockedSlots"
    unless mask[i]? == some [] && !blocked.isEmpty && blocked.Nodup && blocked.all (· < count) do
      throw "invalid or duplicate port mask"
    mask := mask.set! i blocked
    if let some fixed := parked then
      let reserved := fixed[i]?.getD []
      unless blocked.all reserved.contains do throw "blocked work port is outside the declared register"
      if reserved.all blocked.contains then isolated := isolated.push i
    else
      let ports ← ep.getObjValAs? (List String) "ports"
      let kept := (ports.take count).zipIdx.filterMap fun (p,k) ↦ if k ∈ blocked then none else some p
      eps := eps.set! i (ep.setObjVal! "ports" (toJson kept))
      slots := slots.set! i kept.length
  -- This invocation checks the original rails and native paths for *each* port
  -- in mask. Its hypothetical register serves only to enumerate those journeys.
  let (_,checked) ← NativeRailCut.project (machine.setObjVal! "reservedWorkPorts" (toJson mask)) cut
  if parked.isSome then
    let links ← (← machine.getObjValAs? (List Json) "links").filterM fun e ↦ do
      let a ← e.getObjValAs? Nat "a"
      let b ← e.getObjValAs? Nat "b"
      return !isolated.contains a && !isolated.contains b
    return (machine.setObjVal! "links" (toJson links), checked)
  let raw := Json.obj ((← machine.getObj?).erase "factoryLanes")
  return ((raw.setObjVal! "slots" (toJson slots)).setObjVal! "endpoints" (toJson eps), checked)

def verifyFile (packet : Json) : Except String Json := do
  let (machine, reports) ← project (← packet.getObjVal? "machine") packet
  let cut ← packet.getObjVal? "cut"
  unless (← cut.getObjValAs? String "format") == "qccd.native-seat-cut.v1" do throw "expected seat obstruction"
  let result ← NativeSeatCut.verifyFile ((cut.setObjVal! "machine" machine).setObjVal! "source" (← packet.getObjVal? "source"))
  return result.setObjVal! "railCuts" (toJson reports) |>.setObjVal! "deliveryBound" (toJson (toString ``delivered_ports_le))

end QCCD.Distributed.RailSeatCut

open Lean QCCD.Distributed.RailSeatCut in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RAIL_SEAT_CUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
