import PulseOrder
import Mathlib.NumberTheory.Zsqrtd.GaussianInt

/-! An executable exact local matrix for the physical pulse denotation. -/
namespace QCCD.Distributed.PulseProduct

open QCCD.Native.Quantum QCCD.Dynamic.Independence NativeBranch PulseOrder

private def gauss (a : Amp) : GaussianInt := ⟨a.1,a.2⟩
private theorem gauss_cast (a : Amp) : GaussianInt.toComplex (gauss a) = (⟨a.1,a.2⟩ : ℂ) :=
  GaussianInt.toComplex_def₂ _
private def little (i : Fin 4) := 2 * (i.val % 2) + i.val / 2

/-- Address the specified ions and require every spectator bit to stay unchanged. -/
def primitive (n : Nat) (o : Op) : Matrix (Basis n) (Basis n) GaussianInt := fun x y ↦
  if h : o.q < n then
    let q : Fin n := ⟨o.q,h⟩
    if binary o then
      if ht : o.t < n then
        let t : Fin n := ⟨o.t,ht⟩
        if ∀ i, i ≠ q ∧ i ≠ t → x i = y i then
          let r := little (pairIndex (x q) (x t))
          let c := little (pairIndex (y q) (y t))
          gauss ((column 2 c [{o with q := 0, t := 1}])[r]!)
        else 0
      else if x = y then 1 else 0
    else if ∀ i, i ≠ q → x i = y i then
      gauss ((column 1 (y q).val [{o with q := 0}])[(x q).val]!)
    else 0
  else if x = y then 1 else 0

theorem primitive_eq (n : Nat) (o : Op) :
    (primitive n o).map GaussianInt.toComplex = operator n o := by
  classical
  ext x y
  simp only [Matrix.map_apply, primitive, operator]
  split
  · split
    · split
      · rw [embed2_apply]
        simp only [funext_iff, Subtype.forall]
        split_ifs <;> simp [gauss_cast]
        all_goals rfl
      · simp [Matrix.one_apply, apply_ite]
    · rw [embed1_apply]
      simp only [funext_iff, Subtype.forall]
      split_ifs <;> simp [gauss_cast]
      all_goals rfl
  · simp [Matrix.one_apply, apply_ite]

def bits : (n : Nat) → Nat → Basis n
  | 0, _ => Fin.elim0
  | n+1, v => Fin.cons ⟨v%2, Nat.mod_lt _ (by decide)⟩ (bits n (v/2))

theorem bits_number (n : Nat) (x : Basis n) : bits n (basisNumber n x) = x := by
  induction n with
  | zero => exact Subsingleton.elim _ _
  | succ n ih =>
    funext i
    refine Fin.cases ?_ (fun j ↦ ?_) i
    · apply Fin.ext
      simp only [basisNumber, bits, Fin.cons_zero]
      have := (x 0).isLt
      omega
    · simp only [basisNumber, bits, Fin.cons_succ]
      have h : ((x 0).val + 2 * basisNumber n (fun i ↦ x i.succ)) / 2 =
          basisNumber n (fun i ↦ x i.succ) := by have := (x 0).isLt; omega
      rw [h, ih]

def pack {n} (v : Basis n → GaussianInt) : Array GaussianInt :=
  (Array.range (2^n)).map fun i ↦ v (bits n i)

def unpack (n : Nat) (a : Array GaussianInt) (x : Basis n) := a[basisNumber n x]!

theorem unpack_pack {n} (v : Basis n → GaussianInt) : unpack n (pack v) = v := by
  funext x
  unfold unpack pack
  rw [getElem!_pos ((Array.range (2^n)).map fun i ↦ v (bits n i)) (basisNumber n x)
    (by simpa using number_lt n x)]
  simp [bits_number]

/-- The fold carries a materialized column. Looking up the previous value never executes a
preceding instruction a second time. -/
def advance (n : Nat) (a : Array GaussianInt) (o : Op) :=
  pack ((primitive n o).mulVec (unpack n a))

def applyCode (n : Nat) (ops : List Op) (v : Basis n → GaussianInt) :=
  unpack n (ops.foldl (advance n) (pack v))

/-- The exact finite calculation acts by the chronological product of the same matrices
used in the interleaving theorem. -/
theorem applyCode_sound (n : Nat) (ops : List Op) (v : Basis n → GaussianInt) :
    (fun x ↦ GaussianInt.toComplex (applyCode n ops v x)) =
      ops.foldl (fun acc o ↦ (operator n o).mulVec acc) (fun x ↦ GaussianInt.toComplex (v x)) := by
  have aux (ls : List Op) (a : Array GaussianInt) :
      (fun x ↦ GaussianInt.toComplex (unpack n (ls.foldl (advance n) a) x)) =
      ls.foldl (fun acc o ↦ (operator n o).mulVec acc) (fun x ↦ GaussianInt.toComplex (unpack n a x)) := by
    induction ls generalizing a with
    | nil => rfl
    | cons o os ih =>
      simp only [List.foldl_cons, ih, advance, unpack_pack]
      congr 1
      funext x
      rw [← primitive_eq]
      simp [Matrix.mulVec, dotProduct]
  simpa only [applyCode, unpack_pack] using aux ops (pack v)

noncomputable def product (n : Nat) (code : List Op) : Reg n :=
  code.foldl (fun acc o ↦ operator n o * acc) 1

private theorem foldVec (n : Nat) (ops : List Op) (M : Reg n) (v : Basis n → ℂ) :
    ops.foldl (fun acc o ↦ (operator n o).mulVec acc) (M.mulVec v) =
      (ops.foldl (fun acc o ↦ operator n o * acc) M).mulVec v := by
  induction ops generalizing M with
  | nil => rfl
  | cons o os ih => simp only [List.foldl_cons, Matrix.mulVec_mulVec, ih]

def unit (n i : Nat) (x : Basis n) : GaussianInt := if basisNumber n x = i then 1 else 0

private theorem cast_unit (n : Nat) (y : Basis n) :
    (fun x ↦ GaussianInt.toComplex (unit n (basisNumber n y) x)) = Pi.single y 1 := by
  funext x
  by_cases h : x = y
  · subst x
    simp [unit]
  · have ne : basisNumber n x ≠ basisNumber n y := fun e ↦ h (by simpa [bits_number] using congrArg (bits n) e)
    simp [unit, ne, Pi.single_eq_of_ne h]

def Matching (w : Input) (code : List Op) (i : Nat) : Prop :=
  let v := applyCode w.width code (unit w.width i)
  let c := column w.width i code
  ∀ j : Fin (2^w.width), v (bits w.width j.val) = gauss (c[j.val]!)

instance (w code i) : Decidable (Matching w code i) := by unfold Matching; infer_instance

def Checked (w : Input) (code : List Op) : Prop :=
  ∀ i : Fin (2^w.dataWidth), Matching w code i.val

instance (w code) : Decidable (Checked w code) := by unfold Checked; infer_instance

@[noinline] private def compareRows (n : Nat) (a : Array GaussianInt) (c : Array Amp) : Bool :=
  (List.finRange (2^n)).all fun j ↦ unpack n a (bits n j.val) == gauss (c[j.val]!)

/-- Pass the materialized product column to the row comparison exactly once per input. -/
def checkProduct (w : Input) (code : List Op) : Bool :=
  (List.finRange (2^w.dataWidth)).all fun i ↦
    compareRows w.width (code.foldl (advance w.width) (pack (unit w.width i.val)))
      (column w.width i.val code)

theorem checkProduct_iff (w : Input) (code : List Op) :
    checkProduct w code = true ↔ Checked w code := by
  simp [checkProduct, compareRows, Checked, Matching, applyCode]

theorem product_column {w code} (ok : Checked w code) (x y : Basis w.width)
    (hy : basisNumber _ y < 2^w.dataWidth) :
    product w.width code x y = decoded w code x y := by
  have vec := applyCode_sound w.width code (unit _ (basisNumber _ y))
  rw [cast_unit] at vec
  have eq := foldVec w.width code 1 (Pi.single y 1)
  rw [Matrix.one_mulVec, Matrix.mulVec_single_one] at eq
  rw [eq] at vec
  have at_x := congrFun vec x
  have h := (ok ⟨_,hy⟩) ⟨_,number_lt _ x⟩
  simp only [bits_number] at h
  change _ = product w.width code x y at at_x
  rw [← at_x, h, gauss_cast]
  rfl

noncomputable def gain (a b : Amp) : ℂ := GaussianInt.toComplex (gauss b) / GaussianInt.toComplex (gauss a)

/-- For the same primitive matrices used by the physical-order theorem, every checked
local pulse program realizes its source gate on arbitrary data and clean assigned work. -/
theorem product_call {w a b} (ok : gateCheck w = some (a,b))
    (native : Checked w w.native) (source : Checked w w.source)
    {n} (f : Fin w.width ↪ Fin n) (v : Reg n)
    (ready : ∀ y z, ¬basisNumber _ (y ∘ f) < 2^w.dataWidth → v y z = 0) :
    gain a b ≠ 0 ∧ RegisterSlice.lift f (product w.width w.native) * v =
      gain a b • (RegisterSlice.lift f (product w.width w.source) * v) := by
  have replaceCol (code : List Op) (pass : Checked w code) :
      RegisterSlice.lift f (product w.width code) * v = RegisterSlice.lift f (decoded w code) * v := by
    simpa using RegisterSlice.clean_action f (fun y ↦ basisNumber _ y < 2^w.dataWidth)
      (product w.width code) (decoded w code) 1 (fun x y hy ↦ by simp [product_column pass x y hy]) v ready
  obtain ⟨nz, eq⟩ := embedded_call ok f v ready
  simp only [gain, gauss_cast]
  exact ⟨nz, by rw [replaceCol _ native, replaceCol _ source]; exact eq⟩

end QCCD.Distributed.PulseProduct

open Lean QCCD.Distributed.PulseProduct QCCD.Distributed.PulseOrder in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PRODUCT_INPUT" then
    let checked := verifyTraceWith (fun w ↦ checkProduct w w.native && checkProduct w w.source)
    match (Json.parse (← IO.FS.readFile path)).bind checked with
    | .ok receipt => IO.println (receipt.setObjVal! "productTheorem"
        (toJson "QCCD.Distributed.PulseProduct.product_call")).compress
    | .error msg => throw (IO.userError msg)
