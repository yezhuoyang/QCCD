import NativeColumns
import RegisterSlice
import QCCD.Dynamic.TimeOrder

/-! Certify the actual chronological native trace of one successful feedback branch.
Only the columns of individual source gates are enumerated. -/
namespace QCCD.Distributed.PulseOrder

open Lean NativeBranch QCCD.Native.Quantum QCCD.Dynamic.Independence QCCD.Dynamic.TimeOrder

deriving instance DecidableEq for Op

structure Pulse where
  job : Nat
  op : Op
  deriving DecidableEq

def binary (o : Op) := o.kind == "CX" || o.kind == "MS"

def wires (o : Op) := if binary o then [o.q, o.t] else [o.q]

def overlaps (a b : Pulse) := (wires a.op).any (wires b.op).contains

/-- Only pulses on disjoint ions may be inverted when regrouping by source gate. -/
def Serializable (xs : List Pulse) : Prop :=
  xs.Pairwise fun a b ↦ b.job < a.job → overlaps a b ≠ true

instance (xs : List Pulse) : Decidable (Serializable xs) := by unfold Serializable; infer_instance

abbrev Reg (n : Nat) := Matrix (Basis n) (Basis n) ℂ

private def amp (a : Amp) : ℂ := ⟨a.1, a.2⟩

-- QCCDCert addresses the control first in its big-endian two-ion matrix.
private def little (i : Fin 4) := 2 * (i.val % 2) + i.val / 2

noncomputable def operator (n : Nat) (o : Op) : Reg n :=
  if h : o.q < n then
    if binary o then
      if t : o.t < n then embed2 ⟨o.q,h⟩ ⟨o.t,t⟩ fun r c ↦
        amp ((column 2 (little c) [{o with q := 0, t := 1}])[little r]!)
      else 1
    else embed1 ⟨o.q,h⟩ fun r c ↦ amp ((column 1 c.val [{o with q := 0}])[r.val]!)
  else 1

theorem operator_local (n : Nat) (o : Op) :
    Local (fun r : Fin n ↦ r.val ∈ wires o) (operator n o) := by
  unfold operator
  split
  · split
    next b =>
      split
      · exact (local_embed2 _ _ _).congr fun r ↦ by simp [wires, b, Fin.ext_iff]
      · exact local_one _
    next b => exact (local_embed1 _ _).congr fun r ↦ by simp [wires, b, Fin.ext_iff]
  · exact local_one _

/-- A wire assignment changes only the participating ion indices of an actual pulse. -/
inductive Relocated {k n} (f : Fin k ↪ Fin n) : Op → Op → Prop
  | unary (o : Op) (q : o.q < k) (one : binary o = false) :
    Relocated f o {o with q := f ⟨o.q,q⟩}
  | pair (o : Op) (q : o.q < k) (t : o.t < k) (two : binary o = true) :
    Relocated f o {o with q := f ⟨o.q,q⟩, t := f ⟨o.t,t⟩}

theorem relocate_operator {k n} {f : Fin k ↪ Fin n} {o g} (h : Relocated f o g) :
    RegisterSlice.lift f (operator k o) = operator n g := by
  cases h with
  | unary q one =>
    have same : binary {o with q := f ⟨o.q,q⟩} = false := one
    simp [operator, q, one, same, RegisterSlice.lift_embed1]
  | pair q t two =>
    have same : binary {o with q := f ⟨o.q,q⟩, t := f ⟨o.t,t⟩} = true := two
    simp [operator, q, t, two, same, RegisterSlice.lift_embed2]

/-- Transport the chronological product of local pulse matrices to the physical ions. -/
theorem relocate_program {k n} (f : Fin k ↪ Fin n) {ls gs : List Op}
    (h : List.Forall₂ (Relocated f) ls gs) (v : Reg k) :
    RegisterSlice.lift f (ls.foldl (fun acc o ↦ operator k o * acc) v) =
      gs.foldl (fun acc o ↦ operator n o * acc) (RegisterSlice.lift f v) := by
  induction h generalizing v with
  | nil => rfl
  | cons head _ ih =>
    simp only [List.foldl_cons, ih, RegisterSlice.lift_mul, relocate_operator head]

/-- Regrouping the *actual* pulses of every admitted execution preserves its whole-register
operator, including projective readout, unnormalized branches and any spectator register. -/
theorem serial_operator {xs : List Pulse} (ok : Serializable xs) (n : Nat) (v : Reg n) :
    Dynamic.TimeOrder.execute (fun p acc ↦ operator n p.op * acc) xs v =
      Dynamic.TimeOrder.execute (fun p acc ↦ operator n p.op * acc) (byStart Pulse.job xs) v := by
  apply (commutes_byStart (independent := fun a b ↦ overlaps a b ≠ true) Pulse.job xs ok).execute_eq _ v
  intro a b free acc
  have disjoint (i : Fin n) (hb : i.val ∈ wires b.op) (ha : i.val ∈ wires a.op) : False :=
    free (List.any_eq_true.mpr ⟨_, ha, List.contains_iff_mem.mpr hb⟩)
  rw [← mul_assoc, (operator_local n b.op).commute (operator_local n a.op) disjoint, mul_assoc]

def blocks (count : Nat) (trace : List Pulse) : List (List Pulse) :=
  (List.range count).map fun i ↦ trace.filter (fun p ↦ p.job == i)

/-- The chronological matrix equals the product of the particular per-gate programs whose
columns are checked. All quantum instructions, including factory and reset pulses, participate. -/
theorem grouped_operator {trace : List Pulse} {count} (safe : Serializable trace)
    (cover : byStart Pulse.job trace = (blocks count trace).flatten) (n : Nat) (v : Reg n) :
    Dynamic.TimeOrder.execute (fun p acc ↦ operator n p.op * acc) trace v =
      (blocks count trace).foldl (fun acc ps ↦
        ps.foldl (fun current p ↦ operator n p.op * current) acc) v := by
  rw [serial_operator safe, cover]
  simp [Dynamic.TimeOrder.execute, List.foldl_flatten]

structure Gate where
  name : String
  wires : List Nat
  deriving FromJson, DecidableEq

structure Edge where
  kind : String
  job : Option Nat
  ns : Nat
  key : String
  deriving FromJson

structure Packet where
  key : String
  ops : List Op
  deriving FromJson

private def localize (ions : List Nat) (o : Op) : Op :=
  {o with q := ions.idxOf o.q, t := if binary o then ions.idxOf o.t else 0}

def callInput (ions : List Nat) (g : Gate) (code : List Op) : Input :=
  ⟨g.wires.length, ions.length, [⟨g.name, 0, 1, 0, 0⟩], code.map (localize ions)⟩

def basisNumber : (n : Nat) → Basis n → Nat
  | 0, _ => 0
  | n+1, x => (x 0).val + 2 * basisNumber n (fun i ↦ x i.succ)

theorem number_lt (n) (x : Basis n) : basisNumber n x < 2^n := by
  induction n with
  | zero => decide +revert
  | succ n ih =>
    have := ih (fun i ↦ x i.succ)
    have := (x 0).isLt
    simp only [basisNumber, pow_succ]
    omega

def columns (w : Input) (code : List Op) :=
  (Array.range (2^w.dataWidth)).map fun i ↦ column w.width i code

private theorem getColumn (w : Input) (code : List Op) (i : Nat) (hi : i < 2^w.dataWidth) :
    (columns w code)[i]! = column w.width i code := by
  have bound : i < (columns w code).size := by simpa [columns] using hi
  rw [getElem!_pos (columns w code) i bound]
  simp [columns]

def Proportional (d k : Nat) (s t : Array (Array Amp)) (a b : Amp) : Prop :=
  a ≠ (0,0) ∧ b ≠ (0,0) ∧ ∀ (i : Fin (2^d)) (o : Fin (2^k)),
    times ((s[i.val]!)[o.val]!) b = times ((t[i.val]!)[o.val]!) a

instance (d k s t a b) : Decidable (Proportional d k s t a b) := by
  unfold Proportional
  infer_instance

def gateCheck (w : Input) : Option (Amp × Amp) := do
  guard (w.dataWidth ≤ w.width && w.width ≤ 4 && w.source.all (supported w.dataWidth) &&
    w.native.all (supported w.width))
  let s := columns w w.source
  let t := columns w w.native
  let (a,b) ← (s[0]!.zip t[0]!).find? (fun p ↦ p.1 != (0,0))
  if Proportional w.dataWidth w.width s t a b then some (a,b) else none

theorem gateCheck_sound {w a b} (ok : gateCheck w = some (a,b)) :
    Proportional w.dataWidth w.width (columns w w.source) (columns w w.native) a b := by
  unfold gateCheck at ok
  simp only [guard, pure, Bind.bind, Option.bind] at ok
  split at ok <;> simp_all only [reduceCtorEq]
  split at ok <;> simp_all only [reduceCtorEq]
  split at ok <;> simp_all

private theorem amp_times (x y : Amp) : amp (times x y) = amp x * amp y := by
  apply Complex.ext <;> simp [amp, times, Complex.mul_re, Complex.mul_im]

private theorem amp_ne {p : Amp} (h : p ≠ (0,0)) : amp p ≠ 0 := by
  intro eq
  apply h
  apply Prod.ext
  · have e : (p.1 : ℝ) = 0 := congrArg Complex.re eq
    exact_mod_cast e
  · have e : (p.2 : ℝ) = 0 := congrArg Complex.im eq
    exact_mod_cast e

noncomputable def decoded (w : Input) (code : List Op) : Reg w.width := fun x y ↦
  amp ((column w.width (basisNumber _ y) code)[basisNumber _ x]!)

/-- Certifying at most four local wires suffices for this block on *any* larger register.
Every dirty output row is included, so a nonzero residual work bit fails admission. -/
theorem embedded_call {w a b} (ok : gateCheck w = some (a,b))
    {n} (f : Fin w.width ↪ Fin n) (v : Reg n)
    (ready : ∀ y z, ¬basisNumber _ (y ∘ f) < 2^w.dataWidth → v y z = 0) :
    amp b / amp a ≠ 0 ∧
    RegisterSlice.lift f (decoded w w.native) * v =
      (amp b / amp a) • (RegisterSlice.lift f (decoded w w.source) * v) := by
  obtain ⟨ha,hb,eq⟩ := gateCheck_sound ok
  refine ⟨div_ne_zero (amp_ne hb) (amp_ne ha), RegisterSlice.clean_action f
    (fun y ↦ basisNumber _ y < 2^w.dataWidth) _ _ _ ?_ v ready⟩
  intro x y hy
  have h := congrArg amp (eq ⟨_,hy⟩ ⟨_,number_lt _ x⟩)
  simp only [getColumn _ _ _ hy, amp_times] at h
  unfold decoded
  field_simp [amp_ne ha]
  linear_combination -h

private def eventPulses (e : Edge) (p : Packet) : Except String (List Pulse) := do
  unless e.key == p.key do throw "pulse packet belongs to another clock event"
  match e.kind with
  | "gate" | "factory" => if p.ops.isEmpty then throw "missing native operation"
  | "measure" =>
    let [o] := p.ops | throw "expected one readout projector"
    unless o.kind == "P0" || o.kind == "P1" do throw "invalid readout projector"
  | "reset" =>
    unless p.ops.isEmpty || (p.ops.map Op.kind == ["X"]) do throw "invalid conditional reset"
  | _ => unless p.ops.isEmpty do throw "pulse at a non-quantum clock event"
  if p.ops.isEmpty then return []
  let some job := e.job | throw "unowned pulse"
  return p.ops.map fun o ↦ ⟨job, o⟩

structure CallSpec where
  gate : Gate
  ions : List Nat
  physical : List Op

structure DecodedTrace where
  data : Nat
  width : Nat
  source : List Gate
  trace : List Pulse
  calls : List CallSpec

def decodeTrace (j : Json) : Except String DecodedTrace := do
  let clock ← j.getObjVal? "clock"
  let run ← clock.getObjVal? "circuit"
  let gates ← run.getObjValAs? (List Gate) "sourceGates"
  let jobs ← run.getObjValAs? (List Json) "jobs"
  let homes ← (← run.getObjVal? "machine").getObjValAs? (List Nat) "homes"
  let slots ← j.getObjValAs? (List (Nat × Nat)) "work"
  unless slots.Nodup ∧ jobs.length = gates.length do throw "invalid work register or gate count"
  let edges ← clock.getObjValAs? (List Edge) "nodes"
  let starts ← j.getObjValAs? (List Nat) "starts"
  let packets ← j.getObjValAs? (List Packet) "packets"
  unless starts.length == edges.length && packets.length == edges.length do throw "incomplete clock"
  let mut batches := []
  for ((e,t), p) in (edges.zip starts).zip packets do
    let atTime := if e.kind == "factory" then 2*(t+e.ns) else 2*t+1
    batches := (atTime, ← eventPulses e p) :: batches
  let trace := (byStart Prod.fst batches.reverse).flatMap Prod.snd
  unless trace.all (fun p ↦ p.job < gates.length && supported (homes.length + slots.length) p.op) do
    throw "pulse outside the physical register or source circuit"
  unless Serializable trace do throw "interleaved calls reverse two pulses on the same ion"
  let programs := blocks gates.length trace
  unless byStart Pulse.job trace == programs.flatten do throw "gate programs do not cover the trace"
  let mut calls := []
  for ((g,job),id) in (gates.zip jobs).zipIdx do
    unless (← job.getObjValAs? Gate "gate") == g && g.wires.all (· < homes.length) do
      throw "gate binding differs from source"
    let mut ions := g.wires
    let prep ← job.getObjVal? "prep"
    if prep != Json.null then
      let assigned ← prep.getObjValAs? (List Nat) "slots"
      unless g.name == "CX" && g.wires.length == 2 && assigned.length == 2 do throw "invalid remote call"
      for (q,s) in g.wires.zip assigned do
        let addr := (homes[q]!,s)
        unless slots.contains addr do throw "missing physical work ion"
        ions := ions ++ [homes.length + slots.idxOf addr]
    else unless g.wires.length == 1 || (g.name == "CX" && g.wires.length == 2) do
      throw "unsupported local gate"
    unless ions.Nodup do throw "aliased operands"
    let code := (programs[id]?.getD []).map Pulse.op
    calls := ⟨g, ions, code⟩ :: calls
  return ⟨homes.length, homes.length + slots.length, gates, trace, calls.reverse⟩

def verifyTraceWith (checkProduct : Input → Bool) (j : Json) : Except String Json := do
  let p ← decodeTrace j
  let mut columns := 0
  for (c,id) in p.calls.zipIdx do
    let w := callInput c.ions c.gate c.physical
    unless (gateCheck w).isSome do
      throw s!"native columns disagree with source gate {id} or dirty a returned work ion"
    unless checkProduct w do throw s!"pulse matrix product disagrees with the columns of gate {id}"
    columns := columns + 2^c.gate.wires.length
  return Json.mkObj [("orderTheorem",toJson "QCCD.Distributed.PulseOrder.grouped_operator"),
    ("columnTheorem",toJson "QCCD.Distributed.PulseOrder.embedded_call"),
    ("pulses",toJson p.trace.length), ("sourceGates",toJson p.source.length), ("inputColumns",toJson columns)]

def verifyTrace := verifyTraceWith (fun _ ↦ true)

end QCCD.Distributed.PulseOrder

open Lean QCCD.Distributed.PulseOrder in
def main (args : List String) : IO UInt32 := do
  let [path] := args | IO.eprintln "expected a timed native branch"; return 2
  match (Json.parse (← IO.FS.readFile path)).bind verifyTrace with
  | .error msg => IO.eprintln msg; return 1
  | .ok data => IO.println data.compress; return 0
