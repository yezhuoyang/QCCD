import JoinCapacity

/-! A finite family of reachable frontiers proves physical coverage of a whole source language. -/
namespace QCCD.Distributed.LibraryLanguage

open Lean QCCD.OpenQASM PlacementCover NativeCoverSearch

abbrev Word := List Normalized.Gate
abbrev Cursor := Option Entry × Word

private instance (c : Cursor) (cs : List Cursor) : Decidable (c ∈ cs) :=
  decidable_of_iff (∃ q ∈ cs, q = c) (by simp)
private instance (w : Word) (ws : List Word) : Decidable (w ∈ ws) :=
  decidable_of_iff (∃ q ∈ ws, q = w) (by simp)

def finish (prev : Option Entry) : List Entry → Option Entry
  | [] => prev
  | b :: bs => finish (some b) bs

private theorem splice (p : Option Entry) (xs ys : List Entry) :
    legal p (xs ++ ys) = (legal p xs && legal (finish p xs) ys) ∧
    finish p (xs ++ ys) = finish (finish p xs) ys := by
  induction xs generalizing p with
  | nil => simp [legal, finish]
  | cons b bs ih =>
    obtain ⟨legalEq, endEq⟩ := ih (some b)
    simp [legal, finish, legalEq, endEq, Bool.and_assoc]

structure Move where
  before : Cursor
  extra : List Entry
  deriving DecidableEq

structure Route where
  word : Word
  target : Nat
  moves : List Move
  deriving DecidableEq

structure Row where
  cursors : List Cursor
  routes : List Route
  deriving DecidableEq

def Advances (lib : List Entry) (w : Word) (dest : Cursor) (m : Move) : Prop :=
  (∀ b ∈ m.extra, b ∈ lib) ∧ legal m.before.1 m.extra = true ∧
  finish m.before.1 m.extra = dest.1 ∧ m.before.2 ++ gates m.extra = w ++ dest.2

instance (lib w dest m) : Decidable (Advances lib w dest m) := by unfold Advances; infer_instance

private def Supports (lib : List Entry) (r s : Row) (w : Word) (e : Route) : Prop :=
  ∀ c ∈ s.cursors, ∃ m ∈ e.moves, m.before ∈ r.cursors ∧ Advances lib w c m
instance (lib r s w e) : Decidable (Supports lib r s w e) := by unfold Supports; infer_instance

private def HasRoute (lib : List Entry) (rows : List Row) (r : Row) (w : Word) : Prop :=
  ∃ e ∈ r.routes, e.word = w ∧ ∃ s ∈ (rows[e.target]?).toList, Supports lib r s w e
instance (lib rows r w) : Decidable (HasRoute lib rows r w) := by unfold HasRoute; infer_instance

def Valid (lib : List Entry) (alphabet : List Word) (rows : List Row) : Prop :=
  (∃ r ∈ rows, r.cursors = [(none, [])]) ∧
  (∀ r ∈ rows, ∃ c ∈ r.cursors, c.2 = []) ∧
  ∀ r ∈ rows, ∀ w ∈ alphabet, HasRoute lib rows r w

instance (lib alphabet rows) : Decidable (Valid lib alphabet rows) := by
  unfold Valid
  infer_instance

def Reached (lib : List Entry) (seen : Word) (c : Cursor) : Prop :=
  ∃ path, Covers lib none (seen ++ c.2) path ∧ finish none path = c.1

private theorem advance {lib seen w c m} (fromHere : Reached lib seen m.before)
    (edge : Advances lib w c m) : Reached lib (seen ++ w) c := by
  obtain ⟨p, ⟨hm, hl, hg⟩, hp⟩ := fromHere
  obtain ⟨em, el, ep, eq⟩ := edge
  obtain ⟨joinEq, endEq⟩ := splice none p m.extra
  refine ⟨p ++ m.extra, ⟨?_, ?_, ?_⟩, ?_⟩
  · intro b hb
    exact (List.mem_append.mp hb).elim (hm b) (em b)
  · simpa [joinEq, hl, hp] using el
  · change (p ++ m.extra).flatMap Entry.gates = _
    rw [List.flatMap_append]
    change gates p ++ gates m.extra = _
    rw [hg, List.append_assoc, eq, List.append_assoc]
  · simpa [endEq, hp] using ep

private theorem completeFrom {lib alphabet rows} (checked : Valid lib alphabet rows)
    (words : List Word) (inAlphabet : ∀ w ∈ words, w ∈ alphabet) (seen : Word)
    (r : Row) (member : r ∈ rows) (available : ∀ c ∈ r.cursors, Reached lib seen c) :
    ∃ p, Covers lib none (seen ++ words.flatten) p := by
  induction words generalizing seen r with
  | nil =>
    obtain ⟨c, hc, done⟩ := checked.2.1 r member
    obtain ⟨p, ok, _⟩ := available c hc
    exact ⟨p, by simpa [done] using ok⟩
  | cons w ws ih =>
    obtain ⟨e, _, _, s, hs, links⟩ := checked.2.2 r member w (inAlphabet w List.mem_cons_self)
    have inRows : s ∈ rows := by
      have h : rows[e.target]? = some s := by simpa using hs
      exact List.mem_of_getElem? h
    have next : ∀ c ∈ s.cursors, Reached lib (seen ++ w) c := by
      intro c hc
      obtain ⟨m, _, old, edge⟩ := links c hc
      exact advance (available _ old) edge
    simpa [List.append_assoc] using ih (fun a ha ↦ inAlphabet a (List.mem_cons_of_mem _ ha))
      (seen ++ w) s inRows next

/-- Every finite concatenation of declared fragments has a legal signed physical cover. -/
theorem covers_all_words {lib alphabet rows} (checked : Valid lib alphabet rows)
    (words : List Word) (inAlphabet : ∀ w ∈ words, w ∈ alphabet) :
    ∃ p, Covers lib none words.flatten p := by
  obtain ⟨r, hr, init⟩ := checked.1
  apply (by simpa using completeFrom checked words inAlphabet [] r hr (by
    intro c hc
    obtain rfl : c = (none, []) := by simpa [init] using hc
    exact ⟨[], ⟨by simp, rfl, rfl⟩, rfl⟩))

private theorem map_cover (f : Nat → Nat) {lib src path} (h : Covers lib none src path) :
    Covers (lib.map (JoinCapacity.priced f)) none src (path.map (JoinCapacity.priced f)) := by
  obtain ⟨members, placed, spelled⟩ := h
  refine ⟨?_, (JoinCapacity.legal_priced f none path).trans placed, ?_⟩
  · intro b hb
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hb
    exact List.mem_map_of_mem (members x hx)
  · simpa [gates, List.flatMap_map, JoinCapacity.priced] using spelled

private theorem preimage {α β} (f : α → β) (lib : List α) (xs : List β)
    (members : ∀ x ∈ xs, x ∈ lib.map f) :
    ∃ ys : List α, (∀ y ∈ ys, y ∈ lib) ∧ ys.map f = xs := by
  induction xs with
  | nil => exact ⟨[], by simp, rfl⟩
  | cons x xs ih =>
    obtain ⟨a, ha, rfl⟩ := List.mem_map.mp (members x List.mem_cons_self)
    obtain ⟨ys, hm, he⟩ := ih fun y hy ↦ members y (List.mem_cons_of_mem _ hy)
    exact ⟨a :: ys, by simpa [ha] using hm, by simp [he]⟩

/-- The actual linker finds a minimum-price physical cover for every word over the alphabet. -/
theorem compile_all_words {lib alphabet rows} (checked : Valid lib alphabet rows)
    (words : List Word) (inAlphabet : ∀ w ∈ words, w ∈ alphabet) (f : Nat → Nat) :
    let installed := lib.map (JoinCapacity.priced f)
    ∃ best, search installed words.flatten = some best ∧ Covers installed none words.flatten best ∧
      ∀ ys, Covers installed none words.flatten ys → cost best ≤ cost ys := by
  obtain ⟨path, ok⟩ := covers_all_words checked words inAlphabet
  dsimp only
  cases h : search (lib.map (JoinCapacity.priced f)) words.flatten with
  | none => exact ((search_none_iff ..).mp h _ (map_cover f ok)).elim
  | some xs => exact ⟨xs, rfl, search_minimum h⟩

/-- A checked missing word disproves universal coverage at every nonnegative repricing. -/
theorem missing_word {lib : List Entry} {alphabet word : List Word} (inside : ∀ w ∈ word, w ∈ alphabet)
    (absent : search lib word.flatten = none) (f : Nat → Nat) :
    ∃ ws : List Word, (∀ w ∈ ws, w ∈ alphabet) ∧
      search (lib.map (JoinCapacity.priced f)) ws.flatten = none := by
  refine ⟨word, inside, (search_none_iff ..).mpr ?_⟩
  rintro path ⟨members, placed, spelled⟩
  obtain ⟨xs, mem, rfl⟩ := preimage (JoinCapacity.priced f) lib path members
  apply (search_none_iff ..).mp absent xs
  exact ⟨mem, (JoinCapacity.legal_priced f none xs).symm.trans placed,
    by simpa [gates, List.flatMap_map, JoinCapacity.priced] using spelled⟩

private def readCursor (lib : List Entry) (raw : Json) : Except String Cursor := do
  let (block, used) ← fromJson? (α := Nat × Nat) raw
  match block with
  | 0 =>
    unless used == 0 do throw "invalid initial cursor"
    return (none, [])
  | k+1 =>
    let some b := lib[k]? | throw "unknown cursor block"
    unless used ≤ b.gates.length do throw "cursor extends past its physical block"
    return (some b, b.gates.drop used)

def readRow (lib : List Entry) (alphabet : List Word) (raw : Json) : Except String Row := do
  let cursors ← (← raw.getObjValAs? (List Json) "cursors").mapM (readCursor lib)
  let routes ← raw.getObjValAs? (List Json) "routes"
  unless routes.length == alphabet.length do throw "incomplete source alphabet"
  let edges ← (alphabet.zip routes).mapM fun (w, r) ↦ do
    let moves ← (← r.getObjValAs? (List Json) "moves").mapM fun m ↦ do
      let before ← readCursor lib (← m.getObjVal? "before")
      let extra ← (← m.getObjValAs? (List Nat) "extra").mapM fun k ↦
        lib[k]?.elim (throw "unknown native block in transition") pure
      return (⟨before, extra⟩ : Move)
    return (⟨w, ← r.getObjValAs? Nat "target", moves⟩ : Route)
  return ⟨cursors, edges⟩

def readAlphabet (width : Nat) (input : Json) : Except String (List Word) := do
  (← input.getObjValAs? (List String) "alphabet").mapM fun text ↦ do
    let frag ← EndpointSemantics.normalizedGates text true
    unless frag.stages.expanded.qubits == width do
      throw "source alphabet changes data width"
    return frag.gates

def verifyFile (input : Json) : Except String Json := do
  let (sourceCover, lib) ← JoinCapacity.checkedShapes input
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let alphabet ← readAlphabet source.stages.expanded.qubits input
  let cert ← input.getObjVal? "languageCertificate"
  let head := [("sourceCover", sourceCover), ("fragments", toJson (alphabet.map List.length))]
  if let .ok value := cert.getObjVal? "counterexample" then
    let ids ← fromJson? (α := List Nat) value
    let ws ← ids.mapM fun k ↦ alphabet[k]?.elim (throw "unknown source fragment") pure
    if inside : ∀ w ∈ ws, w ∈ alphabet then
      if h : search lib ws.flatten = none then
        have _ := missing_word inside h
        return Json.mkObj (head ++ [("universal",toJson false),("counterexample",toJson ids),
        ("gates",toJson ws.flatten.length),("theorem",toJson (toString ``missing_word))])
    throw "the proposed missing word has a physical cover"
  let rows ← (← cert.getObjValAs? (List Json) "rows").mapM (readRow lib alphabet)
  if h : Valid lib alphabet rows then
    have _ := compile_all_words h
    return Json.mkObj (head ++ [("universal",toJson true),("frontiers",toJson rows.length),
      ("theorem",toJson (toString ``compile_all_words))])
  throw "invalid physical source-language certificate"

end QCCD.Distributed.LibraryLanguage

open Lean QCCD.Distributed.LibraryLanguage in
#eval show IO Unit from do
  if let some file ← IO.getEnv "QCCD_LIBRARY_LANGUAGE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile file)).bind verifyFile)).compress
