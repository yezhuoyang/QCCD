import FeedbackPolicy

/-! Observed-register dispatch for sequences of native controllers. Each distinct bank
is checked separately. Concurrent optical requests have independent service clocks. -/
namespace QCCD.Distributed.BlockDispatch

open Lean BranchAgreement ObservedService ObservedPolicy FeedbackPolicy

def lastFinish (d : Nat → Nat) : List Stamp → Nat
  | [] => 0
  | s :: ss => max (s.finish.eval d) (lastFinish d ss)

def ProgramEnd (p : Program) (d : Nat → Nat) := lastFinish d (stamps p.plan)

def runEnd {R : Type} : List (Dynamic.Parallel.Event R × Nat) → Nat
  | [] => 0
  | (e,t) :: tail => max (t+e.duration) (runEnd tail)

theorem native_end {R : Type} [DecidableEq R] {a s d} (good : SymbolicClock.Agrees d a s)
    (p : List (RetryClock.Command R)) :
    lastFinish d (stamped a p) = runEnd (Dynamic.Parallel.run s (p.map (RetryClock.timed d))) := by
  induction p generalizing a s with
  | nil => rfl
  | cons c cs ih =>
    simp only [stamped,lastFinish,List.map_cons,Dynamic.Parallel.run,runEnd,
      SymbolicClock.Time.advance_eval,(SymbolicClock.tick_eval good c).1,
      ih (SymbolicClock.tick_eval good c).2,RetryClock.timed]

private theorem clip_end (ss : List Stamp) (d : Nat → Nat) (l : Nat) :
    ((ss.map (Stamp.window d l)).foldr (fun x a ↦ max x.2 a) 0) = min l (lastFinish d ss) := by
  induction ss with
  | nil => simp [lastFinish]
  | cons s ss ih => simp only [List.map_cons,List.foldr_cons,Stamp.window,ih,lastFinish]; omega

private theorem end_seen {p : Program} {t d known}
    (ret : Readback (t+1) d known ⟨[],0,0⟩ p.plan) :
    min (t+1) (ProgramEnd p (estimate (t+1) known)) = min (t+1) (ProgramEnd p d) := by
  unfold ProgramEnd
  rw [← clip_end,← clip_end, past_exact p.plan ret]

def value (b : Branch) (k : Nat) := (b.signals.lookup k).map Signal.value

private theorem seen_value {b d t k v} (h : observe b d t k = some v) : value b k = some v := by
  cases hs : b.signals.lookup k with
  | none => simp [observe,hs] at h
  | some sig =>
    by_cases early : sig.finish.eval d ≤ t
    · simpa [observe,value,hs,early] using h
    · simp [observe,hs,early] at h

private theorem arrived (ls : List Label) (ss : List Stamp) {d t}
    (done : lastFinish d ss ≤ t) (k : Nat) : observe (expose ls ss) d t k = value (expose ls ss) k := by
  induction ls generalizing ss with
  | nil => rfl
  | cons l ls ih =>
    cases ss with
    | nil => rfl
    | cons s ss =>
      obtain ⟨here,tail⟩ := Nat.max_le.mp done
      cases sig : l.signal with
      | none => simpa only [observe,value,expose,sig] using ih ss tail
      | some kv =>
        obtain ⟨j,v⟩ := kv
        by_cases equal : k = j
        · simp [observe,value,expose,sig,equal,here]
        · have ne := beq_eq_false_iff_ne.mpr equal
          simpa only [observe,value,expose,sig,List.lookup,ne] using ih ss tail

private theorem complete_values {keys : List Nat} {s v : Nat → Option Bool} {xs}
    (ok : ∀ k b, s k = some b → v k = some b) (full : keys.mapM s = some xs) :
    keys.mapM v = some xs := by
  induction keys generalizing xs with
  | nil => exact full
  | cons k ks ih =>
    cases h : s k with
    | none => simp [List.mapM_cons,h] at full
    | some b =>
      cases ht : ks.mapM s with
      | none => simp [List.mapM_cons,h,ht] at full
      | some bs =>
        simpa [List.mapM_cons,ok k b h,ih ht] using
          (show some (b :: bs) = some xs by simpa [List.mapM_cons,h,ht] using full)

structure Bank where
  keys : List Nat
  table : List (List Bool × Program)
  family : List Branch
  ids : List String
  safe : FamilySafe family

structure Register where
  services : List (Nat × Nat)
  bits : List (Nat × Bool)

def Register.known (r : Register) (j : Nat) := r.services.lookup j
def Register.seen (r : Register) (k : Nat) := r.bits.lookup k

/-- An incomplete register places the fence strictly beyond this tick. With all bits
present, the installed physical arm supplies the exact boundary up to this tick. -/
def boundary (b : Bank) (r : Register) (t : Nat) :=
  match (b.keys.mapM r.seen).bind (fun flags ↦ b.table.lookup flags) with
  | none => t+1
  | some p => min (t+1) (ProgramEnd p (estimate (t+1) r.known))

structure World where
  bank : Bank
  program : Program
  flags : List Bool
  duration : Nat → Nat
  installed : program.branch ∈ bank.family
  signature : bank.keys.mapM (value program.branch) = some flags
  selected : bank.table.lookup flags = some program

def Accurate (w : World) (r : Register) (t : Nat) :=
  Readback (t+1) w.duration r.known ⟨[],0,0⟩ w.program.plan ∧
    ∀ k, observe w.program.branch w.duration t k = r.seen k

theorem boundary_exact (w : World) (r : Register) (t : Nat) (ok : Accurate w r t) :
    boundary w.bank r t = min (t+1) (ProgramEnd w.program w.duration) := by
  cases h : w.bank.keys.mapM r.seen with
  | some xs =>
    have flags := complete_values (v := value w.program.branch)
      (fun k b hk ↦ seen_value ((ok.2 k).trans hk)) h
    rw [w.signature] at flags
    have eq := Option.some.inj flags
    simp only [boundary,h,Option.bind_some,← eq,w.selected]
    exact end_seen ok.1
  | none =>
    have pending : t < ProgramEnd w.program w.duration := by
      by_contra! past
      have same : r.seen = value w.program.branch := funext fun k ↦
        (ok.2 k).symm.trans (arrived w.program.labels (stamps w.program.plan) past k)
      rw [same,w.signature] at h
      contradiction
    simp [boundary,h,pending]

abbrev Batch := List (String × String)

def batch (ids : List String) (b : Branch) (d : Nat → Nat) (t : Nat) : Batch :=
  ids.filterMap fun id ↦ (commandAt (b.actions.lookup id) d t).map fun cmd ↦ (id,cmd)

def issue (b : Bank) (r : Register) (t : Nat) : Except String Batch := do
  let d := estimate (t+1) r.known
  let some choice := choose b.family d t r.bits | throw "register disagrees with native hardware"
  return batch b.ids choice.branch d t

theorem issue_exact (w : World) (r : Register) (t : Nat) (ok : Accurate w r t) :
    issue w.bank r t = .ok (batch w.bank.ids w.program.branch w.duration t) := by
  have existsChoice := choose_complete w.installed ok.1 ok.2
  cases h : choose w.bank.family (estimate (t+1) r.known) t r.bits with
  | none => rw [h] at existsChoice; contradiction
  | some pick =>
    have same := choice_exact w.bank.safe w.installed ok.1 ok.2 pick
    simp only [issue,h]
    have eq : (fun id ↦ commandAt (pick.branch.actions.lookup id) (estimate (t+1) r.known) t) =
        (fun id ↦ commandAt (w.program.branch.actions.lookup id) w.duration t) := funext same
    simp only [batch,congrFun eq]
    rfl

abbrev Tagged := List (Nat × Batch)

/-- At a common boundary, emit both blocks' due commands in program order. A sparse
query may pass arbitrarily many completed blocks, including zero-duration blocks. -/
def dispatch : List (Bank × Register) → Nat → Nat → Except String Tagged
  | [], _, _ => return []
  | (b,r) :: rest, t, i => do
    let finish := boundary b r t
    let commands ← issue b r t
    let here := if t ≤ finish then commands else []
    let tail ← if finish ≤ t then dispatch rest (t-finish) (i+1) else pure []
    return (i,here) :: tail

def physical : List (World × Register) → Nat → Nat → Tagged
  | [], _, _ => []
  | (w,_) :: rest, t, i =>
    let finish := ProgramEnd w.program w.duration
    let here := if t ≤ finish then batch w.bank.ids w.program.branch w.duration t else []
    (i,here) :: (if finish ≤ t then physical rest (t-finish) (i+1) else [])

def Consistent : List (World × Register) → Nat → Prop
  | [], _ => True
  | (w,r) :: rest, t =>
    Accurate w r t ∧ (ProgramEnd w.program w.duration ≤ t →
      Consistent rest (t-ProgramEnd w.program w.duration))

theorem sequence_exact (ws : List (World × Register)) (t i : Nat) (h : Consistent ws t) :
    dispatch (ws.map fun (w,r) ↦ (w.bank,r)) t i = .ok (physical ws t i) := by
  induction ws generalizing t i with
  | nil => rfl
  | cons pair ws ih =>
    obtain ⟨w,r⟩ := pair
    obtain ⟨ok,tail⟩ := h
    simp only [List.map_cons,dispatch,physical,boundary_exact _ _ _ ok]
    by_cases later : ProgramEnd w.program w.duration ≤ t
    · rw [Nat.min_eq_right (by omega : ProgramEnd w.program w.duration ≤ t+1)]
      simp only [later,if_true,ih _ _ (tail later)]
      simp only [issue_exact _ _ _ ok]
      rfl
    · have lt : t < ProgramEnd w.program w.duration := by omega
      simp [Nat.min_eq_left (by omega : t+1 ≤ ProgramEnd w.program w.duration),later,lt.le,
        issue_exact _ _ _ ok]

end QCCD.Distributed.BlockDispatch
