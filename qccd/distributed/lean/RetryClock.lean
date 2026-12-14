import NativeClock
import RetrySchedule

namespace QCCD.Distributed.RetryClock

open Lean NativeClock QCCD.Dynamic.Parallel

structure Step extends Node where
  kind : String
  job : Option Nat
  deriving FromJson

def planOf (steps : List Step) : Except String (List (Command NativeClock.Resource)) := do
  let ns := steps.map Step.toNode
  unless WellOrdered [] ns do throw "missing predecessor or duplicate clock event"
  steps.mapM fun s ↦ do
    let factory ← if s.kind = "factory" then do
      let some j := s.job | throw "factory without a job"
      pure (some j)
    else pure none
    return ⟨event ns s.toNode,factory,s.kind == "done"⟩

structure Trial where
  durations : List (Nat × Nat)
  expected : List (Nat × Nat)
  deriving FromJson

def score (plan : List (Command NativeClock.Resource)) (d : Nat → Nat) : Nat × Nat := Id.run do
  let mut data := 0
  let mut finish := 0
  for (c,(e,t)) in plan.zip (run ⟨[],0,0⟩ (plan.map (timed d))) do
    let endTime := t + e.duration
    if c.done then data := max data endTime
    finish := max finish endTime
  return (data,finish)

def verifyFile (j : Json) : Except String Json := do
  let plans ← (← j.getObjValAs? (List (List Step)) "plans").mapM planOf
  let trials ← j.getObjValAs? (List Trial) "trials"
  for t in trials do
    let ids := t.durations.map Prod.fst
    unless ids.Nodup && t.durations.all (·.2 > 0) && t.expected.length == plans.length do
      throw "invalid timing trial"
    for (p, expected) in plans.zip t.expected do
      let jobs := p.filterMap Command.factory
      unless jobs.Nodup && jobs.all ids.contains && ids.all jobs.contains do throw "factory history differs from plan"
      unless score p (fun i ↦ (t.durations.lookup i).getD 0) == expected do throw "duration replay differs from QCCDCert"
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.RetryClock.retry_sound"),
    ("causalityTheorem",toJson "QCCD.Distributed.RetryClock.issue_causal"),
    ("plans",toJson plans.length),("trials",toJson trials.length)]

end QCCD.Distributed.RetryClock

open Lean QCCD.Distributed.RetryClock in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RETRY_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error message => throw (IO.userError message)
