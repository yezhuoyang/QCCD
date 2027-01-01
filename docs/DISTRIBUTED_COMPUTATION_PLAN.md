# Distributed Computation in QCCD Studio

Every Design shows its programs beside the moving ions: the circuit, the distributed circuit (which unit does each gate, and which Bell pair serves it), the program of each unit and factory link, and the hardware instructions. [The languages, the compiler that writes them, and what is proved, checked and assumed](distributed-languages.md)

Times in this file are those of the compiled programs. In some runs an ion must pass another one inside a trap. The website plays those runs with the physical swaps this needs, 18 µs each, so its times can be slightly longer. [How the swaps are added](distributed-languages.md#runs-recorded-before-these-languages)

## Choosing the QCCD floorplan, factory size and controller memory

The comb and figure-eight Designs run the same remote CNOT with one preparation lane on one module and two on the other. Swapping the lane counts keeps the circuit and physical ports fixed. The five-QCCD wheel uses an H-tree, comb, racetrack, chain and figure-eight with four, three, two, one and two lanes respectively. Each Design uses one playhead for every module and factory. [Compare the two wirings](https://qccd.academy/distributed/#comb-figure-eight) · [Play the wheel](https://qccd.academy/distributed/designs/wheel-mixed/)

The signed controller also has a memory budget. In this protocol one remote CNOT has eight combinations of Bell sign and endpoint readouts. At one to seven signed programs per block, every CNOT in a source-order cover must be local. The compiler groups interacting wires, searches for a placement on the available resident seats, and passes the chosen homes to native synthesis. For fixed homes or an unplaceable partition of the source wires, Lean can certify that every permitted placement needs a remote call. Hardware comparisons record this budget exclusion separately from a broken link or rail. [Placement theorem](../qccd/distributed/lean/LocalBlockBudget.lean) · [Hardware selection theorem](../qccd/distributed/lean/BlockLimitedMachines.lean)

The four-qubit example sets a seven-arm limit. Each QCCD holds one interacting pair, both devices shuttle their ions at 0.400 ms, and the compiled program finishes at 0.945 ms. Its two factories have no Bell requests. The download contains all four hardware submissions, the original QASM, the native controller and the portable Lean checker. [Compare and reproduce the four submissions](https://qccd.academy/distributed/#signed-block-placement)

Resident traps can limit placement even when a module advertises more capacity. With one declared seat on each of two optically linked QCCDs, every placement of a two-qubit Bell circuit needs a remote CNOT. The native budget proof reconstructs usable seat counts from the submitted hardware, accounts for reserved work ions, and checks the source interaction groups against the resulting capacities. It retains the original optical links in the hardware submission. With an eight-arm limit the same device runs a signed remote controller. Allowing a second resident at the comb’s storage trap gives the compiler an all-local placement at a seven-arm limit. [Compare the native executions](https://qccd.academy/distributed/#bell-resident-seats) · [Native seat and block proof](../qccd/distributed/lean/NativeBlockBudget.lean)

For modules with disconnected rails, the low-memory placement search tries the traps reachable from each gate when the proposed interacting register exceeds that count. A candidate that succeeds proceeds through QCCDCert native synthesis and channel verification. Failure of this search preference is inconclusive because idle ions can occupy disconnected traps. [Machine comparison proof](../qccd/distributed/lean/NativeBlockMachines.lean)

In the downloaded comparison, `replay.py PATH_TO_BUILT_QCCDCERT --block-limit 7 --execution-theorem` also checks that every original submission keeps its index in the ranked portfolio. If the controller list is empty, each original index has a checked physical or signed-budget exclusion. [Original-index coverage](../qccd/distributed/lean/NativeBlockCoverage.lean)

## Independent Bell preparation across a relay

Placement and Bell demand can be checked before drawing any factory outcomes. The pre-herald plan fixes the optical path and the source occurrence of each request. For every admitted future execution, Lean proves the gate-by-gate sequence of preparation flags equals that prediction. The signed native checker matches the scheduled factory instructions in each controller arm to the same occurrences. Source-channel correctness assumes the declared ideal operations and clean work ions. A planned request count supplies no deadline for a probabilistic factory. [Relay demand](../qccd/distributed/lean/RelayDemand.lean) · [Native binding](../qccd/distributed/lean/PlannedRelayNative.lean)

Use `--pre-herald` to synthesize the native controller with a deterministic reference history calibrated to the modeled mean service time. Then sample actual attempts during replay. For a bridge-routed machine, the standalone rounds archive includes the submitted hardware, installed placement, original circuit, relay plan and checker.

```sh
python -m qccd.distributed plan-native-rounds input.qasm machine.json --proof-out rounds.zip
python -m zipfile -e rounds.zip round-proof
python round-proof/replay.py PATH_TO_BUILT_QCCDCERT
python -m qccd.distributed compile-native-sequence input.qasm --machine machine.json --pre-herald --bell-bound-ns 5000000 --out controller.zip
python -m qccd.distributed check-native-sequence controller.zip --factory-seed 17 --design design.html
```

On the five-module `independent-before-relay.qasm` example, allowing the solver to place the four data ions reduces demand from five pairs to two. The proof attains the two-pair lower bound across all data homes and assigns both requests to one round. Synthesis with factory sampling disabled produced 64 signed arms. Their native factory instructions match the two predicted requests. At a 5 ms per-pair service bound, the certified native block bound is 7.451 ms. [Input circuit](../examples/distributed/independent-before-relay.qasm) · [Machine with fixed homes](../examples/distributed/relay-and-independent-cnot.machine.json)

A directly executable gate can share a native block with a hop from an indirect CNOT. The archive keeps three listings: the user's input, the bridge expansion on the installed register, and the order issued by the native controller. Lean checks the bridge, the per-wire dependencies of the expanded circuit, the register width, and the signed native banks in that order. The channel theorem covers arbitrary initial relay data and external references, under the same clean-work-ion assumption as the native checker. The gate-order optimizer prices covers of this particular bridge expansion and installed library. [Routed channel theorem](../qccd/distributed/lean/RoutedSequence.lean)

When a raw-machine compilation uses a relay placement witness, the compiler maps each issued gate back to its occurrence in the relay schedule. Lean checks that this map is a bijection, that its gate and preparation flag match at each address, and that the factory events in every native feedback arm account for the original requests. [Bell consumption theorem](../qccd/distributed/lean/OrderedRelayCost.lean)

The five modules use a two-lane T-junction, a one-lane docked ring, a three-lane racetrack, a one-lane chain and a second one-lane racetrack. On this installation, the source-order and parallel schedules each use three native blocks and five Bell pairs. Starting the independent request alongside a relay hop reduces the certified block sum from 36.155 to 29.173 ms at the 5 ms service bound. With matched preparation and readout draws, the parallel schedule finishes earlier on all 32 sampled histories. At seed 17, the two clocks finish at 26.553068 and 20.181340 ms respectively. The parallel program also passed statevector replay on all 32,768 signed histories. [Play the relayed and direct CNOTs on one machine](https://qccd.academy/distributed/designs/independent-before-relay/)

To reproduce the installed-library experiment, compile the four input wires against the five-module installation. Use `--source-line-order` with the same inputs for the baseline. The gate-order proof targets the lowered gate stream. The controller portfolio checks both native programs against the original four-wire circuit.

```sh
python -m qccd.distributed compile-native-sequence independent-before-relay.qasm --library relay-and-independent-cnot.zip --route --commute-independent --bell-bound-ns 5000000 --out program.zip
python -m qccd.distributed check-native-sequence program.zip --source independent-before-relay.qasm --factory-seed 17 --simulate-all 32768 --design design.html --source-order-proof-out order.zip
```

The editable machine also compiles directly. Its generated library has three entries and supplies a four-block schedule with a 29.604 ms bound. Lean checks that five preparations are necessary for this fixed placement and checks their original job addresses on all signed executions. Reference-entangled statevector replay over all 32,768 histories gave a minimum process fidelity of 0.9999999999999991. To vary the hardware, edit the endpoint architectures or the port-to-lane assignments in the input machine and regenerate the relay run before synthesizing controllers.

```sh
python -m qccd.distributed compile-circuit independent-before-relay.qasm relay-and-independent-cnot.machine.json --seed 2 --out route.json
python -m qccd.distributed compile-native-sequence independent-before-relay.qasm --machine relay-and-independent-cnot.machine.json --relay-run route.json --batch-order early --block-limit 64 --bell-bound-ns 5000000 --out generated.zip
```

### Choosing when a factory starts

Parallel machine synthesis also builds a library by scheduling backward from the end of the circuit. It can put an independent Bell request beside a later relay hop. The generator keeps an entire preparation round together and offers adjacent rounds as one block when their combined feedback bank fits the limit. The early generator supplies the original single-round library. The linker ranks the executable schedules at a common Bell-service bound. Its minimum is scoped to the generated libraries, placement and relay lowering.

Each gate carries its original occurrence index through the backward pass. Lean checks that each wire sees the same occurrences in the same order, even for repeated identical CNOTs. The complete-round theorem counts remote CNOTs using the submitted placement. For a positive signed-program limit, it enumerates exactly those nonempty consecutive round ranges whose feedback banks fit. The native generator still checks port compatibility, shuttles and every installed feedback arm before accepting a controller. [Window and wire-order theorems](../qccd/distributed/lean/BatchWindows.lean)

On the five-QCCD relay machine, the late rounds contain one, one, one and two requests. Six admissible ranges generate five distinct pulse banks. The native linker uses three blocks and attains the installed library’s 29.173 ms bound directly from the machine. The early generator uses four blocks at 29.604 ms. At matched factory waits and readouts, the late schedule finishes sooner on 25 of 32 trials and the early schedule on seven. On seed 17 they take 20.181340 and 22.959280 ms respectively. Independent statevector replay of the selected program covered all 32,768 signed histories, with a minimum process fidelity of 0.9999999999999991 against the input circuit. [Inspect the generated rounds and play the machine](https://qccd.academy/distributed/designs/relay-batch-order/)

```sh
python -m qccd.distributed compile-native-sequence independent-before-relay.qasm --machine relay-and-independent-cnot.machine.json --relay-run route.json --batch-order early --batch-order late --block-limit 64 --bell-bound-ns 5000000 --out program.zip --portfolio-proof candidates.zip
python -m qccd.distributed check-native-sequence program.zip --source independent-before-relay.qasm --machine relay-and-independent-cnot.machine.json --factory-seed 17 --simulate-all 32768 --batch-windows-proof-out rounds.zip --design design.html
```

### Prioritizing a chain of remote gates

The parallel compiler also considers the longest remaining chain of dependent remote gates. A remote CNOT adds one layer. A local two-wire gate propagates the dependencies of both wires. Gates with equal priority retain source order during allocation. The compiler prices the resulting executable native libraries alongside the forward and backward proposals, using the same machine and service bound. Pass `--batch-order critical` to inspect this proposal, or repeat `--batch-order` to compare particular schedulers.

Lean computes the smallest possible remaining depth at each gate under the wire dependencies, checks the priorities against the actual source and placement, and constructs a timing for the proposed remote layers. Factory resource contention, local operation durations and shuttles enter the native timing comparison separately. A Bell pair can be prepared before the remote gate that consumes it. [Remote-gate depth theorem](../qccd/distributed/lean/BellDepth.lean)

The six-CNOT example has five QCCDs and three optical channels. Two pairs of links share channels. Forward and backward batching each propose five rounds. Critical-path batching proposes four, reaching the wire-dependency lower bound. The groups of source gates, numbered from one, are (1, 4), (2), (5) and (3, 6). [Input circuit](../examples/distributed/critical-bell-chain.qasm) · [Editable machine](../examples/distributed/critical-bell-chain.machine.json)

The native linker uses five blocks for the forward schedule, four for the backward schedule and three for the critical schedule. At a 5 ms service bound, their respective block-time sums are 36.125, 33.839 and 28.178 ms. With matched preparation waits and readouts, the critical schedule finished first in all 32 trials. Seed 17 finished at 25.415663, 23.952068 and 21.247162 ms respectively. [Play the selected schedule and reproduce the comparison](https://qccd.academy/distributed/#critical-bell-chain)

For exhaustive statevector replay on a fixed native block sequence, histories can share subsequent computation when their full ordered complex amplitudes match exactly at a block boundary. The comparison includes data, reference and work ions. The simulator carries the number of represented histories and the first signed path to each state, checks every outgoing native arm, and reports the earliest path attaining the minimum fidelity. It processes large sets of states in bounded batches. A path-specific clock audit still traverses individual histories.

Changing every link's `channel` to zero leaves the source priorities intact and increases the critical proposal to six rounds. In a separate network-level simulation, the three-channel machine finished earlier in 29 of 32 matched seeds, with a median saving of 1.943 ms. Seed 17 finished at 17.383875 ms with three channels and 19.568569 ms with one. The comparisons use identical attempt durations and readouts for every source occurrence. Reference-entangled statevector replay gave minimum process fidelity 0.9999999999999993 across the 64 runs. Reproduce a network run with `compile-circuit CIRCUIT MACHINE --seed 17 --out run.json` followed by `check-circuit run.json --statevector`.

Use `plan-native-rounds` to compare designs before generating pulse banks. For machines with endpoint floorplans, Lean checks directed journeys from each usable port through storage to the gate and back. It checks that resident ions still have seats and that each simultaneous request gets a distinct lane at each module. The receipt lists the gate occurrence, round, port and lane. On machines described only by slot counts and lane wiring, the round model uses those declared capacities. A bridge proof binds a routed input to the original circuit. Native pulse verification covers the subsequent shuttle itineraries and durations. [Round capacity theorem](../qccd/distributed/lean/RoundResources.lean) · [Constructive port assignment](../qccd/distributed/lean/RoundPorts.lean)

The proposed round must fit the actual selected ports. The lower bound on every competing partition uses the greatest capacity allowed by the floorplan and its reservations. This distinction matters for two CNOTs between a central racetrack and two leaf QCCDs. With two resident ions and three resident sites the hub can expose one lane. A fourth seat allows two lanes. Choosing outputs in port order can still choose the same lane twice. Switching to lane-aware allocation makes both requests fit in one round. At seed 17 the three network simulations finish at 8.047612, 6.445612 and 5.232906 ms respectively.

Factory width can set the minimum even when the wires and channels are independent. Place four wires at homes `[0, 0, 1, 2]` on the five-module H-tree machine, set the hub's data capacity to two, and request CNOTs (0, 2) and (1, 3). At a 64-arm limit the independent hub lanes admit one round. Wiring all four hub ports to one lane requires two. With the independent lanes restored, lowering the signed-program limit to 63 also requires two. In 32 matched network simulations, pairs overlapped on the four-lane hub in every trial. On the one-lane hub the overlap was zero throughout. At seed 17 the data finished at 5.232906 and 6.445612 ms respectively. [H-tree machine](../examples/distributed/h-tree.machine.json)

```sh
python -m qccd.distributed plan-native-rounds examples/distributed/critical-bell-chain.qasm examples/distributed/critical-bell-chain.machine.json --proof-out rounds.zip
python -m zipfile -e rounds.zip round-proof
python round-proof/replay.py PATH_TO_BUILT_QCCDCERT
```

On the 32-module optical ring, 512 CNOTs run in alternating nearest-neighbor layers. At a 64-arm limit, the per-block budget forces 256 rounds and the proposal attains that bound. Allowing 16 calls per round requires a theoretical limit of `8**16` signed arms. Under that limit, wire dependencies and the single lane at each reserved port force 32 rounds, again attained. These planning checks avoid materializing the signed pulse tables. A separate seed-17 network run passed `Circuit.compile_correct`. Symbolic Clifford replay checked all 64 reference stabilizers under 512 independent Bell signs and 1,024 gate readouts. The simulated network makespan was 214.136490 ms.

## Five optical docks on a pentagonal hub

The six-QCCD pentagon example has five radial loading docks on one closed rail. Five remote CNOTs use the same control ion, so all five cannot execute concurrently even when their Bell pairs can be prepared together. Its H-tree, comb, racetrack, chain and figure-eight neighbors have one lane apiece. With the same five optical links and seed-2 heralds, the two-lane hub reached a peak of two simultaneous preparations and the five-lane hub reached five. Their simulated data-ready times were 21.774 ms and 14.907 ms. With fixed gate readouts, the five-lane schedule finished earlier on all 32 matched Bell service histories. The median data-ready times were 18.070 ms and 15.244 ms respectively. Both archives contain the original circuit, editable hardware, native programs and timing trials. [Play the comparison](https://qccd.academy/distributed/#pentagonal-hub)

## Dual-loop hub and Bell factory capacity

The five-QCCD GHZ example puts four loading ports on the hub’s outer loop. Accepted ions move through either of two couplings to storage at DT1 and the gate at DT3 on the inner loop. The other endpoints use a racetrack, a docked ring, a chain and a T-junction. Each downloadable machine declares its own architecture and maps each output port to a preparation lane in `factoryLanes`. The joint Design uses the Studio renderer for every factory and QCCD. [Play the dual-loop comparison](https://qccd.academy/distributed/#dual-loop-hub)

Holding the circuit, ports, links and sampled factory histories fixed, a one-lane hub prepared one pair at a time and reached data readiness at 16.466143 ms on seed 2. With four lanes the hub prepared four pairs concurrently and reached data readiness at 13.393696 ms. At fixed readouts, the four-lane schedule finished earlier on all 32 matched service histories. These are simulated times. Each archive contains the editable machine, original QASM, native programs, network receipt and timing trials.

## Parallel block synthesis from a machine and QASM

On a directly connected placement, the native compiler can build a block from gates on independent wires even when they are separated in the source listing. It fixes data homes for the circuit, respects optical-channel conflicts, counts distinct preparation lanes at the available ports, and budgets eight signed arms per remote CNOT. A native block still has to pass local compilation, physical register linking and thermal replay. The ordinary search compares its parallel candidate with the source-window candidates. `--commute-independent` requests the parallel synthesis mode and `--source-line-order` requests literal windows.

With `--portfolio-proof` and an explicit service bound, Lean checks the native channel of each submitted program against the original circuit and chooses the minimum certified block-time sum among the generated, successfully linked candidates. This optimum is scoped to those candidates and that service bound. The constructor remains a heuristic for the wider hardware and scheduling search.

For two independent two-CNOT chains, source windows give three native blocks and a 21.888 ms bound at a 5 ms Bell service cap. The compiler groups original gate occurrences (1, 3) and (2, 4) into two parallel blocks with a 14.902 ms bound. On seed 17 the matched elapsed times are 15.456340 and 10.976434 ms. The parallel program finishes earlier on all 32 sampled histories. Statevector simulation on reference-entangled inputs checked all 4,096 signed histories across 128 native arms, with minimum process fidelity above 0.99999999999999. [Play the four-QCCD comparison and download its proofs](https://qccd.academy/distributed/#machine-batches)

**Verified in Studio.** For supported unitary circuits on QCCD modules connected by optical links, Lean checks the clock-ordered native program against the original QASM. Given accepted factory heralds and clean work ions, each recorded branch implements the source on arbitrary data, including data entangled with external references. For a complete set of feedback programs, the sum of their output densities equals the source output. The three-module GHZ download contains all 16 branches. The T/CNOT/T† downloads cover all four branches for each Bell sign. Grover and 32-module GHZ demonstrate single-branch certification without enumerating the full tree. The chain/grid experiment uses different floorplans at the two ends of a link and checks each Bell ion’s physical round trip alongside the full channel. [Heterogeneous layouts](#compiling-one-circuit-onto-different-endpoint-layouts) [Native circuit theorem](../qccd/distributed/lean/NetworkCircuit.lean) · [Complete channel theorem](../qccd/distributed/lean/NetworkBatch.lean)

**Proposed first release.** Give Studio a circuit, a placement, and two QCCD modules. Compile one CNOT whose control and target live on different modules. Show both modules making a Bell pair, moving its halves to storage and then to local gate zones, exchanging measurement results, and completing the source gate. The central design test is whether a reader can select that CNOT and independently check every operation that made it possible, including a failed production attempt.

Add a **distributed compilation pass and a runtime scheduler** above the local compiler. The pass decides which quantum operations must cross module boundaries. The scheduler decides when a suitable pair and both local machines are ready. This lets a circuit have a fixed meaning while a run has a variable duration. The same circuit should also compile on one sufficiently large QCCD, giving each distributed example a reference execution.

## Linking independent gates across native blocks

The native linker can change the relative order of source gates on disjoint wires to use a parallel block. It keeps the order on every individual wire. Every possible exit placement of a selected block must join the next block. A block with no logical gates can reposition ions, including through a zero-cost cycle. A backward shortest-path search proposes an order and lower bounds. Lean checks the bound against every enabled block at every certified state and checks the complete selected native channel against the original normalized QASM. The channel theorem covers arbitrary input data and references, every signed history and every finite Bell service time under the existing ideal native model. The minimum is for the sum of installed block prices at the supplied service bound and fixed block barriers.

On the five-QCCD example, the original listing forces the CNOT on wires 2 and 3 into a separate block. Compiling it alongside the independent CNOT on wires 4 and 1 reduces the bound from 21.522 to 14.802 ms. The CNOT on wires 0 and 4 still follows the gate on wires 4 and 1. With the same seed-17 factory durations and readouts for each remote gate, the two programs finish at 13.108400 and 9.159494 ms. [Inspect both gate listings and run the five-QCCD machine](https://qccd.academy/distributed/designs/paired-cnot-order/)

Compiling on an installed register now searches independent gate orders by default. If a direct cover is unavailable, ordinary linking tries the existing relay lowering. Use `--commute-independent` to require direct execution, or `--source-line-order` to reproduce the literal-order baseline. In the four-QCCD example the ordinary compiler links two source chains into three instances of one parallel block. The downloaded program contains both the original and issued QASM. [Play the four-QCCD example](https://qccd.academy/distributed/designs/independent-source/)

The compiler first tries an additive cost certificate. It assigns nonnegative rational charges to source gate types, identified by operation and ordered wires. Lean checks that the sum of charges within **every** installed block fits its calibrated price. Every legal cover preserves the source gate multiset, so these charges price the same workload in every order. A physically composable cover that attains the total is globally minimal within the installed library. A failed attempt to construct such a cover falls through to the complete search, including zero-gate repositioning. The verifier accepts the original search-table certificates as well. [Additive optimality and original-channel theorem](../qccd/distributed/lean/GatePriceCover.lean)

Repeating each source chain 128 times gives 512 source gates and 256 remote CNOTs on the same four-QCCD installation. Lean accepted both a 129-state search certificate and an additive certificate with a single nonzero gate charge for the same 128 parallel blocks and 953.728 ms bound. On the three-QCCD direct parity library, a different input has 64 CNOTs on wires 0 and 1 and 64 T gates on wire 2. Two charges certify its minimum of 497.024 ms across all their interleavings. Both runs use a 5 ms Bell service bound. [Reproduce the 512-gate program](https://qccd.academy/distributed/#independent-128)

The compiled 512-gate program has two simultaneous Bell preparations at peak on each of seeds 0 through 31. Replaying the factory histories on the selected native clocks gives finish times from 776.527733 to 913.927952 ms, with a mean of 833.826617 ms. The joint Design shows seed 17 at 798.330879 ms. These are simulated elapsed times. The service-bound certificate prices the installed blocks under its stated 5 ms assumption.

```sh
python -m qccd.distributed compile-native-sequence paired-cnot-order.qasm --library relay-and-independent-cnot.zip --bell-bound-ns 5000000 --out program.zip
python -m qccd.distributed check-native-sequence program.zip --source paired-cnot-order.qasm --factory-seed 17 --design design.html --source-order-proof-out proof.zip
python -m qccd.distributed plan-native-cover relay-and-independent-cnot.zip --source paired-cnot-order.qasm --commute-independent --proof-out search.zip
python -m zipfile -e search.zip proof
python proof/replay.py PATH_TO_BUILT_QCCDCERT --execution-theorem
```

The general execution theorem proves that **every** path assembled by the legal source-issue and physical-join rules implements the original channel, even before asking whether the path minimizes time. Each gate issues only after earlier gates on its wires. A path consumes every source occurrence exactly once. The minimum-cost theorem then needs only a valid lower-bound table and a path attaining that bound. [General Lean proof](../qccd/distributed/lean/TraceCoverCorrectness.lean)

## Lock contention on the independent-link dispatcher

The four-QCCD T-junction, ring, racetrack and chain execute 24 remote gates in 12 rounds. For every signed outcome and every finite optical service duration, the native dispatcher attains the minimum completion time among schedules with the same native operations, operation durations, dependency edges, hardware exclusions and round boundaries. A competing schedule may change every resource priority and may know the service times in advance. For seed 17, both the lower bound and the simulated finish are 77.830522 ms. [Play the four-QCCD controller](https://qccd.academy/distributed/designs/parallel-rounds/)

The optional `--arbitration-splits N` checker accepts critical paths and tries both orders of a contested lock at each split. Lean checks every submitted edge, prices each path symbolically and compares the resulting lower bound to the installed native clock. For other machines or smaller search budgets, the report gives a certified lower bound and the remaining gap on the sampled execution. The all-history minimum requires a tight proof for every signed row of every used bank. Route changes, different native blocks and alternative floorplans are separate compiler choices. [Download the executable Lean proof](https://qccd.academy/distributed/parallel-rounds-proof.zip)

## Factory ports and resident placement

Distributed Computation opens with a five-QCCD GHZ experiment. Choose a six-site chain, eight-site racetrack, four-port fishbone or H-tree. Each has four loading ports and independently supports one, two, three or four factory lanes. The fishbone alternates its loading ports on opposite sides of a single transport spine. The picker shows when the data are ready on the selected machine. The four other modules, circuit, optical links, herald attempts and readouts are held fixed. Each download includes the editable machine, native instructions and Lean receipt for the displayed branch. Press Play to follow the reservoirs, factory lanes and endpoint shuttles on one clock. [Play the sixteen hardware designs](https://qccd.academy/distributed/#ghz-floorplans)

On seed 2 the H-tree's last pair is ready at 12.466 ms with one lane and 8.723 ms with two lanes. The compiled data operations finish at 15.606 and 15.718 ms respectively. Four concurrent preparations bring the H-tree's data-ready time to 12.089 ms. Factory delivery and circuit completion are separate events in the native schedule. On the four-port fishbone, the data-ready times with one through four lanes are 17.061, 17.175, 15.818 and 13.546 ms respectively. With three lanes the first and fourth output ports share one lane. [Inspect the three-lane fishbone](https://qccd.academy/distributed/designs/ghz-fishbone/)

Holding the recorded readouts and compiled instruction orders fixed, Lean compared all 16 schedules while each of the four pair service times varied independently from 0.75 to 15 ms. The four-lane chain and four-lane racetrack tied for the smallest worst delay. Each finished within 65 µs of the fastest candidate on the same four durations. The archive includes all 16 machines, the bounds and the pair durations attaining them. [Reproduce the hardware comparison](https://qccd.academy/distributed/ghz-floorplan-selection.zip)

A machine can reserve named physical outputs for its work ions through `reservedWorkPorts`. Each entry indexes the module’s ordered list of output traps. The port allocator keeps those traps free of resident data. For every finite port inventory with enough remaining seats, Lean constructs an allocation that simultaneously maximizes usable outputs and distinct preparation lanes subject to those reservations. During native synthesis the checker also compares the ion addresses, the paths through storage and the issued Bell requests across every installed feedback branch. This port optimality theorem concerns physical capacity. Circuit completion also depends on the native routes, feedback dependencies and Bell service times.

The `factory-fanout.qasm` experiment uses one racetrack and two short chains. Compare `fanout-shared.machine.json` and `fanout-independent.machine.json` in `examples/distributed`. Both machines have three hub outputs and two lanes. Changing just the reserved traps tests whether the compiler can prepare a second pair while the first CNOT is in progress. If a native instruction needs a detector result later in the proposed issue order, the scheduler can move the independent detector before that instruction and wait. It preserves the resource order, checks for cycles and reprices the resulting clock. If the wait is impossible, synthesis can try shorter blocks subject to physical continuity at their boundaries.

On a shared lane, a second request for a fresh output can already be queued while the first pair is in flight. If cooling on that output depends on the first pair and is independent of the queued request, the scheduler reserves the output for the queued pair first. This prevents a future detector result from changing the time at which the factory starts the second request. The complete native controller and the heat budget are checked after scheduling.

## Constructing a minimum-cost native block sequence

For a finite installed library and an input stream of normalized gates, Lean now constructs a lowest-cost exact cover or proves that none exists. At each join, every signed exit of the preceding block must equal the next block’s complete ion placement. Blocks may repeat. A gate-free block can change the placement between two source gates. The search handles zero-cost cycles by proving that repeating a gate-free block before the next source gate cannot improve the optimum. A closed library, where every exit matches every entry, shares one predecessor calculation at each source suffix. [Constructive search](../qccd/distributed/lean/NativeCoverSearch.lean)

The native compiler computes the search inputs from each arm’s QCCDCert execution. It replays the shuttles for the exit placements and prices the resource clock through final return. With a per-pair service bound, the price is the maximum completion across all signed arms with each service at the bound. Without a bound, the search uses the recorded services. New sequence archives preserve the search receipt and replay reconstructs the decision before simulating the selected gates. [Native inputs](../qccd/distributed/lean/NativeCoverInput.lean)

To inspect an existing Design archive, run `python -m qccd.distributed plan-native-cover fanout-independent.zip`. The racetrack example selects block index 1 with a worst completion time of 9.676 ms at the archive’s 5 ms bound. Add `--source repeated.qasm` to test a different source stream on the same installed register. Repeating that three-gate fanout twice produces no cover because the installed blocks cannot join at the required traps. A new compilation may generate different controllers for the same hardware. Use `check-native-sequence` to reverify the full physical and quantum controller.

The repeated-fanout Design parks the hub data ion at S0. Four native blocks implement the six source gates, with 4,096 signed branches. For Bell services of at most 5 ms, their worst completion time is 29.924 ms. Across factory seeds 0 through 127, the median simulated completion was 20.685 ms. In 57 histories at least one service exceeded 5 ms. Seed 2, shown in Studio, finished in 24.687 ms with a longest service of 5.307 ms. To replay another history with a statevector check, run `python -m qccd.distributed check-native-sequence fanout-repeat.zip --factory-seed 0 --design design.html`. [Design and reproduction files](https://qccd.academy/distributed/#repeat-fanout)

### Generating a controller that returns resident ions

On a fixed-entry machine, an unsuccessful native block search triggers controller generation for blocks whose exits differ from their entries. This works with the default router, minimum-move routing and both simultaneous-shuttle policies. The compiler keeps each direct controller and tries a second version that returns the residents to their loading traps. This lets a final block finish at its gate when another block does not need the register. The machine input still specifies the available resident sites and reserved factory ports.

The default return search uses QCCDCert transport legality and the endpoint itinerary solver in Lean. It first tries to insert a shortest return before a pending token while the factory ions remain parked. If that fails, it searches the whole single-ion delivery itinerary with the final token pinned to the entry traps. A failure of this second search concerns that fixed placement, token order and shuttle model. Each successful controller passes the existing signed feedback, resource-clock, quantum and thermal checks. Replaying the archive also checks every restored endpoint against its actual native instructions. [Return search and composition theorem](../qccd/distributed/lean/RegisterReturnSearch.lean)

With `minimum-moves`, the compiler minimizes the total number of single-ion moves across the closed itinerary. With `joint-shuttles` or `whole-itinerary`, it minimizes the number of legal transport packets, so compatible ions can move together. The closed search retains every delivery, reservation, pulse and readout and requires the last real token to execute at the entry placement. Lean checks both the packet boundaries in the executed native instructions and closure of the signed controllers. [Joint return search](../qccd/distributed/lean/JointRegisterReturn.lean)

On the seven-site delivery chain in `joint-shuttles.machine.json`, both open controllers leave the data ions at C3 and C4. The closed controller takes ten transport events on that module, six of which move multiple ions. All four local feedback variants return the residents to C0 and C2 and the work ion to C6. With each Bell pair ready within 5 ms, the worst block times are 7.491 ms for stage search, 7.326 ms for the open whole-itinerary search, and 7.342 ms for the closed search. The compiler closes the first round so the second can start, then selects the faster open controller for the final round. Its verified two-round bound is 14.668 ms. Searching for a return only after a failed join selects the closed controller twice and gives 14.684 ms. The new schedule finished earlier on all 128 matched factory histories. The closed-search theorem covers every fixed-entry endpoint itinerary in the joint transport model. It bounds the packet count of every admissible native itinerary that finishes at entry.

```sh
python -m qccd.distributed compile-native-sequence examples/distributed/repeat-joint-shuttles.qasm --machine examples/distributed/joint-shuttles.machine.json --repeat-unit --block-limit 8 --bell-bound-ns 5000000 --out repeat-joint-shuttles.zip
python -m qccd.distributed check-native-sequence repeat-joint-shuttles.zip --factory-seed 17 --simulate-all 64 --design design.html
```

`--simulate-all LIMIT` independently replays all signed outcomes on reference-entangled inputs using the archived service times. The simulator checks each detector probability and compares every final state with the input circuit. The two selected controllers each supply eight signed native arms, which compose into 64 executions. The optional factory seed determines the one history animated in Design. Exhaustive simulation supports the same eight-data-qubit statevector limit as single-branch replay. To regenerate the earlier two-controller library, add `--shuttle-search repair` to the compilation command.

These commands compile and replay the repeated fanout with the original S2 loading constraint.

```powershell
python -m qccd.distributed compile-native-sequence examples/distributed/fanout-repeat.qasm --machine examples/distributed/fanout-independent.machine.json --block-limit 8 --seed 2 --bell-bound-ns 5000000 --out fanout-return.zip
python -m qccd.distributed check-native-sequence fanout-return.zip --factory-seed 2 --design design.html
```

The compiler also recognizes repeating groups in the normalized gate stream, including operand addresses. When a group fits the block limit, the default search can evaluate its controller library alongside the other windows. To evaluate that implementation alone, use `--repeat-unit --block-limit 64` on the same input. For this circuit the unit contains H and two remote CNOTs. A single controller can issue both Bell requests on separate lanes. The block-cover proof still checks the complete source and all signed physical joins. [Source-window synthesis](../qccd/distributed/sequence_synthesis.py)

On the original S2-loaded racetrack, the four-block schedule has a 31.286 ms worst completion time when each Bell service takes at most 5 ms. The two-block schedule reduces it to 19.366 ms. Factory seeds 0 through 127 give median simulated times of 22.026 ms and 15.933 ms respectively. The two-block schedule finishes earlier on every paired history. In 57 histories, at least one service exceeds the timing assumption. The gallery download preserves the four individual service times, signed outcomes and both completion times per seed. [Compare and reproduce the S2 schedules](https://qccd.academy/distributed/#return-shuttles)

## Automatic initial placement

For scarce Bell supply, `optimize-pairs` minimizes the number of accepted pairs consumed by the normalized circuit. The usual timing objective can favor a different placement. In the five-wire regression with mixed factory widths, the best forecast using four pairs is 13.846 ms. A placement using five pairs finishes in 11.071 ms in the same forecast. The test enumerates every capacity-respecting assignment and simulates both selected circuits. [Pair placement and replay](#minimize-bell-demand-before-scheduling)

`compile-circuit` now accepts a machine description without `homes`. It assigns each source wire to a module before sampling heralds or readouts. A supplied placement stays fixed unless the caller selects `--optimize-placement`. Search respects data capacity, the direct optical links and the presence of a Bell slot at each remote endpoint. Idle wires still occupy data seats. The compiler ranks partial assignments by compute, factory-port and channel load, then evaluates complete candidates with the existing reservation scheduler. It includes a feasible supplied placement in that comparison. Large searches retain 64 partial assignments per level. If pruning loses every feasible completion and the baseline is unusable, a complete feasibility search distinguishes a missed embedding from an impossible topology.

The placement certificate binds the chosen qubit homes, source gates, sampled jobs and forecast jobs to the same physical resource model. Both schedules pass the existing Lean circuit checker. For any other initial placement on that hardware and any accepted timetable whose pair services take at least the stated time, Lean proves a lower bound on circuit completion. Small designs check a bound over all capacity-valid home vectors. Larger designs can use a placement-independent bound. Equality with the chosen feasible forecast certifies global optimality in the uniform-service model. A positive gap records the remaining uncertainty. The forecast assigns one mean service duration to each factory request. The paired native simulation measures the average completion time under stochastic retries. [Placement theorem](../qccd/distributed/lean/Placement.lean) · [Compiler search](../qccd/distributed/placement.py)

The four-module parallel-pairs example runs two independent remote CNOTs on two possible channel assignments. Reproduce the compile, replay and native-controller build with the following commands from the repository root.

```powershell
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/parallel-pairs.qasm qccd/site/compiled/distributed/parallel-pairs.machine.json --optimize-placement --out out/placement/selected.json
python -m qccd.distributed check-circuit out/placement/selected.json --statevector --stabilizers
python -m qccd.distributed online-circuit out/placement/selected.json --out out/placement/selected.zip
```

The supplied homes serialize the two factories on channel 0. Swapping the initial homes of q1 and q2 divides the requests between channels 0 and 1. At 3.060954 ms per pair, the chosen forecast reaches the 4.662954 ms lower bound across all legal placements and schedules. Lean checked all 64 feedback paths of each native controller. In the 128 paired native simulations, mean data-ready time fell from 7.454 ms to 5.873 ms. All 128 seeds improved, with identical pair-service durations and delivered bits per seed. Studio includes both native controllers, four shared-renderer module players per placement, and the individual trial results. [Input circuit](../qccd/site/compiled/distributed/parallel-pairs.qasm) · [Hardware](../qccd/site/compiled/distributed/parallel-pairs.machine.json) · [Lean receipt](../qccd/site/compiled/distributed/placement-proof.json)

## Lean is the acceptance authority

The distributed compiler and scheduler must have a **proved, executable acceptance path in Lean**. Use the contract of QCCDCert's `QCCD.Dynamic.verified_compilation` as the model. When the verified entry point returns a distributed target, its source meaning, operational legality and reported time must follow from that return value under the declared hardware semantics. A heuristic can propose a partition, route, or schedule. The entry point must validate the proposal before issuing the target.

| QCCDCert infrastructure | Distributed proof obligation |
|---|---|
| Local `Meaning`, `Legality` and `Time` theorems | Carry each exact local target, rules and reported timeline into the global judgment. Prove that projecting the synchronized execution onto each module yields its checked target, including live-state and placement continuity at handoff. Account for added cooling in the executed target. |
| `QCCD.Dynamic.Parallel.Event`, `run`, `run_events` and `run_exclusive` | Give optical ports, pair IDs, zones and classical channels typed resource identities. Derive footprints from protocol and hardware, preserve events and prove conflicting intervals are ordered. Reuse local broadcast and chain rules. |
| Quantum/classical branch ensembles, measurements and saved guards | Prove the accepted-pair contract and remote-CNOT lowering on arbitrary data entangled with an external reference. Prove use of the delivered bits and per-wire order, then compose the gate results over the circuit. |
| Rule elaboration and checked routing proposals | Require a fresh pair, legal routes for both halves, available destination sites, and delivered messages at the consumer's start. Bind durations to local calibrated events. Recheck at asynchronous handoffs. |

**Pair admission.** The pair-admission checker reads the two endpoint readouts from the saved run and assigns attempts their ordinals on the direct link. Its scheduler calls QCCDCert's generic resource scheduler. `schedule_sound` covers history legality, reservation-event preservation and conflict exclusion. `consume_has_fresh_pair` applies at every consumption position, including on longer histories. The demonstration uses one precedence tick per abstract event. The physical clock starts at the factory release time computed from the recorded attempts. [Lean scheduler and theorems](../qccd/distributed/lean/PairAdmission.lean)

**Routed handoff.** `Handoff.clock_sound` reuses QCCDCert's resource scheduler. Successful acceptance binds both module traces to the admitted pair, preserves every local instruction ID in order, checks the continuous port–storage–gate path, and schedules conflicting operations finish-before-start. Measurement, classical transmission and receipt acquire shared resources so that dependent pulses wait for the result. Local QCCDCert compilation checks the rail moves. Studio supplies the durations after cooling, and each endpoint export includes its original target and certificate.

**Ideal remote gate.** For either sign of a perfect Ψ pair and every pair of measurement bits, `RemoteCX.branch_operator` proves the branch operator equals one half of QCCDCert's CNOT matrix. It follows that every branch has probability 1/4 on normalized data and the operation preserves entanglement with an external reference. The Lean entry point recognizes the same protocol instructions used in this proof. The native branch checker below verifies concrete quarter-turn realizations. General refinement of an online classically controlled native program remains open. [Lean definitions and proofs](../qccd/distributed/lean/PairAdmission.lean)

The end-to-end correctness statement is conditional on successful completion. A timeout before interaction with data must preserve the live inputs. Liveness needs explicit assumptions about heralding, routing capacity and scheduler fairness. Report rates, fidelities and deadline probabilities as simulation or physical-model results. Reserve **verified distributed compilation** for the composed theorem.

## Circuit compilation and factory scheduling

`QCCD.Distributed.Circuit.compile_correct` quantifies over every accepted machine, source gate list, schedule, branch and number of spectator qubits. In start-time order, multiplying the normalized operators of the distributed execution gives exactly the source operator. This includes input data entangled with a reference. The proof embeds the signed-Bell consumer in the full QCCDCert register and uses QCCDCert's locality and time-order theorems to justify exchanges of disjoint operations. The companion theorem `Circuit.accepted` establishes source coverage, per-wire order, bilateral acceptance and exclusive resource intervals through `jobOK` and `reservations`. [Lean statements](../qccd/distributed/lean/PairAdmission.lean)

The executable accepts finite unitary circuits built from H, X, Y, Z, S, S†, T, T†, identity and oriented CNOT. A machine supplies a logical-qubit placement, per-module data and pair-slot capacities, direct links, shared optical channel IDs and three service durations. An unsupported operation or unavailable link gives a diagnostic. The source parser and conversion of herald counts to nanoseconds supply inputs to the Lean checker. A remote gate has ideal protocol semantics and a reserved service interval. The grid2x3 native profile derives branch-specific intervals from routed local gates and remote gates on modules with multiple resident data ions. Native targets also accept a separate Studio architecture and port assignment for each module. The chain/grid experiment below exercises this interface with the same source and factory draws as the two-grid experiment.

The optimizer compares parallel on-demand service, source-order prefetch and longest-remaining-path priority. For up to seven gates it searches every dependency-respecting dispatch order with earliest-free endpoint slot selection. On larger circuits it also tries up to 64 precedence-preserving promotions of remote requests. It selects by predicted makespan using the analytic mean serial factory cost, before sampling heralds. Both ends reserve memory from the first attempt through the end of consumption. Factory port and optical channel reservations end at acceptance, so another pair can be prepared during computation. [Compiler and resource calendars](../qccd/distributed/circuit.py)

| Simulated workload | Parallel on-demand mean | Chosen policy mean | Reduction |
|---|---:|---:|---:|
| Three-module GHZ, two pairs | 8.851 ms | 7.468 ms | 15.6% |
| Five modules, two links sharing a channel, three pairs | 12.866 ms | 9.489 ms | 26.2% |
| 32-module GHZ tree, four optical channels, 31 pairs | 40.984 ms | 36.154 ms | 11.8% |

These are seeds 0–31, with identical per-source-gate herald samples across policies and a 64-attempt limit. All runs completed. The study assumes independent compute and factory facilities per module, ideal stored states and a fixed 1.602 ms remote gate duration from the routed example. The separate raw-pair pipeline study uses a different factory model. The 32-module symbolic simulation checks 64 reference stabilizers over all outcomes of 62 independent protocol measurements. The small-state simulation covers non-Clifford circuits as well. [Independent replay](../qccd/distributed/circuit_replay.py)

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/ghz.qasm qccd/site/compiled/distributed/ghz.machine.json --out out/distributed/ghz.json
python -m qccd.distributed check-circuit out/distributed/ghz.json --statevector --stabilizers
```

## Running the routed two-module simulation

Open **Distributed Computation** beside **Gadgets** in the main navigation. Each design page lists the circuit and hardware, embeds the standard Studio animation, and opens the same module program in Debug. The two-module CNOT design follows the pair from its factory to both consumers. The input fixture assigns the first declared qubit to module A and the second to B. Reversing the operands reverses the protocol. Seed 1 rejects the first pair of raw inputs on target readout (0,1), accepts the second on (1,1), and consumes that pair. The checker reconstructs the accepted state and compares all four feed-forward branches to the ideal CNOT acting on data entangled with external reference qubits. It can run with standard-library Python and without a compiler installation.

```sh
python -m qccd.distributed simulate qccd/site/compiled/cx/circuit.qasm --seed 1 --out out/distributed/remote-cnot.json
python -m qccd.distributed check out/distributed/remote-cnot.json
python -m qccd.distributed certify out/distributed/remote-cnot.json
python -m qccd.distributed check out/distributed/remote-cnot.json --local-out out/distributed/consumer --flight-ns 1000
python -m qccd.distributed check-handoff out/distributed/consumer/handoff.json --endpoints out/distributed/consumer/endpoints.json
python -m qccd.distributed study --trials 100000 --seed 1
python -m qccd.distributed pipeline --seconds 60 --seed 1
python -m qccd.distributed pipeline --seconds 10 --consume-every-us 2000
python -m qccd.distributed pipeline --seconds 10 --no-consumer
```

An attempt limit of one with seed 1 exercises timeout. The `certify` command uses the pinned Lake/Lean environment of the QCCDCert artifact and returns the pair-admission theorem, scheduled starts, and fingerprints of the checker, QCCDCert and run. To compile the recorded endpoint programs with a local QCCDCert installation, append `--local-out out/distributed/consumer` to the check command. Each program includes the corrections for the sampled outcomes. Raw target code, compiler evidence, local QASM and a replayable Studio page are saved beneath the chosen directory. The site keeps a small compiled fixture for builds without Lean. Refreshing it with `python -m qccd.site.distributed` requires successful Lean admission and local compilation with the same QCCDCert fingerprint.

Many studies in the guide run QCCDCert again while the site is built. QCCDCert is private until its paper is out, so a build on a computer without it leaves those studies out, names them in its output and says so in the guide. Everything else on the site is built. [How a study is left out](../qccd/site/studies.py)

**Initial comparison.** Across seeds 0–9, 10,000 serial distillations per seed averaged 32.25% acceptance, 129.1 µs per raw pair, and 328.0 accepted pairs/s. Ten 60-second pipelined runs with immediate consumption averaged 862.3 pairs/s (between-seed standard deviation 4.2 pairs/s) and 12.81% raw-buffer starvation. The paper projects 858 pairs/s and reports 13.3% starvation. The fixture allows one completed herald to wait at the emitter behind the four-place raw buffer, uses a 50 µs exchange, and starts with empty buffers. The acceptance model includes double excitation and assumes ideal recoil and leakage handling, symmetric links, common optical phase and ideal local gates. The tests also vary the relative optical phase to exercise the loss of coherence when that assumption breaks.

The bounded pipeline study measures steady-state output. The one-CNOT circuit uses the serial factory model for its request. In each grid2x3 module, q0 holds data at T0_0h and the accepted network ion q1 starts at T0_2h. Four checked moves take q1 through storage at T0_1h to the gate. Both deliveries can overlap. The register assignments, sites and one-way latency of 1 µs are explicit demo parameters. Local cooling is priced by Studio. Extra idle time while waiting for messages is included in the clock. Its memory dephasing and heating would require an additional model. [Simulation and replay](../qccd/distributed) · [Regression tests](../tests/test_distributed.py)

For seed 1, the accepted pair reaches the two ports at 1,593.603 µs, both storage sites at 2,008.603 µs and both gate sites at 2,203.603 µs. Module B receives the control measurement at 2,684.603 µs. The return result reaches A at 3,195.603 µs and completes this branch. A second simulation executes the actual routed rotation angles, MS pulses and readouts in shared-clock order on reference-entangled data. Its sampled branch probability is 0.25 and ideal process fidelity is 1 to numerical precision. Reversing an MS angle is a regression test for a failure that route and timing checks alone cannot detect.

## What to carry over from the supplied material

| Source | Implement or reproduce | Where QCCD adds work |
|---|---|---|
| *The design and implementation of NetQStack*, §§III–IV and Fig. 2 | One QASM input, static qubit assignment, an interaction-graph partitioner (Kernighan–Lin in the prototype), remote gates expanded into local operations, and a controller that coordinates entanglement and classical messages. Use its first-come, first-served allocation as a baseline. | Its simulator uses single-zone, all-to-all QPUs and synchronized generation. Its design discusses look-ahead. Its reported simulator reschedules a failed circuit execution. In Studio, generation can retry before touching data, and each endpoint has to route and execute its half on a real floorplan. |
| NetQStack, §V, Tables I–II and Fig. 7 | Four- and twelve-qubit Grover search on one, two, and three QPUs. A second workload evolves a truncated SU(3) lattice gauge theory on a nine-site chain or a 3 × 3 grid and measures the center qubit. | Compare ideal output meaning on the same source input. Report decomposition, placement, link model, and routed overhead for each run. Table II counts teleportation **two-qubit gates**. Derive consumed Bell pairs from actual protocols. |
| Knollmann et al., *Remote entanglement need not be the bottleneck for modular trapped-ion quantum computing*, Figs. 3, 5, 8–9, Tables II–III, §§IV–V and Apps. A–C, E | Single-photon heralding, recoil correction, two raw pairs, bilateral CNOTs, local leakage checks and target readout, then delivery of the accepted control halves. Model a finite raw buffer and an active or passive optical network. Appendix E supplies encoded-workload demand for a later study. | The paper projects performance at the QPU edge. QCCD can measure from that edge to **actual consumption** and account for return traffic, competing gates, memory age and missed deadlines. |
| *Single-photon Bell-pair generation* (Studio slide deck, slides 2, 7–12) and `remote_entanglement_feature.md` (A1–A6, R1–R8) | Use the Z0–Z5 vocabulary, seeded transcripts, a four-place raw buffer per endpoint, explicit recycle paths and finite output storage. Use the deck as a guide to what the viewer needs to show. | The reservoir, return-leg alternatives, junction-load estimates, storage dephasing and proposed Pauli noise mapping are modeling choices. Version them in a named profile. Treat the slide deck and feature note as interpretations of the Knollmann paper. |

The two NetQStack PDF filenames in Downloads contain identical bytes. The above covers all three distinct PDFs and the companion note. For a hardware comparison, Main et al. demonstrated a teleported CZ between two trapped-ion modules using local operations and classical feed-forward. It is a precedent for the consumer protocol. The Knollmann factory has its own parameters and validation targets. [Main et al., *Nature*](https://www.nature.com/articles/s41586-024-08404-x)

## The interface between a circuit and a factory

| Object | Required contents and owner |
|---|---|
| Distributed machine | Named modules referencing existing QCCD architectures and physics profiles. Each exposes optical ports, storage sites, available ions, and calibrated local gates between named species. Separate records describe optical connectivity, shared switches/detectors, legal simultaneous matchings, classical latencies, and a common integer time unit with an explicit local-tick conversion. Only local rails enter an ion router. |
| Distributed program | Original QASM operation IDs and per-wire order, logical-qubit homes, local operations, remote-protocol instances, measurement bits, messages, dependencies, and output-bit order. A pair request names endpoints, Bell-state convention, required quality under the selected model, and intended consumer. A new protocol supplies its own resource requirements and semantic contract. |
| Factory and inventory | One pair ID owns exactly two named endpoint ions. Record raw parents, link and optical routing configuration, detector signs, timestamps, Bell basis/frame, state, and quality model. Each endpoint has a local physical location. Reserve both halves atomically, then consume the pair once. Retire measured, rejected or expired resources and route reusable ions back. |
| Run bundle | The source, machine and model versions, placement, distributed program, per-module local programs and evidence, timed event transcript, and cross-module certificate. Record optical outcomes, readouts and message arrivals explicitly. Include the seed for reproducing a sample and content hashes for replay. The checker reads the transcript without invoking the scheduler or sampling randomness. |

A factory continually attempts production while it has compatible demand or free stock capacity, available ions, and usable output space. Give each endpoint pair a configurable target inventory. A successful acceptance creates inventory at the factory exit. Delivery to storage or a computation zone still requires two local routes. The consumer reserves transport, gate and readout capacity, then releases or resets its spent network ions. A virtual peer is useful for a component demonstration. Every distributed circuit run requires physical traces for all participating modules.

### How a single source CNOT runs

1. Assign control `c` to A and target `t` to B. Emit a request for one A–B Bell pair. Gates on independent data may proceed. The factory can start before the source CNOT becomes ready.
2. In the Knollmann profile each herald occupies a network ion at each end of the same configured optical path. Record the joint click and sign, correct recoil, and move the two raw halves into their respective local buffers. Repeat to obtain a second raw pair in the same phase configuration. Apply the bilateral CNOT and check both endpoints. Acceptance requires successful leakage checks and target results (1,1) in the paper's convention. A failed attempt retires its raw inputs, returns the ions, and leaves the data untouched.
3. Route the surviving network ions `a` and `b` to storage or directly to local gates. Record any correction needed to interpret the heralded Ψ-state and its sign as the protocol's Φ+ resource. Require an available gate calibration for each data/network-ion combination. If either endpoint lacks one, report the missing capability at compilation.
4. For a Φ+ resource, A applies CNOT(`c`,`a`), measures `a` in Z and sends its bit to B. B applies the indicated X to `b`, applies CNOT(`b`,`t`), measures `b` in X and sends its bit to A. A applies the indicated Z to `c`. Physical corrections are the simplest first implementation. A later frame-tracking optimization must discharge each pending correction at a compatible gate or output readout. Both data ions keep their logical homes.
5. A successful execution cites all these events as the realization of the original CNOT. A retry limit reached before consumption returns a typed incomplete result and the live state. Once the consumer has touched data, the runtime may resume only from a defined protocol state. Repeating the source gate from the beginning would change the computation.

## Compilation and scheduling

**Start with a fixed placement.** Parse the existing supported QASM subset and reuse its gate decomposition and dependency order. Check local data, communication, buffer and ancillary capacity before accepting a mapping. Lower local gates as today. Start the remote protocol library with CNOT and derive CZ using local basis changes. Use a direct optical connection in the first release. A missing link or unsupported source operation produces a diagnostic naming the source gate. Later add a checked swapping protocol for multi-hop connectivity and state teleportation with an explicit logical-home update.

**Then make placement automatic.** Build a weighted qubit interaction graph and implement a deterministic capacity-constrained KL-style baseline, with the placement override retained for comparison. Price candidate cuts with per-link pair supply, memory and calibrated local service costs. Compare predicted and realized makespan on the same circuit and machine. A minimum cut can still send all traffic to one congested detector or one gate zone. Preserve the source's order on each qubit and on classical dependencies, including when a different gate order would reduce traffic.

**Compile a policy and realize a finite execution.** Reserve the same local resources for factory work, storage transport and user gates. Schedule intervals on a common clock against the actual local target durations, including added cooling, aligned bilateral operations, and classical flight and processing times. Feed local conflicts back to the controller to move or retry reservations. Start with on-demand service and deterministic tie-breaking. Add bounded look-ahead to prefill storage for upcoming cuts, then compare against on-demand on identical offered workloads. Apply backpressure at both ends. Include a finite attempt/time budget, fairness between competing links, and explicit expired, timed-out and unschedulable outcomes. Report makespan percentiles and timeout fraction across runs.

Keep the checker and the scheduler independent. For large Clifford workloads, stream ordered events and retain live pairs, per-resource reservations, and small per-protocol witnesses. Summarize repeated factory cycles for display while retaining auditable event ranges. This makes scaling depend on schedule size and live inventory. Exhaustive state-vector simulations belong to small reference cases.

## How this fits the existing compiler and verifier

| Existing entry point | Proposed change and acceptance condition |
|---|---|
| Site compilation through `qccd.cert.driver.compile_for_machine`, backed by QCCDCert | Build one distributed front end above the local backend. Supply ordinary local circuit fragments with named live-in/out ions, placements, classical bits, and times at protocol boundaries. Prototype this seam first. Where the current API assumes fresh initialization, add a checked continuation interface or compile one continuous module program with explicit boundary obligations. A fragment boundary must preserve live quantum state, placement, pending corrections, and reservations, including when a local data qubit is entangled with an external reference. [Local driver](../qccd/cert/driver.py) · [Compilation stages](../qccd/cert/compile.py) |
| QCCDCert target and Studio TSIR replay | Bind every distributed event to actual local target spans and local replay records. Retain target-level latches, guards, and timestamps. The TSIR adapter renders some idle/latch events as barriers, which cannot establish message delivery or branching. Account for post-compiler cooling when rebuilding global timing. Keep the existing OCaml/Lean `qcheck` route available as a local cross-check on its supported programs. [Target projection](../qccd/cert/tsir.py) · [Site extensions and proof scope](../qccd/cert/extensions.py) · [Existing checker](../Compiler/README.md) |
| Studio hardware verification and rules | Run ordinary checks for the combined factory-and-data schedule on each module. Extend the independent global checker with pair lineage, ownership, quality eligibility, optical exclusion, both-end acceptance, message causality, deadline and resource checks. Factory optical or shelving operations outside today's local instruction set need named device capabilities, durations, preconditions, and replay semantics. An event label alone supplies no evidence. [Hardware replay](../qccd/verify/__init__.py) · [TSIR](../qccd/ir/tsir.py) |
| Gadget semantics and formal verification | Reuse the repository's reference-entangled-input and all-measurement-branches test pattern for teleportation. Add the ideal, postselected distillation contract for the stated raw-state family and phase assumptions. Use an independent small density-matrix reference for rejection, leakage and noise. Then formalize composition: accepted local executions plus accepted pair/message history and branch-correct remote templates implement the original circuit on successful completion, under declared physical assumptions. [Existing gate contract tests and numeric tolerance](../qccd/gadget/logic/contract.py) |

Each report should answer four questions independently. **Local legality:** did every occupied site, route, pulse and cooling step pass its applicable checks? **Distributed legality:** was every remote resource available and used at the right time? **Circuit meaning:** which ideal protocol identities and source-gate compositions were proved, checked on all small branches, or tested numerically? **Modeled performance:** which timing, fidelity and completion estimates follow from the chosen parameters and samples? The current local theorem covers its own input and target model. The global composition theorem, factory primitives and photonic model are new obligations.

## Demonstrations and release gates

| Order | Demo on the website | Evidence required to ship |
|---|---|---|
| 1 | **Where a Bell pair comes from.** One six-zone channel per endpoint, first in the reference timing model, then with actual return rails. Select a herald, rejection or delivery and follow both ions. | Under the paper profile, check roughly 130 µs per raw herald, 0.322 acceptance per distillation, 359/325/300 µs pipeline blocks, and four-ion-buffer production near 858 pairs/s per channel with 13.3% skipped ticks. Compare serial (327/s) and infinite-buffer (896/s) controls using multiple seeds, warm-up, and reported uncertainty. Distinguish the projected ~99.96% edge fidelity from the modeled fidelity at consumption. Rerun with one vs. two return legs and per-channel returns under fixed geometry/timing assumptions. Report junction load, starvation and delivered rate. |
| 2 | **One remote CNOT.** Two real modules, one stored pair and a failed attempt before success. Run the same CNOT with local input states that include entanglement with a reference. | All detector signs and reachable correction branches implement CNOT under the ideal contract. Reject altered traces that reuse a pair, mix incompatible raw parents, accept on one side only, drive an ion over an optical link, omit a return, read a bit before arrival, or apply the wrong-sign correction. Exhaustion produces no completed gate. |
| 3 | **Distribute a circuit.** Compile GHZ from QASM across two and three modules. Provide pinned and automatically chosen assignments. On four modules request A–B and C–D concurrently to expose active/passive optical contention. | Recover GHZ stabilizers including global X parity, preserve source order and output register mapping, and match a single-QCCD ideal reference. Show remote-gate count, successful pair consumption, stalls and actual overlap. An overlapping use of a shared detector must fail its check. |
| 4 | **NetQStack Grover.** Start with four qubits, marked state 1011, three iterations, on one, two and three QCCDs. Repeat for twelve qubits and 50 iterations after the small case passes. | Evaluate the one-marked-item formula `sin²((2k+1) asin(1/√N))` directly. It gives 0.961319 and 0.999945 for these inputs. Table I lists 0.962 and 0.999. Compare the small full-output distribution as well. Publish decomposition, pair consumption, noise assumptions, trial counts and intervals. A histogram is an algorithm regression check. Label independent implementation vs. exact artifact reproduction according to available inputs. The artifact URL in the draft returned 404 during planning. |
| 5 | **Large distributed workload.** First run a family of Clifford circuits with known stabilizers and growing module count. Then distribute an existing QCCD syndrome-extraction round with a declared cut and physical pair demand. Add the paper's nine-site Trotter workload as a non-Clifford comparison when its Hamiltonian, ordering and observable are fixed. | Report verification time, peak memory, schedule size, achieved pairs/s, age at use, timeout rate and bottleneck per module/link. For the syndrome round, verify the measured operators and order against its single-module reference. Compare demand per round with observed factory supply under a named deadline. Encoded remote gates require separate fault-propagation, decoding and logical-error evidence before claiming fault tolerance. |

**Two checks on the companion spec matter for these demos.** At 858 pairs/s offered and one consumption every 2 ms (500/s), an unthrottled output queue initially gains about 358 pairs/s. A finite store fills, then production must block or an explicit expiry policy removes stock. Check bounded occupancy, backpressure, and conservation over a run, including initial and remaining inventory. Likewise, junction loads above one in the four-channel estimate are *offered demand*. Measure realized load from reserved intervals and report the shortfall. These two cases make good visible tests because they distinguish a functioning scheduler from an animation that plays the nominal rate.

### Four-qubit Grover comparison

The independent four-qubit implementation marks 1011, uses one clean scratch qubit and performs three iterations. Each controlled phase uses a compute/uncompute pair of Toffolis on the scratch qubit and a third Toffoli between Hadamards on the phase target. The distributed compiler sees 340 gates from the Clifford+T set. The ideal statevector reproduced all 16 probabilities on one, two and three modules, returned the scratch qubit to zero, and passed a separate entangled-reference comparison on each sampled branch. The marked outcome has probability 63001/65536. Each other outcome has probability 169/65536. [Source circuit](../qccd/site/compiled/distributed/grover4.qasm)

The five data seats are distributed as 5, 3+2 or 2+2+1. Each module has one factory slot and each direct link has its own optical channel. Automatic placement consumed 0, 24 and 72 pairs respectively. Seed 1 completed in 61.720, 138.012 and 335.458 ms in the logical service model. Lean certified all three seed 1 schedules. Across seeds 0–31, mean completion times were 61.720, 136.968 and 330.161 ms. The simulator checked the full output distribution on all 96 runs. Lean also admitted each of those 96 schedules and reproduced every reported makespan. The site publishes the seed 1 certificates and the per-seed output distributions and timings. The two multi-module results show the communication cost of dividing a fixed number of resident seats. The twelve-qubit reproduction remains open. The website exports the machine, run, certificate and full output distribution for each design. [Logical schedule certificates](../qccd/site/compiled/distributed/grover4-certificates.json)

The native scheduler maintains a set of instructions whose prerequisites have completed. Issuing a command updates its immediate successors. The ready instructions are ranked again against the current resource reservations. On the three-module Grover graph with 4,777 events, a five-run timing comparison on the development machine reduced median dispatch time from 2.53 s to 0.031 s for sampled durations and from 2.70 s to 0.039 s for forecast durations. Both comparisons produced identical commands, start times and resource assignments. These measurements cover Python dispatch only.

The same seed 1 circuits also run on the native grid2x3 modules. QCCDCert generated the local programs and the route-aware clock finished at 71.420, 169.405 and 370.053 ms for one, two and three modules respectively. On two modules, on-demand pair preparation took 173.095 ms, early preparation took 172.000 ms and the route-aware policy took 169.405 ms. On three modules the corresponding times were 378.585, 373.128 and 370.053 ms. All three policies used the same seed and data placement for each comparison. Studio rechecked the thermal budget at the routed timestamps. Numerical pulse replay against reference-entangled inputs agreed with the source operation to within 10⁻¹⁰ on these three sampled branches. The two-module player follows 48 network measurements. The three-module branch has 144. Each download contains the native programs, clock receipts and an endpoint semantics receipt.

Lean parses the original circuit with QCCDCert, checks the scheduled gates against it, and rebuilds each module's QASM from the admitted jobs, including the herald sign, measurement corrections and slot resets. It replays every raw instruction against the declared device and rules and compares the selected operations exactly, including the symbolic angles for T and T†. The one-, two- and three-module archives contain 1,236, 1,686 and 2,613 projected instructions. Every endpoint uses individually addressed operations, so the endpoint theorem also applies to inputs entangled with any number of reference ions. On one module it covers the original Grover circuit directly. For distributed runs, the shared-register circuit theorem below composes factory insertion, communication, measurement and reset through the original Clifford+T source. [Lean endpoint semantics](../qccd/distributed/lean/EndpointSemantics.lean)

With the two-module schedule and ZIP from Studio in the current directory, run `python -m qccd.distributed check-endpoints grover4-2.run.json grover4-2-native.zip --statevector` to recheck the proof and replay the segments on one reference-entangled register, or `python -m qccd.distributed native-circuit grover4-2.run.json --targets grover4-2-native.zip --out out/grover-replay` to replay the native scheduling comparison.

Lean now reconstructs the positions of pair arrival, local readout, incoming feedback and physical slot return on each endpoint lane. It replays the archived clock against its predecessor and lock release times, checks the job of each native quantum effect against the QCCDCert source origin, and requires dependent operations to follow their pair and feedback. A slot must hold the right live pair at readout and can return only after its physical reset. The two- and three-module Grover schedules contain 192 and 576 endpoint interactions. Bell-pair arrivals fall inside 18 and 36 normalized instructions respectively. In these two route-aware schedules every cut strictly inside a pulse word came from a factory delivery. Repeating the two-module check for on-demand, early preparation and route-aware preparation found 6, 18 and 18 interrupted normalized instructions respectively. The joint replay of each policy reproduced the same source operation to within 10⁻¹⁰. Each public endpoint receipt records the event order, branch value, addressed slot, segment lengths and program. [Endpoint clock checker](../qccd/distributed/lean/EndpointClock.lean)

For every checked scalar-addressed program, `hardware_at_cuts` permits arbitrary external actions on the complete joint register and arbitrary external memory after any native instruction. `hardware_source_at_cuts` replaces complete words by their source instruction and preserves exact selected pulses for interrupted words, provided the two programs expose the same pulse offsets and event labels. Lean checks that equality on the exported clocks. A joint statevector replay joins both halves at each factory injection, delivers each observed bit, checks that returned work ions are clean and compares the final reference-entangled state with the source circuit. For seed 1 the two distributed Grover branches have 48 and 144 readouts and their conditional probabilities agree with 2⁻⁴⁸ and 2⁻¹⁴⁴. [Segment replay](../qccd/distributed/boundary_replay.py)

The same checker accepted the 32-module GHZ archive with 31 Bell pairs, 248 endpoint interactions and 14 interrupted normalized instructions. It checks the pulse words and boundary positions without allocating a 32-qubit statevector. The existing independent stabilizer simulation checks all 64 data/reference stabilizers. Run `python -m qccd.distributed check-endpoints ghz32.json ghz32-clock.zip` to recheck the complete clock and endpoint proof from the Studio download. [32-module archive](../qccd/site/compiled/distributed/ghz32-clock.zip)

The remaining network theorem must place every module's local coordinates in one global register, justify the interleaving of independent module operations, and identify the connected mixed-state factory and feedback instruments with the logical remote-CNOT channel, including success and timeout probabilities.

A separate two-module regression places T before a remote CNOT and T† after it, entangles both logical inputs with references, and recompiles for each of the four feedback outcomes under each accepted Bell sign. All eight routed pulse simulations matched the source with process fidelity within 10⁻¹⁰ of one. For each sign the four conditional probabilities were each 1/4. The endpoint checker also rejected a pulse axis perturbed by 10⁻²⁰ radians even when the device supplied a matching calibration. [Native regressions](../tests/test_distributed_native.py)

## Website and first implementation slice

Add **Distributed Computation** to site navigation with entries for the demos above. Generate every playable example through `qccd.viz.render.render_html`. Extend the shared template with an optional distributed-machine/trace argument for module grouping, optical links, pair IDs and synchronized time. Keep the existing transport bar, stage, rule results and Hardware / Gates / Both views. Compose the existing local source maps with the distributed witnesses so selecting a source gate highlights both modules and selecting a retry explains the demand or stock policy behind it. Background production can have a factory origin before any particular gate reserves its pair. Pass `source=` explicitly, with `None` only for a genuinely circuit-free factory demonstration. Rebuild stamped pages after a template change and run the one-template and board-engine tests. [Rendering rules](../CLAUDE.md) · [Source-map builder](../qccd/ir/source_map.py) · [Shared renderer](../qccd/viz/render.py)

## Continuous native execution

### Compiling one circuit onto different endpoint layouts

A machine can supply an `endpoints` array in module order. Each entry names a Studio architecture or embeds its architecture JSON. It supplies ordered factory `ports`, a `storage` trap and a `gate` trap. Slot zero uses the first port. A data-only module can supply an empty port list and omit storage. Optional `residentSites` sets the initial data placement order. Each used slot requires its own physical port. Automatic placement accounts for the data seats a remote call needs to leave free. For each placement the scheduler keeps as many output ports available as the initial data seats permit. It can skip an occupied port or reuse one free port across successive calls. The native clock requires the previous ion to return and reset before the next factory starts on that port. A local-only circuit can use an otherwise idle output port as a data seat when the layout permits it. The compiler routes using the local architecture and reserves each occupied port during production. The scheduler prices the resulting local transport, cooling, gate and readout instructions on a shared clock. [Example machine](../qccd/site/compiled/distributed/chain-grid.machine.json)

The same T/CNOT/T† circuit ran with a four-trap chain as its control module and a junction grid as its target. The control module’s communication ion travels from C2 through C1 to C0 and returns for reset. With identical source, seed, accepted heralds and readouts, the mixed machine delivered its data 0.220 ms earlier for each of the four feedback records. The reference-entangled pulse simulation gave probability ¼ and unit process fidelity to numerical precision on each branch. For outcome 11, the control module spent 0.620 ms on transport on the grid and 0.180 ms on the chain, including the return trip. Both modules passed Studio’s thermal replay at their scheduled times. These times are simulated for the declared layouts and calibration.

On explicit layouts, certification re-elaborates the device rules with QCCDCert and checks both the physical routing and the source operation against the same witness. The Lean route checker verifies both network ions visit their storage and gate sites, reserve the traversed sites and return to their original ports. It also checks factory port reservations. The channel theorem covers the four feedback records conditional on this accepted factory history. [Lean route checker](../qccd/distributed/lean/LayoutNetwork.lean) · [Complete experiment](../qccd/site/compiled/distributed/chain-grid.zip)

To reproduce from the repository root:

```console
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/t-link.qasm qccd/site/compiled/distributed/chain-grid.machine.json --out run.json
python -m qccd.distributed native-circuit run.json --all-readouts --out out/chain-grid
python -m qccd.distributed check-readouts out/chain-grid/native-readouts.zip
```

### Routing through intermediate QCCD modules

The compiler also checks whether the source interactions can fit on disconnected hardware.
For a fixed placement it can identify a source CNOT whose homes lie in different optical
regions. With automatic placement, every connected group of interacting wires needs seats
in a single region. Several groups can share a region. The compiler checks their capacities
together, including isolated wires. Local gates can run on a module with zero optical ports.
An intermediate relay needs a resident seat and an available output slot.

Lean reopens the original QASM with QCCDCert and checks every declared optical link against
the proposed region boundary. It independently checks group connectivity, register coverage
and whole-group packing. As a shortcut, a group of size `s` consumes at least
`floor(s/k)` units within its chosen region, whereas a region of capacity `c` supplies
`floor(c/k)`. For example, 24 interacting pairs cannot fit on 16 disconnected three-seat
modules despite having 48 seats. Exact packing covers obstructions that this arithmetic
bound misses. An accepted cut rules out every lowering by the four-sweep relay compiler,
including attempts that append relay residents. The theorem concerns gate-by-gate execution
with static data homes. A machine that passes the regional test still needs the usual port,
route, gate, thermal and scheduling checks.
[Placement and cut proofs](../qccd/distributed/lean/OpticalCut.lean) ·
[Binding to QCCDCert relay compilation](../qccd/distributed/lean/OpticalCutBinding.lean)

The four-QCCD feedback machine has two regions with two resident seats each. Its two
independent CNOTs can run in these separate regions. A four-qubit GHZ chain needs all four
wires in one region. The following commands save and independently replay the obstruction
for every placement. Compilation returns failure and writes the requested cut certificate.

```console
python -m qccd.distributed compile-circuit examples/distributed/network-ghz4.qasm examples/distributed/feedback-parallel.machine.json --route-indirect --optimize-placement --explain-infeasible ghz.cut.json --out ghz.run.json
python -m qccd.distributed check-circuit ghz.cut.json
```

To test a hardware repair, add `{"a":1,"b":2,"channel":2}` to the machine's `links` array.
The new link joins the docked ring to the racetrack. Recompile with the same QASM and run
`python -m qccd.distributed check-circuit ghz.run.json --statevector --stabilizers`.

In the published seed-2 replay, preparation begins at 0.300 ms on the T-junction–ring
and racetrack–chain links in parallel. The ring and racetrack then prepare the middle
pair from 3.130 to 7.923 ms. All four modules and their factories share a playhead.
Click a factory ion during one of these intervals to inspect its partner and detector
history. Circuit-level simulations with seeds 0–31 gave a minimum reference-entangled
process fidelity of 0.9999999999999993. The replay of the seed-2 native readout
branch gave 0.9999999999999991 with its six recorded measurement bits. The download
contains both machine descriptions, the original circuit, both
infeasibility certificates and the repaired machine's native programs and clock.
[Joint Design](https://qccd.academy/distributed/designs/ghz-link-repair/) ·
[Reproduction files](https://qccd.academy/distributed/ghz-link-repair.zip)

### Certified placement before scheduling

`assess-relays` reads the unitary circuit through QCCDCert's OpenQASM frontend, including
register expansion, user-defined gates and local rotations with exact angles. It assesses
gate-by-gate CNOT relay routing using the declared resident capacities and optical
ports. With fixed homes it checks each interacting pair against a forest of enabled links.
With free homes it groups interacting wires, packs whole groups into connected regions,
and assigns individual module seats. The fast best-fit pass can backtrack when a greedy
choice strands a later group. The compiler also tries this placement when its cost-ranked
layouts fail, before searching assignments wire by wire.

The optical assessment uses module capacities and installed slot counts. For a declared endpoint floorplan, compilation also checks which ports have directed shuttle paths through storage to the gate and back. A cut inside one QCCD can therefore prevent a delivery even when its optical link reaches the neighboring module.

```console
python -m qccd.distributed assess-relays circuit.qasm machine.json --optimize-placement --out placement.json
python -m qccd.distributed check-circuit placement.json
python -m qccd.distributed compile-circuit circuit.qasm machine.json --relay-placement placement.json --out run.json
```

An assessment succeeds with either a routable placement or a certified obstruction.
On a routable result, the final command rechecks the certificate and binds its homes to
the exact circuit and machine. Native compilation still requires a supported instruction
set, workable physical routes, a legal schedule and successful factory outcomes.
The reported relay pool supplies at most one extra resident per empty optical module.
The router allocates only the residents it actually uses.
`assess-relays --optimize-placement` searches for a feasible assignment.
`compile-circuit --optimize-placement` scores candidate homes by predicted execution time.
Passing `--relay-placement` fixes the homes for a reproducible timing comparison.

Lean proves a necessary and sufficient condition for **every valid logical relay machine
and every bounded normalized unitary circuit**. A legal exact relay program exists at
some placement precisely when the interacting components can be packed into the available
seats of optical components. The lowering preserves QCCDCert's density map for arbitrary
inputs, arbitrary initial relay states and external reference systems. Lean checks that
the proposed components partition the original wires, contain every CNOT, and match real
optical connectivity. Native timing, noise, routing within a trap and factory availability
have separate verification obligations.
[Fixed-home synthesis](../qccd/distributed/lean/OpticalSynthesis.lean) ·
[Free-placement equivalence](../qccd/distributed/lean/RegionalPlacement.lean) ·
[Certificate checker](../qccd/distributed/lean/OpticalPlacement.lean)

The regression enumerates 13,824 combinations of three-module topologies, resident
capacities, port availability and three-wire interaction graphs. It compares the placement
decision with an independent enumeration of all homes and checks every returned home
assignment. On 454 feasible cases it runs the non-Clifford circuit at those homes and
compares its reference-entangled output to the source. A separate packing regression uses
groups of six, five, two and two wires on disconnected seven- and eight-seat modules.
Putting the largest group on the seven-seat module blocks the last pair. The successful
placement puts six plus two on the eight-seat module and five plus two on the other.
The large placement regression checks a 512-qubit `H, T, CX` circuit on 128 disconnected
four-QCCD islands. It verifies the placement theorem and occupancy of every module, then
simulates 256 Bell deliveries and the recorded remote-gate corrections. The logical
`check-circuit --statevector` replay factors the reference-entangled state across connected
components of the **union** of source gates and executed gates. Source groups that share
a relay are simulated together. Each factor supports up to eight wires, including relay
wires. The product of the component fidelities gives the full conditional process fidelity.
At seed 2 the logical scheduler overlaps all 256 preparations, records 815 factory
attempts and finishes at 19.653844 ms. Peak simultaneous remote CNOTs are 133.
The reference-entangled process fidelity was 0.9999999999998863.
Reproduce the placement and simulation with
`python -m pytest -q tests/test_distributed_optical_cut.py -k large_disconnected`.
[Simulation and certificate regressions](../tests/test_distributed_optical_cut.py)

Set `"routing": "bridge"` on the machine or pass `--route-indirect` to `compile-circuit`. This circuit-level extension composes the existing neighboring remote-gate protocol. The input remains a single unitary circuit. The compiler finds a shortest usable optical path for each CNOT and uses assigned optical-channel and endpoint-factory load to break ties. On a path of two links it emits the four neighboring CNOTs AB, BC, AB, BC. For a path of d ≥ 2 links, four sweeps use 4d − 4 neighboring CNOTs. Each consumes one accepted pair through the existing factory, transport, classical feedback and reset protocol. Local source operations retain their order. Intermediate modules can supply an occupied data ion in an arbitrary state or a spare data seat and a separate factory port. The compiler allocates spare relay ions only on paths it selects.

When homes are unspecified, the compiler scores small placements using the existing factory and gate timing model. On larger designs it first tries compact, spread and interaction-aware placements. If all fail, it searches capacity-respecting placements and prunes assignments that would split a connected source component between disconnected optical components. The run retains its selected homes and forecast. This checks feasibility in the logical relay model. Native routing and thermal admission are checked separately. A timed-out attempt records both the original gate index and its failed neighboring operation.

Lean proves the four-sweep construction correct for every finite simple path and every initial relay bit assignment. It also proves the exact gate count and that each gate uses an adjacent pair on that path. The circuit checker reconstructs each wire path from the emitted instructions, matches the complete gate sequence, and checks its hops against the declared wire homes, links and available ports. The path receipt records the wire IDs in order. [Path synthesis and adjacency theorems](../qccd/distributed/lean/BridgePath.lean) · [Three-module path receipt](../qccd/site/compiled/distributed/bridge-path.json)

For every valid graph of neighboring wires and every finite normalized source circuit, Lean proves that a legal logical lowering with exactly the source's QCCDCert density-matrix semantics exists whenever every CNOT has distinct, in-range, reachable operands. The proof removes cycles from connecting walks, constructs the gates for each interaction, and composes their quantum actions for arbitrary input densities, local angles and reference systems. The compiler checks that the actual machine and source meet this theorem's hypotheses and independently certifies the actual lowered program. This criterion assumes a fixed set of available relay wires. Native timing, cooling, port ownership and successful pair production have separate obligations on each scheduled execution. [Universal quantum synthesis theorem](../qccd/distributed/lean/BridgeConnectivity.lean)

Lean parses both the original and lowered QASM with QCCDCert. It computes which input bits contribute to each output bit of every CNOT segment and requires equality for every wire, including relays. The proof lifts this equality to the full density matrix, including phases and external reference systems. The native checker instantiates the result with the actual QCCDCert program and clock. A complete feedback sweep sums the retargeted native programs against the original input. A sampled branch retains its conditional probability. [Routing equivalence](../qccd/distributed/lean/Bridge.lean) · [Native and batch composition](../qccd/distributed/lean/BridgeNative.lean)

The `parallel-relays` design has two independent source CNOTs. Both have two-link implementations. The fixed shortest-path tie breaker sends both through module 4. The load-aware policy routes the second through module 5 so that the two chains of distillations can overlap. Both policies consumed eight pairs. Across 64 paired histories, the logical service model gave mean completion times of 37.560 and 21.358 ms respectively. On seed 0, the native data-ready times were 40.327891 and 29.030765 ms. The shared-relay baseline serialized all eight factory jobs. The load-aware native clock had two factories active simultaneously for 5.150704 ms. The public archives include the clocks, QCCDCert executions and proofs. Select the baseline with `--relay-policy shortest`. [Source](../qccd/site/compiled/distributed/parallel-relays.qasm) · [Machine](../qccd/site/compiled/distributed/parallel-relays.machine.json) · [Baseline](../qccd/site/compiled/distributed/parallel-relays-shortest.zip) · [Load-aware](../qccd/site/compiled/distributed/parallel-relays-load-aware.zip)

The three-module demo places a non-Clifford gate on the middle data ion and routes a CNOT from module 0 to module 2. On seed 1, four accepted neighboring pairs gave eight physical ion round trips and eight data-protocol readouts. The data finished at 19.405943 ms and the last ion returned at 19.514943 ms. The observed branch has conditional probability 1/256. These are simulated times on the declared chain/grid/chain machine. [Original QASM](../qccd/site/compiled/distributed/bridge.qasm) · [Hardware](../qccd/site/compiled/distributed/bridge.machine.json) · [Replay archive](../qccd/site/compiled/distributed/bridge.zip)

For the same herald history, the native batch verifier checked all 256 feedback records using 24 distinct compiled module targets. Each record completed eight ion round trips. Lean proves that the sum of their output densities equals the original circuit output on arbitrary data and references with clean factory work ions. Independent reference-entangled pulse simulation gave total probability 1.000000000000004 and minimum process fidelity 0.9999999999999991. Data completion across feedback records ranged from 19.360943 to 19.420943 ms. [Replay all 256 records](../qccd/site/compiled/distributed/bridge-readouts.zip)

```console
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/bridge.qasm qccd/site/compiled/distributed/bridge.machine.json --out bridge.run.json
python -m qccd.distributed check-endpoints bridge.run.json qccd/site/compiled/distributed/bridge.zip --statevector
python -m qccd.distributed check-readouts qccd/site/compiled/distributed/bridge-readouts.zip
```

The grid2x3 native profile places resident data ions in source-register order. Each active network slot receives a distinct work ion after the local data register. The initial placement uses one of seven distinct trap sites per resident or active work ion, with up to two network ports. Each accepted half travels through storage to its assigned gate site, then returns to its port for reset after measurement. The local compiler can park a spectator ion to clear the gate site. The QCCDCert proposal covers the entire local program, including both interactions on the middle module of GHZ. Studio replays its continuous placement, cooling and timed instructions. The shared clock also reserves the occupied sites during factory production and broadcast cooling. A reused slot waits for the actual return and reset.

The native scheduler uses measured instruction costs and a configurable classical flight time. Its route-aware policy can prepare a network-only rotation before an unrelated data dependency resolves. It searches precedence-preserving changes to factory issue order using the expected serial generation cost. The schedules below specialize classical corrections to the declared readouts. They provide individual branch baselines for evaluating the online controller.

| Seed 1 three-module GHZ | Data ready | Data ready and all ions returned |
|---|---:|---:|
| Uniform 1.602 ms remote service estimate | 9.308 ms | Outside this model |
| Continuous native, on demand | 9.993 ms | 10.337 ms |
| Continuous native, prefetch | 9.541 ms | 9.885 ms |
| Continuous native, route-aware search | 9.541 ms | 9.885 ms |

Across seeds 0–15, the corresponding native mean data-ready times were 8.387, 7.928 and 7.928 ms. Seed 1 spends 300 µs on initial broadcast cooling before the first distillation. Its second preparation runs during part of the first CNOT, with cooling and factory use serialized where they occupy the same site. The clocks assume ideal storage and internal-state preservation during waits, cooling and transport. Factory generation uses the serial attempt model rather than a native simulation of every optical pulse.

The clock theorem uses QCCDCert resource exclusion and checks every parent reference in the instruction, message, factory and recycling graph. For quarter-turn native programs the second Lean checker computes all source and native columns in Gaussian integers. It tests proportionality with a single nonzero ratio across every input column and every output row, including the recycled network qubits. Per-primitive normalization and global phase cancel in this branch comparison. The test accepts exactly encoded quarter turns without rounding a nearby angle into the model. The translation from exported TSIR to this interpreter and the physical realization of its primitives remain trust boundaries. [Clock theorem](../qccd/distributed/lean/NativeClock.lean) · [Exact branch theorem](../qccd/distributed/lean/NativeColumns.lean)

For seed 1's fixed herald histories, all 16 readout combinations compiled into continuous programs, reusing eight distinct module targets across the branches. Each branch passed the Lean clock and exact eight-column, 128-row operator checks. The website provides the local players, all targets, both batch checker inputs and receipts. The numerical replay independently checks the pulses on reference-entangled data. The native profile and exact checker report their supported geometry, gate and width boundaries; the general logical theorem continues to apply to its full circuit model.

```sh
python -m qccd.distributed native-circuit out/distributed/ghz.json --out out/distributed/native-ghz --all-readouts
```

### Bounded factory retries and the successful native channel

`compile-heralds` takes a completed distributed source run, keeps its placement and scheduling policy, and prepares a bank of native continuations. For each requested pair it covers the attempt on which acceptance first occurs and both possible accepted signs. For each resulting history it compiles every consumer feedback outcome. QCCDCert checks the shared-register program on the resulting physical clock. Studio replays its transport and thermal constraints on declared endpoint layouts. An archive contains the unique native module programs and the inputs needed to reconstruct each schedule.

For independent fresh attempts with common optical phase, the bilateral projection gives per-attempt acceptance probability `p = good_control × good_target / 2`. Each accepted sign has mass `p/2`. Tracing out the discarded work pairs after rejection leaves the spectator state multiplied by `1−p`, including when the data are entangled with references. The successful native output for a bank with `r` pair requests and at most `L` attempts each is the original circuit output multiplied by `[1−(1−p)^L]^r`. The probability that some request exhausts its attempts is the complement. The proof permits a different native continuation at every count/sign leaf. [Discarded work and signed acceptance](../qccd/distributed/lean/FactoryReject.lean) · [Native retry channel](../qccd/distributed/lean/HeraldChannel.lean)

The chain/grid T/CNOT/T† example has one request and two attempts. Its success probability is 134944038399/250000000000, or 0.539776153596. The four successful count/sign histories have 16 native feedback schedules. In an independent 20,000-run simulation of the four-ion readout, 10,797 circuits completed and 9,203 timed out (seed 2027). For each count/sign history the bank samples one compatible raw record and retry duration. Its timing checks apply to those clocks. The successful-channel theorem applies to every bank with admitted continuations. The quantum state of partially executed data operations at a timeout remains a separate question. [Reproducible programs and receipts](../qccd/site/compiled/distributed/chain-grid-heralds.zip)

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/t-link.qasm qccd/site/compiled/distributed/chain-grid.machine.json --out run.json
python -m qccd.distributed compile-heralds run.json --attempt-limit 2 --out bank.zip
python -m qccd.distributed check-heralds bank.zip --trials 20000 --seed 2027
```

With a common budget and both Bell signs, the explicit bank requires `(8L)^r` native schedules. The command checks the requested `--limit` before allocating them. Module programs with identical source and placement are compiled once and shared between schedules.

### Allocating attempts across heterogeneous optical links

Each optical link can specify separate good fractions for its two fresh raw pairs and a maximum retry allowance. The native checker identifies every pair request from the compiled jobs and their module homes. It verifies the matching branch bank and sums the four-ion projection weights over the admitted pulse programs. For request `i` with independent attempts, success rate `pᵢ` and limit `kᵢ`, the successful data channel is the source channel multiplied by `∏ᵢ [1 − (1 − pᵢ)^kᵢ]`. The two raw pairs in one attempt share a unit optical phase. That phase may change between attempts. Each budget must fit the compiled bank. [Raw optical projections](../qccd/distributed/lean/OpticalRetry.lean) · [Heterogeneous native channel](../qccd/distributed/lean/HeraldDesign.lean)

With `--attempt-budget`, the compiler maximizes completion probability across all feasible **static per-link retry limits**. Each use of a link counts toward the worst-case total. A dynamic program proposes the limits. Lean checks an upper bound for every feasible choice at every remaining budget and verifies that the proposal attains the bound. The native channel checker independently checks the selected profile against the physical programs. These design parameters describe illustrative mixture weights. Wall-clock optimization uses the separate routing and scheduling models. [Optimality theorem](../qccd/distributed/lean/HeraldBudget.lean) · [Allocator](../qccd/distributed/herald_budget.py)

The three-module GHZ example needs one Bell pair from each of two links. Their raw good fractions give per-attempt acceptance probabilities of 1/4 and 1/6. One attempt per link gives completion probability 1/24. With three attempts to allocate and a maximum of two per link, allowing the weaker link a second attempt gives 11/144. Giving the stronger link the extra attempt gives 7/96. All 256 successful count, sign and gate-readout programs were replayed. The minimum numerical process fidelity was 0.9999999999999991. The selected design completed 3,932 of 50,000 independently sampled trials with seed 2027. [Editable link profile](../qccd/site/compiled/distributed/ghz-link-profile.json)

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/ghz.qasm qccd/site/compiled/distributed/ghz.machine.json --out ghz-run.json
python -m qccd.distributed compile-heralds ghz-run.json --attempt-limit 2 --limit 256 --out ghz-heralds.zip
python -m qccd.distributed check-heralds ghz-heralds.zip --design qccd/site/compiled/distributed/ghz-link-profile.json --attempt-budget 3 --trials 50000 --seed 2027
```

### Online feedback

The compiler fixes placement, slot assignment and factory priority from the expected-cost plan. It compiles native targets for both signs of every accepted pair and both values of each measurement. At a shared decision point it can queue a command only if all compatible targets agree on the physical instruction and resource locks. It waits for the union of their dependencies. Local instruction numbers can vary across QCCDCert targets, so the comparison uses the module, position and complete device payload. Queued work can overlap on free resources. The controller advances on a tagged completion, and commands posted in the new stage wait for all feedback consumed so far.

Lean proves that extending any delivered history preserves every stage already posted. A second theorem lifts a property verified at the covered leaves to every legal terminal execution. For the three-module GHZ controller the checker covered 64 leaves, verified the issue times, and replayed the QCCDCert clock and exact operator for each leaf. The Python translation binds the controller's command payloads to the local targets and produces the two Lean witnesses. The printed controller and the sampled device clock can be replayed independently. [Controller theorems](../qccd/distributed/lean/OnlineController.lean) · [Synthesis and execution](../qccd/distributed/online.py)

Seed 1 used six distillation attempts for the first pair and one for the second. Its data were ready at 9.541301 ms, matching the branch-specialized prefetch schedule, with both pairs' ions returned at 9.885301 ms. For the same factory durations the full range over signs and readouts was 9.496301–9.541301 ms to data ready. The same controller completed 128 freshly sampled runs (seeds 0–127) with a mean of 8.416 ms to data ready. A factory reaching the retry limit terminates the simulation with a timeout.

The exact pulse translator also covers the diagonal-axis π pulse emitted by QCCDCert for S and S†. Up to global phase this pulse flips the bit and applies a phase of twice the axis angle to the output one-state. At an odd multiple of π/4 this is X followed by S or S†. The translator requires exact agreement with the exported angle table.

```sh
python -m qccd.distributed online-circuit out/distributed/ghz.json --out out/distributed/ghz-online.zip
python -m qccd.distributed run-online qccd/site/compiled/distributed/ghz-online.zip --seed 17
```

### Composing a native remote CNOT across a circuit

The block has two ordered data inputs and two network ions initially in zero. The native integer interpreter evaluates every data-input column against all sixteen outputs. Acceptance requires a common nonzero amplitude on the four CNOT entries and zero everywhere else, including every output with an occupied network bit. The composition proof tracks work ions by their module and storage slot. Each call acts on its two addresses and retains the dirty-input columns in the transition. Induction shows that their input amplitudes are zero at each subsequent call. A separate frame theorem admits arbitrary quantum state in all other storage slots, including Bell pairs prepared for later work, and preserves those spectator coordinates. QCCDCert embeds the data operator at the addressed control and target with identity on all spectators. Its distributed schedule theorem then establishes the source operator in start-time order for any admitted design, circuit length, local operator interpretation, and selection of successful feedback branches. The single nonzero scalar includes the normalization conventions of the pulse interpreter. [Native composition theorem](../qccd/distributed/lean/BlockComposition.lean) · [Circuit schedule theorem](../qccd/distributed/lean/PairAdmission.lean)

The compiler emits one call per gate, with ordered data wires and a module and slot for each network ion. Lean reconstructs those bindings from the admitted schedule. The eight native programs are shared by all remote calls. In the 32-module GHZ example that replaces enumeration of 8³¹ possible sign and measurement histories. The seed 1 tableau simulation applies the actual rotations, MS operations, measurements and corrections, carries quantum state in each assigned slot between uses, and then undoes the source circuit. All 64 data/reference stabilizers passed, as did both ion-return checks on each of 31 calls. Across seeds 0–31 the simulation replayed 992 remote calls and 26,808 native quantum operations. Two Studio players show the native programs of one call. [Block library and targets](../qccd/site/compiled/distributed/remote-cx-block.zip) · [32-module calls and verification result](../qccd/site/compiled/distributed/ghz32-blocks.json)

```sh
python -m qccd.distributed compose-circuit out/qccd-network-site/distributed/ghz32.json --simulate --out out/distributed/ghz32-blocks.json
```

The block composition theorem uses the logical scheduler's resource reservations and service times. The continuous execution below checks the physical handoff on a realized branch of the full circuit. For multi-resident modules Lean proves that each local data address resolves to a unique source wire on its assigned module, and that slot operands are outside the data register. The raw checker checks declared capacities and decodes local and remote pulses against that same layout.

### One shared register on the physical clock

The network checker reconstructs a single ordered execution from the original endpoint hardware, the scheduled source, and the factory and message timestamps. Each resident keeps its source wire number. The active work slots have distinct global ion and detector addresses, and every remote call has two private message bits. A detector can be reused after its value has been copied. An accepted factory event prepares one signed Bell pair across its two work ions.

For every accepted trace, analog pulse environment, input density matrix and number of entangled reference ions, Lean proves that the clock-ordered local operators lifted to this register have exactly the action of the exported joint program. The proof includes both readout operators and both reset operators. It replaces a complete pulse sequence by the QCCDCert source gate only if the sequence is contiguous on the joint clock. A gate interrupted by work on a different module retains its pulses in their original order. The equality concerns a successful herald and a recorded feedback branch. [Joint program theorem](../qccd/distributed/lean/NetworkSemantics.lean) · [Register coordinates and Kraus operators](../qccd/distributed/lean/NetworkCoordinates.lean)

For any accepted layout and unitary source, `NetworkCircuit.native_source` proves equality between the recorded native execution and the normalized gates of the original QASM, with exact conditional density weight $4^{-r}$ for $r$ remote CNOTs. The work ions start at zero. Data and arbitrary external reference ions can be entangled. The checker follows the physical detector and message writes in clock order, checks that every returned work ion is clean, and moves pulses past one another only when their ion sets are disjoint. The checker also permits independent source calls to take a shared work slot in scheduler order. It proves each exchange using disjoint source operands before comparing the scheduled native protocol. QCCDCert supplies the analytic pulse-selection and source-interpretation theorems. A separate exact 16-dimensional calculation checks both signed Bell preparations and all four correction branches. The certificate includes the exponent of the branch denominator even when floating-point simulation would underflow. A trace that cannot be reconciled with its original source and allocated work slots fails certification. [Native composition](../qccd/distributed/lean/NetworkCircuit.lean) · [Remote channel](../qccd/distributed/lean/RemoteChannel.lean) · [Recorded measurements and returns](../qccd/distributed/lean/NetworkReadout.lean)

For two clean work ions anywhere in the register, Lean also proves that the network's successful pair insertion gives the accepted density from the bilateral factory model after multiplication by the herald probability. If the good fractions of the two raw inputs are $g_c$ and $g_t$, the weight is $g_c g_t / 2$ under the common-phase assumption. All other ions can be in an arbitrary joint state. [Factory insertion theorem](../qccd/distributed/lean/NetworkFactory.lean)

The seed 1 Grover programs retain 0, 230 and 590 individual pulse fragments on one, two and three modules. Their joint statevector replays agree with the input circuit on a maximally entangled input to within 10⁻¹⁰. For a two-module H/T/remote-CNOT/T†/H experiment each signed pair and each of the four readout combinations gave fidelity one and conditional probability one quarter. The 32-module GHZ trace checks 80 physical ions without allocating the corresponding density matrix. To reproduce a Grover check, run the following after building the site.

```sh
python -m qccd.distributed check-endpoints out/qccd-network-site/distributed/grover4-2.run.json qccd/site/compiled/distributed/grover4-2-native.zip --statevector
```

The all-readout compiler also accepts circuits outside the quarter-turn model. For a fixed accepted factory history, the batch checker compares the machine, source, jobs and herald observations across cases, allowing only the two feedback flags of each remote call to change. It retains a typed native execution for each case, checks that their register widths, data widths, remote-call counts and source gates agree, and proves coverage of all Boolean assignments. After the private detector and message bits are hidden, `NetworkBatch.complete_channel` proves that summing the physical output densities gives the monolithic source density for every clean input and arbitrary reference ions. Finite branch enumeration uses the requested branch limit. The shared-register proof can run above eight data qubits, where the optional full statevector is omitted. The two-module T-gate example includes two sampled factory histories with opposite Bell signs. [Feedback coverage](../qccd/distributed/lean/NetworkBatch.lean)

On the same two-module Grover input and herald history, the joint checker accepted all three scheduling policies. The data were ready at 173.094887 ms with on-demand preparation, 171.999887 ms with prefetch, and 169.404887 ms with route-aware preparation. The three replays had the same 48 readouts and differed from unit process fidelity by less than 10⁻¹⁴. These timings describe this simulated device and history.

A three-module regression gives two independent remote CNOTs one shared factory slot on their common module. The scheduler starts the second call at 6.104461 ms and the first at 10.735981 ms on the logical clock, so T and H on the second target can proceed earlier. Lean reconciles the native pulses with the reordered calls and proves equality to the original four-gate source. The separate joint simulation gives branch probability 1/16 and process fidelity within 10⁻¹⁴ of one.

```sh
python -m qccd.distributed check-readouts qccd/site/compiled/distributed/t-link-seed1.zip
python -m qccd.distributed check-readouts qccd/site/compiled/distributed/t-link-seed2.zip
```

### Continuous physical execution across calls

`python -m qccd.distributed shared-clock run.json --out physical.zip` accepts a completed circuit bundle for the grid2x3 Clifford profile. Each participating module compiles its whole local program once. Network ions travel from their assigned port through storage and the computation zone, then return to the same port. Both scheduling policies search using expected factory durations. The on-demand policy waits for the previous data dependencies before starting a factory. The prefetch policy can use that time for production. Both price the chosen order with the same realized attempts and one-way message latency.

The physical checker in Lean imports the QCCDCert-backed native clock. It reconstructs each half's ownership interval from its named factory, operands, port, readout, and reset on that clock. For any admitted witness, `SharedClock.shared_sound` proves precedence and resource exclusion together with disjoint lifetimes for repeated uses of an output slot. Studio checks the correspondence to the routed ion instructions. Its thermal replay includes wall time spent waiting on other modules. On a gate-entry violation the scheduler inserts legal cooling, waits for the gate's external dependencies, and rebuilds both the physical clock and the thermal replay.

The 32-module GHZ demonstration uses seed 1. All 31 remote CNOTs and the initial local Hadamard run on persistent data and work ions. A chronological tableau simulation checks the 62 readouts, 62 resets and 64 final reference stabilizers for each policy. The on-demand schedule finishes the data at 34.463496 ms, with all ions returned at 34.822496 ms. Prefetch takes 31.911493 ms and 32.270493 ms respectively. The downloadable archive includes the full input, local targets, both event lists, Lean receipts, and both ions' entry temperatures for every MS gate. The module 0 player uses the standard Studio renderer.

With the native issue orders and feedback path held fixed, 32 paired timing replays vary only the per-job factory duration samples. Prefetch wins in 31 runs and saves a median 2.406 ms. Seed 29 takes 4.024472 ms longer with prefetch. Each row on the website gives the seed, factory durations, and completion times for both policies.

### Pulse order and local column certificates

The shared-clock compiler also exports the native pulse packet associated with each physical event, its work-slot address map, and a second Lean receipt for each policy. The checker rebuilds chronological order from the certified timestamps. It applies Bell preparation at the end of factory production and keeps issue order within simultaneous events of the same kind. It verifies that the actual trace can be grouped by source gate through exchanges on disjoint ions. QCCDCert's time-order and matrix-locality theorems justify those exchanges for arbitrary register states, including entangled spectators.

For each source gate Lean reconstructs its ordered data and work operands, localizes that gate's actual pulse subsequence, and compares every clean-input column and every output row in exact Gaussian-integer arithmetic. One common nonzero scalar must work across all columns of a gate. The register embedding proof carries this column equality to arbitrary states entangled with other ions, provided the assigned work ions enter clean. The 32-module example checks 822 pulses and 126 local input columns for each policy. Independent tableau simulation still compares the complete interleaved branch on reference-entangled data. To rerun the logical, physical and pulse checkers from the exported targets, use `python -m qccd.distributed check-shared-clock ghz32-clock.zip`. [Pulse checker](../qccd/distributed/lean/PulseOrder.lean) · [Register embedding](../qccd/distributed/lean/RegisterSlice.lean)

Lean independently multiplies the exact matrices of the decoded pulses on each gate's register. It compares the resulting clean-input columns to both column-interpreter results. The product theorem uses the same physical primitive denotation as the reordering theorem. A separate circuit theorem composes typed gate bindings on any finite register, proves a single nonzero input-independent scalar for the whole branch, and carries clean work ions through the entire sequence. [Exact pulse products](../qccd/distributed/lean/PulseProduct.lean) · [Composition of continuous calls](../qccd/distributed/lean/ContinuousComposition.lean)

The executable constructs a typed call for every source gate directly from the exported packets and register map. It checks that renaming the local operands reproduces the actual physical pulse sequence, that the source operators use the original data operands, and that the concatenated calls cover the regrouped trace exactly. Admission constructs the object consumed by `certified_branch`. The checker adds one unconstrained reference ion per data ion. Thus the single-branch conclusion quantifies over arbitrary data/reference inputs with clean initial work ions.

The five-module contention demo isolates an optical hardware change. Giving link 2–3 a dedicated channel moves its CNOT completion from 8.926035 ms to 2.611840 ms on seed 1. The dependent gates on the other three modules keep overall data readiness at 10.430612 ms. Both designs use identical local targets, slots, herald histories, and feed-forward bits. The website provides each design's on-demand and prefetch clocks and quantum certificates.

### Reconstructing a branch from the original QCCDCert targets

The four-ion distillation proof models the two raw pairs as independent mixtures of a signed Psi state and the doubly excited component. The bilateral gate action follows from two copies of QCCDCert's CNOT matrix. Projecting both target ions onto 1 eliminates all contaminated components. For arbitrary common unit optical phase and good-state fractions $g_1$ and $g_2$, the survivor has the signed Bell density and acceptance probability $g_1g_2/2$. The simulator's excitation parameter gives 160801/500000 per attempt. Reproduce the simulation and certificate with `python -m qccd.distributed study --lean --seed 1`. [Four-ion factory proof](../qccd/distributed/lean/FactoryProjection.lean)

Shared-clock compilations retain the compiler's symbolic `HardwareExecution` for each module. Lean uses QCCDCert's own target and angle readers. It visits every original instruction in order on its module's clock, resolves local ion addresses against the distributed placement and slot assignments, and checks the readout bit, work ion and conditional reset. At a factory it checks the failed bilateral readouts preceding acceptance and derives the Bell sign from the two accepted herald signs. The checker compares its reconstructed packets with Studio's replay and passes the reconstruction to the whole-circuit checker. Both clocks share one set of local programs. The 32-module example has 1,205 original local instructions, and each five-module design has 139. [Raw execution checker](../qccd/distributed/lean/RawExecution.lean)

For each accepted angle, the Lean reducer returns an integer and a proof that the real QCCDCert expression denotes that many multiples of π/4. It evaluates affine expressions over exact rationals. A test adds 10⁻²² radians to a target rotation. The two angles round to the same value in Studio's numerical player, and the exact checker rejects the altered expression. [Symbolic angle proof](../qccd/distributed/lean/SymbolicAngle.lean)

For every R or MS pulse that the raw decoder accepts, `RawPulseSemantics.pulse_sound` proves the local packet's matrix is proportional to QCCDCert's analytic ideal matrix on the addressed operands. The scalar is nonzero and independent of the input. The proof covers the four MS turns, sixteen quarter-axis R combinations, and four diagonal axes for π rotations. It handles negative angles and arbitrary full turns. Every new raw execution receipt identifies both this theorem and the decoded whole-circuit theorem. [Analytic pulse refinement](../qccd/distributed/lean/RawPulseSemantics.lean)

Each routed archive now includes the effective QCCDCert device and rule set used to compile every endpoint. On the original local instruction clock, Lean proves initial placement legality, a QCCDCert execution of the raw program, and final placement validity. On the shared nanosecond clock, it reconstructs the occupied traps and junctions from every raw route and checks their reservations. Each admitted pair has two named work ions and two checked round trips through storage, the MS interaction and readout site, and reset at the original factory port. The factory theorem acts on those same addresses, for arbitrary data and references when the two work ions are clean at handoff. The ownership theorem covers each work-ion access, including shuttle moves that contribute no quantum pulse. [Physical factory handoff](../qccd/distributed/lean/FactoryHandoff.lean) · [Routed delivery theorem](../qccd/distributed/lean/RoutedHandoff.lean)

For a fixed issue order and resource assignment, `RetryClock.issue_causal` proves that changing the duration of the current factory job or a later one cannot change the current command's start time. `retry_sound` gives conflict exclusion and a sequential-duration upper bound for every assignment of retry durations. The 32-module timing experiment compares data completion and last ion return under both policies on 32 sampled factory histories with the seed 1 feedback path. Prefetch wins on 31 histories. The median saving is 2.406 ms. On seed 29, on-demand finishes 4.024 ms earlier in the fixed-feedback timing replay. Recompiling seed 29 with its own heralds, readouts and local programs gives 50.286 ms on demand and 54.325 ms with prefetch. Both full branches pass the raw route and circuit checks and all 64 reference stabilizers. Reproduce the timing certificate with `python -m qccd.distributed check-retry-clock ghz32-clock.zip ghz32-clock-trials.json`. [General scheduling proof](../qccd/distributed/lean/RetrySchedule.lean) · [Executable timing checker](../qccd/distributed/lean/RetryClock.lean)

The scheduler also has a componentwise optimality theorem. For any finite event list and durations, every feasible timetable that preserves the chosen order of conflicts starts every event at or after its QCCDCert start. This allows independent events to overlap or change their chronological order. The executable checks the exported on-demand and prefetch start times against the timetable in the theorem. Choosing the resource order, placement, routes and physical operations remains a search problem. [Fixed-order optimality](../qccd/distributed/lean/EarliestIssue.lean) · [Executable clock binding](../qccd/distributed/lean/OptimalClock.lean)

The adaptive controller now uses one linked device per module across feedback branches. Linking unifies pulse calibration records together with their chain-length restrictions and relocates branch-local calibration indices. The Lean checker compares each posted device operation to its raw QCCDCert instruction on that common device. It checks initial placement, physical route and ownership, the signed factory output and the origin and arrival of both measurement messages. Every reachable transcript has a checked execution of the same source gates. The terminal circuit theorem covers arbitrary input data and entangled references with initially clean work ions and an input-independent nonzero branch scalar. A second theorem constructs a terminating command path for every stream of Boolean replies, assuming each watched operation supplies its reply. [Adaptive execution](../qccd/distributed/lean/AdaptiveExecution.lean)

The two-module GHZ example compiles H(q0), CX(q0,q2) and CX(q2,q1) onto modules with two and one data seats. Source-order placement consumes two pairs. Automatic placement keeps q0 and q2 together and needs one pair. In 128 paired factory simulations the mean time until the data were ready fell from 9.402 ms to 4.960 ms. The common remote CNOT received identical durations and measurement outcomes in each comparison. These are simulated device times. The placement certificate establishes a 4.662954 ms optimum in the logical timing model. The native trials include routing, cooling and variable retries. [Source circuit](../qccd/site/compiled/distributed/resident-ghz.qasm) · [Placement certificate](../qccd/site/compiled/distributed/resident-placement-proof.json)

The single-CNOT controller has eight terminal transcripts. The three-module GHZ controller has 64. A 16-module example verifies all eight outcomes of a remote CNOT alongside fourteen independent local gates using per-gate matrix proofs and a 32-stabilizer simulation on each path. Its register is wider than the dense whole-register checker supports. To reproduce all checks from an exported target bank, run `python -m qccd.distributed check-online ghz-online.zip`. Adding `--seed 43` reuses the identical controller and native bank, draws fresh factory attempts and readouts, checks every possible feedback path at those factory durations, and compares the observed path to the discrete-event simulator. Studio rechecks cooling against each branch's actual timestamps. On seed 43, the two factories needed 13 and 8 attempts. The observed GHZ path finished its data in 22.496 ms and returned its last ion in 22.840 ms.

When a factory exhausts its retries, the simulator stops at the earliest physical exhaustion time across the posted factories. Previously delivered replies may already have released independent work. A command that started earlier can finish at the stop. The controller delivers no new replies and starts no queued commands at that instant. The report records finished detector readouts, in-flight operations and waiting reservations. Lean reconstructs the prefix from those readouts, the calibrated durations, the controller stages, the dependencies and the FIFO locks. For every compatible branch it checks both failed work ions against QCCDCert's decoded work-ion accesses. Any such access started before the stop must have finished by the time the failed factory acquired its ion. This result covers the safety of the stopped prefix. Recovery and the quantum state of interrupted operations remain open. [Timeout checker and theorem](../qccd/distributed/lean/TimeoutExecution.lean)

The compiler also certifies a timing-independent dependency for every reachable feedback branch. Lean binds each decoded QCCDCert work-ion access to the posted command on that module and to its owning factory. For every timetable honoring the posted prerequisites, that command starts at or after its factory ends. This includes schedules with arbitrary retry durations. The timeout rule prevents a start at the exhaustion instant. New linked controller archives include this factory-order receipt. Run `python -m qccd.distributed check-online qccd/site/compiled/distributed/wide-online.zip --factory-order` to check the same property for an existing device bank.

Run `python -m qccd.distributed check-online qccd/site/compiled/distributed/ghz-online.zip --seed 2 --attempt-limit 1` to reproduce the stopped GHZ experiment. The first Bell pair was accepted. The Hadamard finished at 0.315 ms, and the first remote CNOT delivered its control measurement. The second factory measured (0, 0) and timed out at 2.249889 ms. Of the 64 posted commands, 34 completed, one ion transport was in flight, one factory failed and 28 commands were queued. Sixteen physical continuations were consistent with the two delivered replies. [Simulation and Lean receipt](../qccd/site/compiled/distributed/ghz-online-timeout.json)

The native source theorem covers completed branches of the supported unitary QASM profile with a feasible native lowering, including non-Clifford gates on heterogeneous modules and CNOTs routed over paths of optical links. The batch checker proves the complete data channel for a fixed accepted herald history when the requested feedback branch budget allows. Open obligations include a compositional native channel for an online controller across mixed-factory retries, timeout and in-flight work, a general retiming proof with thermal admissibility, entanglement swapping through communication-only nodes, and modules requiring multiple storage or gate zones per factory. Proving that the compiler always finds a realizing schedule requires a feasibility statement for the hardware and heralds.

### Retry budgets and device timing

For a checked bank of native programs, Lean reconstructs every remote request and its undirected optical link from the compiled gates. Under independent fresh attempts with the declared raw-pair fractions and a common optical phase per distillation attempt, `OptimalHeraldChannel.budgeted_channel` proves two properties together. On success the output is the ideal source channel scaled by the computed probability, including on inputs entangled with a reference. Every feasible static assignment of a retry cap to each link has completion probability at most that value. Repeated uses of a link each consume its cap in the worst-case budget. Allocations range over the retry limits supported by the checked bank and optical design. The theorem optimizes completion probability. Latency and adaptive retry allocation are separate objectives. [Native allocation proof](../qccd/distributed/lean/OptimalHeraldChannel.lean)

For the three-module GHZ example, give the two links three total attempts and use the supplied optical profile. The selected caps are one and two, with exact completion probability 11/144. Run the following from the repository root to replay the native branches and simulate 50,000 factory trials.

```text
python -m qccd.distributed check-heralds qccd/site/compiled/distributed/ghz-heralds.zip --design qccd/site/compiled/distributed/ghz-link-profile.json --attempt-budget 3 --trials 50000 --seed 2027
```

A retry bank compiled with `compile-heralds --clock device` prices each native instruction using the endpoint’s QCCDCert device file before the scheduler orders the events. The default Studio clock prices each ion move using the chain occupancy at that move. In device mode, Lean replays the calibrated duration, placement, guards, and time-dependent rules on every native lane. The archive clock is in nanoseconds. On integral microseconds the rule evaluator agrees with the original QCCDCert legality predicate. Studio separately simulates cooling and gate-entry heat on the scheduled intervals. [Calibrated schedule checker](../qccd/distributed/lean/DeviceSchedule.lean)

### Device rules during a factory delay

For a compiled endpoint, the retiming checker holds the initial placement, native instruction order, and calibrated durations fixed. It leaves every instruction start time free, subject to the previous instruction having finished. Lean proves that every such schedule satisfies the device rules whenever the checker certifies the lane. It checks both outcomes of conditional instructions. In particular, the proof covers factory delays longer than any delay sampled during compilation. A time-dependent rule can prevent certification even though the nominal timetable passes. The receipt identifies the affected module and instruction and reports a failing time when the checker finds one. [Lean retiming theorem](../qccd/distributed/lean/DeviceRetiming.lean)

To reproduce the chain-and-grid example from the repository root, generate its input, compile with strict retiming, and replay the archive.

```text
python -c "import json; from pathlib import Path; from qccd.site.distributed import chain_grid_run; Path('chain-grid-input.json').write_text(json.dumps(chain_grid_run()), encoding='utf-8')"
python -m qccd.distributed compile-heralds chain-grid-input.json --clock device --attempt-limit 2 --require-retiming --out chain-grid-device.zip
python -m qccd.distributed check-heralds chain-grid-device.zip --require-retiming
```

The proof quantifies over lane timings for each certified branch. Separate checks establish network dependencies and quantum output for the supported source programs and factory model. Installed feedback banks can also certify gate-entry heat across all finite Bell-service durations using `check-local-feedback --verify-thermal`.

The network retiming checker binds each native instruction to its calibrated duration and its module lock on the shared issue plan. For every assignment of factory durations, QCCDCert's parallel scheduler gives a conflict-free timetable and the earliest start of each command among timetables respecting the selected conflict order. Projecting that clock onto any bound endpoint with certified device rules gives a legal native schedule. This compares timings within a chosen order. The compiler still searches over alternative orders. Strict retiming checks both the binding and the device-rule proof against the same branch. [Shared clock theorem](../qccd/distributed/lean/NetworkRetiming.lean)

Strict retiming also checks the Bell protocol on each endpoint. It takes the source of each native pulse from QCCDCert, identifies the pair or feedback message that pulse needs, and checks that the producer finishes before its consumer starts for every choice of factory durations. It follows dependencies through intervening commands, so independent work can still overlap. The same check covers slot returns and reuse. A three-module GHZ regression removes one feedback dependency without changing any nominal start time. Setting the two pair-production times to 0.5 ms and 5 ms then starts the affected correction at 3.055 ms, before its feedback arrives at 6.276 ms. [Protocol timing proof](../qccd/distributed/lean/ProtocolTiming.lean)

### Floorplans in the hardware comparison

The two-grid, chain-and-grid, and docked-ring-and-racetrack examples use the same five-gate circuit and herald history. The last design assigns one output port to the ring and three to the racetrack. Each output port gets one six-zone factory lane in the joint view. The trace identifies the lane that served the request. A single remote CNOT consumes one pair, so additional installed lanes can remain idle. The comparison table reports data-ready times for all four feedback outcomes. [Machine specification](../qccd/site/compiled/distributed/ring-racetrack.machine.json)

The figure-eight example uses two loops meeting at one X-junction. Three output ports feed a storage trap on the north loop and a gate on the south loop. Its three neighbors are a chain, a docked ring and a racetrack. The two-lane hub shares one lane between P0 and P2. The three-lane variant gives P2 a dedicated lane. With identical seed-2 herald histories, the three preparations peak at two or three simultaneous pairs, and the GHZ data are ready at 10.776 or 10.471 ms, respectively. Across 128 paired factory histories with fixed readouts and each compiled instruction order, the third lane finished earlier in 79 cases, tied in 43 and finished later in six. Both design pages replay their own compiled schedules and include the trial data. [Machine specification](../examples/distributed/figure-eight.machine.json)

### Concurrent factory lanes

The four-QCCD diamond runs the same five-edge graph state on three hub floorplans. The comb routes along a spine. On the coupled-loop hub, three outer loading ports feed storage and a gate on the inner loop through two inter-loop links. On the four-way junction, the west, north and east loading arms all feed storage on the south arm. The native instructions identify the incoming and outgoing rail for each transfer. All three hubs connect to a T-junction, a chain and a three-dock ring with two, one and two factory lanes respectively. The endpoint drawings pass Studio's `surface_default` electrode checks. Each Design puts all four modules on one clock and includes its editable machine, native programs and replay command. [Play the diamond](https://qccd.academy/distributed/#diamond-factories)

With matched seed-2 heralds and readouts, the comb finishes in 18.699, 18.299 and 18.005 ms with one, two and three factory lanes. The four-way junction finishes in 17.879, 17.499 and 16.978 ms. The coupled loops finish in 22.003 ms at all three widths. Their last hub pair is ready at 9.033 ms with one or two lanes and 5.607 ms with three. The native replay includes transport from the outer ports through storage to the inner gate, local pulses and classical feedback. Each module thumbnail opens that module's debugger inside the joint Design.

Holding these readouts and native instruction orders fixed, Lean compares all nine designs for every combination of five Bell preparation times between 0.75 and 15 ms at integer nanosecond resolution. The three-lane four-way junction ties or beats every candidate at matching durations. Its maximum delay relative to the fastest candidate is zero. The three-lane comb's maximum delay is 1.065 ms and the three-lane coupled loops' maximum delay is 5.025 ms. The comparison archive includes all nine native programs and timing witnesses.

The optional machine field `factoryLanes` has one row per QCCD and one lane identifier per output slot. For example, `[[0,0],[0,1],[0,0]]` gives the middle module two independent preparation lanes. Each outer module shares one lane between two slots. The compiler reserves both endpoint lanes and the optical channel during preparation. Each slot remains occupied until its work ion returns. A design without this field uses the original single preparation resource per module. The historical Lean sources in `lean/serial` reproduce the fingerprints on those downloads.

The three-module GHZ design compares the same circuit, native gates, heralds and readouts on one or two middle lanes. With seed 2 the second lane reduces data-ready time from 9.512284 ms to 8.418696 ms. In a paired simulation with seeds 0 through 31 it shortened 20 runs and tied 12. The median reduction was 0.594008 ms. The zone-by-zone animation illustrates motion within the measured attempt boundaries. [Machine and joint animation](https://qccd.academy/distributed/designs/parallel-factory/)

The mixed-floorplan GHZ example puts a four-site chain and a docked ring on either side of an eight-site racetrack. Each outer module supplies one Bell-pair lane. Two racetrack lanes can serve the two optical links concurrently. Seed 2 spends 1.093588 ms preparing both pairs at once and finishes at 7.798696 ms, compared with 8.892284 ms when the middle ports share one preparation lane. Paired simulations on seeds 0 through 31 finished sooner on 29 seeds and tied on three. The hardware file declares the floorplan, gate, storage, ports and lane assignment for each module. [Machine specification](../qccd/site/compiled/distributed/mixed-ghz.machine.json) · [Joint replay](https://qccd.academy/distributed/designs/mixed-ghz/)

The four-qubit GHZ star uses an eight-site racetrack hub with three independent preparation lanes and three optical channels. Its neighbors are a four-site chain, a docked ring and a 2 × 3 grid, each with a single lane. The input first applies H to the hub qubit, then three CNOTs from that qubit. Those gates share a control and execute in order. All three Bell pairs can be prepared ahead of them. In paired circuit-level simulations for seeds 0–31, three hub lanes shortened the data-ready time on 26 seeds and tied on six. The median saving was 2.223 ms in that timing model. On the seed-2 calibrated device clock, the three preparations overlap from 0.300 to 1.393588 ms. The data are ready at 9.522696 ms with three hub lanes and 11.344246 ms with one. Native replay on the sampled six-readout branch gives ideal process fidelity 1 to numerical precision. [Hardware specification](../qccd/site/compiled/distributed/star-ghz.machine.json) · [Input circuit](../qccd/site/compiled/distributed/star-ghz.qasm) · [Joint Design page](https://qccd.academy/distributed/designs/star-ghz/)

### Completion probability on a feedback controller

The controller can receive a measurement while an earlier factory reservation is still in flight. An exhausted factory stops the machine at its earliest exhaustion time, including a tie with the next observation. Lean checks both successors of every watch, checks that each path issues the circuit's required pair requests exactly once, and sums the verdicts over the independently sampled factory outcomes. The model uses common optical phase within each distillation attempt and fresh independent attempts per request. The result covers completion and timeout for arbitrary factory durations and feedback values. The stopped quantum state and the distribution of latency are separate questions. [Controller theorem](../qccd/distributed/lean/OnlineReliability.lean)

```sh
python -m qccd.distributed online-reliability qccd/site/compiled/distributed/ghz-online.zip --attempt-limit 2 --design qccd/site/compiled/distributed/ghz-link-profile.json --trials 128 --seed 3
```

The two fractions in each probability field encode its exact numerator and denominator. With trials enabled, the command compares the discrete-event simulator and the Lean evaluator on every sampled stopping time.

### Compiling before the first herald

The compiler can schedule a circuit from its QASM and machine design before the factory has produced a pair. The three different floorplans in the mixed GHZ design use the same source file as the grid design. In a machine file, each entry in `endpoints` specifies a Studio architecture name or an embedded architecture, its gate site, storage site and factory ports. The optional `factoryLanes` maps each port to its preparation resource. Two different ports can share one preparation resource.

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/ghz.qasm qccd/site/compiled/distributed/mixed-ghz.machine.json --plan-only --out mixed-plan.json
python -m qccd.distributed check-circuit mixed-plan.json
```

The saved plan lists four candidate policies, their gate orders and output slots. Its `schedule` records the winning forecast, all four predicted makespans and the preparation, acceptance and gate times for each source operation in nanoseconds. Compile without `--plan-only` and with `--seed 2` to sample heralds. Replaying the completed file with `check-circuit --statevector` also compares its output with the input circuit on a reference-entangled register of up to eight data qubits.

QCCDCert constructs its logical clock from reservations on module compute resources, factory lanes, optical channels and memory slots. Each output slot is reserved continuously from the start of preparation through the end of the consuming gate. For a fixed binding and conflict order, each phase starts as early as any legal schedule with that order permits. The optimizer compares four candidate schedules using forecast durations. Realized durations can favor a different candidate.

For every finite list of supported gates with statically feasible homes, optical links and output slots, Lean constructs a source-order schedule. It also proves that every checked candidate reordering preserves the normalized source operator for all successful service durations and feedback values. Native transport, gate-entry heat and the probability of exhausting the retry budget have separate checks. [Construction](../qccd/distributed/lean/CircuitClockBinding.lean) · [Timing and slot leases](../qccd/distributed/lean/CircuitClock.lean) · [Source semantics](../qccd/distributed/lean/CircuitClockSemantics.lean)

### Sharing factory ports with resident ions

The port assessment checks a floorplan at its declared data homes before a circuit is chosen.

```sh
python -m qccd.distributed assess-ports examples/distributed/h-tree.machine.json --out ports.json
```

For each reachable output, Lean checks four directed journeys in the translated QCCDCert path table. The ion travels from its original port to storage, then to the gate, and returns through storage to that port. If a rail cut isolates a port or separates storage from the gate, the report identifies the blocked leg. The cut theorem rules out every legal timed native program that would move that ion across the cut. The scheduler allocates the remaining ports using their original slot and lane IDs. Native replay checks occupancy and timing for the actual instruction stream. [Transport theorem](../qccd/distributed/lean/TransportCut.lean)

On the crowded racetrack, S2, S4 and S6 are the three eligible starting sites for a data ion and two work ions. S2 and S4 share preparation lane 7. S6 connects to lane 19. The compiler seats the resident at S4 and uses S2 and S6 for Bell pairs. This allows both optical links to start preparing at time zero.

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/ghz.qasm examples/distributed/crowded-racetrack.machine.json --plan-only --out crowded-plan.json
python -m qccd.distributed check-circuit crowded-plan.json
```

For explicit floorplans the saved plan and dispatch receipt list available work sites, compatible data starting sites and the number of independent lanes that can be used. Lean derives resting sites from the expanded Studio geometry and checks each candidate gate against its endpoint allocations. For any ordered list of distinct ports, any lane assignment and any resident population that fits the eligible seats, Lean's executable allocator simultaneously maximizes the number of usable ports and independent lanes. It picks one port for each available new lane and fills the remaining seats in port order. New compilations record `factoryPortPolicy: "lane-aware"` when the hardware has multiple lanes and some ports share a lane. Setting the field to `"ordered"` reproduces the earlier first-port policy. Logical machines with only slot counts have no declared geometry to seat ions on. [Verified allocator](../qccd/distributed/lean/FactoryPortAllocator.lean)

Across 32 paired GHZ simulations, the lane-aware assignment reduced the logical finish time on 20 seeds and tied on 12. For seed 2, compiling both assignments to native QCCD instructions gave data-ready times of 7.798696 ms with both lanes and 8.892284 ms with ordered ports. These two assignments use identical hardware and identical sampled heralds. [Machine input](../examples/distributed/crowded-racetrack.machine.json) · [Port and lane bounds](../qccd/distributed/lean/FactoryPortCapacity.lean)

To see the machine run, compile without `--plan-only`, then run `native-circuit`. For device-backed runs the output includes `design.html`, a standalone Studio page where every module and factory shares the route-aware Studio clock. The seed-2 comparison above used calibrated device instruction durations. Exporting with `check-endpoints --design` preserves the clock in the supplied archive, including its timing model.

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/distributed/ghz.qasm examples/distributed/crowded-racetrack.machine.json --seed 2 --out run.json
python -m qccd.distributed native-circuit run.json --out crowded-native
python -m qccd.distributed check-endpoints run.json crowded-native/native-programs.json --statevector --design replay.html
```

### Routing a delivery past resident ions

Once a data placement, endpoint pulse program and ordered work-ion itinerary are fixed, the compiler first tries its fast router. If it gets stuck, a Lean search explores joint placements and pending itinerary stages. It returns a QCCDCert core execution with the fewest single-ion moves under the endpoint movement policy, or proves that no such execution exists. Set `"endpointRouting": "minimum-moves"` on the machine to use that search on every active endpoint. Exact search can be expensive for large placements. Calibrated timing, gate-entry heat and additional device rules still pass through their own checks.

On a four-site chain with single-capacity C1, the resident starts at C1 and the work ion at C3. Moving the resident to gate C0 clears the path for delivery through storage C2. The work ion makes three moves to C0 and three back to C3. The seven moves are optimal for this placement and itinerary. The endpoint replay checker reconstructs the search input from the declared device and endpoint QASM and compares the result with the executed transports. [Lean routing search](../qccd/distributed/lean/EndpointRouteSearch.lean)

### Choosing resident seats together with factory delivery routes

Set `endpointRouting` to `place-and-route` to minimize the number of single-ion shuttles across all ordered assignments of resident ions to the module’s eligible sites. Each work ion starts at the factory port reserved for it. On the example chain, starting the resident at gate C0 saves one shuttle on the C3–C2–C0 delivery and return. A disconnected resident seat can be skipped even if it comes first in the hardware description.

The search starts a single breadth-first traversal from all eligible placements. Paths that reach the same pending stages and ion configuration share the remaining search. Lean proves that the candidate list covers every legal assignment and that the selected native execution has minimum move count across those assignments and routes. The default compiler also tries this search when its fast router fails and multiple resident placements are available. The optimum is for the projected pulse program, its assigned work ports, and the single-ion movement policy. Adaptive execution additionally checks that physical commands can be issued from the observations available at the time. [Placement and routing proof](../qccd/distributed/lean/ResidentRouting.lean)

When every active endpoint uses the joint search, `check-endpoints` also emits a `networkRouting` receipt. Lean checks each actual initial placement and the transports before every native pulse token. It proves their summed move count is attainable and minimal across all families of local routes for the prescribed programs and port assignments. Shared-clock feasibility, heat and quantum semantics have their own checks. For the chain and docked ring below, the certified total is twelve shuttles, six on each side. [Network transport theorem](../qccd/distributed/lean/ResidentNetwork.lean)

```sh
python -m qccd.distributed compile-circuit qccd/site/compiled/cx/circuit.qasm examples/distributed/resident-routing.machine.json --seed 2 --out resident-run.json
python -m qccd.distributed native-circuit resident-run.json --out resident-native
python -m qccd.distributed check-endpoints resident-run.json resident-native/native-programs.json --statevector --design resident-design.html
```

### One physical starting placement across feedback outcomes

For an online circuit with `endpointRouting` set to `place-and-route`, the compiler chooses
the resident sites before the first detector result. For each module it considers every legal
initial placement, with work ions pinned to their assigned ports. It minimizes the largest
single-ion shuttle count across that module’s projected feedback programs. Identical programs
with the same register and port binding share a search. The default router also uses this
search if its branch programs would otherwise require different starting placements. Online
synthesis still enumerates joint feedback outcomes up to its configured branch limit.

The Lean solver either produces a common placement and one route per program or proves that
no placement serves all of them. Each route projects to a QCCDCert native execution. A separate
controller check requires the hardware to wait for any readout that determines its next pulse.
The archive records the starting sites and transport groups. Replay reconstructs the
branch problems from the input and compares the solution with both the compiled and the linked
controller instructions. [Minimax placement proof](../qccd/distributed/lean/FeedbackPlacement.lean)

In the four-site chain regression, one lowered rotation is calibrated at C0 and the other at C2.
Each branch could use zero moves if allowed to choose a starting site after learning the readout.
Starting at C1 serves both with one move each. Breaking the link between C1 and C2 leaves each
branch individually feasible and removes every common starting placement.

The chain-and-ring remote CNOT has eight combinations of herald sign and detector readouts.
The chain starts its data at C0, the ring starts its data at A0, and each module uses six
shuttles on every branch. Simulating each native branch gave minimum ideal process fidelity
0.9999999999999996. The controller archives include the Lean termination and circuit-correctness receipts.
The following commands generate a controller and open its final recorded branch in the same
joint QCCD and factory player. The page gives the actual branch cost and the worst-case
shuttle budget for each module.

```sh
python -m qccd.distributed online-circuit resident-run.json --out resident-online.zip --branch-limit 8
python -m qccd.distributed check-online resident-online.zip --design resident-feedback.html --branch 7
```

The bounded-retry compiler also chooses its seats before the factory attempt count is known.
For one remote CNOT with a two-attempt budget, all sixteen successful combinations of attempt
count, accepted sign, and gate readouts share one set of resident sites. Their schedules can
have different durations. The successful-channel and timeout checks account separately for
the probability of using the entire attempt budget without an accepted pair.

```sh
python -m qccd.distributed compile-heralds resident-run.json --attempt-limit 2 --limit 16 --out resident-retries.zip
```

### Compiling native feedback programs by module

For a fixed schedule and port assignment, the control side of a remote CNOT uses the herald
sign and the target detector bit. The target side uses the control detector bit. The compiler
walks the scheduled gates in QCCDCert time order and records which of those bits guard each
local instruction. It then enumerates just the keys used on each module. A module acting as
both control and target on different calls collects the relevant keys from both.

Lean proves that looking up the true keys for a module yields exactly the QASM produced by
the existing endpoint projection under the complete global assignment. Every listed local
program occurs on some global assignment. Consequently an obligation about each module’s
program can be checked over these local tables for all assignments. The compiler lowers the
entries through QCCDCert, links the calibrations on each device, and reuses the common-start
shuttle optimizer for `place-and-route`. [Projection and coverage theorems](../qccd/distributed/lean/LocalFeedback.lean)

```sh
python -m qccd.distributed compile-local-feedback resident-run.json --local-limit 4 --out local-feedback.zip
python -m qccd.distributed check-local-feedback local-feedback.zip --outcomes 101 --statevector --design feedback-101.html
```

The replay command rebuilds the bank, selects native programs for the specified herald and
gate readouts, and verifies the selected physical network execution. Omitting `--outcomes`
replays the recorded outcomes. The local limit bounds the number of assignments on any one
module. A heavily shared hub can still require many local rows. The separate online-controller
check verifies when commands may issue as results arrive.

For every joint feedback assignment, the native checker proves that the selected program
on each active module uses its common starting placement and calibrated device and executes
the source projection for that assignment. The theorem permits arbitrary input states entangled
with additional reference ions. Compilation stores the receipt in `native-coverage.json`,
and replay rechecks the programs and table bindings before running the selected network clock.
[Native branch coverage theorem](../qccd/distributed/lean/NativeLocalFeedback.lean)

The compact bank now checks the local tables against the sampled factory reservations.
Lean proves that every assignment of the herald signs and gate readouts preserves admission
of that logical schedule and yields the source operator on any data and reference state.
The selected physical replay runs the controller instructions against one installed
calibration table per module. Studio rebuilds each table from the module floorplan,
QCCDCert rules and all local feedback programs before checking physical timing and routes.
[Schedule theorem](../qccd/distributed/lean/ScheduledFeedback.lean)

Pass `--causal` to `check-local-feedback` to audit a selected physical clock. The dispatcher
considers every local branch consistent with the bits already delivered to that module.
It issues an instruction or halts exactly when every remaining branch agrees. Lean proves
that a complete sequence of such decisions executes the installed program for every
compatible branch. The checker reads availability from the validated optical and classical
delivery events and checks the same physical witness as the native network proof. The joint
Design page reports how many commands issued while multiple local outcomes remained possible.
This audit covers native command choice and termination on the selected timing history.
An adaptive timing and resource policy for all possible histories is a stronger obligation.
[Causal dispatch theorems](../qccd/distributed/lean/CausalFeedback.lean)

To inspect the dispatcher with a partial detector history, run
`python -m qccd.distributed next-local-feedback bank.zip --module 0 --issued 3`.
Add one `--observed` argument per available local bit, for example `--observed herald/1=1`.
Job numbers are zero-based indices in the compiled circuit. The reply is `ready` with the
installed native instruction, `wait` when the remaining branches disagree, or `halt` when
all matching programs end. A ready reply fixes the payload. The device clock also checks
resource reservations and calibrated timing. The query assumes the supplied cursor and observations. The
`--causal` replay checks those observations against the physical clock.

For a compact native bank, run
`python -m qccd.distributed check-local-feedback bank.zip --require-retiming`.
Use `--outcomes` to select a particular herald-sign and gate-readout branch.
The compiler follows the shared issue order. At each instruction it compares the raw
commands of the local alternatives that remain possible. If they disagree, it searches
for the smallest set of additional local observation edges at that cursor that distinguishes
the command and preserves the nominal starts. Every later command inherits those edges
through its lane. An issue order that cannot distinguish the commands in time is rejected.

Lean checks the resulting plan against the same installed devices used for native replay.
For every assignment of finite factory durations to this order, the shared resource clock
respects the calibrated lane and protocol constraints. Every instruction is authorized by
the bits delivered to its module by its retimed issue tick. The complete sequence equals
the selected installed program, and the controller can halt once the signals finish.
The output includes the added observation edges and the number of checked instructions and
protocol prerequisites. This certificate fixes the readout branch and resource order.
Resource-order choices across different branches and physical heating under arbitrarily
long waits require separate evidence.
[Dispatch proof](../qccd/distributed/lean/RetimedDispatch.lean) ·
[Clock binding](../qccd/distributed/lean/NetworkRetiming.lean)

Use `check-local-feedback bank.zip --verify-policy 8 --statevector --design design.html`
for a one-remote-gate computation. The limit is the maximum number of joint branches to
check. Each remote gate contributes a herald sign and two readouts. The command checks
the entire family or reports the required size before rebuilding the bank.

The policy checker derives symbolic issue and delivery times from QCCDCert's parallel
schedule. Each Bell request has a separate duration variable. At any tick, two branches
with the same observed register must issue identical calibrated commands and reserve
identical resources. This includes allocation of the preparation lane and output ports.
At tick (t), the dispatcher reads the complete register of delivered bits and the
duration of each finished Bell request. It assigns (t+1) to pending requests while
choosing a compatible branch. Lean proves that a genuine history always selects a
branch and that the resulting issue batch equals the actual hardware batch, for
arbitrary finite durations of the pending requests. The command replays this dispatcher
at every event boundary on the selected trace. The verifier also checks native dispatch
and device timing on every branch.
For each herald sign pattern it proves the complete source channel for arbitrary finite
Bell-service durations. Each readout branch may have a different duration history.
The physical route check follows the installed native shuttles. The optional statevector
replay reports the minimum fidelity over all branches on the recorded clock.
The Design player displays the selected execution.

The shared scheduler receives a notification at the completion tick in the modeled
network. Individual QCCDs issue their native instructions against their own local
readout registers. A separate physical coordinator with additional notification latency
would need those flights represented in the machine clock.

Add `--policy-queries observations.json` to query additional ticks. The file contains a
JSON array, for example `[{"tickNs":0,"completedServices":[],"observed":[]}]`. At later
ticks supply the completed `[sourceGate,durationNs]` pairs and all delivered
`["herald/GATE",boolean]`, `["m1/GATE",boolean]` or `["m2/GATE",boolean]` observations.
The response gives the calibrated actions, resource locks and Bell port requests due at each tick.

The checker binds each globally addressed pulse, signed pair, detector observation,
message and slot return to its hardware event. Native instructions act at issue and
network events act at completion. At a tie, deliveries precede local instructions and
events of equal priority retain their issue order. For every pair of effects that
touch a common ion or classical bit, Lean checks that the symbolic clock preserves
their order. Effects with disjoint support commute, including a physical reset with
both Kraus operators. Summing the resulting native branches recovers the input
circuit on arbitrary data entangled with spectators, given clean communication slots.
[Native instrument](../qccd/distributed/lean/RetimedInstrument.lean) ·
[Physical clock and complete channel](../qccd/distributed/lean/RetimedChannel.lean)

Two public replay banks exercise the theorem. The T-junction and docked ring run
`H, T, CX, T†, H` with two preparation lanes on the junction and one on the ring.
The four-module example runs two remote CNOTs over separate optical channels. Its
T-junction, ring, racetrack and chain have two, one, three and one lanes respectively.
The two banks cover eight and 64 joint herald/readout outcomes. Each Design includes
the input, hardware, installed program bank, verification result and replay command.
[T-junction and ring](https://qccd.academy/distributed/designs/feedback-junction-ring/) ·
[Parallel pairs](https://qccd.academy/distributed/designs/feedback-parallel/)

Replacing the pair-delivery dependency with a timer set to the recorded service
duration preserves the nominal schedule. In the T-junction example a 99 ms service
then makes the first remote pulse issue at 5.093696 ms while the pair arrives at
99.300 ms. The nominal source-channel proof passes and the symbolic check rejects
that change. Run `python -m pytest tests/test_distributed_local_feedback.py -k timer_in_place`
for the regression on the test module layouts.

The order check is conservative. It can reject safe schedules if a symbolic time bound
is inconclusive or if commuting operations share an ion.
[Symbolic issue times](../qccd/distributed/lean/SymbolicClock.lean) ·
[Branch agreement](../qccd/distributed/lean/BranchAgreement.lean) ·
[Completed-service replay](../qccd/distributed/lean/ObservedService.lean) ·
[Online dispatcher](../qccd/distributed/lean/ObservedPolicy.lean) ·
[Installed policy](../qccd/distributed/lean/FeedbackPolicy.lean)

With `--verify-thermal`, Lean checks every addressed ion at the start of every native
two-ion gate on the selected branch. Add `--verify-policy` with the full branch count
to cover every outcome. The thermal model uses the declared elapsed-time heating rate,
intrinsic deposits and MS heat budget. A cooling pulse resets its addressed ions only
at completion, at a reserved site capable of cooling. The proof uses QCCDCert's physical
command clock for arbitrary finite Bell-service durations. The junction/ring machine
has 32 gate-ion entries across eight branches. The four-module machine has 512 across 64.
[Gate-entry theorem](../qccd/distributed/lean/ThermalSafety.lean) ·
[Native operand and cooling-site binding](../qccd/distributed/lean/ThermalBinding.lean)

`--schedule-cooling` also lets the compiler place an independent wait before an installed
cooling pulse. It preserves the existing resource order and favors shorter predicted data-ready
times when choosing dependencies. In a regression on the four-module machine, making the
first T-junction MS gate wait for the second optical channel leaves its nominal clock
unchanged. With a 100 ms service, the simulator finds 4.7235652 quanta on both ions at gate
entry against a budget of 1. One added dependency moves that wait before cooling. The
repaired clock still matches nominal times and both ions enter the delayed gate at zero
quanta. Applying the same additional optical dependency across all 64 branches requires
one guard per branch. The repaired family passes the online dispatch and complete source
channel checks. Its minimum simulated process fidelity is 0.9999999999999987.
The scheduler reports failure if the installed cooling and route cannot support
its repair. Run `python -m pytest tests/test_distributed_thermal.py` to reproduce.

Add `--timing-trials 128 --timing-attempt-limit 64` to replay the selected native branch
with 128 simulated factory histories. Each seed uses the compiler's per-gate random
stream, so competing designs can use matched optical samples. The result records
timeouts, data-ready time, gate and factory overlap, and peak simultaneous gates. Studio
integrates elapsed-time heating on each module and reports thermal violations separately.
QCCDCert independently recomputes the data-ready and final-return times for every
completed sample. The median uses completed samples only.

The compact four-module GHZ star assigns its hub to a four-site linear chain. Two output
ports (C2 and C3) share one preparation lane. Its three leaves are a racetrack, a docked
ring and a second chain. The three-lane GHZ star runs the identical circuit on a racetrack
hub. For seeds 0–31, logical statevector simulation of both designs produced
$(|0000\rangle+|1111\rangle)/\sqrt{2}$. Holding the factory histories fixed in each pair
of runs, the racetrack finished sooner on 29 seeds and tied on three. The median saving was
2.466 ms in the circuit scheduling model. In the calibrated device replay for seed 2,
the chain finished at 11.694246 ms and the racetrack at 9.522696 ms. Both recorded
six-readout branches had ideal process fidelity 1 to numerical precision.
[Compact machine](../qccd/site/compiled/distributed/compact-star.machine.json) ·
[Three-lane machine](../qccd/site/compiled/distributed/star-ghz.machine.json)

### Simultaneous shuttles on a distributed machine

The `joint-shuttles` endpoint policy compiles each factory visit and pulse rendezvous from the
placement left by the preceding stage. It can rotate a mandatory conveyor with all its spectator
ions or move residents together on separate rails. Other work ions keep their assigned places.
The native rule program checks transit occupancy, rail capacity, loop direction and shared
waveforms. The compiler checks absolute-time rules on the scheduled program. The Studio replay
also checks the resulting machine frames.

The route proof minimizes the number of shuttle **events** to each stage's target. A single
event can move several ions. A minimum route to one stage can strand the next one. If this
happens, the compiler retries the complete itinerary from the original entry placement and
records the failed stage alongside the recovery. For example, on a three-trap fork both
outer traps permit measurement but only the right trap permits reset. The compiler routes
directly to the right trap. Requiring measurement on the left and forbidding passage between
the branches after measurement can make the itinerary unreachable under the declared rules.
Search runs separately on each QCCD. Its worst-case placement count grows as the number of
sites raised to the number of local ions, and one placement can admit many simultaneous packets.
[Joint transport theorem](../qccd/distributed/lean/JointShuttles.lean) ·
[Endpoint stage compiler](../qccd/distributed/lean/JointEndpoint.lean)

In the three-qubit GHZ example, two residents start at C0 and C2 on a seven-site chain.
They approach its two-ion gate at C4 before the second resident interacts with a Bell ion from
the factory at C6. The remote partner uses an eight-site racetrack.
[Machine](../examples/distributed/joint-shuttles.machine.json) · [Circuit](../examples/distributed/joint-shuttles.qasm)

For seed 2, the chain uses nine shuttle events and the racetrack uses four. Two chain events each
carry both residents. Recompiling the same input with `--endpoint-routing minimum-moves` gives
eleven single-ion events on the chain and four on the racetrack. Both device schedules finish
at 6.890696 ms. [Play the joint execution](https://qccd.academy/distributed/designs/joint-shuttles/)

```console
python -m qccd.distributed compile-circuit examples/distributed/joint-shuttles.qasm examples/distributed/joint-shuttles.machine.json --seed 2 --out run.json
python -m qccd.distributed native-circuit run.json --out native
python -m qccd.distributed check-endpoints run.json native/native-programs.json --statevector --design design.html
```

To ask a hardware question without compiling a circuit, list the initial sites in ion-ID
order and pin the ions whose final sites matter. The search considers legal moves of all the
ions. With `--max-events`, a depth limit gives a proved lower bound. Exhausting the reachable
placements proves impossibility even if a native program intersperses gates, waits or feedback.

```console
python -m qccd.distributed assess-shuttles examples/distributed/joint-shuttles.machine.json --module 1 --initial S0 S3 --pin 0 S1 --pin 1 S4 --out ring-route.json
python -m qccd.distributed check-shuttles ring-route.json
```

### Minimum shuttle events across a complete endpoint itinerary

Select `--endpoint-routing whole-itinerary` when compiling a circuit, or set
`"endpointRouting": "whole-itinerary"` in its machine description. This policy searches over
both the next required stage and the current placement of every local ion. It may move a
resident in the same packet as a Bell ion when their paths and reservations permit it.
The source pulse order, factory delivery and return obligations, resident homes, and
initial sites are inputs to the search.

Lean proves that any successful plan uses the fewest shuttle events for that entire
endpoint itinerary. A negative result rules out every stage-respecting joint route from
the specified initial placement under the clock-independent routing rules. Every complete
path advances the same number of stages, so minimizing path length minimizes its transport
events. The search has at most `(stages + 1) × sites ^ localIons` states. A projection
theorem also gives the event lower bound for native timed executions, including waits and
feedback, that visit those stages and respect the same reservations. QCCDCert checks the
emitted program with the full native device rules at execution times.

On the seed-2 three-qubit GHZ machine above, planning across stage boundaries changes
the chain from nine to eight shuttle events. The two-QCCD run uses twelve events. The
factory timing, network placement, and optical routing are held fixed in this comparison.
The optimization objective counts packet events. Elapsed time also depends on the lengths
of those packets, factory readiness, and timing dependencies between modules. With the
device clock, data are ready at 6.725696 ms, 0.165 ms earlier than the stage-by-stage
route. At 5.438696 ms the first resident leaves C4 for C3 in the same packet that takes
the Bell ion from C6 into storage at C5. All four readout branches reproduce the three-qubit source channel in the
ideal simulation and pass Lean's complete channel check for this factory history.
[Play both QCCDs and their factories](https://qccd.academy/distributed/designs/whole-itinerary/) ·
[Download the native run, Lean route sources and per-module requests](https://qccd.academy/distributed/whole-itinerary.zip)

```console
python -m qccd.distributed compile-circuit examples/distributed/joint-shuttles.qasm examples/distributed/joint-shuttles.machine.json --endpoint-routing whole-itinerary --seed 2 --out run.json
python -m qccd.distributed native-circuit run.json --out native
python -m qccd.distributed check-endpoints run.json native/native-programs.json --statevector --design design.html
```

[Ordered itinerary proof](../qccd/distributed/lean/JointItinerary.lean) ·
[Measurement dead end and complete machine regressions](../tests/test_distributed_joint_shuttles.py)

### One resident loading for every feedback outcome

`optimize-residents` takes a circuit and a machine before any Bell attempts or measurements.
It fixes the compiler's planned qubit homes, resource order, factory slots, and port bindings.
On each participating QCCD, it considers every assignment of the labelled residents to
distinct eligible sites, reserving the used ports for their work ions. It chooses one
loading that minimizes the largest whole-itinerary shuttle-event count among the module's
herald signs and classical readouts. The output machine orders its eligible sites so
the standard compiler loads the selected configuration.

Lean checks that the local source family contains exactly the QASM programs selected by
all global feedback assignments. It parses every source with QCCDCert and checks
that the native pulse program in the search is its compilation. All feedback branches on
a module use one installed device and calibration table. A positive decision gives
one placement supporting every outcome and a lower bound on the worst branch from every
other eligible placement. A negative decision rules out a common start, even if several
branches might be routable individually. The family size depends on the observations
that can affect the module. The search can still be expensive with many local residents,
eligible sites, or relevant feedback bits.

```console
python -m qccd.distributed optimize-residents input.qasm input-machine.json --out placement.json --machine-out machine.json --requests-dir placement-inputs
python -m qccd.distributed compile-circuit input.qasm input-machine.json --resident-placement placement.json --seed 2 --out run.json
python -m qccd.distributed native-circuit run.json --out native
python -m qccd.distributed check-residents placement.json --run run.json --targets native/native-programs.json
```

The last command rechecks placement, interprets the observed feedback, and checks the
actual starting sites, source, device, route request, and executed packet count. Its bound
applies to the proved local source order and port assignments. A change of either can
require a new analysis. Elapsed network time is a separate measurement.

On the three-qubit GHZ example, the chain admits twelve labelled resident loadings from
C0, C2, C3 and C4. Its minimax choice is C3 and C4 with five shuttle events in each of
four local feedback variants. The racetrack admits two loadings and uses four events
in each of two local variants. The original C0 and C2 chain loading requires eight events.
Seed 2 gives the same data-ready time of 6.725696 ms with either loading.
In 128 paired factory histories at fixed readout, both loadings completed at identical
times. In a separate timing experiment with a hypothetical 0.5 ms Bell service time,
the same change shortened the data-ready time from 2.612 ms to 2.432 ms.

[All-outcome placement theorem](../qccd/distributed/lean/ResidentFeedback.lean) ·
[Minimax search](../qccd/distributed/lean/ResidentItineraries.lean)

### Choosing hardware for uncertain Bell service times

For two compiled designs with matched detector outcomes, `compare-open-service` checks
every finite integer duration above each Bell request’s floor. It binds the comparison
to both QCCDCert native programs and their source-level request identities. It reports the
largest signed difference in each direction for data readiness and final ion return.
A finite answer includes a history attaining it. An unbounded answer supplies a family of
histories and one example exceeding `--probe-ns`. The `--job-minimum JOB NS` option sets a
different floor for an individual source request.

```console
python -m qccd.distributed compare-open-service ladder-star-4.zip ladder-star-1.zip --minimum-ns 750000 --probe-ns 1000000000 --statevector --out comparison.json --proof-out proof.zip
python -m zipfile -e proof.zip replay
python replay/replay.py path/to/QCCDCert
```

The statevector run checks both retimed pulse sequences at the reported witness histories
with reference-entangled input. The comparison holds the two instruction orders fixed.

`select-design` takes any finite nonempty list of native design archives for the same input circuit.
Before observing the service times it chooses the design whose largest extra delay against
the fastest supplied alternative is smallest. The default objective is data ready.
`--objective allReturned` includes the final native operations and work-ion returns.
The selected ZIP contains the original compiled program and hardware description.

```console
python -m qccd.distributed select-design figure-eight-2.zip figure-eight-3.zip --service-ns 750000 15000000 --out selection.json --selected-out selected.zip
```

Each Bell request has an independent inclusive interval of positive integer nanoseconds.
`--job-ns JOB LOW HIGH` overrides one interval. Shared requests use the same service time
and recorded feedback on both machines. Each direct CNOT uses its original source gate index.
For relay circuits the report identifies each additional request by original gate, ordered wire
pair and occurrence inside the checked CNOT expansion. A local CNOT consumes no Bell pair.
Unshared requests vary independently. No distribution over service times is required.

The checker rebuilds the calibrated native clock, rechecks the source execution, and checks
the QCCDCert device timing rules and Bell protocol prerequisites under retiming. It converts
the physical clock to longest-path expressions. To maximize the difference against a rival,
it suffices to raise all service times on a critical path to their upper bounds and lower the
others. Lean proves that the returned witness attains the bound for every pair of designs
and that the selected design minimizes that bound over the supplied set. Studio independently
replays every attaining schedule. The comparison is conditional on the recorded feedback
branch and fixed issue orders. Retry exhaustion, branch probabilities, heat bounds under
retiming, and optimization across all feedback branches require their respective checks.

For the figure-eight GHZ branch, the three-lane hub has worst additional data-ready delay
0.240 ms and the two-lane hub 13.255 ms for service times between 0.75 and 15 ms.
When the first two requests take 0.75 ms and the third takes 15 ms, the two-lane data
are ready at 20.437 ms and the three-lane data at 20.677 ms. The bounds concern any
integer duration in the chosen intervals. The separate 128-seed comparison samples
the physical retry model. [Proof of design selection](../qccd/distributed/lean/DurationComparison.lean)

### Choosing the installed controller before feedback

The same input circuit can run on a four-site chain connected to an eight-site racetrack
or on a T-junction connected to a docked ring. The chain shares one Bell-preparation
lane between two ports. The T-junction has one lane per port. Each Design plays both
modules and their factories on the native clock. To reproduce the comparison from the
two program banks on the Distributed Computation page, run

```sh
python -m qccd.distributed select-design feedback-junction-ring.zip feedback-chain-racetrack.zip --all-feedback 8 --service-ns 750000 15000000 --statevector --out selection.json --selected-out selected.zip --proof-out timing.zip
python -m qccd.distributed check-selection-clocks timing.zip
python -m qccd.distributed check-local-feedback selected.zip --outcomes 101 --statevector --design replay.html
```

The compiler checks each candidate's installed programs, feedback dispatch, declared
gate-entry heat budget and retimed circuit channel. The comparison uses the same herald,
measurement results and service duration for common logical requests in both designs.
The Lean selection theorem chooses one controller before these values are known.
It minimizes the largest extra completion time relative to any supplied candidate.
The receipt contains an attaining outcome and duration vector for every comparison,
for both data readiness and final work-ion return. Studio replays those times independently.

The timing proof ZIP contains each installed program bank, its calibrated native schedule
on every feedback branch, the optimizer inputs and the selected controller. The replay
command reconstructs the native schedules from the banks. Lean checks the module
instructions, resource locks, dependency edges, durations, completion markers and
factory job identities. For each hardware candidate it constructs a complete table of
native programs indexed by the herald and both readouts. The theorem
`ControllerClock.installed_bound` transfers the timing bound to the native programs
for every global outcome, including when two machines observe different subsets of bits.
`ControllerClock.installed_minimax` proves that no supplied installed controller has a
smaller worst-case bound. The comparison shares service durations by the compiler's
mapping of lowered operations to logical Bell requests. [Native timing proofs](../qccd/distributed/lean/ControllerClock.lean)

The four-module parallel-CNOT example also passed native clock binding on all 64
branches of its two simultaneous Bell requests. Its native schedules were regenerated
from the program bank and checked against the published channel witnesses for each herald sign.

In the two-module comparison, the chain and racetrack have zero worst extra delay.
With a 0.75 ms Bell service and feedback bits `000`, their data are ready at 2.901 ms.
The T-junction and docked ring finish at 3.201 ms, attaining their 0.300 ms worst extra
delay. Each circuit requests a single Bell pair, so this example does not exercise
parallel factory production. The figure-eight GHZ experiment above uses three requests.

The bound applies to successful Bell preparations inside the declared integer intervals
and to the supplied controllers. It assumes the calibrated machine and thermal model.
Statevector replay supplies a separate numerical check. Enumerating feedback grows as
eight outcomes per remote operation in each installed controller. Comparing two controllers
uses the union of their observation keys. Exhausted retries and hardware designs outside
the candidate set fall outside this bound. [Lean controller selection](../qccd/distributed/lean/PolicyComparison.lean)

### Matching Bell services across different routings

Selecting hardware now checks the shared service variables against QCCDCert's parsed
original and lowered QASM. A Bell request has three identifying fields: the original
gate's position, its physical CNOT's ordered wire pair, and the number of previous
visits to that pair within this gate. A request exists only when the two data homes
are different. For a routed circuit, the existing bridge checker proves the lowered
CNOT segments implement the original circuit on arbitrary data and reference states.
The source correspondence checker verifies coverage of the native service register,
distinct addresses, and equality of service IDs exactly when the source keys match.
It proves the same correspondence for each herald and measurement bit. A fixed-branch
comparison additionally requires identical sampled bits for shared requests. All-outcome
selection binds the observation register before any results are known.

The direct-link and relay examples use a chain, a T-junction and a racetrack. One CNOT
is shared; the other needs one request with the direct link and four without it. The
machine pages list the playback job, its source gate, the visit number and the ID used
by the optimizer. Use the source packet from the route comparison or any newly exported
all-feedback proof bundle to replay the check independently.

```sh
python -m zipfile -e source-request-routes.zip evidence
python -m qccd.distributed check-source-requests evidence/source-requests.json
```

[Lean request correspondence](../qccd/distributed/lean/SourceRequests.lean)

### Linking native programs across circuit segments

The native sequence compiler accepts an input QASM file and a library of installed feedback controllers. It merges their calibration tables on each module, relocates the native instructions, and chooses a sequence of blocks whose gates cover the parsed circuit in order. Each block can use its own internal parallel schedule. At a boundary, each ion must be at the site expected by the next block, and the work register must denote the same module and port addresses.

Lean checks all signed readouts once for each library block and checks that its controller can issue the native commands using the observations available at the time. Each branch carries its verified native operations ordered by the QCCDCert resource clock for any finite Bell preparation times. Later signs and service times can depend on earlier signed outcomes. Summing the detector branches of the linked execution gives the parsed source channel on arbitrary data and reference systems with initially clean work ions. A separate theorem verifies the minimum sum of worst recorded block durations among exact covers from the supplied library. The cost includes the shuttles issued by the selected programs. [Native composition and optimality](../qccd/distributed/lean/NativeSequence.lean)

For heat, the checker regenerates the model coefficients from each installed program and converts them to common exact units per module. Lean checks that every native two-ion gate meets its gate-entry heat budget across the linked execution, for every signed arm and every finite assignment of Bell preparation times. Each ion accrues idle heat until the last operation on any module finishes the block. The outgoing bound becomes the next block’s input. An unbounded exit can still feed a later gate if intervening cooling establishes a sufficient bound. Local cooling resets only the addressed ions. Replay reports the entry, highest gate-entry and exit heat of each ion, in the Design page and in the command output. The guarantee uses the declared heating, transport and cooling coefficients. [Linked heat proof](../qccd/distributed/lean/SequenceHeat.lean)

The compiler can synthesize a library directly from the input QASM and an editable machine. It resolves data homes for the whole input, then considers contiguous blocks with boundaries on either side of remote calls. Local gate runs can execute in the preceding or following block. The per-block signed-program limit also applies after relay lowering. Repeated words reuse their controllers. Within each compatible set of module and work-port addresses, a forward and backward reachability pass removes candidates that cannot participate in a full cover. The linker compares covers using actual native clocks. When several register configurations admit covers, the compiler keeps the fastest successfully verified candidate.

The machine binding checker reads the same input packet as the quantum checker. It verifies each signed arm against the requested physical design, including the endpoint geometry, optical links, factory lanes and any fixed source-wire home. The compiler may fill in omitted homes and infer the lane-aware port policy. The archive contains the original circuit, machine and installed controllers. An independent replay rebuilds the logical candidates and checks their schedules and seed against the installation before verifying the physical composition. [Machine binding proof](../qccd/distributed/lean/SynthesizedMachine.lean)

The alternating example runs on either a short chain and racetrack or a T-junction and docked ring. Both machines receive the same five-CNOT circuit and the same sampled heralds and readouts. To compile the junction version, use the matching `feedback-junction-ring.machine.json`. For two independently prepared Bell pairs on four QCCDs, use `feedback-parallel.qasm`, `feedback-parallel.machine.json` and a block limit of 64.

```text
python -m qccd.distributed compile-native-sequence examples/distributed/alternating-remote-phase.qasm --machine examples/distributed/feedback-chain-racetrack.machine.json --block-limit 8 --bell-bound-ns 5000000 --out sequence.zip
python -m qccd.distributed check-native-sequence sequence.zip --factory-seed 17 --design replay.html
```

Instead of passing a machine, a caller can provide installed controller ZIPs after the source filename. The same checker verifies either result. For blocks that use different QCCDs or work ports, source synthesis also tries a persistent register. It takes the union of the ports used by compatible source windows. Each block carries the resident ions and these work ions on their original modules. An idle endpoint gets a native program with its register declarations and an empty gate sequence. The route checker checks each work ion’s initial site against its assigned port, including ions unused by that block. The linker checks that every signed exit places each ion at the next block’s entry site. The final gate may leave ions at the gate zone. The heat proof carries elapsed time across each boundary. All blocks share a physical wire map and calibrated machine.

For example, compile `examples/distributed/phase-ghz3.qasm` with `examples/distributed/phase-ghz3.machine.json` and `--block-limit 8`. The first remote CNOT couples the T-junction to the docked ring. A T gate acts on the middle qubit before the second CNOT couples it to the racetrack. On zero input this prepares `(|000⟩ + exp(iπ/4)|111⟩)/√2`. The same program also accepts data entangled with external references.

OpenQASM inputs can use `cz` and `swap` directly. The scheduler expands a CZ into H, CNOT, H and a SWAP into three alternating CNOTs. The sequence archive keeps the original QASM. Lean parses that file using QCCDCert’s qelib definitions and compares its expanded program with the selected native blocks.

On `feedback-parallel.qasm`, an eight-entry block limit produces two blocks on the fixed eight-ion register. They need 16 installed signed programs in total and cover 64 combined outcomes. With a 64-entry limit the optimizer selects one block, allowing the two independent Bell preparations to overlap. With a 5 ms service bound per pair, Lean checks worst completion times of 14.437 ms and 7.451 ms respectively. These bounds include ion returns.

Supplying a Bell service bound prices every signed arm using QCCDCert’s parallel resource clock at that bound. The compiler picks the exact cover with the smallest attainable worst finish over all signed arms and independently varying services within the bound. Independent work can overlap preparation inside each block. The example’s 5 ms bound is a design assumption. Replay reports how many sampled waits exceed it and checks the completion guarantee whenever every request meets it. Omitting the option retains the recorded-time objective. [Bounded service theorem](../qccd/distributed/lean/SequenceBudget.lean)


### Compare machines on the same circuit

The native comparison also screens entry traps shared by resident and factory ions. It first checks the nominal optical network. It then derives an upper bound on resident occupancy from the declared traps, excluding parked work ions, and an upper bound on work ports that can coexist with that occupancy. At fixed homes it uses the number of resident data wires on the module. With free homes it allows all placements and applies the minimum occupancy forced by the available seats on the other modules. An optical relay also needs a resident on each participating module.

Lean rederives these bounds from the original hardware, circuit and placement policy before checking an optical cut. It reads explicit resident-site lists and embedded node-and-segment floorplans. When a named or generator-only layout omits its resident-site list, this screen retains its advertised capacity. An explicit work-port reservation still limits which ports can issue. A positive upper bound leaves the proposal eligible for full native compilation and simulation. The worked example compares two disconnected and two connected proposals on a chain and a ring. [Inspect the entry traps or reproduce all four decisions](https://qccd.academy/distributed/#bell-entry-space) · [Native seat and port bounds](../qccd/distributed/lean/NativeSeatCut.lean)

For an embedded rail graph, the checker can combine shuttle reachability with entry occupancy. It validates the blocked port-to-storage or storage-to-gate legs against the original rails and the QCCDCert paths, then counts how many delivering ports can coexist with the data ions. A reserved work ion still occupies its trap when a rail disconnects it. The three-lane comb example isolates two outputs and requires the data ion to start at the third. Allowing a second starting trap or repairing the spine admits a remote CNOT. Both repairs have replayable native controllers. [Comb comparison](https://qccd.academy/distributed/#comb-factory-entry) · [Delivery and occupancy theorem](../qccd/distributed/lean/RailSeatCut.lean)

Pass alternative machine descriptions to the native compiler to compare QCCD geometries, data homes, port allocations and factory sizes under a common Bell preparation bound. Each compiled candidate gets its own native controller library. Lean checks the source channel and prices each selected native schedule on its own hardware. The winner minimizes worst-case completion time across the submitted candidates. Its downloadable archive opens in the shared Design player.

Hardware search also accepts a mixture of connected and optically infeasible designs. For fixed homes, Lean can certify that a required source CNOT crosses an optical cut. For free placement, it checks that the interacting wire groups cannot be packed into the available resident seats of the optical components. The checks use the original machine and source, before reserving ports or inserting relays. Both obstructions apply to the compiler's gate-by-gate remote-CNOT and bridge model. A machine that passes this screen must still compile and pass the native checks. A compilation error without an optical impossibility proof stops the comparison. [Optical cut binding](../qccd/distributed/lean/OpticalCutBinding.lean)

The submission checker replays each exclusion and recomputes the worst times from the installed clocks. Its result contains one time or a null entry per original proposal. `selectedInput` gives the winner's zero-based position in that list. `selected` indexes the compact list of compiled programs. When every design has a certified cut, the result is `infeasible` with no winner. New machine comparison archives include the input circuit, an ordered list of filenames, every editable machine in `machines/`, the cut certificates and each compiled program. Passing the original JSON files to `check-native-codesign --machines` also checks their content and order. [Original submission theorem](../qccd/distributed/lean/CodesignSubmission.lean)

The Bell-state example submits a disconnected chain and racetrack with fixed homes, the connected pair, a disconnected pair with free homes, and a connected junction and ring. Their bounded native completion times in that order are `[null, 7151000, null, 7451000]` ns with a 5 ms Bell service bound. The free-home cut depends on each component having just one resident seat. [Play the working machines or reproduce all four decisions](https://qccd.academy/distributed/#bell-link-submission)

Use `codesign-native-sequence --machines ... --minimize-relay-pairs` to search qubit homes on every proposed machine before comparing native completion times. This option releases the submitted homes and selects bridge routing for every proposal. The comparison keeps the original JSON files and records the placement policy. To search only particular machines, omit the flag and give those machines bridge routing, no fixed homes, and `"relayPlacementObjective": "bell-pairs"`. Other machines retain their specified routing and placement constraints.

Lean checks optical impossibility with the same placement freedom used by synthesis, matches the installed hardware against each proposal, and reports the final data homes in submission order. It counts the factory requests from the installed clocks across all signed branches, including repeated blocks. The coverage report gives the pair counts in `bellPairs` and the zero-based indices of the Pareto frontier in `paretoInputs`. A proposal is on this frontier if no other submitted controller uses fewer pairs at the same or lower worst completion time, or finishes sooner with the same or fewer pairs. Equal-cost proposals are retained. The winning time is the minimum across the resulting native schedules at the common service bound. [Placement-aware hardware verification](../qccd/distributed/lean/PlacedSubmission.lean)

The disconnected Bell example compares one seat on either side of a missing link with two seats on the chain. The second machine can prepare the state locally in 0.825 ms with zero optical requests. Recompile from the two original JSON files, check the selection, then replay the exported program on both QCCDs. [Play the design and download the comparison](https://qccd.academy/distributed/#bell-seat-placement)

```sh
python -m zipfile -e bell-seat-submission.zip seats
python -m qccd.distributed codesign-native-sequence seats/input.qasm --machines seats/machines/0.json seats/machines/1.json --minimize-relay-pairs --block-limit 8 --bell-bound-ns 5000000 --out rebuilt.zip
python -m qccd.distributed check-native-codesign rebuilt.zip --machines seats/machines/0.json seats/machines/1.json --selected-out local.zip
python -m qccd.distributed check-native-sequence local.zip --simulate-all 1 --design design.html
```

Direct routing requires each normalized CNOT to run on one module or across a single optical link with a pair slot at each end. For fixed homes, the checker identifies a missing interaction. With free homes, Lean's `search_iff` proves that its finite search succeeds exactly when a placement satisfies the declared capacities and direct interactions. The proof uses QCCDCert's existing machine predicate, job admission and optical adjacency. A successful topology test still requires native compilation, shuttle verification and scheduling. A mixed hardware submission keeps the original indices for direct exclusions, optical cuts and installed schedules. [Placement proof](../qccd/distributed/lean/DirectPlacement.lean) · [Submission checker](../qccd/distributed/lean/DirectSubmission.lean)

The triangle graph-state example uses a four-site chain, an offset pair of T-junctions and a docked ring. Their Bell factories have one, two and one preparation lanes. On an optical line, a four-CNOT relay implements the closing graph edge and restores the intermediate qubit. Adding a third optical link permits a direct CNOT. Each Reproduce archive includes the editable machine and native programs. The comparison also includes separate direct-only line exclusions for fixed and free homes. [Play both three-QCCD designs](https://qccd.academy/distributed/#triangle-network)

### Minimize Bell demand before scheduling

`optimize-pairs` searches all data homes for the gate-by-gate direct compiler. Each occurrence of a CNOT across modules costs one accepted Bell pair, including the three CNOTs in a lowered SWAP. Local gates cost zero pairs. An existing placement supplies a starting point. The optimizer keeps the forecast scheduler’s suggested placement if it already reaches the minimum. Factory service times and detector outcomes are absent from the search.

For explicit endpoints, the resource model distinguishes the resident seats available for a local-only register from those still available when the module needs a connected work port. Reserved native work ports are respected. For abstract modules the declared capacity and pair slots determine those limits. Replay recomputes them from the original hardware. Lean checks a legal witness and excludes every cheaper placement. With one seat per module it can prove the exact charge without enumerating permutations. If the instance is infeasible, the same search checks that no eligible register exists. The proof covers direct schedules preserving the normalized interaction stream and fixed qubit homes throughout execution. Native shuttles, thermal constraints, gate semantics and completion times use their respective downstream checks. [Bell placement and admitted schedule theorems](../qccd/distributed/lean/PairPlacement.lean)

```text
python -m qccd.distributed optimize-pairs input.qasm machine.json --out placement.json --machine-out placed.json
python -m qccd.distributed compile-circuit input.qasm machine.json --pair-placement placement.json --seed 2 --out run.json
python -m qccd.distributed check-pairs placement.json --run run.json
python -m qccd.distributed compile-native-sequence input.qasm --machine machine.json --pair-placement placement.json --seed 2 --block-limit 8 --bell-bound-ns 5000000 --shuttle-search repair --out controller.zip
python -m qccd.distributed check-pairs placement.json --native controller.zip
```

The hardware example gives the middle QCCD a second data seat. Moving two repeatedly interacting wires there changes four remote calls into two. The native compiler can then optimize block scheduling at these homes under a Bell service bound. The 64-module example checks each of the 63 preparations in the sampled GHZ schedule against its minimum. [Play the comparison and reproduce the larger run](https://qccd.academy/distributed/#minimum-bell-pairs)

For repeated circuits, `--repeat-unit` applies the same reusable source window to every machine. On machines with joint shuttle routing, the default search also prices complete itineraries and returns to the entry traps. Pass `--shuttle-search repair` to reproduce the earlier strategy that generates returning controllers after a failed join. Both options apply when compiling machine descriptions.

`--all-windows` asks either `compile-native-sequence` or `codesign-native-sequence --machines` to consider every nonempty contiguous interval of the placed source that fits the signed-program limit. For bridge routing the compiler first expands the optical hops. Lean parses that stream and uses the submitted data homes to count remote CNOTs. An interval with $r$ remote calls fits a block limit $L$ exactly when $8^r \le L$. This includes local-only blocks before, between and after remote calls. The default compiler first tries cuts near remote calls and widens the search after a recoverable failure to find a usable library or physical join. A requested repeating unit retains its fixed boundaries.

The downloadable sequence records the source-window proof, interval count, placement-bound input fingerprint and checker fingerprint in `synthesis.windowSearch`. Replay regenerates the intervals before validating the selected native programs. An input with $n$ gates can have $n(n+1)/2$ distinct intervals. Identical gate words reuse their compiled programs. The interval theorem guarantees coverage at the source partition stage. Physical feasibility still depends on producing calibrated controllers on the supplied hardware and finding compatible placements at their joins. A timed-out calibration sample by itself supplies no hardware infeasibility proof. [Lean interval theorem](../qccd/distributed/lean/NativeWindows.lean)

When the machine leaves its work ports open, the compiler also searches the port reservations needed across block boundaries. Lean checks each candidate block's scheduled factory jobs, matches its normalized gates against the source, and accumulates the union of its actual (module, port) pairs. At each source boundary the search merges identical unions. The final row contains exactly the reservations arising from complete partitions into these admitted blocks for those data homes and calibration samples. Native pulse synthesis then checks physical placement, returns and timing. A machine with an explicit `reservedWorkPorts` keeps the supplied reservation. [Lean reservation theorem](../qccd/distributed/lean/RegisterFamilies.lean)

For each reservation the compiler asks Lean which admitted programs can occur on a complete partition that fits its ports. It builds one table over the source and one over the reversed source and reversed block gate lists. A matching block needs a feasible prefix, its own factory ports, and a feasible suffix. The reverse table describes suffix availability only. Native execution uses the original gate order. The resulting library includes a program if at least one occurrence can be used, even when another occurrence cannot. The theorem covers any admitted program list and parsed source, including duplicates, empty input and uncovered input. It also proves the original reservation-table check always succeeds on admitted data. [Lean library construction and totality](../qccd/distributed/lean/RegisterLibraries.lean)

For a three-QCCD fanout, leave the racetrack outputs unreserved. One split reuses its S2 output for both deliveries. Another partition needs S2 and S6 together. Both leaf chains use C3. The example has six source intervals under a 64-program block limit. The JSON plan includes the original QASM, machine, sampled jobs and Lean receipts. The two commands below regenerate the plan and check it against the original inputs.

```sh
python -m qccd.distributed plan-native-registers factory-fanout.qasm --machine fanout-open.machine.json --block-limit 64 --out ports.json
python -m qccd.distributed check-native-registers ports.json --source factory-fanout.qasm --machine fanout-open.machine.json
python -m qccd.distributed reuse-native-registers longer-fanout.qasm ports.json --proof-out longer-fanout-proof.zip
```

`plan-native-cover --capacity` checks what the installed **native** blocks can join across all signed exits. It accepts either kind of evidence. A finite bound includes a physical path attaining that many normalized source gates and a bound on every legal continuation from each block. A productive cycle includes a path that rejoins its own first block on every feedback outcome and adds at least one gate. Lean proves that the cycle's gate word has a physical cover at every repetition count. This check counts attainable source length. A requested circuit still goes through source matching, timing, quantum semantics and thermal verification.

For the S2/S6 fanout library the attained maximum is three gates. For the S4/S6 library with a return controller the three-gate word can repeat indefinitely in the placement model. An exported proof carries the archived native arms, the exact input circuit and the Lean checker. [Inspect the two physical libraries](https://qccd.academy/distributed/#physical-block-reuse)

```sh
python -m qccd.distributed plan-native-cover fanout-register-two.zip --source longer-fanout.qasm --capacity --proof-out physical-joins.zip
python -m zipfile -e physical-joins.zip physical-joins
python physical-joins/replay.py PATH_TO_QCCDCert
```

For circuits that repeat a native schedule, `check-native-sequence --heat-cycle` also proves a gate-entry heat bound for arbitrary positive repetition counts. Specify the library indices for one lap and optionally the blocks that run afterward. The checker replays two full laps and the tail on the installed signed programs. For each physical ion it requires equal boundary heat ceilings after the first and second lap. Lean then proves safety for every repetition count, signed path and finite assignment of factory service times in the thermal model. A missing finite idle-heat ceiling is allowed only when the subsequent gates still satisfy their budgets.

The 32-round fanout benchmark sends 64 Bell pairs to gates on three QCCDs. Reserving S2 at the hub uses six physical ions. Reserving S4 and S6 uses seven and allows two pairs in preparation together. For each controller, Lean checks the native block joins, the 96-gate source channel over all $2^{192}$ signed outcomes, and the whole-run heat bounds. With each Bell preparation limited to 5 ms, the certified completion bounds are 448.466 and 310.066 ms respectively. The 64 paired timing simulations (seeds 0–63) give median completion times of 321.126 and 274.485 ms. Every trial includes at least one preparation longer than 5 ms. The simulations replay those longer waits. The thermal proof permits all finite preparation times. [Play the two 32-round controllers and download their proofs](https://qccd.academy/distributed/#fanout-32-rounds)

```sh
python -m qccd.distributed check-native-sequence fanout-return-parallel.zip --heat-cycle 1 --heat-tail 0 --heat-proof-out repeat-heat.zip
```

Add `--proof-out register-proof.zip` to the replay command to export the matched source stream, placed machine, admitted programs, checker sources and receipt. When a plan has several placement groups, `--group N` selects the zero-based group. Extract the ZIP and run `python replay.py /path/to/QCCDCert` from the extracted directory to recheck that library directly in Lean. Plans with preassigned work ports skip the inferred reservation search. [Inspect the fanout libraries](https://qccd.academy/distributed/#register-library-blocks)

The two-QCCD Bell example uses a chain and a racetrack with one reserved output each. The library contains a Hadamard, a remote CNOT and their combined block, with ordinary and return-to-entry routes. For Bell services of at most 5 ms, a physical split costs 7.466 ms and the combined block costs 7.151 ms. In the combined block the factory starts at 0.300 ms, alongside the first of three 5 µs Hadamard pulses. The split starts a second 0.300 ms cooling stage after the Hadamard. Open the Design to see which source gates each controller covers and inspect the factory during playback. [Play and reproduce the comparison](https://qccd.academy/distributed/#native-source-windows)

```sh
python -m zipfile -e bell-source-windows.zip inputs
python -m qccd.distributed compile-native-sequence inputs/input.qasm --machine inputs/machine.json --all-windows --block-limit 8 --bell-bound-ns 5000000 --seed 2 --out bell.zip
python -m qccd.distributed check-native-sequence bell.zip --source inputs/input.qasm --machine inputs/machine.json --simulate-all 8 --design design.html
```

```sh
python -m qccd.distributed codesign-native-sequence examples/distributed/alternating-remote-phase.qasm --machines examples/distributed/feedback-chain-racetrack.machine.json examples/distributed/feedback-junction-ring.machine.json --block-limit 8 --bell-bound-ns 5000000 --out comparison.zip
python -m qccd.distributed check-native-codesign comparison.zip --selected-out winner.zip
python -m qccd.distributed check-native-sequence winner.zip --factory-seed 17 --design design.html
```

For open-ended shuttles, the block optimizer tracks the previous block’s possible exit placements at every suffix of the circuit. A continuation must accept every signed exit. The initial block supplies the physical entry placement and the final block supplies the physical output placement. Lean recomputes both from QCCDCert instructions and checks the chosen cover against all physically composable alternatives in that library. [Placement proof](../qccd/distributed/lean/PlacementCover.lean) · [Hardware selection proof](../qccd/distributed/lean/NativeCodesign.lean)


### Minimize Bell demand with optical relays

`compile-circuit --minimize-relay-pairs` searches data homes and routes each CNOT through the optical network. It evaluates placements with the existing parallel scheduler, choosing the smallest Bell demand and using forecast time to break ties among the candidates it evaluates. On larger inputs it checks further assignments whose partial Bell demand could still improve the best count. A machine with free homes can also request this objective through `"relayPlacementObjective": "bell-pairs"` in the bridge routing profile.

Every completed bridge circuit reports a fixed-home Bell lower bound. The pair optimizer also asks Lean to check a bound over all static data placements. Use `check-circuit --all-relay-homes` to request this independently on an existing execution. For example, reproduce the five-module circuit with mixed preparation widths using the following commands.

```sh
python -m qccd.distributed compile-circuit examples/distributed/relay-and-independent-cnot.qasm examples/distributed/relay-and-independent-cnot.machine.json --minimize-relay-pairs --seed 2 --out placed.json
python -m qccd.distributed check-circuit placed.json --all-relay-homes --statevector --stabilizers
```

On this example the original homes `[0,2,3,4]` consume five pairs. Assigning the data to `[0,1,3,4]` lets each of the two CNOTs use a direct optical link. The compiled circuit consumes two pairs, the verified minimum over all homes and four-sweep routes. Reference-entangled replay gives process fidelity within 10⁻¹⁰ of one.

The native compiler can perform placement and controller synthesis in one command. To reuse the completed schedule above, substitute `--relay-run placed.json` for `--minimize-relay-pairs`. The archive carries the original hardware in `input-machine.json`, the selected hardware in `machine.json`, and the completed logical schedule in `relay-run.json`.

When that native placement search receives explicit `reservedWorkPorts`, it uses the `reserved-ports` relay policy. An optical edge can participate only when both modules can issue a request on their reserved work ions. The shortest-hop router balances traffic across eligible equal-length paths and applies the condition to newly introduced relay residents. The same policy is available through `compile-circuit --route-indirect --relay-policy reserved-ports`; its run records the policy for deterministic replay. Lean checks both slot addresses of each admitted request against the corresponding modules, and the native checker separately checks the installed signed controller arms. [Reserved relay leases](../qccd/distributed/lean/ReservedRelayPorts.lean)

When the reserved-port search detects a certified cut, `--explain-infeasible cut.json` saves the obstruction for replay with `check-circuit cut.json`. A native seat cut reports `residentCapacity` and `portUpperBounds` in module order. A zero port bound can occur even on a connected optical link.

```sh
python -m qccd.distributed compile-native-sequence examples/distributed/relay-and-independent-cnot.qasm --machine examples/distributed/relay-and-independent-cnot.machine.json --minimize-relay-pairs --block-limit 64 --bell-bound-ns 5000000 --out controller.zip
python -m qccd.distributed check-native-sequence controller.zip --simulate-all 64 --factory-seed 17 --design design.html
```

Replay reconstructs the installed controllers and checks every signed arm's physical factory events against the logical job indices. Independent preparations may issue out of order. If a block is reused, its next occurrence has a new offset in the lowered circuit. The global request list must match for every possible choice of arms. Supply `--relay-run` to `check-native-sequence` to perform the same comparison on a previously built controller. [Physical request proof](../qccd/distributed/lean/NativeRelayCost.lean)

The verifier checks an optical distance witness against every link with ports and resident capacity at both ends. A local CNOT consumes zero pairs, a direct remote CNOT consumes one, and a path of `d >= 2` optical hops takes `4(d-1)` pairs in the four-sweep protocol. The proof also bounds routes with additional local steps. Lean reparses the original circuit, reconstructs each relay word, applies the QCCDCert admission predicate to the scheduled jobs and counts the actual preparations. Alternative routes may use different or additional relay residents.

`relayConsumption.scheduledPairs` counts the actual pairs. `lowerBound` applies to the selected data homes. `allHomes.lowerBound` also permits reassigning the data. Each `attained` flag reports whether the execution reaches the corresponding bound. Endpoint layout and reserved ports can prevent attainment. The proof covers gate-by-gate four-sweep compilation with static data homes. A separate native verification checks pulse timing, shuttles and the quantum channel. [Fixed-home proof](../qccd/distributed/lean/RelayCost.lean) · [Free-placement proof](../qccd/distributed/lean/RelayPlacementCost.lean) · [Optical line and triangle](https://qccd.academy/distributed/#triangle-network)

### A relay and an independent CNOT on the same clock

In `examples/distributed/relay-and-independent-cnot.qasm`, one CNOT crosses two optical hops through a relay and the other runs on a separate link. The machine file places the four data qubits on five QCCDs, with preparation widths of 2, 1, 3, 1 and 1 lanes. Both compilations below use the same geometry, the same five Bell-pair requests and the same four source wires.

```sh
python -m qccd.distributed compile-native-sequence examples/distributed/relay-and-independent-cnot.qasm --machine examples/distributed/relay-and-independent-cnot.machine.json --block-limit 64 --bell-bound-ns 5000000 --out parallel.zip
python -m qccd.distributed check-native-sequence parallel.zip --factory-seed 17 --design parallel.html
```

With a limit of 64 signed programs per block, three blocks suffice and two pairs can be prepared together. Recompiling with `--block-limit 8` gives a five-block schedule with one pair in preparation at a time. For a Bell service bound of 5 ms, the verified worst completion times are 29.173 ms and 36.755 ms respectively, over all 32,768 signed outcomes. In the separate seed-17 simulation, one preparation took 8.205 ms. The observed completion times were 27.096 ms and 31.655 ms. Both reference-entangled simulations gave unit process fidelity to numerical precision.

### Factory width, placement and output choice

Each endpoint in `machine.json` can name a Studio architecture or supply its own trap graph. Its ordered ports bind Bell slots to physical traps. Its row of `factoryLanes` assigns each port to a preparation lane. Ports on the same lane share preparation capacity. For the six-module GHZ experiment, the three downloadable machines keep their ports, geometries and optical links fixed and redistribute four lanes between a figure-eight and a comb. Each archive includes the editable machine, the circuit, the native instructions and the certificate for its recorded execution. [Compare the three lane allocations](https://qccd.academy/distributed/#two-hub-factories)

The circuit compiler accepts an optional positive integer `factorySearchLimit` in the machine or `--factory-port-search` on the command line. For the searched gate order, it expands eligible port choices up to this assignment budget and scores the resulting schedules at the modeled mean pair preparation time. Lean replays all assignments in the reported domains. A complete search covers every eligible assignment for that gate order under the work-register policy. A bounded search certifies the minimum within the displayed domains. [Port assignment theorem](../qccd/distributed/lean/PortDispatch.lean)

```sh
python -m qccd.distributed compile-circuit examples/distributed/returning-fanout.qasm examples/distributed/figure-eight.machine.json --factory-port-search 128 --plan-only --out plan.json
python -m qccd.distributed check-circuit plan.json
```

For four requests on the figure-eight, searching all 81 assignments lowers the circuit forecast from 10.785 to 9.469 ms. The earliest-ready assignment finishes sooner in all 128 matched native timing simulations. With gate readouts fixed and each service between 0.75 and 15 ms, its certified worst delay relative to the faster of these two native schedules is zero. [Compare both native replays](https://qccd.academy/distributed/#factory-port-dispatch)

### Synthesize hardware from a total Bell lane budget

Supply one machine template and the total number of lanes that feed its installed ports. Each candidate preserves the QCCD floorplans, loading ports, storage, gates and optical links. The compiler replaces the template's `factoryLanes` field. Lane IDs start at zero independently at each module in order of first port use. Lean proves that relabeling preserves which ports share a lane and that the generated family contains exactly the legal assignments at the requested budget. A module with zero loading ports uses zero lanes. [Wiring proofs](../qccd/distributed/lean/FactoryBudget.lean)

```sh
python -m qccd.distributed codesign-native-sequence examples/distributed/reverse-cnot.qasm --machines examples/distributed/two-ports-per-hub.machine.json --factory-lane-budget 3 --wiring-limit 2 --block-limit 8 --shuttle-search repair --bell-bound-ns 5000000 --out portfolio.zip
python -m qccd.distributed check-native-codesign portfolio.zip --machines examples/distributed/two-ports-per-hub.machine.json --factory-lane-budget 3 --selected-out winner.zip
python -m qccd.distributed check-native-sequence winner.zip --simulate-all 8 --factory-seed 17 --design design.html
```

The optional wiring limit stops compilation before it generates native programs if the complete family exceeds the requested size. Every enumerated machine must contribute a checked native controller or a certified infeasibility result before the compiler publishes a selection. An empty wiring family has its own replayable hardware certificate. The hardware winner minimizes the verified worst completion time among the generated controllers under the supplied upper bound on Bell service.

For native archives that have already been compiled, `select-design --factory-template template.json --factory-lane-budget N` binds the timing comparison to every canonical wiring in the generated order. Its default comparison holds gate readouts fixed. Add `--all-feedback MAX_BRANCHES` to compare installed feedback policies over every signed outcome. In both cases the timing criterion is the worst delay relative to the fastest candidate at matching preparation durations. [Six-module wiring comparison](https://qccd.academy/distributed/#two-hub-port-wirings)

For an independent all-feedback replay, save the timing proof with `--proof-out timing.zip` and run `python -m qccd.distributed check-selection-clocks timing.zip --factory-template template.json --factory-lane-budget N`. The checker reconstructs the controllers and their timing bounds and checks the supplied template and budget against the wiring family.

The native wiring portfolio rechecks the candidate machines and their signed controller clocks together. For a fixed template and lane budget, Lean proves that every canonical port wiring has either a checked obstruction or a submitted native completion bound at least as large as the winner's. A portfolio with no winner accounts for every legal wiring. Replaying the archive also validates each controller against its source using QCCDCert. The timing guarantee assumes the declared Bell service bound and applies to the generated controllers.

The selected-controller checker retains the actual typed banks obtained from checking the local programs. Its `SelectedController.accepted` theorem quantifies over every successful file check. The witness identifies the parsed source, the selected machine and the bounded cost. For every herald history, service assignment, gate parameter and input with clean work ions, the selected controller's quantum channel agrees with that source, including when the input is entangled with extra reference wires. For routed circuits the proof uses the original source before relay lowering. The timing result bounds each modeled execution under the declared service limit by every finite comparison cost. Full archive replay independently rechecks every competing native archive. The standalone witness carries the competitors' clocks and the winner's pulse programs.

The full comparison also has a standalone proof. `ControllerPortfolio.accepted` binds each input position to its checked cut or pulse program. Every finite candidate implements the same source on its own declared hardware. For a factory template, each legal lane assignment at the requested budget has a corresponding row, up to lane renaming. `ControllerPortfolio.optimal` bounds each modeled execution of the selected controller by every finite candidate’s native block-sum bound. `ControllerPortfolio.no_controller` covers a comparison with no finite candidate. The search space is the submitted machines or the specified wiring family. Completeness of native program synthesis on arbitrary feasible machines remains open.

Run `python -m qccd.distributed check-native-codesign comparison.zip --portfolio-proof proof.zip` to export the original input and every competing pulse program with the Lean checker. Extract the bundle and run `python replay.py /path/to/QCCDCert` from its directory.

Given individual native archives, `python -m qccd.distributed prove-compiled-controllers input.qasm first.zip second.zip --out proof.zip` checks their pulse programs against the common source and recomputes the ranking in Lean. This also compares programs with different relay expansions. On the five-QCCD example, the original placement uses five pairs and the optimized placement uses two. The verified programs cover 32,768 and 64 signed outcomes, respectively.

New machine and precompiled-controller portfolios contain `selected-controller.json` when there is a winner. For a lane-budget portfolio this file is in the inner `native.zip`. Use `check-native-codesign --source ORIGINAL.qasm --machines ...` to bind replay to the caller's source file and hardware. The selected native archive also accepts `check-native-sequence --source ORIGINAL.qasm --machine ORIGINAL_MACHINE.json`. The machine argument here identifies the individual machine submitted for synthesis. The outer portfolio accepts the wiring template.

```sh
python -m qccd.distributed check-selected-controller selected-controller.json --source original.qasm --bundle-out proof.zip
python -m zipfile -e proof.zip proof
python proof/replay.py /path/to/built/QCCDCert
```

The last command runs Lean directly. It checks the source fingerprints, builds the distributed proof modules in the supplied QCCDCert environment, evaluates the checker on the exported witness, and compares its result with the receipt. [Reproducible chain-and-racetrack example](https://qccd.academy/distributed/#controller-selection)

### Heterogeneous wheel network

The five-QCCD example places an H-tree at the hub and a comb, racetrack, chain and figure-eight on the rim. Each module has its own endpoint geometry, loading ports and factory lane map. The mixed design uses four, three, two, one and two preparation lanes. The comparison design uses one per module. Both run `wheel-graph.qasm` with matching herald histories for all eight pair requests and matching gate readouts at seed 2. Peak concurrency was five versus two pairs in preparation. The mixed design finished in 30.185 ms and the single-lane design in 37.897 ms. [Play the wheel and compare timing](https://qccd.academy/distributed/#wheel-factories)

The numerical replay checks the graph-state amplitudes. For Clifford inputs, `check-circuit --all-bell-signs` also checks the logical channel with reference qubits. Each accepted Bell phase supplies an independent symbolic bit to the stabilizer tableau, shared with its correction. Each remote gate contributes two fresh measurement bits. In the wheel example, one symbolic replay covers all 24 bits. The physical timing comparison fixes gate readouts and varies the eight preparation durations.

The six-QCCD GHZ controller uses a figure-eight and comb with two lanes each, and four one-lane outer modules. QCCDCert checks the emitted programs and the distributed Lean checker composes the three selected feedback blocks. The resulting source-channel theorem covers all 32,768 signed branches. Its completion bound is 22.333 ms under a 5 ms bound per Bell request. The seed-17 simulation took 18.959 ms. [Play or reproduce the six-QCCD controller](https://qccd.academy/distributed/#two-hub-signed-ghz)

### Which circuits can an installed controller library compile?

`plan-native-cover PROGRAM.zip --alphabet A.qasm B.qasm --proof-out language.zip` checks every finite concatenation of the declared source fragments, including the empty circuit. Each fragment uses the program's data width. For a routed program the fragments describe the routed gate stream. The archive supplies the signed native controllers, their hardware and their physical entry and exit sites. The linker can choose the first block's entry placement. After that, every possible signed exit must match the next entry. A native block can cross a fragment boundary. A block containing only transport can also join two gate-bearing blocks.

A successful archived check includes a replayable Lean theorem for the executable minimum-cost search and the quantum channel of its returned native controller. The price is the sum of the chosen blocks' peak durations, using the requested Bell-service bound when supplied. The channel result allows arbitrary finite Bell waits, ideal calibrated gates, clean work ions, data entangled with reference qubits, and feedback depending on previous outcomes. Gate-entry heat for a particular compiled circuit is checked separately. If some fragment sequence has no legal physical cover, the checker verifies that counterexample. Extract either proof archive and run `python replay.py PATH_TO_QCCDCert` to check the witness against the recorded Lean sources.

The two-qubit Fourier example installs H, T and T† on either data ion, both directions of CNOT, and alternatives that combine neighboring gates. Its chain and racetrack share a single optical link. The ten-gate Fourier source uses five remote CNOTs. The two-ion gate alphabet suffices for arbitrary two-qubit Clifford+T circuits. On the three-QCCD open fanout library, the fragment H(q0), CNOT(q0,q1) works once, but its physical exit cannot start another copy. [Play and reproduce the two examples](https://qccd.academy/distributed/#universal-native-library)

`check-native-sequence PROGRAM.zip --library-heat --heat-proof-out heat.zip` checks a boundary heat invariant for each calibrated ion across every signed arm of every installed block. A successful check proves gate-entry safety for arbitrary finite block sequences and Bell waits in that model. Failure means the checker did not find a uniform invariant among its candidate bounds. The ordinary circuit-specific heat check is still available. In the Fourier installation, each of the four ions passes even with an unbounded heat ceiling at block boundaries because its native plans enforce the required cooling before heat-sensitive gates. The independent numerical replay reconstructs each signed native block on reference-entangled inputs and composes all 32,768 paths against the analytic Fourier matrix.

Compile a different two-qubit QASM source using the exact controllers in the download:

```sh
python -m qccd.distributed compile-native-sequence my-circuit.qasm --library two-qubit-fourier.zip --out compiled.zip
python -m qccd.distributed check-native-sequence compiled.zip --library-heat --factory-seed 17 --design design.html
```

The compiler regenerates the signed native arms from the embedded controller archives, checks their identity, and prices the new circuit using the library's Bell-service bound. Supply `--bell-bound-ns` to change that bound.

### Reuse a controller library across optical relays

`compile-native-sequence --library` accepts an input with fewer logical wires than the installed register. If a direct native cover is unavailable, the linker tries optical paths through resident wires, respecting the installed loading ports. The four-sweep CNOT construction restores the relays even when they contain data entangled with a reference. Use `--route` to select the same per-gate lowering used by the library coverage proof.

```sh
python -m qccd.distributed plan-native-cover two-qubit-fourier.zip --clifford-t --proof-out basis.zip
python -m zipfile -e basis.zip proof
cd proof
python replay.py PATH_TO_QCCDCert
```

For a positive full-basis result, Lean checks H, T and T† at each logical address and CNOT in both directions between every pair of distinct addresses. The theorem covers every finite circuit over that normalized basis on the certified register. Its cost guarantee compares legal covers by installed native blocks for the chosen lowering and timing objective. For a declared fragment library, `--route --alphabet frag1.qasm frag2.qasm` checks every concatenation of those fragments. A reported missing expansion applies to the chosen routing.

To synthesize controllers on an editable machine, run the builder on the input circuit and request a separate coverage proof. The submitted machine specifies each module's floorplan, ports, lane assignments and optical neighbors.

```sh
python -m qccd.distributed build-native-library examples/distributed/relay-toffoli.qasm --machine examples/distributed/phase-ghz3.machine.json --bell-bound-ns 5000000 --block-limit 8 --out program.zip --proof-out coverage.zip --heat-proof-out heat.zip
python -m qccd.distributed check-native-sequence program.zip --factory-seed 17 --design design.html
```

### Compile a circuit across installed machine designs

The candidates can use different QCCD floorplans, optical graphs, factory lanes, data registers and work ions. Supply each controller archive with its coverage witness to reuse a proof for the full Clifford+T basis. The input circuit can differ from the circuit used to build either library.

```sh
python -m qccd.distributed compile-native-portfolio my-circuit.qasm --candidate toffoli-line.zip toffoli-line-basis.zip --candidate toffoli-triangle.zip toffoli-triangle-basis.zip --heat-proofs toffoli-line-heat.zip toffoli-triangle-heat.zip --out chosen.zip --proof-out choice.zip
python -m qccd.distributed check-native-sequence chosen.zip --source my-circuit.qasm --factory-seed 17 --design design.html
python -m zipfile -e choice.zip evidence
cd evidence
python replay.py PATH_TO_QCCDCert
```

With `--heat-proofs`, the compiler regenerates each candidate’s native thermal calibration. Lean checks a gate-entry invariant for every ion across all finite sequences of its installed blocks, then checks the winning program’s exact block order. `LibraryCodesignHeat.selected_heat_safe` applies to all feedback outcomes and arbitrary finite Bell waits under those calibrations. The Bell-service cap is an assumption for comparing completion times. The emitted program embeds the selection witness so the ordinary sequence checker can replay it.

For a family with full coverage, `LibraryCodesign.choose_correct` proves that the compiler produces a program for every finite input over the covered basis. Its signed quantum channel agrees with the source circuit on arbitrary resident data and reference systems with the work ions initially clean. `LibraryCodesign.budget_exact` gives an attainable worst-case time for the selected serial sequence of blocks. The CLI rechecks the native controllers and compares the emitted order, register size, remote calls and cost with the Lean result. Use `--bell-bound-ns` to compare the entire family at a common service bound.

### Compare partial native installations

Pass `--native-library ARCHIVE` for each installed signed controller library. A mix of native installations and `--candidate ARCHIVE COVERAGE` entries retains command-line order. The compiler also enters circuit-specific search when a coverage witness omits the full input basis. Use `--circuit-specific` to request it for complete libraries.

```sh
python -m qccd.distributed compile-native-portfolio outer-module-cnot.qasm --native-library triangle-two-instructions.zip --out result.zip --proof-out selection.zip
python -m qccd.distributed check-native-portfolio selection.zip --source outer-module-cnot.qasm
```

Lean enumerates simple resident-wire paths on adjacent directed CNOT edges present in the installed blocks. Each path must preserve the original quantum channel and use the declared optical connections. The compiler matches those paths and the supplied source fragments against native blocks incrementally. A search state records the uncompiled input suffix, the unmatched relay gates, the previous native block and its unmatched gates. A native block can cross a fragment boundary. An empty block can reposition ions between gates. Native block joins must work for every signed feedback outcome.

`RelayProduct.accepts_iff` proves that this state representation admits exactly the original relay expansions and physically joinable native block sequences. The compiler keeps one lowest-cost prefix at each state. Lean checks the distances on every outgoing edge that could improve the result and checks the emitted schedule against the signed native tables. `ProductPortfolio.compile_iff` proves existence or absence of a solution on every finite submitted hardware portfolio and source stream. `compile_minimum` proves the least worst-case serial block time over those choices. `issued_channel` checks the chosen signed controllers against the source channel, including spectator qubits. These statements assume the admitted gates, fixed resident registers, four-sweep routes, installed blocks and timing model. On dense optical graphs, even the number of paths for one CNOT can grow rapidly.

The receipt records `productStates` for each device. A null value records use of the total exhaustive reference solver if the proposed distance certificate fails validation. Older selection archives retain their original checker. If every candidate is unavailable, both output paths contain a standalone no-program proof. A positive output opens in the joint Design player with `check-native-sequence --factory-seed 17 --design design.html`.

`ProductExecution.compiler_correct` combines the two possible compiler outcomes in one theorem about the executable. A successful selection retrieves actual signed controllers from the winning machine’s installed tables. Their gate stream implements the input channel and their attainable worst-case serial time equals the minimum over the submitted machines. A failed selection excludes every program admitted by those machines and route rules. The proof imports the same `ProductPortfolio` module as the downloadable selection certificate. [Read the end-to-end theorem](../qccd/distributed/lean/ProductExecution.lean).

To check both the instance and the general theorem against the same freshly built imports, extract the selection archive and run the repository's portable checker.

```sh
python -m zipfile -e selection.zip proof
python -m qccd.distributed.controller_bundle PATH_TO_QCCDCert --bundle proof --execution-theorem
```

The optical triangle example holds the floorplan and workload fixed. Its two-instruction library implements the outer CNOT through the middle wire using four Bell pairs. Its full library also admits the direct CNOT and the compiler chooses that one-pair route. With a 5 ms Bell service bound, the respective worst-case times are 29.604 ms and 7.086 ms. The joint Design includes a recorded relay run and the input, editable machine, controllers and standalone proof. [Play the relay](https://qccd.academy/distributed/designs/relay-from-two-controllers/).

The 16-round parity-phase example adds local H and T instructions to both installations. Each round computes the outer-wire parity, applies its phase and uncomputes it. With a direct and a relay implementation for each of 32 CNOTs there are 2³² route combinations. The joint players show the direct controller and the relay-only controller on the same input. The site build also compares the QASM on all eight computational basis inputs to the analytic parity-phase operator. [Compare the two programs](https://qccd.academy/distributed/#parity-phase-routes).

### Vary the floorplan and factory independently

The diamond examples run one four-qubit circuit on coupled loops, a comb and a four-way junction. Each hub has three output ports and supports one, two or three preparation lanes. Download a machine JSON from its preview to change the endpoint geometry or the assignment of output ports to lanes. The other three QCCDs and their factories appear on the same clock. [Play the nine machines](https://qccd.academy/distributed/#diamond-factories).

`check-endpoints --share-factory MODULE` measures how much the selected factory's parallel capacity contributes to an existing native program. It first checks the submitted endpoints and network clock. It then runs QCCDCert's scheduler on the same events, ion routes, optical channels and durations while giving the selected module's preparation commands a common resource lock. `LaneRefinement.native_split_starts` proves that every event starts at least as early with the separate lanes, for any fixed issue order and choice of durations. A compiler can choose a different issue order when it builds a new machine.

For the three-lane junction the recorded program finishes at 16.978 ms, and sharing a lane in that same program gives 19.009 ms. Compiling the one-lane installation independently gives 17.879 ms. Extract the three-lane archive and run the fixed-order comparison.

```sh
python -m zipfile -e diamond-cross-3.zip design
python -m qccd.distributed check-endpoints design/source-run.json design/native-programs.json --share-factory 0
```

### Prepare Bell pairs across native block boundaries

`check-native-sequence --prefetch` schedules a recorded signed path on a shared clock. It takes
the durations from the same native replay used for the serial comparison. A source controller
retains its physical instructions, including cooling and shuttling. Factory preparations acquire
both endpoint ports and the optical channel. The clock respects previous block readouts and
work-ion returns. It keeps the signed quantum effects in their original order and bounds each
module's idle gaps by the corresponding serial gaps.

The timing constraints include upper bounds on cooling-to-gate intervals and lower bounds on
resource release. The compiler solves the resulting difference constraints. Lean reconstructs
them from the native clocks, checks every proposed start, and verifies a tight dependency path
to each positive start. `BlockPrefetch.earliest` proves pointwise optimality within those
constraints. `BlockPrefetch.heat_safe` transports the calibrated gate-entry budget across the
shorter idle gaps. Each replay also checks the actual heat at every two-ion gate.

`--reference-prefetch` independently computes every start in Lean from the original clocks,
then compares the result with the fast scheduler. For every timing graph with a feasible serial
clock, `PrefetchSolver.solve_earliest` proves that this solver terminates with a feasible clock
and starts each event as early as any feasible alternative under those constraints.

The four-gate triangle example runs on a T-junction, a docked ring and a racetrack. Its second
controller prepares a pair while the first controller finishes T on the racetrack. All 64 signed
paths at their archived service times save 315 µs. The optimization currently uses the complete
duration profile for each path. The observed-herald compiler below can also execute this
example as feedback arrives. [Replay the joint machine](https://qccd.academy/distributed/designs/overlap-triangle/).

```sh
python -m qccd.distributed check-native-sequence overlap-triangle.zip --source overlap-triangle.qasm --factory-seed 17 --prefetch --simulate-all 64 --design design.html
```

### Cross-block dispatch from observed heralds

`check-native-sequence --online-prefetch MIN_SERVICE_NS` compiles a controller for all signed
paths of an installed sequence. It schedules the native programs at the declared minimum and
tests each factory completion as a place where the dispatcher can wait for its herald.
An outstanding request can finish arbitrarily late. After acceptance, the dispatcher resumes
on the shared clock. A late herald can extend the duration of its own factory operation. Every
other native operation retains its calibrated duration. The checker rejects a candidate if a
wait would interrupt a pulse, a shuttle or another factory request. It also rejects command
batches that distinguish two detector branches before hardware can distinguish them.

The Lean checker reuses the single-block decoder for native command identities and the existing
observed-register dispatch and signed-branch comparison. `HeraldClock.issue_exact` and
`HeraldClock.choose_complete` prove that each consistent hardware snapshot has a compatible
branch and produces exactly the physical issue batch. `HeraldPrefetch.saving_all` preserves the
nominal time saving for every admissible duration vector. The wall clock is strictly increasing,
so resource releases and the signed quantum effects retain their order.
`HeraldPrefetch.heat_all` transfers each serial gate-entry heat guarantee at the same durations
to the online schedule. Numerical replay checks actual per-ion heat on the selected path and,
with `--simulate-all`, on every archived signed path.

For the triangle, the 725,000 ns floor is the fixed work of one simulated attempt. The two
optical waits and any failed attempts extend it. A service which never returns can keep the
controller waiting indefinitely. The compiler enumerates the installed outcome family and
checks all branch pairs. The default limit is 512 signed paths. Set `--online-branch-limit`
to choose another explicit limit. Independent overlapping variable-latency services can require
a different dispatch construction when one crosses another's wait.

```sh
python -m qccd.distributed check-native-sequence overlap-triangle.zip --source overlap-triangle.qasm --factory-seed 17 --online-prefetch 725000 --observations overlap-triangle.observations.json --simulate-all 64 --design design.html
```

Each observation snapshot supplies a tick in nanoseconds, a list of completed request IDs and
actual service durations, and the available herald signs and readouts. IDs follow remote gates
in source-job order within each block. The query contains no future duration or outcome.
At 4.006 ms the published snapshot contains only request 0's duration (1.95 ms), herald sign
and two gate readouts. It issues the second factory request while the previous block is active.

Add `--online-proof-out online.zip` to export the timing witness, the complete Lean checker,
native register snapshots and returned commands. Extract it and run
`python replay.py PATH_TO_QCCDCERT` inside the extracted directory to reproduce the receipt.
Source-circuit verification and statevector simulation run through the native sequence command above.

The same dispatcher also accepts the Bell circuit on the three-module reserved line and
the two-module chain/racetrack installation. At the same 725,000 ns service time, the
two-module installation finishes 200,000 ns earlier on each of the eight signed paths.
`tests/test_distributed_herald_prefetch.py` replays this matched hardware comparison.

### Concurrent Bell services on independently clocked links

`check-native-sequence --online-blocks` allows each factory in a native block to complete
independently. The dispatcher issues the due native commands from the observed register.
Future service times can be any finite number of nanoseconds. At a block boundary it issues
the preceding block’s final commands and the next block’s initial commands in that order.
The schedule retains the compiler’s installed resource order within each block.
For that order and the same service durations, QCCDCert’s parallel clock starts every
command as early as any feasible timetable (`RetryClock.earliest_issue`).

`BlockDispatch.native_end` identifies the block finish with the maximum completion time
on the QCCDCert parallel clock. `BlockDispatch.sequence_exact` proves equality of the
executable dispatch batch and the physical batch at every tick with accurate observations.
`ParallelDispatch.all_runs` covers every sequence of signed outcomes and independent
service durations of the installed blocks. The proof export also reruns
`RoutedSequence.linkOriginal` on the same source and native witnesses. The native channel
theorem assumes ideal operations, clean work ions and arbitrary input data and references.
The branch limit applies to each installed bank. Later blocks reuse its proof.
Queries and proof export alone replay the native clock and heat without allocating a
statevector. Add a factory seed, explicit outcomes or a Design output to simulate the
selected quantum trajectory on up to eight data qubits. The Lean channel check also
runs when the reference statevector is omitted.

The four-QCCD example executes twelve rounds on two optical links. The T-junction,
docked ring, racetrack and chain have two, one, three and one lanes. Each round starts
two Bell preparations. On seed 17 the first herald arrives at 2.057788 ms and releases
a gate and shuttle while the second preparation continues until 4.504728 ms.
Register names count remote requests across the circuit. Command IDs retain their block
and native instruction IDs. For example, the first two preparations are `0/pair/2`
and `0/pair/3` because two Hadamards precede the remote CNOTs in block 0. Their
detector results appear as `herald/0` and `herald/1`.
The statevector replay covers that recorded run. Lean composes 64 signed programs
across all twelve rounds. The full sequence, including ion returns, takes 77.830522 ms
on this seed. The regression test also reverses the service order, compares every
native issue batch over the first two rounds and queries each subsequent boundary.

```sh
python -m qccd.distributed check-native-sequence parallel-rounds.zip --source parallel-rounds.qasm --online-blocks --factory-seed 17 --observations parallel-rounds.observations.json --online-proof-out proof.zip --design design.html
```

Overlapping requests across block boundaries still require a schedule whose resource,
feedback and thermal dependencies permit that overlap. The independent-service dispatcher
currently retains those boundaries.

### Sizing installed factories for a deadline

Supply a circuit, an editable machine template, a maximum service time per requested
Bell pair and a deadline for the whole native program. The compiler searches the total
number of installed lanes from smallest to largest. At each size it checks every way
to assign that number of lanes to the existing optical ports, identifying assignments
that differ only in their lane names. Different QCCDs may have different rail graphs,
ports and factory widths. Synthesis chooses the controllers before drawing heralds.

```sh
python -m qccd.distributed codesign-native-sequence input.qasm --machines template.json --bell-bound-ns 5000000 --factory-deadline-ns 10000000 --out decision.zip
python -m qccd.distributed check-native-codesign decision.zip --source input.qasm --machines template.json --bell-bound-ns 5000000 --factory-deadline-ns 10000000 --selected-out controller.zip
python -m qccd.distributed check-native-sequence controller.zip --factory-seed 17 --simulate-all 64 --design design.html
```

`FactoryDeadline.accepted` ties the returned decision to the parsed source and
submitted template. For a winner, the installed program implements the source channel
and each execution satisfying the service bound meets the deadline. Every cheaper
port wiring has a checked infeasibility certificate or a generated controller whose
worst-case bound exceeds the deadline. This minimum is relative to the controllers
produced by the native search. A sampled run can finish earlier than its bound, and a
different synthesis algorithm could discover a faster schedule on the same hardware.
If an entire tier exceeds the requested candidate limit, the command reports an
incomplete search. The portable bundle includes the circuit, machine, checked tiers,
Lean sources and the best playable controller at each examined size with a feasible
program. Both racetrack Designs play the same seed-17 history. The downloadable trial
table compares all 32 seeds, including histories that exceeded the service assumption.

### Bell service tolerance of an installed controller

Given an original circuit, installed native controllers and a deadline, the compiler can
also solve for the largest admissible Bell preparation time. Each request may take any
integer duration up to that limit. The guarantee covers every signed feedback arm across
the entire sequence, including repeated blocks. A controller may miss the deadline even
at zero service time, admit a finite cutoff, or tolerate unbounded service when it never
uses a factory. The comparison keeps the earliest submitted controller on a tie.

```sh
python -m qccd.distributed prove-service-margin input.qasm shared.zip independent.zip --deadline-ns 10000000 --simulate --out margin.zip
python -m zipfile -e margin.zip margin
python margin/replay.py path/to/QCCDCert
```

`ServiceMargin.accepted` binds the parsed circuit, installed machines and selected result.
The Lean solver brackets and bisects the monotone worst-case native clock. For a finite
cutoff it constructs the signed execution that misses at the next nanosecond. The
optional simulation replays the native sequence against a reference-entangled input on
both sides of the cutoff. The timing witness need only be admissible in the bounded
service model. Sampled herald histories answer the separate question of how often a
given physical model produces such durations.

For the same two remote CNOTs and 10 ms deadline, the shared racetrack lane tolerates
2,902,000 ns per pair and independent lanes tolerate 5,178,000 ns. Raising either cap
by one nanosecond gives a signed execution finishing at 10,000,002 ns and 10,000,001 ns,
respectively. This optimality ranges over the submitted native controllers.

### Compiling for heterogeneous optical channels

Supply a bound on the preparation time of a Bell pair for each optical channel. For
example, `{"defaultNs":1000000,"channels":[[0,8000000]]}` gives channel 0 up to
8 ms per request and every other channel up to 1 ms. The channel numbers are the
reservations on the installed machine. Every signed execution uses the bound on its
own physical reservation, even when different programs use different port assignments
or issue gates in a different order.

```sh
python -m qccd.distributed select-channel-profile circuit.qasm first.machine.json second.machine.json --synthesize --profile profile.json --simulate --out choice.zip
python -m zipfile -e choice.zip choice
python choice/replay.py path/to/QCCDCert
python -m qccd.distributed check-native-sequence choice/selected.zip --factory-seed 17 --design design.html
```

With `--synthesize`, the native compiler builds controllers before drawing any heralds.
It submits the complete programs produced by its search on each specified machine to
the channel comparison. Existing signed controller archives can also be supplied in
place of the machine files by omitting `--synthesize`. The selected program is
packaged alongside the input circuit, the editable channel profile, the machine for
each candidate, the native pulse tables and the Lean sources.
Use `--also second-profile.json second-choice.zip` to evaluate another profile in
the same command. The compiler reuses the generated programs and their input checks.
Each profile gets its own independently replayable proof and winning program.

`ChannelProfile.accepted` binds the original circuit, input programs and profile to
the result. The checker checks the channel reserved by each Bell event and reprices
the original QCCDCert clock, including local shuttles, gates and returns. Each reported
worst finish is both an upper bound and an attainable runtime. The proof identifies a
signed arm for each executed block that reaches it. Selection minimizes this bound
over the supplied or generated complete controllers. Different calls can finish
independently anywhere within their bounds. The optional statevector replay uses the
reported signed arms and assigns each request its own channel's bound.

In the two-CNOT racetrack example, the three-port and two-port controllers both install
two hub preparation lanes. With the 8 ms bound on channel 0 and 1 ms on channel 1,
the worst finishes are 13.687 ms and 11.977 ms respectively. Moving the 8 ms bound
to channel 1 changes the finishes to 12.196 ms and 12.822 ms. The choice therefore
depends on which link is slow. In 128 matched timing simulations per profile, the
minimum-worst-time controller finished earlier in 128 and 100 trials respectively.
Each trial sampled bounded integer service times uniformly and matched signed outcomes
by logical gate and physical channel, since the two controllers issue the CNOTs in
opposite orders.

The source-compilation demo sends the original H, T, CNOT, T† and H circuit to
four machine descriptions. The H-tree has a broken storage-to-gate rail, and one
chain–racetrack configuration has no optical link between the fixed data homes.
Under an 8 ms service bound the connected chain–racetrack controller finishes by
10.181 ms and the T-junction–ring controller by 10.481 ms. The player replays
the winning program on its sampled herald history. [Play and reproduce the four proposals](https://qccd.academy/distributed/#channel-compiled).

With `--synthesize`, `ChannelMachines.selected` identifies the original machine
and its installed controller, proves the source channel, and bounds every signed
runtime by every competing controller’s exact worst finish. The portfolio records
each submitted machine in order with its positive controller count or its checked
obstruction. The compiler reuses the distributed toolchain’s optical connectivity, direct placement,
resident-seat, transport and combined rail/seat checks under the declared placement
and gate-by-gate routing rules. A synthesis failure without
such a certificate stops the comparison. If every input has a checked obstruction,
`ChannelMachines.exhausted` accounts for each one and the archive contains the
original hardware and proofs. The receipt has null winner indices.

In a successful receipt `selectedMachine` indexes the original machine arguments
and `selectedInput` indexes the flat list of compiled controllers. In the four-machine
demo those zero-based indices are 3 and 1 respectively. One machine can contribute
several controllers. Each additional channel profile gets its own selection over
the same hardware submission.

To bind a downloaded channel proof to files kept outside the archive, run
`python comparison/replay.py path/to/QCCDCert --source original.qasm --machines machine-a.json machine-b.json --profile bounds.json`.
Supply the entire original machine list, including excluded designs, in submission order.

The 512-gate stress circuit uses a T-junction, docked ring, racetrack and chain with
two, one, three and one factory lanes. It executes 256 remote CNOTs in 128 blocks.
With 8 ms allowed on channel 0 and 1 ms on channel 1, the exact worst finish is
1.337728 s. Replaying the signed execution on reference-entangled inputs reproduced
that finish with process fidelity 0.9999999999999589. [Joint Design and proof](https://qccd.academy/distributed/#independent-128-channels).
