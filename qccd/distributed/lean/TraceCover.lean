import LibraryController

/-! Certified minimum-price linking across independent source operations. -/
namespace QCCD.Distributed.TraceCover

open Lean QCCD.OpenQASM LibraryLanguage PlacementCover NetworkCircuit

structure State where
  pending : List Nat
  previous : Option Nat
  deriving DecidableEq, FromJson, ToJson

def initial (src : Word) : State := ⟨List.range src.length, none⟩

/-- Remove a matching operation only if it can pass every preceding pending operation. -/
def takeGate (src : Word) (want : Normalized.Gate) : List Nat → Option (List Nat)
  | [] => none
  | i :: is => do
    let g ← src[i]?
    if g = want then return is
    if Independent g want then return i :: (← takeGate src want is)
    none

/-- A source occurrence can issue exactly when all earlier pending operations use other wires. -/
inductive Ready (src : Word) (want : Normalized.Gate) : List Nat → List Nat → Prop
  | first {i rest} : src[i]? = some want → Ready src want (i :: rest) rest
  | skip {i rest tail g} : src[i]? = some g → Independent g want → Ready src want rest tail →
      Ready src want (i :: rest) (i :: tail)

private theorem depends_self (g : Normalized.Gate) : ¬Independent g g := by
  cases g <;> simp [Independent,wires]

theorem takeGate_exact {src want pending tail} :
    takeGate src want pending = some tail ↔ Ready src want pending tail := by
  constructor
  · induction pending generalizing tail with
    | nil => simp [takeGate]
    | cons i rest ih =>
      intro found
      cases index : src[i]? with
      | none => simp [takeGate,index] at found
      | some g =>
        by_cases eq : g = want
        · subst g
          obtain rfl : rest = tail := by simpa [takeGate,index] using found
          exact .first index
        · by_cases free : Independent g want
          · cases pulled : takeGate src want rest with
            | none => simp [takeGate,index,eq,pulled] at found
            | some xs =>
              obtain rfl : i :: xs = tail := by simpa [takeGate,index,eq,free,pulled] using found
              exact .skip index free (ih pulled)
          · simp [takeGate,index,eq,free] at found
  · intro ok
    induction ok with
    | first atGate => simp [takeGate,atGate]
    | @skip i rest tail g atGate free _ ih =>
      have ne : g ≠ want := fun eq ↦ depends_self want (eq ▸ free)
      simp [takeGate,atGate,free,ne,ih]

inductive Issues (src : Word) : List Nat → Word → List Nat → Prop
  | nil (pending) : Issues src pending [] pending
  | cons {pending rest tail g gs} : Ready src g pending rest → Issues src rest gs tail →
      Issues src pending (g :: gs) tail

theorem block_exact (src word : Word) (pending tail : List Nat) :
    word.foldlM (fun ps g ↦ takeGate src g ps) pending = some tail ↔
      Issues src pending word tail := by
  induction word generalizing pending with
  | nil =>
    constructor
    · intro h; obtain rfl : pending = tail := Option.some.inj h; exact .nil _
    · intro h; cases h; rfl
  | cons g gs ih =>
    constructor
    · intro h
      cases found : takeGate src g pending with
      | none => simp [List.foldlM_cons,found] at h
      | some rest =>
        exact .cons (takeGate_exact.mp found) ((ih _).mp (by simpa [List.foldlM_cons,found] using h))
    · intro h
      cases h with
      | cons first rest =>
        simpa [List.foldlM_cons,takeGate_exact.mpr first] using (ih _).mpr rest

def next (lib : List Entry) (src : Word) (s : State) (b : Entry) : Option State := do
  if let some k := s.previous then
    let a ← lib[k]?
    unless joins (some a) b do none
  return ⟨← b.gates.foldlM (fun pending g ↦ takeGate src g pending) s.pending, some b.key⟩

inductive Path (lib : List Entry) (src : Word) : State → List Entry → Prop
  | done {s} : s.pending = [] → Path lib src s []
  | step {s t b tail} : b ∈ lib → next lib src s b = some t → Path lib src t tail →
      Path lib src s (b :: tail)

abbrev Rows := List (State × Option Nat)

def value (rows : Rows) (s : State) : Option Nat := (rows.lookup s).getD (some 0)

def leCost : Option Nat → Nat → Option Nat → Bool
  | _, _, none => true
  | none, _, some _ => false
  | some a, p, some b => decide (a ≤ p + b)

def rowOK (lib : List Entry) (src : Word) (rows : Rows) (s : State) (v : Option Nat) : Bool :=
  (!s.pending.isEmpty || v == some 0) && lib.all fun b ↦
    (next lib src s b).all fun t ↦ leCost v b.price (value rows t)

def checked (lib : List Entry) (src : Word) (rows : Rows) :=
  rows.all fun r ↦ rowOK lib src rows r.1 r.2

private theorem lookup_mem {α β} [DecidableEq α] {x : α} {y : β} {rs : List (α × β)}
    (h : rs.lookup x = some y) : (x,y) ∈ rs := by
  induction rs with
  | nil => simp at h
  | cons r rs ih =>
    obtain ⟨k,v⟩ := r
    by_cases eq : x = k
    · subst k; simp at h; simp [h]
    · exact List.mem_cons_of_mem _ (ih (by simpa [List.lookup,beq_eq_false_iff_ne.mpr eq] using h))

private theorem atState {lib src rows} (h : checked lib src rows = true) (s : State) :
    rowOK lib src rows s (value rows s) = true := by
  cases found : rows.lookup s with
  | some v => simpa [value,found] using List.all_eq_true.mp h (s,v) (lookup_mem found)
  | none =>
    simp only [value,found,Option.getD_none,rowOK,beq_self_eq_true,Bool.or_true,Bool.true_and]
    apply List.all_eq_true.mpr
    intro b _
    cases e : next lib src s b with
    | none => rfl
    | some t => change leCost (some 0) b.price (value rows t) = true
                cases value rows t <;> simp [leCost]

/-- The certificate lower-bounds every admissible cover, independent of the proposed path. -/
theorem lower {lib src rows} (h : checked lib src rows = true) {s path}
    (run : Path lib src s path) : ∃ n, value rows s = some n ∧ n ≤ cost path := by
  induction run with
  | @done s endEq =>
    have a := (Bool.and_eq_true_iff.mp (atState h s)).1
    have eq : value rows s = some 0 := by simpa [endEq] using a
    exact ⟨0,eq,Nat.zero_le _⟩
  | @step s t b tail mem edge _ ih =>
    obtain ⟨n,eq,bound⟩ := ih
    have a := List.all_eq_true.mp (Bool.and_eq_true_iff.mp (atState h s)).2 b mem
    cases v : value rows s with
    | none => simp [edge,Option.all,eq,v,leCost] at a
    | some m =>
      have le : m ≤ b.price + n := by simpa [edge,Option.all,eq,v,leCost] using a
      exact ⟨m,rfl,le.trans (Nat.add_le_add_left bound _)⟩

theorem unavailable {lib src rows} (h : checked lib src rows = true)
    (absent : value rows (initial src) = none) : ∀ path, ¬Path lib src (initial src) path := by
  intro path run
  obtain ⟨n,eq,_⟩ := lower h run
  simp [absent] at eq

def follow (lib : List Entry) (src : Word) (s : State) : (ks : List Nat) →
    Except String { path : List Entry // Path lib src s path }
  | [] =>
    if h : s.pending = [] then return ⟨[],.done h⟩ else throw "unissued source operation"
  | k :: ks => do
    if hk : k ≥ lib.length then throw "unknown native block" else
      let b := lib[k]' (by omega)
      if edge : (next lib src s b).isSome then
        let t := (next lib src s b).get edge
        let tail ← follow lib src t ks
        return ⟨b :: tail.val,.step (List.getElem_mem _)
          (Option.some_get edge).symm tail.property⟩
      throw "incompatible native block or source dependency"

private theorem members {lib src s path} (h : Path lib src s path) : ∀ b ∈ path, b ∈ lib := by
  induction h with
  | done => simp
  | step mem _ _ ih => simpa using And.intro mem ih

abbrev catalog {d p} (tables : List (NativeSequence.Bank d p)) (lib : List Entry) :=
  lib.map (JoinCapacity.priced (LibraryController.price tables))

open private decode from LibraryController in
open private ideal_order from NetworkCircuit in
theorem compiled_channel {d p src rows path} (tables : List (NativeSequence.Bank d p))
    (lib : List Entry) (aligned : LibraryController.Aligned tables lib)
    (bounds : checked (catalog tables lib) src rows = true)
    (feasible : Path (catalog tables lib) src (initial src) path)
    (tight : value rows (initial src) = some (cost path))
    (ordered : Dynamic.TimeOrder.Commutes Independent src (gates path)) :
    ∃ bs, LibraryController.selectBanks tables path = some bs ∧
      (∀ other, Path (catalog tables lib) src (initial src) other → NativeSequence.cost bs ≤ cost other) ∧
      LibraryController.Implements bs src := by
  obtain ⟨bs,sel,spelled,priced⟩ := decode tables aligned path (members feasible)
  refine ⟨bs,sel,?_,?_⟩
  · intro other h
    obtain ⟨v,eq,le⟩ := lower bounds h
    rw [tight] at eq
    exact priced.trans_le ((Option.some.inj eq).trans_le le)
  · intro sign service extra env initialState clean
    rw [NativeSequence.complete_channel bs sign service extra env initialState clean,spelled]
    exact (ideal_order env ordered initialState.quantum).symm

def verifyFile (input : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  let d := source.stages.expanded.qubits
  let (baseline,lib) ← JoinCapacity.checkedShapes input
  let banks ← input.getObjValAs? (List (List Json)) "banks"
  let cap ← (input.getObjVal? "bellBoundNs").toOption.mapM (fromJson? (α := Nat))
  let controllers ← input.getObjValAs? (List Json) "controllers"
  let ⟨p,tables⟩ ← NativeSequence.readLibrary d banks controllers cap true
  let src := source.gates
  let hardware := catalog tables lib
  let rows ← input.getObjValAs? Rows "states"
  let order ← input.getObjValAs? (Option (List Nat)) "order"
  let metadata := [("sourceOrderCover",baseline),("states",toJson rows.length),
    ("blockOrderTheorem",toJson (toString ``block_exact)),
    ("checkedPrograms",toJson (banks.map List.length).sum),("physicalQubits",toJson p),
    ("libraryPricesNs",toJson (tables.map NativeSequence.Bank.finishNs))]
  if aligned : LibraryController.Aligned tables lib then
    if bounds : checked hardware src rows then
      match order with
      | none =>
        if absent : value rows (initial src) = none then
          have _ := unavailable bounds absent
          return Json.mkObj (metadata ++ [("theorem",toJson (toString ``unavailable)),
            ("order",Json.null),("costNs",Json.null)])
        throw "missing no-cover certificate"
      | some ks =>
        let ⟨path,ok⟩ ← follow hardware src (initial src) ks
        unless path.map Entry.key == ks do throw "native block indices disagree"
        let issued ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "issuedSource") true
        unless issued.stages.expanded.qubits == d && issued.gates == gates path do
          throw "issued QASM differs from the selected native blocks"
        let some ⟨ordered⟩ := NetworkProtocol.reorderWith Independent src (gates path)
          | throw "gate order changes a source dependency"
        if tight : value rows (initial src) = some (cost path) then
          have _ := compiled_channel tables lib aligned bounds ok tight ordered
          return Json.mkObj (metadata ++ [("theorem",toJson (toString ``compiled_channel)),
            ("order",toJson ks),("costNs",toJson (cost path)),("reordered",toJson (src != gates path))])
        throw "selected cover does not attain the certified lower bound"
    throw "invalid source order cost bounds"
  throw "physical and logical block libraries differ"

end QCCD.Distributed.TraceCover

open Lean QCCD.Distributed.TraceCover in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_TRACE_COVER" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
