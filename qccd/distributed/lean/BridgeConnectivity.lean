import BridgePath

/-! Reachability suffices for relay synthesis, even when the supplied optical walk
revisits modules. The admissible wire-pair relation can describe any layout. -/
namespace QCCD.Distributed.BridgeConnectivity

open BridgePath

private inductive Simple (link : Nat → Nat → Prop) (t : Nat) : Nat → List Nat → Prop
  | direct {c} : link c t → c ≠ t → Simple link t c []
  | via {c b ms} : link c b → Simple link t b ms → c ∉ b :: ms ++ [t] →
      Simple link t c (b :: ms)

private theorem suffix {link t c ms} (p : Simple link t c ms) (x : Nat) (hx : x ∈ c :: ms) :
    ∃ tail, Simple link t x tail := by
  induction p with
  | direct hop ne =>
    simp only [List.mem_singleton] at hx
    exact hx ▸ ⟨[], .direct hop ne⟩
  | via hop rest fresh ih =>
    rcases List.mem_cons.mp hx with rfl | h
    · exact ⟨_, .via hop rest fresh⟩
    · exact ih h

private theorem erase_loops {link c t} (walk : Relation.ReflTransGen link c t) :
    c = t ∨ ∃ ms, Simple link t c ms := by
  induction walk using Relation.ReflTransGen.head_induction_on with
  | refl => exact Or.inl rfl
  | @head c b hop _ ih =>
    by_cases done : c = t
    · exact Or.inl done
    right
    rcases ih with rfl | ⟨ms, p⟩
    · exact ⟨[], .direct hop done⟩
    by_cases revisit : c ∈ b :: ms
    · exact suffix p c revisit
    · exact ⟨b :: ms, .via hop p (by simpa [List.mem_cons, List.mem_append, done] using revisit)⟩

private theorem simple_path {link t c ms} (p : Simple link t c ms) :
    (c :: ms).Nodup ∧ t ∉ c :: ms ∧ ∀ e ∈ edges c (ms ++ [t]), link e.1 e.2 := by
  induction p with
  | direct hop ne => simpa [edges,Ne.symm ne] using hop
  | @via c b ms hop _ fresh ih =>
    obtain ⟨nd, away, hs⟩ := ih
    have h : c ∉ b :: ms ∧ c ≠ t := by
      simpa [List.mem_cons, List.mem_append, and_assoc] using fresh
    refine ⟨List.nodup_cons.mpr ⟨h.1,nd⟩, ?_, ?_⟩
    · simpa [Ne.symm h.2] using away
    · intro e he
      rcases List.mem_cons.mp he with rfl | tail
      · exact hop
      · exact hs _ tail

/-- For every design, distinct reachable wires have a realization whose only
two-wire operations are admissible and whose action restores every other wire.
The relation can include intra-module gates and usable optical links. -/
theorem reachable_cnot {link : Nat → Nat → Prop} {c t : Nat}
    (walk : Relation.ReflTransGen link c t) (distinct : c ≠ t) :
    ∃ ms, (c :: ms ++ [t]).Nodup ∧
      (∀ e ∈ program c t ms, link e.1 e.2) ∧
      (∀ v, run (program c t ms) v = Bridge.step (·+·) (c,t) v) ∧
      (program c t ms).length = (if ms.isEmpty then 1 else 4 * ms.length) := by
  obtain ⟨ms, p⟩ := (erase_loops walk).resolve_left distinct
  obtain ⟨nd, away, hops⟩ := simple_path p
  refine ⟨ms, ?_, program_neighbors c t ms _ hops, four_sweeps c t ms nd away,
    program_length c t ms⟩
  change ((c::ms) ++ [t]).Nodup
  apply List.nodup_append.mpr
  refine ⟨nd, by simp, ?_⟩
  intro x hx y hy eq
  exact away ((eq.trans (List.mem_singleton.mp hy)) ▸ hx)

open QCCD.OpenQASM

/-- A lowering of an entire normalized circuit. Local gates are copied verbatim.
Each substituted CNOT carries its own path, adjacency, and all-input effect. -/
inductive Routed (link : Nat → Nat → Prop) : List Normalized.Gate → List Normalized.Gate → Prop
  | nil : Routed link [] []
  | localGate {θ φ angle q src out} : Routed link src out →
      Routed link (.u θ φ angle q :: src) (.u θ φ angle q :: out)
  | cnot {c t ms src out} : (c :: ms ++ [t]).Nodup →
      (∀ e ∈ program c t ms, link e.1 e.2) →
      (∀ v, run (program c t ms) v = Bridge.step (·+·) (c,t) v) →
      Routed link src out →
      Routed link (.cx c t :: src) ((program c t ms).map Bridge.gate ++ out)

/-- For every finite source gate stream, reachability of every interacting pair
suffices to synthesize a legal stream in the logical relay model. -/
theorem reachable_circuit (link : Nat → Nat → Prop) (src : List Normalized.Gate)
    (feasible : ∀ c t, .cx c t ∈ src → c ≠ t ∧ Relation.ReflTransGen link c t) :
    ∃ out, Routed link src out := by
  induction src with
  | nil => exact ⟨[], .nil⟩
  | cons g src ih =>
    obtain ⟨out, tail⟩ := ih (fun c t h ↦ feasible c t (List.mem_cons_of_mem _ h))
    cases g with
    | u => exact ⟨_, .localGate tail⟩
    | cx c t =>
      obtain ⟨distinct, walk⟩ := feasible c t List.mem_cons_self
      obtain ⟨ms, simple, adj, correct, _⟩ := reachable_cnot walk distinct
      exact ⟨_, .cnot simple adj correct tail⟩

/-- A routed circuit realizes the source's QCCDCert density map on every register
extension. No clean-data assumption is made on the intermediate wires. -/
theorem Routed.exact {d link src out} (r : Routed link src out)
    (valid : ∀ a b, link a b → Bridge.Valid d (a,b))
    (operands : ∀ c t, .cx c t ∈ src → Bridge.Valid d (c,t)) : Bridge.Same d src out := by
  induction r with
  | nil => intro; intros; rfl
  | localGate rest ih =>
    apply Bridge.append_same (a := [_]) (b := [_]) (by intro; intros; rfl)
    exact ih (fun c t h ↦ operands c t (List.mem_cons_of_mem _ h))
  | @cnot c t ms src out _ allowed effect rest ih =>
    have va : ∀ e ∈ [(c,t)], Bridge.Valid d e := by simpa using operands c t List.mem_cons_self
    have vb : ∀ e ∈ program c t ms, Bridge.Valid d e := fun e h ↦ valid _ _ (allowed e h)
    have eq := Bridge.same_of_pull va vb (fun v ↦ (effect v).symm)
    simpa [Bridge.gate] using Bridge.append_same eq
      (ih (fun a b h ↦ operands a b (List.mem_cons_of_mem _ h)))

def Allowed (d : Nat) (link : Nat → Nat → Prop) : Normalized.Gate → Prop
  | .u _ _ _ q => q < d
  | .cx c t => Bridge.Valid d (c,t) ∧ link c t

theorem Routed.allowed {d link src out} (r : Routed link src out)
    (valid : ∀ a b, link a b → Bridge.Valid d (a,b))
    (bounds : ∀ g ∈ src, g.OperandsValid d) : ∀ g ∈ out, Allowed d link g := by
  induction r with
  | nil => simp
  | localGate _ ih =>
    intro g mem
    rcases List.mem_cons.mp mem with rfl | tail
    · exact bounds _ List.mem_cons_self
    · exact ih (fun a ha ↦ bounds a (List.mem_cons_of_mem _ ha)) g tail
  | cnot _ adj _ _ ih =>
    intro g mem
    rcases List.mem_append.mp mem with routed | tail
    · obtain ⟨e,he,rfl⟩ := List.mem_map.mp routed
      exact ⟨valid _ _ (adj e he), adj e he⟩
    · exact ih (fun a ha ↦ bounds a (List.mem_cons_of_mem _ ha)) g tail

/-- Every finite feasible normalized circuit on every valid wire graph has a legal
logical compilation with exactly its QCCDCert quantum semantics. -/
theorem verified_synthesis (d : Nat) (link : Nat → Nat → Prop) (src : List Normalized.Gate)
    (valid : ∀ a b, link a b → Bridge.Valid d (a,b))
    (bounds : ∀ g ∈ src, g.OperandsValid d)
    (feasible : ∀ c t, .cx c t ∈ src → Relation.ReflTransGen link c t) :
    ∃ out, Routed link src out ∧ (∀ g ∈ out, Allowed d link g) ∧ Bridge.Same d src out := by
  obtain ⟨out,r⟩ := reachable_circuit link src fun c t h ↦
    ⟨(bounds (.cx c t) h).2.2, feasible c t h⟩
  exact ⟨out,r,r.allowed valid bounds,r.exact valid (fun c t h ↦ bounds (.cx c t) h)⟩

private def walk (link : Nat → Nat → Prop) [DecidableRel link] (t a : Nat) :
    (rest : List Nat) → Except String (PLift (Relation.ReflTransGen link a t))
  | [] => do
    if h : a = t then return ⟨h ▸ .refl⟩
    throw "relay path does not end at the source gate's target"
  | b :: bs => do
    if hop : link a b then
      let ⟨tail⟩ ← walk link t b bs
      return ⟨tail.head hop⟩
    throw "invalid hop in topology witness"

private def feasible (d : Nat) (link : Nat → Nat → Prop) [DecidableRel link] :
    (gs : List Normalized.Gate) → List (List Nat) →
    Except String (PLift (∀ c t, .cx c t ∈ gs → Bridge.Valid d (c,t) ∧ Relation.ReflTransGen link c t))
  | [], [] => .ok ⟨by simp⟩
  | .u .. :: gs, ps => do
    let ⟨tail⟩ ← feasible d link gs ps
    return ⟨by simpa using tail⟩
  | .cx c t :: gs, (a::rest)::ps => do
    if h : a = c ∧ Bridge.Valid d (c,t) then
      let ⟨path⟩ ← walk link t c rest
      let ⟨tail⟩ ← feasible d link gs ps
      return ⟨by
        intro x y mem
        rcases List.mem_cons.mp mem with eq | later
        · cases eq; exact ⟨h.2,path⟩
        · exact tail _ _ later⟩
    throw "invalid operands in topology witness"
  | _, _ => .error "missing or extra path for the source circuit"

open Lean in
def verifyFile (input : Json) : Except String Json := do
  let report ← BridgePath.verifyFile input
  let original ← EndpointSemantics.normalizedGates
    (← (← input.getObjVal? "routing").getObjValAs? String "source") true
  let m ← input.getObjValAs? Circuit.Machine "machine"
  let d := m.homes.length
  let link := fun a b ↦ Bridge.Valid d (a,b) ∧ neighbor m (a,b) = true
  let ⟨reachable⟩ ← feasible d link original.gates (← report.getObjValAs? (List (List Nat)) "wirePaths")
  letI (g : Normalized.Gate) : Decidable (g.OperandsValid d) := by
    cases g <;> unfold Normalized.Gate.OperandsValid <;> infer_instance
  if bounds : ∀ g ∈ original.gates, g.OperandsValid d then
    have _ := verified_synthesis d link original.gates (fun _ _ h ↦ h.1) bounds
      (fun a b h ↦ (reachable a b h).2)
    return report.setObjVal! "synthesisTheorem" (toJson "QCCD.Distributed.BridgeConnectivity.verified_synthesis")
  else throw "source gate addresses an invalid wire"

end QCCD.Distributed.BridgeConnectivity

open Lean QCCD.Distributed.BridgeConnectivity in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BRIDGE_SYNTHESIS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
