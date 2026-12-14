import RemoteChannel

/-! Compose the checked native remote calls through the original source circuit. -/
namespace QCCD.Distributed.NetworkCircuit

open Lean QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence QCCD.OpenQASM
open NetworkSemantics NetworkReadout NetworkProtocol

/-- Only network work ions must start at zero. Data and spectators can be entangled. -/
def Clean {n} (data physical : Nat) (ρ : Reg n) :=
  ∀ q, data ≤ q → q < physical → Fixed q false ρ

def Layout (data physical : Nat) : Call → Prop
  | .gate g => g.OperandsValid data
  | .remote c t a b .. =>
    c < data ∧ t < data ∧ c ≠ t ∧ data ≤ a ∧ a < physical ∧ data ≤ b ∧ b < physical ∧ a ≠ b

instance (d p : Nat) (c : Call) : Decidable (Layout d p c) := by
  cases c with
  | remote => unfold Layout; infer_instance
  | gate g => cases g <;> simp only [Layout, Normalized.Gate.OperandsValid] <;> infer_instance

def remoteCount (cs : List Call) := cs.countP fun | .remote .. => true | _ => false

noncomputable def ideal {n} (env : String → ℝ) (gs : List Normalized.Gate) (ρ : Reg n) :=
  gs.foldl (fun σ g ↦ densityAction (g.operator n env) σ) ρ

def wires : Normalized.Gate → List Nat
  | .u _ _ _ t => [t]
  | .cx c t => [c,t]

def Independent (a b : Normalized.Gate) := (wires a).any (wires b).contains ≠ true
instance (a b : Normalized.Gate) : Decidable (Independent a b) := inferInstanceAs (Decidable (_ ≠ true))

private theorem gate_local (n : Nat) (env : String → ℝ) (g : Normalized.Gate) :
    Local (onIons (wires g)) (g.operator n env) := by
  cases g with
  | u th ph la q =>
    simp only [Normalized.Gate.operator]
    split
    next => exact (local_embed1 _ _).congr fun r ↦ by simp [wires,onIons,Fin.ext_iff]
    next => exact local_one _
  | cx c t =>
    simp only [Normalized.Gate.operator, registerCX]
    split <;> try exact local_one _
    split <;> try exact local_one _
    split <;> try exact local_one _
    exact (local_embed2 _ _ _).congr fun r ↦ by simp [wires,onIons,Fin.ext_iff]

private theorem ideal_order {n} {xs ys : List Normalized.Gate} (env : String → ℝ)
    (order : TimeOrder.Commutes Independent xs ys) (ρ : Reg n) : ideal env xs ρ = ideal env ys ρ := by
  apply order.execute_eq (act := fun g σ ↦ densityAction (g.operator n env) σ) _ ρ
  intro x y free state
  exact densityAction_comm ((gate_local n env y).commute (gate_local n env x)
    (fun r hy hx ↦ free (List.any_eq_true.mpr ⟨r.val,hx,List.contains_iff_mem.mpr hy⟩))) state

private theorem scale {n} (k : ℂ) (A ρ : Reg n) :
    densityAction A (k • ρ) = k • densityAction A ρ := by
  simp [densityAction]

private theorem ideal_scale {n} (env : String → ℝ) (gs : List Normalized.Gate) (k : ℂ) (ρ : Reg n) :
    ideal env gs (k • ρ) = k • ideal env gs ρ := by
  induction gs generalizing ρ with
  | nil => rfl
  | cons g gs ih => exact (congrArg (ideal env gs) (scale ..)).trans (ih _)

private theorem clean_scale {n d p} {ρ : Reg n} (h : Clean d p ρ) (k : ℂ) : Clean d p (k • ρ) := by
  intro q lo hi
  unfold Fixed
  rw [scale, h q lo hi]

private theorem clean_gate {n d p} {ρ : Reg n} (clean : Clean d p ρ)
    (g : Normalized.Gate) (valid : g.OperandsValid d) (env : String → ℝ) :
    Clean d p (densityAction (g.operator n env) ρ) := by
  intro q lo hi
  apply fixed_elsewhere (gate_local n env g) (clean q lo hi)
  cases g <;> simp_all [wires,Normalized.Gate.OperandsValid] <;> omega

private def roles {n d p c t a b} (pn : p ≤ n)
    (h : c < d ∧ t < d ∧ c ≠ t ∧ d ≤ a ∧ a < p ∧ d ≤ b ∧ b < p ∧ a ≠ b) : Fin 4 ↪ Fin n :=
  ⟨![⟨c,by omega⟩,⟨t,by omega⟩,⟨a,by omega⟩,⟨b,by omega⟩],
   by intro i j eq; have v := congrArg Fin.val eq
      fin_cases i <;> fin_cases j <;> simp_all <;> omega⟩

def BranchTables := ∀ s a b : Bool, RemoteTransfer.correct s a b = true

private theorem execute_calls {d p n} (pn : p ≤ n) (_dp : d ≤ p) (env : String → ℝ)
    (cs : List Call) (valid : ∀ c ∈ cs, Layout d p c) (tables : BranchTables)
    (ρ : Reg n) (clean : Clean d p ρ) :
    TimeOrder.execute (Instruction.act n env) (cs.flatMap Call.protocol) ρ =
      (1/4 : ℂ) ^ remoteCount cs • ideal env (cs.map Call.source) ρ := by
  induction cs generalizing ρ with
  | nil => simp [TimeOrder.execute,remoteCount,ideal]
  | cons c cs ih =>
    have v := valid c List.mem_cons_self
    have tail := ih (fun x hx ↦ valid x (List.mem_cons_of_mem c hx))
    simp only [List.flatMap_cons,TimeOrder.execute,List.foldl_append]
    cases c with
    | gate g =>
      have next := clean_gate clean g v env
      simpa [Call.protocol,Call.source,remoteCount,ideal,TimeOrder.execute,Instruction.act]
        using tail _ next
    | remote c t a b s x y =>
      let f := roles pn v
      have one := RemoteChannel.remote_correct f env s x y (tables ..) ρ
        (clean a v.2.2.2.1 v.2.2.2.2.1) (clean b v.2.2.2.2.2.1 v.2.2.2.2.2.2.1)
      change TimeOrder.execute (Instruction.act n env) (cs.flatMap Call.protocol)
        (TimeOrder.execute _ (Call.protocol (.remote c t a b s x y)) ρ) = _
      change TimeOrder.execute _ (Call.protocol (.remote c t a b s x y)) ρ =
        (1/4 : ℂ) • densityAction ((Normalized.Gate.cx c t).operator n env) ρ at one
      rw [one,tail _ (clean_scale (clean_gate clean (.cx c t) ⟨v.1,v.2.1,v.2.2.1⟩ env) _),
        ideal_scale,smul_smul]
      simp [remoteCount,Call.source,ideal,pow_succ]

/-- Physical execution on a selected record equals the independently parsed source on
every clean input, including arbitrary reference systems. The weight is exact. -/
theorem native_source {n raw} (path : Checked (n := n) raw) (source : EndpointSemantics.UnitarySource)
    (cs : List Call) (order : TimeOrder.Commutes Independent source.gates (cs.map Call.source))
    (aligned : TimeOrder.Commutes Free ((path.steps.map Prod.snd).filterMap low)
      ((cs.flatMap Call.protocol).flatMap Instruction.word))
    (valid : ∀ i ∈ cs.flatMap Call.protocol, i.Valid n) {d : Nat} (dp : d ≤ n)
    (layout : ∀ c ∈ cs, Layout d n c) (tables : BranchTables)
    (extra : Nat) (env : String → ℝ) (s : Quantum.State (n+extra))
    (ready : ∀ b ∈ s, Clean d n b.quantum) :
    raw.foldl (Native.act extra env) s = s.map fun b ↦ {b with
      classical := classicalOutput (path.steps.map Prod.snd) b.classical
      quantum := (1/4 : ℂ) ^ remoteCount cs • ideal env source.gates b.quantum} := by
  rw [canonical_protocol path cs aligned valid]
  apply List.map_congr_left
  intro b hb
  rw [execute_calls (Nat.le_add_right ..) dp env cs layout tables _ (ready b hb),← ideal_order env order]

/-- The independent gate fold in the equality above is the QCCDCert semantics of the parsed file. -/
theorem source_interpret {n} (source : EndpointSemantics.UnitarySource) (env : String → ℝ)
    (s : Quantum.State n) :
    interpretCode n env source.stages.expanded.code s =
      s.map fun b ↦ {b with quantum := ideal env source.gates b.quantum} := by
  rw [EndpointSemantics.unitary_interpret source.extracted]
  generalize source.gates = gs
  induction gs generalizing s with
  | nil => simp [ideal]
  | cons g gs ih =>
    rw [List.foldl_cons, ih]
    simp [Quantum.unitary,Quantum.unitaryBranch,ideal,List.map_map,Function.comp_def]

/-- A batch retains the checked native program and its proof until all possible
feedback results have been combined. -/
structure Execution (data physical remote : Nat) (gates : List Normalized.Gate) where
  raw : List (Native physical)
  quantum : ∀ extra (env : String → ℝ) (b : Quantum.Branch (physical+extra)), Clean data physical b.quantum →
    ((raw.foldl (Native.act extra env) [b]).map Quantum.Branch.quantum) =
      [(1/4 : ℂ) ^ remote • ideal env gates b.quantum]

structure Certificate where
  data : Nat
  physical : Nat
  remote : Nat
  gates : List Normalized.Gate
  execution : Execution data physical remote gates
  report : Json

structure Ordered (actual : List Low) (source : List Normalized.Gate) where
  spec : List Call
  order : TimeOrder.Commutes Independent source (spec.map Call.source)
  aligned : TimeOrder.Commutes Free actual ((spec.flatMap Call.protocol).flatMap Instruction.word)

private def ordered (actual : List Low) (source : List Normalized.Gate) (spec : List Call) :
    Option (Ordered actual source) := do
  let ⟨order⟩ ← reorderWith Independent source (spec.map Call.source)
  let ⟨aligned⟩ ← reorder actual ((spec.flatMap Call.protocol).flatMap Instruction.word)
  return ⟨spec,order,aligned⟩

def verify {n} (labeled : List (Nat × Native n)) (machine : Circuit.Machine) (jobs : List Circuit.Job)
    (slots : List (Nat × Nat)) (original : String) : Except String Certificate := do
  let path ← NetworkReadout.check labeled
  let source ← EndpointSemantics.normalizedGates original true
  let data := machine.homes.length
  unless source.stages.expanded.qubits == data do throw "source width differs from the data placement"
  let originalCalls ← calls machine jobs slots source.gates
  let actual := (path.steps.map Prod.snd).filterMap low
  let clockCalls := (TimeOrder.byStart Prod.fst ((jobs.map (·.startNs)).zip originalCalls)).map Prod.snd
  match ordered actual source.gates clockCalls <|> ordered actual source.gates originalCalls with
  | some ⟨spec,order,aligned⟩ =>
    if dp : data ≤ n then
      if layout : ∀ c ∈ spec, Layout data n c then
        let instructions := spec.flatMap Call.protocol
        if valid : ∀ i ∈ instructions, i.Valid n then
          if tables : ∀ s a b : Bool, RemoteTransfer.correct s a b = true then
            let execution : Execution data n (remoteCount spec) source.gates :=
              ⟨labeled.map Prod.snd, by
                intro extra env b clean
                rw [native_source path source spec order aligned valid dp layout tables extra env [b]
                  (by simpa using clean)]
                rfl⟩
            let report := path.report.mergeObj (Json.mkObj [
              ("protocolTheorem", toJson "QCCD.Distributed.NetworkProtocol.canonical_protocol"),
              ("sourceTheorem", toJson "QCCD.Distributed.NetworkCircuit.native_source"),
              ("remoteCalls", toJson (remoteCount spec)),
              ("conditionalWeightDenominatorPowerOfTwo", toJson (2 * remoteCount spec))])
            return ⟨data,n,remoteCount spec,source.gates,execution,report⟩
          throw "remote channel differs from CNOT in at least one signed feedback branch"
        throw "canonical protocol has an invalid ion address"
      throw "remote call or data gate violates its source or work-ion allocation"
    throw "register too small for the original source"
  | none => throw "native pulses cannot be reconciled with the source circuit and Bell protocol"

end QCCD.Distributed.NetworkCircuit
