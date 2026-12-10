import Mathlib.Data.Finset.Card

namespace QCCD.Distributed.FactoryPortCapacity

variable {Site Lane : Type} [DecidableEq Site] [DecidableEq Lane]

/-- Each installed port uses one starting site. Each resident needs its own remaining seat. -/
def Fits (ports seats : Finset Site) (residents : Nat) (used : Finset Site) : Prop :=
  used ⊆ ports ∧ residents ≤ (seats \ used).card

def portBound (ports seats : Finset Site) (residents : Nat) :=
  min ports.card ((ports \ seats).card + (seats.card - residents))

def laneBound (ports seats : Finset Site) (residents : Nat) (lane : Site → Lane) :=
  min (ports.image lane).card (((ports \ seats).image lane).card + (seats.card - residents))

/-- One resident placement can coexist with every subset of the certified factory ports. -/
theorem resident_placement {ports seats chosen : Finset Site} {n : Nat}
    (safe : Fits ports seats n chosen) :
    ∃ data ⊆ seats, data.card = n ∧ ∀ work ⊆ chosen, Disjoint data work := by
  obtain ⟨data,subset,size⟩ := Finset.exists_subset_card_eq safe.2
  refine ⟨data,subset.trans Finset.sdiff_subset,size,fun work within ↦ ?_⟩
  apply Finset.disjoint_left.mpr
  intro x hd hw
  exact (Finset.mem_sdiff.mp (subset hd)).2 (within hw)

/-- Both bounds hold simultaneously for every competing output configuration, including
configurations that move all resident ions to different seats. -/
theorem bounds {ports seats used : Finset Site} {n : Nat} (lane : Site → Lane)
    (fits : Fits ports seats n used) :
    used.card ≤ portBound ports seats n ∧ (used.image lane).card ≤ laneBound ports seats n lane := by
  obtain ⟨subset, room⟩ := fits
  have budget : (used ∩ seats).card ≤ seats.card - n := by
    have h := Finset.card_sdiff_add_card_inter seats used
    rw [Finset.inter_comm] at h
    omega
  have outside : used \ seats ⊆ ports \ seats := fun x hx ↦ by
    obtain ⟨mem,free⟩ := Finset.mem_sdiff.mp hx
    exact Finset.mem_sdiff.mpr ⟨subset mem,free⟩
  have cover : used.image lane ⊆
      (ports \ seats).image lane ∪ (used ∩ seats).image lane := by
    intro l hl
    obtain ⟨x,hx,rfl⟩ := Finset.mem_image.mp hl
    by_cases h : x ∈ seats
    · exact Finset.mem_union_right _ (Finset.mem_image_of_mem _ (Finset.mem_inter.mpr ⟨hx,h⟩))
    · exact Finset.mem_union_left _ (Finset.mem_image_of_mem _ (outside (Finset.mem_sdiff.mpr ⟨hx,h⟩)))
  constructor
  · apply le_min (Finset.card_le_card subset)
    have h := Finset.card_sdiff_add_card_inter used seats
    have le := Finset.card_le_card outside
    omega
  · apply le_min (Finset.card_le_card (Finset.image_subset_image subset))
    exact (Finset.card_le_card cover).trans <| (Finset.card_union_le _ _).trans <|
      Nat.add_le_add_left (Finset.card_image_le.trans budget) _

/-- A feasible layout attaining both hardware bounds is optimal for both objectives. -/
theorem optimal {ports seats chosen : Finset Site} {n : Nat} (lane : Site → Lane)
    (safe : Fits ports seats n chosen) (portsHit : chosen.card = portBound ports seats n)
    (lanesHit : (chosen.image lane).card = laneBound ports seats n lane) :
    Fits ports seats n chosen ∧ ∀ other, Fits ports seats n other →
      other.card ≤ chosen.card ∧ (other.image lane).card ≤ (chosen.image lane).card := by
  refine ⟨safe, fun other fits ↦ ?_⟩
  rw [portsHit,lanesHit]
  exact bounds lane fits

end QCCD.Distributed.FactoryPortCapacity
