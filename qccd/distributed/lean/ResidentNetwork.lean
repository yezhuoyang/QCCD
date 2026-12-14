import ResidentRouting

namespace QCCD.Distributed.ResidentNetwork

open Lean Dynamic EndpointRouteSearch ResidentRouting

structure Observed where
  owner : Nat
  problem : Problem
  initial : Placement
  groups : List (List Move)
  deriving FromJson

def moves (row : Observed) := (row.groups.map List.length).sum

private theorem partition_count (xs : List Action) :
    ((partition xs).1.map List.length).sum + (partition xs).2.length = xs.countP Action.shuttle := by
  induction xs with
  | nil => rfl
  | cons a xs ih =>
    cases eq : partition xs with
    | mk gs tail =>
      cases a <;> cases gs <;> simp [partition,eq,Action.shuttle] at ih ⊢ <;> omega

/-- A competing module route may start at any admissible resident assignment. -/
def Feasible (p : Problem) (ss : List Stage) (cost : Nat) :=
  ∃ start ∈ origins p, ∃ rev pos,
    PlacementSearch.Run (next p.toRequest) (ss,start) rev ([],pos) ∧
    rev.countP Action.shuttle = cost

structure Certified where
  observed : Observed
  stages : List Stage
  itinerary : EndpointRouteSearch.stages observed.problem.toRequest = .ok stages
  rev : List Action
  originAllowed : observed.initial ∈ origins observed.problem
  execution : ∃ pos, PlacementSearch.Run (next observed.problem.toRequest)
    (stages,observed.initial) rev ([],pos)
  native : Dynamic.Routed observed.problem.device observed.problem.source observed.initial
    observed.problem.source.code
  code : native.code = rev.reverse.flatMap Action.native
  encoded : partition rev.reverse = (observed.groups,[])
  least : ∀ c, Feasible observed.problem stages c → moves observed ≤ c

theorem Certified.attained (row : Certified) :
    Feasible row.observed.problem row.stages (moves row.observed) := by
  obtain ⟨pos,run⟩ := row.execution
  refine ⟨_,row.originAllowed,_,pos,run,?_⟩
  simpa [moves,row.encoded] using (partition_count row.rev.reverse).symm

def admit (row : Observed) : Except String Certified := do
  let p := row.problem
  let r := p.toRequest
  unless p.residentCount ≤ r.source.qubits && p.residentSites.Nodup &&
      r.trips.all (fun t ↦ p.residentCount ≤ t.ion) do throw "invalid placement registers"
  let ⟨ss,itinerary⟩ ← show Except String {ss // EndpointRouteSearch.stages r = .ok ss} from
    match EndpointRouteSearch.stages r with
    | .ok ss => .ok ⟨ss,rfl⟩
    | .error msg => .error msg
  let ⟨src⟩ ← show Except String (PLift (pending r ss = r.source.code)) from
    if h : pending r ss = r.source.code then .ok ⟨h⟩ else .error "itinerary differs from source"
  have fits (pos) (h : pos ∈ origins p) : Fits r pos := by
    have legal := (mem_origins.mp h).2
    simp only [legalStart,Bool.and_eq_true,decide_eq_true_eq] at legal
    exact legal.1.1
  match ResidentRouting.route r ss (origins p) fits src with
  | .unreachable _ => throw "module has no feasible endpoint route"
  | .routed initial rev allowed trace native code best =>
    if hi : initial = row.initial then
      if hg : partition rev.reverse = (row.groups,[]) then
        have cost : moves row = rev.countP Action.shuttle := by
          simpa [moves,hg] using partition_count rev.reverse
        return (by
          subst initial
          refine ⟨row,ss,itinerary,rev,allowed,trace,native,code,hg,?_⟩
          rintro c ⟨p',hp,xs,pos,run,rfl⟩
          exact cost ▸ best hp run)
      else throw "executed transports differ from the selected endpoint route"
    else throw "executed initial placement differs from the selected endpoint route"

def Joint (rows : List Certified) (costs : List Nat) :=
  List.Forall₂ (fun row c ↦ Feasible row.observed.problem row.stages c) rows costs

/-- For any number of modules, the observed total is attained. Every other family of
admissible routes for the same local programs and port assignments costs at least as much.
Any additional shared-clock constraint only restricts that family of competitors. -/
theorem total_minimum (rows : List Certified) :
    Joint rows (rows.map (moves ·.observed)) ∧
    ∀ costs, Joint rows costs → (rows.map (moves ·.observed)).sum ≤ costs.sum := by
  induction rows with
  | nil => exact ⟨.nil,fun _ h ↦ by cases h; exact le_rfl⟩
  | cons row rows ih =>
    refine ⟨.cons row.attained ih.1,?_⟩
    intro costs feasible
    cases feasible with
    | cons head tail => exact Nat.add_le_add (row.least _ head) (ih.2 _ tail)

def verify (observed : List Observed) : Except String Json := do
  unless (observed.map Observed.owner).Nodup do throw "duplicate endpoint"
  let rows ← observed.mapM admit
  let costs := rows.map (moves ·.observed)
  return Json.mkObj [("modules",toJson (rows.map (·.observed.owner))),("moves",toJson costs),
    ("placements",toJson (rows.map fun row ↦ (origins row.observed.problem).length)),
    ("totalMoves",toJson costs.sum),("theorem",toJson (toString ``total_minimum))]

end QCCD.Distributed.ResidentNetwork

open Lean QCCD.Distributed.ResidentNetwork in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_RESIDENT_NETWORK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= verify)).compress
