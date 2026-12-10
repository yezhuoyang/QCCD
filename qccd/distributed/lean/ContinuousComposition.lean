import PulseProduct

/-! Composition of physically interleaved, exactly checked gate programs on data and work ions. -/
namespace QCCD.Distributed.ContinuousComposition

open QCCD.Native.Quantum NativeBranch PulseOrder PulseProduct
open QCCD.Dynamic.TimeOrder

private theorem lift_one {k n} (f : Fin k ↪ Fin n) :
    RegisterSlice.lift f 1 = 1 := by
  classical
  ext x y
  rw [RegisterSlice.lift_apply]
  simp only [Matrix.one_apply]
  by_cases h : x = y
  · simp [h]
  · have dis : ¬(x ∘ f = y ∘ f ∧ (RegisterSlice.split f x).2 = (RegisterSlice.split f y).2) :=
      fun p ↦ h ((RegisterSlice.equiv f).injective (Prod.ext p.1 p.2))
    split_ifs <;> simp_all

private theorem moved {k n} (f : Fin k ↪ Fin n) {ls gs} (h : List.Forall₂ (Relocated f) ls gs) :
    RegisterSlice.lift f (product k ls) = product n gs := by
  simpa only [product, lift_one] using relocate_program f h 1

def Clean {n} (work : Fin n → Prop) (v : Reg n) :=
  ∀ x z, ¬(∀ i, work i → x i = 0) → v x z = 0

private theorem data_preserves {n} {work : Fin n → Prop} {o : Op} (v : Reg n)
    (free : ∀ i, work i → i.val ∉ wires o) (hv : Clean work v) :
    Clean work (operator n o * v) := by
  classical
  intro x z bad
  obtain ⟨i, hi, bit⟩ : ∃ i, work i ∧ x i ≠ 0 := by simpa using bad
  apply Finset.sum_eq_zero
  intro y _
  change operator n o x y * v y z = 0
  by_cases empty : ∀ j, work j → y j = 0
  · have diff : x i ≠ y i := fun h ↦ bit (h.trans (empty i hi))
    rw [(operator_local n o).1 x y ⟨i, free i hi, diff⟩, zero_mul]
  · rw [hv y z empty, mul_zero]

/-- Evidence required from a physical gate binding. The scalar is fixed before choosing
the circuit's input state. The slot predicate allows arbitrary spectator qubits. -/
structure Call (n : Nat) (work : Fin n → Prop) where
  input : Input
  placement : Fin input.width ↪ Fin n
  physical : List Op
  relabel : List.Forall₂ (Relocated placement) input.native physical
  sourceLocal : Op
  sourceGate : Op
  sourceCode : input.source = [sourceLocal]
  sourceRename : Relocated placement sourceLocal sourceGate
  dataOnly : ∀ i, work i → i.val ∉ wires sourceGate
  cleanIn : ∀ x : Basis n, (∀ i, work i → x i = 0) → basisNumber _ (x ∘ placement) < 2^input.dataWidth
  a : Amp
  b : Amp
  ratio : gateCheck input = some (a,b)
  nativeOK : Checked input input.native
  sourceOK : Checked input input.source

private def rename? {k n} (f : Fin k ↪ Fin n) (o : Op) : Option Op :=
  if q : o.q < k then
    if binary o then
      if t : o.t < k then some {o with q := f ⟨o.q,q⟩, t := f ⟨o.t,t⟩} else none
    else some {o with q := f ⟨o.q,q⟩}
  else none

private theorem rename_sound {k n} {f : Fin k ↪ Fin n} {o g} (h : rename? f o = some g) :
    Relocated f o g := by
  unfold rename? at h
  split at h
  next q =>
    split at h
    next two =>
      split at h
      next t => cases h; exact .pair _ q t two
      next => contradiction
    next one => cases h; exact .unary _ q (by simpa using one)
  next => contradiction

private theorem rename_list {k n} {f : Fin k ↪ Fin n} {ls gs : List Op}
    (h : ls.mapM (rename? f) = some gs) : List.Forall₂ (Relocated f) ls gs := by
  induction ls generalizing gs with
  | nil => simp at h; subst gs; exact .nil
  | cons o os ih =>
    cases ho : rename? f o with
    | none => simp [List.mapM_cons, ho] at h
    | some g =>
      cases hs : os.mapM (rename? f) with
      | none => simp [List.mapM_cons, ho, hs] at h
      | some tail =>
        simp [List.mapM_cons, ho, hs] at h
        subst gs
        exact .cons (rename_sound ho) (ih hs)

def sourceOp (g : PulseOrder.Gate) : Op :=
  ⟨g.name, g.wires[0]!, if g.name == "CX" then g.wires[1]! else 1, 0, 0⟩

private def requireProof (p : Prop) [Decidable p] : Option (PLift p) :=
  if h : p then some ⟨h⟩ else none

/-- Construct the proof-carrying call directly from a decoded physical subsequence and
its ordered ion addresses. The finite cleanliness test ranges over the gate register only. -/
def bind (n : Nat) (work : Fin n → Bool) (g : PulseOrder.Gate) (ions : List Nat) (gs : List Op) :
    Option (Call n (fun i ↦ work i = true)) := do
  let w := callInput ions g gs
  guard (ions.length ≤ 4 && !g.wires.isEmpty)
  let ⟨nd⟩ ← requireProof ions.Nodup
  let ⟨bounded⟩ ← requireProof (∀ i : Fin ions.length, ions.get i < n)
  let f : Fin w.width ↪ Fin n := ⟨fun i ↦ ⟨ions.get i, bounded i⟩,
    fun _ _ eq ↦ nd.injective_get (congrArg Fin.val eq)⟩
  let s : Op := ⟨g.name, 0, 1, 0, 0⟩
  let actual := sourceOp g
  let ⟨src⟩ ← requireProof (rename? f s = some actual)
  let ⟨native⟩ ← requireProof (w.native.mapM (rename? f) = some gs)
  let ⟨free⟩ ← requireProof (∀ i : Fin n, work i = true → i.val ∉ wires actual)
  let ⟨init⟩ ← requireProof (∀ y : Basis w.width, (∀ i, work (f i) = true → y i = 0) →
    basisNumber _ y < 2^w.dataWidth)
  match hr : gateCheck w with
  | none => none
  | some (a,b) =>
    let ⟨hn⟩ ← requireProof (checkProduct w w.native = true)
    let ⟨hs⟩ ← requireProof (checkProduct w w.source = true)
    return ⟨w, f, gs, rename_list native, s, actual, rfl, rename_sound src, free,
      fun x empty ↦ init (x ∘ f) (fun i hw ↦ empty (f i) hw), a, b, hr,
      (checkProduct_iff _ _).mp hn, (checkProduct_iff _ _).mp hs⟩

theorem one_call {n work} (c : Call n work) (v : Reg n) (hv : Clean work v) :
    gain c.a c.b ≠ 0 ∧ product n c.physical * v = gain c.a c.b • (operator n c.sourceGate * v) := by
  have h := product_call c.ratio c.nativeOK c.sourceOK c.placement v
    (fun x z bad ↦ hv x z (fun empty ↦ bad (c.cleanIn x empty)))
  rw [moved _ c.relabel, c.sourceCode, moved _ (.cons c.sourceRename .nil)] at h
  simpa [product] using h

private theorem run_mul (n : Nat) (ops : List Op) (a v : Reg n) :
    ops.foldl (fun acc o ↦ operator n o * acc) (a * v) =
      ops.foldl (fun acc o ↦ operator n o * acc) a * v := by
  induction ops generalizing a with
  | nil => rfl
  | cons o rest ih => simp only [List.foldl_cons, ← mul_assoc, ih]

private theorem run_one (n : Nat) (ops : List Op) (v : Reg n) :
    ops.foldl (fun acc o ↦ operator n o * acc) v = product n ops * v := by
  simpa [product] using run_mul n ops 1 v

private theorem serial_calls {n work} (cs : List (Call n work)) (v : Reg n) (hv : Clean work v) :
    let k := (cs.map fun c ↦ gain c.a c.b).prod
    let ideal := cs.foldl (fun acc c ↦ operator n c.sourceGate * acc) v
    k ≠ 0 ∧ Clean work ideal ∧
    (cs.flatMap Call.physical).foldl (fun acc o ↦ operator n o * acc) v = k • ideal := by
  induction cs generalizing v with
  | nil => simp [hv]
  | cons c rest ih =>
    obtain ⟨nz, first⟩ := one_call c v hv
    obtain ⟨nr, clean, tail⟩ := ih (operator n c.sourceGate * v) (data_preserves _ c.dataOnly hv)
    simp only [List.map_cons, List.prod_cons, List.foldl_cons, List.flatMap_cons, List.foldl_append]
    refine ⟨mul_ne_zero nz nr, clean, ?_⟩
    rw [run_one n c.physical, first, run_one, Matrix.mul_smul, ← run_one, tail, smul_smul]

/-- For every finite sequence of correctly bound calls on any register, the whole
chronological branch has the source operator up to a single nonzero, input-independent scalar.
All the work ions are clean at the end. -/
theorem continuous_correct {n work} (cs : List (Call n work)) (trace : List Pulse)
    (serial : Serializable trace)
    (cover : (byStart Pulse.job trace).map Pulse.op = cs.flatMap Call.physical)
    (v : Reg n) (hv : Clean work v) :
    let k := (cs.map fun c ↦ gain c.a c.b).prod
    let ideal := cs.foldl (fun acc c ↦ operator n c.sourceGate * acc) v
    k ≠ 0 ∧ Clean work ideal ∧
    Dynamic.TimeOrder.execute (fun p acc ↦ operator n p.op * acc) trace v = k • ideal := by
  rw [serial_operator serial]
  have h := serial_calls cs v hv
  rw [← cover, List.foldl_map] at h
  exact h

def isWork (data physical : Nat) {n} (i : Fin n) : Bool := data ≤ i.val && i.val < physical

/-- The decoder can only return this object with proofs of whole-trace coverage and
source-operand agreement. Reference ions beyond the physical register can start arbitrarily. -/
structure Certified where
  data : Nat
  physical : Nat
  spectators : Nat
  trace : List Pulse
  source : List PulseOrder.Gate
  calls : List (Call (physical + spectators) (fun i ↦ isWork data physical i = true))
  serial : Serializable trace
  cover : (byStart Pulse.job trace).map Pulse.op = calls.flatMap Call.physical
  operands : calls.map Call.sourceGate = source.map sourceOp

theorem certified_branch (p : Certified) (v : Reg (p.physical + p.spectators))
    (hv : Clean (fun i ↦ isWork p.data p.physical i = true) v) :
    let n := p.physical + p.spectators
    let k := (p.calls.map fun c ↦ gain c.a c.b).prod
    let ideal := p.source.foldl (fun acc g ↦ operator n (sourceOp g) * acc) v
    k ≠ 0 ∧ Clean (fun i ↦ isWork p.data p.physical i = true) ideal ∧
      Dynamic.TimeOrder.execute (fun pulse acc ↦ operator n pulse.op * acc) p.trace v = k • ideal := by
  have h := continuous_correct p.calls p.trace p.serial p.cover v hv
  have eq : p.calls.foldl (fun acc c ↦ operator _ c.sourceGate * acc) v =
      p.source.foldl (fun acc g ↦ operator _ (sourceOp g) * acc) v := by
    have em := congrArg (fun l : List Op ↦ l.foldl (fun acc o ↦ operator _ o * acc) v) p.operands
    simpa [List.foldl_map] using em
  dsimp only at h ⊢
  rwa [eq] at h

/-- Construct evidence for the full circuit theorem from the decoded timed packets. -/
def certifyDecoded (p : DecodedTrace) (spectators : Nat := 0) : Except String Certified := do
  let n := p.width + spectators
  let work : Fin n → Bool := isWork p.data p.width
  let mut calls := []
  for (s,id) in p.calls.zipIdx do
    let some c := bind n work s.gate s.ions s.physical |
      throw s!"native columns disagree with source gate {id} or its physical binding is invalid"
    calls := c :: calls
  let cs := calls.reverse
  if serial : Serializable p.trace then
    if covers : (byStart Pulse.job p.trace).map Pulse.op = cs.flatMap Call.physical then
      if operands : cs.map Call.sourceGate = p.source.map sourceOp then
        return ⟨p.data,p.width,spectators,p.trace,p.source,cs,serial,covers,operands⟩
      else throw "bound gates differ from source operands"
    else throw "bound gate programs do not reproduce the whole pulse trace"
  else throw "interleaved calls reverse two pulses on the same ion"

open Lean in
def verifyFile (j : Json) : Except String Json := do
  let decoded ← decodeTrace j
  let p ← certifyDecoded decoded decoded.data
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.ContinuousComposition.certified_branch"),
    ("orderTheorem", toJson "QCCD.Distributed.PulseOrder.grouped_operator"),
    ("columnTheorem", toJson "QCCD.Distributed.PulseOrder.embedded_call"),
    ("productTheorem", toJson "QCCD.Distributed.PulseProduct.product_call"),
    ("pulses", toJson p.trace.length), ("sourceGates", toJson p.source.length),
    ("referenceIons", toJson p.spectators),
    ("inputColumns", toJson ((p.source.map fun g ↦ 2^g.wires.length : List Nat).sum))]

end QCCD.Distributed.ContinuousComposition

open Lean QCCD.Distributed.ContinuousComposition in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CONTINUOUS_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok receipt => IO.println receipt.compress
    | .error msg => throw (IO.userError msg)
