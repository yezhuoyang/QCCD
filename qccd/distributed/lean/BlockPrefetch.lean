import EndpointClock
import ThermalSafety

/-! Earliest starts for the event and resource order of a recorded signed controller path. -/
namespace QCCD.Distributed.BlockPrefetch

open Lean EndpointClock

structure Edge where
  src : Nat
  lag : Int

abbrev Graph := Array (List Edge)

def tick (ts : Array Nat) (i : Nat) : Nat := ts[i]?.getD 0

def Legal (g : Graph) (t : Nat → Nat) : Prop :=
  ∀ i : Fin g.size, ∀ e ∈ g[i], (t e.src : Int) + e.lag ≤ t i

def Tight (g : Graph) (t rank : Nat → Nat) : Prop :=
  ∀ i : Fin g.size, t i = 0 ∨ ∃ e ∈ g[i], e.src < g.size ∧ rank e.src < rank i ∧
    (t i : Int) ≤ t e.src + e.lag

/-- A tight dependency reaching each positive time proves a lower bound on every feasible
    clock, including schedules that delay a preparation and issue later commands offline. -/
theorem earliest {g : Graph} {t rank : Nat → Nat} (w : Tight g t rank)
    {other : Nat → Nat} (feasible : Legal g other) (i : Fin g.size) : t i ≤ other i := by
  suffices ∀ k, ∀ j : Fin g.size, rank j = k → t j ≤ other j from this _ i rfl
  intro k
  induction k using Nat.strong_induction_on with
  | h k ih =>
    intro j eq
    rcases w j with z | ⟨e, mem, valid, smaller, bound⟩
    · simp [z]
    · have prev := ih (rank e.src) (smaller.trans_eq eq) ⟨e.src,valid⟩ rfl
      have after := feasible j e mem
      change t e.src ≤ other e.src at prev
      omega

structure Mark where
  time : Nat
  priority : Nat
  id : Nat
  delta : Nat

structure Span where
  id : Nat
  original : Nat
  packed : Nat
  ns : Nat

def shorter : Nat → Nat → List Span → Bool
  | _, _, [] => true
  | a, b, s :: ss =>
    b ≤ s.packed && s.packed-b ≤ s.original-a &&
      shorter (s.original+s.ns) (s.packed+s.ns) ss

def frames (time : Span → Nat) (effect : Nat → ThermalSafety.Effect) (ss : List Span) :=
  ss.map fun s ↦ (⟨time s,time s+s.ns,effect s.id⟩ : ThermalSafety.Frame Nat)

/-- Each two-ion gate stays within the original heat budget whenever local idle gaps only
    shrink. The quantification includes every ion's calibrated deposits and cooling scope. -/
theorem heat_safe (rate budget : Nat) (effect : Nat → ThermalSafety.Effect) (ss : List Span)
    (a b old new : Nat) (cooler : new ≤ old) (gaps : shorter a b ss = true)
    (safe : ThermalSafety.Safe rate budget ⟨a,old⟩ (frames Span.original effect ss)) :
    ThermalSafety.Safe rate budget ⟨b,new⟩ (frames Span.packed effect ss) := by
  induction ss generalizing a b old new with
  | nil => trivial
  | cons s ss ih =>
    simp only [shorter, Bool.and_eq_true, decide_eq_true_eq] at gaps
    obtain ⟨⟨ordered, gap⟩, rest⟩ := gaps
    obtain ⟨_, _, gate, tail⟩ := safe
    have before := Nat.add_le_add cooler (Nat.mul_le_mul_left rate gap)
    refine ⟨ordered, Nat.le_add_right .., fun isGate ↦ before.trans (gate isGate), ?_⟩
    apply ih _ _ _ _ _ rest tail
    split <;> simp_all only [Nat.add_sub_cancel_left, Nat.add_le_add_iff_right, Nat.le_refl]

structure Built where
  graph : Graph := #[]
  durations : Array Nat := #[]
  serial : Array Nat := #[]
  stamps : Array Mark := #[]
  spans : Array Nat := #[]
  factories : Array (Nat × Nat) := #[]
  localRows : Array (Nat × Nat) := #[]

def incoming (g : Graph) (v : Nat) (e : Edge) : Graph := g.modify v (e :: ·)

def build (clocks : List Clock) : Except String Built := do
  let mut b : Built := {}
  let mut locks : Std.HashMap String Nat := ∅
  let mut previous : Std.HashMap Nat Nat := ∅
  let mut priorReturns : List Nat := []
  let mut feedback : Option Nat := none
  let mut origin := 0
  for (c, block) in clocks.zipIdx do
    let _ ← timeline c
    let mut keys : Std.HashMap String Nat := ∅
    let mut marks : Array Mark := #[]
    let mut returns := []
    let mut lastFeedback : Option (Nat × Nat) := none
    let mut finish := origin
    let base := b.graph.size
    let size := c.nodes.length
    for ((n,s), i) in (c.nodes.zip c.starts).zipIdx do
      let v := b.graph.size
      let mut deps := []
      for p in n.parents do
        let some u := keys[p]? | throw "missing native predecessor"
        deps := ⟨u, tick b.durations u⟩ :: deps
      for name in n.locks do
        if let some u := locks[name]? then
          if u != v then deps := ⟨u, tick b.durations u⟩ :: deps
        locks := locks.insert name v
      if let some u := feedback then deps := ⟨u, tick b.durations u⟩ :: deps
      if n.kind == "factory" then
        b := { b with factories := b.factories.push (block,v) }
        for u in priorReturns do deps := ⟨u,tick b.durations u⟩ :: deps
      if n.kind == "returned" then returns := v :: returns
      if n.kind == "m1" || n.kind == "m2" then
        if lastFeedback.all (fun p ↦ p.1 ≤ s+n.ns) then lastFeedback := some (s+n.ns,v)
      if !(["init","cool","done"] : List String).contains n.kind then
        let delta := if network n.kind then n.ns else 0
        let priority := 2*base + (if network n.kind then 0 else size) + i
        marks := marks.push ⟨origin+s+delta,priority,v,delta⟩
      b := { b with graph := b.graph.push deps, serial := b.serial.push (origin+s),
                    durations := b.durations.push n.ns }
      if let some owner := n.module then
        if n.instruction.isSome then
          b := { b with localRows := b.localRows.push (owner,v) }
          if let some u := previous[owner]? then
            b := { b with graph := incoming b.graph u ⟨v, (tick b.serial u : Int) - (origin+s)⟩ }
          previous := previous.insert owner v
      keys := keys.insert n.key v
      finish := max finish (origin+s+n.ns)
    let ordered := marks.toList.mergeSort (fun a z ↦
      a.time < z.time || (a.time == z.time && a.priority ≤ z.priority))
    for m in ordered do
      if let some a := b.stamps.back? then
        let lag := (a.delta : Int) - m.delta + (if a.priority > m.priority then 1 else 0)
        b := { b with graph := incoming b.graph m.id ⟨a.id,lag⟩ }
      b := { b with stamps := b.stamps.push m }
    if !returns.isEmpty then priorReturns := returns
    if let some (_,u) := lastFeedback then feedback := some u
    b := { b with spans := b.spans.push b.graph.size }
    origin := finish
  return b

def word (marks : Array Mark) (t : Nat → Nat) : List Nat :=
  (marks.toList.mergeSort (fun a b ↦
    let x := t a.id + a.delta
    let y := t b.id + b.delta
    x < y || (x == y && a.priority ≤ b.priority))).map Mark.id

/-- Preserving event identities in temporal effect order preserves any interpretation of
    those events, including their original native operations on a reference-entangled state. -/
theorem same_replay {marks : Array Mark} {a b : Nat → Nat} (h : word marks a = word marks b)
    {S : Type} (act : S → Nat → S) (s : S) :
    (word marks a).foldl act s = (word marks b).foldl act s := by rw [h]

def verifyFile (j : Json) : Except String Json := do
  let cs ← j.getObjValAs? (List Clock) "clocks"
  let starts ← j.getObjValAs? (List (List Nat)) "starts"
  unless cs.map (·.nodes.length) == starts.map List.length do throw "wrong native clock dimensions"
  let b ← build cs
  let ts := starts.flatten.toArray
  let rank ← j.getObjValAs? (Array Nat) "ranks"
  let parent ← j.getObjValAs? (Array Nat) "parents"
  unless rank.size == ts.size && parent.size == ts.size do throw "wrong dependency witness dimensions"
  let g := b.graph
  let t := tick ts
  if legal : ∀ i : Fin g.size, ∀ e ∈ g[i], (t e.src : Int) + e.lag ≤ t i then
    if certified : ∀ i : Fin g.size, t i = 0 ∨ ∃ e ∈ g[i],
        e.src = tick parent i ∧ e.src < g.size ∧ tick rank e.src < tick rank i ∧
          (t i : Int) ≤ t e.src + e.lag then
      have tight : Tight g t (tick rank) := by
        intro i
        rcases certified i with z | ⟨e, mem, _, v, lt, lower⟩
        · exact Or.inl z
        · exact Or.inr ⟨e,mem,v,lt,lower⟩
      have _ := @earliest g t (tick rank) tight
      unless ∀ i : Fin g.size, t i ≤ tick b.serial i do throw "a native start is delayed"
      if replay : word b.stamps t = word b.stamps (tick b.serial) then
        have _ := @same_replay b.stamps t (tick b.serial) replay
        let mut locals : Std.HashMap Nat (List Span) := ∅
        for (owner,i) in b.localRows do
          let s := ⟨i,tick b.serial i,t i,tick b.durations i⟩
          locals := locals.insert owner (s :: locals.getD owner [])
        for (_, rev) in locals.toList do
          if gaps : shorter 0 0 rev.reverse = true then
            have _ := fun r cap ef q ↦ heat_safe r cap ef rev.reverse 0 0 q q (Nat.le_refl q) gaps
            pure ()
          else throw "cross-block schedule lengthened a local heating interval"
        let finish := fun (s : Nat → Nat) ↦ (List.range g.size).foldl
          (fun endTick i ↦ max endTick (s i + tick b.durations i)) 0
        let mut ends := #[0]
        let mut fromIdx := 0
        for stop in b.spans do
          let mut stopTime := ends.back!
          for i in [fromIdx:stop] do stopTime := max stopTime (t i + tick b.durations i)
          ends := ends.push stopTime
          fromIdx := stop
        let early := b.factories.filter (fun (block, i) ↦ t i < tick ends block)
        return Json.mkObj [("theorem", toJson (toString ``earliest)),
          ("replayTheorem", toJson (toString ``same_replay)),
          ("heatTheorem", toJson (toString ``heat_safe)), ("events", toJson g.size),
          ("serialNs", toJson (finish (tick b.serial))), ("elapsedNs", toJson (finish t)),
          ("earlyFactoryStarts", toJson early.size), ("starts", toJson starts)]
      throw "retiming changed the signed native effect stream"
    throw "dependency witness does not prove earliest starts"
  throw "schedule violates a physical resource, feedback, or event precedence"

def verify (j : Json) : Except String Json := do
  if let .ok rows := j.getObjVal? "cases" then
    return Json.mkObj [("cases", Json.arr (← (← rows.getArr?).mapM verifyFile))]
  verifyFile j

end QCCD.Distributed.BlockPrefetch

open Lean QCCD.Distributed.BlockPrefetch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BLOCK_PREFETCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress
