import Bridge

/-! Match Bell services across different routings of the same independently parsed circuit. -/
namespace QCCD.Distributed.SourceRequests

open Lean QCCD.OpenQASM

structure Key where
  sourceGate : Nat
  wires : List Nat
  occurrence : Nat
  deriving DecidableEq, FromJson, ToJson

structure Label extends Key where
  job : Nat
  deriving FromJson

def address (labels : List Label) (key : Key) :=
  (labels.find? (fun r ↦ decide (r.toKey = key))).map Label.job

def origin (labels : List Label) (i : Nat) :=
  (labels.find? (fun r ↦ decide (r.job = i))).map Label.toKey

structure Names (labels : List Label) (k : Key) (i : Nat) : Prop where
  forward : address labels k = some i
  reverse : origin labels i = some k

theorem same_request {labels k l i j} (a : Names labels k i) (b : Names labels l j) :
    i = j ↔ k = l := by
  constructor
  · rintro rfl
    exact Option.some.inj (a.reverse.symm.trans b.reverse)
  · rintro rfl
    exact Option.some.inj (a.forward.symm.trans b.forward)

/-- The herald sign and the two remote measurements use disjoint addresses for each
    request, even if the native instruction indices differ between machines. -/
theorem same_signal {labels k l i j} (a : Names labels k i) (b : Names labels l j)
    (x y : Fin 3) : 3*i+x.val = 3*j+y.val ↔ k = l ∧ x = y := by
  constructor
  · intro h
    have eq : i = j := by omega
    exact ⟨(same_request a b).mp eq,Fin.ext (by omega)⟩
  · rintro ⟨key,rfl⟩
    rw [(same_request a b).mpr key]

abbrev Requests := List (Nat × Key)
abbrev Mapping := List (Nat × Nat)

structure Binding (labels : List Label) (requests : Requests) (mapping : Mapping) : Prop where
  exactKeys : mapping.map Prod.fst = requests.map Prod.fst
  independent : (mapping.map Prod.snd).Nodup
  assigned : ∀ r ∈ requests, ∃ i, mapping.lookup r.1 = some i ∧ Names labels r.2 i

theorem shared_duration {labels rs ss ma mb} (a : Binding labels rs ma) (b : Binding labels ss mb)
    {r s} (inA : r ∈ rs) (inB : s ∈ ss) (key : r.2 = s.2) (duration : Nat → Nat) :
    (ma.lookup r.1).map duration = (mb.lookup s.1).map duration := by
  obtain ⟨i,ia,ka⟩ := a.assigned r inA
  obtain ⟨j,jb,kb⟩ := b.assigned s inB
  rw [ia,jb,(same_request ka kb).mpr key]

def bindNames (labels : List Label) (rs : Requests) (m : Mapping) :
    Except String (PLift (Binding labels rs m)) := do
  unless (m.map Prod.fst).Nodup do throw "repeated physical Bell request"
  let distinct ← if h : (m.map Prod.snd).Nodup then pure (PLift.up h)
                 else throw "distinct native requests reuse the same Bell service"
  if exactKeys : m.map Prod.fst = rs.map Prod.fst then
    if valid : ∀ r ∈ rs, (m.lookup r.1).any (fun i ↦
        decide (address labels r.2 = some i ∧ origin labels i = some r.2)) then
      return ⟨⟨exactKeys,distinct.down,by
        intro r hr
        have h := valid r hr
        cases found : m.lookup r.1 with
        | none => simp [found] at h
        | some i =>
          simp [found] at h
          exact ⟨i,rfl,h.1,h.2⟩⟩⟩
    throw "shared job ID does not denote this source gate, directed edge and occurrence"
  throw "missing, reordered or extra physical Bell request"

def segment (gateId offset : Nat) (ops : List Normalized.Gate) (jobs : Array Circuit.Job) :
    Requests := ops.zipIdx.filterMap fun (g,i) ↦
  if (jobs[offset+i]?.bind Circuit.Job.prep).isSome then
    let wires := NetworkCircuit.wires g
    let prior := (ops.take i).countP fun p ↦ NetworkCircuit.wires p == wires
    some (offset+i,⟨gateId,wires,prior⟩)
  else none

/-- Every key names a concrete operation in the source gate's lowered segment. Repeated
    visits to the same directed edge count all preceding visits, including local ones. -/
theorem segment_origin {row gateId offset ops jobs} (h : row ∈ segment gateId offset ops jobs) :
    ∃ g i, (g,i) ∈ ops.zipIdx ∧ (jobs[offset+i]?.bind Circuit.Job.prep).isSome = true ∧
      row = (offset+i,⟨gateId,NetworkCircuit.wires g,
        (ops.take i).countP (fun p ↦ NetworkCircuit.wires p == NetworkCircuit.wires g)⟩) := by
  obtain ⟨⟨g,i⟩,member,eq⟩ := List.mem_filterMap.mp h
  by_cases remote : (jobs[offset+i]?.bind Circuit.Job.prep).isSome = true
  · refine ⟨g,i,member,remote,?_⟩
    simpa [remote] using eq.symm
  · simp [remote] at eq

def identify (source lowered : List Normalized.Gate) (spans : List Nat) (jobs : Array Circuit.Job) :
    Except String Requests := do
  let mut tail := lowered
  let mut lengths := spans
  let mut pos := 0
  let mut rows := #[]
  for (g,i) in source.zipIdx do
    let mut n := 1
    if g matches .cx .. then
      let k::ks := lengths | throw "missing source CX span"
      n := k
      lengths := ks
    unless 0 < n && n ≤ tail.length do throw "invalid lowered source span"
    rows := rows ++ (segment i pos (tail.take n) jobs).toArray
    pos := pos+n
    tail := tail.drop n
  unless tail.isEmpty && lengths.isEmpty do throw "source spans do not cover the compiled circuit"
  return rows.toList

def translation (run : Json) : Except String (Bridge.Translation × List Nat) := do
  if let .ok r := run.getObjVal? "routing" then
    return (← Bridge.translation run, ← r.getObjValAs? (List Nat) "cxSpans")
  let s ← EndpointSemantics.normalizedGates (← run.getObjValAs? String "source") true
  return (⟨s,s,Nat.le_refl _,fun _ _ _ _ ↦ rfl⟩,
          s.gates.filterMap fun | .cx .. => some 1 | _ => none)

theorem common_source {a b : Bridge.Translation} (common : a.original.signature = b.original.signature)
    (n : Nat) (left : a.lowered.stages.expanded.qubits ≤ n)
    (right : b.lowered.stages.expanded.qubits ≤ n) (env : String → ℝ)
    (ρ : QCCD.Native.Quantum.RegisterDensity n) :
    NetworkCircuit.ideal env a.lowered.gates ρ = NetworkCircuit.ideal env b.lowered.gates ρ := by
  rw [← a.correct n left,← b.correct n right]
  exact congrArg (fun gs ↦ NetworkCircuit.ideal env gs ρ) (congrArg Prod.snd common)

def physicalRequests (run : Json) (t : Bridge.Translation) (spans : List Nat) :
    Except String Requests := do
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let homes ← (← run.getObjVal? "machine").getObjValAs? (Array Nat) "homes"
  unless homes.size = t.lowered.stages.expanded.qubits && jobs.length = t.lowered.gates.length do
    throw "physical jobs or data homes differ from normalized circuit"
  for (j,g) in jobs.zip t.lowered.gates do
    unless j.gate.wires = NetworkCircuit.wires g do throw "native operands differ from the lowered gate"
    let remote ← match g with
      | .cx c t => do
        unless j.gate.name = "CX" do throw "native two-wire job is not a CNOT"
        let some a := homes[c]? | throw "missing control ion"
        let some b := homes[t]? | throw "missing target ion"
        pure (a != b)
      | .u .. => pure false
    unless j.prep.isSome = remote do throw "Bell request differs from the two data homes"
  identify t.original.gates t.lowered.gates spans jobs.toArray

def verify (j : Json) : Except String Json := do
  let labels ← j.getObjValAs? (List Label) "requests"
  let runs ← j.getObjValAs? (List Json) "runs"
  let maps ← j.getObjValAs? (List Mapping) "mappings"
  let first::_ := runs | throw "empty hardware comparison"
  unless runs.length = maps.length && (labels.map Label.job).Nodup &&
      (labels.map Label.toKey).Nodup do throw "ambiguous source request catalog"
  let (reference,_) ← translation first
  let mut used := []
  let mut feedback := []
  let fixed ← j.getObjValAs? Bool "fixedFeedback"
  for (run,m) in runs.zip maps do
    let (t,spans) ← translation run
    unless t.original.signature = reference.original.signature do throw "different input circuits"
    let rs ← physicalRequests run t spans
    let _ ← bindNames labels rs m
    if fixed then
      let jobs ← run.getObjValAs? (Array Circuit.Job) "jobs"
      for (localJob,shared) in m do
        let some job := jobs[localJob]? | throw "unknown physical Bell request"
        let bits := (job.negative,job.m1,job.m2)
        if let some previous := feedback.lookup shared then
          unless previous = bits do throw "shared Bell requests have different recorded feedback"
        else feedback := (shared,bits)::feedback
    used := rs.map Prod.snd ++ used
  unless labels.all (fun l ↦ used.contains l.toKey) do throw "unused logical Bell request"
  return Json.mkObj [("theorem",toJson (toString ``same_request)),
    ("signalTheorem",toJson (toString ``same_signal)),("serviceTheorem",toJson (toString ``shared_duration)),
    ("sourceTheorem",toJson (toString ``common_source)),("originTheorem",toJson (toString ``segment_origin)),
    ("fixedFeedback",toJson fixed),("designs",toJson runs.length),
    ("sourceGates",toJson reference.original.gates.length),("requests",toJson labels.length)]

end QCCD.Distributed.SourceRequests

open Lean QCCD.Distributed.SourceRequests in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SOURCE_REQUESTS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress
