import ControllerPortfolio

/-! Size the Bell factories of a physical machine for an end-to-end native deadline. -/
namespace QCCD.Distributed.FactoryDeadline

open Lean NativeSequence RoutedSequence SelectedController ControllerPortfolio

structure Query where
  format : String
  source : String
  template : Json
  bellBoundNs : Nat
  deadlineNs : Nat
  minimizeRelayPairs : Bool
  tiers : List (List Json)
  deriving FromJson

def Query.family (q : Query) (budget : Nat) (inputs : List Json) := Json.mkObj [
  ("source", toJson q.source), ("template", q.template), ("budget", toJson budget),
  ("bellBoundNs", toJson q.bellBoundNs), ("inputs", toJson inputs),
  ("minimizeRelayPairs", toJson q.minimizeRelayPairs)]

structure Tier (q : Query) (s : EndpointSemantics.UnitarySource) (slots : List Nat) where
  budget : Nat
  packet : Json
  portfolio : Portfolio s packet
  inputs : List Json
  submitted : packet = q.family budget inputs
  physical : templateSlots packet = .ok slots
  width : packet.getObjValAs? Nat "budget" = .ok budget
  wirings : portfolio.rows.map (fun r ↦ wiring r.input) =
    (FactoryBudget.wirings slots budget).map some

theorem Tier.legal {q s slots} (t : Tier q s slots) {r} (member : r ∈ t.portfolio.rows) :
    ∃ w, wiring r.input = some w ∧ FactoryBudget.Fits slots t.budget w := by
  have hit := List.mem_map_of_mem (f := fun row : Row s t.packet ↦ wiring row.input) member
  rw [t.wirings] at hit
  obtain ⟨w, hw, eq⟩ := List.mem_map.mp hit
  exact ⟨w, eq.symm, FactoryBudget.sound hw⟩

def Tier.misses {q s slots} (t : Tier q s slots) (deadline : Nat) : Bool :=
  t.portfolio.rows.all fun r ↦ r.price.all (deadline < ·)

/-- Each legal wiring at this budget has a checked cut or a controller priced over the deadline. -/
def Excluded {q s slots} (tiers : List (Tier q s slots)) (deadline budget : Nat) : Prop :=
  ∀ w, FactoryBudget.Fits slots budget w →
    ∃ t ∈ tiers, t.budget = budget ∧ ∃ r ∈ t.portfolio.rows, wiring r.input = some w ∧
      ∀ c, r.compiled = some c → deadline < cost c.program.blocks

def covered {q s slots} (tiers : List (Tier q s slots)) (deadline stop : Nat) : Bool :=
  let first := (slots.filter (· > 0)).length
  ((List.range stop).filter (first ≤ ·)).all fun n ↦
    tiers.any fun t ↦ t.budget == n && t.misses deadline

open private budget_bounds from FactoryBudget in
theorem cheaper_excluded {q s slots} {tiers : List (Tier q s slots)} {deadline stop : Nat}
    (ok : covered tiers deadline stop = true) {n : Nat} (cheap : n < stop) :
    Excluded tiers deadline n := by
  intro w fit
  have member : n ∈ (List.range stop).filter ((slots.filter (· > 0)).length ≤ ·) :=
    List.mem_filter.mpr ⟨List.mem_range.mpr cheap,
    decide_eq_true (budget_bounds fit).1⟩
  obtain ⟨t, ht, yes⟩ := List.any_eq_true.mp (List.all_eq_true.mp ok n member)
  obtain ⟨budget, misses⟩ := Bool.and_eq_true_iff.mp yes
  have eqn : t.budget = n := beq_iff_eq.mp budget
  obtain ⟨r, hr, wired⟩ := t.portfolio.coverage slots t.budget t.physical t.width w (eqn ▸ fit)
  refine ⟨t, ht, eqn, r, hr, wired, ?_⟩
  intro c hc
  have h := List.all_eq_true.mp misses r hr
  simpa [Row.price, hc] using h

/-- The chosen controller realizes the original channel and meets the deadline for every
bounded execution. Every wiring with fewer lanes has been accounted for. -/
theorem minimum {q s slots} {tiers : List (Tier q s slots)} (t : Tier q s slots) {deadline w}
    (pick : w ∈ t.portfolio.winner) (meets : w.2 ≤ deadline)
    (cheaper : covered tiers deadline t.budget = true) :
    (∃ (r : Row s t.packet) (c : Choice s), t.portfolio.rows[w.1]? = some r ∧
      r.compiled = some c ∧ cost c.program.blocks = w.2 ∧
      (∃ lanes, wiring r.input = some lanes ∧ FactoryBudget.Fits slots t.budget lanes) ∧
      Implements c.program.blocks s ∧
      ∀ time, SequenceBudget.Runtime (c.program.blocks.map Bank.timing) time → time ≤ deadline) ∧
    ∀ n < t.budget, Excluded tiers deadline n := by
  obtain ⟨r, c, atRow, hc, price, correct, bound⟩ := optimal t.portfolio pick
  exact ⟨⟨r, c, atRow, hc, price, t.legal (List.mem_of_getElem? atRow), correct,
    fun time run ↦ ((bound time run).1).trans meets⟩,
    fun _ lt ↦ cheaper_excluded cheaper lt⟩

open private budget_bounds from FactoryBudget in
/-- Exhausting the physical port range excludes every legal installed lane count. -/
theorem exhausted {q s slots} {tiers : List (Tier q s slots)} {deadline}
    (all : covered tiers deadline (slots.sum + 1) = true) (n : Nat) : Excluded tiers deadline n :=
  fun w fit ↦ cheaper_excluded all (Nat.lt_succ_of_le (budget_bounds fit).2) w fit

def Tier.summary {q s slots} (t : Tier q s slots) := Json.mkObj [
  ("lanes", toJson t.budget), ("wirings", toJson t.portfolio.rows.length),
  ("worstNs", toJson (t.portfolio.winner.map Prod.snd))]

inductive Decision (q : Query) (s : EndpointSemantics.UnitarySource) (slots : List Nat) where
  | selected (prior : List (Tier q s slots)) (t : Tier q s slots) (w : Nat × Nat)
      (lanes : List (List Nat)) (pick : w ∈ t.portfolio.winner) (meets : w.2 ≤ q.deadlineNs)
      (wired : (t.portfolio.rows[w.1]?.bind fun r ↦ wiring r.input) = some lanes)
      (cheaper : covered prior q.deadlineNs t.budget = true)
  | unmet (tiers : List (Tier q s slots)) (all : covered tiers q.deadlineNs (slots.sum + 1) = true)

def Decision.report {q s slots} (decision : Decision q s slots) : Json := Id.run do
  let (theoremName, status, count, index, time, tiers, lanes) := match decision with
    | .selected earlier t w wiring .. =>
      (toString ``minimum, "selected", some t.budget, some w.1, some w.2,
        earlier.reverse ++ [t], some wiring)
    | .unmet ts _ => (toString ``exhausted, "deadline-unmet", none, none, none, ts.reverse, none)
  let result := Json.mkObj [("theorem", toJson theoremName), ("status", toJson status),
    ("minimumLanes", toJson count), ("selectedInput", toJson index), ("worstNs", toJson time),
    ("budgets", toJson (tiers.map Tier.summary)), ("deadlineNs", toJson q.deadlineNs),
    ("bellBoundNs", toJson q.bellBoundNs)]
  if let some wiring := lanes then return result.setObjVal! "selectedFactoryLanes" (toJson wiring)
  return result

def Decision.Guarantee {q s slots} : Decision q s slots → Prop
  | .selected prior t w lanes .. =>
    FactoryBudget.Fits slots t.budget lanes ∧
    (∃ (r : Row s t.packet) (c : Choice s), t.portfolio.rows[w.1]? = some r ∧
      wiring r.input = some lanes ∧ r.compiled = some c ∧ cost c.program.blocks = w.2 ∧
      Implements c.program.blocks s ∧
      (∀ a ∈ c.arms, SynthesizedMachine.Fits s.stages.expanded.qubits c.requested a) ∧
      ∀ time, SequenceBudget.Runtime (c.program.blocks.map Bank.timing) time → time ≤ q.deadlineNs) ∧
    ∀ n < t.budget, Excluded prior q.deadlineNs n
  | .unmet tiers _ => ∀ n, Excluded tiers q.deadlineNs n

theorem Decision.sound {q s slots} (d : Decision q s slots) : d.Guarantee := by
  cases d with
  | selected prior t w lanes pick meets wired cheaper =>
    obtain ⟨⟨r, c, atRow, hc, price, ⟨actual, hw, fit⟩, correct, bound⟩, lower⟩ :=
      minimum t pick meets cheaper
    have same : actual = lanes := Option.some.inj (by simpa [atRow, hw] using wired)
    subst lanes
    exact ⟨fit, ⟨r, c, atRow, hw, hc, price, correct, c.installed, bound⟩, lower⟩
  | unmet tiers all => exact exhausted all

def choose (q : Query) (s : EndpointSemantics.UnitarySource) (slots : List Nat) :
    Except String (Decision q s slots) := do
  unless q.format == "qccd.factory-deadline.v1" do throw "unknown factory deadline format"
  if slots.isEmpty then throw "missing installed port counts"
  let first := (slots.filter (· > 0)).length
  let mut tiers : List (Tier q s slots) := []
  for (rows, index) in q.tiers.zipIdx do
    let n := first + index
    unless n ≤ slots.sum do throw "extra budget beyond the installed port count"
    let packet := q.family n rows
    let p ← ControllerPortfolio.read s packet
    if hw : templateSlots packet = .ok slots ∧ packet.getObjValAs? Nat "budget" = .ok n ∧
        p.rows.map (fun r ↦ wiring r.input) = (FactoryBudget.wirings slots n).map some then
      let t : Tier q s slots := ⟨n, packet, p, rows, rfl, hw.1, hw.2.1, hw.2.2⟩
      match h : t.portfolio.winner with
      | some w =>
        if meets : w.2 ≤ q.deadlineNs then
          unless index + 1 == q.tiers.length do throw "unexpected budget after a meeting controller"
          if prior : covered tiers q.deadlineNs t.budget then
            match wired : t.portfolio.rows[w.1]?.bind fun r ↦ wiring r.input with
            | some lanes => return .selected tiers t w lanes h meets wired prior
            | none => throw "missing selected wiring"
          throw "missing a cheaper wiring family"
      | none => pure ()
      tiers := t :: tiers
    else throw "factory portfolio belongs to another template or budget"
  if all : covered tiers q.deadlineNs (slots.sum + 1) then return .unmet tiers all
  throw "incomplete factory budget search"

def verifyFile (input : Json) : Except String Json := do
  let q : Query ← fromJson? input
  let s ← EndpointSemantics.normalizedGates q.source true
  let slots ← q.template.getObjValAs? (List Nat) "slots"
  return (← choose q s slots).report

/-- Every accepted file binds its displayed decision to the original circuit, template and
service bound, including the selected wiring and all lower-cost hardware families. -/
theorem accepted {input receipt} (ok : verifyFile input = .ok receipt) :
    ∃ q s slots, ∃ d : Decision q s slots, fromJson? input = .ok q ∧
      EndpointSemantics.normalizedGates q.source true = .ok s ∧
      q.template.getObjValAs? (List Nat) "slots" = .ok slots ∧ choose q s slots = .ok d ∧
      receipt = d.report ∧ d.Guarantee := by
  cases hq : (fromJson? input : Except String Query) with
  | error e => simp [verifyFile, hq, Bind.bind, Except.bind] at ok
  | ok q =>
    cases hs : EndpointSemantics.normalizedGates q.source true with
    | error e => simp [verifyFile, hq, hs, Bind.bind, Except.bind] at ok
    | ok s =>
      cases hn : q.template.getObjValAs? (List Nat) "slots" with
      | error e => simp [verifyFile, hq, hs, hn, Bind.bind, Except.bind] at ok
      | ok slots =>
        cases hd : choose q s slots with
        | error e => simp [verifyFile, hq, hs, hn, hd, Bind.bind, Except.bind] at ok
        | ok d =>
          exact ⟨q, s, slots, d, rfl, hs, hn, hd, (by
            simpa [verifyFile, hq, hs, hn, hd, Bind.bind, Except.bind, Pure.pure, Except.pure]
              using ok.symm), d.sound⟩

end QCCD.Distributed.FactoryDeadline

open Lean QCCD.Distributed.FactoryDeadline in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_DEADLINE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
