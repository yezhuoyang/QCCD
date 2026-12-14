import ControllerCommands
import PolicyComparison

/-! Bind hardware selection to the scheduler used by the verified native controller. -/
namespace QCCD.Distributed.ControllerClock

open Lean Dynamic.Parallel RetryClock PolicyComparison

def resource : ControllerCommands.Resource → NativeClock.Resource
  | .inl lock => .physical lock
  | .inr (p,c) => .edge p c

private theorem injective : Function.Injective resource := by
  intro a b h
  cases a <;> cases b <;> simp_all [resource]
  exact Prod.ext h.1 h.2

def translate (job : Nat → Nat) (c : Command ControllerCommands.Resource) :
    Command NativeClock.Resource :=
  ⟨⟨c.base.resources.map resource,c.base.duration,c.base.global⟩,c.factory.map job,c.done⟩

private structure SameState (s : State ControllerCommands.Resource)
    (t : State NativeClock.Resource) : Prop where
  floor : t.floor = s.floor
  horizon : t.horizon = s.horizon
  avail : ∀ r, get t.avail (resource r) = get s.avail r

private theorem ready_eq {s t} (h : SameState s t) (rs : List ControllerCommands.Resource) :
    ready t (rs.map resource) = ready s rs := by
  induction rs with
  | nil => exact h.floor
  | cons r rs ih => simp only [List.map_cons,ready,h.avail,ih]

private theorem step_eq {s t} (h : SameState s t) (e : Event ControllerCommands.Resource) :
    let f : Event NativeClock.Resource := ⟨e.resources.map resource,e.duration,e.global⟩
    (step t f).1 = (step s e).1 ∧ SameState (step s e).2 (step t f).2 := by
  dsimp only
  cases flag : e.global <;> simp [step,flag,ready_eq h,h.horizon]
  · refine ⟨h.floor,rfl,fun r ↦ ?_⟩
    have mem : resource r ∈ e.resources.map resource ↔ r ∈ e.resources := by
      constructor
      · intro hr
        obtain ⟨x,hx,same⟩ := List.mem_map.mp hr
        exact injective same ▸ hx
      · exact List.mem_map_of_mem
    simp only [get_occupy,h.avail]
    split_ifs <;> first | rfl | solve_by_elim [mem.mp,mem.mpr]
  · exact ⟨rfl,rfl,h.avail⟩

private theorem completion_eq (job d : Nat → Nat) (m : Bool)
    (cs : List (Command ControllerCommands.Resource)) {s t} (h : SameState s t) :
    DurationComparison.completion m (cs.map (translate job))
        (run t ((cs.map (translate job)).map (timed d))) =
      DurationComparison.completion m cs (run s (cs.map (timed (d ∘ job)))) := by
  induction cs generalizing s t with
  | nil => rfl
  | cons c cs ih =>
    let e := timed (d ∘ job) c
    let f : Event NativeClock.Resource := ⟨e.resources.map resource,e.duration,e.global⟩
    have move : timed d (translate job c) = f := by
      cases hf : c.factory <;> simp [translate,timed,f,e,hf]
    obtain ⟨start,tail⟩ := step_eq h e
    simp only [List.map_cons,run,DurationComparison.completion,move]
    rw [ih tail]
    change max (if m || c.done then (step t f).1 + e.duration else 0) _ = _
    rw [show (step t f).1 = (step s e).1 from start]

/-- Any global outcome extending the native observations gives the native completion time
    under any vector of shared Bell durations, for either completion objective. -/
theorem native_elapsed (p : Policy m) (actual a : Outcome) (job d : Nat → Nat)
    (code : List (Command ControllerCommands.Resource))
    (bound : (p.run actual).code = code.map (translate job))
    (observed : ∀ k ∈ p.keys, a k = actual k) :
    elapsed p a d = DurationComparison.physical m code
      (d ∘ job) := by
  unfold elapsed
  rw [p.depends a actual observed,bound]
  exact completion_eq job d m _ ⟨rfl,rfl,fun _ ↦ rfl⟩

structure Installed (p : Policy m) where
  actual : Outcome
  job : Nat → Nat
  code : List (Command ControllerCommands.Resource)
  bound : (p.run actual).code = code.map (translate job)

/-- The selected policy's upper bound holds on the two installed machines, including
    branches observing different subsets of the same global feedback assignment. -/
theorem selected_native_delay {box : DurationComparison.Box} {options : List (Policy m)}
    (s : Selection box options) (other : Policy m) (member : other ∈ options)
    (left : Installed s.chosen) (right : Installed other) (a : Outcome) (d : Nat → Nat)
    (inside : DurationComparison.Inside box d)
    (lhs : ∀ k ∈ s.chosen.keys, a k = left.actual k)
    (rhs : ∀ k ∈ other.keys, a k = right.actual k) :
    DurationComparison.physical m left.code (d ∘ left.job) -
      DurationComparison.physical m right.code (d ∘ right.job) ≤ s.delay := by
  rw [← native_elapsed _ _ a _ d _ left.bound lhs,← native_elapsed _ _ a _ d _ right.bound rhs]
  exact s.upper other member a d inside

private theorem observations_of_rank {a b : Outcome} (ks : List Nat)
    (same : rank a ks = rank b ks) : ∀ k ∈ ks, a k = b k := by
  induction ks with
  | nil => simp
  | cons k ks ih =>
    have lo := rank_lt a ks
    have hi := rank_lt b ks
    simp only [rank] at same
    have head : a k = b k := by
      cases ha : a k <;> cases hb : b k <;> simp_all
      all_goals omega
    rw [head] at same
    have tail := ih (Nat.add_left_cancel same)
    intro x hx
    rcases List.mem_cons.mp hx with rfl | later
    · exact head
    · exact tail x later

structure Family (p : Policy m) where
  rows : Array (Installed p)
  full : rows.size = 2^p.keys.length
  ranked : ∀ i : Fin rows.size, rank rows[i].actual p.keys = i.val

def Family.active {p : Policy m} (f : Family p) (a : Outcome) : Installed p :=
  f.rows[rank a p.keys]'(f.full.symm ▸ rank_lt a p.keys)

private theorem Family.matches {p : Policy m} (f : Family p) (a : Outcome) :
    ∀ k ∈ p.keys, a k = (f.active a).actual k :=
  observations_of_rank _ (f.ranked ⟨rank a p.keys,f.full.symm ▸ rank_lt a p.keys⟩).symm

def Family.cost {p : Policy m} (f : Family p) (a : Outcome) (d : Nat → Nat) :=
  let row := f.active a
  DurationComparison.physical m row.code (d ∘ row.job)

theorem Family.cost_exact {p : Policy m} (f : Family p) (a : Outcome) (d : Nat → Nat) :
    elapsed p a d = f.cost a d :=
  native_elapsed _ _ _ _ _ _ (f.active a).bound (f.matches a)

/-- No caller has to select or hypothesize a matching native branch. -/
theorem installed_bound {box : DurationComparison.Box} {options : List (Policy m)}
    (s : Selection box options) (other : Policy m) (member : other ∈ options)
    (left : Family s.chosen) (right : Family other) (a : Outcome) (d : Nat → Nat)
    (inside : DurationComparison.Inside box d) :
    left.cost a d - right.cost a d ≤ s.delay :=
  selected_native_delay s other member _ _ a d inside (left.matches a) (right.matches a)

theorem installed_minimax {box : DurationComparison.Box} {options : List (Policy m)}
    (s : Selection box options) (machines : ∀ p ∈ options, Family p)
    (p : Policy m) (hp : p ∈ options) (k : Nat)
    (bound : ∀ q hq a d, DurationComparison.Inside box d →
      (machines p hp).cost a d - (machines q hq).cost a d ≤ k) : s.delay ≤ k := by
  apply s.least p hp
  intro q hq a d inside
  rw [(machines p hp).cost_exact,(machines q hq).cost_exact]
  exact bound q hq a d inside

private instance : DecidableEq (Event NativeClock.Resource) :=
  fun ⟨a,b,c⟩ ⟨x,y,z⟩ ↦ decidable_of_iff (a = x ∧ b = y ∧ c = z) (by simp)

private instance : DecidableEq (Command NativeClock.Resource) :=
  fun ⟨a,b,c⟩ ⟨x,y,z⟩ ↦ decidable_of_iff (a = x ∧ b = y ∧ c = z) (by simp)

def checkBranch (p : Policy m) (localIds shared : List Nat)
    (branch : ControllerCommands.Branch) : Except String (Installed p) := do
  unless branch.observations.map Prod.fst = localIds do throw "different native request register"
  let pairs := localIds.zip shared
  let job := fun i ↦ (pairs.lookup i).getD i
  let signals := (branch.observations.zip shared).flatMap fun ((_,h,a,b),j) ↦
    [(3*j,h),(3*j+1,a),(3*j+2,b)]
  let actual := fun k ↦ (signals.lookup k).getD false
  unless signals.map Prod.fst = p.keys do throw "different shared observation register"
  let code := branch.commands.map ControllerCommands.Entry.native
  unless (code.filterMap Command.factory).mergeSort = localIds.mergeSort do
    throw "native commands omit or repeat a Bell request"
  if bound : (p.run actual).code = code.map (translate job) then
    return ⟨actual,job,code,bound⟩
  throw "comparison clock differs from the installed controller"

def checkFamily (p : Policy m) (localIds shared : List Nat) (traces : List ControllerCommands.Branch) :
    Except String (Family p) := do
  let rows := (← traces.mapM (checkBranch p localIds shared)).toArray
  if full : rows.size = 2^p.keys.length then
    if ranked : ∀ i : Fin rows.size, rank rows[i].actual p.keys = i.val then
      return ⟨rows,full,ranked⟩
    throw "native feedback outcomes do not match the policy row order"
  throw "incomplete native outcome family"

def verify (doc : Json) : Except String Json := do
  let input ← doc.getObjValAs? Input "policy"
  let traces ← doc.getObjValAs? (List ControllerCommands.Branch) "traces"
  let localIds ← doc.getObjValAs? (List Nat) "localJobs"
  let ids ← doc.getObjValAs? (List Nat) "ids"
  let index ← doc.getObjValAs? Nat "index"
  unless localIds.Nodup && localIds.length = input.jobs.length &&
      traces.length = 2^(3*localIds.length) do throw "incomplete native outcome family"
  for m in [false,true] do
    let p ← readPolicy m ids index input
    let _ ← checkFamily p localIds input.jobs traces
  return Json.mkObj [("theorem",toJson (toString ``native_elapsed)),
    ("boundTheorem",toJson (toString ``installed_bound)),
    ("optimalityTheorem",toJson (toString ``installed_minimax)),
    ("branches",toJson traces.length),("jobs",toJson (localIds.zip input.jobs))]

end QCCD.Distributed.ControllerClock

open Lean QCCD.Distributed.ControllerClock in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CONTROLLER_CLOCK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress
