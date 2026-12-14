import ControllerCommands
import NetworkRetiming

namespace QCCD.Distributed.NativeControllerTrace

open Lean ControllerCommands

def commands (rows : List NetworkRetiming.Row) := rows.map (pack ∘ NetworkRetiming.Row.command)

theorem native_commands (rows : List NetworkRetiming.Row) :
    (commands rows).map Entry.native = rows.map NetworkRetiming.Row.command := by
  simp [commands,List.map_map,Function.comp_def,native_pack]

def extract (net : Json) : Except String Branch := do
  let c ← net.getObjValAs? EndpointClock.Clock "clock"
  let rows ← NetworkRetiming.clockRows c
  let _ ← NetworkRetiming.checkCase net
  let jobs ← (← net.getObjVal? "circuit").getObjValAs? (List Circuit.Job) "jobs"
  let observed := jobs.zipIdx.filterMap fun (j,i) ↦
    if j.prep.isSome then some (i,j.negative,j.m1,j.m2) else none
  return ⟨observed,commands rows⟩

def check (doc : Json) : Except String Json := do
  let branches ← (← doc.getObjValAs? (List Json) "cases").mapM extract
  let packed := toJson branches
  let decoded ← fromJson? (α := List Branch) packed
  unless decoded = branches do throw "native controller trace changed during serialization"
  return Json.mkObj [("theorem",toJson (toString ``native_commands)),
    ("scheduleTheorem",toJson (toString ``NetworkRetiming.compiled_clock)),("traces",packed)]

end QCCD.Distributed.NativeControllerTrace

open Lean QCCD.Distributed.NativeControllerTrace in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_CONTROLLER_TRACE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind check)).compress
