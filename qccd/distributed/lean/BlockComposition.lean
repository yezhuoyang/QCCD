import NativeColumns
import PairAdmission
import QCCD.Native.Quantum.Embedding
import Mathlib.Tactic.FinCases
import Lean.Data.Json

/-! A clean two-ion work register allows the same certified native CNOT to be called again.
The full transition retains the dirty-input columns, so reset is a conclusion of the proof. -/
namespace QCCD.Distributed.BlockComposition

open Lean QCCD.Native.Quantum NativeBranch

abbrev Code := List Op
abbrev Library := Fin 8 → Code
abbrev Reg (n : Nat) := Matrix (Basis n) (Basis n) ℂ

-- QCCDCert orders the control bit first; NativeBranch numbers it as bit zero.
def little (x : Fin 4) := 2 * (x.val % 2) + x.val / 2
def cxRow (i : Fin 4) : Fin 4 := ![0, 1, 3, 2] i

def entry (code : Code) (input workIn output workOut : Fin 4) : Amp :=
  (column 4 (little input + 4 * workIn.val) code)[little output + 4 * workOut.val]!

def pivot (code : Code) := entry code 0 0 0 0

def CleanCX (code : Code) : Prop :=
  code.all (supported 4) = true ∧ pivot code ≠ (0, 0) ∧
  ∀ (i a o : Fin 4), entry code i 0 o a = if a = 0 ∧ o = cxRow i then pivot code else (0, 0)

instance (code : Code) : Decidable (CleanCX code) := by unfold CleanCX; infer_instance

def amplitude (p : Amp) : ℂ := ⟨p.1, p.2⟩

theorem nonzero {p : Amp} (h : p ≠ (0,0)) : amplitude p ≠ 0 := by
  intro eq
  apply h
  apply Prod.ext
  · have e : (p.1 : ℝ) = 0 := congrArg Complex.re eq
    exact_mod_cast e
  · have e : (p.2 : ℝ) = 0 := congrArg Complex.im eq
    exact_mod_cast e

noncomputable def slice (code : Code) (a b : Fin 4) : Matrix (Fin 4) (Fin 4) ℂ :=
  fun o i ↦ amplitude (entry code i a o b)

private theorem cx_entry (o i : Fin 4) : CX o i = if o = cxRow i then 1 else 0 := by
  fin_cases o <;> fin_cases i <;> rfl

theorem clean_column {code : Code} (h : CleanCX code) (b : Fin 4) :
    slice code 0 b = if b = 0 then amplitude (pivot code) • CX else 0 := by
  ext o i
  simp only [slice, h.2.2]
  by_cases hb : b = 0 <;> by_cases ho : o = cxRow i <;>
    simp [hb, ho, cx_entry, amplitude, Matrix.smul_apply] <;> rfl

abbrev Address := Nat × Nat
abbrev Occupied := Finset Address

-- The work basis is the finite set of module/slot addresses whose bit is one.
def workSet (p : Address × Address) (i : Fin 4) : Occupied :=
  ![∅, {p.1}, {p.2}, {p.1, p.2}] i

private theorem workSet_empty (p : Address × Address) (i : Fin 4) :
    workSet p i = ∅ ↔ i = 0 := by
  fin_cases i <;> simp [workSet]

def workBits (p : Address × Address) (w : Occupied) : Fin 4 :=
  if p.1 ∈ w then (if p.2 ∈ w then 3 else 1) else (if p.2 ∈ w then 2 else 0)

private theorem bits_or_spectators {p : Address × Address} {w : Occupied}
    (empty : w \ {p.1, p.2} = ∅) (live : w ≠ ∅) : workBits p w ≠ 0 := by
  by_cases a : p.1 ∈ w
  · by_cases b : p.2 ∈ w <;> simp [workBits, a, b]
  · by_cases b : p.2 ∈ w
    · simp [workBits, a, b]
    · have e : w = ∅ := by
        apply Finset.eq_empty_iff_forall_notMem.mpr
        intro q h
        have outside : q ∈ w \ {p.1, p.2} := by
          apply Finset.mem_sdiff.mpr
          exact ⟨h, by simp only [Finset.mem_insert, Finset.mem_singleton]; grind⟩
        simp [empty] at outside
      exact False.elim (live e)

inductive Call (n : Nat)
  | remote (control target : Fin n) (distinct : control ≠ target)
      (ports : Address × Address) (outcome : Fin 8)
  | localGate (gate : Reg n)

noncomputable def ideal {n} : Call n → Reg n
  | .remote c t _ _ _ => embed2 c t CX
  | .localGate u => u

noncomputable def scale {n} (lib : Library) : Call n → ℂ
  | .remote _ _ _ _ b => amplitude (pivot (lib b))
  | .localGate _ => 1

noncomputable def clean {n} (v : Reg n) (w : Occupied) : Reg n := if w = ∅ then v else 0

/-- The network register is carried between calls, including all its output sectors. -/
noncomputable def act {n} (lib : Library) (v : Occupied → Reg n) :
    Call n → Occupied → Reg n
  | .remote c t _ ports outcome, w =>
    let others := w \ {ports.1, ports.2}
    ∑ a : Fin 4, embed2 c t (slice (lib outcome) a (workBits ports w)) *
      v (others ∪ workSet ports a)
  | .localGate u, b => u * v b

def freePorts (p : Address × Address) (w : Occupied) : Prop := p.1 ∉ w ∧ p.2 ∉ w

instance (p w) : Decidable (freePorts p w) := by unfold freePorts; infer_instance

noncomputable def onFree {n} (p : Address × Address) (v : Occupied → Reg n) (w : Occupied) :=
  if freePorts p w then v w else 0

private theorem free_input (p : Address × Address) (w : Occupied) (a : Fin 4) :
    freePorts p ((w \ {p.1, p.2}) ∪ workSet p a) ↔ a = 0 := by
  fin_cases a <;> simp [freePorts, workSet]

/-- Other storage slots may already contain Bell pairs or be entangled with the data.
Only the two addressed factory work ions have to enter clean, and both leave clean. -/
theorem stored_pairs_frame {n} (lib : Library) (b : Fin 8) (ok : CleanCX (lib b))
    (c t : Fin n) (ct : c ≠ t) (p : Address × Address) (v : Occupied → Reg n) :
    act lib (onFree p v) (.remote c t ct p b) =
      onFree p (fun w ↦ amplitude (pivot (lib b)) • (embed2 c t CX * v w)) := by
  funext w
  simp only [act, onFree, free_input, mul_ite, mul_zero, Finset.sum_ite_eq',
    Finset.mem_univ, if_true, clean_column ok]
  by_cases a : p.1 ∈ w <;> by_cases d : p.2 ∈ w <;>
    simp [freePorts, workBits, a, d, workSet, embed2_smul]
  all_goals try simp [embed2]
  have rem : w \ {p.1, p.2} = w := by
    ext x
    simp only [Finset.mem_sdiff, Finset.mem_insert, Finset.mem_singleton]
    grind
  rw [rem]

theorem call_clean {n} (lib : Library) (ok : ∀ b, CleanCX (lib b)) (g : Call n) (v : Reg n) :
    act lib (clean v) g = clean (scale lib g • (ideal g * v)) := by
  funext b
  cases g with
  | localGate u => by_cases hb : b = ∅ <;> simp [act, clean, ideal, scale, hb]
  | remote c t _ p outcome =>
    by_cases hb : b = ∅
    · subst b
      simp [act, clean, workSet_empty, workBits, mul_ite, clean_column (ok outcome),
        ideal, scale, embed2_smul]
    · by_cases empty : b \ {p.1, p.2} = ∅
      · simp [act, clean, hb, empty, workSet_empty, mul_ite, clean_column (ok outcome),
          bits_or_spectators empty hb, embed2]
      · simp [act, clean, hb, Finset.union_eq_empty, empty]

/-- Every finite call sequence on arbitrary data and spectators has the source operator up to
a nonzero branch scalar. Both work ions finish in zero on every successful branch. -/
theorem compose {n} (lib : Library) (ok : ∀ b, CleanCX (lib b)) (calls : List (Call n))
    (v : Reg n) (z : ℂ) (hz : z ≠ 0) :
    ∃ k : ℂ, k ≠ 0 ∧ calls.foldl (act lib) (clean (z • v)) =
      clean (k • calls.foldl (fun acc g ↦ ideal g * acc) v) := by
  induction calls generalizing v z with
  | nil => exact ⟨z, hz, rfl⟩
  | cons g gs ih =>
    have hg : scale lib g ≠ 0 := by
      cases g with
      | localGate => exact one_ne_zero
      | remote _ _ _ _ b => exact nonzero (ok b).2.1
    simp only [List.foldl_cons, call_clean lib ok, Matrix.mul_smul, smul_smul]
    exact ih (ideal g * v) (scale lib g * z) (mul_ne_zero hg hz)

open QCCD.Dynamic.TimeOrder

def portPair (m : Circuit.Machine) (c t : Nat) (p : Circuit.Prep) : Address × Address :=
  ((m.homes[c]?.getD 0, p.slots.1), (m.homes[t]?.getD 0, p.slots.2))

noncomputable def lower (m : Circuit.Machine) (n : Nat) (u : Circuit.Unary) (choose : Circuit.Job → Fin 8)
    (j : Circuit.Job) : Call n :=
  match j.gate.wires with
  | [c,t] =>
    if h : c < n ∧ t < n ∧ c ≠ t ∧ j.prep.isSome then
      .remote ⟨c,h.1⟩ ⟨t,h.2.1⟩ (fun e ↦ h.2.2.1 (congrArg Fin.val e))
        (portPair m c t (j.prep.get h.2.2.2)) (choose j)
    else .localGate (Circuit.op n u j.gate CX)
  | _ => .localGate (Circuit.op n u j.gate CX)

theorem ideal_lower (m n u choose j) : ideal (lower m n u choose j) = Circuit.branchOp n u j := by
  rw [Circuit.branchOp_eq]
  unfold lower
  split
  next c t wires =>
    split
    next h => simp [ideal, Circuit.op, wires, h.1, h.2.1]
    next => rfl
  next => rfl

/-- Any schedule admitted by the distributed compiler can use the library in start-time order.
Local gates retain the operator semantics of the original compiler. -/
theorem scheduled {m source jobs} (okSchedule : Circuit.accept m source jobs = true)
    (lib : Library) (okLib : ∀ b, CleanCX (lib b)) (choose : Circuit.Job → Fin 8)
    (spectators : Nat) (u : Circuit.Unary) (initial : Reg (m.homes.length + spectators)) :
    let n := m.homes.length + spectators
    let calls := (byStart Circuit.Job.startNs jobs).map (lower m n u choose)
    ∃ z : ℂ, z ≠ 0 ∧ calls.foldl (act lib) (clean initial) =
      clean (z • Dynamic.TimeOrder.execute (fun g v ↦ Circuit.op n u g CX * v) source initial) := by
  dsimp only
  rw [← Circuit.compile_correct okSchedule spectators u initial]
  simpa [List.foldl_map, ideal_lower, Dynamic.TimeOrder.execute] using
    compose lib okLib ((byStart Circuit.Job.startNs jobs).map
      (lower m (m.homes.length + spectators) u choose)) initial 1 one_ne_zero

def admit (codes : Array Code) : Option Library :=
  if h : codes.size = 8 then
    let lib : Library := fun b ↦ codes[b.val]'(by rw [h]; exact b.isLt)
    if ∀ b, CleanCX (lib b) then some lib else none
  else none

theorem admit_sound {codes lib} (ok : admit codes = some lib) : ∀ b, CleanCX (lib b) := by
  unfold admit at ok
  split at ok
  · dsimp only at ok
    split at ok
    next h => cases ok; exact h
    next => contradiction
  · contradiction

private theorem map_insert_job (j : Circuit.Job × Nat) (xs : List (Circuit.Job × Nat)) :
    (Dynamic.TimeOrder.insert (fun p ↦ p.1.startNs) j xs).map Prod.fst =
      Dynamic.TimeOrder.insert Circuit.Job.startNs j.1 (xs.map Prod.fst) := by
  induction xs with
  | nil => rfl
  | cons p ps ih =>
    by_cases h : j.1.startNs ≤ p.1.startNs <;> simp [Dynamic.TimeOrder.insert, h, ih]

private theorem map_sorted_jobs (xs : List (Circuit.Job × Nat)) :
    (byStart (fun p ↦ p.1.startNs) xs).map Prod.fst = byStart Circuit.Job.startNs (xs.map Prod.fst) := by
  induction xs with
  | nil => rfl
  | cons p ps ih => simp [byStart, map_insert_job, ih]

def indexed (jobs : List Circuit.Job) :=
  byStart (fun p : Circuit.Job × Nat ↦ p.1.startNs) jobs.zipIdx

/-- Removing the source indices from the exported call order gives exactly the order in
`scheduled`, including ties between independent jobs. -/
theorem indexed_jobs (jobs : List Circuit.Job) :
    (indexed jobs).map Prod.fst = byStart Circuit.Job.startNs jobs := by
  simp [indexed, map_sorted_jobs]

def binding (m : Circuit.Machine) (item : Circuit.Job × Nat) : Json := Id.run do
  let (j,i) := item
  let fields := [("job", toJson i), ("gate", toJson j.gate.name), ("wires", toJson j.gate.wires)]
  match j.gate.wires, j.prep with
  | [c,t], some p =>
    let pair := portPair m c t p
    return Json.mkObj (("work", toJson [pair.1, pair.2]) :: fields)
  | _, _ => return Json.mkObj fields

def check (j : Json) : Except String Json := do
  let codes ← j.getObjValAs? (Array Code) "blocks"
  let some _ := admit codes | throw "incomplete library, wrong CNOT or nonzero work-ion output"
  let run ← j.getObjVal? "circuit"
  let schedule ← Circuit.runWitness run
  let m ← run.getObjValAs? Circuit.Machine "machine"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let calls ← j.getObjVal? "calls"
  unless calls == toJson ((indexed jobs).map (binding m)) do throw "incorrect call order, operands or work slots"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.BlockComposition.scheduled"),
    ("storageTheorem", toJson "QCCD.Distributed.BlockComposition.stored_pairs_frame"),
    ("branches", toJson codes.size), ("logicalSchedule", schedule)]

end QCCD.Distributed.BlockComposition

-- PairAdmission already exports a standalone main. This checker also typechecks as a library.
open Lean QCCD.Distributed.BlockComposition in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BLOCK_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind check with
    | .ok result => IO.println result.compress
    | .error e => throw (IO.userError e)
