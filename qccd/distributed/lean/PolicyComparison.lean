import DurationComparison

/-! Select one installed controller for every herald sign, readout and in-range service time. -/
namespace QCCD.Distributed.PolicyComparison

open DurationComparison RetryClock
abbrev Outcome := Nat → Bool

structure Policy (m : Bool) where
  index : Nat
  keys : List Nat
  run : Outcome → Profile m
  depends : ∀ a b, (∀ k ∈ keys, a k = b k) → run a = run b

/-- The canonical branch order uses the first herald as the most significant bit. -/
def rank (a : Outcome) : List Nat → Nat
  | [] => 0
  | k::ks => (if a k then 2^ks.length else 0) + rank a ks

theorem rank_lt (a : Outcome) (ks : List Nat) : rank a ks < 2^ks.length := by
  induction ks with
  | nil => simp [rank]
  | cons k ks ih => simp only [rank,List.length_cons,pow_succ]; split <;> omega

theorem rank_congr (a b : Outcome) (ks : List Nat) (same : ∀ k ∈ ks, a k = b k) :
    rank a ks = rank b ks := by
  induction ks with
  | nil => rfl
  | cons k ks ih =>
    simp only [rank,same k (by simp),ih (fun j hj ↦ same j (List.mem_cons_of_mem _ hj))]

def table (idx : Nat) (keys : List Nat) (rows : Array (Profile m))
    (full : rows.size = 2^keys.length) : Policy m :=
  ⟨idx,keys,fun a ↦ rows[rank a keys]'(full.symm ▸ rank_lt a keys),by
    intro a b same
    simp only [rank_congr a b keys same]⟩

def unionKeys (p q : Policy m) := (p.keys ++ q.keys).eraseDups

private theorem restrict_pair (p q : Policy m) (a : Outcome) :
    ∃ picks ∈ (unionKeys p q).sublists, p.run a = p.run picks.contains ∧ q.run a = q.run picks.contains := by
  let ks := unionKeys p q
  refine ⟨ks.filter a,List.mem_sublists.mpr List.filter_sublist,?_,?_⟩
  · apply p.depends
    intro k hk
    have mem : k ∈ ks := by simp [ks,unionKeys,hk]
    cases h : a k <;> simp [mem,h]
  · apply q.depends
    intro k hk
    have mem : k ∈ ks := by simp [ks,unionKeys,hk]
    cases h : a k <;> simp [mem,h]

def elapsed (p : Policy m) (a : Outcome) (d : Nat → Nat) := physical m (p.run a).code d

structure Pair (b : Box) (p q : Policy m) where
  picks : List Nat
  times : Comparison b (p.run picks.contains) (q.run picks.contains)
  bound : ∀ a d, Inside b d → elapsed p a d - elapsed q a d ≤ times.lhs - times.rhs

/-- Compare only outcomes observable by either contender. Every joint outcome is covered,
and the stored counterfactual is realized by a single assignment shared by both machines. -/
def pair {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (p q : Policy m) : Pair b p q := by
  let entry := fun picks : List Nat ↦
    (⟨picks,comparePlans ok (p.run picks.contains) (q.run picks.contains)⟩ :
      (s : List Nat) × Comparison b (p.run s.contains) (q.run s.contains))
  let cases := (unionKeys p q).sublists.map entry
  let cost := fun r : (s : List Nat) × Comparison b (p.run s.contains) (q.run s.contains) ↦ r.2.lhs-r.2.rhs
  match h : cases.argmax cost with
  | none =>
    have mem : entry [] ∈ cases := List.mem_map_of_mem (by simp)
    exact False.elim (by simp [List.argmax_eq_none.mp h] at mem)
  | some best =>
    refine ⟨best.1,best.2,?_⟩
    intro a d hd
    obtain ⟨s,hs,left,right⟩ := restrict_pair p q a
    simp only [elapsed,left,right]
    exact ((entry s).2.upper d hd).trans
      (List.le_of_mem_argmax (List.mem_map_of_mem (f := entry) hs) (show best ∈ cases.argmax cost from h))

def Within (b : Box) (p : Policy m) (others : List (Policy m)) (k : Nat) :=
  ∀ q ∈ others, ∀ a d, Inside b d → elapsed p a d - elapsed q a d ≤ k

structure Row (b : Box) (p : Policy m) (others : List (Policy m)) where
  delay : Nat
  witnesses : List Lean.Json
  upper : Within b p others delay
  least : ∀ k, Within b p others k → delay ≤ k

def row {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (ids : List Nat) (p : Policy m) :
    (qs : List (Policy m)) → Row b p qs
  | [] => ⟨0,[],by simp [Within],fun _ _ ↦ Nat.zero_le _⟩
  | q::qs => by
    let w := pair ok p q
    let tail := row ok ids p qs
    let json := Lean.Json.mkObj [("against",Lean.toJson q.index),("trueKeys",Lean.toJson w.picks),
      ("leftNs",Lean.toJson w.times.lhs),("rightNs",Lean.toJson w.times.rhs),
      ("durations",Lean.toJson (ids.map fun i ↦ (i,w.times.atTime i)))]
    refine ⟨max (w.times.lhs-w.times.rhs) tail.delay,json::tail.witnesses,?_,?_⟩
    · intro r hr a d hd
      rcases List.mem_cons.mp hr with rfl | mem
      · exact (w.bound a d hd).trans (Nat.le_max_left ..)
      · exact (tail.upper r mem a d hd).trans (Nat.le_max_right ..)
    · intro k bound
      apply Nat.max_le.mpr
      constructor
      · rw [w.times.leftClock,w.times.rightClock]
        exact bound q (by simp) _ _ w.times.admissible
      · exact tail.least _ fun r hr ↦ bound r (List.mem_cons_of_mem _ hr)

structure Selection (b : Box) (options : List (Policy m)) where
  chosen : Policy m
  member : chosen ∈ options
  delay : Nat
  upper : Within b chosen options delay
  least : ∀ p ∈ options, ∀ k, Within b p options k → delay ≤ k
  rows : List Lean.Json

/-- Choose the controller before learning any measurement outcome or service time. -/
def select {b : Box} (ok : ∀ i, b.low i ≤ b.high i) (ids : List Nat)
    (p : Policy m) (ps : List (Policy m)) : Selection b (p::ps) := by
  let opts := p::ps
  let entry := fun q : Policy m ↦ (⟨q,row ok ids q opts⟩ : (r : Policy m) × Row b r opts)
  let rows := opts.map entry
  let cost := fun r : (q : Policy m) × Row b q opts ↦ r.2.delay
  match h : rows.argmin cost with
  | none => exact False.elim (by simpa [rows,opts] using List.argmin_eq_none.mp h)
  | some best =>
    have winner : best ∈ rows.argmin cost := h
    refine ⟨best.1,?_,best.2.delay,best.2.upper,?_,rows.map fun r ↦ Lean.Json.mkObj [
      ("design",Lean.toJson r.1.index),("maxDelayNs",Lean.toJson r.2.delay),("witnesses",Lean.toJson r.2.witnesses)]⟩
    · obtain ⟨q,hq,eq⟩ := List.mem_map.mp (List.argmin_mem winner)
      exact eq ▸ hq
    · intro q hq k bound
      exact (List.le_of_mem_argmin (List.mem_map_of_mem (f := entry) hq) winner).trans ((entry q).2.least k bound)

structure Input where
  jobs : List Nat
  plans : List (List RetryClock.Step)
  branches : List Nat
  deriving Lean.FromJson

def readPolicy (m : Bool) (ids : List Nat) (idx : Nat) (r : Input) : Except String (Policy m) := do
  unless r.jobs.Nodup && r.jobs.all ids.contains do throw "invalid logical request IDs"
  let keys := r.jobs.flatMap fun j ↦ [3*j,3*j+1,3*j+2]
  unless r.branches.length == 2^keys.length do throw "incomplete native controller family"
  let pool ← r.plans.mapM fun input ↦ do
    let code ← RetryClock.planOf input
    let used := code.filterMap Command.factory
    unless used.Nodup && used.all r.jobs.contains && r.jobs.all used.contains do
      throw "native clock differs from the controller's Bell requests"
    profile m idx code
  let cases ← r.branches.mapM fun i ↦ do
    let some p := pool[i]? | throw "unknown branch clock"
    pure p
  let rows := cases.toArray
  if full : rows.size = 2^keys.length then return table idx keys rows full
  throw "incomplete native policy row table"

def solve (j : Lean.Json) : Except String Lean.Json := do
  let inputs ← j.getObjValAs? (List Input) "policies"
  let intervals ← j.getObjValAs? (List Interval) "intervals"
  let ids := intervals.map Interval.job
  unless ids.Nodup && intervals.all (fun r ↦ 0 < r.low && r.low ≤ r.high) &&
      ids.all (fun i ↦ inputs.any (fun p ↦ p.jobs.contains i)) do throw "invalid service intervals"
  let lookup := fun i ↦ intervals.find? (fun v ↦ v.job == i)
  let lo := fun i ↦ ((lookup i).map Interval.low).getD 1
  let b : Box := ⟨lo,fun i ↦ max (lo i) (((lookup i).map Interval.high).getD 1)⟩
  have ok : ∀ i, b.low i ≤ b.high i := fun _ ↦ Nat.le_max_left ..
  let metricResult := fun m ↦ do
    let p::ps ← inputs.zipIdx.mapM (fun (r,idx) ↦ readPolicy m ids idx r) | throw "empty controller set"
    let result := select ok ids p ps
    pure (Lean.Json.mkObj [("selected",Lean.toJson result.chosen.index),("maxDelayNs",Lean.toJson result.delay),
      ("rows",Lean.toJson result.rows)])
  return Lean.Json.mkObj [("theorem",Lean.toJson (toString ``select)),
    ("dataReady",← metricResult false),("allReturned",← metricResult true)]

end QCCD.Distributed.PolicyComparison

open Lean QCCD.Distributed.PolicyComparison in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_POLICY_COMPARISON" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind solve)).compress
