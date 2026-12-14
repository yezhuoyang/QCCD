import JointItinerary
import FeedbackPlacement
import Mathlib.Data.List.MinMax

/-! Select resident seats before observing the feedback that determines each local program. -/
namespace QCCD.Distributed.ResidentItineraries

open Dynamic Lean
open FeedbackPlacement (Opt)

structure Request where
  endpoint : ResidentRouting.Problem
  rules : Dynamic.RuleSet
  deriving FromJson

structure Branch where
  machine : JointItinerary.Machine
  starts : List Placement

def branch (input : Request) : Except String Branch := do
  let p := input.endpoint
  let r := p.toRequest
  unless decide (DeviceWellFormed r.device) && input.rules.all (ruleWellFormed r.device) &&
      p.residentCount ≤ r.source.qubits && p.residentSites.Nodup &&
      r.trips.all (fun t ↦ p.residentCount ≤ t.ion) do throw "invalid native placement problem"
  let ss ← EndpointRouteSearch.stages r
  let tasks ← ss.mapM (JointItinerary.prepare r input.rules)
  return ⟨⟨r.device,r.source.qubits,r.source.bits,tasks⟩,ResidentRouting.origins p⟩

def Valid (b : Branch) (p : Placement) :=
  PlacementValid b.machine.device.base.geometry (General.circuit b.machine.ions) p

/-- One admissible route from the shared initial placement, charged once per joint packet. -/
def Runs (b : Branch) (p : Placement) (n : Nat) : Prop :=
  p ∈ b.starts ∧ Valid b p ∧ ∃ xs dest,
    JointItinerary.Walk b.machine p xs (b.machine.tasks.length,dest) ∧
    xs.countP Option.isSome = n

private def one (b : Branch) (p : Placement) : Opt (fun (_ : Unit) n ↦ Runs b p n) := by
  if hp : p ∈ b.starts then
    if valid : PlacementValid b.machine.device.base.geometry (General.circuit b.machine.ions) p then
      match JointItinerary.route b.machine p valid with
      | .unreachable absent =>
        exact .impossible fun _ _ ⟨_,_,_,_,walk,_⟩ ↦ absent walk
      | .routed xs dest walk least =>
        exact .best () _ ⟨hp,valid,xs,dest,walk,rfl⟩ fun _ _ ⟨_,_,_,_,other,eq⟩ ↦ eq ▸ least other
    else exact .impossible fun _ _ h ↦ valid h.2.1
  else exact .impossible fun _ _ h ↦ hp h.1

inductive Family (p : Placement) : List Branch → List Nat → Nat → Prop where
  | nil : Family p [] [] 0
  | cons : Runs b p n → Family p bs ns k → Family p (b::bs) (n::ns) (max n k)

private def family (p : Placement) : (bs : List Branch) → Opt (Family p bs)
  | [] => .best [] 0 .nil (fun _ _ _ ↦ Nat.zero_le _)
  | b :: bs => match one b p with
    | .impossible no => .impossible fun _ _ h ↦ by cases h with | cons x _ => exact no () _ x
    | .best _ n ok lower => match family p bs with
      | .impossible no => .impossible fun _ _ h ↦ by cases h with | cons _ y => exact no _ _ y
      | .best ns k hy rest => .best (n::ns) (max n k) (.cons ok hy) (by
        intro _ _ h
        cases h with | cons x y => exact max_le_max (lower () _ x) (rest _ _ y))

structure Candidate where
  initial : Placement
  costs : List Nat
  worst : Nat
  deriving ToJson

private def candidate (bs : List Branch) (p : Placement) : Option Candidate :=
  match family p bs with
  | .impossible _ => none
  | .best ns k _ _ => some ⟨p,ns,k⟩

private theorem attained {bs p row} (hit : candidate bs p = some row) :
    row.initial = p ∧ Family p bs row.costs row.worst := by
  unfold candidate at hit
  split at hit
  · contradiction
  · cases hit
    exact ⟨rfl,by assumption⟩

private theorem dominates {bs p ns k} (possible : Family p bs ns k) :
    ∃ row, candidate bs p = some row ∧ row.worst ≤ k := by
  cases eq : family p bs with
  | impossible no => exact (no _ _ possible).elim
  | best ns n ok lower =>
    exact ⟨⟨p,ns,n⟩,by simp [candidate,eq],lower _ _ possible⟩

/-- Minimize the maximum number of shuttle events across every supplied feedback variant.
Every layout in the first branch is considered; all other variants must admit the same start. -/
def minimax (b : Branch) (bs : List Branch) :
    Opt (fun (v : Placement × List Nat) n ↦ Family v.1 (b::bs) v.2 n) := by
  let rows := b.starts.filterMap (candidate (b::bs))
  have compete {p ns k} (h : Family p (b::bs) ns k) : ∃ row ∈ rows, row.worst ≤ k := by
    have mem : p ∈ b.starts := by cases h with | cons x _ => exact x.1
    obtain ⟨row,eq,le⟩ := dominates h
    exact ⟨row,List.mem_filterMap.mpr ⟨p,mem,eq⟩,le⟩
  match eq : rows.argmin Candidate.worst with
  | none =>
    have empty := List.argmin_eq_none.mp eq
    exact .impossible fun _ _ h ↦ by simpa [empty] using compete h
  | some row =>
    have member : row ∈ rows.argmin Candidate.worst := eq
    have ok : Family row.initial (b::bs) row.costs row.worst := by
      obtain ⟨p,_,chosen⟩ := List.mem_filterMap.mp (List.argmin_mem member)
      obtain ⟨pos,h⟩ := attained chosen
      exact pos.symm ▸ h
    refine .best (row.initial,row.costs) row.worst ok ?_
    intro _ _ h
    obtain ⟨other,mem,le⟩ := compete h
    exact (le_of_not_gt (List.not_lt_of_mem_argmin mem member)).trans le

def solve (inputs : List Request) : Except String Json := do
  let b :: bs ← inputs.mapM branch | throw "empty local feedback family"
  let info := [("theorem",toJson (toString ``minimax)),("placements",toJson b.starts.length)]
  match minimax b bs with
  | .impossible _ => return Json.mkObj (("status","unreachable") :: info)
  | .best (p,ns) k _ _ => return Json.mkObj (info ++ [("status",toJson "routed"),("initial",toJson p),
      ("branchEvents",toJson ns),("worstEvents",toJson k)])

end QCCD.Distributed.ResidentItineraries

open Lean QCCD.Distributed.ResidentItineraries in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RESIDENT_ITINERARIES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
