import NativeOpenService

/-! Choose one installed schedule before any Bell service times are known. -/
namespace QCCD.Distributed.OpenPortfolio

open Lean DurationComparison OpenService NativeOpenService

structure Machine (m : Bool) where
  schedule : Profile m
  arm : Arm schedule

def Meets (base : Nat → Nat) (a b : Machine m) (k : Nat) : Prop :=
  ∀ d, (∀ i, base i ≤ d i) → a.arm.finish d ≤ b.arm.finish d + k

inductive Limit where
  | finite (ns : Nat)
  | unlimited

def Fits : Limit → Nat → Prop
  | .finite n, k => n ≤ k
  | .unlimited, _ => False

def lower : Limit → Limit → Bool
  | .finite x, .finite y => decide (x ≤ y)
  | .unlimited, .finite _ => false
  | _, .unlimited => true

theorem lower_sound (x y : Limit) (k : Nat) :
    (lower x y = true → Fits y k → Fits x k) ∧
    (lower x y = false → Fits x k → Fits y k) := by
  cases x <;> cases y <;> simp [lower, Fits]; omega

def larger : Limit → Limit → Limit
  | .finite x, .finite y => .finite (max x y)
  | _, _ => .unlimited

theorem larger_fits (x y : Limit) (k : Nat) : Fits (larger x y) k ↔ Fits x k ∧ Fits y k := by
  cases x <;> cases y <;> simp [larger, Fits]

/-- A finite service budget is sufficient precisely when it covers this score. -/
structure Score (ok : Nat → Prop) where
  delay : Limit
  exactBudget : ∀ k : Nat, Fits delay k ↔ ok k

def directed (base : Nat → Nat) (a b : Machine m) (ids : List Nat) (probe : Nat) :
    Score (Meets base a b) × Json := by
  let result := compareArms (base := base) a.arm b.arm
  let witness := report a.schedule b.schedule ids probe result.val
  refine (⟨?_, ?_⟩, witness)
  · exact match result.val with
    | .finite w .. => .finite (a.arm.finish w - b.arm.finish w)
    | .unlimited .. => .unlimited
  · obtain ⟨bound, sound⟩ := result
    cases bound with
    | finite w legal _ =>
      change ∀ k : Nat, a.arm.finish w - b.arm.finish w ≤ k ↔ _
      intro k
      constructor
      · intro h d hd
        have upper := sound d hd
        omega
      · intro h
        have attained := h w legal
        omega
    | unlimited jobs offset _ =>
      change ∀ k : Nat, False ↔ _
      intro k
      apply iff_of_false id
      intro h
      let w i := base i + if i ∈ jobs then offset + k + 1 else 0
      have hr := sound k
      have hc := h w (fun i ↦ Nat.le_add_right ..)
      change b.arm.finish w + k < a.arm.finish w at hr
      omega

def RowOK (base : Nat → Nat) (a : Machine m) (options : List (Machine m)) (k : Nat) :=
  ∀ b ∈ options, Meets base a b k

def row (base : Nat → Nat) (a : Machine m) (ids : List Nat) (probe : Nat) :
    (options : List (Machine m)) → Score (RowOK base a options) × List Json
  | [] => (⟨.finite 0, by simp [Fits, RowOK]⟩, [])
  | b :: tail => by
    let (first, witness) := directed base a b ids probe
    let (rest, others) := row base a ids probe tail
    refine (⟨larger first.delay rest.delay, ?_⟩, witness :: others)
    intro k
    rw [larger_fits, first.exactBudget, rest.exactBudget]
    simp only [RowOK, List.forall_mem_cons]

structure Choice (score : α → Limit) (options : List α) where
  winner : α
  member : winner ∈ options
  optimal : ∀ x ∈ options, ∀ k, Fits (score x) k → Fits (score winner) k

def choose (score : α → Limit) (first : α) :
    (tail : List α) → Choice score (first :: tail)
  | [] => ⟨first, by simp, by simp⟩
  | x :: xs => by
    let other := choose score x xs
    if h : lower (score first) (score other.winner) then
      refine ⟨first, by simp, List.forall_mem_cons.mpr ⟨fun _ hk ↦ hk, ?_⟩⟩
      exact fun y hy k hk ↦ (lower_sound _ _ k).1 h (other.optimal y hy k hk)
    else
      refine ⟨other.winner, List.mem_cons_of_mem _ other.member, ?_⟩
      exact List.forall_mem_cons.mpr ⟨fun k hk ↦ (lower_sound _ _ k).2 (by simpa using h) hk,
        other.optimal⟩

structure Entry (base : Nat → Nat) (options : List (Machine m)) where
  machine : Machine m
  score : Score (RowOK base machine options)
  witnesses : List Json

/-- Whenever any candidate satisfies a uniform regret budget, so does the selected
machine, on its installed native clock against every competitor on the same durations. -/
theorem minimax {base : Nat → Nat} {options : List (Machine m)}
    (prepare : (a : Machine m) → Entry base options) (identity : ∀ a, (prepare a).machine = a)
    (choice : Choice (fun e ↦ e.score.delay) (options.map prepare))
    (a : Machine m) (ha : a ∈ options) (k : Nat) (budget : RowOK base a options k) :
    RowOK base choice.winner.machine options k := by
  apply (choice.winner.score.exactBudget k).mp
  apply choice.optimal (prepare a) (List.mem_map_of_mem ha) k
  apply ((prepare a).score.exactBudget k).mpr
  simpa only [identity] using budget

def Limit.json : Limit → Json
  | .finite n => toJson n
  | .unlimited => Json.null

def select (base : Nat → Nat) (first : Machine m) (tail : List (Machine m))
    (ids : List Nat) (probe : Nat) : Json := Id.run do
  let options := first :: tail
  let prepare := fun a ↦
    let r := row base a ids probe options
    (⟨a, r.1, r.2⟩ : Entry base options)
  let head := prepare first
  let rest := tail.map prepare
  let rows := head :: rest
  let choice := choose (fun e : Entry base options ↦ e.score.delay) head rest
  have _guarantee := minimax prepare (fun _ ↦ rfl) choice
  return Json.mkObj [("selected", toJson choice.winner.machine.schedule.index),
    ("maxDelayNs", choice.winner.score.delay.json),
    ("rows", toJson (rows.map fun e ↦ Json.mkObj [("design", toJson e.machine.schedule.index),
      ("maxDelayNs", e.score.delay.json), ("against", toJson e.witnesses)]))]

def solve (j : Json) : Except String Json := do
  let cases ← j.getObjValAs? (List Json) "cases"
  let mappings ← j.getObjValAs? (List SourceRequests.Mapping) "mappings"
  let requests ← j.getObjVal? "requests"
  let labels ← fromJson? (α := List SourceRequests.Label) requests
  let plans ← (← j.getObjValAs? (List (List RetryClock.Step)) "plans").mapM RetryClock.planOf
  unless cases.length == mappings.length && cases.length == plans.length do
    throw "every candidate requires one native case, issue order and source mapping"
  let sources ← SourceRequests.verify (Json.mkObj [("runs", toJson (← cases.mapM (·.getObjVal? "circuit"))),
    ("requests", requests), ("mappings", toJson mappings), ("fixedFeedback", toJson true)])
  let floors ← j.getObjValAs? (List Floor) "floors"
  let ids := floors.map Floor.job
  unless ids.Nodup && ids.mergeSort = (labels.map SourceRequests.Label.job).mergeSort do
    throw "service floors differ from the source requests"
  let base i := ((floors.find? (fun f ↦ f.job == i)).map Floor.minimumNs).getD 0
  let probe ← j.getObjValAs? Nat "probeNs"
  let devices ← cases.mapM readDevice
  let objective := fun m ↦ do
    let machines ← ((plans.zip (devices.zip mappings)).zipIdx).mapM fun ((plan, dev, mapping), i) ↦ do
      let p ← profile m i plan
      return (⟨p, ← bind p dev labels mapping⟩ : Machine m)
    let first :: tail := machines | throw "expected a nonempty native portfolio"
    pure (select base first tail ids probe)
  return Json.mkObj [("theorem", toJson (toString ``minimax)), ("sourceRequests", sources),
    ("dataReady", ← objective false), ("allReturned", ← objective true)]

end QCCD.Distributed.OpenPortfolio

open Lean QCCD.Distributed.OpenPortfolio in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPEN_PORTFOLIO" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind solve)).compress
