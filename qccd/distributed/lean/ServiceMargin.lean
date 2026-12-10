import SelectedController
import ServiceLimit

/-! Exact uniform Bell service tolerances of installed native pulse controllers. -/
namespace QCCD.Distributed.ServiceMargin

open Lean NativeSequence RoutedSequence SequenceBudget

structure Installed (s : EndpointSemantics.UnitarySource) where
  program : Program s
  requested : SynthesizedMachine.Design
  arms : List SynthesizedMachine.Design
  installed : ∀ a ∈ arms, SynthesizedMachine.Fits s.stages.expanded.qubits requested a

open private linkRanked from SelectedController in
def readInstalled (s : EndpointSemantics.UnitarySource) (p : Json) : Except String (Installed s) := do
  let native ← p.getObjVal? "program"
  let requested ← SynthesizedMachine.decode (← p.getObjVal? "machine")
  let banks ← native.getObjValAs? (List (List Json)) "banks"
  let arms ← banks.flatten.mapM fun arm ↦ do
    SynthesizedMachine.decode (← (← arm.getObjVal? "circuit").getObjVal? "machine")
  let some first := arms.head? | throw "missing installed native arm"
  unless arms.all (· == first) do throw "machine changes between signed arms"
  if h : ∀ a ∈ arms, SynthesizedMachine.Fits s.stages.expanded.qubits requested a then
    return ⟨← linkRanked s native, requested, arms, h⟩
  throw "native hardware differs from the submitted machine"

structure Result (s : EndpointSemantics.UnitarySource) (packet : Json) (deadline : Nat) where
  choice : Installed s
  linked : readInstalled s packet = .ok choice
  limit : Limit
  checked : Checked (choice.program.blocks.map Bank.timing) deadline limit
  indices : List Nat
  traced : replay limit.probe (choice.program.blocks.map Bank.timing) indices =
    some (worst (choice.program.blocks.map Bank.timing) limit.probe)

theorem Result.sound {s p d} (r : Result s p d) :
    Implements r.choice.program.blocks s ∧
    (∀ a ∈ r.choice.arms, SynthesizedMachine.Fits s.stages.expanded.qubits r.choice.requested a) ∧
    ∀ cap, (r.limit.allows cap ↔ Safe (r.choice.program.blocks.map Bank.timing) d cap) ∧
      (¬ r.limit.allows cap → ∃ t, Runtime (tables (r.choice.program.blocks.map Bank.timing) cap) t ∧ d < t) := by
  refine ⟨r.choice.program.correct, r.choice.installed, exact_limit ?_ r.checked⟩
  intro b hb
  obtain ⟨bank, _, rfl⟩ := List.mem_map.mp hb
  exact bank.nonempty

/-- The reported arm indices describe an attainable upper-bound execution. For finite and
infeasible cases that very execution witnesses the deadline failure. -/
theorem Result.probe_execution {s p d} (r : Result s p d) :
    let bs := r.choice.program.blocks.map Bank.timing
    replay r.limit.probe bs r.indices = some (worst bs r.limit.probe) ∧
    Runtime (tables bs r.limit.probe) (worst bs r.limit.probe) ∧
    (r.limit ≠ .unlimited → d < worst bs r.limit.probe) := by
  refine ⟨r.traced, replay_runtime r.traced, ?_⟩
  have valid := r.checked
  cases eq : r.limit with
  | impossible => rw [eq] at valid; exact fun _ ↦ valid
  | through n => rw [eq] at valid; exact fun _ ↦ valid.2
  | unlimited => simp

def check (s : EndpointSemantics.UnitarySource) (p : Json) (d : Nat) :
    Except String (Result s p d) := do
  match h : readInstalled s p with
  | .error e => throw e
  | .ok c =>
    let bs := c.program.blocks.map Bank.timing
    let limit := synthesize bs d
    let trace := worstTrace limit.val.probe bs (by
      intro row mem
      obtain ⟨bank, _, rfl⟩ := List.mem_map.mp mem
      exact bank.nonempty)
    return ⟨c,h,limit.val,limit.property,trace.val,trace.property⟩

def Result.report {s p d} (r : Result s p d) : Json := Id.run do
  let bs := r.choice.program.blocks.map Bank.timing
  let base := (r.limit.report.setObjVal! "deadlineNs" (toJson d)).setObjVal!
    "name" (toJson (p.getObjValAs? String "name").toOption)
  let report := match r.limit with
    | .through n => (base.setObjVal! "maxFinishNs" (toJson (worst bs n))).setObjVal!
        "nextFinishNs" (toJson (worst bs (n+1)))
    | _ => base.setObjVal! "zeroServiceFinishNs" (toJson (worst bs 0))
  return ((report.setObjVal! "theorem" (toJson (toString ``exact_limit))).setObjVal!
    "probeBellNs" (toJson r.limit.probe)).setObjVal! "armIndices" (toJson r.indices)

def Limit.covers : Limit → Limit → Bool
  | .unlimited, _ | _, .impossible => true
  | .through n, .through m => decide (m ≤ n)
  | _, _ => false

theorem Limit.covers_sound {a b : Limit} (ok : a.covers b = true) {cap} :
    b.allows cap → a.allows cap := by
  cases a <;> cases b <;> simp_all [covers, allows]
  omega

structure Row (s : EndpointSemantics.UnitarySource) (d : Nat) where
  packet : Json
  result : Result s packet d

def readRows (s : EndpointSemantics.UnitarySource) (d : Nat) (inputs : List Json) :
    Except String {rows : List (Row s d) // rows.map Row.packet = inputs} := do
  match inputs with
  | [] => return ⟨[], rfl⟩
  | p :: ps =>
    let checked ← check s p d
    let tail ← readRows s d ps
    return ⟨⟨p, checked⟩ :: tail.val, congrArg (p :: ·) tail.property⟩

def wins {s d} (row : Row s d) (rows : List (Row s d)) :=
  row.result.limit != .impossible && rows.all (fun other ↦ row.result.limit.covers other.result.limit)

inductive Selection {s d} (rows : List (Row s d)) where
  | winner (index : Nat) (row : Row s d) (atIndex : rows[index]? = some row) (best : wins row rows)
  | unavailable (miss : rows.all (fun row ↦ row.result.limit == .impossible))

private theorem covers_self (a : Limit) : a.covers a := by cases a <;> simp [Limit.covers]

private theorem covers_trans {a b c : Limit} (h : a.covers b) (k : b.covers c) :
    a.covers c := by
  cases a <;> cases b <;> cases c <;> simp_all [Limit.covers]
  omega

private theorem covers_flip {a b : Limit} (h : ¬ a.covers b) : b.covers a := by
  cases a <;> cases b <;> simp_all [Limit.covers]
  omega

/-- One comparison per candidate constructs a winner or proves that no cap works. -/
def select {s d} : (rs : List (Row s d)) → Selection rs
  | [] => .unavailable rfl
  | head :: tail =>
    match select tail with
    | .unavailable misses =>
      if bad : head.result.limit = .impossible then
        .unavailable (by simp [bad, misses])
      else .winner 0 head rfl (by
        apply Bool.and_eq_true_iff.mpr
        refine ⟨by simpa using bad, List.all_eq_true.mpr ?_⟩
        intro r hr
        rcases List.mem_cons.mp hr with rfl | mem
        · exact covers_self _
        · have eq := beq_iff_eq.mp (List.all_eq_true.mp misses r mem)
          rw [eq]; cases head.result.limit <;> rfl)
    | .winner i r pick best =>
      if higher : head.result.limit.covers r.result.limit then
        .winner 0 head rfl (by
          obtain ⟨viable, covers⟩ := Bool.and_eq_true_iff.mp best
          apply Bool.and_eq_true_iff.mpr
          constructor
          · cases he : head.result.limit <;> cases re : r.result.limit <;> simp_all [Limit.covers]
          · apply List.all_eq_true.mpr
            intro alt mem
            rcases List.mem_cons.mp mem with rfl | later
            · exact covers_self _
            · exact covers_trans higher (List.all_eq_true.mp covers alt later))
      else .winner (i+1) r pick (by
        obtain ⟨viable, covers⟩ := Bool.and_eq_true_iff.mp best
        exact Bool.and_eq_true_iff.mpr ⟨viable,
          by simpa only [List.all_cons, Bool.and_eq_true] using And.intro (covers_flip higher) covers⟩)

def Row.safe {s d} (r : Row s d) (cap : Nat) :=
  Safe (r.result.choice.program.blocks.map Bank.timing) d cap

def Selection.Optimal {s d rows} : @Selection s d rows → Prop
  | .winner _ row _ _ => ∀ cap, row.safe cap ↔ ∃ alt ∈ rows, alt.safe cap
  | .unavailable _ => ∀ cap, ¬ ∃ alt ∈ rows, alt.safe cap

theorem Selection.optimal {s d rows} (pick : @Selection s d rows) : pick.Optimal := by
  cases pick with
  | winner i row atIndex best =>
    intro cap
    refine ⟨fun safe ↦ ⟨row, List.mem_of_getElem? atIndex, safe⟩, ?_⟩
    rintro ⟨alt, mem, safe⟩
    have covers := List.all_eq_true.mp (Bool.and_eq_true_iff.mp best).2 alt mem
    exact (row.result.sound.2.2 cap).1.mp (Limit.covers_sound covers
      ((alt.result.sound.2.2 cap).1.mpr safe))
  | unavailable misses =>
    intro cap
    rintro ⟨alt, mem, safe⟩
    have eq : alt.result.limit = .impossible := beq_iff_eq.mp (List.all_eq_true.mp misses alt mem)
    have pass := (alt.result.sound.2.2 cap).1.mpr safe
    exact (eq ▸ pass : Limit.impossible.allows cap)

def Selection.report {s d rows} (pick : @Selection s d rows) : Json :=
  let winner : Option Nat := match pick with
    | .winner i .. => some i
    | .unavailable _ => none
  Json.mkObj [("theorem", toJson (toString ``Selection.optimal)), ("selectedInput", toJson winner),
    ("deadlineNs", toJson d), ("controllers", toJson (rows.map fun r ↦ r.result.report))]

structure Portfolio (p : Json) where
  source : EndpointSemantics.UnitarySource
  parsed : SelectedController.parseSource p = .ok source
  deadline : Nat
  bound : p.getObjValAs? Nat "deadlineNs" = .ok deadline
  rows : List (Row source deadline)
  inputs : p.getObjValAs? (List Json) "candidates" = .ok (rows.map Row.packet)
  decision : Selection rows

def read (p : Json) : Except String (Portfolio p) := do
  unless (← p.getObjValAs? String "format") == "qccd.service-margin.v1" do
    throw "unknown service-margin format"
  match hs : SelectedController.parseSource p, hd : p.getObjValAs? Nat "deadlineNs",
        hi : p.getObjValAs? (List Json) "candidates" with
  | .ok s, .ok d, .ok inputs =>
    if inputs.isEmpty then throw "empty controller comparison"
    let rows ← readRows s d inputs
    return ⟨s, hs, d, hd, rows.val, hi.trans (congrArg Except.ok rows.property.symm),
      select rows.val⟩
  | .error e, _, _ | _, .error e, _ | _, _, .error e => throw e

def verifyFile (p : Json) : Except String Json := do
  return (← read p).decision.report

/-- Every submitted pulse controller implements the source. The chosen controller guarantees
the deadline at every service cap for which any submitted controller can guarantee it. -/
theorem accepted {p receipt} (ok : verifyFile p = .ok receipt) :
    ∃ result : Portfolio p, read p = .ok result ∧ receipt = result.decision.report ∧
      result.decision.Optimal ∧ ∀ row ∈ result.rows,
        Implements row.result.choice.program.blocks result.source ∧
        (∀ a ∈ row.result.choice.arms, SynthesizedMachine.Fits result.source.stages.expanded.qubits
          row.result.choice.requested a) ∧
        ∀ cap, (row.result.limit.allows cap ↔ row.safe cap) ∧
          (¬ row.result.limit.allows cap → ∃ t, Runtime
            (tables (row.result.choice.program.blocks.map Bank.timing) cap) t ∧ result.deadline < t) := by
  cases h : read p with
  | error e => simp [verifyFile, h, Bind.bind, Except.bind] at ok
  | ok result =>
    exact ⟨result, rfl, (by simpa [verifyFile, h, Bind.bind, Except.bind, Pure.pure, Except.pure]
      using ok.symm), result.decision.optimal, fun row _ ↦ row.result.sound⟩

end QCCD.Distributed.ServiceMargin

open Lean QCCD.Distributed.ServiceMargin in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SERVICE_MARGIN" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
