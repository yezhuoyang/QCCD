import RetrySchedule

/-! Causality certificates for consumers of a shared-clock event. A certificate traces
resource release through the actual QCCDCert issue order and works for every factory time. -/
namespace QCCD.Distributed.ClockPrecedence

open QCCD.Dynamic.Parallel RetryClock

variable {R : Type} [DecidableEq R]

abbrev Plan (R : Type) := List (Command R)
abbrev Index (p : Plan R) := Fin p.length

def issued (p : Plan R) (d : Nat → Nat) (i : Index p) : Event R × Nat :=
  (run ⟨[],0,0⟩ (p.map (timed d)))[i.val]'(by simp [run_length])

theorem issued_event (p : Plan R) (d : Nat → Nat) (i : Index p) :
    (issued p d i).1 = timed d p[i.val] := by
  have eqn := congrArg (fun es : List (Event R) ↦ es[i.val]?)
    (run_events (⟨[],0,0⟩ : State R) (p.map (timed d)))
  have len : i.val < (run ⟨[],0,0⟩ (p.map (timed d))).length := by simp [run_length]
  simpa [issued,List.getElem?_map,List.getElem?_eq_getElem len,List.getElem?_eq_getElem i.isLt]
    using eqn

def Before (p : Plan R) (i j : Index p) : Prop :=
  ∀ d, (issued p d i).2 + (timed d p[i.val]).duration ≤ (issued p d j).2

theorem shared_release {p : Plan R} {i j : Index p} (earlier : i.val < j.val) {r : R}
    (source : r ∈ p[i.val].base.resources) (consumer : r ∈ p[j.val].base.resources) :
    Before p i j := by
  intro d
  have exclusive := (List.pairwise_iff_getElem.mp (run_exclusive (p.map (timed d)) ⟨[],0,0⟩))
    i.val j.val (by simp [run_length]) (by simp [run_length]) earlier
  change (Conflict (issued p d i).1 (issued p d j).1 → _) at exclusive
  have conflict : Conflict (issued p d i).1 (issued p d j).1 := by
    rw [issued_event,issued_event]
    exact .inr (.inr ⟨r,source,consumer⟩)
  have bound := exclusive conflict
  change (issued p d i).2 + (issued p d i).1.duration ≤ (issued p d j).2 at bound
  rwa [issued_event] at bound

theorem trans {p : Plan R} {i j k : Index p} (first : Before p i j) (second : Before p j k) :
    Before p i k := fun d ↦ Nat.le_trans (first d) (Nat.le_trans (Nat.le_add_right _ _) (second d))

/-- A recorded index carries the universal inequality connecting it to the producer. -/
structure Reach (p : Plan R) (source : Index p) where
  index : Index p
  proof : Before p source index

/-- Scan the issue order once per producer. The hash map proposes a resource witness.
Each accepted hop checks actual membership and index order before constructing its proof. -/
def reachable [Hashable R] (p : Plan R) (source : Index p) (last : Nat) :
    Std.HashMap Nat (Reach p source) := Id.run do
  let mut owners : Std.HashMap R (Index p) := ∅
  let mut reached : Std.HashMap Nat (Reach p source) := ∅
  let rows := p.toArray
  for j in List.finRange p.length do
    if last < j.val then break
    let resources := rows[j.val]'(by simp [rows]) |>.base.resources
    if j = source then
      for r in resources do owners := owners.insert r source
    else if source.val < j.val then
      for r in resources.attach do
        if let some i := owners[r.val]? then
          if hi : i.val < j.val then
            if hr : (rows[i.val]'(by simp [rows])).base.resources.any (fun q ↦ decide (q = r.val)) then
              have mem : r.val ∈ p[i.val].base.resources := by
                obtain ⟨q,hq,eqn⟩ := List.any_eq_true.mp hr
                simpa [rows,of_decide_eq_true eqn] using hq
              let hop := shared_release hi mem (by simpa [resources,rows] using r.property)
              if same : i = source then
                reached := reached.insert j.val ⟨j,same ▸ hop⟩
              else if let some past := reached[i.val]? then
                if same : past.index = i then
                  reached := reached.insert j.val ⟨j,trans (same ▸ past.proof) hop⟩
        if reached.contains j.val then break
      if reached.contains j.val then
        for r in resources do owners := owners.insert r j
  return reached

def requireBefore {p : Plan R} {i : Index p} (proofs : Std.HashMap Nat (Reach p i))
    (j : Index p) : Option (PLift (Before p i j)) := do
  let found ← proofs[j.val]?
  if same : found.index = j then return ⟨same ▸ found.proof⟩
  none

end QCCD.Distributed.ClockPrecedence
