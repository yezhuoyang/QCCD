import EndpointProjection
import QCCD.Dynamic.Hardware

/-! Locate network interactions on the same timestamped native lanes that Studio simulates. -/
namespace QCCD.Distributed.EndpointClock

open Lean QCCD.Dynamic

structure Event where
  key : String
  kind : String
  ns : Nat
  parents : List String
  locks : List String
  module : Option Nat := none
  instruction : Option Nat := none
  job : Option Nat := none
  deriving FromJson

structure Clock where
  nodes : List Event
  starts : List Nat
  deriving FromJson

structure Hook where
  kind : String
  job : Nat
  tick : Nat
  slot : Nat
  ion : Nat
  value : Option Bool
  order : Nat := 0
  deriving DecidableEq, ToJson

def network (kind : String) := ["factory","m1","m2","returned"].contains kind

/-- Native effects use Studio's instruction-start convention. A completed delivery is visible
to an instruction starting at the same tick. Equal-priority ties retain the issue order. -/
def timeline (c : Clock) : Except String (List (Event × Nat)) := do
  unless c.nodes.length == c.starts.length do throw "clock has missing start times"
  let mut finish : Std.HashMap String Nat := ∅
  let mut free : Std.HashMap String Nat := ∅
  let mut events := #[]
  for (e,t) in c.nodes.zip c.starts do
    if finish.contains e.key then throw "duplicate clock event"
    let mut earliest := 0
    for parent in e.parents do
      let some p := finish[parent]? | throw "missing clock predecessor"
      earliest := max earliest p
    for resource in e.locks do earliest := max earliest (free.getD resource 0)
    unless earliest == t do throw "clock disagrees with dependency or resource release"
    let endTick := t + e.ns
    finish := finish.insert e.key endTick
    for resource in e.locks do free := free.insert resource endTick
    events := events.push (e, if network e.kind then endTick else t)
  return events.toList.mergeSort (fun a b ↦
    2 * a.2 + (if network a.1.kind then 0 else 1) ≤
    2 * b.2 + (if network b.1.kind then 0 else 1))

structure Remote where
  id : Nat
  control : Bool
  slot : Nat
  ion : Nat
  bit : Nat
  negative : Bool
  m1 : Bool
  m2 : Bool
  productionNs : Nat
  channel : Nat

def remotes (m : Circuit.Machine) (jobs : List Circuit.Job) (owner : Nat) : List Remote :=
  let slots := EndpointProjection.usedSlots m jobs owner
  let ordered := TimeOrder.byStart (fun (x : Circuit.Job × Nat) ↦ x.1.startNs) jobs.zipIdx
  ordered.filterMap fun (j,id) ↦ do
    let p ← j.prep
    let [c,t] := j.gate.wires | none
    let control := m.homes[c]? == some owner
    if !control && m.homes[t]? != some owner then none else
      let slot := if control then p.slots.1 else p.slots.2
      let bit := slots.idxOf slot
      let link ← Circuit.link m (← m.homes[c]?) (← m.homes[t]?)
      some ⟨id,control,slot,m.homes.count owner + bit,bit,j.negative,j.m1,j.m2,
        (p.attempts.map Circuit.Attempt.durationNs).sum,link.channel⟩

def Remote.hook (r : Remote) (kind : String) (tick : Nat) (value : Option Bool) : Hook :=
  ⟨kind,r.id,tick,r.slot,r.ion,value,0⟩

/-- Each pair contributes one injection, one local readout, one incoming feedback bit and
one slot return on each participating module. Readout identities follow the actual raw lane. -/
def cuts (m : Circuit.Machine) (jobs : List Circuit.Job) (owner : Nat)
    (code : List HardwareInstruction) (commands : Std.HashMap Nat EndpointProjection.Command)
    (events : List (Event × Nat)) :
    Except String (List (Nat × Hook)) := do
  let calls := remotes m jobs owner
  let mut reads := calls
  let mut resets := calls
  let lookup := Std.HashMap.ofList (calls.map fun r ↦ (r.id,r))
  let mut lane := code
  let mut count := 0
  let mut previous := 0
  let mut laneFree := 0
  let mut result := #[]
  let mut seen : Std.HashSet (Nat × String) := ∅
  let mut live : Std.HashMap Nat Nat := ∅
  let mut readKeys : Std.HashMap Nat String := ∅
  let mut resetKeys : Std.HashMap Nat String := ∅
  for ((e,t),order) in events.zipIdx do
    let mut hook : Option Hook := none
    if e.module == some owner then
      unless e.locks.contains s!"lane/{owner}" && laneFree ≤ t do throw "overlapping or unreserved module lane"
      laneFree := t + e.ns
    if e.module == some owner && !(["cool","init"].contains e.kind) then
      let ins :: rest := lane | throw "extra native clock instruction"
      count := count + 1
      lane := rest
      unless e.key == s!"local/{owner}/{count}" && e.instruction == some count do
        throw "clock reordered the endpoint's raw program"
      let kind := match ins with
        | .transport .. => "simd"
        | .pulse .. | .broadcast .. => "gate"
        | .readout .. => "measure"
        | .pump .. => "reset"
        | _ => "barrier"
      unless e.kind == kind do throw "clock mislabels a native instruction"
      for p in ins.project do
        let some stmt := commands[p.origin.statement]? | throw "pulse has no endpoint source statement"
        unless e.job == some stmt.job do throw "clock assigned a native effect to another source gate"
        if lookup.contains stmt.job && !seen.contains (stmt.job,"pair") then
          throw "native operation issued before pair arrival"
        if let some needed := stmt.feedback then
          unless seen.contains (stmt.job,needed) do throw "native operation issued before feedback arrived"
      match ins with
      | .readout _ ion bit .. =>
        let r :: later := reads | throw "unexpected endpoint readout"
        unless e.kind == "measure" && e.job == some r.id && ion == r.ion && bit == r.bit do
          throw "readout belongs to another ion, bit or Bell pair"
        unless live[r.slot]? == some r.id do throw "readout without a live Bell pair"
        reads := later
        readKeys := readKeys.insert r.id e.key
        hook := some (r.hook "read" t (some (if r.control then r.m1 else r.m2)))
      | .pump _ ion .. =>
        let r :: later := resets | throw "unexpected endpoint reset"
        unless e.kind == "reset" && e.job == some r.id && ion == r.ion do
          throw "reset belongs to another ion or Bell pair"
        unless readKeys.contains r.id do throw "slot reset precedes its readout"
        resetKeys := resetKeys.insert r.id e.key
        resets := later
      | _ => pure ()
    else if network e.kind then
      let some id := e.job | throw "network event has no job"
      if let some r := lookup[id]? then
        let feedback := if r.control then "m2" else "m1"
        if e.kind == "factory" && e.key == s!"pair/{id}" then
          unless e.ns == r.productionNs && e.locks.contains (FactoryResources.lock m.factoryLanes owner r.slot) &&
            e.locks.contains s!"optical/{r.channel}" do throw "invalid factory duration or channel reservation"
          if live.contains r.slot then throw "factory overwrote a live Bell slot"
          live := live.insert r.slot id
          hook := some (r.hook "pair" t (some r.negative))
        else if e.kind == feedback && e.key == s!"{feedback}/{id}" then
          hook := some (r.hook feedback t (some (if r.control then r.m2 else r.m1)))
        else if (e.kind == "m1" || e.kind == "m2") && e.kind != feedback then
          unless e.key == s!"{e.kind}/{id}" && e.parents.head? == readKeys[id]? &&
            e.parents.length == 1 && readKeys.contains id do throw "message lacks its source readout"
        else if e.kind == "returned" && e.key == s!"returned/{id}/{owner}" then
          unless live[r.slot]? == some id && resetKeys.contains id && e.parents.length == 1 &&
            e.parents.head? == resetKeys[id]? do throw "slot return lacks its physical reset"
          live := live.erase r.slot
          hook := some (r.hook "return" t none)
    if let some h := hook then
      if seen.contains (h.job,h.kind) then throw "duplicate endpoint interaction"
      seen := seen.insert (h.job,h.kind)
      result := result.push (count - previous,{h with order := order})
      previous := count
  unless lane.isEmpty && reads.isEmpty && resets.isEmpty && live.isEmpty &&
      result.size == 4*calls.length do
    throw "clock omitted native instructions or network interactions"
  return result.toList

end QCCD.Distributed.EndpointClock
