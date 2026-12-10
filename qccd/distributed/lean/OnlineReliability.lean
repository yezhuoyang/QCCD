import OnlineCore
import OpticalRetry
import Mathlib.Algebra.BigOperators.Ring.Finset

/-! Completion and first exhaustion on a FIFO controller with asynchronous Bell factories. -/
namespace QCCD.Distributed.OnlineReliability

open Lean

structure Cmd where
  key : String
  kind : String
  parents : List String
  locks : List String
  ns : Nat := 0
  deriving FromJson

structure Calendar where
  now : Nat := 0
  finish : Std.HashMap String Nat := ∅
  free : Std.HashMap String Nat := ∅
  cut : Option Nat := none

abbrev Duration := String → Nat
abbrev Failed := String → Bool
abbrev Receive := String → Nat → Bool

def issue (d : Duration) (bad : Failed) (s : Calendar) (c : Cmd) : Calendar :=
  let release := fun (m : Std.HashMap String Nat) (ks : List String) ↦
    ks.foldl (fun t k ↦ max t (m.getD k 0)) s.now
  let t := max (release s.finish c.parents) (release s.free c.locks)
  let factory := c.kind == "factory"
  let e := t + (if factory then d c.key else c.ns)
  { s with
    finish := s.finish.insert c.key e
    free := c.locks.foldl (fun m k ↦ m.insert k e) s.free
    cut := if factory && bad c.key then some (min (s.cut.getD e) e) else s.cut }

def factories (cs : List Cmd) : Finset String :=
  ((cs.filter (fun c ↦ c.kind == "factory")).map Cmd.key).toFinset

private theorem issued_ok (cs : List Cmd) (d : Duration) (bad : Failed) (s : Calendar) :
    (cs.foldl (issue d bad) s).cut = none ↔ s.cut = none ∧ ∀ k ∈ factories cs, bad k = false := by
  induction cs generalizing s with
  | nil => simp [factories]
  | cons c cs ih =>
    rw [List.foldl_cons,ih]
    by_cases f : c.kind = "factory"
    · have ks : factories (c :: cs) = insert c.key (factories cs) := by simp [factories, f]
      rw [ks, Finset.forall_mem_insert]
      cases h : bad c.key <;> simp [issue, f, h]
    · have ks : factories (c :: cs) = factories cs := by simp [factories, f]
      rw [ks]
      simp [issue, f]

inductive Program where
  | halt (cs : List Cmd)
  | wait (cs : List Cmd) (key : String) (zero one : Program)

/-- A watch can return while another posted factory is failing later. At a tie the failure
wins, and at a terminal stage any outstanding exhaustion still stops the run. -/
def run (d : Duration) (bad : Failed) (bit : Receive) : Program → Calendar → Option Nat
  | .halt cs, s => (cs.foldl (issue d bad) s).cut
  | .wait cs key zero one, s =>
    let post := cs.foldl (issue d bad) s
    let now := max post.now (post.finish.getD key 0)
    if post.cut.any (· ≤ now) then post.cut
    else if bit key now then run d bad bit one {post with now}
    else run d bad bit zero {post with now}

inductive Covers : Program → Finset String → Prop where
  | halt (cs) : Covers (.halt cs) (factories cs)
  | wait {zero one rest} (cs key) (left : Covers zero rest) (right : Covers one rest) :
      Covers (.wait cs key zero one) (factories cs ∪ rest)

/-- Arbitrary factory durations and time-dependent replies give the same completion
criterion for a controller whose two continuations cover the remaining source requests. -/
theorem completion_iff {p keys} (cover : Covers p keys) (d : Duration) (bad : Failed)
    (bit : Receive) (s : Calendar) :
    run d bad bit p s = none ↔ s.cut = none ∧ ∀ k ∈ keys, bad k = false := by
  induction cover generalizing s with
  | halt cs => exact issued_ok cs d bad s
  | @wait zero one rest cs key left right ih₀ ih₁ =>
    let post := cs.foldl (issue d bad) s
    let now := max post.now (post.finish.getD key 0)
    have block := issued_ok cs d bad s
    change post.cut = none ↔ _ at block
    simp only [Finset.forall_mem_union, ← and_assoc, ← block]
    change (if post.cut.any (· ≤ now) then post.cut else
      if bit key now then run d bad bit one {post with now}
      else run d bad bit zero {post with now}) = none ↔ _
    split
    · rename_i stopped
      have h : post.cut ≠ none := by intro eqn; simp [eqn] at stopped
      simp [h]
    · split
      · exact ih₁ _
      · exact ih₀ _

def weight (keys : Finset String) (success : String → ℚ) (failed : Finset String) : ℚ :=
  (∏ k ∈ failed, (1-success k)) * ∏ k ∈ keys \ failed, success k

theorem normalized (keys : Finset String) (s : String → ℚ) :
    ∑ f ∈ keys.powerset, weight keys s f = 1 := by
  simp only [weight, ← Finset.prod_add]
  simp

/-- Sum over all independent exhausted-request sets. Latencies and replies may even depend
on that set. Early cancellation, simultaneous failures and unopened requests are included. -/
theorem outcome_mass {p keys} (cover : Covers p keys) (s : String → ℚ)
    (duration : Finset String → Duration) (reply : Finset String → Receive) (success : Bool) :
    (∑ f ∈ keys.powerset, if (run (duration f) (fun k ↦ decide (k ∈ f)) (reply f) p {}).isNone = success
      then weight keys s f else 0) =
    if success then ∏ k ∈ keys, s k else 1 - ∏ k ∈ keys, s k := by
  have status (f : Finset String) (sub : f ∈ keys.powerset) :
      (run (duration f) (fun k ↦ decide (k ∈ f)) (reply f) p {}).isNone = decide (f = ∅) := by
    apply Bool.eq_iff_iff.mpr
    simp only [Option.isNone_iff_eq_none, completion_iff cover,
      decide_eq_false_iff_not, decide_eq_true_eq, true_and]
    constructor
    · intro h
      exact Finset.eq_empty_iff_forall_notMem.mpr (fun k hk ↦ h k (Finset.mem_powerset.mp sub hk) hk)
    · rintro rfl
      simp
  have mass : (∑ f ∈ keys.powerset, if f = ∅ then weight keys s f else 0) = ∏ k ∈ keys, s k := by
    simp [weight]
  cases success
  · simp only [Bool.false_eq_true,if_false]
    rw [← normalized keys s, ← mass, ← Finset.sum_sub_distrib]
    apply Finset.sum_congr rfl
    intro f hf
    rw [status f hf]
    by_cases h : f = ∅ <;> simp [h]
  · simp only [if_true]
    rw [← mass]
    apply Finset.sum_congr rfl
    intro f hf
    rw [status f hf]
    simp

open OpticalRetry

/-- All accepted histories of a single factory, or the history of successive rejections. -/
noncomputable def opticalMass {cap} (c : Calibration cap) (phase : Fin c.tries.val → OpticalRetry.Phase)
    (failed : Bool) : ℂ :=
  if failed then ∏ i, rejectedMass c (phase i)
  else trials c c.tries.val phase (fun _ _ ↦ (1 : ℂ))

theorem opticalMass_eq {cap} (c : Calibration cap) (phase : Fin c.tries.val → OpticalRetry.Phase)
    (failed : Bool) :
    opticalMass c phase failed = ((if failed then 1 - c.success else c.success : ℚ) : ℂ) := by
  cases failed <;> simp [opticalMass, complete_trials, reject_weight, Calibration.success]

/-- The two controller verdicts partition the products of the four-ion projection masses.
Each request may use a different calibration, attempt count and common optical phase. -/
theorem optical_outcome_mass {p keys cap} (cover : Covers p keys)
    (c : String → Calibration cap) (phase : ∀ k, Fin (c k).tries.val → OpticalRetry.Phase)
    (duration : Finset String → Duration) (reply : Finset String → Receive) (success : Bool) :
    (∑ f ∈ keys.powerset,
      if (run (duration f) (fun k ↦ decide (k ∈ f)) (reply f) p {}).isNone = success then
        (∏ k ∈ f, opticalMass (c k) (phase k) true) *
          ∏ k ∈ keys \ f, opticalMass (c k) (phase k) false else 0) =
    ((if success then ∏ k ∈ keys, (c k).success else 1 - ∏ k ∈ keys, (c k).success : ℚ) : ℂ) := by
  have h := congrArg (fun r : ℚ ↦ (r : ℂ))
    (outcome_mass cover (fun k ↦ (c k).success) duration reply success)
  push_cast [weight, apply_ite] at h
  cases success <;> simpa [opticalMass_eq] using h

end QCCD.Distributed.OnlineReliability
