import PlacementSearch
import QCCD.Dynamic.RoutingPolicy
import Mathlib.Data.Fintype.BigOperators

/-! Simultaneous shuttle reachability on a calibrated QCCDCert device. -/

namespace QCCD.Distributed.JointShuttles

open Dynamic Lean

private def available (hw : Hardware) (q : Nat) (pos : Placement) : List Move :=
  (List.range q).flatMap fun ion ↦ ((List.range hw.paths.length).map fun i ↦
    (⟨ion,i⟩ : Move)).filter fun m ↦ decide (MoveAvailable hw (General.circuit q) pos m)

private theorem available_mem {hw q pos m} (ok : MoveAvailable hw (General.circuit q) pos m) :
    m ∈ available hw q pos ∧ m.ion < q := by
  cases eq : hw.paths[m.path]? with
  | none => simp [MoveAvailable,eq] at ok
  | some p =>
    obtain ⟨i,_⟩ := (show m.ion < q ∧ pos[m.ion]? = some p.src from by
      simpa [MoveAvailable,eq,General.circuit] using ok)
    have bound := (List.getElem?_eq_some_iff.mp eq).1
    refine ⟨List.mem_flatMap.mpr ⟨m.ion,List.mem_range.mpr i,List.mem_filter.mpr ⟨?_,by simpa⟩⟩,i⟩
    exact List.mem_map.mpr ⟨m.path,List.mem_range.mpr bound,rfl⟩

/-- Only extend a packet with a different ion on a compatible path. Mandatory waveforms
are checked on the complete packet, since its proper prefixes may all be illegal. -/
private def packets (hw : Hardware) : Nat → List Move → List (List Move)
  | 0, _ => [[]]
  | n+1, options => [] :: options.flatMap fun m ↦
    (packets hw n (options.filter fun k ↦ k.ion != m.ion && decide (PathsCompatible hw m k))).map
      (m :: ·)

private theorem packets_mem {hw : Hardware} {n : Nat} {options moves : List Move}
    (size : moves.length ≤ n) (inside : ∀ m ∈ moves, m ∈ options)
    (unique : (moves.map Move.ion).Nodup)
    (compat : ∀ m ∈ moves, ∀ k ∈ moves, m.ion ≠ k.ion → PathsCompatible hw m k) :
    moves ∈ packets hw n options := by
  induction n generalizing options moves with
  | zero => have := List.length_eq_zero_iff.mp (Nat.le_zero.mp size); simp [this,packets]
  | succ n ih =>
    cases moves with
    | nil => simp [packets]
    | cons m ms =>
      simp only [List.map_cons,List.nodup_cons] at unique
      have ne (k) (hk : k ∈ ms) : k.ion ≠ m.ion :=
        fun eq ↦ unique.1 (List.mem_map.mpr ⟨k,hk,eq⟩)
      apply List.mem_cons_of_mem
      apply List.mem_flatMap.mpr
      refine ⟨m,inside _ List.mem_cons_self,List.mem_map.mpr ⟨ms,?_,rfl⟩⟩
      apply ih (by simpa using size) _ unique.2
      · intro a ha b hb
        exact compat a (by simp [ha]) b (by simp [hb])
      · intro k hk
        have compatible := compat m List.mem_cons_self k (by simp [hk]) (Ne.symm (ne k hk))
        simp [inside k (by simp [hk]),ne k hk,compatible]

/-- The geometry search may evaluate these device assertions before assigning absolute times. -/
structure Policy where
  rules : Dynamic.RuleSet
  stable : ∀ r ∈ rules, ruleClockIndependent r = true
  blocked : List Move := []

private theorem retime (policy : Policy) {d q bits pos instruction a b}
    (legal : Dynamic.Legal d policy.rules q bits pos a instruction) :
    Dynamic.Legal d policy.rules q bits pos b instruction := by
  have shift (i) (h : Dynamic.RulesHold policy.rules (Dynamic.stepFrame d pos i a)) :
      Dynamic.RulesHold policy.rules (Dynamic.stepFrame d pos i b) := by
    intro r hr
    apply (evalRule_correct ..).mp
    rw [evalRule_clockIndependent d pos i b r (policy.stable _ hr),
        ← evalRule_clockIndependent d pos i a r (policy.stable _ hr)]
    exact (evalRule_correct ..).mpr (h r hr)
  exact And.intro legal.1 (And.intro (shift _ legal.2.1) (shift _ legal.2.2))

/-- A compiler may freeze work ions or reserve port sites during one delivery leg. -/
def permits (policy : Policy) (ms : List Move) : Bool :=
  ms.all fun m ↦ !policy.blocked.contains m

def respects (policy : Policy) (code : List HardwareInstruction) : Prop :=
  ∀ ms, HardwareInstruction.transport ms ∈ code → permits policy ms = true

theorem respects_unrestricted {policy : Policy} (empty : policy.blocked = []) (code) :
    respects policy code := by simp [respects,permits,empty]

/-- All QCCDCert core-legal transport instructions, including mandatory group rotations. -/
def next (policy : Policy) (d : Dynamic.Device) (q bits : Nat) (pos : Placement) :=
  let options := (available d.base.geometry q pos).filter fun m ↦ !policy.blocked.contains m
  let legal := (packets d.base.geometry q options).filter fun ms ↦
    permits policy ms && decide (Dynamic.Legal d policy.rules q bits pos 0 (.transport ms))
  -- Within a breadth-first layer, try the packet that disturbs fewer ions first.
  (legal.mergeSort (fun a b ↦ a.length ≤ b.length)).map fun ms ↦
    (ms, Dynamic.nextPlacement d pos (.transport ms))

theorem edge_iff {policy d q bits pos ms dest} :
    (ms,dest) ∈ next policy d q bits pos ↔
    Dynamic.Legal d policy.rules q bits pos 0 (.transport ms) ∧ permits policy ms = true ∧
      dest = Dynamic.nextPlacement d pos (.transport ms) := by
  constructor
  · intro h
    obtain ⟨moves,member,eq⟩ := List.mem_map.mp h
    cases eq
    have raw := (List.mergeSort_perm _ _).mem_iff.mp member
    obtain ⟨allowed,h⟩ := Bool.and_eq_true_iff.mp (List.mem_filter.mp raw).2
    exact ⟨of_decide_eq_true h,allowed,rfl⟩
  · rintro ⟨ok,allowed,rfl⟩
    have legal : TransportLegal d.base.geometry (General.circuit q) pos ms := ok.1.1.1.2.2.1
    have each := fun m hm ↦ available_mem (legal.2.2.1 m hm)
    have sub : (ms.map Move.ion).toFinset ⊆ Finset.range q := by
      intro i hi
      obtain ⟨m,hm,rfl⟩ := List.mem_map.mp (List.mem_toFinset.mp hi)
      exact Finset.mem_range.mpr (each m hm).2
    have size := Finset.card_le_card sub
    rw [List.toFinset_card_of_nodup legal.2.1,List.length_map,Finset.card_range] at size
    apply List.mem_map.mpr
    refine ⟨ms,(List.mergeSort_perm _ _).mem_iff.mpr (List.mem_filter.mpr
      ⟨?_,Bool.and_eq_true_iff.mpr ⟨allowed,decide_eq_true ok⟩⟩),rfl⟩
    exact packets_mem size (fun m hm ↦ List.mem_filter.mpr
      ⟨(each m hm).1,List.all_eq_true.mp allowed m hm⟩) legal.2.1 legal.2.2.2.1

def packet? : HardwareInstruction → Option (List Move)
  | .transport moves => some moves
  | _ => none

/-- Project an arbitrary admitted timed machine program, including gates and feedback, onto
the search graph. Exactly one edge is charged per transport instruction. -/
theorem project_run {policy : Policy} {d rules q nativeBits pos t code dest finish root rev searchBits}
    (run : Dynamic.Run d rules q nativeBits pos t code dest finish)
    (contains : policy.rules ⊆ rules)
    (safe : respects policy code)
    (prior : PlacementSearch.Run (next policy d q searchBits) root rev pos) :
    PlacementSearch.Run (next policy d q searchBits) root ((code.filterMap packet?).reverse ++ rev) dest := by
  induction run generalizing rev with
  | nil => simpa
  | @cons pos _ _ _ instruction rest head tail ih =>
    have later : respects policy rest := fun ms hm ↦ safe ms (List.mem_cons_of_mem _ hm)
    cases instruction with
    | transport ms =>
      have legal : Dynamic.Legal d policy.rules q searchBits pos _ (.transport ms) :=
        And.intro head.1 (And.intro (fun r hr ↦ head.2.1 r (contains hr))
          (fun r hr ↦ head.2.2 r (contains hr)))
      have extended := prior.step (edge_iff.mpr ⟨retime policy legal,safe ms List.mem_cons_self,rfl⟩)
      simpa [packet?,List.append_assoc] using ih later extended
    | _ => simpa [packet?] using ih later (by simpa using prior)

/-- A graph path is executable on the calibrated device, with the native transport durations. -/
theorem execute {policy d q bits initial rev dest}
    (walk : PlacementSearch.Run (next policy d q bits) initial rev dest) (start : Nat) :
    ∃ finish, Dynamic.Run d policy.rules q bits initial start
      (rev.reverse.map HardwareInstruction.transport) dest finish := by
  induction walk with
  | nil => exact ⟨start,.nil ..⟩
  | @step xs s ms t prev edge ih =>
    obtain ⟨finish,run⟩ := ih
    obtain ⟨core,_,rfl⟩ := edge_iff.mp edge
    have step := retime policy (b := finish) core
    exact ⟨_,by simpa using run.append (.cons step (.nil ..))⟩

private theorem path_respects {policy d q bits initial rev dest}
    (walk : PlacementSearch.Run (next policy d q bits) initial rev dest) :
    ∀ ms ∈ rev, permits policy ms = true := by
  induction walk with
  | nil => simp
  | step prev edge ih =>
    intro ms member
    rcases List.mem_cons.mp member with rfl | earlier
    · exact (edge_iff.mp edge).2.1
    · exact ih _ earlier

private def space (q sites : Nat) : Finset Placement :=
  Finset.univ.image fun f : Fin q → Fin sites ↦ List.ofFn fun i ↦ (f i).val

private theorem in_space {hw : Hardware} {q pos}
    (ok : PlacementValid hw (General.circuit q) pos) : pos ∈ space q hw.sites.length := by
  have len : pos.length = q := ok.1
  subst q
  apply Finset.mem_image.mpr
  refine ⟨fun i ↦ ⟨pos[i],ok.2.1 _ (List.getElem_mem ..)⟩,Finset.mem_univ _,?_⟩
  simp

private theorem population {policy} {d : Dynamic.Device} {q bits initial}
    (ok : PlacementValid d.base.geometry (General.circuit q) initial) {seen : Finset Placement}
    (reached : ∀ pos ∈ seen, ∃ xs, PlacementSearch.Run (next policy d q bits) initial xs pos) :
    seen.card ≤ d.base.geometry.sites.length ^ q := by
  have sub : seen ⊆ space q d.base.geometry.sites.length := by
    intro pos hp
    obtain ⟨xs,walk⟩ := reached pos hp
    cases walk with
    | nil => exact in_space ok
    | step _ edge =>
      obtain ⟨core,_,rfl⟩ := edge_iff.mp edge
      exact in_space core.1.1.1.2.1
  exact (Finset.card_le_card sub).trans (Finset.card_image_le.trans_eq (by simp))

/-- A physical lower bound quantifies over every rule set, start time and native program. -/
def LowerBound (policy : Policy) (d : Dynamic.Device) (q : Nat) (initial : Placement)
    (goal : Placement → Bool) (k : Nat) : Prop :=
  ∀ {rules nativeBits start code dest finish}, policy.rules ⊆ rules → Dynamic.Run d rules q nativeBits initial start code dest finish →
    respects policy code → goal dest = true → k ≤ (code.filterMap packet?).length

inductive Outcome (policy : Policy) (d : Dynamic.Device) (q bits : Nat) (initial : Placement)
    (goal : Placement → Bool) (budget : Nat) where
  | routed (batches : List (List Move)) (dest : Placement) (hit : goal dest = true)
      (executable : ∀ start, ∃ finish, Dynamic.Run d policy.rules q bits initial start
        (batches.map HardwareInstruction.transport) dest finish)
      (allowed : ∀ ms ∈ batches, permits policy ms = true)
      (optimal : LowerBound policy d q initial goal batches.length)
  | unreachable (noRoute : ∀ {rules nativeBits start code dest finish},
      policy.rules ⊆ rules → Dynamic.Run d rules q nativeBits initial start code dest finish → respects policy code → goal dest = false)
  | limited (lower : LowerBound policy d q initial goal (budget+1))
      (insufficient : budget < d.base.geometry.sites.length ^ q)

/-- With the finite placement bound as budget this decision is complete. A smaller budget
can still certify either a shortest route, physical impossibility, or a strict lower bound. -/
def route (policy : Policy) (d : Dynamic.Device) (q bits : Nat) (initial : Placement) (goal : Placement → Bool)
    (budget : Nat) (ok : PlacementValid d.base.geometry (General.circuit q) initial) :
    Outcome policy d q bits initial goal budget :=
  match PlacementSearch.search (next policy d q bits) initial goal budget with
  | .found walk hit shortest => .routed walk.rev.reverse walk.state hit (execute walk.legal)
      (by simpa using path_respects walk.legal) (by
      intro rules nativeBits start code dest finish contains run safe meets
      simpa using shortest (project_run run contains safe .nil) meets)
  | .impossible absent => .unreachable (fun contains run safe ↦ absent (project_run run contains safe .nil))
  | .limit rejected many => .limited (by
      intro rules nativeBits start code dest finish contains run safe meets
      by_contra! short
      have walk := project_run run contains safe (.nil (start := initial) (next := next policy d q bits))
      have h := rejected walk (by simpa using (show (code.filterMap packet?).length ≤ budget by omega))
      simp [meets] at h) (by
      obtain ⟨seen,more,visited⟩ := many
      exact more.trans_le (population ok visited))

structure Request where
  device : Dynamic.Device
  rules : Dynamic.RuleSet
  initial : Placement
  targets : List (List (Nat × Nat))
  maxEvents : Option Nat := none
  deriving FromJson

/-- Each alternative pins a set of ion identities. Other ions may move to clear a path. -/
def meets (targets : List (List (Nat × Nat))) (pos : Placement) : Bool :=
  targets.any fun pins ↦ pins.all fun (ion,site) ↦ pos[ion]? == some site

def solve (r : Request) : Except String Json := do
  let d := r.device
  let hw := d.base.geometry
  let q := r.initial.length
  unless decide (Dynamic.DeviceWellFormed d) && r.rules.all (ruleWellFormed d) do
    throw "invalid native device or rule"
  unless !r.targets.isEmpty && r.targets.all (fun pins ↦
      (pins.map Prod.fst).Nodup && pins.all (fun (i,s) ↦ i < q && s < hw.sites.length)) do
    throw "a target needs distinct existing ion IDs and declared sites"
  let rules := r.rules
  if stable : rules.all ruleClockIndependent then
    let policy : Policy := ⟨rules,List.all_eq_true.mp stable,[]⟩
    if ok : PlacementValid hw (General.circuit q) r.initial then
      let budget := r.maxEvents.getD (hw.sites.length ^ q)
      let result := route policy d q 0 r.initial (meets r.targets) budget ok
      let fields := [("theorem",toJson (toString ``route)),("rulesUsed",toJson rules.length),
        ("rulesSupplied",toJson r.rules.length)]
      match result with
      | .routed batches dest _ _ _ _ =>
        return Json.mkObj (fields ++ [("status",toJson "routed"),("batches",toJson batches),
          ("final",toJson dest),("events",toJson batches.length),
          ("duration",toJson (batches.map (fun ms ↦ instructionDuration d (.transport ms))).sum)])
      | .unreachable _ => return Json.mkObj (fields ++ [("status",toJson "unreachable")])
      | .limited _ _ => return Json.mkObj (fields ++
          [("status",toJson "limited"),("minimumEvents",toJson (budget+1))])
    else throw "invalid initial native placement"
  else throw "joint shuttle search requires clock-independent rules"

end QCCD.Distributed.JointShuttles

open Lean QCCD.Distributed.JointShuttles in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_JOINT_SHUTTLES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind fromJson? >>= solve)).compress
