import Lean.Data.Json

/-! Exact postselected columns in the quarter-turn native pulse model. A common nonzero
scalar per primitive can be omitted from every column (Hadamard normalization, for example). -/
namespace QCCD.Distributed.NativeBranch

open Lean

abbrev Amp := Int × Int

def plus (a b : Amp) : Amp := (a.1 + b.1, a.2 + b.2)
def times (a b : Amp) : Amp := (a.1*b.1 - a.2*b.2, a.1*b.2 + a.2*b.1)
def phase (k : Nat) (a : Amp) : Amp :=
  match k % 4 with
  | 0 => a
  | 1 => (-a.2, a.1)
  | 2 => (-a.1, -a.2)
  | _ => (a.2, -a.1)

structure Op where
  kind : String
  q : Nat
  t : Nat
  turn : Nat
  axis : Nat
  deriving FromJson

def supported (width : Nat) (o : Op) : Bool :=
  o.q < width && o.turn < 4 && o.axis < 4 &&
    (["I","X","Y","Z","S","S_DAG","H","P0","P1","R"].contains o.kind ||
     (["CX","MS"].contains o.kind && o.t < width && o.q != o.t))

def step (v : Array Amp) (o : Op) : Array Amp := Id.run do
  let mask := 2^o.q
  let both := if o.kind == "MS" then mask + 2^o.t else mask
  return (Array.range v.size).map fun x ↦ Id.run do
    let here := v[x]!
    let one := x.testBit o.q
    match o.kind with
    | "I" => return here
    | "H" => return plus (if one then phase 2 here else here) v[x ^^^ mask]!
    | "X" => return v[x ^^^ mask]!
    | "Y" => return phase (if one then 1 else 3) v[x ^^^ mask]!
    | "Z" => return if one then phase 2 here else here
    | "S" => return if one then phase 1 here else here
    | "S_DAG" => return if one then phase 3 here else here
    | "CX" => return if one then v[x ^^^ 2^o.t]! else here
    | "P0" => return if one then (0,0) else here
    | "P1" => return if one then here else (0,0)
    | _ =>
      -- R acts about cos(phi) X + sin(phi) Y. MS acts about X tensor X.
      let k := if o.kind == "MS" then 0 else if one then o.axis else 4-o.axis
      let flipped := phase k v[x ^^^ both]!
      match o.turn with
      | 0 => return here
      | 1 => return plus here (phase 3 flipped)
      | 2 => return flipped
      | _ => return plus here (phase 1 flipped)

def column (width input : Nat) (code : List Op) : Array Amp :=
  code.foldl step ((Array.range (2^width)).map fun x ↦ if x == input then (1,0) else (0,0))

structure Input where
  dataWidth : Nat
  width : Nat
  source : List Op
  native : List Op
  deriving FromJson

def entries (w : Input) : List (Amp × Amp) := Id.run do
  let mut out := #[]
  for input in [:2^w.dataWidth] do
    let src := column w.width input w.source
    let tgt := column w.width input w.native
    out := out ++ src.zip tgt
  return out.toList

/-- One ratio for every column and every output row, including nonzero network outputs. -/
def SameBranch (w : Input) (s t : Amp) : Prop :=
  s ≠ (0,0) ∧ t ≠ (0,0) ∧ ∀ e ∈ entries w, times e.1 t = times e.2 s

def check (w : Input) : Option (Amp × Amp) :=
  if w.dataWidth ≤ w.width && w.width ≤ 12 && w.width + w.dataWidth ≤ 16 &&
      w.source.all (supported w.dataWidth) && w.native.all (supported w.width) then
    let es := entries w
    match es.find? (fun e ↦ e.1 != (0,0)) with
    | none => none
    | some (s,t) =>
      if s != (0,0) && t != (0,0) && es.all (fun e ↦ times e.1 t == times e.2 s) then
        some (s,t) else none
  else none

theorem check_sound {w : Input} {s t : Amp} (ok : check w = some (s,t)) : SameBranch w s t := by
  unfold check at ok
  split at ok
  · dsimp only at ok
    split at ok
    · contradiction
    · split at ok
      next h =>
        cases ok
        simpa [SameBranch, and_assoc] using h
      next => contradiction
  · contradiction

def run (j : Json) : Except String Json := do
  let w ← fromJson? j
  let some (s,t) := check w | throw "native branch differs from source or exceeds exact model"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.NativeBranch.check_sound"),
    ("inputColumns", toJson (2^w.dataWidth : Nat)), ("outputRows", toJson (2^w.width : Nat)),
    ("sourcePivot", toJson s), ("nativePivot", toJson t)]

end QCCD.Distributed.NativeBranch
