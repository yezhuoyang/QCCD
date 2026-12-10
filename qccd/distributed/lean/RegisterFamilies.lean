import Mathlib.Data.Finset.Sort
import Mathlib.Data.Prod.Lex
import Bridge

/-! Persistent work-port reservations attainable by a complete partition of a source stream. -/
namespace QCCD.Distributed.RegisterFamilies

open Lean

abbrev Ports := Finset (Lex (Nat × Nat))
abbrev Edge := Nat × Ports
/-- Row i contains the source windows ending immediately before gate i + 1. -/
abbrev Graph := Array (List Edge)
abbrev Table := Array (List Ports)

inductive Reaches (g : Graph) : Nat → Ports → Prop where
  | start : Reaches g 0 ∅
  | step {i a used ports} (earlier : a ≤ i) (edge : (a, ports) ∈ g[i]?.getD [])
      (before : Reaches g a used) : Reaches g (i + 1) (used ∪ ports)

def extend (cells : Table) (i : Nat) (edges : List Edge) : List Ports :=
  (edges.flatMap fun (a, ports) ↦ if a ≤ i then
    (cells[a]?.getD []).map (· ∪ ports) else []).eraseDups

def Checked (g : Graph) (cells : Table) : Prop :=
  (cells[0]?.getD []).toFinset = {∅} ∧ ∀ i ∈ List.range g.size,
    (cells[i+1]?.getD []).toFinset = (extend cells i (g[i]?.getD [])).toFinset

instance (g cells) : Decidable (Checked g cells) := by unfold Checked; infer_instance

/-- Each table entry is exactly the union of the ports needed along some complete
prefix, including prefixes that make different cuts but occupy identical ports. -/
theorem exact_at {g cells} (ok : Checked g cells) (n : Nat) (bound : n ≤ g.size) (r : Ports) :
    r ∈ cells[n]?.getD [] ↔ Reaches g n r := by
  induction n using Nat.strong_induction_on generalizing r with
  | h n ih =>
    cases n with
    | zero =>
      rw [← List.mem_toFinset, ok.1, Finset.mem_singleton]
      constructor
      · rintro rfl
        exact .start
      · intro path
        cases path
        rfl
    | succ i =>
      rw [← List.mem_toFinset, ok.2 i (List.mem_range.mpr (by omega)), List.mem_toFinset]
      simp only [extend, List.mem_eraseDups, List.mem_flatMap]
      constructor
      · rintro ⟨⟨a, ports⟩, edge, hr⟩
        by_cases earlier : a ≤ i
        · simp only [earlier, if_true, List.mem_map] at hr
          obtain ⟨used, hm, rfl⟩ := hr
          exact .step earlier edge ((ih a (by omega) (by omega) used).mp hm)
        · simp [earlier] at hr
      · intro path
        cases path with
        | @step _ a used ports earlier edge before =>
          refine ⟨(a, ports), edge, ?_⟩
          simp only [earlier, if_true, List.mem_map]
          exact ⟨used, (ih a (by omega) (by omega) used).mpr before, rfl⟩

open QCCD.OpenQASM

structure Word where
  gates : List Normalized.Gate
  ports : Ports

def fitsAt (src : List Normalized.Gate) (endPos : Nat) (w : Word) : Bool :=
  !w.gates.isEmpty && w.gates.length ≤ endPos &&
    decide ((src.drop (endPos - w.gates.length)).take w.gates.length = w.gates)

def row (src : List Normalized.Gate) (words : List Word) (i : Nat) : List Edge :=
  (words.filter (fitsAt src (i+1))).map fun w ↦ (i+1-w.gates.length, w.ports)

def graphOf (src : List Normalized.Gate) (words : List Word) : Graph :=
  ((List.range src.length).map (row src words)).toArray

/-- Each edge consumes exactly one nonempty matching word on the parsed source. -/
theorem mem_row {src words i a r} :
    (a, r) ∈ row src words i ↔ ∃ w ∈ words, w.ports = r ∧ w.gates ≠ [] ∧
      a + w.gates.length = i+1 ∧ (src.drop a).take w.gates.length = w.gates := by
  simp only [row, List.mem_map, List.mem_filter, fitsAt, Bool.and_eq_true,
    Bool.not_eq_true', List.isEmpty_eq_false_iff, decide_eq_true_eq, Prod.mk.injEq]
  constructor
  · rintro ⟨w, ⟨hw, ⟨hn, hl⟩, hs⟩, ha, hr⟩
    exact ⟨w, hw, hr, hn, by omega, ha ▸ hs⟩
  · rintro ⟨w, hw, hr, hn, len, hs⟩
    have sub : i + 1 - w.gates.length = a := by omega
    exact ⟨w, ⟨hw, ⟨hn, by omega⟩, sub ▸ hs⟩, sub, hr⟩

inductive Assembles (src : List Normalized.Gate) (words : List Word) : Nat → Ports → Prop where
  | start : Assembles src words 0 ∅
  | block {i a used w} (member : w ∈ words) (progress : w.gates ≠ [])
      (ends : a + w.gates.length = i+1) (fits : (src.drop a).take w.gates.length = w.gates)
      (before : Assembles src words a used) : Assembles src words (i+1) (used ∪ w.ports)

private theorem source_paths {src words n r} (bound : n ≤ src.length) :
    Reaches (graphOf src words) n r ↔ Assembles src words n r := by
  induction n using Nat.strong_induction_on generalizing r with
  | h n ih =>
    cases n with
    | zero =>
      constructor <;> intro h <;> cases h
      · exact .start
      · exact .start
    | succ i =>
      have inside : i < src.length := by omega
      have atRow : (graphOf src words)[i]?.getD [] = row src words i := by
        simp [graphOf, inside]
      constructor
      · intro h
        cases h with
        | @step _ a used ports earlier edge before =>
          rw [atRow, mem_row] at edge
          obtain ⟨w, member, rfl, progress, ends, fits⟩ := edge
          exact .block member progress ends fits ((ih a (by omega) (by omega)).mp before)
      · intro h
        cases h with
        | @block _ a used w member progress ends fits before =>
          have positive : 0 < w.gates.length := List.length_pos_iff.mpr progress
          refine .step (by omega) ?_ ((ih a (by omega) (by omega)).mpr before)
          rw [atRow, mem_row]
          exact ⟨w, member, rfl, progress, ends, fits⟩

/-- The final reservations are exactly those needed by complete partitions into the
checked programs. Shared factory ports are included once across repeated deliveries. -/
theorem exact_reservations {src words cells} (h : Checked (graphOf src words) cells) (r : Ports) :
    r ∈ cells[src.length]?.getD [] ↔ Assembles src words src.length r :=
  (exact_at h _ (by simp [graphOf]) _).trans (source_paths (Nat.le_refl _))

def decode (width : Nat) (machine input : Json) : Except String Word := do
  unless (← input.getObjVal? "machine") == machine do throw "source windows use different machines"
  let m ← fromJson? (α := Circuit.Machine) machine
  let gates ← input.getObjValAs? (List Circuit.Gate) "sourceGates"
  let jobs ← input.getObjValAs? (List Circuit.Job) "jobs"
  unless Circuit.accept m gates jobs do throw "invalid circuit schedule for work reservation"
  let actual ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let scheduled ← EndpointSemantics.normalizedGates (EndpointProjection.program m.homes.length 0
    (gates.flatMap fun g ↦ EndpointProjection.statements g g.wires))
  unless actual.signature = scheduled.signature do throw "port requests differ from parsed gates"
  let original ← if (input.getObjVal? "routing").isOk then
    Bridge.Translation.original <$> Bridge.translation input else pure actual
  unless original.stages.expanded.qubits == width do throw "source width differs across windows"
  let mut ports : Ports := ∅
  for job in jobs do
    if let some prep := job.prep then
      let [q, r] := job.gate.wires | throw "Bell preparation needs two operands"
      ports := insert (toLex (m.homes[q]!, prep.slots.1)) (insert (toLex (m.homes[r]!, prep.slots.2)) ports)
  return ⟨original.gates, ports⟩

def parsePrograms (j : Json) : Except String (EndpointSemantics.UnitarySource × List Word) := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let machine ← j.getObjVal? "machine"
  let programs ← j.getObjValAs? (List Json) "programs"
  let words ← programs.mapM (decode src.stages.expanded.qubits machine)
  return (src, words)

def tabulate (graph : Graph) : Table := Id.run do
  let mut cells : Table := #[[∅]]
  for i in [:graph.size] do
    cells := cells.push (extend cells i graph[i]!)
  return cells

def report (src : List Normalized.Gate) (words : List Word) (families : List Ports) : Json :=
  let occurrences := (List.range src.length).flatMap fun i ↦
    (words.zipIdx.filter fun (w, _) ↦ fitsAt src (i+1) w).map fun (w,k) ↦
      [i+1-w.gates.length, i+1, k]
  Json.mkObj [("reservations", toJson (families.map fun ports ↦ ports.sort.map ofLex)),
    ("windows", toJson occurrences), ("ports", toJson (words.map fun w ↦ w.ports.sort.map ofLex)),
    ("sourceTheorem", toJson (toString ``mem_row)),
    ("theorem", toJson (toString ``exact_reservations))]

def verifyFile (j : Json) : Except String Json := do
  let (s, ws) ← parsePrograms j
  let graph := graphOf s.gates ws
  let cells := tabulate graph
  if Checked graph cells then return report s.gates ws (cells[s.gates.length]?.getD [])
  else throw "invalid work-register reachability table"

/-- A successful file check reports every and only exact port union for complete
assemblies of the parsed source using its admitted circuit schedules. -/
theorem accepted {j receipt} (ok : verifyFile j = .ok receipt) :
    ∃ s ws families, parsePrograms j = .ok (s, ws) ∧ receipt = report s.gates ws families ∧
      ∀ r, r ∈ families ↔ Assembles s.gates ws s.gates.length r := by
  cases h : parsePrograms j with
  | error e => simp [verifyFile, h, Bind.bind, Except.bind] at ok
  | ok pair =>
    obtain ⟨s, ws⟩ := pair
    let cells := tabulate (graphOf s.gates ws)
    by_cases cert : Checked (graphOf s.gates ws) cells
    · dsimp [cells] at cert
      exact ⟨s, ws, _, rfl,
        (by simpa [verifyFile, h, Bind.bind, Except.bind, Pure.pure, Except.pure, cert]
            using ok.symm), exact_reservations cert⟩
    · dsimp [cells] at cert
      simp [verifyFile, h, Bind.bind, Except.bind, cert, throw] at ok

end QCCD.Distributed.RegisterFamilies

open Lean QCCD.Distributed.RegisterFamilies in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_REGISTER_FAMILIES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
