import FactoryPortCapacity

namespace QCCD.Distributed.FactoryPortCapacity

variable {Site Lane : Type} [DecidableEq Site] [DecidableEq Lane]

private def firstPorts (order : List Site) (pool : Finset Site) (limit : Nat) :=
  ((order.filter (· ∈ pool)).take limit).toFinset

private theorem first_spec {order : List Site} (distinct : order.Nodup) {pool : Finset Site}
    (installed : pool ⊆ order.toFinset) (limit : Nat) :
    firstPorts order pool limit ⊆ pool ∧
      (firstPorts order pool limit).card = min limit pool.card := by
  let xs := order.filter (· ∈ pool)
  have eq : xs.toFinset = pool := by
    ext x
    simp only [xs,List.mem_toFinset,List.mem_filter,decide_eq_true_eq]
    exact ⟨And.right,fun h ↦ ⟨List.mem_toFinset.mp (installed h),h⟩⟩
  have nd : xs.Nodup := distinct.filter _
  constructor
  · intro x hx
    exact (List.mem_filter.mp (List.mem_of_mem_take (List.mem_toFinset.mp hx))).2 |> of_decide_eq_true
  · change ((xs.take limit).toFinset).card = _
    rw [List.toFinset_card_of_nodup nd.take,List.length_take,← eq,List.toFinset_card_of_nodup nd]

private def firstOnLane (order : List Site) (lane : Site → Lane) (l : Lane)
    (available : l ∈ order.toFinset.image lane) : {x // x ∈ order ∧ lane x = l} := by
  let xs := order.filter fun x ↦ lane x == l
  have ne : xs ≠ [] := by
    obtain ⟨x,hx,eq⟩ := Finset.mem_image.mp available
    have mem : x ∈ xs := List.mem_filter.mpr ⟨List.mem_toFinset.mp hx,beq_iff_eq.mpr eq⟩
    intro empty
    simp [empty] at mem
  exact ⟨xs.head ne, (List.mem_filter.mp (List.head_mem ne)).1,
    beq_iff_eq.mp (List.mem_filter.mp (List.head_mem ne)).2⟩

/-- Allocate resident-compatible ports in declared order. Prefer a representative of each
previously uncovered lane, then fill spare seats in declared port order. -/
def allocate (order : List Site) (seats : Finset Site) (n : Nat) (lane : Site → Lane)
    (distinct : order.Nodup) (room : n ≤ seats.card) :
    {chosen : Finset Site // Fits order.toFinset seats n chosen ∧
      chosen.card = portBound order.toFinset seats n ∧
      (chosen.image lane).card = laneBound order.toFinset seats n lane} := by
  let ports := order.toFinset
  let free := ports \ seats
  let shared := ports ∩ seats
  let covered := free.image lane
  let extra := ports.image lane \ covered
  let budget := seats.card - n
  let pick (l : {x // x ∈ extra}) := firstOnLane order lane l (Finset.mem_sdiff.mp l.property).1
  let pool := extra.attach.image fun l ↦ (pick l).val
  let reps := firstPorts order pool budget
  let fill := reps ∪ firstPorts order (shared \ reps) (budget - reps.card)
  let chosen := free ∪ fill
  refine ⟨chosen,?_⟩
  have inside : pool ⊆ shared := by
    intro x hx
    obtain ⟨l,_,rfl⟩ := Finset.mem_image.mp hx
    have mem := List.mem_toFinset.mpr (pick l).property.1
    refine Finset.mem_inter.mpr ⟨mem,?_⟩
    by_contra out
    exact (Finset.mem_sdiff.mp l.property).2 ((pick l).property.2 ▸
      Finset.mem_image_of_mem lane (Finset.mem_sdiff.mpr ⟨mem,out⟩))
  have colors : pool.image lane = extra := by
    ext l
    constructor
    · intro h
      obtain ⟨x,hx,rfl⟩ := Finset.mem_image.mp h
      obtain ⟨k,_,rfl⟩ := Finset.mem_image.mp hx
      rw [(pick k).property.2]
      exact k.property
    · intro hl
      let k : {x // x ∈ extra} := ⟨l,hl⟩
      exact Finset.mem_image.mpr ⟨(pick k).val,Finset.mem_image_of_mem _ (extra.mem_attach k),
        (pick k).property.2⟩
  have inj : Set.InjOn lane pool := by
    intro x hx y hy eq
    obtain ⟨a,_,rfl⟩ := Finset.mem_image.mp hx
    obtain ⟨b,_,rfl⟩ := Finset.mem_image.mp hy
    have he : a = b := Subtype.ext ((pick a).property.2.symm.trans (eq.trans (pick b).property.2))
    rw [he]
  obtain ⟨repsPool,repsSize⟩ := first_spec distinct (inside.trans Finset.inter_subset_left) budget
  have repsShared : reps ⊆ shared := repsPool.trans inside
  have poolSize : pool.card = extra.card := by rw [← colors,Finset.card_image_of_injOn inj]
  have rs : reps.card = min budget extra.card := repsSize.trans (congrArg _ poolSize)
  obtain ⟨restIn,restSize⟩ := first_spec distinct
    (show shared \ reps ⊆ ports from Finset.sdiff_subset.trans Finset.inter_subset_left)
    (budget - reps.card)
  have within : fill ⊆ shared := Finset.union_subset repsShared (restIn.trans Finset.sdiff_subset)
  have fs : fill.card = min budget shared.card := by
    have disj := (Finset.disjoint_sdiff (s := reps) (t := shared)).mono_right restIn
    change (reps ∪ _).card = _
    rw [Finset.card_union_of_disjoint disj,restSize]
    have h := Finset.card_sdiff_add_card_eq_card repsShared
    omega
  have chosenPorts : chosen ⊆ ports :=
    Finset.union_subset Finset.sdiff_subset (within.trans Finset.inter_subset_left)
  have sharedSeats : fill ⊆ seats := within.trans Finset.inter_subset_right
  have overlap : seats ∩ chosen = fill := by
    ext x
    simp only [chosen,free,Finset.mem_inter,Finset.mem_union,Finset.mem_sdiff]
    exact ⟨fun ⟨hs,h⟩ ↦ h.elim (fun h ↦ False.elim (h.2 hs)) id,fun h ↦ ⟨sharedSeats h,Or.inr h⟩⟩
  have safe : Fits ports seats n chosen := by
    refine ⟨chosenPorts,?_⟩
    have h := Finset.card_sdiff_add_card_inter seats chosen
    rw [overlap,fs] at h
    dsimp [budget] at h
    omega
  have separate : Disjoint free fill := Finset.disjoint_left.mpr
    fun _ h hf ↦ (Finset.mem_sdiff.mp h).2 (sharedSeats hf)
  refine ⟨safe,?_,le_antisymm (bounds lane safe).2 ?_⟩
  · change (free ∪ fill).card = _
    rw [Finset.card_union_of_disjoint separate,fs]
    have h := Finset.card_sdiff_add_card_inter ports seats
    change free.card + shared.card = ports.card at h
    change free.card + min budget shared.card = min ports.card (free.card + budget)
    omega
  · have present : covered ∪ reps.image lane ⊆ chosen.image lane :=
      Finset.union_subset (Finset.image_subset_image Finset.subset_union_left)
        (Finset.image_subset_image (Finset.subset_union_left.trans Finset.subset_union_right))
    have newColors : reps.image lane ⊆ extra := colors ▸ Finset.image_subset_image repsPool
    have different : Disjoint covered (reps.image lane) := Finset.disjoint_left.mpr
      fun _ h hy ↦ (Finset.mem_sdiff.mp (newColors hy)).2 h
    have lower := Finset.card_le_card present
    rw [Finset.card_union_of_disjoint different,Finset.card_image_of_injOn (inj.mono repsPool),rs] at lower
    have h := Finset.card_sdiff_add_card_eq_card
      (show covered ⊆ ports.image lane from Finset.image_subset_image Finset.sdiff_subset)
    change extra.card + covered.card = (ports.image lane).card at h
    change min (ports.image lane).card (covered.card + budget) ≤ _
    omega

end QCCD.Distributed.FactoryPortCapacity
