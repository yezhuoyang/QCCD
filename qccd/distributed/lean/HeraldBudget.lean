import FactoryProjection

/-! Optimal static per-link retry limits under a circuit-wide worst-case attempt budget. -/
namespace QCCD.Distributed.HeraldBudget

open Lean

structure Link where
  calls : Nat
  cap : Nat
  rate : ℚ

def gain (l : Link) (tries : Nat) : ℚ := (1-(1-l.rate)^tries)^l.calls

def fits : List Link → List Nat → Nat → Bool
  | [], [], _ => true
  | l::ls, k::ks, b => k ≤ l.cap && k*l.calls ≤ b && fits ls ks (b-k*l.calls)
  | _, _, _ => false

def value : List Link → List Nat → ℚ
  | [], [] => 1
  | l::ls, k::ks => gain l k * value ls ks
  | _, _ => 0

abbrev Row (b : Nat) := Fin (b+1) → ℚ

def Upper {b} (ls : List Link) (row : Row b) :=
  ∀ i : Fin (b+1), ∀ ks, fits ls ks i.val = true → value ls ks ≤ row i

def Dominates {b} (l : Link) (child row : Row b) : Prop :=
  ∀ i : Fin (b+1), ∀ k : Fin (l.cap+1), k.val*l.calls ≤ i.val →
    gain l k.val * child ⟨i.val-k.val*l.calls, Nat.lt_of_le_of_lt (Nat.sub_le ..) i.isLt⟩ ≤ row i

instance {b} (l : Link) (child row : Row b) : Decidable (Dominates l child row) := by
  unfold Dominates
  infer_instance

theorem extend {b ls} {l : Link} {child row : Row b} (tail : Upper ls child)
    (positive : ∀ k : Fin (l.cap+1), 0 ≤ gain l k.val)
    (step : Dominates l child row) : Upper (l::ls) row := by
  intro i ks legal
  cases ks with
  | nil => simp [fits] at legal
  | cons k ks =>
    obtain ⟨⟨limit,cost⟩,rest⟩ := (by simpa [fits] using legal :
      (k ≤ l.cap ∧ k*l.calls ≤ i.val) ∧ fits ls ks (i.val-k*l.calls) = true)
    let choice : Fin (l.cap+1) := ⟨k,Nat.lt_succ_of_le limit⟩
    let left : Fin (b+1) := ⟨_,Nat.lt_of_le_of_lt (Nat.sub_le i.val (k*l.calls)) i.isLt⟩
    exact (mul_le_mul_of_nonneg_left (tail left ks rest) (positive choice)).trans (step i choice cost)

theorem optimal {b ls ks} {row : Row b} (bound : Upper ls row)
    (attains : value ls ks = row ⟨b,Nat.lt_succ_self b⟩) (legal : fits ls ks b = true) :
    fits ls ks b = true ∧ ∀ other, fits ls other b = true → value ls other ≤ value ls ks :=
  ⟨legal, fun other h ↦ attains ▸ bound ⟨b,Nat.lt_succ_self b⟩ other h⟩

structure Evidence (b : Nat) (ls : List Link) where
  row : Row b
  bound : Upper ls row

private def certifyRows (b : Nat) : (ls : List Link) → List (Row b) → Except String (Evidence b ls)
  | [], [row] => do
    if h : ∀ i, 1 ≤ row i then
      return ⟨row,by
        intro i ks good
        cases ks with
        | nil => exact h i
        | cons => simp [fits] at good⟩
    throw "invalid terminal budget row"
  | l::ls, row::rows => do
    let tail ← certifyRows b ls rows
    if pos : ∀ k : Fin (l.cap+1), 0 ≤ gain l k.val then
      if step : Dominates l tail.row row then return ⟨row,extend tail.bound pos step⟩
    throw "budget table fails a feasible allocation"
  | _, _ => throw "wrong number of budget rows"

structure Calibration where
  calls : Nat
  cap : Nat
  goodFractions : List (Nat × Nat)
  deriving FromJson

def tableEvidence (b : Nat) (ls : List Link) (json : Json) : Except String (Evidence b ls) := do
  let table ← fromJson? (α := List (List (Nat × Nat))) json
  let rows ← table.mapM fun raw ↦ do
    unless raw.all (fun f ↦ f.2 > 0 && f.1 ≤ f.2) do throw "invalid budget bound"
    if n : raw.length = b+1 then
      return (fun i : Fin (b+1) ↦
        let f := raw[i.val]'(by rw [n]; exact i.isLt)
        (f.1 : ℚ)/f.2)
    throw "wrong budget row width"
  certifyRows b ls rows

def verifyFile (j : Json) : Except String Json := do
  let b ← j.getObjValAs? Nat "budget"
  let ks ← j.getObjValAs? (List Nat) "allocation"
  let profiles ← j.getObjValAs? (List Calibration) "profiles"
  let ls ← profiles.mapM fun c ↦ do
    let [(a,d),(x,y)] := c.goodFractions | throw "two raw-pair fractions required"
    unless 0 < c.calls && 0 < d && a ≤ d && 0 < y && x ≤ y do throw "invalid budget profile"
    return (⟨c.calls,c.cap,FactoryProjection.rate ((a : ℚ)/d) ((x : ℚ)/y)⟩ : Link)
  let e ← tableEvidence b ls (← j.getObjVal? "rows")
  if legal : fits ls ks b = true then
    if attains : value ls ks = e.row ⟨b,Nat.lt_succ_self b⟩ then
      have _ := optimal e.bound attains legal
      let prob := value ls ks
      return Json.mkObj [("theorem",toJson "QCCD.Distributed.HeraldBudget.optimal"),
        ("allocation",toJson ks),("success",toJson (prob.num,prob.den))]
  throw "allocation is infeasible or misses the certified bound"

end QCCD.Distributed.HeraldBudget

open Lean QCCD.Distributed.HeraldBudget in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_HERALD_BUDGET" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
