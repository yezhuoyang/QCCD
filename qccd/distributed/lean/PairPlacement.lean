import DirectPlacement

/-! Minimum Bell consumption for gate-by-gate direct compilation, before factory outcomes. -/
namespace QCCD.Distributed.PairPlacement

open Lean Circuit DirectPlacement

abbrev Limits := List (Nat × Nat)

def crossing (hs : List Nat) (e : Nat × Nat) : Bool :=
  match hs[e.1]?, hs[e.2]? with
  | some a, some b => a != b
  | _, _ => false

def charge (es : Edges) (hs : List Nat) := es.countP (crossing hs)

def needsPort (es : Edges) (hs : List Nat) (i : Nat) : Bool :=
  es.any fun e ↦ crossing hs e && (hs[e.1]? == some i || hs[e.2]? == some i)

def seatsOK (lim : Limits) (es : Edges) (hs : List Nat) : Bool :=
  lim.zipIdx.all fun ((localCap, portCap), i) ↦
    decide (hs.count i ≤ localCap) && (!needsPort es hs i || decide (hs.count i ≤ portCap))

def eligible (m : Machine) (lim : Limits) (es : Edges) (hs : List Nat) : Bool :=
  valid m es hs && seatsOK lim es hs

private theorem indices_of_crossing {hs e} (h : crossing hs e = true) :
    e.1 < hs.length ∧ e.2 < hs.length := by
  by_contra! bad
  by_cases a : e.1 < hs.length
  · have b := bad a
    simp [crossing,List.getElem?_eq_none b] at h
  · simp [crossing,List.getElem?_eq_none (Nat.le_of_not_gt a)] at h

private theorem crossing_append {hs e} (h : crossing hs e = true) (tail : List Nat) :
    crossing (hs ++ tail) e = true := by
  obtain ⟨a,b⟩ := indices_of_crossing h
  simpa [crossing,List.getElem?_append_left a,List.getElem?_append_left b] using h

private theorem charge_append (es : Edges) (hs tail : List Nat) :
    charge es hs ≤ charge es (hs ++ tail) := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    by_cases h : crossing hs e = true
    · simpa [charge,List.countP_cons,h,crossing_append h tail] using ih
    · simp [charge] at ih
      simp [charge,List.countP_cons,h]
      split <;> omega

private theorem port_append {es hs i} (h : needsPort es hs i = true) (tail : List Nat) :
    needsPort es (hs ++ tail) i = true := by
  obtain ⟨e,he,both⟩ := List.any_eq_true.mp h
  obtain ⟨cross,atPort⟩ := Bool.and_eq_true_iff.mp both
  obtain ⟨a,b⟩ := indices_of_crossing cross
  exact List.any_eq_true.mpr ⟨e,he,Bool.and_eq_true_iff.mpr ⟨crossing_append cross tail,
    by simpa only [List.getElem?_append_left a,List.getElem?_append_left b] using atPort⟩⟩

private theorem seats_prefix {lim es hs tail} (ok : seatsOK lim es (hs ++ tail) = true) :
    seatsOK lim es hs = true := by
  apply List.all_eq_true.mpr
  rintro ⟨⟨a,b⟩,i⟩ hi
  have full := List.all_eq_true.mp ok ((a,b),i) hi
  simp only [Bool.and_eq_true,Bool.or_eq_true,Bool.not_eq_true',decide_eq_true_eq,List.count_append] at full ⊢
  by_cases needs : needsPort es hs i = true
  · have later := port_append needs tail
    simp_all
    omega
  · simp_all
    omega

/-- A branch can improve the incumbent only while its already separated CNOTs cost less. -/
def cheaper (m : Machine) (lim : Limits) (es : Edges) (budget : Nat) (hs : List Nat) : Nat → Bool
  | 0 => eligible m lim es hs && decide (charge es hs < budget)
  | n+1 => decide (charge es hs < budget) && seatsOK lim es hs && partialOK m es hs &&
    (List.range m.capacity.length).any fun a ↦ cheaper m lim es budget (hs ++ [a]) n

theorem cheaper_iff (m lim es budget hs n) :
    cheaper m lim es budget hs n = true ↔ ∃ tail : List Nat, tail.length = n ∧
      eligible m lim es (hs ++ tail) = true ∧ charge es (hs ++ tail) < budget := by
  induction n generalizing hs with
  | zero => simp [cheaper]
  | succ n ih =>
    constructor
    · intro yes
      obtain ⟨a,_,next⟩ := List.any_eq_true.mp (Bool.and_eq_true_iff.mp yes).2
      obtain ⟨tail,len,ok,cost⟩ := (ih _).mp next
      exact ⟨a::tail,by simp [len],by simpa [List.append_assoc] using And.intro ok cost⟩
    · rintro ⟨tail,len,ok,cost⟩
      cases tail with
      | nil => simp at len
      | cons a rest =>
        obtain ⟨validFull,seat⟩ := Bool.and_eq_true_iff.mp ok
        have possible := (search_iff m es hs (n+1)).mpr ⟨a::rest,len,validFull⟩
        have prefixOK := (Bool.and_eq_true_iff.mp possible).1
        have bounded : ∀ k ∈ hs ++ a :: rest, k < m.capacity.length := by
          have design := (Bool.and_eq_true_iff.mp validFull).1
          simp only [designOK,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq] at design
          tauto
        simp only [cheaper,Bool.and_eq_true,decide_eq_true_eq,List.any_eq_true]
        exact ⟨⟨⟨(charge_append _ _ _).trans_lt cost,seats_prefix seat⟩,prefixOK⟩,
          a,List.mem_range.mpr (bounded a (by simp)),(ih _).mpr
            ⟨rest,by simpa using len,by simpa [List.append_assoc] using And.intro ok cost⟩⟩

theorem minimum {m lim es width best} (no : cheaper m lim es best [] width = false)
    (hs) (len : List.length hs = width) (ok : eligible m lim es hs = true) :
    best ≤ charge es hs := by
  by_contra! better
  have yes := (cheaper_iff m lim es best [] width).mpr ⟨hs,len,by simpa using And.intro ok better⟩
  simp_all

def edgeOf (g : Circuit.Gate) : Option (Nat × Nat) :=
  match g.wires with
  | [q,r] => some (q,r)
  | _ => none

private theorem job_charge {m j i} (ok : jobOK m j i = true) :
    ((edgeOf j.gate).any (crossing m.homes)) = j.prep.isSome := by
  have ret (b : Bool) : (pure b : Id Bool) = b := rfl
  cases w : j.gate.wires with
  | nil => simp [jobOK,w,Id.run,ret] at ok
  | cons q tail =>
    cases tail with
    | nil =>
      cases h : j.prep <;> simp_all [edgeOf,jobOK,Id.run]
    | cons r tail =>
      cases tail with
      | cons => simp [jobOK,w,Id.run,ret] at ok
      | nil =>
        simp [jobOK,w,Id.run,ret] at ok
        split_ifs at ok <;> try contradiction
        all_goals
          have hq : q < m.homes.length := by aesop
          have hr : r < m.homes.length := by aesop
          cases h : j.prep <;> simp_all [edgeOf,crossing]

theorem accepted_charge {m src jobs} (admit : accept m src jobs = true) :
    charge (src.filterMap edgeOf) m.homes = jobs.countP (fun j ↦ j.prep.isSome) := by
  have same := (accepted admit).2.1
  have checks := (accepted admit).2.2.1
  have allJobs : ∀ j ∈ jobs, (edgeOf j.gate).any (crossing m.homes) = j.prep.isSome := by
    intro j hj
    obtain ⟨i,hi,eqn⟩ := List.getElem_of_mem hj
    have row : (j,i) ∈ jobs.zipIdx := List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [hi,eqn])
    exact job_charge (List.all_eq_true.mp checks _ row)
  rw [← same]
  clear same checks admit
  induction jobs with
  | nil => rfl
  | cons j js ih =>
    have first := allJobs j (by simp)
    have rest := ih (fun k hk ↦ allJobs k (by simp [hk]))
    cases edge : edgeOf j.gate <;> simp_all [charge,List.countP_cons]

/-- The placement lower bound applies to actual preparations in every QCCDCert-admitted
direct schedule representing this interaction stream, at every eligible register placement. -/
theorem all_direct_schedules {m lim es width best}
    (lower : ∀ hs : List Nat, hs.length = width → eligible m lim es hs = true → best ≤ charge es hs)
    (hs) (len : List.length hs = width) (seats : seatsOK lim es hs = true)
    {src jobs} (same : src.filterMap edgeOf = es) (admit : accept {m with homes := hs} src jobs = true) :
    best ≤ jobs.countP (fun j ↦ j.prep.isSome) := by
  have cover : represents es src := by
    intro e he
    rw [← same] at he
    obtain ⟨g,hg,mapped⟩ := List.mem_filterMap.mp he
    refine ⟨g,hg,?_⟩
    unfold edgeOf at mapped
    split at mapped <;> simp_all
    subst e
    simp
  rw [← accepted_charge admit,same]
  exact lower hs len (Bool.and_eq_true_iff.mpr ⟨accepted_valid admit cover,seats⟩)

/-- With one resident seat per module, every CNOT on distinct wires needs a pair. -/
theorem single_seats {m : Machine} {lim es hs} (one : m.capacity.all (· ≤ 1) = true)
    (distinct : es.all (fun e : Nat × Nat ↦ e.1 != e.2) = true)
    (ok : eligible m lim es hs = true) : charge es hs = es.length := by
  obtain ⟨design,edges⟩ := Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp ok).1
  simp only [designOK,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq] at design
  have bounded : ∀ a ∈ hs, a < m.capacity.length := by tauto
  have seated : ∀ p ∈ m.capacity.zipIdx, hs.count p.2 ≤ p.1 := by tauto
  have uniq : hs.Nodup := List.nodup_iff_count_le_one.mpr fun i ↦ by
    by_cases member : i ∈ hs
    · have hi := bounded i member
      have cap := seated (m.capacity[i],i) (List.mk_mem_zipIdx_iff_getElem?.mpr (by simp [hi]))
      exact cap.trans (by simpa using List.all_eq_true.mp one m.capacity[i] (List.getElem_mem hi))
    · simp [List.count_eq_zero_of_not_mem member]
  apply List.countP_eq_length.mpr
  intro e he
  have adj := List.all_eq_true.mp edges e he
  have ne := List.all_eq_true.mp distinct e he
  by_cases a : e.1 < hs.length
  · by_cases b : e.2 < hs.length
    · simpa [crossing,a,b,uniq.getElem_inj_iff] using ne
    · simp [BridgePath.neighbor,a,List.getElem?_eq_none (Nat.le_of_not_gt b)] at adj
  · simp [BridgePath.neighbor,List.getElem?_eq_none (Nat.le_of_not_gt a)] at adj

theorem no_placement {m lim es width} (reject : cheaper m lim es (es.length+1) [] width = false)
    (hs) (len : List.length hs = width) : eligible m lim es hs = false := by
  cases h : eligible m lim es hs with
  | false => rfl
  | true =>
    have large := minimum reject hs len h
    have small : charge es hs ≤ es.length := List.countP_le_length
    omega

def verifyFile (j : Json) : Except String Json := do
  let raw ← j.getObjVal? "machine"
  if let .ok mode := raw.getObjVal? "routing" then
    unless mode == Json.str "direct" do throw "pair placement requires direct routing"
  let m ← fromJson? (α := Machine) (raw.setObjVal! "homes" (toJson ([] : List Nat)))
  let lim ← j.getObjValAs? Limits "seatLimits"
  unless designOK m && lim.length == m.capacity.length &&
      (lim.zip m.capacity).all (fun ((a,b),cap) ↦ b ≤ a && a ≤ cap) do throw "invalid machine or seat limits"
  let src ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
  let width := src.stages.expanded.qubits
  let es := OpticalCut.interactions src.gates
  let some hs ← j.getObjValAs? (Option (List Nat)) "homes" | do
    if no : cheaper m lim es (es.length+1) [] width = false then
      have _ := @no_placement m lim es width no
      return Json.mkObj [("status","infeasible"),("theorem",toJson (toString ``no_placement))]
    throw "an eligible placement exists"
  let ok ← show Except String (PLift (eligible m lim es hs = true)) from do
    if h : eligible m lim es hs = true then return ⟨h⟩
    throw "illegal selected homes"
  unless hs.length == width do throw "wrong selected register width"
  let best := charge es hs
  let reason ← show Except String String from do
    if h : m.capacity.all (· ≤ 1) = true ∧ es.all (fun e ↦ e.1 != e.2) = true then
      have lower : ∀ other : List Nat, other.length = width → eligible m lim es other = true →
          best ≤ charge es other := by
        intro other _ fits
        exact le_of_eq ((single_seats h.1 h.2 ok.down).trans (single_seats h.1 h.2 fits).symm)
      have _ := @all_direct_schedules m lim es width best lower
      return toString ``single_seats
    if no : cheaper m lim es best [] width = false then
      have _ := @all_direct_schedules m lim es width best (minimum no)
      return toString ``minimum
    throw "a direct placement consumes fewer Bell pairs"
  let mut out := Json.mkObj [("status","optimal"),("theorem",toJson reason),("pairs",toJson best),
    ("dataHomes",toJson hs),("sourceCnots",toJson es.length),("boundTheorem",toJson (toString ``all_direct_schedules))]
  if let .ok run := j.getObjVal? "execution" then
    let gates ← run.getObjValAs? (List Circuit.Gate) "sourceGates"
    let jobs ← run.getObjValAs? (List Job) "jobs"
    let placed := {m with homes := hs}
    let canonical := EndpointProjection.program width 0 (gates.flatMap fun g ↦ EndpointProjection.statements g g.wires)
    let named ← EndpointSemantics.normalizedGates canonical
    unless named.signature == src.signature && gates.filterMap edgeOf == es do throw "execution has a different source"
    if admit : accept placed gates jobs = true then
      have _ := accepted_charge admit
      let count := jobs.countP (fun x ↦ x.prep.isSome)
      unless count == best do throw "execution consumed a different number of pairs"
      out := (out.setObjVal! "scheduledPairs" (toJson count)).setObjVal! "scheduleTheorem" (toJson (toString ``accepted_charge))
    else throw "execution violates QCCDCert circuit admission"
  return out

end QCCD.Distributed.PairPlacement

open Lean QCCD.Distributed.PairPlacement in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PAIR_PLACEMENT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
