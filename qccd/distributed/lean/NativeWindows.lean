import EndpointSemantics

/-! Enumerate source intervals that fit a signed native controller's Bell-call capacity. -/
namespace QCCD.Distributed.NativeWindows

open Lean

/-- The longest prefix that fits the remaining number of remote calls. -/
def capacity : List Bool → Nat → Nat
  | [], _ => 0
  | false :: tail, k => capacity tail k + 1
  | true :: _, 0 => 0
  | true :: tail, k + 1 => capacity tail k + 1

theorem prefix_fits (flags : List Bool) (k n : Nat) :
    n ≤ capacity flags k ↔ n ≤ flags.length ∧ (flags.take n).count true ≤ k := by
  induction flags generalizing k n with
  | nil => simp [capacity]
  | cons flag tail ih =>
    cases flag <;> cases k <;> cases n <;>
      simp [capacity, List.take_succ_cons, ih]

def windows (flags : List Bool) (k : Nat) : List (Nat × Nat) :=
  (List.range flags.length).flatMap fun start ↦
    (List.range (capacity (flags.drop start) k)).map fun offset ↦ (start, start + offset + 1)

/-- Every nonempty admissible contiguous interval occurs, including a purely local interval. -/
theorem mem_windows {flags : List Bool} {k a b : Nat} :
    (a, b) ∈ windows flags k ↔
      a < b ∧ b ≤ flags.length ∧ ((flags.drop a).take (b - a)).count true ≤ k := by
  constructor
  · intro h
    obtain ⟨i, hi, member⟩ := List.mem_flatMap.mp h
    obtain ⟨t, ht, pair⟩ := List.mem_map.mp member
    obtain ⟨rfl, rfl⟩ := Prod.mk.inj pair
    have ok := (prefix_fits (flags.drop i) k (t + 1)).mp (List.mem_range.mp ht)
    have := List.mem_range.mp hi
    simp only [List.length_drop] at ok
    simp only [Nat.add_assoc, Nat.add_sub_cancel_left]
    exact ⟨by omega, by omega, ok.2⟩
  · rintro ⟨lt, hi, fits⟩
    refine List.mem_flatMap.mpr ⟨a, List.mem_range.mpr (by omega), ?_⟩
    apply List.mem_map.mpr
    refine ⟨b - a - 1, List.mem_range.mpr ?_, ?_⟩
    · have cap := (prefix_fits (flags.drop a) k (b - a)).mpr
          ⟨by simp only [List.length_drop]; omega, fits⟩
      omega
    · congr 1
      omega

/-- The integer capacity covers exactly the blocks fitting eight signed outcomes per Bell call. -/
theorem signed_windows {flags : List Bool} {limit a b : Nat} (positive : limit ≠ 0) :
    (a, b) ∈ windows flags (limit.log2 / 3) ↔
      a < b ∧ b ≤ flags.length ∧ 8 ^ ((flags.drop a).take (b - a)).count true ≤ limit := by
  rw [mem_windows, Nat.le_div_iff_mul_le (by decide : 0 < 3), Nat.le_log2 positive,
    Nat.mul_comm _ 3, Nat.pow_mul]

def remote (homes : List Nat) : QCCD.OpenQASM.Normalized.Gate → Bool
  | .cx c t => homes[c]? != homes[t]?
  | .u .. => false

def intervals (src : EndpointSemantics.UnitarySource) (homes : List Nat) (limit : Nat) :=
  windows (src.gates.map (remote homes)) (limit.log2 / 3)

/-- The compiler may split at any gate boundary of the parsed circuit. Each CX uses a
Bell call exactly when its operands are on different modules of the supplied placement. -/
theorem placed_windows (src : EndpointSemantics.UnitarySource) {homes : List Nat}
    {limit a b : Nat} (positive : limit ≠ 0) :
    (a, b) ∈ intervals src homes limit ↔ a < b ∧ b ≤ src.gates.length ∧
      8 ^ (((src.gates.drop a).take (b - a)).map (remote homes)).count true ≤ limit := by
  simpa [intervals] using
    (signed_windows (flags := src.gates.map (remote homes)) (a := a) (b := b) positive)

def verifyFile (j : Json) : Except String Json := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let homes ← j.getObjValAs? (List Nat) "homes"
  unless homes.length == src.stages.expanded.qubits do throw "placement differs from source width"
  let limit ← j.getObjValAs? Nat "blockLimit"
  if limit == 0 then throw "native block limit must be positive"
  return Json.mkObj [("windows", toJson (intervals src homes limit)),
    ("gates", toJson src.gates.length), ("maxCalls", toJson (limit.log2 / 3)),
    ("theorem", toJson (toString ``placed_windows))]

end QCCD.Distributed.NativeWindows

open Lean QCCD.Distributed.NativeWindows in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_WINDOWS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
