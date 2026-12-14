import Lean
import Mathlib.Data.List.Induction
import Mathlib.Data.List.Nodup


namespace QCCD.Distributed.FactoryBudget
open Lean

/-- Lane numbers are local to a module, in order of first use by an output port. -/
def Canonical : Nat → List Nat → Nat → Prop
  | opened, [], width => opened = width
  | opened, lane :: rest, width => lane ≤ opened ∧ Canonical (max opened (lane+1)) rest width

def rows : Nat → Nat → Nat → List (List Nat)
  | 0, opened, width => if opened = width then [[]] else []
  | n+1, opened, width =>
    if width ≤ opened+n+1 then
      (List.range (min (opened+1) width)).flatMap fun lane ↦
        (rows n (max opened (lane+1)) width).map (lane :: ·)
    else []

private theorem width_bounds {opened width : Nat} {r : List Nat} (h : Canonical opened r width) :
    opened ≤ width ∧ width ≤ opened + r.length := by
  induction r generalizing opened with
  | nil => simp [Canonical] at h; simp [h]
  | cons lane rest ih =>
    obtain ⟨hl,hr⟩ := h
    obtain ⟨lo,hi⟩ := ih hr
    simp only [List.length_cons]
    omega

theorem rows_iff {n opened width : Nat} {r : List Nat} :
    r ∈ rows n opened width ↔ r.length = n ∧ Canonical opened r width := by
  induction n generalizing opened r with
  | zero =>
    cases r <;> by_cases h : opened = width <;> simp [rows,Canonical,h]
  | succ n ih =>
    constructor
    · intro h
      simp only [rows] at h
      split at h <;> try contradiction
      obtain ⟨lane,hl,member⟩ := List.mem_flatMap.mp h
      obtain ⟨rest,hr,rfl⟩ := List.mem_map.mp member
      obtain ⟨len,legal⟩ := ih.mp hr
      have lt := List.mem_range.mp hl
      exact ⟨by simp [len],by exact ⟨by omega,legal⟩⟩
    · rintro ⟨len,legal⟩
      have hi := (width_bounds legal).2
      rw [len] at hi
      cases r with
      | nil => simp at len
      | cons lane rest =>
        obtain ⟨hl,hr⟩ := legal
        have lo := (width_bounds hr).1
        simp only [List.length_cons, Nat.succ.injEq] at len
        rw [rows, if_pos (by omega)]
        exact List.mem_flatMap.mpr ⟨lane,List.mem_range.mpr (by omega),
          List.mem_map.mpr ⟨rest,ih.mpr ⟨len,hr⟩,rfl⟩⟩


private theorem append_lane {start width lane : Nat} {r : List Nat}
    (h : Canonical start r width) (legal : lane ≤ width) :
    Canonical start (r ++ [lane]) (max width (lane+1)) := by
  induction r generalizing start with
  | nil => simp [Canonical] at h; subst start; exact ⟨legal,rfl⟩
  | cons a rest ih => exact ⟨h.1,ih h.2⟩

private theorem naming (raw : List Nat) :
    ∃ names : List Nat, names.Nodup ∧ (∀ a, a ∈ names ↔ a ∈ raw) ∧
      Canonical 0 (raw.map names.idxOf) names.length := by
  induction raw using List.reverseRecOn with
  | nil => exact ⟨[],by simp,by simp, rfl⟩
  | append_singleton xs x ih =>
    obtain ⟨names,distinct,mem,prior⟩ := ih
    by_cases old : x ∈ names
    · have lt := List.idxOf_lt_length_of_mem old
      refine ⟨names,distinct,fun a ↦ ?_,?_⟩
      · simp only [List.mem_append,List.mem_singleton]
        constructor
        · exact fun h ↦ Or.inl ((mem a).mp h)
        · rintro (h | rfl)
          · exact (mem a).mpr h
          · exact old
      · simpa [Nat.max_eq_left (by omega : names.idxOf x + 1 ≤ names.length)] using
          append_lane prior (by omega : names.idxOf x ≤ names.length)
    · refine ⟨names ++ [x],by simp [List.nodup_append,distinct]; intro a ha eq; exact old (eq ▸ ha),
        fun a ↦ by simp [mem],?_⟩
      have stable : xs.map (names ++ [x]).idxOf = xs.map names.idxOf := by
        apply List.map_congr_left
        intro a ha
        simp [List.idxOf_append,(mem a).mpr ha]
      rw [List.map_append,stable]
      simp only [List.map_cons,List.map_nil,List.length_append,
        List.length_singleton,List.idxOf_append,if_neg old,List.idxOf_cons_self,Nat.zero_add]
      simpa using append_lane prior (Nat.le_refl names.length)

/-- Arbitrary lane identifiers have a canonical representative with the same port-sharing
relation. The dictionary contains exactly the distinct original lanes. -/
theorem represents (raw : List Nat) :
    ∃ names : List Nat, names.Nodup ∧ (∀ a, a ∈ names ↔ a ∈ raw) ∧
      raw.map names.idxOf ∈ rows raw.length 0 names.length ∧
      ∀ a ∈ raw, ∀ b ∈ raw, (names.idxOf a = names.idxOf b ↔ a = b) := by
  obtain ⟨names,unique,mem,h⟩ := naming raw
  exact ⟨names,unique,mem,rows_iff.mpr ⟨by simp,h⟩,
    fun a ha _ _ ↦ List.idxOf_inj ((mem a).mpr ha)⟩

/-- Each row has one entry per installed port and uses exactly its part of the budget. -/
inductive Fits : List Nat → Nat → List (List Nat) → Prop where
  | nil : Fits [] 0 []
  | cons {r rs n ns width remaining} : r.length = n → Canonical 0 r width →
      Fits ns remaining rs → Fits (n :: ns) (width + remaining) (r :: rs)

private theorem budget_bounds {ns budget rs} (h : Fits ns budget rs) :
    (ns.filter (· > 0)).length ≤ budget ∧ budget ≤ ns.sum := by
  induction h with
  | nil => simp
  | @cons r rs n ns width remaining len legal tail ih =>
    have hw := (width_bounds legal).2
    have pos : 0 < n → 0 < width := by
      intro hp
      cases r with
      | nil => simp_all
      | cons a rest =>
        have lo := (width_bounds legal.2).1
        omega
    have lower : (ns.filter (fun x ↦ 0 < x)).length ≤ remaining := ih.1
    by_cases hn : 0 < n <;> simp [hn] <;> omega

def wirings : List Nat → Nat → List (List (List Nat))
  | [], budget => if budget = 0 then [[]] else []
  | n :: ns, budget =>
    let widths := (List.range (min n budget + 1)).filter fun w ↦
      (budget-w ≤ ns.sum) && ((ns.filter (· > 0)).length ≤ budget-w)
    widths.flatMap fun width ↦
      let tails := wirings ns (budget-width)
      if tails.isEmpty then [] else
        (rows n 0 width).flatMap fun r ↦ tails.map (r :: ·)

theorem complete {ns budget rs} (h : Fits ns budget rs) : rs ∈ wirings ns budget := by
  induction h with
  | nil => simp [wirings]
  | @cons r rs n ns width remaining len legal _ ih =>
    have hi := (width_bounds legal).2
    have sub : width + remaining - width = remaining := by omega
    have nonempty : (wirings ns remaining).isEmpty = false := List.isEmpty_eq_false_iff.mpr
      (fun e ↦ by simp [e] at ih)
    simp only [wirings]
    have limits := budget_bounds ‹Fits ns remaining rs›
    refine List.mem_flatMap.mpr ⟨width,List.mem_filter.mpr ⟨List.mem_range.mpr (by omega),?_⟩,?_⟩
    · simp [sub,limits.1,limits.2]
    · simp only [sub,nonempty,Bool.false_eq_true,if_false]
      exact List.mem_flatMap.mpr ⟨r,rows_iff.mpr ⟨len,legal⟩,List.mem_map.mpr ⟨rs,ih,rfl⟩⟩

theorem sound {ns budget rs} (h : rs ∈ wirings ns budget) : Fits ns budget rs := by
  induction ns generalizing budget rs with
  | nil =>
    simp only [wirings] at h
    split at h <;> simp_all
    exact Fits.nil
  | cons n ns ih =>
    obtain ⟨w,hw,mem⟩ := List.mem_flatMap.mp h
    have le := List.mem_range.mp (List.mem_filter.mp hw).1
    dsimp only at mem
    split at mem <;> try contradiction
    obtain ⟨r,hr,rest⟩ := List.mem_flatMap.mp mem
    obtain ⟨rs,hrs,rfl⟩ := List.mem_map.mp rest
    obtain ⟨len,legal⟩ := rows_iff.mp hr
    have fit := Fits.cons len legal (ih hrs)
    simpa [show w + (budget - w) = budget by omega] using fit

def verifyFile (packet : Json) : Except String Json := do
  let base ← packet.getObjVal? "template"
  let slots ← base.getObjValAs? (List Nat) "slots"
  let budget ← packet.getObjValAs? Nat "budget"
  let machines ← packet.getObjValAs? (List Json) "machines"
  let all := wirings slots budget
  unless machines == all.map (fun lanes ↦ base.setObjVal! "factoryLanes" (toJson lanes)) do
    throw "hardware proposals differ from the complete factory wiring family"
  return Json.mkObj [("budget",toJson budget),("candidates",toJson all.length),
    ("theorem",toJson (toString ``complete)), ("soundness",toJson (toString ``sound)),
    ("laneRenaming",toJson (toString ``represents))]

end QCCD.Distributed.FactoryBudget

open Lean QCCD.Distributed.FactoryBudget in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_BUDGET" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
