import PlacementCover

/-! Construct a minimum-price native block cover, or prove that no cover exists. -/
namespace QCCD.Distributed.NativeCoverSearch

open QCCD.OpenQASM PlacementCover

def Covers (lib : List Entry) (prev : Option Entry) (src : List Normalized.Gate)
    (path : List Entry) : Prop :=
  (∀ b ∈ path, b ∈ lib) ∧ legal prev path = true ∧ gates path = src

/-- Each populated cell carries both a feasible path and its attained lower bound. -/
inductive Best (P : List Entry → Prop) where
  | absent (noPath : ∀ xs, ¬P xs)
  | found (xs : List Entry) (price : Nat) (valid : P xs) (priced : cost xs = price)
      (minimum : ∀ ys, P ys → price ≤ cost ys)

private def Best.change {P Q} (r : Best P) (eq : ∀ xs, P xs ↔ Q xs) : Best Q :=
  match r with
  | .absent no => .absent fun xs h ↦ no xs ((eq xs).mpr h)
  | .found xs p ok exactPrice best => .found xs p ((eq xs).mp ok) exactPrice
      fun ys h ↦ best ys ((eq ys).mpr h)

private def cheaper {P Q} (a : Best P) (b : Best Q) : Best (fun xs ↦ P xs ∨ Q xs) :=
  match a, b with
  | .absent ha, .absent hb => .absent fun xs h ↦ h.elim (ha xs) (hb xs)
  | .found xs p ok hp best, .absent no => .found xs p (.inl ok) hp fun ys h ↦
      h.elim (best ys) (fun bad ↦ (no ys bad).elim)
  | .absent no, .found xs p ok hp best => .found xs p (.inr ok) hp fun ys h ↦
      h.elim (fun bad ↦ (no ys bad).elim) (best ys)
  | .found xs p hx hp bx, .found ys q hy hq by' =>
    if le : p ≤ q then .found xs p (.inl hx) hp fun zs h ↦
      h.elim (bx zs) (fun hz ↦ le.trans (by' zs hz))
    else .found ys q (.inr hy) hq fun zs h ↦
      h.elim (fun hz ↦ (Nat.le_of_not_ge le).trans (bx zs hz)) (by' zs)

private def alternatives {P : Entry → List Entry → Prop} (options : List Entry)
    (solve : ∀ b ∈ options, Best (P b)) : Best (fun xs ↦ ∃ b ∈ options, P b xs) :=
  match options with
  | [] => .absent (by simp)
  | b :: bs =>
    let rest := alternatives bs fun e he ↦ solve e (List.mem_cons_of_mem _ he)
    (cheaper (solve b List.mem_cons_self) rest).change (by simp)

inductive Cells {α : Type} (V : α → Type) : List α → Type where
  | nil : Cells V []
  | cons {k ks} (head : V k) (tail : Cells V ks) : Cells V (k :: ks)

private def Cells.fill {α V} (keys : List α) (f : ∀ a ∈ keys, V a) : Cells V keys :=
  match keys with
  | [] => .nil
  | _ :: ks => .cons (f _ List.mem_cons_self)
      (Cells.fill ks fun a ha ↦ f a (List.mem_cons_of_mem _ ha))

private def Cells.get {α V ks} [DecidableEq α] (cells : @Cells α V ks)
    (a : α) (h : a ∈ ks) : V a :=
  match cells with
  | .nil => False.elim (by simp at h)
  | .cons (k := k) head tail =>
    if eq : a = k then eq ▸ head else tail.get a ((List.mem_cons.mp h).resolve_left eq)

/-- Store the computed paths as data. Closed hardware needs only one cell per suffix. -/
inductive Stored (lib : List Entry) (V : Option Entry → Type) where
  | shared (base : V none) (adapt : ∀ p ∈ states lib, V none → V p)
  | separate (values : Cells V (states lib))

def Stored.get {lib V} (r : Stored lib V) (p : Option Entry) (hp : p ∈ states lib) : V p :=
  match r with
  | .shared value adapt => adapt p hp value
  | .separate cells => cells.get p hp

abbrev Row (lib : List Entry) (src : List Normalized.Gate) :=
  Stored lib fun prev ↦ Best (Covers lib prev src)

inductive Suffixes (lib : List Entry) : List Normalized.Gate → Type where
  | nil (row : Row lib []) : Suffixes lib []
  | cons {gs} (g : Normalized.Gate) (row : Row lib (g :: gs))
      (tail : Suffixes lib gs) : Suffixes lib (g :: gs)

def Suffixes.lookup {lib gs} (tab : Suffixes lib gs) (skip : Nat) :
    Row lib (gs.drop skip) :=
  match tab, skip with
  | .nil row, n => by simpa using row
  | .cons _ row _, 0 => row
  | .cons _ _ tail, n+1 => tail.lookup n

private def prepend {P} (b : Entry) (r : Best P) :
    Best (fun xs ↦ ∃ tail, xs = b :: tail ∧ P tail) :=
  match r with
  | .absent no => .absent fun _ ⟨tail, _, h⟩ ↦ no tail h
  | .found tail p ok hp best => .found (b :: tail) (b.price + p) ⟨tail, rfl, ok⟩
      (by simp [cost] at hp ⊢; omega) (by
        rintro _ ⟨ys, rfl, hy⟩
        exact Nat.add_le_add_left (best ys hy) _)

private def fromFirst {lib gs} (tab : Suffixes lib gs) (g : Normalized.Gate)
    (prev : Option Entry) (b : Entry) (member : b ∈ lib) (progress : b.gates ≠ []) :
    Best (fun xs ↦ xs.head? = some b ∧ Covers lib prev (g :: gs) xs) := by
  let src := g :: gs
  have positive : 0 < b.gates.length := List.length_pos_iff.mpr progress
  if fits : joins prev b = true ∧ src.take b.gates.length = b.gates then
    have suffix : src.drop b.gates.length = gs.drop (b.gates.length - 1) := by
      cases n : b.gates.length with
      | zero => omega
      | succ n => rfl
    have split : b.gates ++ gs.drop (b.gates.length - 1) = src := by
      exact (congrArg₂ (· ++ ·) fits.2.symm suffix.symm).trans (List.take_append_drop ..)
    let child := (tab.lookup (b.gates.length - 1)).get (some b) (by simp [states, member])
    apply (prepend b child).change
    intro xs
    constructor
    · rintro ⟨ys, rfl, hm, hl, hg⟩
      exact ⟨rfl, by simpa [member] using hm, by simp [legal, fits.1, hl],
        by simpa [gates] using (congrArg (b.gates ++ ·) hg).trans split⟩
    · rintro ⟨head, hm, hl, hg⟩
      cases xs with
      | nil => simp at head
      | cons a ys =>
        obtain rfl : a = b := by simpa using head
        refine ⟨ys, rfl, fun e he ↦ hm e (List.mem_cons_of_mem _ he),
          (Bool.and_eq_true_iff.mp hl).2, ?_⟩
        exact List.append_cancel_left ((show a.gates ++ gates ys = src from hg).trans split.symm)
  else
    apply Best.absent
    rintro xs ⟨head, _, hl, hg⟩
    cases xs with
    | nil => simp at head
    | cons a ys =>
      obtain rfl : a = b := by simpa using head
      apply fits
      exact ⟨(Bool.and_eq_true_iff.mp hl).1, by
        change (g :: gs).take a.gates.length = a.gates
        rw [← hg]; simp [gates]⟩

private def leading : List Entry → List Entry
  | [] => []
  | b :: bs => if b.gates = [] then b :: leading bs else []

private theorem split_leading {b : Entry} {xs : List Entry} (member : b ∈ leading xs) :
    ∃ pre ys, xs = pre ++ b :: ys ∧ gates pre = [] ∧ leading xs = pre ++ b :: leading ys := by
  induction xs with
  | nil => simp [leading] at member
  | cons a xs ih =>
    by_cases empty : a.gates = []
    · simp only [leading, if_pos empty, List.mem_cons] at member
      rcases member with rfl | tail
      · exact ⟨[], xs, rfl, rfl, by simp [leading, empty]⟩
      · obtain ⟨pre, ys, eq, silent, frontEq⟩ := ih tail
        exact ⟨a :: pre, ys, by simp [eq], by simpa [gates, empty] using silent,
          by simp [leading, empty, frontEq]⟩
    · simp [leading, empty] at member

private theorem tail_legal (pre : List Entry) (b : Entry) (ys : List Entry) (p : Option Entry)
    (h : legal p (pre ++ b :: ys) = true) : legal (some b) ys = true := by
  induction pre generalizing p with
  | nil => exact (Bool.and_eq_true_iff.mp h).2
  | cons a as ih => exact ih (some a) (Bool.and_eq_true_iff.mp h).2

/-- Erase repeated gate-free blocks before the next source gate while preserving every join. -/
private theorem simplify_leading {lib prev src xs} (valid : Covers lib prev src xs) :
    ∃ ys, Covers lib prev src ys ∧ cost ys ≤ cost xs ∧ (leading ys).Nodup := by
  induction xs generalizing src prev with
  | nil => exact ⟨[], valid, le_rfl, by simp [leading]⟩
  | cons b bs ih =>
    by_cases empty : b.gates = []
    · obtain ⟨mem, hl, hg⟩ := valid
      obtain ⟨join, tail⟩ := Bool.and_eq_true_iff.mp hl
      have gateEq : gates bs = src := by simpa [gates, empty] using hg
      have child : Covers lib (some b) src bs :=
        ⟨fun e he ↦ mem e (List.mem_cons_of_mem _ he), tail, gateEq⟩
      obtain ⟨zs, ⟨zm, zl, zg⟩, bound, unique⟩ := ih child
      by_cases again : b ∈ leading zs
      · obtain ⟨pre, ys, eq, silent, frontEq⟩ := split_leading again
        have keep : (b :: ys) <:+ zs := ⟨pre, eq.symm⟩
        have cheap : cost (b :: ys) ≤ cost zs := by simp [eq, cost]
        refine ⟨b :: ys, ⟨fun e he ↦ zm e (keep.subset he),
          Bool.and_eq_true_iff.mpr ⟨join, tail_legal pre b ys _ (eq ▸ zl)⟩, ?_⟩,
          cheap.trans (bound.trans (by simp [cost])), ?_⟩
        · simpa [eq, gates, show pre.flatMap Entry.gates = [] from silent] using zg
        · rw [frontEq] at unique
          simpa [leading, empty] using unique.of_append_right
      · exact ⟨b :: zs, ⟨by simpa [mem b List.mem_cons_self] using zm,
            Bool.and_eq_true_iff.mpr ⟨join, zl⟩, by simpa [gates, empty] using zg⟩,
          Nat.add_le_add_left bound _, by simpa [leading, empty, again] using unique⟩
    · exact ⟨b :: bs, valid, le_rfl, by simp [leading, empty]⟩

private theorem leading_subset (xs : List Entry) :
    ∀ b ∈ leading xs, b ∈ xs ∧ b.gates = [] := by
  induction xs with
  | nil => simp [leading]
  | cons a xs ih =>
    by_cases ha : a.gates = []
    · intro b hb
      rcases (by simpa [leading, ha] using hb : b = a ∨ b ∈ leading xs) with rfl | h
      · exact ⟨List.mem_cons_self, ha⟩
      · exact ⟨List.mem_cons_of_mem _ (ih b h).1, (ih b h).2⟩
    · simp [leading, ha]

private abbrev Limited (lib : List Entry) (p : Option Entry) (src : List Normalized.Gate)
    (n : Nat) (xs : List Entry) := Covers lib p src xs ∧ (leading xs).length ≤ n

private abbrev Layer (lib : List Entry) (src : List Normalized.Gate) (n : Nat) :=
  Stored lib fun p ↦ Best (Limited lib p src n)

private abbrev Unrestricted (lib : List Entry) :=
  ∀ a ∈ lib, ∀ b ∈ lib, joins (some a) b = true

/-- Closed layouts share a single predecessor cell at each suffix. -/
private def cacheLayer {lib src n} (free : Decidable (Unrestricted lib))
    (row : ∀ p ∈ states lib, Best (Limited lib p src n)) : Layer lib src n :=
  match free with
  | .isFalse _ => .separate (Cells.fill (states lib) row)
  | .isTrue allJoin => .shared (row none (by simp [states])) fun p hp first ↦ first.change (by
      intro xs
      cases xs with
      | nil => rfl
      | cons b bs =>
        by_cases mem : b ∈ lib
        · have j : joins p b = true := by
            cases p with
            | none => rfl
            | some a => exact allJoin a (by simpa [states] using hp) b mem
          have root : joins none b = true := rfl
          simp only [Limited, Covers, legal, root, j]
        · simp [Limited, Covers, mem])

private def baseLayer {lib gs} (free : Decidable (Unrestricted lib))
    (tab : Suffixes lib gs) (g : Normalized.Gate) :
    Layer lib (g :: gs) 0 :=
  cacheLayer free fun p _ ↦
    (alternatives (lib.filter fun b ↦ !b.gates.isEmpty) fun b h ↦
      fromFirst tab g p b (List.mem_filter.mp h).1 (by simpa using (List.mem_filter.mp h).2)
    ).change (by
      intro xs
      constructor
      · rintro ⟨b, member, head, ok⟩
        have nonempty : b.gates ≠ [] := by simpa using (List.mem_filter.mp member).2
        cases xs with
        | nil => simp at head
        | cons a as =>
          obtain rfl : a = b := by simpa using head
          exact ⟨ok, by simp [leading, nonempty]⟩
      · rintro ⟨ok, bound⟩
        cases xs with
        | nil => simp [Covers, gates] at ok
        | cons b bs =>
          have nonempty : b.gates ≠ [] := by
            intro empty; simp [leading, empty] at bound
          exact ⟨b, by simp [ok.1 _ List.mem_cons_self, nonempty], rfl, ok⟩)

private def nextLayer {lib src n} (free : Decidable (Unrestricted lib))
    (last : Layer lib src n) : Layer lib src (n+1) :=
  cacheLayer free fun p hp ↦
    (cheaper (last.get p hp) (alternatives (lib.filter fun b ↦ b.gates.isEmpty && joins p b)
      fun b hb ↦ prepend b (last.get (some b) (by simp [states, (List.mem_filter.mp hb).1])))).change (by
      intro xs
      constructor
      · rintro (⟨ok, le⟩ | ⟨b, hb, ys, rfl, ⟨hm, hl, hg⟩, bound⟩)
        · exact ⟨ok, Nat.le_succ_of_le le⟩
        · obtain ⟨mem, h⟩ := List.mem_filter.mp hb
          obtain ⟨empty, join⟩ := Bool.and_eq_true_iff.mp h
          have silent : b.gates = [] := by simpa using empty
          exact ⟨⟨by simpa [mem] using hm, Bool.and_eq_true_iff.mpr ⟨join, hl⟩,
            by simpa [gates, silent] using hg⟩, by simpa [leading, silent] using bound⟩
      · rintro ⟨ok, le⟩
        if h : (leading xs).length ≤ n then exact .inl ⟨ok, h⟩ else
          cases xs with
          | nil => simp [leading] at h
          | cons b bs =>
            have silent : b.gates = [] := by
              by_contra ne; simp [leading, ne] at h
            obtain ⟨hm, hl, hg⟩ := ok
            obtain ⟨join, tail⟩ := Bool.and_eq_true_iff.mp hl
            exact .inr ⟨b, by simp [hm b List.mem_cons_self, silent, join], bs, rfl,
              ⟨fun e he ↦ hm e (List.mem_cons_of_mem _ he), tail,
                by simpa [gates, silent] using hg⟩, by simpa [leading, silent] using le⟩)

private def layers {lib src} (free : Decidable (Unrestricted lib))
    (base : Layer lib src 0) : (n : Nat) → Layer lib src n
  | 0 => base
  | n+1 => nextLayer free (layers free base n)

private def fullRow {lib gs} (free : Decidable (Unrestricted lib)) (tab : Suffixes lib gs)
    (g : Normalized.Gate) : Row lib (g :: gs) :=
  let silent := lib.filter fun b ↦ b.gates.isEmpty
  let last := layers free (baseLayer free tab g) silent.length
  let finish (p : Option Entry) (result : Best (Limited lib p (g :: gs) silent.length)) :
      Best (Covers lib p (g :: gs)) := by
    have reduce (xs) (ok : Covers lib p (g :: gs) xs) :
        ∃ ys, Limited lib p (g :: gs) silent.length ys ∧ cost ys ≤ cost xs := by
      obtain ⟨ys, valid, bound, unique⟩ := simplify_leading ok
      refine ⟨ys, ⟨valid, ?_⟩, bound⟩
      have sub : leading ys ⊆ silent := fun b hb ↦ by
        obtain ⟨member, empty⟩ := leading_subset ys b hb
        simp [silent, valid.1 b member, empty]
      exact List.Subperm.length_le (List.subperm_of_subset unique sub)
    match result with
    | .absent no =>
      exact .absent fun xs ok ↦ by
        obtain ⟨ys, hy, _⟩ := reduce xs ok; exact no ys hy
    | .found xs price valid priced best =>
      exact .found xs price valid.1 priced fun ys ok ↦ by
        obtain ⟨zs, hz, le⟩ := reduce ys ok; exact (best zs hz).trans le
  match last with
  | .separate cells => .separate (Cells.fill (states lib) fun p hp ↦ finish p (cells.get p hp))
  | .shared value adapt => .shared (finish none value) fun p hp _ ↦ finish p (adapt p hp value)

private def buildWith (lib : List Entry) (free : Decidable (Unrestricted lib)) :
    (gs : List Normalized.Gate) → Suffixes lib gs
  | [] => .nil (.shared (.found [] 0 (by simp [Covers, legal, gates]) rfl (by simp))
      fun _ _ _ ↦ .found [] 0 (by simp [Covers, legal, gates]) rfl (by simp))
  | g :: gs =>
    let tail := buildWith lib free gs
    .cons g (fullRow free tail g) tail

def build (lib : List Entry) := buildWith lib inferInstance

def Best.path? {P} : Best P → Option (List Entry)
  | .absent _ => none
  | .found xs _ _ _ _ => some xs

def Best.priceD {P} (fallback : Nat) : Best P → Nat
  | .absent _ => fallback
  | .found _ price _ _ _ => price

private def Suffixes.prices {lib gs} (tab : Suffixes lib gs) (prev : Option Entry)
    (hp : prev ∈ states lib) (inf : Nat) : List Nat :=
  match tab with
  | .nil row => [(row.get prev hp).priceD inf]
  | .cons _ row tail => (row.get prev hp).priceD inf :: tail.prices prev hp inf

/-- Failure excludes every physical cover in the given library. -/
theorem no_cover_iff {P} (r : Best P) : r.path? = none ↔ ∀ xs, ¬P xs := by
  cases r with
  | absent no => simp [Best.path?, no]
  | found xs p valid hp best => simp [Best.path?]; exact ⟨xs, valid⟩

/-- A returned path is physically executable and no legal cover has a lower price. -/
theorem minimum_cover {lib prev src} (r : Best (Covers lib prev src)) {xs}
    (h : r.path? = some xs) :
    Covers lib prev src xs ∧ ∀ ys, Covers lib prev src ys → cost xs ≤ cost ys := by
  cases r with
  | absent no => simp [Best.path?] at h
  | found ys p valid hp best =>
    obtain rfl : ys = xs := by simpa [Best.path?] using h
    exact ⟨valid, hp ▸ best⟩

def search (lib : List Entry) (src : List Normalized.Gate) : Option (List Entry) :=
  (((build lib src).lookup 0).get none (by simp [states])).path?

/-- For every finite library and source, search fails exactly when every possible cover fails. -/
theorem search_none_iff (lib : List Entry) (src : List Normalized.Gate) :
    search lib src = none ↔ ∀ xs, ¬Covers lib none src xs := no_cover_iff _

/-- The constructed program covers the full source and minimizes cost over all physical joins. -/
theorem search_minimum {lib src xs} (h : search lib src = some xs) :
    Covers lib none src xs ∧ ∀ ys, Covers lib none src ys → cost xs ≤ cost ys :=
  minimum_cover (((build lib src).lookup 0).get none (by simp [states])) h

open Lean

private def readEntry (width key : Nat) (j : Json) : Except String Entry := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  unless src.stages.expanded.qubits == width do throw "native block and source have different data widths"
  let exits ← j.getObjValAs? (List PlacementCover.Position) "exits"
  if exits.isEmpty then throw "native block has no signed physical exit"
  return ⟨key, src.gates, ← j.getObjValAs? Nat "price", ← j.getObjValAs? PlacementCover.Position "entry", exits⟩

def plan (src : List Normalized.Gate) (lib : List Entry) : Json := Id.run do
  let table := build lib src
  let root := (table.lookup 0).get none (by simp [states])
  let common := [("blocks",toJson lib.length),("gates",toJson src.length)]
  match h : root.path? with
  | none =>
    have _ := (search_none_iff lib src).mp h
    return Json.mkObj (common ++ [("order",Json.null),("theorem",toJson (toString ``search_none_iff))])
  | some selected =>
    have _ := search_minimum (lib := lib) (src := src) h
    let silent := (lib.filter fun b ↦ b.gates.isEmpty).length
    let inf := 1 + src.length * (silent+1) * (lib.map Entry.price).foldl max 0
    let initial := table.prices none (by simp [states]) inf
    let rows := lib.attach.map fun b ↦ table.prices (some b.val) (by simp [states, b.property]) inf
    return Json.mkObj (common ++ [("order",toJson (selected.map Entry.key)),("cost",toJson (cost selected)),
      ("bounds",toJson (initial :: rows)),("theorem",toJson (toString ``search_minimum))])

def verifyFile (j : Json) : Except String Json := do
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let entries ← j.getObjValAs? (List Json) "entries"
  let lib ← entries.zipIdx.mapM fun (e,i) ↦ readEntry src.stages.expanded.qubits i e
  return plan src.gates lib

end QCCD.Distributed.NativeCoverSearch

open Lean QCCD.Distributed.NativeCoverSearch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_COVER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
