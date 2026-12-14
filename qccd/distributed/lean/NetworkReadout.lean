import NetworkAtoms
import QCCD.Dynamic.TimeOrder

/-! Resolve a measured and recycled communication ion to its exact Kraus operator. -/
namespace QCCD.Distributed.NetworkReadout

open QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence
open QCCD.OpenQASM NetworkSemantics

abbrev Reg := RegisterDensity

def Fixed {n} (q : Nat) (v : Bool) (ρ : Reg n) : Prop :=
  densityAction (Quantum.measurementOperator n q v) ρ = ρ

private theorem mul_project (which value : Bool) :
    Quantum.resetKraus which * Quantum.projector value =
      if which = value then Quantum.resetKraus which else 0 := by
  cases which <;> cases value <;> ext i j <;> fin_cases i <;> fin_cases j <;>
    norm_num [Quantum.resetKraus, Quantum.projector, Matrix.mul_apply, Fin.sum_univ_two]

private theorem projector_mul (v : Bool) :
    Quantum.projector v * Quantum.projector v = Quantum.projector v := by
  cases v <;> ext i j <;> fin_cases i <;> fin_cases j <;>
    norm_num [Quantum.projector, Matrix.mul_apply, Fin.sum_univ_two]

private theorem project_reset (v : Bool) :
    Quantum.projector false * Quantum.resetKraus v = Quantum.resetKraus v := by
  cases v <;> ext i j <;> fin_cases i <;> fin_cases j <;>
    norm_num [Quantum.projector, Quantum.resetKraus, Matrix.mul_apply, Fin.sum_univ_two]

theorem measured_fixed {n} (q : Nat) (v : Bool) (ρ : Reg n) :
    Fixed q v (densityAction (Quantum.measurementOperator n q v) ρ) := by
  unfold Fixed
  rw [densityAction_comp]
  by_cases h : q < n <;>
    simp [Quantum.measurementOperator, h, ← embed1_mul, projector_mul]

theorem recycled_clean {n} (q : Nat) (v : Bool) (ρ : Reg n) :
    Fixed q false (densityAction (Quantum.resetOperator n q v) ρ) := by
  unfold Fixed
  rw [densityAction_comp]
  by_cases h : q < n <;>
    simp [Quantum.measurementOperator, Quantum.resetOperator, h, ← embed1_mul, project_reset]

/-- Only the measured component of the physical pump's two-Kraus channel survives. -/
theorem pump_after_read {n} (q : Nat) (v : Bool) (ρ : Reg n) (known : Fixed q v ρ) :
    Quantum.resetChannel n q ρ = densityAction (Quantum.resetOperator n q v) ρ := by
  unfold Quantum.resetChannel
  have zero : densityAction (Quantum.resetOperator n q (!v)) ρ = 0 := by
    rw [← known, densityAction_comp]
    by_cases h : q < n
    · have e : embed1 (⟨q,h⟩ : Fin n) (0 : Matrix (Fin 2) (Fin 2) ℂ) = 0 := by
        ext x y; simp [embed1_apply]
      simp [Quantum.resetOperator, Quantum.measurementOperator, h, ← embed1_mul, mul_project,
        e, densityAction]
    · simp [Quantum.resetOperator, Quantum.measurementOperator, h, densityAction]
  cases v <;> simp_all

theorem fixed_elsewhere {n} {wires : List Nat} {A : Reg n} (localOp : Local (onIons wires) A)
    {q v} {ρ : Reg n} (known : Fixed q v ρ) (free : q ∉ wires) :
    Fixed q v (densityAction A ρ) := by
  unfold Fixed at *
  have comm := (local_measurement (n := n) q v).commute localOp
    (fun r hr hw ↦ free (by simpa [onIons, show r.val = q by simpa [onIons] using hr] using hw))
  rw [densityAction_comm comm, known]

def write (c : Quantum.Classical) (bit msg : Nat) (v : Bool) : Quantum.Classical :=
  Function.update (Function.update c bit v) msg v

/-- The physical measurement branches twice. The network records the chosen outcome in
the detector and its private message, retaining the corresponding subnormalized density. -/
theorem observe_measure {n} (job ion bit msg : Nat) (v : Bool) (s : Quantum.State n) :
    interact n (.observe job bit msg v) (Quantum.measure ion bit s) =
      s.map fun b ↦ {b with
        classical := write b.classical bit msg v
        quantum := densityAction (Quantum.measurementOperator n ion v) b.quantum} := by
  induction s with
  | nil => rfl
  | cons b tail ih =>
    cases v <;>
      simp_all [interact, Quantum.measure, Quantum.measureBranch, Quantum.measureOutcome, write,
        Quantum.lift]

inductive Step where
  | pulse (p : Pulse.LocatedPulse)
  | barrier (b : Normalized.Barrier) (guard : Bool)
  | read (o : Normalized.Origin) (ion detector job msg : Nat) (v : Bool)
  | pump (o : Normalized.Origin) (ion : Nat) (v : Bool)
  | pair (job a b : Nat) (negative : Bool)
  | deliver (job msg : Nat) (v : Bool)
  | release (job q : Nat)

def Step.word : Step → List Atom
  | .pulse p => [.pulse (.pulse p false)]
  | .barrier b g => [.pulse (.barrier b g)]
  | .read o i d j m v => [.pulse (.measure o i d false), .network (.observe j d m v)]
  | .pump o i _ => [.pulse (.reset o i false)]
  | .pair j a b v => [.network (.pair j a b v)]
  | .deliver j m v => [.network (.deliver j m v)]
  | .release j q => [.network (.release j q)]

def Step.ions : Step → List Nat
  | .pulse p => Parallel.pulseIons p.pulse
  | .read _ q .. | .pump _ q _ => [q]
  | .pair _ a b _ => [a,b]
  | _ => []

noncomputable def Step.operator (n : Nat) (env : String → ℝ) : Step → Reg n
  | .pulse p => p.pulse.operator n env
  | .read _ q _ _ _ v => Quantum.measurementOperator n q v
  | .pump _ q v => Quantum.resetOperator n q v
  | .pair _ a b v => if h : a < n ∧ b < n ∧ a ≠ b then
      embed2 ⟨a,h.1⟩ ⟨b,h.2.1⟩ (NetworkFactory.insertion v) else 1
  | _ => 1

theorem Step.operator_local (n : Nat) (env : String → ℝ) (e : Step) :
    Local (onIons e.ions) (e.operator n env) := by
  cases e with
  | pulse p => exact local_pulse env _
  | read => exact local_measurement _ _
  | pump => exact local_reset _ _
  | pair _ a b v =>
    simp only [Step.operator]
    split
    next h => exact (local_embed2 _ _ _).congr fun r ↦ by simp [onIons, Step.ions, Fin.ext_iff]
    next => exact local_one _
  | barrier | deliver | release => exact local_one _

def Step.store (e : Step) (c : Quantum.Classical) := match e with
  | .read _ _ d _ m v => write c d m v
  | _ => c

noncomputable def Step.apply {n} (env : String → ℝ) (b : Quantum.Branch n) (e : Step) :
    Quantum.Branch n := {b with
  classical := e.store b.classical
  quantum := densityAction (e.operator n env) b.quantum}

structure Facts where
  ions : List (Nat × Bool) := []
  bits : List (Nat × Bool) := []

def Step.Guard (f : Facts) : Step → Prop
  | .pump _ q v => (q,v) ∈ f.ions
  | .deliver _ msg v => (msg,v) ∈ f.bits
  | .release _ q => (q,false) ∈ f.ions
  | _ => True

instance (f : Facts) (e : Step) : Decidable (e.Guard f) := by
  cases e <;> unfold Step.Guard <;> infer_instance

def Step.facts (e : Step) (f : Facts) : Facts :=
  let keep := f.ions.filter fun p ↦ !e.ions.contains p.1
  match e with
  | .read _ q d _ m v => ⟨(q,v) :: keep,
      (m,v) :: (d,v) :: f.bits.filter (fun p ↦ p.1 != m && p.1 != d)⟩
  | .pump _ q _ => ⟨(q,false) :: keep,f.bits⟩
  | _ => ⟨keep,f.bits⟩

def Facts.Holds {n} (f : Facts) (b : Quantum.Branch n) : Prop :=
  (∀ p ∈ f.ions, Fixed p.1 p.2 b.quantum) ∧ (∀ p ∈ f.bits, b.classical p.1 = p.2)

theorem Step.holds {n} (env : String → ℝ) (e : Step) (f : Facts) (b : Quantum.Branch n)
    (h : f.Holds b) : (e.facts f).Holds (e.apply env b) := by
  have keep (p : Nat × Bool) (hp : p ∈ f.ions ∧ p.1 ∉ e.ions) :
      Fixed p.1 p.2 (e.apply env b).quantum :=
    fixed_elsewhere (e.operator_local n env) (h.1 p hp.1) hp.2
  cases e with
  | read o q d j m v =>
    constructor
    · intro p hp
      simp [Step.facts] at hp
      rcases hp with rfl | hp
      · exact measured_fixed q v _
      · exact keep _ hp
    · intro p hp
      simp [Step.facts] at hp
      change write b.classical d m v p.1 = p.2
      rcases hp with rfl | rfl | ⟨member,hm,hd⟩
      · simp [write]
      · simp [write, Function.update_apply]
      · simpa [write, Function.update_apply, hm, hd] using h.2 p member
  | pump o q v =>
    constructor
    · intro p hp
      simp [Step.facts] at hp
      rcases hp with rfl | hp
      · exact recycled_clean q v _
      · exact keep _ hp
    · exact h.2
  | pulse | barrier | pair | deliver | release =>
    exact ⟨fun p hp ↦ keep p (by simpa [Step.facts] using hp), h.2⟩

private theorem read_word {n} (env : String → ℝ) (o : Normalized.Origin)
    (q d j m : Nat) (v : Bool) (b : Quantum.Branch n) :
    (Step.read o q d j m v).word.foldl (Atom.act n env) [b] =
      [(Step.read o q d j m v).apply env b] := observe_measure j q d m v [b]

theorem Step.singleton {n} (env : String → ℝ) (e : Step) (f : Facts) (g : e.Guard f)
    (b : Quantum.Branch n) (h : f.Holds b) :
    e.word.foldl (Atom.act n env) [b] = [e.apply env b] := by
  cases e with
  | read => exact read_word ..
  | pump o q v =>
    change [Quantum.resetBranch q b] = [_]
    simp [Quantum.resetBranch, Step.apply, Step.store, Step.operator,
      pump_after_read q v _ (h.1 (q,v) g)]
  | deliver j m v =>
    simp [Step.word, Atom.act, interact, Step.apply, Step.store, Step.operator, densityAction,
      h.2 (m,v) g]
  | pair j a t v =>
    by_cases hv : a < n ∧ t < n ∧ a ≠ t <;>
      simp [Step.word, Atom.act, interact, NetworkFactory.prepare, hv, Quantum.unitaryBranch,
        Step.apply, Step.store, Step.operator, densityAction]
  | barrier | release => simp [Step.word, Atom.act, interact, interpretPulseInstruction,
      Quantum.lift, pulseBranch, Step.apply, Step.store, Step.operator, densityAction]
  | pulse => rfl

def Safe : Facts → List Step → Prop
  | _, [] => True
  | f, e :: es => e.Guard f ∧ Safe (e.facts f) es

instance instDecidableSafe (f : Facts) (es : List Step) : Decidable (Safe f es) :=
  match es with
  | [] => isTrue trivial
  | e :: rest =>
    let _ : Decidable (Safe (e.facts f) rest) := instDecidableSafe _ rest
    inferInstanceAs (Decidable (e.Guard f ∧ Safe (e.facts f) rest))

noncomputable def product (n : Nat) (env : String → ℝ) : List Step → Reg n
  | [] => 1
  | e :: rest => product n env rest * e.operator n env

def classicalOutput (es : List Step) (c : Quantum.Classical) := es.foldl (fun s e ↦ e.store s) c

noncomputable def output {n} (env : String → ℝ) (es : List Step) (b : Quantum.Branch n) :
    Quantum.Branch n := {b with
  classical := classicalOutput es b.classical
  quantum := densityAction (product n env es) b.quantum}

private theorem fold_singleton {n} (env : String → ℝ) (es : List Step) (f : Facts)
    (ok : Safe f es) (b : Quantum.Branch n) (h : f.Holds b) :
    (es.flatMap Step.word).foldl (Atom.act n env) [b] = [output env es b] := by
  induction es generalizing f b with
  | nil => simp [output, product, densityAction, classicalOutput]
  | cons e es ih =>
    simp only [List.flatMap_cons, List.foldl_append, e.singleton env f ok.1 b h,
      ih _ ok.2 _ (e.holds env f b h)]
    simp [output, product, Step.apply, classicalOutput, densityAction_comp]

private theorem atom_append {n} (env : String → ℝ) (a : Atom) (x y : Quantum.State n) :
    Atom.act n env (x ++ y) a = Atom.act n env x a ++ Atom.act n env y a := by
  cases a with
  | pulse p => simp [Atom.act, interpretPulseInstruction, Quantum.lift]
  | network e =>
    cases e <;> simp [Atom.act, interact, NetworkFactory.prepare]
    split <;> simp

private theorem fold_append {n} (env : String → ℝ) (as : List Atom) (x y : Quantum.State n) :
    as.foldl (Atom.act n env) (x ++ y) =
      as.foldl (Atom.act n env) x ++ as.foldl (Atom.act n env) y := by
  induction as generalizing x y with
  | nil => rfl
  | cons a t ih => simp [atom_append, ih]

/-- The full successful feedback branch is a single unnormalized operator on every
input density with the computed classical store. This equality retains the readout weight. -/
theorem native_instrument {n} (raw : List (Native n)) (path : List Step)
    (matched : raw.map Native.atom = path.flatMap Step.word) (safe : Safe {} path)
    (extra : Nat) (env : String → ℝ) (s : Quantum.State (n+extra)) :
    raw.foldl (Native.act extra env) s = s.map (output env path) := by
  have native : Native.act (n := n) extra env =
      fun before i ↦ Atom.act _ env before i.atom := funext fun b ↦ funext fun i ↦ native_atom extra env i b
  rw [native, ← List.foldl_map, matched]
  induction s with
  | nil =>
    have h := fold_append (n := n+extra) env (path.flatMap Step.word) [] []
    have len := congrArg List.length h
    simp only [List.nil_append, List.length_append] at len
    apply List.length_eq_zero_iff.mp
    omega
  | cons b rest ih =>
    rw [show b :: rest = [b] ++ rest from rfl, fold_append,
      fold_singleton env path {} safe b (by simp [Facts.Holds]), ih]
    rfl

abbrev Timed := Nat × Step

def overlap (a b : Timed) : Bool := a.2.ions.any b.2.ions.contains

def Serializable (xs : List Timed) := xs.Pairwise fun a b ↦ b.1 < a.1 → overlap a b ≠ true

instance (xs : List Timed) : Decidable (Serializable xs) := by unfold Serializable; infer_instance

private theorem execute_product (n : Nat) (env : String → ℝ) (xs : List Timed) (v : Reg n) :
    TimeOrder.execute (fun p acc ↦ p.2.operator n env * acc) xs v =
      product n env (xs.map Prod.snd) * v := by
  induction xs generalizing v with
  | nil => simp [TimeOrder.execute, product]
  | cons x xs ih =>
    change TimeOrder.execute _ xs (x.2.operator n env * v) = _
    rw [ih]; simp [product, mul_assoc]

/-- After resolving the readouts, disjoint quantum operations can be regrouped by source
job. The classical store still follows the actual order, including repeated detector use. -/
theorem grouped_product (n : Nat) (env : String → ℝ) (xs : List Timed) (ok : Serializable xs) :
    product n env (xs.map Prod.snd) =
      product n env ((TimeOrder.byStart Prod.fst xs).map Prod.snd) := by
  have swap (a b : Timed) (free : overlap a b ≠ true) (v : Reg n) :
      b.2.operator n env * (a.2.operator n env * v) =
        a.2.operator n env * (b.2.operator n env * v) := by
    have disjoint (r : Fin n) (hb : r.val ∈ b.2.ions) (ha : r.val ∈ a.2.ions) : False :=
      free (List.any_eq_true.mpr ⟨_,ha,List.contains_iff_mem.mpr hb⟩)
    rw [← mul_assoc, (b.2.operator_local n env).commute (a.2.operator_local n env) disjoint,
      mul_assoc]
  have eq := (TimeOrder.commutes_byStart (independent := fun a b ↦ overlap a b ≠ true)
    Prod.fst xs ok).execute_eq (act := fun p acc ↦ p.2.operator n env * acc) swap (1 : Reg n)
  simpa only [execute_product, mul_one] using eq

def decode : Facts → List (Nat × Atom) → Except String (List Timed)
  | _, [] => pure []
  | f, (j,.pulse (.measure o q d false)) :: (k,.network (.observe owner bit msg v)) :: tail => do
    unless j == k && k == owner && bit == d do throw "unmatched detector or readout owner"
    let s := Step.read o q d j msg v
    return (j,s) :: (← decode (s.facts f) tail)
  | f, (j,a) :: rest => do
    let s ← match a with
      | .pulse (.pulse p false) => pure (.pulse p)
      | .pulse (.barrier b g) => pure (.barrier b g)
      | .pulse (.reset o q false) =>
        match f.ions.find? (fun p ↦ p.1 == q) with
        | some (_,v) => pure (.pump o q v)
        | none => throw "pump lacks a surviving measurement on its ion"
      | .network (.pair job a b sign) => pure (.pair job a b sign)
      | .network (.deliver job msg v) => pure (.deliver job msg v)
      | .network (.release job q) => pure (.release job q)
      | _ => throw "measurement must be followed by its recorded observation"
    unless s.Guard f do throw "stale feedback or unproved clean slot return"
    return (j,s) :: (← decode (s.facts f) rest)

structure Checked {n} (raw : List (Native n)) where
  steps : List Timed
  matched : raw.map Native.atom = (steps.map Prod.snd).flatMap Step.word
  safe : Safe {} (steps.map Prod.snd)

def check {n} (labeled : List (Nat × Native n)) :
    Except String (Checked (labeled.map Prod.snd)) := do
  let raw := labeled.map Prod.snd
  let xs ← decode {} (labeled.map fun (j,i) ↦ (j,i.atom))
  let path := xs.map Prod.snd
  if matched : raw.map Native.atom = path.flatMap Step.word then
    if safe : Safe {} path then return ⟨xs, matched, safe⟩
  throw "conditioned path does not implement the native clock"

def Checked.report {n raw} (p : Checked (n := n) raw) : Lean.Json :=
  have _ := native_instrument raw _ p.matched p.safe
  let grouped := if order : Serializable p.steps then
    have _ := fun (extra : Nat) (env : String → ℝ) ↦ grouped_product (n+extra) env p.steps order
    Lean.toJson "QCCD.Distributed.NetworkReadout.grouped_product"
    else Lean.Json.null
  let path := p.steps.map Prod.snd
  let reads := path.countP fun | .read .. => true | _ => false
  let pumps := path.countP fun | .pump .. => true | _ => false
  let releases := path.countP fun | .release .. => true | _ => false
  Lean.Json.mkObj [("theorem", Lean.toJson "QCCD.Distributed.NetworkReadout.native_instrument"),
    ("groupedTheorem",grouped),("readouts", Lean.toJson reads),("pumps",Lean.toJson pumps),
    ("cleanReturns",Lean.toJson releases)]

end QCCD.Distributed.NetworkReadout
