import AdaptiveExecution

/-! Prove resource ownership on the posted controller program after arbitrary changes in
factory latency. The event graph is the one actually issued on each feedback path. -/
namespace QCCD.Distributed.SlotReuse

open Lean FactoryHandoff

structure Command where
  key : String
  parents : List String
  deriving FromJson

inductive Before (cs : List Command) : String → String → Prop
  | parent {c p} (command : c ∈ cs) (edge : p ∈ c.parents) : Before cs p c.key
  | trans {a b c} : Before cs a b → Before cs b c → Before cs a c

theorem Before.sound {cs a b} (path : Before cs a b) (start finish : String → Nat)
    (duration : ∀ k, start k ≤ finish k)
    (parents : ∀ c ∈ cs, ∀ p ∈ c.parents, finish p ≤ start c.key) :
    finish a ≤ start b := by
  induction path with
  | parent hc hp => exact parents _ hc _ hp
  | trans left right ih jh => exact ih.trans ((duration _).trans jh)

/-- On a stopped run, only commands actually posted need a time or an honored edge. -/
theorem Before.prefix {cs a b} (path : Before cs a b) (posted : String → Prop)
    (start finish : String → Nat) (duration : ∀ k, posted k → start k ≤ finish k)
    (parents : ∀ c ∈ cs, posted c.key → ∀ p ∈ c.parents, posted p ∧ finish p ≤ start c.key)
    (issued : posted b) : posted a ∧ finish a ≤ start b := by
  induction path with
  | parent hc hp => exact parents _ hc issued _ hp
  | trans left right ih jh =>
    obtain ⟨middle,late⟩ := jh issued
    obtain ⟨early,bound⟩ := ih middle
    exact ⟨early,bound.trans ((duration _ middle).trans late)⟩

structure Past (cs : List Command) where
  key : String
  ancestors : List {k : String // Before cs k key}

/-- Each stored ancestor carries its path through actual posted dependencies. -/
def closure (cs : List Command) : Except String (List (Past cs)) := do
  let mut seen : List (Past cs) := []
  for hc : c in cs do
    if seen.any (·.key == c.key) then throw "duplicate command on slot timeline"
    let mut past : List {k : String // Before cs k c.key} := []
    for hp : p in c.parents do
      let some entry := seen.find? (·.key == p) | throw "missing posted predecessor"
      if same : entry.key = p then
        let edge := Before.parent hc hp
        past := ⟨p,edge⟩ :: past
        for pred in entry.ancestors do
          past := ⟨pred.val, .trans (same ▸ pred.property) edge⟩ :: past
      else throw "predecessor key mismatch"
    seen := ⟨c.key,past.eraseDups⟩ :: seen
  return seen

def reaches {cs} (table : List (Past cs)) (a b : String) : Bool :=
  table.any fun row ↦ row.key == b && row.ancestors.any (fun p ↦ p.val == a)

theorem reaches_sound {cs table a b} (h : @reaches cs table a b = true) : Before cs a b := by
  obtain ⟨row,_,hb,p,_,ha⟩ := (by
    simpa [reaches,List.any_eq_true] using h :
      ∃ row ∈ table, row.key = b ∧ ∃ p ∈ row.ancestors, p.val = a)
  subst a
  subst b
  exact p.property

abbrev Bindings := List ((Nat × Nat × Nat) × String)

def factory (job : Nat) := s!"pair/{job}"
def released (job module : Nat) := s!"returned/{job}/{module}"

def guarded {cs} (table : List (Past cs)) (bs : Bindings) (a : Access) : Bool :=
  (bs.lookup (a.module,a.start,a.finish)).any fun k ↦
    reaches table (factory a.job) k && reaches table k (released a.job a.module)

def separated {cs} (table : List (Past cs)) (l r : Lease) : Bool :=
  l.job == r.job || l.ion != r.ion || decide (r.beginTime < l.released) ||
    reaches table (released l.job l.module) (factory r.job)

/-- On any timetable respecting posted dependencies, every actual work-ion access is
inside its own lifetime, and successive owners of a physical ion cannot overlap. -/
theorem retimed_ownership {cs table bs} (s : Schedule)
    (guards : s.uses.all (guarded (cs := cs) table bs) = true)
    (apart : (halves s.deliveries).all (fun l ↦
      (halves s.deliveries).all (separated table l)) = true)
    (start finish : String → Nat) (duration : ∀ k, start k ≤ finish k)
    (parents : ∀ c ∈ cs, ∀ p ∈ c.parents, finish p ≤ start c.key) :
    (∀ a ∈ s.uses, ∃ k, bs.lookup (a.module,a.start,a.finish) = some k ∧
      finish (factory a.job) ≤ start k ∧ finish k ≤ start (released a.job a.module)) ∧
    (∀ l ∈ halves s.deliveries, ∀ r ∈ halves s.deliveries, l.job ≠ r.job → l.ion = r.ion →
      finish (released l.job l.module) ≤ start (factory r.job) ∨
      finish (released r.job r.module) ≤ start (factory l.job)) := by
  have order {a b} (h : reaches table a b = true) :=
    (reaches_sound h).sound start finish duration parents
  constructor
  · intro a ha
    have h := List.all_eq_true.mp guards a ha
    cases eqn : bs.lookup (a.module,a.start,a.finish) with
    | none => simp [guarded,eqn] at h
    | some k =>
      simp only [guarded,eqn,Option.any_some,Bool.and_eq_true] at h
      exact ⟨k,rfl,order h.1,order h.2⟩
  · intro l hl r hr diff ion
    have h := List.all_eq_true.mp (List.all_eq_true.mp apart l hl) r hr
    rcases s.legal.2.1 l hl r hr (fun eqn ↦ diff (eqn ▸ rfl)) ion with fwd | rev
    · exact Or.inl (order (by simpa [separated,diff,ion,Nat.not_lt.mpr fwd] using h))
    · have revh := List.all_eq_true.mp (List.all_eq_true.mp apart r hr) l hl
      exact Or.inr (order (by simpa [separated,Ne.symm diff,ion,Nat.not_lt.mpr rev] using revh))

/-- A partially issued controller may stop with work in flight. A posted native access still
has its own factory as a predecessor. A posted reacquisition has its prior return as a
predecessor, and posting a return accounts for *every* raw access of that owner. -/
theorem prefix_ownership {cs table bs} (s : Schedule)
    (guards : s.uses.all (guarded (cs := cs) table bs) = true)
    (apart : (halves s.deliveries).all (fun l ↦
      (halves s.deliveries).all (separated table l)) = true)
    (posted : String → Prop) (start finish : String → Nat)
    (duration : ∀ k, posted k → start k ≤ finish k)
    (parents : ∀ c ∈ cs, posted c.key → ∀ p ∈ c.parents, posted p ∧ finish p ≤ start c.key) :
    (∀ a ∈ s.uses, ∃ k, bs.lookup (a.module,a.start,a.finish) = some k ∧
      (posted k → posted (factory a.job) ∧ finish (factory a.job) ≤ start k) ∧
      (posted (released a.job a.module) → posted k ∧ finish k ≤ start (released a.job a.module))) ∧
    (∀ l ∈ halves s.deliveries, ∀ r ∈ halves s.deliveries, l.job ≠ r.job → l.ion = r.ion →
      l.released ≤ r.beginTime → posted (factory r.job) →
      posted (released l.job l.module) ∧ finish (released l.job l.module) ≤ start (factory r.job)) := by
  have prefixOrder {a b} (h : reaches table a b = true) :=
    (reaches_sound h).prefix posted start finish duration parents
  constructor
  · intro a ha
    have h := List.all_eq_true.mp guards a ha
    cases eqn : bs.lookup (a.module,a.start,a.finish) with
    | none => simp [guarded,eqn] at h
    | some k =>
      simp only [guarded,eqn,Option.any_some,Bool.and_eq_true] at h
      exact ⟨k,rfl,prefixOrder h.1,prefixOrder h.2⟩
  · intro l hl r hr diff ion prior
    have h := List.all_eq_true.mp (List.all_eq_true.mp apart l hl) r hr
    exact prefixOrder (by simpa [separated,diff,ion,Nat.not_lt.mpr prior] using h)

def checkBranch (c : AdaptiveExecution.Config) (programs j : Json) : Except String (Nat × Nat) := do
  let branch ← j.getObjVal? "branch"
  let r ← j.getObjValAs? Online.Run "run"
  let refs ← j.getObjValAs? (List (Nat × String)) "bindings"
  let ends ← refs.mapM fun (m,ref) ↦ do
    return (⟨m,← programs.getObjValAs? Dynamic.HardwareExecution ref⟩ : RawExecution.Endpoint)
  let s ← admitSchedule ends branch
  let nodes ← (← branch.getObjVal? "clock").getObjValAs? (List Event) "nodes"
  unless nodes.length == r.events.length do throw "native clock and issued path differ in length"
  let mut cs := #[]
  let mut bs : Bindings := []
  for (old,e) in r.events.zip nodes do
    let cmd ← fromJson? (α := Command) (← RawExecution.required "unknown command" c.commands[old.command]?)
    cs := cs.push cmd
    if let some m := e.module then
      if old.start < old.finish then bs := ((m,old.start,old.finish),cmd.key) :: bs
  unless (bs.map Prod.fst).Nodup do throw "ambiguous native access binding"
  let table ← closure cs.toList
  if guards : s.uses.all (guarded table bs) = true then
    let ls := halves s.deliveries
    if apart : ls.all (fun l ↦ ls.all (separated table l)) = true then
      have _ := retimed_ownership s guards apart
      have _ := prefix_ownership s guards apart
      let reused := ls.length - (ls.map Lease.ion).eraseDups.length
      return (s.uses.length,reused)
    throw "factory may reacquire a physical ion before its prior return"
  throw "native access can escape its own factory-to-return interval"

def verifyFile (j : Json) : Except String Json := do
  let _ ← AdaptiveExecution.verifyFile j
  let c ← fromJson? (α := AdaptiveExecution.Config) j
  let programs ← j.getObjVal? "programs"
  let rows ← (← j.getObjValAs? (List Json) "cases").mapM (checkBranch c programs)
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.SlotReuse.retimed_ownership"),
    ("prefixTheorem",toJson "QCCD.Distributed.SlotReuse.prefix_ownership"),
    ("paths",toJson rows.length),("accesses",toJson (rows.map Prod.fst).sum),
    ("reusedHalves",toJson (rows.map Prod.snd).sum)]

end QCCD.Distributed.SlotReuse

open Lean QCCD.Distributed.SlotReuse in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SLOT_REUSE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
