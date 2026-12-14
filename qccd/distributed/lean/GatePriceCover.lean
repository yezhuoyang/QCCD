import TraceCoverCorrectness

/-! Additive gate prices certify a native cover without enumerating independent orders. -/
namespace QCCD.Distributed.GatePriceCover

open Lean QCCD.OpenQASM QCCD.Dynamic.TimeOrder LibraryLanguage PlacementCover TraceCover

def weight (price : Normalized.Gate → Nat) (src : Word) := (src.map price).sum

private theorem same_weight {a b : Word} (price : Normalized.Gate → Nat)
    (h : Commutes NetworkCircuit.Independent a b) : weight price a = weight price b := by
  induction h with
  | refl => rfl
  | swap => simp [weight, Nat.add_left_comm]
  | trans _ _ left right => exact left.trans right

def affordable (scale : Nat) (price : Normalized.Gate → Nat) (lib : List Entry) : Bool :=
  lib.all fun b ↦ decide (weight price b.gates ≤ scale * b.price)

open private remaining_initial from TraceCoverCorrectness in
theorem lower {scale price lib src path} (h : affordable scale price lib = true)
    (run : TraceCover.Path lib src (initial src) path) : weight price src ≤ scale * cost path := by
  have order := all_paths_preserve_order run
  rw [remaining_initial] at order
  rw [same_weight price order]
  have aux {s xs} (ok : TraceCover.Path lib src s xs) : weight price (gates xs) ≤ scale * cost xs := by
    induction ok with
    | done => simp [weight,gates,cost]
    | @step _ _ b tail mem _ _ ih =>
      have bound := of_decide_eq_true (List.all_eq_true.mp h b mem)
      simpa [weight,gates,cost,Nat.mul_add] using Nat.add_le_add bound ih
  exact aux run

/-- A physically legal path attaining the additive lower bound is optimal on the installed
    hardware and implements the original channel for all heralds, readouts and finite waits. -/
theorem optimal_channel {d p src path scale price} (positive : 0 < scale)
    (tables : List (NativeSequence.Bank d p)) (lib : List Entry)
    (aligned : LibraryController.Aligned tables lib)
    (valid : affordable scale price (catalog tables lib) = true)
    (run : TraceCover.Path (catalog tables lib) src (initial src) path)
    (tight : weight price src = scale * cost path) :
    ∃ bs, LibraryController.selectBanks tables path = some bs ∧
      (∀ other, TraceCover.Path (catalog tables lib) src (initial src) other →
        NativeSequence.cost bs ≤ cost other) ∧ LibraryController.Implements bs src := by
  obtain ⟨bs,chosen,priced,channel⟩ := every_cover_channel tables lib aligned run
  refine ⟨bs,chosen,fun other ok ↦ ?_,channel⟩
  have bound := lower valid ok
  rw [tight] at bound
  exact priced.trans_le (Nat.le_of_mul_le_mul_left bound positive)

def verifyFile (input : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let src := source.gates
  let d := source.stages.expanded.qubits
  let (baseline,lib) ← JoinCapacity.checkedShapes input
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let cap ← (input.getObjVal? "bellBoundNs").toOption.mapM (fromJson? (α := Nat))
  let controllers ← input.getObjValAs? (List Json) "controllers"
  let ⟨p,tables⟩ ← NativeSequence.readLibrary d banks controllers cap true
  let hardware := catalog tables lib
  let prices ← input.getObjVal? "gatePrices"
  let scale ← prices.getObjValAs? Nat "scale"
  let rows ← prices.getObjValAs? (List (Nat × Nat)) "weights"
  let entries ← rows.mapM fun (i,w) ↦ do
    let some gate := src[i]? | throw "gate price refers to an unknown source operation"
    return (gate,w)
  let price := fun g ↦ (entries.lookup g).getD 0
  let ks ← input.getObjValAs? (List Nat) "order"
  let ⟨path,ok⟩ ← follow hardware src (initial src) ks
  unless path.map Entry.key == ks do throw "native block indices disagree"
  let issued ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "issuedSource") true
  unless issued.stages.expanded.qubits == d && issued.gates == gates path do
    throw "issued QASM differs from the selected native blocks"
  if aligned : LibraryController.Aligned tables lib then
    if positive : 0 < scale then
      if valid : affordable scale price hardware then
        if tight : weight price src = scale * cost path then
          have _ := optimal_channel positive tables lib aligned valid ok tight
          return Json.mkObj [("theorem",toJson (toString ``optimal_channel)),
            ("sourceOrderCover",baseline),("gatePriceCount",toJson rows.length),
            ("priceScale",toJson scale),("costNs",toJson (cost path)),("order",toJson ks),
            ("reordered",toJson (src != gates path)),("physicalQubits",toJson p),
            ("checkedPrograms",toJson (banks.map List.length).sum),
            ("libraryPricesNs",toJson (tables.map NativeSequence.Bank.finishNs))]
        throw "selected cover does not attain the additive bound"
      throw "gate prices exceed an installed native block price"
    throw "gate price scale must be positive"
  throw "physical and logical block libraries differ"

end QCCD.Distributed.GatePriceCover

open Lean QCCD.Distributed.GatePriceCover in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_GATE_PRICE_COVER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
