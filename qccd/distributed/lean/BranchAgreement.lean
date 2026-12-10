import SymbolicClock

/-! A physical reservation may differ between readout branches only after a signal can
distinguish them. The checker compares commands at each tick, including unused ports,
cooling, classical flights and Bell requests. Independent operations may change order. -/
namespace QCCD.Distributed.BranchAgreement

open Lean Dynamic SymbolicClock

structure Action where
  start : Time
  payload : String

structure Signal where
  finish : Time
  value : Bool

structure Branch where
  actions : List (String × Action)
  signals : List (Nat × Signal)

def observe (b : Branch) (d : Nat → Nat) (tick k : Nat) : Option Bool := do
  let s ← b.signals.lookup k
  if s.finish.eval d ≤ tick then some s.value else none

def commandAt (a : Option Action) (d : Nat → Nat) (tick : Nat) : Option String := do
  let cmd ← a
  if cmd.start.eval d == tick then some cmd.payload else none

def AgreesAt (a b : Branch) :=
  ∀ (d : Nat → Nat) (tick : Nat), (∀ k, observe a d tick k = observe b d tick k) →
    ∀ id, commandAt (a.actions.lookup id) d tick = commandAt (b.actions.lookup id) d tick

def after (cut : Time) : Option Action → Bool
  | none => true
  | some cmd => cut.bounded cmd.start

private theorem before_silent {cmd cut} (h : after cut cmd) {d : Nat → Nat} {tick : Nat}
    (early : tick < cut.eval d) : commandAt cmd d tick = none := by
  cases cmd with
  | none => rfl
  | some c =>
    have later := Time.bounded_sound (show cut.bounded c.start from h) d
    have ne : c.start.eval d ≠ tick := by omega
    simp [commandAt,ne]

def equivalent : Option Action → Option Action → Bool
  | some a, some b => a.payload == b.payload && a.start.bounded b.start && b.start.bounded a.start
  | none, none => true
  | _, _ => false

private theorem equivalent_at {a b} (h : equivalent a b) (d : Nat → Nat) (tick : Nat) :
    commandAt a d tick = commandAt b d tick := by
  cases a <;> cases b <;> simp [equivalent] at h
  · rfl
  · obtain ⟨⟨payload,ab⟩,ba⟩ := h
    simp [commandAt,payload,Nat.le_antisymm (Time.bounded_sound ab d) (Time.bounded_sound ba d)]

def splitAt (a b : Branch) (id : Nat) (ca cb : Option Action) : Bool :=
  match a.signals.lookup id,b.signals.lookup id with
  | some x,some y =>
    let cut := x.finish.latest y.finish
    x.value != y.value && after cut ca && after cut cb
  | _,_ => false

private theorem split_sound {a b k ca cb} (h : splitAt a b k ca cb)
    (d : Nat → Nat) (tick : Nat) (same : observe a d tick k = observe b d tick k) :
    commandAt ca d tick = commandAt cb d tick := by
  cases x : a.signals.lookup k with
  | none => simp [splitAt,x] at h
  | some u =>
    cases y : b.signals.lookup k with
    | none => simp [splitAt,x,y] at h
    | some v =>
      simp only [splitAt,x,y,Bool.and_eq_true,bne_iff_ne] at h
      have early : tick < (u.finish.latest v.finish).eval d := by
        rw [Time.latest_eval]
        by_cases late : max (u.finish.eval d) (v.finish.eval d) ≤ tick
        · obtain ⟨hu,hv⟩ := Nat.max_le.mp late
          simp [observe,x,y,hu,hv,h.1.1] at same
        · omega
      rw [before_silent h.1.2 early,before_silent h.2 early]

def safe (a b : Branch) (id : String) : Bool :=
  let x := a.actions.lookup id
  let y := b.actions.lookup id
  equivalent x y || a.signals.any (fun s ↦ splitAt a b s.1 x y)

def check (a b : Branch) : Bool :=
  (a.actions.map Prod.fst ++ b.actions.map Prod.fst).all (safe a b)

private theorem missing {α : Type} (xs : List (String × α)) (k : String)
    (absent : k ∉ xs.map Prod.fst) : xs.lookup k = none := by
  induction xs with
  | nil => rfl
  | cons hd tl ih =>
    obtain ⟨key,val⟩ := hd
    simp only [List.map_cons,List.mem_cons,not_or] at absent
    have diff : (k == key) = false := beq_eq_false_iff_ne.mpr absent.1
    simp [List.lookup,diff,ih absent.2]

/-- No future readout changes a reservation, raw instruction or issue tick while the
observed readouts agree, for arbitrary independent Bell service times. -/
theorem no_anticipation {a b : Branch} (h : check a b) : AgreesAt a b := by
  intro d tick same id
  by_cases key : id ∈ a.actions.map Prod.fst ++ b.actions.map Prod.fst
  · have pass := List.all_eq_true.mp h id key
    rcases Bool.or_eq_true_iff.mp pass with identical | guarded
    · exact equivalent_at identical d tick
    · obtain ⟨s,_,cert⟩ := List.any_eq_true.mp guarded
      exact split_sound cert d tick (same s.1)
  · simp only [List.mem_append,not_or] at key
    rw [missing _ _ key.1,missing _ _ key.2]

def FamilySafe (bs : List Branch) := bs.Pairwise AgreesAt

private theorem agrees_refl (a : Branch) : AgreesAt a a := fun _ _ _ _ ↦ rfl

private theorem agrees_symm {a b : Branch} (h : AgreesAt a b) : AgreesAt b a :=
  fun d t same id ↦ (h d t (fun k ↦ (same k).symm) id).symm

/-- A dispatcher may select any installed branch consistent with the observed register.
The entire batch at this tick agrees with the actual branch, including absent commands. -/
theorem dispatch_exact {bs : List Branch} (h : FamilySafe bs) {actual picked : Branch}
    (ha : actual ∈ bs) (hp : picked ∈ bs) (d : Nat → Nat) (tick : Nat)
    (same : ∀ k, observe actual d tick k = observe picked d tick k) (id : String) :
    commandAt (picked.actions.lookup id) d tick = commandAt (actual.actions.lookup id) d tick := by
  have both {xs : List Branch} (safe : FamilySafe xs) (a b : Branch) (ma : a ∈ xs) (mb : b ∈ xs) :
      AgreesAt a b := by
    induction xs with
    | nil => simp at ma
    | cons x xs ih =>
      rcases List.mem_cons.mp ma with ax | laterA <;> rcases List.mem_cons.mp mb with bx | laterB
      · rw [ax,bx]; exact agrees_refl _
      · rw [ax]; exact (List.pairwise_cons.mp safe).1 _ laterB
      · rw [bx]; exact agrees_symm ((List.pairwise_cons.mp safe).1 _ laterA)
      · exact ih safe.tail laterA laterB
  exact (both h actual picked ha hp d tick same id).symm

def checkFamily : (bs : List Branch) → Except String (PLift (FamilySafe bs))
  | [] => return ⟨.nil⟩
  | a :: bs => do
    if h : bs.all (check a) then
      let rest ← checkFamily bs
      return ⟨.cons (fun b hb ↦ no_anticipation (List.all_eq_true.mp h b hb)) rest.down⟩
    let some other := bs.find? (fun b ↦ !check a b) | throw "invalid family comparison"
    let keys := (a.actions ++ other.actions).map Prod.fst
    let bad := keys.find? (fun id ↦ !safe a other id)
    throw s!"reservation {bad} can depend on a future readout"

end QCCD.Distributed.BranchAgreement
