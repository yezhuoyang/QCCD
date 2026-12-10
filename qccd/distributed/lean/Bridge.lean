import NetworkSemantics

/-! Certify strings of nearest-neighbor CNOTs on arbitrary, possibly entangled relay data. -/
namespace QCCD.Distributed.Bridge

open Lean QCCD.Native.Quantum QCCD.Dynamic QCCD.OpenQASM NetworkCircuit

abbrev Edge := Nat × Nat
def gate (e : Edge) := Normalized.Gate.cx e.1 e.2
def Valid (d : Nat) (e : Edge) := e.1 < d ∧ e.2 < d ∧ e.1 ≠ e.2
instance (d e) : Decidable (Valid d e) := by unfold Valid; infer_instance

private def flip {n} (c t : Fin n) (x : Basis n) := Function.update x t (x c + x t)

private theorem local_entry (a b j k : Fin 2) :
    CX (pairIndex a b) (pairIndex j k) = if j = a ∧ k = a+b then 1 else 0 := by
  fin_cases a <;> fin_cases b <;> fin_cases j <;> fin_cases k <;> rfl

private theorem entry {n} (c t : Fin n) (ne : c ≠ t) (x y : Basis n) :
    embed2 c t CX x y = if y = flip c t x then 1 else 0 := by
  classical
  have eq : y = flip c t x ↔ (y c = x c ∧ y t = x c + x t) ∧
      (fun i : {q : Fin n // q ≠ c ∧ q ≠ t} ↦ x i.val) = (fun i ↦ y i.val) := by
    constructor
    · rintro rfl
      simp [flip, ne, Function.update_of_ne]
      funext i
      simp [Function.update_of_ne i.property.2]
    · rintro ⟨⟨hc,ht⟩,hs⟩
      funext i
      by_cases a : i = c
      · subst i; simpa [flip,ne] using hc
      by_cases b : i = t
      · subst i; simpa [flip] using ht
      simpa [flip,b] using (congrFun hs ⟨i,a,b⟩).symm
  simp only [embed2, Matrix.submatrix_apply, splitPair, Matrix.kroneckerMap_apply,
    Matrix.one_apply, local_entry, eq]
  split <;> split <;> simp_all

private theorem flip_twice (a b : Fin 2) : a + (a + b) = b := by
  fin_cases a <;> fin_cases b <;> rfl

private theorem act {n} (c t : Fin n) (ne : c ≠ t) (ρ : RegisterDensity n)
    (x y : Basis n) :
    densityAction (embed2 c t CX) ρ x y = ρ (flip c t x) (flip c t y) := by
  classical
  simp [densityAction, Matrix.mul_apply, Matrix.conjTranspose_apply, entry c t ne]

private def full {n} (x : Basis n) (q : Nat) : Fin 2 := if h : q < n then x ⟨q,h⟩ else 0

def step {α} (add : α → α → α) (e : Edge) (v : Nat → α) :=
  Function.update v e.2 (add (v e.1) (v e.2))

def pull {α} (add : α → α → α) (es : List Edge) (v : Nat → α) :=
  es.foldr (step add) v

private theorem beyond {α} (add : α → α → α) {d es} (v : Nat → α)
    (ok : ∀ e ∈ es, Valid d e) {q} (hq : d ≤ q) : pull add es v q = v q := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have h := (ok e List.mem_cons_self).2.1
    have ne : q ≠ e.2 := by omega
    simpa [pull, step, ne] using ih (fun x hx ↦ ok x (List.mem_cons_of_mem _ hx))

private theorem ideal_word {d n es} (dn : d ≤ n) (valid : ∀ e ∈ es, Valid d e)
    (env : String → ℝ) (ρ : RegisterDensity n) (x y : Basis n) :
    ideal env (es.map gate) ρ x y =
      ρ (fun i ↦ pull (·+·) es (full x) i.val) (fun i ↦ pull (·+·) es (full y) i.val) := by
  induction es generalizing ρ with
  | nil => simp [ideal,pull,full]
  | cons e es ih =>
    obtain ⟨hc,ht,ne⟩ := valid e List.mem_cons_self
    have c : e.1 < n := by omega
    have t : e.2 < n := by omega
    have diff : (⟨e.1,c⟩ : Fin n) ≠ ⟨e.2,t⟩ := fun eq ↦ ne (congrArg Fin.val eq)
    change ideal env (es.map gate) (densityAction ((gate e).operator n env) ρ) x y = _
    rw [ih (fun a h ↦ valid a (List.mem_cons_of_mem _ h))]
    simp only [gate, Normalized.Gate.operator, registerCX, dif_pos c, dif_pos t, if_pos ne]
    rw [act _ _ diff]
    congr 1 <;> funext i <;> by_cases h : i.val = e.2
    all_goals simp [flip, pull, step, Function.update, Fin.ext_iff, h]

private def toggle (q : Nat) : List Nat → List Nat
  | [] => [q]
  | i :: xs => if q = i then xs else i :: toggle q xs

private def value (v : Nat → Fin 2) (xs : List Nat) := (xs.map v).sum

private theorem toggle_value (q v xs) : value v (toggle q xs) = v q + value v xs := by
  induction xs with
  | nil => simp [toggle,value]
  | cons i xs ih =>
    by_cases h : q = i
    · subst i; simp [toggle,value,flip_twice]
    · simpa [toggle,h,value,add_left_comm] using congrArg (v i + ·) ih

private def merge (a b : List Nat) := a.foldr toggle b
private theorem merge_value (a b v) : value v (merge a b) = value v a + value v b := by
  induction a with
  | nil => simp [merge,value]
  | cons i xs ih =>
    change value v (toggle i (merge xs b)) = _
    rw [toggle_value, ih]
    simp [value,add_assoc]

abbrev Rows := List (Nat × List Nat)
private def row (rs : Rows) (q : Nat) := (rs.lookup q).getD [q]

/-- Each row stores the input coordinates whose parity determines one output coordinate.
The map is materialized once per operation and does not enumerate quantum input states. -/
private def rows : List Edge → Rows
  | [] => []
  | e :: es =>
    let rs := rows es
    (e.2, merge (row rs e.1) (row rs e.2)) :: rs

private theorem row_value (es v q) : value v (row (rows es) q) = pull (·+·) es v q := by
  induction es generalizing q with
  | nil => simp [row,rows,pull,value]
  | cons e es ih =>
    by_cases h : e.2 = q
    · subst q
      simpa [rows,row,merge_value,pull,step] using congrArg₂ (·+·) (ih e.1) (ih e.2)
    · have hn : (q == e.2) = false := by simpa using Ne.symm h
      simpa [rows,row,List.lookup,hn,Ne.symm h,pull,step] using ih q

def Same (d : Nat) (a b : List Normalized.Gate) : Prop :=
  ∀ n, d ≤ n → ∀ env (ρ : RegisterDensity n), ideal env a ρ = ideal env b ρ

/-- Equality of reversible bit maps lifts to equality of the addressed QCCDCert density maps
on every register extension, including entangled reference systems. -/
theorem same_of_pull {d a b} (va : ∀ e ∈ a, Valid d e) (vb : ∀ e ∈ b, Valid d e)
    (eq : ∀ v : Nat → Fin 2, pull (·+·) a v = pull (·+·) b v) :
    Same d (a.map gate) (b.map gate) := by
  intro n dn env ρ
  ext x y
  rw [ideal_word dn va, ideal_word dn vb, eq (full x), eq (full y)]

private theorem words_same {d a b} (va : ∀ e ∈ a, Valid d e) (vb : ∀ e ∈ b, Valid d e)
    (checked : ∀ i : Fin d, (row (rows a) i.val).Perm (row (rows b) i.val)) :
    Same d (a.map gate) (b.map gate) := by
  intro n dn env ρ
  have eq (x : Basis n) (i : Fin n) :
      pull (·+·) a (full x) i.val = pull (·+·) b (full x) i.val := by
    by_cases h : i.val < d
    · rw [← row_value, ← row_value]
      exact ((checked ⟨i,h⟩).map (full x)).sum_eq
    · rw [beyond _ _ va (by omega), beyond _ _ vb (by omega)]
  ext x y
  rw [ideal_word dn va, ideal_word dn vb]
  exact congrArg₂ ρ (funext (eq x)) (funext (eq y))

theorem append_same {d a b c f} (h : Same d a b) (k : Same d c f) :
    Same d (a ++ c) (b ++ f) := by
  intro n dn env ρ
  simp only [ideal, List.foldl_append]
  exact (congrArg (ideal env c) (h n dn env ρ)).trans (k n dn env _)

private def edges : List Normalized.Gate → Option (List Edge)
  | [] => some []
  | .cx c t :: gs => ((c,t) :: ·) <$> edges gs
  | _ => none

private theorem edges_gates {gs es} (h : edges gs = some es) : es.map gate = gs := by
  induction gs generalizing es with
  | nil => simpa [edges] using (congrArg (Option.map (List.map gate)) h).symm
  | cons g gs ih =>
    cases g with
    | u => simp [edges] at h
    | cx c t =>
      cases k : edges gs with
      | none => simp [edges,k] at h
      | some tail =>
        simp [edges,k] at h
        subst es
        simp [gate,ih k]

private def certifyWord (d : Nat) (e : Edge) (gs : List Normalized.Gate) :
    Except String (PLift (Same d [gate e] gs)) := do
  let some es := edges gs | throw "relay segment contains a non-CNOT operation"
  if h : edges gs = some es then
    if va : Valid d e then
      if vb : ∀ a ∈ es, Valid d a then
        if eq : ∀ i : Fin d, (row (rows [e]) i.val).Perm (row (rows es) i.val) then
          return ⟨by rw [← edges_gates h]; exact words_same (by simpa using va) vb eq⟩
  throw "relay CNOT segment changes the source map or addresses invalid operands"

private def check (d : Nat) : (gs hs : List Normalized.Gate) → List Nat →
    Except String (PLift (Same d gs hs))
  | [], [], [] => .ok ⟨fun _ _ _ _ ↦ rfl⟩
  | (.u θ φ angle q) :: gs, h :: hs, spans => do
    if eq : Normalized.Gate.u θ φ angle q = h then
      let ⟨tail⟩ ← check d gs hs spans
      return ⟨append_same (a := [.u θ φ angle q]) (b := [h]) (by subst h; intro; intros; rfl) tail⟩
    throw "local gate changed during routing"
  | .cx c t :: gs, hs, k :: ks => do
    if k == 0 || hs.length < k then throw "incomplete relay CNOT segment"
    let ⟨head⟩ ← certifyWord d (c,t) (hs.take k)
    let ⟨tail⟩ ← check d gs (hs.drop k) ks
    return ⟨by simpa [gate] using append_same head tail⟩
  | _, _, _ => .error "incomplete source or routed gate stream"

structure Translation where
  original : EndpointSemantics.UnitarySource
  lowered : EndpointSemantics.UnitarySource
  width : original.stages.expanded.qubits ≤ lowered.stages.expanded.qubits
  correct : Same lowered.stages.expanded.qubits original.gates lowered.gates

def translation (run : Json) : Except String Translation := do
  let r ← run.getObjVal? "routing"
  let original ← EndpointSemantics.normalizedGates (← r.getObjValAs? String "source") true
  let lowered ← EndpointSemantics.normalizedGates (← run.getObjValAs? String "source") true
  if width : original.stages.expanded.qubits ≤ lowered.stages.expanded.qubits then
    let ⟨h⟩ ← check lowered.stages.expanded.qubits original.gates lowered.gates
      (← r.getObjValAs? (List Nat) "cxSpans")
    return ⟨original,lowered,width,h⟩
  throw "routing removed an original data wire"

theorem routed_source (t : Translation) (n : Nat) (width : t.lowered.stages.expanded.qubits ≤ n)
    (env : String → ℝ) (ρ : RegisterDensity n) :
    ideal env t.original.gates ρ = ideal env t.lowered.gates ρ := t.correct n width env ρ

/-- Reinterpret an accepted native execution as an execution of the original input. -/
def sourceExecution (t : Translation) {d p r gs} (c : NetworkCircuit.Execution d p r gs)
    (width : t.lowered.stages.expanded.qubits = d) (fits : d ≤ p)
    (gates : t.lowered.gates = gs) : NetworkCircuit.Execution d p r t.original.gates where
  raw := c.raw
  quantum := by
    intro extra env b clean
    rw [c.quantum extra env b clean, t.correct (p+extra) (by omega) env _, gates]

theorem native_source (t : Translation) {d p r gs} (c : NetworkCircuit.Execution d p r gs)
    (width : t.lowered.stages.expanded.qubits = d) (fits : d ≤ p)
    (gates : t.lowered.gates = gs) (extra : Nat) (env : String → ℝ)
    (b : Quantum.Branch (p+extra)) (clean : Clean d p b.quantum) :
    (c.raw.foldl (NetworkSemantics.Native.act extra env) [b]).map Quantum.Branch.quantum =
      [(1/4 : ℂ)^r • ideal env t.original.gates b.quantum] :=
  (sourceExecution t c width fits gates).quantum extra env b clean

def report (t : Translation) := Json.mkObj [
  ("sourceGates",toJson t.original.gates.length),("loweredGates",toJson t.lowered.gates.length),
  ("addedRelayIons",toJson (t.lowered.stages.expanded.qubits - t.original.stages.expanded.qubits)),
  ("theorem",toJson "QCCD.Distributed.Bridge.native_source")]

end QCCD.Distributed.Bridge

open Lean QCCD.Distributed.Bridge in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BRIDGE_INPUT" then
    let run ← IO.ofExcept (Json.parse (← IO.FS.readFile path))
    let t ← IO.ofExcept (translation run)
    IO.println ((report t).setObjVal! "theorem" (toJson "QCCD.Distributed.Bridge.routed_source")).compress
