import CircuitClockCheck

namespace QCCD.Distributed.PortDispatch
open Lean Circuit CircuitClock

def assignments {α : Type} : List (List α) → List (List α)
  | [] => [[]]
  | choices :: later =>
    let tails := assignments later
    choices.flatMap fun c ↦ tails.map (c :: ·)

private theorem covered {α : Type} {xs : List α} {domains : List (List α)}
    (legal : List.Forall₂ (fun x options ↦ x ∈ options) xs domains) : xs ∈ assignments domains := by
  induction legal with
  | nil => simp [assignments]
  | cons h _ ih =>
    exact List.mem_flatMap.mpr ⟨_,h,List.mem_map.mpr ⟨_,ih,rfl⟩⟩

/-- For any finite port domains, every independently selected sequence of port
choices is covered. Costs can include the full later schedule after each choice. -/
theorem optimal_ports {α : Type} {domains : List (List α)} {score : List α → Nat} {best : Nat}
    (checked : ∀ t ∈ (assignments domains).map score, best ≤ t) {xs : List α}
    (legal : List.Forall₂ (fun x options ↦ x ∈ options) xs domains) : best ≤ score xs :=
  checked _ (List.mem_map.mpr ⟨xs,covered legal,rfl⟩)

structure Domain where
  id : Nat
  ports : Option (List Nat × List Nat)
  reference : Option (Nat × Nat)
  deriving FromJson

private def eligible (counts : List Nat) (banks : Option (Array FactoryPortCapacity.Allocation))
    (parked : Option (Array (List Nat))) (m : Nat) : List Nat := Id.run do
  let allPorts := ((banks.bind (·[m]?)).map (·.slots)).getD (List.range (counts[m]?.getD 0))
  let some fixed := parked.bind (·[m]?) | return allPorts
  let preferred := allPorts.filter fixed.contains
  return if preferred.isEmpty then allPorts else preferred

def verifyFile (packet : Json) : Except String Json := do
  let receipt ← CircuitClock.verifyFile packet
  let raw ← packet.getObjVal? "machine"
  let m ← fromJson? (α := Machine) raw
  let limit ← raw.getObjValAs? Nat "factorySearchLimit"
  unless 0 < limit do throw "invalid port search limit"
  let parked ← if (← raw.getObj?).contains "reservedWorkPorts" then
    some <$> raw.getObjValAs? (Array (List Nat)) "reservedWorkPorts" else pure none
  let banks ← if (← raw.getObj?).contains "endpoints" then
    some <$> packet.getObjValAs? (Array FactoryPortCapacity.Allocation) "portAllocations" else pure none
  let gates ← packet.getObjValAs? (Array Circuit.Gate) "sourceGates"
  let candidates ← packet.getObjValAs? (List Candidate) "candidates"
  let some searched := candidates.find? (·.policy == "searched-prefetch") | throw "missing searched order"
  let rows ← packet.getObjValAs? (List Domain) "portDomains"
  unless rows.map Domain.id == searched.choices.map Choice.id do throw "port search order differs from dispatch"
  let mut domains := #[]
  let mut reference := #[]
  let mut selected := #[]
  let mut complete := true
  let mut cases := 1
  for (choice, row) in searched.choices.zip rows do
    let some g := gates[choice.id]? | throw "unknown gate in port search"
    let placed ← bindGate m g choice.slots
    let call := placed.call choice.id
    selected := selected.push call
    if let .remoteCX a b sa sb _ := placed.service then
      let some (as,bs) := row.ports | throw "missing remote port domains"
      let some (ra,rb) := row.reference | throw "missing reference assignment"
      let ea := eligible m.slots banks parked a
      let eb := eligible m.slots banks parked b
      unless as.Nodup && bs.Nodup && as.all ea.contains && bs.all eb.contains &&
          sa ∈ as && sb ∈ bs && ra ∈ as && rb ∈ bs do throw "invalid port search domain"
      cases := cases * as.length * bs.length
      unless cases ≤ limit do throw "port domains exceed the declared search limit"
      complete := complete && ea.all as.contains && eb.all bs.contains
      reference := reference.push ((← bindGate m g (some (ra,rb))).call choice.id)
      let mut opts := #[]
      for x in as do
        for y in bs do opts := opts.push ((← bindGate m g (some (x,y))).call choice.id)
      domains := domains.push opts.toList
    else
      unless row.ports.isNone && row.reference.isNone do throw "local gate has factory ports"
      reference := reference.push call
      domains := domains.push [call]
  let mean ← packet.getObjValAs? Nat "pairNs"
  let finish := fun calls ↦ (issue (fun _ ↦ mean) true ⟨[],0,0⟩ calls).foldl
    (fun t r ↦ max t (r.gateNs + r.call.gateNs)) 0
  let best := finish selected.toList
  let comparisons ← receipt.getObjValAs? (List Json) "comparison"
  let some row := comparisons.find? (fun c ↦ (c.getObjValAs? String "policy").toOption == some "searched-prefetch")
    | throw "missing searched forecast"
  unless best == (← row.getObjValAs? Nat "predictedNs") do throw "port search differs from the circuit clock"
  if checked : ∀ t ∈ (assignments domains.toList).map finish, best ≤ t then
    have _ := @optimal_ports Call domains.toList finish best checked
    return receipt.setObjVal! "portSearch" (Json.mkObj [("assignments",toJson cases),("complete",toJson complete),
      ("referenceNs",toJson (finish reference.toList)),("selectedNs",toJson best),
      ("theorem",toJson (toString ``optimal_ports))])
  throw "another port assignment finishes sooner in the checked issue order"

end QCCD.Distributed.PortDispatch

open Lean QCCD.Distributed.PortDispatch in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PORT_DISPATCH" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
