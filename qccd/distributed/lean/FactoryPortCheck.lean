import FactoryPortAllocator
import PairAdmission
import TransportCut

namespace QCCD.Distributed.FactoryPortCapacity
open Lean

structure Endpoint where
  architecture : Json
  gate : String
  storage : Option String := none
  ports : List String
  residentSites : Option (List String) := none
  deriving FromJson

structure Node where
  id : String
  kind : String
  deriving BEq

instance : FromJson Node where
  fromJson? j := do
    let id ← j.getObjValAs? String "id"
    match j.getObjVal? "kind" with
    | .ok v => return ⟨id, ← fromJson? v⟩
    | .error _ => return ⟨id, "site"⟩

structure Segment where
  ends : String × String
  deriving FromJson, BEq

structure Geometry where
  nodes : List Node
  segments : List Segment
  deriving FromJson, BEq

structure Journey where
  port : String
  legs : List (List Nat)
  deriving FromJson

structure Allocation where
  geometry : Geometry
  slots : List Nat
  nativeGeometry : Option Hardware := none
  nativeJourneys : Option (List Journey) := none
  deriving FromJson

/-- Expand the gate component on the declared rails. A pass that adds no site is a fixed point. -/
private def component (edges : List Segment) : Nat → Finset String → Finset String
  | 0, reached => reached
  | fuel + 1, reached =>
    let more := edges.foldl (fun (s : Finset String) e ↦
      if e.ends.1 ∈ s then insert e.ends.2 s
      else if e.ends.2 ∈ s then insert e.ends.1 s else s) reached
    if more = reached then reached else component edges fuel more

/-- Bind a rail cut to every path in the endpoint's translated QCCDCert hardware. -/
private def checkBoundary (hw : Hardware) (part : Finset String) (required : List String)
    (legs : List (String × String)) : Except String Unit := do
  let names := hw.sites.map Site.name
  unless names.Nodup && required.all names.contains do throw "missing native transport site"
  let side := fun i ↦ names[i]?.any (fun s ↦ decide (s ∈ part))
  if h : ∀ p ∈ hw.paths, side p.src = side p.dst then
    for (a,b) in legs do
      let src := names.idxOf a
      let dst := names.idxOf b
      if diff : side src ≠ side dst then
        have _impossible : TransportCut.Impossible hw src dst := TransportCut.impossible_of_cut h diff
        pure ()
      else throw "factory journey stays on the same side of the claimed cut"
    return ()
  else throw "a native shuttle path crosses the claimed endpoint cut"

/-- A reachable reserved port remains installed, and no resident occupies a parked ion's site. -/
def WithParked (ports seats parked : Finset String) (n : Nat) (used : Finset String) : Prop :=
  parked ∩ ports ⊆ used ∧ used ⊆ ports ∧ n ≤ (seats \ (parked ∪ used)).card

private theorem remaining (seats parked used : Finset String) :
    (seats \ parked) \ used = seats \ (parked ∪ used) := by
  ext site
  simp only [Finset.mem_sdiff, Finset.mem_union]
  tauto

/-- A tight allocation maximizes port count and distinct lanes over all alternatives with
the same resident count and prescribed work-ion sites, including disconnected parked ports. -/
theorem optimal_with_parked {ports seats parked chosen : Finset String} {n : Nat}
    (lane : String → Nat) (retain : parked ∩ ports ⊆ chosen)
    (safe : Fits ports (seats \ parked) n chosen)
    (count : chosen.card = portBound ports (seats \ parked) n)
    (width : (chosen.image lane).card = laneBound ports (seats \ parked) n lane) :
    WithParked ports seats parked n chosen ∧ ∀ other, WithParked ports seats parked n other →
      other.card ≤ chosen.card ∧ (other.image lane).card ≤ (chosen.image lane).card := by
  refine ⟨⟨retain, safe.1, by simpa [remaining] using safe.2⟩, fun other h ↦ ?_⟩
  exact (optimal lane safe count width).2 other ⟨h.2.1, by simpa [remaining] using h.2.2⟩

/-- Construct an optimal allocation for every finite inventory with enough unreserved data seats. -/
def allocate_with_parked (order : List String) (seats parked : Finset String) (n : Nat)
    (lane : String → Nat) (distinct : order.Nodup) (room : n ≤ (seats \ parked).card) :
    {chosen : Finset String // WithParked order.toFinset seats parked n chosen ∧
      ∀ other, WithParked order.toFinset seats parked n other →
        other.card ≤ chosen.card ∧ (other.image lane).card ≤ (chosen.image lane).card} := by
  let available := seats \ parked
  let result := allocate order available n lane distinct room
  obtain ⟨safe, count, width⟩ := result.property
  apply Subtype.mk result.val
  apply optimal_with_parked lane _ safe count width
  intro site member
  obtain ⟨fixed, installed⟩ := Finset.mem_inter.mp member
  by_contra missing
  have outside : site ∉ available := fun h ↦ (Finset.mem_sdiff.mp h).2 fixed
  have unchanged : available \ insert site result.val = available \ result.val := by
    ext x
    by_cases eq : x = site
    · subst x; simp [outside]
    · simp [eq]
  have canAdd : Fits order.toFinset available n (insert site result.val) :=
    ⟨Finset.insert_subset installed safe.1, by rw [unchanged]; exact safe.2⟩
  have impossible := (bounds lane canAdd).1
  rw [Finset.card_insert_of_notMem missing] at impossible
  omega

def checkEndpoint (m : Circuit.Machine) (owner count : Nat) (ep : Endpoint)
    (w : Allocation) (requireLanes : Bool) (reserved : List Nat := []) : Except String Json := do
  -- Named and generator-only architectures are expanded by the Studio machine loader.
  if let .ok raw := ep.architecture.getObjVal? "geometry" then
    if (raw.getObjVal? "nodes").isOk && (raw.getObjVal? "segments").isOk then
      let declared : Geometry ← fromJson? raw
      unless declared == w.geometry do throw "transport geometry differs from the embedded floorplan"
  let ids := w.geometry.nodes.map Node.id
  let ends := w.geometry.segments.flatMap fun seg ↦ [seg.ends.1,seg.ends.2]
  unless ids.Nodup && ends.all ids.contains do throw "invalid endpoint geometry"
  let sites := (w.geometry.nodes.filter fun node ↦
    node.kind == "site" && ends.count node.id < 3).map Node.id
  let seats := ep.residentSites.getD (ep.gate :: sites.erase ep.gate)
  let ports := ep.ports.take count
  unless sites.Nodup && sites.contains ep.gate && seats.Nodup && seats.all sites.contains &&
      ep.ports.all sites.contains && ports.length == count && w.slots.Nodup do
    throw "invalid endpoint sites or port inventory"
  let ⟨distinct⟩ ← show Except String (PLift ep.ports.Nodup) from
    if h : ep.ports.Nodup then .ok ⟨h⟩ else .error "repeated factory port"
  let part := component w.geometry.segments ids.length {ep.gate}
  unless ep.gate ∈ part && w.geometry.segments.all (fun e ↦
      decide (e.ends.1 ∈ part) == decide (e.ends.2 ∈ part)) do throw "invalid gate component"
  let usable := ports.filter fun site ↦ site ∈ part && ep.storage.any (fun s ↦ decide (s ∈ part))
  let excluded := ports.zipIdx.filterMap fun (site,i) ↦ if site ∈ usable then none else some i
  unless ports.isEmpty || ep.storage.any sites.contains do throw "invalid factory storage site"
  let legs := (ports.filter (· ∉ usable)).map fun port ↦
    let store := ep.storage.getD ep.gate
    if store ∈ part then (port, store) else (store, ep.gate)
  if let some hw := w.nativeGeometry then
    checkBoundary hw part (ep.gate :: ep.storage.toList ++ ports) legs
    let names := hw.sites.map Site.name
    for port in usable do
      let some route := (w.nativeJourneys.getD []).find? (·.port == port)
        | throw "missing reachable port journey"
      let p := names.idxOf port
      let s := names.idxOf (ep.storage.getD ep.gate)
      let g := names.idxOf ep.gate
      let [ps,sg,gs,sp] := route.legs | throw "expected four directed journey legs"
      let _ ← TransportCut.bindWalk hw s p ps
      let _ ← TransportCut.bindWalk hw g s sg
      let _ ← TransportCut.bindWalk hw s g gs
      let _ ← TransportCut.bindWalk hw p s sp
  else unless excluded.isEmpty do throw "missing native geometry for disconnected ports"
  let selected ← w.slots.mapM fun i ↦ ports[i]?.elim (.error "unknown installed port") .ok
  unless selected.all usable.contains do throw "selected factory port cannot reach storage and gate"
  let n := m.homes.count owner
  let used := selected.toFinset
  let p := usable.toFinset
  unless reserved == reserved.eraseDups.mergeSort do throw "invalid reserved port order or duplicates"
  let parked ← reserved.mapM fun i ↦ ports[i]?.elim (.error "unknown reserved output port") .ok
  let fixed := parked.toFinset
  let ⟨retain⟩ ← show Except String (PLift (fixed ∩ p ⊆ used)) from
    if h : _ then .ok ⟨h⟩ else .error "assignment omits a reachable reserved output port"
  let s := seats.toFinset \ fixed
  let lane := fun port ↦ FactoryResources.lane m.factoryLanes owner (ports.idxOf port)
  if safe : used ⊆ p ∧ n ≤ (s \ used).card then
    if hit : used.card = portBound p s n then
      have _seating := resident_placement (ports := p) safe
      let preferred := allocate_with_parked usable seats.toFinset fixed n lane (distinct.take.filter _)
        (safe.2.trans (Finset.card_le_card Finset.sdiff_subset))
      let preferredSlots := ports.zipIdx.filterMap fun (site,i) ↦
        if site ∈ preferred.val then some i else none
      let mut report := Json.mkObj [("module",toJson owner),("slots",toJson w.slots),
        ("workSites",toJson selected),("dataSites",toJson ((seats.filter (· ∉ fixed ∪ used)).take n)),
        ("seatingTheorem",toJson (toString ``resident_placement)),
        ("preferredSlots",toJson preferredSlots),("allocator",toJson (toString
          (if reserved.isEmpty then ``allocate else ``allocate_with_parked))),
        ("availableLanes",toJson (used.image lane).card),("maximumLanes",toJson (laneBound p s n lane))]
      if w.nativeGeometry.isSome then
        report := (report.setObjVal! "reachablePorts" (toJson usable)).setObjVal!
          "journeyChecker" (toJson (toString ``TransportCut.bindWalk))
      unless excluded.isEmpty do
        report := (report.setObjVal! "disconnectedSlots" (toJson excluded)).setObjVal!
          "blockedJourneys" (toJson legs)
        report := report.setObjVal! "transportCutTheorem" (toJson (toString ``TransportCut.impossible_of_cut))
      if lanes : (used.image lane).card = laneBound p s n lane then
        have _cert := optimal lane safe hit lanes
        report := report.setObjVal! "optimalityTheorem" (toJson (toString ``optimal))
        unless reserved.isEmpty do
          have _ := optimal_with_parked lane retain safe hit lanes
          report := report.setObjVal! "optimalityTheorem" (toJson (toString ``optimal_with_parked))
      else if requireLanes then throw "port assignment leaves a usable factory lane idle"
      if requireLanes && used != preferred.val then
        throw "port assignment differs from the verified lane-aware allocator"
      unless reserved.isEmpty do
        report := (report.setObjVal! "reservedSlots" (toJson reserved)).setObjVal! "parkedSites" (toJson parked)
      return report
    else throw "port assignment leaves a usable output slot idle"
  else throw "factory ports displace a resident ion"

def checkLayouts (input : Json) (m : Circuit.Machine) :
    Except String (Option (Array Allocation) × List Json) := do
  let machine ← input.getObjVal? "machine"
  let fields ← machine.getObj?
  unless fields.contains "endpoints" do return (none,[])
  let eps ← machine.getObjValAs? (Array Endpoint) "endpoints"
  let ws ← input.getObjValAs? (Array Allocation) "portAllocations"
  unless ws.size == eps.size && ws.size == m.slots.length do throw "missing endpoint allocation"
  let policy ← if fields.contains "factoryPortPolicy" then machine.getObjValAs? String "factoryPortPolicy"
    else pure "ordered"
  let reserved ← if fields.contains "reservedWorkPorts" then machine.getObjValAs? (List (List Nat)) "reservedWorkPorts"
    else pure (List.replicate m.slots.length [])
  unless reserved.length == m.slots.length do throw "missing reserved port row"
  unless policy == "ordered" || policy == "lane-aware" do throw "unknown port allocation policy"
  let reports ← m.slots.zipIdx.mapM fun (count,i) ↦ do
    let some ep := eps[i]? | throw "missing endpoint"
    let some w := ws[i]? | throw "missing port selection"
    if count > 0 && w.nativeGeometry.isNone then
      throw "missing native geometry for port assessment"
    checkEndpoint m i count ep w (policy == "lane-aware") (reserved[i]?.getD [])
  return (some ws,reports)

end QCCD.Distributed.FactoryPortCapacity

open Lean QCCD.Distributed in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_PORTS" then
    let j ← IO.ofExcept (Json.parse (← IO.FS.readFile path))
    let m ← IO.ofExcept (j.getObjValAs? Circuit.Machine "machine")
    unless Circuit.designOK m do throw (IO.userError "invalid distributed machine")
    let (some _, rows) ← IO.ofExcept (FactoryPortCapacity.checkLayouts j m)
      | throw (IO.userError "missing endpoint floorplans")
    IO.println (Json.mkObj [("portAllocations", toJson rows)]).compress
