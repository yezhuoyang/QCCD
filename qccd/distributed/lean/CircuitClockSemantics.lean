import CircuitClock

namespace QCCD.Distributed.CircuitClock

open Circuit QCCD.Dynamic.TimeOrder QCCD.Dynamic.Independence QCCD.Native.Quantum

private theorem gateLocal (n : Nat) (u : Unary) (g : Circuit.Gate) :
    Local (fun r : Fin n ↦ r.val ∈ g.wires) (Circuit.op n u g CX) := by
  unfold Circuit.op
  split
  next q eq =>
    split
    next h => exact (local_embed1 _ _).congr fun r ↦ by simp [eq, Fin.ext_iff]
    next => exact local_one _
  next q r eq =>
    split
    next h => exact (local_embed2 _ _ _).congr fun r ↦ by simp [eq, Fin.ext_iff]
    next => exact local_one _
  next => exact local_one _

private theorem commute {n} (u : Unary) (a b : Job) (h : touches a b ≠ true) (acc : Reg n) :
    Circuit.op n u b.gate CX * (Circuit.op n u a.gate CX * acc) =
    Circuit.op n u a.gate CX * (Circuit.op n u b.gate CX * acc) := by
  rw [← mul_assoc, (gateLocal n u b.gate).commute (gateLocal n u a.gate)
    (fun r hb ha ↦ h (List.any_eq_true.mpr ⟨r.val,ha,List.contains_iff_mem.mpr hb⟩)), mul_assoc]

def WiresBound (jobs : Nat → Job) (home : Nat → Nat) (cs : List Call) : Prop :=
  ∀ c ∈ cs, ∀ q ∈ (jobs c.id).gate.wires, Circuit.Resource.compute (home q) ∈ c.compute

def SourceOrder (jobs : Nat → Job) (cs : List Call) : Prop :=
  cs.Pairwise fun a b ↦ touches (jobs a.id) (jobs b.id) = true → a.id < b.id

private theorem temporalOrder {jobs home cs} (bound : WiresBound jobs home cs) (d early s) :
    (issue d early s cs).Pairwise fun a b ↦ touches (jobs a.call.id) (jobs b.call.id) = true →
      a.gateNs + a.call.gateNs ≤ b.gateNs := by
  have present {r : Row} (hr : r ∈ issue d early s cs) : r.call ∈ cs := by
    rw [← calls_preserved d early s cs]
    exact List.mem_map_of_mem hr
  apply (issue_exclusive d early s cs).imp_of_mem
  intro a b ha hb before touch
  obtain ⟨q,hq,shared⟩ := List.any_eq_true.mp touch
  let resource := Circuit.Resource.compute (home q)
  have first : resource ∈ a.call.compute := bound _ (present ha) _ hq
  have second : resource ∈ b.call.compute := bound _ (present hb) _ (List.contains_iff_mem.mp shared)
  apply before (resource,a.gateNs,a.gateNs+a.call.gateNs) _ (resource,b.gateNs,b.gateNs+b.call.gateNs) _ rfl
  · simp [leases,first]
  · simp [leases,second]

/-- Retiming a legal issue order for arbitrary Bell service times preserves the normalized
source operator, also on a register with arbitrary spectators. The only ordering premise
is about the untimed source indices of gates that actually share a wire. -/
theorem issue_correct {jobs home cs source} (bound : WiresBound jobs home cs)
    (order : SourceOrder jobs cs)
    (covers : (byStart Call.id cs).map (fun c ↦ (jobs c.id).gate) = source)
    (d : Nat → Nat) (early : Bool) (n : Nat) (u : Unary) (initial : Reg n) :
    Dynamic.TimeOrder.execute (fun (r : Row) acc ↦ branchOp n u (jobs r.call.id) * acc)
      (byStart Row.gateNs (issue d early ⟨[],0,0⟩ cs)) initial =
    Dynamic.TimeOrder.execute (fun g acc ↦ Circuit.op n u g CX * acc) source initial := by
  let rows := issue d early ⟨[],0,0⟩ cs
  let act := fun (c : Call) (acc : Reg n) ↦ Circuit.op n u (jobs c.id).gate CX * acc
  have reorder := commutes_byStart (independent := fun a b : Row ↦ touches (jobs a.call.id) (jobs b.call.id) ≠ true)
    Row.gateNs rows ((temporalOrder bound d early _).imp (fun h inverted ht ↦ by
      have := h ht
      omega))
  have sourceOrder := commutes_byStart (independent := fun a b : Call ↦ touches (jobs a.id) (jobs b.id) ≠ true)
    Call.id cs (order.imp (fun h inverted ht ↦ (Nat.lt_asymm inverted (h ht))))
  have rowEq := reorder.execute_eq (act := fun (r : Row) acc ↦ act r.call acc)
    (fun a b h acc ↦ commute u _ _ h acc) initial
  have srcEq := sourceOrder.execute_eq (act := act) (fun a b h acc ↦ commute u _ _ h acc) initial
  simp only [branchOp_eq]
  change Dynamic.TimeOrder.execute (fun (r : Row) acc ↦ act r.call acc) (byStart Row.gateNs rows) initial = _
  rw [← rowEq, ← covers]
  have kept : rows.map Row.call = cs := calls_preserved .. 
  calc
    _ = Dynamic.TimeOrder.execute act (rows.map Row.call) initial := by simp [Dynamic.TimeOrder.execute,List.foldl_map]
    _ = Dynamic.TimeOrder.execute act (byStart Call.id cs) initial := by rw [kept]; exact srcEq
    _ = _ := by simp [Dynamic.TimeOrder.execute,act,List.foldl_map]

/-- The same timed plan works for all herald signs and both classical feedback bits.
Only the gate selected for each source index is fixed. -/
theorem issue_all_branches {jobs home cs source} (bound : WiresBound jobs home cs)
    (order : SourceOrder jobs cs)
    (covers : (byStart Call.id cs).map (fun c ↦ (jobs c.id).gate) = source)
    (branch : Nat → Job) (same : ∀ i, (branch i).gate = (jobs i).gate)
    (d early n u initial) :
    Dynamic.TimeOrder.execute (fun (r : Row) acc ↦ branchOp n u (branch r.call.id) * acc)
      (byStart Row.gateNs (issue d early ⟨[],0,0⟩ cs)) initial =
    Dynamic.TimeOrder.execute (fun g acc ↦ Circuit.op n u g CX * acc) source initial := by
  apply issue_correct (jobs := branch) (home := home)
  · simpa only [WiresBound,same] using bound
  · simpa only [SourceOrder,touches,same] using order
  · simpa only [same] using covers

/-- Every occupied output slot orders the successful delivery before the consuming gate. -/
theorem ready_before_gate {d early s cs r} (member : r ∈ issue d early s cs)
    {k} (slot : k ∈ r.call.slots) : r.beginNs + (prep d early r.call).duration ≤ r.gateNs := by
  induction cs generalizing s with
  | nil => simp [issue] at member
  | cons c cs ih =>
    rcases List.mem_cons.mp member with eqn | later
    · subst r
      have ex := Dynamic.Parallel.run_exclusive [prep d early c,gate c] s
      change k ∈ c.slots at slot
      let p := Dynamic.Parallel.step s (prep d early c)
      let g := Dynamic.Parallel.step p.2 (gate c)
      have edge : Ordered (prep d early c,p.1) (gate c,g.1) :=
        (List.pairwise_cons.mp ex).1 (gate c,g.1) List.mem_cons_self
      exact edge (.inr (.inr ⟨k,by simp [prep,slot],by simp [gate,slot]⟩))
    · exact ih later
end QCCD.Distributed.CircuitClock





