import EndpointSemantics

/-! Bind the machine requested by a source compilation to every installed signed execution. -/
namespace QCCD.Distributed.SynthesizedMachine

open Lean

structure Design where
  hardware : String
  homes : Option (List Nat)
  portPolicy : Option String
  reserved : Option (List (List Nat))
  deriving DecidableEq

def decode (j : Json) : Except String Design := do
  let fields ← j.getObj?
  let homes ← if fields.contains "homes" then some <$> j.getObjValAs? (List Nat) "homes"
              else pure none
  let policy ← if fields.contains "factoryPortPolicy" then
    some <$> j.getObjValAs? String "factoryPortPolicy" else pure none
  let reserved ← if fields.contains "reservedWorkPorts" then
    some <$> j.getObjValAs? (List (List Nat)) "reservedWorkPorts" else pure none
  if let some rows := reserved then
    let slots ← j.getObjValAs? (List Nat) "slots"
    unless rows.length == slots.length && (rows.zip slots).all (fun (row, count) ↦
        row == row.eraseDups.mergeSort && row.all (· < count)) do
      throw "work registers must list distinct installed ports in ascending order"
  let hw := ((fields.erase "homes").erase "factoryPortPolicy").erase "reservedWorkPorts"
  return ⟨(Json.obj hw).compress, homes, policy, reserved⟩

/-- Only data placement and the inferred lane-aware port policy can be filled in. -/
def Fits (width : Nat) (requested installed : Design) : Prop :=
  requested.hardware = installed.hardware ∧ installed.homes.isSome = true ∧
  width ≤ (installed.homes.getD []).length ∧
  (requested.homes = none ∨ requested.homes = some ((installed.homes.getD []).take width)) ∧
  (requested.portPolicy = installed.portPolicy ∨
   (requested.portPolicy = none ∧ installed.portPolicy = some "lane-aware")) ∧
  (requested.reserved = none ∨ requested.reserved = installed.reserved)

instance (w : Nat) (a b : Design) : Decidable (Fits w a b) := by unfold Fits; infer_instance

/-- Every covered native arm has the requested hardware fields and preserves each fixed
source-wire address. The stock of physical Bell lanes is included in the hardware fields. -/
theorem installed_design {width requested arms} (fits : ∀ a ∈ arms, Fits width requested a)
    (arm : Design) (member : arm ∈ (arms : List Design)) :
    requested.hardware = arm.hardware ∧
    (∀ homes, requested.homes = some homes → ∀ q < width, homes[q]? = (arm.homes.getD [])[q]?) ∧
    (∀ p, requested.portPolicy = some p → arm.portPolicy = some p) := by
  obtain ⟨hw, _, _, home, port, _⟩ := fits arm member
  refine ⟨hw, ?_, ?_⟩
  · intro homes fixed q lt
    rcases home with h | h
    · simp [fixed] at h
    · rw [fixed] at h
      cases Option.some.inj h
      simp [lt]
  · intro p fixed
    rcases port with h | ⟨h, _⟩
    · exact h.symm.trans fixed
    · simp [fixed] at h

def verifyFile (request : Json) : Except String Json := do
  let declared ← decode (← (← request.getObjVal? "synthesis").getObjVal? "machine")
  let source ← EndpointSemantics.normalizedGates (← request.getObjValAs? String "source") true
  let width := source.stages.expanded.qubits
  let banks ← request.getObjValAs? (List (List Json)) "banks"
  let arms ← banks.flatten.mapM fun w ↦ do
    decode (← (← w.getObjVal? "circuit").getObjVal? "machine")
  let some first := arms.head? | throw "missing synthesized native machine"
  unless arms.all (· == first) do throw "installed machine changes across native arms"
  if bound : ∀ a ∈ arms, Fits width declared a then
    have _ := installed_design bound
    return Json.mkObj [("theorem", toJson (toString ``installed_design)), ("arms", toJson arms.length),
      ("dataQubits", toJson width), ("installedHomes", toJson first.homes),
      ("fixedHomes", toJson declared.homes.isSome)]
  throw "an installed native arm differs from the requested machine or its fixed placement"

end QCCD.Distributed.SynthesizedMachine

open Lean QCCD.Distributed.SynthesizedMachine in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SYNTHESIZED_MACHINE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress

