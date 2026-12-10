import ObservedPolicy
import RetimedDispatch
import NetworkBatch

/-! Bind the physical policy, installed program table and exhaustive readout register to
the same network witnesses. Source-channel and endpoint-route checks use these witnesses too. -/
namespace QCCD.Distributed.FeedbackPolicy

open Lean Dynamic BranchAgreement

private def installed (net : Json) : Except String Json := do
  let devices ← (← net.getObjValAs? (List Json) "endpoints").mapM fun e ↦ do
    return Json.arr #[← e.getObjVal? "hardware",← (← e.getObjVal? "execution").getObjVal? "initial"]
  let circuit ← net.getObjVal? "circuit"
  return Json.arr #[← circuit.getObjVal? "machine",← circuit.getObjVal? "sourceGates",toJson devices]

structure Program where
  plan : List (RetryClock.Command NetworkRetiming.Resource)
  labels : List ObservedPolicy.Label
  values : List (Nat × Bool)

def Program.branch (p : Program) := ObservedPolicy.compiled p.plan p.labels

private def decode (net : Json) : Except String Program := do
  let c ← net.getObjValAs? EndpointClock.Clock "clock"
  let rows ← NetworkRetiming.clockRows c
  let plan := rows.map NetworkRetiming.Row.command
  let jobs ← (← net.getObjVal? "circuit").getObjValAs? (Array Circuit.Job) "jobs"
  let mut programs : Std.HashMap Nat (Array HardwareInstruction) := ∅
  for ep in (← net.getObjValAs? (List Json) "endpoints") do
    let owner ← (← ep.getObjVal? "hardware").getObjValAs? Nat "module"
    programs := programs.insert owner (← ep.getObjValAs? HardwareExecution "execution").instructions.toArray
  let mut labels := []
  let mut values := []
  let mut cools : Std.HashMap Nat Nat := ∅
  for r in rows do
    let mut signal := none
    let n := r.node
    let mut id := n.key
    let mut raw := Json.null
    if n.kind == "cool" then
      let some m := n.module | throw "cooling lacks a module"
      -- Synthetic cooling IDs follow the last native instruction and vary with branch length.
      let i := cools.getD m 0
      id := s!"cool/{m}/{i}"
      cools := cools.insert m (i+1)
    else if let some m := n.module then
      if n.kind != "init" then
        let some (i+1) := n.instruction | throw "missing native instruction index"
        let some ins := programs[m]?.bind (·[i]?) | throw "missing calibrated instruction"
        raw := toJson ins
    if ["factory","m1","m2"].contains n.kind then
      let some j := n.job | throw "missing remote source gate"
      let some job := jobs[j]? | throw "unknown remote source gate"
      let some prep := job.prep | throw "missing Bell request"
      let (offset,value) := if n.kind == "factory" then (0,job.negative) else
        if n.kind == "m1" then (1,job.m1) else (2,job.m2)
      if n.kind == "factory" then raw := Json.arr #[toJson prep.pair,toJson prep.slots]
      signal := some (3*j+offset,value)
      values := (3*j+offset,value) :: values
    let duration := if r.command.factory.isSome then Json.null else toJson n.ns
    let payload := Json.mkObj [("kind",toJson n.kind),("module",toJson n.module),
      ("gate",toJson n.job),("resources",toJson n.locks.mergeSort),
      ("durationNs",duration),("operation",raw)]
    labels := (⟨id,payload.compress,signal⟩ : ObservedPolicy.Label) :: labels
  let keys := (jobs.toList.zipIdx.filter fun (j,_) ↦ j.prep.isSome).flatMap fun (_,i) ↦
    [3*i,3*i+1,3*i+2]
  unless (labels.map (·.id)).Nodup && (values.map Prod.fst).mergeSort == keys do
    throw "duplicate action or incomplete observation register"
  return ⟨plan,labels.reverse,values.mergeSort (fun a b ↦ a.1 ≤ b.1)⟩

structure Query where
  tickNs : Nat
  completedServices : List (Nat × Nat)
  observed : List (String × Bool)
  deriving FromJson

def signalName (k : Nat) : String :=
  let names := #["herald","m1","m2"]
  s!"{names[k%3]!}/{k/3}"

structure Controller where
  family : List Branch
  safe : FamilySafe family

theorem Controller.issue_exact (ctl : Controller) (p : Program) (actual : p.branch ∈ ctl.family)
    {t d known seen} (ret : ObservedService.Readback (t+1) d known ⟨[],0,0⟩ p.plan)
    (sensed : ∀ k, observe p.branch d t k = List.lookup k seen)
    (pick : ObservedPolicy.Choice ctl.family (ObservedService.estimate (t+1) known) t seen)
    (id : String) :
    commandAt (pick.branch.actions.lookup id) (ObservedService.estimate (t+1) known) t =
      commandAt (p.branch.actions.lookup id) d t :=
  ObservedPolicy.choice_exact ctl.safe actual ret sensed pick id

def query (ctl : Controller) (keys : List Nat) (q : Query) : Except String Json := do
  unless (q.completedServices.map Prod.fst).Nodup && (q.observed.map Prod.fst).Nodup do
    throw "duplicate service or observation in dispatcher input"
  let seen ← q.observed.mapM fun (name,value) ↦ do
    let some k := keys.find? (fun k ↦ signalName k == name) | throw s!"unknown readout {name}"
    return (k,value)
  let finished := (seen.map Prod.fst).filterMap fun k ↦ if k%3 == 0 then some (k/3) else none
  unless finished.mergeSort == (q.completedServices.map Prod.fst).mergeSort do
    throw "each completed Bell service needs its herald sign and duration"
  let d := ObservedService.estimate (q.tickNs+1) (fun j ↦ q.completedServices.lookup j)
  let some choice := ObservedPolicy.choose ctl.family d q.tickNs seen |
    throw "observations are inconsistent with the physical clock at this tick"
  let mut commands := #[]
  for (id,a) in choice.branch.actions do
    if let some raw := commandAt (some a) d q.tickNs then
      commands := commands.push ((← Json.parse raw).setObjVal! "id" (toJson id))
  return Json.mkObj [("tickNs",toJson q.tickNs),("commands",toJson commands)]

def verifyFile (input : Json) : Except String Json := do
  let bank ← input.getObjVal? "bank"
  let cases ← input.getObjValAs? (List Json) "networks"
  let first :: _ := cases | throw "empty feedback family"
  let machine ← installed first
  let programs ← cases.mapM fun net ↦ do
    unless (← installed net) == machine do throw "source gates, calibrated devices or homes changed"
    let circuit ← net.getObjVal? "circuit"
    for key in ["machine","sourceGates"] do
      unless (← bank.getObjVal? key) == (← circuit.getObjVal? key) do
        throw "policy differs from installed circuit or hardware"
    decode net
  let keys := ((programs[0]?.map Program.values).getD []).map Prod.fst
  unless programs.all (fun p ↦ p.values.map Prod.fst == keys) do
    throw "inconsistent remote gate identities"
  let bits := keys.length
  let outcomes := programs.map (fun p ↦ p.values.map Prod.snd)
  unless outcomes.length == 2^bits do throw "incomplete readout coverage"
  if full : outcomes = NetworkBatch.assignments bits then
    have _ := NetworkBatch.covers full
    let family := programs.map Program.branch
    let safe ← checkFamily family
    let ctl : Controller := ⟨family,safe.down⟩
    let results ← cases.mapM fun net ↦ do
      let proof ← RetimedDispatch.verifyFile (Json.mkObj [("network",net),("bank",bank)])
      proof.getObjValAs? Nat "issued"
    let queries ← match input.getObjVal? "queries" with
      | .ok raw => fromJson? (α := List Query) raw
      | .error _ => pure []
    return Json.mkObj [("theorem",toJson (toString ``no_anticipation)),
      ("clockTheorem",toJson (toString ``SymbolicClock.clock_exact)),
      ("coverageTheorem",toJson (toString ``NetworkBatch.covers)),
      ("dispatchTheorem",toJson (toString ``dispatch_exact)),
      ("onlineTheorem",toJson (toString ``Controller.issue_exact)),
      ("totalityTheorem",toJson (toString ``ObservedPolicy.choose_complete)),
      ("localTraceTheorem",toJson (toString ``RetimedDispatch.retimed_trace_exact)),
      ("nativeInstructions",toJson results),("readoutBits",toJson bits),
      ("branches",toJson family.length),("branchPairs",toJson (family.length * (family.length-1)/2)),
      ("queries",toJson (← queries.mapM (query ctl keys)))]
  throw "incomplete readout coverage or incorrect branch order"

end QCCD.Distributed.FeedbackPolicy

open Lean QCCD.Distributed.FeedbackPolicy in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FEEDBACK_POLICY" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress

