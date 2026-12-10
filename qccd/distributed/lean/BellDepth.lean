import BatchWindows

/-! The minimum remaining Bell depth under the circuit's per-wire dependencies. -/
namespace QCCD.Distributed.BellDepth

open Lean QCCD.OpenQASM

abbrev Clock := Nat → Nat
abbrev Gate := Normalized.Gate

/-- A local CX transfers dependencies between its operands even though it uses no Bell pair. -/
def need (homes : List Nat) (next : Clock) : Gate → Nat
  | .u _ _ _ q => next q
  | .cx c t => max (next c) (next t) + (NativeWindows.remote homes (.cx c t)).toNat

def record (next : Clock) (g : Gate) (depth : Nat) : Clock :=
  fun q ↦ if (NetworkCircuit.wires g).contains q then depth else next q

/-- Arbitrary reverse distances, allowing idle intervals and additional hardware constraints. -/
inductive Timing (homes : List Nat) : List Gate → Clock → List Nat → Prop
  | nil : Timing homes [] (fun _ ↦ 0) []
  | cons {gs next depths g d} : Timing homes gs next depths → need homes next g ≤ d →
      Timing homes (g :: gs) (record next g d) (d :: depths)

def profile (homes : List Nat) : List Gate → Clock × List Nat
  | [] => (fun _ ↦ 0, [])
  | g :: gs =>
    let (next, depths) := profile homes gs
    let d := need homes next g
    (record next g d, d :: depths)

private theorem need_mono {a b : Clock} (h : ∀ q, a q ≤ b q) (homes : List Nat) (g : Gate) :
    need homes a g ≤ need homes b g := by
  cases g with
  | u _ _ _ q => exact h q
  | cx c t => exact Nat.add_le_add_right (max_le_max (h c) (h t)) _

/-- The computed priorities themselves form a feasible timing in the dependency model. -/
theorem attained (homes : List Nat) (gs : List Gate) :
    Timing homes gs (profile homes gs).1 (profile homes gs).2 := by
  induction gs with
  | nil => exact .nil
  | cons g gs ih => exact .cons ih (Nat.le_refl _)

/-- Every dependency-respecting timing has at least the computed depth at every occurrence. -/
theorem least {homes gs next depths} (schedule : Timing homes gs next depths) :
    (∀ q, (profile homes gs).1 q ≤ next q) ∧
      List.Forall₂ (· ≤ ·) (profile homes gs).2 depths := by
  induction schedule with
  | nil => exact ⟨fun _ ↦ Nat.le_refl _, .nil⟩
  | @cons gs next depths g d _ legal ih =>
    have head := (need_mono ih.1 _ g).trans legal
    refine ⟨fun q ↦ ?_, .cons head ih.2⟩
    change record _ g _ q ≤ record next g d q
    unfold record
    split <;> first | exact head | exact ih.1 q

private theorem peak_mono {left right : List Nat} (order : List.Forall₂ (· ≤ ·) left right)
    {a b : Nat} (initial : a ≤ b) : left.foldl max a ≤ right.foldl max b := by
  induction order generalizing a b with
  | nil => exact initial
  | cons head _ ih => exact ih (max_le_max initial head)

/-- The peak is the exact remote-gate depth with unlimited hardware and zero local duration. -/
theorem minimum_depth (homes : List Nat) (gs : List Gate) :
    IsLeast {d | ∃ next levels, Timing homes gs next levels ∧ levels.foldl max 0 = d}
      ((profile homes gs).2.foldl max 0) := by
  refine ⟨⟨_, _, attained homes gs, rfl⟩, ?_⟩
  rintro _ ⟨_, _, timing, rfl⟩
  exact peak_mono (least timing).2 (Nat.le_refl 0)

/-- Prescribe the layer of each remote call and propagate local dependencies through it. -/
def realize (homes : List Nat) : (gs : List Gate) → (labels : List (Option Nat)) →
    Option {p : Clock × List Nat // Timing homes gs p.1 p.2 ∧
      List.Forall₂ (fun l d ↦ l = none ∨ l = some d) labels p.2}
  | [], [] => some ⟨(_, []), .nil, .nil⟩
  | g :: gs, label :: labels => do
    let ⟨(next, ds), timing, pinned⟩ ← realize homes gs labels
    let first := need homes next g
    let d := label.getD first
    if h : first ≤ d then
      have kept : label = none ∨ label = some d := by cases label <;> simp [d]
      return ⟨(record next g d, d :: ds), .cons timing h, .cons kept pinned⟩
    else none
  | _, _ => none

def verifyFile (j : Json) : Except String Json := do
  let base ← BatchWindows.verifyFile j
  let source ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let homes ← j.getObjValAs? (List Nat) "homes"
  let depths := (profile homes source.gates).2
  unless depths == (← j.getObjValAs? (List Nat) "priorities") do
    throw "Bell priorities differ from the source dependencies and placement"
  let groups ← j.getObjValAs? (List (List Nat)) "rounds"
  let calls ← base.getObjValAs? (List Nat) "roundCalls"
  let gates := source.gates.toArray
  let mut layers := 0
  let mut labels := Array.replicate gates.size (none : Option Nat)
  for (group, count) in (groups.zip calls).reverse do
    if count > 0 then
      layers := layers + 1
      for i in group do
        let some g := gates[i]? | throw "missing batch occurrence"
        if NativeWindows.remote homes g then labels := labels.set! i (some layers)
  let some ⟨(_, levels), timing, _⟩ := realize homes source.gates labels.toList
    | throw "two dependent remote calls occupy the same or reversed layers"
  unless levels.foldl max 0 == layers do throw "inconsistent layer count"
  have _ := least timing
  have _ := minimum_depth homes source.gates
  let report := base.setObjVal! "windowTheorem" (← base.getObjVal? "theorem")
  let report := report.setObjVal! "theorem" (toJson (toString ``minimum_depth))
  let report := report.setObjVal! "proposedBellLayers" (toJson layers)
  return report.setObjVal! "bellDepth" (toJson (depths.foldl max 0))

end QCCD.Distributed.BellDepth

open Lean QCCD.Distributed.BellDepth in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BELL_DEPTH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
