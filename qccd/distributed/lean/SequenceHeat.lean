import ThermalBinding

/-! Carry physical ion heat through any sequence of installed feedback arms on their retimed
resource clocks. A missing finite ceiling means the ion can enter with arbitrarily much heat. -/
namespace QCCD.Distributed.SequenceHeat

open ThermalSafety SymbolicClock RetryClock Dynamic.Parallel

abbrev Cap := Option Nat

def Fits (heat : Nat) : Cap → Prop
  | none => True
  | some upper => heat ≤ upper

def below : Cap → Cap → Bool
  | _, none => true
  | some x, some y => decide (x ≤ y)
  | none, some _ => false

theorem fits_weaken {x lo hi} (h : Fits x lo) (order : below lo hi) : Fits x hi := by
  cases lo <;> cases hi <;> simp_all [Fits,below]; omega

def join : Cap → Cap → Cap
  | some a, some b => some (max a b)
  | _, _ => none

/-- Maximum elapsed time between two max-plus expressions, when a path-wise bound exists. -/
private def termGap (t : Term) : Time → Cap
  | .path u => if t.jobs.Sublist u.jobs then some (t.fixed-u.fixed) else none
  | .join a b => match termGap t a, termGap t b with
    | some x, some y => some (min x y)
    | x, none | none, x => x

private def gap : Time → Time → Cap
  | .path t, epoch => termGap t epoch
  | .join a b, epoch => join (gap a epoch) (gap b epoch)

structure Summary where
  cursor : Time
  epoch : Time
  base : Cap

/-- The executable bound rechecks the symbolic inequality before using a finite gap. -/
def limit (rate : Nat) (s : Summary) (t : Time) : Cap := do
  let b ← s.base
  if rate = 0 then return b
  let k ← gap t s.epoch
  guard (t.bounded (s.epoch.advance k none))
  return b+rate*k

def Represents (d : Nat → Nat) (rate : Nat) (s : Summary) (h : Heat) :=
  h.cursor = s.cursor.eval d ∧ s.epoch.eval d ≤ h.cursor ∧
    Fits h.quanta (s.base.map (· + rate*(h.cursor-s.epoch.eval d)))

private theorem limit_sound {d rate s h} (rep : Represents d rate s h) (t : Time)
    (ordered : h.cursor ≤ t.eval d) :
    Fits (h.quanta + rate*(t.eval d-h.cursor)) (limit rate s t) := by
  obtain ⟨_,epoch,bound⟩ := rep
  cases base : s.base with
  | none => simp [limit,base,Fits]
  | some b =>
    simp only [base,Option.map_some,Fits] at bound
    by_cases z : rate = 0
    · simpa [limit,base,z,Fits] using bound
    cases g : gap t s.epoch with
    | none => simp [limit,base,z,g,Fits]
    | some k =>
      by_cases test : t.bounded (s.epoch.advance k none) = true
      · have hi := Time.bounded_sound test d
        simp [Time.advance_eval] at hi
        have delta : (h.cursor-s.epoch.eval d)+(t.eval d-h.cursor) ≤ k := by omega
        have grow := Nat.mul_le_mul_left rate delta
        rw [Nat.mul_add] at grow
        simpa [limit,base,z,g,test,Fits] using
          (show h.quanta + rate*(t.eval d-h.cursor) ≤ b+rate*k by omega)
      · simp [limit,base,z,g,test,Fits]

def stepHeat (rate : Nat) (h : Heat) (f : ThermalSafety.Frame Nat) : Heat :=
  ⟨f.finish, if f.effect.cool then 0 else
    h.quanta + rate*(f.start-h.cursor) + rate*(f.finish-f.start) + f.effect.deposit⟩

private def advance (s : Summary) (f : ThermalSafety.Frame Time) : Summary :=
  if f.effect.cool then ⟨f.finish,f.finish,some 0⟩
  else ⟨f.finish,s.epoch,s.base.map (·+f.effect.deposit)⟩

private theorem advance_sound {d rate s h} (rep : Represents d rate s h) (f : ThermalSafety.Frame Time)
    (order : h.cursor ≤ f.start.eval d) (dur : f.start.eval d ≤ f.finish.eval d) :
    Represents d rate (advance s f) (stepHeat rate h (evaluate d f)) := by
  obtain ⟨_,epoch,bound⟩ := rep
  cases cool : f.effect.cool with
  | true => simp [Represents,advance,cool,stepHeat,evaluate,Fits]
  | false =>
    refine ⟨by simp [advance,cool,stepHeat,evaluate], by simp [advance,cool,stepHeat,evaluate]; omega, ?_⟩
    cases base : s.base with
    | none => simp [advance,cool,base,Fits]
    | some b =>
      simp only [base,Option.map_some,Fits] at bound
      have dt : f.finish.eval d-s.epoch.eval d =
        (h.cursor-s.epoch.eval d)+(f.start.eval d-h.cursor)+(f.finish.eval d-f.start.eval d) := by omega
      simp [advance,cool,base,Fits,stepHeat,evaluate,dt,Nat.mul_add]
      omega

def scan (rate budget : Nat) (s : Summary) : List (ThermalSafety.Frame Time) → Option Summary
  | [] => some s
  | f :: fs => do
    guard (s.cursor.bounded f.start && f.start.bounded f.finish)
    guard (!f.effect.gate || below (limit rate s f.start) (some budget))
    scan rate budget (advance s f) fs

theorem scan_sound {rate budget s t} {fs : List (ThermalSafety.Frame Time)} (ok : scan rate budget s fs = some t)
    {d h} (rep : Represents d rate s h) :
    Safe rate budget h (fs.map (evaluate d)) ∧
    Represents d rate t ((fs.map (evaluate d)).foldl (stepHeat rate) h) := by
  induction fs generalizing s h with
  | nil => simp [scan] at ok; subst t; exact ⟨trivial,rep⟩
  | cons f fs ih =>
    by_cases a : (s.cursor.bounded f.start && f.start.bounded f.finish) = true
    · by_cases b : (!f.effect.gate || below (limit rate s f.start) (some budget)) = true
      · simp [scan,a,b] at ok
        obtain ⟨beg,ends⟩ := Bool.and_eq_true_iff.mp a
        have order := Time.bounded_sound beg d
        rw [← rep.1] at order
        have dur := Time.bounded_sound ends d
        obtain ⟨rest,last⟩ := ih ok (advance_sound rep f order dur)
        exact ⟨⟨order,dur,fun gate ↦ fits_weaken (hi := some budget) (limit_sound rep f.start order)
          (by simpa [show f.effect.gate = true from gate] using b),rest⟩,last⟩
      · simp [scan,a,b] at ok
    · simp [scan,a] at ok

variable {R : Type} [DecidableEq R]
abbrev Plan (R : Type) := List (Row R)

def transition (rate budget : Nat) (entry : Cap) (p : Plan R) : Option Cap := do
  let last ← scan rate budget ⟨zero,zero,entry⟩ (frames (emptyCalendar R) p)
  return limit rate last last.cursor

def actual (p : Plan R) (d : Nat → Nat) :=
  physical p (run ⟨[],0,0⟩ (p.map fun r ↦ timed d r.1))

theorem transition_sound {rate budget entry out} {p : Plan R}
    (ok : transition rate budget entry p = some out) (d : Nat → Nat) {h : Nat} (init : Fits h entry) :
    Safe rate budget ⟨0,h⟩ (actual p d) ∧
    Fits (((actual p d).foldl (stepHeat rate) ⟨0,h⟩).quanta) out := by
  generalize eq : scan rate budget ⟨zero,zero,entry⟩ (frames (emptyCalendar R) p) = result at ok
  unfold transition at ok
  rw [eq] at ok
  cases result with
  | none => contradiction
  | some last =>
    simp at ok
    subst out
    have initial : Represents d rate ⟨zero,zero,entry⟩ ⟨0,h⟩ := by
      cases entry <;> simp_all [Represents,zero,Time.eval,Term.eval,Fits]
    obtain ⟨safe,ends⟩ := scan_sound eq initial
    have same := frames_exact p (d := d) (s := (⟨[],0,0⟩ : State R))
      (a := emptyCalendar R) (by simp [Agrees,emptyCalendar,zero,Time.eval,Term.eval,Dynamic.Parallel.get])
    rw [same] at safe ends
    refine ⟨safe,?_⟩
    simpa [ends.1] using limit_sound ends last.cursor (by rw [ends.1])

/-- A choice can depend on previous outcomes. Every block can have different service times. -/
inductive Plays : List (List (Plan R)) → List (List (ThermalSafety.Frame Nat)) → Prop where
  | nil : Plays [] []
  | cons {p bank bs traces} (member : p ∈ bank) (d : Nat → Nat) (tail : Plays bs traces) :
      Plays (bank::bs) (actual p d :: traces)

def offset (t : Nat) (f : ThermalSafety.Frame Nat) : ThermalSafety.Frame Nat := ⟨t+f.start,t+f.finish,f.effect⟩
def shift (t : Nat) (h : Heat) : Heat := ⟨t+h.cursor,h.quanta⟩

def joined (t : Nat) : List (List (ThermalSafety.Frame Nat)) → List (ThermalSafety.Frame Nat)
  | [] => []
  | fs :: rest => fs.map (offset t) ++ joined (t + fs.foldl (fun _ f ↦ f.finish) 0) rest

private theorem step_shift (r t : Nat) (h : Heat) (f : ThermalSafety.Frame Nat) :
    stepHeat r (shift t h) (offset t f) = shift t (stepHeat r h f) := by
  simp [stepHeat,shift,offset,Nat.add_sub_add_left]

private theorem attach {r b h} {fs : List (ThermalSafety.Frame Nat)} (safe : Safe r b h fs)
    (t : Nat) (tail : List (ThermalSafety.Frame Nat)) (rest : Safe r b (shift t (fs.foldl (stepHeat r) h)) tail) :
    Safe r b (shift t h) (fs.map (offset t) ++ tail) := by
  induction fs generalizing h with
  | nil => exact rest
  | cons f fs ih =>
    obtain ⟨a,z,g,ok⟩ := safe
    change _ ∧ _ ∧ _ ∧ Safe r b (stepHeat r (shift t h) (offset t f)) _ 
    rw [step_shift]
    exact ⟨by simpa [shift,offset] using a, by simpa [offset] using z,
      by simpa [offset,shift,Nat.add_sub_add_left] using g, ih ok rest⟩

private theorem cursor_end (r : Nat) (fs : List (ThermalSafety.Frame Nat)) (h : Heat) :
    (fs.foldl (stepHeat r) h).cursor = fs.foldl (fun _ f ↦ f.finish) h.cursor := by
  induction fs generalizing h with
  | nil => rfl
  | cons f fs ih => exact ih (stepHeat r h f)

def exitCap (rate budget : Nat) (entry : Cap) (bank : List (Plan R)) : Cap :=
  bank.foldl (fun cap p ↦ join cap ((transition rate budget entry p).getD none)) (some 0)

def acceptedBanks (rate budget : Nat) (entry : Cap) : List (List (Plan R)) → Bool
  | [] => true
  | bank :: bs =>
    let out := exitCap rate budget entry bank
    bank.all (fun p ↦ (transition rate budget entry p).any (below · out)) &&
      acceptedBanks rate budget out bs

private abbrev HeatLibrary (R : Type) := List (List (Plan R))

private def ceilings (r b : Nat) (entry : Cap) : HeatLibrary R → List Cap
  | [] => []
  | bank :: bs =>
    let next := exitCap r b entry bank
    next :: ceilings r b next bs

private theorem ceiling_history (r b : Nat) (initial : Cap) (banks : HeatLibrary R) (past : List Cap) :
    banks.foldl (fun xs bank ↦ exitCap r b (xs.head?.getD initial) bank :: xs) past =
      (ceilings r b (past.head?.getD initial) banks).reverse ++ past := by
  induction banks generalizing past with
  | nil => simp [ceilings]
  | cons bank bs ih => rw [List.foldl_cons, ih]; simp [ceilings, List.append_assoc]

private structure BankStep (r b : Nat) (entry : Cap) (bank : List (Plan R)) where
  ceiling : Cap
  safe : Bool
  exactCeiling : ceiling = exitCap r b entry bank
  exactCheck : safe = bank.all (fun p ↦ (transition r b entry p).any (below · ceiling))

private def checkStep (r b : Nat) (entry : Cap) (bank : List (Plan R)) : BankStep r b entry bank :=
  let results := bank.map (transition r b entry)
  let ceiling := results.foldl (fun cap result ↦ join cap (result.getD none)) (some 0)
  let safe := results.all (fun result ↦ result.any (below · ceiling))
  ⟨ceiling, safe, by simp [ceiling, results, exitCap, List.foldl_map],
    by simp only [safe, results, List.all_map, Function.comp_def]⟩

private abbrev StepCache (r b : Nat) (lib : HeatLibrary R) :=
  (k : Nat) → (e : Cap) → Option (BankStep r b e (lib[k]?.getD []))

private def remember {r b} {lib : HeatLibrary R} (cache : StepCache r b lib) (k : Nat) (e : Cap)
    (step : BankStep r b e (lib[k]?.getD [])) : StepCache r b lib := fun j f ↦
  if hk : k = j then
    if he : e = f then some (hk ▸ he ▸ step) else cache j f
  else cache j f

private def indexed (lib : HeatLibrary R) (order : List Nat) :=
  order.map (fun k ↦ lib[k]?.getD [])

/-- Reusing a result requires both the physical block and its entry heat to agree. The
returned decision and every boundary ceiling equal the full scan, including on rejection. -/
private def scanOrder (r b : Nat) (lib : HeatLibrary R) (cache : StepCache r b lib) (entry : Cap)
    (order : List Nat) : {v : Bool × List Cap //
      v.1 = acceptedBanks r b entry (indexed lib order) ∧
      v.2 = ceilings r b entry (indexed lib order)} :=
  match order with
  | [] => ⟨(true, []), rfl, rfl⟩
  | k :: ks => Id.run do
    let bank := lib[k]?.getD []
    let (v, more) := match cache k entry with
      | some hit => (hit, cache)
      | none =>
        let step := checkStep r b entry bank
        (step, remember cache k entry step)
    let tail := scanOrder r b lib more v.ceiling ks
    return ⟨(v.safe && tail.val.1, v.ceiling :: tail.val.2), by
      change (v.safe && tail.val.1) = _ ∧ (v.ceiling :: tail.val.2) = _
      rw [v.exactCheck, tail.property.1, tail.property.2, v.exactCeiling]
      exact ⟨rfl, rfl⟩⟩


/-- Gate-entry safety on one absolute timeline, carrying both residual and idle heat
through every join, for every combination of branches and finite service times. -/
theorem whole_run_safe {r b entry} {banks : List (List (Plan R))}
    (pass : acceptedBanks r b entry banks) {traces} (play : Plays banks traces)
    (t heat : Nat) (initial : Fits heat entry) :
    Safe r b ⟨t,heat⟩ (joined t traces) := by
  induction play generalizing entry t heat with
  | nil => trivial
  | @cons p bank bs traces mem d tail ih =>
    obtain ⟨each,more⟩ := Bool.and_eq_true_iff.mp pass
    have checked := List.all_eq_true.mp each p mem
    cases h : transition r b entry p with
    | none => simp [h] at checked
    | some out =>
      have le : below out (exitCap r b entry bank) := by simpa [h] using checked
      obtain ⟨localSafe,ends⟩ := transition_sound h d initial
      have bound := fits_weaken ends le
      let fs := actual p d
      apply attach localSafe t
      have next := ih more (t + fs.foldl (fun _ f ↦ f.finish) 0) _ bound
      simpa [shift,fs,cursor_end] using next

/-- A uniform boundary ceiling permits any sequence of these calibrated native banks. -/
def LibraryClosed (r b : Nat) (bound : Cap) (lib : List (List (Plan R))) : Prop :=
  ∀ bank ∈ lib, ∀ p ∈ bank, ((transition r b bound p).any (below · bound)) = true

instance (r b : Nat) (bound : Cap) (lib : List (List (Plan R))) :
    Decidable (LibraryClosed r b bound lib) := by unfold LibraryClosed; infer_instance

theorem library_safe {r b bound} {lib banks : List (List (Plan R))}
    (closed : LibraryClosed r b bound lib) (members : ∀ bank ∈ banks, bank ∈ lib)
    {traces} (play : Plays banks traces) (t heat : Nat) (initial : Fits heat bound) :
    Safe r b ⟨t,heat⟩ (joined t traces) := by
  induction play generalizing t heat with
  | nil => trivial
  | @cons p bank bs traces mem d tail ih =>
    have checked := closed bank (members bank List.mem_cons_self) p mem
    cases h : transition r b bound p with
    | none => simp [h] at checked
    | some out =>
      have le : below out bound := by simpa [h] using checked
      obtain ⟨safe, ends⟩ := transition_sound h d initial
      let fs := actual p d
      apply attach safe t
      have next := ih (fun k hk ↦ members k (List.mem_cons_of_mem _ hk))
        (t + fs.foldl (fun _ f ↦ f.finish) 0) _ (fits_weaken ends le)
      simpa [shift, fs, cursor_end] using next

def lastHeat (r b : Nat) (entry : Cap) (bs : List (List (Plan R))) : Cap :=
  bs.foldl (exitCap r b) entry

theorem accepted_append (r b : Nat) (entry : Cap) (xs ys : List (List (Plan R))) :
    acceptedBanks r b entry (xs ++ ys) =
      (acceptedBanks r b entry xs && acceptedBanks r b (lastHeat r b entry xs) ys) := by
  induction xs generalizing entry with
  | nil => simp [acceptedBanks,lastHeat]
  | cons x xs ih => simp [acceptedBanks,lastHeat,ih,Bool.and_assoc]

def laps {α : Type} (xs : List α) : Nat → List α
  | 0 => []
  | n+1 => xs ++ laps xs n

/-- A two-lap fixed point certifies all finite repetition counts, including a final open tail. -/
theorem all_positive_repetitions {r b entry} {cycle tail : List (List (Plan R))}
    (checked : acceptedBanks r b entry (cycle ++ (cycle ++ tail)) = true)
    (fixed : lastHeat r b (lastHeat r b entry cycle) cycle = lastHeat r b entry cycle)
    (extra : Nat) : acceptedBanks r b entry (cycle ++ (laps cycle extra ++ tail)) = true := by
  rw [accepted_append, Bool.and_eq_true_iff, accepted_append, Bool.and_eq_true_iff, fixed] at checked
  rw [accepted_append, Bool.and_eq_true_iff]
  refine ⟨checked.1, ?_⟩
  induction extra with
  | zero => simpa [laps] using checked.2.2
  | succ n ih =>
    rw [laps, List.append_assoc, accepted_append, Bool.and_eq_true_iff, fixed]
    exact ⟨checked.2.1, ih⟩

theorem repeated_heat_safe {r b entry} {cycle tail : List (List (Plan R))}
    (checked : acceptedBanks r b entry (cycle ++ (cycle ++ tail)) = true)
    (fixed : lastHeat r b (lastHeat r b entry cycle) cycle = lastHeat r b entry cycle)
    (extra : Nat) {traces} (play : Plays (cycle ++ (laps cycle extra ++ tail)) traces)
    (t heat : Nat) (initial : Fits heat entry) :
    ThermalSafety.Safe r b ⟨t,heat⟩ (joined t traces) :=
  whole_run_safe (all_positive_repetitions checked fixed extra) play t heat initial

private theorem ceilings_append (r b : Nat) (e : Cap) (xs ys : HeatLibrary R) :
    ceilings r b e (xs ++ ys) = ceilings r b e xs ++ ceilings r b (lastHeat r b e xs) ys := by
  induction xs generalizing e with
  | nil => simp [ceilings,lastHeat]
  | cons x xs ih => simp [ceilings,lastHeat,ih]

private theorem ceilings_length (r b : Nat) (e : Cap) (xs : HeatLibrary R) :
    (ceilings r b e xs).length = xs.length := by
  induction xs generalizing e <;> simp [ceilings, *]

private theorem final_ceiling (r b : Nat) (e : Cap) (xs : HeatLibrary R) :
    (ceilings r b e xs).foldl (fun _ x ↦ x) e = lastHeat r b e xs := by
  induction xs generalizing e <;> simp [ceilings, lastHeat, *]

private def atCut (entry : Cap) (caps : List Cap) (n : Nat) :=
  (caps.take n).foldl (fun _ x ↦ x) entry

private theorem prefix_ceiling (r b : Nat) (entry : Cap) (xs ys : HeatLibrary R) :
    atCut entry (ceilings r b entry (xs ++ ys)) xs.length = lastHeat r b entry xs := by
  rw [atCut, ceilings_append, ← ceilings_length r b entry xs, List.take_left]
  exact final_ceiling ..

private def certifyLap (r b : Nat) (entry : Cap) (cycle tail : HeatLibrary R)
    (caps : List Cap) (exactCaps : caps = ceilings r b entry (cycle ++ (cycle ++ tail)))
    (pass : acceptedBanks r b entry (cycle ++ (cycle ++ tail)) = true) : Except String Unit := do
  if stable : atCut entry caps (cycle.length + cycle.length) = atCut entry caps cycle.length then
    have fixed : lastHeat r b (lastHeat r b entry cycle) cycle = lastHeat r b entry cycle := by
      have first := prefix_ceiling r b entry cycle (cycle ++ tail)
      have second := prefix_ceiling r b entry (cycle ++ cycle) tail
      rw [List.length_append, List.append_assoc] at second
      rw [exactCaps, first, second] at stable
      simpa [lastHeat, List.foldl_append] using stable
    have _ := repeated_heat_safe pass fixed
    return ()
  throw "thermal ceilings after the first and second lap differ"


/-- A zero-duration global observation charges every ion through the last event on any module. -/
def fence : Row R := (⟨⟨[],0,true⟩,none,false⟩,some ⟨false,false,0⟩)

theorem fence_time (s : State R) (d : Nat → Nat) :
    (step s (timed d (fence (R := R)).1)).1 = s.horizon := rfl

/-- The time offset used by `joined` is the entire block's retimed completion time,
including other modules and factory events that have no effect on this ion. -/
theorem fenced_finish (p : Plan R) (d : Nat → Nat) (s : State R) (initial : Nat) :
    (physical (p ++ [fence]) (run s ((p ++ [fence]).map fun (r : Row R) ↦ timed d r.1))).foldl
      (fun _ f ↦ f.finish) initial = (final s (p.map fun r ↦ timed d r.1)).horizon := by
  induction p generalizing s initial with
  | nil => rfl
  | cons item tail ih =>
    obtain ⟨c,e⟩ := item
    let ev := timed d c
    cases e with
    | none => simpa [physical,run,final,ev] using ih (step s ev).2 initial
    | some op => simpa [physical,run,final,ev] using ih (step s ev).2 ((step s ev).1+ev.duration)

section
private def testGate : Row Nat := (⟨⟨[0],1,false⟩,none,false⟩,some ⟨true,false,0⟩)
private def testWait (duration : Nat) (retry : Option Nat) : Row Nat :=
  (⟨⟨[1],duration,false⟩,retry,false⟩,none)
private def testCool : Row Nat := (⟨⟨[0],1,false⟩,none,false⟩,some ⟨false,true,0⟩)

-- The other module runs until tick 9. The next gate would start with nine quanta.
example : acceptedBanks 1 5 (some 0) [[[testGate,testWait 9 none,fence]]] = true := by decide
example : acceptedBanks 1 5 (some 0) [[[testGate,fence]]] = true := by decide
example : acceptedBanks 1 5 (some 0)
    [[[testGate,testWait 9 none,fence]],[[testGate,fence]]] = false := by decide
-- An arbitrarily long Bell wait gives an unbounded exit, which a genuine reset can cool.
example : transition 1 5 (some 0) [testWait 0 (some 0),fence] = some none := by decide
example : acceptedBanks 1 5 (some 0)
    [[[testWait 0 (some 0),fence]],[[testCool,testGate,fence]]] = true := by decide
example : LibraryClosed 1 5 none
    [[[testWait 0 (some 0),fence]],[[testCool,testGate,fence]]] := by decide
example : ¬ LibraryClosed 1 5 none
    [[[testWait 0 (some 0),fence]],[[testGate,fence]]] := by decide
end

open Lean

private abbrev NativePlan := Plan NetworkRetiming.Resource

private structure Ion where
  owner : Nat
  index : Nat
  initial : Nat
  scale : Nat
  rate : Nat
  budget : Nat
  deriving BEq

private structure Arm where
  ions : List Ion
  plans : Array NativePlan
  installation : List Json
  entrySites : List (List Nat)
  exitSites : List (List Nat)

private def ionPlan (m : ThermalBinding.Model) (ion : Nat) (rows : List NetworkRetiming.Row) :
    Except String NativePlan := do
  let mut charges := m.steps
  let mut plan := #[]
  for r in rows do
    if r.node.module == some m.module then
      let ch :: tail := charges | throw "missing native thermal step"
      charges := tail
      unless r.node.instruction == some ch.index do throw "thermal instruction index differs"
      let some deposit := ch.deposit[ion]? | throw "missing deposited heat for ion"
      let cool := ch.cooling.any (fun scope ↦ scope.broadcast || scope.ions.contains ion)
      plan := plan.push (r.command,some ⟨ch.gates.contains ion,cool,deposit⟩)
    else plan := plan.push (r.command,none)
  unless charges.isEmpty do throw "extra native thermal steps"
  return (plan.push fence).toList

private def readArm (spliced : Bool) (w : Json) : Except String Arm := do
  let rows ← NetworkRetiming.clockRows (← w.getObjValAs? EndpointClock.Clock "clock")
  let models ← w.getObjValAs? (List ThermalBinding.Model) "modules"
  let endpoints ← w.getObjValAs? (List Json) "endpoints"
  let mut ions := #[]
  let mut plans := #[]
  let mut installation := #[]
  let mut entries := #[]
  let mut exits := #[]
  for (m,ep) in models.zip endpoints do
    let hw ← ep.getObjValAs? DeviceSchedule.Hardware "hardware"
    let raw ← ep.getObjValAs? Dynamic.HardwareExecution "execution"
    let final := raw.instructions.foldl (Dynamic.nextPlacement hw.device) raw.initial
    entries := entries.push raw.initial
    exits := exits.push final
    if !spliced && final != raw.initial then
      throw "ion positions differ at a thermal block boundary"
    installation := installation.push (Json.arr #[← ep.getObjVal? "hardware",
      toJson m.coolSites,toJson m.removesAll,toJson m.broadcastable,toJson m.coolingNs])
    for (initial,q) in m.initial.toList.zipIdx do
      ions := ions.push ⟨m.module,q,initial,m.scale,m.rate,m.budget⟩
      plans := plans.push (← ionPlan m q rows)
  return ⟨ions.toList,plans,installation.toList,entries.toList,exits.toList⟩

private def readBank (spliced : Bool) (rows : List Json) : Except String (List Arm) := do
  let _ ← ThermalBinding.verifyFile (Json.mkObj [("cases",toJson rows)])
  let mut keys := #[]
  let mut calls := none
  for row in rows do
    let jobs ← (← row.getObjVal? "circuit").getObjValAs? (List Circuit.Job) "jobs"
    let remote := jobs.filter (·.prep.isSome)
    if let some n := calls then
      unless n == remote.length do throw "inconsistent remote call count"
    calls := some remote.length
    keys := keys.push (remote.foldl (fun k j ↦ 8*k+4*j.negative.toNat+2*j.m1.toNat+j.m2.toNat) 0)
  unless keys.size == 8^(calls.getD 0) && keys.toList.mergeSort == List.range keys.size do
    throw "missing or duplicate signed thermal arm"
  let arms ← rows.mapM (readArm spliced)
  let some first := arms.head? | throw "empty thermal bank"
  unless arms.all (·.entrySites == first.entrySites) do throw "thermal arms have different entry sites"
  return arms

def verifyFile (input : Json) : Except String Json := do
  let spliced := (input.getObjValAs? Bool "physicalSplices").toOption.getD false
  let library ← (← input.getObjValAs? (List (List Json)) "banks").mapM (readBank spliced)
  let some first := library.head?.bind List.head? | throw "missing native thermal calibration"
  unless library.all (·.all (fun a ↦ a.ions == first.ions && a.installation == first.installation &&
      (spliced || a.entrySites == first.entrySites))) do
    throw "device, placement or ion calibration changes across thermal arms"
  if (input.getObjValAs? Bool "universalHeat").toOption == some true then
    let mut results := #[]
    for (ion,i) in first.ions.zipIdx do
      let plans ← library.mapM (·.mapM (fun arm ↦ arm.plans[i]?.elim (throw "missing ion plan") pure))
      let initial := some ion.initial
      let worst := plans.foldl (fun cap bank ↦ join cap (exitCap ion.rate ion.budget initial bank)) initial
      let candidates : List Cap := [none, worst, some ion.budget, initial]
      let some bound := candidates.find? (fun h ↦ below initial h && decide (LibraryClosed ion.rate ion.budget h plans))
        | throw s!"no invariant heat ceiling for module {ion.owner} ion {ion.index}"
      if closed : LibraryClosed ion.rate ion.budget bound plans then
        if starts : below initial bound then
          have _ := fun (banks : List (List NativePlan)) ↦ @library_safe _ _ _ _ _ _ banks closed
          have _ := fits_weaken (x := ion.initial) (lo := initial) (Nat.le_refl _) starts
          results := results.push (Json.mkObj [("module",toJson ion.owner),("ion",toJson ion.index),
            ("scale",toJson ion.scale),("initial",toJson ion.initial),("budget",toJson ion.budget),
            ("invariantCeiling",toJson bound)])
        else throw "initial heat exceeds its boundary ceiling"
      else throw "invalid library heat invariant"
    return Json.mkObj [("theorem",toJson (toString ``library_safe)), ("blocks",toJson library.length),
      ("signedPrograms",toJson (library.map List.length).sum),("ions",Json.arr results)]
  let order ← input.getObjValAs? (List Nat) "order"
  let width ← if (input.getObjVal? "cycleBlocks").isOk then
    some <$> input.getObjValAs? Nat "cycleBlocks" else pure none
  if let some n := width then
    unless n > 0 && 2*n ≤ order.length do throw "a repeat proof needs two complete nonempty laps"
  let blocks ← order.mapM fun k ↦ library[k]?.elim (throw "absent thermal block") pure
  for (previous,next) in blocks.zip (blocks.drop 1) do
    let some nextArm := next.head? | throw "empty thermal successor"
    unless previous.all (·.exitSites == nextArm.entrySites) do
      throw "physical exits differ from the next thermal block entry"
  let mut results := #[]
  for (ion,i) in first.ions.zipIdx do
    let plans ← library.mapM (·.mapM (fun arm ↦ arm.plans[i]?.elim (throw "missing ion plan") pure))
    let entry := some ion.initial
    let scan := scanOrder ion.rate ion.budget plans (fun _ _ ↦ none) entry order
    if ok : scan.val.1 then
      have pass := scan.property.1.symm.trans ok
      have _ := @whole_run_safe _ _ ion.rate ion.budget entry (indexed plans order) pass
      if let some n := width then
        let lap := order.take n
        let tail := order.drop (2*n)
        if eq : order = lap ++ (lap ++ tail) then
          have checked : acceptedBanks ion.rate ion.budget entry
              (indexed plans lap ++ (indexed plans lap ++ indexed plans tail)) = true := by
            simpa only [eq, indexed, List.map_append] using pass
          have parsed : indexed plans order =
              indexed plans lap ++ (indexed plans lap ++ indexed plans tail) := by
            conv_lhs => rw [eq]
            simp [indexed]
          certifyLap ion.rate ion.budget entry (indexed plans lap) (indexed plans tail) _
            (scan.property.2.trans (congrArg (ceilings ion.rate ion.budget entry) parsed)) checked
        else throw "native block order does not contain two identical initial laps"
      results := results.push (Json.mkObj [("module",toJson ion.owner),("ion",toJson ion.index),
        ("scale",toJson ion.scale),("initial",toJson ion.initial),("budget",toJson ion.budget),
        ("boundaryCeilings",toJson scan.val.2)])
    else throw s!"cannot certify linked gate-entry heat or clock order for module {ion.owner} ion {ion.index}"
  let theoremName := if width.isSome then ``repeated_heat_safe else ``whole_run_safe
  let cycle := width.toList.flatMap fun n ↦ [("cycle",toJson (order.take n)),
    ("tail",toJson (order.drop (2*n)))]
  return Json.mkObj (cycle ++ [("theorem",toJson (toString theoremName)),
    ("fenceTheorem",toJson (toString ``fenced_finish)),("blocks",toJson blocks.length),
    ("signedBranches",toJson (blocks.map List.length).prod),("ions",Json.arr results)])

end QCCD.Distributed.SequenceHeat

open Lean QCCD.Distributed.SequenceHeat in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SEQUENCE_HEAT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
