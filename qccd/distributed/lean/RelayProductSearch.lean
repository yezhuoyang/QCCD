import RelayProduct

/-! Shortest-path search with an independently checked lower bound on all product executions. -/
namespace QCCD.Distributed.RelayProduct

open QCCD.OpenQASM CircuitPortfolio LibraryLanguage PlacementCover NativeCoverSearch

-- Equality compares complete words and entries. These inexpensive hash components
-- distinguish progress and native controllers without hashing symbolic gate angles.
instance : Hashable State where
  hash s := hash (s.source.length, s.relay.length, s.previous.map Entry.key, s.native.length)

private instance {d} : DecidableEq (Fragment d) := fun
  | ⟨⟨a, x, _⟩, u, _⟩, ⟨⟨b, y, _⟩, v, _⟩ =>
    decidable_of_iff (a = b ∧ x = y ∧ u = v) (by simp [and_assoc])

structure History (d : Nat) where
  state : State
  rulesRev : List (Fragment d)
  banksRev : List Entry

private def moves {d} (rules : List (Fragment d)) (lib : List Entry) (x : History d) :
    List (History d × Nat) := Id.run do
  let s := x.state
  let mut edges := #[]
  if s.relay.isEmpty then
    for r in rules do
      let tail := s.source.drop r.original.length
      if r.original ++ tail = s.source then
        edges := edges.push (⟨{s with source := tail, relay := r.hops}, r :: x.rulesRev, x.banksRev⟩, 0)
  if s.native.isEmpty then
    for b in lib do
      if joins s.previous b then
        edges := edges.push (⟨{s with previous := some b, native := b.gates}, x.rulesRev, b :: x.banksRev⟩,
          b.price)
  if let g :: gs := s.relay then
    if let h :: hs := s.native then
      if g = h then edges := edges.push ({x with state := {s with relay := gs, native := hs}}, 0)
  return edges.toList

private def priority (a b : Nat × Nat) : Ordering :=
  (compare a.1 b.1).then (compare a.2 b.2)

private structure Work (d : Nat) where
  frontier : Std.TreeMap (Nat × Nat) (History d) priority
  labels : Std.HashMap State (Nat × Nat)
  counter : Nat

private def push {d} (w : Work d) (x : History d) (price : Nat) : Work d := Id.run do
  let mut queue := w.frontier
  if let some old := w.labels[x.state]? then
    if old.1 ≤ price then return w
    queue := queue.erase old
  let key := (price, w.counter)
  return ⟨queue.insert key x, w.labels.insert x.state key, w.counter + 1⟩

private def explore {d} (rules : List (Fragment d)) (lib : List Entry) :
    Nat → Work d → Except String (Work d × Option (History d))
  | 0, _ => .error "product search exhausted its finite state bound"
  | n+1, w => do
    let some (key, x) := w.frontier.minEntry? | return (w, none)
    if terminal x.state then return (w, some x)
    let w := {w with frontier := w.frontier.erase key}
    let w := (moves rules lib x).foldl (fun w (y, extra) ↦ push w y (key.1 + extra)) w
    explore rules lib n w

private abbrev Labels := Std.HashMap State (Nat × Nat)
private def label (m : Labels) (s : State) := (m[s]?).map Prod.fst

private def Good {d} (rules : List (Fragment d)) (lib : List Entry) (cap : Option Nat)
    (m : Labels) (row : State × (Nat × Nat)) : Prop :=
  Below cap row.2.1 →
    terminal row.1 = false ∧ ∀ edge ∈ next rules lib row.1,
      Below cap (row.2.1 + edge.2) → (label m edge.1).any (· ≤ row.2.1 + edge.2) = true

private instance {d} (rules : List (Fragment d)) (lib cap m row) :
    Decidable (Good rules lib cap m row) := by unfold Good; infer_instance

private theorem checked_closed {d rules lib cap m}
    (good : ∀ row ∈ m.toList, @Good d rules lib cap m row) :
    Closed rules lib cap (label m) := by
  intro s n found
  unfold label at found
  cases entry : m[s]? with
  | none => simp [entry] at found
  | some pair =>
    have first : pair.1 = n := by simpa [entry] using found
    subst n
    have row := good (s, pair) (Std.HashMap.mem_toList_iff_getElem?_eq_some.mpr entry)
    constructor
    · intro final inexpensive
      have := (row inexpensive).1
      simp_all
    · intro e mem cheap
      have ok := (row (below_mono (Nat.le_add_right ..) cheap)).2 e mem cheap
      cases he : label m e.1 with
      | none => simp [he] at ok
      | some v => exact ⟨v, rfl, by simpa [he] using ok⟩

inductive Result {d} (rules : List (Fragment d)) (lib : List Entry) (src : Word) where
  | absent (impossible : ∀ e path, Derives rules src e → ¬Covers lib none e.hops path)
  | found (e : Expansion) (path : List Entry) (route : Derives rules src e)
      (cover : Covers lib none e.hops path)
      (best : ∀ other bs, Derives rules src other → Covers lib none other.hops bs → cost path ≤ cost bs)

private instance {d} (rules : List (Fragment d)) (lib s rs bs) :
    Decidable (Aligned rules lib s rs bs) := by unfold Aligned; infer_instance

/-- Tentative distances and reconstructed paths are untrusted until closure, the
    initial label, and the complete physical cover have all been checked. -/
def solve {d} (rules : List (Fragment d)) (lib : List Entry) (src : Word) :
    Except String (Result rules lib src × Nat) := do
  let root : History d := ⟨initial src, [], []⟩
  let words := 1 + (rules.map (fun r ↦ r.hops.length)).sum
  let cursors := 1 + (lib.map (fun b ↦ 1 + b.gates.length)).sum
  let fuel := 1 + (src.length + 1) * words * cursors
  let (work, winner) ← explore rules lib fuel (push ⟨∅, ∅, 0⟩ root 0)
  let cap := winner.map fun x ↦ cost x.banksRev.reverse
  let m := work.labels
  if initialPrice : label m (initial src) = some 0 then
    if good : ∀ row ∈ m.toList, Good rules lib cap m row then
      have closed := checked_closed good
      match hw : winner with
      | none =>
        have bound := @lower_bound d rules lib src cap (label m) closed initialPrice
        return (.absent (by
          intro e path r c
          exact (bound r c) (by simp [cap, hw, Below])), m.size)
      | some x =>
        let rs := x.rulesRev.reverse
        let bs := x.banksRev.reverse
        if ok : Aligned rules lib (initial src) rs bs then
          have out := emit (complete _ rs bs ok)
          return (.found (expansion rs) bs out.1 out.2 (by
            intro other path route cover
            have h := lower_bound closed initialPrice route cover
            simpa [cap, hw, Below, bs] using h), m.size)
        else throw "product search returned a misaligned program"
    else throw "product search failed its shortest-path bound"
  else throw "product search lost its initial price"

end QCCD.Distributed.RelayProduct
