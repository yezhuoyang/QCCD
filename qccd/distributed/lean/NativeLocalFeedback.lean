import LocalFeedback
import EndpointSemantics

namespace QCCD.Distributed.NativeLocalFeedback

open Lean Dynamic OpenQASM Circuit LocalFeedback EndpointSemantics

structure Raw where
  text : String
  deviceId : Nat
  execution : HardwareExecution
  deriving FromJson

structure Entry (devices : Array EndpointSemantics.Hardware) extends Raw where
  hw : EndpointSemantics.Hardware
  bound : devices[deviceId]? = some hw
  bundle : Includes.Bundle
  root : Includes.UnitId
  parsed : sourceBundle text = .ok (bundle,root)
  checked : Checked hw execution bundle root
  scalar : execution.instructions.all individual = true

private def ensure (p : Prop) [Decidable p] (msg : String) : Except String (PLift p) :=
  if h : p then .ok ⟨h⟩ else .error msg

def readEntry (devices : Array EndpointSemantics.Hardware) (raw : Raw) : Except String (Entry devices) := do
  let ⟨hw,bound⟩ ← show Except String {h // devices[raw.deviceId]? = some h} from
    match devices[raw.deviceId]? with
    | none => .error "missing linked device"
    | some hw => .ok ⟨hw,rfl⟩
  let ep := raw.execution
  let ⟨sc⟩ ← ensure (ep.instructions.all individual = true) "distributed program uses a broadcast"
  let ⟨hd⟩ ← ensure (DeviceWellFormed hw.device) "invalid linked device"
  let ⟨hi⟩ ← ensure (InitialLegal hw.device hw.rules hw.qubits ep.initial) "invalid starting configuration"
  let ⟨legal⟩ ← checkRun hw ep.initial 0 ep.instructions
  match h : sourceBundle raw.text with
  | .error msg => throw msg
  | .ok (bundle,root) =>
    let v ← checkSource (show VerifiedModule hw ep from ⟨hd,hi,legal⟩) bundle root
    return ⟨raw,hw,bound,bundle,root,h,v,sc⟩

structure Binding where
  trueKeys : List Nat
  target : Nat
  deriving FromJson
structure Table where
  owner : Nat
  deviceId : Nat
  initial : Placement
  keys : List Nat
  rows : List Binding
  deriving FromJson

def selectEntry {devices} (pool : Array (Entry devices)) (table : Table) (p : List Nat) : Option (Entry devices) := do
  let b ← table.rows.find? fun b ↦ b.trueKeys == p.mergeSort
  pool[b.target]?

def covers {devices} (m : Machine) (js : List Job) (pool : Array (Entry devices)) (t : Table) : Bool :=
  (keys (body m js t.owner)).sublists.all fun p ↦
    (selectEntry pool t p).any fun e ↦ e.deviceId == t.deviceId && e.execution.initial == t.initial &&
      e.text == render m js t.owner p.contains

/-- One common starting configuration and calibrated device implement the ordinary projected
source under every joint feedback assignment, even with arbitrarily many entangled references. -/
theorem all_native {devices m js} {pool : Array (Entry devices)} {t}
    (admitted : covers m js pool t = true) (a : Outcomes) :
    ∃ e, selectEntry pool t ((keys (body m js t.owner)).filter a) = some e ∧
      devices[t.deviceId]? = some e.hw ∧ e.execution.initial = t.initial ∧
      sourceBundle (EndpointProjection.endpoint m (specialize js a) t.owner) = .ok (e.bundle,e.root) ∧
      ∀ extra env (before : Quantum.State (e.hw.qubits + extra)),
        ∃ out, Source.BundleExecutes _ env e.bundle e.root (Observation.observe before) out
          (Observation.observe (interpretHardwareCode e.hw.device _ env e.execution.instructions before)) := by
  have hit := List.all_eq_true.mp admitted _ (List.mem_sublists.mpr
    (List.filter_sublist (p := a) (l := keys (body m js t.owner))))
  cases h : selectEntry pool t ((keys (body m js t.owner)).filter a) with
  | none => simp [h] at hit
  | some e =>
    simp only [h,Option.any_some,Bool.and_eq_true,beq_iff_eq] at hit
    refine ⟨e,rfl,hit.1.1 ▸ e.bound,hit.1.2,?_,hardware_with_references e.checked e.scalar⟩
    rw [← select_source,← hit.2]
    exact e.parsed

structure Request extends Input where
  devices : Array EndpointSemantics.Hardware
  programs : Array Raw
  tables : List Table
  deriving FromJson

def verify (r : Request) : Except String Json := do
  let owners := EndpointProjection.modules r.machine r.jobs
  unless r.tables.map Table.owner == owners do throw "native feedback table owner mismatch"
  let pool ← r.programs.mapM (readEntry r.devices)
  let mut total := 0
  for t in r.tables do
    let ks := keys (body r.machine r.jobs t.owner)
    unless t.keys == ks.mergeSort && 2^ks.length ≤ r.limit &&
        t.rows.length == 2^ks.length && (t.rows.map Binding.trueKeys).Nodup do
      throw "native feedback table has incorrect keys or incomplete assignments"
    let ⟨h⟩ ← ensure (covers r.machine r.jobs pool t = true)
      "native program, initial site or device differs from the selected branch"
    have _ := all_native h
    total := total + t.rows.length
  return Json.mkObj [("modules",toJson owners),("rows",toJson total),("programs",toJson pool.size),
    ("theorem",toJson (toString ``all_native))]

end QCCD.Distributed.NativeLocalFeedback

open Lean QCCD.Distributed.NativeLocalFeedback in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_NATIVE_LOCAL_FEEDBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind fromJson? >>= verify)).compress
