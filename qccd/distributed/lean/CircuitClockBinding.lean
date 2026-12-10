import CircuitClockSemantics
import Mathlib.Data.List.OfFn

namespace QCCD.Distributed.CircuitClock
open Circuit QCCD.Dynamic.TimeOrder

/-- Hardware capabilities used by a source gate, without a timetable or a sampled Bell pair. -/
inductive Service where
  | unary
  | localCX
  | remoteCX (a b slotA slotB channel : Nat)
  deriving DecidableEq

def resolve (m : Machine) (g : Circuit.Gate) (ports : Option (Nat × Nat)) : Except String Service := do
  let owners ← g.wires.mapM fun q ↦ m.homes[q]?.elim (.error "unknown data wire") .ok
  match g.wires, owners, ports with
  | [_], [_], none =>
    unless ["I","X","Y","Z","H","S","S_DAG","T","T_DAG"].contains g.name do throw "invalid unary gate"
    return .unary
  | [q,r], [a,b], none =>
    unless g.name == "CX" && q != r && a == b do throw "invalid local gate or missing factory slots"
    return .localCX
  | [q,r], [a,b], some (sa,sb) =>
    unless g.name == "CX" && q != r && a != b do throw "invalid remote gate"
    let some l := link m a b | throw "remote gate lacks optical link"
    unless sa < (m.slots[a]?).getD 0 && sb < (m.slots[b]?).getD 0 do throw "invalid communication slot"
    return .remoteCX a b sa sb l.channel
  | _,_,_ => throw "unexpected operands or factory slots"

structure Placed (m : Machine) where
  source : Circuit.Gate
  slots : Option (Nat × Nat)
  service : Service
  capable : resolve m source slots = .ok service

def bindGate (m : Machine) (g : Circuit.Gate) (slots : Option (Nat × Nat)) : Except String (Placed m) :=
  match h : resolve m g slots with
  | .error msg => .error msg
  | .ok s => .ok ⟨g,slots,s,h⟩

def home (m : Machine) (q : Nat) := (m.homes[q]?).getD 0

def Placed.call {m} (p : Placed m) (id : Nat) : Call :=
  let compute := (p.source.wires.map (home m)).eraseDups.map Circuit.Resource.compute
  let lane := FactoryResources.lane m.factoryLanes
  let (ds,ss,ns,remote) := match p.service with
    | .unary => ([],[],m.singleNs,false)
    | .localCX => ([],[],m.localCxNs,false)
    | .remoteCX a b sa sb ch =>
      ([.factory a (lane a sa),.factory b (lane b sb),.optical ch],
       [.memory a sa,.memory b sb],m.remoteCxNs,true)
  ⟨id,compute,ds,ss,ns,remote⟩

def canonical {m} (xs : List (Placed m)) := List.ofFn (fun i : Fin xs.length ↦ xs[i].call i)

private theorem sorted_fixed (cs : List Call) (h : cs.Pairwise fun a b ↦ a.id ≤ b.id) :
    byStart Call.id cs = cs := by
  induction cs with
  | nil => rfl
  | cons a as ih =>
    rw [byStart,ih (List.pairwise_cons.mp h).2]
    cases as with
    | nil => rfl
    | cons b bs =>
      exact if_pos ((List.pairwise_cons.mp h).1 b List.mem_cons_self)

/-- A placed circuit has an executable logical timetable for every successful service-time
assignment. Feasibility requires only gate operands, optical adjacency and usable slots.
No start times, accepted timetable or previously successful execution are supplied. -/
theorem canonical_correct {m} (xs : List (Placed m)) (branch : Nat → Job)
    (aligned : ∀ i : Fin xs.length, (branch i).gate = xs[i].source)
    (d : Nat → Nat) (early : Bool) (n : Nat) (u : Unary) (initial : Reg n) :
    Dynamic.TimeOrder.execute (fun (r : Row) acc ↦ branchOp n u (branch r.call.id) * acc)
      (byStart Row.gateNs (issue d early ⟨[],0,0⟩ (canonical xs))) initial =
    Dynamic.TimeOrder.execute (fun g acc ↦ Circuit.op n u g QCCD.Native.Quantum.CX * acc)
      (xs.map Placed.source) initial := by
  have ids (p : Placed m) (i : Nat) : (p.call i).id = i := by cases h : p.service <;> simp [Placed.call,h]
  have increasing : (canonical xs).Pairwise (fun a b ↦ a.id < b.id) := by
    apply List.pairwise_ofFn.mpr
    intro a b h
    simpa only [ids] using h
  apply issue_correct (jobs := branch) (home := home m)
  · intro c hc q hq
    obtain ⟨i,rfl⟩ := List.mem_ofFn.mp hc
    rw [ids,aligned i] at hq
    have hc' : (xs[i].call i).compute = ((xs[i].source.wires.map (home m)).eraseDups.map Circuit.Resource.compute) := by
      simp [Placed.call]
    rw [hc']
    simp
    exact ⟨q,hq,rfl⟩
  · unfold SourceOrder
    apply increasing.imp
    intro a b h _
    exact h
  · rw [sorted_fixed _ (increasing.imp Nat.le_of_lt)]
    simp only [canonical,List.map_ofFn, Function.comp_def,ids,aligned]
    exact List.ofFn_getElem_eq_map xs Placed.source

end QCCD.Distributed.CircuitClock

