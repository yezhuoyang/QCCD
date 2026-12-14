import CausalFeedback

namespace QCCD.Distributed.FeedbackDispatch

open Lean NativeLocalFeedback CausalFeedback

structure Query where
  bank : ScheduledFeedback.Request
  owner : Nat
  issued : Nat
  seen : List CausalFeedback.Observation
  deriving FromJson

/-- Agreement of a single surviving row is enough for progress at every valid cursor. -/
theorem single_ready {pool tab pc seen row cmd}
    (one : tab.rows.filter (compatible tab.keys seen) = [row])
    (ready : atCursor pool pc row = some cmd) : issue pool tab pc seen = some cmd := by
  apply (issue_iff ..).mpr
  simp [one,ready]

def verify (q : Query) : Except String Json := do
  let cert ← ScheduledFeedback.verify q.bank
  let some t := q.bank.tables.find? (·.owner == q.owner) | throw "module has no native feedback program"
  unless (q.seen.map Prod.fst).Nodup && q.seen.all (fun p ↦ t.keys.contains p.1) do
    throw "observations must be unique readouts used by this endpoint"
  let possible := t.rows.filter (compatible t.keys q.seen)
  unless !possible.isEmpty && possible.all (fun row ↦ (atCursor q.bank.programs q.issued row).isSome) do
    throw "cursor is unreachable for at least one compatible native program"
  let result := issue q.bank.programs t q.issued q.seen
  let (status,raw) := match result with
    | none => ("wait",Json.null)
    | some none => ("halt",Json.null)
    | some (some cmd) => ("ready",toJson cmd)
  return Json.mkObj [("module",toJson t.owner),("issued",toJson q.issued),
    ("compatibleRows",toJson possible.length),("status",toJson status),("instruction",raw),
    ("unobservedKeys",toJson (t.keys.filter fun k ↦ !(q.seen.map Prod.fst).contains k)),
    ("device",toJson t.deviceId),("theorem",toJson (toString ``issue_iff)),("coverage",cert)]

end QCCD.Distributed.FeedbackDispatch

open Lean QCCD.Distributed.FeedbackDispatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FEEDBACK_DISPATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= verify)).compress
