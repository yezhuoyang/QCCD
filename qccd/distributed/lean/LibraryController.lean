import LibraryLanguage
import NativeSequence

/-! Compile every finite word in an installed source alphabet to its native quantum instrument. -/
namespace QCCD.Distributed.LibraryController

open Lean QCCD.OpenQASM QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence
open NetworkCircuit NetworkReadout NetworkSemantics LibraryLanguage PlacementCover NativeCoverSearch

def price {d p} (tables : List (NativeSequence.Bank d p)) (k : Nat) :=
  (tables[k]?.map NativeSequence.Bank.finishNs).getD 0

def Aligned {d p} (tables : List (NativeSequence.Bank d p)) (lib : List Entry) : Prop :=
  ∀ e ∈ lib, tables[e.key]?.map NativeSequence.Bank.gates = some e.gates

instance {d p} (tables : List (NativeSequence.Bank d p)) (lib : List Entry) :
    Decidable (Aligned tables lib) := by unfold Aligned; infer_instance

def selectBanks {d p} (tables : List (NativeSequence.Bank d p)) :
    List Entry → Option (List (NativeSequence.Bank d p))
  | [] => some []
  | e :: es => do
    let b ← tables[e.key]?
    return b :: (← selectBanks tables es)

private theorem decode {d p} (tables : List (NativeSequence.Bank d p)) {lib}
    (aligned : Aligned tables lib) (path : List Entry)
    (members : ∀ e ∈ path, e ∈ lib.map (JoinCapacity.priced (price tables))) :
    ∃ bs, selectBanks tables path = some bs ∧ NativeSequence.gateList bs = gates path ∧
      NativeSequence.cost bs = cost path := by
  induction path with
  | nil => exact ⟨[], rfl, rfl, rfl⟩
  | cons e es ih =>
    obtain ⟨a, ha, rfl⟩ := List.mem_map.mp (members e List.mem_cons_self)
    obtain ⟨tail, found, gs, ns⟩ := ih fun x hx ↦ members x (List.mem_cons_of_mem _ hx)
    have matchGates := aligned a ha
    cases lookup : tables[a.key]? with
    | none => simp [lookup] at matchGates
    | some b =>
      have headGates : b.gates = a.gates := by simpa [lookup] using matchGates
      refine ⟨b :: tail, ?_, ?_, ?_⟩
      · simp [selectBanks, JoinCapacity.priced, lookup, found]
      · change b.gates ++ NativeSequence.gateList tail = a.gates ++ gates es
        rw [headGates, gs]
      · change b.finishNs + NativeSequence.cost tail = price tables a.key + cost es
        simp [ns, price, lookup]

def Implements {d p} (bs : List (NativeSequence.Bank d p)) (src : Word) : Prop :=
  ∀ (sign : NativeSequence.Heralds) (service : NativeSequence.Service) (extra : Nat)
    (env : String → ℝ) (initial : Quantum.Branch (p+extra)), Clean d p initial.quantum →
    ((NativeSequence.paths sign service [] bs).flatMap fun x ↦
      (x.raw.foldl (Native.act extra env) [initial]).map Quantum.Branch.quantum).sum =
      ideal env src initial.quantum

/-- The executable minimum-price linker selects signed controllers implementing every source word.
    Costs are the sum of the installed blocks' peak durations at the supplied Bell-service prices. -/
theorem compile_source_channel {d p lib alphabet rows} (tables : List (NativeSequence.Bank d p))
    (checked : Valid lib alphabet rows) (aligned : Aligned tables lib)
    (words : List Word) (inside : ∀ w ∈ words, w ∈ alphabet) :
    let installed := lib.map (JoinCapacity.priced (price tables))
    ∃ path bs, search installed words.flatten = some path ∧ selectBanks tables path = some bs ∧
      Covers installed none words.flatten path ∧ NativeSequence.gateList bs = words.flatten ∧
      (∀ other, Covers installed none words.flatten other → NativeSequence.cost bs ≤ cost other) ∧
      Implements bs words.flatten := by
  obtain ⟨path, found, cover, best⟩ := compile_all_words checked words inside (price tables)
  obtain ⟨bs, selected, spelled, ticks⟩ := decode tables aligned path cover.1
  have same := spelled.trans cover.2.2
  refine ⟨path, bs, found, selected, cover, same, (fun ys hy ↦ ticks ▸ best ys hy), ?_⟩
  intro sign service extra env initial clean
  rw [NativeSequence.complete_channel bs sign service extra env initial clean, same]

def verifyFile (input : Json) : Except String Json := do
  let (cover, lib) ← JoinCapacity.checkedShapes input
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let alphabet ← readAlphabet width input
  let cert ← input.getObjVal? "languageCertificate"
  let rows ← (← cert.getObjValAs? (List Json) "rows").mapM (readRow lib alphabet)
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let cap ← if (input.getObjVal? "bellBoundNs").isOk then some <$> input.getObjValAs? Nat "bellBoundNs"
    else pure none
  let ⟨p, tables⟩ ← NativeSequence.readLibrary width banks (← input.getObjValAs? (List Json) "controllers") cap true
  if checked : Valid lib alphabet rows then
    if aligned : Aligned tables lib then
      have _ := compile_source_channel tables checked aligned
      return Json.mkObj [("theorem", toJson (toString ``compile_source_channel)), ("universal", toJson true),
        ("sourceCover", cover), ("fragments", toJson (alphabet.map List.length)), ("frontiers", toJson rows.length),
        ("blocks", toJson tables.length), ("dataQubits", toJson width), ("physicalQubits", toJson p),
        ("checkedPrograms", toJson (banks.map List.length).sum), ("libraryPricesNs", toJson (tables.map NativeSequence.Bank.finishNs))]
    throw "physical library and signed controller gates differ"
  throw "invalid physical source-language certificate"

end QCCD.Distributed.LibraryController

open Lean QCCD.Distributed.LibraryController in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_LIBRARY_CONTROLLER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind verifyFile)).compress
