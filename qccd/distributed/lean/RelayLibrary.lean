import LibraryController
import BridgePath

/-! Link logical source fragments through certified optical relay programs on an installed register. -/
namespace QCCD.Distributed.RelayLibrary

open Lean QCCD.OpenQASM LibraryLanguage LibraryController PlacementCover NativeCoverSearch

structure Rule (d : Nat) where
  original : Word
  hops : Word
  correct : Bridge.Same d original hops

/-- Lookup and concatenate the routes for a sequence of original source fragments. -/
def lower {d} (rules : List (Rule d)) : List Word → Option (List Word)
  | [] => some []
  | w :: ws => do
    let r ← rules.find? fun r ↦ decide (r.original = w)
    return r.hops :: (← lower rules ws)

private theorem lower_correct {d} (rules : List (Rule d)) (words : List Word)
    (inside : ∀ w ∈ words, w ∈ rules.map Rule.original) :
    ∃ hops, lower rules words = some hops ∧ (∀ h ∈ hops, h ∈ rules.map Rule.hops) ∧
      Bridge.Same d words.flatten hops.flatten := by
  induction words with
  | nil => exact ⟨[], rfl, by simp, by intro; intros; rfl⟩
  | cons w ws ih =>
    have available := inside w List.mem_cons_self
    obtain ⟨r, hr, keyEq⟩ := List.mem_map.mp available
    let test := fun r : Rule d ↦ decide (r.original = w)
    have existsRule : (rules.find? test).isSome := List.find?_isSome.mpr
      ⟨r, hr, by simp [test, keyEq]⟩
    cases found : rules.find? test with
    | none => simp [found] at existsRule
    | some chosen =>
      have member := List.mem_of_find?_eq_some found
      have same : chosen.original = w := by simpa [test] using List.find?_some found
      obtain ⟨rest, lowered, covered, correct⟩ := ih fun word h ↦ inside word (List.mem_cons_of_mem _ h)
      refine ⟨chosen.hops :: rest, ?_, ?_, ?_⟩
      · dsimp [test] at found
        simp [lower, found, lowered]
      · intro h m
        rcases List.mem_cons.mp m with rfl | later
        · exact List.mem_map_of_mem member
        · exact covered _ later
      · simpa [same] using Bridge.append_same chosen.correct correct

/-- Every finite logical input word links to a physically compatible, minimum-cost native cover
of its certified relay expansion. Dirty relay data and arbitrary reference systems are preserved. -/
theorem compile_logical_channel {d p lib rows} (tables : List (NativeSequence.Bank d p))
    (rules : List (Rule d)) (checked : Valid lib (rules.map Rule.hops) rows)
    (aligned : Aligned tables lib) (fits : d ≤ p) (words : List Word)
    (inside : ∀ w ∈ words, w ∈ rules.map Rule.original) :
    let installed := lib.map (JoinCapacity.priced (price tables))
    ∃ hops path bs, lower rules words = some hops ∧ search installed hops.flatten = some path ∧
      selectBanks tables path = some bs ∧ Covers installed none hops.flatten path ∧
      (∀ other, Covers installed none hops.flatten other → NativeSequence.cost bs ≤ cost other) ∧
      Implements bs words.flatten := by
  obtain ⟨hops, lowered, members, same⟩ := lower_correct rules words inside
  obtain ⟨path, bs, found, selected, cover, _, best, correct⟩ :=
    compile_source_channel tables checked aligned hops members
  refine ⟨hops, path, bs, lowered, found, selected, cover, best, ?_⟩
  intro sign service extra env initial clean
  exact (correct sign service extra env initial clean).trans
    (same (p+extra) (by omega) env initial.quantum).symm

/-- Qelib's normalized H, T, T† on every logical wire, and both directions of every CNOT. -/
def cliffordT (width : Nat) : Word := Id.run do
  let zero : QCCD.OpenQASM.Expr := .rational 0 1
  let half : QCCD.OpenQASM.Expr := .div .pi (.rational 2 1)
  let quarter : QCCD.OpenQASM.Expr := .div .pi (.rational 4 1)
  return (List.range width).flatMap fun q ↦
    [.u half zero .pi q, .u zero zero quarter q, .u zero zero (.neg quarter) q] ++
      ((List.range width).filter (· != q)).map (.cx q ·)

def BasisCovered {d} (width : Nat) (rules : List (Rule d)) : Prop :=
  ∀ g ∈ cliffordT width, ∃ r ∈ rules, r.original = [g]

instance {d} (width : Nat) (rules : List (Rule d)) : Decidable (BasisCovered width rules) := by
  unfold BasisCovered
  infer_instance

/-- Kernel-checked coverage of the full logical basis, independently of the submitted alphabet. -/
theorem compile_basis_channel {d p lib rows width} (tables : List (NativeSequence.Bank d p))
    (rules : List (Rule d)) (checked : Valid lib (rules.map Rule.hops) rows)
    (aligned : Aligned tables lib) (fits : d ≤ p) (basis : BasisCovered width rules)
    (src : Word) (valid : ∀ g ∈ src, g ∈ cliffordT width) :
    let installed := lib.map (JoinCapacity.priced (price tables))
    ∃ hops path bs, lower rules (src.map List.singleton) = some hops ∧
      search installed hops.flatten = some path ∧ selectBanks tables path = some bs ∧
      Covers installed none hops.flatten path ∧
      (∀ other, Covers installed none hops.flatten other → NativeSequence.cost bs ≤ cost other) ∧
      Implements bs src := by
  have inside : ∀ w ∈ src.map List.singleton, w ∈ rules.map Rule.original := by
    intro w hw
    obtain ⟨g, hg, rfl⟩ := List.mem_map.mp hw
    exact List.mem_map.mpr (basis g (valid g hg))
  have flat (gs : Word) : (gs.map List.singleton).flatten = gs := by
    induction gs with
    | nil => rfl
    | cons g gs ih =>
      change g :: (gs.map List.singleton).flatten = g :: gs
      rw [ih]
  simpa only [flat] using compile_logical_channel tables rules checked aligned fits _ inside

def readRule (d : Nat) (machine route : Json) : Except String (Rule d × Json) := do
  let checked ← BridgePath.verifyFile (route.setObjVal! "machine" machine)
  let tr ← Bridge.translation route
  if h : tr.lowered.stages.expanded.qubits = d then
    return (⟨tr.original.gates, tr.lowered.gates, h ▸ tr.correct⟩, ← checked.getObjVal? "wirePaths")
  throw "relay program has a different installed register width"

/-- This particular lowering cannot be joined on the installed library. -/
theorem missing_expansion {d} {rules : List (Rule d)} {words hops lib}
    (translated : lower rules words = some hops) (absent : search lib hops.flatten = none) :
    ¬ ∃ out path, lower rules words = some out ∧ Covers lib none out.flatten path := by
  rintro ⟨out, path, same, covered⟩
  have eq : out = hops := Option.some.inj (same.symm.trans translated)
  exact (search_none_iff ..).mp absent path (eq ▸ covered)

def verifyFile (input : Json) : Except String Json := do
  let (cover, lib) ← JoinCapacity.checkedShapes input
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let some first := banks.head?.bind List.head? | throw "missing installed relay register"
  let machine ← (← first.getObjVal? "circuit").getObjVal? "machine"
  let d := (← machine.getObjValAs? (List Nat) "homes").length
  let sample ← input.getObjVal? "sampleRoute"
  unless (← sample.getObjValAs? String "source") == (← input.getObjValAs? String "source") do
    throw "sample source differs from its relay expansion"
  let (_, samplePaths) ← readRule d machine sample
  let entries ← input.getObjValAs? (List Json) "fragmentRoutes"
  let (rules, paths) := (← entries.mapM (readRule d machine)).unzip
  let alphabet ← readAlphabet d input
  unless rules.map Rule.hops == alphabet do throw "relay expansions differ from the physical alphabet"
  let metadata := [("logicalFragments", toJson (rules.map (·.original.length))),
    ("wirePaths", toJson paths), ("samplePaths", samplePaths)]
  let cert ← input.getObjVal? "languageCertificate"
  if let .ok ids := cert.getObjValAs? (List Nat) "counterexample" then
    let picked ← ids.mapM fun i ↦ rules[i]?.elim (throw "unknown logical fragment") pure
    let words := picked.map Rule.original
    let hops := picked.map Rule.hops
    if translated : lower rules words = some hops then
      if absent : search lib hops.flatten = none then
        have _ := missing_expansion translated absent
        return Json.mkObj (metadata ++ [("theorem", toJson (toString ``missing_expansion)),
          ("universal", toJson false), ("routeSpecific", toJson true), ("counterexample", toJson ids),
          ("sourceCover", cover), ("fragments", toJson (alphabet.map List.length))])
    throw "the proposed missing logical expansion is inconsistent or has a physical cover"
  let rows ← (← cert.getObjValAs? (List Json) "rows").mapM (readRow lib (rules.map Rule.hops))
  let cap ← if (input.getObjVal? "bellBoundNs").isOk then
    some <$> input.getObjValAs? Nat "bellBoundNs" else pure none
  let ⟨p, tables⟩ ← NativeSequence.readLibrary d banks (← input.getObjValAs? (List Json) "controllers") cap true
  if checked : Valid lib (rules.map Rule.hops) rows then
    if aligned : Aligned tables lib then
      if fits : d ≤ p then
        have _ := compile_logical_channel tables rules checked aligned fits
        let mut coverage := []
        if let .ok value := input.getObjVal? "basisWidth" then
          let width ← fromJson? (α := Nat) value
          let task ← sample.getObjVal? "routing"
          let parsed ← EndpointSemantics.normalizedGates (← task.getObjValAs? String "source") true
          unless width == parsed.stages.expanded.qubits && width ≤ d do
            throw "basis width differs from the logical input register"
          if basis : BasisCovered width rules then
            have _ := compile_basis_channel tables rules checked aligned fits basis
            coverage := [("logicalQubits", toJson width), ("basisGates", toJson (cliffordT width).length),
              ("basisTheorem", toJson (toString ``compile_basis_channel))]
          else throw "the claimed full Clifford+T basis omits a logical gate"
        return Json.mkObj (coverage ++ metadata ++ [("theorem", toJson (toString ``compile_logical_channel)),
          ("universal", toJson true), ("sourceCover", cover), ("dataQubits", toJson d),
          ("physicalQubits", toJson p), ("fragments", toJson (alphabet.map List.length)),
          ("frontiers", toJson rows.length), ("blocks", toJson tables.length),
          ("checkedPrograms", toJson (banks.map List.length).sum),
          ("libraryPricesNs", toJson (tables.map NativeSequence.Bank.finishNs))])
  throw "invalid routed native-library certificate"

end QCCD.Distributed.RelayLibrary

open Lean QCCD.Distributed.RelayLibrary in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_RELAY_LIBRARY" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind verifyFile)).compress
