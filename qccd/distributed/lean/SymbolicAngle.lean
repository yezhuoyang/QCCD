import QCCD.OpenQASM.Expressions
import Mathlib.Tactic.Ring

namespace QCCD.Distributed.SymbolicAngle

open QCCD.OpenQASM

/-- Exact affine form for a raw target angle, with its QCCDCert real denotation. -/
structure Form (e : Expr) where
  constant : ℚ
  coeff : ℚ
  sound : ∀ env, e.denote env = (constant : ℝ) + (coeff : ℝ) * Real.pi

def reduce : (e : Expr) → Option (Form e)
  | .pi => some ⟨0, 1, by simp [Expr.denote]⟩
  | .rational n d => if d = 0 then none else
      some ⟨(n : ℚ) / d, 0, by simp [Expr.denote]⟩
  | .neg e => do
    let a ← reduce e
    return ⟨-a.constant, -a.coeff, by intro env; simp [Expr.denote, a.sound]; ring⟩
  | .add l r => do
    let a ← reduce l
    let b ← reduce r
    return ⟨a.constant+b.constant, a.coeff+b.coeff, by
      intro env; simp [Expr.denote, a.sound, b.sound]; ring⟩
  | .sub l r => do
    let a ← reduce l
    let b ← reduce r
    return ⟨a.constant-b.constant, a.coeff-b.coeff, by
      intro env; simp [Expr.denote, a.sound, b.sound]; ring⟩
  | .mul l r => do
    let a ← reduce l
    let b ← reduce r
    if h : a.coeff = 0 ∨ b.coeff = 0 then
      return ⟨a.constant*b.constant, a.constant*b.coeff + a.coeff*b.constant, by
        intro env; rcases h with h | h <;> simp [Expr.denote, a.sound, b.sound, h] <;> ring⟩
    else none
  | .div l r => do
    let a ← reduce l
    let b ← reduce r
    if h : b.coeff = 0 ∧ b.constant ≠ 0 then
      return ⟨a.constant/b.constant, a.coeff/b.constant, by
        intro env; simp [Expr.denote, a.sound, b.sound, h.1, div_eq_mul_inv]; ring⟩
    else none
  | _ => none

/-- An integer number of π/4 units, before periodic reduction. -/
structure Eighths (e : Expr) where
  count : Int
  exactAngle : ∀ env, e.denote env = (count : ℝ) * Real.pi / 4

def eighths (e : Expr) : Option (Eighths e) := do
  let a ← reduce e
  let k := (4 * a.coeff).num
  if h : a.constant = 0 ∧ (k : ℚ) = 4 * a.coeff then
    return ⟨k, by
      intro env
      have hk : (k : ℝ) = 4 * (a.coeff : ℝ) := by exact_mod_cast h.2
      rw [a.sound, h.1, hk]
      push_cast
      ring⟩
  else none

end QCCD.Distributed.SymbolicAngle
