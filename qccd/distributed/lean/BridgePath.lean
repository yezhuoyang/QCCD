import Bridge

/-! Correctness of the four CNOT sweeps for every finite simple relay path. -/
namespace QCCD.Distributed.BridgePath

open Lean Bridge QCCD.OpenQASM

abbrev Bits := Nat → Fin 2
abbrev run := @pull (Fin 2) (·+·)

def edges (a : Nat) : List Nat → List Edge
  | [] => []
  | b :: bs => (a,b) :: edges b bs

def lastWire (a : Nat) : List Nat → Nat
  | [] => a
  | b :: bs => lastWire b bs

def conjugate (p : List Edge) (c t : Nat) := p ++ [(c,t)] ++ p.reverse

def program (c t : Nat) : List Nat → List Edge
  | [] => [(c,t)]
  | m :: ms =>
    let z := lastWire m ms
    conjugate (edges c (m::ms)) z t ++ conjugate (edges m ms) z t

private theorem double_add (a b : Fin 2) : a + (a + b) = b := by
  fin_cases a <;> fin_cases b <;> rfl

private theorem cancel_one (e : Edge) (ne : e.1 ≠ e.2) (v : Bits) :
    step (·+·) e (step (·+·) e v) = v := by
  funext i
  by_cases h : i = e.2 <;> simp [step,h,ne,double_add]

private theorem run_append (a b : List Edge) (v : Bits) :
    run (a ++ b) v = run a (run b v) := List.foldr_append

private theorem cancel (es : List Edge) (v : Bits) (ok : ∀ e ∈ es, e.1 ≠ e.2) :
    run es (run es.reverse v) = v := by
  induction es generalizing v with
  | nil => rfl
  | cons e es ih =>
    rw [List.reverse_cons,run_append]
    change step (·+·) e (run es (run es.reverse (step (·+·) e v))) = v
    rw [ih _ (fun x hx ↦ ok x (List.mem_cons_of_mem _ hx)), cancel_one e (ok _ List.mem_cons_self)]

private theorem update_step (e : Edge) (t : Nat) (hc : e.1 ≠ t) (ht : e.2 ≠ t)
    (v : Bits) (k : Fin 2) :
    step (·+·) e (Function.update v t k) = Function.update (step (·+·) e v) t k := by
  funext i
  by_cases a : i = t
  · subst i; simp [step,ht.symm]
  by_cases b : i = e.2
  · subst i; simp [step,ht,hc]
  simp [step,a,b]

private theorem update_run (es : List Edge) (t : Nat)
    (off : ∀ e ∈ es, e.1 ≠ t ∧ e.2 ≠ t) (v : Bits) (k : Fin 2) :
    run es (Function.update v t k) = Function.update (run es v) t k := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    change step (·+·) e (run es _) = _
    rw [ih (fun x hx ↦ off x (List.mem_cons_of_mem _ hx))]
    exact update_step e t (off e List.mem_cons_self).1 (off e List.mem_cons_self).2 (run es v) k

private theorem untouched (es : List Edge) (t : Nat) (off : ∀ e ∈ es, e.2 ≠ t) (v : Bits) :
    run es v t = v t := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have h := (off e List.mem_cons_self).symm
    simpa [pull,step,h] using ih (fun x hx ↦ off x (List.mem_cons_of_mem _ hx))

private theorem conjugate_run (p : List Edge) (c t : Nat) (v : Bits)
    (ok : ∀ e ∈ p, e.1 ≠ e.2) (off : ∀ e ∈ p, e.1 ≠ t ∧ e.2 ≠ t) :
    run (conjugate p c t) v = Function.update v t (run p.reverse v c + v t) := by
  simp only [conjugate,run_append]
  change run p (Function.update (run p.reverse v) t (run p.reverse v c + run p.reverse v t)) = _
  rw [update_run _ _ off, cancel _ _ ok, untouched p.reverse t]
  exact fun e he ↦ (off e (by simpa using he)).2

private theorem path_edges (a t : Nat) (bs : List Nat) (simple : (a::bs).Nodup)
    (fresh : t ∉ a::bs) :
    ∀ e ∈ edges a bs, e.1 ≠ e.2 ∧ e.1 ≠ t ∧ e.2 ≠ t := by
  induction bs generalizing a with
  | nil => simp [edges]
  | cons b bs ih =>
    obtain ⟨head,tail⟩ := List.nodup_cons.mp simple
    simp only [List.mem_cons,not_or] at head fresh
    intro e h
    rcases List.mem_cons.mp h with rfl | h
    · exact ⟨head.1,Ne.symm fresh.1,Ne.symm fresh.2.1⟩
    · exact ih b tail (by simpa using fresh.2) _ h

private theorem forward_parity (a : Nat) (bs : List Nat) (v : Bits) (simple : (a::bs).Nodup) :
    run (edges a bs).reverse v (lastWire a bs) = ((a::bs).map v).sum := by
  induction bs generalizing a v with
  | nil => simp [edges,lastWire,pull]
  | cons b bs ih =>
    have tail := (List.nodup_cons.mp simple).2
    have fresh := (List.nodup_cons.mp tail).1
    have same : bs.map (step (·+·) (a,b) v) = bs.map v := by
      apply List.map_congr_left
      intro i hi
      have h : i ≠ b := fun eq ↦ fresh (eq ▸ hi)
      simp [step,h]
    simp only [edges,List.reverse_cons,run_append,lastWire]
    change run (edges b bs).reverse (step (·+·) (a,b) v) (lastWire b bs) = _
    rw [ih _ _ tail]
    simp only [List.map_cons, List.sum_cons, same]
    simp [step,add_assoc]

private theorem path_conjugate (a t : Nat) (bs : List Nat) (v : Bits) (simple : (a::bs).Nodup)
    (fresh : t ∉ a::bs) : run (conjugate (edges a bs) (lastWire a bs) t) v =
      Function.update v t (((a::bs).map v).sum + v t) := by
  have safe := path_edges a t bs simple fresh
  rw [conjugate_run _ _ _ _ (fun e h ↦ (safe e h).1) (fun e h ↦ (safe e h).2),
    forward_parity _ _ _ simple]

/-- A simple path of any length implements the endpoint CNOT on every assignment,
including arbitrary initial values of all relay wires. -/
theorem four_sweeps (c t : Nat) (ms : List Nat) (simple : (c::ms).Nodup)
    (fresh : t ∉ c::ms) (v : Bits) : run (program c t ms) v = step (·+·) (c,t) v := by
  cases ms with
  | nil => rfl
  | cons m ms =>
    have tail := (List.nodup_cons.mp simple).2
    have away : t ∉ m::ms := fun h ↦ fresh (List.mem_cons_of_mem _ h)
    rw [program,run_append,path_conjugate m t ms v tail away]
    change run (conjugate _ (lastWire c (m::ms)) t) _ = _
    rw [path_conjugate c t (m::ms) _ simple fresh]
    have same (k : Fin 2) : (c::m::ms).map (Function.update v t k) = (c::m::ms).map v := by
      apply List.map_congr_left
      intro i hi
      have h : i ≠ t := fun eq ↦ fresh (eq ▸ hi)
      exact Function.update_of_ne h _ _
    rw [same]
    simp only [Function.update_self,Function.update_idem,List.map_cons,List.sum_cons,step]
    congr 1
    have twice (k : Fin 2) : (2 : ℤ) • k = 0 := by fin_cases k <;> decide
    abel_nf
    simp [twice]

private theorem edges_length (a : Nat) (bs : List Nat) : (edges a bs).length = bs.length := by
  induction bs generalizing a with
  | nil => rfl
  | cons b bs ih => simp [edges, ih]

theorem program_length (c t : Nat) (ms : List Nat) :
    (program c t ms).length = if ms.isEmpty then 1 else 4 * ms.length := by
  cases ms with
  | nil => rfl
  | cons m ms => simp [program, conjugate, edges_length]; omega

private theorem edges_snoc (a t : Nat) (ms : List Nat) :
    edges a (ms ++ [t]) = edges a ms ++ [(lastWire a ms,t)] := by
  induction ms generalizing a with
  | nil => rfl
  | cons b bs ih => simp [edges, lastWire, ih]

/-- Every emitted CNOT uses a neighboring pair in the chosen path, for any
hardware admission predicate on wire pairs. -/
theorem program_neighbors (c t : Nat) (ms : List Nat) (ok : Edge → Prop)
    (h : ∀ e ∈ edges c (ms ++ [t]), ok e) : ∀ e ∈ program c t ms, ok e := by
  cases ms with
  | nil => exact h
  | cons m ms =>
    rw [edges_snoc] at h
    simp only [edges, lastWire, List.cons_append, List.mem_cons, List.mem_append] at h
    intro e he
    apply h
    simpa [program,conjugate,edges,List.mem_append,List.mem_cons,or_assoc,
      or_comm,or_left_comm] using he

def neighbor (m : Circuit.Machine) (e : Edge) : Bool := Id.run do
  let some a := m.homes[e.1]? | return false
  let some b := m.homes[e.2]? | return false
  return a == b || ((Circuit.link m a b).isSome &&
    (m.slots[a]?.getD 0 > 0) && (m.slots[b]?.getD 0 > 0))

private structure CertifiedPath (m : Circuit.Machine) (c t : Nat) (es : List Edge) where
  interior : List Nat
  effect : ∀ v, run es v = step (·+·) (c,t) v
  cost : es.length = if interior.isEmpty then 1 else 4 * interior.length
  adjacent : ∀ e ∈ es, neighbor m e = true

private def certifyPath (m : Circuit.Machine) (c t : Nat) (es : List Edge) :
    Except String (CertifiedPath m c t es) := do
  let hops := if es.length == 1 then 1 else es.length / 4 + 1
  let ms := ((es.take hops).dropLast).map Prod.snd
  if simple : (c::ms).Nodup then
    if fresh : t ∉ c::ms then
      if same : program c t ms = es then
        if hopsOK : ∀ e ∈ edges c (ms ++ [t]), neighbor m e = true then
          return ⟨ms, same ▸ four_sweeps c t ms simple fresh, same ▸ program_length c t ms,
            same ▸ program_neighbors c t ms _ hopsOK⟩
        throw "relay path uses an undeclared link or an endpoint without a port"
  throw "CNOT sequence does not match the four sweeps along a simple path"

private def paths (m : Circuit.Machine) : List Normalized.Gate → List Normalized.Gate → List Nat →
    Except String (List (List Nat))
  | [], [], [] => .ok []
  | .u .. :: gs, _ :: hs, spans => paths m gs hs spans
  | .cx c t :: gs, hs, n :: spans => do
    let es ← (hs.take n).mapM fun g ↦ match g with
      | .cx a b => pure (a,b)
      | _ => throw "non-CNOT in relay path"
    let p ← certifyPath m c t es
    return (c :: p.interior ++ [t]) :: (← paths m gs (hs.drop n) spans)
  | _, _, _ => .error "incomplete circuit in path synthesis checker"

def verifyFile (input : Json) : Except String Json := do
  let tr ← Bridge.translation input
  let spans ← (← input.getObjVal? "routing").getObjValAs? (List Nat) "cxSpans"
  let m ← input.getObjValAs? Circuit.Machine "machine"
  unless Circuit.designOK m && m.homes.length == tr.lowered.stages.expanded.qubits do
    throw "invalid machine or missing wire homes in path synthesis checker"
  let ps ← paths m tr.original.gates tr.lowered.gates spans
  return (Bridge.report tr)
    |>.setObjVal! "theorem" (toJson "QCCD.Distributed.Bridge.routed_source")
    |>.setObjVal! "pathTheorem" (toJson "QCCD.Distributed.BridgePath.four_sweeps")
    |>.setObjVal! "lengthTheorem" (toJson "QCCD.Distributed.BridgePath.program_length")
    |>.setObjVal! "neighborTheorem" (toJson "QCCD.Distributed.BridgePath.program_neighbors")
    |>.setObjVal! "wirePaths" (toJson ps)

end QCCD.Distributed.BridgePath

open Lean QCCD.Distributed.BridgePath in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BRIDGE_PATH" then
    let input ← IO.ofExcept (Json.parse (← IO.FS.readFile path))
    IO.println (← IO.ofExcept (verifyFile input)).compress
