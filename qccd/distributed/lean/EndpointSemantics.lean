import EndpointProjection
import Interleaving
import EndpointClock
import QCCD.Dynamic.SourceCorrectness
import QCCD.Dynamic.HardwareSemantics
import QCCD.OpenQASM.IncludeIO

/-! Recheck an archived endpoint's calibrated execution against its QASM source. -/
namespace QCCD.Distributed.EndpointSemantics

open Lean QCCD.Dynamic QCCD.OpenQASM

/-- Use the same bundled qelib and explicit Qiskit profile as the local compiler. -/
def sourceBundle (text : String) (fragmentDefaults := false) : Except String (Includes.Bundle × Includes.UnitId) := do
  let (version, statements) ← parseSourceUnit text
  -- The distributed circuit entry point also accepts QASM fragments with implicit qelib.
  let version := if fragmentDefaults then some (version.getD (2,0)) else version
  let statements := if fragmentDefaults && !statements.contains (.include "qelib1.inc") then
    .include "qelib1.inc" :: statements else statements
  let root := "endpoint.qasm"
  let unit : Includes.SourceUnit := ⟨root, version.map (fun v ↦ ⟨v.1,v.2⟩), statements⟩
  let bundle := Includes.SourceFiles.addBuiltin ⟨[unit], []⟩
  return Compatibility.supply .qiskit root
    (Includes.SourceFiles.addLink bundle root "qelib1.inc" Includes.SourceFiles.builtinId)

def unitaryGate : Dynamic.Instruction → Option Normalized.Gate
  | .gate operation false => some operation.gate
  | _ => none

theorem unitary_interpret {code : List Dynamic.Instruction} {gates : List Normalized.Gate}
    (read : code.mapM unitaryGate = some gates)
    (n : Nat) (env : String → ℝ) (state : Quantum.State n) :
    interpretCode n env code state =
      gates.foldl (fun s g ↦ Quantum.unitary (g.operator n env) s) state := by
  induction code generalizing gates state with
  | nil => simp_all [interpretCode]
  | cons ins rest ih =>
    cases ins with
    | gate op guard =>
      cases guard
      · cases ht : rest.mapM unitaryGate with
        | none => simp [List.mapM_cons, unitaryGate, ht] at read
        | some tail =>
          simp [List.mapM_cons, unitaryGate, ht] at read
          subst gates
          simpa [interpretCode, interpretInstruction, instructionBranch, applyGuard_false, ← List.map_eq_flatMap,
            Quantum.unitary, Quantum.lift] using ih ht (Quantum.unitary (op.gate.operator n env) state)
      · simp [List.mapM_cons, unitaryGate] at read
    | measure | reset | barrier | latch => simp [List.mapM_cons, unitaryGate] at read

structure UnitarySource where
  bundle : Includes.Bundle
  root : Includes.UnitId
  stages : Dynamic.FrontendStages
  parsed : compileFrontend bundle root = .ok stages
  gates : List Normalized.Gate
  extracted : stages.expanded.code.mapM unitaryGate = some gates

def UnitarySource.signature (s : UnitarySource) := (s.stages.expanded.qubits, s.gates)

/-- Agreement of the expanded gates gives the original QASM observations on arbitrary inputs. -/
theorem scheduled_source {original scheduled : UnitarySource}
    (same : original.signature = scheduled.signature) (n : Nat) (env : String → ℝ)
    (before : Quantum.State n) :
    ∃ sourceEnv, Source.BundleExecutes n env original.bundle original.root (Observation.observe before)
      sourceEnv (Observation.observe (interpretCode n env scheduled.stages.expanded.code before)) := by
  have gates : original.gates = scheduled.gates := congrArg Prod.snd same
  rw [unitary_interpret scheduled.extracted, ← gates, ← unitary_interpret original.extracted]
  obtain ⟨resolved, analyzed, expanded⟩ := compileFrontend_parts original.parsed
  rw [Domain.analyzeProgram_erase analyzed] at expanded
  obtain ⟨sourceEnv, _, _, execution⟩ := expandProgram_source_executes n env expanded before
  exact ⟨sourceEnv, (Source.resolveIncludes_program_iff resolved _ _ _ _ _).mpr execution⟩

/-- Expand the actual original source and the gate list submitted to the scheduler separately. -/
def normalizedGates (text : String) (fragmentDefaults := false) : Except String UnitarySource := do
  let (b,r) ← sourceBundle text fragmentDefaults
  match parsed : compileFrontend b r with
  | .error msg => throw msg
  | .ok s =>
    match extracted : s.expanded.code.mapM unitaryGate with
    | none => throw "expected a unitary source"
    | some gates => return ⟨b,r,s,parsed,gates,extracted⟩

structure Hardware where
  module : Nat
  device : Device
  rules : Dynamic.RuleSet
  qubits : Nat
  bits : Nat
  deriving FromJson

abbrev LegalRun (h : Hardware) (pos : Placement) (tick : Nat) (code : List HardwareInstruction) :=
  Run h.device h.rules h.qubits h.bits pos tick code
    (finalPlacement h.device pos code) (finalTime h.device tick code)

/-- Replay the archived instructions against QCCDCert's calibrated dynamic step relation. -/
def checkRun (h : Hardware) (pos : Placement) (tick : Nat) (code : List HardwareInstruction) :
    Except String (PLift (LegalRun h pos tick code)) := do
  match code with
  | [] => return ⟨.nil ..⟩
  | ins :: tail =>
    if legal : Legal h.device h.rules h.qubits h.bits pos tick ins then
      let ⟨rest⟩ ← checkRun h (Dynamic.nextPlacement h.device pos ins)
        (tick + Dynamic.instructionDuration h.device ins) tail
      return ⟨.cons legal rest⟩
    else throw s!"illegal device instruction on module {h.module} at tick {tick}"

structure VerifiedModule (h : Hardware) (ep : HardwareExecution) : Prop where
  device : DeviceWellFormed h.device
  initial : InitialLegal h.device h.rules h.qubits ep.initial
  run : LegalRun h ep.initial 0 ep.instructions

structure Checked (h : Hardware) (ep : HardwareExecution)
    (bundle : Includes.Bundle) (root : Includes.UnitId) where
  stages : Dynamic.FrontendStages
  parsed : compileFrontend bundle root = .ok stages
  qubits : stages.expanded.qubits = h.qubits
  bits : stages.expanded.bits = h.bits
  moduleProof : VerifiedModule h ep
  selected : hardwareProject ep.instructions = (selectProgram stages.expanded).code

/-- A checked raw device program realizes the observable branches of its source bundle. -/
theorem hardware_source {h ep bundle root} (v : Checked h ep bundle root) (env : String → ℝ)
    (before : Quantum.State h.qubits) :
    ∃ sourceEnv, Source.BundleExecutes h.qubits env bundle root (Observation.observe before)
      sourceEnv (Observation.observe
        (interpretHardwareCode h.device h.qubits env ep.instructions before)) := by
  rw [v.moduleProof.run.quantum_refines, v.selected]
  have valid := (compileFrontend_wellFormed v.parsed).2.2.2
  have sel := selectCode_correct h.qubits h.bits env v.stages.expanded.code
    (by simpa only [← v.qubits, ← v.bits] using valid) before
  rw [show (selectProgram v.stages.expanded).code =
    v.stages.expanded.code.flatMap selectInstruction from rfl, sel]
  obtain ⟨resolved, analyzed, expanded⟩ := compileFrontend_parts v.parsed
  rw [Domain.analyzeProgram_erase analyzed] at expanded
  obtain ⟨sourceEnv, _, _, execution⟩ :=
    expandProgram_source_executes h.qubits env expanded before
  exact ⟨sourceEnv, (Source.resolveIncludes_program_iff resolved _ _ _ _ _).mpr execution⟩

/-- The selected quantum operations have their source action with any number of extra
reference ions. The larger register does not change the physical device capacity. -/
theorem reference_refinement {h ep bundle root} (v : Checked h ep bundle root) (extra : Nat)
    (env : String → ℝ) (before : Quantum.State (h.qubits + extra)) :
    interpretPulseCode _ env (hardwareProject ep.instructions) before =
      interpretCode _ env v.stages.expanded.code before := by
  rw [v.selected]
  apply selectCode_correct _ h.bits
  intro i hi
  apply instruction_operandsValid_mono (v.qubits.trans_le (Nat.le_add_right _ _)) v.bits.le
  exact (compileFrontend_wellFormed v.parsed).2.2.2 _ hi

def individual : HardwareInstruction → Bool
  | .broadcast .. => false
  | _ => true

private theorem individual_project (d : Device) (n : Nat) (env : String → ℝ)
    (raw : HardwareInstruction) (ok : individual raw = true) (state : Quantum.State n) :
    interpretHardwareInstruction d n env raw state =
      interpretPulseCode n env raw.project state := by
  rw [interpretPulseCode_branches]
  apply congrArg (fun effect ↦ state.flatMap effect)
  funext branch
  cases raw with
  | broadcast => cases ok
  | idle | transport | latch => rfl
  | barrier _ g | pulse _ g _ | readout _ _ _ g _ | pump _ _ g _ =>
    cases branch with
    | mk classical latched quantum =>
      cases g <;> cases latched <;>
        simp [interpretHardwareBranch, realize, HardwareInstruction.isGuarded, activeHardwareBranch,
          HardwareInstruction.project, interpretPulseCode, interpretPulseInstruction, pulseBranch,
          applyGuard, Quantum.lift]

private theorem individual_code (d : Device) (n : Nat) (env : String → ℝ)
    (code : List HardwareInstruction) (ok : code.all individual = true) (state : Quantum.State n) :
    interpretHardwareCode d n env code state = interpretPulseCode n env (hardwareProject code) state := by
  induction code generalizing state with
  | nil => rfl
  | cons i rest ih =>
    obtain ⟨first, tail⟩ := Bool.and_eq_true_iff.mp ok
    rw [interpretHardwareCode, ih tail, individual_project _ _ _ _ first]
    exact (interpretPulseCode_append ..).symm

/-- Scalar-addressed hardware programs, including transport, measurement and reset, implement
the original QASM on any larger density register holding entangled references. -/
theorem hardware_with_references {h ep bundle root} (v : Checked h ep bundle root)
    (scalar : ep.instructions.all individual = true) (extra : Nat) (env : String → ℝ)
    (before : Quantum.State (h.qubits + extra)) :
    ∃ sourceEnv, Source.BundleExecutes (h.qubits + extra) env bundle root
      (Observation.observe before) sourceEnv (Observation.observe
        (interpretHardwareCode h.device _ env ep.instructions before)) := by
  rw [individual_code _ _ _ _ scalar, reference_refinement v]
  obtain ⟨resolved, analyzed, expanded⟩ := compileFrontend_parts v.parsed
  rw [Domain.analyzeProgram_erase analyzed] at expanded
  obtain ⟨sourceEnv, _, _, execution⟩ :=
    expandProgram_source_executes (h.qubits + extra) env expanded before
  exact ⟨sourceEnv, (Source.resolveIncludes_program_iff resolved _ _ _ _ _).mpr execution⟩

/-- External actions can inspect and change both the joint density register and their own
memory after any raw instruction. A cut inside a selected gate retains its exact pulse prefix. -/
theorem hardware_at_cuts {h ep b r} (v : Checked h ep b r)
    (scalar : ep.instructions.all individual = true) (extra : Nat) (env : String → ℝ)
    (act : E → M × Quantum.State (h.qubits + extra) → M × Quantum.State (h.qubits + extra))
    (cuts : List (Nat × E)) (initial : M × Quantum.State (h.qubits + extra)) :
    Interleaving.run (interpretHardwareCode h.device _ env) act cuts ep.instructions initial =
      Interleaving.run (interpretPulseCode _ env) act
        (Interleaving.projectCuts HardwareInstruction.project cuts ep.instructions)
        (selectProgram v.stages.expanded).code initial := by
  rw [← v.selected]
  exact Interleaving.run_project _ (fun i ↦ individual i = true) _ _
    (fun code good ↦ individual_code _ _ _ code (List.all_eq_true.mpr good))
    act cuts _ (List.all_eq_true.mp scalar) initial

/-- Whole source instructions and fragments of interrupted instructions may be interleaved
with the same external actions when the checked cuts identify the same selected pulse offsets. -/
theorem hardware_source_at_cuts {h ep b r} (v : Checked h ep b r)
    (scalar : ep.instructions.all individual = true) (extra : Nat) (env : String → ℝ)
    (split : Dynamic.Instruction → Bool) (rawCuts sourceCuts : List (Nat × E))
    (aligned : Interleaving.projectCuts HardwareInstruction.project rawCuts ep.instructions =
      Interleaving.projectCuts Interleaving.Piece.word sourceCuts
        (v.stages.expanded.code.flatMap (Interleaving.pieces split)))
    (act : E → M × Quantum.State (h.qubits + extra) → M × Quantum.State (h.qubits + extra))
    (initial : M × Quantum.State (h.qubits + extra)) :
    Interleaving.run (interpretHardwareCode h.device _ env) act rawCuts ep.instructions initial =
      Interleaving.run (Interleaving.execute _ env) act sourceCuts
        (v.stages.expanded.code.flatMap (Interleaving.pieces split)) initial := by
  rw [hardware_at_cuts v scalar, aligned]
  have good : ∀ i ∈ v.stages.expanded.code, i.OperandsValid (h.qubits + extra) h.bits :=
    fun i hi ↦ instruction_operandsValid_mono (v.qubits.trans_le (Nat.le_add_right _ _))
      v.bits.le ((compileFrontend_wellFormed v.parsed).2.2.2 i hi)
  have refine := Interleaving.run_project Interleaving.Piece.word
    (Interleaving.Piece.Valid (h.qubits + extra) h.bits) _ _
    (Interleaving.execute_project _ _ env) act sourceCuts _ (Interleaving.pieces_valid split good) initial
  rw [Interleaving.pieces_word] at refine
  exact refine.symm

def checkSource {h ep} (physical : VerifiedModule h ep) (bundle : Includes.Bundle)
    (root : Includes.UnitId) : Except String (Checked h ep bundle root) := do
  let stages ← match p : compileFrontend bundle root with
    | .ok s => pure (⟨s,p⟩ : {s // compileFrontend bundle root = .ok s})
    | .error msg => throw msg
  if hq : stages.val.expanded.qubits = h.qubits then
    if hb : stages.val.expanded.bits = h.bits then
      if same : hardwareProject ep.instructions = (selectProgram stages.val.expanded).code then
        return ⟨stages.val, stages.property, hq, hb, physical, same⟩
      else throw "raw hardware projection differs from selected source operations"
    else throw "endpoint classical register mismatch"
  else throw "endpoint quantum register mismatch"

/-- Preserve every complete normalized instruction except those straddling an external action. -/
private def interrupted (code : List Dynamic.Instruction) (cuts : List (Nat × E)) :=
  Id.run do
    let mut points := #[]
    let mut total := 0
    for (width,_) in cuts do
      total := total + width
      points := points.push total
    let mut start := 0
    let mut split := #[]
    for i in code do
      let finish := start + (selectInstruction i).length
      if points.any (fun p ↦ start < p && p < finish) then split := split.push i
      start := finish
    return split

private def prefixPieces : Nat → List Interleaving.Piece → Nat
  | 0, _ | _, [] => 0
  | n+1, p :: rest =>
    let width := p.word.length
    if width ≤ n+1 then 1 + prefixPieces (n+1-width) rest else 0

private def sourceBoundaries : List (Nat × E) → List Interleaving.Piece → List (Nat × E)
  | [], _ => []
  | (n,e) :: rest, code =>
    let k := prefixPieces n code
    (k,e) :: sourceBoundaries rest (code.drop k)

def checkBoundaries {h ep b r} (v : Checked h ep b r)
    (scalar : ep.instructions.all individual = true) (rawCuts : List (Nat × EndpointClock.Hook)) :
    Except String Json := do
  let pulses := Interleaving.projectCuts HardwareInstruction.project rawCuts ep.instructions
  let code := v.stages.expanded.code
  let split := interrupted code pulses
  let mixed := code.flatMap (Interleaving.pieces split.contains)
  let boundaries := sourceBoundaries pulses mixed
  if aligned : pulses = Interleaving.projectCuts Interleaving.Piece.word boundaries mixed then
    have _applies (M : Type) (extra : Nat) (env : String → ℝ)
        (act : EndpointClock.Hook → M × Quantum.State (h.qubits + extra) →
          M × Quantum.State (h.qubits + extra)) :=
      hardware_source_at_cuts v scalar extra env split.contains rawCuts boundaries aligned act
    let rows := (rawCuts.zip (pulses.zip boundaries)).map fun ((raw,h),((p,_),(s,_))) ↦
      Json.mkObj [("event",toJson h),("raw",toJson raw),("pulses",toJson p),("pieces",toJson s)]
    let program := mixed.map fun p ↦ match p with
      | .source i => Json.mkObj [("source",toJson i)]
      | .pulse i => Json.mkObj [("pulse",toJson i)]
    return Json.mkObj [("module",toJson h.module),("sourceInstructions",toJson code.length),
      ("interruptedInstructions",toJson split.size),("events",toJson rows),("program",toJson program)]
  else throw "network boundary crosses an unsplit source instruction"

def verifyFile (j : Json) : Except String Json := do
  let run ← j.getObjVal? "circuit"
  let machine ← run.getObjValAs? Circuit.Machine "machine"
  let gates ← run.getObjValAs? (List Circuit.Gate) "sourceGates"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let _ ← show Except String (PLift (Circuit.accept machine gates jobs = true)) from do
    if ok : Circuit.accept machine gates jobs = true then
      have _ := Circuit.compile_correct ok
      return ⟨ok⟩
    else throw "invalid circuit schedule"
  let original ← run.getObjValAs? String "source"
  let canonical := EndpointProjection.program machine.homes.length 0
    (gates.flatMap fun g ↦ EndpointProjection.statements g g.wires)
  let named ← normalizedGates canonical
  let supplied ← normalizedGates original true
  let _ ← show Except String (PLift (supplied.signature = named.signature)) from do
    if same : supplied.signature = named.signature then
      have _ := scheduled_source same
      return ⟨same⟩
    else throw "logical schedule gates differ from parsed source QASM"
  let expected := EndpointProjection.modules machine jobs
  for job in (← run.getObjValAs? (List Json) "jobs") do
    let prep ← job.getObjVal? "prep"
    if prep != Json.null then
      let attempts ← prep.getObjValAs? (List Json) "attempts"
      let some accepted := attempts.getLast? | throw "missing factory acceptance"
      let [a,b] ← accepted.getObjValAs? (List Int) "signs" | throw "expected two herald signs"
      unless a.natAbs == 1 && b.natAbs == 1 && (a != b) == (← job.getObjValAs? Bool "negative") do
        throw "wrong accepted Bell sign"
  let items ← j.getObjValAs? (List Json) "endpoints"
  let clock ← match j.getObjVal? "clock" with
    | .error _ => pure none
    | .ok data => some <$> (fromJson? data >>= EndpointClock.timeline)
  let mut interactions := #[]
  let mut modules := #[]
  let mut count := 0
  let mut whole := false
  let mut withReferences := #[]
  for item in items do
    let h ← item.getObjValAs? Hardware "hardware"
    unless !modules.contains h.module do throw "duplicate endpoint"
    let ep ← item.getObjValAs? HardwareExecution "execution"
    let projection := EndpointProjection.endpoint machine jobs h.module
    unless (← item.getObjValAs? String "source") == projection do
      throw "endpoint QASM differs from scheduled gates and Bell protocol"
    let (bundle,root) ← sourceBundle projection
    let physical ← show Except String (PLift (VerifiedModule h ep)) from do
      if hd : DeviceWellFormed h.device then
        if hi : InitialLegal h.device h.rules h.qubits ep.initial then
          let ⟨legal⟩ ← checkRun h ep.initial 0 ep.instructions
          return ⟨⟨hd, hi, legal⟩⟩
        else throw "invalid endpoint initial placement"
      else throw "invalid endpoint device or calibration"
    let v ← checkSource physical.down bundle root
    have _ := hardware_source v
    have _ := reference_refinement v
    if scalar : ep.instructions.all individual = true then
      have _ := hardware_with_references v scalar
      withReferences := withReferences.push h.module
      if let some timeline := clock then
        let origins := v.stages.resolved.entries.zipIdx.filterMap fun (e,k) ↦
          match e.statement with
          | .operation _ => some k
          | _ => none
        let commands := EndpointProjection.commands machine jobs h.module
        unless commands.length == origins.length do throw "incomplete endpoint statement provenance"
        let cuts ← EndpointClock.cuts machine jobs h.module ep.instructions
          (Std.HashMap.ofList (origins.zip commands)) timeline
        interactions := interactions.push (← checkBoundaries v scalar cuts)
    else if clock.isSome then throw "network boundary replay requires scalar-addressed instructions"
    count := count + (hardwareProject ep.instructions).length
    modules := modules.push h.module
    if items.length == 1 then
      if let .ok (b,r) := sourceBundle original true then
        if let .ok full := checkSource physical.down b r then
          have _ := hardware_source full
          whole := true
  unless modules.toList.mergeSort == expected do throw "incomplete endpoint set"
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.EndpointSemantics.hardware_source"),
    ("interleavingTheorem",toJson "QCCD.Distributed.EndpointSemantics.hardware_source_at_cuts"),
    ("interactions", toJson interactions),
    ("references",toJson "QCCD.Distributed.EndpointSemantics.reference_refinement"),
    ("scalarModules",toJson withReferences),
    ("parsedSource",toJson true),("logicalTheorem",toJson "QCCD.Distributed.Circuit.compile_correct"),
    ("scalarTheorem",toJson "QCCD.Distributed.EndpointSemantics.hardware_with_references"),
    ("modules",toJson modules),("projectedInstructions",toJson count),("wholeSource",toJson whole)]

end QCCD.Distributed.EndpointSemantics

open Lean QCCD.Distributed.EndpointSemantics in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ENDPOINT_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
