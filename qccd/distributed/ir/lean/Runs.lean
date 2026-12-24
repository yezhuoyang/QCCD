import Machine
/-! # Tidy programs, and what holds in every run of them -/
namespace QCCD.Distributed.IR
open Lean.Grind Tla
variable {R : Type} [CommRing R]

/-! ## Tidy programs -/

/-- Where everything is, and which link makes a pair. -/
structure Site extends Places where
  link : Nat → Nat

def Ev.wires (x : Ev) : List Wire := x.sets ++ x.reads
def Wire.pair? : Wire → Option Nat
  | .q _ => none
  | .a e | .b e => some e

/-- A unit's program, read from top to bottom: it touches only its own ions, half of a pair only
between its `receive` and its `reset`, sends only what it has read, and corrects only with a bit
that it has read or heard. -/
def tidy (P : Site) (u : Nat) : (held read heard : List (Nat × Bool)) → List Act → Bool
  | _, _, _, [] => true
  | held, read, heard, .receive e :: l => !held.contains (e, true) && !held.contains (e, false) &&
      tidy P u ((e, true) :: held) read heard l
  | held, read, heard, .reset e _ :: l => held.contains (e, true) && !held.contains (e, false) &&
      tidy P u ((e, false) :: held) read heard l
  | held, read, heard, .send e b _ :: l => read.contains (e, b) && tidy P u held read heard l
  | held, read, heard, .await e b :: l => tidy P u held read ((e, b) :: heard) l
  | held, read, heard, .ion x :: l =>
      (!x.wires.isEmpty && x.wires.all fun w => decide (P.of w = u) &&
        w.pair?.all fun e => held.contains (e, true) && !held.contains (e, false)) &&
      (match x with
        | .fail .. | .pair .. => false
        | .readA e _ => tidy P u held ((e, false) :: read) heard l
        | .readB e _ => tidy P u held ((e, true) :: read) heard l
        | .fixX e _ => heard.contains (e, false) && tidy P u held read heard l
        | .fixZ _ e _ => heard.contains (e, true) && tidy P u held read heard l
        | _ => tidy P u held read heard l)
  | _, _, _, .make .. :: _ => false

/-- A link's program: it makes the pairs that are its own, each once. -/
def makesOnly (P : Site) (l : Nat) (as : List Act) : Bool :=
  (as.all fun a => match a with
    | .make e u v .. => decide (P.link e = l) && decide (P.src e = u) && decide (P.dst e = v)
    | _ => false) && decide ((as.filterMap Act.asMake).map Make.e).Nodup

def Net.tidy (N : Net) (P : Site) : Bool :=
  ((List.range N.progs.length).all fun p => IR.tidy P p [] [] [] (N.prog p) || makesOnly P p (N.prog p)) &&
  decide (N.makes.map Make.ticket).Nodup

theorem Net.prog_tidy {N : Net} {P : Site} (h : N.tidy P = true) (p : Nat) :
    IR.tidy P p [] [] [] (N.prog p) = true ∨ makesOnly P p (N.prog p) = true := by
  simp only [Net.tidy, Bool.and_eq_true, List.all_eq_true, List.mem_range, Bool.or_eq_true] at h
  by_cases hp : p < N.progs.length
  · exact h.1 p hp
  · left; simp [Net.prog, List.getD, List.getElem?_eq_none (Nat.le_of_not_lt hp), IR.tidy]

/-- What a tidy program has done before it touches an ion with `x`: it holds the ion, and it knows
the bit a correction needs.  `held` and `heard` are from before the list `l`. -/
def Prepared (P : Site) (u : Nat) (held heard : List (Nat × Bool)) (l : List Act) (x : Ev) : Prop :=
  x.wires ≠ [] ∧
  (∀ w ∈ x.wires, P.of w = u ∧ ∀ e, w.pair? = some e → (e, true) ∈ held ∨ Act.receive e ∈ l) ∧
  (∀ e u' v, x ≠ .pair e u' v) ∧
  (∀ e v, x = .fixX e v → (e, false) ∈ heard ∨ Act.await e false ∈ l) ∧
  (∀ c e v, x = .fixZ c e v → (e, true) ∈ heard ∨ Act.await e true ∈ l)

theorem Prepared.cons {P : Site} {u : Nat} {held heard held' heard' : List (Nat × Bool)} {l : List Act} {x : Ev}
    (a : Act) (h : Prepared P u held' heard' l x)
    (c1 : ∀ e, (e, true) ∈ held' → (e, true) ∈ held ∨ Act.receive e = a)
    (c2 : ∀ e b, (e, b) ∈ heard' → (e, b) ∈ heard ∨ Act.await e b = a) :
    Prepared P u held heard (a :: l) x := by
  obtain ⟨h1, h2, h3, h4, h5⟩ := h
  refine ⟨h1, fun w hw => ⟨(h2 w hw).1, fun e he => ?_⟩, h3, fun e v he => ?_, fun c e v he => ?_⟩
  · rcases (h2 w hw).2 e he with q | q
    · exact (c1 e q).imp_right fun q => by simp [q]
    · exact .inr (List.mem_cons_of_mem _ q)
  · rcases h4 e v he with q | q
    · exact (c2 _ _ q).imp_right fun q => by simp [q]
    · exact .inr (List.mem_cons_of_mem _ q)
  · rcases h5 c e v he with q | q
    · exact (c2 _ _ q).imp_right fun q => by simp [q]
    · exact .inr (List.mem_cons_of_mem _ q)

theorem tidy_ion (P : Site) (u : Nat) (l r : List Act) (x : Ev) (held read heard : List (Nat × Bool))
    (h : tidy P u held read heard (l ++ .ion x :: r) = true) : Prepared P u held heard l x := by
  induction l generalizing held read heard with
  | nil =>
    simp only [List.nil_append, tidy, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true', decide_eq_true_eq] at h
    obtain ⟨⟨ne, ws⟩, m⟩ := h
    refine ⟨by simpa using ne, fun w hw => ⟨(ws w hw).1, fun e he => ?_⟩, ?_, ?_, ?_⟩
    · have := (ws w hw).2; rw [he] at this; simp at this; exact .inl this.1
    · rintro e u' v rfl; simp at m
    · rintro e v rfl; simp at m; exact .inl m.1
    · rintro c e v rfl; simp at m; exact .inl m.1
  | cons a l ih =>
    cases a with
    | make => simp [tidy] at h
    | receive e =>
      simp only [List.cons_append, tidy, Bool.and_eq_true] at h
      exact (ih _ _ _ h.2).cons _ (by grind) (by grind)
    | send e b to =>
      simp only [List.cons_append, tidy, Bool.and_eq_true] at h
      exact (ih _ _ _ h.2).cons _ (by grind) (by grind)
    | await e b =>
      simp only [List.cons_append, tidy] at h
      exact (ih _ _ _ h).cons _ (by grind) (by grind)
    | reset e p =>
      simp only [List.cons_append, tidy, Bool.and_eq_true] at h
      exact (ih _ _ _ h.2).cons _ (by grind) (by grind)
    | ion y =>
      simp only [List.cons_append, tidy, Bool.and_eq_true] at h
      have t := h.2
      cases y <;> simp only [Bool.and_eq_true] at t <;>
        first
        | exact (ih _ _ _ t).cons _ (by grind) (by grind)
        | exact (ih _ _ _ t.2).cons _ (by grind) (by grind)
        | simp at t

/-- The readout of the sharer's half of `e` (`false`), or of the receiver's (`true`). -/
def isRead (e : Nat) (b : Bool) (a : Act) : Prop := ∃ v, a = .ion (if b then .readB e v else .readA e v)

theorem tidy_send (P : Site) (u : Nat) (l r : List Act) (e : Nat) (b : Bool) (to : Nat)
    (held read heard : List (Nat × Bool)) (h : tidy P u held read heard (l ++ .send e b to :: r) = true) :
    (e, b) ∈ read ∨ ∃ a ∈ l, isRead e b a := by
  induction l generalizing held read heard with
  | nil => simp [tidy] at h; exact .inl h.1
  | cons a l ih =>
    have weaken : ∀ {held' read' heard' : List (Nat × Bool)},
        tidy P u held' read' heard' (l ++ .send e b to :: r) = true →
        ((e, b) ∈ read' → (e, b) ∈ read ∨ isRead e b a) →
        (e, b) ∈ read ∨ ∃ a' ∈ a :: l, isRead e b a' := fun t c => by
      rcases ih _ _ _ t with q | ⟨a', m, q⟩
      · exact (c q).imp_right fun q => ⟨a, by simp, q⟩
      · exact .inr ⟨a', List.mem_cons_of_mem _ m, q⟩
    cases a with
    | make => simp [tidy] at h
    | receive e' => simp only [List.cons_append, tidy, Bool.and_eq_true] at h; exact weaken h.2 .inl
    | send => simp only [List.cons_append, tidy, Bool.and_eq_true] at h; exact weaken h.2 .inl
    | await => simp only [List.cons_append, tidy] at h; exact weaken h .inl
    | reset => simp only [List.cons_append, tidy, Bool.and_eq_true] at h; exact weaken h.2 .inl
    | ion y =>
      simp only [List.cons_append, tidy, Bool.and_eq_true] at h
      have t := h.2
      cases y <;> simp only [Bool.and_eq_true] at t <;>
        first
        | exact weaken t .inl
        | exact weaken t.2 .inl
        | (refine weaken t ?_; intro q; simp only [List.mem_cons, Prod.mk.injEq] at q
           rcases q with ⟨rfl, rfl⟩ | q
           · exact .inr ⟨_, by simp; rfl⟩
           · exact .inl q)
        | simp at t

/-! ## In every run -/

theorem Run.split {N : Net} {t : List Step} (r : Run N t) {x : Step} (hx : x ∈ t) :
    ∃ l l', N.prog x.proc = l ++ x.act :: l' ∧ ∀ a ∈ l, (⟨x.proc, a⟩ : Step) ∈ t := by
  induction r with
  | nil => simp at hx
  | more t y _ next _ ih =>
    rcases List.mem_append.mp hx with h | h
    · obtain ⟨l, l', e, m⟩ := ih h
      exact ⟨l, l', e, fun a ha => List.mem_append_left _ (m a ha)⟩
    · simp at h; subst h
      obtain ⟨l', e⟩ := next
      exact ⟨own x.proc t, l', by rw [← e]; simp, fun a ha => List.mem_append_left _ (mem_own.mp ha)⟩

theorem makesOnly_make {P : Site} {p : Nat} {l : List Act} (h : makesOnly P p l = true) {a : Act} (ha : a ∈ l) :
    ∃ e u v k ps ls, a = .make e u v k ps ls ∧ P.link e = p ∧ P.src e = u ∧ P.dst e = v := by
  simp only [makesOnly, Bool.and_eq_true, List.all_eq_true] at h
  have := h.1 a ha
  cases a <;> simp at this
  exact ⟨_, _, _, _, _, _, rfl, this.1.1, this.1.2, this.2⟩

theorem tidy_make {P : Site} {u : Nat} {e u' v k : Nat} {ps ls : List Nat} (l l' : List Act)
    (held read heard : List (Nat × Bool)) :
    tidy P u held read heard (l ++ .make e u' v k ps ls :: l') = false := by
  induction l generalizing held read heard with
  | nil => simp [tidy]
  | cons a l ih =>
    cases a with
    | ion y => cases y <;> simp [tidy, ih]
    | _ => simp [tidy, ih]

section Every
variable {N : Net} {P : Site} {t : List Step}

theorem Run.prepared (ok : N.tidy P = true) (r : Run N t) {p : Nat} {x : Ev} (hx : (⟨p, .ion x⟩ : Step) ∈ t) :
    ∃ l, Prepared P p [] [] l x ∧ ∀ a ∈ l, (⟨p, a⟩ : Step) ∈ t := by
  obtain ⟨l, l', e, m⟩ := r.split hx
  simp only at e m
  refine ⟨l, ?_, m⟩
  rcases N.prog_tidy ok p with h | h
  · rw [e] at h; exact tidy_ion _ _ _ _ _ _ _ _ h
  · obtain ⟨_, _, _, _, _, _, q, _⟩ := makesOnly_make h (a := .ion x) (by rw [e]; simp)
    simp at q

theorem Run.made_at (ok : N.tidy P = true) (r : Run N t) {p e u v k : Nat} {ps ls : List Nat}
    (hx : (⟨p, .make e u v k ps ls⟩ : Step) ∈ t) :
    makesOnly P p (N.prog p) = true ∧ P.link e = p ∧ P.src e = u ∧ P.dst e = v := by
  obtain ⟨l, l', eq, _⟩ := r.split hx
  simp only at eq
  rcases N.prog_tidy ok p with h | h
  · rw [eq, tidy_make] at h; simp at h
  · obtain ⟨_, _, _, _, _, _, q, h1, h2, h3⟩ := makesOnly_make h (a := .make e u v k ps ls) (by rw [eq]; simp)
    simp only [Act.make.injEq] at q
    obtain ⟨rfl, rfl, rfl, _⟩ := q
    exact ⟨h, h1, h2, h3⟩

/-- An ion is used only after its pair was made and delivered. -/
theorem Run.arrived (ok : N.tidy P = true) (r : Run N t) {p : Nat} {x : Ev} (hx : (⟨p, .ion x⟩ : Step) ∈ t)
    {W : Wire} (hW : W ∈ x.wires) {e : Nat} (he : W.pair? = some e) : e ∈ (seen t).made := by
  obtain ⟨l, pre, m⟩ := r.prepared ok hx
  have := ((pre.2.1 W hW).2 e he).resolve_left (by simp)
  simpa [ready] using r.all_ready _ (m _ this)

/-- **No guessing.**  A correction is in a run only if the readout it depends on is. -/
theorem no_guessing (ok : N.tidy P = true) (r : Run N t) {p e v : Nat} :
    ((⟨p, .ion (.fixX e v)⟩ : Step) ∈ t → ∃ q u, (⟨q, .ion (.readA e u)⟩ : Step) ∈ t) ∧
    (∀ c, (⟨p, .ion (.fixZ c e v)⟩ : Step) ∈ t → ∃ q u, (⟨q, .ion (.readB e u)⟩ : Step) ∈ t) := by
  have told : ∀ b, (⟨p, .await e b⟩ : Step) ∈ t → ∃ q a, isRead e b a ∧ (⟨q, a⟩ : Step) ∈ t := by
    intro b hb
    have := r.all_ready _ hb
    simp only [ready, List.contains_eq_mem, decide_eq_true_eq] at this
    obtain ⟨y, hy, sent⟩ := mem_msgs.mp this
    obtain ⟨l, l', eq, m⟩ := r.split hy
    rw [sent] at eq
    refine ⟨y.proc, ?_⟩
    rcases N.prog_tidy ok y.proc with h | h
    · rw [eq] at h
      obtain ⟨a, ha, q⟩ := (tidy_send _ _ _ _ _ _ _ _ _ _ h).resolve_left (by simp)
      exact ⟨a, q, m a ha⟩
    · obtain ⟨_, _, _, _, _, _, q, _⟩ := makesOnly_make h (a := .send e b p) (by rw [eq]; simp)
      simp at q
  constructor
  · intro hx
    obtain ⟨l, pre, m⟩ := r.prepared ok hx
    obtain ⟨q, a, ⟨u, rfl⟩, ha⟩ := told false (m _ ((pre.2.2.2.1 e v rfl).resolve_left (by simp)))
    exact ⟨q, u, by simpa using ha⟩
  · intro c hx
    obtain ⟨l, pre, m⟩ := r.prepared ok hx
    obtain ⟨q, a, ⟨u, rfl⟩, ha⟩ := told true (m _ ((pre.2.2.2.2 c e v rfl).resolve_left (by simp)))
    exact ⟨q, u, by simpa using ha⟩

/-- Pair `e` keeps port `p` busy: it was made for that port, and the port is not emptied yet. -/
def Busy (t : List Step) (p e : Nat) : Prop :=
  ∃ q u v k ps ls, (⟨q, .make e u v k ps ls⟩ : Step) ∈ t ∧ p ∈ ps ∧ (e, p) ∉ (seen t).freed

theorem nodup_map_inj {α β : Type} {f : α → β} : ∀ {l : List α}, (l.map f).Nodup → ∀ a ∈ l, ∀ b ∈ l, f a = f b → a = b
  | [], _, a, ha, _, _, _ => by simp at ha
  | c :: l, h, a, ha, b, hb, e => by
    simp only [List.map_cons, List.nodup_cons, List.mem_map] at h
    rcases List.mem_cons.mp ha with ea | ha' <;> rcases List.mem_cons.mp hb with eb | hb'
    · rw [ea, eb]
    · subst ea; exact absurd ⟨b, hb', e.symm⟩ h.1
    · subst eb; exact absurd ⟨a, ha', e⟩ h.1
    · exact nodup_map_inj h.2 a ha' b hb' e

theorem Run.in_makes (r : Run N t) {q e u v k : Nat} {ps ls : List Nat} (h : (⟨q, .make e u v k ps ls⟩ : Step) ∈ t) :
    (⟨e, k, ps, ls⟩ : Make) ∈ N.makes := by
  obtain ⟨l, l', eq, _⟩ := r.split h
  simp only at eq
  unfold Net.makes
  rw [List.mem_filterMap]
  refine ⟨.make e u v k ps ls, ?_, rfl⟩
  have mem : Act.make e u v k ps ls ∈ N.prog q := by rw [eq]; simp
  unfold Net.prog at mem
  by_cases hq : q < N.progs.length
  · simp only [List.getD, List.getElem?_eq_getElem hq, Option.getD_some] at mem
    exact List.mem_flatten.mpr ⟨_, List.getElem_mem hq, mem⟩
  · simp [List.getD, List.getElem?_eq_none (Nat.le_of_not_lt hq)] at mem

/-- **One ion at a time.**  No loading port is ever kept by two pairs.  The proof is Lamport's: of
two requests the one with the later ticket waited for the other to leave. -/
theorem one_ion (ok : N.tidy P = true) (r : Run N t) {p e f : Nat} (he : Busy t p e) (hf : Busy t p f) : e = f := by
  obtain ⟨q, u, v, k, ps, ls, m, hp, stays⟩ := he
  obtain ⟨q', u', v', k', ps', ls', m', hp', stays'⟩ := hf
  have tickets : (N.makes.map Make.ticket).Nodup := by
    simp only [Net.tidy, Bool.and_eq_true, decide_eq_true_eq] at ok; exact ok.2
  have g := r.all_ready _ m
  have g' := r.all_ready _ m'
  simp only [ready, List.all_eq_true, Bool.or_eq_true, Bool.and_eq_true, decide_eq_true_eq,
    Bool.not_eq_true', List.contains_eq_mem, decide_eq_false_iff_not] at g g'
  rcases Nat.lt_trichotomy k k' with lt | eq | lt
  · have := ((g' _ (r.in_makes m)).resolve_left (by simp; omega)).1 p hp
    exact absurd (this.resolve_left (by simpa using hp')) stays
  · have := nodup_map_inj tickets _ (r.in_makes m) _ (r.in_makes m') eq
    simp only [Make.mk.injEq] at this; exact this.1
  · have := ((g _ (r.in_makes m')).resolve_left (by simp; omega)).1 p hp'
    exact absurd (this.resolve_left (by simpa using hp)) stays'

/-! ## The order of events on each ion does not depend on the run -/

def Site.maker (P : Site) (W : Wire) : Nat := match W.pair? with | some e => P.link e | none => 0

theorem on_more (W : Wire) (l : List Ev) (x : Ev) :
    at' Ev.wires W (l ++ [x]) = at' Ev.wires W l ++ if W ∈ x.wires then [x] else [] := by
  unfold at'; rw [List.filter_append]; congr 1; by_cases h : W ∈ x.wires <;> simp [h]

theorem events_more (t : List Step) (x : Step) : events (t ++ [x]) = events t ++ x.act.ev.toList := by
  unfold events; rw [List.filterMap_append]; congr 1

theorem by_wire (ok : N.tidy P = true) (r : Run N t) (W : Wire) :
    at' Ev.wires W (events t) = at' Ev.wires W ((own (P.maker W) t).filterMap Act.pairEv) ++
      at' Ev.wires W ((own (P.of W) t).filterMap Act.ionEv) := by
  induction r with
  | nil => simp [events, own, at']
  | more t x r next rd ih =>
    have r' := Run.more t x r next rd
    have mem : x ∈ t ++ [x] := by simp
    obtain ⟨p, a⟩ := x
    rw [events_more, own_more, own_more]
    cases a with
    | make e u v k ps ls =>
      obtain ⟨only, h1, h2, h3⟩ := r'.made_at ok mem
      simp only [Act.ev, Option.toList]
      rw [on_more, ih]
      by_cases hW : W ∈ (Ev.pair e u v).wires
      · have pe : W.pair? = some e := by
          have : W = .a e ∨ W = .b e := by simp [Ev.wires, Ev.sets, Ev.reads] at hW; grind
          rcases this with rfl | rfl <;> rfl
        have mk : P.maker W = p := by simp [Site.maker, pe, h1]
        have none : at' Ev.wires W ((own (P.of W) t).filterMap Act.ionEv) = [] := by
          apply List.filter_eq_nil_iff.mpr
          intro y hy
          simp only [decide_eq_true_eq]
          intro hyW
          obtain ⟨a, ha, hay⟩ := List.mem_filterMap.mp hy
          cases a <;> simp [Act.ionEv] at hay
          subst hay
          obtain ⟨z, hz, u', v', k', ps', ls', hz'⟩ := mem_made.mp (r.arrived ok (mem_own.mp ha) hyW pe)
          obtain ⟨q, b⟩ := z
          simp only at hz'; subst hz'
          have same := (r.made_at ok hz).2.1
          rw [h1] at same; subst same
          -- the link would make this pair twice
          simp only [makesOnly, Bool.and_eq_true, decide_eq_true_eq] at only
          obtain ⟨rest, eq⟩ := next
          have nd := only.2
          rw [← eq] at nd
          simp only [List.filterMap_append, List.map_append, List.append_assoc] at nd
          have := (List.nodup_append.mp nd).2.2 e (List.mem_map.mpr ⟨_, List.mem_filterMap.mpr ⟨_, mem_own.mpr hz, rfl⟩, rfl⟩)
            e (by simp [Act.asMake])
          exact this rfl
        rw [none]
        rw [mk]
        have none' : at' Ev.wires W ((own (P.of W) t ++ if p = P.of W then [Act.make e u v k ps ls] else []).filterMap
            Act.ionEv) = [] := by
          rw [List.filterMap_append]
          have : (if p = P.of W then [Act.make e u v k ps ls] else []).filterMap Act.ionEv = [] := by
            split <;> simp [Act.ionEv]
          rw [this, List.append_nil, none]
        rw [none']
        simp [hW, Act.pairEv, at', List.filter_append]
      · by_cases hp : p = P.of W <;> by_cases hq : p = P.maker W <;>
          simp [hW, hp, hq, Act.pairEv, Act.ionEv, at', List.filter_append]
    | ion y =>
      obtain ⟨l, pre, _⟩ := r'.prepared ok mem
      simp only [Act.ev, Option.toList]
      rw [on_more, ih]
      by_cases hW : W ∈ y.wires
      · have hp := (pre.2.1 W hW).1
        by_cases hq : p = P.maker W <;>
          simp [hW, hp, hq, Act.pairEv, Act.ionEv, at', List.filter_append]
      · by_cases hp : p = P.of W <;> by_cases hq : p = P.maker W <;>
          simp [hW, hp, hq, Act.pairEv, Act.ionEv, at', List.filter_append]
    | _ =>
      simp only [Act.ev, Option.toList, List.append_nil]
      rw [ih]
      by_cases hp : p = P.of W <;> by_cases hq : p = P.maker W <;> simp [hp, hq, Act.pairEv, Act.ionEv, at']

theorem wires_apart (M : Model R) (h : Hist) (a b : Ev) (far : ∀ W ∈ a.wires, W ∉ b.wires) (φ : (Wire → Bool) → R) :
    a.act M h (b.act M h φ) = b.act M h (a.act M h φ) := by
  apply events_commute
  simp only [Ev.wires, List.mem_append, _root_.not_or] at far
  simp only [Ev.free, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true', List.contains_eq_mem, decide_eq_false_iff_not]
  exact ⟨fun W hW => far W (.inl hW), fun W hW ha => (far W (.inr ha)).1 hW⟩

theorem Run.wired (ok : N.tidy P = true) (r : Run N t) : ∀ x ∈ events t, x.wires ≠ [] := by
  intro x hx
  obtain ⟨⟨p, a⟩, hy, e⟩ := List.mem_filterMap.mp hx
  cases a <;> simp [Act.ev] at e
  · subst e; simp [Ev.wires, Ev.sets]
  · subst e; obtain ⟨_, pre, _⟩ := r.prepared ok hy; exact pre.1

/-- **One result.**  Two runs that finish every program do the same to the ions. -/
theorem same_result (ok : N.tidy P = true) {w : List Step} (rw_ : Run N w) (cw : Complete N w) (rt : Run N t)
    (ct : Complete N t) (M : Model R) (h : Hist) (d : (Wire → Bool) → R) :
    runEv M h (events t) d = runEv M h (events w) d :=
  every_schedule (Ev.act M h) (fun e => e.wires ≠ []) Ev.wires (fun a b _ _ far s => wires_apart M h a b far s)
    (fun _ h => h) (events w) (events t) (rw_.wired ok) (rt.wired ok)
    (fun W => by rw [by_wire ok rt, by_wire ok rw_, ct, ct, cw, cw]) d

end Every

end QCCD.Distributed.IR
