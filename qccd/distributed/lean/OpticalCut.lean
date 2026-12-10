import EndpointSemantics
import Mathlib.Data.List.Perm.Subperm

/-! Refute fixed placements or all placements of a normalized circuit on an optical topology. -/
namespace QCCD.Distributed.OpticalCut

open Lean QCCD.OpenQASM Circuit

def live (m : Machine) (l : Link) : Bool :=
  [l.a,l.b].all fun a ↦ 0 < m.capacity[a]?.getD 0 && 0 < m.slots[a]?.getD 0

def Hop (m : Machine) (a b : Nat) : Prop :=
  ∃ l ∈ m.links, live m l ∧ ((a,b) = (l.a,l.b) ∨ (a,b) = (l.b,l.a))

def Connected (m : Machine) (src : List Normalized.Gate) (home : Nat → Nat) : Prop :=
  ∀ a b, .cx a b ∈ src → Relation.ReflTransGen (Hop m) (home a) (home b)

def Closed (m : Machine) (label : Nat → Nat) : Prop :=
  ∀ l ∈ m.links, live m l = true → label l.a = label l.b

theorem same_region {m label a b} (closed : Closed m label)
    (walk : Relation.ReflTransGen (Hop m) a b) : label a = label b := by
  induction walk with
  | refl => rfl
  | tail _ hop ih =>
    obtain ⟨l,hl,ok,dir⟩ := hop
    apply ih.trans
    rcases dir with eq | eq <;> cases eq
    · exact closed l hl ok
    · exact (closed l hl ok).symm

theorem fixed_cut {m label src home a b} (closed : Closed m label)
    (uses : Normalized.Gate.cx a b ∈ src) (apart : label (home a) ≠ label (home b)) :
    ¬ Connected m src home := fun routes ↦ apart (same_region closed (routes a b uses))

-- Each later member of a block must interact with a previously connected member.
def interactions (src : List Normalized.Gate) := src.filterMap fun
  | .u .. => none
  | .cx a b => some (a,b)

theorem interaction_iff {a b src} :
    (a,b) ∈ interactions src ↔ Normalized.Gate.cx a b ∈ src := by
  induction src with
  | nil => simp [interactions]
  | cons g gs ih =>
    cases g <;> simp [interactions] at ih ⊢ <;> simp only [ih]

def grows (edges : List (Nat × Nat)) (seen : List Nat) : List Nat → Bool
  | [] => true
  | q :: qs => (seen.any fun p ↦ decide ((q,p) ∈ edges ∨ (p,q) ∈ edges)) &&
      grows edges (q :: seen) qs

def blockOK (edges : List (Nat × Nat)) : List Nat → Bool
  | [] => false
  | q :: qs => grows edges [q] qs

private theorem grows_same {edges c} {f : Nat → Nat} (gate : ∀ a b, (a,b) ∈ edges → f a = f b)
    {seen rest} (h : grows edges seen rest) (prev : ∀ p ∈ seen, f p = c) :
    ∀ q ∈ rest, f q = c := by
  induction rest generalizing seen with
  | nil => simp
  | cons q qs ih =>
    obtain ⟨edge,tail⟩ := Bool.and_eq_true_iff.mp h
    obtain ⟨p,hp,adj⟩ := List.any_eq_true.mp edge
    have same : f q = c := by
      rcases of_decide_eq_true adj with a | b
      · exact (gate _ _ a).trans (prev _ hp)
      · exact (gate _ _ b).symm.trans (prev _ hp)
    simpa only [List.forall_mem_cons] using
      And.intro same (ih tail (by simpa only [List.forall_mem_cons] using And.intro same prev))

def demand (bin : Nat) : List (Nat × Nat) → Nat
  | [] => 0
  | (c,n) :: xs => (if c = bin then n else 0) + demand bin xs

-- Static components can share a region. Each block must fit wholly within its chosen region.
def pack (bins : List Nat) (free : Nat → Nat) : List Nat → Bool
  | [] => true
  | n :: ns => bins.any fun c ↦ decide (n ≤ free c) &&
      pack bins (fun k ↦ if k = c then free k - n else free k) ns

def units (sizes : List Nat) (k : Nat) := (sizes.map (· / k)).sum

def room (bins : List Nat) (free : Nat → Nat) (k : Nat) :=
  ∑ c ∈ bins.toFinset, free c / k

private theorem room_step {bins : List Nat} {free : Nat → Nat} {c n k : Nat}
    (hc : c ∈ bins) (hn : n ≤ free c) :
    n/k + room bins (fun i ↦ if i = c then free i - n else free i) k ≤ room bins free k := by
  have mem : c ∈ bins.toFinset := by simpa
  unfold room
  rw [← Finset.add_sum_erase _ _ mem, ← Finset.add_sum_erase bins.toFinset (fun i ↦ free i/k) mem]
  dsimp only
  have rest : (∑ i ∈ bins.toFinset.erase c, (if i = c then free i - n else free i)/k) =
      ∑ i ∈ bins.toFinset.erase c, free i/k :=
    Finset.sum_congr rfl fun i hi ↦ by rw [if_neg (Finset.mem_erase.mp hi).1]
  rw [rest, ← Nat.add_assoc]
  apply Nat.add_le_add_right
  simpa [Nat.add_sub_of_le hn] using Nat.add_div_le_add_div n (free c - n) k

theorem pack_bound {bins free sizes} (ok : pack bins free sizes) (k : Nat) :
    units sizes k ≤ room bins free k := by
  induction sizes generalizing free with
  | nil => simp [units]
  | cons n ns ih =>
    obtain ⟨c,hc,h⟩ := List.any_eq_true.mp ok
    obtain ⟨fits,tail⟩ := Bool.and_eq_true_iff.mp h
    exact (Nat.add_le_add_left (ih tail) (n/k)).trans (room_step hc (of_decide_eq_true fits))

def possible (bins : List Nat) (free : Nat → Nat) (sizes : List Nat) (k : Nat) :=
  decide (units sizes k ≤ room bins free k) && pack bins free sizes

private theorem pack_of_assignment {bins free xs}
    (allowed : ∀ p ∈ xs, p.1 ∈ bins) (fits : ∀ c, demand c xs ≤ free c) :
    pack bins free (xs.map Prod.snd) := by
  induction xs generalizing free with
  | nil => rfl
  | cons p ps ih =>
    obtain ⟨c,n⟩ := p
    have atC := fits c
    simp [demand] at atC
    apply List.any_eq_true.mpr
    refine ⟨c,allowed _ List.mem_cons_self,Bool.and_eq_true_iff.mpr ⟨decide_eq_true (by omega),?_⟩⟩
    apply ih (fun p hp ↦ allowed p (List.mem_cons_of_mem _ hp))
    intro k
    by_cases eq : k = c
    · subst k; simp; omega
    · simpa [demand,eq,Ne.symm eq] using fits k

def items (f : Nat → Nat) (groups : List (List Nat)) :=
  groups.map fun g ↦ (f g.head!, g.length)

private theorem copies {f : Nat → Nat} {c : Nat} {xs : List Nat}
    (mono : ∀ x ∈ xs, f x = c) : xs.map f = List.replicate xs.length c := by
  induction xs with
  | nil => rfl
  | cons p ps ih =>
    rw [List.map_cons,List.length_cons,List.replicate_succ,mono p List.mem_cons_self,
      ih (fun x hx ↦ mono x (List.mem_cons_of_mem _ hx))]

private theorem used_eq {src} {groups : List (List Nat)} {f : Nat → Nat}
    (blocks : ∀ g ∈ groups, blockOK src g = true)
    (gate : ∀ a b, (a,b) ∈ src → f a = f b) (bin : Nat) :
    demand bin (items f groups) = (groups.flatten.map f).count bin := by
  induction groups with
  | nil => simp [items,demand]
  | cons g gs ih =>
    have first := blocks g List.mem_cons_self
    have tail := ih (fun x hx ↦ blocks x (List.mem_cons_of_mem _ hx))
    cases g with
    | nil => contradiction
    | cons q qs =>
      have h := grows_same (c := f q) gate first (by simp)
      change (if f q = bin then qs.length + 1 else 0) + demand bin (items f gs) = _
      rw [tail]
      simp only [List.flatten_cons,List.map_append,List.count_append,List.map_cons,copies h]
      by_cases eq : f q = bin
      · simp [eq]
      · simp [List.count_replicate,eq]

def seats (m : Machine) := m.capacity.zipIdx.flatMap fun (n,i) ↦ List.replicate n i

def regions (m : Machine) (label : Nat → Nat) :=
  m.capacity.zipIdx.map fun (n,i) ↦ (label i,n)

private theorem seat_count (entries : List (Nat × Nat)) (label : Nat → Nat) (c : Nat) :
    ((entries.flatMap fun (n,i) ↦ List.replicate n i).map label).count c =
    demand c (entries.map fun (n,i) ↦ (label i,n)) := by
  induction entries with
  | nil => rfl
  | cons p ps ih =>
    obtain ⟨n,i⟩ := p
    by_cases eq : label i = c <;>
      simp [List.map_append,List.count_append,List.count_replicate,demand,eq,ih]

/-- Every capacity-respecting fixed-home assignment is a sub-permutation of the available
module seats. Rejecting the regional packing rules out every such assignment at once. -/
theorem no_placement {m label src width divisor} {groups : List (List Nat)} (closed : Closed m label)
    (blocks : ∀ g ∈ groups, blockOK (interactions src) g = true)
    (wires : groups.flatten.Perm (List.range width))
    (failed : possible ((regions m label).map Prod.fst).eraseDups (fun c ↦ demand c (regions m label))
      (groups.map List.length) divisor = false) :
    ¬ ∃ home : Nat → Nat, ((List.range width).map home).Subperm (seats m) ∧ Connected m src home := by
  rintro ⟨home,space,paths⟩
  let f := label ∘ home
  have demand_bound (c) : demand c (items f groups) ≤ demand c (regions m label) := by
    rw [regions, ← seat_count]
    rw [used_eq (f := f) blocks (fun a b e ↦
      same_region (label := label) closed (paths a b (interaction_iff.mp e)))]
    obtain ⟨l,perm,sub⟩ := space
    apply List.subperm_iff_count.mp _ c
    refine ⟨l.map label, ?_, sub.map label⟩
    exact (perm.map label).trans (by simpa [f,List.map_map] using (wires.map f).symm)
  have bins : ∀ p ∈ items f groups, p.1 ∈ ((regions m label).map Prod.fst).eraseDups := by
    intro p hp
    obtain ⟨g,hg,rfl⟩ := List.mem_map.mp hp
    have valid := blocks g hg
    cases g with
    | nil => contradiction
    | cons q qs =>
      have hq : q ∈ List.range width := wires.mem_iff.mp
        (List.mem_flatten.mpr ⟨_,hg,List.mem_cons_self⟩)
      have seated := space.subset (List.mem_map.mpr ⟨q,hq,rfl⟩)
      obtain ⟨⟨n,i⟩,hi,inBlock⟩ := List.mem_flatMap.mp seated
      have same : home q = i := (List.mem_replicate.mp inBlock).2
      simp only [List.mem_eraseDups,regions,List.map_map,List.mem_map]
      exact ⟨(n,i),hi,by simp [f,same]⟩
  have ok := pack_of_assignment bins demand_bound
  have good := Bool.and_eq_true_iff.mpr ⟨decide_eq_true (pack_bound ok divisor),ok⟩
  simpa [possible,items,List.map_map,Function.comp_def] using failed.symm.trans
    (show possible _ _ (groups.map List.length) divisor = true by
      simpa [possible,items,List.map_map,Function.comp_def] using good)

end QCCD.Distributed.OpticalCut
