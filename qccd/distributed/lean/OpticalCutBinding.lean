import OpticalCut
import BridgeConnectivity

/-! Relate the optical placement obstruction to the actual certified four-sweep compiler. -/
namespace QCCD.Distributed.OpticalCutBinding

open Lean Circuit OpticalCut BridgePath BridgeConnectivity QCCD.OpenQASM

def home (m : Machine) (q : Nat) := m.homes[q]?.getD 0

private theorem residents {m : Machine} (ok : designOK m) :
    (∀ a ∈ m.homes, a < m.capacity.length) ∧
    (∀ p ∈ m.capacity.zipIdx, m.homes.count p.2 ≤ p.1) := by
  simp only [designOK,Bool.and_eq_true] at ok
  obtain ⟨a,b⟩ : m.homes.all (· < m.capacity.length) = true ∧
      m.capacity.zipIdx.all (fun (n,i) ↦ m.homes.count i ≤ n) = true := by tauto
  simpa only [List.all_eq_true,decide_eq_true_eq] using And.intro a b

private theorem occupied {m : Machine} {i : Nat} (ok : designOK m) (here : i ∈ m.homes) :
    0 < m.capacity[i]?.getD 0 := by
  have bound := (residents ok).1 i here
  have present : (m.capacity[i],i) ∈ m.capacity.zipIdx :=
    List.mk_mem_zipIdx_iff_getElem?.mpr (List.getElem?_eq_getElem bound)
  simpa [bound] using (List.count_pos_iff.mpr here).trans_le ((residents ok).2 _ present)

private theorem block_sublist {α β : Type} {f : α → List β} {xs : List α} {x : α}
    (mem : x ∈ xs) : (f x).Sublist (xs.flatMap f) := by
  induction xs with
  | nil => contradiction
  | cons y ys ih =>
    rcases List.mem_cons.mp mem with rfl | tail
    · exact (List.prefix_append _ _).sublist
    · exact (ih tail).trans (List.suffix_append _ _).sublist

/-- The existing QCCDCert design predicate supplies seats for all source data wires,
even when the compiled design appends additional relay residents. -/
theorem source_seats {m : Machine} {width} (ok : designOK m) (fits : width ≤ m.homes.length) :
    ((List.range width).map (home m)).Subperm (seats m) := by
  have allHomes : (List.range m.homes.length).map (home m) = m.homes := by
    apply List.ext_getElem
    · simp
    · intro i h₁ h₂; simp [home,h₂]
  have initial := ((List.range_sublist.mpr fits).map (home m)).subperm
  rw [allHomes] at initial
  apply initial.trans
  apply List.subperm_iff_count.mpr
  intro i
  by_cases mem : i ∈ m.homes
  · have bound := (residents ok).1 i mem
    have present : (m.capacity[i],i) ∈ m.capacity.zipIdx :=
      List.mk_mem_zipIdx_iff_getElem?.mpr (List.getElem?_eq_getElem bound)
    have sub := block_sublist (f := fun (p : Nat × Nat) ↦ List.replicate p.1 p.2) present
    have le := List.subperm_iff_count.mp sub.subperm i
    exact ((residents ok).2 _ present).trans (by simpa [seats] using le)
  · simp [List.count_eq_zero_of_not_mem mem]

private theorem neighbor_walk {m : Machine} (ok : designOK m) {q r}
    (edge : neighbor m (q,r) = true) : Relation.ReflTransGen (Hop m) (home m q) (home m r) := by
  cases hq : m.homes[q]? with
  | none => simp [neighbor,hq] at edge
  | some a =>
    cases hr : m.homes[r]? with
    | none => simp [neighbor,hq,hr] at edge
    | some b =>
      simp [neighbor,hq,hr] at edge
      simp [home,hq,hr]
      rcases edge with rfl | ⟨⟨linkOk,sa⟩,sb⟩
      · exact .refl
      · obtain ⟨l,found⟩ := Option.isSome_iff_exists.mp linkOk
        have hl : l ∈ m.links := List.mem_of_find?_eq_some found
        have dir := List.find?_some found
        simp only [Bool.or_eq_true,Bool.and_eq_true,beq_iff_eq] at dir
        have ca := occupied ok (List.mem_of_getElem? hq)
        have cb := occupied ok (List.mem_of_getElem? hr)
        apply Relation.ReflTransGen.single
        rcases dir with ⟨rfl,rfl⟩ | ⟨rfl,rfl⟩
        · exact ⟨l,hl,by simp [live,ca,cb,sa,sb],Or.inl rfl⟩
        · exact ⟨l,hl,by simp [live,ca,cb,sa,sb],Or.inr rfl⟩

private theorem itinerary {m : Machine} {c} (ms : List Nat)
    (steps : ∀ e ∈ edges c ms, Relation.ReflTransGen (Hop m) (home m e.1) (home m e.2)) :
    Relation.ReflTransGen (Hop m) (home m c) (home m (lastWire c ms)) := by
  induction ms generalizing c with
  | nil => exact .refl
  | cons a rest ih =>
    exact (steps _ List.mem_cons_self).trans (ih fun e he ↦ steps e (List.mem_cons_of_mem _ he))

/-- Every accepted relay lowering yields a module walk for each original CNOT. -/
theorem routed_connected {m : Machine} (ok : designOK m) {src out}
    {admit : Nat → Nat → Prop} (legal : ∀ a b, admit a b → neighbor m (a,b) = true)
    (r : Routed admit src out) :
    Connected m src (home m) := by
  induction r with
  | nil => intro a b h; contradiction
  | localGate _ ih =>
    intro a b h
    exact ih a b (by simpa using h)
  | @cnot c t ms src out _ adjacent _ _ ih =>
    intro a b h
    rcases List.mem_cons.mp h with eq | rest
    · cases eq
      cases ms with
      | nil => exact neighbor_walk ok (legal _ _ (adjacent _ List.mem_cons_self))
      | cons p ps =>
        have path := itinerary (m := m) (c := c) (p::ps) fun e he ↦
          neighbor_walk ok (legal _ _ (adjacent e (by simp [program,conjugate,he])))
        exact path.trans (neighbor_walk ok (legal _ _ (adjacent (lastWire p ps,t)
          (by simp [program,conjugate]))))
    · exact ih a b rest

theorem no_routed_placement {m : Machine} {width src}
    (excluded : ¬ ∃ f : Nat → Nat, ((List.range width).map f).Subperm (seats m) ∧ Connected m src f)
    (hs : List Nat) (ok : designOK {m with homes := hs}) (fits : width ≤ hs.length)
    {admit : Nat → Nat → Prop} (legal : ∀ a b, admit a b → neighbor {m with homes := hs} (a,b) = true)
    (out) : ¬ Routed admit src out :=
  fun r ↦ excluded ⟨home {m with homes := hs}, source_seats (m := {m with homes := hs}) ok fits,
    routed_connected (m := {m with homes := hs}) ok legal r⟩

/-- Appending any number of relay residents preserves the original endpoints of a cut. -/
theorem fixed_no_routed {m label src a b} (closed : Closed m label)
    (uses : Normalized.Gate.cx a b ∈ src) (ha : a < m.homes.length) (hb : b < m.homes.length)
    (apart : label (home m a) ≠ label (home m b)) (extra : List Nat)
    (ok : designOK {m with homes := m.homes ++ extra}) {admit : Nat → Nat → Prop}
    (legal : ∀ q r, admit q r → neighbor {m with homes := m.homes ++ extra} (q,r) = true)
    (out) : ¬ Routed admit src out := by
  intro lowering
  have route := routed_connected (m := {m with homes := m.homes ++ extra}) ok legal lowering a b uses
  have same := same_region (m := m) (label := label) closed route
  exact apart (by simpa only [home,List.getElem?_append_left ha,List.getElem?_append_left hb] using same)

def verifyFile (j : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let raw ← j.getObjVal? "machine"
  let fixed ← j.getObjValAs? Bool "fixedHomes"
  let m ← fromJson? (α := Machine) (if fixed then raw else raw.setObjVal! "homes" (toJson ([] : List Nat)))
  unless designOK m && (!fixed || m.homes.length == width) do throw "invalid placement or machine"
  let labels ← j.getObjValAs? (List Nat) "regions"
  unless labels.length == m.capacity.length do throw "missing module region"
  let label := fun (i : Nat) ↦ labels[i]?.getD i
  if closed : ∀ l ∈ m.links, live m l = true → label l.a = label l.b then
    if fixed then
      let (a,b) ← j.getObjValAs? (Nat × Nat) "interaction"
      if h : a < m.homes.length ∧ b < m.homes.length ∧ (a,b) ∈ interactions source.gates ∧
          label (home m a) ≠ label (home m b) then
        have _ := fixed_cut (home := home m) (label := label) closed
          (interaction_iff.mp h.2.2.1) h.2.2.2
        have _ := fixed_no_routed closed (interaction_iff.mp h.2.2.1) h.1 h.2.1 h.2.2.2
        return Json.mkObj [("theorem",toJson (toString ``fixed_cut)),("wires",toJson [a,b]),
          ("routingTheorem",toJson (toString ``fixed_no_routed)),
          ("modules",toJson [home m a,home m b]),("status","infeasible")]
      throw "the named source interaction does not cross the optical cut"
    let groups ← j.getObjValAs? (List (List Nat)) "groups"
    if h : (∀ g ∈ groups, blockOK (interactions source.gates) g = true) ∧
        groups.flatten.Perm (List.range width) then
      let capacities := regions m label
      let bins := (capacities.map Prod.fst).eraseDups
      let free := fun c ↦ demand c capacities
      let divisor ← j.getObjValAs? Nat "divisor"
      if reject : possible bins free (groups.map List.length) divisor = false then
        have excluded := no_placement closed h.1 h.2 reject
        have _ := @no_routed_placement m width source.gates excluded
        return Json.mkObj [("theorem",toJson (toString ``no_placement)),("status","infeasible"),
          ("routingTheorem",toJson (toString ``no_routed_placement)),
          ("groupSizes",toJson (groups.map List.length)),
          ("divisor",toJson divisor),("regionSeats",toJson (bins.map fun c ↦ (c,free c)))]
      throw "interaction groups fit in the declared optical regions"
    throw "groups must partition the input wires into connected blocks"
  throw "an available optical link crosses the proposed cut"

end QCCD.Distributed.OpticalCutBinding

open Lean QCCD.Distributed.OpticalCutBinding in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPTICAL_CUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
