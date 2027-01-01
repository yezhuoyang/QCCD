import Check
/-! # Reading a case

One statement a line.  `home q u` places a qubit, `ends e u v l` names a pair's two units and its
link's process.  `source` and `circuit` are the two circuits; `prog p` is the next statement of
process `p`; `ran did|failed p start stop` is what the hardware did next, `flight` the time of a message. -/
namespace QCCD.Distributed.IR

private def num (s : String) : Except String Nat :=
  match s.toNat? with | some n => .ok n | none => .error s!"expected a number, found {s}"
private def opt (s : String) : Except String (Option Nat) :=
  if s == "-" then .ok none else (num s).map some
private def nums (s : String) : Except String (List Nat) :=
  if s == "-" then .ok [] else (s.splitOn ",").mapM num
private def side : String → Except String Bool
  | "a" => .ok false | "b" => .ok true | s => .error s!"expected a or b, found {s}"
private def ref (s : String) : Except String Ref := do
  match s.splitOn "@" with
  | [i] => return .data (← num i)
  | [i, e] => return .copy (← num e) (← num i)
  | _ => throw s!"expected an operand, found {s}"

private def event : List String → Except String Ev
  | "gate" :: u :: n :: t :: zs => do return .gate (← num u) n (← zs.mapM ref) (← opt t)
  | ["fail", e, u, v] => do return .fail (← num e) (← num u) (← num v)
  | ["pair", e, u, v] => do return .pair (← num e) (← num u) (← num v)
  | ["sign", e, u] => do return .sign (← num e) (← num u)
  | ["copy", c, e, u] => do return .copy (← ref c) (← num e) (← num u)
  | ["readA", e, u] => do return .readA (← num e) (← num u)
  | ["flip", e, v] => do return .flip (← num e) (← num v)
  | ["fixX", e, v] => do return .fixX (← num e) (← num v)
  | ["turn", e, v] => do return .turn (← num e) (← num v)
  | ["readB", e, v] => do return .readB (← num e) (← num v)
  | ["fixZ", c, e, u] => do return .fixZ (← num c) (← num e) (← num u)
  | l => throw s!"not an event: {" ".intercalate l}"

private def act : List String → Except String Act
  | ["make", e, u, v, k, ps, ls] => do return .make (← num e) (← num u) (← num v) (← num k) (← nums ps) (← nums ls)
  | ["receive", e] => do return .receive (← num e)
  | ["send", e, b, to] => do return .send (← num e) (← side b) (← num to)
  | ["await", e, b] => do return .await (← num e) (← side b)
  | ["reset", e, p] => do return .reset (← num e) (← num p)
  | "ion" :: l => do return .ion (← event l)
  | l => throw s!"not a statement: {" ".intercalate l}"

structure Reading where
  home : Array (Nat × Nat) := #[]
  ends : Array (Nat × Nat × Nat × Nat) := #[]
  source : Array (Gate × Option Nat) := #[]
  circuit : Array Stmt := #[]
  progs : Array (Array Act) := #[]
  ran : Array Entry := #[]
  flight : Nat := 0

private def line (r : Reading) (s : String) : Except String Reading := do
  match (s.trimAscii.toString.splitOn " ").filter (· ≠ "") with
  | [] => return r
  | ["flight", n] => return {r with flight := ← num n}
  | ["home", q, u] => return {r with home := r.home.push (← num q, ← num u)}
  | ["ends", e, u, v, l] => return {r with ends := r.ends.push (← num e, ← num u, ← num v, ← num l)}
  | "source" :: n :: via :: t :: zs =>
    return {r with source := r.source.push (⟨n, ← zs.mapM num, ← opt t⟩, ← opt via)}
  | "circuit" :: "gate" :: u :: n :: t :: zs =>
    return {r with circuit := r.circuit.push (.gate (← num u) n (← zs.mapM ref) (← opt t))}
  | ["circuit", "share", c, e, u, v] =>
    return {r with circuit := r.circuit.push (.share (← ref c) (← num e) (← num u) (← num v))}
  | ["circuit", "close", c, e, u, v] =>
    return {r with circuit := r.circuit.push (.close (← num c) (← num e) (← num u) (← num v))}
  | "prog" :: p :: a =>
    let p ← num p
    if p > r.progs.size then throw s!"process {p} before process {r.progs.size}"
    let progs := if p = r.progs.size then r.progs.push #[] else r.progs
    if a.isEmpty then return {r with progs := progs}
    let a ← act a
    return {r with progs := progs.modify p (·.push a)}
  | "ran" :: how :: p :: start :: stop :: a =>
    let ok ← match how with | "did" => .ok true | "failed" => .ok false | _ => .error s!"did or failed, not {how}"
    return {r with ran := r.ran.push ⟨⟨← num p, ← act a⟩, ok, ← num start, ← num stop⟩}
  | _ => throw s!"not understood: {s}"

private def table (l : List (Nat × Nat)) : Nat → Nat :=
  let a := l.foldl (fun (a : Array Nat) (k, v) => if k < a.size then a.set! k v else (a ++ Array.replicate (k - a.size) 0).push v) #[]
  fun k => a.getD k 0

def read (text : String) : Except String Case := do
  let r ← (text.splitOn "\n").foldlM line {}
  let ends := r.ends.toList
  return ⟨r.source.toList, r.circuit.toList, ⟨(r.progs.map Array.toList).toList⟩,
    ⟨⟨table r.home.toList, table (ends.map fun (e, u, _, _) => (e, u)), table (ends.map fun (e, _, v, _) => (e, v))⟩,
      table (ends.map fun (e, _, _, l) => (e, l))⟩, r.ran.toList, r.flight⟩

end QCCD.Distributed.IR
