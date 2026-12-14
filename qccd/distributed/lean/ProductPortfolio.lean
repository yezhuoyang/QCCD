import NativeRelayRoutes
import RelayProductSearch

/-! Verified hardware selection without materializing every expanded physical circuit. -/
namespace QCCD.Distributed.ProductPortfolio

open Lean QCCD.OpenQASM LibraryLanguage LibraryController CircuitPortfolio PlacementCover NativeCoverSearch

structure Row (width : Nat) (src : Word) where
  machine : Device
  program : Option Offer
  visited : Option Nat
  sound : ∀ a ∈ program, Feasible [machine] width src a
  minimum : ∀ b, Feasible [machine] width src b → ∃ a ∈ program, amount a ≤ amount b

private def checkedPlan (m : Device) (width : Nat) (src : Word) :
    Except String { r : Row width src // r.machine = m } := do
  if fits : width ≤ m.d then
    let (result, visited) ← RelayProduct.solve m.rules m.installed src
    match result with
    | .absent no =>
      return ⟨⟨m, none, some visited, by simp, by
        rintro ⟨dev, e, path⟩ ⟨hd, _, der, cover⟩
        have eq : dev = m := by simpa using hd
        subst dev; exact False.elim (no _ _ der cover)⟩, rfl⟩
    | .found e path route cover best =>
      -- Match the native linker's tie order on this one winning physical stream.
      match found : search m.installed e.hops with
      | none => throw "winning route cannot be linked"
      | some linked =>
        have canonical := search_minimum found
        let a : Offer := ⟨m, e, linked⟩
        return ⟨⟨m, some a, some visited, by
          intro b hb; obtain rfl : a = b := by simpa using hb
          exact ⟨List.mem_singleton_self _, fits, route, canonical.1⟩, by
          rintro ⟨dev, other, bs⟩ ⟨hm, _, r, c⟩
          have eq : dev = m := by simpa using hm
          subst dev
          exact ⟨a, rfl, (canonical.2 path cover).trans (best _ _ r c)⟩⟩, rfl⟩
  else
    return ⟨⟨m, none, some 0, by simp, by
      intro b hb
      have eq : b.device = m := by simpa using hb.1
      exact False.elim (fits (eq ▸ hb.2.1))⟩, rfl⟩

/-- The product search may propose distances using efficient mutable structures.
    The total reference solver discharges the same specification if a check ever fails. -/
def plan (m : Device) (width : Nat) (src : Word) : Row width src :=
  match checkedPlan m width src with
  | .ok row => row.val
  | .error _ =>
    match h : choose [m] width src with
    | none => ⟨m, none, none, by simp, by
        intro b hb; exact False.elim ((CircuitPortfolio.unavailable_iff ..).mp h ⟨b, hb⟩)⟩
    | some a =>
      have ok := CircuitPortfolio.selection_minimum h
      ⟨m, some a, none, (by
        intro b hb
        obtain rfl : a = b := by simpa using hb
        exact ok.1), fun b hb ↦ ⟨a, rfl, ok.2 b hb⟩⟩

def winner {width src} (rows : List (Row width src)) := (rows.filterMap Row.program).argmin amount

private theorem cheapest {width src} {rows : List (Row width src)} {b}
    (hb : Feasible (rows.map Row.machine) width src b) :
    ∃ a ∈ rows.filterMap Row.program, amount a ≤ amount b := by
  obtain ⟨r, hr, eq⟩ := List.mem_map.mp hb.1
  obtain ⟨a, found, le⟩ := r.minimum b ⟨by simp [eq], hb.2⟩
  exact ⟨a, List.mem_filterMap.mpr ⟨r, hr, by simpa using found⟩, le⟩

/-- The winning schedule is optimal over all submitted devices, fragmentations,
    physical relay paths and physically joinable native covers in the model. -/
theorem selection_minimum {width src rows a} (selected : @winner width src rows = some a) :
    Feasible (rows.map Row.machine) width src a ∧
    ∀ b, Feasible (rows.map Row.machine) width src b → amount a ≤ amount b := by
  have arg : a ∈ (rows.filterMap Row.program).argmin amount := selected
  obtain ⟨r, hr, hp⟩ := List.mem_filterMap.mp (List.argmin_mem arg)
  have ok := r.sound a (by simpa using hp)
  have eq : a.device = r.machine := by simpa using ok.1
  refine ⟨⟨eq ▸ List.mem_map_of_mem hr, ok.2⟩, ?_⟩
  intro b hb
  obtain ⟨c, hc, le⟩ := cheapest hb
  exact (List.le_of_mem_argmin (f := amount) hc arg).trans le

theorem unavailable_iff {width src} (rows : List (Row width src)) :
    winner rows = none ↔ ¬∃ a, Feasible (rows.map Row.machine) width src a := by
  constructor
  · rintro h ⟨a, ha⟩
    obtain ⟨_, mem, _⟩ := cheapest ha
    simp [List.argmin_eq_none.mp h] at mem
  · intro absent
    cases h : winner rows with
    | none => rfl
    | some a => exact False.elim (absent ⟨a, (selection_minimum h).1⟩)

theorem plan_machine (m : Device) (width : Nat) (src : Word) : (plan m width src).machine = m := by
  cases h : checkedPlan m width src with
  | ok row => simpa [plan, h] using row.property
  | error msg =>
    simp only [plan, h]
    split <;> rfl

/-- For every original hardware portfolio and finite source, compilation succeeds
    precisely when a compatible route and native block schedule exist on one device. -/
theorem compile_iff (machines : List Device) (width : Nat) (src : Word) :
    (winner (machines.map fun m ↦ plan m width src)).isSome = true ↔
      ∃ a, Feasible machines width src a := by
  have eq : (machines.map (fun m ↦ plan m width src)).map Row.machine = machines := by
    simp [List.map_map, Function.comp_def, plan_machine]
  have h := unavailable_iff (machines.map fun m ↦ plan m width src)
  rw [eq] at h
  cases result : winner (machines.map fun m ↦ plan m width src) <;> simp_all

theorem compile_minimum {machines : List Device} {width src a}
    (h : winner (machines.map fun m ↦ plan m width src) = some a) :
    Feasible machines width src a ∧ ∀ b, Feasible machines width src b → amount a ≤ amount b := by
  simpa [List.map_map, Function.comp_def, plan_machine] using selection_minimum h

theorem issued_channel {width src rows a} (chosen : @winner width src rows = some a)
    (bs : List (NativeSequence.Bank a.device.d a.device.p))
    (word : NativeSequence.gateList bs = a.route.hops) : Implements bs src := by
  have der := (selection_minimum chosen).1.2.2.1
  intro sign service extra env initial clean
  rw [NativeSequence.complete_channel bs sign service extra env initial clean, word]
  exact (derives_same der _ (by have := a.device.fits; omega) env initial.quantum).symm

theorem issued_budget {d p} (bs : List (NativeSequence.Bank d p)) {price}
    (priced : NativeSequence.cost bs = price) :
    SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) price ∧
      ∀ t, SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) t → t ≤ price := by
  have ne : ∀ xs ∈ bs.map NativeSequence.Bank.timing, xs ≠ [] := by
    rintro xs hx; obtain ⟨b, _, rfl⟩ := List.mem_map.mp hx; exact b.nonempty
  refine ⟨?_, fun _ h ↦ ?_⟩
  · simpa [← priced, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def]
      using SequenceBudget.attain _ ne
  · simpa [← priced, NativeSequence.cost, NativeSequence.Bank.finishNs, Function.comp_def]
      using SequenceBudget.runtime_le h

/-- Build a typed relay fragment directly on the installed register. Its physical hops
    use only declared neighbors and pass the same four-sweep channel theorem as a replay. -/
private def fragment (machine : Circuit.Machine) (d c t : Nat) (ms : List Nat) :
    Except String (Fragment d) := do
  let hops := BridgePath.program c t ms
  if simple : (c :: ms).Nodup ∧ t ∉ c :: ms then
    if bounds : Bridge.Valid d (c,t) ∧ ∀ e ∈ hops, Bridge.Valid d e then
      unless hops.all (BridgePath.neighbor machine) do throw "relay crosses an uninstalled edge"
      have same : Bridge.Same d [(Normalized.Gate.cx c t)] (hops.map Bridge.gate) := by
        apply Bridge.same_of_pull (a := [(c,t)]) (b := hops) (by simpa using bounds.1) bounds.2
        intro v
        exact (BridgePath.four_sweeps c t ms simple.1 simple.2 v).symm
      return ⟨⟨[.cx c t], hops.map Bridge.gate, same⟩, [hops.length], by simp⟩
  throw "invalid resident-wire relay path"

private def device (index cap width : Nat) (src : Word) (input : Json) : Except String (Device × Nat) := do
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let some first := banks.head?.bind List.head? | throw "empty native installation"
  let hw ← (← first.getObjVal? "circuit").getObjVal? "machine"
  let machine ← (fromJson? hw : Except String Circuit.Machine)
  let d := machine.homes.length
  let (_, shape) ← JoinCapacity.checkedShapes (input.setObjVal! "bellBoundNs" (toJson cap))
  let ⟨p, tables⟩ ← NativeSequence.readLibrary d banks (← input.getObjValAs? (List Json) "controllers") (some cap) true
  let lib := shape.map (JoinCapacity.priced (price tables))
  let mut rules := #[]
  for data in ← input.getObjValAs? (List Json) "routes" do
    let (r, _) ← RelayLibrary.readRule d hw data
    if ok : r.original ≠ [] then
      let spans ← (← data.getObjVal? "routing").getObjValAs? (List Nat) "cxSpans"
      rules := rules.push (⟨r, spans, ok⟩ : Fragment d)
  let mut count := 0
  if width ≤ d then
    let mut edges : Std.HashSet (Nat × Nat) := ∅
    for b in lib do
      for g in b.gates do
        if let .cx c t := g then edges := edges.insert (c,t)
    let net := fun c t ↦ edges.contains (c,t) && BridgePath.neighbor machine (c,t)
    for g in src.eraseDups do
      if let .cx c t := g then
        for ms in NativeRelayRoutes.paths net c t (((List.range d).erase c).erase t) do
          rules := rules.push (← fragment machine d c t ms)
          count := count + 1
  if aligned : ∀ e ∈ lib, agrees tables e = true then
    if fits : d ≤ p then return (⟨index, d, p, fits, rules.toList, tables, lib, aligned⟩, count)
  throw "installed block costs or gates differ from the signed controllers"

private def describe {width src} (r : Row width src) : Except String Json := do
  let m := r.machine
  let base := Json.mkObj [("index", toJson m.index), ("installedWires", toJson m.d),
    ("physicalQubits", toJson m.p), ("productStates", toJson r.visited)]
  let some a := r.program | return base.setObjVal! "unavailable" (toJson
    (if width > m.d then "register too narrow" else "no physically joinable route and native cover"))
  let some bs := selectBanks a.device.tables a.path | throw "missing native controller"
  return base.setObjVal! "order" (toJson (a.path.map Entry.key))
    |>.setObjVal! "cxSpans" (toJson a.route.spans) |>.setObjVal! "routedGates" (toJson a.route.hops.length)
    |>.setObjVal! "remoteCalls" (toJson (NativeSequence.count bs)) |>.setObjVal! "worstNs" (toJson (amount a))

private def calibrated (inputs models : List Json) (choice : Option Offer) : Except String Json := do
  unless inputs.length == models.length do throw "one thermal calibration required per candidate"
  let mut reports := #[]
  for (candidate, model) in inputs.zip models do
    unless (← model.getObjValAs? Bool "universalHeat") && (← model.getObjValAs? Bool "physicalSplices") do
      throw "expected a whole-library thermal witness"
    let banks ← model.getObjValAs? (List (List Json)) "banks"
    let native ← banks.mapM fun bank ↦ bank.mapM fun arm ↦ do
      return Json.obj ((← arm.getObj?).erase "modules")
    unless native == (← candidate.getObjValAs? (List (List Json)) "banks") do
      throw "thermal banks differ from the native installation"
    reports := reports.push (← SequenceHeat.verifyFile model)
  let result := Json.mkObj [("thermalLibraries", Json.arr reports)]
  let some a := choice | return result
  let some model := models[a.device.index]? | throw "missing calibration on the chosen machine"
  let trace := (model.setObjVal! "universalHeat" (toJson false)).setObjVal! "order" (toJson (a.path.map Entry.key))
  return result.setObjVal! "selectedHeatTheorem" (← (← SequenceHeat.verifyFile trace).getObjVal? "theorem")

def verifyFile (packet : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← packet.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let cap ← packet.getObjValAs? Nat "bellBoundNs"
  let inputs ← packet.getObjValAs? (List Json) "libraries"
  unless !inputs.isEmpty do throw "no candidate machine"
  let (machines, counts) := (← inputs.zipIdx.mapM (fun (j,i) ↦ device i cap width source.gates j)).unzip
  let rows := machines.map fun m ↦ plan m width source.gates
  let result := winner rows
  have _ := compile_iff machines width source.gates
  let thermal ← if (packet.getObjVal? "thermalLibraries").isOk then
    calibrated inputs (← packet.getObjValAs? (List Json) "thermalLibraries") result
    else pure (Json.mkObj [])
  let base := thermal.setObjVal! "logicalQubits" (toJson width) |>.setObjVal! "bellBoundNs" (toJson cap)
    |>.setObjVal! "nativeRelayPaths" (toJson counts) |>.setObjVal! "programs" (toJson (← rows.mapM describe))
    |>.setObjVal! "routeEnumerationTheorem" (toJson (toString ``NativeRelayRoutes.wire_paths_exact))
    |>.setObjVal! "completenessTheorem" (toJson (toString ``compile_iff))
  match h : result with
  | none =>
    have _ := (unavailable_iff rows).mp h
    return base.setObjVal! "selected" Json.null |>.setObjVal! "theorem" (toJson (toString ``unavailable_iff))
  | some a =>
    have _ := compile_minimum (machines := machines) h
    let some bs := selectBanks a.device.tables a.path | throw "could not issue winning controllers"
    if aligned : NativeSequence.gateList bs = a.route.hops ∧ NativeSequence.cost bs = amount a then
      have _ := issued_channel h bs aligned.1
      have _ := issued_budget bs aligned.2
      return base.setObjVal! "selected" (toJson a.device.index) |>.setObjVal! "worstNs" (toJson (amount a))
        |>.setObjVal! "theorem" (toJson (toString ``issued_channel))
        |>.setObjVal! "selectionTheorem" (toJson (toString ``compile_minimum))
        |>.setObjVal! "timingTheorem" (toJson (toString ``issued_budget))
    throw "winning signed controller stream or runtime differs"

end QCCD.Distributed.ProductPortfolio

open Lean QCCD.Distributed.ProductPortfolio in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PRODUCT_PORTFOLIO" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
