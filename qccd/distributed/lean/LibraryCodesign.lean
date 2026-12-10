import RelayLibrary

/-! Pick a physical machine and an executable signed program for an arbitrary logical basis circuit. -/
namespace QCCD.Distributed.LibraryCodesign

open Lean QCCD.OpenQASM LibraryLanguage LibraryController PlacementCover NativeCoverSearch RelayLibrary

structure Machine (width : Nat) where
  index : Nat
  d : Nat
  p : Nat
  lib : List Entry
  rules : List (RelayLibrary.Rule d)
  tables : List (NativeSequence.Bank d p)
  rows : List LibraryLanguage.Row
  checked : Valid lib (rules.map RelayLibrary.Rule.hops) rows
  aligned : Aligned tables lib
  fits : d ≤ p
  basis : BasisCovered width rules

def Machine.installed {width} (m : Machine width) := m.lib.map (JoinCapacity.priced (price m.tables))

structure Program {width : Nat} (m : Machine width) where
  hops : List Word
  path : List Entry
  banks : List (NativeSequence.Bank m.d m.p)

def compile {width} (m : Machine width) (src : Word) : Option (Program m) := do
  let hops ← lower m.rules (src.map List.singleton)
  let path ← search m.installed hops.flatten
  let banks ← selectBanks m.tables path
  return ⟨hops, path, banks⟩

def Correct {width} {m : Machine width} (src : Word) (r : Program m) : Prop :=
  lower m.rules (src.map List.singleton) = some r.hops ∧
  Covers m.installed none r.hops.flatten r.path ∧
  (∀ other, Covers m.installed none r.hops.flatten other → NativeSequence.cost r.banks ≤ cost other) ∧
  Implements r.banks src

theorem compile_total {width} (m : Machine width) (src : Word) (valid : ∀ g ∈ src, g ∈ cliffordT width) :
    ∃ r, compile m src = some r ∧ Correct src r := by
  obtain ⟨hops, path, bs, a, b, c, legal, least, channel⟩ :=
    compile_basis_channel m.tables m.rules m.checked m.aligned m.fits m.basis src valid
  exact ⟨⟨hops, path, bs⟩, by simp [compile, a, Machine.installed, b, c], a, legal, least, channel⟩

abbrev Choice (width : Nat) := (m : Machine width) × Program m

def budget {width} (answer : Choice width) := NativeSequence.cost answer.2.banks

def options {width} (ms : List (Machine width)) (src : Word) : List (Choice width) :=
  ms.filterMap fun m ↦ (compile m src).map (Sigma.mk m)

def choose {width} (ms : List (Machine width)) (src : Word) :=
  (options ms src).argmin budget

private theorem member {width} {ms : List (Machine width)} {m src r}
    (inside : m ∈ ms) (built : compile m src = some r) : Sigma.mk m r ∈ options ms src := by
  exact List.mem_filterMap.mpr ⟨m, inside, by simp [built]⟩

private theorem authentic {width} {ms : List (Machine width)} {src}
    {a : Choice width} (h : a ∈ options ms src) :
    a.1 ∈ ms ∧ compile a.1 src = some a.2 := by
  obtain ⟨m, inside, issued⟩ := List.mem_filterMap.mp h
  cases b : compile m src with
  | none => simp [b] at issued
  | some r =>
    simp [b] at issued
    subst a
    exact ⟨inside, b⟩

/-- On every nonempty list of admitted machines, every finite circuit over the shared basis
gets a native instrument implementing its channel. Its cost is at most that of every legal
cover of every submitted machine's lowering, including machines with different registers. -/
theorem choose_correct {width} (ms : List (Machine width)) (nonempty : ms ≠ [])
    (src : Word) (valid : ∀ g ∈ src, g ∈ cliffordT width) :
    ∃ best, choose ms src = some best ∧ best.1 ∈ ms ∧ Correct src best.2 ∧
      ∀ m ∈ ms, ∀ hops, lower m.rules (src.map List.singleton) = some hops →
        ∀ path, Covers m.installed none hops.flatten path → budget best ≤ cost path := by
  obtain ⟨m, hm⟩ := List.exists_mem_of_ne_nil _ nonempty
  obtain ⟨r, built, _⟩ := compile_total m src valid
  cases selection : choose ms src with
  | none =>
    have empty := List.argmin_eq_none.mp selection
    have contradiction := member hm built
    simp [empty] at contradiction
  | some best =>
    have picked : best ∈ (options ms src).argmin budget := selection
    obtain ⟨inside, found⟩ := authentic (List.argmin_mem picked)
    obtain ⟨r', issued, correct⟩ := compile_total best.1 src valid
    have eq := Option.some.inj (issued.symm.trans found)
    subst r'
    refine ⟨best, rfl, inside, correct, ?_⟩
    intro other hm' hops route path legal
    obtain ⟨r0, run, routed, _, optimal, _⟩ := compile_total other src valid
    have same := Option.some.inj (route.symm.trans routed)
    subst hops
    exact (List.le_of_mem_argmin (f := budget) (member hm' run) picked).trans (optimal path legal)



/-- The signed completion-time budget used for comparison is attainable on the native
timing model and bounds every run at or below the common Bell service limit. -/
theorem budget_exact {width} (a : Choice width) :
    SequenceBudget.Runtime (a.2.banks.map NativeSequence.Bank.timing) (budget a) ∧
    ∀ t, SequenceBudget.Runtime (a.2.banks.map NativeSequence.Bank.timing) t → t ≤ budget a := by
  have ne : ∀ xs ∈ a.2.banks.map NativeSequence.Bank.timing, xs ≠ [] := by
    intro xs hx
    obtain ⟨b, _, rfl⟩ := List.mem_map.mp hx
    exact b.nonempty
  have att := SequenceBudget.attain _ ne
  refine ⟨?_, fun _ h ↦ ?_⟩
  · simpa [budget, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def] using att
  · simpa [budget, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def] using SequenceBudget.runtime_le h

def readMachine (width index cap : Nat) (j : Json) : Except String (Machine width) := do
  unless (← j.getObjValAs? Nat "bellBoundNs") == cap do throw "libraries have different Bell service bounds"
  let (_, lib) ← JoinCapacity.checkedShapes j
  let banks ← j.getObjValAs? (List (List Json)) "banks"
  let some first := banks.head?.bind List.head? | throw "empty native library"
  let machine ← (← first.getObjVal? "circuit").getObjVal? "machine"
  let d := (← machine.getObjValAs? (List Nat) "homes").length
  unless width ≤ d do throw "source exceeds the machine register"
  let fragments ← j.getObjValAs? (List Json) "fragmentRoutes"
  let (rules, _) := (← fragments.mapM (RelayLibrary.readRule d machine)).unzip
  let alphabet ← readAlphabet d j
  unless rules.map RelayLibrary.Rule.hops == alphabet do throw "physical alphabet does not match its routes"
  let cert ← j.getObjVal? "languageCertificate"
  let rows ← (← cert.getObjValAs? (List Json) "rows").mapM (readRow lib (rules.map RelayLibrary.Rule.hops))
  let ⟨p, tables⟩ ← NativeSequence.readLibrary d banks (← j.getObjValAs? (List Json) "controllers") (some cap) true
  if checked : Valid lib (rules.map RelayLibrary.Rule.hops) rows then
    if signed : Aligned tables lib then
      if fits : d ≤ p then
        if basis : BasisCovered width rules then
          return ⟨index, d, p, lib, rules, tables, rows, checked, signed, fits, basis⟩
  throw "machine lacks a certified full basis on the source register"

def report {width} (src : Word) (a : Choice width) : Json :=
  let spans := (src.zip a.2.hops).filterMap fun (g, hops) ↦ match g with
    | .cx .. => some hops.length
    | _ => none
  Json.mkObj [("index", toJson a.1.index), ("installedWires", toJson a.1.d),
    ("physicalQubits", toJson a.1.p), ("order", toJson (a.2.path.map Entry.key)),
    ("cxSpans", toJson spans), ("routedGates", toJson a.2.hops.flatten.length), ("remoteCalls", toJson (NativeSequence.count a.2.banks)),
    ("worstNs", toJson (budget a))]

private instance (g : Normalized.Gate) (xs : Word) : Decidable (g ∈ xs) :=
  decidable_of_iff (∃ x ∈ xs, x = g) (by simp)

def verifyFile (j : Json) : Except String Json := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let width := src.stages.expanded.qubits
  let cap ← j.getObjValAs? Nat "bellBoundNs"
  let inputs ← j.getObjValAs? (List Json) "libraries"
  let machines ← inputs.zipIdx.mapM fun (a, i) ↦ readMachine width i cap a
  if ne : machines = [] then throw "no hardware designs supplied"
  else if valid : ∀ g ∈ src.gates, g ∈ cliffordT width then
    have _ := choose_correct machines ne src.gates valid
    let plans := options machines src.gates
    let some best := plans.argmin budget | throw "no compiled candidate"
    have _ := budget_exact best
    return Json.mkObj [("theorem", toJson (toString ``choose_correct)),
      ("timingTheorem", toJson (toString ``budget_exact)), ("logicalQubits", toJson width),
      ("basisGates", toJson (cliffordT width).length), ("bellBoundNs", toJson cap),
      ("selected", toJson best.1.index), ("worstNs", toJson (budget best)),
      ("programs", toJson (plans.map (report src.gates)))]
  else throw "source contains a gate outside the certified Clifford+T basis"

end QCCD.Distributed.LibraryCodesign

open Lean QCCD.Distributed.LibraryCodesign in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_LIBRARY_CODESIGN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress


