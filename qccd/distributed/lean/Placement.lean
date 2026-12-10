import PairAdmission

/-! A lower bound over initial wire placements and feasible circuit schedules. -/
namespace QCCD.Distributed.Placement
open Lean Circuit

def gateFloor (m : Machine) (pairNs : Nat) (g : Circuit.Gate) : Nat :=
  match g.wires with
  | [_] => m.singleNs
  | [q,r] => if m.homes[q]! == m.homes[r]! then m.localCxNs else pairNs + m.remoteCxNs
  | _ => 0

def portableFloor (m : Machine) (pairNs : Nat) (g : Circuit.Gate) : Nat :=
  match g.wires with
  | [_] => m.singleNs
  | [_,_] => min m.localCxNs (pairNs + m.remoteCxNs)
  | _ => 0

private theorem portable_le (m : Machine) (homes : List Nat) (d : Nat) (g : Circuit.Gate) :
    portableFloor m d g ≤ gateFloor {m with homes} d g := by
  unfold portableFloor gateFloor
  cases g.wires with
  | nil => simp
  | cons q qs =>
    cases qs with
    | nil => simp
    | cons r rs =>
      cases rs with
      | nil => simp; split <;> simp
      | cons => simp

def maximum (xs : List Nat) := xs.foldr max 0

private theorem member_le {x xs} (h : x ∈ xs) : x ≤ maximum xs := by
  induction xs with
  | nil => simp at h
  | cons a as ih =>
    rcases List.mem_cons.mp h with rfl | hr
    · exact Nat.le_max_left _ _
    · exact Nat.le_trans (ih hr) (Nat.le_max_right _ _)

private theorem maximum_le {xs : List Nat} {n} (h : ∀ x ∈ xs, x ≤ n) : maximum xs ≤ n := by
  induction xs with
  | nil => exact Nat.zero_le _
  | cons a as ih =>
    exact Nat.max_le.mpr ⟨h _ List.mem_cons_self, ih (fun x hx ↦ h x (List.mem_cons_of_mem _ hx))⟩

def PairTime (d : Nat) (jobs : List Job) : Prop :=
  ∀ j ∈ jobs, ∀ p ∈ j.prep, p.beginNs + d ≤ p.readyNs

private theorem job_bound {m d j i} (ok : jobOK m j i = true)
    (time : ∀ p ∈ j.prep, p.beginNs + d ≤ p.readyNs) : gateFloor m d j.gate ≤ j.endNs := by
  have ret (b : Bool) : (pure b : Id Bool) = b := rfl
  cases wire : j.gate.wires with
  | nil => simp [gateFloor,wire]
  | cons q qs =>
    cases qs with
    | nil =>
      simp [jobOK,wire,Id.run,ret] at ok
      split at ok <;> simp_all [gateFloor]
    | cons r rs =>
      cases rs with
      | cons s ss => simp [gateFloor,wire]
      | nil =>
        cases prep : j.prep with
        | none =>
          simp [jobOK,wire,prep,Id.run,ret] at ok
          split_ifs at ok
          simp_all [gateFloor]
        | some p =>
          have wait := time p (by simp [prep])
          simp [jobOK,wire,prep,Id.run,ret] at ok
          split_ifs at ok
          simp_all [gateFloor]
          omega

def homesOfLength (modules : Nat) : Nat → List (List Nat)
  | 0 => [[]]
  | n+1 => let rest := homesOfLength modules n
           (List.range modules).flatMap fun m ↦ rest.map (m :: ·)

private theorem homes_member {ms : List Nat} {modules} (bounded : ∀ m ∈ ms, m < modules) :
    ms ∈ homesOfLength modules ms.length := by
  induction ms with
  | nil => simp [homesOfLength]
  | cons m ms ih =>
    apply List.mem_flatMap.mpr
    exact ⟨m,List.mem_range.mpr (bounded m List.mem_cons_self),List.mem_map.mpr
      ⟨ms,ih (fun k hk ↦ bounded k (List.mem_cons_of_mem _ hk)),rfl⟩⟩

/-- Small layouts check each capacity-valid home vector. Larger ones can certify a
placement-independent relaxation with one pass over the circuit. -/
def lowerOK (m : Machine) (src : List Circuit.Gate) (d bound : Nat) (enumerate : Bool) : Bool :=
  if enumerate then (homesOfLength m.capacity.length m.homes.length).all fun hs ↦
    let other := {m with homes := hs}
    !(designOK other) || decide (bound ≤ maximum (src.map (gateFloor other d)))
  else decide (bound ≤ maximum (src.map (portableFloor m d)))

theorem all_schedules_bound {m source d bound mode} (cert : lowerOK m source d bound mode = true)
    (homes : List Nat) (width : homes.length = m.homes.length) (jobs : List Job)
    (valid : accept {m with homes} source jobs = true) (time : PairTime d jobs) :
    bound ≤ maximum (jobs.map Job.endNs) := by
  obtain ⟨design,same,checks,_,_⟩ := accepted valid
  have floor : maximum (source.map (gateFloor {m with homes} d)) ≤ maximum (jobs.map Job.endNs) := by
    apply maximum_le
    intro n hn
    rw [← same] at hn
    simp only [List.map_map] at hn
    obtain ⟨j,hj,rfl⟩ := List.mem_map.mp hn
    obtain ⟨i,hi,eqn⟩ := List.getElem_of_mem hj
    have row : (j,i) ∈ jobs.zipIdx := by
      exact List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [hi,eqn])
    exact Nat.le_trans (job_bound (List.all_eq_true.mp checks _ row) (time _ hj))
      (member_le (List.mem_map.mpr ⟨j,hj,rfl⟩))
  apply Nat.le_trans _ floor
  cases mode with
  | true =>
    have bounded : ∀ k ∈ homes, k < m.capacity.length := by
      simp only [designOK, Bool.and_eq_true] at design
      simpa using design.1.1.1.1.1.1.2
    have mem := homes_member bounded
    rw [width] at mem
    simpa [design] using List.all_eq_true.mp cert homes mem
  | false =>
    apply Nat.le_trans (of_decide_eq_true cert)
    apply maximum_le
    intro n hn
    obtain ⟨g,hg,rfl⟩ := List.mem_map.mp hn
    exact Nat.le_trans (portable_le m homes d g) (member_le (List.mem_map.mpr ⟨g,hg,rfl⟩))

def verifyFile (j : Json) : Except String Json := do
  let m ← j.getObjValAs? Machine "machine"
  let src ← j.getObjValAs? (List Circuit.Gate) "sourceGates"
  let jobs ← j.getObjValAs? (List Job) "jobs"
  let plan ← j.getObjValAs? (List Job) "forecast"
  let d ← j.getObjValAs? Nat "pairNs"
  let bound ← j.getObjValAs? Nat "lowerNs"
  let mode ← j.getObjValAs? Bool "enumerate"
  unless accept m src jobs && accept m src plan do throw "invalid realized or forecast schedule"
  unless d > 0 && plan.all (fun x ↦ x.prep.all (fun p ↦ p.readyNs == p.beginNs + d)) do
    throw "forecast changes factory service time"
  unless !mode || m.capacity.length ^ m.homes.length ≤ 65536 do throw "placement enumeration too large"
  unless lowerOK m src d bound mode do throw "invalid placement lower bound"
  let horizon := maximum (plan.map Job.endNs)
  unless horizon == (← j.getObjValAs? Nat "predictedNs") do throw "forecast differs from chosen schedule"
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.Placement.all_schedules_bound"),
    ("circuitTheorem",toJson "QCCD.Distributed.Circuit.compile_correct"),("lowerNs",toJson bound),
    ("predictedNs",toJson horizon),("optimal",toJson (bound == horizon)),("pairNs",toJson d)]

end QCCD.Distributed.Placement

open Lean QCCD.Distributed.Placement in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PLACEMENT_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error msg => throw (IO.userError msg)
