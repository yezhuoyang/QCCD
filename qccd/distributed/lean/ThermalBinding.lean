import ThermalSafety
import NetworkRetiming

/-! Bind thermal coefficients to every installed native instruction. Read MS operands and
placement from QCCDCert, and validate each synthetic cooling command at its physical sites. -/
namespace QCCD.Distributed.ThermalBinding

open Lean Dynamic ThermalSafety

structure Cooling where
  broadcast : Bool
  ions : List Nat
  deriving FromJson, ToJson

structure Charge where
  index : Nat
  deposit : Array Nat
  gates : List Nat
  cooling : Option Cooling := none
  deriving FromJson

structure Model where
  module : Nat
  scale : Nat
  rate : Nat
  budget : Nat
  initial : Array Nat
  coolSites : List Nat
  removesAll : Bool
  broadcastable : Bool
  coolingNs : Nat
  steps : List Charge
  deriving FromJson

def operands (ins : HardwareInstruction) := (ins.project.flatMap fun
  | .pulse ⟨_,.ms c t _⟩ _ => [c,t]
  | _ => []).eraseDups

private structure BoundStep where
  deposit : Array Nat
  cool : List Nat
  gates : List Nat

private def sameCalibration (a b : Model) : Bool :=
  let eq := fun (x y : Nat) ↦ x*b.scale == y*a.scale
  eq a.rate b.rate && eq a.budget b.budget && a.initial.size == b.initial.size &&
    (a.initial.toList.zip b.initial.toList).all (fun (x,y) ↦ eq x y) &&
    a.coolSites == b.coolSites && a.removesAll == b.removesAll &&
    a.broadcastable == b.broadcastable && a.coolingNs == b.coolingNs

private def coolingIons (m : Model) (hw : DeviceSchedule.Hardware) (p : Placement)
    (node : EndpointClock.Event) (scope : Cooling) : Except String (List Nat) := do
  unless m.removesAll && node.ns == m.coolingNs do
    throw "cooling differs from the declared primitive or duration"
  let ions ← if scope.broadcast then do
      unless m.broadcastable && scope.ions.isEmpty do throw "invalid broadcast cooling scope"
      pure (List.range hw.qubits)
    else pure scope.ions
  unless !ions.isEmpty && ions.Nodup do throw "cooling has empty or duplicate targets"
  for q in ions do
    let some site := p[q]? | throw "cooling addresses an unplaced ion"
    let some loc := hw.device.base.geometry.sites[site]? | throw "cooling site does not exist"
    unless m.coolSites.contains site && node.locks.contains s!"site/{hw.module}/{loc.name}" do
      throw "cooling lacks a capable reserved site at the current ion placement"
  return ions

private def lane (rows : List NetworkRetiming.Row) (hw : DeviceSchedule.Hardware)
    (raw : HardwareExecution) (m : Model) : Except String (Nat × List (String × Cooling)) := do
  unless m.module == hw.module && m.scale > 0 && m.initial.size == hw.qubits &&
      raw.initial.length == hw.qubits do throw "thermal model differs from module or register"
  let _ ← NetworkRetiming.checkBound hw 1 rows raw.instructions
  let mut charges := m.steps
  let mut pos := raw.initial
  let mut init := false
  let mut cooling := []
  let mut count := 0
  let mut events : Array (RetryClock.Command NetworkRetiming.Resource × Option BoundStep) := #[]
  for r in rows do
    let n := r.node
    if n.module != some hw.module then
      events := events.push (r.command,none)
      continue
    let ch :: tail := charges | throw "module lacks per-instruction thermal coefficients"
    charges := tail
    unless n.instruction == some ch.index && n.key == s!"local/{hw.module}/{ch.index}" &&
        ch.deposit.size == hw.qubits && n.locks.contains s!"lane/{hw.module}" do
      throw "unbound thermal step or missing native lane reservation"
    let mut cooled := []
    let mut gates := []
    if n.kind == "init" then
      unless !init && ch.index == 0 && n.ns == 0 && ch.cooling.isNone && ch.deposit.all (· == 0)
        do throw "invalid thermal initialization"
      init := true
    else
      unless init do throw "operation precedes thermal initialization"
      if n.kind == "cool" then
        let some scope := ch.cooling | throw "cooling has no physical targets"
        cooled ← coolingIons m hw pos n scope
        let id := s!"cool/{hw.module}/{cooling.length}"
        let key := (Json.arr #[toJson id,toJson n.locks.mergeSort,toJson n.ns]).compress
        cooling := (key,scope) :: cooling
      else
        unless ch.cooling.isNone do throw "native instruction claims an unexpected cooling reset"
        let some ins := raw.instructions[ch.index-1]? | throw "missing calibrated instruction"
        gates := operands ins
        unless gates.all (· < hw.qubits) do throw "MS operands outside the installed register"
        pos := Dynamic.nextPlacement hw.device pos ins
    unless ch.gates.mergeSort == gates.mergeSort do throw "thermal gate set differs from native MS operands"
    count := count + gates.length
    events := events.push (r.command,some ⟨ch.deposit,cooled,gates⟩)
  unless charges.isEmpty && init do throw "missing initialization or extra thermal coefficients"
  unless count == 0 || !cooling.isEmpty do throw "two-ion gate lane lacks mandatory cooling"
  for ion in List.range hw.qubits do
    let plan := events.toList.map fun (cmd,entry) ↦ (cmd,entry.map fun e ↦
      (⟨e.gates.contains ion,e.cool.contains ion,e.deposit[ion]!⟩ : ThermalSafety.Effect))
    let initial := m.initial[ion]!
    if pass : accepted m.rate m.budget ⟨SymbolicClock.zero,SymbolicClock.zero,initial⟩
        (frames (emptyCalendar _) plan) then
      have _ := gate_entry_safe plan m.rate m.budget initial pass
      pure ()
    else throw s!"module {hw.module} ion {ion}: gate-entry heat or timeline exceeds its certified bound"
  return (count,cooling)

/-- A shared dispatch key always determines the same physical cooling targets. -/
def verifyFile (j : Json) : Except String Json := do
  let cases ← j.getObjValAs? (List Json) "cases"
  unless !cases.isEmpty do throw "empty thermal family"
  let mut counts := #[]
  let mut installed : Std.HashMap String Json := ∅
  let mut devices : Std.HashMap Nat (Model × Json × Placement) := ∅
  let mut owners : Option (List Nat) := none
  for w in cases do
    let rows ← NetworkRetiming.clockRows (← w.getObjValAs? EndpointClock.Clock "clock")
    let models ← w.getObjValAs? (List Model) "modules"
    let eps ← w.getObjValAs? (List Json) "endpoints"
    unless models.length == eps.length && (models.map Model.module).Nodup do
      throw "incomplete thermal module family"
    let ids := (models.map Model.module).mergeSort
    if let some prev := owners then
      unless prev == ids do throw "thermal family changed installed modules"
    owners := some ids
    let mut total := 0
    for (m,ep) in models.zip eps do
      let h ← ep.getObjValAs? DeviceSchedule.Hardware "hardware"
      let e ← ep.getObjValAs? HardwareExecution "execution"
      let hardware ← ep.getObjVal? "hardware"
      if let some (previous,hw,placement) := devices[m.module]? then
        unless sameCalibration previous m && hw == hardware && placement == e.initial do
          throw "thermal calibration, device or initial placement depends on a future outcome"
      else devices := devices.insert m.module (m,hardware,e.initial)
      let (n,scopes) ← lane rows h e m
      for (k,scope) in scopes do
        if let some existing := installed[k]? then
          unless existing == toJson scope do throw "ambiguous cooling mask for a shared dispatch command"
        installed := installed.insert k (toJson scope)
      total := total+n
    unless rows.all (fun r ↦ r.node.module.all (fun id ↦ models.any (·.module == id))) do
      throw "clock has unbound module"
    counts := counts.push total
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.ThermalSafety.gate_entry_safe"),
    ("clockTheorem",toJson "QCCD.Distributed.ThermalSafety.frames_exact"),
    ("gateIonChecks",toJson counts),("coolingScopes",Json.mkObj installed.toList)]

end QCCD.Distributed.ThermalBinding

open Lean QCCD.Distributed.ThermalBinding in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_THERMAL_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
