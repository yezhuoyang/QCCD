import NetworkReadout
import SymbolicClock

/-! Reordering the actual native measurement instrument under symbolic Bell-service times. -/
namespace QCCD.Distributed.RetimedInstrument

open QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence
open NetworkReadout NetworkSemantics SymbolicClock

/-- A detector observation writes its detector and its copy. A delivery reads that copy. -/
def bits : NetworkReadout.Step → List Nat
  | .read _ _ d _ m _ => [d,m]
  | .deliver _ m _ => [m]
  | _ => []

def Separate (xs ys : List Nat) := ∀ i ∈ xs, i ∉ ys

instance (xs ys : List Nat) : Decidable (Separate xs ys) :=
  inferInstanceAs (Decidable (∀ i ∈ xs, i ∉ ys))

def Free (a b : NetworkReadout.Step) := Separate a.ions b.ions ∧ Separate (bits a) (bits b)
instance (a b : NetworkReadout.Step) : Decidable (Free a b) := by unfold Free; infer_instance

private def passes (c : Quantum.Classical) : NetworkReadout.Step → Bool
  | .deliver _ m v => c m == v
  | _ => true

private noncomputable def channel (n : Nat) (env : String → ℝ) (e : NetworkReadout.Step) : Reg n → Reg n :=
  match e with
  | .pump _ q _ => Quantum.resetChannel n q
  | _ => densityAction (e.operator n env)

private theorem channel_local (n : Nat) (env : String → ℝ) (e : NetworkReadout.Step) :
    LocalAction (onIons e.ions) (channel n env e) := by
  cases e with
  | pump _ q _ => exact .pair _ _ (local_reset q false) (local_reset q true)
  | _ => exact .single _ (NetworkReadout.Step.operator_local ..)

private noncomputable def update {n} (env : String → ℝ) (e : NetworkReadout.Step) (b : Quantum.Branch n) :=
  {b with classical := e.store b.classical, quantum := channel n env e b.quantum}

private noncomputable def action {n} (env : String → ℝ) (e : NetworkReadout.Step) (s : Quantum.State n) :=
  (s.filter (fun b ↦ passes b.classical e)).map (fun b ↦ update env e b)

/-- The pump here is the full two-Kraus reset, even on an arbitrary input history. -/
private theorem word_action {n} (env : String → ℝ) (e : NetworkReadout.Step) (s : Quantum.State n) :
    e.word.foldl (Atom.act n env) s = action env e s := by
  cases e with
  | read o q d j m v =>
    simpa [NetworkReadout.Step.word, action, passes, update, NetworkReadout.Step.store, channel, NetworkReadout.Step.operator, Atom.act,
      interpretPulseInstruction, Quantum.measure, Quantum.lift, pulseBranch] using
      observe_measure j q d m v s
  | pair j a b v =>
    by_cases hv : a < n ∧ b < n ∧ a ≠ b <;>
      simp [NetworkReadout.Step.word, Atom.act, interact, NetworkFactory.prepare, hv, Quantum.unitaryBranch,
        action, passes, update, NetworkReadout.Step.store, channel, NetworkReadout.Step.operator, densityAction]
  | pulse | pump =>
    induction s with
    | nil => rfl
    | cons b s ih =>
      simpa [NetworkReadout.Step.word, Atom.act, interpretPulseInstruction, Quantum.lift, pulseBranch,
        applyGuard, action, passes, update, NetworkReadout.Step.store, channel,
        NetworkReadout.Step.operator, Quantum.unitaryBranch, Quantum.resetBranch] using ih
  | barrier | release | deliver =>
    simp [NetworkReadout.Step.word, Atom.act, interact, interpretPulseInstruction, Quantum.lift, pulseBranch,
      action, passes, update, NetworkReadout.Step.store, channel, NetworkReadout.Step.operator, densityAction]

private theorem away (e : NetworkReadout.Step) (c : Quantum.Classical) {i : Nat} (h : i ∉ bits e) :
    e.store c i = c i := by
  cases e <;> simp_all [bits, NetworkReadout.Step.store, write]

private theorem stores (a b : NetworkReadout.Step) (h : Separate (bits a) (bits b)) (c : Quantum.Classical) :
    b.store (a.store c) = a.store (b.store c) := by
  funext i
  by_cases ha : i ∈ bits a
  · rw [away b _ (h i ha)]
    cases a with
    | read _ _ d _ m v =>
      simp only [bits, List.mem_cons, List.not_mem_nil, or_false] at ha
      rcases ha with rfl | rfl <;> simp [NetworkReadout.Step.store, write, Function.update_apply]
    | deliver => exact (away b c (h i ha)).symm
    | _ => simp [bits] at ha
  · rw [away a _ ha]
    cases b with
    | read _ _ d _ m v =>
      change write (a.store c) d m v i = write c d m v i
      simp only [write, Function.update_apply, away a c ha]
    | _ => exact away a c ha

private theorem pass_after (a b : NetworkReadout.Step) (h : Separate (bits b) (bits a)) (c : Quantum.Classical) :
    passes (a.store c) b = passes c b := by
  cases b with
  | deliver j m v => simp [passes, away a c (h m (by simp [bits]))]
  | _ => rfl

private theorem commute {n} (env : String → ℝ) (a b : NetworkReadout.Step) (h : Free a b) (s : Quantum.State n) :
    action env b (action env a s) = action env a (action env b s) := by
  have symm : Separate (bits b) (bits a) := fun i hi hj ↦ h.2 i hj hi
  have updates (x : Quantum.Branch n) : update env b (update env a x) = update env a (update env b x) := by
    simp only [update, stores a b h.2, (channel_local n env a).comm (channel_local n env b)
      (fun r ha hb ↦ h.1 r.val ha hb)]
  induction s with
  | nil => rfl
  | cons x xs ih =>
    cases pa : passes x.classical a <;> cases pb : passes x.classical b <;>
      simp [action, pa, pb, show (update env a x).classical = a.store x.classical from rfl,
        show (update env b x).classical = b.store x.classical from rfl,
        pass_after a b symm, pass_after b a h.2, updates] at ih ⊢ <;> exact ih

structure Block (n : Nat) where
  time : Time
  tie : Nat
  op : NetworkReadout.Step
  native : List (Native n)
  matched : native.map Native.atom = op.word

def key {n} (width : Nat) (d : Nat → Nat) (b : Block n) := b.time.eval d * width + b.tie

def ordered {n} (a b : Block n) :=
  if a.tie ≤ b.tie then a.time.bounded b.time else (a.time.advance 1 none).bounded b.time

def Stable {n} (width : Nat) (xs : List (Block n)) :=
  (∀ a ∈ xs, a.tie < width) ∧ xs.Pairwise fun a b ↦ ordered a b = true ∨ Free a.op b.op

instance {n} (width : Nat) (xs : List (Block n)) : Decidable (Stable width xs) := by
  unfold Stable; infer_instance

private theorem ordered_key {n} {a b : Block n} {width} (ha : a.tie < width)
    (h : ordered a b) (d : Nat → Nat) : key width d a ≤ key width d b := by
  unfold ordered at h
  split at h
  next ties =>
    exact Nat.add_le_add (Nat.mul_le_mul_right _ (Time.bounded_sound h d)) ties
  next =>
    have earlier := Time.bounded_sound h d
    simp [Time.advance_eval] at earlier
    have gap := Nat.mul_le_mul_right width earlier
    simp [key, Nat.add_mul] at gap ⊢
    omega

private theorem execute_native {n} (xs : List (Block n)) (extra : Nat) (env : String → ℝ)
    (s : Quantum.State (n+extra)) :
    (xs.flatMap Block.native).foldl (Native.act extra env) s =
      TimeOrder.execute (fun b ↦ action env b.op) xs s := by
  have act : Native.act (n := n) extra env =
      fun state i ↦ Atom.act _ env state i.atom := funext fun state ↦ funext fun i ↦ native_atom ..
  induction xs generalizing s with
  | nil => rfl
  | cons b xs ih =>
    simp only [List.flatMap_cons, List.foldl_append, ih, TimeOrder.execute, List.foldl_cons]
    rw [act, ← List.foldl_map, b.matched, word_action]

/-- Symbolic order checks cover every finite assignment, including zero and coincident times.
Equality is for full native instruments on arbitrary input states and spectator systems. -/
theorem all_durations {n width} {xs : List (Block n)} (ok : Stable width xs)
    (d : Nat → Nat) (extra : Nat) (env : String → ℝ) (s : Quantum.State (n+extra)) :
    ((TimeOrder.byStart (key width d) xs).flatMap Block.native).foldl (Native.act extra env) s =
      (xs.flatMap Block.native).foldl (Native.act extra env) s := by
  have ord := TimeOrder.commutes_byStart (independent := fun a b ↦ Free a.op b.op) (key width d) xs
    (by
      have aux {ys : List (Block n)} (lt : ∀ a ∈ ys, a.tie < width)
          (hp : ys.Pairwise fun a b ↦ ordered a b = true ∨ Free a.op b.op) :
          ys.Pairwise fun a b ↦ key width d b < key width d a → Free a.op b.op := by
        induction ys with
        | nil => exact .nil
        | cons a ys ih =>
          obtain ⟨head,tail⟩ := List.pairwise_cons.mp hp
          refine List.pairwise_cons.mpr ⟨fun b hb inv ↦ ?_, ih (fun b hb ↦ lt b (.tail _ hb)) tail⟩
          exact (head b hb).resolve_left fun bound ↦
            (Nat.not_lt_of_ge (ordered_key (lt a (.head _)) bound d)) inv
      exact aux ok.1 ok.2)
  rw [execute_native, execute_native]
  exact (ord.execute_eq (act := fun b ↦ action env b.op) (fun a b h ↦ commute env a.op b.op h) s).symm

end QCCD.Distributed.RetimedInstrument
