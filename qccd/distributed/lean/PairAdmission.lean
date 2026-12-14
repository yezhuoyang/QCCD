import FactoryResources
import QCCD.Dynamic.ParallelSchedule
import QCCD.Dynamic.TimeOrder
import QCCD.Native.Quantum.Native
import Mathlib.Tactic.FinCases
import Mathlib.Tactic.NormNum
import Lean.Data.Json

/-! A direct-link Bell resource is admitted in precedence ticks. Its routed handoff
uses local replay durations in nanoseconds. The ideal signed-Bell consumer is
compared branch by branch with QCCDCert's source CNOT matrix. -/

namespace QCCD.Distributed

open QCCD.Dynamic.Parallel

inductive Action where
  | readout (pair : Nat) (left right : Bool)
  | consume (pair : Nat)
  deriving DecidableEq

def Action.pairId : Action → Nat
  | .readout id _ _ | .consume id => id

/-- Declarative precondition over previous events, newest first. -/
def Allowed (past : List Action) : Action → Prop
  | .readout id _ _ => id ∉ past.map Action.pairId
  | .consume id => .readout id true true ∈ past ∧ .consume id ∉ past

instance (past : List Action) (a : Action) : Decidable (Allowed past a) := by
  cases a <;> unfold Allowed <;> infer_instance

def SafeFrom (past : List Action) : List Action → Prop
  | [] => True
  | a :: rest => Allowed past a ∧ SafeFrom (a :: past) rest

def checkHistory (past : List Action) : List Action → Bool
  | [] => true
  | a :: rest => decide (Allowed past a) && checkHistory (a :: past) rest

theorem checkHistory_correct (past actions : List Action) :
    checkHistory past actions = true ↔ SafeFrom past actions := by
  induction actions generalizing past with
  | nil => simp [checkHistory, SafeFrom]
  | cons a rest ih => simp [checkHistory, SafeFrom, ih]

/-- At *every* consumption in a safe schedule the accepted bilateral readout is
already present in its prefix, and no previous gate has consumed that pair. -/
theorem consume_has_fresh_pair (past before later : List Action) (id : Nat)
    (safe : SafeFrom past (before ++ .consume id :: later)) :
    Action.readout id true true ∈ before.reverse ++ past ∧
      Action.consume id ∉ before.reverse ++ past := by
  induction before generalizing past with
  | nil => simpa using safe.1
  | cons a rest ih =>
    simpa [List.reverse_cons, List.append_assoc] using ih (a :: past) safe.2

inductive Resource where
  | pair (id : Nat)
  | opticalPort (endpoint : Bool)
  | gateZone (endpoint : Bool)
  deriving DecidableEq

def reservation : Action → Event Resource
  | .readout id _ _ => ⟨[.pair id, .opticalPort false, .opticalPort true], 1, false⟩
  | .consume id => ⟨[.pair id, .gateZone false, .gateZone true], 1, false⟩

abbrev Timeline := List (Event Resource × Nat)

/-- QCCDCert computes start times from the resource footprints after pair admission. -/
def schedule (actions : List Action) : Option Timeline :=
  if checkHistory [] actions then some (run ⟨[], 0, 0⟩ (actions.map reservation)) else none

/-- Every returned schedule has a legal ownership history and exclusive resource intervals. -/
theorem schedule_sound (actions : List Action) (timeline : Timeline)
    (returned : schedule actions = some timeline) :
    SafeFrom [] actions ∧ timeline.map Prod.fst = actions.map reservation ∧
    timeline.Pairwise fun earlier later ↦
      Conflict earlier.1 later.1 → earlier.2 + earlier.1.duration ≤ later.2 := by
  unfold schedule at returned
  split at returned
  next h =>
    cases returned
    exact ⟨(checkHistory_correct [] actions).mp h, run_events _ _, run_exclusive _ _⟩
  next => contradiction

example : checkHistory [] [.consume 1, .readout 1 true true] = false := by decide
example : checkHistory [] [.readout 1 true false, .consume 1] = false := by decide
example : checkHistory [] [.readout 1 true true, .consume 1, .consume 1] = false := by decide

open Lean in
/-- Decode just the pair-admission fields of the shared run, assigning each attempt its
one-based ordinal on the direct link. The quantum replay interprets the circuit fields. -/
def readActions (j : Json) : Except String (List Action) := do
  unless (← j.getObjValAs? String "format") == "qccd.remote-cx.v1" do throw "unsupported format"
  let modules ← j.getObjVal? "modules"
  unless modules == Json.mkObj [("A", toJson "grid2x3"), ("B", toJson "grid2x3")] do
    throw "expected the two-module direct link"
  let attempts ← (← j.getObjVal? "attempts").getArr?
  let limit ← j.getObjValAs? Nat "attempt_limit"
  unless 0 < attempts.size && attempts.size ≤ limit do throw "invalid attempt count"
  let mut actions := #[]
  let mut accepted := false
  for (attempt, i) in attempts.toList.zipIdx do
    if accepted then throw "attempt after successful acquisition"
    let bits ← attempt.getObjValAs? (List Nat) "targets"
    let [a, b] := bits | throw "two readouts required"
    unless a ≤ 1 && b ≤ 1 do throw "invalid readout"
    accepted := a == 1 && b == 1
    actions := actions.push (.readout (i+1) (a == 1) (b == 1))
  let consumer ← j.getObjVal? "consumer"
  if consumer == Json.null then
    unless !accepted && attempts.size == limit do throw "invalid timeout"
  else
    actions := actions.push (.consume (← consumer.getObjValAs? Nat "pair"))
  return actions.toList

namespace RemoteCX

/-- The roles are oriented by the source control. Classical transmission preserves amplitudes. -/
inductive Op where
  | normalizeX | normalizeZ | coupleA | readA | sendA | receiveB | correctX
  | coupleB | hadamardB | readB | sendB | receiveA | correctZ
  deriving DecidableEq

def protocol : List Op :=
  [.normalizeX, .normalizeZ, .coupleA, .readA, .sendA, .receiveB, .correctX,
   .coupleB, .hadamardB, .readB, .sendB, .receiveA, .correctZ]

def encode (c t : String) : Op → List String
  | .normalizeX => ["X", t ++ ".net"]
  | .normalizeZ => ["Z_IF", c ++ ".net", "negative"]
  | .coupleA => ["CX", c ++ ".data", c ++ ".net"]
  | .readA => ["M", c ++ ".net", "m1"]
  | .sendA => ["SEND", c, t, "m1"]
  | .receiveB => ["RECEIVE", t, "m1"]
  | .correctX => ["X_IF", t ++ ".net", "m1"]
  | .coupleB => ["CX", t ++ ".net", t ++ ".data"]
  | .hadamardB => ["H", t ++ ".net"]
  | .readB => ["M", t ++ ".net", "m2"]
  | .sendB => ["SEND", t, c, "m2"]
  | .receiveA => ["RECEIVE", c, "m2"]
  | .correctZ => ["Z_IF", c ++ ".data", "m2"]

structure Path where
  c : Bool
  t : Bool
  a : Bool
  b : Bool
  weight : Int

def phase (flip : Bool) (w : Int) : Int := if flip then -w else w

/-- Computational-basis paths conditioned on the two observed bits. The single Hadamard
contributes its sign here. Its normalization and the Bell state's normalization give 1/2. -/
def act (negative m1 m2 : Bool) (s : Path) : Op → Path
  | .normalizeX => {s with b := !s.b}
  | .normalizeZ => {s with weight := phase (negative && s.a) s.weight}
  | .coupleA => {s with a := s.a ^^ s.c}
  | .readA => {s with weight := if s.a = m1 then s.weight else 0}
  | .correctX => {s with b := s.b ^^ m1}
  | .coupleB => {s with t := s.t ^^ s.b}
  | .hadamardB => {s with b := m2, weight := phase (s.b && m2) s.weight}
  | .readB => {s with weight := if s.b = m2 then s.weight else 0}
  | .correctZ => {s with weight := phase (s.c && m2) s.weight}
  | .sendA | .receiveB | .sendB | .receiveA => s

def weight (negative m1 m2 r : Bool) (outIdx inIdx : Fin 4) : Int :=
  let initial := Path.mk (decide (2 ≤ inIdx.val)) (inIdx.val % 2 == 1) r (!r)
    (phase (negative && r) 1)
  let s := protocol.foldl (act negative m1 m2) initial
  if s.c = decide (2 ≤ outIdx.val) ∧ s.t = (outIdx.val % 2 == 1) then s.weight else 0

private theorem path_sum : ∀ (n x z : Bool) (i j : Fin 4),
    weight n x z false i j + weight n x z true i j =
    (if i.val = ([0, 1, 3, 2] : List Nat)[j.val]! then 1 else 0) := by decide

noncomputable def kraus (n x z : Bool) : Matrix (Fin 4) (Fin 4) ℂ :=
  fun i j ↦ ((weight n x z false i j + weight n x z true i j : Int) : ℂ) / 2

/-- For each ideal signed Psi input and each pair of readouts, the *whole* branch
operator is half QCCDCert's independently defined source CX. -/
theorem branch_operator (n x z : Bool) :
    kraus n x z = (1 / 2 : ℂ) • QCCD.Native.Quantum.CX := by
  ext i j
  change ((weight n x z false i j + weight n x z true i j : Int) : ℂ) / 2 =
    (1 / 2 : ℂ) * QCCD.Native.Quantum.CX i j
  rw [path_sum]
  fin_cases i <;> fin_cases j <;> norm_num [QCCD.Native.Quantum.CX, Matrix.of_apply]

end RemoteCX

namespace Handoff

open Lean

/-- One replay-priced physical instruction. The site fields track the same network ion. -/
structure Row where
  id : Nat
  kind : String
  src : String
  dst : String
  ns : Nat
  deriving FromJson, Repr, DecidableEq

structure Lane where
  pair : Nat
  netIon : String
  dataIon : String
  rows : List Row
  deriving FromJson

structure Phases where
  delivery : List Row
  work : List Row
  tail : List Row

def phases (rows : List Row) : Phases :=
  let delivery := rows.takeWhile fun r ↦ r.kind == "move" || r.kind == "cool"
  let localRows := rows.drop delivery.length
  let count := (localRows.takeWhile fun r ↦ r.kind != "read").length + 1
  ⟨delivery, localRows.take count, localRows.drop count⟩

def port := "T0_2h"
def storage := "T0_1h"
def gate := "T0_0h"

/-- The equality of site lists checks the port, every step boundary and the gate.
The prepared pair must visit storage before the local quantum operation starts. -/
def Delivered (rows : List Row) : Prop :=
  rows.map Row.src ++ [gate] = port :: rows.map Row.dst ∧ storage ∈ rows.map Row.dst ∧
  ∀ r ∈ rows, (r.kind = "move" ∧ r.src ≠ r.dst) ∨ (r.kind = "cool" ∧ r.src = r.dst)

def LaneValid (l : Lane) (pair : Nat) : Prop :=
  let p := phases l.rows
  l.pair = pair ∧ l.netIon = "q1" ∧ l.dataIon = "q0" ∧
    (l.rows.map Row.id).Nodup ∧ (∀ r ∈ l.rows, 0 < r.ns) ∧
    p.delivery ++ p.work ++ p.tail = l.rows ∧ Delivered p.delivery ∧
    (∀ r ∈ p.work ++ p.tail, r.src = gate ∧ r.dst = gate) ∧
    (∀ r ∈ p.work, r.kind ∈ ["cool", "net", "data", "ms", "read"]) ∧
    (p.work.map Row.kind).getLast? = some "read" ∧
    (p.work.map Row.kind).count "read" = 1 ∧ (p.work.map Row.kind).count "ms" = 1 ∧
    ∀ r ∈ p.tail, r.kind = "data"

instance (l : Lane) (pair : Nat) : Decidable (LaneValid l pair) := by
  unfold LaneValid Delivered
  dsimp only
  infer_instance

inductive Lock where
  | moduleLane (name : String)
  | instruction (name : String) (id : Nat)
  | bit (name : String)
  deriving DecidableEq

structure Task where
  owner : String
  kind : String
  id : Option Nat
  event : Event Lock

def physical (owner bit : String) (r : Row) : Task :=
  let locks := [Lock.moduleLane owner, .instruction owner r.id]
  let locks := if r.kind = "read" then Lock.bit bit :: locks else locks
  ⟨owner, r.kind, some r.id, ⟨locks, r.ns, false⟩⟩

def message (bit receiver : String) (ns : Nat) : List Task :=
  [⟨bit, "flight", none, ⟨[.bit bit], ns, false⟩⟩,
   ⟨receiver, "receive", none, ⟨[.bit bit, .moduleLane receiver], 0, false⟩⟩]

/-- Both deliveries can overlap. Measurement writes the bit lock, flight holds it for
the declared latency, and receipt acquires it and the receiver's local execution lane. -/
def tasks (c t : String) (left right : Lane) (flight : Nat) : List Task :=
  let a := phases left.rows
  let b := phases right.rows
  a.delivery.map (physical c "m1") ++ b.delivery.map (physical t "m2") ++
    a.work.map (physical c "m1") ++ message "m1" t flight ++
    b.work.map (physical t "m2") ++ message "m2" c flight ++ a.tail.map (physical c "m1")

def Valid (id : Nat) (left right : Lane) : Prop :=
  LaneValid left id ∧ LaneValid right id ∧ (phases right.rows).tail = []

instance (id : Nat) (a b : Lane) : Decidable (Valid id a b) := by unfold Valid; infer_instance

abbrev Clock := List (Event Lock × Nat)

def localIds (owner : String) (ops : List Task) : List Nat :=
  ops.filterMap fun op ↦ if op.owner = owner then op.id else none

def Projects (c t : String) (a b : Lane) (ops : List Task) : Prop :=
  localIds c ops = a.rows.map Row.id ∧ localIds t ops = b.rows.map Row.id

instance (c t : String) (a b : Lane) (ops : List Task) : Decidable (Projects c t a b ops) := by
  unfold Projects
  infer_instance

def compileClock (id : Nat) (c t : String) (left right : Lane) (ready flight : Nat) :
    Option Clock :=
  if Valid id left right ∧ c ≠ t ∧ Projects c t left right (tasks c t left right flight) then
    some (run ⟨[], ready, ready⟩ ((tasks c t left right flight).map Task.event))
  else none

/-- A global release barrier has already finished at the initial clock's floor. -/
theorem after_release (ns : Nat) (ops : List (Event Lock)) :
    ∀ item ∈ run ⟨[], ns, ns⟩ ops, ns ≤ item.2 := by
  let release : Event Lock × Nat := (⟨[], ns, true⟩, 0)
  have covers : Covers (⟨[], ns, ns⟩ : State Lock) release := by simp [Covers, release]
  intro item member
  have bound := run_respects ops (⟨[], ns, ns⟩ : State Lock) [release]
    (by simpa using covers) item member release (by simp) (Or.inl rfl)
  simpa [release] using bound

/-- Both physical projections bind the same pair and preserve their route and instruction
order. Every resource conflict, including read → flight → receipt → next local use,
obeys finish-before-start in the declared nanosecond model. -/
theorem clock_sound {id ready flight : Nat} {c t : String} {a b : Lane} {clock : Clock}
    (ok : compileClock id c t a b ready flight = some clock) :
    Valid id a b ∧ c ≠ t ∧ Projects c t a b (tasks c t a b flight) ∧
      (∀ item ∈ clock, ready ≤ item.2) ∧
      clock.map Prod.fst = (tasks c t a b flight).map Task.event ∧
      clock.Pairwise fun i j ↦ Conflict i.1 j.1 → i.2 + i.1.duration ≤ j.2 := by
  unfold compileClock at ok
  split at ok
  next h =>
    cases ok
    exact ⟨h.1, h.2.1, h.2.2, after_release _ _, run_events _ _, run_exclusive _ _⟩
  next => contradiction

def runWitness (j : Json) : Except String Json := do
  let bundle ← j.getObjVal? "run"
  let actions ← readActions bundle
  let some (.consume id) := actions.getLast? | throw "no pair to hand off"
  unless (schedule actions).isSome do throw "invalid pair history"
  let c ← j.getObjValAs? String "control"
  unless c == "A" || c == "B" do throw "invalid control endpoint"
  let t := if c == "A" then "B" else "A"
  let code ← bundle.getObjValAs? (List (List String)) "program"
  unless code == RemoteCX.protocol.map (RemoteCX.encode c t) do
    throw "consumer differs from the proved remote CNOT protocol"
  let lanes ← j.getObjVal? "lanes"
  let left ← lanes.getObjValAs? Lane c
  let right ← lanes.getObjValAs? Lane t
  let ready ← j.getObjValAs? Nat "factoryReadyNs"
  let flight ← j.getObjValAs? Nat "flightNs"
  let some clock := compileClock id c t left right ready flight | throw "invalid physical handoff"
  let stamped := (tasks c t left right flight).zipWith (fun task item ↦
    Json.mkObj [("owner", toJson task.owner), ("kind", toJson task.kind), ("id", toJson task.id),
      ("startNs", toJson item.2), ("endNs", toJson (item.2 + item.1.duration))]) clock
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.Handoff.clock_sound"),
    ("idealGateTheorem", toJson "QCCD.Distributed.RemoteCX.branch_operator"),
    ("pair", toJson id), ("clock", toJson stamped)]

end Handoff

namespace Circuit

open Lean QCCD.Native.Quantum QCCD.Dynamic.Independence QCCD.Dynamic.TimeOrder

structure Gate where
  name : String
  wires : List Nat
  deriving FromJson, DecidableEq

structure Link where
  a : Nat
  b : Nat
  channel : Nat
  deriving FromJson

structure Machine where
  homes : List Nat
  capacity : List Nat
  slots : List Nat
  links : List Link
  singleNs : Nat
  localCxNs : Nat
  remoteCxNs : Nat
  factoryLanes : FactoryResources.Lanes := none
  reservedWorkPorts : Option (List (List Nat)) := none
  deriving FromJson

structure Attempt where
  targets : List Nat
  durationNs : Nat
  deriving FromJson

structure Prep where
  pair : Nat
  beginNs : Nat
  readyNs : Nat
  slots : Nat × Nat
  attempts : List Attempt
  deriving FromJson

structure Job where
  gate : Gate
  startNs : Nat
  endNs : Nat
  prep : Option Prep
  negative : Bool
  m1 : Bool
  m2 : Bool
  deriving FromJson

def link (m : Machine) (a b : Nat) : Option Link :=
  m.links.find? fun l ↦ (l.a == a && l.b == b) || (l.a == b && l.b == a)

def designOK (m : Machine) : Bool :=
  FactoryResources.valid m.factoryLanes m.slots &&
  m.slots.length == m.capacity.length && m.homes.all (· < m.capacity.length) &&
  m.capacity.zipIdx.all (fun (cap, i) ↦ m.homes.count i ≤ cap) &&
  m.links.all (fun l ↦ l.a < l.b && l.b < m.capacity.length) &&
  (m.links.map fun l ↦ (l.a, l.b)).Nodup && 0 < m.singleNs && 0 < m.localCxNs && 0 < m.remoteCxNs

def prepOK (p : Prep) : Bool :=
  p.attempts.all (fun x ↦ x.durationNs > 0 && x.targets.length == 2 && x.targets.all (· ≤ 1)) &&
  (p.attempts.map Attempt.targets).getLast? == some [1,1] &&
  (p.attempts.map Attempt.targets).count [1,1] == 1 &&
  p.readyNs == p.beginNs + (p.attempts.map Attempt.durationNs).sum

def jobOK (m : Machine) (j : Job) (id : Nat) : Bool := Id.run do
  unless j.gate.wires.all (· < m.homes.length) do return false
  match j.gate.wires with
  | [_] => return ["I","X","Y","Z","H","S","S_DAG","T","T_DAG"].contains j.gate.name &&
      j.prep.isNone && j.endNs == j.startNs + m.singleNs
  | [q,r] =>
    unless j.gate.name == "CX" && q != r do return false
    let a := m.homes[q]!
    let b := m.homes[r]!
    if a == b then return j.prep.isNone && j.endNs == j.startNs + m.localCxNs
    let some p := j.prep | return false
    return (link m a b).isSome && prepOK p && p.pair == id &&
      p.slots.1 < m.slots[a]! && p.slots.2 < m.slots[b]! && p.readyNs ≤ j.startNs &&
      j.endNs == j.startNs + m.remoteCxNs
  | _ => return false

inductive Resource where
  | compute (m : Nat) | factory (m lane : Nat) | optical (ch : Nat) | memory (m slot : Nat)
  deriving DecidableEq

abbrev Interval := Resource × Nat × Nat

def reservations (m : Machine) (j : Job) : List Interval := Id.run do
  let modules := (j.gate.wires.map (fun q ↦ m.homes[q]!)).eraseDups
  let gates := modules.map fun a ↦ (Resource.compute a, j.startNs, j.endNs)
  let [a,b] := modules | return gates
  let some p := j.prep | return gates
  let some l := link m a b | return gates
  let lane := FactoryResources.lane m.factoryLanes
  return gates ++ [(Resource.factory a (lane a p.slots.1), p.beginNs, p.readyNs),
    (.factory b (lane b p.slots.2), p.beginNs, p.readyNs), (.optical l.channel, p.beginNs, p.readyNs),
    (.memory a p.slots.1, p.beginNs, j.endNs), (.memory b p.slots.2, p.beginNs, j.endNs)]

def separated (i j : Interval) : Bool :=
  i.1 != j.1 || i.2.2 ≤ j.2.1 || j.2.2 ≤ i.2.1

def touches (a b : Job) : Bool := a.gate.wires.any b.gate.wires.contains

/-- The optimizer supplies source-indexed jobs. The checker reconstructs each footprint. -/
def accept (m : Machine) (source : List Gate) (jobs : List Job) : Bool :=
  designOK m && jobs.map Job.gate == source && jobs.zipIdx.all (fun (j,i) ↦ jobOK m j i) &&
  decide (jobs.Pairwise fun a b ↦ touches a b = true → a.startNs ≤ b.startNs ∧ a.endNs ≤ b.startNs) &&
  decide ((jobs.flatMap (reservations m)).Pairwise fun a b ↦ separated a b = true)

theorem accepted {m source jobs} (ok : accept m source jobs = true) :
    designOK m = true ∧ jobs.map Job.gate = source ∧
    (jobs.zipIdx.all fun (j,i) ↦ jobOK m j i) = true ∧
    (jobs.Pairwise fun a b ↦ touches a b = true → a.startNs ≤ b.startNs ∧ a.endNs ≤ b.startNs) ∧
    ((jobs.flatMap (reservations m)).Pairwise fun a b ↦ separated a b = true) := by
  simpa [accept, and_assoc] using ok

abbrev Reg (n : Nat) := Matrix (Basis n) (Basis n) ℂ
abbrev Unary := String → Matrix (Fin 2) (Fin 2) ℂ

/-- Embedding leaves every untouched data or reference ion unchanged. -/
noncomputable def op (n : Nat) (u : Unary) (g : Gate) (two : Matrix (Fin 4) (Fin 4) ℂ) : Reg n :=
  match g.wires with
  | [q] => if h : q < n then embed1 ⟨q,h⟩ (u g.name) else 1
  | [q,r] => if h : q < n ∧ r < n then embed2 ⟨q,h.1⟩ ⟨r,h.2⟩ two else 1
  | _ => 1

private theorem local_op (n : Nat) (u : Unary) (g : Gate) :
    Local (fun r : Fin n ↦ r.val ∈ g.wires) (op n u g CX) := by
  unfold op
  split
  next q eq =>
    split
    next h => exact (local_embed1 _ _).congr fun r ↦ by simp [eq, Fin.ext_iff]
    next => exact local_one _
  next q r eq =>
    split
    next h => exact (local_embed2 _ _ _).congr fun i ↦ by simp [eq, Fin.ext_iff]
    next => exact local_one _
  next => exact local_one _

/-- A remote gate uses the normalized operator of the actual signed-Bell protocol branch. -/
noncomputable def branchOp (n : Nat) (u : Unary) (j : Job) : Reg n :=
  op n u j.gate (if j.prep.isSome then (2 : ℂ) • RemoteCX.kraus j.negative j.m1 j.m2 else CX)

theorem branchOp_eq (n : Nat) (u : Unary) (j : Job) : branchOp n u j = op n u j.gate CX := by
  simp [branchOp, RemoteCX.branch_operator, smul_smul]

/-- Every accepted design, finite circuit and successful branch has the source operator in
actual start-time order. The register can contain arbitrarily many entangled spectators. -/
theorem compile_correct {m source jobs} (ok : accept m source jobs = true)
    (spectators : Nat) (u : Unary) (initial : Reg (m.homes.length + spectators)) :
    let n := m.homes.length + spectators
    Dynamic.TimeOrder.execute (fun j acc ↦ branchOp n u j * acc) (byStart Job.startNs jobs) initial =
    Dynamic.TimeOrder.execute (fun g acc ↦ op n u g CX * acc) source initial := by
  let n := m.homes.length + spectators
  obtain ⟨_, same, _, order, _⟩ := accepted ok
  have reorders := commutes_byStart (independent := fun a b ↦ touches a b ≠ true)
    Job.startNs jobs (order.imp fun edge back overlap ↦
      (Nat.not_lt_of_ge (edge overlap).1) back)
  have commute (a b : Job) (free : touches a b ≠ true) (acc : Reg n) :
      op n u b.gate CX * (op n u a.gate CX * acc) = op n u a.gate CX * (op n u b.gate CX * acc) := by
    have disjoint (r : Fin n) (ha : r.val ∈ b.gate.wires) (hb : r.val ∈ a.gate.wires) : False :=
      free (List.any_eq_true.mpr ⟨r.val, hb, List.contains_iff_mem.mpr ha⟩)
    rw [← mul_assoc, (local_op n u b.gate).commute (local_op n u a.gate) disjoint, mul_assoc]
  simp only [branchOp_eq]
  rw [← reorders.execute_eq commute initial, ← same]
  simp [Dynamic.TimeOrder.execute, List.foldl_map, n]

def runWitness (j : Json) : Except String Json := do
  let m ← j.getObjValAs? Machine "machine"
  let source ← j.getObjValAs? (List Gate) "sourceGates"
  let jobs ← j.getObjValAs? (List Job) "jobs"
  unless accept m source jobs do throw "invalid circuit, pair history, wire order or resource reservation"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.Circuit.compile_correct"),
    ("gates", toJson jobs.length), ("makespanNs", toJson (jobs.foldl (fun t x ↦ max t x.endNs) 0))]

end Circuit

end QCCD.Distributed

open Lean QCCD.Distributed in
def main (args : List String) : IO UInt32 := do
  if let ["circuit", path] := args then
    match (Json.parse (← IO.FS.readFile path)).bind Circuit.runWitness with
    | .error e => IO.eprintln e; return 1
    | .ok answer => IO.println answer.compress; return 0
  if let ["handoff", path] := args then
    match (Json.parse (← IO.FS.readFile path)).bind Handoff.runWitness with
    | .error e => IO.eprintln e; return 1
    | .ok answer => IO.println answer.compress; return 0
  let [path] := args | IO.eprintln "expected a remote CNOT run JSON"; return 2
  let parsed := (Json.parse (← IO.FS.readFile path)).bind readActions
  match parsed with
  | .error e => IO.eprintln e; return 1
  | .ok actions =>
    let some timeline := schedule actions | IO.eprintln "invalid pair history"; return 1
    IO.println (Json.mkObj [("obligation", toJson "bilateral-pair-admission"),
      ("theorem", toJson "QCCD.Distributed.schedule_sound"),
      ("actions", toJson actions.length), ("precedence_starts", toJson (timeline.map Prod.snd))]).compress
    return 0
