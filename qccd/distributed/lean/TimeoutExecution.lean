import AdaptiveExecution

/-! A stopped controller prefix on fixed QCCDCert devices. Times are in nanoseconds. -/
namespace QCCD.Distributed.TimeoutExecution

open Lean Online RawExecution FactoryHandoff

structure Attempt where
  durationNs : Nat
  targets : List Nat
  signs : List Int
  deriving FromJson

def accepted (a : Attempt) := a.targets == [1,1]

/-- The unknown end of an unfinished attempt can be represented by any time past the stop.
Only the order relative to the stop is observable. -/
private def factoryEnd (samples : Json) (key : String) (start cut limit : Nat) :
    Except String (Nat × Bool × Option Bool) := do
  if start ≥ cut then return (start + 1, false, none)
  let attempts ← samples.getObjValAs? (List Attempt) key
  unless attempts.length ≤ limit && attempts.all (fun a ↦ a.durationNs > 0 &&
      a.targets.length == 2 && a.targets.all (· ≤ 1) && a.signs.length == 2 &&
      a.signs.all (·.natAbs == 1)) do throw "invalid distillation history"
  let finish := start + (attempts.map Attempt.durationNs).sum
  unless finish ≤ cut && !(attempts.dropLast.any accepted) do throw "readout after stop or acceptance"
  if let some a := attempts.getLast? then
    if accepted a then return (finish,false,some (a.signs.head? != a.signs.getLast?))
  if attempts.length == limit then
    unless finish == cut do throw "an earlier factory exhausted its retries"
    return (finish,true,none)
  return (cut+1,false,none)

structure Posted where
  id : Nat
  key : String
  start : Nat
  finish : Nat
  failed : Bool
  sign : Option Bool

def stateAt (cut : Nat) (p : Posted) :=
  if cut ≤ p.start then "queued"
  else if cut < p.finish then "inFlight"
  else if p.failed then "failed" else "completed"

def visible (cut : Nat) (p : Posted) : Json := Id.run do
  let mut fields := [("command",toJson p.id),("key",toJson p.key),("state",toJson (stateAt cut p))]
  if p.start < cut then
    fields := ("startNs",toJson p.start) :: fields
    if p.finish ≤ cut then fields := ("finishNs",toJson p.finish) :: fields
  return Json.mkObj fields

structure PrefixRun where
  posted : List Posted
  replies : List Reply
  cut : Nat

private def replay (c : AdaptiveExecution.Config) (j : Json) : Except String PrefixRun := do
  let cut ← j.getObjValAs? Nat "stoppedNs"
  let limit ← j.getObjValAs? Nat "attemptLimit"
  let samples ← j.getObjVal? "factoryReadouts"
  let answers ← j.getObjValAs? (List Json) "replies"
  unless limit > 0 && (← j.getObjValAs? String "status") == "timeout" do throw "invalid stop"
  let mut posted : List Posted := []
  let mut busy : List (String × Nat) := []
  let mut gates := []
  let mut received := []
  let mut factories := []
  let mut idx := 0
  let mut now := 0
  for pos in [:answers.length+1] do
    let s ← required "unknown feedback stage" c.stages[idx]?
    for id in s.issue do
      let cmd ← required "unknown command" c.commands[id]?
      let key ← cmd.getObjValAs? String "key"
      let kind ← cmd.getObjValAs? String "kind"
      let parents ← cmd.getObjValAs? (List String) "parents"
      let locks ← cmd.getObjValAs? (List String) "locks"
      let deps ← parents.mapM fun k ↦ required "missing parent" (posted.find? (·.key == k))
      unless !(posted.any (·.key == key)) do throw "duplicate command"
      let start := (locks.map (fun k ↦ (busy.lookup k).getD 0) ++ deps.map Posted.finish).foldl max now
      let (finish,failed,sign) ← if kind == "factory" then factoryEnd samples key start cut limit
        else pure (start + (← cmd.getObjValAs? Nat "ns"),false,none)
      if kind == "factory" && start < cut then factories := key :: factories
      if kind == "done" && start < cut && finish ≤ cut then gates := (key,toJson finish) :: gates
      busy := locks.map (fun l ↦ (l,finish)) ++ busy
      posted := ⟨id,key,start,finish,failed,sign⟩ :: posted
    match s.watch with
    | some w =>
      let p ← required "wait before issue" (posted.find? (·.id == w))
      let delivery := max now p.finish
      if let some r := answers[pos]? then
        let bit ← r.getObjValAs? Bool "bit"
        unless delivery < cut && (← r.getObjValAs? String "key") == p.key &&
            p.sign.all (· == bit) do throw "unavailable or incorrect reply"
        received := ⟨w,bit⟩ :: received
        idx := if bit then s.one else s.zero
        now := delivery
      else unless cut ≤ delivery do throw "missing delivered reply"
    | none => unless pos == answers.length do throw "reply after terminal stage"
  let events := posted.reverse
  let failures := (events.filter Posted.failed).map Posted.key
  unless !failures.isEmpty && failures == (← j.getObjValAs? (List String) "failedFactories") &&
      failures.head? == some (← j.getObjValAs? String "factory") do throw "wrong failed factory"
  unless (← samples.getObj?).size == factories.length do throw "unissued factory observations"
  unless events.map (visible cut) == (← j.getObjValAs? (List Json) "events") &&
      Json.mkObj gates == (← j.getObjVal? "gateReadyNs") do throw "incorrect stopped execution"
  return ⟨events,received.reverse,cut⟩

/-- Times of posted lane instructions on the archived branch and on the stopped run.
The module and the old interval identify a positive-duration work-ion operation. -/
abbrev Period := (Nat × Nat × Nat) × (Nat × Nat)

def retime (periods : List Period) (a : Access) : Option Access := do
  let (start,finish) ← periods.lookup (a.module,a.start,a.finish)
  return { a with start,finish }

def Safe (cut : Nat) (windows : List (Nat × Nat)) (times : List Period) (uses : List Access) :=
  ∀ a ∈ uses, ∀ w ∈ windows, a.ion = w.1 →
    (retime times a).all (fun t ↦ decide (t.finish ≤ w.2 ∨ cut ≤ t.start)) = true

instance (c w t u) : Decidable (Safe c w t u) := by unfold Safe; infer_instance

/-- Every raw transport, pulse, readout and reset on either failed work ion that started
before the stop had already finished when its failed factory acquired the slot. -/
theorem no_failed_ion_access {cut windows times uses} (safe : Safe cut windows times uses)
    {a w t} (raw : a ∈ uses) (failed : w ∈ windows) (same : a.ion = w.1)
    (posted : retime times a = some t) (started : t.start < cut) : t.finish ≤ w.2 := by
  have h := safe a raw w failed same
  simp [posted] at h
  omega

structure Reservation where
  key : String
  parents : List String
  deriving FromJson

/-- Module and original lane interval bind a decoded access to its actual reservation. -/
abbrev Bindings := List ((Nat × Nat × Nat) × Reservation)

def Guarded (bs : Bindings) (uses : List Access) : Prop :=
  ∀ a ∈ uses, (bs.lookup (a.module,a.start,a.finish)).any
    (fun cmd ↦ cmd.parents.contains (s!"pair/{a.job}")) = true

instance (bs uses) : Decidable (Guarded bs uses) := by unfold Guarded; infer_instance

/-- For every timetable honoring the posted prerequisites, the raw work-ion instruction
cannot start earlier than its own factory ends, including an end caused by exhaustion. -/
theorem owner_ready_before_use {bs uses} (guarded : Guarded bs uses)
    (start finish : String → Nat)
    (honors : ∀ b ∈ bs, ∀ p ∈ b.2.parents, finish p ≤ start b.2.key)
    {a : Access} (raw : a ∈ uses) :
    ∃ cmd, bs.lookup (a.module,a.start,a.finish) = some cmd ∧
      finish (s!"pair/{a.job}") ≤ start cmd.key := by
  have h := guarded a raw
  cases found : bs.lookup (a.module,a.start,a.finish) with
  | none => simp [found] at h
  | some cmd =>
    simp [found] at h
    obtain ⟨before,after,eqn,_⟩ := List.lookup_eq_some_iff.mp found
    have member : ((a.module,a.start,a.finish),cmd) ∈ bs := by simp [eqn]
    exact ⟨cmd,rfl,honors _ member _ h⟩

private def checkBranch (c : AdaptiveExecution.Config) (programs record : Json) (r : Online.Run)
    (pre : Option PrefixRun) : Except String Nat := do
  let branch ← record.getObjVal? "branch"
  let bindings ← record.getObjValAs? (List (Nat × String)) "bindings"
  let ends ← bindings.mapM fun (m,ref) ↦ do
    return (⟨m,← programs.getObjValAs? Dynamic.HardwareExecution ref⟩ : Endpoint)
  let sched ← admitSchedule ends branch
  let nodes ← (← branch.getObjVal? "clock").getObjValAs? (List FactoryHandoff.Event) "nodes"
  let mut bs : Bindings := []
  for (old,e) in r.events.zip nodes do
    if let some m := e.module then
      if old.start < old.finish then
        let raw ← required "unbound lane operation" c.commands[old.command]?
        bs := ((m,old.start,old.finish),← fromJson? raw) :: bs
  unless (bs.map Prod.fst).Nodup do throw "ambiguous lane interval"
  unless Guarded bs sched.uses do throw "raw work-ion command can issue without its owner"
  let some pre := pre | return sched.uses.length
  unless (r.events.take pre.posted.length).map Online.Event.command == pre.posted.map Posted.id do
    throw "stopped commands disagree with a compatible device branch"
  let mut times := []
  let mut windows := []
  for ((p,old),e) in (pre.posted.zip r.events).zip nodes do
    if let some m := e.module then
      if old.start < old.finish then
        times := ((m,old.start,old.finish),(p.start,p.finish)) :: times
    if p.failed then
      let i ← required "unowned failed factory" e.job
      let d ← required "no delivery for failed request" (sched.deliveries.find? (·.left.job == i))
      windows := (d.left.ion,p.start) :: (d.right.ion,p.start) :: windows
      unless !(pre.posted.any (fun x ↦ x.key == s!"done/{i}" && x.start < pre.cut)) do
        throw "gate completed without a Bell pair"
  if _h : Safe pre.cut windows times sched.uses then return sched.uses.length
  else throw "raw work-ion access overlaps failed preparation"

def verifyFile (j : Json) : Except String Json := do
  let original ← j.getObjVal? "adaptive"
  let _ ← AdaptiveExecution.verifyFile original
  let c ← fromJson? (α := AdaptiveExecution.Config) original
  let pre ← match j.getObjVal? "stop" with
    | .ok stop => some <$> replay c stop
    | .error _ => pure none
  let programs ← original.getObjVal? "programs"
  let mut compatible := 0
  let records ← original.getObjValAs? (List Json) "cases"
  let mut accesses := 0
  for record in records do
    let r ← record.getObjValAs? Online.Run "run"
    let follows := pre.filter (fun p ↦ p.replies.isPrefixOf r.replies)
    accesses := accesses + (← checkBranch c programs record r follows)
    if follows.isSome then compatible := compatible + 1
  let order := [("retimingTheorem",toJson "QCCD.Distributed.TimeoutExecution.owner_ready_before_use"),
    ("guardedPaths",toJson records.length),("guardedRawAccesses",toJson accesses)]
  let some pre := pre | return Json.mkObj order
  unless compatible > 0 do throw "no compatible physical execution"
  return Json.mkObj (order ++ [("theorem",toJson "QCCD.Distributed.TimeoutExecution.no_failed_ion_access"),
    ("compatiblePaths",toJson compatible),("commands",toJson pre.posted.length),("stoppedNs",toJson pre.cut)])

end QCCD.Distributed.TimeoutExecution

open Lean QCCD.Distributed.TimeoutExecution in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_TIMEOUT_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error msg => throw (IO.userError msg)
