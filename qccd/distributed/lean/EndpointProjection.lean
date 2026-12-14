import PairAdmission

/-! Specialize the verified logical schedule and signed-Bell protocol to the local QASM
program of a module. Data registers include idle residents. A slot's ion follows the data
register, and its detector bit is its index among the module's active slots. -/
namespace QCCD.Distributed.EndpointProjection

open Circuit

def q (i : Nat) := s!"q[{i}]"
def unary (gate : String) (i : Nat) := s!"{gate} {q i};"
def cx (c t : Nat) := s!"cx {q c},{q t};"
def observed (net bit : Nat) := [s!"measure {q net} -> c[{bit}];", unary "reset" net]

def onEndpoint (control : Bool) (job : Job) (data net bit : Nat) : RemoteCX.Op → List String
  | .normalizeX => if !control then [unary "x" net] else []
  | .normalizeZ => if control && job.negative then [unary "z" net] else []
  | .coupleA => if control then [cx data net] else []
  | .readA => if control then observed net bit else []
  | .correctX => if !control && job.m1 then [unary "x" net] else []
  | .coupleB => if !control then [cx net data] else []
  | .hadamardB => if !control then [unary "h" net] else []
  | .readB => if !control then observed net bit else []
  | .correctZ => if control && job.m2 then [unary "z" data] else []
  | .sendA | .receiveA | .sendB | .receiveB => []

def gateName : String → String
  | "I" => "id"
  | "S_DAG" => "sdg"
  | "T_DAG" => "tdg"
  | s => s.toLower

def statements (g : Circuit.Gate) (wires : List Nat) : List String :=
  [gateName g.name ++ " " ++ String.intercalate "," (wires.map q) ++ ";"]

def program (data bits : Nat) (body : List String) : String :=
  String.intercalate "\n" (["OPENQASM 2.0;", "include \"qelib1.inc\";"] ++
    (if data = 0 then [] else [s!"qreg q[{data}];"]) ++
    (if bits = 0 then [] else [s!"creg c[{bits}];"]) ++ body) ++ "\n"

def modules (m : Machine) (jobs : List Job) : List Nat :=
  if m.reservedWorkPorts.isSome then m.homes.eraseDups.mergeSort
  else ((jobs.flatMap fun j ↦ j.gate.wires.filterMap (fun i ↦ m.homes[i]?)).eraseDups).mergeSort

def activeSlots (m : Machine) (jobs : List Job) (owner : Nat) : List Nat :=
  ((jobs.filterMap fun j ↦ do
    let p ← j.prep
    let [c,t] := j.gate.wires | none
    if m.homes[c]? == some owner then some p.slots.1
    else if m.homes[t]? == some owner then some p.slots.2 else none).eraseDups).mergeSort

def usedSlots (m : Machine) (jobs : List Job) (owner : Nat) : List Nat :=
  let active := activeSlots m jobs owner
  match m.reservedWorkPorts with
  | none => active
  | some rows => (((rows[owner]?.getD []) ++ active).eraseDups).mergeSort

structure Command where
  job : Nat
  text : String
  feedback : Option String

def commands (m : Machine) (jobs : List Job) (owner : Nat) : List Command := Id.run do
  let residents := (List.range m.homes.length).filter fun i ↦ m.homes[i]? == some owner
  let slots := usedSlots m jobs owner
  let ordered := QCCD.Dynamic.TimeOrder.byStart (fun (p : Job × Nat) ↦ p.1.startNs) jobs.zipIdx
  return ordered.flatMap fun (j,id) ↦ Id.run do
    let localWires := j.gate.wires.filter residents.contains
    match j.prep, localWires with
    | _, [] => return []
    | none, wires => return (statements j.gate (wires.map residents.idxOf)).map (⟨id,·,none⟩)
    | some p, wire :: _ =>
      let control := j.gate.wires.head? == some wire
      let bit := slots.idxOf (if control then p.slots.1 else p.slots.2)
      return RemoteCX.protocol.flatMap fun op ↦
        let needed := match op with
          | .correctX | .coupleB | .hadamardB | .readB => some "m1"
          | .correctZ => some "m2"
          | _ => none
        (onEndpoint control j (residents.idxOf wire) (residents.length + bit) bit op).map
          (⟨id,·,needed⟩)

def endpoint (m : Machine) (jobs : List Job) (owner : Nat) : String :=
  let bits := (usedSlots m jobs owner).length
  program (m.homes.count owner + bits) bits ((commands m jobs owner).map Command.text)

end QCCD.Distributed.EndpointProjection
