import Mathlib.Data.Finset.Card

namespace QCCD.Distributed.PlacementSearch

variable {S A : Type} [DecidableEq S] (next : S → List (A × S)) (start : S)

/-- Actions in reverse order, with each edge taken from the actual successor function. -/
inductive Run : List A → S → Prop where
  | nil : Run [] start
  | step {xs s a t} : Run xs s → (a,t) ∈ next s → Run (a :: xs) t

structure Trail where
  state : S
  rev : List A
  legal : Run next start rev state

variable {next start}

private def extend (w : Trail next start) : List (Trail next start) :=
  (next w.state).attach.map fun e ↦ ⟨e.val.2,e.val.1 :: w.rev,.step w.legal e.property⟩

private def fresh (seen : Finset S) : List (Trail next start) → List (Trail next start)
  | [] => []
  | w :: ws => if w.state ∈ seen then fresh seen ws else w :: fresh (insert w.state seen) ws

private theorem fresh_sub (seen : Finset S) (ws : List (Trail next start)) :
    fresh seen ws ⊆ ws := by
  induction ws generalizing seen with
  | nil => simp [fresh]
  | cons w ws ih =>
    by_cases h : w.state ∈ seen
    · exact (by simpa [fresh,h] using (ih seen).trans (List.subset_cons_self ..))
    · simpa [fresh,h] using List.cons_subset_cons w (ih (insert w.state seen))

private def keys (ws : List (Trail next start)) := (ws.map Trail.state).toFinset

private theorem fresh_outside (seen : Finset S) (ws : List (Trail next start)) :
    ∀ w ∈ fresh seen ws, w.state ∉ seen := by
  induction ws generalizing seen with
  | nil => simp [fresh]
  | cons w ws ih =>
    by_cases h : w.state ∈ seen
    · simpa [fresh,h] using ih seen
    · rw [fresh,if_neg h]
      intro v hv
      rcases List.mem_cons.mp hv with rfl | rest
      · exact h
      · exact fun mem ↦ ih (insert w.state seen) _ rest (Finset.mem_insert_of_mem mem)

private theorem fresh_keys (seen : Finset S) (ws : List (Trail next start)) :
    seen ∪ keys (fresh seen ws) = seen ∪ keys ws := by
  induction ws generalizing seen with
  | nil => rfl
  | cons w ws ih =>
    by_cases h : w.state ∈ seen
    · rw [fresh,if_pos h,ih]
      ext x
      simp [keys]
      grind
    · have eq := ih (insert w.state seen)
      ext x
      have iff := Finset.ext_iff.mp eq x
      simp [fresh,h,keys] at iff ⊢
      grind

variable (goal : S → Bool)

private structure Layer (next : S → List (A × S)) (start : S) (goal : S → Bool) (k : Nat) where
  old : Finset S
  front : List (Trail next start)
  initial : start ∈ old ∪ keys front
  closed : ∀ s ∈ old, ∀ e ∈ next s, e.2 ∈ old ∪ keys front
  passed : ∀ {xs s}, Run next start xs s → xs.length < k → s ∈ old
  rejected : ∀ s ∈ old, goal s = false
  depth : ∀ w ∈ front, w.rev.length ≤ k
  newState : ∀ w ∈ front, w.state ∉ old
  population : k ≤ old.card
  reached : ∀ s ∈ old, ∃ xs, Run next start xs s

private theorem Layer.covered {k} (l : Layer next start goal k) {xs s}
    (r : Run next start xs s) (len : xs.length ≤ k) : s ∈ l.old ∪ keys l.front := by
  cases r with
  | nil => exact l.initial
  | step prev edge => exact l.closed _ (l.passed prev (by simpa using len)) _ edge

private theorem Layer.grows {k} (l : Layer next start goal k) (nonempty : l.front ≠ []) :
    k < (l.old ∪ keys l.front).card := by
  let w := l.front.head nonempty
  have member : w ∈ l.front := List.head_mem nonempty
  have incl : insert w.state l.old ⊆ l.old ∪ keys l.front := by
    apply Finset.insert_subset_iff.mpr
    exact ⟨Finset.mem_union_right _ (List.mem_toFinset.mpr (List.mem_map_of_mem member)),
      Finset.subset_union_left⟩
  have h := Finset.card_le_card incl
  rw [Finset.card_insert_of_notMem (l.newState w member)] at h
  exact (Nat.succ_le_succ l.population).trans h

private theorem Layer.reached_seen {k} (l : Layer next start goal k) {s}
    (h : s ∈ l.old ∪ keys l.front) : ∃ xs, Run next start xs s := by
  rcases Finset.mem_union.mp h with old | pending
  · exact l.reached _ old
  · obtain ⟨w,_,rfl⟩ := List.mem_map.mp (List.mem_toFinset.mp pending)
    exact ⟨w.rev,w.legal⟩

private def Layer.advance {k} (l : Layer next start goal k) (nonempty : l.front ≠ [])
    (absent : ∀ w ∈ l.front, goal w.state = false) : Layer next start goal (k+1) := by
  let seen := l.old ∪ keys l.front
  let children := l.front.flatMap extend
  let front := fresh seen children
  have retains : seen ⊆ seen ∪ keys front := Finset.subset_union_left
  refine ⟨seen,front,retains l.initial,?_,?_,?_,?_,fresh_outside seen children,
    l.grows goal nonempty, fun _ h ↦ l.reached_seen goal h⟩
  · intro s hs e he
    rcases Finset.mem_union.mp hs with old | pending
    · exact retains (l.closed s old e he)
    · obtain ⟨w,hw,rfl⟩ := List.mem_map.mp (List.mem_toFinset.mp pending)
      rw [show seen ∪ keys front = seen ∪ keys children from fresh_keys ..]
      apply Finset.mem_union_right
      apply List.mem_toFinset.mpr
      apply List.mem_map.mpr
      let child : Trail next start := ⟨e.2,e.1 :: w.rev,.step w.legal he⟩
      exact ⟨child,List.mem_flatMap.mpr ⟨w,hw,List.mem_map.mpr ⟨⟨e,he⟩,List.mem_attach ..,rfl⟩⟩,rfl⟩
  · intro xs s r h
    exact l.covered goal r (by omega)
  · intro s hs
    rcases Finset.mem_union.mp hs with old | pending
    · exact l.rejected _ old
    · obtain ⟨w,hw,rfl⟩ := List.mem_map.mp (List.mem_toFinset.mp pending)
      exact absent w hw
  · intro w hw
    obtain ⟨parent,hp,child⟩ := List.mem_flatMap.mp (fresh_sub seen children hw)
    obtain ⟨e,_,rfl⟩ := List.mem_map.mp child
    exact Nat.succ_le_succ (l.depth parent hp)

inductive Result (next : S → List (A × S)) (start : S) (goal : S → Bool) (bound : Nat) where
  | found (walk : Trail next start) (meets : goal walk.state = true)
      (shortest : ∀ {xs s}, Run next start xs s → goal s = true → walk.rev.length ≤ xs.length)
  | impossible (noRoute : ∀ {xs s}, Run next start xs s → goal s = false)
  | limit (noShortRoute : ∀ {xs s}, Run next start xs s → xs.length ≤ bound → goal s = false)
      (many : ∃ visited : Finset S, bound < visited.card ∧ ∀ s ∈ visited, ∃ xs, Run next start xs s)

private def loop {k} (l : Layer next start goal k) (fuel : Nat) : Result next start goal (k+fuel) :=
  match hit : l.front.find? (fun w : Trail next start ↦ goal w.state) with
  | some w => .found w (List.find?_some (p := fun v : Trail next start ↦ goal v.state) hit) (by
      intro xs s r accept
      have h := l.depth w (List.mem_of_find?_eq_some hit)
      by_contra short
      have bad := l.rejected s (l.passed r (by omega))
      simp_all)
  | none => Id.run do
    have absent : ∀ w ∈ l.front, goal w.state = false := by simpa using List.find?_eq_none.mp hit
    if empty : l.front = [] then
      have closed {xs s} (r : Run next start xs s) : s ∈ l.old := by
        induction r with
        | nil => simpa [empty,keys] using l.initial
        | step _ e ih => simpa [empty,keys] using l.closed _ ih _ e
      return .impossible (fun r ↦ l.rejected _ (closed r))
    else
      let nextLayer := l.advance goal empty absent
      match fuel with
      | 0 =>
        return .limit (fun r len ↦ nextLayer.rejected _ (l.covered goal r len))
          ⟨_,l.grows goal empty,fun _ h ↦ l.reached_seen goal h⟩
      | Nat.succ n =>
        return (show k+1+n = k+(n+1) by omega) ▸ loop nextLayer n

def search (next : S → List (A × S)) (start : S) (goal : S → Bool) (fuel : Nat) :
    Result next start goal fuel :=
  let w : Trail next start := ⟨start,[],.nil⟩
  Nat.zero_add fuel ▸ loop goal (k := 0) ⟨∅,[w],by simp [keys,w],by simp,
    fun _ h ↦ False.elim (Nat.not_lt_zero _ h),by simp,by simp [w],by simp,by simp,by simp⟩ fuel

end QCCD.Distributed.PlacementSearch
