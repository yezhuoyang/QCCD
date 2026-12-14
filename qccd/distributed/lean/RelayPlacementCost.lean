import RelayCost

/-! Bound every static source placement and every four-sweep route on the same hardware. -/
namespace QCCD.Distributed.RelayPlacementCost

open Lean Circuit RelayCost PairPlacement

def partialCost (m : Machine) (labels : Labels) (es : List Bridge.Edge) (hs : List Nat) :=
  (es.map fun e ↦ if e.1 < hs.length ∧ e.2 < hs.length then
    gateBound {m with homes := hs} labels e else 0).sum

private theorem partial_lower (m labels es) (hs tail : List Nat) :
    partialCost m labels es hs ≤ (es.map (gateBound {m with homes := hs ++ tail} labels)).sum := by
  apply List.sum_le_sum
  intro e _
  split
  · rename_i h
    simp [gateBound, OpticalCutBinding.home, List.getElem?_append_left h.1,
      List.getElem?_append_left h.2]
  · exact Nat.zero_le _

private theorem partial_grows (m labels es) (hs tail : List Nat) :
    partialCost m labels es hs ≤ partialCost m labels es (hs ++ tail) := by
  apply List.sum_le_sum
  intro e _
  by_cases h : e.1 < hs.length ∧ e.2 < hs.length
  · have later : e.1 < (hs ++ tail).length ∧ e.2 < (hs ++ tail).length := by
      simp only [List.length_append]; omega
    simp only [if_pos h, if_pos later]
    simp [gateBound,OpticalCutBinding.home,List.getElem?_append_left h.1,
      List.getElem?_append_left h.2]
  · simp [h]

private theorem fold_cap (f : Nat → Nat → Nat) (le : ∀ k i, f k i ≤ k) (xs : List Nat) (k) :
    xs.foldl f k ≤ k := by
  induction xs generalizing k with
  | nil => rfl
  | cons x xs ih => exact (ih _).trans (le _ _)

private theorem fold_choice (f : Nat → Nat → Nat) (le : ∀ k i, f k i ≤ k) {x xs n}
    (member : x ∈ xs) (choice : ∀ k, f k x ≤ n) (k) : List.foldl f k xs ≤ n := by
  induction xs generalizing k with
  | nil => contradiction
  | cons a xs ih =>
    rcases List.mem_cons.mp member with rfl | later
    · exact (fold_cap f le xs _).trans (choice k)
    · exact ih later _

def search (m : Machine) (labels : Labels) (es : List Bridge.Edge) :
    Nat → List Nat → Nat → Nat
  | 0, hs, cap => if hs.all (fun i ↦ hs.count i ≤ (OpticalCut.seats m).count i) then
      min cap (partialCost m labels es hs) else cap
  | n+1, hs, cap =>
    let seats := OpticalCut.seats m
    if partialCost m labels es hs ≥ cap || !hs.all (fun i ↦ hs.count i ≤ seats.count i) then cap
    else seats.eraseDups.foldl (fun k i ↦ search m labels es n (hs ++ [i]) k) cap

private theorem search_cap (m labels es n hs k) : search m labels es n hs k ≤ k := by
  induction n generalizing hs k with
  | zero => simp only [search]; split <;> simp
  | succ n ih =>
    simp only [search]
    split
    · rfl
    · exact fold_cap _ (fun _ _ ↦ ih _ _) _ _

theorem search_sound (m labels es) (tail hs : List Nat) (cap : Nat)
    (fits : (hs ++ tail).Subperm (OpticalCut.seats m)) :
    search m labels es tail.length hs cap ≤ partialCost m labels es (hs ++ tail) := by
  induction tail generalizing hs cap with
  | nil =>
    have fit : hs.Subperm (OpticalCut.seats m) := by simpa using fits
    have capacity : hs.all (fun i ↦ decide (hs.count i ≤ (OpticalCut.seats m).count i)) = true :=
      List.all_eq_true.mpr fun i _ ↦ decide_eq_true (List.subperm_iff_count.mp fit i)
    simp [search,capacity]
  | cons a tail ih =>
    have prefixFits := (List.prefix_append hs (a::tail)).sublist.subperm.trans fits
    have capacity : hs.all (fun i ↦ decide (hs.count i ≤ (OpticalCut.seats m).count i)) = true :=
      List.all_eq_true.mpr fun i _ ↦ decide_eq_true (List.subperm_iff_count.mp prefixFits i)
    have member : a ∈ (OpticalCut.seats m).eraseDups :=
      List.mem_eraseDups.mpr (fits.subset (by simp))
    simp only [List.length_cons, search, capacity, Bool.not_true, Bool.or_false, decide_eq_true_eq]
    split
    · exact le_trans (by assumption) (partial_grows _ _ _ _ _)
    · apply fold_choice _ (fun _ _ ↦ search_cap ..) member
      intro k
      simpa [List.append_assoc] using ih (hs ++ [a]) k (by simpa [List.append_assoc] using fits)

/-- An admitted compiler can choose any legal homes for the data and append any number of
relay residents. Its Bell demand is bounded before its data placement or paths are known. -/
theorem any_homes {m labels} (ok : validLabels m labels = true) (hs extra : List Nat)
    {es routes src jobs} (source : List.map Prod.fst routes = es)
    (legal : routes.all (allows {m with homes := hs ++ extra}) = true)
    (emits : List.filterMap edgeOf src = routes.flatMap word)
    (admit : accept {m with homes := hs ++ extra} src jobs = true) (cap : Nat) :
    search m labels es hs.length [] cap ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  let placed := {m with homes := hs ++ extra}
  have initial : (List.range hs.length).map (OpticalCutBinding.home placed) = hs := by
    apply List.ext_getElem
    · simp
    · intro i _ hi; simp [placed,OpticalCutBinding.home,List.getElem?_append_left hi,hi]
  have fit := OpticalCutBinding.source_seats (m := placed) (accepted admit).1
    (width := hs.length) (by simp [placed])
  rw [initial] at fit
  have lower := search_sound m labels es hs [] cap (by simpa using fit)
  exact (by simpa using lower : search m labels es hs.length [] cap ≤ partialCost m labels es hs)
    |>.trans ((partial_lower m labels es hs extra).trans
      (all_schedules (m := placed) ok source legal emits admit))

def separates (m : Machine) (labels : Labels) :=
  (List.range m.capacity.length).all fun a ↦ (List.range m.capacity.length).all fun b ↦
    decide (a ≠ b → 0 < price (level labels a b - level labels a a))

/-- On a single-seat machine, even before placing the data, each CNOT on distinct wires
costs at least one pair. This avoids enumerating permutations on large optical networks. -/
theorem unit_seat_bound {m labels} (ok : validLabels m labels = true)
    (caps : m.capacity.all (· ≤ 1) = true) (apart : separates m labels = true)
    {es routes src jobs} (bounds : ∀ e ∈ es, e.1 < m.homes.length ∧
      e.2 < m.homes.length ∧ e.1 ≠ e.2)
    (source : List.map Prod.fst routes = es) (legal : routes.all (allows m) = true)
    (emits : List.filterMap edgeOf src = routes.flatMap word) (admit : accept m src jobs = true) :
    es.length ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  have design := (accepted admit).1
  simp only [designOK,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq] at design
  have valid : ∀ a ∈ m.homes, a < m.capacity.length := by tauto
  have counts : ∀ p ∈ m.capacity.zipIdx, m.homes.count p.2 ≤ p.1 := by tauto
  have unique : m.homes.Nodup := List.nodup_iff_count_le_one.mpr fun a ↦ by
    by_cases mem : a ∈ m.homes
    · have i := valid a mem
      have n := counts (m.capacity[a],a) (List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [i]))
      exact n.trans (of_decide_eq_true (List.all_eq_true.mp caps _ (List.getElem_mem i)))
    · simp [List.count_eq_zero_of_not_mem mem]
  apply le_trans _ (all_schedules ok source legal emits admit)
  have one : ∀ e ∈ es, 1 ≤ gateBound m labels e := by
    intro e he
    obtain ⟨a,b,ne⟩ := bounds e he
    have diff : m.homes[e.1] ≠ m.homes[e.2] := fun h ↦ ne (unique.getElem_inj_iff.mp h)
    have row := List.all_eq_true.mp apart _ (List.mem_range.mpr (valid _ (List.getElem_mem a)))
    have cell := List.all_eq_true.mp row _ (List.mem_range.mpr (valid _ (List.getElem_mem b)))
    simpa [gateBound,OpticalCutBinding.home,a,b] using (of_decide_eq_true cell) diff
  simpa using List.sum_le_sum one

def verifyFile (input : Json) : Except String Json := do
  let fixed ← RelayCost.verifyFile input
  let run ← input.getObjVal? "run"
  let m ← run.getObjValAs? Machine "machine"
  let source ← EndpointSemantics.normalizedGates
    (← (← run.getObjVal? "routing").getObjValAs? String "source") true
  let labels ← input.getObjValAs? Labels "levels"
  let count ← fixed.getObjValAs? Nat "scheduledPairs"
  let es := OpticalCut.interactions source.gates
  if ok : validLabels m labels = true then
    have _ := @any_homes m labels ok
    let width := source.stages.expanded.qubits
    let (bound, reason) := if h : m.capacity.all (· ≤ 1) = true ∧ separates m labels = true ∧
        es.all (fun e ↦ e.1 < width && e.2 < width && e.1 != e.2) = true ∧ es.length = count then
      let _ := fun (hs : List Nat) ↦ @unit_seat_bound {m with homes := hs} labels ok h.1 h.2.1
      (es.length, toString ``unit_seat_bound)
      else (search m labels es width [] count, toString ``any_homes)
    return fixed.setObjVal! "allHomes" (Json.mkObj [("lowerBound",toJson bound),
      ("attained",toJson (bound == count)),("theorem",toJson reason)])
  throw "invalid placement distance witness"

end QCCD.Distributed.RelayPlacementCost

open Lean QCCD.Distributed.RelayPlacementCost in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RELAY_PLACEMENT_COST" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
