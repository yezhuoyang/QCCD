import RegionalPlacement

/-! Check a proposed placement against the original circuit and the optical machine. -/
namespace QCCD.Distributed.OpticalPlacement

open Lean Circuit OpticalCut OpticalCutBinding OpticalSynthesis RegionalPlacement QCCD.OpenQASM

private def checkPacking (groups : List (List Nat)) (m : Machine) (src : List Normalized.Gate)
    (forest : Array ForestRow) (size : forest.size = m.capacity.length) (ok : designOK m)
    (rows : ∀ i ∈ List.range forest.size, rowOK m forest i = true)
    (bounds : ∀ g ∈ src, g.OperandsValid m.homes.length) (paths : Connected m src (home m)) :
    Except String Json := do
  let label := fun i ↦ forest[i]!.root
  let edges := interactions src
  if closed : ∀ l ∈ m.links, live m l = true → label l.a = label l.b then
    if blocks : ∀ g ∈ groups, blockOK edges g = true then
      if wires : groups.flatten.Perm (List.range m.homes.length) then
        if cover : ∀ e ∈ edges, ∃ g ∈ groups, e.1 ∈ g ∧ e.2 ∈ g then
          have reaches (a) (ha : a ∈ seats m) : Relation.ReflTransGen (Hop m) a (label a) := by
            obtain ⟨p,mem,here⟩ := List.mem_flatMap.mp ha
            obtain rfl := List.eq_of_mem_replicate here
            apply reaches_root rows
            rw [size]; simpa using List.snd_lt_of_mem_zipIdx mem
          have connectivity : ∀ a ∈ seats m, ∀ b ∈ seats m, label a = label b →
              Relation.ReflTransGen (Hop m) a b := by
            intro a ha b hb same
            exact (reaches a ha).trans (same ▸ Relation.ReflTransGen.symmetric (hop_symm m) (reaches b hb))
          have base : designOK {m with homes := []} := by
            simp [designOK,Bool.and_eq_true] at ok ⊢
            tauto
          have criterion := packing_iff_exact base bounds closed connectivity blocks wires
            (fun a b h ↦ cover (a,b) (interaction_iff.mpr h)) 1
          have _ := criterion.mpr ⟨m.homes,relays m,rfl,design_with_relays ok,synthesize_on_pool bounds paths⟩
          return toJson (toString ``packing_iff_exact)
        else throw "a source CNOT joins separate interaction groups"
      else throw "interaction groups do not partition the source wires"
    else throw "an interaction group is internally disconnected"
  else throw "an enabled link joins separate optical trees"

def verifyFile (input : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let raw ← input.getObjVal? "machine"
  let chosen ← input.getObjValAs? (List Nat) "homes"
  let fixed ← input.getObjValAs? Bool "fixedHomes"
  if fixed then
    unless (← raw.getObjValAs? (List Nat) "homes") == chosen do throw "fixed homes changed"
  let m ← fromJson? (α := Machine) (raw.setObjVal! "homes" (toJson chosen))
  let forest ← input.getObjValAs? (Array ForestRow) "forest"
  unless source.stages.expanded.qubits == m.homes.length do throw "source width differs from homes"
  if size : forest.size = m.capacity.length then
    let root := fun q ↦ forest[home m q]!.root
    letI (g : Normalized.Gate) : Decidable (g.OperandsValid m.homes.length) := by
      cases g <;> unfold Normalized.Gate.OperandsValid <;> infer_instance
    if ok : designOK m then
      if bound : ∀ q ∈ m.homes, q < forest.size then
        if rows : ∀ i ∈ List.range forest.size, rowOK m forest i = true then
          if gates : ∀ g ∈ source.gates, g.OperandsValid m.homes.length then
            if joins : ∀ e ∈ interactions source.gates, root e.1 = root e.2 then
              have reachable (q) (hq : q < m.homes.length) :=
                reaches_root rows (home m q) (by simpa [home,hq] using bound _ (List.getElem_mem hq))
              have paths : Connected m source.gates (home m) := by
                intro c t h
                obtain ⟨hc,ht,_⟩ := gates (.cx c t) h
                have same := joins (c,t) (interaction_iff.mpr h)
                change forest[home m c]!.root = forest[home m t]!.root at same
                exact (reachable c hc).trans (same ▸
                  Relation.ReflTransGen.symmetric (hop_symm m) (reachable t ht))
              have _ := (feasible_iff ok gates).mp paths
              have _ := synthesize_on_pool gates paths
              let report := Json.mkObj [("theorem",toJson (toString ``feasible_iff)),
                ("poolTheorem",toJson (toString ``synthesize_on_pool)),
                ("status","routable"),("dataHomes",toJson m.homes),("relayPool",toJson (relays m))]
              if fixed then return report
              else do
                let groups ← input.getObjValAs? (List (List Nat)) "groups"
                let grouping ← checkPacking groups m source.gates forest size ok rows gates paths
                return report.setObjVal! "packingTheorem" grouping
            else throw "source CNOT crosses optical trees"
          else throw "invalid source operands"
        else throw "optical forest contains an invalid hop or cyclic rank"
      else throw "data homes exceed the optical forest"
    else throw "invalid logical machine or data seating"
  else throw "one optical forest row is required per module"

end QCCD.Distributed.OpticalPlacement

open Lean QCCD.Distributed.OpticalPlacement in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPTICAL_SYNTHESIS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
