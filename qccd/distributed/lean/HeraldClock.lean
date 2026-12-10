import FeedbackPolicy

/-! A controller can run a packed nominal clock in hardware by waiting at a factory
completion for the herald. All times between successive waits advance in real time. -/
namespace QCCD.Distributed.HeraldClock

open SymbolicClock ObservedPolicy BranchAgreement

structure Cut where
  time : Nat
  job : Nat

def active (cs : List Cut) (t : Nat) :=
  (cs.filter fun c ↦ c.time ≤ t).map Cut.job

def stamp (cs : List Cut) (t : Nat) : Time := .path ⟨t, active cs t⟩

def wall (cs : List Cut) (d : Nat → Nat) (t : Nat) := (stamp cs t).eval d

private theorem wall_cons (c : Cut) (cs : List Cut) (d : Nat → Nat) (t : Nat) :
    wall (c :: cs) d t = wall cs d t + (if c.time ≤ t then d c.job else 0) := by
  by_cases h : c.time ≤ t <;> simp [wall,stamp,Time.eval,Term.eval,active,h,Nat.add_comm,
    Nat.add_left_comm]

def between (cs : List Cut) (a b : Nat) :=
  (cs.filter fun c ↦ a < c.time && c.time ≤ b).map Cut.job

/-- Exact wall-clock duration of any native instruction, factory request or idle gap. -/
theorem interval (cs : List Cut) (d : Nat → Nat) {a b : Nat} (ab : a ≤ b) :
    wall cs d b = wall cs d a + (b-a) + ((between cs a b).map d).sum := by
  induction cs with
  | nil => simp [wall,stamp,Time.eval,Term.eval,active,between]; omega
  | cons c cs ih =>
    rw [wall_cons,wall_cons]
    by_cases early : c.time ≤ a
    · have e := early.trans ab
      simp [between,early,e,Nat.not_lt.mpr early] at *; omega
    · have late := Nat.lt_of_not_ge early
      by_cases h : c.time ≤ b <;> simp [between,early,late,h] at * <;> omega

theorem ordered (cs : List Cut) (d : Nat → Nat) {a b : Nat} (ab : a ≤ b) :
    wall cs d a ≤ wall cs d b := by have h := interval cs d ab; omega

theorem strictly_ordered (cs : List Cut) (d : Nat → Nat) {a b : Nat} (ab : a < b) :
    wall cs d a < wall cs d b := by have h := interval cs d ab.le; omega

/-- Taking the earliest issue time from the block origin and all predecessor and lock
releases commutes with waiting for heralds. This also applies to block completion. -/
theorem ready_exact (cs : List Cut) (d : Nat → Nat) (origin : Nat) (released : List Nat) :
    (released.map (wall cs d)).foldl max (wall cs d origin) =
      wall cs d (released.foldl max origin) := by
  induction released generalizing origin with
  | nil => rfl
  | cons t ts ih =>
    have h : max (wall cs d origin) (wall cs d t) = wall cs d (max origin t) := by
      rcases Nat.le_total origin t with le | le
      · simp [Nat.max_eq_right le, Nat.max_eq_right (ordered cs d le)]
      · simp [Nat.max_eq_left le, Nat.max_eq_left (ordered cs d le)]
    simpa only [List.map_cons,List.foldl_cons,h] using ih (max origin t)

/-- Only accepted requests have a duration in the hardware register. Durations are
excess nanoseconds beyond the declared minimum, and signals at this tick are available. -/
def Readback (cs : List Cut) (d : Nat → Nat) (tick : Nat) (known : Nat → Option Nat) :=
  ∀ c ∈ cs, known c.job = if wall cs d c.time ≤ tick then some (d c.job) else none

private theorem contribution (cs : List Cut) (d : Nat → Nat) {j t : Nat}
    (mem : j ∈ active cs t) : d j ≤ wall cs d t := by
  have m := List.mem_map_of_mem (f := d) mem
  have h := List.single_le_sum (fun n _ ↦ Nat.zero_le n) (d j) m
  change _ ≤ t + ((active cs t).map d).sum
  omega

theorem present_exact (cs : List Cut) (d : Nat → Nat) {tick known}
    (ret : Readback cs d tick known) (t : Nat) :
    min (tick+1) (wall cs d t) =
      min (tick+1) (wall cs (ObservedService.estimate (tick+1) known) t) := by
  let u := ObservedService.estimate (tick+1) known
  by_cases all : ∀ j ∈ active cs t, known j = some (d j)
  · have eq : (active cs t).map d = (active cs t).map u := by
      apply List.map_congr_left
      intro j hj
      simp [u,ObservedService.estimate,all j hj]
    simp [wall,stamp,Time.eval,Term.eval,eq,u]
  · push_neg at all
    obtain ⟨j,hj,diff⟩ := all
    obtain ⟨c,hc,rfl⟩ := List.mem_map.mp hj
    obtain ⟨mem,prior⟩ := List.mem_filter.mp hc
    have reg := ret c mem
    split at reg
    · contradiction
    · rename_i pending
      have later := ordered cs d (of_decide_eq_true prior)
      have bound := contribution cs u hj
      have missing : u c.job = tick+1 := by simp [u,ObservedService.estimate,reg]
      rw [missing] at bound
      change min _ _ = min _ (wall cs u t)
      omega

structure Program where
  cuts : List Cut
  spans : List (Nat × Nat)
  labels : List Label

def Program.stamps (p : Program) : List ObservedService.Stamp :=
  p.spans.map fun (a,b) ↦ ⟨stamp p.cuts a,stamp p.cuts b⟩

def Program.branch (p : Program) := expose p.labels p.stamps

theorem Program.same_tick (p : Program) {d tick known} (ret : Readback p.cuts d tick known) :
    SameTick p.branch d (ObservedService.estimate (tick+1) known) tick := by
  apply expose_exact
  simp only [Program.stamps,List.map_map]
  apply List.map_congr_left
  intro span _
  exact Prod.ext (present_exact _ _ ret span.1) (present_exact _ _ ret span.2)

/-- A consistent hardware register always admits at least the actual signed branch. -/
theorem choose_complete {p : Program} {family : List Branch} (actual : p.branch ∈ family)
    {d tick known seen} (ret : Readback p.cuts d tick known)
    (sensed : ∀ k, observe p.branch d tick k = List.lookup k seen) :
    (choose family (ObservedService.estimate (tick+1) known) tick seen).isSome := by
  let u := ObservedService.estimate (tick+1) known
  have agrees : consistent p.branch u tick seen :=
    consistent_iff.mpr (fun k ↦ ((p.same_tick ret).1 k).symm.trans (sensed k))
  cases h : family.attach.find? (fun b ↦ consistent b.val u tick seen) with
  | none =>
    exact False.elim ((List.find?_eq_none.mp h ⟨_,actual⟩ (List.mem_attach ..)) agrees)
  | some b =>
    have ok := List.find?_some (p := fun x : {x // x ∈ family} ↦ consistent x.val u tick seen) h
    change (choose family u tick seen).isSome
    simp [choose,h,ok]

/-- An observed-register query issues the same native batch as the actual run for
every vector of extra service times, including simultaneous readouts and releases. -/
theorem issue_exact {p : Program} {family : List Branch} (safe : FamilySafe family)
    (actual : p.branch ∈ family) {d tick known seen} (ret : Readback p.cuts d tick known)
    (sensed : ∀ k, observe p.branch d tick k = List.lookup k seen)
    (pick : Choice family (ObservedService.estimate (tick+1) known) tick seen) (id : String) :
    commandAt (pick.branch.actions.lookup id) (ObservedService.estimate (tick+1) known) tick =
      commandAt (p.branch.actions.lookup id) d tick := by
  obtain ⟨signals,commands⟩ := p.same_tick ret
  exact (dispatch_exact safe actual pick.installed _ tick
    (fun k ↦ (signals k).symm.trans ((sensed k).trans (pick.agrees k).symm)) id).trans
      (commands id).symm

end QCCD.Distributed.HeraldClock
