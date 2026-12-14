import CircuitPortfolio

/-! Enumerate physically adjacent relay paths using edges present in the installed signed blocks. -/
namespace QCCD.Distributed.NativeRelayRoutes

open Lean QCCD.OpenQASM LibraryLanguage Bridge BridgePath CircuitPortfolio NativeCoverSearch PlacementCover

def paths (net : Nat → Nat → Bool) (c t : Nat) (available : List Nat) : List (List Nat) :=
  (if net c t then [[]] else []) ++ available.attach.flatMap fun v ↦
    if net c v.val then
      (paths net v.val t (available.erase v.val)).map (v.val :: ·)
    else []
termination_by available.length
decreasing_by
  have h := v.property
  have pos : 0 < available.length := List.length_pos_of_mem h
  rw [List.length_erase_of_mem h]
  omega

private theorem nil_mem (net : Nat → Nat → Bool) (c t : Nat) (vs : List Nat) :
    [] ∈ paths net c t vs ↔ net c t = true := by
  rw [paths]
  simp only [List.mem_append, List.mem_flatMap]
  constructor
  · rintro (h | ⟨v, _, h⟩)
    · split at h <;> simp_all
    · split at h <;> simp_all
  · intro h; simp [h]

private theorem cons_mem (net : Nat → Nat → Bool) (c t : Nat) (vs : List Nat) (v : Nat)
    (tail : List Nat) : v :: tail ∈ paths net c t vs ↔
      v ∈ vs ∧ net c v = true ∧ tail ∈ paths net v t (vs.erase v) := by
  rw [paths]
  simp only [List.mem_append, List.mem_flatMap]
  constructor
  · rintro (h | ⟨p, _, h⟩)
    · split at h <;> simp_all
    · split at h
      next edge =>
        obtain ⟨xs, hx, eq⟩ := List.mem_map.mp h
        obtain ⟨same, rfl⟩ := List.cons.inj eq
        exact same ▸ ⟨p.property, edge, hx⟩
      next => contradiction
  · rintro ⟨hv, edge, rest⟩
    right
    refine ⟨⟨v, hv⟩, by simp, ?_⟩
    simp [edge, rest]

/-- The search visits precisely the simple sequences of admissible interior wires whose
    directed edges exist. Supplying all resident wires except the two endpoints gives every
    simple path between those endpoints. -/
theorem paths_exact (net : Nat → Nat → Bool) (c t : Nat) (vs ms : List Nat) (nd : vs.Nodup) :
    ms ∈ paths net c t vs ↔ ms.Nodup ∧ (∀ v ∈ ms, v ∈ vs) ∧
      ∀ e ∈ edges c (ms ++ [t]), net e.1 e.2 = true := by
  induction ms generalizing c vs with
  | nil => simp [nil_mem, edges]
  | cons v tail ih =>
    rw [cons_mem, ih v (vs.erase v) (List.Nodup.erase v nd)]
    simp only [List.nodup_cons, List.cons_append, edges, List.forall_mem_cons, nd.mem_erase_iff]
    constructor
    · rintro ⟨hv, head, distinct, inside, reachable⟩
      exact ⟨⟨fun mem ↦ (inside v mem).1 rfl, distinct⟩, ⟨hv, fun x hx ↦ (inside x hx).2⟩,
        head, reachable⟩
    · rintro ⟨⟨fresh, distinct⟩, ⟨hv, inside⟩, head, reachable⟩
      exact ⟨hv, head, distinct, fun x hx ↦ ⟨fun eq ↦ fresh (eq ▸ hx), inside x hx⟩, reachable⟩

/-- Missing native edges cannot occur anywhere in a physically joinable program. -/
theorem covered_gate {lib prev stream path g} (legal : Covers lib prev stream path)
    (member : g ∈ stream) : ∃ b ∈ lib, g ∈ b.gates := by
  rw [← legal.2.2] at member
  obtain ⟨b, hb, gate⟩ := List.mem_flatMap.mp member
  exact ⟨b, legal.1 _ hb, gate⟩

private def wires (d c t : Nat) := ((List.range d).erase c).erase t

theorem wire_paths_exact (net : Nat → Nat → Bool) (d c t : Nat) (ms : List Nat) :
    ms ∈ paths net c t (wires d c t) ↔ ms.Nodup ∧
      (∀ v ∈ ms, v ≠ t ∧ v ≠ c ∧ v < d) ∧
      ∀ e ∈ edges c (ms ++ [t]), net e.1 e.2 = true := by
  have nd := List.nodup_range (n := d)
  simpa only [wires, (List.Nodup.erase c nd).mem_erase_iff, nd.mem_erase_iff, List.mem_range]
    using paths_exact net c t (wires d c t) ms (List.Nodup.erase t (List.Nodup.erase c nd))

private def cxQasm (width : Nat) (word : List Edge) :=
  s!"OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[{width}];\n" ++ String.join
    (word.map fun e ↦ s!"cx q[{e.1}],q[{e.2}];\n")

private def addRoutes (width : Nat) (src : Word) (lib : Json) : Except String (Json × Nat) := do
  let banks ← lib.getObjValAs? (List (List Json)) "banks"
  let some first := banks.head?.bind List.head? | throw "empty native installation"
  let machine ← (← first.getObjVal? "circuit").getObjValAs? Circuit.Machine "machine"
  let d := machine.homes.length
  if width > d then return (lib, 0)
  let mut available : Std.HashSet Edge := ∅
  for bank in banks do
    let some arm := bank.head? | throw "empty native block"
    let run ← arm.getObjVal? "circuit"
    let input := (run.getObjVal? "routing").toOption.getD run
    let src ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
    for g in src.gates do
      if let .cx c t := g then available := available.insert (c, t)
  let net := fun c t ↦ available.contains (c,t) && neighbor machine (c,t)
  let mut routes := #[]
  for g in src.eraseDups do
    if let .cx c t := g then
      let original := cxQasm width [(c,t)]
      for ms in paths net c t (wires d c t) do
        let hops := program c t ms
        let spec := Json.mkObj [("source", toJson original), ("cxSpans", toJson [hops.length])]
        routes := routes.push (Json.mkObj [("source", toJson (cxQasm d hops)), ("routing", spec)])
  let declared ← lib.getObjValAs? (List Json) "routes"
  return (lib.setObjVal! "routes" (toJson (declared ++ routes.toList).eraseDups), routes.size)

def verifyFile (packet : Json) : Except String Json := do
  let input ← EndpointSemantics.normalizedGates (← packet.getObjValAs? String "source") true
  let libs ← packet.getObjValAs? (List Json) "libraries"
  let (expanded, counts) := (← libs.mapM (addRoutes input.stages.expanded.qubits input.gates)).unzip
  let proof ← CircuitPortfolio.verifyFile (packet.setObjVal! "libraries" (toJson expanded))
  return proof.setObjVal! "routeEnumerationTheorem" (toJson (toString ``wire_paths_exact))
    |>.setObjVal! "nativeRelayPaths" (toJson counts)

end QCCD.Distributed.NativeRelayRoutes

open Lean QCCD.Distributed.NativeRelayRoutes in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_RELAY_ROUTES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
