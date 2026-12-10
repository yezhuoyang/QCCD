import OpticalCutBinding

/-! Direct-link placement of a parsed circuit on heterogeneous QCCD modules. -/
namespace QCCD.Distributed.DirectPlacement

open Lean Circuit BridgePath OpticalCut

abbrev Edges := List (Nat × Nat)

def valid (m : Machine) (es : Edges) (hs : List Nat) : Bool :=
  designOK {m with homes := hs} && es.all (neighbor {m with homes := hs})

/-- A partial placement can only reject edges whose two homes are already fixed. -/
def partialOK (m : Machine) (es : Edges) (hs : List Nat) : Bool :=
  designOK {m with homes := hs} && es.all fun e ↦
    decide (hs.length ≤ e.1 ∨ hs.length ≤ e.2) || neighbor {m with homes := hs} e

private theorem design_prefix {m : Machine} {hs tail : List Nat}
    (ok : designOK {m with homes := hs ++ tail} = true) : designOK {m with homes := hs} = true := by
  simp only [designOK, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq,
    List.mem_append, List.count_append] at ok ⊢
  have caps : ∀ p ∈ m.capacity.zipIdx, hs.count p.2 + tail.count p.2 ≤ p.1 := by tauto
  have smaller : ∀ p ∈ m.capacity.zipIdx, hs.count p.2 ≤ p.1 :=
    fun p hp ↦ (Nat.le_add_right _ _).trans (caps p hp)
  aesop

private theorem partial_of_valid {m es hs tail}
    (full : valid m es (hs ++ tail) = true) : partialOK m es hs = true := by
  obtain ⟨ok, adj⟩ := Bool.and_eq_true_iff.mp full
  apply Bool.and_eq_true_iff.mpr
  refine ⟨design_prefix ok, List.all_eq_true.mpr ?_⟩
  intro e he
  by_cases later : hs.length ≤ e.1 ∨ hs.length ≤ e.2
  · simp [later]
  · obtain ⟨a,b⟩ : e.1 < hs.length ∧ e.2 < hs.length := by omega
    simpa [later,neighbor,List.getElem?_append_left a,List.getElem?_append_left b,link] using
      List.all_eq_true.mp adj e he

/-- Depth-first search, pruning full modules and impossible partial interactions. -/
def search (m : Machine) (es : Edges) (hs : List Nat) : Nat → Bool
  | 0 => valid m es hs
  | n+1 => partialOK m es hs && (List.range m.capacity.length).any fun a ↦ search m es (hs ++ [a]) n

theorem search_iff (m : Machine) (es : Edges) (hs : List Nat) (n : Nat) :
    search m es hs n = true ↔ ∃ tail, tail.length = n ∧ valid m es (hs ++ tail) = true := by
  induction n generalizing hs with
  | zero => simp [search]
  | succ n ih =>
    constructor
    · intro yes
      obtain ⟨a,_,next⟩ := List.any_eq_true.mp (Bool.and_eq_true_iff.mp yes).2
      obtain ⟨tail,len,ok⟩ := (ih (hs ++ [a])).mp next
      exact ⟨a::tail,by simp [len],by simpa [List.append_assoc] using ok⟩
    · rintro ⟨tail,len,ok⟩
      cases tail with
      | nil => simp at len
      | cons a rest =>
        have bounded : ∀ k ∈ hs ++ a :: rest, k < m.capacity.length := by
          have h := (Bool.and_eq_true_iff.mp ok).1
          simp only [designOK,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq] at h
          tauto
        apply Bool.and_eq_true_iff.mpr
        refine ⟨partial_of_valid ok,List.any_eq_true.mpr ⟨a,List.mem_range.mpr (bounded a (by simp)),?_⟩⟩
        exact (ih _).mpr ⟨rest,by simpa using len,by simpa [List.append_assoc] using ok⟩

theorem no_direct_placement {m es width} (no : search m es [] width = false) :
    ∀ hs, hs.length = width → valid m es hs = false := by
  intro hs len
  cases v : valid m es hs with
  | false => rfl
  | true =>
    have yes := (search_iff m es [] width).mpr ⟨hs,len,by simpa using v⟩
    simp_all

private theorem job_neighbor {m j i q r} (ok : jobOK m j i = true)
    (wires : j.gate.wires = [q,r]) : neighbor m (q,r) = true := by
  have ret (b : Bool) : (pure b : Id Bool) = b := rfl
  simp [jobOK,wires,Id.run,ret] at ok
  split_ifs at ok <;> try contradiction
  all_goals
    have hq : q < m.homes.length := by aesop
    have hr : r < m.homes.length := by aesop
    simp [neighbor,hq,hr]
    cases h : j.prep <;> simp_all <;> omega


def represents (es : Edges) (src : List Circuit.Gate) : Prop :=
  ∀ e ∈ es, ∃ g ∈ src, g.wires = [e.1,e.2]

theorem accepted_valid {m src jobs es} (admit : accept m src jobs = true)
    (covered : represents es src) : valid m es m.homes = true := by
  obtain ⟨design,same,checks,_,_⟩ := accepted admit
  refine Bool.and_eq_true_iff.mpr ⟨design,List.all_eq_true.mpr ?_⟩
  intro e he
  obtain ⟨g,hg,wires⟩ := covered e he
  rw [← same] at hg
  obtain ⟨j,hj,rfl⟩ := List.mem_map.mp hg
  obtain ⟨i,hi,eqn⟩ := List.getElem_of_mem hj
  have row : (j,i) ∈ jobs.zipIdx := List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [hi,eqn])
  exact job_neighbor (List.all_eq_true.mp checks _ row) wires

theorem fixed_no_schedule {m es} (reject : valid m es m.homes = false)
    {src} (covered : represents es src) (jobs) : accept m src jobs = false := by
  cases h : accept m src jobs with
  | false => rfl
  | true => simp_all [accepted_valid h covered]

theorem free_no_schedule {m es width} (reject : search m es [] width = false)
    (hs : List Nat) (len : hs.length = width) {src} (covered : represents es src) (jobs) :
    accept {m with homes := hs} src jobs = false :=
  fixed_no_schedule (m := {m with homes := hs}) (no_direct_placement reject hs len) covered jobs

def verifyFile (j : Json) : Except String Json := do
  let raw ← j.getObjVal? "machine"
  if let .ok mode := raw.getObjVal? "routing" then
    unless mode == Json.str "direct" do throw "direct placement requires direct optical routing"
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let es := (interactions src.gates).eraseDups
  let width := src.stages.expanded.qubits
  let fixed ← j.getObjValAs? Bool "fixedHomes"
  let m ← fromJson? (α := Machine) (if fixed then raw else raw.setObjVal! "homes" (toJson ([] : List Nat)))
  unless designOK m && (!fixed || m.homes.length == width) do throw "invalid direct machine"
  if fixed then
    if reject : valid m es m.homes = false then
      have _ := @fixed_no_schedule m es reject
      let some e := es.find? (fun e ↦ !(neighbor m e)) | throw "missing failed interaction"
      return Json.mkObj [("status","infeasible"),("wires",toJson [e.1,e.2]),
        ("modules",toJson [m.homes[e.1]?,m.homes[e.2]?]),("theorem",toJson (toString ``fixed_no_schedule))]
    throw "the supplied homes support all direct source interactions"
  if reject : search m es [] width = false then
    have _ := @free_no_schedule m es width reject
    return Json.mkObj [("status","infeasible"),("width",toJson width),("theorem",toJson (toString ``free_no_schedule))]
  throw "a capacity-respecting direct placement exists"

end QCCD.Distributed.DirectPlacement

open Lean QCCD.Distributed.DirectPlacement in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_DIRECT_PLACEMENT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
