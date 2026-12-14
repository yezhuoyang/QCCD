import HeraldBudget
import HeraldDesign

/-! A budget bound is also a bound on the mass of the actual successful native channel. -/
namespace QCCD.Distributed.OptimalHeraldChannel

open Lean QCCD.Dynamic QCCD.OpenQASM NetworkSemantics NetworkCircuit OpticalRetry HeraldBudget

def links {cap n m} (owner : Fin n → Fin m) (design : Fin m → Calibration cap) : List Link :=
  List.ofFn fun e ↦ ⟨(Finset.univ.filter (fun i ↦ owner i = e)).card,
    (design e).tries.val,FactoryProjection.rate (design e).control (design e).target⟩

def plan {cap n m} (owner : Fin n → Fin m) (design : Fin m → Calibration cap)
    (allocation : Fin m → Fin (cap+1)) (i : Fin n) : Calibration cap :=
  {design (owner i) with tries := allocation (owner i)}

def counts {cap m} (allocation : Fin m → Fin (cap+1)) := List.ofFn fun e ↦ (allocation e).val

private theorem by_request {cap} (n : Nat) (cfg : Fin n → Calibration cap) :
    probability n cfg = ∏ i, (cfg i).success := by
  induction n with
  | zero => simp [probability]
  | succ n ih => rw [probability,ih,Fin.prod_univ_succ]

private theorem by_link (m : Nat) (ls : Fin m → Link) (ks : Fin m → Nat) :
    value (List.ofFn ls) (List.ofFn ks) = ∏ i, gain (ls i) (ks i) := by
  induction m with
  | zero => simp [value]
  | succ m ih => rw [List.ofFn_succ,List.ofFn_succ,value,ih,Fin.prod_univ_succ]

/-- Repeated, interleaved requests for the same optical link contribute once each
to that link's exponent, regardless of their order in the native circuit. -/
theorem grouped {cap n m} (owner : Fin n → Fin m) (design : Fin m → Calibration cap)
    (ks : Fin m → Fin (cap+1)) :
    probability n (plan owner design ks) = value (links owner design) (counts ks) := by
  let weight (e : Fin m) := ({design e with tries := ks e} : Calibration cap).success
  rw [by_request,links,counts,by_link]
  simpa [weight,plan,Calibration.success,gain] using
    (Finset.prod_fiberwise' Finset.univ owner weight).symm

/-- Every clean data/reference input has the source output weighted by the chosen
probability, and no feasible static per-link allocation has higher success mass. -/
theorem optimal_native {d p r cap gs n m budget}
    (bank : HeraldChannel.Bank d p r cap gs n) (owner : Fin n → Fin m)
    (design : Fin m → Calibration cap) (ks : Fin m → Fin (cap+1)) {row : Row budget}
    (upper : Upper (links owner design) row)
    (attains : value (links owner design) (counts ks) = row ⟨budget,Nat.lt_succ_self _⟩)
    (legal : fits (links owner design) (counts ks) budget = true)
    (phase : Fin n → Nat → OpticalRetry.Phase) (extra : Nat) (env : String → ℝ)
    (b : Quantum.Branch (p+extra)) (clean : Clean d p b.quantum) :
    HeraldDesign.output extra env b bank (plan owner design ks) phase =
      (row ⟨budget,Nat.lt_succ_self _⟩ : ℂ) • ideal env gs b.quantum ∧
    ∀ alt, fits (links owner design) (counts alt) budget = true →
      probability n (plan owner design alt) ≤ probability n (plan owner design ks) := by
  constructor
  · rw [HeraldDesign.native_channel bank _ _ extra env b clean,grouped,attains]
  · intro alt ok
    simpa only [grouped] using (optimal upper attains legal).2 (counts alt) ok

def capacity : List Link → Nat
  | [] => 0
  | l::ls => l.cap*l.calls + capacity ls

private def spent : List Link → List Nat → Nat
  | l::ls, k::ks => k*l.calls + spent ls ks
  | _, _ => 0

private def within : List Link → List Nat → Prop
  | [], [] => True
  | l::ls, k::ks => k ≤ l.cap ∧ within ls ks
  | _, _ => False

private theorem fits_iff (ls : List Link) (ks : List Nat) (b : Nat) :
    fits ls ks b = true ↔ within ls ks ∧ spent ls ks ≤ b := by
  induction ls generalizing ks b with
  | nil => cases ks <;> simp [fits,within,spent]
  | cons l ls ih =>
    cases ks with
    | nil => simp [fits,within]
    | cons k ks =>
      simp only [fits,Bool.and_eq_true,decide_eq_true_eq,ih,within,spent]
      generalize k*l.calls = cost
      constructor
      · rintro ⟨⟨lim,hb⟩,tail,rem⟩
        exact ⟨⟨lim,tail⟩,by omega⟩
      · rintro ⟨⟨lim,tail⟩,total⟩
        exact ⟨⟨lim,by omega⟩,tail,by omega⟩

private theorem spent_le {ls ks} (h : within ls ks) : spent ls ks ≤ capacity ls := by
  induction ls generalizing ks with
  | nil => cases ks <;> simp [spent,capacity]
  | cons l ls ih =>
    cases ks with
    | nil => simp [within] at h
    | cons k ks =>
      exact Nat.add_le_add (Nat.mul_le_mul_right _ h.1) (ih h.2)

theorem trim {ls ks} (b : Nat) :
    fits ls ks (min b (capacity ls)) = true ↔ fits ls ks b = true := by
  simp only [fits_iff,le_min_iff]
  exact ⟨fun h ↦ ⟨h.1,h.2.1⟩,fun h ↦ ⟨h.1,h.2,spent_le h.1⟩⟩

/-- Unspendable attempts need no entries in the dynamic program. The dominance result
still quantifies over all policies feasible at the user's original budget. -/
theorem budgeted_channel {d p r cap gs n m} (budget : Nat)
    (bank : HeraldChannel.Bank d p r cap gs n) (owner : Fin n → Fin m)
    (design : Fin m → Calibration cap) (ks : Fin m → Fin (cap+1))
    {row : Row (min budget (capacity (links owner design)))}
    (upper : Upper (links owner design) row)
    (attains : value (links owner design) (counts ks) = row ⟨_,Nat.lt_succ_self _⟩)
    (legal : fits (links owner design) (counts ks) budget = true)
    (phase : Fin n → Nat → OpticalRetry.Phase) (extra : Nat) (env : String → ℝ)
    (b : Quantum.Branch (p+extra)) (clean : Clean d p b.quantum) :
    HeraldDesign.output extra env b bank (plan owner design ks) phase =
      (row ⟨_,Nat.lt_succ_self _⟩ : ℂ) • ideal env gs b.quantum ∧
    ∀ alt, fits (links owner design) (counts alt) budget = true →
      probability n (plan owner design alt) ≤ probability n (plan owner design ks) := by
  have h := optimal_native bank owner design ks upper attains ((trim budget).2 legal)
    phase extra env b clean
  exact ⟨h.1,fun alt ok ↦ h.2 alt ((trim budget).2 ok)⟩

def verifyFile (j : Json) : Except String Json := do
  let bank ← HeraldChannel.checkedBank (← j.getObjVal? "witness")
  let cfg ← HeraldDesign.readProfile bank (← j.getObjValAs? (List HeraldDesign.LinkProfile) "links")
  let b ← j.getObjValAs? Nat "attemptBudget"
  let raw ← j.getObjValAs? (List Nat) "allocation"
  let limits ← raw.mapM fun k ↦ do
    if h : k < bank.cap+1 then return (⟨k,h⟩ : Fin (bank.cap+1))
    throw "allocation exceeds the native bank"
  if len : limits.length = cfg.size then
    let ks := fun i : Fin cfg.size ↦ limits[i.val]'(by rw [len]; exact i.isLt)
    let ls := links cfg.owner cfg.design
    let usable := min b (capacity ls)
    let evidence ← tableEvidence usable ls (← j.getObjVal? "rows")
    if legal : fits ls (counts ks) b = true then
      if attains : value ls (counts ks) = evidence.row ⟨usable,Nat.lt_succ_self _⟩ then
        have _ := budgeted_channel b bank.bank cfg.owner cfg.design ks evidence.bound attains legal
        let prob := probability bank.first.remote (plan cfg.owner cfg.design ks)
        return Json.mkObj [("theorem",toJson "QCCD.Distributed.OptimalHeraldChannel.budgeted_channel"),
          ("requests",toJson cfg.requests),("attemptBudget",toJson b),("usableBudget",toJson usable),
          ("allocation",toJson raw),("success",toJson (prob.num,prob.den)),
          ("timeout",toJson ((1-prob).num,(1-prob).den))]
  throw "allocation is infeasible or fails to attain the native channel bound"

end QCCD.Distributed.OptimalHeraldChannel

open Lean QCCD.Distributed.OptimalHeraldChannel in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPTIMAL_HERALD" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
