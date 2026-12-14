import BlockPrefetch
import Mathlib.Algebra.BigOperators.Group.Finset.Basic

namespace QCCD.Distributed.PrefetchSolver

open BlockPrefetch
open scoped BigOperators

/-- A native predecessor, carrying its membership in the exact timing graph. -/
private abbrev Incoming (g : Graph) := (i : Fin g.size) × {e : Edge // e ∈ g[i]}

private def edges (g : Graph) : List (Incoming g) :=
  (List.finRange g.size).flatMap fun i ↦ g[i].attach.map fun e ↦ ⟨i,e⟩

private theorem includes (g : Graph) (i : Fin g.size) (e : Edge) (h : e ∈ g[i]) :
    (⟨i,⟨e,h⟩⟩ : Incoming g) ∈ edges g := by
  exact List.mem_flatMap.mpr ⟨i,List.mem_finRange _, List.mem_map.mpr
    ⟨⟨e,h⟩,List.mem_attach ..,rfl⟩⟩

private def wanted (t : Nat → Nat) (e : Edge) := ((t e.src : Int) + e.lag).toNat

private def room {g : Graph} (upper t : Nat → Nat) :=
  ∑ i : Fin g.size, (upper i - t i)

/-- Raising a violated coordinate strictly consumes the room under a known feasible clock. -/
private theorem decreases {g : Graph} {upper t : Nat → Nat} (v : Fin g.size) (next : Nat)
    (greater : t v < next) (cap : next ≤ upper v) :
    room (g := g) upper (Function.update t v next) < room (g := g) upper t := by
  apply Finset.sum_lt_sum
  · intro i _
    by_cases same : i = v
    · subst i; simp [Function.update, Nat.sub_le_sub_left greater.le]
    · have ne : (i : Nat) ≠ v := fun h ↦ same (Fin.ext h)
      simp [Function.update,ne]
  · refine ⟨v, Finset.mem_univ _, ?_⟩
    simp only [Function.update_self]
    omega

private def search (g : Graph) (upper : Nat → Nat) (feasible : Legal g upper)
    (t : Nat → Nat) (lower : ∀ other, Legal g other → ∀ i, t i ≤ other i) :
    {best : Nat → Nat // Legal g best ∧ ∀ other, Legal g other → ∀ i, best i ≤ other i} :=
  match found : (edges g).find? (fun p ↦ t p.1 < wanted t p.2.val) with
  | none => ⟨t, by
      intro i e mem
      have none := List.find?_eq_none.mp found ⟨i,⟨e,mem⟩⟩ (includes g i e mem)
      simp [wanted] at none
      omega, lower⟩
  | some ⟨i,⟨e,mem⟩⟩ =>
    let next := wanted t e
    have grow : t i < next := by
      have h := List.find?_some (p := fun p : Incoming g ↦ decide (t p.1 < wanted t p.2.val)) found
      exact of_decide_eq_true h
    have bounded (other : Nat → Nat) (ok : Legal g other) : next ≤ other i := by
      have h := ok i e mem
      have lo := lower other ok e.src
      dsimp [next,wanted]
      omega
    search g upper feasible (Function.update t i next) (by
      intro other ok j
      by_cases eq : j = i
      · subst j; simpa only [Function.update_self] using bounded other ok
      · simpa only [Function.update_of_ne eq] using lower other ok j)
termination_by room (g := g) upper t
decreasing_by exact decreases i next grow (bounded upper feasible)

/-- For every graph with a feasible serial baseline the scheduler terminates and computes
    a feasible clock no later at any coordinate than any alternative. -/
def solve (g : Graph) (upper : Nat → Nat) (feasible : Legal g upper) :=
  search g upper feasible (fun _ ↦ 0) (fun _ _ _ ↦ Nat.zero_le _)

theorem solve_earliest (g : Graph) (upper : Nat → Nat) (feasible : Legal g upper) :
    Legal g (solve g upper feasible).val ∧
    ∀ other, Legal g other → ∀ i, (solve g upper feasible).val i ≤ other i :=
  (solve g upper feasible).property

open Lean EndpointClock in
/-- Solve from the original clocks alone, independently of any proposed times or witnesses. -/
def verify (j : Json) : Except String Json := do
  let clocks ← j.getObjValAs? (List Clock) "clocks"
  let b ← build clocks
  let g := b.graph
  let upper := tick b.serial
  if feasible : ∀ i : Fin g.size, ∀ e ∈ g[i], (upper e.src : Int) + e.lag ≤ upper i then
    let best := (solve g upper feasible).val
    let ts := (List.range g.size).map best
    let mut rest := ts
    let mut starts : Array (List Nat) := #[]
    for clock in clocks do
      let (row, tail) := rest.splitAt clock.nodes.length
      starts := starts.push row
      rest := tail
    return Json.mkObj [("theorem", toJson (toString ``solve_earliest)), ("starts", toJson starts)]
  throw "serial controller schedule violates a timing constraint"

end QCCD.Distributed.PrefetchSolver

open Lean QCCD.Distributed.PrefetchSolver in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PREFETCH_SOLVER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress
