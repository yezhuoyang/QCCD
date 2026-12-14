import RetryClock
import SymbolicClock
import Mathlib.Algebra.Order.BigOperators.Group.Finset
import Mathlib.Data.List.MinMax

/-! Exact paired timing comparisons on interval-bounded Bell service times. -/
namespace QCCD.Distributed.DurationComparison

open Dynamic.Parallel RetryClock SymbolicClock
variable {R : Type} [DecidableEq R]

/-- The latest data-ready tick, or the last tick of all instructions, in an actual execution. -/
def completion (allEvents : Bool) : List (Command R) → List (Event R × Nat) → Nat
  | c::cs, (e,t)::rs => max (if allEvents || c.done then t + e.duration else 0)
                             (completion allEvents cs rs)
  | _, _ => 0

def expression (allEvents : Bool) (a : Calendar R) : List (Command R) → Time
  | [] => zero
  | c::cs =>
    let (start,next) := tick a c
    let tail := expression allEvents next cs
    if allEvents || c.done then (start.advance c.base.duration c.factory).latest tail else tail

theorem expression_exact {d : Nat → Nat} {a : Calendar R} {s : State R} (h : Agrees d a s)
    (cs : List (Command R)) (m : Bool) :
    (expression m a cs).eval d = completion m cs (run s (cs.map (timed d))) := by
  induction cs generalizing a s with
  | nil => rfl
  | cons c cs ih =>
    simp only [expression,List.map_cons,run,completion]
    rw [← ih (tick_eval h c).2]
    split <;> simp_all [Time.latest_eval,Time.advance_eval,(tick_eval h c).1,timed]

def physical (m : Bool) (p : List (Command R)) (d : Nat → Nat) :=
  completion m p (run ⟨[],0,0⟩ (p.map (timed d)))

def metric (m : Bool) (p : List (Command R)) := expression m ⟨fun _ ↦ zero,zero,zero⟩ p

theorem metric_exact (m : Bool) (p : List (Command R)) (d : Nat → Nat) :
    (metric m p).eval d = physical m p d :=
  expression_exact (s := ⟨[],0,0⟩) (by simp [Agrees,zero,Time.eval,Term.eval,Dynamic.Parallel.get]) _ _

def leaves : Time → List Term
  | .path t => [t]
  | .join a b => leaves a ++ leaves b

theorem leaf_le (x : Time) {t : Term} (h : t ∈ leaves x) (d : Nat → Nat) : t.eval d ≤ x.eval d := by
  induction x with
  | path u =>
    obtain rfl : t = u := by simpa [leaves] using h
    exact Nat.le_refl _
  | join a b ha hb =>
    rcases List.mem_append.mp h with l | r
    · exact (ha l).trans (Nat.le_max_left ..)
    · exact (hb r).trans (Nat.le_max_right ..)

theorem attaining (x : Time) (d : Nat → Nat) : ∃ t ∈ leaves x, t.eval d = x.eval d := by
  induction x with
  | path t => exact ⟨t,by simp [leaves],rfl⟩
  | join a b ha hb =>
    by_cases h : a.eval d ≤ b.eval d
    · obtain ⟨t,ht,eq⟩ := hb
      exact ⟨t,List.mem_append_right _ ht,eq.trans (Nat.max_eq_right h).symm⟩
    · obtain ⟨t,ht,eq⟩ := ha
      exact ⟨t,List.mem_append_left _ ht,eq.trans (Nat.max_eq_left (by omega)).symm⟩

structure Box where
  low : Nat → Nat
  high : Nat → Nat

def Inside (b : Box) (d : Nat → Nat) := ∀ i, b.low i ≤ d i ∧ d i ≤ b.high i

def corner (b : Box) (t : Term) (i : Nat) := if i ∈ t.jobs then b.high i else b.low i

theorem corner_inside {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (t : Term) : Inside b (corner b t) := by
  intro i
  by_cases h : i ∈ t.jobs <;> simp [corner,h,ok]

private theorem sum_sites (xs : List Nat) (h : xs.Nodup) (f : Nat → Nat) :
    (xs.map f).sum = ∑ i ∈ xs.toFinset, f i := by
  induction xs with
  | nil => simp
  | cons a rest ih =>
    obtain ⟨fresh,tail⟩ := List.nodup_cons.mp h
    simp [Finset.sum_insert, fresh, ih tail]

/-- Raising the waits on a critical path benefits it at least as much as any competing
path. Each service time occurs at most once per path. -/
theorem corner_bound {b : Box} {d : Nat → Nat} (inside : Inside b d)
    (t u : Term) (ht : t.jobs.Nodup) (hu : u.jobs.Nodup) :
    t.eval d + u.eval (corner b t) ≤ t.eval (corner b t) + u.eval d := by
  let extra := fun i ↦ if i ∈ t.jobs then b.high i - d i else 0
  have own : ∀ i ∈ t.jobs.toFinset, corner b t i = d i + extra i := by
    intro i hi
    have mem := List.mem_toFinset.mp hi
    simp [corner,extra,mem,(inside i).2]
  have rest (i : Nat) : corner b t i ≤ d i + extra i := by
    by_cases h : i ∈ t.jobs
    · exact (own i (List.mem_toFinset.mpr h)).le
    · simpa [corner,extra,h] using (inside i).1
  have grows : ∑ i ∈ u.jobs.toFinset, extra i ≤ ∑ i ∈ t.jobs.toFinset, extra i := by
    calc
      _ = ∑ i ∈ u.jobs.toFinset ∩ t.jobs.toFinset, extra i := by
        symm
        apply Finset.sum_subset Finset.inter_subset_left
        intro i mem miss
        have : i ∉ t.jobs := fun yes ↦ miss (Finset.mem_inter.mpr ⟨mem,List.mem_toFinset.mpr yes⟩)
        simp [extra,this]
      _ ≤ _ := Finset.sum_le_sum_of_subset Finset.inter_subset_right
  have one := Finset.sum_congr rfl own
  have two := Finset.sum_le_sum (s := u.jobs.toFinset) (fun i _ ↦ rest i)
  simp only [Finset.sum_add_distrib] at one two
  simp only [Term.eval,sum_sites _ ht,sum_sites _ hu]
  rw [one]
  omega

def loss (b : Box) (x y : Time) (t : Term) := x.eval (corner b t) - y.eval (corner b t)

def worst (b : Box) (x y : Time) : Time → Term
  | .path t => t
  | .join l r =>
    let a := worst b x y l
    let c := worst b x y r
    if loss b x y a < loss b x y c then c else a

theorem worst_leaves (b : Box) (x y z : Time) {t : Term} (h : t ∈ leaves z) :
    loss b x y t ≤ loss b x y (worst b x y z) := by
  induction z with
  | path u =>
    obtain rfl : t = u := by simpa [leaves] using h
    exact Nat.le_refl _
  | join l r hl hr =>
    rcases List.mem_append.mp h with left | right
    · have := hl left; simp only [worst]; split <;> omega
    · have := hr right; simp only [worst]; split <;> omega

theorem largest_delay {b : Box} {x y : Time}
    (hx : ∀ t ∈ leaves x, t.jobs.Nodup) (hy : ∀ u ∈ leaves y, u.jobs.Nodup)
    {d : Nat → Nat} (inside : Inside b d) :
    x.eval d - y.eval d ≤ loss b x y (worst b x y x) := by
  obtain ⟨t,ht,tx⟩ := attaining x d
  obtain ⟨u,hu,uy⟩ := attaining y (corner b t)
  have bound := corner_bound inside t u (hx t ht) (hy u hu)
  have left := leaf_le x ht (corner b t)
  have right := leaf_le y hu d
  apply Nat.le_trans _ (worst_leaves b x y x ht)
  unfold loss
  omega

structure Profile (m : Bool) where
  index : Nat
  code : List (Command NativeClock.Resource)
  time : Time
  exactClock : time = metric m code
  simple : ∀ t ∈ leaves time, t.jobs.Nodup

def profile (m : Bool) (idx : Nat) (p : List (Command NativeClock.Resource)) :
    Except String (Profile m) :=
  let x := metric m p
  if h : ∀ t ∈ leaves x, t.jobs.Nodup then pure ⟨idx,p,x,rfl,h⟩
  else throw "a symbolic path repeats a Bell service request"

structure Comparison (b : Box) (p q : Profile m) where
  atTime : Nat → Nat
  admissible : Inside b atTime
  lhs : Nat
  rhs : Nat
  leftClock : lhs = physical m p.code atTime
  rightClock : rhs = physical m q.code atTime
  upper : ∀ d, Inside b d → physical m p.code d - physical m q.code d ≤ lhs - rhs

/-- Return an attainable, universally sharp upper bound on one design's additional delay. -/
def comparePlans {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (p q : Profile m) : Comparison b p q := by
  let w := worst b p.time q.time p.time
  let d := corner b w
  have eq (a : Profile m) (t) : a.time.eval t = physical m a.code t := a.exactClock ▸ metric_exact _ _ _
  exact ⟨d,corner_inside ok _,p.time.eval d,q.time.eval d,eq p _,eq q _,fun t ht ↦ by
    rw [← eq p,← eq q]
    exact largest_delay p.simple q.simple ht⟩

def Within (b : Box) (p : Profile m) (others : List (Profile m)) (k : Nat) :=
  ∀ q ∈ others, ∀ d, Inside b d → physical m p.code d - physical m q.code d ≤ k

structure Row (b : Box) (p : Profile m) (others : List (Profile m)) where
  delay : Nat
  witnesses : List Lean.Json
  bound : Within b p others delay
  least : ∀ k, Within b p others k → delay ≤ k

def row {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (ids : List Nat) (p : Profile m) :
    (others : List (Profile m)) → Row b p others
  | [] => ⟨0,[],by simp [Within],fun _ _ ↦ Nat.zero_le _⟩
  | q::qs => by
    let pair := comparePlans ok p q
    let tail := row ok ids p qs
    let witness := Lean.Json.mkObj [("against",Lean.toJson q.index),("leftNs",Lean.toJson pair.lhs),
      ("rightNs",Lean.toJson pair.rhs),("durations",Lean.toJson (ids.map fun j ↦ (j,pair.atTime j)))]
    exact ⟨max (pair.lhs - pair.rhs) tail.delay,witness :: tail.witnesses,by
      intro a ha d hd
      rcases List.mem_cons.mp ha with rfl | mem
      · exact (pair.upper d hd).trans (Nat.le_max_left ..)
      · exact (tail.bound a mem d hd).trans (Nat.le_max_right ..),by
      intro k h
      apply Nat.max_le.mpr
      constructor
      · rw [pair.leftClock,pair.rightClock]
        exact h q (by simp) _ pair.admissible
      · exact tail.least _ fun a ha ↦ h a (List.mem_cons_of_mem _ ha)⟩

structure Selection (b : Box) (options : List (Profile m)) where
  chosen : Profile m
  member : chosen ∈ options
  delay : Nat
  upper : Within b chosen options delay
  optimal : ∀ p ∈ options, ∀ k, Within b p options k → delay ≤ k
  rows : List Lean.Json

/-- Select a design before factory durations are known. No supplied competitor has a smaller
uniform delay relative to the fastest supplied design for the realized durations. -/
def select {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (ids : List Nat)
    (p : Profile m) (ps : List (Profile m)) : Selection b (p::ps) := by
  let options := p::ps
  let entry := fun q : Profile m ↦ (⟨q,row ok ids q options⟩ : (q : Profile m) × Row b q options)
  let rows := options.map entry
  let cost := fun r : (q : Profile m) × Row b q options ↦ r.2.delay
  match h : rows.argmin cost with
  | none => exact False.elim (by simpa [rows,options] using List.argmin_eq_none.mp h)
  | some best =>
    have winner : best ∈ rows.argmin cost := h
    refine ⟨best.1,?_,best.2.delay,best.2.bound,?_,rows.map (fun r ↦ Lean.Json.mkObj [
      ("design",Lean.toJson r.1.index),("maxDelayNs",Lean.toJson r.2.delay),("witnesses",Lean.toJson r.2.witnesses)])⟩
    · obtain ⟨q,hq,eq⟩ := List.mem_map.mp (List.argmin_mem winner)
      exact eq ▸ hq
    · intro a ha k bound
      exact (List.le_of_mem_argmin (List.mem_map_of_mem (f := entry) ha) winner).trans ((entry a).2.least k bound)

structure Interval where
  job : Nat
  low : Nat
  high : Nat
  deriving Lean.FromJson

def solve (j : Lean.Json) : Except String Lean.Json := do
  let raw ← j.getObjValAs? (List (List RetryClock.Step)) "plans"
  let plans ← raw.mapM RetryClock.planOf
  let intervals ← j.getObjValAs? (List Interval) "intervals"
  let ids := intervals.map Interval.job
  unless ids.Nodup && intervals.all (fun r ↦ 0 < r.low && r.low ≤ r.high) do
    throw "invalid or duplicate Bell service interval"
  for plan in plans do
    let jobs := plan.filterMap Command.factory
    unless jobs.Nodup && jobs.all ids.contains do
      throw "physical clock and service intervals disagree on Bell requests"
  unless ids.all (fun i ↦ plans.any (fun p ↦ (p.filterMap Command.factory).contains i)) do
    throw "service interval is unused by every design"
  let lookup := fun i ↦ intervals.find? (fun v ↦ v.job == i)
  let lo := fun i ↦ ((lookup i).map Interval.low).getD 1
  let hi := fun i ↦ max (lo i) (((lookup i).map Interval.high).getD 1)
  let b : Box := ⟨lo,hi⟩
  have ok : ∀ i, b.low i ≤ b.high i := fun _ ↦ Nat.le_max_left ..
  let compareMetric := fun m ↦ do
    let p::ps ← plans.zipIdx.mapM (fun (code,idx) ↦ profile m idx code) | throw "empty design set"
    let result := select ok ids p ps
    pure (Lean.Json.mkObj [("selected",Lean.toJson result.chosen.index),("maxDelayNs",Lean.toJson result.delay),
      ("rows",Lean.toJson result.rows)])
  return Lean.Json.mkObj [("theorem",Lean.toJson (toString ``select)),
    ("dataReady",← compareMetric false),("allReturned",← compareMetric true)]

end QCCD.Distributed.DurationComparison

open Lean QCCD.Distributed.DurationComparison in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_DURATION_COMPARISON" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind solve)).compress
