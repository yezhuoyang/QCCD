import PairPlacement

/-! Bell-pair lower bounds for four-sweep relay circuits at fixed data homes. -/
namespace QCCD.Distributed.RelayCost

open Lean Circuit BridgePath PairPlacement

def price (hops : Nat) := if hops ≤ 1 then hops else 4 * (hops - 1)

private theorem price_mono {a b : Nat} (h : a ≤ b) : price a ≤ price b := by
  unfold price
  split_ifs <;> omega

private theorem chain_bound (f : Nat → Nat) (cross : Bridge.Edge → Bool) (a : Nat)
    (bs : List Nat) (ok : ∀ e ∈ edges a bs, f e.2 ≤ f e.1 + (cross e).toNat) :
    f (lastWire a bs) ≤ f a + (edges a bs).countP cross := by
  induction bs generalizing a with
  | nil => simp [lastWire, edges]
  | cons b bs ih =>
    have first := ok (a,b) List.mem_cons_self
    have tail := ih b (fun e he ↦ ok e (List.mem_cons_of_mem _ he))
    calc
      _ ≤ f b + (edges b bs).countP cross := tail
      _ ≤ _ := by cases h : cross (a,b) <;> simp [edges,h] at first ⊢ <;> omega

private theorem edges_last (a t : Nat) (ms : List Nat) :
    edges a (ms ++ [t]) = edges a ms ++ [(lastWire a ms,t)] := by
  induction ms generalizing a with
  | nil => rfl
  | cons b bs ih => simp [edges, lastWire, ih]

/-- The outer hops are each used twice on a multi-hop path. All interior hops are used
four times. Local shuttling or extra local relay wires cannot defeat the distance bound. -/
theorem path_price (c t : Nat) (ms : List Nat) (cross : Bridge.Edge → Bool) :
    price ((edges c (ms ++ [t])).countP cross) ≤ (program c t ms).countP cross := by
  cases ms with
  | nil => cases h : cross (c,t) <;> simp [price, edges, program, h]
  | cons b bs =>
    rw [edges_last]
    cases a : cross (c,b) <;> cases z : cross (lastWire b bs,t) <;>
      simp [program, conjugate, edges, lastWire, a, z, price] <;> (try split_ifs) <;> omega

abbrev Labels := List (List Nat)
def level (labels : Labels) (origin i : Nat) := ((labels[origin]?.getD [])[i]?).getD 0
def validLabels (m : Machine) (labels : Labels) := labels.all fun row ↦ m.links.all fun l ↦
  let a := row[l.a]?.getD 0
  let b := row[l.b]?.getD 0
  decide (OpticalCut.live m l = true → a ≤ b+1 ∧ b ≤ a+1)

private theorem level_link {m labels} (ok : validLabels m labels = true) (origin : Nat)
    {l} (hl : l ∈ m.links) (live : OpticalCut.live m l = true) :
    level labels origin l.a ≤ level labels origin l.b + 1 ∧
    level labels origin l.b ≤ level labels origin l.a + 1 := by
  cases h : labels[origin]? with
  | none => simp [level,h]
  | some row =>
    have r := List.all_eq_true.mp ok row (List.mem_of_getElem? h)
    simpa [level,h] using (of_decide_eq_true (List.all_eq_true.mp r l hl)) live

private theorem resident_capacity {m : Machine} (ok : designOK m = true) {q i : Nat}
    (here : m.homes[q]? = some i) : 0 < m.capacity[i]?.getD 0 := by
  have resident := List.mem_of_getElem? here
  simp only [designOK, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  have bounded : ∀ j ∈ m.homes, j < m.capacity.length := by tauto
  have counts : ∀ p ∈ m.capacity.zipIdx, m.homes.count p.2 ≤ p.1 := by tauto
  have index := bounded i resident
  have entry : (m.capacity[i],i) ∈ m.capacity.zipIdx :=
    List.mk_mem_zipIdx_iff_getElem?.mpr (List.getElem?_eq_getElem index)
  have seated := counts _ entry
  simpa [index] using (List.count_pos_iff.mpr resident).trans_le seated

private theorem step_bound {m labels} (design : designOK m = true)
    (ok : validLabels m labels = true) (origin : Nat)
    {e : Bridge.Edge} (hop : neighbor m e = true) :
    level labels origin (OpticalCutBinding.home m e.2) ≤
    level labels origin (OpticalCutBinding.home m e.1) + (crossing m.homes e).toNat := by
  cases e with
  | mk q r =>
    cases a : m.homes[q]? <;> cases b : m.homes[r]? <;>
      simp [neighbor,a,b] at hop
    rename_i x y
    simp only [OpticalCutBinding.home, crossing, a, b, Option.getD_some]
    by_cases eq : x = y
    · simp [eq]
    · have use := hop.resolve_left eq
      obtain ⟨l,found⟩ := Option.isSome_iff_exists.mp use.1.1
      have bound := level_link ok origin (List.mem_of_find?_eq_some found)
      have dir := List.find?_some found
      simp only [Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at dir
      have different : (x != y) = true := bne_iff_ne.mpr eq
      rw [different]
      have ca := resident_capacity design a
      have cb := resident_capacity design b
      rcases dir with ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩
      · exact (bound (by simp [OpticalCut.live,ca,cb,use.1.2,use.2])).2
      · exact (bound (by simp [OpticalCut.live,ca,cb,use.1.2,use.2])).1

abbrev Route := Bridge.Edge × List Nat
def word (r : Route) := program r.1.1 r.1.2 r.2
def allows (m : Machine) (r : Route) :=
  (edges r.1.1 (r.2 ++ [r.1.2])).all (neighbor m)

def gateBound (m : Machine) (labels : Labels) (e : Bridge.Edge) :=
  let a := OpticalCutBinding.home m e.1
  let b := OpticalCutBinding.home m e.2
  price (level labels a b - level labels a a)

private theorem last_target (a t : Nat) (bs : List Nat) : lastWire a (bs ++ [t]) = t := by
  induction bs generalizing a with
  | nil => rfl
  | cons b bs ih => exact ih b

theorem gate_bound {m labels} (design : designOK m = true) (ok : validLabels m labels = true) (r : Route)
    (allowed : allows m r = true) : gateBound m labels r.1 ≤ (word r).countP (crossing m.homes) := by
  let origin := OpticalCutBinding.home m r.1.1
  have h := chain_bound (fun q ↦ level labels origin (OpticalCutBinding.home m q))
    (crossing m.homes) r.1.1 (r.2 ++ [r.1.2])
    (fun e he ↦ step_bound design ok origin (List.all_eq_true.mp allowed e he))
  rw [last_target] at h
  dsimp [origin] at h
  exact (price_mono (Nat.sub_le_of_le_add (by omega))).trans
    (path_price r.1.1 r.1.2 r.2 (crossing m.homes))

/-- For any admitted schedule implementing these source CNOTs by four sweeps, at any
choice of legal relay paths, the physical preparation count is at least the sum of the bounds. -/
theorem all_schedules {m labels} (ok : validLabels m labels = true) {es routes src jobs}
    (source : List.map Prod.fst routes = es) (legal : routes.all (allows m) = true)
    (emits : List.filterMap edgeOf src = routes.flatMap word) (admit : accept m src jobs = true) :
    (es.map (gateBound m labels)).sum ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  rw [← accepted_charge admit, emits, ← source]
  suffices ∀ rs : List Route, rs.all (allows m) = true →
      ((rs.map Prod.fst).map (gateBound m labels)).sum ≤ charge (rs.flatMap word) m.homes by
    exact this routes legal
  intro rs good
  induction rs with
  | nil => simp [charge]
  | cons r rs ih =>
    obtain ⟨head,tail⟩ := Bool.and_eq_true_iff.mp good
    simpa [charge] using Nat.add_le_add (gate_bound (accepted admit).1 ok r head) (ih tail)

/-- Alternative compilations may install extra relay residents or use other occupied wires.
Only the homes of the operands in the original interactions need to agree. -/
theorem fixed_data_homes {m labels} (ok : validLabels m labels = true) (homes : List Nat)
    {es routes src jobs} (same : ∀ e ∈ es, homes[e.1]? = m.homes[e.1]? ∧
      homes[e.2]? = m.homes[e.2]?)
    (source : List.map Prod.fst routes = es)
    (legal : routes.all (allows {m with homes := homes}) = true)
    (emits : List.filterMap edgeOf src = routes.flatMap word)
    (admit : accept {m with homes := homes} src jobs = true) :
    (es.map (gateBound m labels)).sum ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  have eq : es.map (gateBound m labels) = es.map (gateBound {m with homes := homes} labels) := by
    apply List.map_congr_left
    intro e he
    simp [gateBound, OpticalCutBinding.home, (same e he).1, (same e he).2]
  rw [eq]
  exact all_schedules (m := {m with homes := homes}) ok source legal emits admit

theorem attained_minimum {m labels es chosen} (ok : validLabels m labels = true)
    (attained : List.countP (fun j : Job ↦ j.prep.isSome) chosen = (es.map (gateBound m labels)).sum)
    (homes : List Nat) {routes src jobs}
    (same : ∀ e ∈ es, homes[e.1]? = m.homes[e.1]? ∧ homes[e.2]? = m.homes[e.2]?)
    (source : List.map Prod.fst routes = es)
    (legal : routes.all (allows {m with homes := homes}) = true)
    (emits : List.filterMap edgeOf src = routes.flatMap word)
    (admit : accept {m with homes := homes} src jobs = true) :
    chosen.countP (fun j ↦ j.prep.isSome) ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  rw [attained]
  exact fixed_data_homes ok homes same source legal emits admit

def verifyFile (input : Json) : Except String Json := do
  let run ← input.getObjVal? "run"
  let report ← BridgePath.verifyFile run
  let source ← EndpointSemantics.normalizedGates
    (← (← run.getObjVal? "routing").getObjValAs? String "source") true
  let es := OpticalCut.interactions source.gates
  let m ← run.getObjValAs? Machine "machine"
  let labels ← input.getObjValAs? Labels "levels"
  let paths ← report.getObjValAs? (List (List Nat)) "wirePaths"
  let routes := es.zip (paths.map fun p ↦ p.tail.dropLast)
  let gates ← run.getObjValAs? (List Circuit.Gate) "sourceGates"
  let jobs ← run.getObjValAs? (List Job) "jobs"
  let lowered ← EndpointSemantics.normalizedGates (← run.getObjValAs? String "source") true
  let canonical := EndpointProjection.program m.homes.length 0
    (gates.flatMap fun g ↦ EndpointProjection.statements g g.wires)
  let scheduled ← EndpointSemantics.normalizedGates canonical
  unless scheduled.signature == lowered.signature do throw "scheduled operations differ from relay lowering"
  if h : validLabels m labels = true ∧ routes.map Prod.fst = es ∧ routes.all (allows m) = true ∧
      gates.filterMap edgeOf = routes.flatMap word ∧ accept m gates jobs = true then
    have _ := fixed_data_homes h.1 m.homes (fun _ _ ↦ ⟨rfl,rfl⟩)
      h.2.1 h.2.2.1 h.2.2.2.1 h.2.2.2.2
    let bounds := es.map (gateBound m labels)
    let actual := jobs.countP (fun j ↦ j.prep.isSome)
    let minimum := bounds.sum
    let reason := if eq : actual = minimum then
      let _ := @attained_minimum m labels es jobs h.1 eq
      toString ``attained_minimum
      else toString ``fixed_data_homes
    return Json.mkObj [("scheduledPairs", toJson actual), ("lowerBound", toJson minimum),
      ("attained", toJson (actual == minimum)), ("gateLowerBounds", toJson bounds),
      ("wirePaths", toJson paths), ("theorem", toJson reason)]
  throw "invalid optical distance witness, routed word or circuit admission"

end QCCD.Distributed.RelayCost

open Lean QCCD.Distributed.RelayCost in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RELAY_COST" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
