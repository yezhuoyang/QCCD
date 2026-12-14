import Mathlib.Data.Finset.Card

/-! Assign simultaneous Bell requests to distinct lanes of one QCCD's eligible factory ports. -/
namespace QCCD.Distributed.RoundPorts

def colors (ports : List Nat) (lane : Nat → Nat) := (ports.map lane).dedup

private def portFor (ports : List Nat) (lane : Nat → Nat) (color : Nat) : Nat :=
  (ports.find? fun p ↦ lane p == color).getD 0

private theorem portFor_spec {ports : List Nat} {lane : Nat → Nat} {color : Nat}
    (found : color ∈ colors ports lane) :
    portFor ports lane color ∈ ports ∧ lane (portFor ports lane color) = color := by
  obtain ⟨p, hp, eq⟩ := List.mem_map.mp (List.mem_dedup.mp found)
  have existsPort : (ports.find? fun s ↦ lane s == color).isSome :=
    List.find?_isSome.mpr ⟨p, hp, beq_iff_eq.mpr eq⟩
  cases h : ports.find? (fun s ↦ lane s == color) with
  | none => simp [h] at existsPort
  | some s =>
    have hit := List.find?_some (p := fun s ↦ lane s == color) h
    simpa [portFor, h] using And.intro (List.mem_of_find?_eq_some h) (beq_iff_eq.mp hit)

def allocate (ports : List Nat) (lane : Nat → Nat) (demand : Nat) : List Nat :=
  ((colors ports lane).take demand).map (portFor ports lane)

def Serves (ports : List Nat) (lane : Nat → Nat) (demand : Nat) (slots : List Nat) : Prop :=
  slots.length = demand ∧ (∀ p ∈ slots, p ∈ ports) ∧ (slots.map lane).Nodup

/-- Every demand within the distinct-lane count gets one eligible port per request. -/
theorem allocate_serves (ports : List Nat) (lane : Nat → Nat) {demand : Nat}
    (fits : demand ≤ (colors ports lane).length) : Serves ports lane demand (allocate ports lane demand) := by
  let chosen := (colors ports lane).take demand
  have entry (k) (hk : k ∈ chosen) := portFor_spec (List.mem_of_mem_take hk)
  have recover : (allocate ports lane demand).map lane = chosen := by
    change (chosen.map (portFor ports lane)).map lane = chosen
    rw [List.map_map]
    exact (List.map_congr_left fun k hk ↦ (entry k hk).2).trans (List.map_id chosen)
  refine ⟨by simp [allocate, Nat.min_eq_left fits], ?_, ?_⟩
  · intro p hp
    obtain ⟨k, hk, rfl⟩ := List.mem_map.mp hp
    exact (entry k hk).1
  · rw [recover]
    exact (List.nodup_dedup _).sublist (List.take_sublist _ _)

/-- No allocation of these ports can serve more simultaneous requests using distinct lanes. -/
theorem feasible_iff (ports : List Nat) (lane : Nat → Nat) (demand : Nat) :
    (∃ slots, Serves ports lane demand slots) ↔ demand ≤ (colors ports lane).length := by
  constructor
  · rintro ⟨slots, size, within, distinct⟩
    have subset : (slots.map lane).toFinset ⊆ (colors ports lane).toFinset := by
      intro k hk
      obtain ⟨p, hp, rfl⟩ := List.mem_map.mp (List.mem_toFinset.mp hk)
      exact List.mem_toFinset.mpr (List.mem_dedup.mpr (List.mem_map.mpr ⟨p, within p hp, rfl⟩))
    simpa only [List.toFinset_card_of_nodup distinct,
      List.toFinset_card_of_nodup (List.nodup_dedup (ports.map lane)), List.length_map, size,
      colors] using Finset.card_le_card subset
  · exact fun fits ↦ ⟨_, allocate_serves _ _ fits⟩

end QCCD.Distributed.RoundPorts
