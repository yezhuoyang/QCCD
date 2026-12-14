import ResidentRouting

namespace QCCD.Distributed.FeedbackPlacement

open Lean Dynamic EndpointRouteSearch ResidentRouting

structure Branch where
  problem : Problem
  stages : List Stage
  itinerary : EndpointRouteSearch.stages problem.toRequest = .ok stages
  source : pending problem.toRequest stages = problem.source.code

def readBranch (p : Problem) : Except String Branch := do
  unless p.residentCount ≤ p.source.qubits && p.residentSites.Nodup &&
      p.trips.all (fun t ↦ p.residentCount ≤ t.ion) do throw "invalid resident and work registers"
  match h : EndpointRouteSearch.stages p.toRequest with
  | .error msg => throw msg
  | .ok ss =>
    if e : pending p.toRequest ss = p.source.code then return ⟨p,ss,h,e⟩
    else throw "itinerary differs from source"

inductive Opt {α : Type} (P : α → Nat → Prop) where
  | best (plan : α) (cost : Nat) (attained : P plan cost)
      (least : ∀ x n, P x n → cost ≤ n)
  | impossible (absent : ∀ x n, ¬ P x n)

abbrev Script := List Action

def Executes (b : Branch) (p : Placement) (xs : Script) (n : Nat) :=
  p ∈ origins b.problem ∧ (∃ dest, PlacementSearch.Run (next b.problem.toRequest)
    (b.stages,p) xs ([],dest)) ∧ xs.countP Action.shuttle = n

theorem Executes.native {b p xs n} (h : Executes b p xs n) :
    ∃ native : Dynamic.Routed b.problem.device b.problem.source p b.problem.source.code,
      native.code = xs.reverse.flatMap Action.native := by
  obtain ⟨_,⟨dest,trace⟩,_⟩ := h
  obtain ⟨core,_,projection⟩ := run_sound trace
  obtain ⟨_,noIdle,scalar⟩ := accounting trace
  simp [pending] at projection
  exact ⟨⟨_,core,projection.trans b.source,noIdle,scalar⟩,rfl⟩

private def one (b : Branch) (p : Placement) : Opt (Executes b p) := by
  by_cases allowed : p ∈ origins b.problem
  · have legal := (mem_origins.mp allowed).2
    simp only [legalStart,Bool.and_eq_true,decide_eq_true_eq] at legal
    let r := b.problem.toRequest
    have fits : ∀ x ∈ [p], Fits r x := by simpa using legal.1.1
    match ResidentRouting.route r b.stages [p] fits b.source with
    | .unreachable no =>
      exact .impossible fun _ _ ⟨_,⟨_,trace⟩,_⟩ ↦ no (by simp) trace
    | .routed pos xs mem trace _ _ least =>
      obtain rfl : pos = p := by simpa using mem
      exact .best xs _ ⟨allowed,trace,rfl⟩ (fun _ _ ⟨_,⟨_,run⟩,eq⟩ ↦ eq ▸ least (by simp) run)
  · exact .impossible fun _ _ h ↦ allowed h.1

/-- A common physical initial placement and one possible execution for each feedback program.
The cost is the largest number of shuttles on any branch. -/
inductive Family (p : Placement) : List Branch → List Script → Nat → Prop where
  | nil : Family p [] [] 0
  | cons : Executes b p xs n → Family p bs plans m →
      Family p (b :: bs) (xs :: plans) (max n m)

private def family (p : Placement) : (bs : List Branch) → Opt (Family p bs)
  | [] => .best [] 0 .nil (fun _ _ _ ↦ Nat.zero_le _)
  | b :: bs =>
    match one b p with
    | .impossible no => .impossible fun _ _ h ↦ by cases h with | cons x _ => exact no _ _ x
    | .best x n hx lower =>
      match family p bs with
      | .impossible no => .impossible fun _ _ h ↦ by cases h with | cons _ y => exact no _ _ y
      | .best ys m hy rest =>
        .best (x :: ys) (max n m) (.cons hx hy) (by
          intro _ _ h
          cases h with
          | cons a b => exact max_le_max (lower _ _ a) (rest _ _ b))

abbrev Plan := Placement × List Script

private def place (bs : List Branch) (ps : List Placement) :
    Opt (fun (plan : Plan) cost ↦ plan.1 ∈ ps ∧ Family plan.1 bs plan.2 cost) :=
  match ps with
  | [] => .impossible fun _ _ h ↦ by simpa using h.1
  | p :: rest => by
    let more := place bs rest
    cases h : family p bs with
    | impossible no =>
      cases more with
      | impossible absent =>
        exact .impossible fun plan n ⟨hp,ok⟩ ↦ (List.mem_cons.mp hp).elim
          (fun e ↦ no _ _ (e ▸ ok)) (fun mem ↦ absent plan n ⟨mem,ok⟩)
      | best plan n ok least =>
        exact .best plan n ⟨List.mem_cons_of_mem _ ok.1,ok.2⟩ (fun x c ⟨hp,hx⟩ ↦
          (List.mem_cons.mp hp).elim (fun e ↦ (no _ _ (e ▸ hx)).elim)
            (fun mem ↦ least x c ⟨mem,hx⟩))
    | best scripts n ok least =>
      cases more with
      | impossible absent =>
        exact .best (p,scripts) n ⟨by simp,ok⟩ (fun x c ⟨hp,hx⟩ ↦ (List.mem_cons.mp hp).elim
          (fun e ↦ least _ _ (e ▸ hx)) (fun mem ↦ (absent x c ⟨mem,hx⟩).elim))
      | best plan m hy lower =>
        by_cases cheaper : n ≤ m
        · exact .best (p,scripts) n ⟨by simp,ok⟩ (fun x c ⟨hp,hx⟩ ↦ (List.mem_cons.mp hp).elim
            (fun e ↦ least _ _ (e ▸ hx)) (fun mem ↦ cheaper.trans (lower x c ⟨mem,hx⟩)))
        · exact .best plan m ⟨List.mem_cons_of_mem _ hy.1,hy.2⟩ (fun x c ⟨hp,hx⟩ ↦
            (List.mem_cons.mp hp).elim (fun e ↦ (Nat.le_of_not_ge cheaper).trans (least _ _ (e ▸ hx)))
              (fun mem ↦ lower x c ⟨mem,hx⟩))

/-- Synthesize a common start before feedback, minimizing worst-case shuttling across every
legal start and family of branch routes, or prove there is no common start. -/
def minimax (b : Branch) (bs : List Branch) :
    Opt (fun (plan : Plan) n ↦ Family plan.1 (b :: bs) plan.2 n) := by
  have eligible {x : Plan} {c} (h : Family x.1 (b :: bs) x.2 c) : x.1 ∈ origins b.problem := by
    obtain ⟨p,scripts⟩ := x
    cases h with | cons head _ => exact head.1
  cases place (b :: bs) (origins b.problem) with
  | impossible no => exact .impossible fun x c h ↦ no x c ⟨eligible h,h⟩
  | best x c ok least => exact .best x c ok.2 (fun y n h ↦ least y n ⟨eligible h,h⟩)

def solve (problems : List Problem) : Except String Json := do
  let b :: bs ← problems.mapM readBranch | throw "empty module feedback family"
  let name := toJson (toString ``minimax)
  match minimax b bs with
  | .impossible _ => return Json.mkObj [("status","unreachable"),("theorem",name)]
  | .best (initial,scripts) cost _ _ =>
    let plans ← scripts.mapM fun rev ↦ do
      let (groups,tail) := partition rev.reverse
      unless tail.isEmpty do throw "transport after final token"
      return Json.mkObj [("groups",toJson groups),("moves",toJson (rev.countP Action.shuttle))]
    return Json.mkObj [("status","routed"),("initial",toJson initial),("worstMoves",toJson cost),
      ("branches",toJson plans),("theorem",name)]

end QCCD.Distributed.FeedbackPlacement

open Lean QCCD.Distributed.FeedbackPlacement in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_FEEDBACK_PLACEMENT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= solve)).compress
