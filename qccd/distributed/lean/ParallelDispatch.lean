import BlockDispatch
import RoutedSequence

namespace QCCD.Distributed.FeedbackPolicy

open private decode from FeedbackPolicy in
def blockProgram (net : Lean.Json) := decode net

end QCCD.Distributed.FeedbackPolicy

namespace QCCD.Distributed.ParallelDispatch

open Lean BlockDispatch BranchAgreement ObservedService FeedbackPolicy

private theorem lookup_member {xs : List (List Bool × Program)} {flags p}
    (h : xs.lookup flags = some p) : (flags,p) ∈ xs := by
  induction xs with
  | nil => simp at h
  | cons head tail ih =>
    rcases head with ⟨k,v⟩
    by_cases eq : flags = k
    · subst k
      simp at h
      simp [h]
    · have ne := beq_eq_false_iff_ne.mpr eq
      exact List.mem_cons_of_mem _ (ih (by simpa [List.lookup,ne] using h))

structure Installed where
  bank : Bank
  complete : ∀ fs : List Bool, fs.length = bank.keys.length →
    ∃ p, bank.table.lookup fs = some p ∧ p.branch ∈ bank.family ∧
      bank.keys.mapM (value p.branch) = some fs

theorem world_exists (lib : Installed) (fs : List Bool) (width : fs.length = lib.bank.keys.length)
    (d : Nat → Nat) : ∃ w : World, w.bank = lib.bank ∧ w.flags = fs ∧ w.duration = d := by
  obtain ⟨p,h,m,s⟩ := lib.complete fs width
  exact ⟨⟨lib.bank,p,fs,d,m,s,h⟩,rfl,rfl,rfl⟩

/-- Independent finite services and a signed result for each block of an arbitrary-length run. -/
structure Trial where
  lib : Installed
  flags : List Bool
  duration : Nat → Nat
  width : flags.length = lib.bank.keys.length

theorem all_runs (xs : List Trial) :
    ∃ ws : List World, ws.map (fun w ↦ (w.bank,w.flags,w.duration)) =
      xs.map (fun t ↦ (t.lib.bank,t.flags,t.duration)) := by
  induction xs with
  | nil => exact ⟨[],rfl⟩
  | cons t ts ih =>
    obtain ⟨w,hw,hf,hd⟩ := world_exists t.lib t.flags t.width t.duration
    obtain ⟨ws,tail⟩ := ih
    exact ⟨w :: ws,by simp [hw,hf,hd,tail]⟩

def readBank (nets : List Json) : Except String Installed := do
  let ps ← nets.mapM blockProgram
  let some first := ps.head? | throw "empty native bank"
  let keys := first.values.map Prod.fst
  let rows := ps.map fun p ↦ (p.values.map Prod.snd,p)
  let family := rows.map fun row ↦ row.2.branch
  let safe ← checkFamily family
  let ids := (ps.flatMap fun p ↦ p.labels.map (·.id)).eraseDups
  let b : Bank := ⟨keys,rows,family,ids,safe.down⟩
  let words := NetworkBatch.assignments keys.length
  if full : words.all (fun fs ↦ (rows.lookup fs).any fun p ↦ keys.mapM (value p.branch) == some fs) then
    return ⟨b,by
      intro fs width
      have h := List.all_eq_true.mp full fs (NetworkBatch.covers rfl fs width)
      cases sel : rows.lookup fs with
      | none => simp [sel] at h
      | some p =>
        exact ⟨p,rfl,List.mem_map.mpr ⟨(fs,p),lookup_member sel,rfl⟩,by simpa [sel] using h⟩⟩
  throw "incomplete signed native dispatch table"

def jobs (b : Bank) := b.keys.filterMap fun k ↦ if k%3 == 0 then some (k/3) else none

def localRegister (b : Bank) (base : Nat) (q : Query) : Register := Id.run do
  let mut timing := []
  let mut bits := []
  for (j,i) in (jobs b).zipIdx do
    if let some d := q.completedServices.lookup (base+i) then timing := (j,d) :: timing
    for k in [0,1,2] do
      if let some v := q.observed.lookup (signalName (3*(base+i)+k)) then
        bits := (3*j+k,v) :: bits
  return ⟨timing,bits⟩

def query (bs : List Bank) (n : Nat) (q : Query) : Except String Json := do
  let observed := q.observed.map Prod.fst
  let services := q.completedServices.map Prod.fst
  let knownNames := (List.range (3*n)).map signalName
  unless observed.Nodup && services.Nodup && observed.all knownNames.contains &&
      services.all (· < n) do throw "duplicate or unknown global readout or service"
  for i in List.range n do
    unless observed.contains (signalName (3*i)) == services.contains i do
      throw "each completed Bell service needs its herald sign and duration"
  let mut base := 0
  let mut inputs := #[]
  for b in bs do
    inputs := inputs.push (b,localRegister b base q)
    base := base + (jobs b).length
  let tagged ← dispatch inputs.toList q.tickNs 0
  unless (inputs.toList.drop tagged.length).all (fun (_,r) ↦ r.bits.isEmpty && r.services.isEmpty) do
    throw "register reports an observation from an unstarted block"
  let mut commands := #[]
  for (index,batch) in tagged do
    for (id,raw) in batch do
      commands := commands.push ((← Json.parse raw).setObjVal! "id" (toJson s!"{index}/{id}"))
  return Json.mkObj [("tickNs",toJson q.tickNs),("commands",toJson commands)]

structure Loaded where
  report : Json
  library : List Installed
  order : List Nat
  blocks : List Bank

def load (input : Json) : Except String Loaded := do
  let seq ← input.getObjVal? "sequence"
  let source ← input.getObjValAs? String "source"
  unless source == (← seq.getObjValAs? String "source") do throw "input differs from the linked source"
  let linked ← RoutedSequence.linkOriginal (← EndpointSemantics.normalizedGates source true) seq
  let library ← (← seq.getObjValAs? (List (List Json)) "banks").mapM readBank
  let order ← seq.getObjValAs? (List Nat) "order"
  let blocks ← order.mapM fun k ↦ do
    let some lib := library[k]? | throw "unknown bank"
    return lib.bank
  return ⟨linked.report,library,order,blocks⟩

structure Sample where
  bankIndex : Nat
  flags : List Bool
  program : Program
  duration : Nat → Nat

def selectSample (input : Json) (loaded : Loaded) : Except String (List Sample) := do
  let blocks := loaded.blocks
  let order := loaded.order
  let count := (blocks.map fun b ↦ (jobs b).length).sum
  let mut flags ← input.getObjValAs? (List Bool) "flags"
  let mut services ← input.getObjValAs? (List Nat) "services"
  unless flags.length == 3*count && services.length == count do throw "wrong sample register width"
  let mut rows := #[]
  for (b,k) in blocks.zip order do
    let key := flags.take b.keys.length
    let some p := b.table.lookup key | throw "missing recorded arm"
    let js := jobs b
    let ds := js.zip services
    let d := fun j ↦ (ds.lookup j).getD 0
    rows := rows.push ⟨k,key,p,d⟩
    flags := flags.drop b.keys.length
    services := services.drop js.length
  return rows.toList

def playback (input : Json) (loaded : Loaded) (rows : List Sample) : Except String Json := do
  let mut starts := #[]
  let mut elapsed := 0
  for row in rows do
    starts := starts.push ((stamps row.program.plan).map fun s ↦ elapsed + s.start.eval row.duration)
    elapsed := elapsed + ProgramEnd row.program row.duration
  let blocks := loaded.blocks
  let count := (blocks.map fun b ↦ (jobs b).length).sum
  let queries ← (← input.getObjValAs? (List Query) "queries").mapM (query blocks count)
  return Json.mkObj [("theorem",toJson (toString ``sequence_exact)),
    ("coverageTheorem",toJson (toString ``all_runs)),("horizonTheorem",toJson (toString ``native_end)),
    ("sourceTheorem",← loaded.report.getObjVal? "theorem"),
    ("installedArms",toJson ((loaded.library.map fun l ↦ l.bank.table.length).sum)),
    ("signedPaths",← loaded.report.getObjVal? "signedBranches"),("elapsedNs",toJson elapsed),
    ("starts",toJson starts),("queries",toJson queries)]

def verifyFile (input : Json) : Except String Json := do
  let loaded ← load input
  playback input loaded (← selectSample input loaded)

end QCCD.Distributed.ParallelDispatch

open Lean QCCD.Distributed.ParallelDispatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PARALLEL_DISPATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
