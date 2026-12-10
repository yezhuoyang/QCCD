import ScheduledFeedback
import EndpointClock

namespace QCCD.Distributed.CausalFeedback

open Lean QCCD.Dynamic NativeLocalFeedback

abbrev Observation := Nat × Bool
abbrev Action := Option HardwareInstruction

def compatible (keys : List Nat) (seen : List Observation) (row : Binding) : Bool :=
  seen.all fun (k,v) ↦ !keys.contains k || row.trueKeys.contains k == v

/-- The position after the last instruction denotes a completed program. -/
def atCursor (pool : Array Raw) (pc : Nat) (row : Binding) : Option Action := do
  let program ← pool[row.target]?
  let code := program.execution.instructions
  guard (pc ≤ code.length)
  return code[pc]?

def issue (pool : Array Raw) (tab : Table) (pc : Nat) (seen : List Observation) : Option Action :=
  match tab.rows.filter (compatible tab.keys seen) with
  | [] => none
  | first :: rest => do
    let cmd ← atCursor pool pc first
    if rest.all (fun r ↦ decide (atCursor pool pc r = some cmd)) then some cmd else none

/-- Dispatch exactly when some local branch remains possible and every possible branch
agrees on the complete native command, including its calibration, or agrees to halt. -/
theorem issue_iff (pool : Array Raw) (tab : Table) (pc : Nat) (seen : List Observation)
    (cmd : Action) :
    issue pool tab pc seen = some cmd ↔
      tab.rows.filter (compatible tab.keys seen) ≠ [] ∧
      ∀ r ∈ tab.rows.filter (compatible tab.keys seen), atCursor pool pc r = some cmd := by
  unfold issue
  cases h : tab.rows.filter (compatible tab.keys seen) with
  | nil => simp
  | cons first rest =>
    cases e : atCursor pool pc first with
    | none => simp [e]
    | some next =>
      by_cases eq : next = cmd
      · subst cmd
        simp [e]
      · simp [e,eq]

abbrev Snapshot := List Observation

def canRun (pool : Array Raw) (tab : Table) : Nat → List Snapshot → List HardwareInstruction → Bool
  | pc, [last], [] => decide (issue pool tab pc last = some none)
  | pc, seen :: tail, cmd :: rest =>
    decide (issue pool tab pc seen = some (some cmd)) && canRun pool tab (pc+1) tail rest
  | _, _, _ => false

private theorem fetch {pool tab pc seen cmd} (h : issue pool tab pc seen = some cmd)
    (r : Binding) (mem : r ∈ tab.rows) (args : compatible tab.keys seen r = true)
    {raw : Raw} (ref : pool[r.target]? = some raw) : raw.execution.instructions[pc]? = cmd := by
  have hit := ((issue_iff ..).mp h).2 r (List.mem_filter.mpr ⟨mem,args⟩)
  by_cases bound : pc ≤ raw.execution.instructions.length
  · simpa [atCursor,ref,guard,bound] using hit
  · simp [atCursor,ref,guard,bound] at hit

/-- An entire successful causal dispatch equals the calibrated program of every row
consistent with what the module had observed at each issue and at termination. -/
theorem trace_exact {pool tab pc trail code} (ok : canRun pool tab pc trail code = true)
    (r : Binding) (mem : r ∈ tab.rows) (raw : Raw) (ref : pool[r.target]? = some raw)
    (consistent : ∀ seen ∈ trail, compatible tab.keys seen r = true) :
    raw.execution.instructions.drop pc = code := by
  induction code generalizing pc trail with
  | nil =>
    cases trail with
    | nil => simp [canRun] at ok
    | cons last tail =>
      cases tail with
      | cons x xs => simp [canRun] at ok
      | nil =>
        have stop : issue pool tab pc last = some none := by simpa [canRun] using ok
        exact List.drop_eq_nil_iff.mpr (List.getElem?_eq_none_iff.mp
          (fetch stop r mem (consistent last (by simp)) ref))
  | cons cmd rest ih =>
    cases trail with
    | nil => simp [canRun] at ok
    | cons seen tail =>
      have both : issue pool tab pc seen = some (some cmd) ∧ canRun pool tab (pc+1) tail rest = true := by
        simpa [canRun] using ok
      obtain ⟨lt,atHead⟩ := List.getElem?_eq_some_iff.mp
        (fetch both.1 r mem (consistent seen (by simp)) ref)
      rw [List.drop_eq_getElem_cons lt,atHead,ih both.2 (fun s hs ↦ consistent s (by simp [hs]))]

private def observe (m : Circuit.Machine) (jobs : List Circuit.Job) (e : EndpointClock.Event)
    (seen : Std.HashMap Nat (List Observation)) : Except String (Std.HashMap Nat (List Observation)) := do
  let some id := e.job | throw "feedback has no job"
  let some j := jobs[id]? | throw "feedback job is outside the circuit"
  unless j.prep.isSome && e.key == (if e.kind == "factory" then "pair" else e.kind) ++ "/" ++ toString id do
    throw "observation is not the remote job's delivery event"
  let [q,v] := j.gate.wires | throw "feedback requires two wires"
  let some a := m.homes[q]? | throw "missing control module"
  let some b := m.homes[v]? | throw "missing target module"
  let add (s : Std.HashMap Nat (List Observation)) (owner k : Nat) (value : Bool) :=
    s.insert owner ((k,value) :: s.getD owner [])
  match e.kind with
  | "factory" => return add (add seen a (3*id) j.negative) b (3*id) j.negative
  | "m1" => return add seen b (3*id+1) j.m1
  | "m2" => return add seen a (3*id+2) j.m2
  | _ => throw "unknown observation"

def verifyFile (input : Json) : Except String Json := do
  let network ← input.getObjVal? "network"
  let _ ← EndpointSemantics.verifyFile network
  let circuit ← network.getObjVal? "circuit"
  let mut request ← input.getObjVal? "bank"
  for key in ["machine","sourceGates","jobs"] do
    request := request.setObjVal! key (← circuit.getObjVal? key)
  let r ← fromJson? (α := ScheduledFeedback.Request) request
  let coverage ← ScheduledFeedback.verify r
  let rawDevices ← request.getObjValAs? (Array Json) "devices"
  let endpoints ← network.getObjValAs? (List Json) "endpoints"
  let mut active : Std.HashMap Nat (Table × HardwareExecution) := ∅
  for ep in endpoints do
    let hw ← ep.getObjVal? "hardware"
    let owner ← hw.getObjValAs? Nat "module"
    let some tab := r.tables.find? (·.owner == owner) | throw "module has no feedback table"
    let some dev := rawDevices[tab.deviceId]? | throw "missing installed module"
    unless hw.setObjVal! "module" (toJson 0) == dev do throw "clock uses another calibrated device"
    let code ← ep.getObjValAs? HardwareExecution "execution"
    unless code.initial == tab.initial && !active.contains owner do throw "invalid native lane register"
    active := active.insert owner (tab,code)
  unless active.size == r.tables.length do throw "clock omits a participating module"
  let events ← EndpointClock.timeline (← network.getObjValAs? EndpointClock.Clock "clock")
  let mut seen : Std.HashMap Nat (List Observation) := ∅
  let mut cursor : Std.HashMap Nat Nat := ∅
  let mut histories : Std.HashMap Nat (List Snapshot) := ∅
  let mut issued := 0
  for (e,t) in events do
    if ["factory","m1","m2"].contains e.kind then
      seen ← observe r.machine r.jobs e seen
    else if let some i := e.instruction then
      if e.kind == "cool" || e.kind == "init" then continue
      let some owner := e.module | throw "instruction lacks module"
      let some (tab,code) := active[owner]? | throw "instruction belongs to another device"
      let pc := cursor.getD owner 0
      let some raw := code.instructions[pc]? | throw "unexpected instruction after program end"
      unless i == pc+1 do throw "clock does not issue native instructions in cursor order"
      if issue r.programs tab pc (seen.getD owner []) = some (some raw) then
        histories := histories.insert owner (seen.getD owner [] :: histories.getD owner [])
        cursor := cursor.insert owner (pc+1)
        issued := issued+1
      else throw s!"module {owner} instruction {i} at {t} ns requires an unavailable outcome"
  let mut lanes := #[]
  for tab in r.tables do
    let owner := tab.owner
    let some (_,code) := active[owner]? | throw "missing dispatched module"
    let pc := cursor.getD owner 0
    unless pc == code.instructions.length && issue r.programs tab pc (seen.getD owner []) == some none do
      throw "native lane cannot terminate on its delivered outcomes"
    let trail := (seen.getD owner [] :: histories.getD owner []).reverse
    if h : canRun r.programs tab 0 trail code.instructions = true then
      have _ := trace_exact h
    else throw "native lane disagrees with its complete causal trace"
    let early := (histories.getD owner []).countP fun s ↦
      (tab.rows.filter (compatible tab.keys s)).length > 1
    lanes := lanes.push (Json.mkObj [("module",toJson owner),("issued",toJson pc),
      ("beforeAllReadouts",toJson early)])
  return Json.mkObj [("theorem",toJson (toString ``issue_iff)),("issued",toJson issued),
    ("traceTheorem",toJson (toString ``trace_exact)),("modules",toJson active.size),
    ("lanes",Json.arr lanes),("coverage",coverage)]

end QCCD.Distributed.CausalFeedback

open Lean QCCD.Distributed.CausalFeedback in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CAUSAL_FEEDBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind QCCD.Distributed.CausalFeedback.verifyFile)).compress
