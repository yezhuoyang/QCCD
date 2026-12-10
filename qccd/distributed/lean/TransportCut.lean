import QCCD.Dynamic.Hardware
import Mathlib.Data.List.Enum

namespace QCCD.Distributed.TransportCut

open Dynamic

/-- A boundary respected by every declared transport path, including simultaneous shuttles. -/
def Closed (hw : Hardware) (side : Nat → Bool) :=
  ∀ p ∈ hw.paths, side p.src = side p.dst

/-- A sequence of declared directed paths. Scheduling separately checks occupancy and timing. -/
inductive Walk (hw : Hardware) : Nat → Nat → Prop where
  | stay (a) : Walk hw a a
  | hop {p b} : p ∈ hw.paths → Walk hw p.dst b → Walk hw p.src b

def bindWalk (hw : Hardware) (dest : Nat) (src : Nat) :
    List Nat → Except String (PLift (Walk hw src dest))
  | [] => if eq : src = dest then .ok ⟨eq ▸ .stay _⟩ else .error "journey misses its waypoint"
  | i :: rest => match found : hw.paths[i]? with
    | none => .error "journey references a missing native path"
    | some path =>
      if eq : src = path.src then do
        let tail ← bindWalk hw dest path.dst rest
        return ⟨eq ▸ Walk.hop (List.mem_of_getElem? found) tail.down⟩
      else .error "discontinuous native journey"

private theorem step_side {hw : Hardware} {c : Circuit} {pos : Placement}
    {step : Step} {side : Nat → Bool} (closed : Closed hw side)
    (legal : CoreStepLegal hw c pos step) :
    (QCCD.nextPlacement hw pos step).map side = pos.map side := by
  cases step with
  | gates gs => simp [QCCD.nextPlacement, Step.moves]
  | wait => simp [QCCD.nextPlacement, Step.moves]
  | transport moves =>
    apply List.ext_getElem
    · simp [QCCD.nextPlacement]
    intro i hi hj
    have idx : i < pos.length := by simpa using hj
    simp only [QCCD.nextPlacement, List.getElem_map, List.getElem_zipIdx, Nat.zero_add, Step.moves]
    split
    · rfl
    next m found =>
      have ion : m.ion = i := by simpa using List.find?_some found
      have ok := legal.2.2.1.2.2.1 m (List.mem_of_find?_eq_some found)
      cases path : hw.paths[m.path]? with
      | none => simp [MoveAvailable, path] at ok
      | some p =>
        simp only [MoveAvailable, path] at ok
        have origin : pos[i] = p.src := by
          simpa [ion, List.getElem?_eq_getElem idx] using ok.2
        simpa [path, origin] using (closed p (List.mem_of_getElem? path)).symm

/-- Every ion keeps its side of the boundary through any QCCDCert-admitted timed program. -/
theorem run_side {device : Dynamic.Device} {rules : Dynamic.RuleSet} {qubits bits start finish : Nat}
    {initial final : Placement} {code : List HardwareInstruction} {side : Nat → Bool}
    (closed : Closed device.base.geometry side)
    (run : Run device rules qubits bits initial start code final finish) :
    final.map side = initial.map side := by
  induction run with
  | nil => rfl
  | cons legal _ ih => exact ih.trans (step_side closed legal.1.1.1)

/-- A requested port-to-storage or storage-to-gate journey crossing the cut is impossible. -/
theorem no_crossing {device : Dynamic.Device} {rules : Dynamic.RuleSet} {qubits bits start finish : Nat}
    {initial final : Placement} {code : List HardwareInstruction} {ion a b : Nat} {side : Nat → Bool}
    (closed : Closed device.base.geometry side) (src : initial[ion]? = some a)
    (dst : final[ion]? = some b) (different : side a ≠ side b) :
    ¬ Run device rules qubits bits initial start code final finish := by
  intro run
  have same := congrArg (fun xs : List Bool ↦ xs[ion]?) (run_side closed run)
  simp [src, dst] at same
  exact different same.symm

/-- The bound geometry excludes this journey for every device calibration and rule set. -/
def Impossible (hw : Hardware) (a b : Nat) : Prop :=
  ∀ {d : Dynamic.Device}, d.base.geometry = hw →
  ∀ {rules : Dynamic.RuleSet} {qubits bits start finish : Nat} {initial final : Placement}
    {code : List HardwareInstruction} {ion : Nat},
    initial[ion]? = some a → final[ion]? = some b →
    ¬ Run d rules qubits bits initial start code final finish

theorem impossible_of_cut {hw : Hardware} {side : Nat → Bool} {a b : Nat}
    (closed : Closed hw side) (different : side a ≠ side b) : Impossible hw a b := by
  intro d binding rules qubits bits start finish initial final code ion src dst
  exact no_crossing (side := side) (binding ▸ closed) src dst different

end QCCD.Distributed.TransportCut
