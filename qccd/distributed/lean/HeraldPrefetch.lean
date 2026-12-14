import HeraldClock
import BlockPrefetch

namespace QCCD.Distributed.FeedbackPolicy

-- Keep the calibrated command identity identical to the single-block hardware dispatcher.
open private decode from FeedbackPolicy in
def prefetchLabels (net : Lean.Json) := decode net

end QCCD.Distributed.FeedbackPolicy

namespace QCCD.Distributed.HeraldPrefetch

open Lean HeraldClock EndpointClock

structure Arm where
  clock : Clock
  raw : Json
  labels : List ObservedPolicy.Label
  jobs : List Nat

def arm (floor : Nat) (j : Json) : Except String Arm := do
  let net ← j.getObjVal? "network"
  let p ← FeedbackPolicy.prefetchLabels net
  let orig ← (← net.getObjVal? "clock").getObjValAs? (List Json) "nodes"
  let expected ← orig.mapM fun n ↦ do
    return if (← n.getObjValAs? String "kind") == "factory" then
      n.setObjVal! "ns" (toJson floor) else n
  let raw ← j.getObjVal? "floorClock"
  unless (← raw.getObjVal? "nodes") == toJson expected do throw "changed native floor clock"
  let c : Clock ← fromJson? raw
  let _ ← timeline c
  let jobs := p.values.filterMap fun (k,_) ↦ if k%3 == 0 then some (k/3) else none
  return ⟨c,raw,p.labels,jobs⟩

structure Row where
  a : Nat
  b : Nat
  label : ObservedPolicy.Label
  job : Option Nat
  module : Option Nat
  serial : Nat
  effect : Option (Nat × Nat)

def rows (arms : List Arm) (ss : List (List Nat)) : Except String (List Row) := do
  let mut data := #[]
  let mut jobBase := 0
  let mut origin := 0
  for ((arm,ts),block) in (arms.zip ss).zipIdx do
    let mut horizon := origin
    let base := data.size
    for ((((n,l),t),s),i) in (((arm.clock.nodes.zip arm.labels).zip ts).zip arm.clock.starts).zipIdx do
      let signal ← l.signal.mapM fun (k,b) ↦ do
        let some idx := arm.jobs.idxOf? (k/3) | throw "unknown native readout"
        return (3*(jobBase+idx)+k%3,b)
      let job := if n.kind == "factory" then signal.map (fun s ↦ s.1/3) else none
      let localOwner := if n.instruction.isSome then n.module else none
      let label : ObservedPolicy.Label := ⟨s!"{block}/{l.id}",l.payload,signal⟩
      let net := EndpointClock.network n.kind
      let effect := if ["init","cool","done"].contains n.kind then none else
        some (if net then n.ns else 0, 2*base + (if net then 0 else ts.length) + i)
      data := data.push ⟨t,t+n.ns,label,job,localOwner,origin+s,effect⟩
      horizon := max horizon (origin+s+n.ns)
    origin := horizon
    jobBase := jobBase+arm.jobs.length
  return data.toList

def gates (rs : List Row) (serial : Bool) : List Cut :=
  (rs.filterMap fun r ↦ r.job.map fun j ↦
    (⟨if serial then r.serial+(r.b-r.a) else r.b,j⟩ : Cut)).mergeSort (fun x y ↦ x.time ≤ y.time)

def duration_ok (cs : List Cut) (r : Row) (a : Nat) :=
  between cs a (a+(r.b-r.a)) == r.job.toList

/-- The physical timer of each ordinary instruction is fixed. Exactly its own
herald extends a factory timer. No instruction can be suspended mid-pulse. -/
theorem duration_exact {cs r a} (pass : duration_ok cs r a = true) (d : Nat → Nat) :
    wall cs d (a+(r.b-r.a)) = wall cs d a + (r.b-r.a) + (r.job.map d).getD 0 := by
  have jobs := eq_of_beq pass
  change between cs a (a+(r.b-r.a)) = r.job.toList at jobs
  rw [interval cs d (Nat.le_add_right ..),jobs,Nat.add_sub_cancel_left]
  cases r.job <;> simp

/-- Extra waits cannot make a packed idle gap longer than its serial counterpart. -/
theorem gap_safe {p s a b u v} (ab : a ≤ b) (uv : u ≤ v) (shorter : b-a ≤ v-u)
    (sub : (between p a b).Sublist (between s u v)) (d : Nat → Nat) :
    wall p d b - wall p d a ≤ wall s d v - wall s d u := by
  let left : SymbolicClock.Term := ⟨b-a,between p a b⟩
  let right : SymbolicClock.Term := ⟨v-u,between s u v⟩
  have h := SymbolicClock.Term.bounded_sound (a := left) (b := right)
    (decide_eq_true ⟨shorter,sub⟩) d
  change b-a + ((between p a b).map d).sum ≤ v-u + ((between s u v).map d).sum at h
  rw [interval p d ab,interval s d uv]
  omega

open BlockPrefetch (Span)

def gapCheck (p s : List Cut) : Nat → Nat → List Span → Bool
  | _, _, [] => true
  | a, u, x :: xs =>
    a ≤ x.packed && u ≤ x.original && x.packed-a ≤ x.original-u &&
      decide ((between p a x.packed).Sublist (between s u x.original)) &&
      (between p x.packed (x.packed+x.ns)).isEmpty &&
      (between s x.original (x.original+x.ns)).isEmpty &&
      gapCheck p s (x.packed+x.ns) (x.original+x.ns) xs

def stretched (p s : List Cut) (d : Nat → Nat) (x : Span) : Span :=
  {x with original := wall s d x.original, packed := wall p d x.packed}

theorem gaps_all {p s a u xs} (ok : gapCheck p s a u xs = true) (d : Nat → Nat) :
    BlockPrefetch.shorter (wall s d u) (wall p d a) (xs.map (stretched p s d)) = true := by
  induction xs generalizing a u with
  | nil => rfl
  | cons x xs ih =>
    simp only [gapCheck,Bool.and_eq_true,decide_eq_true_eq,List.isEmpty_iff] at ok
    obtain ⟨⟨⟨⟨⟨⟨ab,uv⟩,short⟩,sub⟩,emptyP⟩,emptyS⟩,rest⟩ := ok
    have ep := interval p d (Nat.le_add_right x.packed x.ns)
    have es := interval s d (Nat.le_add_right x.original x.ns)
    simp only [emptyP,emptyS,List.map_nil,List.sum_nil,Nat.add_zero,Nat.add_sub_cancel_left] at ep es
    have tail := ih rest
    rw [ep,es] at tail
    exact Bool.and_eq_true_iff.mpr ⟨Bool.and_eq_true_iff.mpr
      ⟨decide_eq_true (ordered p d ab),decide_eq_true (gap_safe ab uv short sub d)⟩,tail⟩

/-- For any service extensions and calibrated ion effects, the original serial gate-entry
heat budget carries over to the online execution at those same service durations. -/
theorem heat_all {p s xs} (ok : gapCheck p s 0 0 xs = true) (d : Nat → Nat)
    (rate budget : Nat) (effect : Nat → ThermalSafety.Effect) (initial : Nat)
    (safe : ThermalSafety.Safe rate budget ⟨wall s d 0, initial⟩
      (BlockPrefetch.frames Span.original effect (xs.map (stretched p s d)))) :
    ThermalSafety.Safe rate budget ⟨wall p d 0, initial⟩
      (BlockPrefetch.frames Span.packed effect (xs.map (stretched p s d))) :=
  BlockPrefetch.heat_safe _ _ _ _ _ _ _ _ (Nat.le_refl _) (gaps_all ok d) safe

structure Path where
  program : Program
  flags : List Bool
  early : Nat
  saved : Nat
  finish : Nat
  groups : List Nat

/-- Completing both schedules pays for the same herald waits. The saving at the service
floor therefore holds exactly for every vector of excess service durations. -/
theorem saving_all {packed serial finish original} (d : Nat → Nat)
    (same : active packed finish = active serial original) :
    wall serial d original - wall packed d finish = original-finish := by
  simp only [wall,stamp,SymbolicClock.Time.eval,SymbolicClock.Term.eval,same]
  omega

def effects {E : Type} (events : List E) (time priority : E → Nat) :=
  events.mergeSort fun a b ↦ decide (time a < time b ∨ time a = time b ∧ priority a ≤ priority b)

private theorem effects_stable {E : Type} (events : List E) (time priority : E → Nat)
    (cs : List Cut) (d : Nat → Nat) :
    effects events (wall cs d ∘ time) priority = effects events time priority := by
  have strict : StrictMono (wall cs d) := fun _ _ lt ↦ strictly_ordered cs d lt
  unfold effects
  congr 1
  funext a b
  simp only [Function.comp_apply,strict.lt_iff_lt,strict.injective.eq_iff]

/-- The instrument on an arbitrary reference-entangled input takes exactly the nominal
signed effects in order. Equal-time events keep the original native tie priority. -/
theorem channel_all {E S : Type} (events : List E) (p s : List Cut) (packed serial priority : E → Nat)
    (same : effects events packed priority = effects events serial priority)
    (d : Nat → Nat) (applyEffect : S → E → S) (input : S) :
    (effects events (wall p d ∘ packed) priority).foldl applyEffect input =
      (effects events (wall s d ∘ serial) priority).foldl applyEffect input := by
  rw [effects_stable,effects_stable,same]

private def checkEffects (rs : List Row) (p s : List Cut) : Except String Unit := do
  let marks := (rs.filterMap fun r ↦ r.effect.map fun (delta,key) ↦
    (r.a+delta,r.serial+delta,key)).toArray
  let ids := List.range marks.size
  let a := fun i ↦ marks[i]!.1
  let b := fun i ↦ marks[i]!.2.1
  let key := fun i ↦ marks[i]!.2.2
  if same : effects ids a key = effects ids b key then
    have _ := @channel_all Nat Unit ids p s a b key same
    return ()
  throw "online hardware effects disagree with the original native instrument"

def compilePath (banks : Array (Array Arm)) (order : List Nat) (packet : Json) :
    Except String Path := do
  let indices ← packet.getObjValAs? (List Nat) "indices"
  unless indices.length == order.length do throw "wrong number of signed block indices"
  let arms ← (order.zip indices).mapM fun (k,i) ↦ do
    let some a := banks[k]?.bind (·[i]?) | throw "unknown signed native block"
    return a
  let proof ← BlockPrefetch.verifyFile (packet.setObjVal! "clocks" (toJson (arms.map Arm.raw)))
  let starts ← proof.getObjValAs? (List (List Nat)) "starts"
  let rs ← rows arms starts
  let cs := gates rs false
  let serial := gates rs true
  checkEffects rs cs serial
  unless (cs.map Cut.job).Nodup && (cs.map Cut.time).Nodup do throw "coincident herald waits"
  unless cs.map Cut.job == serial.map Cut.job do throw "serial factory completion order differs"
  let mut modules : Std.HashMap Nat (List Span) := ∅
  for (r,id) in rs.zipIdx do
    unless duration_ok cs r r.a && duration_ok serial r r.serial do
      throw s!"operation {r.label.id} crosses another request's herald wait"
    if let some m := r.module then
      modules := modules.insert m (⟨id,r.serial,r.a,r.b-r.a⟩ :: modules.getD m [])
  for (owner,spans) in modules.toList do
    unless gapCheck cs serial 0 0 spans.reverse do throw s!"unsafe thermal gap on module {owner}"
  let signals := ((rs.map Row.label).filterMap ObservedPolicy.Label.signal).mergeSort
    (fun x y ↦ x.1 ≤ y.1)
  unless signals.map Prod.fst == List.range (3*cs.length) do throw "incomplete readout register"
  let finish ← proof.getObjValAs? Nat "elapsedNs"
  let original ← proof.getObjValAs? Nat "serialNs"
  unless active cs finish == active serial original do throw "makespans cover different requests"
  return ⟨⟨cs,rs.map (fun r ↦ (r.a,r.b)),rs.map Row.label⟩,signals.map Prod.snd,
    ← proof.getObjValAs? Nat "earlyFactoryStarts",original-finish,finish,starts.map List.length⟩

def Path.play (p : Path) (floor : Nat) (ns : Array Nat) : Except String Json := do
  unless ns.size == p.flags.length/3 && ns.all (floor ≤ ·) do throw "invalid physical service profile"
  let d := fun i ↦ (ns[i]?.getD floor)-floor
  let mut times := p.program.spans.map fun (a,_) ↦ wall p.program.cuts d a
  let mut starts := #[]
  for size in p.groups do
    let (head,tail) := times.splitAt size
    starts := starts.push head
    times := tail
  return Json.mkObj [("starts",toJson starts),("elapsedNs",toJson (wall p.program.cuts d p.finish)),
    ("serialNs",toJson (wall p.program.cuts d p.finish + p.saved)),
    ("earlyFactoryStarts",toJson p.early)]

def verify (j : Json) : Except String Json := do
  let floor ← j.getObjValAs? Nat "minimumNs"
  unless floor > 0 do throw "minimum service duration must be positive"
  let banks ← (← j.getObjValAs? (Array (Array Json)) "banks").mapM (·.mapM (arm floor))
  let order ← j.getObjValAs? (List Nat) "order"
  let paths ← (← j.getObjValAs? (List Json) "paths").mapM (compilePath banks order)
  let first :: _ := paths | throw "empty branch family"
  let n := first.flags.length
  unless paths.map Path.flags == NetworkBatch.assignments n do throw "missing signed outcomes"
  let family := paths.map (fun p ↦ p.program.branch)
  let safe ← BranchAgreement.checkFamily family
  let ctl : FeedbackPolicy.Controller := ⟨family,safe.down⟩
  let queries ← (← j.getObjValAs? (List FeedbackPolicy.Query) "queries").mapM fun q ↦ do
    unless q.completedServices.all (fun (_,ns) ↦ floor ≤ ns) do throw "service below declared floor"
    FeedbackPolicy.query ctl (List.range n)
      {q with completedServices := q.completedServices.map fun (i,ns) ↦ (i,ns-floor)}
  let flags ← j.getObjValAs? (List Bool) "flags"
  let some selected := paths.find? (fun p ↦ p.flags == flags) | throw "unknown replay path"
  let ns ← j.getObjValAs? (Array Nat) "services"
  let playback ← selected.play floor ns
  let profiles ← j.getObjValAs? (List (Array Nat)) "auditProfiles"
  unless profiles.isEmpty || profiles.length == paths.length do throw "incomplete simulation profiles"
  let audit ← (paths.zip profiles).mapM fun (p,ds) ↦ p.play floor ds
  return playback.mergeObj (Json.mkObj [("theorem",toJson (toString ``issue_exact)),
    ("totalityTheorem",toJson (toString ``HeraldClock.choose_complete)),
    ("durationTheorem",toJson (toString ``duration_exact)),
    ("channelTheorem",toJson (toString ``channel_all)),
    ("savingTheorem",toJson (toString ``saving_all)),
    ("serialClockTheorem",toJson (toString ``ready_exact)),("heatTheorem",toJson (toString ``heat_all)),
    ("orderTheorem",toJson (toString ``strictly_ordered)),("gapTheorem",toJson (toString ``gap_safe)),
    ("minimumNs",toJson floor),("paths",toJson paths.length),("queries",toJson queries),
    ("pathsWithEarlyPreparation",toJson (paths.filter (fun p ↦ p.early > 0)).length),
    ("minimumSavingNs",toJson (paths.map Path.saved).min?),
    ("audit",toJson audit)])

end QCCD.Distributed.HeraldPrefetch

open Lean QCCD.Distributed.HeraldPrefetch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_HERALD_PREFETCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress
