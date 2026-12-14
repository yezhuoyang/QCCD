import RegisterFamilies

/-! Construct the exact persistent-register libraries for distributed native synthesis.
For one reservation, a source window is usable precisely when its own work ports fit
and both adjacent source fragments can be covered. Forward and reverse prefix tables
serve every reservation and every occurrence of a block. -/

namespace QCCD.Distributed.RegisterFamilies

private def firstRows (g : Graph) (n : Nat) : Table :=
  (List.range n).foldl (fun cells i ↦ cells.push (extend cells i g[i]!)) #[[∅]]

private theorem tabulate_eq (g : Graph) : tabulate g = firstRows g g.size := by
  simp [tabulate, firstRows, List.range_eq_range']

private theorem firstRows_succ (g : Graph) (n : Nat) :
    firstRows g (n+1) = (firstRows g n).push (extend (firstRows g n) n g[n]!) := by
  simp [firstRows, List.range_succ]

private theorem extend_push (cells : Table) (newRow : List Ports) (i : Nat)
    (earlier : i < cells.size) (edges : List Edge) :
    extend (cells.push newRow) i edges = extend cells i edges := by
  unfold extend
  congr 1
  apply List.flatMap_congr
  rintro ⟨a, r⟩ _
  by_cases h : a ≤ i
  · simp [h, Array.getElem?_push, show a ≠ cells.size by omega]
  · simp [h]

private theorem firstRows_ok (g : Graph) (n : Nat) (bound : n ≤ g.size) :
    let cells := firstRows g n
    cells.size = n+1 ∧ cells[0]?.getD [] = [∅] ∧ ∀ i < n,
      cells[i+1]?.getD [] = extend cells i (g[i]?.getD []) := by
  induction n with
  | zero => simp [firstRows]
  | succ n ih =>
    obtain ⟨sz, zero, rows⟩ := ih (by omega)
    dsimp only
    rw [firstRows_succ]
    refine ⟨by simp [sz], ?_, ?_⟩
    · rw [Array.getElem?_push, if_neg (by omega)]
      exact zero
    · intro i hi
      rw [extend_push _ _ _ (by omega)]
      by_cases last : i = n
      · subst i
        have inside : n < g.size := by omega
        rw [Array.getElem?_push, if_pos sz.symm, getElem!_pos g n inside,
          Array.getElem?_eq_getElem inside]
        rfl
      · simpa [Array.getElem?_push, sz, last] using rows i (by omega)

/-- The executable tabulator satisfies every recurrence, for an arbitrary input graph. -/
theorem tabulate_checked (g : Graph) : Checked g (tabulate g) := by
  rw [tabulate_eq]
  obtain ⟨_, zero, rows⟩ := firstRows_ok g g.size (Nat.le_refl _)
  exact ⟨by simp [zero], fun i hi ↦ congrArg List.toFinset (rows i (List.mem_range.mp hi))⟩

open QCCD.OpenQASM

/-- Nonempty admitted programs concatenate to these gates and fit the installed ports. -/
def Spells (words : List Word) (allowed : Ports) (gates : List Normalized.Gate) : Prop :=
  ∃ blocks : List Word, (∀ w ∈ blocks, w ∈ words ∧ w.gates ≠ [] ∧ w.ports ⊆ allowed) ∧
    blocks.flatMap Word.gates = gates

private theorem spells_of_reaches {src words n used allowed}
    (path : Reaches (graphOf src words) n used) (fits : used ⊆ allowed) :
    Spells words allowed (src.take n) := by
  induction path with
  | start => exact ⟨[], by simp, by simp⟩
  | @step i a r ports earlier edge _ ih =>
    by_cases valid : i < src.length
    · rw [show (graphOf src words)[i]?.getD [] = row src words i by simp [graphOf, valid],
        mem_row] at edge
      obtain ⟨w, member, rfl, ne, ends, slice⟩ := edge
      obtain ⟨rest, good, spells⟩ := ih (Finset.Subset.trans Finset.subset_union_left fits)
      refine ⟨rest ++ [w], ?_, ?_⟩
      · intro v hv
        rcases List.mem_append.mp hv with hv | hv
        · exact good v hv
        · obtain rfl := List.mem_singleton.mp hv
          exact ⟨member, ne, Finset.Subset.trans Finset.subset_union_right fits⟩
      · rw [← ends, List.take_add, slice]
        simp [spells]
    · simp [graphOf, List.getElem?_eq_none (by simpa using Nat.le_of_not_gt valid :
          ((List.range src.length).map (row src words)).length ≤ i)] at edge

private theorem assemble_blocks {src words allowed} (blocks : List Word)
    (good : ∀ w ∈ blocks, w ∈ words ∧ w.gates ≠ [] ∧ w.ports ⊆ allowed)
    {a used} (before : Reaches (graphOf src words) a used) (fits : used ⊆ allowed)
    (slice : (src.drop a).take (blocks.flatMap Word.gates).length = blocks.flatMap Word.gates) :
    ∃ r ⊆ allowed, Reaches (graphOf src words) (a + (blocks.flatMap Word.gates).length) r := by
  induction blocks generalizing a used with
  | nil => exact ⟨used, fits, by simpa using before⟩
  | cons w rest ih =>
    obtain ⟨member, ne, space⟩ := good w (by simp)
    let tail := rest.flatMap Word.gates
    have cut : (src.drop a).take (w.gates.length + tail.length) = w.gates ++ tail := by
      simpa [tail] using slice
    have head := congrArg (List.take w.gates.length) cut
    simp [List.take_take] at head
    have suffix := congrArg (List.drop w.gates.length) cut
    simp [List.drop_take, List.drop_drop] at suffix
    have pos : 0 < w.gates.length := List.length_pos_iff.mpr ne
    have next : Reaches (graphOf src words) (a+w.gates.length) (used ∪ w.ports) := by
      have eq : a+w.gates.length = a+w.gates.length-1+1 := by omega
      have len := congrArg List.length head
      simp only [List.length_take, List.length_drop] at len
      have valid : a+w.gates.length-1 < src.length := by omega
      apply eq ▸ Reaches.step (by omega) _ before
      rw [show (graphOf src words)[a+w.gates.length-1]?.getD [] = row src words (a+w.gates.length-1) by
        simp [graphOf, valid], mem_row]
      exact ⟨w, member, rfl, ne, eq, head⟩
    obtain ⟨r, bound, h⟩ := ih (fun v hv ↦ good v (List.mem_cons_of_mem _ hv))
      next (Finset.union_subset fits space) (by simpa [tail, Nat.add_comm] using suffix)
    exact ⟨r, bound, by simpa [Nat.add_assoc] using h⟩

def reachableWithin (cells : Table) (n : Nat) (allowed : Ports) : Bool :=
  (cells[n]?.getD []).any fun used ↦ decide (used ⊆ allowed)

theorem reachable_iff {src words n allowed} (bound : n ≤ src.length) :
    reachableWithin (tabulate (graphOf src words)) n allowed = true ↔
      Spells words allowed (src.take n) := by
  have paths := exact_at (tabulate_checked (graphOf src words)) n (by simpa [graphOf] using bound)
  simp only [reachableWithin, List.any_eq_true, decide_eq_true_eq]
  constructor
  · rintro ⟨r, hr, fits⟩
    exact spells_of_reaches ((paths r).mp hr) fits
  · rintro ⟨blocks, good, eq⟩
    have size : (blocks.flatMap Word.gates).length = n := by simp [eq, bound]
    obtain ⟨r, fit, path⟩ := assemble_blocks (src := src) blocks good (a := 0) .start
      (Finset.empty_subset allowed) (by simpa [size] using eq.symm)
    exact ⟨r, (paths r).mpr (by simpa [size] using path), fit⟩

private def flipWord (w : Word) : Word := ⟨w.gates.reverse, w.ports⟩

private theorem spells_reverse {words allowed gates} (h : Spells words allowed gates) :
    Spells (words.map flipWord) allowed gates.reverse := by
  obtain ⟨blocks, valid, rfl⟩ := h
  refine ⟨blocks.reverse.map flipWord, ?_, ?_⟩
  · intro v hv
    obtain ⟨w, hw, rfl⟩ := List.mem_map.mp hv
    obtain ⟨member, ne, ok⟩ := valid w (List.mem_reverse.mp hw)
    exact ⟨List.mem_map.mpr ⟨w, member, rfl⟩, by simpa [flipWord] using ne, ok⟩
  · rw [List.flatMap_map, List.reverse_flatMap]
    rfl

private theorem spells_reverse_iff {words allowed gates} :
    Spells (words.map flipWord) allowed gates.reverse ↔ Spells words allowed gates := by
  refine ⟨fun h ↦ ?_, spells_reverse⟩
  simpa [List.map_map, Function.comp_def, flipWord] using spells_reverse h

private def endings (src : List Normalized.Gate) (w : Word) : List Nat :=
  (List.range src.length).filter fun i ↦ fitsAt src (i+1) w

private def usable (src : List Normalized.Gate) (fwd back : Table) (allowed : Ports)
    (w : Word) (positions : List Nat) : Bool :=
  decide (w.ports ⊆ allowed) && positions.any fun i ↦
    reachableWithin fwd (i+1-w.gates.length) allowed &&
      reachableWithin back (src.length-(i+1)) allowed

/-- Some partition uses this word with the given ports installed. The programs on each
side spell the rest of the normalized input and use only those installed ports. -/
def OnCover (src : List Normalized.Gate) (words : List Word) (allowed : Ports) (w : Word) : Prop :=
  w.gates ≠ [] ∧ w.ports ⊆ allowed ∧ ∃ front rear,
    src = front ++ w.gates ++ rear ∧ Spells words allowed front ∧ Spells words allowed rear

private theorem usable_iff {src words allowed w} :
    usable src (tabulate (graphOf src words))
      (tabulate (graphOf src.reverse (words.map flipWord))) allowed w (endings src w) = true ↔
      OnCover src words allowed w := by
  simp only [usable, endings, List.any_eq_true, List.mem_filter, List.mem_range,
    Bool.and_eq_true, fitsAt, Bool.not_eq_true', List.isEmpty_eq_false_iff, decide_eq_true_eq]
  constructor
  · rintro ⟨space, i, ⟨inside, ⟨ne, len⟩, slice⟩, front, rear⟩
    let a := i+1-w.gates.length
    have ends : a+w.gates.length = i+1 := by dsimp [a]; omega
    refine ⟨ne, space, src.take a, src.drop (i+1), ?_, (reachable_iff (by omega)).mp front, ?_⟩
    · rw [← slice, ← List.take_add, ends, List.take_append_drop]
    · have backwards := (reachable_iff (by simp)).mp rear
      apply spells_reverse_iff.mp
      simpa [List.take_reverse, Nat.sub_sub_self (by omega : i+1 ≤ src.length)] using backwards
  · rintro ⟨ne, space, front, rear, rfl, first, last⟩
    let i := front.length+w.gates.length-1
    have pos := List.length_pos_iff.mpr ne
    have ends : i+1 = front.length+w.gates.length := by dsimp [i]; omega
    have frontLen : i+1-w.gates.length = front.length := by omega
    have total : i < ((front ++ w.gates) ++ rear).length := by simp; omega
    refine ⟨space, i, ⟨total, ⟨ne, by omega⟩, ?_⟩, ?_, ?_⟩
    · simp [frontLen, List.append_assoc]
    · apply (reachable_iff (by simp [frontLen])).mpr
      simpa [frontLen, List.append_assoc] using first
    · have suffixLen : (front ++ w.gates ++ rear).length - (i+1) = rear.length := by
        simp only [List.length_append]; omega
      apply (reachable_iff (by simp only [List.length_reverse]; omega)).mpr
      rw [suffixLen]
      simpa [List.reverse_append] using spells_reverse last

private def catalog (src : List Normalized.Gate) (words : List Word) :=
  words.map fun w ↦ (w, endings src w)

private def members (src : List Normalized.Gate) (fwd back : Table) (allowed : Ports)
    (windows : List (Word × List Nat)) : List Nat :=
  (windows.zipIdx.filter fun ((w, positions), _) ↦ usable src fwd back allowed w positions).map
    Prod.snd

theorem mem_members {src words allowed k} :
    k ∈ members src (tabulate (graphOf src words))
      (tabulate (graphOf src.reverse (words.map flipWord))) allowed (catalog src words) ↔
      ∃ w, words[k]? = some w ∧ OnCover src words allowed w := by
  constructor
  · intro h
    obtain ⟨⟨⟨w, positions⟩, i⟩, member, rfl⟩ := List.mem_map.mp h
    obtain ⟨entry, ok⟩ := List.mem_filter.mp member
    have lookup := List.mem_zipIdx_iff_getElem?.mp entry
    simp only [catalog, List.getElem?_map, Option.map_eq_some_iff] at lookup
    obtain ⟨v, atIndex, pair⟩ := lookup
    obtain ⟨rfl, rfl⟩ := Prod.mk.inj pair
    exact ⟨v, atIndex, usable_iff.mp ok⟩
  · rintro ⟨w, atIndex, onCover⟩
    apply List.mem_map.mpr
    refine ⟨((w, endings src w), k), List.mem_filter.mpr ⟨?_, usable_iff.mpr onCover⟩, rfl⟩
    apply List.mem_zipIdx_iff_getElem?.mpr
    simp [catalog, atIndex]

private def tableReport (src : List Normalized.Gate) (words : List Word) :=
  let fwd := tabulate (graphOf src words)
  let back := tabulate (graphOf src.reverse (words.map flipWord))
  let windows := catalog src words
  (fwd[src.length]?.getD []).map fun allowed ↦ (allowed, members src fwd back allowed windows)

/-- Every possible reservation occurs, paired with exactly the programs that can participate
in a complete assembly on its installed ports. Subsets of the installed ports may be used. -/
theorem libraries_exact {src words allowed} :
    (∃ ids, (allowed, ids) ∈ tableReport src words) ↔ Assembles src words src.length allowed := by
  simp [tableReport, exact_reservations (tabulate_checked _)]

theorem programs_exact {src words allowed ids} (found : (allowed, ids) ∈ tableReport src words)
    (k : Nat) : k ∈ ids ↔ ∃ w, words[k]? = some w ∧ OnCover src words allowed w := by
  obtain ⟨r, _, pair⟩ := List.mem_map.mp found
  obtain ⟨rfl, rfl⟩ := Prod.mk.inj pair
  exact mem_members

open Lean

def libraryReport (src : List Normalized.Gate) (words : List Word) (rows : List (Ports × List Nat)) :=
  (report src words (rows.map Prod.fst)).setObjVal! "members" (toJson (rows.map Prod.snd))
    |>.setObjVal! "libraryTheorem" (toJson (toString ``programs_exact))

def verifyLibraries (j : Json) : Except String Json := do
  let (src, words) ← parsePrograms j
  return libraryReport src.gates words (tableReport src.gates words)

/-- The original certificate checker also succeeds on every admitted input. -/
theorem verifyFile_total {j src words} (parsed : parsePrograms j = .ok (src, words)) :
    verifyFile j = .ok (report src.gates words
      ((tabulate (graphOf src.gates words))[src.gates.length]?.getD [])) := by
  simp [verifyFile, parsed, Bind.bind, Except.bind, Pure.pure, Except.pure, tabulate_checked]

/-- All admitted inputs produce a report, including empty circuits and failed covers. -/
theorem libraries_total {j src words} (parsed : parsePrograms j = .ok (src, words)) :
    ∃ rows, verifyLibraries j = .ok (libraryReport src.gates words rows) ∧
      (∀ allowed, (∃ ids, (allowed, ids) ∈ rows) ↔ Assembles src.gates words src.gates.length allowed) ∧
      ∀ allowed ids, (allowed, ids) ∈ rows → ∀ k, k ∈ ids ↔
        ∃ w, words[k]? = some w ∧ OnCover src.gates words allowed w := by
  exact ⟨_, by simp [verifyLibraries, parsed, Bind.bind, Except.bind, Pure.pure, Except.pure],
    fun _ ↦ libraries_exact, fun _ _ h ↦ programs_exact h⟩

end QCCD.Distributed.RegisterFamilies

open Lean QCCD.Distributed.RegisterFamilies in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_REGISTER_LIBRARIES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyLibraries)).compress
