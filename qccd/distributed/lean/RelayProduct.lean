import FragmentRoutes

/-! Match relay expansions and physically joinable controller blocks incrementally. -/
namespace QCCD.Distributed.RelayProduct

open QCCD.OpenQASM CircuitPortfolio LibraryLanguage PlacementCover NativeCoverSearch

/-- Everything a continuation needs from the prefix already issued. -/
structure State where
  source : Word
  relay : Word
  previous : Option Entry
  native : Word
  deriving DecidableEq

def initial (src : Word) : State := ⟨src, [], none, []⟩

/-- Opening a rule or a controller can leave gates to match across the next boundary. -/
inductive Run {d} (rules : List (Fragment d)) (lib : List Entry) :
    State → List (Fragment d) → List Entry → Prop where
  | done {p} : Run rules lib ⟨[], [], p, []⟩ [] []
  | route {r src p wait rs bs} : r ∈ rules →
      Run rules lib ⟨src, r.hops, p, wait⟩ rs bs →
      Run rules lib ⟨r.original ++ src, [], p, wait⟩ (r :: rs) bs
  | issue {b src left p rs bs} : b ∈ lib → joins p b = true →
      Run rules lib ⟨src, left, some b, b.gates⟩ rs bs →
      Run rules lib ⟨src, left, p, []⟩ rs (b :: bs)
  | matchGate {src left p right g rs bs} :
      Run rules lib ⟨src, left, p, right⟩ rs bs →
      Run rules lib ⟨src, g :: left, p, g :: right⟩ rs bs

def originals {d} (rs : List (Fragment d)) := rs.flatMap fun r ↦ r.original
def expansion {d} (rs : List (Fragment d)) : Expansion :=
  ⟨rs.flatMap (fun r ↦ r.hops), rs.flatMap (fun r ↦ r.spans)⟩

def Aligned {d} (rules : List (Fragment d)) (lib : List Entry) (s : State)
    (rs : List (Fragment d)) (bs : List Entry) : Prop :=
  (∀ r ∈ rs, r ∈ rules) ∧ s.source = originals rs ∧ (∀ b ∈ bs, b ∈ lib) ∧
    legal s.previous bs = true ∧ s.relay ++ (expansion rs).hops = s.native ++ gates bs

theorem sound {d rules lib s rs bs} (h : @Run d rules lib s rs bs) :
    Aligned rules lib s rs bs := by
  induction h with
  | done => simp [Aligned, originals, expansion, legal, gates]
  | route member _ ih =>
    obtain ⟨rm, src, bm, ok, eq⟩ := ih
    exact ⟨by simp_all, by simp [originals] at src ⊢; rw [src], bm, ok, by
      simpa [expansion, List.append_assoc] using eq⟩
  | issue member join _ ih =>
    obtain ⟨rm, src, bm, ok, eq⟩ := ih
    exact ⟨rm, src, by simp_all, by simp_all [legal], by simpa [gates] using eq⟩
  | matchGate _ ih =>
    obtain ⟨rm, src, bm, ok, eq⟩ := ih
    exact ⟨rm, src, bm, ok, by simpa using eq⟩

private theorem completeSize {d} {rules : List (Fragment d)} {lib : List Entry} (n k : Nat) :
    ∀ (s : State) (rs : List (Fragment d)) (bs : List Entry),
      rs.length + bs.length = n → s.relay.length = k →
      Aligned rules lib s rs bs → Run rules lib s rs bs := by
  induction n using Nat.strong_induction_on generalizing k with
  | h n outer =>
    induction k using Nat.strong_induction_on with
    | h k inner =>
      rintro ⟨src, left, p, right⟩ rs bs size width ⟨rm, srcEq, bm, ok, eq⟩
      change left.length = k at width
      change src = originals rs at srcEq
      subst src
      change legal p bs = true at ok
      change left ++ (expansion rs).hops = right ++ gates bs at eq
      cases left with
      | nil =>
        cases rs with
        | cons r tail =>
          apply Run.route (rm r List.mem_cons_self)
          apply outer (tail.length + bs.length) (by simp at size; omega) _ _ tail bs rfl rfl
          exact ⟨fun x hx ↦ rm x (List.mem_cons_of_mem _ hx), rfl, bm, ok, by
            simpa [expansion] using eq⟩
        | nil =>
          cases bs with
          | nil =>
            have : right = [] := by simpa [expansion, gates] using eq.symm
            subst right
            exact .done
          | cons b tail =>
            have parts : right = [] ∧ b.gates = [] ∧ gates tail = [] := by
              simpa [expansion, gates] using eq.symm
            obtain ⟨rfl, emptyBank, emptyTail⟩ := parts
            obtain ⟨join, rest⟩ := Bool.and_eq_true_iff.mp ok
            apply Run.issue (bm b List.mem_cons_self) join
            apply outer _ (by simpa using (show tail.length < n by simp at size; omega)) _ _ [] tail (by simp) rfl
            exact ⟨by simp, rfl, fun x hx ↦ bm x (List.mem_cons_of_mem _ hx), rest, by
              simp [expansion, emptyBank, emptyTail]⟩
      | cons g left =>
        cases right with
        | nil =>
          cases bs with
          | nil => simp [gates] at eq
          | cons b tail =>
            obtain ⟨join, rest⟩ := Bool.and_eq_true_iff.mp ok
            apply Run.issue (bm b List.mem_cons_self) join
            apply outer (rs.length + tail.length) (by simp at size; omega) _ _ rs tail rfl rfl
            exact ⟨rm, rfl, fun x hx ↦ bm x (List.mem_cons_of_mem _ hx), rest, by
              simpa [gates] using eq⟩
        | cons h right =>
          obtain ⟨rfl, tailEq⟩ := List.cons.inj eq
          apply Run.matchGate
          apply inner left.length (by simp at width; omega) _ rs bs size rfl
          exact ⟨rm, rfl, bm, ok, tailEq⟩

/-- Every pair of expansions and covers with matching gates induces a product execution.
    This includes empty native blocks that change the physical placement. -/
theorem complete {d} {rules : List (Fragment d)} {lib : List Entry} (s : State)
    (rs : List (Fragment d)) (bs : List Entry) (a : Aligned rules lib s rs bs) :
    Run rules lib s rs bs := completeSize _ _ s rs bs rfl rfl a

private theorem fragments {d} {rules : List (Fragment d)} (rs : List (Fragment d))
    (members : ∀ r ∈ rs, r ∈ rules) : Derives rules (originals rs) (expansion rs) := by
  induction rs with
  | nil => exact .nil
  | cons r tail ih =>
    exact .cons (members _ List.mem_cons_self) (ih fun x hx ↦ members x (List.mem_cons_of_mem _ hx))

/-- Project an accepting product path into the source equivalence and physical cover witnesses. -/
theorem emit {d rules lib src rs bs} (h : @Run d rules lib (initial src) rs bs) :
    Derives rules src (expansion rs) ∧ Covers lib none (expansion rs).hops bs := by
  obtain ⟨members, srcEq, banks, placed, eq⟩ := sound h
  change src = originals rs at srcEq
  exact ⟨srcEq.symm ▸ fragments rs members, banks, placed, eq.symm⟩

/-- The product graph admits exactly the original feasible choices of costed native blocks. -/
theorem accepts_iff {d rules lib src e bs} :
    (∃ rs, @Run d rules lib (initial src) rs bs ∧ expansion rs = e) ↔
    Derives rules src e ∧ Covers lib none e.hops bs := by
  constructor
  · rintro ⟨rs, run, rfl⟩; exact emit run
  · rintro ⟨derives, members, placed, eq⟩
    have unpack : ∃ rs, (∀ r ∈ rs, r ∈ rules) ∧ originals rs = src ∧ expansion rs = e := by
      clear eq members placed bs
      induction derives with
      | nil => exact ⟨[], by simp, rfl, rfl⟩
      | @cons r tail result hr _ ih =>
        obtain ⟨rs, rm, rfl, rfl⟩ := ih
        exact ⟨r :: rs, by simp_all, rfl, rfl⟩
    obtain ⟨rs, rm, rfl, rfl⟩ := unpack
    exact ⟨rs, complete _ rs bs ⟨rm, rfl, members, placed, eq.symm⟩, rfl⟩

/-- A finite cutoff excludes cheaper programs. An infinite cutoff excludes every program. -/
def Below : Option Nat → Nat → Prop
  | none, _ => True
  | some cap, n => n < cap

instance (cap n) : Decidable (Below cap n) := by cases cap <;> unfold Below <;> infer_instance

theorem below_mono {cap x y} (le : x ≤ y) (h : Below cap y) : Below cap x := by
  cases cap with
  | none => trivial
  | some k => exact Nat.lt_of_le_of_lt le h

def next {d} (rules : List (Fragment d)) (lib : List Entry) (s : State) :
    List (State × Nat) :=
  let routes := if s.relay.isEmpty then rules.filterMap fun r ↦
    let suffix := s.source.drop r.original.length
    if r.original ++ suffix = s.source then some (⟨suffix, r.hops, s.previous, s.native⟩, 0)
    else none
    else []
  let blocks := if s.native.isEmpty then lib.filterMap fun b ↦
    if joins s.previous b then some (⟨s.source, s.relay, some b, b.gates⟩, b.price) else none
    else []
  let paired := match s.relay, s.native with
    | g :: gs, h :: hs => if g = h then [(⟨s.source, gs, s.previous, hs⟩, 0)] else []
    | _, _ => []
  routes ++ blocks ++ paired

def terminal (s : State) := s.source.isEmpty && s.relay.isEmpty && s.native.isEmpty

/-- Every transition capable of improving the cutoff must remain represented. -/
def Closed {d} (rules : List (Fragment d)) (lib : List Entry) (cap : Option Nat)
    (dist : State → Option Nat) : Prop :=
  ∀ s n, dist s = some n →
    (terminal s = true → ¬Below cap n) ∧
    ∀ edge ∈ next rules lib s, Below cap (n + edge.2) →
      ∃ m, dist edge.1 = some m ∧ m ≤ n + edge.2

private theorem route_edge {d rules lib r src p wait} (mem : r ∈ (rules : List (Fragment d))) :
    ((⟨src, r.hops, p, wait⟩ : State), 0) ∈ next rules lib ⟨r.original ++ src, [], p, wait⟩ := by
  simp only [next, List.isEmpty_nil, if_true, List.mem_append, List.mem_filterMap]
  exact Or.inl (Or.inl ⟨r, mem, by simp⟩)

private theorem issue_edge {d rules lib b src left p} (mem : b ∈ lib) (j : joins p b = true) :
    ((⟨src, left, some b, b.gates⟩ : State), b.price) ∈ @next d rules lib ⟨src, left, p, []⟩ := by
  simp only [next, List.isEmpty_nil, if_true, List.mem_append, List.mem_filterMap]
  exact Or.inl (Or.inr ⟨b, mem, by simp [j]⟩)

private theorem match_edge {d rules lib src g left p right} :
    ((⟨src, left, p, right⟩ : State), 0) ∈ @next d rules lib ⟨src, g :: left, p, g :: right⟩ := by
  simp [next]

theorem no_cheaper_run {d rules lib cap dist s rs bs} (closed : @Closed d rules lib cap dist)
    (h : Run rules lib s rs bs) (n : Nat) (known : dist s = some n) :
    ¬Below cap (n + cost bs) := by
  induction h generalizing n with
  | done => simpa [cost] using (closed _ _ known).1 rfl
  | route member _ ih =>
    intro bad
    obtain ⟨m, hm, le⟩ := (closed _ _ known).2 _ (route_edge member)
      (below_mono (by simp) bad)
    exact ih m hm (below_mono (by dsimp at le; omega) bad)
  | issue member join _ ih =>
    intro bad
    simp only [cost, List.map_cons, List.sum_cons] at bad
    obtain ⟨m, hm, le⟩ := (closed _ _ known).2 _ (issue_edge member join)
      (below_mono (by dsimp; omega) bad)
    apply ih m hm
    exact below_mono (by dsimp [cost] at *; omega) bad
  | matchGate _ ih =>
    intro bad
    obtain ⟨m, hm, le⟩ := (closed _ _ known).2 _ match_edge (below_mono (by simp) bad)
    exact ih m hm (below_mono (by dsimp at le; omega) bad)

/-- A tight product-graph bound applies simultaneously to every relay expansion of
    the original circuit and to every physically joinable native cover of that expansion. -/
theorem lower_bound {d rules lib src cap dist} (closed : @Closed d rules lib cap dist)
    (start : dist (initial src) = some 0) {e bs}
    (route : Derives rules src e) (cover : Covers lib none e.hops bs) : ¬Below cap (cost bs) := by
  obtain ⟨rs, h, _⟩ := accepts_iff.mpr ⟨route, cover⟩
  simpa using no_cheaper_run closed h 0 start

end QCCD.Distributed.RelayProduct
