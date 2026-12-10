import FactoryProjection
import RawPulseSemantics

/-! The accepted four-ion projection on the two work ions reserved by a physical schedule. -/
namespace QCCD.Distributed.FactoryHandoff

open Lean QCCD.Native.Quantum NativeBranch PulseOrder PulseProduct FactoryProjection

def bitsOf (x : Basis 2) : Bits := (x 0 == 1, x 1 == 1)

private theorem bits_index (x : Basis 2) :
    (bitsOf x).1.toNat + 2 * (bitsOf x).2.toNat = basisNumber 2 x := by
  unfold bitsOf basisNumber
  have h (i : Fin 2) : (i == 1).toNat = i.val := by fin_cases i <;> rfl
  simp [h]
  rfl

def localInput : Input := ⟨0,2,[],[]⟩

private theorem bell_column (s : Bool) (x y : Basis 2)
    (checked : Checked localInput (bellCode s)) (empty : basisNumber 2 y = 0) :
    product 2 (bellCode s) x y = bell s (bitsOf x) := by
  calc
    _ = decoded localInput (bellCode s) x y :=
      product_column checked x y (by change basisNumber 2 y < 1; omega)
    _ = _ := by
      let amp := fun a : Amp ↦ (⟨a.1,a.2⟩ : ℂ)
      change amp ((column 2 (basisNumber 2 y) (bellCode s))[basisNumber 2 x]!) =
        amp ((column 2 0 (bellCode s))[(bitsOf x).1.toNat + 2*(bitsOf x).2.toNat]!)
      rw [empty,bits_index]

/-- The accepted map for one latent raw-pair mixture component, compressed onto fresh slots. -/
noncomputable def acceptedMap (bc bt sc st : Bool) (p : ℂ) : Reg 2 :=
  fun x y ↦ if basisNumber 2 y = 0 then accepted bc bt sc st p (bitsOf x) else 0

def physicalCode {n} (f : Fin 2 ↪ Fin n) (s : Bool) : List Op :=
  let a := (f 0).val
  let b := (f 1).val
  [⟨"H",a,0,0,0⟩, ⟨"CX",a,b,0,0⟩, ⟨"X",b,0,0,0⟩] ++
    (if s then [⟨"Z",a,0,0,0⟩] else [])

private theorem relocation {n} (f : Fin 2 ↪ Fin n) (s : Bool) :
    List.Forall₂ (Relocated f) (bellCode s) (physicalCode f s) := by
  cases s <;> repeat' first
    | apply List.Forall₂.cons
    | exact List.Forall₂.nil
    | exact Relocated.unary _ (by decide) rfl
    | exact Relocated.pair _ (by decide) (by decide) rfl

/-- Both endpoints can be anywhere in the register. All other ions may be entangled with
each other or with references. The same scalar works on every clean-slot input. -/
theorem handoff_component {n} (f : Fin 2 ↪ Fin n) (bc bt sc st : Bool) (p : ℂ)
    (checked : Checked localInput (bellCode (xor sc st))) (v : Reg n)
    (clean : ∀ y z, basisNumber 2 (y ∘ f) ≠ 0 → v y z = 0) :
    RegisterSlice.lift f (acceptedMap bc bt sc st p) * v =
      (if bc || bt then 0 else sign st * p / 2) • (product n (physicalCode f (xor sc st)) * v) := by
  have one : RegisterSlice.lift f 1 = 1 := by
    classical
    unfold RegisterSlice.lift
    rw [Matrix.one_kronecker_one]
    exact Matrix.submatrix_one_equiv (RegisterSlice.equiv f)
  have moved := relocate_program f (relocation f (xor sc st)) 1
  rw [one] at moved
  change RegisterSlice.lift f (product 2 _) = product n _ at moved
  rw [← moved]
  apply RegisterSlice.clean_action f (fun y ↦ basisNumber 2 y = 0) _ _ _ _ v clean
  intro x y h
  rw [acceptedMap, if_pos h, bell_column _ _ _ checked h, accepted_packet]

/-- Entry of the unnormalized density of a branch on a purification, for a fixed input column. -/
noncomputable def rowDensity {n} (M : Reg n) (x y z : Basis n) := M x z * star (M y z)

private theorem scale_density {n} (c : ℂ) (M : Reg n) (x y z : Basis n) :
    rowDensity (c • M) x y z = (c * star c) * rowDensity M x y z := by
  simp only [rowDensity, Matrix.smul_apply, smul_eq_mul, star_mul]
  ring

noncomputable def deliveredDensity {n} (f : Fin 2 ↪ Fin n) (gc gt : ℝ) (sc st : Bool)
    (p : ℂ) (v : Reg n) (x y z : Basis n) : ℂ :=
  let entry := fun bc bt ↦ rowDensity (RegisterSlice.lift f (acceptedMap bc bt sc st p) * v) x y z
  (gc*gt : ℂ)*entry false false + ((1-gc)*gt : ℂ)*entry true false +
    (gc*(1-gt) : ℂ)*entry false true + ((1-gc)*(1-gt) : ℂ)*entry true true

theorem handoff_density {n} (f : Fin 2 ↪ Fin n) (gc gt : ℝ) (sc st : Bool) (p : ℂ)
    (unit : p * star p = 1) (checked : Checked localInput (bellCode (xor sc st))) (v : Reg n)
    (clean : ∀ y z, basisNumber 2 (y ∘ f) ≠ 0 → v y z = 0) (x y z : Basis n) :
    deliveredDensity f gc gt sc st p v x y z =
      (gc*gt/4 : ℂ) * rowDensity (product n (physicalCode f (xor sc st)) * v) x y z := by
  unfold deliveredDensity
  simp only [handoff_component f _ _ sc st p checked v clean, scale_density]
  generalize rowDensity (product n (physicalCode f (xor sc st)) * v) x y z = r
  change p * (starRingEnd ℂ) p = 1 at unit
  cases st <;> simp [sign] <;> linear_combination (gc : ℂ) * gt * r / 4 * unit

def observedSigns (job : Json) : Except String (Bool × Bool) := do
  let attempts ← (← job.getObjVal? "prep").getObjValAs? (List Json) "attempts"
  let obs ← RawExecution.required "no factory observation" attempts.getLast?
  unless (← obs.getObjValAs? (List Nat) "targets") == [1,1] do throw "unaccepted pair"
  let [a,b] ← obs.getObjValAs? (List Int) "signs" | throw "two herald signs required"
  unless a.natAbs == 1 && b.natAbs == 1 do throw "invalid herald"
  return (a < 0, b < 0)

/-- The wire binding, readouts and operations belong to this particular exported job. -/
structure Delivery (layout : RawExecution.Layout) (job : Json) (n : Nat) (packet : List Op) where
  f : Fin 2 ↪ Fin n
  modules : Nat × Nat
  signs : Bool × Bool
  addresses : RawExecution.pair layout job = .ok ((modules.1,(f 0).val),(modules.2,(f 1).val))
  herald : observedSigns job = .ok signs
  lastAccepted : RawExecution.factory layout job = .ok packet
  placement : packet = physicalCode f (xor signs.1 signs.2)
  columns : Checked localInput (bellCode (xor signs.1 signs.2))

private def evidence {α} (s : Except String α) : Except String {a // s = .ok a} :=
  match s with
  | .error e => .error e
  | .ok a => .ok ⟨a,rfl⟩

private def ensure (p : Prop) [Decidable p] (err : String) : Except String (PLift p) :=
  if h : p then .ok ⟨h⟩ else .error err

def bindDelivery (l : RawExecution.Layout) (job : Json) (n : Nat) (ops : List Op) :
    Except String (Delivery l job n ops) := do
  let ⟨((ma,a),(mb,b)),had⟩ ← evidence (RawExecution.pair l job)
  let ⟨signs,hsign⟩ ← evidence (observedSigns job)
  let ⟨out,hraw⟩ ← evidence (RawExecution.factory l job)
  let ⟨hout⟩ ← ensure (out = ops) "raw factory disagrees with packet"
  let ⟨ha⟩ ← ensure (a < n) "first work ion outside register"
  let ⟨hb⟩ ← ensure (b < n) "second work ion outside register"
  let ⟨hdiff⟩ ← ensure (a ≠ b) "factory assigned both halves to one ion"
  let f : Fin 2 ↪ Fin n := ⟨![⟨a,ha⟩,⟨b,hb⟩], by
    intro i j eq
    fin_cases i <;> fin_cases j <;> simp_all⟩
  let ⟨hp⟩ ← ensure (ops = physicalCode f (xor signs.1 signs.2)) "Bell packet on wrong work ions"
  let ⟨hc⟩ ← ensure (checkProduct localInput (bellCode (xor signs.1 signs.2)) = true)
    "Bell preparation does not reproduce its clean column"
  return ⟨f,(ma,mb),signs,had,hsign,hraw.trans (congrArg Except.ok hout),hp,(checkProduct_iff _ _).mp hc⟩

theorem delivery_sound {l job n packet} (d : Delivery l job n packet) (gc gt : ℝ) (p : ℂ)
    (unit : p * star p = 1) (v : Reg n)
    (clean : ∀ y z, basisNumber 2 (y ∘ d.f) ≠ 0 → v y z = 0) (x y z : Basis n) :
    deliveredDensity d.f gc gt d.signs.1 d.signs.2 p v x y z =
      (gc*gt/4 : ℂ) * rowDensity (product n packet * v) x y z := by
  simpa only [← d.placement] using handoff_density _ _ _ _ _ _ unit d.columns v clean x y z

structure Lease where
  job : Nat
  module : Nat
  ion : Nat
  beginTime : Nat
  ready : Nat
  measure : Nat
  measured : Nat
  reset : Nat
  released : Nat
  deriving DecidableEq

structure Access where
  job : Nat
  module : Nat
  ion : Nat
  kind : String
  start : Nat
  finish : Nat

def Covers (l : Lease) (a : Access) : Prop :=
  (l.job,l.module,l.ion) = (a.job,a.module,a.ion) ∧
  l.ready ≤ a.start ∧ a.start < a.finish ∧ a.finish ≤ l.released ∧
    (match a.kind with
     | "gate" => a.finish ≤ l.measure
     | "simd" => a.finish ≤ l.measure ∨ (l.measured ≤ a.start ∧ a.finish ≤ l.reset)
     | "measure" => a.start = l.measure ∧ a.finish = l.measured
     | "reset" => a.start = l.reset ∧ a.finish = l.released
     | _ => False)

instance (l a) : Decidable (Covers l a) := by
  unfold Covers
  split <;> infer_instance

def Legal (ls : List Lease) (uses : List Access) : Prop :=
  (∀ l ∈ ls, l.beginTime < l.ready ∧ l.ready ≤ l.measure ∧ l.measure < l.measured ∧
    l.measured ≤ l.reset ∧ l.reset < l.released) ∧
  (∀ l ∈ ls, ∀ r ∈ ls, l ≠ r → l.ion = r.ion →
    l.released ≤ r.beginTime ∨ r.released ≤ l.beginTime) ∧
  (∀ a ∈ uses, ∃ l ∈ ls, Covers l a)

instance (ls uses) : Decidable (Legal ls uses) := by unfold Legal; infer_instance

/-- Each positive-duration work-ion operation has a single live physical owner, even when
other circuits, modules or gates request the same memory address later. -/
theorem owner_unique {ls uses} (legal : Legal ls uses) {a : Access} (ha : a ∈ uses) :
    ∃ l ∈ ls, Covers l a ∧ ∀ r ∈ ls, r.ion = a.ion → r.beginTime ≤ a.start →
      a.finish ≤ r.released → r = l := by
  obtain ⟨l,hl,cover⟩ := legal.2.2 a ha
  refine ⟨l,hl,cover,?_⟩
  intro r hr ion begin finish
  by_contra diff
  obtain ⟨eq,ready,active,release,_⟩ := cover
  have same := congrArg (fun p : Nat × Nat × Nat ↦ p.2.2) eq
  have prior := (legal.1 l hl).1
  rcases legal.2.1 r hr l hl diff (ion.trans same.symm) with first | later <;> omega

structure Event extends RawExecution.Event where
  parents : List String
  deriving FromJson

structure Timed where
  e : Event
  start : Nat
  packet : Packet

def Timed.finish (t : Timed) := t.start + t.e.ns

private def uniqueEvent (ts : List Timed) (predicate : Event → Bool) : Except String Timed := do
  let [x] := ts.filter (fun t ↦ predicate t.e) | throw "missing or duplicate factory lifetime event"
  return x

private def endpointLease (ts : List Timed) (factory : Timed) (i m ion : Nat) :
    Except String {lease : Lease // lease.job = i ∧ lease.module = m ∧ lease.ion = ion} := do
  let localEvent := fun (kind : String) ↦ uniqueEvent ts fun e ↦
    e.kind == kind && e.job == some i && e.module == some m
  let read ← localEvent "measure"
  let reset ← localEvent "reset"
  let ret ← uniqueEvent ts (·.key == s!"returned/{i}/{m}")
  unless ret.e.kind == "returned" && ret.e.job == some i && ret.e.parents == [reset.e.key] &&
      ret.e.ns == 0 && ret.start == reset.finish do throw "lease release differs from its reset"
  return ⟨⟨i,m,ion,factory.start,factory.finish,read.start,read.finish,reset.start,ret.start⟩,
    rfl,rfl,rfl⟩

/-- This list comes from the raw target. In particular, transport and a reset of an observed
zero still touch their work ion even though their quantum packets can be empty. -/
private def localIons : QCCD.Dynamic.HardwareInstruction → List Nat
  | .transport moves => moves.map (·.ion)
  | .pulse op _ _ => match op.pulse with
    | .r ion .. => [ion]
    | .ms c t _ => [c,t]
  | .readout _ ion .. | .pump _ ion .. => [ion]
  | _ => []

structure ScheduledDelivery (l : RawExecution.Layout) (n : Nat) where
  job : Json
  packet : List Op
  delivery : Delivery l job n packet
  left : Lease
  right : Lease
  leftIon : left.ion = (delivery.f 0).val
  rightIon : right.ion = (delivery.f 1).val
  leftModule : left.module = delivery.modules.1
  rightModule : right.module = delivery.modules.2
  sameJob : left.job = right.job

def halves {l n} (ds : List (ScheduledDelivery l n)) := ds.flatMap fun d ↦ [d.left,d.right]

structure Schedule where
  layout : RawExecution.Layout
  n : Nat
  deliveries : List (ScheduledDelivery layout n)
  uses : List Access
  legal : Legal (halves deliveries) uses

def admitSchedule (ends : List RawExecution.Endpoint) (branch : Json) : Except String Schedule := do
  let clock ← branch.getObjVal? "clock"
  let run ← clock.getObjVal? "circuit"
  let jobs ← run.getObjValAs? (List Json) "jobs"
  let l : RawExecution.Layout := ⟨← (← run.getObjVal? "machine").getObjValAs? (List Nat) "homes",
    ← branch.getObjValAs? (List (Nat × Nat)) "work"⟩
  let n := l.homes.length + l.work.length + l.homes.length
  let events ← clock.getObjValAs? (List Event) "nodes"
  let starts ← branch.getObjValAs? (List Nat) "starts"
  let packets ← branch.getObjValAs? (List Packet) "packets"
  unless events.length == starts.length && starts.length == packets.length do
    throw "incomplete factory clock"
  let ts := ((events.zip starts).zip packets).map fun ((e,t),p) ↦ (⟨e,t,p⟩ : Timed)
  unless ts.all (fun t ↦ t.e.key == t.packet.key) do throw "packet belongs to another event"
  let mut ds := []
  for (job,i) in jobs.zipIdx do
    if (← job.getObjVal? "prep") == Json.null then continue
    let marker ← uniqueEvent ts (·.key == s!"pair/{i}")
    unless marker.e.kind == "factory" && marker.e.job == some i do throw "wrong factory owner"
    let d ← bindDelivery l job n marker.packet.ops
    let ⟨left,jl,ml,hl⟩ ← endpointLease ts marker i d.modules.1 (d.f 0).val
    let ⟨right,jr,mr,hr⟩ ← endpointLease ts marker i d.modules.2 (d.f 1).val
    ds := (⟨job,marker.packet.ops,d,left,right,hl,hr,ml,mr,jl.trans jr.symm⟩ :
      ScheduledDelivery l n) :: ds
  unless ds.length == (ts.filter (·.e.kind == "factory")).length do throw "unclaimed factory"
  let mut uses := []
  for t in ts do
    let some m := t.e.module | continue
    if t.e.kind == "init" || t.e.kind == "cool" then continue
    let i ← RawExecution.required "unowned local instruction" t.e.job
    let id ← RawExecution.required "unbound local instruction" t.e.instruction
    let ep ← RawExecution.required "unknown module" (ends.find? (·.module == m))
    let raw ← RawExecution.required "unknown instruction" ep.execution.instructions[id-1]?
    for q in localIons raw do
      if q < (l.residents m).length then continue
      uses := (⟨i,m,← l.operand m q,t.e.kind,t.start,t.finish⟩ : Access) :: uses
  let ⟨safe⟩ ← ensure (Legal (halves ds) uses) "work-ion access outside its owner's factory lifetime"
  return ⟨l,n,ds,uses,safe⟩

end QCCD.Distributed.FactoryHandoff
