import FragmentRoutes
import SequenceHeat

namespace QCCD.Distributed.CircuitPortfolio

open Lean QCCD.OpenQASM PlacementCover NativeCoverSearch LibraryController LibraryLanguage

def agrees {d p} (tables : List (NativeSequence.Bank d p)) (e : Entry) :=
  tables[e.key]?.any fun b ↦ decide (b.gates = e.gates ∧ b.finishNs = e.price)

structure Device where
  index : Nat
  d : Nat
  p : Nat
  fits : d ≤ p
  rules : List (Fragment d)
  tables : List (NativeSequence.Bank d p)
  installed : List Entry
  aligned : ∀ e ∈ installed, agrees tables e = true

structure Offer where
  device : Device
  route : Expansion
  path : List Entry

def amount (a : Offer) := cost a.path

def Feasible (machines : List Device) (width : Nat) (src : Word) (a : Offer) : Prop :=
  a.device ∈ machines ∧ width ≤ a.device.d ∧ Derives a.device.rules src a.route ∧
    Covers a.device.installed none a.route.hops a.path

def expansions (m : Device) (src : Word) := ((table m.rules src)[0]?).getD []

def quoteRoute (m : Device) (r : Expansion) : Option Offer :=
  (search m.installed r.hops).map (fun path ↦ ⟨m, r, path⟩)

def offers (width : Nat) (src : Word) (m : Device) :=
  if width ≤ m.d then (expansions m src).filterMap (quoteRoute m) else []

def choices (ms : List Device) (width : Nat) (src : Word) := ms.flatMap (offers width src)
def choose (ms : List Device) (width : Nat) (src : Word) := (choices ms width src).argmin amount

private theorem compiled_mem {ms width src m r path}
    (inside : m ∈ ms) (enough : width ≤ m.d) (route : Derives m.rules src r)
    (found : search m.installed r.hops = some path) :
    (⟨m, r, path⟩ : Offer) ∈ choices ms width src := by
  refine List.mem_flatMap.mpr ⟨m, inside, ?_⟩
  simp only [offers, if_pos enough]
  refine List.mem_filterMap.mpr ⟨r, ?_, by simp [quoteRoute, found]⟩
  exact (table_exact m.rules src 0 (by omega) r).mpr (by simpa using route)

private theorem sound {ms width src a} (h : a ∈ choices ms width src) : Feasible ms width src a := by
  obtain ⟨m, hm, member⟩ := List.mem_flatMap.mp h
  unfold offers at member
  split at member
  next widthOK =>
    obtain ⟨r, hr, chosen⟩ := List.mem_filterMap.mp member
    cases found : search m.installed r.hops with
    | none => simp [quoteRoute, found] at chosen
    | some path =>
      simp [quoteRoute, found] at chosen
      subst a
      refine ⟨hm, widthOK, ?_, (search_minimum found).1⟩
      simpa using (table_exact m.rules src 0 (by omega) r).mp hr
  next => contradiction

private theorem dominates {ms width src a} (h : Feasible ms width src a) :
    ∃ b ∈ choices ms width src, amount b ≤ amount a := by
  obtain ⟨member, fits, route, covered⟩ := h
  cases found : search a.device.installed a.route.hops with
  | none => exact False.elim ((search_none_iff ..).mp found _ covered)
  | some path =>
    exact ⟨_, compiled_mem member fits route found, (search_minimum found).2 _ covered⟩

/-- The compiler rejects precisely when no supplied machine can join any complete
    fragment expansion of the source into physically compatible signed blocks. -/
theorem unavailable_iff (ms : List Device) (width : Nat) (src : Word) :
    choose ms width src = none ↔ ¬∃ a, Feasible ms width src a := by
  constructor
  · intro h ⟨a, ha⟩
    obtain ⟨b, inside, _⟩ := dominates ha
    simp [List.argmin_eq_none.mp h] at inside
  · intro absent
    cases found : choose ms width src with
    | none => rfl
    | some a => exact False.elim (absent ⟨a, sound (List.argmin_mem (show a ∈ _ from found))⟩)

/-- Selection jointly minimizes over machines, all supported fragmentations, relay expansions
    and all native covers, including placement changes induced by signed feedback. -/
theorem selection_minimum {ms width src a} (h : choose ms width src = some a) :
    Feasible ms width src a ∧ ∀ b, Feasible ms width src b → amount a ≤ amount b := by
  have selected : a ∈ (choices ms width src).argmin amount := h
  refine ⟨sound (List.argmin_mem selected), ?_⟩
  intro b hb
  obtain ⟨c, hc, le⟩ := dominates hb
  exact (List.le_of_mem_argmin (f := amount) hc selected).trans le

private theorem issue (m : Device) (path : List Entry) (all : ∀ e ∈ path, e ∈ m.installed) :
    ∃ bs, selectBanks m.tables path = some bs ∧ NativeSequence.gateList bs = gates path ∧
      NativeSequence.cost bs = cost path := by
  induction path with
  | nil => exact ⟨[], rfl, rfl, rfl⟩
  | cons e es ih =>
    have aligned := m.aligned e (all _ List.mem_cons_self)
    obtain ⟨tail, found, spelled, priced⟩ := ih (fun x hx ↦ all _ (List.mem_cons_of_mem _ hx))
    cases key : m.tables[e.key]? with
    | none => simp [agrees, key] at aligned
    | some b =>
      obtain ⟨gs, ticks⟩ : b.gates = e.gates ∧ b.finishNs = e.price := by
        simpa [agrees, key] using aligned
      refine ⟨b :: tail, by simp [selectBanks, key, found], ?_, ?_⟩
      · change b.gates ++ NativeSequence.gateList tail = e.gates ++ gates es
        rw [gs, spelled]
      · change b.finishNs + NativeSequence.cost tail = e.price + cost es
        rw [ticks, priced]

/-- The winning order issues real controllers at the quoted cost and implements the original
    circuit on arbitrary reference-entangled resident data, given initially clean work ions. -/
theorem selected_channel {ms width src a} (h : choose ms width src = some a) :
    ∃ bs, selectBanks a.device.tables a.path = some bs ∧ NativeSequence.cost bs = amount a ∧
      Implements bs src := by
  obtain ⟨⟨_, _, route, cover⟩, _⟩ := selection_minimum h
  obtain ⟨bs, issued, spelled, ticks⟩ := issue a.device a.path cover.1
  refine ⟨bs, issued, ticks, ?_⟩
  intro sign service extra env initial clean
  rw [NativeSequence.complete_channel bs sign service extra env initial clean, spelled, cover.2.2]
  exact ((derives_same route) _ (by have := a.device.fits; omega) env initial.quantum).symm

theorem selected_budget {ms width src a} (h : choose ms width src = some a) :
    ∃ bs, selectBanks a.device.tables a.path = some bs ∧
      SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) (amount a) ∧
      ∀ t, SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) t → t ≤ amount a := by
  obtain ⟨bs, issued, ticks, _⟩ := selected_channel h
  have ne : ∀ xs ∈ bs.map NativeSequence.Bank.timing, xs ≠ [] := by
    intro xs hx
    obtain ⟨b, _, rfl⟩ := List.mem_map.mp hx
    exact b.nonempty
  refine ⟨bs, issued, ?_, ?_⟩
  · simpa [← ticks, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def]
      using SequenceBudget.attain _ ne
  · intro t ht
    simpa [← ticks, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def]
      using SequenceBudget.runtime_le ht

private def readDevice (index cap : Nat) (input : Json) : Except String Device := do
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let some first := banks.head?.bind List.head? | throw "empty controller installation"
  let machine ← (← first.getObjVal? "circuit").getObjVal? "machine"
  let d := (← machine.getObjValAs? (List Nat) "homes").length
  let (_, lib) ← JoinCapacity.checkedShapes (input.setObjVal! "bellBoundNs" (toJson cap))
  let ⟨p, tables⟩ ← NativeSequence.readLibrary d banks
    (← input.getObjValAs? (List Json) "controllers") (some cap) true
  let installed := lib.map (JoinCapacity.priced (price tables))
  let mut rules := #[]
  for route in ← input.getObjValAs? (List Json) "routes" do
    let (r, _) ← RelayLibrary.readRule d machine route
    let spans ← (← route.getObjVal? "routing").getObjValAs? (List Nat) "cxSpans"
    if ne : r.original ≠ [] then
      rules := rules.push (⟨r, spans, ne⟩ : Fragment d)
  if aligned : ∀ e ∈ installed, agrees tables e = true then
    if fits : d ≤ p then return ⟨index, d, p, fits, rules.toList, tables, installed, aligned⟩
  throw "native block gates or costs differ from their signed controller tables"

private def report (width : Nat) (src : Word) (m : Device) (row : List Offer) : Except String Json := do
  let base := Json.mkObj [("index", toJson m.index), ("installedWires", toJson m.d),
    ("physicalQubits", toJson m.p), ("viableExpansions", toJson row.length)]
  let some a := row.argmin amount | return base.setObjVal! "unavailable" (toJson
    (if width > m.d then "register too narrow"
     else if (expansions m src).isEmpty then "no complete relay expansion"
     else "no physically joinable native cover"))
  let some bs := selectBanks a.device.tables a.path | throw "missing signed native bank"
  return base.setObjVal! "order" (toJson (a.path.map Entry.key))
    |>.setObjVal! "cxSpans" (toJson a.route.spans)
    |>.setObjVal! "routedGates" (toJson a.route.hops.length)
    |>.setObjVal! "remoteCalls" (toJson (NativeSequence.count bs))
    |>.setObjVal! "worstNs" (toJson (amount a))

private def checkHeat (libs models : List Json) (selected : Option Offer) : Except String Json := do
  unless libs.length == models.length do throw "one thermal calibration required per candidate"
  let mut reports := #[]
  for (lib, model) in libs.zip models do
    unless (← model.getObjValAs? Bool "universalHeat") && (← model.getObjValAs? Bool "physicalSplices") do
      throw "expected a whole-library thermal witness"
    let banks ← model.getObjValAs? (List (List Json)) "banks"
    let raw ← banks.mapM fun bank ↦ bank.mapM fun arm ↦ do
      return Json.obj ((← arm.getObj?).erase "modules")
    unless raw == (← lib.getObjValAs? (List (List Json)) "banks") do
      throw "thermal banks differ from the native installation"
    reports := reports.push (← SequenceHeat.verifyFile model)
  let result := Json.mkObj [("thermalLibraries", Json.arr reports)]
  let some a := selected | return result
  let some model := models[a.device.index]? | throw "missing selected thermal calibration"
  let trace ← SequenceHeat.verifyFile ((model.setObjVal! "universalHeat" (toJson false)).setObjVal!
    "order" (toJson (a.path.map Entry.key)))
  return result.setObjVal! "selectedHeatTheorem" (← trace.getObjVal? "theorem")

def verifyFile (input : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let src := source.gates
  let cap ← input.getObjValAs? Nat "bellBoundNs"
  let libs ← input.getObjValAs? (List Json) "libraries"
  unless !libs.isEmpty do throw "no machine supplied"
  let machines ← libs.zipIdx.mapM fun (j, i) ↦ readDevice i cap j
  let groups := machines.map (offers width src)
  let rows ← (machines.zip groups).mapM fun (m, group) ↦ report width src m group
  let best := groups.flatten.argmin amount
  let thermal ← if (input.getObjVal? "thermalLibraries").isOk then
    checkHeat libs (← input.getObjValAs? (List Json) "thermalLibraries") best
    else pure (Json.mkObj [])
  let base := thermal.setObjVal! "logicalQubits" (toJson width)
    |>.setObjVal! "bellBoundNs" (toJson cap) |>.setObjVal! "programs" (toJson rows)
  have computed : choose machines width src = best := rfl
  match best with
  | none =>
    have _ := (unavailable_iff ..).mp computed
    return base.setObjVal! "selected" Json.null |>.setObjVal! "theorem" (toJson (toString ``unavailable_iff))
  | some a =>
    have built := computed
    have _ := selection_minimum built
    have _ := selected_channel built
    have _ := selected_budget built
    return base.setObjVal! "selected" (toJson a.device.index)
      |>.setObjVal! "worstNs" (toJson (amount a))
      |>.setObjVal! "theorem" (toJson (toString ``selected_channel))
      |>.setObjVal! "selectionTheorem" (toJson (toString ``selection_minimum))
      |>.setObjVal! "timingTheorem" (toJson (toString ``selected_budget))

end QCCD.Distributed.CircuitPortfolio

open Lean QCCD.Distributed.CircuitPortfolio in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CIRCUIT_PORTFOLIO" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
