import ResidentItineraries
import LocalFeedback
import EndpointSemantics
import Mathlib.Data.List.Nodup

/-! Bind the resident minimax decision to the QASM selected by every global feedback assignment. -/
namespace QCCD.Distributed.ResidentFeedback

open Lean Dynamic OpenQASM
open Circuit (Machine Job)
open ResidentItineraries (Branch Runs Family)
open EndpointProjection (endpoint)
open LocalFeedback (Outcomes specialize)

/-- One installed calibration table, physical rule program, register and factory-port map
serve every native program encountered by this module. -/
structure Layout where
  device : Dynamic.Device
  rules : Dynamic.RuleSet
  initial : Placement
  noRest : List Nat
  trips : List EndpointRouteSearch.Trip
  waypoints : List (Nat × Nat)
  residentSites : List Nat
  residentCount : Nat
  bits : Nat
  deriving FromJson

def Layout.problem (hw : Layout) (source : PulseProgram) : ResidentItineraries.Request :=
  ⟨{device := hw.device,source,initial := hw.initial,noRest := hw.noRest,trips := hw.trips,
    waypoints := hw.waypoints,residentSites := hw.residentSites,residentCount := hw.residentCount},
    hw.rules⟩

structure InputRow where
  text : String
  source : PulseProgram
  deriving FromJson

def parse (text : String) : Except String PulseProgram := do
  let (bundle,root) ← EndpointSemantics.sourceBundle text
  let stages ← compileFrontend bundle root
  return selectProgram stages.expanded

structure Row (hw : Layout) extends InputRow where
  graph : Branch
  parsed : parse text = .ok source
  built : ResidentItineraries.branch (hw.problem source) = .ok graph

def readRow (hw : Layout) (input : InputRow) : Except String (Row hw) := do
  unless input.source.qubits == hw.initial.length && input.source.bits == hw.bits do
    throw "feedback changes the installed quantum or classical register"
  match h : parse input.text with
  | .error msg => throw msg
  | .ok program =>
    if same : program = input.source then
      match checked : ResidentItineraries.branch (hw.problem input.source) with
      | .error msg => throw msg
      | .ok graph => return ⟨input,graph,same ▸ h,checked⟩
    else throw "placement itinerary differs from the QCCDCert source program"

def texts (m : Machine) (js : List Job) (owner : Nat) :=
  (LocalFeedback.keys (LocalFeedback.body m js owner)).sublists.map fun picks ↦
    LocalFeedback.render m js owner picks.contains

abbrev Covers (m : Machine) (js : List Job) (owner : Nat) {hw : Layout} (rows : List (Row hw)) :=
  (rows.map (·.text)).toFinset = (texts m js owner).toFinset ∧ (rows.map (·.text)).Nodup

private theorem covered {hw : Layout} {m js owner text} {rows : List (Row hw)} (h : Covers m js owner rows) :
    (∃ a, endpoint m (specialize js a) owner = text) ↔ ∃ r ∈ rows, r.text = text := by
  rw [LocalFeedback.exact_sources]
  have same := Finset.ext_iff.mp h.1 text
  simpa [texts] using same.symm

/-- The loadout supports the QCCDCert program of each joint herald and readout assignment
using at most the stated number of simultaneous shuttle packets on this module. -/
def Supports (m : Machine) (js : List Job) (owner : Nat) {hw : Layout} (rows : List (Row hw)) (p : Placement)
    (budget : Nat) :=
  ∀ a : Outcomes, ∃ r ∈ rows, r.text = endpoint m (specialize js a) owner ∧
    ∃ n ≤ budget, Runs r.graph p n

private theorem family_iff {p bs k} :
    (∃ ns n, Family p bs ns n ∧ n ≤ k) ↔ ∀ b ∈ bs, ∃ n ≤ k, Runs b p n := by
  induction bs with
  | nil => exact ⟨by simp,fun _ ↦ ⟨[],0,.nil,Nat.zero_le _⟩⟩
  | cons b bs ih =>
    constructor
    · rintro ⟨_,_,f,le⟩ c hc
      cases f with
      | cons x y =>
        rcases List.mem_cons.mp hc with rfl | mem
        · exact ⟨_,(le_max_left ..).trans le,x⟩
        · exact ih.mp ⟨_,_,y,(le_max_right ..).trans le⟩ c mem
    · intro all
      obtain ⟨n,hn,x⟩ := all b List.mem_cons_self
      obtain ⟨ns,k,hk,le⟩ := ih.mpr (fun c hc ↦ all c (List.mem_cons_of_mem _ hc))
      exact ⟨n::ns,_,.cons x hk,max_le hn le⟩

theorem supports_iff {hw : Layout} {m js owner p k} {rows : List (Row hw)} (h : Covers m js owner rows) :
    Supports m js owner rows p k ↔ ∃ ns n, Family p (rows.map Row.graph) ns n ∧ n ≤ k := by
  rw [family_iff]
  constructor
  · intro all _ mem
    obtain ⟨r,hr,rfl⟩ := List.mem_map.mp mem
    obtain ⟨a,eq⟩ := (covered h).mpr ⟨r,hr,rfl⟩
    obtain ⟨s,hs,tag,n,le,ok⟩ := all a
    have same : s = r := List.inj_on_of_nodup_map h.2 hs hr (tag.trans eq)
    exact ⟨n,le,same ▸ ok⟩
  · intro all a
    obtain ⟨r,hr,eq⟩ := (covered h).mp ⟨a,rfl⟩
    exact ⟨r,hr,eq,all _ (List.mem_map_of_mem hr)⟩

inductive Verdict (m : Machine) (js : List Job) (owner : Nat) {hw : Layout} (rows : List (Row hw)) where
  | routed (p : Placement) (ns : List Nat) (cost : Nat)
      (witness : Family p (rows.map Row.graph) ns cost)
      (allOutcomes : Supports m js owner rows p cost)
      (optimal : ∀ q k, Supports m js owner rows q k → cost ≤ k)
  | impossible (none : ∀ q k, ¬ Supports m js owner rows q k)

def compile (m : Machine) (js : List Job) (owner : Nat) {hw : Layout} (r : Row hw) (rs : List (Row hw))
    (h : Covers m js owner (r::rs)) : Verdict m js owner (r::rs) :=
  match ResidentItineraries.minimax r.graph (rs.map Row.graph) with
  | .best (p,ns) cost ok least => .routed p ns cost ok
      ((supports_iff h).mpr ⟨ns,cost,ok,Nat.le_refl _⟩) (by
        intro q k support
        obtain ⟨plans,n,f,le⟩ := (supports_iff h).mp support
        exact (least (q,plans) n f).trans le)
  | .impossible no => .impossible (by
      intro q k support
      obtain ⟨ns,n,f,_⟩ := (supports_iff h).mp support
      exact no (q,ns) n f)

structure Request where
  machine : Machine
  jobs : List Job
  owner : Nat
  layout : Layout
  variants : List InputRow
  deriving FromJson

def solve (req : Request) : Except String Json := do
  let r :: rs ← req.variants.mapM (readRow req.layout) | throw "empty resident feedback family"
  unless req.owner ∈ EndpointProjection.modules req.machine req.jobs do throw "inactive module"
  if h : Covers req.machine req.jobs req.owner (r::rs) then
    let info := [("theorem",toJson (toString ``compile)),("placements",toJson r.graph.starts.length)]
    match compile req.machine req.jobs req.owner r rs h with
    | .impossible _ => return Json.mkObj (("status","unreachable")::info)
    | .routed p ns k _ _ _ => return Json.mkObj (info ++ [("status",toJson "routed"),
        ("initial",toJson p),("branchEvents",toJson ns),("worstEvents",toJson k)])
  else throw "placement family differs from the distributed feedback sources"

end QCCD.Distributed.ResidentFeedback

open Lean QCCD.Distributed.ResidentFeedback in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RESIDENT_FEEDBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
