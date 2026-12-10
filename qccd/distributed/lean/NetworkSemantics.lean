import EndpointSemantics
import NetworkCircuit

/-! Compare an interleaving of actual module operators on one register to a program of
globally addressed source gates, pulse fragments, and herald/readout events. -/
namespace QCCD.Distributed.NetworkSemantics

open Lean QCCD.Dynamic QCCD.OpenQASM QCCD.Native.Quantum NetworkCoordinates

inductive Packet (n bits : Nat) where
  | source (i : Dynamic.Instruction) (valid : i.OperandsValid n bits)
  | atom (a : Atom)

def Packet.word {n b} : Packet n b → List Atom
  | .source i _ => (selectInstruction i).map Atom.pulse
  | .atom a => [a]

noncomputable def Packet.act {n b} (extra : Nat) (env : String → ℝ) :
    Quantum.State (n+extra) → Packet n b → Quantum.State (n+extra)
  | s, .source i _ => interpretInstruction _ env i s
  | s, .atom a => Atom.act _ env s a

private theorem pulseFold {n} (env : String → ℝ) (ps : List PulseInstruction) (s : Quantum.State n) :
    (ps.map Atom.pulse).foldl (Atom.act n env) s = interpretPulseCode n env ps s := by
  induction ps generalizing s with
  | nil => rfl
  | cons p rest ih => exact ih _

private theorem packetFold {n b} (extra : Nat) (env : String → ℝ) (ps : List (Packet n b))
    (s : Quantum.State (n+extra)) :
    (ps.flatMap Packet.word).foldl (Atom.act _ env) s = ps.foldl (Packet.act extra env) s := by
  induction ps generalizing s with
  | nil => rfl
  | cons p tail ih =>
    simp only [List.flatMap_cons, List.foldl_append, List.foldl_cons, ih]
    cases p with
    | atom => rfl
    | source i valid =>
      rw [Packet.word, pulseFold, selectInstruction_correct _ b env i
        (instruction_operandsValid_mono (Nat.le_add_right n extra) (Nat.le_refl b) valid)]
      rfl

/-- No interchange of concurrent operations is assumed. Every selected word in the proposed
source program must expand to precisely the clock-ordered physical effects, including hooks. -/
theorem chronological_refinement {n b} (raw : List (Native n)) (program : List (Packet n b))
    (matched : raw.map Native.atom = program.flatMap Packet.word) (extra : Nat)
    (env : String → ℝ) (s : Quantum.State (n+extra)) :
    raw.foldl (Native.act extra env) s = program.foldl (Packet.act extra env) s := by
  rw [← packetFold, ← matched, List.foldl_map]
  congr 1
  funext state i
  exact native_atom extra env i state

private def renameSource (qs bs : List Nat) : Dynamic.Instruction → Dynamic.Instruction
  | .gate op g => .gate {op with gate := match op.gate with
      | .u θ φ lam i => .u θ φ lam (addr qs i)
      | .cx c t => .cx (addr qs c) (addr qs t)} g
  | .measure o i b g => .measure o (addr qs i) (addr bs b) g
  | .reset o i g => .reset o (addr qs i) g
  | .barrier k g => .barrier {k with operands := k.operands.map (addr qs)} g
  | .latch o bits v => .latch o (bits.map (addr bs)) v

private instance (n b : Nat) (i : Dynamic.Instruction) : Decidable (i.OperandsValid n b) := by
  cases i with
  | gate op g => cases op with | mk _ gate => cases gate <;> unfold Dynamic.Instruction.OperandsValid Normalized.Gate.OperandsValid <;> infer_instance
  | measure | reset | barrier | latch => unfold Dynamic.Instruction.OperandsValid; infer_instance

private structure Lane (n : Nat) where
  coords : Coordinates n
  raw : Array HardwareInstruction
  source : List (Option Dynamic.Instruction × PulseInstruction)

private def readLane (n : Nat) (qs bs : List Nat) (item : Json) : Except String (Lane n) := do
  let device ← item.getObjValAs? EndpointSemantics.Hardware "hardware"
  unless qs.length == device.qubits && bs.length == device.bits do throw "endpoint register width mismatch"
  let ep ← item.getObjValAs? HardwareExecution "execution"
  let (bundle,root) ← EndpointSemantics.sourceBundle (← item.getObjValAs? String "source")
  let parsed ← compileFrontend bundle root
  let code := parsed.expanded.code.flatMap fun i ↦
    (selectInstruction i).zipIdx.map fun (p,k) ↦
      (if k == 0 then some (renameSource qs bs i) else none, p)
  if hd : qs.Nodup then
    if hb : ∀ x ∈ qs, x < n then
      return ⟨⟨qs,bs,hd,hb⟩,ep.instructions.toArray,code⟩
  throw "non-injective or out-of-bounds endpoint layout"

private structure Entry (n : Nat) where
  job : Nat
  op : Native n
  candidate : Option Dynamic.Instruction := none

/-- A full word can be replaced only where it is contiguous on the joint timeline. -/
private def packets {n} (bits : Nat) (stream : List (Entry n)) : List (Packet n bits) := Id.run do
  let mut rest := stream
  let mut result := #[]
  for _ in stream do
    let head :: tail := rest | break
    rest := tail
    if let some i := head.candidate then
      if valid : i.OperandsValid n bits then
        let word := (selectInstruction i).map Atom.pulse
        let next := ((head :: tail).take word.length).map (·.op.atom)
        if !word.isEmpty && next == word then
          result := result.push (.source i valid)
          rest := tail.drop (word.length - 1)
          continue
    result := result.push (.atom head.op.atom)
  return result.toList

private structure ClockHook where
  kind : String
  job : Nat
  ion : Nat
  order : Nat
  value : Option Bool
  deriving FromJson

private def packetJson {n b} : Packet n b → Json
  | .source i _ => Json.mkObj [("source",toJson i)]
  | .atom (.pulse p) => Json.mkObj [("pulse",toJson p)]
  | .atom (.network e) => Json.mkObj [("network",toJson e)]

def checkedFile (j : Json) : Except String NetworkCircuit.Certificate := do
  let endpoint ← EndpointSemantics.verifyFile j
  let clock ← EndpointClock.timeline (← j.getObjValAs? EndpointClock.Clock "clock")
  let run ← j.getObjVal? "circuit"
  let m ← run.getObjValAs? Circuit.Machine "machine"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let owners := EndpointProjection.modules m jobs
  let slots := owners.flatMap fun owner ↦ (EndpointProjection.usedSlots m jobs owner).map (owner,·)
  let n := m.homes.length + slots.length
  let detectorCount := slots.length
  let message (id : Nat) (second : Bool) := detectorCount + 2*id + second.toNat
  let mut lanes : Std.HashMap Nat (Lane n) := ∅
  let mut allIons := #[]
  let mut allBits := #[]
  for item in (← j.getObjValAs? (List Json) "endpoints") do
    let owner ← (← item.getObjVal? "hardware").getObjValAs? Nat "module"
    let residents := (List.range m.homes.length).filter fun i ↦ m.homes[i]? == some owner
    let bs := (EndpointProjection.usedSlots m jobs owner).map fun slot ↦ slots.idxOf (owner,slot)
    let qs := residents ++ bs.map (m.homes.length + ·)
    lanes := lanes.insert owner (← readLane n qs bs item)
    allIons := allIons ++ qs.toArray
    allBits := allBits ++ bs.toArray
  unless allIons.toList.Nodup && allBits.toList.Nodup && allBits.all (· < detectorCount) do
    throw "module registers overlap"
  let mut hooks : Std.HashMap Nat (List (Nat × ClockHook)) := ∅
  for lane in (← endpoint.getObjValAs? (List Json) "interactions") do
    let owner ← lane.getObjValAs? Nat "module"
    for boundary in (← lane.getObjValAs? (List Json) "events") do
      let h ← boundary.getObjValAs? ClockHook "event"
      hooks := hooks.insert h.order ((owner,h) :: hooks.getD h.order [])
  let mut stream : Array (Entry n) := #[]
  for ((e,_),order) in clock.zipIdx do
    if let some owner := e.module then
      let some lane := lanes[owner]? | throw "clock names unknown module"
      unless ["cool","init"].contains e.kind do
        let some idx := e.instruction | throw "missing native instruction"
        let some raw := lane.raw[idx-1]? | throw "missing native program entry"
        let mut remaining := lane.source
        for p in raw.project do
          let (candidate,expected) :: tail := remaining | throw "extra native effect"
          unless p == expected do throw "clock pulse differs from endpoint source"
          if ok : scalarValid lane.coords.ions lane.coords.bits p then
            let some id := e.job | throw "native effect has no source job"
            stream := stream.push ⟨id,.pulse lane.coords p ok,candidate⟩
          else throw "unsupported shared-register effect"
          remaining := tail
        lanes := lanes.insert owner {lane with source := remaining}
    let hs := hooks.getD order []
    if hs.isEmpty then
      unless !EndpointClock.network e.kind do throw "network event has no endpoint"
      continue
    let some id := e.job | throw "interaction lacks a job"
    let some job := jobs[id]? | throw "interaction has no scheduled job"
    let [c,t] := job.gate.wires | throw "interaction requires two wires"
    let some a := m.homes[c]? | throw "missing control"
    let some b := m.homes[t]? | throw "missing target"
    let one (owner : Nat) := hs.find? (fun x ↦ x.1 == owner)
    let ion (owner : Nat) (h : ClockHook) : Except String Nat := do
      let some lane := lanes[owner]? | throw "missing endpoint"
      let some q := lane.coords.ions[h.ion]? | throw "missing network ion"
      return q
    let action ← show Except String Interaction from do
      if e.kind == "factory" then
        let some (_,ha) := one a | throw "missing control half"
        let some (_,hb) := one b | throw "missing target half"
        unless a != b && hs.length == 2 && hs.all (fun x ↦ x.2.kind == "pair" &&
          x.2.job == id && x.2.value == some job.negative) do throw "wrong factory output"
        let left ← ion a ha
        let right ← ion b hb
        if bound : left < n ∧ right < n ∧ left ≠ right then
          have _ := NetworkFactory.accepted_joint (n := n) ⟨left,bound.1⟩ ⟨right,bound.2.1⟩
            (fun eq ↦ bound.2.2 (congrArg Fin.val eq))
          return .pair id left right job.negative
        throw "factory requires two distinct work ions in the shared register"
      let [(owner,h)] := hs | throw "ambiguous network interaction"
      unless h.job == id do throw "wrong job for clock hook"
      if h.kind == "return" then return .release id (← ion owner h)
      let some v := h.value | throw "missing measurement outcome"
      if h.kind == "read" then
        let some lane := lanes[owner]? | throw "missing detector lane"
        let some idx := e.instruction | throw "missing detector index"
        let some (.readout _ _ bit false _) := lane.raw[idx-1]? | throw "missing scalar detector"
        let some detector := lane.coords.bits[bit]? | throw "missing detector address"
        return .observe id detector (message id (owner == b)) v
      unless h.kind == "m1" || h.kind == "m2" do throw "unknown network interaction"
      return .deliver id (message id (h.kind == "m2")) v
    stream := stream.push ⟨id,.network action,none⟩
  unless lanes.toList.all (fun (_,l) ↦ l.source.isEmpty) do throw "unissued endpoint source suffix"
  let raw := stream.toList.map Entry.op
  let program := packets (detectorCount + 2*jobs.length) stream.toList
  if matched : raw.map Native.atom = program.flatMap Packet.word then
    have _ := chronological_refinement raw program matched
    let cert ← NetworkCircuit.verify (stream.toList.map fun x ↦ (x.job,x.op)) m jobs slots
      (← run.getObjValAs? String "source")
    let report := Json.mkObj [("theorem",toJson "QCCD.Distributed.NetworkSemantics.chronological_refinement"),
      ("factoryTheorem",toJson "QCCD.Distributed.NetworkFactory.accepted_joint"),
      ("instrument",cert.report),
      ("qubits",toJson n),("detectors",toJson detectorCount),("effects",toJson raw.length),
      ("program",toJson (program.map packetJson))]
    return {cert with report}
  throw "shared-register source program differs from chronological native effects"

def verifyFile (j : Json) : Except String Json := return (← checkedFile j).report

end QCCD.Distributed.NetworkSemantics

open Lean QCCD.Distributed.NetworkSemantics in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NETWORK_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
