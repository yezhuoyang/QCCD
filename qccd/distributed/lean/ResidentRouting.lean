import EndpointRouteSearch

namespace QCCD.Distributed.ResidentRouting

open Lean Dynamic EndpointRouteSearch
open PlacementSearch (Run)

/-- Ordered choices of distinct sites for labelled resident ions. Generate only the requested
prefix, even when the machine supplies many additional seats. -/
def seats (available : List Nat) : Nat → List Placement
  | 0 => [[]]
  | n+1 => available.flatMap fun site ↦
      (seats (available.filter (· != site)) n).map (site :: ·)
termination_by n => n

theorem mem_seats {available : List Nat} {n : Nat} {xs : Placement} :
    xs ∈ seats available n ↔ xs.length = n ∧ xs.Nodup ∧ xs ⊆ available := by
  induction n generalizing xs available with
  | zero => cases xs <;> simp [seats]
  | succ n ih =>
    cases xs with
    | nil => simp [seats]
    | cons x xs =>
      simp only [seats,List.mem_flatMap,List.mem_map,List.cons.injEq,
        List.length_cons,Nat.add_left_inj,List.nodup_cons,List.cons_subset]
      constructor
      · rintro ⟨s,hs,ys,hy,rfl,rfl⟩
        obtain ⟨len,nd,sub⟩ := ih.mp hy
        exact ⟨len,⟨fun mem ↦ by simpa using (List.mem_filter.mp (sub mem)).2,nd⟩,hs,
          fun _ mem ↦ (List.mem_filter.mp (sub mem)).1⟩
      · rintro ⟨len,⟨fresh,nd⟩,hx,sub⟩
        refine ⟨x,hx,xs,ih.mpr ⟨len,nd,?_⟩,rfl,rfl⟩
        intro s hs
        exact List.mem_filter.mpr ⟨sub hs,by simpa using (fun h : s = x ↦ fresh (h ▸ hs))⟩

abbrev Label := Sum Placement Action

/-- One root edge chooses the initial placement. All subsequent layers share a visited set
across origins, so reaching the same pending stages and placement costs one expansion. -/
def edges (r : Request) (ss : List Stage) (origins : List Placement) :
    Option State → List (Label × Option State)
  | none => origins.map fun p ↦ (.inl p,some (ss,p))
  | some s => (next r s).map fun (a,t) ↦ (.inr a,some t)

private def origin : List Label → Placement
  | [] => []
  | .inl p :: _ => p
  | .inr _ :: xs => origin xs

private def steps (xs : List Label) := xs.filterMap Sum.getRight?

private def Decoded (r : Request) (ss : List Stage) (origins : List Placement)
    (xs : List Label) : Option State → Prop
    | none => xs = []
    | some s => origin xs ∈ origins ∧
        Run (next r) (ss,origin xs) (steps xs) s ∧ xs.length = (steps xs).length+1
private theorem decode {r ss origins xs t} (trace : Run (edges r ss origins) none xs t) :
    Decoded r ss origins xs t := by
  induction trace with
  | nil => rfl
  | @step xs s a t prev edge ih =>
    cases s with
    | none =>
      obtain ⟨p,hp,eq⟩ := List.mem_map.mp edge
      cases eq
      have empty : xs = [] := ih
      cases empty
      exact ⟨hp,.nil,rfl⟩
    | some s =>
      obtain ⟨⟨b,u⟩,hb,eq⟩ := List.mem_map.mp edge
      cases eq
      exact ⟨ih.1,.step ih.2.1 hb,congrArg (· + 1) ih.2.2⟩

private theorem encode {r ss origins p xs t} (hp : p ∈ origins)
    (trace : Run (next r) (ss,p) xs t) :
    Run (edges r ss origins) none (xs.map Sum.inr ++ [.inl p]) (some t) := by
  induction trace with
  | nil => exact .step .nil (List.mem_map.mpr ⟨p,hp,rfl⟩)
  | step prev edge ih => exact .step ih (List.mem_map.mpr ⟨_,edge,rfl⟩)

inductive Outcome (r : Request) (ss : List Stage) (origins : List Placement) where
  | routed (initial : Placement) (rev : List Action) (eligible : initial ∈ origins)
      (execution : ∃ pos, Run (next r) (ss,initial) rev ([],pos))
      (native : Dynamic.Routed r.device r.source initial r.source.code)
      (code : native.code = rev.reverse.flatMap Action.native)
      (optimal : ∀ {p xs pos}, p ∈ origins → Run (next r) (ss,p) xs ([],pos) →
        rev.countP Action.shuttle ≤ xs.countP Action.shuttle)
  | unreachable (none : ∀ {p xs pos}, p ∈ origins → ¬ Run (next r) (ss,p) xs ([],pos))

/-- Minimize single-ion transports over every legal origin in one search. -/
def route (r : Request) (ss : List Stage) (origins : List Placement)
    (fits : ∀ p ∈ origins, Fits r p) (source : pending r ss = r.source.code) :
    Outcome r ss origins :=
  let goal : Option State → Bool := fun s ↦ s.any fun t ↦ t.1.isEmpty
  match PlacementSearch.search (edges r ss origins) none goal (stateBound r ss + 1) with
  | .found w done best => by
    have dec := decode w.legal
    cases dest : w.state with
    | none => simp [dest,goal] at done
    | some s =>
      rw [dest] at dec done
      have empty : s.1 = [] := List.isEmpty_iff.mp done
      obtain ⟨allowed,run,len⟩ := dec
      have fin : s = ([],s.2) := Prod.ext empty rfl
      obtain ⟨core,_,projection⟩ := run_sound run
      obtain ⟨cost,noIdle,scalar⟩ := accounting run
      rw [empty] at projection cost
      simp [pending] at projection
      refine .routed _ _ allowed ⟨_,fin ▸ run⟩ ⟨_,core,projection.trans source,noIdle,scalar⟩ rfl ?_
      intro p xs pos hp alternative
      have lower := best (encode hp alternative) rfl
      have other := (accounting alternative).1
      simp only [List.length_append,List.length_map,List.length_cons,List.length_nil] at lower
      simp only [List.length_nil,Nat.add_zero] at cost other
      omega
  | .impossible rejected => .unreachable fun hp trace ↦ Bool.noConfusion (rejected (encode hp trace))
  | .limit _ many => False.elim (by
      obtain ⟨seen,large,reached⟩ := many
      let pool := (stateSpace r ss).image some
      have sub : seen ⊆ insert none pool := by
        intro s hs
        obtain ⟨xs,tr⟩ := reached s hs
        cases s with
        | none => simp
        | some t =>
          obtain ⟨hp,run,_⟩ := decode tr
          exact Finset.mem_insert_of_mem (Finset.mem_image.mpr
            ⟨t,stateSpace_mem (fits _ hp) run,rfl⟩)
      have bound := (Finset.card_le_card sub).trans (Finset.card_insert_le ..)
      have card : pool.card ≤ stateBound r ss :=
        Finset.card_image_le.trans (stateSpace_bound r ss)
      omega)

structure Problem extends Request where
  residentSites : List Nat
  residentCount : Nat
  deriving FromJson

def legalStart (r : Request) (p : Placement) : Bool :=
  decide (Fits r p) && p.all (fun s ↦ !r.noRest.contains s) &&
    r.device.base.geometry.sites.zipIdx.all (fun (s,i) ↦ p.count i ≤ s.capacity)

def workPorts (p : Problem) := p.initial.drop p.residentCount
def available (p : Problem) := p.residentSites.filter fun s ↦ !(workPorts p).contains s

def origins (p : Problem) :=
  ((seats (available p) p.residentCount).map (· ++ workPorts p)).filter (legalStart p.toRequest)

/-- Exactly the distinct declared seats, in every assignment to the labelled residents,
with the work ions fixed at their ports and the initial device capacity respected. -/
theorem mem_origins {p : Problem} {pos : Placement} :
    pos ∈ origins p ↔ (∃ data, data.length = p.residentCount ∧ data.Nodup ∧
      data ⊆ available p ∧ data ++ workPorts p = pos) ∧ legalStart p.toRequest pos = true := by
  simp only [origins,List.mem_filter,List.mem_map,mem_seats]
  grind

def solve (p : Problem) : Except String Json := do
  let r := p.toRequest
  unless p.residentCount ≤ r.source.qubits && p.residentSites.Nodup &&
      r.trips.all (fun t ↦ p.residentCount ≤ t.ion) do throw "invalid resident and work registers"
  let ss ← stages r
  let ⟨src⟩ ← show Except String (PLift (pending r ss = r.source.code)) from
    if h : pending r ss = r.source.code then .ok ⟨h⟩ else .error "itinerary differs from source"
  have fits (pos) (h : pos ∈ origins p) : Fits r pos := by
    have legal := (mem_origins.mp h).2
    simp only [legalStart,Bool.and_eq_true,decide_eq_true_eq] at legal
    exact legal.1.1
  let starts := origins p
  let info := [("theorem",toJson (toString ``route)),("placements",toJson starts.length)]
  match route r ss starts fits src with
  | .unreachable _ => return Json.mkObj (("status","unreachable") :: info)
  | .routed initial rev _ _ _ _ _ =>
    let (groups,tail) := partition rev.reverse
    unless tail.isEmpty do throw "route has transport after its final token"
    let plan := groups.map fun g ↦ g.map fun m ↦ [m]
    return Json.mkObj ([("status",toJson "routed"),("initial",toJson initial),("transports",toJson plan),
      ("moves",toJson (plan.map List.length).sum)] ++ info)

end QCCD.Distributed.ResidentRouting

open Lean QCCD.Distributed.ResidentRouting in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_RESIDENT_ROUTE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= solve)).compress
