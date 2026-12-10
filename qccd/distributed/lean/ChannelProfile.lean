import ServiceMargin

/-! Select an installed pulse program by exact completion time under optical-channel bounds. -/
namespace QCCD.Distributed.ChannelProfile

open Lean ServiceMargin SequenceBudget NativeSequence RoutedSequence

structure Profile where
  defaultNs : Nat
  channels : List (Nat × Nat)
  deriving FromJson, ToJson

def Profile.bound (p : Profile) (channel : Nat) : Nat :=
  (p.channels.lookup channel).getD p.defaultNs

abbrev Command := RetryClock.Command NetworkRetiming.Resource

/-- A Bell command must reserve one optical channel in the original QCCDCert resource clock. -/
def channel (c : Command) : Option Nat := do
  let [key] := c.base.resources.filterMap (fun
    | .inl s => if s.startsWith "optical/" then some s else none
    | .inr _ => none) | none
  let n ← (key.drop 8).toString.toNat?
  guard (key == s!"optical/{n}")
  return n

def prices (p : Profile) (a : ServiceMargin.Arm) : List (Nat × Nat) :=
  a.code.filterMap fun c ↦ do return (← c.factory, p.bound (← channel c))

def price (p : Profile) (a : ServiceMargin.Arm) : ServiceMargin.Arm :=
  let bounds := prices p a
  let high := fun j ↦ (bounds.lookup j).getD p.defaultNs
  ⟨a.code, high, physical a.code high, rfl⟩

def reserves (p : Profile) (a : ServiceMargin.Arm) : Bool :=
  a.code.all fun c ↦ match c.factory with
    | none => true
    | some j => (channel c).map p.bound == some (a.high j)

def installed (p : Profile) (bs : Tables) := bs.map (List.map (price p))

/-- Every Bell request in an admitted arm has exactly the cap of its physical reservation. -/
theorem reservation {p a c j} (ok : reserves p a) (hc : c ∈ a.code) (hj : c.factory = some j) :
    ∃ k, channel c = some k ∧ a.high j = p.bound k := by
  have h := List.all_eq_true.mp ok c hc
  simp [hj] at h
  obtain ⟨k,hk,eq⟩ := h
  exact ⟨k,hk,eq.symm⟩

def finish (bs : Tables) := (bs.map peak).sum

/-- The reported finish is attained, and dominates all independently shorter requests
on every signed execution of this native block sequence. -/
theorem exact {bs : Tables} (filled : ∀ row ∈ bs, row ≠ []) :
    Runtime bs (finish bs) ∧ ∀ t, Runtime bs t → t ≤ finish bs :=
  ⟨attain bs filled, fun _ h ↦ runtime_le h⟩

structure Critical (row : List ServiceMargin.Arm) where
  index : Nat
  ticks : Nat
  atIndex : row[index]?.map (·.ticks) = some ticks
  maximum : ticks = peak row

def critical : (row : List ServiceMargin.Arm) → row ≠ [] → Critical row
  | [], ne => False.elim (ne rfl)
  | [a], _ => ⟨0,a.ticks,rfl,by simp [peak]⟩
  | a :: b :: tail, _ =>
    let next := critical (b :: tail) (by simp)
    if h : next.ticks ≤ a.ticks then
      ⟨0,a.ticks,rfl,by change _ = max _ _; rw [← next.maximum, max_eq_left h]⟩
    else ⟨next.index+1,next.ticks,next.atIndex,by
      change _ = max _ _
      rw [← next.maximum, max_eq_right (Nat.le_of_lt (Nat.lt_of_not_ge h))]⟩

def replay : Tables → List Nat → Option Nat
  | [], [] => some 0
  | b :: bs, i :: is => do
    let a ← b[i]?
    return physical a.code a.high + (← replay bs is)
  | _, _ => none

def trace : (bs : Tables) → (∀ b ∈ bs, b ≠ []) →
    {indices : List Nat // replay bs indices = some (finish bs)}
  | [], _ => ⟨[], rfl⟩
  | row :: bs, filled =>
    let head := critical row (filled _ List.mem_cons_self)
    let rest := trace bs (fun b hb ↦ filled b (List.mem_cons_of_mem _ hb))
    ⟨head.index :: rest.val, by
      have h := head.atIndex.trans (congrArg some head.maximum)
      cases slot : row[head.index]? with
      | none => simp [slot] at h
      | some a =>
        have eq : a.ticks = peak row := by simpa [slot] using h
        simp [replay, slot, rest.property, ← a.priced, eq, finish]⟩

structure Row (s : EndpointSemantics.UnitarySource) (p : Profile) where
  input : Json
  native : ServiceMargin.Installed s
  linked : readInstalled s input = .ok native
  table : Tables
  priced : table = installed p (native.program.blocks.map Bank.timing)
  bounds : table.all (fun b ↦ b.all (reserves p)) = true
  filled : ∀ b ∈ table, b ≠ []

def readRow (s : EndpointSemantics.UnitarySource) (p : Profile) (input : Json) :
    Except String {r : Row s p // r.input = input} := do
  match h : readInstalled s input with
  | .error e => throw e
  | .ok n =>
    let table := installed p (n.program.blocks.map Bank.timing)
    if ok : table.all (fun b ↦ b.all (reserves p)) then
      return ⟨⟨input,n,h,table,rfl,ok,by
        intro b hb
        obtain ⟨base, hm, rfl⟩ := List.mem_map.mp hb
        obtain ⟨bank, _, rfl⟩ := List.mem_map.mp hm
        simpa using bank.nonempty⟩,rfl⟩
    throw "inconsistent or missing native optical reservation for a Bell request"

def readRows (s : EndpointSemantics.UnitarySource) (p : Profile) (xs : List Json) :
    Except String {rs : List (Row s p) // rs.map Row.input = xs} := do
  match xs with
  | [] => return ⟨[], rfl⟩
  | x :: xs =>
    let r ← readRow s p x
    let rest ← readRows s p xs
    return ⟨r.val :: rest.val, by simp [r.property, rest.property]⟩

def Row.cost {s p} (r : Row s p) := finish r.table

theorem Row.channel_bound {s p b a c j} (r : Row s p) (hb : b ∈ r.table) (ha : a ∈ b)
    (hc : c ∈ a.code) (hj : c.factory = some j) :
    ∃ k, channel c = some k ∧ a.high j = p.bound k :=
  reservation (List.all_eq_true.mp (List.all_eq_true.mp r.bounds b hb) a ha) hc hj

def Row.report {s p} (r : Row s p) : Json :=
  Json.mkObj [("worstNs", toJson r.cost), ("armIndices", toJson (trace r.table r.filled).val)]

def choose {s p} (rs : List (Row s p)) :=
  rs.zipIdx.argmin (fun pair ↦ pair.1.cost)

/-- Minimum worst completion time across precisely the submitted controllers. -/
theorem optimal {s p} {rs : List (Row s p)} {r i} (pick : choose rs = some (r,i)) :
    rs[i]? = some r ∧ ∀ alt ∈ rs, r.cost ≤ alt.cost := by
  have h : (r,i) ∈ rs.zipIdx.argmin (fun pair ↦ pair.1.cost) := pick
  refine ⟨List.mem_zipIdx_iff_getElem?.mp (List.argmin_mem h), ?_⟩
  intro alt member
  obtain ⟨j, hj⟩ := List.mem_iff_getElem?.mp member
  have member' : (alt,j) ∈ rs.zipIdx := List.mem_zipIdx_iff_getElem?.mpr hj
  exact List.le_of_mem_argmin (f := fun pair : Row s p × Nat ↦ pair.1.cost) member' h

structure Decision (file : Json) where
  source : EndpointSemantics.UnitarySource
  parsed : SelectedController.parseSource file = .ok source
  profile : Profile
  supplied : file.getObjValAs? Profile "profile" = .ok profile
  rows : List (Row source profile)
  inputs : file.getObjValAs? (List Json) "candidates" = .ok (rows.map Row.input)
  index : Nat
  winner : Row source profile
  selected : choose rows = some (winner,index)

def read (file : Json) : Except String (Decision file) := do
  unless (← file.getObjValAs? String "format") == "qccd.channel-profile.v1" do
    throw "unknown optical-channel profile format"
  match hs : SelectedController.parseSource file, hp : file.getObjValAs? Profile "profile",
      hc : file.getObjValAs? (List Json) "candidates" with
  | .ok s, .ok p, .ok xs =>
    unless (p.channels.map Prod.fst).Nodup do throw "duplicate optical channel bound"
    let rs ← readRows s p xs
    match hw : choose rs.val with
    | none => throw "empty controller comparison"
    | some (winner,index) =>
      return ⟨s,hs,p,hp,rs.val,hc.trans (congrArg Except.ok rs.property.symm),index,winner,hw⟩
  | .error e, _, _ | _, .error e, _ | _, _, .error e => throw e

def Decision.report {f} (d : Decision f) : Json :=
  Json.mkObj [("theorem", toJson (toString ``optimal)), ("selectedInput", toJson d.index),
    ("controllers", toJson (d.rows.map Row.report))]

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f receipt} (ok : verifyFile f = .ok receipt) :
    ∃ d : Decision f, read f = .ok d ∧ receipt = d.report ∧
      d.rows[d.index]? = some d.winner ∧ ∀ r ∈ d.rows,
        Implements r.native.program.blocks d.source ∧ d.winner.cost ≤ r.cost ∧
        Runtime r.table r.cost ∧ (∀ t, Runtime r.table t → t ≤ r.cost) ∧
        replay r.table (trace r.table r.filled).val = some r.cost := by
  cases h : read f with
  | error e => simp [verifyFile, h, Bind.bind, Except.bind] at ok
  | ok d =>
    have best := optimal d.selected
    exact ⟨d,rfl,by simpa [verifyFile, h, Bind.bind, Except.bind, Pure.pure, Except.pure]
      using ok.symm,best.1,fun r hr ↦ ⟨r.native.program.correct,best.2 r hr,
      (exact r.filled).1,(exact r.filled).2,(trace r.table r.filled).property⟩⟩

end QCCD.Distributed.ChannelProfile

open Lean QCCD.Distributed.ChannelProfile in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CHANNEL_PROFILE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
