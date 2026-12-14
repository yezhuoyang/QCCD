import NativeLocalFeedback

namespace QCCD.Distributed.ScheduledFeedback

open Lean Circuit LocalFeedback
open QCCD.Dynamic.TimeOrder (byStart)

private def eraseReadouts (j : Job) : Job := {j with negative := false, m1 := false, m2 := false}

private theorem accept_erase (m : Machine) (source : List Circuit.Gate) (jobs : List Job) :
    accept m source (jobs.map eraseReadouts) = accept m source jobs := by
  unfold accept
  simp only [List.map_map, List.zipIdx_map, List.all_map, List.pairwise_map, List.flatMap_map]
  rfl

private theorem erase_specialize (jobs : List Job) (a : Outcomes) :
    (specialize jobs a).map eraseReadouts = jobs.map eraseReadouts := by
  unfold specialize
  rw [List.map_map]
  conv_rhs => rw [← List.zipIdx_map_fst 0 jobs, List.map_map]
  rfl

/-- Feedback changes the correction pulses. For every assignment it preserves admission
of the recorded logical schedule, including every physical resource reservation. -/
theorem accept_specialize (m : Machine) (source : List Circuit.Gate) (jobs : List Job) (a : Outcomes) :
    accept m source (specialize jobs a) = accept m source jobs := by
  rw [← accept_erase m source (specialize jobs a),erase_specialize,accept_erase]

/-- Every readout assignment on an admitted schedule implements the source operator in
start-time order, including when the data are entangled with additional reference ions. -/
theorem all_schedules {m source jobs} (ok : accept m source jobs = true)
    (a : Outcomes) (spectators : Nat) (u : Unary) (initial : Reg (m.homes.length + spectators)) :
    let n := m.homes.length + spectators
    Dynamic.TimeOrder.execute (fun j acc ↦ branchOp n u j * acc)
      (byStart Job.startNs (specialize jobs a)) initial =
      Dynamic.TimeOrder.execute (fun g acc ↦ op n u g QCCD.Native.Quantum.CX * acc) source initial := by
  exact compile_correct ((accept_specialize m source jobs a).trans ok) spectators u initial

structure Request extends NativeLocalFeedback.Request where
  sourceGates : List Circuit.Gate
  deriving FromJson

def verify (r : Request) : Except String Json := do
  if h : accept r.machine r.sourceGates r.jobs = true then
    have _ := all_schedules h
    let native ← NativeLocalFeedback.verify r.toRequest
    return native.setObjVal! "scheduleTheorem" (toJson (toString ``all_schedules))
  else throw "the recorded logical schedule is not admitted"

end QCCD.Distributed.ScheduledFeedback

open Lean QCCD.Distributed.ScheduledFeedback in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SCHEDULED_FEEDBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= verify)).compress
