import SymbolicAngle
import ContinuousComposition
import QCCD.Dynamic.Hardware

/-! Replay original QCCDCert target instructions and observed feedback on the distributed clock. -/
namespace QCCD.Distributed.RawExecution

open Lean QCCD.OpenQASM QCCD.Dynamic NativeBranch PulseOrder ContinuousComposition

deriving instance ToJson for Op
deriving instance ToJson for Packet

structure Endpoint where
  module : Nat
  execution : HardwareExecution
  deriving FromJson

structure Event extends Edge where
  module : Option Nat
  instruction : Option Nat
  deriving FromJson

structure Layout where
  homes : List Nat
  work : List (Nat × Nat)

def required {α} (what : String) (value : Option α) : Except String α :=
  value.elim (throw what) pure

def Layout.slot (l : Layout) (m s : Nat) : Except String Nat := do
  unless l.work.contains (m,s) do throw "undeclared work slot"
  return l.homes.length + l.work.idxOf (m,s)

/-- Local data indices enumerate the source wires assigned to this module in register order.
Work ions follow the entire resident register, including resident wires idle in the circuit. -/
def Layout.residents (l : Layout) (m : Nat) : List Nat :=
  (List.range l.homes.length).filter fun q ↦ l.homes[q]? == some m

def Layout.operand (l : Layout) (m ion : Nat) : Except String Nat := do
  let data := l.residents m
  if h : ion < data.length then return data[ion]
  let slots := ((l.work.filter (fun a ↦ a.1 == m)).map Prod.snd).mergeSort
  l.slot m (← required "raw ion outside the module" slots[ion-data.length]?)

theorem resident_address {l : Layout} {m i} (hi : i < (l.residents m).length) :
    l.operand m i = .ok (l.residents m)[i] ∧
      l.homes[(l.residents m)[i]]? = some m := by
  refine ⟨by simp [Layout.operand,hi,pure,Except.pure],?_⟩
  have member := List.getElem_mem (l := l.residents m) hi
  exact beq_iff_eq.mp (List.mem_filter.mp member).2

theorem resident_injective {l : Layout} {m n i j}
    (hi : i < (l.residents m).length) (hj : j < (l.residents n).length)
    (same : (l.residents m)[i] = (l.residents n)[j]) : m = n ∧ i = j := by
  have hm := (resident_address hi).2
  rw [same,(resident_address hj).2] at hm
  have eqn : n = m := Option.some.inj hm
  subst n
  have nd : (l.residents m).Nodup := List.nodup_range.filter _
  exact ⟨rfl,nd.getElem_inj_iff.mp same⟩

/-- A decoded work slot lies outside the entire logical data register. -/
theorem slot_outside_data {l : Layout} {m s q} (h : l.slot m s = .ok q) :
    l.homes.length ≤ q := by
  unfold Layout.slot at h
  split at h
  · change Except.ok (ε := String) (l.homes.length + l.work.idxOf (m,s)) = .ok q at h
    exact (Except.ok.inj h) ▸ Nat.le_add_right _ _
  · cases h

def operation (kind : String) (q : Nat) (t : Nat := 0) (turn : Nat := 0) (axis : Nat := 0) : Op :=
  ⟨kind, q, t, turn, axis⟩

def angle (e : OpenQASM.Expr) : Except String Nat := do
  let v ← required "angle is outside the exact pi/4 grid" (SymbolicAngle.eighths e)
  return (v.count % 8).toNat

def pulse (l : Layout) (m : Nat) : Pulse.Instruction → Except String (List Op)
  | .r ion theta phi => do
    let q ← l.operand m ion
    let t ← angle theta
    let p ← angle phi
    if t % 2 != 0 then throw "R angle is outside the Clifford profile"
    if p % 2 == 0 then return [operation "R" q 0 (t/2) (p/2)]
    unless t == 4 do throw "non-Clifford rotation axis"
    return [operation "X" q, operation (if p % 4 == 1 then "S" else "S_DAG") q]
  | .ms c t theta => do
    let a ← angle theta
    unless c != t && a % 2 == 0 do throw "invalid Clifford MS"
    return [operation "MS" (← l.operand m c) (← l.operand m t) (a/2)]

def pair (l : Layout) (job : Json) : Except String ((Nat × Nat) × (Nat × Nat)) := do
  let g ← job.getObjValAs? PulseOrder.Gate "gate"
  let [c,t] := g.wires | throw "expected two data operands"
  let [s,u] ← (← job.getObjVal? "prep").getObjValAs? (List Nat) "slots" | throw "expected two slots"
  let a ← required "unbound control" l.homes[c]?
  let b ← required "unbound target" l.homes[t]?
  unless g.name == "CX" && a != b do throw "expected a remote CNOT"
  return ((a, ← l.slot a s), (b, ← l.slot b u))

def factory (l : Layout) (job : Json) : Except String (List Op) := do
  let ((_,a),(_,b)) ← pair l job
  let attempts ← (← job.getObjVal? "prep").getObjValAs? (List Json) "attempts"
  let last :: earlier := attempts.reverse | throw "missing factory attempts"
  for attempt in earlier do
    let bits ← attempt.getObjValAs? (List Nat) "targets"
    unless [[0,0],[0,1],[1,0]].contains bits do throw "factory retried after acceptance or invalid readout"
  unless (← last.getObjValAs? (List Nat) "targets") == [1,1] do throw "factory did not accept"
  let [x,y] ← last.getObjValAs? (List Int) "signs" | throw "missing herald signs"
  unless x.natAbs == 1 && y.natAbs == 1 do throw "invalid herald sign"
  let minus := x != y
  unless (← job.getObjValAs? Bool "negative") == minus do throw "wrong accepted Bell sign"
  return [operation "H" a, operation "CX" a b, operation "X" b] ++
    (if minus then [operation "Z" a] else [])

def feedback (l : Layout) (job : Json) (m ion : Nat) : Except String (Nat × Bool) := do
  let ((a,s),(b,t)) ← pair l job
  let q ← l.operand m ion
  if m == a && q == s then return (q, ← job.getObjValAs? Bool "m1")
  if m == b && q == t then return (q, ← job.getObjValAs? Bool "m2")
  throw "feedback addresses another module or work ion"

def localOps (l : Layout) (m : Nat) (kind : String) (job : Except String Json) :
    HardwareInstruction → Except String (List Op)
  | .pulse p false _ => do
    unless kind == "gate" do throw "expected pulse clock event"
    pulse l m p.pulse
  | .readout _ ion bit false _ => do
    unless kind == "measure" && ion == bit+(l.residents m).length do throw "readout uses another bit or clock event"
    let (q,one) ← feedback l (← job) m ion
    return [operation (if one then "P1" else "P0") q]
  | .pump _ ion false _ => do
    unless kind == "reset" do throw "expected reset clock event"
    let (q,one) ← feedback l (← job) m ion
    return if one then [operation "X" q] else []
  | .transport _ => if kind == "simd" then pure [] else throw "expected transport clock event"
  | _ => throw "unsupported raw instruction in this native profile"

/-- Reconstruct every packet from the raw programs, checking full ordered target coverage. -/
def reconstruct (ends : List Endpoint) (j : Json) : Except String Json := do
  let clock ← j.getObjVal? "clock"
  let run ← clock.getObjVal? "circuit"
  let machine ← run.getObjVal? "machine"
  let l : Layout := ⟨← machine.getObjValAs? (List Nat) "homes",
    ← j.getObjValAs? (List (Nat × Nat)) "work"⟩
  let caps ← machine.getObjValAs? (List Nat) "capacity"
  let slots ← machine.getObjValAs? (List Nat) "slots"
  unless slots.length == caps.length && l.homes.all (· < caps.length) &&
      caps.zipIdx.all (fun (cap,m) ↦ l.homes.count m ≤ cap) &&
      l.work.all (fun (m,s) ↦ l.homes.contains m && s < slots[m]?.getD 0) do
    throw "resident or work register exceeds the configured module capacity"
  let jobs ← run.getObjValAs? (Array Json) "jobs"
  let nodes ← clock.getObjValAs? (List Event) "nodes"
  let starts ← j.getObjValAs? (List Nat) "starts"
  let ids := ends.map Endpoint.module
  unless ids.Nodup && l.work.Nodup && nodes.length == starts.length do
    throw "ambiguous register or clock"
  let mut progress := Array.replicate ends.length (0,0)
  let mut initialized := #[]
  let mut packets := #[]
  for (e,t) in nodes.zip starts do
    let job := required "unowned operation" (e.job.bind fun i ↦ jobs[i]?)
    let mut ops := []
    if let some m := e.module then
      let index := ids.idxOf m
      let ep ← required "unknown raw module" ends[index]?
      let (seen,free) ← required "unknown module clock" progress[index]?
      let id ← required "missing local instruction index" e.instruction
      unless e.key == s!"local/{m}/{id}" && free ≤ t do throw "local clock index or order mismatch"
      let count := ep.execution.instructions.length
      if e.kind == "init" then
        unless id == 0 && !initialized.contains m && l.homes.contains m &&
            ep.execution.initial.length == (l.residents m).length + (l.work.filter (·.1 == m)).length do
          throw "invalid module initialization"
        initialized := initialized.push m
      else
        unless initialized.contains m do throw "instruction before initialization"
        if e.kind == "cool" then
          unless id > count do throw "cooling masks a raw instruction"
        else
          unless id == seen+1 do throw "raw instruction omitted, duplicated or reordered"
          let raw ← required "raw instruction index out of bounds" ep.execution.instructions[seen]?
          ops ← localOps l m e.kind job raw
      let next := if e.kind == "init" || e.kind == "cool" then seen else seen+1
      progress := progress.set! index (next,t+e.ns)
    else if e.kind == "factory" then ops ← factory l (← job)
    else unless ["done","m1","m2","returned"].contains e.kind do throw "unknown network event"
    packets := packets.push (⟨e.key,ops⟩ : Packet)
  for (ep,i) in ends.zipIdx do
    unless initialized.contains ep.module && progress[i]!.1 == ep.execution.instructions.length do
      throw "incomplete raw module execution"
  let rebuilt := toJson packets
  unless rebuilt == (← j.getObjVal? "packets") do throw "raw target and observations disagree with packets"
  return j.setObjVal! "packets" rebuilt

def admit (ends : List Endpoint) (branch : Json) : Except String Certified := do
  let p ← decodeTrace (← reconstruct ends branch)
  certifyDecoded p p.data

def verifyFile (j : Json) : Except String Json := do
  let ends ← j.getObjValAs? (List Endpoint) "executions"
  let branches ← j.getObjValAs? (List Json) "branches"
  let mut counts := #[]
  for branch in branches do
    let cert ← admit ends branch
    counts := counts.push cert.trace.length
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.ContinuousComposition.certified_branch"),
    ("modules",toJson ends.length), ("branchPulses",toJson counts),
    ("rawInstructions",toJson ((ends.map (·.execution.instructions.length)).sum))]

end QCCD.Distributed.RawExecution

open Lean QCCD.Distributed.RawExecution in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RAW_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error err => throw (IO.userError err)
