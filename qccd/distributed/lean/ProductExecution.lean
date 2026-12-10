import ProductPortfolio

/-! End-to-end contract of distributed hardware selection and native program emission. -/
namespace QCCD.Distributed.ProductExecution

open QCCD.OpenQASM LibraryLanguage LibraryController PlacementCover CircuitPortfolio ProductPortfolio

private theorem issue {m : Device} (path : List Entry) (members : ∀ e ∈ path, e ∈ m.installed) :
    ∃ bs, selectBanks m.tables path = some bs ∧ NativeSequence.gateList bs = gates path ∧
      NativeSequence.cost bs = cost path := by
  induction path with
  | nil => exact ⟨[], rfl, rfl, rfl⟩
  | cons e es ih =>
    have aligned := m.aligned e (members e List.mem_cons_self)
    obtain ⟨rest, issued, spelled, priced⟩ := ih (fun x hx ↦ members x (List.mem_cons_of_mem _ hx))
    cases found : m.tables[e.key]? with
    | none => simp [agrees, found] at aligned
    | some b =>
      obtain ⟨gs, ns⟩ : b.gates = e.gates ∧ b.finishNs = e.price := by
        simpa [agrees, found] using aligned
      refine ⟨b :: rest, by simp [selectBanks, found, issued], ?_, ?_⟩
      · change b.gates ++ NativeSequence.gateList rest = e.gates ++ gates es
        rw [gs, spelled]
      · change b.finishNs + NativeSequence.cost rest = e.price + cost es
        rw [ns, priced]

/-- Every finite input on every finite portfolio of admitted physical machines has an exact
    outcome. Failure excludes every permitted lowering and physically joinable native cover.
    Success issues the chosen signed controllers, preserves the original source channel on
    arbitrary reference-entangled data with clean work ions, and attains the least worst-case
    serial block time across all permitted hardware and route choices. -/
theorem compiler_correct (machines : List Device) (width : Nat) (src : Word) :
    match winner (machines.map fun m ↦ plan m width src) with
    | none => ¬∃ a, Feasible machines width src a
    | some a =>
      Feasible machines width src a ∧
      (∀ other, Feasible machines width src other → amount a ≤ amount other) ∧
      ∃ bs, selectBanks a.device.tables a.path = some bs ∧
        NativeSequence.gateList bs = a.route.hops ∧ NativeSequence.cost bs = amount a ∧
        Implements bs src ∧ SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) (amount a) ∧
        ∀ t, SequenceBudget.Runtime (bs.map NativeSequence.Bank.timing) t → t ≤ amount a := by
  cases h : winner (machines.map fun m ↦ plan m width src) with
  | none =>
    intro feasible
    have existsProgram := (compile_iff machines width src).mpr feasible
    simp [h] at existsProgram
  | some a =>
    obtain ⟨feasible, best⟩ := compile_minimum h
    obtain ⟨bs, selected, spelled, priced⟩ := issue a.path feasible.2.2.2.1
    have word : NativeSequence.gateList bs = a.route.hops := spelled.trans feasible.2.2.2.2.2
    exact ⟨feasible, best, bs, selected, word, priced, issued_channel h bs word, issued_budget bs priced⟩

end QCCD.Distributed.ProductExecution
