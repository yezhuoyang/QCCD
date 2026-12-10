import QCCD.Dynamic.Semantics

/-! Execute a program in segments separated by external actions. A cut counts instructions
since the preceding action. Several actions may observe the same instruction boundary. -/
namespace QCCD.Distributed.Interleaving

def run (execute : List α → Q → Q) (act : E → M × Q → M × Q) :
    List (Nat × E) → List α → M × Q → M × Q
  | [], code, (mem, state) => (mem, execute code state)
  | (k, e) :: cuts, code, (mem, state) =>
    run execute act cuts (code.drop k) (act e (mem, execute (code.take k) state))

def projectCuts (word : α → List β) : List (Nat × E) → List α → List (Nat × E)
  | [], _ => []
  | (k,e) :: cuts, code =>
    (((code.take k).flatMap word).length, e) :: projectCuts word cuts (code.drop k)

/-- A per-segment refinement is valid under arbitrary state-dependent interventions, with
arbitrary external memory. The cut in the new vocabulary is the length of the emitted prefix. -/
theorem run_project (word : α → List β) (good : α → Prop)
    (high : List α → Q → Q) (low : List β → Q → Q)
    (refines : ∀ code, (∀ i ∈ code, good i) → ∀ state,
      high code state = low (code.flatMap word) state)
    (act : E → M × Q → M × Q) (cuts : List (Nat × E)) (code : List α)
    (ok : ∀ i ∈ code, good i) (initial : M × Q) :
    run high act cuts code initial =
      run low act (projectCuts word cuts code) (code.flatMap word) initial := by
  induction cuts generalizing code initial with
  | nil => rcases initial with ⟨m,s⟩; simp [run, projectCuts, refines code ok]
  | cons cut rest ih =>
    rcases cut with ⟨k,e⟩
    rcases initial with ⟨m,s⟩
    have split : code.flatMap word =
        (code.take k).flatMap word ++ (code.drop k).flatMap word := by
      rw [← List.flatMap_append, List.take_append_drop]
    simp only [run, projectCuts]
    rw [split, List.take_left, List.drop_left,
      refines _ (fun i h ↦ ok i (List.mem_of_mem_take h)), ih _ (fun i h ↦ ok i (List.mem_of_mem_drop h))]

open QCCD.Dynamic

inductive Piece where
  | source (i : Dynamic.Instruction)
  | pulse (p : PulseInstruction)

def Piece.word : Piece → List PulseInstruction
  | .source i => selectInstruction i
  | .pulse p => [p]

def pieces (split : Dynamic.Instruction → Bool) (i : Dynamic.Instruction) : List Piece :=
  if split i then (selectInstruction i).map .pulse else [.source i]

theorem pieces_word (split : Dynamic.Instruction → Bool) (code : List Dynamic.Instruction) :
    (code.flatMap (pieces split)).flatMap Piece.word = code.flatMap selectInstruction := by
  induction code with
  | nil => rfl
  | cons i rest ih =>
    simp only [List.flatMap_cons, List.flatMap_append, ih]
    congr 1
    by_cases h : split i <;> simp [pieces, h, Piece.word, List.flatMap_map]

def Piece.Valid (q b : Nat) : Piece → Prop
  | .source i => i.OperandsValid q b
  | .pulse _ => True

theorem pieces_valid (split : Dynamic.Instruction → Bool) {q b : Nat}
    {code : List Dynamic.Instruction} (ok : ∀ i ∈ code, i.OperandsValid q b) :
    ∀ p ∈ code.flatMap (pieces split), Piece.Valid q b p := by
  intro p member
  obtain ⟨i, hi, hp⟩ := List.mem_flatMap.mp member
  unfold pieces at hp
  split at hp
  · obtain ⟨_, _, rfl⟩ := List.mem_map.mp hp
    trivial
  · have eq := List.mem_singleton.mp hp
    subst p
    exact ok i hi

noncomputable def execute (n : Nat) (env : String → ℝ) :
    List Piece → Quantum.State n → Quantum.State n
  | [], state => state
  | .source i :: tail, state => execute n env tail (interpretInstruction n env i state)
  | .pulse p :: tail, state => execute n env tail (interpretPulseInstruction n env p state)

theorem execute_project (n b : Nat) (env : String → ℝ) (code : List Piece)
    (ok : ∀ p ∈ code, p.Valid n b) (state : Quantum.State n) :
    execute n env code state = interpretPulseCode n env (code.flatMap Piece.word) state := by
  induction code generalizing state with
  | nil => rfl
  | cons p tail ih =>
    have valid := ok p List.mem_cons_self
    have rest := ih (fun i h ↦ ok i (List.mem_cons_of_mem _ h))
    cases p with
    | source i =>
      simp only [execute, List.flatMap_cons, Piece.word, interpretPulseCode_append]
      rw [selectInstruction_correct n b env i valid, rest]
    | pulse p => simp [execute, Piece.word, interpretPulseCode, rest]

end QCCD.Distributed.Interleaving
