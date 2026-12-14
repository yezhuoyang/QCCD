import NetworkReadout
import EndpointSemantics

/-! Check the joint path against an independently constructed gate-level protocol in
source order. The optimizer may interleave different words on disjoint ions. -/
namespace QCCD.Distributed.NetworkProtocol

open Lean QCCD.Native.Quantum QCCD.OpenQASM QCCD.Dynamic QCCD.Dynamic.Independence
open NetworkReadout NetworkSemantics

inductive Low where
  | pulse (p : Pulse.Instruction)
  | pair (a b : Nat) (sign : Bool)
  | read (q : Nat) (value : Bool)
  | pump (q : Nat) (value : Bool)
  deriving DecidableEq

def low : NetworkReadout.Step → Option Low
  | .pulse p => some (.pulse p.pulse)
  | .pair _ a b s => some (.pair a b s)
  | .read _ q _ _ _ v => some (.read q v)
  | .pump _ q v => some (.pump q v)
  | _ => none

def Low.ions : Low → List Nat
  | .pulse p => Parallel.pulseIons p
  | .pair a b _ => [a,b]
  | .read q _ | .pump q _ => [q]

noncomputable def Low.operator (n : Nat) (env : String → ℝ) : Low → Reg n
  | .pulse p => p.operator n env
  | .pair a b s => (Step.pair 0 a b s).operator n env
  | .read q v => Quantum.measurementOperator n q v
  | .pump q v => Quantum.resetOperator n q v

theorem Low.locality (n : Nat) (env : String → ℝ) (e : Low) :
    Local (onIons e.ions) (e.operator n env) := by
  cases e with
  | pulse p => exact local_pulse env p
  | pair a b s => exact (Step.pair 0 a b s).operator_local n env
  | read q v => exact local_measurement q v
  | pump q v => exact local_reset q v

noncomputable def Low.act (n : Nat) (env : String → ℝ) (e : Low) :=
  densityAction (e.operator n env)

private theorem path_execute (n : Nat) (env : String → ℝ) (xs : List NetworkReadout.Step) (ρ : Reg n) :
    densityAction (product n env xs) ρ =
      TimeOrder.execute (Low.act n env) (xs.filterMap low) ρ := by
  induction xs generalizing ρ with
  | nil => simp [product,densityAction,TimeOrder.execute]
  | cons e es ih =>
    rw [product, ← densityAction_comp, ih]
    cases e <;> simp [low, TimeOrder.execute, Low.act, Low.operator,
      Step.operator, densityAction]

def Free (a b : Low) := a.ions.any b.ions.contains ≠ true

instance (a b : Low) : Decidable (Free a b) := inferInstanceAs (Decidable (_ ≠ true))

private def extract {α} [DecidableEq α] (free : α → α → Prop) [DecidableRel free]
    (want : α) : (xs : List α) →
    Option {tail : List α // TimeOrder.Commutes free xs (want :: tail)}
  | [] => none
  | x :: xs =>
    if eq : x = want then some ⟨xs,eq ▸ .refl _⟩
    else if h : free x want then do
      let ⟨tail,reordered⟩ ← extract free want xs
      return ⟨x :: tail, (reordered.cons x).trans (.swap [] x want tail h)⟩
    else none

def reorderWith {α} [DecidableEq α] (free : α → α → Prop) [DecidableRel free]
    (raw : List α) : (spec : List α) → Option (PLift (TimeOrder.Commutes free raw spec))
  | [] => if h : raw = [] then some ⟨h ▸ .refl _⟩ else none
  | x :: xs => do
    let ⟨tail,head⟩ ← extract free x raw
    let ⟨rest⟩ ← reorderWith free tail xs
    return ⟨head.trans (rest.cons x)⟩

abbrev reorder := reorderWith Free

private theorem exchange {n} (env : String → ℝ) {a b : List Low}
    (eq : TimeOrder.Commutes Free a b) (ρ : Reg n) :
    TimeOrder.execute (Low.act n env) a ρ = TimeOrder.execute (Low.act n env) b ρ := by
  apply eq.execute_eq _ ρ
  intro x y free state
  exact densityAction_comm ((y.locality n env).commute (x.locality n env)
    (fun r hy hx ↦ free (List.any_eq_true.mpr ⟨r.val,hx,List.contains_iff_mem.mpr hy⟩))) state

inductive Instruction where
  | gate (g : Normalized.Gate)
  | effect (op : Low)

def Instruction.word : Instruction → List Low
  | .gate g => (Pulse.selectGate g).map .pulse
  | .effect e => [e]

def Instruction.Valid (n : Nat) : Instruction → Prop
  | .gate g => g.OperandsValid n
  | .effect _ => True

instance (n : Nat) (i : Instruction) : Decidable (i.Valid n) := by
  cases i with
  | effect => exact isTrue trivial
  | gate g => cases g <;> simp only [Instruction.Valid, Normalized.Gate.OperandsValid] <;> infer_instance

noncomputable def Instruction.act (n : Nat) (env : String → ℝ) : Instruction → Reg n → Reg n
  | .gate g => densityAction (g.operator n env)
  | .effect e => e.act n env

theorem word_correct {n} (env : String → ℝ) (spec : List Instruction)
    (valid : ∀ i ∈ spec, i.Valid n) (ρ : Reg n) :
    TimeOrder.execute (Low.act n env) (spec.flatMap Instruction.word) ρ =
      TimeOrder.execute (Instruction.act n env) spec ρ := by
  induction spec generalizing ρ with
  | nil => rfl
  | cons i rest ih =>
    have tail := ih (fun j h ↦ valid j (List.mem_cons_of_mem i h))
    simp only [List.flatMap_cons, TimeOrder.execute, List.foldl_cons, List.foldl_append] at *
    rw [tail]
    congr 1
    cases i with
    | effect => rfl
    | gate g =>
      simpa [Instruction.word, List.foldl_map, Pulse.interpretWord, Low.act, Low.operator,
        Instruction.act] using Pulse.selectGate_correct n env g (valid _ List.mem_cons_self) ρ

def xgate (q : Nat) : Normalized.Gate := .u .pi (.rational 0 1) .pi q
def zgate (q : Nat) : Normalized.Gate := .u (.rational 0 1) (.rational 0 1) .pi q
def hgate (q : Nat) : Normalized.Gate := .u Pulse.halfPi (.rational 0 1) .pi q

inductive Call where
  | gate (g : Normalized.Gate)
  | remote (control target left right : Nat) (sign m1 m2 : Bool)

def Call.source : Call → Normalized.Gate
  | .gate g => g
  | .remote c t .. => .cx c t

def Call.protocol : Call → List Instruction
  | .gate g => [.gate g]
  | .remote c t a b sign m1 m2 =>
    [.effect (.pair a b sign),.gate (xgate b)] ++
    (if sign then [.gate (zgate a)] else []) ++
    [.gate (.cx c a),.effect (.read a m1),.effect (.pump a m1)] ++
    (if m1 then [.gate (xgate b)] else []) ++
    [.gate (.cx b t),.gate (hgate b),.effect (.read b m2),.effect (.pump b m2)] ++
    (if m2 then [.gate (zgate c)] else [])

def calls (m : Circuit.Machine) (jobs : List Circuit.Job) (slots : List (Nat × Nat))
    (gates : List Normalized.Gate) : Except String (List Call) := do
  unless gates.length == jobs.length do throw "normalized source and scheduled jobs differ in length"
  (jobs.zip gates).mapM fun (job,g) ↦ do
    let some prep := job.prep | return .gate g
    let .cx c t := g | throw "distributed call does not implement a source CX"
    unless job.gate.wires == [c,t] do throw "remote operands differ from parsed source"
    let some ca := m.homes[c]? | throw "missing control home"
    let some tb := m.homes[t]? | throw "missing target home"
    let address (owner slot : Nat) : Except String Nat := do
      if (owner,slot) ∈ slots then return m.homes.length + slots.idxOf (owner,slot)
      throw "missing protocol work slot"
    return .remote c t (← address ca prep.slots.1) (← address tb prep.slots.2) job.negative job.m1 job.m2

theorem canonical_protocol {n raw} (path : Checked (n := n) raw) (calls : List Call)
    (eq : TimeOrder.Commutes Free ((path.steps.map Prod.snd).filterMap low)
      ((calls.flatMap Call.protocol).flatMap Instruction.word))
    (valid : ∀ i ∈ calls.flatMap Call.protocol, i.Valid n)
    (extra : Nat) (env : String → ℝ) (s : Quantum.State (n+extra)) :
    raw.foldl (Native.act extra env) s = s.map fun b ↦ {b with
      classical := classicalOutput (path.steps.map Prod.snd) b.classical
      quantum := TimeOrder.execute (Instruction.act (n+extra) env) (calls.flatMap Call.protocol) b.quantum} := by
  rw [native_instrument _ _ path.matched path.safe]
  congr 1
  funext b
  simp only [output, path_execute, exchange env eq]
  rw [word_correct]
  intro i hi
  have h := valid i hi
  cases i with
  | effect => trivial
  | gate g =>
    cases g <;> simp only [Instruction.Valid, Normalized.Gate.OperandsValid] at * <;> omega

end QCCD.Distributed.NetworkProtocol
