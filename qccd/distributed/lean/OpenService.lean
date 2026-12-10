import DurationComparison

/-! Sharp directed timing differences for native calendars with independently unbounded
Bell preparation times. The result supplies an attaining history or an unbounded ray. -/
namespace QCCD.Distributed.OpenService

open DurationComparison SymbolicClock

private theorem sum_support (xs : List Nat) (h : xs.Nodup) (f : Nat → Nat) :
    (xs.map f).sum = ∑ i ∈ xs.toFinset, f i := by
  induction xs with
  | nil => simp
  | cons a rest ih =>
    obtain ⟨fresh, tail⟩ := List.nodup_cons.mp h
    simp [Finset.sum_insert, fresh, ih tail]

def spike (base : Nat → Nat) (t : Term) (height i : Nat) :=
  base i + if i ∈ t.jobs then height else 0

private theorem at_spike (base : Nat → Nat) (u t : Term) (h : u.jobs.Nodup) (k : Nat) :
    u.eval (spike base t k) = u.eval base + (u.jobs.toFinset ∩ t.jobs.toFinset).card * k := by
  simp only [Term.eval, sum_support _ h, spike, Finset.sum_add_distrib, ← Nat.add_assoc]
  congr 1
  rw [← Finset.sum_filter]
  have same : u.jobs.toFinset.filter (fun i ↦ i ∈ t.jobs) = u.jobs.toFinset ∩ t.jobs.toFinset := by
    ext; simp
  simp [same]

private theorem separates {base : Nat → Nat} {u t : Term} (simple : u.jobs.Nodup)
    (miss : ¬t.jobs.toFinset ⊆ u.jobs.toFinset) {k slack} (large : u.eval base + slack < k) :
    u.eval (spike base t k) + slack < t.jobs.toFinset.card * k := by
  have strict : u.jobs.toFinset ∩ t.jobs.toFinset ⊂ t.jobs.toFinset :=
    Finset.ssubset_iff_subset_ne.mpr ⟨Finset.inter_subset_right, fun eq ↦
      miss (eq ▸ Finset.inter_subset_left)⟩
  have grow := Nat.mul_le_mul_right k (Nat.succ_le_of_lt (Finset.card_lt_card strict))
  rw [Nat.succ_mul] at grow
  rw [at_spike base u t simple]
  omega

private theorem increments {base d : Nat → Nat} (floor : ∀ i, base i ≤ d i) (a : Term)
    (simple : a.jobs.Nodup) :
    a.eval d = a.eval base + ∑ i ∈ a.jobs.toFinset, (d i - base i) := by
  let extra i := d i - base i
  have eq : d = fun i ↦ base i + extra i := funext fun i ↦ by dsimp [extra]; have := floor i; omega
  conv_lhs => rw [eq]
  simp only [Term.eval, sum_support _ simple, Finset.sum_add_distrib, extra, Nat.add_assoc]

def gradient (base : Nat → Nat) (y : Time) (t : Term) (slack : Nat) :=
  spike base t (y.eval base + slack + 1)

inductive Result (base : Nat → Nat) (x y : Time) where
  /-- Cross-addition retains a negative worst difference when one design is strictly faster. -/
  | sharp (t : Term) (bound : ∀ d, (∀ i, base i ≤ d i) →
      let w := gradient base y t 0
      x.eval d + y.eval w ≤ x.eval w + y.eval d)
  | unlimited (t : Term) (ray : ∀ k, let w := gradient base y t k
      y.eval w + k < x.eval w)

private def critical (x : Time) (d : Nat → Nat) :
    {t : Term // t ∈ leaves x ∧ t.eval d = x.eval d} :=
  match x with
  | .path t => ⟨t, by simp [leaves, Time.eval]⟩
  | .join a b =>
    if h : a.eval d ≤ b.eval d then
      let ⟨t, mem, attains⟩ := critical b d
      ⟨t, List.mem_append_right _ mem, attains.trans (Nat.max_eq_right h).symm⟩
    else
      let ⟨t, mem, attains⟩ := critical a d
      ⟨t, List.mem_append_left _ mem, attains.trans (Nat.max_eq_left (by omega)).symm⟩

private def termResult (base : Nat → Nat) (t : Term) (y : Time)
    (st : t.jobs.Nodup) (sy : ∀ u ∈ leaves y, u.jobs.Nodup) : Result base (.path t) y := by
  let w := gradient base y t 0
  let ⟨u, mem, wins⟩ := critical y w
  have wt : t.eval w = t.eval base + t.jobs.toFinset.card * (y.eval base + 1) := by
    simpa [w, gradient] using at_spike base t t st (y.eval base + 1)
  if cover : t.jobs.toFinset ⊆ u.jobs.toFinset then
    have wu : u.eval w = u.eval base + t.jobs.toFinset.card * (y.eval base + 1) := by
      simpa [w, gradient, Finset.inter_eq_right.mpr cover] using at_spike base u t (sy _ mem) (y.eval base + 1)
    apply Result.sharp t
    intro d floor
    change t.eval d + y.eval w ≤ t.eval w + y.eval d
    have grows := Finset.sum_le_sum_of_subset (f := fun i ↦ d i - base i) cover
    dsimp only at grows
    have ut := increments floor u (sy _ mem)
    have cap := leaf_le y mem d
    rw [increments floor t st]
    omega
  else
    have small := separates (base := base) (sy _ mem) cover (slack := 0)
      (k := y.eval base + 1) (by have := leaf_le y mem base; omega)
    change u.eval w + 0 < _ at small
    have absent : ∀ v ∈ leaves y, ¬t.jobs.toFinset ⊆ v.jobs.toFinset := by
      intro v hv covers
      have eq := at_spike base v t (sy _ hv) (y.eval base + 1)
      rw [Finset.inter_eq_right.mpr covers] at eq
      change v.eval w = _ at eq
      have := leaf_le y hv w
      omega
    apply Result.unlimited t
    intro k
    let d := gradient base y t k
    obtain ⟨v, hv, att⟩ := attaining y d
    have lt := separates (base := base) (sy _ hv) (absent v hv) (slack := k)
      (k := y.eval base + k + 1) (by have := leaf_le y hv base; omega)
    have eq := at_spike base t t st (y.eval base + k + 1)
    rw [Finset.inter_self] at eq
    change t.eval d = _ at eq
    change v.eval d + k < _ at lt
    change y.eval d + k < t.eval d
    omega

def classify (base : Nat → Nat) (x y : Time) (sx : ∀ t ∈ leaves x, t.jobs.Nodup)
    (sy : ∀ t ∈ leaves y, t.jobs.Nodup) : Result base x y :=
  match x with
  | .path t => termResult base t y (sx t (by simp [leaves])) sy
  | .join a b => by
    cases classify base a y (fun t ht ↦ sx t (List.mem_append_left _ ht)) sy with
    | unlimited t ray =>
      exact .unlimited t fun k ↦ (ray k).trans_le (Nat.le_max_left ..)
    | sharp t left =>
      cases classify base b y (fun u hu ↦ sx u (List.mem_append_right _ hu)) sy with
      | unlimited u ray =>
        exact .unlimited u fun k ↦ (ray k).trans_le (Nat.le_max_right ..)
      | sharp u right =>
        let v := gradient base y t 0
        let w := gradient base y u 0
        if h : a.eval v + y.eval w ≤ b.eval w + y.eval v then
          apply Result.sharp u
          intro d floor
          have ha := left d floor
          have hb := right d floor
          change a.eval d + y.eval v ≤ a.eval v + y.eval d at ha
          change b.eval d + y.eval w ≤ b.eval w + y.eval d at hb
          change max (a.eval d) (b.eval d) + y.eval w ≤ max (a.eval w) (b.eval w) + y.eval d
          omega
        else
          apply Result.sharp t
          intro d floor
          have ha := left d floor
          have hb := right d floor
          change a.eval d + y.eval v ≤ a.eval v + y.eval d at ha
          change b.eval d + y.eval w ≤ b.eval w + y.eval d at hb
          change max (a.eval d) (b.eval d) + y.eval v ≤ max (a.eval v) (b.eval v) + y.eval d
          omega


inductive ClockBound (base : Nat → Nat) (p q : Profile m) where
  | finite (w : Nat → Nat) (admitted : ∀ i, base i ≤ w i)
      (bound : ∀ d, (∀ i, base i ≤ d i) →
        physical m p.code d + physical m q.code w ≤ physical m p.code w + physical m q.code d)
  | unlimited (jobs : List Nat) (offset : Nat)
      (ray : ∀ k, let w := fun i ↦ base i + if i ∈ jobs then offset + k + 1 else 0
        physical m q.code w + k < physical m p.code w)

/-- An exact worst signed completion-time difference, or a constructive counterexample
for every proposed finite bound, on the original timed event semantics. -/
def compareClocks (base : Nat → Nat) (p q : Profile m) : ClockBound base p q := by
  have ep (d) : p.time.eval d = physical m p.code d := p.exactClock ▸ metric_exact _ _ _
  have eq (d) : q.time.eval d = physical m q.code d := q.exactClock ▸ metric_exact _ _ _
  cases classify base p.time q.time p.simple q.simple with
  | sharp t bound =>
    refine .finite (gradient base q.time t 0) (fun i ↦ Nat.le_add_right ..) ?_
    intro d floor
    simpa only [ep, eq] using bound d floor
  | unlimited t ray =>
    refine .unlimited t.jobs (q.time.eval base) ?_
    intro k
    simpa only [gradient, spike, ep, eq] using ray k

open Lean

def report {base : Nat → Nat} (p q : Profile m) (ids : List Nat) (probe : Nat)
    (answer : ClockBound base p q) : Json := Id.run do
  let witness (d : Nat → Nat) :=
    [("durations", toJson (ids.map fun i ↦ (i, d i))),
     ("leftNs", toJson (physical m p.code d)), ("rightNs", toJson (physical m q.code d))]
  match answer with
  | .finite w _ _ =>
    let gap : Int := (physical m p.code w : Int) - physical m q.code w
    return Json.mkObj ([("status", toJson "finite"), ("maximumDifferenceNs", toJson gap)] ++ witness w)
  | .unlimited jobs offset _ =>
    let w i := base i + if i ∈ jobs then offset + probe + 1 else 0
    return Json.mkObj ([("status", toJson "unbounded"), ("raisedJobs", toJson jobs),
      ("offsetNs", toJson offset), ("probeNs", toJson probe)] ++ witness w)

structure Floor where
  job : Nat
  minimumNs : Nat
  deriving FromJson

def solve (j : Json) : Except String Json := do
  let raw ← j.getObjValAs? (List (List RetryClock.Step)) "plans"
  let [a, b] ← raw.mapM RetryClock.planOf | throw "expected two native issue orders"
  let floors ← j.getObjValAs? (List Floor) "floors"
  let probe ← j.getObjValAs? Nat "probeNs"
  let ids := floors.map Floor.job
  let ja := a.filterMap RetryClock.Command.factory
  let jb := b.filterMap RetryClock.Command.factory
  unless ids.Nodup && ja.Nodup && jb.Nodup && (ja ++ jb).all ids.contains &&
      ids.all (ja ++ jb).contains do throw "service floors and native Bell requests disagree"
  let base i := ((floors.find? (fun f ↦ f.job == i)).map Floor.minimumNs).getD 0
  let objective := fun m ↦ do
    let p ← profile m 0 a
    let q ← profile m 1 b
    pure (Json.mkObj [("firstMinusSecond", report p q ids probe (compareClocks base p q)),
      ("secondMinusFirst", report q p ids probe (compareClocks base q p))])
  return Json.mkObj [("theorem", toJson (toString ``compareClocks)),
    ("dataReady", ← objective false), ("allReturned", ← objective true)]

end QCCD.Distributed.OpenService

open Lean QCCD.Distributed.OpenService in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPEN_SERVICE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind solve)).compress
