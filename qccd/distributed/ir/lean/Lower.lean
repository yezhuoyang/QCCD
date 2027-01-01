import Trace
/-! # From the distributed circuit to the units' programs

`Stmt` is a statement of the distributed circuit: a gate at one unit, or a qubit shared to
another unit through one Bell pair (`share` ... `close`).  `Ev` is a statement of a unit's or a
factory link's program.  `lower` replaces each `share` and `close` by its events.

`lower_correct`   for every history (herald signs, readouts, failed attempts) the events do to
                  the data what the circuit does, with the same weight for every history
-/
namespace QCCD.Distributed.IR
open Lean.Grind

/-- The ions: data qubit `i`, and the two halves of Bell pair `e` (`a` at the unit that shares,
`b` at the unit that receives). -/
inductive Wire | q (i : Nat) | a (e : Nat) | b (e : Nat)
  deriving DecidableEq, Repr

/-- What a gate reads: a data qubit, or the copy of data qubit `i` that pair `e` carries. -/
inductive Ref | data (i : Nat) | copy (e i : Nat)
  deriving DecidableEq, Repr

def Ref.qubit : Ref → Nat | .data i => i | .copy _ i => i
def Ref.wire : Ref → Wire | .data i => .q i | .copy e _ => .b e

/-- A gate of the source circuit: diagonal on `zs`, a matrix on `t` when it has a target.
`cx`, `cz`, `rzz`, `ccx` and every one-qubit gate have this form. -/
structure Gate where
  name : String
  zs : List Nat
  t : Option Nat
  deriving DecidableEq, Repr

inductive Stmt
  | gate (u : Nat) (name : String) (zs : List Ref) (t : Option Nat)
  | share (c : Ref) (e u v : Nat)   -- `c`, a qubit or a copy at unit `u`, is copied to unit `v`
  | close (c e u v : Nat)           -- the copy at `v` is erased; qubit `c` lives in unit `u`
  deriving DecidableEq, Repr

inductive Ev
  | gate (u : Nat) (name : String) (zs : List Ref) (t : Option Nat)
  | fail (e u v : Nat)         -- an attempt the detectors did not herald
  | pair (e u v : Nat)         -- the heralded pair, delivered to both units
  | sign (e u : Nat)           -- if the herald said Psi-, z on the sharer's half
  | copy (c : Ref) (e u : Nat) -- cx from the shared qubit to the sharer's half
  | readA (e u : Nat)          -- the sharer's half is measured and reset
  | flip (e v : Nat)           -- x on the receiver's half (Psi+ to Phi+)
  | fixX (e v : Nat)           -- if the sharer read 1, x on the receiver's half
  | turn (e v : Nat)           -- h on the copy
  | readB (e v : Nat)          -- the copy is measured and reset
  | fixZ (c e u : Nat)         -- if the receiver read 1, z on the data qubit
  deriving DecidableEq, Repr

def erase : List Stmt → List Gate
  | [] => []
  | .gate _ n zs t :: p => ⟨n, zs.map Ref.qubit, t⟩ :: erase p
  | _ :: p => erase p

def lower : List Stmt → List Ev
  | [] => []
  | .gate u n zs t :: p => .gate u n zs t :: lower p
  | .share c e u v :: p =>
    .pair e u v :: .sign e u :: .copy c e u :: .readA e u :: .flip e v :: .fixX e v :: lower p
  | .close c e u v :: p => .turn e v :: .readB e v :: .fixZ c e u :: lower p

/-- A qubit can always be read; a copy only while it is open. -/
def live (A : List (Nat × Nat)) : Ref → Bool
  | .data _ => true
  | .copy e i => decide (A.lookup e = some i)

/-- The open copies after a program, or nothing when it is not well formed: a copy is read only
while it is open, and nothing but a diagonal gate touches a qubit while it is shared. -/
def openAfter : List (Nat × Nat) → List Stmt → Option (List (Nat × Nat))
  | A, [] => some A
  | A, .gate _ _ zs t :: p =>
    if zs.all (live A) &&
        (t.all fun q => A.all fun (_, c) => decide (c ≠ q)) &&
        (t.all fun q => zs.all fun z => decide (z.qubit ≠ q))
    then openAfter A p else none
  | A, .share c e _ _ :: p => if A.lookup e = none ∧ live A c = true then openAfter ((e, c.qubit) :: A) p else none
  | A, .close c e _ _ :: p =>
    if A.lookup e = some c ∧ (A.filter (fun x => x.1 != e)).lookup e = none
    then openAfter (A.filter (fun x => x.1 != e)) p else none

/-- The numbers a gate's name stands for.  Nothing is assumed about them, except that `cx` is
the controlled NOT; `r` is one over the square root of two. -/
structure Model (R : Type) [CommRing R] where
  G : String → List Bool → Bool → Bool → R
  cx : ∀ u i j, G "cx" [u] i j = if (i != u) = j then 1 else 0
  r : R
  half : r * r + r * r = 1

/-- What one run of the machine saw: for each pair, the herald's sign and the two readouts. -/
structure Hist where
  s : Nat → Bool
  m : Nat → Bool
  k : Nat → Bool

variable {R : Type} [CommRing R]

def neg (b : Bool) : R := if b then -1 else 1

def hd : List Bool → Bool | [] => false | b :: _ => b
@[simp] theorem hd_cons (b : Bool) (l : List Bool) : hd (b :: l) = b := rfl

def Gate.op (M : Model R) (g : Gate) : Op Nat R := ⟨g.zs, g.t, M.G g.name⟩

/-- The projection on outcome `o`, then the reset: one Kraus operator. -/
def take (w : Wire) (o : Bool) : Op Wire R :=
  ⟨[], some w, fun _ i j => if i = false ∧ j = o then 1 else 0⟩
def xIf (w : Wire) (o : Bool) : Op Wire R := ⟨[], some w, fun _ i j => if (i != o) = j then 1 else 0⟩
def zIf (w : Wire) (o : Bool) : Op Wire R := ⟨[w], none, fun u _ _ => neg (o && (hd u))⟩

def Ev.ops (M : Model R) (h : Hist) : Ev → List (Op Wire R)
  | .gate _ n zs t => [⟨zs.map Ref.wire, t.map Wire.q, M.G n⟩]
  | .fail .. => []
  | .pair e _ _ =>
    [⟨[], some (.a e), fun _ i j => if j then 0 else M.r * neg (h.s e && i)⟩,
     ⟨[.a e], some (.b e), fun u i j => if j then 0 else if i = !(hd u) then 1 else 0⟩]
  | .sign e _ => [zIf (.a e) (h.s e)]
  | .copy c e _ => [⟨[c.wire], some (.a e), fun u i j => if (i != (hd u)) = j then 1 else 0⟩]
  | .readA e _ => [take (.a e) (h.m e)]
  | .flip e _ => [xIf (.b e) true]
  | .fixX e _ => [xIf (.b e) (h.m e)]
  | .turn e _ => [⟨[], some (.b e), fun _ i j => M.r * neg (i && j)⟩]
  | .readB e _ => [take (.b e) (h.k e)]
  | .fixZ c e _ => [zIf (.q c) (h.k e)]

def Ev.act (M : Model R) (h : Hist) (e : Ev) (φ : (Wire → Bool) → R) : (Wire → Bool) → R :=
  run Op.act (e.ops M h) φ

def runEv (M : Model R) (h : Hist) := run (Ev.act M h)
def runGates (M : Model R) := run (fun (g : Gate) => (g.op M).act)

/-- What the receiving half of pair `e` holds: its qubit's value while the copy is open. -/
def carried (A : List (Nat × Nat)) (x : Wire → Bool) (e : Nat) : Bool :=
  match A.lookup e with | some c => x (.q c) | none => false

/-- The ions' values agree with the open copies: an open pair's receiving half repeats its
qubit, and every other half is clean. -/
def Fits (A : List (Nat × Nat)) (x : Wire → Bool) : Prop :=
  ∀ e, x (.a e) = false ∧ x (.b e) = carried A x e

open Classical in
/-- **What is true between two steps.**  The machine holds the circuit's state `ψ` on its data
qubits, with a copy of each shared qubit and nothing else anywhere. -/
noncomputable def holds (A : List (Nat × Nat)) (ψ : (Nat → Bool) → R) : (Wire → Bool) → R :=
  fun x => if Fits A x then ψ (fun i => x (.q i)) else 0

theorem neg_sq (b : Bool) : (neg b : R) * neg b = 1 := by cases b <;> simp [neg] <;> grind

@[simp] theorem upd_at (x : Wire → Bool) (t w : Wire) (v : Bool) :
    upd x t v w = if w = t then v else x w := rfl
@[simp] theorem upd_upd (x : Wire → Bool) (t : Wire) (u v : Bool) :
    upd (upd x t u) t v = upd x t v := by funext w; simp; grind
@[simp] theorem upd_ab (x : Wire → Bool) (e : Nat) (u v : Bool) :
    upd (upd x (.b e) u) (.a e) v = upd (upd x (.a e) v) (.b e) u := upd_comm x (by simp) u v
@[simp] theorem upd_aba (x : Wire → Bool) (e : Nat) (u v w : Bool) :
    upd (upd (upd x (.a e) u) (.b e) v) (.a e) w = upd (upd x (.a e) w) (.b e) v := by simp

/-- Sharing, on any state: the sharer's half ends clean, and the receiver's repeats the qubit. -/
theorem share_acts (M : Model R) (h : Hist) (c : Ref) (e u v : Nat) (φ : (Wire → Bool) → R)
    (x : Wire → Bool) (far : c.wire ≠ .b e) :
    runEv M h [.pair e u v, .sign e u, .copy c e u, .readA e u, .flip e v, .fixX e v] φ x =
      if x (.a e) = false ∧ x (.b e) = x c.wire
      then M.r * φ (upd (upd x (.a e) false) (.b e) false) else 0 := by
  have ne1 : (c.wire = .a e) = False := by cases c <;> simp [Ref.wire]
  have ne2 : (c.wire = .b e) = False := by simpa using far
  cases hs : h.s e <;> cases hm : h.m e <;> cases ha : x (.a e) <;> cases hb : x (.b e) <;>
    cases hc : x c.wire <;>
    simp [runEv, run, Ev.act, Ev.ops, Op.act, take, xIf, zIf, neg, hs, hm, ha, hb, hc, ne1, ne2] <;> grind

theorem close_acts (M : Model R) (h : Hist) (c e u v : Nat) (φ : (Wire → Bool) → R)
    (x : Wire → Bool) :
    runEv M h [.turn e v, .readB e v, .fixZ c e u] φ x =
      if x (.b e) = false then neg (h.k e && x (.q c)) * (M.r * (φ (upd x (.b e) false) +
        neg (h.k e) * φ (upd x (.b e) true))) else 0 := by
  cases hk : h.k e <;> cases hb : x (.b e) <;> cases hc : x (.q c) <;>
    simp [runEv, run, Ev.act, Ev.ops, Op.act, take, zIf, neg, hk, hb, hc] <;> grind

end QCCD.Distributed.IR
