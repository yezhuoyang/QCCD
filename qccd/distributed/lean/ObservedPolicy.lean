import ObservedService
import BranchAgreement

namespace QCCD.Distributed.ObservedPolicy

open RetryClock ObservedService BranchAgreement

structure Label where
  id : String
  payload : String
  signal : Option (Nat × Bool)

def expose : List Label → List Stamp → Branch
  | l :: ls, s :: ss =>
    let tail := expose ls ss
    ⟨(l.id,⟨s.start,l.payload⟩) :: tail.actions,
      match l.signal with
      | none => tail.signals
      | some (k,b) => (k,⟨s.finish,b⟩) :: tail.signals⟩
  | _, _ => ⟨[],[]⟩

def SameTick (b : Branch) (d u : Nat → Nat) (tick : Nat) :=
  (∀ k, observe b d tick k = observe b u tick k) ∧
  ∀ id, commandAt (b.actions.lookup id) d tick = commandAt (b.actions.lookup id) u tick

theorem expose_exact (ls : List Label) (ss : List Stamp) (d u : Nat → Nat) (tick : Nat)
    (h : ss.map (Stamp.window d (tick+1)) = ss.map (Stamp.window u (tick+1))) :
    SameTick (expose ls ss) d u tick := by
  induction ls generalizing ss with
  | nil => exact ⟨fun _ ↦ rfl, fun _ ↦ rfl⟩
  | cons l ls ih =>
    cases ss with
    | nil => exact ⟨fun _ ↦ rfl, fun _ ↦ rfl⟩
    | cons s ss =>
      obtain ⟨pair,tail⟩ := List.cons.inj h
      obtain ⟨start,finish⟩ := Prod.mk.inj pair
      change min (tick+1) (s.start.eval d) = min (tick+1) (s.start.eval u) at start
      change min (tick+1) (s.finish.eval d) = min (tick+1) (s.finish.eval u) at finish
      have arrived : s.finish.eval d ≤ tick ↔ s.finish.eval u ≤ tick := by omega
      have issued : s.start.eval d = tick ↔ s.start.eval u = tick := by omega
      obtain ⟨signals,commands⟩ := ih ss tail
      constructor
      · intro k
        cases tag : l.signal with
        | none => simpa only [observe,expose,tag] using signals k
        | some tagval =>
          obtain ⟨key,b⟩ := tagval
          by_cases same : k = key
          · simp [observe,expose,tag,same,arrived]
          · have skip : (k == key) = false := beq_eq_false_iff_ne.mpr same
            simpa only [observe,expose,tag,List.lookup,skip] using signals k
      · intro id
        by_cases same : id = l.id
        · simp [expose,same,commandAt,issued]
        · have skip : (id == l.id) = false := beq_eq_false_iff_ne.mpr same
          simpa only [expose,List.lookup,skip] using commands id

variable {R : Type} [DecidableEq R]

def compiled (p : List (Command R)) (labels : List Label) := expose labels (stamps p)

/-- Any compatible installed branch can supply the next batch using only returned service
times and delivered readouts. No actual duration of a pending request appears in the query. -/
theorem dispatch_observed {p : List (Command R)} {ls : List Label} {family : List Branch}
    (safe : FamilySafe family) (actual : compiled p ls ∈ family) {picked : Branch}
    (installed : picked ∈ family) {tick : Nat} {d : Nat → Nat} {known : Nat → Option Nat}
    (returned : Readback (tick+1) d known ⟨[],0,0⟩ p)
    (agrees : ∀ k, observe (compiled p ls) d tick k = observe picked (estimate (tick+1) known) tick k)
    (id : String) :
    commandAt (picked.actions.lookup id) (estimate (tick+1) known) tick =
      commandAt ((compiled p ls).actions.lookup id) d tick := by
  obtain ⟨signals,commands⟩ := expose_exact ls (stamps p) d _ tick (past_exact p returned)
  exact (dispatch_exact safe actual installed _ tick
    (fun k ↦ (signals k).symm.trans (agrees k)) id).trans (commands id).symm

def consistent (b : Branch) (d : Nat → Nat) (t : Nat) (seen : List (Nat × Bool)) :=
  ((b.signals.map Prod.fst) ++ seen.map Prod.fst).all (fun k ↦ observe b d t k == seen.lookup k)

private theorem absent {α : Type} (xs : List (Nat × α)) (k : Nat) (h : k ∉ xs.map Prod.fst) :
    xs.lookup k = none := by
  induction xs with
  | nil => rfl
  | cons hd tl ih =>
    obtain ⟨key,val⟩ := hd
    simp only [List.map_cons,List.mem_cons,not_or] at h
    have ne : (k == key) = false := beq_eq_false_iff_ne.mpr h.1
    simp [List.lookup,ne,ih h.2]

theorem consistent_iff {b d t seen} : consistent b d t seen = true ↔
    ∀ k, observe b d t k = seen.lookup k := by
  constructor
  · intro ok k
    by_cases mem : k ∈ b.signals.map Prod.fst ++ seen.map Prod.fst
    · exact eq_of_beq (List.all_eq_true.mp ok k mem)
    · simp only [List.mem_append,not_or] at mem
      simp [observe,absent _ _ mem.1,absent _ _ mem.2]
  · intro all
    exact List.all_eq_true.mpr fun k _ ↦ beq_iff_eq.mpr (all k)

structure Choice (family : List Branch) (d : Nat → Nat) (t : Nat) (seen : List (Nat × Bool)) where
  branch : Branch
  installed : branch ∈ family
  agrees : ∀ k, observe branch d t k = seen.lookup k

def choose (family : List Branch) (d : Nat → Nat) (t : Nat) (seen : List (Nat × Bool)) :
    Option (Choice family d t seen) := do
  let b ← family.attach.find? (fun x ↦ consistent x.val d t seen)
  if h : consistent b.val d t seen then some ⟨b.val,b.property,consistent_iff.mp h⟩ else none

theorem choose_complete {p : List (Command R)} {ls family} (actual : compiled p ls ∈ family)
    {t d known seen} (ret : Readback (t+1) d known ⟨[],0,0⟩ p)
    (sensed : ∀ k, observe (compiled p ls) d t k = List.lookup k seen) :
    (choose family (estimate (t+1) known) t seen).isSome := by
  let u := estimate (t+1) known
  have preserved := (expose_exact ls (stamps p) d u t (past_exact p ret)).1
  have agrees : consistent (compiled p ls) u t seen := consistent_iff.mpr
    (fun k ↦ (preserved k).symm.trans (sensed k))
  cases found : family.attach.find? (fun b ↦ consistent b.val u t seen) with
  | none =>
    exact False.elim ((List.find?_eq_none.mp found ⟨_,actual⟩ (List.mem_attach ..)) agrees)
  | some b =>
    have ok : consistent b.val u t seen :=
      List.find?_some (p := fun x : {x // x ∈ family} ↦ consistent x.val u t seen) found
    change (choose family u t seen).isSome
    simp [choose,found,ok]

/-- The executable choice returns the same issue batch as the hardware trace, including
when the actual durations of all outstanding requests differ from the estimates. -/
theorem choice_exact {p : List (Command R)} {ls : List Label} {family : List Branch}
    (safe : FamilySafe family) (actual : compiled p ls ∈ family) {t d known seen}
    (ret : Readback (t+1) d known ⟨[],0,0⟩ p)
    (sensed : ∀ k, observe (compiled p ls) d t k = List.lookup k seen)
    (pick : Choice family (estimate (t+1) known) t seen) (id : String) :
    commandAt (pick.branch.actions.lookup id) (estimate (t+1) known) t =
      commandAt ((compiled p ls).actions.lookup id) d t :=
  dispatch_observed safe actual pick.installed ret (fun k ↦ (sensed k).trans (pick.agrees k).symm) id

end QCCD.Distributed.ObservedPolicy
