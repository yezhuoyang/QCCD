import BlockDispatch

/-! Makespan bounds for native programs under arbitrary arbitration of shared physical locks. -/
namespace QCCD.Distributed.Arbitration

open Dynamic.Parallel RetryClock SymbolicClock FeedbackPolicy BlockDispatch

abbrev Index (p : Program) := Fin p.plan.length
abbrev Edges (p : Program) := List (Index p × Index p)

def finish (p : Program) (d : Nat → Nat) (t : Index p → Nat) (i : Index p) :=
  t i + (timed d p.plan[i]).duration

private def token (r : NetworkRetiming.Resource) (xs : List NetworkRetiming.Resource) :=
  xs.any (fun q ↦ decide (q = r))

private theorem token_mem {r xs} (h : token r xs) : r ∈ xs := by
  obtain ⟨q,mem,eq⟩ := List.any_eq_true.mp h
  exact of_decide_eq_true eq ▸ mem

/-- Only the two ends of an installed parent edge carry its directed-edge token. -/
def required (p : Program) (i j : Index p) : Bool :=
  i < j && p.plan[i].base.resources.any fun r ↦
    r.isRight && token r p.plan[j].base.resources

def shared (p : Program) (i j : Index p) : Bool :=
  p.plan[i].base.resources.any fun r ↦ r.isLeft && token r p.plan[j].base.resources

def Legal (p : Program) (d : Nat → Nat) (t : Index p → Nat) : Prop :=
  (∀ i j, required p i j → finish p d t i ≤ t j) ∧
  ∀ i j, i ≠ j → shared p i j → finish p d t i ≤ t j ∨ finish p d t j ≤ t i

def Respects {p : Program} (edges : Edges p) (d : Nat → Nat) (t : Index p → Nat) :=
  ∀ e ∈ edges, finish p d t e.1 ≤ t e.2

def EndsBy (p : Program) (d : Nat → Nat) (t : Index p → Nat) (deadline : Nat) :=
  ∀ i, finish p d t i ≤ deadline

private def lastTime : List ObservedService.Stamp → Time
  | [] => zero
  | s :: ss => s.finish.latest (lastTime ss)

private theorem lastTime_exact (ss : List ObservedService.Stamp) (d : Nat → Nat) :
    (lastTime ss).eval d = lastFinish d ss := by
  induction ss with
  | nil => rfl
  | cons s ss ih => simp [lastTime,lastFinish,Time.latest_eval,ih]

def actualTime (p : Program) := lastTime (ObservedService.stamps p.plan)

private def index (p : Program) (k : Nat) : Except String (Index p) :=
  if h : k < p.plan.length then .ok ⟨k,h⟩ else .error "unknown operation in arbitration proof"

private def advance (p : Program) (x : Time) (i : Index p) :=
  x.advance p.plan[i].base.duration p.plan[i].factory

private def nativeStart (p : Program) (d : Nat → Nat) (i : Index p) :=
  (ClockPrecedence.issued p.plan d i).2

theorem native_legal (p : Program) (d : Nat → Nat) : Legal p d (nativeStart p d) := by
  constructor
  · intro i j h
    simp only [required,Bool.and_eq_true,decide_eq_true_eq,List.any_eq_true] at h
    obtain ⟨lt,r,mem,_,other⟩ := h
    exact ClockPrecedence.shared_release lt mem (token_mem other) d
  · intro i j diff h
    obtain ⟨r,mem,found⟩ := List.any_eq_true.mp h
    have other := token_mem (Bool.and_eq_true_iff.mp found).2
    rcases lt_or_gt_of_ne diff with lt | gt
    · exact .inl (ClockPrecedence.shared_release lt mem other d)
    · exact .inr (ClockPrecedence.shared_release gt other mem d)

private theorem member_end {R : Type} (xs : List (Event R × Nat)) {v} (h : v ∈ xs) :
    v.2 + v.1.duration ≤ runEnd xs := by
  induction xs with
  | nil => simp at h
  | cons x xs ih =>
    rcases List.mem_cons.mp h with rfl | rest
    · exact Nat.le_max_left ..
    · exact (ih rest).trans (Nat.le_max_right ..)

theorem native_finishes (p : Program) (d : Nat → Nat) :
    EndsBy p d (nativeStart p d) (ProgramEnd p d) := by
  intro i
  have h := member_end (run ⟨[],0,0⟩ (p.plan.map (timed d)))
    (v := ClockPrecedence.issued p.plan d i) (List.getElem_mem _)
  unfold ProgramEnd ObservedService.stamps
  rw [native_end (s := ⟨[],0,0⟩) (by
    simp [Agrees,zero,Time.eval,Term.eval,Dynamic.Parallel.get])]
  rw [ClockPrecedence.issued_event] at h
  exact h

private structure Tip (p : Program) (edges : Edges p) where
  id : Index p
  time : Time
  bound : ∀ d t, Legal p d t → Respects edges d t → time.eval d ≤ finish p d t id

private def extend {p edges} (tip : Tip p edges) (k : Nat) : Except String (Tip p edges) := do
  let i ← index p k
  if h : required p tip.id i ∨ (tip.id,i) ∈ edges then
    return ⟨i,advance p tip.time i,by
      intro d t legal respects
      have earlier := h.elim (legal.1 tip.id i) (respects (tip.id,i))
      exact (Time.advance_eval ..).le.trans
        (Nat.add_le_add_right ((tip.bound d t legal respects).trans earlier) _)⟩
  throw "path uses an edge without a native dependency or an arbitration decision"

private structure Lower (p : Program) (edges : Edges p) where
  time : Time
  bound : ∀ d t deadline, Legal p d t → Respects edges d t → EndsBy p d t deadline →
    time.eval d ≤ deadline

private def emptyLower (p : Program) (edges : Edges p) : Lower p edges :=
  ⟨zero,fun _ _ _ _ _ _ ↦ Nat.zero_le _⟩

private def chain (p : Program) (edges : Edges p) : List Nat → Except String (Lower p edges)
  | [] => return emptyLower p edges
  | k :: ks => do
    let i ← index p k
    let first : Tip p edges := ⟨i,advance p zero i,by
      intro d t _ _
      simp [advance,Time.advance_eval,zero,Time.eval,Term.eval,finish,timed]⟩
    let tip ← ks.foldlM extend first
    return ⟨tip.time,fun d t n legal respects ends ↦
      (tip.bound d t legal respects).trans (ends tip.id)⟩

private def combine {p edges} (a b : Lower p edges) : Lower p edges :=
  ⟨a.time.latest b.time,by
    intro d t n legal respects ends
    rw [Time.latest_eval]
    exact max_le (a.bound d t n legal respects ends) (b.bound d t n legal respects ends)⟩

inductive Tree where
  | leaf (paths : List (List Nat))
  | fork (i j : Nat) (left right : Tree)
  deriving Lean.FromJson, Lean.ToJson

structure Certificate (p : Program) (edges : Edges p) where
  lower : (Nat → Nat) → Nat
  tight : Bool
  bound : ∀ d t deadline, Legal p d t → Respects edges d t → EndsBy p d t deadline →
    lower d ≤ deadline
  optimal : tight → ∀ d, ProgramEnd p d ≤ lower d

def check (p : Program) (edges : Edges p) : Tree → Except String (Certificate p edges)
  | .leaf paths => do
    let all ← paths.mapM (chain p edges)
    let best := all.foldl combine (emptyLower p edges)
    return ⟨fun d ↦ best.time.eval d,(actualTime p).bounded best.time,best.bound,by
      intro tight d
      exact (lastTime_exact _ d).symm.le.trans (Time.bounded_sound tight d)⟩
  | .fork a b left right => do
    let i ← index p a
    let j ← index p b
    if h : i ≠ j ∧ shared p i j then
      let l ← check p ((i,j)::edges) left
      let r ← check p ((j,i)::edges) right
      return ⟨fun d ↦ min (l.lower d) (r.lower d),l.tight && r.tight,by
        intro d t n legal respects ends
        rcases legal.2 i j h.1 h.2 with first | second
        · apply (Nat.min_le_left ..).trans (l.bound d t n legal ?_ ends)
          intro e he
          rcases List.mem_cons.mp he with rfl | mem
          · exact first
          · exact respects e mem
        · apply (Nat.min_le_right ..).trans (r.bound d t n legal ?_ ends)
          intro e he
          rcases List.mem_cons.mp he with rfl | mem
          · exact second
          · exact respects e mem,by
        intro tight d
        simp only [Bool.and_eq_true] at tight
        obtain ⟨hl,hr⟩ := tight
        exact Nat.le_min.mpr ⟨l.optimal hl d,r.optimal hr d⟩⟩
    throw "arbitration requires two distinct operations sharing a physical lock"

structure Run where
  program : Program
  cert : Certificate program []
  service : Nat → Nat

/-- A competing execution may idle and may arbitrate every shared physical lock in either
direction. All commands of one block finish before the next block begins. -/
inductive Alternative : List Run → Nat → Prop
  | nil (idle : Nat) : Alternative [] idle
  | cons {r rs deadline remaining} (t : Index r.program → Nat)
      (legal : Legal r.program r.service t) (ends : EndsBy r.program r.service t deadline)
      (tail : Alternative rs remaining) : Alternative (r::rs) (deadline+remaining)

theorem sequence_lower {rs n} (alt : Alternative rs n) :
    (rs.map fun r ↦ r.cert.lower r.service).sum ≤ n := by
  induction alt with
  | nil => exact Nat.zero_le _
  | @cons r rs deadline remaining t legal ends tail ih =>
    exact Nat.add_le_add (r.cert.bound _ _ _ legal (by simp [Respects]) ends) ih

theorem sequence_earliest {rs n} (complete : ∀ r ∈ rs, r.cert.tight = true)
    (alt : Alternative rs n) : (rs.map fun r ↦ ProgramEnd r.program r.service).sum ≤ n := by
  induction alt with
  | nil => exact Nat.zero_le _
  | @cons r rs deadline remaining t legal ends tail ih =>
    exact Nat.add_le_add ((r.cert.optimal (complete r List.mem_cons_self) _).trans
      (r.cert.bound _ _ _ legal (by simp [Respects]) ends))
      (ih (fun x mem ↦ complete x (List.mem_cons_of_mem _ mem)))

theorem native_attains (rs : List Run) :
    Alternative rs (rs.map fun r ↦ ProgramEnd r.program r.service).sum := by
  induction rs with
  | nil => exact .nil 0
  | cons r rs ih => exact .cons _ (native_legal ..) (native_finishes r.program r.service) ih

theorem minimum_time (rs : List Run) (complete : ∀ r ∈ rs, r.cert.tight = true) :
    IsLeast {n | Alternative rs n} (rs.map fun r ↦ ProgramEnd r.program r.service).sum :=
  ⟨native_attains rs,fun _ h ↦ sequence_earliest complete h⟩

end QCCD.Distributed.Arbitration
