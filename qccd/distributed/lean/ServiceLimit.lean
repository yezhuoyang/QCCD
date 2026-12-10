import NetworkRetiming
import SequenceBudget

/-! Synthesize an exact uniform service threshold and an attaining feedback trace. -/
namespace QCCD.Distributed.ServiceMargin

open Lean SequenceBudget QCCD.Dynamic.Parallel

abbrev Arm := SequenceBudget.Arm NetworkRetiming.Resource
abbrev Tables := List (List Arm)

def reprice (cap : Nat) (a : Arm) : Arm :=
  ⟨a.code, fun _ ↦ cap, physical a.code (fun _ ↦ cap), rfl⟩

def tables (bs : Tables) (cap : Nat) := bs.map (List.map (reprice cap))
def worst (bs : Tables) (cap : Nat) := ((tables bs cap).map peak).sum

def Safe (bs : Tables) (deadline cap : Nat) :=
  ∀ t, Runtime (tables bs cap) t → t ≤ deadline

theorem reaches {bs : Tables} (filled : ∀ b ∈ bs, b ≠ []) (cap : Nat) :
    Runtime (tables bs cap) (worst bs cap) := by
  apply attain
  intro b hb
  obtain ⟨row, mem, rfl⟩ := List.mem_map.mp hb
  simpa using filled row mem

theorem safe_iff {bs : Tables} (filled : ∀ b ∈ bs, b ≠ []) {deadline cap} :
    Safe bs deadline cap ↔ worst bs cap ≤ deadline :=
  ⟨fun h ↦ h _ (reaches filled cap), fun h _ run ↦ (runtime_le run).trans h⟩

/-- Replay the supplied signed arm of every block with all Bell requests at the uniform cap. -/
def replay (cap : Nat) : Tables → List Nat → Option Nat
  | [], [] => some 0
  | b :: bs, i :: is => do
    let arm ← b[i]?
    return physical arm.code (fun _ ↦ cap) + (← replay cap bs is)
  | _, _ => none

theorem replay_runtime {cap : Nat} {bs : Tables} {indices t} (h : replay cap bs indices = some t) :
    Runtime (tables bs cap) t := by
  induction bs generalizing indices t with
  | nil =>
    cases indices with
    | nil =>
      have eq : 0 = t := Option.some.inj h
      subst t
      exact Runtime.nil (R := NetworkRetiming.Resource)
    | cons => simp [replay] at h
  | cons row bs ih =>
    cases indices with
    | nil => simp [replay] at h
    | cons i tail =>
      cases pick : row[i]? with
      | none => simp [replay, pick] at h
      | some arm =>
        cases next : replay cap bs tail with
        | none => simp [replay, pick, next] at h
        | some rest =>
          have eq : physical arm.code (fun _ ↦ cap) + rest = t := by
            simpa [replay, pick, next] using h
          exact eq ▸ Runtime.cons ⟨reprice cap arm,
            List.mem_map_of_mem (List.mem_of_getElem? pick), fun _ ↦ cap, fun _ ↦ le_rfl, rfl⟩
            (ih next)

private theorem peak_mono (row : List Arm) {u v : Nat} (h : u ≤ v) :
    peak (row.map (reprice u)) ≤ peak (row.map (reprice v)) := by
  induction row with
  | nil => rfl
  | cons a tail ih => exact max_le_max (completion_mono a.code (fun _ ↦ h)) ih

theorem worst_mono (bs : Tables) : Monotone (worst bs) := by
  intro u v h
  induction bs with
  | nil => rfl
  | cons a tail ih => exact Nat.add_le_add (peak_mono a h) ih

def fixed (bs : Tables) := bs.all fun row ↦ row.all fun a ↦ a.code.all (·.factory.isNone)

private theorem fixed_peak (row : List Arm) (cap : Nat)
    (h : row.all (fun a ↦ a.code.all (·.factory.isNone)) = true) :
    peak (row.map (reprice cap)) = peak (row.map (reprice 0)) := by
  induction row with
  | nil => rfl
  | cons a rest ih =>
    obtain ⟨head, tail⟩ := Bool.and_eq_true_iff.mp h
    have same : a.code.map (RetryClock.timed fun _ ↦ cap) =
        a.code.map (RetryClock.timed fun _ ↦ 0) := by
      apply List.map_congr_left
      intro c mem
      have eq := Option.isNone_iff_eq_none.mp (List.all_eq_true.mp head c mem)
      simp [RetryClock.timed, eq]
    simp [peak, reprice, physical, same, ih tail]

theorem fixed_worst {bs : Tables} (h : fixed bs = true) (cap : Nat) :
    worst bs cap = worst bs 0 := by
  induction bs with
  | nil => rfl
  | cons row tail ih =>
    obtain ⟨head, rest⟩ := Bool.and_eq_true_iff.mp h
    exact congrArg₂ Nat.add (fixed_peak row cap head) (ih rest)

inductive Limit where
  | impossible | through (cap : Nat) | unlimited
  deriving DecidableEq

def Limit.allows : Limit → Nat → Prop
  | .impossible, _ => False
  | .through hi, cap => cap ≤ hi
  | .unlimited, _ => True

def Limit.report : Limit → Json
  | .impossible => Json.mkObj [("status", "deadline-unmet")]
  | .through n => Json.mkObj [("status", "finite"), ("maximumBellNs", toJson n)]
  | .unlimited => Json.mkObj [("status", "unbounded")]

/-- First failing service cap, or the zero-service baseline when the clock is independent of it. -/
def Limit.probe : Limit → Nat
  | .through n => n + 1
  | _ => 0

def Checked (bs : Tables) (deadline : Nat) : Limit → Prop
  | .impossible => deadline < worst bs 0
  | .through n => worst bs n ≤ deadline ∧ deadline < worst bs (n+1)
  | .unlimited => fixed bs = true ∧ worst bs 0 ≤ deadline

instance (bs : Tables) (deadline : Nat) (l : Limit) : Decidable (Checked bs deadline l) := by
  cases l <;> unfold Checked <;> infer_instance

/-- Every permitted service cap meets the deadline on every execution. At every rejected
cap, assigning that cap to the selected arms attains an execution that misses. -/
theorem exact_limit {bs : Tables} {deadline l} (filled : ∀ b ∈ bs, b ≠ [])
    (valid : Checked bs deadline l) (cap : Nat) :
    (l.allows cap ↔ Safe bs deadline cap) ∧
    (¬ l.allows cap → ∃ t, Runtime (tables bs cap) t ∧ deadline < t) := by
  have eqv : l.allows cap ↔ worst bs cap ≤ deadline := by
    cases l with
    | impossible =>
      exact ⟨False.elim, fun h ↦ (Nat.not_le_of_gt valid) ((worst_mono bs (Nat.zero_le cap)).trans h)⟩
    | through n =>
      obtain ⟨pass, miss⟩ := valid
      exact ⟨fun h ↦ (worst_mono bs h).trans pass, fun h ↦ by
        by_contra! bigger
        exact (Nat.not_le_of_gt miss) ((worst_mono bs (show n+1 ≤ cap by
          change ¬ cap ≤ n at bigger
          omega)).trans h)⟩
    | unlimited => exact ⟨fun _ ↦ (fixed_worst valid.1 cap) ▸ valid.2, fun _ ↦ trivial⟩
  exact ⟨eqv.trans (safe_iff filled).symm, fun bad ↦
    ⟨_, reaches filled cap, Nat.lt_of_not_ge (fun h ↦ bad (eqv.mpr h))⟩⟩

private theorem horizon_le_final {R : Type} [DecidableEq R] (s : State R) (es : List (Event R)) :
    s.horizon ≤ (final s es).horizon := by
  induction es generalizing s with
  | nil => exact le_rfl
  | cons e es ih =>
    apply Nat.le_trans _ (ih (step s e).2)
    simp only [step]; split <;> simp

private theorem interval_le_final {R : Type} [DecidableEq R] {e : Event R} {es}
    (member : e ∈ es) (s : State R) : e.duration ≤ (final s es).horizon := by
  induction es generalizing s with
  | nil => contradiction
  | cons x xs ih =>
    rcases List.mem_cons.mp member with rfl | later
    · apply Nat.le_trans _ (horizon_le_final (step s e).2 xs)
      simp only [step]; split <;> simp
    · exact ih later (step s x).2

private theorem arm_le_worst (cap : Nat) {bs : Tables} {row a} (hr : row ∈ bs) (ha : a ∈ row) :
    physical a.code (fun _ ↦ cap) ≤ worst bs cap := by
  have mem := List.mem_map_of_mem (f := reprice cap) ha
  have within := SequenceBudget.feasible_le (arms := row.map (reprice cap))
    (t := physical a.code (fun _ ↦ cap)) ⟨reprice cap a, mem, fun _ ↦ cap, fun _ ↦ le_rfl, rfl⟩
  exact within.trans (List.single_le_sum (fun _ _ ↦ Nat.zero_le _) _
    (List.mem_map_of_mem (f := peak) (List.mem_map_of_mem (f := List.map (reprice cap)) hr)))

/-- Any used Bell instruction occupies its full service interval somewhere in the run. -/
theorem variable_lower {bs : Tables} (variableClock : fixed bs ≠ true) (cap : Nat) :
    cap ≤ worst bs cap := by
  by_contra! small
  apply variableClock
  refine List.all_eq_true.mpr fun row hr ↦ List.all_eq_true.mpr fun arm ha ↦
    List.all_eq_true.mpr fun c hc ↦ ?_
  cases h : c.factory with
  | none => simp
  | some job =>
    have size := interval_le_final
      (List.mem_map_of_mem (f := RetryClock.timed (fun _ ↦ cap)) hc)
      (⟨[],0,0⟩ : State NetworkRetiming.Resource)
    have inside : cap ≤ physical arm.code (fun _ ↦ cap) := by
      simpa [physical,RetryClock.timed,h] using size
    exact False.elim ((Nat.not_le_of_gt small) (inside.trans (arm_le_worst cap hr ha)))

/-- Binary search retains a passing and a failing endpoint at every recursion. -/
def bisect (score : Nat → Nat) (d lo hi : Nat) (pass : score lo ≤ d) (miss : d < score hi)
    (ordered : lo < hi) : {n : Nat // score n ≤ d ∧ d < score (n+1)} :=
  if adjacent : hi = lo + 1 then ⟨lo,pass,adjacent ▸ miss⟩
  else
    let mid := (lo+hi)/2
    if good : score mid ≤ d then bisect score d mid hi good miss (by dsimp [mid]; omega)
    else bisect score d lo mid pass (Nat.lt_of_not_ge good) (by dsimp [mid]; omega)
termination_by hi-lo
decreasing_by all_goals omega

/-- Construct the exact service range for any admitted bank table and any natural deadline. -/
def synthesize (bs : Tables) (d : Nat) : {l : Limit // Checked bs d l} :=
  if zero : worst bs 0 ≤ d then
    if localOnly : fixed bs then ⟨.unlimited,localOnly,zero⟩
    else
      let miss := Nat.lt_of_lt_of_le (Nat.lt_succ_self d) (variable_lower localOnly (d+1))
      let boundary := bisect (worst bs) d 0 (d+1) zero miss (by omega)
      ⟨.through boundary.val, boundary.property⟩
  else ⟨.impossible, Nat.lt_of_not_ge zero⟩

structure PeakArm (cap : Nat) (row : List Arm) where
  index : Nat
  ticks : Nat
  found : ∃ a, row[index]? = some a ∧ physical a.code (fun _ ↦ cap) = ticks
  exactPeak : ticks = peak (row.map (reprice cap))

/-- Keep the first maximum arm in native feedback-table order. -/
def peakArm (cap : Nat) : (row : List Arm) → row ≠ [] → PeakArm cap row
  | [], ne => False.elim (ne rfl)
  | [a], _ => ⟨0,_,⟨a,rfl,rfl⟩,by simp [peak,reprice]⟩
  | a :: b :: rest, _ =>
    let tail := peakArm cap (b::rest) (by simp)
    let t := physical a.code (fun _ ↦ cap)
    if first : tail.ticks ≤ t then
      ⟨0,t,⟨a,rfl,rfl⟩,by change t = max t (peak _); rw [← tail.exactPeak, max_eq_left first]⟩
    else
      ⟨tail.index+1,tail.ticks,by
        obtain ⟨arm, atIndex, timed⟩ := tail.found
        exact ⟨arm,atIndex,timed⟩,by
          change tail.ticks = max t (peak _)
          rw [← tail.exactPeak, max_eq_right (Nat.le_of_lt (Nat.lt_of_not_ge first))]⟩

def worstTrace (cap : Nat) : (bs : Tables) → (∀ b ∈ bs, b ≠ []) →
    {indices : List Nat // replay cap bs indices = some (worst bs cap)}
  | [], _ => ⟨[], rfl⟩
  | row :: bs, filled =>
    let pick := peakArm cap row (filled _ List.mem_cons_self)
    let tail := worstTrace cap bs (fun b hb ↦ filled b (List.mem_cons_of_mem _ hb))
    ⟨pick.index :: tail.val, by
      obtain ⟨arm, atIndex, timed⟩ := pick.found
      simp only [replay, atIndex, tail.property]
      change some (physical arm.code (fun _ ↦ cap) + worst bs cap) = _
      rw [timed, pick.exactPeak]
      rfl⟩

end QCCD.Distributed.ServiceMargin
