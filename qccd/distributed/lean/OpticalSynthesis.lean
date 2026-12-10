import OpticalCutBinding

/-! Lift optical module paths to legal wire programs, allocating relay residents when needed. -/
namespace QCCD.Distributed.OpticalSynthesis

open Lean Circuit OpticalCut OpticalCutBinding BridgePath BridgeConnectivity QCCD.OpenQASM

/-- One spare wire suffices at each otherwise empty optical module. -/
def relays (m : Machine) :=
  (List.range m.capacity.length).filter fun i ↦
    i ∉ m.homes && 0 < m.capacity[i]?.getD 0 && 0 < m.slots[i]?.getD 0

def withRelays (m : Machine) := {m with homes := m.homes ++ relays m}

theorem design_with_relays {m : Machine} (ok : designOK m) : designOK (withRelays m) := by
  have indices : ∀ i ∈ relays m, i < m.capacity.length := by
    intro i hi
    exact List.mem_range.mp (List.mem_filter.mp hi).1
  have counts : ∀ p ∈ m.capacity.zipIdx, (m.homes ++ relays m).count p.2 ≤ p.1 := by
    intro ⟨cap,i⟩ mem
    have caps : m.capacity.zipIdx.all (fun (cap,i) ↦ m.homes.count i ≤ cap) = true := by
      simp only [designOK,Bool.and_eq_true] at ok
      tauto
    rw [List.count_append]
    by_cases relay : i ∈ relays m
    · obtain ⟨_, facts⟩ := List.mem_filter.mp relay
      simp only [Bool.and_eq_true,decide_eq_true_eq] at facts
      have hcap := List.mk_mem_zipIdx_iff_getElem?.mp mem
      have positive : 0 < cap := by simpa [hcap] using facts.1.2
      have unique : (relays m).Nodup := List.nodup_range.filter _
      have one := List.nodup_iff_count_le_one.mp unique i
      simpa [List.count_eq_zero_of_not_mem facts.1.1] using
        (show (relays m).count i ≤ cap from one.trans positive)
    · simpa [List.count_eq_zero_of_not_mem relay] using
        of_decide_eq_true (List.all_eq_true.mp caps _ mem)
  simp only [designOK, withRelays, Bool.and_eq_true, List.all_eq_true,
    List.mem_append, decide_eq_true_eq] at ok ⊢
  grind

def Adj (m : Machine) (q r : Nat) := Bridge.Valid m.homes.length (q,r) ∧ neighbor m (q,r)

private theorem wire_walk {m : Machine} {q r a b}
    (hq : m.homes[q]? = some a) (hr : m.homes[r]? = some b)
    (step : a = b ∨ Hop m a b) : Relation.ReflTransGen (Adj m) q r := by
  by_cases same : q = r
  · subst r; exact .refl
  apply Relation.ReflTransGen.single
  refine ⟨⟨(List.getElem?_eq_some_iff.mp hq).choose, (List.getElem?_eq_some_iff.mp hr).choose,
    same⟩,?_⟩
  rcases step with rfl | ⟨l,mem,enabled,dir⟩
  · simp [neighbor,hq,hr]
  have found : (link m a b).isSome := by
    apply List.find?_isSome.mpr
    exact ⟨l,mem,by rcases dir with eq | eq <;> cases eq <;> simp⟩
  rcases dir with eq | eq <;> cases eq <;>
    simp [live] at enabled <;> simp [neighbor,hq,hr,found,enabled]

private theorem occupied_after {m : Machine} {a b} (hop : Hop m a b) :
    a ∈ (withRelays m).homes := by
  obtain ⟨l,mem,enabled,dir⟩ := hop
  have atA : 0 < m.capacity[a]?.getD 0 ∧ 0 < m.slots[a]?.getD 0 := by
    simp [live] at enabled
    rcases dir with eq | eq <;> cases eq <;> tauto
  by_cases already : a ∈ m.homes
  · simp [withRelays,already]
  have bound : a < m.capacity.length := by
    by_contra! h
    simp [List.getElem?_eq_none h] at atA
  exact List.mem_append_right _ (List.mem_filter.mpr
    ⟨List.mem_range.mpr bound, by simp [already,atA]⟩)

private theorem lift_walk {m : Machine} {a b}
    (walk : Relation.ReflTransGen (Hop m) a b) {q r}
    (hq : (withRelays m).homes[q]? = some a) (hr : (withRelays m).homes[r]? = some b) :
    Relation.ReflTransGen (Adj (withRelays m)) q r := by
  induction walk generalizing r with
  | refl => exact wire_walk hq hr (.inl rfl)
  | tail _ hop ih =>
    have rep := List.getElem?_idxOf (occupied_after hop)
    exact (ih rep).trans (wire_walk rep hr (.inr hop))

def Exact (m : Machine) (src : List Normalized.Gate) : Prop :=
  ∃ out, Routed (Adj m) src out ∧ (∀ g ∈ out, BridgeConnectivity.Allowed m.homes.length (Adj m) g) ∧
    Bridge.Same m.homes.length src out

/-- The concrete list of spare residents suffices for the entire source circuit. -/
theorem synthesize_on_pool {m : Machine} {src : List Normalized.Gate}
    (bounds : ∀ g ∈ src, g.OperandsValid m.homes.length) (connected : Connected m src (home m)) :
    Exact (withRelays m) src := by
  apply verified_synthesis _ (Adj (withRelays m)) _ (fun _ _ h ↦ h.1)
  · intro g hg
    have valid := bounds g hg
    cases g <;> simp_all [Normalized.Gate.OperandsValid,withRelays] <;> omega
  · intro c t gate
    obtain ⟨hc,ht,_⟩ := bounds (.cx c t) gate
    apply lift_walk (connected c t gate)
    · simp [withRelays,home,List.getElem?_append_left hc,hc]
    · simp [withRelays,home,List.getElem?_append_left ht,ht]

/-- Optical reachability at the supplied data homes is necessary and sufficient for
an exact logical relay program on a capacity-respecting extension of those homes. -/
theorem feasible_iff {m : Machine} {src : List Normalized.Gate} (ok : designOK m)
    (bounds : ∀ g ∈ src, g.OperandsValid m.homes.length) :
    Connected m src (home m) ↔
      ∃ extra, designOK {m with homes := m.homes ++ extra} ∧
        Exact {m with homes := m.homes ++ extra} src := by
  constructor
  · exact fun paths ↦ ⟨relays m, design_with_relays ok, synthesize_on_pool bounds paths⟩
  · rintro ⟨extra,valid,out,route,_⟩ c t gate
    obtain ⟨hc,ht,_⟩ := bounds (.cx c t) gate
    have walk := routed_connected valid (fun _ _ h ↦ h.2) route c t gate
    simpa only [home,List.getElem?_append_left hc,List.getElem?_append_left ht] using walk

structure ForestRow where
  root : Nat
  parent : Nat
  depth : Nat
  edge : Nat
  deriving FromJson, Inhabited

/-- A non-root module points along an enabled optical edge to a shallower member
of the same tree. The witness refers to the machine's actual link by index. -/
def rowOK (m : Machine) (forest : Array ForestRow) (i : Nat) : Bool :=
  let row := forest[i]!
  i == row.root || match forest[row.parent]?, m.links.toArray[row.edge]? with
    | some parent, some l => parent.root == row.root && parent.depth < row.depth && live m l &&
        ((l.a == i && l.b == row.parent) || (l.b == i && l.a == row.parent))
    | _, _ => false

theorem reaches_root {m forest} (checked : ∀ i ∈ List.range forest.size, rowOK m forest i)
    (i : Nat) (hi : i < forest.size) :
    Relation.ReflTransGen (Hop m) i forest[i]!.root := by
  by_cases root : i = forest[i]!.root
  · rw [← root]
  have step := checked i (List.mem_range.mpr hi)
  cases got : forest[forest[i]!.parent]? with
  | none => simp [rowOK,root,got] at step
  | some p =>
    cases found : m.links.toArray[forest[i]!.edge]? with
    | none => simp [rowOK,root,got,found] at step
    | some l =>
      simp only [rowOK,beq_eq_false_iff_ne.mpr root,Bool.false_or,got,found,Bool.and_eq_true,
        Bool.or_eq_true,beq_iff_eq,decide_eq_true_eq] at step
      obtain ⟨⟨⟨same,lower⟩,enabled⟩,dir⟩ := step
      obtain ⟨hp,eq⟩ := Array.getElem?_eq_some_iff.mp got
      have parent : forest[forest[i]!.parent]! = p := by simpa [getElem!_pos, hp] using eq
      have mem : l ∈ m.links := List.mem_of_getElem? (by simpa using found)
      have hop : Hop m i forest[i]!.parent :=
        ⟨l,mem,enabled,by rcases dir with ⟨a,b⟩ | ⟨a,b⟩ <;> simp [a,b]⟩
      rw [← same, ← parent]
      exact (reaches_root checked _ hp).head hop
termination_by forest[i]!.depth
decreasing_by simpa [parent] using lower

theorem hop_symm (m : Machine) : Symmetric (Hop m) := by
  rintro a b ⟨l,mem,enabled,dir⟩
  exact ⟨l,mem,enabled,by rcases dir with eq | eq <;> cases eq <;> simp⟩

end QCCD.Distributed.OpticalSynthesis
