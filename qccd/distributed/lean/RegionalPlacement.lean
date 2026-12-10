import OpticalSynthesis

/-! Construct a capacity-respecting data placement from a packing of whole interaction groups. -/
namespace QCCD.Distributed.RegionalPlacement
open OpticalCut OpticalCutBinding OpticalSynthesis Circuit QCCD.OpenQASM

private theorem label_groups {bins : List Nat} {free : Nat → Nat} {gs : List (List Nat)}
    (unique : gs.flatten.Nodup) (packed : pack bins free (gs.map List.length)) :
    ∃ f : Nat → Nat, (∀ c, (gs.flatten.map f).count c ≤ free c) ∧
      ∀ g ∈ gs, ∀ a ∈ g, ∀ b ∈ g, f a = f b := by
  induction gs generalizing free with
  | nil => exact ⟨fun _ ↦ 0, by simp, by simp⟩
  | cons g gs ih =>
    obtain ⟨_,nd,apart⟩ := List.nodup_append.mp unique
    obtain ⟨c,_,hc⟩ := List.any_eq_true.mp packed
    obtain ⟨fit,rest⟩ := Bool.and_eq_true_iff.mp hc
    have fits := of_decide_eq_true fit
    obtain ⟨f,counts,mono⟩ := ih nd rest
    let chosen := fun x ↦ if x ∈ g then c else f x
    have head : g.map chosen = List.replicate g.length c :=
      List.map_eq_replicate_iff.mpr (fun _ hx ↦ if_pos hx)
    have tail (x) (hx : x ∈ gs.flatten) : chosen x = f x :=
      if_neg (fun h ↦ apart _ h _ hx rfl)
    refine ⟨chosen, ?_, ?_⟩
    · intro k
      have available := counts k
      simp only [List.flatten_cons,List.map_append,head,List.map_congr_left tail,
        List.count_append,List.count_replicate]
      by_cases eq : k = c
      · subst k; simp at available ⊢; omega
      · simpa [eq,Ne.symm eq] using available
    · intro group member a ha b hb
      rcases List.mem_cons.mp member with rfl | later
      · simp [chosen,ha,hb]
      · rw [tail _ (List.mem_flatten.mpr ⟨_,later,ha⟩), tail _ (List.mem_flatten.mpr ⟨_,later,hb⟩)]
        exact mono _ later _ ha _ hb

private theorem lift_seats (label : Nat → Nat) {wanted seats : List Nat}
    (fits : wanted.Subperm (seats.map label)) :
    ∃ hs : List Nat, hs.Subperm seats ∧ hs.map label = wanted := by
  induction wanted generalizing seats with
  | nil => exact ⟨[],List.nil_subperm,rfl⟩
  | cons c cs ih =>
    obtain ⟨m,mem,rfl⟩ := List.mem_map.mp (fits.subset List.mem_cons_self)
    have perm := List.perm_cons_erase mem
    have reordered := fits.trans (perm.map label).subperm
    obtain ⟨hs,space,same⟩ := ih ((List.subperm_cons _).mp reordered)
    exact ⟨m::hs, ((List.subperm_cons _).mpr space).trans perm.symm.subperm, by simp [same]⟩

/-- Packing the interaction groups into connected optical regions supplies an actual
data home per wire with no overbooking, including for disconnected and uneven machines. -/
theorem packed_homes {m : Machine} {width src bins} {groups : List (List Nat)} {label : Nat → Nat}
    (wires : groups.flatten.Perm (List.range width))
    (covers : ∀ a b, Normalized.Gate.cx a b ∈ src → ∃ g ∈ groups, a ∈ g ∧ b ∈ g)
    (connected : ∀ a ∈ seats m, ∀ b ∈ seats m, label a = label b →
      Relation.ReflTransGen (Hop m) a b)
    (packed : pack bins (fun c ↦ ((seats m).map label).count c) (groups.map List.length)) :
    ∃ hs : List Nat, hs.length = width ∧ hs.Subperm (seats m) ∧
      Connected m src (home {m with homes := hs}) := by
  obtain ⟨f,counts,mono⟩ := label_groups (wires.nodup_iff.mpr List.nodup_range) packed
  have fits : ((List.range width).map f).Subperm ((seats m).map label) := by
    apply List.subperm_iff_count.mpr
    intro c; rw [← (wires.map f).count_eq c]; exact counts c
  obtain ⟨hs,space,same⟩ := lift_seats label fits
  have len : hs.length = width := by simpa using congrArg List.length same
  refine ⟨hs,len,space,?_⟩
  intro a b use
  obtain ⟨g,hg,ha,hb⟩ := covers a b use
  have atWire (q) (hq : q ∈ g) :
      home {m with homes := hs} q ∈ seats m ∧ label (home {m with homes := hs} q) = f q := by
    have hi := List.mem_range.mp (wires.mem_iff.mp (List.mem_flatten.mpr ⟨g,hg,hq⟩))
    have index : q < hs.length := len ▸ hi
    refine ⟨space.subset (by simp [home,index]),?_⟩
    simpa [home,index,hi] using congrArg (fun xs : List Nat ↦ xs[q]?) same
  exact connected _ (atWire a ha).1 _ (atWire b hb).1
    ((atWire a ha).2.trans ((mono g hg a ha b hb).trans (atWire b hb).2.symm))

private theorem count_by_label {α : Type} (xs : List α) (size region : α → Nat) (c : Nat) :
    (xs.flatMap (fun x ↦ List.replicate (size x) (region x))).count c =
      demand c (xs.map fun x ↦ (region x,size x)) := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    by_cases same : region x = c <;> simp [same,List.count_replicate,demand,ih]

private theorem capacity_at {rows : List (Nat × Nat)} (unique : (rows.map Prod.snd).Nodup)
    {p} (member : p ∈ rows) :
    (rows.flatMap (fun x ↦ List.replicate x.1 x.2)).count p.2 = p.1 := by
  induction rows with
  | nil => contradiction
  | cons x xs ih =>
    obtain ⟨absent,tail⟩ := List.nodup_cons.mp unique
    rcases List.mem_cons.mp member with rfl | rest
    · have gone : p.2 ∉ xs.flatMap (fun (y : Nat × Nat) ↦ List.replicate y.1 y.2) := by
        rintro h
        obtain ⟨y,hy,atY⟩ := List.mem_flatMap.mp h
        exact absent (List.mem_map.mpr ⟨y,hy,(List.eq_of_mem_replicate atY).symm⟩)
      simp [List.count_eq_zero_of_not_mem gone]
    · have diff : x.2 ≠ p.2 := fun eq ↦ absent (List.mem_map.mpr ⟨p,rest,eq.symm⟩)
      simp [List.count_replicate,diff,ih tail rest]

theorem legal_seats {m : Machine} {hs : List Nat} (base : designOK {m with homes := []})
    (space : hs.Subperm (seats m)) : designOK {m with homes := hs} := by
  have indices (i) (hi : i ∈ hs) : i < m.capacity.length := by
    obtain ⟨p,mem,here⟩ := List.mem_flatMap.mp (space.subset hi)
    obtain rfl := List.eq_of_mem_replicate here
    simpa using List.snd_lt_of_mem_zipIdx mem
  have counts (p) (mem : p ∈ m.capacity.zipIdx) : hs.count p.2 ≤ p.1 := by
    have unique : (m.capacity.zipIdx.map Prod.snd).Nodup := by
      simpa [List.zipIdx_map_snd,← List.range_eq_range'] using
        (List.nodup_range (n := m.capacity.length))
    exact (List.subperm_iff_count.mp space p.2).trans_eq (capacity_at unique mem)
  simp only [designOK,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq] at base ⊢
  grind

/-- For every valid logical design and every bounded unitary circuit, packing its
interaction components into the actual optical components is equivalent to existence of
a legal placement and an exact four-sweep lowering, including any extra relay residents. -/
theorem packing_iff_exact {m : Machine} {width src} {groups : List (List Nat)} {label : Nat → Nat}
    (base : designOK {m with homes := []}) (bounds : ∀ g ∈ src, g.OperandsValid width)
    (closed : Closed m label)
    (connected : ∀ a ∈ seats m, ∀ b ∈ seats m, label a = label b →
      Relation.ReflTransGen (Hop m) a b)
    (blocks : ∀ g ∈ groups, blockOK (interactions src) g = true)
    (wires : groups.flatten.Perm (List.range width))
    (covers : ∀ a b, Normalized.Gate.cx a b ∈ src → ∃ g ∈ groups, a ∈ g ∧ b ∈ g)
    (divisor : Nat) :
    possible ((regions m label).map Prod.fst).eraseDups (fun c ↦ demand c (regions m label))
      (groups.map List.length) divisor = true ↔
      ∃ hs extra : List Nat, hs.length = width ∧ designOK {m with homes := hs ++ extra} ∧
        Exact {m with homes := hs ++ extra} src := by
  constructor
  · intro accepted
    have count (c) : ((seats m).map label).count c = demand c (regions m label) := by
      simpa [seats,regions,List.map_flatMap,Function.comp_def] using
        count_by_label m.capacity.zipIdx Prod.fst (label ∘ Prod.snd) c
    have packed := (Bool.and_eq_true_iff.mp accepted).2
    simp_rw [← count] at packed
    obtain ⟨hs,len,space,paths⟩ := packed_homes wires covers connected packed
    have valid := legal_seats base space
    obtain ⟨extra,ok,exact⟩ := (feasible_iff valid (by simpa [len] using bounds)).mp paths
    exact ⟨hs,extra,len,ok,exact⟩
  · rintro ⟨hs,extra,len,ok,out,route,_⟩
    by_contra! failed
    have excluded := no_placement closed blocks wires (Bool.eq_false_iff.mpr failed)
    exact no_routed_placement excluded _ ok (by simp [← len])
      (fun _ _ (edge : Adj _ _ _) ↦ edge.2) out route

end QCCD.Distributed.RegionalPlacement
