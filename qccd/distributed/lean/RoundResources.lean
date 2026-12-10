import BellDepth
import Bridge
import FactoryPortCheck
import RoundPorts

/-! Lower bounds on complete Bell request rounds from installed lanes and optical channels. -/
namespace QCCD.Distributed.RoundResources

open Lean QCCD.OpenQASM

structure Call where
  left : Nat
  right : Nat
  channel : Nat
  deriving DecidableEq

structure Axis where
  name : String
  capacity : Nat
  uses : Call → Bool

/-- The lower bound is zero on an unused or unavailable resource. Admission checks capacity. -/
def needed : Nat → Nat → Nat
  | 0, _ | _, 0 => 0
  | n + 1, c + 1 => n / (c + 1) + 1

private theorem needed_le {d c k : Nat} (h : d ≤ k * c) : needed d c ≤ k := by
  cases d with
  | zero => simp [needed]
  | succ n =>
    cases c with
    | zero => simp [needed]
    | succ c =>
      exact Nat.succ_le_of_lt ((Nat.div_lt_iff_lt_mul (Nat.succ_pos _)).mpr h)

def load (axis : Axis) (calls : List Call) := (calls.filter axis.uses).length

def lower (source : List Call) : List Axis → Nat
  | [] => 0
  | axis :: axes => max (needed (load axis source) axis.capacity) (lower source axes)

private theorem sum_load_le (axis : Axis) (rows : List (List Call))
    (fits : ∀ row ∈ rows, load axis row ≤ axis.capacity) :
    load axis rows.flatten ≤ rows.length * axis.capacity := by
  induction rows with
  | nil => simp [load]
  | cons row rows ih =>
    have first := fits row (by simp)
    have rest := ih fun r hr ↦ fits r (List.mem_cons_of_mem _ hr)
    simpa [load, Nat.succ_mul, Nat.add_comm] using Nat.add_le_add first rest

/-- Any reordering and partition of these physical requests obeying the resource capacities
needs at least this many rounds. The requests may appear in any order within or across rounds. -/
theorem lower_bound (source : List Call) (axes : List Axis) (rows : List (List Call))
    (covers : rows.flatten.Perm source)
    (fits : ∀ axis ∈ axes, ∀ row ∈ rows, load axis row ≤ axis.capacity) :
    lower source axes ≤ rows.length := by
  induction axes with
  | nil => simp [lower]
  | cons axis rest ih =>
    apply max_le
    · apply needed_le
      have equal : load axis rows.flatten = load axis source := (covers.filter axis.uses).length_eq
      rw [← equal]
      exact sum_load_le _ _ (fits axis (by simp))
    · exact ih fun a ha ↦ fits a (List.mem_cons_of_mem _ ha)

/-- A competing grouping must accommodate both its wire timing and its physical request loads. -/
theorem combined_bound (homes : List Nat) (gs : List BellDepth.Gate) (source : List Call)
    (axes : List Axis) (rows : List (List Call)) {next levels}
    (covers : rows.flatten.Perm source)
    (fits : ∀ a ∈ axes, ∀ row ∈ rows, load a row ≤ a.capacity)
    (timing : BellDepth.Timing homes gs next levels) (horizon : levels.foldl max 0 ≤ rows.length) :
    max ((BellDepth.profile homes gs).2.foldl max 0) (lower source axes) ≤ rows.length := by
  have wire : (BellDepth.profile homes gs).2.foldl max 0 ≤ levels.foldl max 0 :=
    (BellDepth.minimum_depth homes gs).2 ⟨next, levels, timing, rfl⟩
  exact max_le (wire.trans horizon) (lower_bound _ _ _ covers fits)

private def admission (rows : List (List Call)) : (resources : List Axis) →
    Except String (PLift (∀ a ∈ resources, ∀ r ∈ rows, load a r ≤ a.capacity))
  | [] => pure ⟨by simp⟩
  | a :: rest => do
    if h : rows.all (fun r ↦ decide (load a r ≤ a.capacity)) then
      let ⟨tail⟩ ← admission rows rest
      return ⟨by
        intro axis mem r hr
        rcases List.mem_cons.mp mem with rfl | later
        · exact of_decide_eq_true (List.all_eq_true.mp h r hr)
        · exact tail _ later _ hr⟩
    else throw s!"round exceeds capacity of {a.name}"

private def request (m : Circuit.Machine) : Normalized.Gate → Except String (Option Call)
  | .u .. => pure none
  | .cx c t => do
    let some a := m.homes[c]? | throw "missing CNOT control home"
    let some b := m.homes[t]? | throw "missing CNOT target home"
    if a == b then return none
    let some edge := Circuit.link m a b | throw "remote CNOT has no direct optical link"
    return some ⟨a,b,edge.channel⟩

private structure Factory where
  ports : List Nat
  lane : Nat → Nat

private structure Inventory extends Axis where
  issueCapacity : Nat
  factory : Option Factory := none

private def axes (j : Json) (m : Circuit.Machine) (limit : Nat)
    (layouts : Option (Array FactoryPortCapacity.Allocation)) (reports : List Json) :
    Except String (List Inventory) := do
  let obj ← j.getObj?
  let lanes ← if obj.contains "factoryLanes" then j.getObjValAs? (List (List Nat)) "factoryLanes"
    else pure (m.slots.map fun n ↦ List.replicate n 0)
  let ports ← if obj.contains "reservedWorkPorts" then j.getObjValAs? (List (List Nat)) "reservedWorkPorts"
    else pure (m.slots.map List.range)
  unless lanes.map List.length == m.slots && ports.length == m.slots.length do
    throw "factory inventory differs from installed port counts"
  let bank := limit.log2 / 3
  let mut result : List Inventory := [⟨⟨"signed bank", bank, fun _ ↦ true⟩, bank, none⟩]
  for channel in (m.links.map (·.channel)).eraseDups do
    result := ⟨⟨s!"channel {channel}", 1, fun call ↦ call.channel == channel⟩, 1, none⟩ :: result
  for ((row, slots), owner) in (lanes.zip ports).zipIdx do
    unless slots.Nodup && slots.all (· < row.length) do throw "invalid installed work port"
    let available ← match layouts with
      | none => pure slots
      | some allocations => do
        let some allocation := allocations[owner]? | throw "missing physical factory allocation"
        pure (slots.filter allocation.slots.contains)
    let factory : Factory := ⟨available, fun s ↦ row[s]?.getD 0⟩
    let issue := (RoundPorts.colors factory.ports factory.lane).length
    -- A different legal resident placement may expose more lanes than the ordered allocator.
    let ceiling ← if layouts.isSome && !obj.contains "reservedWorkPorts" then do
        let some report := reports[owner]? | throw "missing physical factory bound"
        report.getObjValAs? Nat "maximumLanes"
      else pure issue
    let axis : Axis := ⟨s!"factory {owner}", ceiling, fun c ↦ c.left == owner || c.right == owner⟩
    result := ⟨axis, issue, some factory⟩ :: result
  return result.reverse

private def issuePorts (resource : Inventory) (f : Factory)
    (rounds : List (List (Nat × Call))) : Except String Json := do
  let mut result := #[]
  for (row, round) in rounds.zipIdx do
    let gates := (row.filter fun entry ↦ resource.uses entry.2).map Prod.fst
    if fits : gates.length ≤ (RoundPorts.colors f.ports f.lane).length then
      have _ := RoundPorts.allocate_serves f.ports f.lane fits
      let slots := RoundPorts.allocate f.ports f.lane gates.length
      for (gate, slot) in gates.zip slots do
        result := result.push (Json.mkObj [("round", toJson round), ("gate", toJson gate),
          ("slot", toJson slot), ("lane", toJson (f.lane slot))])
    else throw s!"round exceeds capacity of {resource.name}"
  return Json.arr result

def verifyFile (j : Json) : Except String Json := do
  let depth ← BellDepth.verifyFile j
  let sourceText ← j.getObjValAs? String "source"
  let original ← j.getObjValAs? String "originalSource"
  let mut report := depth
  if let .ok route := j.getObjVal? "routedProgram" then
    unless (← route.getObjValAs? String "source") == sourceText &&
        (← (← route.getObjVal? "routing").getObjValAs? String "source") == original do
      throw "bridge belongs to a different original circuit or issued lowering"
    let t ← Bridge.translation route
    have _ := Bridge.routed_source t
    report := report.setObjVal! "bridge" ((Bridge.report t).setObjVal! "theorem"
      (toJson (toString ``Bridge.routed_source)))
  else unless original == sourceText do throw "different original circuit without a bridge"
  let machine ← j.getObjVal? "machine"
  let m : Circuit.Machine ← fromJson? machine
  unless Circuit.designOK m && m.homes == (← j.getObjValAs? (List Nat) "homes") do
    throw "round capacity placement differs from the machine"
  let src ← EndpointSemantics.normalizedGates sourceText true
  let requests ← src.gates.mapM (request m)
  let byIndex := requests.toArray
  let groups ← j.getObjValAs? (List (List Nat)) "rounds"
  let indexed ← groups.mapM fun ids ↦ do
    let calls ← ids.mapM fun i ↦ do
      let some call := byIndex[i]? | throw "absent request occurrence"
      return call.map (i, ·)
    return calls.reduceOption
  let rows := indexed.map (List.map Prod.snd)
  let active := rows.filter (!·.isEmpty)
  let source := requests.reduceOption
  let (layouts, reports) ← FactoryPortCapacity.checkLayouts j m
  let inventory ← axes machine m (← j.getObjValAs? Nat "blockLimit") layouts reports
  let resources := inventory.map Inventory.toAxis
  let ⟨fits⟩ ← admission active resources
  let mut usage := #[]
  for axis in inventory do
    let total := load axis.toAxis source
    let mut summary := Json.mkObj [("resource", toJson axis.name), ("capacity", toJson axis.capacity),
      ("issueCapacity", toJson axis.issueCapacity),
      ("requests", toJson total), ("minimumRounds", toJson (needed total axis.capacity))]
    if let some f := axis.factory then
      summary := summary.setObjVal! "portAssignments" (← issuePorts axis f indexed)
    usage := usage.push summary
  report := report.setObjVal! "portAssignmentTheorem" (toJson (toString ``RoundPorts.allocate_serves))
  report := report.setObjVal! "portCapacityTheorem" (toJson (toString ``RoundPorts.feasible_iff))
  if layouts.isSome then report := report.setObjVal! "portAllocations" (toJson reports)
  unless active.length == (← depth.getObjValAs? Nat "proposedBellLayers") do
    throw "physical requests differ from wire layer count"
  if covers : active.flatten.Perm source then
    have _ := lower_bound source resources active covers fits
    have _ := combined_bound m.homes src.gates source resources
    let resourceBound := lower source resources
    let minimum := max ((BellDepth.profile m.homes src.gates).2.foldl max 0) resourceBound
    report := report.setObjVal! "layerLowerBound" (toJson minimum)
    report := report.setObjVal! "minimumLayersAttained" (toJson (active.length == minimum))
    report := report.setObjVal! "depthTheorem" (← depth.getObjVal? "theorem")
    report := report.setObjVal! "theorem" (toJson (toString ``combined_bound))
    return (report.setObjVal! "resourceLowerBound" (toJson resourceBound)).setObjVal!
      "resourceUsage" (Json.arr usage)
  else throw "rounds differ from physical requests"

end QCCD.Distributed.RoundResources

open Lean QCCD.Distributed.RoundResources in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ROUND_RESOURCES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
