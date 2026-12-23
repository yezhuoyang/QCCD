/-! # Operations on named wires, and programs that run at several places at once

No library beyond Lean itself.  A state is an amplitude for every assignment of bits to wires,
over any commutative ring, so the wires a program never names (a reference system the data is
entangled with) are part of every statement below.

`act_comm`        two operations that share only wires they are diagonal on commute
`reorders_sound`  a list that a checker can rearrange into another has the same effect
`every_schedule`  if two runs give every place the same events in the same order, they have the
                  same effect, however the places' clocks interleave
-/
namespace QCCD.Distributed.IR
open Lean.Grind

section Wires
variable {W R : Type} [DecidableEq W] [CommRing R]

def upd (x : W → Bool) (t : W) (v : Bool) : W → Bool := fun w => if w = t then v else x w

/-- An operation reads the wires `zs` without disturbing them and acts on at most one wire `t`
with a matrix that depends on what it read.  Every gate, projection and reset used here has
this form; a pair of ions is made by two of them. -/
structure Op (W R : Type) where
  zs : List W
  t : Option W
  m : List Bool → Bool → Bool → R

def Op.act (o : Op W R) (φ : (W → Bool) → R) : (W → Bool) → R := fun x =>
  match o.t with
  | none => o.m (o.zs.map x) false false * φ x
  | some t => o.m (o.zs.map x) (x t) false * φ (upd x t false) +
      o.m (o.zs.map x) (x t) true * φ (upd x t true)

def Op.Free (a b : Op W R) : Prop :=
  (∀ t, a.t = some t → t ∉ b.zs ∧ b.t ≠ some t) ∧ (∀ t, b.t = some t → t ∉ a.zs)

theorem map_upd (zs : List W) (x : W → Bool) (t : W) (v : Bool) (h : t ∉ zs) :
    zs.map (upd x t v) = zs.map x := by
  apply List.map_congr_left
  intro w hw
  unfold upd
  split
  · subst_vars; contradiction
  · rfl

theorem upd_comm (x : W → Bool) {s t : W} (h : s ≠ t) (u v : Bool) :
    upd (upd x s u) t v = upd (upd x t v) s u := by
  funext w; unfold upd; grind

theorem act_comm (a b : Op W R) (h : a.Free b) (φ : (W → Bool) → R) :
    a.act (b.act φ) = b.act (a.act φ) := by
  funext x
  obtain ⟨h1, h2⟩ := h
  unfold Op.act
  cases ha : a.t with
  | none => cases hb : b.t with
    | none => simp only []; grind
    | some t =>
      simp only []
      rw [map_upd _ _ _ _ (h2 t hb), map_upd _ _ _ _ (h2 t hb)]; grind
  | some s => cases hb : b.t with
    | none =>
      simp only []
      rw [map_upd _ _ _ _ (h1 s ha).1, map_upd _ _ _ _ (h1 s ha).1]; grind
    | some t =>
      have ne : s ≠ t := by intro e; exact (h1 s ha).2 (by rw [hb, e])
      simp only []
      rw [map_upd _ _ _ _ (h1 s ha).1, map_upd _ _ _ _ (h1 s ha).1,
        map_upd _ _ _ _ (h2 t hb), map_upd _ _ _ _ (h2 t hb)]
      have e1 : ∀ v, upd x s v t = x t := by intro v; unfold upd; grind
      have e2 : ∀ v, upd x t v s = x s := by intro v; unfold upd; grind
      simp only [e1, e2, upd_comm x ne]; grind

/-- An operation is linear: a weight in front of the state stays in front of it. -/
theorem act_scale (o : Op W R) (k : R) (φ : (W → Bool) → R) :
    o.act (fun x => k * φ x) = fun x => k * o.act φ x := by
  funext x; unfold Op.act; cases o.t <;> simp only [] <;> grind

end Wires

section Traces
variable {α S : Type} [DecidableEq α] (act : α → S → S) (free : α → α → Bool)

def run (l : List α) (s : S) : S := l.foldl (fun s a => act a s) s

omit [DecidableEq α] in
@[simp] theorem run_nil (s : S) : run act [] s = s := rfl
omit [DecidableEq α] in
@[simp] theorem run_cons (a : α) (l : List α) (s : S) : run act (a :: l) s = run act l (act a s) := rfl
omit [DecidableEq α] in
theorem run_append (l r : List α) (s : S) : run act (l ++ r) s = run act r (run act l s) := by
  simp [run, List.foldl_append]

/-- Take `a` out of a list when everything in front of it may be done after it. -/
def pull (a : α) : List α → Option (List α)
  | [] => none
  | b :: l => if a = b then some l else if free a b then (pull a l).map (b :: ·) else none

def reorders : List α → List α → Bool
  | [], l => l.isEmpty
  | a :: t, l => match pull free a l with
    | some l' => reorders t l'
    | none => false

variable (P : α → Prop)

theorem pull_run (comm : ∀ a b, free a b = true → ∀ s, act a (act b s) = act b (act a s))
    (a : α) (l l' : List α) (s : S) (h : pull free a l = some l') :
    run act l s = run act l' (act a s) := by
  induction l generalizing l' s with
  | nil => simp [pull] at h
  | cons b l ih =>
    unfold pull at h
    split at h
    · subst_vars; simp at h; subst h; rfl
    · split at h
      · rename_i f
        cases hp : pull free a l with
        | none => simp [hp] at h
        | some r =>
          simp [hp] at h; subst h
          rw [run_cons, run_cons, ih r _ hp, comm a b f]
      · simp at h

theorem reorders_sound (comm : ∀ a b, free a b = true → ∀ s, act a (act b s) = act b (act a s))
    (t l : List α) (s : S) (h : reorders free t l = true) : run act t s = run act l s := by
  induction t generalizing l s with
  | nil => cases l with
    | nil => rfl
    | cons => simp [reorders] at h
  | cons a t ih =>
    unfold reorders at h
    split at h
    · rename_i l' hp
      rw [run_cons, pull_run act free comm a l l' s hp]
      exact ih _ _ h
    · simp at h

variable {U : Type} [DecidableEq U] (loc : α → List U)

/-- The program of one place: the events it takes part in, in order. -/
def at' (u : U) (l : List α) : List α := l.filter (fun a => decide (u ∈ loc a))

omit [DecidableEq α] in
theorem front (e : α) (ne : loc e ≠ []) (t : List α)
    (h : ∀ u ∈ loc e, ∃ tl, at' loc u t = e :: tl) :
    ∃ pre post, t = pre ++ e :: post ∧ ∀ f ∈ pre, ∀ u ∈ loc e, u ∉ loc f := by
  induction t with
  | nil =>
    obtain ⟨u, hu⟩ := List.exists_mem_of_ne_nil _ ne
    obtain ⟨tl, ht⟩ := h u hu
    simp [at'] at ht
  | cons f t ih =>
    by_cases meet : ∃ u ∈ loc e, u ∈ loc f
    · obtain ⟨u, hu, hf⟩ := meet
      obtain ⟨tl, ht⟩ := h u hu
      simp [at', hf] at ht
      exact ⟨[], t, by simp [ht.1], by simp⟩
    · have away : ∀ u ∈ loc e, u ∉ loc f := fun u hu hf => meet ⟨u, hu, hf⟩
      obtain ⟨pre, post, eq, far⟩ := ih (fun u hu => by
        obtain ⟨tl, ht⟩ := h u hu
        exact ⟨tl, by simpa [at', away u hu] using ht⟩)
      refine ⟨f :: pre, post, by simp [eq], ?_⟩
      intro g hg
      rcases List.mem_cons.mp hg with rfl | hg
      · exact away
      · exact far g hg

omit [DecidableEq α] in
theorem slide (e : α) (pre post : List α) (s : S)
    (comm : ∀ f ∈ pre, ∀ s, act e (act f s) = act f (act e s)) :
    run act (pre ++ e :: post) s = run act (pre ++ post) (act e s) := by
  induction pre generalizing s with
  | nil => rfl
  | cons f pre ih =>
    simp only [List.cons_append, run_cons]
    rw [ih _ (fun g hg => comm g (List.mem_cons_of_mem _ hg)), comm f List.mem_cons_self]

omit [DecidableEq α] in
/-- **Any schedule.**  `l` is one order of the whole computation.  Let `t` be any other run in
which every place `u` sees the same events in the same order.  Then `t` has the effect of `l`:
nothing depends on how long a factory took or which place was ahead. -/
theorem every_schedule
    (apart : ∀ a b, P a → P b → (∀ u ∈ loc a, u ∉ loc b) → ∀ s, act a (act b s) = act b (act a s))
    (somewhere : ∀ a, P a → loc a ≠ [])
    (l t : List α) (hl : ∀ a ∈ l, P a) (ht : ∀ a ∈ t, P a)
    (same : ∀ u, at' loc u t = at' loc u l) (s : S) : run act t s = run act l s := by
  induction l generalizing t s with
  | nil => cases t with
    | nil => rfl
    | cons a t =>
      obtain ⟨u, hu⟩ := List.exists_mem_of_ne_nil _ (somewhere a (ht a List.mem_cons_self))
      have := same u
      simp [at', hu] at this
  | cons e l ih =>
    have pe := hl e List.mem_cons_self
    obtain ⟨pre, post, eq, far⟩ := front loc e (somewhere e pe) t (fun u hu =>
      ⟨at' loc u l, by rw [same u]; simp [at', hu]⟩)
    subst eq
    have inT : ∀ f ∈ pre ++ post, P f := fun f hf => ht f (by
      rcases List.mem_append.mp hf with h | h
      · exact List.mem_append_left _ h
      · exact List.mem_append_right _ (List.mem_cons_of_mem _ h))
    rw [slide act e pre post s (fun f hf s => apart e f pe
      (ht f (List.mem_append_left _ hf)) (far f hf) s), run_cons]
    apply ih _ (fun a ha => hl a (List.mem_cons_of_mem _ ha)) inT
    intro u
    have h := same u
    by_cases hu : u ∈ loc e
    · have none : pre.filter (fun a => decide (u ∈ loc a)) = [] := by
        apply List.filter_eq_nil_iff.mpr
        intro f hf; simpa using far f hf u hu
      simp [at', List.filter_append, none, hu] at h ⊢
      exact h
    · simp [at', List.filter_append, hu] at h ⊢
      exact h

end Traces
end QCCD.Distributed.IR
