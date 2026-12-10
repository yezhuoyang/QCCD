import NativeWindows
import OpticalCutBinding

/-! Exact signed block capacity and local data placement for a finite source circuit. -/
namespace QCCD.Distributed.LocalBlockBudget

open Lean QCCD.OpenQASM NativeWindows Circuit OpticalCut

/-- A source-order cover may split at any gate boundary; each Bell call has eight signs/readouts. -/
def Cover (flags : List Bool) (limit : Nat) : Prop :=
  ∃ blocks : List (List Bool), blocks.flatten = flags ∧
    ∀ b ∈ blocks, 8 ^ b.count true ≤ limit

theorem cover_iff {flags : List Bool} {limit : Nat} (pos : 0 < limit) :
    Cover flags limit ↔ 8 ≤ limit ∨ true ∉ flags := by
  constructor
  · rintro ⟨bs,rfl,fit⟩
    by_cases big : 8 ≤ limit
    · exact Or.inl big
    · right
      intro mem
      obtain ⟨b,hb,inside⟩ := List.mem_flatten.mp mem
      have h := fit b hb
      have nz := List.count_pos_iff.mpr inside
      cases n : b.count true with
      | zero => omega
      | succ k =>
        rw [n, pow_succ] at h
        have := Nat.pow_pos (by decide : 0 < 8) (n := k)
        omega
  · rintro (big | none)
    · refine ⟨flags.map (fun x ↦ [x]), by rw [← List.flatMap_def]; simp, ?_⟩
      intro b hb
      obtain ⟨x,_,rfl⟩ := List.mem_map.mp hb
      cases x <;> simp <;> omega
    · exact ⟨[flags],by simp,by simpa [List.count_eq_zero_of_not_mem none] using pos⟩

def isolated (m : Machine) : Machine := {m with links := []}

def legal (m : Machine) (hs : List Nat) := designOK {m with homes := hs}

/-- Wires linked by CNOTs must stay on one module throughout an all-local compilation.
Reuse the optical component packing proof with one component per module. -/
theorem free_cut {m gs width limit} {groups : List (List Nat)} {divisor : Nat}
    (pos : 0 < limit) (small : limit < 8)
    (blocks : ∀ g ∈ groups, blockOK (interactions gs) g = true)
    (wires : groups.flatten.Perm (List.range width))
    (cut : possible ((regions (isolated m) id).map Prod.fst).eraseDups
      (fun c ↦ demand c (regions (isolated m) id)) (groups.map List.length) divisor = false) :
    ∀ hs, hs.length = width → legal m hs → ¬ Cover (gs.map (remote hs)) limit := by
  intro hs len ok fits
  have onlyLocal := ((cover_iff pos).mp fits).resolve_left (by omega)
  have closed : Closed (isolated m) id := by simp [Closed, isolated]
  apply no_placement closed blocks wires cut
  let addr := OpticalCutBinding.home {m with homes := hs}
  refine ⟨addr, OpticalCutBinding.source_seats ok (by simp [len]), ?_⟩
  intro a b mem
  have neg : remote hs (.cx a b) ≠ true := fun e ↦ onlyLocal (List.mem_map.mpr ⟨_, mem, e⟩)
  have same : hs[a]? = hs[b]? := by simpa [remote] using neg
  have eq : addr a = addr b := congrArg (fun v : Option Nat ↦ v.getD 0) same
  rw [eq]

inductive Decision (m : Machine) (gs : List Normalized.Gate) (width limit : Nat) (fixed : Bool)
  | placed (homes : List Nat) (length : homes.length = width) (onMachine : legal m homes)
      (original : fixed = true → homes = m.homes) (cover : Cover (gs.map (remote homes)) limit)
  | rejected (cut : ∀ hs, hs.length = width → legal m hs → (fixed = true → hs = m.homes) →
      ¬ Cover (gs.map (remote hs)) limit)

private instance (g : Normalized.Gate) (width : Nat) : Decidable (g.OperandsValid width) := by
  cases g <;> unfold Normalized.Gate.OperandsValid <;> infer_instance

def decidePlacement (f : Json) (m : Machine) (gs : List Normalized.Gate) (width limit : Nat)
    (fixed : Bool) : Except String (Decision m gs width limit fixed) := do
  let fields ← f.getObj?
  if limits : 0 < limit ∧ limit < 8 then do
    if bounds : (∀ g ∈ gs, g.OperandsValid width) then do
      if fields.contains "homes" then do
        let hs ← f.getObjValAs? (List Nat) "homes"
        if ok : hs.length = width ∧ legal m hs ∧ (fixed = true → hs = m.homes) then
          if localOnly : true ∉ gs.map (remote hs) then
            return .placed hs ok.1 ok.2.1 ok.2.2 ((cover_iff limits.1).mpr (.inr localOnly))
          throw "placement requires a Bell call"
        throw "invalid data homes"
      if hf : fixed = true then
        if needs : true ∈ gs.map (remote m.homes) then
          return .rejected fun _ _ _ home cover ↦
            (((cover_iff limits.1).mp (home hf ▸ cover)).resolve_left (by omega)) needs
        throw "fixed placement admits local blocks"
      let groups ← f.getObjValAs? (List (List Nat)) "groups"
      let divisor ← f.getObjValAs? Nat "divisor"
      let bins := regions (isolated m) id
      if valid : (∀ g ∈ groups, blockOK (interactions gs) g = true) ∧
          groups.flatten.Perm (List.range width) then
        if cut : possible (bins.map Prod.fst).eraseDups (fun c ↦ demand c bins)
            (groups.map List.length) divisor = false then
          return .rejected fun hs len ok _ ↦ free_cut limits.1 limits.2 valid.1 valid.2 cut hs len ok
        throw "the interaction groups fit in the available modules"
      throw "invalid partition of interacting source wires"
    throw "invalid source operands"
  throw "local-only placement requires one to seven signed arms"

def Decision.report {m gs width limit fixed} : Decision m gs width limit fixed → Json
  | .placed hs .. => Json.mkObj [("status","local"),("homes",toJson hs),
      ("theorem",toJson (toString ``cover_iff))]
  | .rejected _ => Json.mkObj [("status","requires-remote"),("minimumArmsPerRemoteBlock",toJson 8),
      ("theorem",toJson (if fixed then toString ``cover_iff else toString ``free_cut))]

structure Input where
  src : EndpointSemantics.UnitarySource
  machine : Machine
  limit : Nat
  fixed : Bool

def parse (f : Json) : Except String Input := do
  unless (← f.getObjValAs? String "format") == "qccd.local-block-budget.v1" do
    throw "unknown signed block placement format"
  let src ← EndpointSemantics.normalizedGates (← f.getObjValAs? String "source") true
  let raw ← f.getObjVal? "machine"
  let fixed := (← raw.getObj?).contains "homes"
  let m ← fromJson? (α := Machine) (if fixed then raw else raw.setObjVal! "homes" (toJson ([] : List Nat)))
  let limit ← f.getObjValAs? Nat "blockLimit"
  let width := src.stages.expanded.qubits
  unless designOK m && width ≤ m.capacity.sum && (!fixed || m.homes.length == width) do
    throw "invalid input capacity or data homes"
  return ⟨src,m,limit,fixed⟩

def Input.check (p : Input) (f : Json) :=
  decidePlacement f p.machine p.src.gates p.src.stages.expanded.qubits p.limit p.fixed

def verifyFile (f : Json) : Except String Json := do return (← (← parse f).check f).report

theorem accepted {f receipt} (ok : verifyFile f = .ok receipt) :
    ∃ p, parse f = .ok p ∧ ∃ d, p.check f = .ok d ∧ receipt = d.report := by
  cases hp : parse f with
  | error e => simp [verifyFile, hp, Bind.bind, Except.bind] at ok
  | ok p =>
    cases hd : p.check f with
    | error e => simp [verifyFile, hp, hd, Bind.bind, Except.bind] at ok
    | ok d => exact ⟨p,rfl,d,hd,by
        simpa [verifyFile, hp, hd, Bind.bind, Except.bind, Pure.pure, Except.pure] using ok.symm⟩

end QCCD.Distributed.LocalBlockBudget

open Lean QCCD.Distributed.LocalBlockBudget in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_LOCAL_BLOCK_BUDGET" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
