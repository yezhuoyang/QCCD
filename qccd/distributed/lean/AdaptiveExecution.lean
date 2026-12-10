import OnlineCore
import RoutedHandoff

/-! The semantics of all complete executions of a tagged feedback controller on fixed devices. -/
namespace QCCD.Distributed.AdaptiveExecution

open Lean Online RawExecution ContinuousComposition

deriving instance DecidableEq for Reply

structure Config where
  source : List PulseOrder.Gate
  machine : Json
  layout : Json
  devices : List RoutedHandoff.Hardware
  stages : Array Stage
  commands : Array Json
  flightNs : Nat
  deriving FromJson

/-- A transcript follows exactly the issued stages, consuming one correctly tagged reply per wait. -/
inductive Drives (t : Array Stage) : Nat → List Reply → List Nat → Prop
  | halt {i s} : t[i]? = some s → s.watch = none → Drives t i [] s.issue
  | answer {i s j r rs ids} : t[i]? = some s → next s r = some j →
      Drives t j rs ids → Drives t i (r :: rs) (s.issue ++ ids)

theorem issued_by_visit {t i rs ids} (path : Drives t i rs ids) :
    (visit t i rs).flatMap (fun k ↦ (t[k]?.map Stage.issue).getD []) = ids := by
  induction path with
  | halt atStage stop => simp [visit,atStage]
  | answer atStage transition _ ih => simp [visit,atStage,transition,ih]

private def withoutOrigin (v : Json) : Except String Json := do
  return .obj ((← v.getObj?).erase "origin")

private def wireOp (ins : Dynamic.HardwareInstruction) : Except String Json := do
  let j := toJson ins
  match ins with
  | .pulse .. =>
    let p ← j.getObjVal? "pulse"
    return j.setObjVal! "pulse" (p.setObjVal! "operation" (← withoutOrigin (← p.getObjVal? "operation")))
  | .readout .. => return j.setObjVal! "readout" (← withoutOrigin (← j.getObjVal? "readout"))
  | .pump .. => return j.setObjVal! "pump" (← withoutOrigin (← j.getObjVal? "pump"))
  | .transport .. => return j
  | _ => throw "unsupported device command"

private def endsAt (c : Config) (es : List RawExecution.Endpoint) (branch : Json)
    (r : Online.Run) : Except String Unit := do
  let clock ← branch.getObjVal? "clock"
  let src ← clock.getObjVal? "circuit"
  let kinds ← c.commands.mapM (fromJson? (α := Online.Command))
  let _ ← audit c.stages kinds r
  unless (← src.getObjVal? "machine") == c.machine && (← clock.getObjVal? "layout") == c.layout &&
      (← src.getObjValAs? (List PulseOrder.Gate) "sourceGates") == c.source do
    throw "feedback changed the machine or source circuit"
  let jobs ← src.getObjValAs? (Array Json) "jobs"
  let homes ← c.machine.getObjValAs? (List Nat) "homes"
  let nodes ← clock.getObjValAs? (List RoutedHandoff.ClockEvent) "nodes"
  let starts ← branch.getObjValAs? (List Nat) "starts"
  unless r.events.length == nodes.length && starts == r.events.map Online.Event.start do
    throw "controller clock differs from the raw branch"
  let mut posted : List (String × Nat) := []
  let mut busy : List (String × Nat) := []
  let mut positions : List Nat := []
  let mut expected : List (Nat × Bool) := []
  let mut reads : List ((Nat × Nat) × String) := []
  for (row,e) in r.events.zip nodes do
    let cmd ← required "unknown issued command" c.commands[row.command]?
    let key ← cmd.getObjValAs? String "key"
    let parents ← cmd.getObjValAs? (List String) "parents"
    let locks ← cmd.getObjValAs? (List String) "locks"
    unless (← cmd.getObjValAs? String "kind") == e.kind && locks == e.locks &&
        row.finish == row.start + e.ns && (posted.lookup key).isNone &&
        parents.all (fun k ↦ (posted.lookup k).any (· ≤ row.start)) &&
        locks.all (fun k ↦ (busy.lookup k).getD 0 ≤ row.start) do
      throw "issued command overlaps a reservation or disagrees with its physical event"
    if e.kind != "factory" then
      unless (← cmd.getObjValAs? Nat "ns") == e.ns do throw "command duration differs from raw event"
    if let some m := e.module then
      let ep ← required "unknown module" (es.find? (·.module == m))
      let id ← required "missing local instruction" e.instruction
      unless key == s!"lane/{m}/{positions.count m}" do throw "command delivered to the wrong physical lane"
      positions := m :: positions
      if e.kind == "init" then
        unless (← cmd.getObjVal? "hardware") == Json.mkObj [("initial",toJson ep.execution.initial)] do
          throw "initial placement differs from the posted command"
      else if e.kind == "cool" then
        unless (cmd.getObjVal? "hardware").isOk == false &&
          (← (← cmd.getObjVal? "instruction").getObjValAs? String "type") == "cool" do
          throw "invalid cooling command"
      else
        let ins ← required "missing native instruction" ep.execution.instructions[id-1]?
        unless (← cmd.getObjVal? "hardware") == (← wireOp ins) do
          throw "posted hardware operation differs from the decoded target"
        if e.kind == "measure" then
          let owner ← required "unowned readout" e.job
          unless (reads.lookup (owner,m)).isNone do throw "duplicate local readout"
          reads := ((owner,m),key) :: reads
    else
      unless key == e.key && !(cmd.getObjVal? "hardware").isOk do throw "wrong network command"
      if ["factory","m1","m2"].contains e.kind then
        let i ← required "unowned observation" e.job
        let job ← required "unknown observed job" jobs[i]?
        let wires ← (← job.getObjVal? "gate").getObjValAs? (List Nat) "wires"
        let [control,target] := wires | throw "invalid remote gate"
        let a ← required "unplaced control" homes[control]?
        let b ← required "unplaced target" homes[target]?
        let bit ← if e.kind == "factory" then do
          let prep ← job.getObjVal? "prep"
          let [u,v] := (← prep.getObjValAs? (List Nat) "slots") | throw "unassigned pair"
          let durations ← (← prep.getObjValAs? (List Json) "attempts").mapM (·.getObjValAs? Nat "durationNs")
          unless key == s!"pair/{i}" && (← cmd.getObjValAs? (List (Nat × Nat)) "slots") == [(a,u),(b,v)] &&
            durations.sum == e.ns do throw "wrong factory, slots or accepted duration"
          job.getObjValAs? Bool "negative"
        else do
          let m := if e.kind == "m1" then a else b
          let read ← required "message before physical readout" (reads.lookup (i,m))
          unless key == s!"{e.kind}/{i}" && parents.contains read && e.ns == c.flightNs do
            throw "controller message did not come from its physical readout"
          job.getObjValAs? Bool e.kind
        expected := (row.command,bit) :: expected
    posted := (key,row.finish) :: posted
    busy := locks.map (fun k ↦ (k,row.finish)) ++ busy
  let seen := r.replies.map fun reply ↦ (reply.watch,reply.bit)
  unless seen.Nodup && expected.length == seen.length && expected.all seen.contains do
    throw "controller replies disagree with the herald or physical readouts"
  let sched ← FactoryHandoff.admitSchedule es branch
  let _ ← RoutedHandoff.verifyRoutes c.devices es sched branch

structure Leaf (c : Config) (ids : List Nat) (replies : List Reply) where
  run : Online.Run
  ends : List RawExecution.Endpoint
  branch : Json
  circuit : Certified
  issued : run.events.map Online.Event.command = ids
  observed : run.replies = replies
  physical : endsAt c ends branch run = .ok ()
  decoded : RawExecution.admit ends branch = .ok circuit
  source : circuit.source = c.source

inductive Tree (c : Config) : Nat → List Nat → List Reply → Type
  | halt {i s pre obs} : c.stages[i]? = some s → s.watch = none →
      Leaf c (pre ++ s.issue) obs → Tree c i pre obs
  | ask {i s w pre obs} : c.stages[i]? = some s → s.watch = some w →
      Tree c s.zero (pre ++ s.issue) (obs ++ [⟨w,false⟩]) →
      Tree c s.one (pre ++ s.issue) (obs ++ [⟨w,true⟩]) → Tree c i pre obs

theorem covers_transcripts {c i pre obs} (tree : Tree c i pre obs) {rs ids}
    (path : Drives c.stages i rs ids) : Nonempty (Leaf c (pre ++ ids) (obs ++ rs)) := by
  induction tree generalizing rs ids with
  | halt atStage stop cert =>
    cases path with
    | halt entry _ => cases entry.symm.trans atStage; simpa using Nonempty.intro cert
    | answer entry trans _ => cases entry.symm.trans atStage; simp [next,stop] at trans
  | ask atStage watch left right ih₀ ih₁ =>
    cases path with
    | halt entry stop => cases entry.symm.trans atStage; simp_all
    | @answer _ s j r tail ids entry trans rest =>
      cases entry.symm.trans atStage
      obtain ⟨tag,bit⟩ := r
      cases bit <;> simp_all [next,List.append_assoc]

/-- The environment can supply either value, depending on the tag and observation number. -/
def Answers (oracle : Nat → Nat → Bool) : Nat → List Reply → Prop
  | _, [] => True
  | n, r :: rest => r.bit = oracle n r.watch ∧ Answers oracle (n+1) rest

theorem terminates_for_all {c i pre obs} (tree : Tree c i pre obs) (oracle : Nat → Nat → Bool)
    (n : Nat) : ∃ rs ids, Answers oracle n rs ∧ Drives c.stages i rs ids := by
  induction tree generalizing n with
  | halt entry stop _ => exact ⟨[],_,trivial,.halt entry stop⟩
  | @ask i s w pre obs entry watch _ _ ih₀ ih₁ =>
    cases bit : oracle n w with
    | false =>
      obtain ⟨rs,ids,bits,run⟩ := ih₀ (n+1)
      exact ⟨⟨w,false⟩ :: rs,s.issue ++ ids,⟨bit.symm,bits⟩,
        .answer entry (by simp [next,watch]) run⟩
    | true =>
      obtain ⟨rs,ids,bits,run⟩ := ih₁ (n+1)
      exact ⟨⟨w,true⟩ :: rs,s.issue ++ ids,⟨bit.symm,bits⟩,
        .answer entry (by simp [next,watch]) run⟩

open QCCD.Native.Quantum NativeBranch PulseOrder PulseProduct in
theorem all_terminal_correct {c rs ids} (tree : Tree c 0 [] [])
    (path : Drives c.stages 0 rs ids) :
    ∃ (l : Leaf c ids rs) (k : ℂ), k ≠ 0 ∧ ∀ (v : Reg (l.circuit.physical + l.circuit.spectators)),
      Clean (fun i ↦ isWork l.circuit.data l.circuit.physical i = true) v →
      Dynamic.TimeOrder.execute
        (fun pulse acc ↦ operator _ pulse.op * acc) l.circuit.trace v =
        k • c.source.foldl (fun acc g ↦ operator _ (sourceOp g) * acc) v := by
  obtain ⟨l⟩ : Nonempty (Leaf c ids rs) := by simpa using covers_transcripts tree path
  have nz := (certified_branch l.circuit 0 (by simp [Clean])).1
  refine ⟨l,_,nz, fun v hv ↦ ?_⟩
  have h := certified_branch l.circuit v hv
  simpa [l.source] using h.2.2

private def evidence {α} (r : Except String α) : Except String {a // r = .ok a} :=
  match r with
  | .ok a => .ok ⟨a,rfl⟩
  | .error msg => .error msg

private def demand (p : Prop) [Decidable p] (msg : String) : Except String (PLift p) :=
  if h : p then .ok ⟨h⟩ else .error msg

private def leaf (c : Config) (programs : Json) (obs : List Reply) (ids : List Nat)
    (r : Online.Run) (record : Json) : Except String (Leaf c ids obs) := do
  let ⟨issued⟩ ← demand (r.events.map Online.Event.command = ids) "issued commands differ from this path"
  let ⟨observed⟩ ← demand (r.replies = obs) "observation belongs to another path"
  let branch ← record.getObjVal? "branch"
  let bindings ← record.getObjValAs? (List (Nat × String)) "bindings"
  let ends ← bindings.mapM fun (m,ref) ↦ do
    return (⟨m, ← programs.getObjValAs? Dynamic.HardwareExecution ref⟩ : RawExecution.Endpoint)
  unless ends.length == c.devices.length && (ends.map (·.module)).Nodup do
    throw "branch does not cover the configured devices"
  let ⟨(),physical⟩ ← evidence (endsAt c ends branch r)
  let ⟨circuit,decoded⟩ ← evidence (RawExecution.admit ends branch)
  let ⟨source⟩ ← demand (circuit.source = c.source) "raw program implements another source"
  return ⟨r,ends,branch,circuit,issued,observed,physical,decoded,source⟩

private def build (c : Config) (programs : Json) (cases : List (Online.Run × Json)) :
    (fuel i : Nat) → (ids : List Nat) → (obs : List Reply) → Except String (Tree c i ids obs × Nat)
  | 0, _, _, _ => .error "feedback graph has no bounded terminal execution"
  | fuel+1, i, ids, obs => do
    let ⟨s,entry⟩ ← evidence (required "unknown feedback stage" c.stages[i]?)
    have atStage : c.stages[i]? = some s := by
      unfold required at entry
      cases h : c.stages[i]? <;> simp_all [Option.elim]
      exact Except.ok.inj entry
    match h : s.watch with
    | none =>
      let [(r,record)] := cases.filter (fun (r,_) ↦ r.replies == obs) |
        throw "missing or duplicate physical execution for a reachable feedback transcript"
      let cert ← leaf c programs obs (ids ++ s.issue) r record
      return (.halt atStage h cert,1)
    | some w =>
      unless i < s.zero && i < s.one && s.zero != s.one do throw "cyclic or ambiguous controller transition"
      let (left,l) ← build c programs cases fuel s.zero (ids ++ s.issue) (obs ++ [⟨w,false⟩])
      let (right,r) ← build c programs cases fuel s.one (ids ++ s.issue) (obs ++ [⟨w,true⟩])
      return (.ask atStage h left right,l+r)

def verifyFile (j : Json) : Except String Json := do
  let c ← fromJson? (α := Config) j
  let records ← j.getObjValAs? (List Json) "cases"
  let cases ← records.mapM fun record ↦ do
    let r ← record.getObjValAs? Online.Run "run"
    return (r,record)
  let (_,n) ← build c (← j.getObjVal? "programs") cases c.stages.size 0 [] []
  unless n == records.length do throw "unused controller execution"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.AdaptiveExecution.all_terminal_correct"),
    ("completionTheorem", toJson "QCCD.Distributed.AdaptiveExecution.terminates_for_all"),
    ("paths",toJson n),("devices",toJson c.devices.length),("sourceGates",toJson c.source.length)]

end QCCD.Distributed.AdaptiveExecution

open Lean QCCD.Distributed.AdaptiveExecution in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ADAPTIVE_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error msg => throw (IO.userError msg)
