import NativeCoverInput

/-! Source-length bounds and repeatable schedules for installed physical block libraries. -/
namespace QCCD.Distributed.JoinCapacity

open Lean QCCD.OpenQASM PlacementCover NativeCoverSearch

def room (limits : List Nat) (prev : Option Entry) : Nat :=
  limits[prev.elim 0 (fun b ↦ b.key + 1)]?.getD 0

def Bounded (lib : List Entry) (limits : List Nat) : Prop :=
  ∀ prev ∈ states lib, ∀ b ∈ lib, joins prev b = true →
    b.gates.length + room limits (some b) ≤ room limits prev

instance (lib limits) : Decidable (Bounded lib limits) := by unfold Bounded; infer_instance

theorem all_sources_bound {lib limits} (h : Bounded lib limits) {prev src path}
    (hp : prev ∈ states lib) (cover : Covers lib prev src path) : src.length ≤ room limits prev := by
  obtain ⟨members, placed, rfl⟩ := cover
  induction path generalizing prev with
  | nil => simp [gates]
  | cons b rest ih =>
    obtain ⟨edge, tail⟩ := Bool.and_eq_true_iff.mp placed
    have member := members b List.mem_cons_self
    have next := ih (by simp [states, member] : some b ∈ states lib)
      (fun x hx ↦ members x (List.mem_cons_of_mem b hx)) tail
    rw [show gates (b :: rest) = b.gates ++ gates rest from rfl, List.length_append]
    exact (Nat.add_le_add_left next b.gates.length).trans (h prev hp b member edge)

/-- The exhibited stream reaches the same bound that applies to every source on this library. -/
theorem maximum_attained {lib limits witness} (h : Bounded lib limits)
    (members : ∀ b ∈ witness, b ∈ lib) (placed : legal none witness = true)
    (attains : (gates witness).length = room limits none) :
    Covers lib none (gates witness) witness ∧
    ∀ src path, Covers lib none src path → src.length ≤ (gates witness).length := by
  exact ⟨⟨members, placed, rfl⟩, fun _ _ cover ↦ attains ▸ all_sources_bound h (by simp [states]) cover⟩

private theorem append_closed (pre : List Entry) (last : Entry) (rest : List Entry) (prev) :
    legal prev (pre ++ last :: rest) =
      (legal prev (pre ++ [last]) && legal (some last) rest) := by
  induction pre generalizing prev with
  | nil => simp [legal]
  | cons b bs ih => simp [legal, ih, Bool.and_assoc]

def copies (cycle : List Entry) : Nat → List Entry
  | 0 => []
  | n+1 => cycle ++ copies cycle n

/-- A cycle that rejoins for every signed exit can be repeated any finite number of times. -/
theorem repeatable_cycle {lib pre last} (members : ∀ b ∈ pre ++ [last], b ∈ lib)
    (closed : legal (some last) (pre ++ [last]) = true) (n : Nat) :
    let path := copies (pre ++ [last]) n
    Covers lib none (gates path) path ∧
      (gates path).length = n * (gates (pre ++ [last])).length := by
  let cycle := pre ++ [last]
  have joined : legal (some last) (copies cycle n) = true := by
    induction n with
    | zero => rfl
    | succ n ih =>
      simpa [copies, cycle, List.append_assoc, append_closed, closed] using ih
  have allmem : ∀ b ∈ copies cycle n, b ∈ lib := by
    clear joined
    induction n with
    | zero => simp [copies]
    | succ n ih =>
      intro b hb
      exact (List.mem_append.mp hb).elim (members b) (ih b)
  have len : (gates (copies cycle n)).length = n * (gates cycle).length := by
    clear joined allmem
    induction n with
    | zero => simp [copies, gates]
    | succ n ih =>
      change (List.flatMap Entry.gates (cycle ++ copies cycle n)).length = _
      rw [List.flatMap_append, List.length_append]
      change (gates cycle).length + (gates (copies cycle n)).length = _
      rw [ih, Nat.succ_mul, Nat.add_comm]
  refine ⟨⟨allmem, ?_, rfl⟩, len⟩
  cases eq : copies cycle n with
  | nil => rfl
  | cons x xs =>
    rw [eq] at joined
    simpa [legal, joins] using (Bool.and_eq_true_iff.mp joined).2

theorem unbounded_sources {lib pre last} (members : ∀ b ∈ pre ++ [last], b ∈ lib)
    (closed : legal (some last) (pre ++ [last]) = true)
    (productive : 0 < (gates (pre ++ [last])).length) (n : Nat) :
    ∃ src path, Covers lib none src path ∧ n ≤ src.length := by
  obtain ⟨covered, length⟩ := repeatable_cycle members closed n
  refine ⟨_, _, covered, ?_⟩
  rw [length]
  simpa using Nat.mul_le_mul_left n (show 1 ≤ _ from productive)

def priced (price : Nat → Nat) (b : Entry) : Entry := {b with price := price b.key}

/-- Every longer normalized source is rejected by the physical search for any block prices. -/
theorem reject_longer {lib limits} (h : Bounded lib limits) (src : List Normalized.Gate)
    (longer : room limits none < src.length) (price : Nat → Nat) :
    search (lib.map (priced price)) src = none := by
  have valid : Bounded (lib.map (priced price)) limits := by
    intro prev hp b hb edge
    obtain ⟨orig, member, rfl⟩ := List.mem_map.mp hb
    cases prev with
    | none => exact h none (by simp [states]) orig member rfl
    | some a =>
      have mem : a ∈ lib.map (priced price) := by simpa [states] using hp
      obtain ⟨a, ha, rfl⟩ := List.mem_map.mp mem
      exact h (some a) (by simp [states, ha]) orig member edge
  apply (search_none_iff ..).mpr
  intro path cover
  exact (Nat.not_le_of_lt longer) (all_sources_bound valid (by simp [states]) cover)

theorem legal_priced (price : Nat → Nat) (prev : Option Entry) (xs : List Entry) :
    legal (prev.map (priced price)) (xs.map (priced price)) = legal prev xs := by
  induction xs generalizing prev with
  | nil => rfl
  | cons b bs ih =>
    change (joins (prev.map (priced price)) (priced price b) &&
      legal ((some b).map (priced price)) (bs.map (priced price))) = _
    rw [ih]
    cases prev <;> rfl

/-- At every repetition count and for any native block prices, the physical search
finds a minimum-price cover of that source word. -/
theorem compile_repetitions {lib pre : List Entry} {last : Entry} (members : ∀ b ∈ pre ++ [last], b ∈ lib)
    (closed : legal (some last) (pre ++ [last]) = true) (price : Nat → Nat) (n : Nat) :
    let src := gates (copies (pre ++ [last]) n)
    let installed := lib.map (priced price)
    ∃ best, search installed src = some best ∧ Covers installed none src best ∧
      ∀ ys, Covers installed none src ys → cost best ≤ cost ys := by
  let src := gates (copies (pre ++ [last]) n)
  let path := copies (pre ++ [last]) n
  obtain ⟨mem, ok, _⟩ := (repeatable_cycle members closed n).1
  have cover : Covers (lib.map (priced price)) none src (path.map (priced price)) := by
    refine ⟨?_, ?_, ?_⟩
    · intro b hb
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hb
      exact List.mem_map_of_mem (mem x hx)
    · exact (legal_priced price none path).trans ok
    · simp [gates, path, src, List.flatMap_map, priced]
  change ∃ best, search (lib.map (priced price)) src = some best ∧ _
  cases h : search (lib.map (priced price)) src with
  | none => exact ((search_none_iff ..).mp h _ cover).elim
  | some best => exact ⟨best, rfl, search_minimum h⟩

private def physicalEnds (arm : Json) : Except String (PlacementCover.Position × PlacementCover.Position) := do
  let eps ← arm.getObjValAs? (List Json) "endpoints"
  let sites ← eps.mapM fun ep ↦ do
    let hw ← ep.getObjValAs? EndpointSemantics.Hardware "hardware"
    let code ← ep.getObjValAs? QCCD.Dynamic.HardwareExecution "execution"
    return (code.initial, QCCD.Dynamic.finalPlacement hw.device code.initial code.instructions)
  return (sites.map Prod.fst, sites.map Prod.snd)

private def shape (arms : List Json) (key : Nat) : Except String Entry := do
  let first :: tail := arms | throw "missing signed block"
  let run ← first.getObjVal? "circuit"
  let input := (run.getObjVal? "routing").toOption.getD run
  let word ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let (start, finish) ← physicalEnds first
  let mut ends := [finish]
  for arm in tail do
    let (entry, exitSites) ← physicalEnds arm
    unless entry == start do throw "block entry changes with feedback"
    unless ends.contains exitSites do ends := exitSites :: ends
  return ⟨key, word.gates, 0, start, ends⟩

private def report (lib : List Entry) (certificate : Json) : Except String Json := do
  let ids ← certificate.getObjValAs? (List Nat) "path"
  let path ← ids.mapM fun k ↦ lib[k]?.elim (throw "unknown native block") pure
  if members : ∀ b ∈ path, b ∈ lib then
    let size := (gates path).length
    let rows := lib.map fun b ↦ Json.mkObj [("gates",toJson b.gates.length),
      ("entry",toJson b.entry), ("exits",toJson b.exits),
      ("successors",toJson ((lib.filter (joins (some b))).map Entry.key))]
    let common := [("blocks",toJson rows),("path",toJson ids)]
    if let .ok raw := certificate.getObjVal? "limits" then
      let limits ← fromJson? (α := List Nat) raw
      unless limits.length == lib.length + 1 do throw "missing physical length bounds"
      if h : Bounded lib limits then
        if placed : legal none path = true then
          if attains : (gates path).length = room limits none then
            have _ := maximum_attained h members placed attains
            have _ := reject_longer h
            return Json.mkObj (common ++ [("maximumGates",toJson size),
              ("compilerTheorem",toJson (toString ``reject_longer)),
              ("theorem",toJson (toString ``maximum_attained))])
      throw "invalid upper bound or unattained maximum"
    else
      match h : path.reverse with
      | [] => throw "empty physical cycle"
      | last :: rest =>
        have eq : path = rest.reverse ++ [last] := by
          simpa using congrArg List.reverse h
        if closed : legal (some last) path = true then
          if productive : 0 < (gates path).length then
            have _ := unbounded_sources (eq ▸ members) (eq ▸ closed) (eq ▸ productive)
            have _ := compile_repetitions (eq ▸ members) (eq ▸ closed)
            return Json.mkObj (common ++ [("gatesPerCycle",toJson size),
              ("compilerTheorem",toJson (toString ``compile_repetitions)),
              ("theorem",toJson (toString ``unbounded_sources))])
          throw "cycle adds no source gates"
        throw "physical exits do not close the claimed cycle"
  else throw "path uses an unavailable block"

def checkedShapes (j : Json) : Except String (Json × List Entry) := do
  let cover ← NativeCoverInput.verifyFile j
  let banks ← j.getObjValAs? (List (List Json)) "banks"
  let lib ← banks.zipIdx.mapM fun (arms, k) ↦ shape arms k
  return (cover, lib)

def verifyFile (j : Json) : Except String Json := do
  let (cover, lib) ← checkedShapes j
  let result ← report lib (← j.getObjVal? "capacityCertificate")
  return result.setObjVal! "sourceCover" cover

end QCCD.Distributed.JoinCapacity

open Lean QCCD.Distributed.JoinCapacity in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_JOIN_CAPACITY" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
