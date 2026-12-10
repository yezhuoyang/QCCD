import CausalFeedback
import NetworkRetiming

/-! Native dispatch on a fixed shared resource order under arbitrary finite Bell delivery times. -/
namespace QCCD.Distributed.RetimedDispatch

open Lean Dynamic CausalFeedback NativeLocalFeedback ClockPrecedence RetryClock

private theorem compatible_subset {keys row} {a b : Snapshot} (sub : ∀ v ∈ a, v ∈ b)
    (ok : compatible keys b row = true) : compatible keys a row = true := by
  exact List.all_eq_true.mpr fun v hv ↦ List.all_eq_true.mp ok v (sub v hv)

/-- Additional consistent observations preserve a unanimous command. -/
theorem issue_more {pool tab pc cmd} {a b : Snapshot}
    (ok : issue pool tab pc a = some cmd) (sub : ∀ v ∈ a, v ∈ b)
    (alive : ∃ r ∈ tab.rows, compatible tab.keys b r = true) :
    issue pool tab pc b = some cmd := by
  apply (issue_iff ..).mpr
  obtain ⟨r,mem,yes⟩ := alive
  refine ⟨List.ne_nil_of_mem (List.mem_filter.mpr ⟨mem,yes⟩), ?_⟩
  intro other ho
  obtain ⟨member,agrees⟩ := List.mem_filter.mp ho
  exact ((issue_iff ..).mp ok).2 other (List.mem_filter.mpr ⟨member,compatible_subset sub agrees⟩)

variable {R : Type} [DecidableEq R] {p : Plan R}

structure Signal (p : Plan R) where
  source : Index p
  value : Observation
  reached : Std.HashMap Nat (Reach p source)

def guaranteed (j : Index p) (xs : List (Signal p)) : Snapshot :=
  (xs.filter fun x ↦ (requireBefore x.reached j).isSome).map Signal.value

def delivered (d : Nat → Nat) (j : Index p) (xs : List (Signal p)) : Snapshot :=
  (xs.filter fun x ↦ decide ((issued p d x.source).2 + (timed d p[x.source.val]).duration ≤
    (issued p d j).2)).map Signal.value

/-- At the retimed issue tick the observed bits authorize this exact command for every
factory-duration assignment. Independent signals may have arrived in a different order. -/
theorem issue_all_durations {pool tab pc cmd} (j : Index p) (xs : List (Signal p))
    (row : Binding) (member : row ∈ tab.rows)
    (consistent : compatible tab.keys (xs.map Signal.value) row = true)
    (ok : issue pool tab pc (guaranteed j xs) = some cmd) (d : Nat → Nat) :
    issue pool tab pc (delivered d j xs) = some cmd := by
  apply issue_more ok
  · intro v hv
    obtain ⟨x,hx,rfl⟩ := List.mem_map.mp hv
    obtain ⟨mem,known⟩ := List.mem_filter.mp hx
    cases h : requireBefore x.reached j with
    | none => simp [h] at known
    | some proof =>
      exact List.mem_map.mpr ⟨x,List.mem_filter.mpr ⟨mem,decide_eq_true (proof.down d)⟩,rfl⟩
  · refine ⟨row,member,compatible_subset ?_ consistent⟩
    intro v hv
    obtain ⟨x,hx,rfl⟩ := List.mem_map.mp hv
    exact List.mem_map.mpr ⟨x,(List.mem_filter.mp hx).1,rfl⟩

abbrev Work (p : Plan R) := List (Index p × HardwareInstruction)

def snapshots (xs : List (Signal p)) (d : Nat → Nat) (work : Work p) : List Snapshot :=
  work.map (fun w ↦ delivered d w.1 xs) ++ [xs.map Signal.value]

structure VerifiedLane (pool : Array Raw) (tab : Table) (xs : List (Signal p))
    (pc : Nat) (work : Work p) where
  early : Nat
  complete : ∀ d, canRun pool tab pc (snapshots xs d work) (work.map Prod.snd) = true

/-- Check each cursor against proven release edges, and halt at quiescence. Each successful
return carries a complete dispatch trace for every assignment of factory service times. -/
def checkLane (pool : Array Raw) (tab : Table) (xs : List (Signal p))
    (row : Binding) (mem : row ∈ tab.rows) (hc : compatible tab.keys (xs.map Signal.value) row = true) :
    (pc : Nat) → (work : Work p) → Except String (VerifiedLane pool tab xs pc work)
  | pc, [] => do
    if stop : issue pool tab pc (xs.map Signal.value) = some none then
      return ⟨0, fun _ ↦ by simp [snapshots,canRun,stop]⟩
    throw "module cannot halt after the final deliveries"
  | pc, (j,cmd)::tail => do
    let bits := guaranteed j xs
    if pass : issue pool tab pc bits = some (some cmd) then
      let rest ← checkLane pool tab xs row mem hc (pc+1) tail
      let early := if (tab.rows.filter (compatible tab.keys bits)).length > 1 then 1 else 0
      return ⟨early + rest.early, fun d ↦ by
        have ready := issue_all_durations j xs row mem hc pass d
        simpa [snapshots,canRun,ready] using rest.complete d⟩
    throw s!"local/{tab.owner}/{pc+1} relies on an outcome without a guaranteed delivery before issue"

/-- Every retimed clock dispatches the entire calibrated program of any row consistent with
the module's completed observations. The last query is a halt after all signals finish. -/
theorem retimed_trace_exact {pool tab pc} {xs : List (Signal p)} {work : Work p}
    (lane : VerifiedLane pool tab xs pc work)
    (row : Binding) (mem : row ∈ tab.rows) (raw : Raw) (ref : pool[row.target]? = some raw)
    (consistent : compatible tab.keys (xs.map Signal.value) row = true) (d : Nat → Nat) :
    canRun pool tab pc (snapshots xs d work) (work.map Prod.snd) = true ∧
      raw.execution.instructions.drop pc = work.map Prod.snd := by
  refine ⟨lane.complete d, trace_exact (lane.complete d) row mem raw ref ?_⟩
  intro seen hs
  rcases List.mem_append.mp hs with before | last
  · obtain ⟨w,_,rfl⟩ := List.mem_map.mp before
    apply compatible_subset _ consistent
    intro v hv
    obtain ⟨x,hx,rfl⟩ := List.mem_map.mp hv
    exact List.mem_map.mpr ⟨x,(List.mem_filter.mp hx).1,rfl⟩
  · simpa using (List.mem_singleton.mp last ▸ consistent : compatible tab.keys seen row = true)

abbrev Physical := NetworkRetiming.Resource

private def sources (p : Plan Physical) (ns : List EndpointClock.Event) (m : Circuit.Machine)
    (jobs : List Circuit.Job) : Except String (Std.HashMap Nat (List (Signal p))) := do
  let mut lanes : Std.HashMap Nat (List (Signal p)) := ∅
  unless ns.length == p.length do throw "observation events differ from the physical plan"
  let mut lastIssue : Std.HashMap Nat Nat := ∅
  for (node,i) in ns.zipIdx do
    if let some owner := node.module then lastIssue := lastIssue.insert owner i
  for (node,i) in ns.zip (List.finRange p.length) do
    unless ["factory","m1","m2"].contains node.kind do continue
    let some id := node.job | throw "observation has no job"
    let some job := jobs[id]? | throw "observation has no source gate"
    let [q,t] := job.gate.wires | throw "observation needs a two-qubit gate"
    let some a := m.homes[q]? | throw "missing control endpoint"
    let some b := m.homes[t]? | throw "missing target endpoint"
    let (name,k,v,owners) := match node.kind with
      | "factory" => ("pair",0,job.negative,[a,b])
      | "m1" => ("m1",1,job.m1,[b])
      | _ => ("m2",2,job.m2,[a])
    unless job.prep.isSome && node.key == s!"{name}/{id}" do throw "wrong observation producer"
    let last := owners.foldl (fun top owner ↦ max top (lastIssue.getD owner 0)) 0
    let signal : Signal p := ⟨i,(3*id+k,v),reachable p i last⟩
    for owner in owners do lanes := lanes.insert owner (signal :: lanes.getD owner [])
  return lanes

def verifyFile (input : Json) : Except String Json := do
  let base ← CausalFeedback.verifyFile input
  let network ← input.getObjVal? "network"
  let c ← network.getObjValAs? EndpointClock.Clock "clock"
  let rows ← NetworkRetiming.clockRows c
  let p := rows.map NetworkRetiming.Row.command
  let protocol ← ProtocolTiming.check network c.nodes p
  let circuit ← network.getObjVal? "circuit"
  let observations ← sources p c.nodes (← circuit.getObjValAs? Circuit.Machine "machine")
    (← circuit.getObjValAs? (List Circuit.Job) "jobs")
  let bank ← input.getObjVal? "bank"
  let pool ← bank.getObjValAs? (Array Raw) "programs"
  let tables ← bank.getObjValAs? (List Table) "tables"
  let indices := Std.HashMap.ofList ((c.nodes.map EndpointClock.Event.key).zip (List.finRange p.length))
  let mut count := 0
  let mut early := 0
  for ep in (← network.getObjValAs? (List Json) "endpoints") do
    let hw ← ep.getObjValAs? DeviceSchedule.Hardware "hardware"
    let code ← ep.getObjValAs? HardwareExecution "execution"
    let bound ← NetworkRetiming.checkBound hw 1 rows code.instructions
    let safe ← (DeviceRetiming.stableLane hw code.initial 0 1 code.instructions).mapError
      (s!"module {hw.module} retiming: {·}")
    have _ := fun d ↦ (NetworkRetiming.compiled_clock rows d).2.2 hw _ _ bound.down safe.down
    let some tab := tables.find? (·.owner == hw.module) | throw "missing local program table"
    let xs := (observations.getD hw.module []).filter fun x ↦ tab.keys.contains x.value.1
    let all := xs.map Signal.value
    unless (all.map Prod.fst).mergeSort == tab.keys.mergeSort do throw "missing local outcome source"
    let some row := tab.rows.attach.find? (fun r ↦ compatible tab.keys all r.val) | throw "no consistent hardware program"
    if hc : compatible tab.keys all row = true then
      let work ← code.instructions.zipIdx.mapM fun (cmd,pc) ↦ do
        let key := s!"local/{hw.module}/{pc+1}"
        let some j := indices[key]? | throw s!"missing native command {key}"
        return (j,cmd)
      let lane ← checkLane pool tab xs row.val row.property hc 0 work
      match ref : pool[row.val.target]? with
      | some raw =>
        have _ := retimed_trace_exact lane row.val row.property raw ref hc
        count := count + work.length
        early := early + lane.early
      | none => throw "missing selected native program"
    else throw "inconsistent local assignment"
  unless count == (← base.getObjValAs? Nat "issued") do throw "incomplete native retiming coverage"
  return Json.mkObj [("theorem",toJson (toString ``issue_all_durations)),
    ("traceTheorem",toJson (toString ``retimed_trace_exact)),
    ("clockTheorem",toJson (toString ``NetworkRetiming.compiled_clock)),
    ("protocolTheorem",toJson (toString ``ProtocolTiming.admitted_order)),
    ("commands",toJson p.length),("issued",toJson count),("multipleCompatibleWithGuaranteedReadouts",toJson early),
    ("protocolPrerequisites",toJson protocol),("causalDispatch",base)]

end QCCD.Distributed.RetimedDispatch

open Lean QCCD.Distributed.RetimedDispatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RETIMED_DISPATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
