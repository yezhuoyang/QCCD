import ClockPrecedence
import EndpointSemantics

/-! Recover the prerequisites of a native Bell protocol from its endpoint QASM and raw
instructions, and admit them for every valuation of the factory durations. -/
namespace QCCD.Distributed.ProtocolTiming

open Lean QCCD.Dynamic ClockPrecedence

abbrev Requests := Array (String × String)

def localRequests (hw : Nat) (ep : HardwareExecution) (m : Circuit.Machine) (jobs : List Circuit.Job)
    (nodes : Std.HashMap String EndpointClock.Event) : Except String Requests := do
  let calls := EndpointClock.remotes m jobs hw
  let byJob := Std.HashMap.ofList (calls.map fun r ↦ (r.id,r))
  let commands := EndpointProjection.commands m jobs hw
  let (bundle,root) ← EndpointSemantics.sourceBundle (EndpointProjection.endpoint m jobs hw)
  let parsed ← QCCD.OpenQASM.Includes.resolveIncludes bundle root
  let origins := parsed.entries.zipIdx.filterMap fun (e,k) ↦
    match e.statement with | .operation _ => some k | _ => none
  unless origins.length == commands.length do throw "missing projected endpoint statement"
  let source := Std.HashMap.ofList (origins.zip commands)
  let mut pending : Std.HashMap Nat (List EndpointClock.Remote) := ∅
  for r in calls.reverse do pending := pending.insert r.ion (r :: pending.getD r.ion [])
  let mut reads : Std.HashMap Nat String := ∅
  let mut required := #[]
  for (ins,k) in ep.instructions.zipIdx do
    let key := s!"local/{hw}/{k+1}"
    let some node := nodes[key]? | throw s!"missing native instruction {key}"
    unless node.module == some hw && node.instruction == some (k+1) do
      throw s!"invalid native identity {key}"
    for op in ins.project do
      let some cmd := source[op.origin.statement]? | throw s!"missing pulse provenance at {key}"
      unless node.job == some cmd.job do throw s!"wrong projected job at {key}"
      if byJob.contains cmd.job then
        required := required.push (s!"pair/{cmd.job}",key)
        match op with
        | .pulse .. | .measure .. => required := required.push (key,s!"done/{cmd.job}")
        | _ => pure ()
      if let some feedback := cmd.feedback then required := required.push (s!"{feedback}/{cmd.job}",key)
    match ins with
    | .transport moves =>
      for move in moves do
        if let some queue := pending[move.ion]? then
          let r::_ := queue | throw s!"movement of retired Bell ion at {key}"
          unless node.job == some r.id do throw s!"transport belongs to another Bell usage at {key}"
          required := required.push (s!"pair/{r.id}",key)
    | .readout _ ion bit .. =>
      let r::_ := pending.getD ion [] | throw s!"readout has no active Bell slot at {key}"
      unless node.job == some r.id && bit == r.bit && !reads.contains r.id do
        throw s!"incorrect Bell readout at {key}"
      reads := reads.insert r.id key
      let sent := if r.control then "m1" else "m2"
      required := required.push (key,s!"{sent}/{r.id}")
    | .pump _ ion .. =>
      let r::rest := pending.getD ion [] | throw s!"reset has no active Bell slot at {key}"
      let some read := reads[r.id]? | throw s!"reset without Bell readout at {key}"
      unless node.job == some r.id do throw s!"reset belongs to another Bell usage at {key}"
      pending := pending.insert ion rest
      let release := s!"returned/{r.id}/{hw}"
      let some n := nodes[release]? | throw s!"missing Bell slot return {release}"
      unless n.kind == "returned" && n.job == some r.id && n.module.isNone do
        throw s!"incorrect Bell slot return {release}"
      required := (required.push (read,key)).push (key,release)
      if let next::_ := rest then required := required.push (release,s!"pair/{next.id}")
    | _ => pure ()
  unless pending.toList.all (fun entry ↦ entry.2.isEmpty) do throw "unreturned Bell slot"
  return required

variable {R : Type} [DecidableEq R] [Hashable R]

abbrev Names (p : Plan R) := Std.HashMap String (Index p)

def NamedBefore (p : Plan R) (names : Names p) (a b : String) :=
  ∃ i j, names[a]? = some i ∧ names[b]? = some j ∧ Before p i j

private def consumers (p : Plan R) (names : Names p) (a : String) (i : Index p)
    (source : names[a]? = some i) (known : Std.HashMap Nat (Reach p i)) : (bs : List String) →
    Except String (PLift (∀ b ∈ bs, NamedBefore p names a b))
  | [] => return ⟨by simp⟩
  | b::bs => do
    match dest : names[b]? with
    | none => throw s!"missing protocol consumer {b}"
    | some j =>
      let some h := requireBefore known j
        | throw s!"missing causal path from {a} completion to {b} start"
      let tail ← consumers p names a i source known bs
      return ⟨by
        intro k member
        rcases List.mem_cons.mp member with rfl | rest
        · exact ⟨i,j,source,dest,h.down⟩
        · exact tail.down k rest⟩

def checkGroups (p : Plan R) (names : Names p) : (groups : List (String × List String)) →
    Except String (PLift (∀ g ∈ groups, ∀ b ∈ g.2, NamedBefore p names g.1 b))
  | [] => return ⟨by simp⟩
  | (a,bs)::gs => do
    match source : names[a]? with
    | none => throw s!"missing protocol producer {a}"
    | some i =>
      let last := bs.foldl (fun last b ↦ max last ((names[b]?).map Fin.val |>.getD 0)) 0
      let covered ← consumers p names a i source (reachable p i last) bs
      let tail ← checkGroups p names gs
      return ⟨by
        intro g member
        rcases List.mem_cons.mp member with rfl | rest
        · exact covered.down
        · exact tail.down g rest⟩

/-- Acceptance proves that every named prerequisite finishes before its consumer
starts on QCCDCert's parallel clock, for every assignment of factory durations. -/
theorem admitted_order {p : Plan R} {names : Names p} {groups}
    (ok : (checkGroups p names groups).isOk = true) :
    ∀ g ∈ groups, ∀ b ∈ g.2, NamedBefore p names g.1 b := by
  cases result : checkGroups p names groups with
  | error msg => rw [result] at ok; contradiction
  | ok proof => exact proof.down

def check (w : Json) (ns : List EndpointClock.Event) (p : Plan R) : Except String Nat := do
  unless ns.length == p.length do throw "unbound protocol clock"
  let names := Std.HashMap.ofList ((ns.map EndpointClock.Event.key).zip (List.finRange p.length))
  let nodes := Std.HashMap.ofList (ns.map fun n ↦ (n.key,n))
  let run ← w.getObjVal? "circuit"
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let machine ← run.getObjValAs? Circuit.Machine "machine"
  let mut required := #[]
  for (job,id) in jobs.zipIdx do
    if job.prep.isSome then
      for kind in ["pair","m1","m2","done"] do
        let key := s!"{kind}/{id}"
        let some n := nodes[key]? | throw s!"missing remote protocol event {key}"
        unless n.job == some id && n.module.isNone &&
            n.kind == (if kind == "pair" then "factory" else kind) do
          throw s!"incorrect remote protocol identity {key}"
      required := (required.push (s!"m1/{id}",s!"done/{id}")).push (s!"m2/{id}",s!"done/{id}")
  let mut owners := #[]
  for ep in (← w.getObjValAs? (List Json) "endpoints") do
    let hw ← (← ep.getObjVal? "hardware").getObjValAs? Nat "module"
    owners := owners.push hw
    let raw ← ep.getObjValAs? HardwareExecution "execution"
    unless (← ep.getObjValAs? String "source") == EndpointProjection.endpoint machine jobs hw do
      throw s!"incorrect projected source on module {hw}"
    required := required ++ (← localRequests hw raw machine jobs nodes)
  unless owners.toList.mergeSort == EndpointProjection.modules machine jobs do
    throw "protocol clock does not cover the scheduled endpoints"
  let mut groups : Std.HashMap String (List String) := ∅
  let mut seen : Std.HashSet (String × String) := ∅
  for (a,b) in required do
    unless seen.contains (a,b) do
      seen := seen.insert (a,b)
      groups := groups.insert a (b :: groups.getD a [])
  let _ ← checkGroups p names groups.toList
  return seen.size

end QCCD.Distributed.ProtocolTiming
