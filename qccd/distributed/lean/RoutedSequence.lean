import NativeSequence

/-! Verify a complete routed source before linking its relay operations across native blocks. -/
namespace QCCD.Distributed.RoutedSequence

open Lean QCCD.Native.Quantum QCCD.Dynamic
open NetworkCircuit NetworkSemantics NativeSequence

/-- The complete signed instrument restores arbitrary relay inputs, including their references. -/
theorem retimed_original_channel {d p} (bs : List (Bank d p)) (t : Bridge.Translation)
    (matched : gateList bs = t.lowered.gates) (fits : t.lowered.stages.expanded.qubits ≤ p)
    (sign : Heralds) (service : Service) (extra : Nat) (env : String → ℝ)
    (initial : Quantum.Branch (p+extra)) (clean : Clean d p initial.quantum) :
    ((paths sign service [] bs).flatMap fun x ↦
      (x.raw.foldl (Native.act extra env) [initial]).map Quantum.Branch.quantum).sum =
      ideal env t.original.gates initial.quantum := by
  rw [retimed_source_channel bs t.lowered matched sign service extra env initial clean,
      ← Bridge.routed_source t (p+extra) (by omega) env initial.quantum]

/-- The complete instrument, summed over readouts, implements the requested source channel. -/
def Implements {d p} (bs : List (Bank d p)) (source : EndpointSemantics.UnitarySource) : Prop :=
  ∀ (sign : Heralds) (service : Service) (extra : Nat) (env : String → ℝ)
    (initial : Quantum.Branch (p+extra)), Clean d p initial.quantum →
    ((paths sign service [] bs).flatMap fun x ↦
      (x.raw.foldl (Native.act extra env) [initial]).map Quantum.Branch.quantum).sum =
    ideal env source.gates initial.quantum

structure Program (source : EndpointSemantics.UnitarySource) where
  data : Nat
  physical : Nat
  blocks : List (Bank data physical)
  correct : Implements blocks source
  report : Json

open private ideal_order from NetworkCircuit in
/-- Native feedback may issue independent hops in a different order after bridge lowering. -/
theorem ordered_relay_channel {d p} (bs : List (Bank d p)) (t : Bridge.Translation)
    (issued : EndpointSemantics.UnitarySource) (matched : gateList bs = issued.gates)
    (order : TimeOrder.Commutes NetworkCircuit.Independent t.lowered.gates issued.gates)
    (fits : t.lowered.stages.expanded.qubits ≤ p) : Implements bs t.original := by
  intro sign service extra env initial clean
  rw [retimed_source_channel bs issued matched sign service extra env initial clean,
      ← ideal_order env order initial.quantum,
      ← Bridge.routed_source t (p+extra) (by omega) env initial.quantum]

private def linkBridge (t : Bridge.Translation) (j : Json) : Except String (Program t.original) := do
  let info := (Bridge.report t).setObjVal! "theorem" (toJson (toString ``Bridge.routed_source))
  let report := fun (native : Json) (name : Name) ↦ do
    return (((native.setObjVal! "sourceRouting" info).setObjVal! "sourceDataQubits"
      (toJson t.original.stages.expanded.qubits)).setObjVal! "nativeTheorem"
      (← native.getObjVal? "theorem")).setObjVal! "theorem" (toJson (toString name))
  if (j.getObjVal? "sourceOrder").isOk then
    let orderInput ← (← j.getObjVal? "sourceOrder").getObjVal? "source"
    unless orderInput == (← (← j.getObjVal? "routedProgram").getObjVal? "source") do
      throw "gate order belongs to a different relay lowering"
    let issued ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "issuedSource") true
    unless issued.stages.expanded.qubits == t.lowered.stages.expanded.qubits do
      throw "issued relay program changed the register width"
    let some ⟨order⟩ := NetworkProtocol.reorderWith NetworkCircuit.Independent
        t.lowered.gates issued.gates | throw "issued relay program changes a wire dependency"
    let linked ← NativeSequence.link issued j
    if fits : t.lowered.stages.expanded.qubits ≤ linked.physical then
      return ⟨_, _, linked.blocks, ordered_relay_channel _ t issued linked.matchesSource order fits,
        ← report linked.report ``ordered_relay_channel⟩
  else
    let linked ← NativeSequence.link t.lowered j
    if fits : t.lowered.stages.expanded.qubits ≤ linked.physical then
      return ⟨_, _, linked.blocks, retimed_original_channel _ t linked.matchesSource fits,
        ← report linked.report ``retimed_original_channel⟩
  throw "incompatible routed register and native channel"

def linkOriginal (source : EndpointSemantics.UnitarySource) (j : Json) :
    Except String (Program source) := do
  if !(j.getObjVal? "routedProgram").isOk then
    let native ← NativeSequence.link source j
    return ⟨_, _, native.blocks, retimed_source_channel _ _ native.matchesSource, native.report⟩
  let route ← j.getObjVal? "routedProgram"
  let input ← j.getObjValAs? String "source"
  unless (← (← route.getObjVal? "routing").getObjValAs? String "source") == input do
    throw "bridge certificate belongs to another input circuit"
  let t ← Bridge.translation route
  unless source.stages.expanded.qubits == t.original.stages.expanded.qubits do
    throw "routed source has a different input register"
  if original : t.original.gates = source.gates then
    let linked ← linkBridge t j
    let correct : Implements linked.blocks source := by
      intro sign service extra env initial clean
      rw [← original]
      exact linked.correct sign service extra env initial clean
    return ⟨_, _, linked.blocks, correct, linked.report⟩
  throw "routed gates differ from the requested source"

def verifyFile (j : Json) : Except String Json := do
  let _ ← j.getObjVal? "routedProgram"
  let source ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  return (← linkOriginal source j).report

end QCCD.Distributed.RoutedSequence

open Lean QCCD.Distributed.RoutedSequence in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ROUTED_SEQUENCE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
