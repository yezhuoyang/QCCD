import OpenService
import ControllerClock
import NativeControllerTrace
import RetimedChannel
import SourceRequests

/-! Compare the calibrated native instructions and the retimed quantum executions attached
to the same QCCDCert network witnesses, with source-level Bell request identities. -/
namespace QCCD.Distributed.NativeOpenService

open Lean DurationComparison OpenService PolicyComparison

def fixedBranch (p : Profile m) (keys : List Nat) : Policy m :=
  ⟨p.index, keys, fun _ ↦ p, fun _ _ _ ↦ rfl⟩

structure Device where
  net : Json
  data : Nat
  physical : Nat
  remote : Nat
  gates : List OpenQASM.Normalized.Gate
  instrument : RetimedChannel.Instrument data physical remote gates
  verified : RetimedChannel.checkedArm net data physical remote gates = .ok instrument
  trace : ControllerCommands.Branch
  extracted : NativeControllerTrace.extract net = .ok trace
  requests : SourceRequests.Requests
  identified : (do
    let run ← net.getObjVal? "circuit"
    let (tr, spans) ← SourceRequests.translation run
    SourceRequests.physicalRequests run tr spans) = .ok requests

def readDevice (net : Json) : Except String Device := do
  let run ← net.getObjVal? "circuit"
  let (tr, _) ← SourceRequests.translation run
  let cert ← NetworkSemantics.checkedFile net
  let gs := tr.original.gates
  let identify := do
    let circuit ← net.getObjVal? "circuit"
    let (source, spans) ← SourceRequests.translation circuit
    SourceRequests.physicalRequests circuit source spans
  match hi : RetimedChannel.checkedArm net cert.data cert.physical cert.remote gs,
      ht : NativeControllerTrace.extract net, hr : identify with
  | .ok arm, .ok trace, .ok rs =>
    return ⟨net, cert.data, cert.physical, cert.remote, gs, arm, hi, trace, ht, rs, hr⟩
  | .error e, _, _ | _, .error e, _ | _, _, .error e => throw e

structure Arm (p : Profile m) where
  device : Device
  keys : List Nat
  installed : ControllerClock.Installed (fixedBranch p keys)
  fromTrace : installed.code = device.trace.commands.map ControllerCommands.Entry.native
  labels : List SourceRequests.Label
  named : ∀ r ∈ device.requests, SourceRequests.Names labels r.2 (installed.job r.1)

def Arm.finish {p : Profile m} (a : Arm p) (d : Nat → Nat) :=
  physical m a.installed.code (d ∘ a.installed.job)

/-- This program's native operations on any legal input and reference system implement
the signed branch of its original source at the very same Bell durations as its clock. -/
def Arm.execution {p : Profile m} (a : Arm p) (d : Nat → Nat) :
    NetworkCircuit.Execution a.device.data a.device.physical a.device.remote a.device.gates :=
  a.device.instrument.atClock (d ∘ a.installed.job)

theorem Arm.finish_exact {p : Profile m} (a : Arm p) (d : Nat → Nat) :
    physical m p.code d = a.finish d :=
  ControllerClock.native_elapsed (fixedBranch p a.keys) a.installed.actual a.installed.actual
    a.installed.job d a.installed.code a.installed.bound (fun _ _ ↦ rfl)

def Realizes {base : Nat → Nat} {p q : Profile m} (a : Arm p) (b : Arm q) :
    ClockBound base p q → Prop
  | .finite w _ _ => ∀ d, (∀ i, base i ≤ d i) →
      a.finish d + b.finish w ≤ a.finish w + b.finish d
  | .unlimited jobs offset _ => ∀ k, let w := fun i ↦ base i + if i ∈ jobs then offset + k + 1 else 0
      b.finish w + k < a.finish w

theorem installed_bound {base : Nat → Nat} {p q : Profile m} (a : Arm p) (b : Arm q)
    (result : ClockBound base p q) : Realizes a b result := by
  cases result with
  | finite w admissible bound => simpa only [Realizes, a.finish_exact, b.finish_exact] using bound
  | unlimited jobs offset ray => simpa only [Realizes, a.finish_exact, b.finish_exact] using ray

private instance : DecidableEq (RetryClock.Command ControllerCommands.Resource) := fun a b ↦
  decidable_of_iff (ControllerCommands.pack a = ControllerCommands.pack b)
    ⟨fun h ↦ by simpa only [ControllerCommands.native_pack] using congrArg ControllerCommands.Entry.native h,
     fun h ↦ congrArg ControllerCommands.pack h⟩

def bind (p : Profile m) (device : Device) (labels : List SourceRequests.Label)
    (mapping : SourceRequests.Mapping) : Except String (Arm p) := do
  let names ← SourceRequests.bindNames labels device.requests mapping
  let requests := mapping.map Prod.snd
  let keys := requests.flatMap fun j ↦ [3*j, 3*j+1, 3*j+2]
  let bound ← ControllerClock.checkBranch (fixedBranch p keys) (mapping.map Prod.fst) requests device.trace
  if same : bound.code = device.trace.commands.map ControllerCommands.Entry.native then
    if ids : ∀ r ∈ device.requests, bound.job r.1 = (mapping.lookup r.1).getD r.1 then
      have assigned : ∀ r ∈ device.requests, SourceRequests.Names labels r.2 (bound.job r.1) := by
        intro r hr
        obtain ⟨i, hi, identity⟩ := names.down.assigned r hr
        rw [ids r hr, hi]
        exact identity
      return ⟨device, keys, bound, same, labels, assigned⟩
  throw "installed code or Bell services differ from the checked native arm"

def compareArms {base : Nat → Nat} {p q : Profile m} (a : Arm p) (b : Arm q) :
    {v : ClockBound base p q // Realizes a b v} :=
  ⟨compareClocks base p q, installed_bound a b _⟩

def solve (j : Json) : Except String Json := do
  let [a, b] ← j.getObjValAs? (List Json) "cases" | throw "expected two native networks"
  let [ma, mb] ← j.getObjValAs? (List SourceRequests.Mapping) "mappings" | throw "expected two source mappings"
  let requests ← j.getObjVal? "requests"
  let sources ← SourceRequests.verify (Json.mkObj [("runs", toJson [← a.getObjVal? "circuit", ← b.getObjVal? "circuit"]),
    ("requests", requests), ("mappings", toJson [ma, mb]), ("fixedFeedback", toJson true)])
  let da ← readDevice a
  let db ← readDevice b
  let raw ← j.getObjValAs? (List (List RetryClock.Step)) "plans"
  let [ca, cb] ← raw.mapM RetryClock.planOf | throw "expected two issue orders"
  let floors ← j.getObjValAs? (List Floor) "floors"
  let ids := floors.map Floor.job
  let labels ← fromJson? (α := List SourceRequests.Label) requests
  unless ids.Nodup && ids.mergeSort = (labels.map SourceRequests.Label.job).mergeSort do
    throw "service floors differ from the source requests"
  let base i := ((floors.find? (fun f ↦ f.job == i)).map Floor.minimumNs).getD 0
  let probe ← j.getObjValAs? Nat "probeNs"
  let objective := fun m ↦ do
    let p ← profile m 0 ca
    let q ← profile m 1 cb
    let left ← bind p da labels ma
    let right ← bind q db labels mb
    pure (Json.mkObj [("firstMinusSecond", report p q ids probe (compareArms (base := base) left right).val),
      ("secondMinusFirst", report q p ids probe (compareArms (base := base) right left).val)])
  return Json.mkObj [("theorem", toJson (toString ``installed_bound)),
    ("clockTheorem", toJson (toString ``compareClocks)),
    ("execution", toJson (toString ``Arm.execution)), ("sourceRequests", sources),
    ("dataReady", ← objective false), ("allReturned", ← objective true)]

end QCCD.Distributed.NativeOpenService

open Lean QCCD.Distributed.NativeOpenService in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_OPEN_SERVICE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind solve)).compress
