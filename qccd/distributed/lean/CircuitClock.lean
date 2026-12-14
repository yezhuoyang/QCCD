import PairAdmission
import EarliestIssue

/-! Retiming a distributed source issue order with a Bell output slot held through consumption. -/
namespace QCCD.Distributed.CircuitClock

open QCCD.Dynamic.Parallel
open Circuit

structure Call where
  id : Nat
  compute : List Circuit.Resource
  drives : List Circuit.Resource
  slots : List Circuit.Resource
  gateNs : Nat
  remote : Bool

structure Row where
  call : Call
  beginNs : Nat
  gateNs : Nat

abbrev Event := Dynamic.Parallel.Event Circuit.Resource
abbrev Stamped := Event × Nat

def prep (d : Nat → Nat) (prefetch : Bool) (c : Call) : Event :=
  ⟨c.drives ++ c.slots ++ (if prefetch then [] else c.compute), if c.remote then d c.id else 0, false⟩

def gate (c : Call) : Event := ⟨c.compute ++ c.slots, c.gateNs, false⟩

def phases (d : Nat → Nat) (early : Bool) (r : Row) : List Stamped :=
  [(prep d early r.call, r.beginNs),(gate r.call, r.gateNs)]

/-- A gate's slot is acquired in its first phase and released in its second phase.
Empty preparation events for local gates take zero time and consume no optical resources. -/
def issue (d : Nat → Nat) (early : Bool) (s : State Circuit.Resource) : List Call → List Row
  | [] => []
  | c :: cs =>
    let (t,p) := step s (prep d early c)
    let (u,g) := step p (gate c)
    ⟨c,t,u⟩ :: issue d early g cs

theorem calls_preserved (d early s cs) : (issue d early s cs).map Row.call = cs := by
  induction cs generalizing s with
  | nil => rfl
  | cons c cs ih => simp [issue,ih]

theorem phases_run (d early s cs) :
    (issue d early s cs).flatMap (phases d early) =
      run s (cs.flatMap fun c ↦ [prep d early c,gate c]) := by
  induction cs generalizing s with
  | nil => rfl
  | cons c cs ih => simp [issue,phases,run,ih]

def leases (d : Nat → Nat) (r : Row) : List Interval :=
  let done := r.gateNs + r.call.gateNs
  let arrived := r.beginNs + (prep d true r.call).duration
  r.call.compute.map (fun k ↦ (k,r.gateNs,done)) ++
    r.call.drives.map (fun k ↦ (k,r.beginNs,arrived)) ++
    r.call.slots.map (fun k ↦ (k,r.beginNs,done))

def Ordered (a b : Stamped) : Prop := Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2

private theorem endpoints {d r i} (hi : i ∈ leases d r) (early : Bool) :
    (∃ a ∈ phases d early r, i.1 ∈ a.1.resources ∧ a.2 = i.2.1) ∧
    (∃ b ∈ phases d early r, i.1 ∈ b.1.resources ∧ b.2 + b.1.duration = i.2.2) := by
  simp only [leases,List.mem_append,List.mem_map] at hi
  rcases hi with ((⟨k,h,rfl⟩ | ⟨k,h,rfl⟩) | ⟨k,h,rfl⟩)
  · constructor <;> exact ⟨(gate r.call,r.gateNs),by simp [phases],by simp [gate,h],rfl⟩
  · constructor <;> exact ⟨(prep d early r.call,r.beginNs),by simp [phases],by simp [prep,h],rfl⟩
  · exact ⟨⟨(prep d early r.call,r.beginNs),by simp [phases],by simp [prep,h],rfl⟩,
      ⟨(gate r.call,r.gateNs),by simp [phases],by simp [gate,h],rfl⟩⟩

def Before (d : Nat → Nat) (a b : Row) : Prop :=
  ∀ x ∈ leases d a, ∀ y ∈ leases d b, x.1 = y.1 → x.2.2 ≤ y.2.1

private theorem lift_leases {d early} {rs : List Row} (h : (rs.flatMap (phases d early)).Pairwise Ordered) :
    rs.Pairwise (Before d) := by
  induction rs with
  | nil => exact .nil
  | cons a as ih =>
    rw [List.flatMap_cons,List.pairwise_append] at h
    refine .cons (fun b hb x hx y hy same ↦ ?_) (ih h.2.1)
    obtain ⟨p,hp,hr,endEq⟩ := (endpoints hx early).2
    obtain ⟨q,hq,hs,startEq⟩ := (endpoints hy early).1
    rw [← endEq, ← startEq]
    exact h.2.2 p hp q (List.mem_flatMap.mpr ⟨b,hb,hq⟩) (.inr (.inr ⟨x.1,hr,same ▸ hs⟩))

/-- For all successful service durations, the complete output lease is exclusive,
including the gap between delivery and a gate blocked on unrelated computation. -/
theorem issue_exclusive (d early s cs) : (issue d early s cs).Pairwise (Before d) := by
  apply lift_leases (early := early)
  rw [phases_run]
  exact run_exclusive _ _

/-- Each acquisition and each gate starts at the earliest time allowed by the chosen
order of conflicting phases. Competitors may use arbitrary knowledge of future durations. -/
theorem issue_earliest (d early cs) (other : List Stamped)
    (same : other.map Prod.fst = cs.flatMap fun c ↦ [prep d early c,gate c])
    (legal : other.Pairwise Ordered) :
    List.Forall₂ (· ≤ ·)
      (((issue d early ⟨[],0,0⟩ cs).flatMap (phases d early)).map Prod.snd)
      (other.map Prod.snd) := by
  rw [phases_run, ← same]
  exact RetryClock.run_earliest other legal

end QCCD.Distributed.CircuitClock

