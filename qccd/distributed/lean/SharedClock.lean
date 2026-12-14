import NativeClock
import FactoryResources

namespace QCCD.Distributed.SharedClock

open Lean NativeClock QCCD.Dynamic.Parallel

structure Step extends Node where
  kind : String
  job : Option Nat
  module : Option Nat
  deriving FromJson

structure Lease where
  endpoint : Nat × Nat
  beginTime : Nat
  ready : Nat
  measured : Nat
  reset : Nat
  released : Nat

structure Endpoint where
  module : Nat
  ports : List String
  gateSites : List String
  deriving FromJson

/-- A factory owns each named output from its first attempt through reset completion.
    Equal addresses can meet at an endpoint of their half-open intervals. -/
def Safe (leases : List Lease) : Prop :=
  (∀ l ∈ leases, l.beginTime ≤ l.ready ∧ l.ready ≤ l.measured ∧
    l.measured ≤ l.reset ∧ l.reset ≤ l.released) ∧
  leases.Pairwise (fun a b ↦ a.endpoint = b.endpoint →
    a.released ≤ b.beginTime ∨ b.released ≤ a.beginTime)

instance (ls : List Lease) : Decidable (Safe ls) := by unfold Safe; infer_instance

def admit (nodes : List Node) (ls : List Lease) :=
  if Safe ls then compileClock nodes else none

theorem shared_sound {nodes ls clock} (ok : admit nodes ls = some clock) :
    Safe ls ∧ WellOrdered [] nodes ∧ clock.map Prod.fst = nodes.map (event nodes) ∧
    clock.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2) := by
  unfold admit at ok
  split at ok
  next h => exact ⟨h, clock_sound ok⟩
  next => contradiction

abbrev Timed := Step × Nat

private def one (steps : List Timed) (p : Step → Bool) : Except String Timed := do
  let [s] := steps.filter (fun s ↦ p s.1) | throw "expected exactly one physical event"
  return s

private def finish (s : Timed) := s.2 + s.1.ns

private def lease (steps : List Timed) (layout : List Endpoint) (i m slot : Nat)
    (lanes : FactoryResources.Lanes) (role : String) (factory : Timed) :
    Except String Lease := do
  let [ep] := layout.filter (·.module == m) | throw "missing or ambiguous module layout"
  unless ep.ports.Nodup do throw "distinct slots name the same physical port"
  let some port := ep.ports[slot]? | throw "unknown output port"
  let site := s!"site/{m}/{port}"
  unless factory.1.locks.contains site && factory.1.locks.contains (FactoryResources.lock lanes m slot) do
    throw "factory does not reserve its endpoint"
  let onLane := fun (s : Step) ↦ s.job == some i && s.module == some m
  let readout ← one steps fun s ↦ onLane s && s.kind == "measure"
  let recycle ← one steps fun s ↦ onLane s && s.kind == "reset"
  let msg ← one steps fun s ↦ s.key == s!"{role}/{i}"
  let ret ← one steps fun s ↦ s.key == s!"returned/{i}/{m}"
  unless (ep.gateSites.any fun g ↦ readout.1.locks.contains s!"site/{m}/{g}") &&
    recycle.1.locks.contains site &&
    msg.1.parents == [readout.1.key] && ret.1.parents == [recycle.1.key] &&
    ret.1.kind == "returned" && ret.2 == finish recycle && ret.1.ns == 0 &&
    finish readout ≤ recycle.2 do throw "unbound readout, message or recycling event"
  return ⟨(m, slot), factory.2, finish factory, readout.2, recycle.2, finish recycle⟩

private def check (j : Json) : Except String Json := do
  let steps ← j.getObjValAs? (List Step) "nodes"
  let layout ← j.getObjValAs? (List Endpoint) "layout"
  let nodes := steps.map Step.toNode
  match hc : compileClock nodes with
  | none => throw "invalid physical dependency graph"
  | some clock =>
    let starts := clock.map Prod.snd
    let timed := steps.zip starts
    let run ← j.getObjVal? "circuit"
    let machine ← run.getObjVal? "machine"
    let homes ← machine.getObjValAs? (List Nat) "homes"
    let caps ← machine.getObjValAs? (List Nat) "slots"
    let lanes : FactoryResources.Lanes ← fromJson? ((machine.getObjVal? "factoryLanes").toOption.getD Json.null)
    unless FactoryResources.valid lanes caps do throw "invalid preparation lane map"
    let links ← machine.getObjValAs? (List Json) "links"
    let jobs ← run.getObjValAs? (List Json) "jobs"
    let mut ls := []
    for (job, i) in jobs.zipIdx do
      let prep ← job.getObjVal? "prep"
      if prep == Json.null then continue
      let [q,r] ← (← job.getObjVal? "gate").getObjValAs? (List Nat) "wires" | throw "invalid remote gate"
      let some a := homes[q]? | throw "unknown control"
      let some b := homes[r]? | throw "unknown target"
      let [sa,sb] ← prep.getObjValAs? (List Nat) "slots" | throw "invalid slot assignment"
      unless a != b && sa < caps[a]?.getD 0 && sb < caps[b]?.getD 0 do throw "invalid remote addresses"
      let channels ← links.filterM fun l ↦ do
        return (← l.getObjValAs? Nat "a") == min a b && (← l.getObjValAs? Nat "b") == max a b
      let [link] := channels | throw "missing or ambiguous channel"
      let channel ← link.getObjValAs? Nat "channel"
      let factory ← one timed fun s ↦ s.key == s!"pair/{i}"
      let durations ← (← prep.getObjValAs? (List Json) "attempts").mapM (·.getObjValAs? Nat "durationNs")
      unless factory.1.kind == "factory" && factory.1.job == some i &&
        factory.1.locks.contains s!"optical/{channel}" && !durations.isEmpty &&
        durations.all (· > 0) && factory.1.ns == durations.sum do throw "invalid physical factory interval"
      ls := (← lease timed layout i a sa lanes "m1" factory) ::
        (← lease timed layout i b sb lanes "m2" factory) :: ls
    unless (steps.filter (·.kind == "factory")).length * 2 == ls.length do throw "extra factory event"
    unless (steps.filter (·.kind == "reset")).length == ls.length do throw "extra reset event"
    if h : Safe ls then
      have accepted : admit nodes ls = some clock := by simp [admit, h, hc]
      have _ := shared_sound accepted
      return Json.mkObj [("theorem", toJson "QCCD.Distributed.SharedClock.shared_sound"),
        ("leases", toJson ls.length), ("starts", toJson starts)]
    else throw "a work ion is reused before it is returned"

end QCCD.Distributed.SharedClock

open Lean in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SHARED_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind QCCD.Distributed.SharedClock.check with
    | .ok result => IO.println result.compress
    | .error e => throw (IO.userError e)
