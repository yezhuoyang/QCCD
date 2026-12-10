import NativeColumns
import QCCD.Native.Quantum.Native

/-! Quantum output of bilateral distillation in the ideal common-phase raw-pair model. -/
namespace QCCD.Distributed.FactoryProjection

open NativeBranch

abbrev Bits := Bool × Bool

def sign (negative : Bool) : ℂ := if negative then -1 else 1

noncomputable def normAmp : ℝ := Real.sqrt 2 / 2

private theorem normAmp_sq : (normAmp : ℂ) * normAmp = 1/2 := by
  have h : normAmp * normAmp = 1/2 := by
    unfold normAmp
    nlinarith [Real.sq_sqrt (by norm_num : (0 : ℝ) ≤ 2)]
  rw [← Complex.ofReal_mul,h]
  norm_num

/-- Each raw component is either the doubly excited pair or a normalized signed Psi state. -/
noncomputable def raw (bad minus : Bool) (phase : ℂ) (x : Bits) : ℂ :=
  if bad then (if x.1 && x.2 then 1 else 0)
  else if x.1 == x.2 then 0
  else if x.1 then sign minus * phase * normAmp else normAmp

/-- Amplitude after the two local CNOTs. At each endpoint the inverse CNOT maps the
output target bit back to its XOR with the unchanged control. -/
noncomputable def bilateral (control target : Bits → ℂ) (c t : Bits) : ℂ :=
  control c * target (xor t.1 c.1, xor t.2 c.2)

private def index (c t : Bool) : Fin 4 :=
  ⟨2*c.toNat+t.toNat, by cases c <;> cases t <;> decide⟩

private theorem cx_entry (c t i j : Bool) :
    QCCD.Native.Quantum.CX (index c t) (index i j) =
      if c = i ∧ xor t c = j then 1 else 0 := by
  cases c <;> cases t <;> cases i <;> cases j <;> rfl

/-- The two CNOTs are QCCDCert's own two-ion matrix, one operation at each endpoint. -/
theorem bilateral_cx (f g : Bits → ℂ) (c t : Bits) :
    (∑ i : Bits, ∑ j : Bits,
      QCCD.Native.Quantum.CX (index c.1 t.1) (index i.1 j.1) *
      QCCD.Native.Quantum.CX (index c.2 t.2) (index i.2 j.2) * (f i * g j)) =
    bilateral f g c t := by
  obtain ⟨a,b⟩ := c
  obtain ⟨u,v⟩ := t
  cases a <;> cases b <;> cases u <;> cases v <;>
    simp [Fintype.sum_prod_type, cx_entry, bilateral, Bool.xor]

noncomputable def accepted (badC badT minusC minusT : Bool) (phase : ℂ) (c : Bits) : ℂ :=
  bilateral (raw badC minusC phase) (raw badT minusT phase) c (true,true)

def bellCode (minus : Bool) : List Op :=
  [⟨"H",0,0,0,0⟩, ⟨"CX",0,1,0,0⟩, ⟨"X",1,0,0,0⟩] ++
    (if minus then [⟨"Z",0,0,0,0⟩] else [])

private def packetAmp (minus : Bool) (c : Bits) : Amp :=
  (column 2 0 (bellCode minus))[c.1.toNat + 2*c.2.toNat]!

private theorem packet_entries (minus a b : Bool) :
    packetAmp minus (a,b) =
      (if a = b then (0,0) else if a && minus then (-1,0) else (1,0)) := by
  decide +kernel +revert

noncomputable def bell (minus : Bool) (c : Bits) : ℂ :=
  ⟨(packetAmp minus c).1, (packetAmp minus c).2⟩

private theorem bell_value (s a b : Bool) :
    bell s (a,b) = if a = b then 0 else if a && s then -1 else 1 := by
  cases s <;> cases a <;> cases b <;> norm_num [bell,packet_entries,Complex.ext_iff]

/-- For (1,1) every contaminated component vanishes. The surviving pure component
has the exact signed packet emitted by the factory, with one common optical phase. -/
theorem accepted_packet (badC badT minusC minusT : Bool) (phase : ℂ) (c : Bits) :
    accepted badC badT minusC minusT phase c =
      (if badC || badT then 0 else sign minusT * phase / 2) * bell (xor minusC minusT) c := by
  obtain ⟨a,b⟩ := c
  have sq : (normAmp : ℂ)^2 = 1/2 := by simpa [pow_two] using normAmp_sq
  cases badC <;> cases badT <;> cases a <;> cases b <;> cases minusC <;> cases minusT <;>
    norm_num [accepted, bilateral, raw, sign, bell_value, Bool.xor] <;> ring_nf <;>
    first | rfl | rw [sq] <;> ring

noncomputable def density (v : Bits → ℂ) (x y : Bits) := v x * star (v y)

theorem no_contamination (bc bt sc st : Bool) (p : ℂ) (bad : bc || bt) :
    density (accepted bc bt sc st p) = 0 := by
  funext x y
  simp [density,accepted_packet,bad]

noncomputable def acceptedDensity (gc gt : ℝ) (sc st : Bool) (p : ℂ) (x y : Bits) : ℂ :=
    (gc*gt : ℂ) * density (accepted false false sc st p) x y +
    ((1-gc)*gt : ℂ) * density (accepted true false sc st p) x y +
    (gc*(1-gt) : ℂ) * density (accepted false true sc st p) x y +
    ((1-gc)*(1-gt) : ℂ) * density (accepted true true sc st p) x y

/-- Each good raw fraction can be set independently. With unit optical phase,
the accepted density is a scalar multiple of the signed packet's rank-one density. -/
theorem factory_density (gc gt : ℝ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) (x y : Bits) :
    acceptedDensity gc gt sc st p x y =
    (gc*gt/4 : ℂ) * density (bell (xor sc st)) x y := by
  change p * (starRingEnd ℂ) p = 1 at unit
  cases st <;> simp [acceptedDensity,density,accepted_packet,sign]
  · linear_combination (gc : ℂ) * gt * bell sc x * (starRingEnd ℂ) (bell sc y) / 4 * unit
  · linear_combination (gc : ℂ) * gt * bell (!sc) x * (starRingEnd ℂ) (bell (!sc) y) / 4 * unit

/-- The trace gives the unconditional probability of the accepted readout per attempt. -/
theorem factory_probability (gc gt : ℝ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) :
    (∑ c : Bits, acceptedDensity gc gt sc st p c c) = (gc*gt/2 : ℂ) := by
  simp_rw [factory_density gc gt sc st p unit]
  cases sc <;> cases st <;>
    simp [density,Fintype.sum_prod_type,bell_value,Bool.xor] <;> ring

def rate (gc gt : ℚ) := gc * gt / 2

theorem rate_correct (gc gt : ℚ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) :
    (∑ c : Bits, acceptedDensity gc gt sc st p c c) = (rate gc gt : ℂ) := by
  rw [factory_probability _ _ _ _ _ unit]
  simp [rate]

open Lean in
def verifyFile (j : Json) : Except String Json := do
  let [(a,b),(c,d)] ← j.getObjValAs? (List (Nat × Nat)) "goodFractions" |
    throw "expected two raw-pair fractions"
  unless 0 < b && a ≤ b && 0 < d && c ≤ d do throw "raw-pair fraction outside [0,1]"
  let p := rate ((a : ℚ)/b) ((c : ℚ)/d)
  return Json.mkObj [("densityTheorem",toJson "QCCD.Distributed.FactoryProjection.factory_density"),
    ("rateTheorem",toJson "QCCD.Distributed.FactoryProjection.rate_correct"),
    ("probability",toJson (p.num,p.den))]

end QCCD.Distributed.FactoryProjection

open Lean QCCD.Distributed.FactoryProjection in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok receipt => IO.println receipt.compress
    | .error err => throw (IO.userError err)
