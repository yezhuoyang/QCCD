import RetimedInstrument
import NetworkRetiming
import NetworkBatch
import Bridge

/-! Bind each native instrument to the actual issue rows, then quantify over all service times
before summing the complete readout family. -/
namespace QCCD.Distributed.RetimedChannel

open Lean Dynamic NetworkCircuit NetworkSemantics RetimedInstrument

/-- Native instructions act at issue. Network events act at completion. -/
def effectTimes (calendar : SymbolicClock.Calendar NetworkRetiming.Resource) :
    List NetworkRetiming.Row → List SymbolicClock.Time
  | [] => []
  | r :: rs =>
    let (t,next) := SymbolicClock.tick calendar r.command
    (if EndpointClock.network r.node.kind then t.advance r.command.base.duration r.command.factory
      else t) :: effectTimes next rs

theorem effectTimes_exact (rows : List NetworkRetiming.Row) {d a s}
    (h : SymbolicClock.Agrees d a s) :
    (effectTimes a rows).map (SymbolicClock.Time.eval d) =
      rows.zipWith (fun r (e,t) ↦ if EndpointClock.network r.node.kind then t + e.duration else t)
        (Parallel.run s (NetworkRetiming.events d rows)) := by
  induction rows generalizing a s with
  | nil => rfl
  | cons r rs ih =>
    simp only [effectTimes, List.map_cons, NetworkRetiming.events, Parallel.run, List.zipWith_cons_cons]
    congr 1
    · split <;> simp_all [SymbolicClock.Time.advance_eval, (SymbolicClock.tick_eval h r.command).1,
        RetryClock.timed]
    · exact ih (SymbolicClock.tick_eval h r.command).2

private structure Mark where
  atom : Atom
  job : Nat
  time : SymbolicClock.Time
  tie : Nat

/-- Resolve network commands from the selected gate, its physical slots and its signed readouts. -/
private def networkEffect (machine : Circuit.Machine) (jobs : Array Circuit.Job)
    (slots : List (Nat × Nat)) (e : EndpointClock.Event) (id : Nat) : Except String Atom := do
  let some job := jobs[id]? | throw "missing remote gate"
  let [c,t] := job.gate.wires | throw "remote gate lacks a control and a target"
  let some left := machine.homes[c]? | throw "unknown control module"
  let some right := machine.homes[t]? | throw "unknown target module"
  let some prep := job.prep | throw "network event has no pair request"
  let a := slots.idxOf (left,prep.slots.1)
  let b := slots.idxOf (right,prep.slots.2)
  unless a < slots.length && b < slots.length do throw "unbound Bell slot"
  let msg := slots.length + 2*id
  let data := machine.homes.length
  match e.kind with
  | "factory" => return .network (.pair id (data+a) (data+b) job.negative)
  | "m1" => return .network (.deliver id msg job.m1)
  | "m2" => return .network (.deliver id (msg+1) job.m2)
  | "measure" =>
    if e.module == some left then return .network (.observe id a msg job.m1)
    if e.module == some right then return .network (.observe id b (msg+1) job.m2)
    throw "measurement outside both remote endpoints"
  | "returned" =>
    if e.key == s!"returned/{id}/{left}" then return .network (.release id (data+a))
    if e.key == s!"returned/{id}/{right}" then return .network (.release id (data+b))
    throw "return outside both remote endpoints"
  | _ => throw "unsupported network event"
private def marks (j : Json) (c : EndpointClock.Clock) : Except String (List Mark) := do
  let rows ← NetworkRetiming.clockRows c
  let times := effectTimes ⟨fun _ ↦ SymbolicClock.zero,SymbolicClock.zero,SymbolicClock.zero⟩ rows
  let mut index : Std.HashMap String (SymbolicClock.Time × Nat) := ∅
  for ((r,t),i) in (rows.zip times).zipIdx do
    let delivered := EndpointClock.network r.node.kind
    let tie := (if delivered then 0 else rows.length) + i
    index := index.insert r.node.key (t,tie)
  let run ← j.getObjVal? "circuit"
  let m ← run.getObjValAs? Circuit.Machine "machine"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let slots := (EndpointProjection.modules m jobs).flatMap fun owner ↦
    (EndpointProjection.usedSlots m jobs owner).map (owner,·)
  let mut programs : Std.HashMap Nat (List Nat × List Nat × Array HardwareInstruction) := ∅
  for ep in (← j.getObjValAs? (List Json) "endpoints") do
    let id ← (← ep.getObjVal? "hardware").getObjValAs? Nat "module"
    let code ← ep.getObjValAs? HardwareExecution "execution"
    let residents := (List.range m.homes.length).filter fun q ↦ m.homes[q]? == some id
    let bs := (EndpointProjection.usedSlots m jobs id).map fun k ↦ slots.idxOf (id,k)
    programs := programs.insert id (residents ++ bs.map (m.homes.length + ·),bs,code.instructions.toArray)
  let mut result := #[]
  for (e,_) in (← EndpointClock.timeline c) do
    let some (time,tie) := index[e.key]? | throw "missing symbolic event stamp"
    let mut effects := #[]
    if let some owner := e.module then
      unless ["init","cool"].contains e.kind do
        let some pc := e.instruction | throw "missing native instruction index"
        let some (qs,bs,code) := programs[owner]? | throw "unknown native module"
        let some instr := code[pc-1]? | throw "native instruction index out of bounds"
        effects := instr.project.toArray.map fun p ↦ Atom.pulse (NetworkCoordinates.rename qs bs p)
    if EndpointClock.network e.kind || e.kind == "measure" then
      let some id := e.job | throw "missing network event owner"
      effects := effects.push (← networkEffect m jobs.toArray slots e id)
    unless effects.isEmpty do
      let some job := e.job | throw "native effect has no gate owner"
      result := result ++ effects.map (fun a ↦ (⟨a,job,time,tie⟩ : Mark))
  return result.toList

private def blocks {n} (ms : List Mark) (raw : List (Native n)) :
    Except String (List (Block n)) := do
  unless raw.length == ms.length do throw "clock does not cover each native atom exactly once"
  unless ms.map Mark.atom == raw.map Native.atom do
    throw "physical row, measured bit, Bell port or pulse differs from the certified native stream"
  let path ← NetworkReadout.decode {} (ms.map fun m ↦ (m.job,m.atom))
  let mut rest := ms.zip raw
  let mut result := #[]
  for (_,op) in path do
    let len := op.word.length
    let segment := rest.take len
    let some (m,_) := segment.head? | throw "empty native effect"
    unless segment.all (fun (k,_) ↦ k.tie == m.tie) do
      throw "detector observation detached from its hardware instruction"
    let ops := segment.map Prod.snd
    if matched : ops.map Native.atom = op.word then
      result := result.push ⟨m.time,m.tie,op,ops,matched⟩
    else throw "native event differs from its readout instrument"
    rest := rest.drop len
  unless rest.isEmpty do throw "unbound native effects"
  return result.toList

private theorem atoms_exact {n} {xs ys : List (Native n)}
    (h : xs.map Native.atom = ys.map Native.atom) (extra : Nat) (env : String → ℝ)
    (s : Quantum.State (n+extra)) :
    xs.foldl (Native.act extra env) s = ys.foldl (Native.act extra env) s := by
  have act : Native.act (n := n) extra env =
      fun state i ↦ Atom.act _ env state i.atom := funext fun state ↦ funext fun i ↦ native_atom ..
  rw [act, ← List.foldl_map, h, List.foldl_map]

structure Instrument (data physical remote : Nat) (gates : List OpenQASM.Normalized.Gate) where
  atClock : (Nat → Nat) → NetworkCircuit.Execution data physical remote gates

/-- Reinterpret the compiled native source proof on the whole family of QCCDCert clocks. -/
def liftClock {data physical remote gs} (nominal : NetworkCircuit.Execution data physical remote gs)
    (width : Nat) (xs : List (Block physical)) (safe : Stable width xs)
    (same : (xs.flatMap Block.native).map Native.atom = nominal.raw.map Native.atom) :
    Instrument data physical remote gs where
  atClock d := {
    raw := (TimeOrder.byStart (key width d) xs).flatMap Block.native
    quantum := by
      intro extra env b clean
      rw [all_durations safe d, atoms_exact same, nominal.quantum extra env b clean] }

/-- Each readout branch may encounter its own service durations. Marginalizing all private
readouts still gives the source channel, with an arbitrary entangled reference system. -/
theorem complete_channel {data physical remote gates}
    (runs : List (Instrument data physical remote gates × (Nat → Nat))) (full : runs.length = 4^remote)
    (extra : Nat) (env : String → ℝ) (b : Quantum.Branch (physical+extra))
    (clean : Clean data physical b.quantum) :
    (runs.flatMap (fun (run,d) ↦ ((run.atClock d).raw.foldl (Native.act extra env) [b]).map
      Quantum.Branch.quantum)).sum = ideal env gates b.quantum := by
  simpa only [List.flatMap_map, Function.comp_def] using
    NetworkBatch.complete_channel (runs.map fun (run,d) ↦ run.atClock d) (by simpa using full)
      extra env b clean

private def nominated (w : Json) : Except String Certificate := do
  let cert ← NetworkSemantics.checkedFile w
  let run ← w.getObjVal? "circuit"
  if (run.getObjVal? "routing").isOk then
    let t ← Bridge.translation run
    if h : t.lowered.stages.expanded.qubits = cert.data ∧ cert.data ≤ cert.physical ∧
        t.lowered.gates = cert.gates then
      return ⟨cert.data,cert.physical,cert.remote,t.original.gates,
        Bridge.sourceExecution t cert.execution h.1 h.2.1 h.2.2,
        cert.report.setObjVal! "sourceRouting" (Bridge.report t)⟩
    throw "routed native execution differs from original source"
  return cert

private def branch (w : Json) (c : NetworkCircuit.Certificate) (data physical remote : Nat) (gs : List OpenQASM.Normalized.Gate) :
    Except String (Instrument data physical remote gs × Json) := do
  let clock ← w.getObjValAs? EndpointClock.Clock "clock"
  let xs ← blocks (← marks w clock) c.execution.raw
  let width := 2 * clock.nodes.length
  if same : (xs.flatMap Block.native).map Native.atom = c.execution.raw.map Native.atom then
    if safe : Stable width xs then
      if compatible : c.data = data ∧ c.physical = physical ∧ c.remote = remote ∧ c.gates = gs then
        let instrument := liftClock c.execution width xs safe same
        return (by rw [← compatible.1, ← compatible.2.1, ← compatible.2.2.1, ← compatible.2.2.2]
                   exact instrument, c.report.setObjVal! "retimedEffects" (toJson xs.length))
      throw "readout branch has a different source or layout"
    throw "service delays can reorder dependent native quantum or classical effects"
  throw "physical event blocks differ from the certified native program"

/-- Check a native arm against the requested source word and register at every service clock. -/
def checkedArm (w : Json) (data physical remote : Nat) (gs : List OpenQASM.Normalized.Gate) :
    Except String (Instrument data physical remote gs) := do
  let c ← nominated w
  return (← branch w c data physical remote gs).1

/-- Export the actual native instrument and resource starts at each requested Bell service profile.
Durations are in source job order, with one entry per remote call. -/
def playClocks (w : Json) (profiles : List (List Nat)) : Except String (List Json) := do
  let c ← nominated w
  let (inst,_) ← branch w c c.data c.physical c.remote c.gates
  let clock ← w.getObjValAs? EndpointClock.Clock "clock"
  let rows ← NetworkRetiming.clockRows clock
  let jobs := (rows.filterMap fun r ↦ r.command.factory).mergeSort
  unless jobs.length == c.remote do throw "wrong number of factory reservations for the instrument"
  profiles.mapM fun durations ↦ do
    unless durations.length == jobs.length do throw "supply one service duration per Bell request"
    let waits := jobs.zip durations
    let d := fun job ↦ (waits.lookup job).getD 0
    let events := Parallel.run ⟨[],0,0⟩ (NetworkRetiming.events d rows)
    let word := (inst.atClock d).raw.map fun op ↦ match op.atom with
      | .pulse p => Json.mkObj [("pulse",toJson p)]
      | .network e => Json.mkObj [("network",toJson e)]
    return Json.mkObj [("qubits",toJson c.physical),("jobs",toJson jobs),("program",toJson word),
      ("starts",toJson (events.map Prod.snd))]

private def outcome (run : Json) : Except String (Json × List Bool) := do
  let mut jobs := #[]
  let mut flags := #[]
  for j in (← run.getObjValAs? (List Json) "jobs") do
    if (← j.getObjVal? "prep") == Json.null then jobs := jobs.push j
    else
      flags := (flags.push (← j.getObjValAs? Bool "m1")).push (← j.getObjValAs? Bool "m2")
      jobs := jobs.push ((j.setObjVal! "m1" (toJson false)).setObjVal! "m2" (toJson false))
  return (run.setObjVal! "jobs" (toJson jobs), flags.toList)

def verifyFile (j : Json) : Except String Json := do
  let (baseline,flags) ← outcome (← j.getObjVal? "sourceRun")
  let cases ← j.getObjValAs? (List Json) "cases"
  let some first := cases.head? | throw "missing readout branches"
  let firstCert ← nominated first
  let expected := NetworkBatch.assignments flags.length
  have _ := NetworkBatch.covers (seen := expected) (n := flags.length) rfl
  unless cases.length == expected.length do throw "incomplete readout family"
  let mut runs := #[]
  let mut reports := #[]
  for ((w,bs),i) in (cases.zip expected).zipIdx do
    unless (← outcome (← w.getObjVal? "circuit")) == (baseline,bs) do
      throw "readout branch changes heralds, hardware, source or ordering"
    let c ← if i == 0 then pure firstCert else nominated w
    let (execution,report) ← branch w c firstCert.data firstCert.physical firstCert.remote firstCert.gates
    runs := runs.push execution
    reports := reports.push report
  if count : runs.toList.length = 4^firstCert.remote then
    have _ := fun (durations : Nat → Nat → Nat) ↦ complete_channel
      (runs.toList.zipIdx.map fun (inst,i) ↦ (inst,durations i)) (by simpa using count)
    let report := Json.mkObj [("coverageTheorem",toJson "QCCD.Distributed.NetworkBatch.covers"),
      ("channelTheorem",toJson "QCCD.Distributed.RetimedChannel.complete_channel"),
      ("instrumentTheorem",toJson "QCCD.Distributed.RetimedInstrument.all_durations"),
      ("feedbackBits",toJson flags.length),("cases",toJson reports)]
    if let .ok routing := firstCert.report.getObjVal? "sourceRouting" then
      return report.setObjVal! "sourceRouting" routing
    return report
  throw "readout count differs from the remote circuit"

end QCCD.Distributed.RetimedChannel

open Lean QCCD.Distributed.RetimedChannel in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RETIMED_CHANNEL" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
