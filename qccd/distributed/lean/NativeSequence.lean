import RetimedChannel
import FeedbackPolicy
import SequenceBudget
import PlacementCover

/-! Compose certified native pulse programs and sum their readouts at clean work-ion boundaries. -/
namespace QCCD.Distributed.NativeSequence

open Lean QCCD.OpenQASM QCCD.Native.Quantum QCCD.Dynamic QCCD.Dynamic.Independence
open NetworkCircuit NetworkReadout NetworkSemantics

private theorem gate_local (n : Nat) (env : String → ℝ) (g : Normalized.Gate) :
    Local (onIons (wires g)) (g.operator n env) := by
  cases g with
  | u th ph la q =>
    simp only [Normalized.Gate.operator]
    split
    next => exact (local_embed1 _ _).congr fun r ↦ by simp [wires,onIons,Fin.ext_iff]
    next => exact local_one _
  | cx c t =>
    simp only [Normalized.Gate.operator, registerCX]
    split <;> try exact local_one _
    split <;> try exact local_one _
    split <;> try exact local_one _
    exact (local_embed2 _ _ _).congr fun r ↦ by simp [wires,onIons,Fin.ext_iff]

private theorem clean_gate {n d p} {ρ : Reg n} (clean : Clean d p ρ)
    (g : Normalized.Gate) (valid : g.OperandsValid d) (env : String → ℝ) :
    Clean d p (densityAction (g.operator n env) ρ) := by
  intro q lo hi
  apply fixed_elsewhere (gate_local n env g) (clean q lo hi)
  cases g <;> simp_all [wires,Normalized.Gate.OperandsValid] <;> omega

private theorem ideal_clean {d p n} {ρ : Reg n} (gs : List Normalized.Gate)
    (valid : ∀ g ∈ gs, g.OperandsValid d) (env : String → ℝ) (clean : Clean d p ρ) :
    Clean d p (ideal env gs ρ) := by
  induction gs generalizing ρ with
  | nil => exact clean
  | cons g gs ih =>
    exact ih (fun k hk ↦ valid k (List.mem_cons_of_mem g hk))
      (clean_gate clean g (valid g List.mem_cons_self) env)

private theorem ideal_smul {n} (gs : List Normalized.Gate) (env : String → ℝ) (z : ℂ)
    (ρ : Reg n) : ideal env gs (z • ρ) = z • ideal env gs ρ := by
  induction gs generalizing ρ with
  | nil => rfl
  | cons g gs ih =>
    change ideal env gs (densityAction _ (z • ρ)) = _
    rw [show densityAction (g.operator n env) (z • ρ) =
      z • densityAction (g.operator n env) ρ by simp [densityAction], ih]
    rfl

/-- The right program receives the real instrument's classical memory and quantum output. -/
def append {d p l r gs hs} (x : NetworkCircuit.Execution d p l gs) (y : NetworkCircuit.Execution d p r hs)
    (valid : ∀ g ∈ gs, g.OperandsValid d) : NetworkCircuit.Execution d p (l+r) (gs++hs) where
  raw := x.raw ++ y.raw
  quantum := by
    intro extra env b clean
    rw [List.foldl_append]
    generalize he : x.raw.foldl (Native.act extra env) [b] = after
    have hx := x.quantum extra env b clean
    rw [he] at hx
    cases after with
    | nil => simp at hx
    | cons next tail =>
      simp only [List.map_cons,List.cons.injEq,List.map_eq_nil_iff] at hx
      obtain ⟨output,rfl⟩ := hx
      have ready : Clean d p next.quantum := by
        rw [output]
        intro q lo hi
        have fixed := ideal_clean gs valid env clean q lo hi
        simpa [Fixed,densityAction,Matrix.mul_smul,Matrix.smul_mul] using
          congrArg (fun z : Reg (p+extra) ↦ ((1/4 : ℂ)^l) • z) fixed
      rw [y.quantum extra env next ready, output, ideal_smul, smul_smul, pow_add]
      congr 2 <;> simp [ideal,List.foldl_append,mul_comm]

def empty (d p : Nat) : NetworkCircuit.Execution d p 0 [] where
  raw := []
  quantum := by intros; simp [ideal]

/-- Each block has a checked native program for each local herald word and joint readout. -/
structure Bank (d p : Nat) where
  remote : Nat
  timing : List (SequenceBudget.Arm NetworkRetiming.Resource)
  nonempty : timing ≠ []
  gates : List Normalized.Gate
  valid : ∀ g ∈ gates, g.OperandsValid d
  choose : Fin (2^remote) → Fin (4^remote) → RetimedChannel.Instrument d p remote gates

def Bank.finishNs {d p} (b : Bank d p) := SequenceBudget.peak b.timing

def gateList {d p} (bs : List (Bank d p)) := bs.flatMap Bank.gates
def count {d p} (bs : List (Bank d p)) := (bs.map Bank.remote).sum

/-- The most recent signed outcome is first. A time assignment can vary by history,
current sign, current readout, and individual Bell job. -/
abbrev History := List (Nat × Nat)
/-- Select the accepted sign word on each readout path, including signs obtained after a readout. -/
abbrev Heralds := History → Nat → Nat
abbrev Service := History → Nat → Nat → Nat → Nat

/-- A semantic enumeration only. The verifier stores and checks the smaller per-block tables. -/
def paths {d p} (sign : Heralds) (service : Service) (past : History) : (bs : List (Bank d p)) →
    List (NetworkCircuit.Execution d p (count bs) (gateList bs))
  | [] => [empty d p]
  | b :: bs =>
    (List.finRange (4^b.remote)).flatMap fun m ↦
      let s : Fin (2^b.remote) := ⟨sign past m.val % _, Nat.mod_lt _ (by positivity)⟩
      let execution := (b.choose s m).atClock (service past s.val m.val)
      (paths sign service ((s.val,m.val)::past) bs).map fun tail ↦ append execution tail b.valid

private theorem length_branches {α β} (xs : List α) (tails : α → List β) (k : Nat)
    (same : ∀ x, (tails x).length = k) : (xs.flatMap tails).length = xs.length*k := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [same,ih,Nat.succ_mul,Nat.add_comm]

theorem path_count {d p} (bs : List (Bank d p)) (sign : Heralds) (service : Service) (past : History) :
    (paths sign service past bs).length = 4^count bs := by
  induction bs generalizing past with
  | nil => simp [paths,count]
  | cons b bs ih =>
    rw [paths,length_branches _ _ (4^count bs)]
    · simp [count,pow_add]
    · intro m
      rw [List.length_map]
      exact ih _

/-- For every sequence of accepted herald signs, hiding all detector readouts gives the
original data circuit, including on data entangled with arbitrary spectator systems. -/
theorem complete_channel {d p} (bs : List (Bank d p)) (sign : Heralds) (service : Service) (extra : Nat)
    (env : String → ℝ) (initial : Quantum.Branch (p+extra)) (clean : Clean d p initial.quantum) :
    ((paths sign service [] bs).flatMap fun x ↦
      (x.raw.foldl (Native.act extra env) [initial]).map Quantum.Branch.quantum).sum =
      ideal env (gateList bs) initial.quantum :=
  NetworkBatch.complete_channel _ (path_count ..) extra env initial clean

/-- The quantum effect of the linked native program is the parsed user file. -/
theorem retimed_source_channel {d p} (bs : List (Bank d p)) (source : EndpointSemantics.UnitarySource)
    (matched : gateList bs = source.gates) (sign : Heralds) (service : Service) (extra : Nat)
    (env : String → ℝ) (initial : Quantum.Branch (p+extra)) (clean : Clean d p initial.quantum) :
    ((paths sign service [] bs).flatMap fun x ↦
      (x.raw.foldl (Native.act extra env) [initial]).map Quantum.Branch.quantum).sum =
      ideal env source.gates initial.quantum := by
  rw [complete_channel bs sign service extra env initial clean,matched]

def cost {d p} (bs : List (Bank d p)) := (bs.map Bank.finishNs).sum

def Bounds {d p} (src : List Normalized.Gate) (lib : List (Bank d p)) (v : List Nat) :=
  ∀ i ∈ List.range (src.length+1), ∀ b ∈ lib,
    (src.drop i).take b.gates.length = b.gates →
    v[i]?.getD 0 ≤ b.finishNs + v[i+b.gates.length]?.getD 0

private instance {d p} (gs : List Normalized.Gate) (bs : List (Bank d p)) (v : List Nat) :
    Decidable (Bounds gs bs v) := by unfold Bounds; infer_instance

private theorem lower {d p lib src v} (bounds : @Bounds d p src lib v)
    (terminal : v[src.length]?.getD 0 = 0) (bs : List (Bank d p))
    (members : ∀ b ∈ bs, b ∈ lib) (pre : List Normalized.Gate) (fit : src = pre ++ gateList bs) :
    v[pre.length]?.getD 0 ≤ cost bs := by
  induction bs generalizing pre with
  | nil =>
    simp [gateList] at fit
    simpa [fit,cost] using terminal.le
  | cons b bs ih =>
    have eq : src = pre ++ (b.gates ++ gateList bs) := fit
    have edge := bounds pre.length (by simp [eq]) b (members _ List.mem_cons_self)
      (by simp [eq])
    have tail := ih (fun x hx ↦ members x (List.mem_cons_of_mem b hx))
      (pre ++ b.gates) (by simpa [List.append_assoc] using eq)
    exact edge.trans (Nat.add_le_add_left (by simpa using tail) _)

/-- Minimum sum of worst recorded block durations over all exact covers from this library. -/
theorem optimal_cover {d p lib src v} (bounds : @Bounds d p src lib v)
    (terminal : v[src.length]?.getD 0 = 0) (chosen : List (Bank d p))
    (tight : cost chosen = v[0]?.getD 0) (other : List (Bank d p))
    (inside : ∀ b ∈ other, b ∈ lib) (fits : gateList other = src) :
    cost chosen ≤ cost other := by
  rw [tight]
  exact lower bounds terminal other inside [] (by simpa using fits.symm)

/-- Among exact covers on this machine the chosen sequence has the least attainable
worst-case completion time when every signed arm respects its declared service bounds. -/
theorem optimal_worst_case {d p lib src v} (bounds : @Bounds d p src lib v)
    (terminal : v[src.length]?.getD 0 = 0) (chosen : List (Bank d p))
    (tight : cost chosen = v[0]?.getD 0) (other : List (Bank d p))
    (inside : ∀ b ∈ other, b ∈ lib) (fits : gateList other = src) :
    SequenceBudget.Runtime (chosen.map Bank.timing) (cost chosen) ∧
    SequenceBudget.Runtime (other.map Bank.timing) (cost other) ∧
    ∀ t, SequenceBudget.Runtime (chosen.map Bank.timing) t → t ≤ cost other := by
  have sharp (bs : List (Bank d p)) : SequenceBudget.Runtime (bs.map Bank.timing) (cost bs) := by
    have h := SequenceBudget.attain (bs.map Bank.timing) (by
      intro a ha
      obtain ⟨b, _, rfl⟩ := List.mem_map.mp ha
      exact b.nonempty)
    simpa [cost,Bank.finishNs,List.map_map,Function.comp_def] using h
  refine ⟨sharp chosen, sharp other, fun t hr ↦ ?_⟩
  have le : t ≤ cost chosen := by
    simpa [cost,Bank.finishNs,List.map_map,Function.comp_def] using SequenceBudget.runtime_le hr
  exact le.trans (optimal_cover bounds terminal chosen tight other inside fits)

/-- Bind global ion addresses, installed calibrations, and resting places at each splice. -/
private def boundary (w run : Json) (closed : Bool := true) : Except String Json := do
  let machine ← run.getObjVal? "machine"
  let m ← fromJson? (α := Circuit.Machine) machine
  let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
  let slots := (EndpointProjection.modules m jobs).flatMap fun owner ↦
    (EndpointProjection.usedSlots m jobs owner).map (owner,·)
  let mut modules := #[]
  for item in (← w.getObjValAs? (List Json) "endpoints") do
    let hw ← item.getObjVal? "hardware"
    let h ← fromJson? (α := EndpointSemantics.Hardware) hw
    let ep ← item.getObjValAs? HardwareExecution "execution"
    if closed && finalPlacement h.device ep.initial ep.instructions != ep.initial then
      throw "module does not return its ions to the block entry placement"
    modules := modules.push (Json.mkObj [("hardware",hw),("initial",toJson ep.initial)])
  return Json.mkObj [("machine",machine),("slots",toJson slots),("modules",toJson modules)]

private def rowIndex (jobs : List Circuit.Job) : Nat × Nat × Nat := Id.run do
  let mut signs := 0
  let mut bits := 0
  let mut count := 0
  for j in jobs do
    if j.prep.isSome then
      signs := 2*signs + j.negative.toNat
      bits := 4*bits + 2*j.m1.toNat + j.m2.toNat
      count := count+1
  return (count,signs,bits)

private instance (d : Nat) (g : Normalized.Gate) : Decidable (g.OperandsValid d) := by
  cases g <;> simp only [Normalized.Gate.OperandsValid] <;> infer_instance

private def readBank (d p : Nat) (interface controller : Json) (cap : Option Nat) (rows : List Json) (closed : Bool := true) :
    Except String (Bank d p) := do
  let some first := rows.head? | throw "empty native feedback table"
  let baseline ← first.getObjVal? "circuit"
  let text ← if let .ok routed := baseline.getObjVal? "routing" then routed.getObjValAs? String "source"
             else baseline.getObjValAs? String "source"
  let source ← EndpointSemantics.normalizedGates text true
  let firstJobs ← baseline.getObjValAs? (List Circuit.Job) "jobs"
  let shape (j : Circuit.Job) := (j.gate,j.prep.map (·.slots))
  let (r,_,_) := rowIndex firstJobs
  unless rows.length == 2^r * 4^r do throw "incomplete native feedback table"
  let mut programs : Array (RetimedChannel.Instrument d p r source.gates) := #[]
  let mut chronological : Array (Nat × Json) := #[]
  let mut timings : Array (SequenceBudget.Arm NetworkRetiming.Resource) := #[]
  for (w,i) in rows.zipIdx do
    let run ← w.getObjVal? "circuit"
    let jobs ← run.getObjValAs? (List Circuit.Job) "jobs"
    unless jobs.map shape == firstJobs.map shape do throw "feedback arm changes its gate or slot requests"
    let (n,s,m) := rowIndex jobs
    unless n == r && s*4^r+m == i do throw "missing or duplicate herald/readout specialization"
    unless (← boundary w run closed) == interface do throw "native block changes its device or wire placement"
    let clock ← w.getObjValAs? EndpointClock.Clock "clock"
    let physicalRows ← NetworkRetiming.clockRows clock
    let costs := physicalRows.filterMap fun r ↦ r.command.factory.map (fun job ↦ (job,r.node.ns))
    let high := fun j ↦ cap.getD ((costs.lookup j).getD 0)
    let code := physicalRows.map NetworkRetiming.Row.command
    timings := timings.push ⟨code, high, SequenceBudget.physical code high, rfl⟩
    let key := jobs.foldl (fun k j ↦ if j.prep.isSome then
      8*k + 4*j.negative.toNat + 2*j.m1.toNat + j.m2.toNat else k) 0
    chronological := chronological.push (key,w)
    programs := programs.push (← RetimedChannel.checkedArm w d p r source.gates)
  let cases := (chronological.toList.mergeSort (fun a b ↦ a.1 ≤ b.1)).map Prod.snd
  let _ ← FeedbackPolicy.verifyFile (Json.mkObj [("networks",toJson cases),("bank",controller)])
  if empty : timings.toList = [] then throw "empty physical timing library" else
   if size : programs.size = 2^r * 4^r then
     if valid : ∀ g ∈ source.gates, g.OperandsValid d then
       return ⟨r,timings.toList,empty,source.gates,valid,fun s m ↦ programs[s.val*4^r+m.val]'(by
         rw [size]; exact (Nat.add_lt_add_left m.isLt _).trans_le
           (by simpa [Nat.succ_mul] using Nat.mul_le_mul_right (4^r) s.isLt))⟩
     throw "invalid block gate address"
   throw "native program count differs from its herald/readout table"

private def physicalInterface (interface : Json) : Except String Json := do
  let modules ← interface.getObjValAs? (List Json) "modules"
  return interface.setObjVal! "modules" (toJson (← modules.mapM (·.getObjVal? "hardware")))

private def positions (w : Json) : Except String (PlacementCover.Position × PlacementCover.Position) := do
  let endpoints ← w.getObjValAs? (List Json) "endpoints"
  let pairs ← endpoints.mapM fun endpoint ↦ do
    let hw ← endpoint.getObjValAs? EndpointSemantics.Hardware "hardware"
    let ep ← endpoint.getObjValAs? HardwareExecution "execution"
    return (ep.initial,finalPlacement hw.device ep.initial ep.instructions)
  return (pairs.map Prod.fst,pairs.map Prod.snd)

private def entry {d p} (key : Nat) (bank : Bank d p) (rows : List Json) : Except String PlacementCover.Entry := do
  let some first := rows.head? | throw "empty physical block"
  let initial := (← positions first).1
  let exits ← rows.mapM fun row ↦ Prod.snd <$> positions row
  return ⟨key,bank.gates,bank.finishNs,initial,exits⟩

/-- At a valid splice every signed exit starts the next block. Among all such covers,
the selected physical program attains the smallest bounded worst-case time. -/
theorem optimal_spliced_worst_case {d p src lib rows}
    (bound : PlacementCover.Bounds src lib rows) (chosen : List PlacementCover.Entry)
    (bs : List (Bank d p)) (priced : cost bs = PlacementCover.cost chosen)
    (tight : PlacementCover.cost chosen = PlacementCover.value rows none 0)
    (other : List PlacementCover.Entry) (alternative : List (Bank d p))
    (priceOther : cost alternative = PlacementCover.cost other)
    (members : ∀ x ∈ other, x ∈ lib) (legal : PlacementCover.legal none other = true)
    (fit : PlacementCover.gates other = src) :
    SequenceBudget.Runtime (bs.map Bank.timing) (cost bs) ∧
    SequenceBudget.Runtime (alternative.map Bank.timing) (cost alternative) ∧
    ∀ t, SequenceBudget.Runtime (bs.map Bank.timing) t → t ≤ cost alternative := by
  have sharp (xs : List (Bank d p)) : SequenceBudget.Runtime (xs.map Bank.timing) (cost xs) := by
    have h := SequenceBudget.attain (xs.map Bank.timing) (by
      intro a ha
      obtain ⟨b, _, rfl⟩ := List.mem_map.mp ha
      exact b.nonempty)
    simpa [cost,Bank.finishNs,List.map_map,Function.comp_def] using h
  refine ⟨sharp bs,sharp alternative,fun t hr ↦ ?_⟩
  have le : t ≤ cost bs := by
    simpa [cost,Bank.finishNs,List.map_map,Function.comp_def] using SequenceBudget.runtime_le hr
  rw [priced] at le
  rw [priceOther]
  exact le.trans (PlacementCover.optimal_cover bound chosen other tight members legal fit)

private def verifyPlacements {d p} (bs : List (Bank d p)) (source : List Normalized.Gate) (library chosen : List PlacementCover.Entry)
    (rows : PlacementCover.BoundsTable) : Except String Unit := do
  unless rows.length == library.length+1 && rows.all (·.length == source.length+1) do
    throw "incomplete placement optimization bounds"
  unless PlacementCover.legal none chosen do throw "native blocks have incompatible physical ion placements"
  unless PlacementCover.gates chosen == source do throw "linked placements differ from source gates"
  if bound : PlacementCover.Bounds source library rows then
    if tight : PlacementCover.cost chosen = PlacementCover.value rows none 0 then
      if priced : cost bs = PlacementCover.cost chosen then
        have _ := optimal_spliced_worst_case bound chosen bs priced tight
        return ()
      throw "placement prices differ from installed native blocks"
    throw "selected native sequence misses the placement-constrained optimum"
  throw "invalid lower bound for a physically composable block"

/-- A successful link retains the checked native banks and their match to the parsed gates. -/
structure Linked (source : EndpointSemantics.UnitarySource) where
  physical : Nat
  blocks : List (Bank source.stages.expanded.qubits physical)
  matchesSource : gateList blocks = source.gates
  report : Json

/-- Validate the installed signed instruments once, independently of the circuit to be linked. -/
def readLibrary (d : Nat) (library : List (List Json)) (controllers : List Json)
    (cap : Option Nat) (spliced : Bool) : Except String ((p : Nat) × List (Bank d p)) := do
  let mut interface := Json.null
  let mut p := d
  if let some w := library.head?.bind List.head? then
    let run ← w.getObjVal? "circuit"
    interface ← boundary w run (!spliced)
    p := d + (← interface.getObjValAs? (List (Nat × Nat)) "slots").length
  unless controllers.length == library.length do throw "missing installed controller for a native block"
  let tables ← (controllers.zip library).mapM fun (ctl, rows) ↦ do
    if spliced then
      let some first := rows.head? | throw "empty native feedback table"
      let localEntry ← boundary first (← first.getObjVal? "circuit") false
      unless (← physicalInterface localEntry) == (← physicalInterface interface) do
        throw "native block changes the installed hardware or wire addresses"
      readBank d p localEntry ctl cap rows false
    else readBank d p interface ctl cap rows
  return ⟨p, tables⟩

def link (source : EndpointSemantics.UnitarySource) (j : Json) : Except String (Linked source) := do
  let library ← j.getObjValAs? (List (List Json)) "banks"
  let order ← j.getObjValAs? (List Nat) "order"
  let spliced := (j.getObjVal? "placementBoundsNs").isOk
  let d := source.stages.expanded.qubits
  let controllers ← j.getObjValAs? (List Json) "controllers"
  let cap ← if (j.getObjVal? "bellBoundNs").isOk then some <$> j.getObjValAs? Nat "bellBoundNs" else pure none
  let ⟨p, tables⟩ ← readLibrary d library controllers cap spliced
  let bs ← order.mapM fun i ↦ tables[i]?.elim (throw "absent native block") pure
  if h : gateList bs = source.gates then
    have _ := retimed_source_channel bs source h
    let mut optimizer := if cap.isSome then ``optimal_worst_case else ``optimal_cover
    let mut placement := []
    if spliced then
      let catalog ← ((tables.zip library).zipIdx).mapM fun ((bank,rows),k) ↦ entry k bank rows
      let chosen ← order.mapM fun k ↦ catalog[k]?.elim (throw "absent physical block") pure
      verifyPlacements bs source.gates catalog chosen (← j.getObjValAs? PlacementCover.BoundsTable "placementBoundsNs")
      optimizer := if cap.isSome then ``optimal_spliced_worst_case else ``PlacementCover.optimal_cover
      placement := [("placementTheorem",toJson (toString ``PlacementCover.join_sound))]
    else
      let v ← j.getObjValAs? (List Nat) "boundsNs"
      unless v.length == source.gates.length+1 do throw "incomplete optimization bounds"
      let bound ← show Except String (PLift (Bounds source.gates tables v)) from do
        if h : _ then return ⟨h⟩ else throw "invalid lower bound for a matching native block"
      if terminal : v[source.gates.length]?.getD 0 = 0 then
        if tight : cost bs = v[0]?.getD 0 then
          have _ := optimal_worst_case bound.down terminal bs tight
          pure ()
        else throw "selected native sequence misses the certified optimum"
      else throw "nonzero terminal cost"
    let budget := cap.toList.flatMap fun n ↦ [("bellBoundNs",toJson n),
      ("libraryWorstNs",toJson (tables.map Bank.finishNs))]
    let report := Json.mkObj (budget ++ placement ++ [("theorem",toJson (toString ``retimed_source_channel)),
      ("blockDispatchTheorem",toJson (toString ``FeedbackPolicy.Controller.issue_exact)),
      ("optimizerTheorem",toJson (toString optimizer)),("worstBlockSumNs",toJson (cost bs)),
      ("physicalQubits",toJson p),("dataQubits",toJson d),("blocks",toJson bs.length),
      ("checkedPrograms",toJson (library.map List.length).sum),("remoteCalls",toJson (count bs)),
      ("signedBranches",toJson (8^count bs : Nat)),("readoutsPerSign",toJson (4^count bs : Nat))])
    return ⟨p, bs, h, report⟩
  throw "linked block order differs from the parsed input circuit"

def verifyFile (j : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  return (← link source j).report

end QCCD.Distributed.NativeSequence

open Lean QCCD.Distributed.NativeSequence in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_SEQUENCE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
