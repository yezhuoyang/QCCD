import FactoryHandoff

/-! Bind work-ion lifetimes to the original module hardware, calibrations and physical sites. -/
namespace QCCD.Distributed.RoutedHandoff

open Lean QCCD.Dynamic FactoryHandoff

structure Hardware where
  module : Nat
  device : Device
  rules : Dynamic.RuleSet
  qubits : Nat
  bits : Nat
  storage : List String
  deriving FromJson

structure Frame where
  pos : Placement
  tick : Nat
  raw : HardwareInstruction

def frames (d : Device) : Placement → Nat → List HardwareInstruction → List Frame
  | _, _, [] => []
  | pos, t, ins :: rest =>
    ⟨pos,t,ins⟩ :: frames d (Dynamic.nextPlacement d pos ins) (t+Dynamic.instructionDuration d ins) rest

def AllLegal (h : Hardware) (fs : List Frame) : Prop :=
  ∀ f ∈ fs, Dynamic.Legal h.device h.rules h.qubits h.bits f.pos f.tick f.raw

instance (h fs) : Decidable (AllLegal h fs) := by unfold AllLegal; infer_instance

/-- The checked placements and calibrations witness QCCDCert's native execution relation. -/
theorem original_run (h : Hardware) (pos : Placement) (t : Nat) (code : List HardwareInstruction)
    (ok : AllLegal h (frames h.device pos t code)) :
    ∃ final finish, Dynamic.Run h.device h.rules h.qubits h.bits pos t code final finish := by
  induction code generalizing pos t with
  | nil => exact ⟨pos,t,.nil ..⟩
  | cons ins tail ih =>
    obtain ⟨final,finish,rest⟩ := ih (Dynamic.nextPlacement h.device pos ins) (t+Dynamic.instructionDuration h.device ins)
      (fun f hf ↦ ok f (List.mem_cons_of_mem _ hf))
    exact ⟨final,finish,.cons (ok _ List.mem_cons_self) rest⟩

structure VerifiedModule (h : Hardware) (ep : RawExecution.Endpoint) : Type where
  initial : Dynamic.InitialLegal h.device h.rules h.qubits ep.execution.initial
  legal : AllLegal h (frames h.device ep.execution.initial 0 ep.execution.instructions)

theorem module_sound {h ep} (v : VerifiedModule h ep) :
    ∃ final finish, Dynamic.Run h.device h.rules h.qubits h.bits ep.execution.initial 0
      ep.execution.instructions final finish ∧
      PlacementValid h.device.base.geometry (General.circuit h.qubits) final := by
  obtain ⟨final,finish,r⟩ := original_run _ _ _ _ v.legal
  exact ⟨final,finish,r,r.final_valid v.initial.1⟩

private def moduleProof (h : Hardware) (ep : RawExecution.Endpoint) :
    Except String (VerifiedModule h ep) := do
  if hi : Dynamic.InitialLegal h.device h.rules h.qubits ep.execution.initial then
    if hl : AllLegal h (frames h.device ep.execution.initial 0 ep.execution.instructions) then
      return ⟨hi,hl⟩
    else throw s!"raw module {h.module} violates its QCCDCert device or rules"
  else throw s!"raw module {h.module} has an illegal initial placement"

structure Sites where
  module : Nat
  ports : List String
  gateSites : List String
  deriving FromJson

structure ClockEvent extends toFactoryEvent : FactoryHandoff.Event where
  locks : List String
  deriving FromJson

structure Touch where
  job : Nat
  module : Nat
  ion : Nat
  kind : String
  src : String
  dst : String
  start : Nat
  finish : Nat
  deriving DecidableEq

/- The iterator below follows the original instruction order of each individual QCCD. -/
private def stepIons (ins : HardwareInstruction) : String × List Nat :=
  match ins with
  | .transport ms => ("move",ms.map (·.ion))
  | .pulse p .. => match p.pulse with
    | .r i .. => ("R",[i])
    | .ms c t .. => ("MS",[c,t])
  | .readout _ i .. => ("read",[i])
  | .pump _ i .. => ("reset",[i])
  | _ => ("unsupported",[])

private def siteName (h : Hardware) (id : Nat) : Except String String := do
  let s ← RawExecution.required "undeclared raw site" h.device.base.geometry.sites[id]?
  return s.name

private def collectTouches (layout : RawExecution.Layout) (h : Hardware) (ep : RawExecution.Endpoint)
    (events : List (ClockEvent × Nat)) : Except String (List Touch) := do
  let fs := frames h.device ep.execution.initial 0 ep.execution.instructions
  let lane := events.filter fun (e,_) ↦ e.module == some h.module && e.kind != "init" && e.kind != "cool"
  unless fs.length == lane.length do throw "module clock misses raw instructions"
  let mut touches := #[]
  for ((f,(e,t)),i) in (fs.zip lane).zipIdx do
    unless e.instruction == some (i+1) && e.key == s!"local/{h.module}/{i+1}" do
      throw "clock disagrees with raw program order"
    let job ← RawExecution.required "unowned route" e.job
    let (kind,ions) := stepIons f.raw
    let after := Dynamic.nextPlacement h.device f.pos f.raw
    let lock := fun site ↦ e.locks.contains s!"site/{h.module}/{site}"
    if let .transport moves := f.raw then
      for mv in moves do
        let path ← RawExecution.required "undeclared raw path" h.device.base.geometry.paths[mv.path]?
        for k in path.src :: path.via ++ [path.dst] do
          unless lock (← siteName h k) do throw "raw transport path lacks site reservation"
    for q in ions do
      let src ← siteName h (← RawExecution.required "invalid ion in raw placement" f.pos[q]?)
      let dst ← siteName h (← RawExecution.required "unplaced output ion" after[q]?)
      unless lock src && lock dst do throw "raw operation lacks site reservation"
      if (layout.residents h.module).length ≤ q then
        let ion ← layout.operand h.module q
        touches := touches.push ⟨job,h.module,ion,kind,src,dst,t,t+e.ns⟩
  return touches.toList

def Matches (l : Lease) (a : Touch) := l.job = a.job ∧ l.module = a.module ∧ l.ion = a.ion

instance (l a) : Decidable (Matches l a) := by unfold Matches; infer_instance

/-- Five named observations certify both trips and the site of interaction and readout. -/
structure Journey (l : Lease) (rows : List Touch) (port : String) (stores gates : List String) where
  outward : Touch
  coupling : Touch
  readout : Touch
  inward : Touch
  reset : Touch
  startAtPort : (rows.head?.map Touch.src) = some port
  witnesses : ∀ r ∈ [outward,coupling,readout,inward,reset], r ∈ rows ∧ Matches l r
  sites : outward.kind = "move" ∧ outward.dst ∈ stores ∧ coupling.kind = "MS" ∧
    coupling.src ∈ gates ∧ readout.kind = "read" ∧ readout.src ∈ gates ∧
    inward.kind = "move" ∧ inward.dst ∈ stores ∧ reset.kind = "reset" ∧ reset.src = port
  order : l.ready ≤ outward.start ∧ outward.finish ≤ coupling.start ∧
    coupling.finish ≤ readout.start ∧ readout.finish ≤ inward.start ∧ inward.finish ≤ reset.start ∧
    readout.start = l.measure ∧ reset.finish = l.released

private def prove? (p : Prop) [Decidable p] : Except String (PLift p) :=
  if h : p then .ok ⟨h⟩ else .error "raw ion did not follow the reserved storage and gate itinerary"

private def journey (l : Lease) (rows : List Touch) (port : String) (stores gates : List String) :
    Except String (Journey l rows port stores gates) := do
  let get := fun p ↦ RawExecution.required "missing physical handoff waypoint" (rows.find? p)
  let out ← get fun a ↦ a.kind == "move" && stores.contains a.dst
  let ms ← get (·.kind == "MS")
  let read ← get (·.kind == "read")
  let back ← get fun a ↦ a.kind == "move" && read.finish ≤ a.start && stores.contains a.dst
  let reset ← get (·.kind == "reset")
  let ⟨first⟩ ← prove? (rows.head?.map Touch.src = some port)
  let ⟨covered⟩ ← prove? (∀ a ∈ [out,ms,read,back,reset], a ∈ rows ∧ Matches l a)
  let ⟨sites⟩ ← prove? (out.kind = "move" ∧ out.dst ∈ stores ∧ ms.kind = "MS" ∧ ms.src ∈ gates ∧
    read.kind = "read" ∧ read.src ∈ gates ∧ back.kind = "move" ∧ back.dst ∈ stores ∧
    reset.kind = "reset" ∧ reset.src = port)
  let ⟨order⟩ ← prove? (l.ready ≤ out.start ∧ out.finish ≤ ms.start ∧ ms.finish ≤ read.start ∧
    read.finish ≤ back.start ∧ back.finish ≤ reset.start ∧ read.start = l.measure ∧ reset.finish = l.released)
  return ⟨out,ms,read,back,reset,first,covered,sites,order⟩

structure Lane (layout : RawExecution.Layout) (events : List (ClockEvent × Nat)) where
  hardware : Hardware
  ep : RawExecution.Endpoint
  spec : Sites
  sameModule : ep.module = hardware.module ∧ spec.module = hardware.module
  verified : VerifiedModule hardware ep
  touches : List Touch
  replay : collectTouches layout hardware ep events = .ok touches

structure RoutedHalf (s : Schedule) (events : List (ClockEvent × Nat)) (l : Lease) where
  lane : Lane s.layout events
  moduleEq : l.module = lane.hardware.module
  slot : Nat
  port : String
  assigned : s.layout.work[l.ion-s.layout.homes.length]? = some (l.module,slot)
  portAt : lane.spec.ports[slot]? = some port
  route : Journey l (lane.touches.filter (fun a ↦ decide (Matches l a))) port
    lane.hardware.storage lane.spec.gateSites

private def evidence {α} (r : Except String α) : Except String {a // r = .ok a} :=
  match r with
  | .ok a => .ok ⟨a,rfl⟩
  | .error e => .error e

private def routeHalf (s : Schedule) {events} (lanes : List (Lane s.layout events)) (l : Lease) :
    Except String (RoutedHalf s events l) := do
  let [lane] := lanes.filter (·.hardware.module == l.module) | throw "missing physical lane"
  let (m,slot) ← RawExecution.required "unbound work ion" s.layout.work[l.ion-s.layout.homes.length]?
  let port ← RawExecution.required "undeclared factory port" lane.spec.ports[slot]?
  let ⟨ha⟩ ← prove? (s.layout.work[l.ion-s.layout.homes.length]? = some (l.module,slot))
  let ⟨hp⟩ ← prove? (lane.spec.ports[slot]? = some port)
  let ⟨hm⟩ ← prove? (l.module = lane.hardware.module)
  unless m == l.module do throw "slot belongs to another module"
  unless !lane.spec.gateSites.contains port && !lane.hardware.storage.contains port &&
      !lane.hardware.storage.any lane.spec.gateSites.contains do throw "ambiguous port, storage or gate zone"
  let route ← journey l (lane.touches.filter (fun a ↦ decide (Matches l a))) port
    lane.hardware.storage lane.spec.gateSites
  return ⟨lane,hm,slot,port,ha,hp,route⟩

structure RoutedDelivery (s : Schedule) (events : List (ClockEvent × Nat))
    (d : ScheduledDelivery s.layout s.n) where
  member : d ∈ s.deliveries
  left : RoutedHalf s events d.left
  right : RoutedHalf s events d.right

def LaneRuns {layout events} (lane : Lane layout events) : Prop :=
  ∃ final finish, Dynamic.Run lane.hardware.device lane.hardware.rules lane.hardware.qubits
    lane.hardware.bits lane.ep.execution.initial 0 lane.ep.execution.instructions final finish ∧
    PlacementValid lane.hardware.device.base.geometry (General.circuit lane.hardware.qubits) final

open QCCD.Native.Quantum NativeBranch PulseOrder PulseProduct in
/-- One certificate binds the heralded channel on the input register to both routed work
ions, to the two actual module programs, and to the common clock's exclusive ownership. -/
theorem routed_delivery_sound {s events d} (r : RoutedDelivery s events d)
    (gc gt : ℝ) (p : ℂ) (unit : p * star p = 1) (v : Reg s.n)
    (clean : ∀ y z, basisNumber 2 (y ∘ d.delivery.f) ≠ 0 → v y z = 0) (x y z : Basis s.n) :
    LaneRuns r.left.lane ∧ LaneRuns r.right.lane ∧
    (∀ a ∈ s.uses, ∃ l ∈ halves s.deliveries, Covers l a ∧
      ∀ other ∈ halves s.deliveries, other.ion = a.ion → other.beginTime ≤ a.start →
        a.finish ≤ other.released → other = l) ∧
    deliveredDensity d.delivery.f gc gt d.delivery.signs.1 d.delivery.signs.2 p v x y z =
      (gc*gt/4 : ℂ) * rowDensity (product s.n d.packet * v) x y z :=
  ⟨module_sound r.left.lane.verified, module_sound r.right.lane.verified,
   fun _ ha ↦ owner_unique s.legal ha, delivery_sound d.delivery gc gt p unit v clean x y z⟩

def verifyRoutes (hs : List Hardware) (ends : List RawExecution.Endpoint) (s : Schedule)
    (branch : Json) : Except String Json := do
  let clock ← branch.getObjVal? "clock"
  let sites ← clock.getObjValAs? (List Sites) "layout"
  let events ← clock.getObjValAs? (List ClockEvent) "nodes"
  let starts ← branch.getObjValAs? (List Nat) "starts"
  let mut lanes : List (Lane s.layout (events.zip starts)) := []
  for ep in ends do
    let [h] := hs.filter (·.module == ep.module) | throw "missing or ambiguous endpoint device"
    let [spec] := sites.filter (·.module == ep.module) | throw "missing endpoint site map"
    let verified ← moduleProof h ep
    let ⟨ts,hits⟩ ← evidence (collectTouches s.layout h ep (events.zip starts))
    let ⟨same⟩ ← prove? (ep.module = h.module ∧ spec.module = h.module)
    lanes := ⟨h,ep,spec,same,verified,ts,hits⟩ :: lanes
  let mut count := 0
  for ⟨d,member⟩ in s.deliveries.attach do
    let r : RoutedDelivery s (events.zip starts) d :=
      ⟨member, ← routeHalf s lanes d.left, ← routeHalf s lanes d.right⟩
    count := count + [r.left.port,r.right.port].length
  return Json.mkObj [("pairs",toJson s.deliveries.length),("workAccesses",toJson s.uses.length),
    ("transportAccesses",toJson ((s.uses.filter (·.kind == "simd")).length)),("roundTrips",toJson count)]

def verifyFile (j : Json) : Except String Json := do
  let ends ← j.getObjValAs? (List RawExecution.Endpoint) "executions"
  let hs ← j.getObjValAs? (List Hardware) "devices"
  unless (ends.map (·.module)).Nodup && hs.length == ends.length do throw "ambiguous module set"
  let mut counts := #[]
  let mut handoffs := #[]
  for branch in (← j.getObjValAs? (List Json) "branches") do
    let circuit ← RawExecution.admit ends branch
    let schedule ← FactoryHandoff.admitSchedule ends branch
    handoffs := handoffs.push (← verifyRoutes hs ends schedule branch)
    counts := counts.push circuit.trace.length
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.ContinuousComposition.certified_branch"),
    ("pulseTheorem",toJson "QCCD.Distributed.RawPulseSemantics.pulse_sound"),
    ("factoryTheorem",toJson "QCCD.Distributed.FactoryHandoff.delivery_sound"),
    ("ownershipTheorem",toJson "QCCD.Distributed.FactoryHandoff.owner_unique"),
    ("routingTheorem",toJson "QCCD.Distributed.RoutedHandoff.module_sound"),
    ("handoffTheorem",toJson "QCCD.Distributed.RoutedHandoff.routed_delivery_sound"),
    ("handoffs",toJson handoffs), ("modules",toJson ends.length), ("branchPulses",toJson counts),
    ("rawInstructions",toJson ((ends.map (·.execution.instructions.length)).sum))]

end QCCD.Distributed.RoutedHandoff

open Lean QCCD.Distributed.RoutedHandoff in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RAW_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error err => throw (IO.userError err)
