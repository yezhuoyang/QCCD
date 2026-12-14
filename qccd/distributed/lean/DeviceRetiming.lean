import DeviceSchedule

/-! Certify native device rules for whole ranges of instruction start times. Physical
observations are specialized to the actual placement and instruction. Only the clock
remains symbolic. Every successful range decision carries its proof. -/
namespace QCCD.Distributed.DeviceRetiming

open Lean QCCD.Dynamic DeviceSchedule

inductive Term where
  | lit (n : Nat)
  | clock
  | add (a b : Term)
  | sub (a b : Term)

def Term.val (t : Nat) : Term → Nat
  | .lit n => n
  | .clock => t
  | .add a b => a.val t + b.val t
  | .sub a b => a.val t - b.val t

def base (f : Dynamic.Frame) : QCCD.Native.NatExpr → Term
  | .start => .clock
  | .finish => .add .clock (.lit (1000*f.duration))
  | .add a b => .add (base f a) (base f b)
  | .sub a b => .sub (base f a) (base f b)
  | e => .lit (1000*evalBase f e)

def term (f : Dynamic.Frame) : Dynamic.NatExpr → Term
  | .base e => base f e
  | .add a b => .add (term f a) (term f b)
  | .sub a b => .sub (term f a) (term f b)
  | e => .lit (1000*evalNat f e)

theorem base_correct (f : Dynamic.Frame) (t : Nat) (e : QCCD.Native.NatExpr) :
    (base f e).val t = baseAt {f with start := t/1000} t e := by
  induction e <;> simp_all [base, Term.val, baseAt, evalBase]
  case occupancy phase _ => cases phase <;> rfl

theorem term_correct (f : Dynamic.Frame) (t : Nat) (e : Dynamic.NatExpr) :
    (term f e).val t = exprAt {f with start := t/1000} t e := by
  induction e <;> simp_all [term, Term.val, exprAt, evalNat, base_correct]
  all_goals rfl

/-- Coordinates are relative to the first nanosecond of the window. -/
structure Window where
  first : Nat
  span : Option Nat

def Window.In (w : Window) (x : Nat) : Prop := ∀ n ∈ w.span, x ≤ n

structure Line where
  slope : Int
  offset : Int
  deriving DecidableEq, Repr

def Line.atTick (l : Line) (x : Nat) := l.slope * (x : Int) + l.offset

def Line.plus (a b : Line) : Line := ⟨a.slope+b.slope, a.offset+b.offset⟩
def Line.minus (a b : Line) : Line := ⟨a.slope-b.slope, a.offset-b.offset⟩

theorem Line.plus_val (a b : Line) (x : Nat) :
    (a.plus b).atTick x = a.atTick x + b.atTick x := by
  simp [plus, atTick, Int.add_mul]; omega

theorem Line.minus_val (a b : Line) (x : Nat) :
    (a.minus b).atTick x = a.atTick x - b.atTick x := by
  simp [minus, atTick, Int.sub_mul]; omega

/-- Check both endpoints of a finite window; on an infinite tail check the slope. -/
def nonnegative (l : Line) (w : Window) :
    Option (PLift (∀ x, w.In x → 0 ≤ l.atTick x)) := do
  if h : 0 ≤ l.slope then
    if b : 0 ≤ l.offset then
      return ⟨fun x _ ↦ Int.add_nonneg (Int.mul_nonneg h (by omega)) b⟩
  else
    match eqn : w.span with
    | none => return ← none
    | some n =>
      if v : 0 ≤ l.atTick n then
        return ⟨by
          intro x hx
          have bound := hx n (by simp [eqn])
          have smaller := Int.mul_le_mul_of_nonpos_left (show l.slope ≤ 0 by omega)
            (show (x:Int) ≤ n by omega)
          unfold Line.atTick at v ⊢
          omega⟩
  none

abbrev Form (w : Window) (e : Term) :=
  {l : Line // ∀ x, w.In x → (e.val (w.first+x) : Int) = l.atTick x}

def form (w : Window) : (e : Term) → Option (Form w e)
  | .clock => some ⟨⟨1,w.first⟩, by intro x _; simp [Term.val, Line.atTick, Nat.cast_add]; omega⟩
  | .lit n => some ⟨⟨0,n⟩, by simp [Term.val, Line.atTick]⟩
  | .add a b => do
    let ⟨u,hu⟩ ← form w a
    let ⟨v,hv⟩ ← form w b
    return ⟨u.plus v, by intro x hx; simp [Term.val, Line.plus_val, hu x hx, hv x hx]⟩
  | .sub a b => do
    let ⟨u,hu⟩ ← form w a
    let ⟨v,hv⟩ ← form w b
    if let some h := nonnegative (u.minus v) w then
      return ⟨u.minus v, by
        intro x hx
        have ge := h.down x hx
        rw [Line.minus_val, ← hu x hx, ← hv x hx] at ge ⊢
        change ((a.val (w.first+x) - b.val (w.first+x) : Nat) : Int) = _
        omega⟩
    let h ← nonnegative (v.minus u) w
    return ⟨⟨0,0⟩, by
      intro x hx
      have le := h.down x hx
      rw [Line.minus_val, ← hv x hx, ← hu x hx] at le
      simp [Line.atTick,Term.val]; omega⟩


inductive Verdict (w : Window) (p : Nat → Prop) where
  | yes (h : ∀ x, w.In x → p x)
  | no (h : ∀ x, w.In x → ¬ p x)
  | unknown

def Verdict.congr {w p q} (v : Verdict w p) (eqn : ∀ x, p x ↔ q x) : Verdict w q :=
  match v with
  | .yes h => .yes fun x hx ↦ (eqn x).mp (h x hx)
  | .no h => .no fun x hx hp ↦ h x hx ((eqn x).mpr hp)
  | .unknown => .unknown

def Verdict.both {w p q} (a : Verdict w p) (b : Verdict w q) :
    Verdict w (fun x ↦ p x ∧ q x) :=
  match a,b with
  | .yes h,.yes k => .yes fun x hx ↦ ⟨h x hx,k x hx⟩
  | .no h,_ => .no fun x hx hp ↦ h x hx hp.1
  | _,.no h => .no fun x hx hp ↦ h x hx hp.2
  | _,_ => .unknown

def Verdict.either {w p q} (a : Verdict w p) (b : Verdict w q) :
    Verdict w (fun x ↦ p x ∨ q x) :=
  match a,b with
  | .yes h,_ => .yes fun x hx ↦ Or.inl (h x hx)
  | _,.yes h => .yes fun x hx ↦ Or.inr (h x hx)
  | .no h,.no k => .no fun x hx hp ↦ hp.elim (h x hx) (k x hx)
  | _,_ => .unknown

def Verdict.negate {w p} (a : Verdict w p) : Verdict w (fun x ↦ ¬ p x) :=
  match a with
  | .yes h => .no fun x hx hn ↦ hn (h x hx)
  | .no h => .yes h
  | .unknown => .unknown

def compareLe (w : Window) (a b : Term) :
    Verdict w (fun x ↦ a.val (w.first+x) ≤ b.val (w.first+x)) := Id.run do
  let some ⟨u,hu⟩ := form w a | return .unknown
  let some ⟨v,hv⟩ := form w b | return .unknown
  if let some h := nonnegative (v.minus u) w then
    return .yes fun x hx ↦ by
      have bound := h.down x hx
      rw [Line.minus_val, ← hv x hx, ← hu x hx] at bound
      omega
  if let some h := nonnegative ((u.minus v).minus ⟨0,1⟩) w then
    return .no fun x hx ↦ by
      have bound := h.down x hx
      simp only [Line.minus_val, ← hu x hx, ← hv x hx] at bound
      simp [Line.atTick] at bound
      omega
  return .unknown

def testRule (w : Window) (f : Dynamic.Frame) (r : Dynamic.Rule) :
    Verdict w (fun x ↦ ruleAt {f with start := (w.first+x)/1000} (w.first+x) r = true) :=
  match r with
  | .le a b => (compareLe w (term f a) (term f b)).congr
      (by intro x; simp [term_correct,ruleAt])
  | .eq a b =>
    ((compareLe w (term f a) (term f b)).both (compareLe w (term f b) (term f a))).congr
      (by intro x; simp [term_correct,ruleAt]; omega)
  | .and a b => ((testRule w f a).both (testRule w f b)).congr
      (by intro x; simp [ruleAt])
  | .or a b => ((testRule w f a).either (testRule w f b)).congr
      (by intro x; simp [ruleAt])
  | .not a => (testRule w f a).negate.congr (by intro x; simp [ruleAt])
  | .implies a b => ((testRule w f a).negate.either (testRule w f b)).congr
      (by intro x; simp [ruleAt])

/-- Possible affine pieces in absolute time, and points on either side of their
crossings. These guide the proof search; an omitted cut can only lose certification. -/
def crossings (a b : Line) : List Nat :=
  if a.slope == b.slope then [] else
    let root := (b.offset-a.offset) / (a.slope-b.slope)
    [root.toNat, (root+1).toNat, (root-1).toNat]

def pieces : Term → List Line × List Nat
  | .clock => ([⟨1,0⟩],[])
  | .lit n => ([⟨0,n⟩],[])
  | .add a b =>
    let (u,c) := pieces a
    let (v,d) := pieces b
    ((u.flatMap fun i ↦ v.map i.plus).eraseDups, c++d)
  | .sub a b =>
    let (u,c) := pieces a
    let (v,d) := pieces b
    ((⟨0,0⟩::u.flatMap fun i ↦ v.map i.minus).eraseDups,
      c++d++u.flatMap fun i ↦ v.flatMap (crossings i))

def cuts (f : Dynamic.Frame) : Dynamic.Rule → List Nat
  | .le a b | .eq a b =>
    let (u,c) := pieces (term f a)
    let (v,d) := pieces (term f b)
    c++d++u.flatMap fun i ↦ v.flatMap (crossings i)
  | .and a b | .or a b | .implies a b => cuts f a ++ cuts f b
  | .not a => cuts f a

def Holds (f : Dynamic.Frame) (r : Dynamic.Rule) (t : Nat) :=
  ruleAt {f with start := t/1000} t r = true

/-- Cover every integer nanosecond, including the unbounded final window. A point
where the rule fails is reported as a diagnostic; the caller still retains its
concrete schedule proof. -/
def cover (f : Dynamic.Frame) (r : Dynamic.Rule) (lo : Nat) (bounds : List Nat) :
    Except String (PLift (∀ t, lo ≤ t → Holds f r t)) := do
  if let .yes h := testRule ⟨lo,none⟩ f r then
    return ⟨fun t ht ↦ by
      have v := h (t-lo) (by simp [Window.In])
      simpa [Holds,Nat.add_sub_of_le ht] using v⟩
  unless ruleAt {f with start := lo/1000} lo r do throw s!"rule fails at {lo} ns"
  match bounds with
  | [] => throw s!"could not certify the clock interval from {lo} ns"
  | b::bs =>
    if hb : lo < b then
      let .yes h := testRule ⟨lo,some (b-lo-1)⟩ f r
        | throw s!"could not certify [{lo},{b}) ns"
      let rest ← cover f r b bs
      return ⟨by
        intro t ht
        if small : t < b then
          have v := h (t-lo) (by simp [Window.In]; omega)
          simpa [Holds,Nat.add_sub_of_le ht] using v
        else exact rest.down t (by omega)⟩
    else cover f r lo bs
termination_by bounds.length


/-- Physical serialization at device durations, with arbitrary gaps between commands. -/
inductive Ordered (h : DeviceSchedule.Hardware) : Nat → List HardwareInstruction → List Period → Prop
  | nil (previous) : Ordered h previous [] []
  | cons {previous ins code t times} (afterPrev : previous ≤ t)
      (tail : Ordered h (t+1000*instructionDuration h.device ins) code times) :
      Ordered h previous (ins::code) ((t,1000*instructionDuration h.device ins)::times)

inductive Stable (h : DeviceSchedule.Hardware) : Placement → Nat → List HardwareInstruction → Prop
  | nil (pos earliest) : Stable h pos earliest []
  | cons {pos earliest ins code}
      (legal : ∀ t, earliest ≤ t → LegalAt h pos ins t)
      (tail : Stable h (Dynamic.nextPlacement h.device pos ins)
        (earliest+1000*instructionDuration h.device ins) code) :
      Stable h pos earliest (ins::code)

/-- For every placement and circuit length, lane serialization at the calibrated
durations suffices to preserve all admitted device rules under arbitrary factory waits.
This includes the realized and disabled interpretations of conditional instructions. -/
theorem scheduled_of_retiming {h pos lo code} (safe : Stable h pos lo code)
    {previous times} (bound : lo ≤ previous) (timing : Ordered h previous code times) :
    Scheduled h pos previous code times := by
  induction safe generalizing previous times with
  | nil => cases timing; exact .nil _ _
  | cons legal rest ih =>
    cases timing with
    | cons order tail =>
      exact .cons order rfl (legal _ (bound.trans order))
        (ih (Nat.add_le_add_right (bound.trans order) _) tail)

def allRules (f : Dynamic.Frame) (lo : Nat) : (rules : Dynamic.RuleSet) →
    Except String (PLift (∀ t, lo ≤ t →
      rules.all (ruleAt {f with start := t/1000} t) = true))
  | [] => return ⟨by simp⟩
  | r :: rs => do
    let proof ← cover f r lo (((cuts f r).filter (lo < ·)).eraseDups.mergeSort)
    let rest ← allRules f lo rs
    return ⟨fun t ht ↦ Bool.and_eq_true_iff.mpr ⟨proof.down t ht,rest.down t ht⟩⟩

def stableLane (h : DeviceSchedule.Hardware) (pos : Placement) (lo serial : Nat) :
    (code : List HardwareInstruction) → Except String (PLift (Stable h pos lo code))
  | [] => return ⟨.nil _ _⟩
  | ins::tail => do
    if core : CoreLegal h.device h.qubits h.bits pos ins then
      let check (i : HardwareInstruction) :=
        allRules (Dynamic.stepFrame h.device pos i 0) lo h.rules
      let enabled ← (check ins).mapError (s!"instruction {serial}, enabled: {·}")
      let off ← (check (Dynamic.realize h.device false ins)).mapError
        (s!"instruction {serial}, disabled: {·}")
      let rest ← stableLane h (Dynamic.nextPlacement h.device pos ins)
        (lo + 1000*instructionDuration h.device ins) (serial+1) tail
      return ⟨.cons (fun t ht ↦ ⟨core, enabled.down t ht, off.down t ht⟩) rest.down⟩
    else throw s!"illegal native instruction {serial}"

def checkCase (j : Json) : Except String Json := do
  let count ← DeviceSchedule.checkCase j
  let mut lanes := #[]
  for ep in (← j.getObjValAs? (List Json) "endpoints") do
    let h ← ep.getObjValAs? DeviceSchedule.Hardware "hardware"
    let execution ← ep.getObjValAs? HardwareExecution "execution"
    let status := match stableLane h execution.initial 0 1 execution.instructions with
      | .ok _ => Json.null
      | .error why => Json.str why
    lanes := lanes.push (Json.mkObj [("module", toJson h.module),
      ("instructions", toJson execution.instructions.length), ("limitation", status)])
  return Json.mkObj [("instructions",toJson count), ("lanes",Json.arr lanes)]

def verifyFile (j : Json) : Except String Json := do
  let cases ← j.getObjValAs? (List Json) "cases"
  let rows ← cases.mapM checkCase
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.DeviceRetiming.scheduled_of_retiming"),
    ("cases",toJson rows)]

end QCCD.Distributed.DeviceRetiming

open Lean QCCD.Distributed.DeviceRetiming in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_DEVICE_RETIMING" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
