import RetrySchedule
import Lean.Data.Json

namespace QCCD.Distributed.ControllerCommands

open Lean Dynamic.Parallel RetryClock

abbrev Resource := String ⊕ (String × String)

inductive Key where
  | lock (name : String)
  | edge (producer consumer : String)
  deriving FromJson, ToJson, DecidableEq

def Key.native : Key → Resource
  | .lock a => .inl a
  | .edge a b => .inr (a,b)

def Key.pack : Resource → Key
  | .inl a => .lock a
  | .inr (a,b) => .edge a b

structure Entry where
  keys : List Key
  ns : Nat
  barrier : Bool
  factory : Option Nat
  done : Bool
  deriving FromJson, ToJson, DecidableEq

def Entry.native (r : Entry) : Command Resource :=
  ⟨⟨r.keys.map Key.native,r.ns,r.barrier⟩,r.factory,r.done⟩

def pack (c : Command Resource) : Entry :=
  ⟨c.base.resources.map Key.pack,c.base.duration,c.base.global,c.factory,c.done⟩

theorem native_pack (c : Command Resource) : (pack c).native = c := by
  have inv (r : Resource) : (Key.pack r).native = r := by cases r <;> rfl
  simp [pack,Entry.native,List.map_map,Function.comp_def,inv]

structure Branch where
  observations : List (Nat × (Bool × Bool × Bool))
  commands : List Entry
  deriving FromJson, ToJson, DecidableEq

end QCCD.Distributed.ControllerCommands
