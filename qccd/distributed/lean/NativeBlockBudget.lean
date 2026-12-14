import LocalBlockBudget
import NativeSeatCut

/-! Signed feedback budget on the resident traps of the submitted native device. -/
namespace QCCD.Distributed.NativeBlockBudget

open Lean Circuit LocalBlockBudget

def Rejected {m gs w n fixed} : Decision m gs w n fixed → Bool
  | .placed .. => false
  | .rejected .. => true

/-- The rejected projection excludes every placement on the available resident traps. -/
theorem excluded {m gs width limit fixed} (d : Decision m gs width limit fixed)
    (failed : Rejected d) :
    ∀ hs, hs.length = width → legal m hs → (fixed = true → hs = m.homes) →
      ¬ Cover (gs.map (NativeWindows.remote hs)) limit := by
  cases d with
  | placed => simp [Rejected] at failed
  | rejected cut => exact cut

def inventory (f : Json) : Except String Json := do
  unless (← f.getObjValAs? String "format") == "qccd.native-block-budget.v1" do
    throw "unknown native block budget format"
  let raw ← f.getObjVal? "machine"
  let original ← LocalBlockBudget.parse (f.setObjVal! "format" "qccd.local-block-budget.v1")
  if original.fixed then throw "native group packing requires free data homes"
  let groups ← f.getObjValAs? (List (List Nat)) "groups"
  let divisor ← f.getObjValAs? Nat "divisor"
  let cut := Json.mkObj [("format","qccd.optical-cut.v1"),("groups",toJson groups),
    ("divisor",toJson divisor),("regions",toJson (List.range original.machine.capacity.length))]
  -- A signed cover below eight arms never uses the optical links. Inspect the seat
  -- inventory of this local-only projection, retaining every parked work ion.
  NativeSeatCut.verifyFile (Json.mkObj [
    ("machine",raw.setObjVal! "links" (toJson ([] : List Json))),("source",← f.getObjVal? "source"),
    ("obstruction","optical"),("cut",cut)])

def projected (f : Json) (caps : List Nat) : Except String Json := do
  let machine := (← f.getObjVal? "machine").setObjVal! "capacity" (toJson caps)
  return (f.setObjVal! "machine" machine).setObjVal! "format" "qccd.local-block-budget.v1"

structure Refutation (f : Json) where
  seats : Json
  physical : inventory f = .ok seats
  caps : List Nat
  capacity : seats.getObjValAs? (List Nat) "residentCapacity" = .ok caps
  packet : Json
  bound : projected f caps = .ok packet
  input : Input
  parsed : LocalBlockBudget.parse packet = .ok input
  decision : Decision input.machine input.src.gates input.src.stages.expanded.qubits
    input.limit input.fixed
  checked : input.check packet = .ok decision
  negative : Rejected decision

def read (f : Json) : Except String (Refutation f) := do
  match hi : inventory f with
  | .error e => throw e
  | .ok seats =>
    match hc : seats.getObjValAs? (List Nat) "residentCapacity" with
    | .error e => throw e
    | .ok caps =>
      match hp : projected f caps with
      | .error e => throw e
      | .ok packet =>
        match hm : LocalBlockBudget.parse packet with
        | .error e => throw e
        | .ok input =>
          match hd : input.check packet with
          | .error e => throw e
          | .ok d =>
            if h : Rejected d then return ⟨seats,hi,caps,hc,packet,hp,input,hm,d,hd,h⟩
            throw "the source fits the native seats at this signed block limit"

def Refutation.report {f} (p : Refutation f) :=
  (p.decision.report.setObjVal! "theorem" (toJson (toString ``excluded)))
    |>.setObjVal! "residentCapacity" (toJson p.caps)
    |>.setObjVal! "inventoryTheorem" (toJson (toString ``NativeSeatCut.residents_le))

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f r} (ok : verifyFile f = .ok r) :
    ∃ p : Refutation f, read f = .ok p ∧ r = p.report ∧
      ∀ hs, hs.length = p.input.src.stages.expanded.qubits → legal p.input.machine hs →
        (p.input.fixed = true → hs = p.input.machine.homes) →
        ¬ Cover (p.input.src.gates.map (NativeWindows.remote hs)) p.input.limit := by
  cases h : read f with
  | error e => simp [verifyFile,h,Bind.bind,Except.bind] at ok
  | ok p => exact ⟨p,rfl,by simpa [verifyFile,h,Bind.bind,Except.bind,Pure.pure,Except.pure]
      using ok.symm,excluded p.decision p.negative⟩

end QCCD.Distributed.NativeBlockBudget

open Lean QCCD.Distributed.NativeBlockBudget in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_BLOCK_BUDGET" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
