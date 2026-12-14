import LibraryCodesign

/-! Exact source-specific compilation from signed native blocks and checked relay fragments. -/
namespace QCCD.Distributed.CircuitPortfolio

open Lean QCCD.OpenQASM LibraryLanguage LibraryController NativeCoverSearch PlacementCover

structure Fragment (d : Nat) extends RelayLibrary.Rule d where
  spans : List Nat
  consumes : original ≠ []

structure Expansion where
  hops : Word
  spans : List Nat
  deriving DecidableEq

def empty : Expansion := ⟨[], []⟩

def prepend {d} (r : Fragment d) (e : Expansion) : Expansion :=
  ⟨r.hops ++ e.hops, r.spans ++ e.spans⟩

/-- All ways to tile the logical input with installed relay fragments. -/
inductive Derives {d} (rules : List (Fragment d)) : Word → Expansion → Prop where
  | nil : Derives rules [] empty
  | cons {r rest e} : r ∈ rules → Derives rules rest e →
      Derives rules (r.original ++ rest) (prepend r e)

theorem derives_same {d rules src e} (h : @Derives d rules src e) : Bridge.Same d src e.hops := by
  induction h with
  | nil => intro n hn env ρ; rfl
  | @cons r rest e hr h ih => exact Bridge.append_same r.correct ih

/-- One row per source suffix. Equivalent fragmentations share the resulting expansion. -/
def table {d} (rules : List (Fragment d)) : Word → List (List Expansion)
  | [] => [[empty]]
  | g :: gs =>
    let rest := table rules gs
    let results := rules.flatMap fun r ↦
      let n := r.original.length
      if r.original ++ (g :: gs).drop n = g :: gs then
        ((rest[n-1]?).getD []).map (prepend r)
      else []
    results.eraseDups :: rest

private theorem drop_tail {α} {g : α} {gs : List α} {r tail : List α}
    (ne : r ≠ []) (eq : r ++ tail = g :: gs) :
    gs.drop (r.length - 1) = tail := by
  cases r with
  | nil => contradiction
  | cons x xs =>
    have h := (List.cons.inj eq).2
    simp [← h]

theorem table_exact {d} (rules : List (Fragment d)) (src : Word) (i : Nat) (hi : i ≤ src.length)
    (e : Expansion) : e ∈ ((table rules src)[i]?).getD [] ↔ Derives rules (src.drop i) e := by
  induction src generalizing i e with
  | nil =>
    have : i = 0 := by simpa using hi
    subst i
    simp only [table, List.getElem?_cons_zero, Option.getD_some, List.mem_singleton, List.drop_zero]
    constructor
    · rintro rfl; exact .nil
    · intro h
      generalize eq : ([] : Word) = s at h
      cases h with
      | nil => rfl
      | @cons r rest es hr _ =>
        have zero := List.append_eq_nil_iff.mp eq.symm
        exact False.elim (r.consumes zero.1)
  | cons g gs ih =>
    cases i with
    | succ k =>
      simpa [table, List.drop_succ_cons] using ih k (by simpa using hi) e
    | zero =>
      simp only [table, List.getElem?_cons_zero, Option.getD_some, List.drop_zero, List.mem_eraseDups,
        List.mem_flatMap]
      constructor
      · rintro ⟨r, hr, he⟩
        split at he
        next eq =>
          obtain ⟨v, hv, rfl⟩ := List.mem_map.mp he
          have le : r.original.length - 1 ≤ gs.length := by
            have h := congrArg List.length eq
            simp only [List.length_append, List.length_cons] at h
            omega
          have h := (ih _ le _).mp hv
          rw [drop_tail r.consumes eq] at h
          exact eq ▸ Derives.cons hr h
        next => contradiction
      · intro h
        generalize eq : g :: gs = s at h
        cases h with
        | nil => contradiction
        | @cons r rest v hr hv =>
          refine ⟨r, hr, ?_⟩
          have tail := drop_tail r.consumes eq.symm
          simp only [List.drop_left, if_true]
          apply List.mem_map.mpr
          refine ⟨v, ?_, rfl⟩
          have le : r.original.length - 1 ≤ gs.length := by
            have h := congrArg List.length eq
            simp only [List.length_cons, List.length_append] at h
            omega
          exact (ih _ le _).mpr (tail.symm ▸ hv)

end QCCD.Distributed.CircuitPortfolio
