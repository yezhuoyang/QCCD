import NativeWindows
import NetworkCircuit
import Mathlib.Data.List.Infix

/-! Whole-round feedback windows on a dependency-preserving ordering of the input circuit. -/
namespace QCCD.Distributed.BatchWindows

open Lean QCCD.OpenQASM QCCD.Dynamic QCCD.Native.Quantum

/-- How many complete consecutive rounds fit a Bell-call budget. -/
def capacity : List Nat → Nat → Nat
  | [], _ => 0
  | load :: rest, k => if load ≤ k then capacity rest (k - load) + 1 else 0

theorem fits (loads : List Nat) (k n : Nat) :
    n ≤ capacity loads k ↔ n ≤ loads.length ∧ (loads.take n).sum ≤ k := by
  induction loads generalizing k n with
  | nil => simp [capacity]
  | cons load rest ih =>
    cases n with
    | zero => simp
    | succ n =>
      by_cases h : load ≤ k <;> simp [capacity, h, List.take_succ_cons, ih] <;> omega

/-- Each suffix shares its underlying list with the next start position. -/
def windows (loads : List Nat) (limit : Nat) : List (Nat × Nat) :=
  loads.tails.zipIdx.flatMap fun (suffix, first) ↦
    (List.range (capacity suffix (limit.log2 / 3))).map fun i ↦ (first, first + (i + 1))

/-- A range of complete rounds is emitted exactly when its signed bank fits. -/
theorem signed_windows {loads : List Nat} {limit a b : Nat} (positive : limit ≠ 0) :
    (a, b) ∈ windows loads limit ↔ a < b ∧ b ≤ loads.length ∧
      8 ^ ((loads.drop a).take (b - a)).sum ≤ limit := by
  have bound (n : Nat) : n ≤ limit.log2 / 3 ↔ 8 ^ n ≤ limit := by
    rw [Nat.le_div_iff_mul_le (by decide : 0 < 3), Nat.le_log2 positive,
      Nat.mul_comm n 3, Nat.pow_mul]
  rw [← bound]
  constructor
  · intro member
    obtain ⟨⟨suffix, first⟩, hs, hi⟩ := List.mem_flatMap.mp member
    obtain ⟨i, range, pair⟩ := List.mem_map.mp hi
    obtain ⟨rfl, rfl⟩ := Prod.mk.inj pair
    have entry : loads.tails[first]? = some suffix := List.mem_zipIdx_iff_getElem?.mp hs
    obtain ⟨hx, atIndex⟩ := List.getElem?_eq_some_iff.mp entry
    rw [← atIndex, List.getElem_tails] at range
    have ok := (fits _ _ (i + 1)).mp (List.mem_range.mp range)
    simp only [List.length_drop] at ok
    have firstBound : first ≤ loads.length := by simpa using hx
    simpa using And.intro (by omega : first < first + (i + 1))
      (And.intro (by omega : first + (i + 1) ≤ loads.length) ok.2)
  · rintro ⟨lt, hi, ok⟩
    have hx : a < loads.tails.length := by simp; omega
    refine List.mem_flatMap.mpr ⟨(loads.drop a, a), ?_, ?_⟩
    · apply List.mem_zipIdx_iff_getElem?.mpr
      simp [List.getElem?_eq_getElem hx]
    · refine List.mem_map.mpr ⟨b - a - 1, List.mem_range.mpr ?_, ?_⟩
      · have cap := (fits (loads.drop a) (limit.log2 / 3) (b - a)).mpr
          ⟨by simp only [List.length_drop]; omega, ok⟩
        omega
      · congr 1
        omega

abbrev Occurrence := Normalized.Gate × Nat
abbrev Disjoint (a b : Occurrence) := NetworkCircuit.Independent a.1 b.1

def roundCalls (homes : List Nat) (row : List Occurrence) : Nat :=
  (row.map fun g ↦ NativeWindows.remote homes g.1).count true

private theorem sum_calls (homes : List Nat) (rounds : List (List Occurrence)) :
    (rounds.map (roundCalls homes)).sum = roundCalls homes rounds.flatten := by
  induction rounds with
  | nil => simp [roundCalls]
  | cons row rest ih => simp [roundCalls, List.map_append, List.count_append] at ih ⊢; omega

/-- All reported round ranges are priced by the actual nonlocal CNOTs in their gate stream. -/
theorem placed_windows {rounds : List (List Occurrence)} {homes : List Nat} {limit a b : Nat}
    (positive : limit ≠ 0) :
    (a, b) ∈ windows (rounds.map (roundCalls homes)) limit ↔ a < b ∧ b ≤ rounds.length ∧
      8 ^ roundCalls homes (((rounds.drop a).take (b - a)).flatten) ≤ limit := by
  rw [signed_windows positive, List.length_map, ← List.map_drop, ← List.map_take, sum_calls]

/-- Even repeated identical gates retain their original occurrence order on each wire. -/
theorem wire_order {source issued : List Occurrence}
    (order : TimeOrder.Commutes Disjoint source issued) (wire : Nat) :
    source.filter (fun g ↦ (NetworkCircuit.wires g.1).contains wire) =
    issued.filter (fun g ↦ (NetworkCircuit.wires g.1).contains wire) := by
  apply order.filter_eq
  rintro a b free ⟨ha, hb⟩
  exact free (List.any_eq_true.mpr ⟨wire, List.contains_iff_mem.mp ha, hb⟩)

open private ideal_order from NetworkCircuit in
/-- The candidate stream has the input circuit's action on arbitrary data and spectators. -/
theorem scheduled_channel {n} {source issued : List Occurrence}
    (order : TimeOrder.Commutes Disjoint source issued)
    (env : String → ℝ) (ρ : NetworkReadout.Reg n) :
    NetworkCircuit.ideal env (source.map Prod.fst) ρ =
    NetworkCircuit.ideal env (issued.map Prod.fst) ρ := by
  apply ideal_order
  induction order with
  | refl _ => exact .refl _
  | swap front first second back free =>
    simpa only [List.map_append, List.map_cons] using
      TimeOrder.Commutes.swap (front.map Prod.fst) first.1 second.1 (back.map Prod.fst) free
  | trans _ _ left right => exact left.trans right

def verifyFile (j : Json) : Except String Json := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let issued ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "issuedSource") true
  let homes ← j.getObjValAs? (List Nat) "homes"
  unless homes.length == src.stages.expanded.qubits &&
      homes.length == issued.stages.expanded.qubits do throw "different batch register width"
  let groups ← j.getObjValAs? (List (List Nat)) "rounds"
  unless !groups.any List.isEmpty && groups.flatten.Perm (List.range src.gates.length) do
    throw "rounds must partition the input gate occurrences"
  let input := src.gates.zipIdx
  let gates := input.toArray
  let rounds ← groups.mapM fun row ↦ row.mapM fun i ↦
    gates[i]?.elim (throw "absent gate occurrence") pure
  unless rounds.flatten.map Prod.fst == issued.gates do
    throw "issued circuit differs from the proposed rounds"
  let some ⟨order⟩ := NetworkProtocol.reorderWith Disjoint input rounds.flatten
    | throw "proposed rounds change a wire dependency"
  have _ := fun n ↦ @scheduled_channel n _ _ order
  have _ := wire_order order
  let limit ← j.getObjValAs? Nat "blockLimit"
  if h : limit = 0 then throw "native block limit must be positive" else
    let loads := rounds.map (roundCalls homes)
    have _ := fun a b ↦ @placed_windows rounds homes limit a b h
    return Json.mkObj [("windows", toJson (windows loads limit)), ("roundCalls", toJson loads),
      ("theorem", toJson (toString ``placed_windows)),
      ("channelTheorem", toJson (toString ``scheduled_channel)),
      ("wireTheorem", toJson (toString ``wire_order))]

end QCCD.Distributed.BatchWindows

open Lean QCCD.Distributed.BatchWindows in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BATCH_WINDOWS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
