import NetworkProtocol

/-! An exact four-ion calculation for a teleportation-based CNOT. The full-register
embedding below extends the checked matrix identity to arbitrary spectator ions. -/
namespace QCCD.Distributed.RemoteTransfer

open QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence NetworkReadout

open scoped Kronecker

abbrev I2 := Matrix (Fin 2) (Fin 2) ℤ
abbrev I4 := Matrix (Fin 4) (Fin 4) ℤ
abbrev ZReg := Matrix (Basis 4) (Basis 4) ℤ

def zx : I2 := !![0,1;1,0]
def zz : I2 := !![1,0;0,-1]
def zh : I2 := !![1,1;1,-1]
def zcx : I4 := !![1,0,0,0;0,1,0,0;0,0,0,1;0,0,1,0]
def zm : Bool → I2
  | false => !![1,0;0,0]
  | true => !![0,0;0,1]
def zr : Bool → I2
  | false => !![1,0;0,0]
  | true => !![0,1;0,0]
def zbell (sign : Bool) : I4 := fun i j ↦
  if j ≠ 0 then 0 else if i = 1 then 1 else if i = 2 then (if sign then -1 else 1) else 0

inductive Op where
  | one (q : Fin 4) (A : I2)
  | two (c t : Fin 4) (A : I4)

def Op.integer : Op → ZReg
  | .one q A => fun x y ↦ if ∀ r, r ≠ q → x r = y r then A (x q) (y q) else 0
  | .two c t A => fun x y ↦ if ∀ r, r ≠ c → r ≠ t → x r = y r then
      A (pairIndex (x c) (x t)) (pairIndex (y c) (y t)) else 0

noncomputable def Op.embedded {n} (f : Fin 4 ↪ Fin n) : Op → Reg n
  | .one q A => embed1 (f q) (A.map (Int.cast : ℤ → ℂ))
  | .two c t A => embed2 (f c) (f t) (A.map (Int.cast : ℤ → ℂ))

private theorem reflected (o : Op) :
    o.integer.map (Int.cast : ℤ → ℂ) = o.embedded (Function.Embedding.refl _) := by
  ext x y
  cases o <;> simp [Op.integer, Op.embedded, embed1_apply, embed2_apply, Matrix.map_apply,
    funext_iff, Subtype.forall, and_imp]

private theorem relocated {n} (f : Fin 4 ↪ Fin n) (o : Op) :
    RegisterSlice.lift f (o.embedded (Function.Embedding.refl _)) = o.embedded f := by
  cases o <;> simp [Op.embedded, RegisterSlice.lift_embed1, RegisterSlice.lift_embed2]

private theorem lift_one {n} (f : Fin 4 ↪ Fin n) : RegisterSlice.lift f 1 = 1 := by
  change (1 ⊗ₖ (1 : Matrix (RegisterSlice.Rest f) (RegisterSlice.Rest f) ℂ)).submatrix
    (RegisterSlice.equiv f) (RegisterSlice.equiv f) = 1
  rw [Matrix.one_kronecker_one, Matrix.submatrix_one_equiv]

def code (sign m1 m2 : Bool) : List Op :=
  [.two 2 3 (zbell sign),.one 3 zx] ++ (if sign then [.one 2 zz] else []) ++
  [.two 0 2 zcx,.one 2 (zm m1),.one 2 (zr m1)] ++ (if m1 then [.one 3 zx] else []) ++
  [.two 3 1 zcx,.one 3 zh,.one 3 (zm m2),.one 3 (zr m2)] ++
  (if m2 then [.one 0 zz] else [])

def target : List Op := [.one 2 (zm false),.one 3 (zm false),.two 0 1 zcx]

private def number (x : Basis 4) : Fin 16 :=
  ⟨(x 0).val + 2*(x 1).val + 4*(x 2).val + 8*(x 3).val,
    by have := (x 0).isLt; have := (x 1).isLt; have := (x 2).isLt; have := (x 3).isLt; omega⟩
private def bits (i : Fin 16) : Basis 4 := fun q ↦ ⟨i.val / 2^q.val % 2, Nat.mod_lt _ (by decide)⟩

private theorem bits_number (x : Basis 4) : bits (number x) = x := by decide +kernel +revert

/-- Materialize each intermediate matrix so the eight branch checks use bounded local storage. -/
private abbrev Entries := Array (Array ℤ)

private def table (f : ZReg) : Entries :=
  Array.ofFn fun (i : Fin 16) ↦ Array.ofFn fun (j : Fin 16) ↦ f (bits i) (bits j)

private def matrix (rows : Entries) : ZReg :=
  fun x y ↦ (rows[(number x).val]!)[(number y).val]!

private theorem table_eq (f : ZReg) : matrix (table f) = f := by
  ext x y
  simp [matrix, table, bits_number]

private def entries : List Op → Entries
  | [] => table 1
  | o :: rest =>
    let tail := entries rest
    let head := table o.integer
    table (matrix tail * matrix head)

private def integerProduct (ops : List Op) : ZReg := matrix (entries ops)

private theorem integer_nil : integerProduct [] = 1 := table_eq _
private theorem integer_cons (o : Op) (rest : List Op) :
    integerProduct (o :: rest) = integerProduct rest * o.integer := by
  simp [integerProduct, entries, table_eq]

noncomputable def embeddedProduct {n} (f : Fin 4 ↪ Fin n) : List Op → Reg n
  | [] => 1
  | o :: rest => embeddedProduct f rest * o.embedded f

private theorem product_eq {n} (f : Fin 4 ↪ Fin n) (w : List Op) :
    RegisterSlice.lift f ((integerProduct w).map (Int.cast : ℤ → ℂ)) = embeddedProduct f w := by
  induction w with
  | nil =>
    rw [integer_nil, embeddedProduct, ← lift_one f]
    congr 1
    exact (Int.castRingHom ℂ).mapMatrix.map_one
  | cons o rest ih =>
    rw [integer_cons, embeddedProduct,
      show ((integerProduct rest * o.integer).map (Int.cast : ℤ → ℂ)) =
        (integerProduct rest).map (Int.cast : ℤ → ℂ) * o.integer.map (Int.cast : ℤ → ℂ)
        from (Int.castRingHom ℂ).mapMatrix.map_mul .., RegisterSlice.lift_mul, ih, reflected, relocated]

def correct (sign m1 m2 : Bool) : Bool :=
  let actual := entries (code sign m1 m2)
  let ideal := entries target
  (List.finRange 16).all fun x ↦ (List.finRange 16).all fun y ↦
    matrix actual (bits x) (bits y) == matrix ideal (bits x) (bits y)

/-- Equality on all 16 input columns includes the clean output and the annihilation of
dirty inputs by the factory's fresh-slot projection. -/
theorem transfer {n} (f : Fin 4 ↪ Fin n) {s a b} (ok : correct s a b = true) :
    embeddedProduct f (code s a b) = embeddedProduct f target := by
  have h : integerProduct (code s a b) = integerProduct target := by
    ext x y
    simpa [bits_number] using (List.all_eq_true.mp (List.all_eq_true.mp ok (number x) (by simp))
      (number y) (by simp))
  rw [← product_eq, ← product_eq, h]

end QCCD.Distributed.RemoteTransfer
