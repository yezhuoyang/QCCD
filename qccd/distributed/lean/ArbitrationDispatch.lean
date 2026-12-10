import Arbitration
import ParallelDispatch

namespace QCCD.Distributed.ArbitrationDispatch

open Lean FeedbackPolicy ParallelDispatch Arbitration BlockDispatch

private def splitCount : Tree → Nat
  | .leaf _ => 0
  | .fork _ _ left right => 1 + splitCount left + splitCount right

structure Entry where
  flags : List Bool
  program : Program
  cert : Certificate program []

def Entry.arm (e : Entry) := (e.flags,e.program)

private def attach : (tab : List (List Bool × Program)) → List Tree →
    Except String {rows : List Entry // rows.map Entry.arm = tab}
  | [], [] => return ⟨[],rfl⟩
  | (fs,p) :: rest, tree :: trees => do
    let cert ← Arbitration.check p [] tree
    let ⟨tail,same⟩ ← attach rest trees
    return ⟨⟨fs,p,cert⟩ :: tail,by simp [Entry.arm,same]⟩
  | _, _ => throw "arbitration proof needs one tree per signed native arm"

structure Bank where
  installed : Installed
  rows : List Entry
  aligned : rows.map Entry.arm = installed.bank.table

def Bank.allTight (b : Bank) := b.rows.all fun e ↦ e.cert.tight

structure Demand where
  bank : Bank
  flags : List Bool
  width : flags.length = bank.installed.bank.keys.length
  duration : Nat → Nat

inductive Executes : List Demand → List Run → Prop
  | nil : Executes [] []
  | cons {x xs rs} (e : Entry) (h : e ∈ x.bank.rows)
      (selected : x.bank.installed.bank.table.lookup x.flags = some e.program)
      (tail : Executes xs rs) : Executes (x :: xs) (⟨e.program,e.cert,x.duration⟩ :: rs)

open private lookup_member from ParallelDispatch in
private theorem exists_run (xs : List Demand) (h : ∀ x ∈ xs, x.bank.allTight = true) :
    ∃ rs, Executes xs rs ∧ ∀ r ∈ rs, r.cert.tight = true := by
  induction xs with
  | nil => exact ⟨[],.nil,by simp⟩
  | cons x xs ih =>
    obtain ⟨p,selected,_,_⟩ := x.bank.installed.complete x.flags x.width
    have mem := lookup_member selected
    rw [← x.bank.aligned] at mem
    obtain ⟨e,belongs,eq⟩ := List.mem_map.mp mem
    have pEq := congrArg Prod.snd eq
    change e.program = p at pEq
    rw [← pEq] at selected
    have tight := List.all_eq_true.mp (h x List.mem_cons_self) e belongs
    obtain ⟨rs,execute,rest⟩ := ih (fun y m ↦ h y (List.mem_cons_of_mem _ m))
    exact ⟨_ ,.cons e belongs selected execute,by
      intro r m
      rcases List.mem_cons.mp m with rfl | later
      · exact tight
      · exact rest r later⟩

/-- Every signed history with arbitrary independent service times on these installations
attains the least finish time over all lock arbitrations at the given block boundaries. -/
theorem all_histories (xs : List Demand) (h : ∀ x ∈ xs, x.bank.allTight = true) :
    ∃ rs, Executes xs rs ∧
      IsLeast {n | Alternative rs n} (rs.map fun r ↦ ProgramEnd r.program r.service).sum := by
  obtain ⟨rs,execute,tight⟩ := exists_run xs h
  exact ⟨rs,execute,minimum_time rs tight⟩

def verifyFile (input : Json) : Except String Json := do
  let loaded ← ParallelDispatch.load input
  let sample ← selectSample input loaded
  let base ← playback input loaded sample
  let trees ← input.getObjValAs? (List (List Tree)) "arbitration"
  unless trees.length == loaded.library.length do throw "missing arbitration proof for native bank"
  let library ← (loaded.library.zip trees).mapM fun (lib,proof) ↦ do
    let ⟨rows,aligned⟩ ← attach lib.bank.table proof
    return (⟨lib,rows,aligned⟩ : Bank)
  let mut bounds := #[]
  for row in sample do
    let some b := library[row.bankIndex]? | throw "unknown arbitration bank"
    let some e := b.rows.find? (fun x ↦ x.flags == row.flags) | throw "uncovered signed arm"
    let lower := e.cert.lower row.duration
    let actual := ProgramEnd row.program row.duration
    unless lower ≤ actual && (!e.cert.tight || lower == actual) do throw "inconsistent timing bound"
    bounds := bounds.push lower
  let used := loaded.order.eraseDups
  let banks := used.filterMap (fun k ↦ library[k]?)
  let all := banks.all Bank.allTight
  let lower := bounds.toList.sum
  let elapsed ← base.getObjValAs? Nat "elapsedNs"
  let arb := Json.mkObj [("lowerNs",toJson lower),("blockLowerNs",toJson bounds),
    ("maxSplitsUsed",toJson ((trees.flatten.map splitCount).foldl max 0)),
    ("gapNs",toJson (elapsed-lower)),("everyHistoryOptimal",toJson all),
    ("tightArms",toJson ((banks.flatMap Bank.rows).countP (fun e ↦ e.cert.tight))),
    ("usedArms",toJson (banks.map fun b ↦ b.rows.length).sum),
    ("lowerTheorem",toJson (toString ``sequence_lower)),
    ("optimalityTheorem",if all then toJson (toString ``all_histories) else Json.null)]
  return base.setObjVal! "arbitration" arb

end QCCD.Distributed.ArbitrationDispatch

open Lean QCCD.Distributed.ArbitrationDispatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ARBITRATION_DISPATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
