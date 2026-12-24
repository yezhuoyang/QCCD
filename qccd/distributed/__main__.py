"""Compile, run and check programs on several QCCDs joined by Bell-pair factories."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from zipfile import BadZipFile

from .admission import verification_session
from .check import check, native_branch
from .circuit import ENDPOINT_POLICIES
from .factory import study
from .handoff import DEFAULT_FLIGHT_NS, witness
from .ir import archive as cases
from .pipeline import pipeline
from .protocol import simulate


def factory_timing_request(args):
    if (args.factory_template is None) != (args.factory_lane_budget is None):
        raise ValueError("supply both --factory-template and --factory-lane-budget")
    if args.factory_template is not None:
        return dict(template=json.loads(args.factory_template.read_bytes()), budget=args.factory_lane_budget)
    return None


@verification_session()
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    heralds = commands.add_parser("compile-heralds", help="compile all bounded retry counts, signs and feedback records")
    heralds.add_argument("bundle", type=Path, help="a completed distributed source run")
    heralds.add_argument("--attempt-limit", type=int, required=True)
    heralds.add_argument("--limit", type=int, default=256, help="maximum number of native schedules")
    heralds.add_argument("--clock", choices=["studio", "device"], default="studio",
                         help="use Studio occupancy costs or the QCCDCert device's calibrated instruction durations")
    heralds.add_argument("--seed", type=int, default=1, help="seed for conditional factory durations and outcomes")
    heralds.add_argument("--out", type=Path, required=True)
    replay_heralds = commands.add_parser("check-heralds", help="recheck the bounded factory and native output channel")
    replay_heralds.add_argument("archive", type=Path)
    replay_heralds.add_argument("--trials", type=int, default=0, help="sample independent factory success and timeout events")
    replay_heralds.add_argument("--seed", type=int, default=1)
    replay_heralds.add_argument("--design", type=Path, help="JSON optical-link profiles with raw fractions and retry limits")
    replay_heralds.add_argument("--attempt-budget", type=int, help="maximize completion probability within this total worst-case attempt budget")
    for command in (heralds, replay_heralds):
        command.add_argument("--require-retiming", action="store_true",
                             help="require a legal device schedule from the shared clock for every factory duration")
    ports = commands.add_parser("assess-ports", help="check factory port access to storage and gates at fixed homes")
    ports.add_argument("machine", type=Path)
    ports.add_argument("--out", type=Path, required=True, help="write the checked endpoint allocations")
    unbounded = commands.add_parser("compare-open-service", help="compare two native designs for arbitrarily long Bell waits")
    unbounded.add_argument("first", type=Path)
    unbounded.add_argument("second", type=Path)
    unbounded.add_argument("--minimum-ns", type=int, default=0, help="minimum duration of each Bell preparation")
    unbounded.add_argument("--job-minimum", type=int, nargs=2, metavar=("JOB", "NS"), action="append", default=[])
    unbounded.add_argument("--probe-ns", type=int, default=0, help="produce a longer delay when the loss is unbounded")
    unbounded.add_argument("--statevector", action="store_true", help="also simulate both native programs")
    unbounded.add_argument("--out", type=Path, required=True)
    unbounded.add_argument("--proof-out", type=Path, help="export the native designs, Lean sources and standalone replay")
    portfolio_open = commands.add_parser("select-open-service",
                                         help="choose one native design before any Bell service time is known")
    portfolio_open.add_argument("archives", type=Path, nargs="+", help="compiled design ZIPs in tie-break order")
    portfolio_open.add_argument("--minimum-ns", type=int, default=0, help="minimum duration of each Bell preparation")
    portfolio_open.add_argument("--job-minimum", type=int, nargs=2, metavar=("JOB", "NS"), action="append", default=[])
    portfolio_open.add_argument("--objective", choices=("dataReady", "allReturned"), default="dataReady")
    portfolio_open.add_argument("--probe-ns", type=int, default=0, help="produce a longer delay when the loss is unbounded")
    portfolio_open.add_argument("--statevector", action="store_true", help="simulate every native program at each witness")
    portfolio_open.add_argument("--out", type=Path, required=True)
    portfolio_open.add_argument("--selected-out", type=Path, help="export the selected compiled design ZIP")
    portfolio_open.add_argument("--proof-out", type=Path, help="export the designs, Lean sources and standalone replay")
    select = commands.add_parser("select-design", help="choose a native design with the smallest worst timing loss")
    select.add_argument("archives", type=Path, nargs="+", help="candidate distributed design ZIPs in tie-break order")
    select.add_argument("--service-ns", type=int, nargs=2, metavar=("LOW", "HIGH"), required=True)
    select.add_argument("--job-ns", type=int, nargs=3, metavar=("JOB", "LOW", "HIGH"), action="append", default=[])
    select.add_argument("--objective", choices=("dataReady", "allReturned"), default="dataReady")
    select.add_argument("--all-feedback", type=int, metavar="MAX_BRANCHES",
                        help="choose one controller over every feedback outcome of each candidate")
    select.add_argument("--statevector", action="store_true", help="also simulate each compared native branch")
    select.add_argument("--out", type=Path, required=True, help="timing proof, inputs and attaining witnesses")
    select.add_argument("--selected-out", type=Path, help="export the winning compiled machine and program ZIP")
    select.add_argument("--proof-out", type=Path, help="export the all-feedback native timing proof ZIP")
    clocks = commands.add_parser("check-selection-clocks", help="replay native timing proofs from a design comparison ZIP")
    for command in (select, clocks):
        command.add_argument("--factory-template", type=Path, help="bind the ordered candidates to one hardware template")
        command.add_argument("--factory-lane-budget", type=int, help="require every wiring at this total lane count")
    clocks.add_argument("archive", type=Path)
    matches = commands.add_parser("check-source-requests", help="check Bell request identities against original and routed QASM")
    matches.add_argument("input", type=Path, help="source-requests.json from a hardware comparison")
    seats = commands.add_parser("optimize-residents", help="minimize worst-case local shuttle events before feedback")
    seats.add_argument("qasm", type=Path)
    seats.add_argument("machine", type=Path)
    seats.add_argument("--out", type=Path, required=True, help="save the recheckable placement evidence")
    seats.add_argument("--machine-out", type=Path, help="export the selected machine for compile-circuit")
    seats.add_argument("--limit", type=int, default=256, help="maximum local outcome rows per module")
    seats.add_argument("--requests-dir", type=Path, help="export the exact Lean inputs for each QCCD")
    seat_check = commands.add_parser("check-residents", help="recompute all local placement minima")
    seat_check.add_argument("bundle", type=Path)
    seat_check.add_argument("--run", type=Path, help="also check a realized circuit on the selected machine")
    seat_check.add_argument("--targets", type=Path, help="its native programs and physical clock")
    shuttle = commands.add_parser("assess-shuttles", help="find the fewest legal joint shuttle events on one QCCD")
    shuttle.add_argument("machine", type=Path)
    shuttle.add_argument("--module", type=int, required=True)
    shuttle.add_argument("--initial", nargs="+", required=True, metavar="SITE", help="one initial site per ion")
    shuttle.add_argument("--pin", nargs=2, action="append", required=True, metavar=("ION", "SITE"))
    shuttle.add_argument("--max-events", type=int, help="limit search depth and certify a lower bound if exhausted")
    shuttle.add_argument("--out", type=Path, required=True)
    replay_shuttles = commands.add_parser("check-shuttles", help="rebuild a shuttle assessment and check its verdict")
    replay_shuttles.add_argument("bundle", type=Path)
    assessment = commands.add_parser("assess-relays", help="prove optical relay feasibility before scheduling")
    assessment.add_argument("qasm", type=Path)
    assessment.add_argument("machine", type=Path)
    assessment.add_argument("--out", type=Path, required=True, help="save the independently replayable result")
    assessment.add_argument("--optimize-placement", action="store_true",
                            help="allow alternative data homes; automatic if homes are absent")
    pair_search = commands.add_parser("optimize-pairs", help="prove the minimum direct Bell consumption over all qubit homes")
    pair_search.add_argument("qasm", type=Path)
    pair_search.add_argument("machine", type=Path)
    pair_search.add_argument("--out", required=True, type=Path)
    pair_search.add_argument("--machine-out", type=Path, help="export the selected homes for native compilation")
    pair_check = commands.add_parser("check-pairs", help="recheck the Bell minimum and optionally bind a completed execution")
    pair_check.add_argument("placement", type=Path)
    used_by = pair_check.add_mutually_exclusive_group()
    used_by.add_argument("--run", type=Path)
    used_by.add_argument("--native", type=Path, help="recheck signed native controllers compiled on the placed machine")
    multi = commands.add_parser("compile-circuit", help="place, schedule and certify a distributed circuit")
    multi.add_argument("qasm", type=Path)
    multi.add_argument("machine", type=Path)
    multi.add_argument("--out", type=Path, required=True)
    multi.add_argument("--seed", type=int, default=1)
    multi.add_argument("--factory-port-search", type=int, metavar="ASSIGNMENTS",
                       help="price alternative physical output-port assignments before observing heralds")
    multi.add_argument("--endpoint-routing", choices=ENDPOINT_POLICIES,
                       help="override the machine's native endpoint routing policy")
    multi.add_argument("--route-indirect", action="store_true",
                       help="allow a CNOT to use data qubits on intermediate optical modules")
    multi.add_argument("--relay-policy", choices=("load-aware", "shortest", "reserved-ports"),
                       help="select shortest optical paths, balance equal-hop routes, or restrict them to reserved work ports")
    multi.add_argument("--attempt-limit", type=int, default=64)
    multi.add_argument("--plan-only", action="store_true",
                       help="synthesize and verify the logical schedule before sampling any factory attempts")
    multi.add_argument("--resident-placement", type=Path, metavar="FILE",
                       help="recheck and apply a shared resident placement before scheduling the circuit")
    placement = multi.add_mutually_exclusive_group()
    placement.add_argument("--minimize-relay-pairs", action="store_true",
                           help="choose data homes by Bell consumption including indirect CNOT routes")
    placement.add_argument("--optimize-placement", action="store_true",
                           help="search alternative qubit homes; automatic when the design omits homes")
    placement.add_argument("--relay-placement", type=Path, metavar="FILE",
                           help="recheck an assess-relays certificate and compile at its data homes")
    placement.add_argument("--pair-placement", type=Path, metavar="FILE",
                           help="recheck an optimize-pairs certificate before compiling at its selected homes")
    multi.add_argument("--explain-infeasible", type=Path, metavar="FILE",
                         help="save a Lean proof if the declared optical routing mode cannot place the circuit")
    mc = commands.add_parser("check-circuit", help="recheck the saved circuit and resource schedule in Lean")
    mc.add_argument("bundle", type=Path)
    mc.add_argument("--statevector", action="store_true",
                    help="compare reference-entangled outputs (up to 8 wires per interacting component)")
    mc.add_argument("--stabilizers", action="store_true", help="check all Clifford feed-forward branches symbolically")
    mc.add_argument("--all-bell-signs", action="store_true",
                    help="check every Bell sign and gate readout together in the logical Clifford replay")
    mc.add_argument("--all-relay-homes", action="store_true",
                    help="bound Bell consumption across all static data placements on this bridge machine")
    native = commands.add_parser("native-circuit", help="compile and replay native programs on the declared endpoint layouts")
    native.add_argument("bundle", type=Path, help="completed compile-circuit run")
    native.add_argument("--out", type=Path, required=True)
    native.add_argument("--targets", type=Path, help="replay an exported native bundle using its saved targets")
    native.add_argument("--flight-ns", type=int, default=DEFAULT_FLIGHT_NS)
    native.add_argument("--all-readouts", action="store_true", help="compile and certify every feed-forward branch")
    native.add_argument("--branch-limit", type=int, default=64)
    compare = commands.add_parser("codesign-native-sequence", help="select the least worst-case completion time across machine designs")
    compare.add_argument("source", type=Path)
    compare.add_argument("--minimize-relay-pairs", action="store_true",
                         help="search static homes and bridge routes on each machine before comparing native times")
    sizing = compare.add_mutually_exclusive_group()
    sizing.add_argument("--factory-lane-budget", type=int, metavar="LANES",
                         help="synthesize every canonical port wiring for one machine at this total lane count")
    sizing.add_argument("--factory-deadline-ns", type=int, metavar="NS",
                        help="find the fewest Bell lanes meeting this bounded native completion time")
    compare.add_argument("--wiring-limit", type=int, metavar="CANDIDATES",
                         help="stop before native compilation if the complete wiring family exceeds this size")
    candidates = compare.add_mutually_exclusive_group(required=True)
    candidates.add_argument("--machines", type=Path, nargs="+", help="machine descriptions to compile")
    candidates.add_argument("--archives", type=Path, nargs="+", help="previously compiled native sequences")
    compare.add_argument("--bell-bound-ns", type=int, help="shared maximum service time per Bell pair (required with --machines)")
    compare.add_argument("--block-limit", type=int, default=64)
    compare.add_argument("--seed", type=int, default=2)
    compare.add_argument("--out", type=Path, required=True, help="bundle all machines, native controllers and the selection proof")
    comparison = commands.add_parser("check-native-codesign", help="replay native schedules, optical cuts and the machine selection proof")
    comparison.add_argument("archive", type=Path)
    comparison.add_argument("--source", type=Path, help="bind the original input QASM file on replay")
    comparison.add_argument("--machines", nargs="+", type=Path,
                            help="bind the original machine list, or the single template for a factory budget")
    sizing_check = comparison.add_mutually_exclusive_group()
    sizing_check.add_argument("--factory-lane-budget", type=int, help="bind the expected total lane count on replay")
    sizing_check.add_argument("--factory-deadline-ns", type=int, help="bind the expected completion deadline on replay")
    comparison.add_argument("--bell-bound-ns", type=int, help="bind the service assumption of a factory deadline proof")
    comparison.add_argument("--selected-out", type=Path, help="export the winning native sequence for simulation or Design playback")
    comparison.add_argument("--portfolio-proof", type=Path, help="export a standalone Lean replay of every submitted controller")
    selected = commands.add_parser("check-selected-controller", help="run Lean on the exported controller selection witness")
    selected.add_argument("witness", type=Path)
    selected.add_argument("--source", type=Path, help="bind the original input QASM file on replay")
    selected.add_argument("--bundle-out", type=Path, help="export the witness and Lean modules for standalone replay")
    portfolio = commands.add_parser("prove-compiled-controllers",
                                    help="verify competing native pulse programs and export a standalone Lean proof")
    portfolio.add_argument("source", type=Path)
    portfolio.add_argument("archives", nargs="+", type=Path)
    portfolio.add_argument("--out", required=True, type=Path)
    margin = commands.add_parser("prove-service-margin", help="select the installed controller tolerating the slowest Bell service")
    margin.add_argument("source", type=Path)
    margin.add_argument("archives", nargs="+", type=Path, help="installed native sequence archives")
    margin.add_argument("--machines", nargs="+", type=Path, help="bind one submitted hardware design per archive")
    margin.add_argument("--deadline-ns", required=True, type=int)
    margin.add_argument("--out", required=True, type=Path, help="portable Lean proof of all service limits")
    margin.add_argument("--simulate", action="store_true", help="replay the boundary arms on reference-entangled data")
    local_blocks = commands.add_parser("plan-local-blocks", help="check placement for a budget below eight signed arms per block")
    local_blocks.add_argument("source", type=Path)
    local_blocks.add_argument("machine", type=Path)
    local_blocks.add_argument("--block-limit", type=int, required=True)
    local_blocks.add_argument("--proof-out", type=Path, help="portable Lean placement or budget exclusion proof")
    profile = commands.add_parser("select-channel-profile", help="select the fastest guaranteed native controller for optical-channel service bounds")
    profile.add_argument("source", type=Path)
    profile.add_argument("inputs", nargs="+", type=Path, help="native controller archives, or machine JSON with --synthesize")
    profile.add_argument("--profile", required=True, type=Path, help="JSON with defaultNs and [channel, boundNs] overrides")
    profile.add_argument("--also", nargs=2, action="append", default=[], type=Path, metavar=("PROFILE", "PROOF"),
                         help="reuse the same generated and verified programs for another channel profile")
    mode = profile.add_mutually_exclusive_group()
    mode.add_argument("--machines", nargs="+", type=Path, help="bind an explicit machine per installed program")
    mode.add_argument("--synthesize", action="store_true", help="verify hardware obstructions and rank generated controllers in original machine order")
    profile.add_argument("--block-limit", type=int, help="maximum signed programs per generated block, default 64")
    profile.add_argument("--lane-budget", type=int, help="compile every port wiring for one template and this total number of lanes")
    profile.add_argument("--candidate-limit", type=int, help="stop if the complete wiring family exceeds this size")
    profile.add_argument("--out", required=True, type=Path, help="portable proof with the winning controller or the verified obstructions")
    profile.add_argument("--simulate", action="store_true", help="simulate each controller's worst signed execution")
    sequence = commands.add_parser("compile-native-sequence", help="compile QASM on a physical machine or link installed feedback controllers")
    for command in (sequence, compare):
        command.add_argument("--pre-herald", action="store_true",
                             help="build native programs with modeled mean Bell service before any herald is drawn")
        command.add_argument("--shuttle-search", choices=("all", "repair"),
                             help="compare joint shuttle strategies (default), or generate returns only after a failed join")
        partitions = command.add_mutually_exclusive_group()
        partitions.add_argument("--all-windows", action="store_true",
                                help="consider every contiguous source block fitting the signed-program limit")
        partitions.add_argument("--repeat-unit", action="store_true",
                             help="compile only the shortest repeating gate group as a reusable controller")
    sequence.add_argument("source", type=Path)
    sequence.add_argument("banks", type=Path, nargs="*", help="installed local feedback controller archives")
    sequence.add_argument("--machine", type=Path, help="generate native feedback controllers for this machine JSON")
    sequence.add_argument("--batch-order", choices=("early", "late", "critical"), action="append",
                          help="select a parallel scheduling order; repeat to compare several "
                               "(default: compare forward, backward and longest Bell dependency first)")
    sequence.add_argument("--portfolio-proof", type=Path,
                          help="export a standalone Lean comparison of the machine's generated executable candidates")
    sequence.add_argument("--library", type=Path, help="recompile a new circuit with the installed controllers from a sequence ZIP")
    gate_order = sequence.add_mutually_exclusive_group()
    gate_order.add_argument("--commute-independent", action="store_true", default=None,
                            help="schedule independent gates or relay hops, generating parallel blocks with --machine")
    gate_order.add_argument("--source-line-order", dest="commute_independent", action="store_false", default=None,
                             help="preserve source line order during block generation and linking")
    sequence.add_argument("--route", action="store_true", help="use the certified relay expansion on the installed register")
    native_placement = sequence.add_mutually_exclusive_group()
    native_placement.add_argument("--pair-placement", type=Path, help="apply a verified minimum-pair placement before block synthesis")
    native_placement.add_argument("--relay-run", type=Path, help="bind a pre-herald relay plan or completed run to the physical factory clocks")
    native_placement.add_argument("--minimize-relay-pairs", action="store_true",
                                  help="search for qubit homes and certify Bell consumption in the native controller")
    sequence.add_argument("--seed", type=int, default=2, help="factory seed for generated native blocks")
    sequence.add_argument("--block-limit", type=int,
                          help="maximum signed programs per block (default 64, or the installed size with --library)")
    sequence.add_argument("--bell-bound-ns", type=int, help="minimize worst completion time over signed outcomes and Bell services up to this bound")
    sequence.add_argument("--out", type=Path, required=True)
    cover = commands.add_parser("plan-native-cover", help="solve the physical block cover on an archived native library")
    builder = commands.add_parser("build-native-library", help="synthesize and check reusable controllers for a logical gate alphabet")
    builder.add_argument("source", type=Path, help="sample circuit to compile and optimize")
    builder.add_argument("--machine", type=Path, required=True)
    builder.add_argument("--alphabet", type=Path, nargs="+", metavar="QASM",
                         help="logical fragments (default H, T, T† and all directed CNOTs on the source register)")
    builder.add_argument("--seed", type=int, default=2)
    builder.add_argument("--block-limit", type=int, default=8, help="signed-program budget per candidate block")
    builder.add_argument("--bell-bound-ns", type=int)
    builder.add_argument("--proof-out", type=Path, help="write a standalone coverage proof or checked counterexample")
    builder.add_argument("--heat-proof-out", type=Path, help="certify gate-entry heat for all finite sequences of installed blocks")
    builder.add_argument("--out", type=Path, required=True)
    portfolio = commands.add_parser("compile-native-portfolio",
        help="compile on the least-cost certified library for this circuit")
    portfolio.add_argument("source", type=Path)
    portfolio.add_argument("--candidate", nargs=2, type=Path, action="append",
                           metavar=("CONTROLLERS", "COVERAGE"), help="repeat for each installed machine")
    portfolio.add_argument("--native-library", nargs=1, type=Path, action="append", dest="candidate",
                           metavar="CONTROLLERS", help="compare a signed installation directly for this input")
    portfolio.add_argument("--circuit-specific", action="store_true",
                           help="optimize across all checked fragment expansions of this particular circuit")
    portfolio.add_argument("--bell-bound-ns", type=int, help="use this common per-pair bound on all designs")
    portfolio.add_argument("--out", type=Path, required=True,
                           help="write the winning controller, or a checked no-program proof when no installation fits")
    portfolio.add_argument("--proof-out", type=Path, help="write the standalone hardware selection proof")
    portfolio.add_argument("--heat-proofs", type=Path, nargs="+", metavar="PROOF",
                           help="check one calibrated thermal library per candidate in the same order")
    checked_choice = commands.add_parser("check-native-portfolio",
        help="recheck a standalone hardware comparison, a no-program proof, or the selected native controller")
    checked_choice.add_argument("archive", type=Path)
    checked_choice.add_argument("--source", type=Path, help="match the original input circuit")
    cover.add_argument("--route", action="store_true", help="interpret --alphabet as logical source fragments before relay lowering")
    rounds = commands.add_parser("plan-native-rounds", help="check remote-gate layers and optical/factory capacity bounds")
    rounds.add_argument("source", type=Path)
    rounds.add_argument("machine", type=Path)
    rounds.add_argument("--batch-order", choices=("early", "late", "critical"), default="critical")
    rounds.add_argument("--block-limit", type=int, default=64)
    rounds.add_argument("--seed", type=int, default=2)
    rounds.add_argument("--relay-run", type=Path, help="reuse the placement and bridge lowering from a plan or completed run")
    rounds.add_argument("--proof-out", type=Path, help="save the placed machine, circuits and portable Lean proof")
    registers = commands.add_parser("plan-native-registers", help="enumerate work-port reservations for a source circuit")
    registers.add_argument("source", type=Path)
    registers.add_argument("--machine", type=Path, required=True)
    registers.add_argument("--block-limit", type=int, default=64)
    registers.add_argument("--seed", type=int, default=2)
    registers.add_argument("--out", type=Path, help="save the register plan and replayable Lean inputs")
    register_check = commands.add_parser("check-native-registers", help="replay a register plan against its original inputs")
    register_check.add_argument("plan", type=Path)
    register_check.add_argument("--source", type=Path, required=True)
    register_check.add_argument("--machine", type=Path, required=True)
    register_check.add_argument("--proof-out", type=Path, help="export a standalone Lean proof for one placement group")
    register_check.add_argument("--group", type=int, help="zero-based placement group for --proof-out (default 0)")
    reuse = commands.add_parser("reuse-native-registers", help="find complete covers of new QASM with a saved source-block library")
    reuse.add_argument("source", type=Path)
    reuse.add_argument("plan", type=Path)
    reuse.add_argument("--group", type=int, default=0, help="zero-based placement group in the plan")
    reuse.add_argument("--proof-out", type=Path, help="export the new source and its standalone Lean proof")
    cover.add_argument("archive", type=Path)
    cover.add_argument("--source", type=Path, help="alternative QASM on the installed register, or original QASM with --route")
    cover.add_argument("--bell-bound-ns", type=int, help="replace the archived per-pair service bound")
    cover_order = cover.add_mutually_exclusive_group()
    cover_order.add_argument("--commute-independent", action="store_true", default=None,
                             help="search across disjoint-wire gate orders and verify the chosen native channel")
    cover_order.add_argument("--source-line-order", dest="commute_independent", action="store_false", default=None,
                             help="price the literal source listing (default: reuse the archive's gate-order model)")
    analysis = cover.add_mutually_exclusive_group()
    analysis.add_argument("--clifford-t", action="store_true",
                          help="check every finite Clifford+T circuit on the sample's logical wires, including remote CNOTs")
    analysis.add_argument("--capacity", action="store_true", help="certify the longest possible source or a repeatable cycle")
    analysis.add_argument("--alphabet", type=Path, nargs="+", metavar="QASM",
                          help="prove coverage for every concatenation of these QASM fragments or exhibit a missing word")
    cover.add_argument("--proof-out", type=Path, help="write the native search witness and standalone Lean replay")
    linked = commands.add_parser("check-native-sequence", help="recheck a linked native circuit and its optimal cover")
    linked.add_argument("--simulate-all", type=int, metavar="LIMIT",
                        help="simulate every signed outcome at archived service times up to this branch count")
    linked.add_argument("archive", type=Path)
    heat_mode = linked.add_mutually_exclusive_group()
    heat_mode.add_argument("--library-heat", action="store_true", help="check gate-entry heat for every finite choice of installed blocks")
    heat_mode.add_argument("--heat-cycle", type=int, nargs="+", metavar="BLOCK",
                        help="prove thermal safety for every positive repetition count of these block indices")
    linked.add_argument("--heat-tail", type=int, nargs="+", default=[], metavar="BLOCK",
                        help="append these blocks after the repeated heat cycle")
    linked.add_argument("--heat-proof-out", type=Path, help="export the signed thermal witness and standalone Lean replay")
    linked.add_argument("--source", type=Path, help="bind the original input QASM file on replay")
    linked.add_argument("--machine", type=Path, help="bind the original machine used for synthesis")
    linked.add_argument("--relay-run", type=Path, help="check a relay plan or completed run against every installed native arm")
    playback = linked.add_mutually_exclusive_group()
    playback.add_argument("--outcomes", help="also simulate one complete path, three bits per remote call (sign, m1, m2)")
    playback.add_argument("--factory-seed", type=int, help="sample new herald attempts and readouts, then replay the retimed native program")
    linked.add_argument("--design", type=Path, help="export a single joint Design for the selected path")
    linked.add_argument("--prefetch", action="store_true",
                        help="optimize the selected signed timing trace across native block boundaries")
    linked.add_argument("--reference-prefetch", action="store_true",
                        help="also solve the selected trace from its original clocks with the verified Lean scheduler")
    linked.add_argument("--online-prefetch", type=int, metavar="MIN_SERVICE_NS",
                        help="compile cross-block dispatch for every signed path and all services above this floor")
    linked.add_argument("--online-blocks", action="store_true",
                        help="dispatch independent requests per native block; add --factory-seed or --outcomes "
                             "to compare a trajectory against a reference statevector")
    linked.add_argument("--arbitration-splits", type=int, metavar="N",
                        help="compare all lock orders against the installed block clock, using up to N "
                             "case splits per signed arm (implies --online-blocks)")
    linked.add_argument("--online-branch-limit", type=int, default=512,
                        help="maximum signed paths, per installed bank with --online-blocks (default 512)")
    linked.add_argument("--observations", type=Path, metavar="QUERIES.json",
                        help="issue native commands from a JSON list of observed-herald register snapshots")
    linked.add_argument("--online-proof-out", type=Path, help="package the online timing witness and Lean checker")
    linked.add_argument("--batch-windows-proof-out", type=Path,
                        help="export the Lean proof of legal round ordering and complete feedback windows")
    linked.add_argument("--source-order-proof-out", type=Path,
                        help="export the original circuit, issued gate order and checked minimum native cover")
    readouts = commands.add_parser("check-readouts", help="reverify a complete native feedback sweep")
    readouts.add_argument("archive", type=Path)
    readouts.add_argument("--summary", type=Path, help="separate summary for older quarter-turn archives")
    endpoints = commands.add_parser("check-endpoints", help="prove native device programs implement their endpoint QASM")
    endpoints.add_argument("bundle", type=Path, help="completed distributed circuit run")
    endpoints.add_argument("targets", type=Path, help="native-programs.json, its ZIP archive, or a shared-clock study ZIP")
    endpoints.add_argument("--statevector", action="store_true",
                           help="also join the checked segments on a reference-entangled statevector (up to 8 data qubits)")
    endpoints.add_argument("--design", type=Path, help="export one interactive Studio design using the verified clock")
    endpoints.add_argument("--share-factory", type=int, metavar="MODULE",
                           help="compare the verified issue order with this module's preparation lanes sharing one lock")
    shared = commands.add_parser("shared-clock", help="certify and simulate continuous distributed Clifford targets")
    shared.add_argument("bundle", type=Path, help="completed compile-circuit run")
    shared.add_argument("--out", type=Path, required=True, help="timed physical study ZIP")
    shared.add_argument("--flight-ns", type=int, default=DEFAULT_FLIGHT_NS)
    check_shared = commands.add_parser("check-shared-clock", help="reverify an exported physical study in Lean")
    check_shared.add_argument("archive", type=Path)
    retry_clock = commands.add_parser("check-retry-clock", help="verify fixed-order retry timings with QCCDCert")
    retry_clock.add_argument("archive", type=Path)
    retry_clock.add_argument("trials", type=Path)
    online = commands.add_parser("online-circuit", help="synthesize and certify one native feedback controller")
    local = commands.add_parser("compile-local-feedback", help="compile all module-local feedback programs")
    local.add_argument("bundle", type=Path)
    local.add_argument("--out", required=True, type=Path)
    local.add_argument("--local-limit", type=int, default=256, help="maximum feedback assignments on each module")
    local.add_argument("--return-register", action="store_true", help="restore resident ions before finishing each branch")
    local_check = commands.add_parser("check-local-feedback", help="verify a local feedback bank and replay one joint execution")
    local_check.add_argument("archive", type=Path)
    local_check.add_argument("--outcomes", help="herald sign, m1, m2 for each remote job in source order (binary digits)")
    local_check.add_argument("--design", type=Path)
    local_check.add_argument("--statevector", action="store_true")
    local_check.add_argument("--causal", action="store_true",
                             help="verify every native command and halt using only feedback delivered by its issue time")
    local_check.add_argument("--require-retiming", action="store_true",
                             help="prove native dispatch and device rules on this order for all finite factory durations")
    local_check.add_argument("--verify-thermal", action="store_true",
                             help="prove gate-entry heat limits for every finite Bell-service time on the selected "
                                  "branch, or every branch when combined with --verify-policy")
    local_check.add_argument("--schedule-cooling", action="store_true",
                             help="move independent waits ahead of installed cooling when needed, then verify heat")
    local_check.add_argument("--verify-policy", type=int, metavar="MAX_BRANCHES",
                             help="prove dispatch and the source channel for all finite Bell-service times "
                                  "across every joint readout branch up to this limit")
    local_check.add_argument("--policy-queries", type=Path, metavar="FILE",
                             help="query the verified scheduler at named ticks from a JSON array of observed readouts and completed services")
    local_check.add_argument("--timing-trials", type=int, metavar="N",
                             help="prove retiming and simulate N matched factory histories at fixed feedback values")
    local_check.add_argument("--timing-attempt-limit", type=int, default=64,
                             help="maximum attempts per Bell request in the timing trials (default 64)")
    dispatch = commands.add_parser("next-local-feedback", help="query a native instruction using partial local readouts")
    dispatch.add_argument("archive", type=Path)
    dispatch.add_argument("--module", type=int, required=True)
    dispatch.add_argument("--issued", type=int, required=True, help="number of native instructions already issued")
    dispatch.add_argument("--observed", action="append", default=[], metavar="BIT/JOB=VALUE",
                          help="repeat for each delivered local bit, such as herald/1=0 or m2/1=1")
    online.add_argument("bundle", type=Path, help="completed compile-circuit run")
    online.add_argument("--out", type=Path, required=True, help="controller study ZIP")
    online.add_argument("--branch-limit", type=int, default=64)
    online.add_argument("--flight-ns", type=int, default=DEFAULT_FLIGHT_NS)
    check_online = commands.add_parser("check-online", help="recheck the controller and all physical feedback paths in Lean")
    check_online.add_argument("archive", type=Path)
    online_check_mode = check_online.add_mutually_exclusive_group()
    online_check_mode.add_argument("--seed", type=int, help="verify the saved controller on a fresh factory history")
    online_check_mode.add_argument("--factory-order", action="store_true",
                                   help="prove Bell work-ion dependencies for all factory durations")
    online_check_mode.add_argument("--slot-reuse", action="store_true",
                                   help="prove work-ion ownership and return ordering across retries")
    online_check_mode.add_argument("--design", type=Path, help="render a verified feedback branch in the joint Design player")
    check_online.add_argument("--branch", type=int, help="zero-based feedback branch to render with --design")
    check_online.add_argument("--attempt-limit", type=int, default=64)
    reliability = commands.add_parser("online-reliability", help="verify exact completion and timeout probabilities")
    reliability.add_argument("archive", type=Path, help="online controller study ZIP")
    reliability.add_argument("--attempt-limit", type=int, default=64)
    reliability.add_argument("--design", type=Path, help="per-link goodFractions and retry limits")
    reliability.add_argument("--trials", type=int, default=0, help="compare Lean and simulated stopping times")
    reliability.add_argument("--seed", type=int, default=1)
    blocks = commands.add_parser("compose-circuit", help="bind verified native remote-CNOT blocks to a schedule")
    blocks.add_argument("bundle", type=Path, help="completed compile-circuit run")
    blocks.add_argument("--library", type=Path, help="single-CNOT online controller study ZIP")
    blocks.add_argument("--out", type=Path, required=True, help="compiled calls and Lean certificate JSON")
    blocks.add_argument("--simulate", action="store_true", help="replay native pulses on a Clifford tableau")
    sample = commands.add_parser("run-online", help="simulate a saved controller with fresh heralds and readouts")
    sample.add_argument("policy", type=Path, help="exported policy JSON or controller study ZIP")
    sample.add_argument("--seed", type=int, default=1)
    sample.add_argument("--attempt-limit", type=int, default=64)
    run = commands.add_parser("simulate", help="compile one two-qubit CNOT and sample its run")
    run.add_argument("qasm", type=Path)
    run.add_argument("--seed", type=int, default=1)
    run.add_argument("--attempt-limit", type=int, default=20)
    run.add_argument("--out", type=Path, required=True)
    replay = commands.add_parser("check", help="replay a saved run, checking every consumer branch")
    replay.add_argument("bundle", type=Path)
    replay.add_argument("--local-out", type=Path, help="also compile and render each local consumer")
    replay.add_argument("--flight-ns", type=int, help="modeled one-way latency for --local-out")
    admission = commands.add_parser("certify", help="run Lean pair admission and quantum replay")
    admission.add_argument("bundle", type=Path)
    handoff = commands.add_parser("check-handoff", help="recompute the shared clock for routed endpoints")
    handoff.add_argument("witness", type=Path)
    handoff.add_argument("--endpoints", type=Path, help="replay the saved local targets and compare each handoff row")
    factory = commands.add_parser("study", help="sample the serial reference factory")
    factory.add_argument("--trials", type=int, default=100_000)
    factory.add_argument("--seed", type=int, default=1)
    factory.add_argument("--lean", action="store_true", help="verify the four-ion factory density and exact acceptance rate")
    clock = commands.add_parser("pipeline", help="simulate continuous bounded production")
    clock.add_argument("--seconds", type=float, default=10)
    clock.add_argument("--seed", type=int, default=1)
    clock.add_argument("--raw-capacity", type=int, default=4)
    clock.add_argument("--output-capacity", type=int, default=4)
    demand = clock.add_mutually_exclusive_group()
    demand.add_argument("--consume-every-us", type=float, default=0)
    demand.add_argument("--no-consumer", action="store_true")
    cases.add_commands(commands)
    args = parser.parse_args(argv)
    try:
        if args.command in ("compile", "verify", "tla"):
            return cases.run(args)
        if args.command in ("compile-heralds", "check-heralds"):
            from ..cert.toolchain import find
            from .heralds import compile_bank, factory_trials, read_bank

            if args.command == "compile-heralds":
                verified = compile_bank(json.loads(args.bundle.read_bytes()), args.out,
                                        cap=args.attempt_limit, seed=args.seed, limit=args.limit, clock_model=args.clock,
                                        require_retiming=args.require_retiming)
            else:
                links = json.loads(args.design.read_bytes())["links"] if args.design else None
                if args.attempt_budget is not None and links is None:
                    raise ValueError("--attempt-budget requires an optical-link --design")
                bank, verified = read_bank(args.archive, find().fingerprint(), recheck=True,
                                           links=links, trials=args.trials, seed=args.seed, budget=args.attempt_budget,
                                           require_retiming=args.require_retiming)
            proof = verified["semantics"]
            result = {k: proof[k] for k in ("theorem", "success", "timeout", "remoteCalls", "histories")}
            result["nativeSchedules"] = len(verified["branches"])
            if "deviceSchedule" in verified:
                result["deviceSchedule"] = verified["deviceSchedule"]["predicate"]
            if "deviceRetiming" in verified:
                lanes = [lane for case in verified["deviceRetiming"]["cases"] for lane in case["lanes"]]
                result["deviceRetiming"] = {"theorem": verified["deviceRetiming"]["theorem"],
                                            "certifiedLanes": sum(lane["limitation"] is None for lane in lanes),
                                            "totalLanes": len(lanes)}
            if "networkRetiming" in verified:
                result["networkRetiming"] = verified["networkRetiming"]["theorem"]
                result["protocolTiming"] = verified["networkRetiming"]["protocolTheorem"]
            if "simulatedSuccess" in verified:
                result["simulatedSuccess"] = verified["simulatedSuccess"]
            if "design" in verified:
                result["design"] = verified["design"]
            elif args.command == "check-heralds" and args.trials:
                result["simulation"] = factory_trials(proof["remoteCalls"], bank["attemptLimit"], args.trials, args.seed)
        elif args.command == "check-retry-clock":
            from .shared_clock import check_retry_timings, read_study
            _, policies, _ = read_study(args.archive)
            result = check_retry_timings(policies, json.loads(args.trials.read_bytes()))
        elif args.command == "check-shared-clock":
            from .shared_clock import read_study
            _, policies, _ = read_study(args.archive, recheck=True)
            result = {p: {k: record[k] for k in ("summary", "pulseCertificate", "rawCertificate") if k in record}
                      for p, record in policies.items()}
        elif args.command == "shared-clock":
            from tempfile import TemporaryDirectory

            from .continuous import compile_targets
            from .shared_clock import write_study
            bundle = json.loads(args.bundle.read_bytes())
            with TemporaryDirectory() as tmp:
                targets = compile_targets(bundle, tmp, cache={})
            args.out.parent.mkdir(parents=True, exist_ok=True)
            result = write_study(args.out, bundle, targets, flight_ns=args.flight_ns)
        elif args.command == "compose-circuit":
            from .blocks import BLOCK_ARCHIVE, composition, load_blocks
            report = composition(json.loads(args.bundle.read_bytes()), load_blocks(args.library or BLOCK_ARCHIVE),
                                 simulate=args.simulate)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            result = {k: v for k, v in report.items() if k != "calls"}
        elif args.command == "check-online":
            from .online import factory_order_proof, read_study, retry_study, slot_reuse_proof
            if args.branch is not None and args.design is None:
                raise ValueError("--branch selects a replay for --design")
            if args.seed is not None:
                result = retry_study(args.archive, args.seed, attempt_limit=args.attempt_limit)
            elif args.factory_order or args.slot_reuse:
                from zipfile import ZipFile
                _, _, proofs = read_study(args.archive)
                if "adaptive" not in proofs:
                    raise ValueError("work-ion verification requires a linked device bank")
                name, check_ions = (("slotReuse", slot_reuse_proof) if args.slot_reuse
                                    else ("factoryOrder", factory_order_proof))
                with ZipFile(args.archive) as archive:
                    result = check_ions(json.loads(archive.read("adaptive-input.json")), proofs["adaptive"])
                if name in proofs and proofs[name] != result:
                    raise ValueError(f"archived {name} receipt differs from fresh Lean verification")
            else:
                _, rows, proofs = read_study(args.archive, recheck=True, design=args.design, branch_index=args.branch or 0)
                result = {"paths": len(rows), "controller": proofs["controller"]}
                if args.design is not None:
                    result["design"] = str(args.design)
                if "adaptive" in proofs:
                    result["adaptive"] = proofs["adaptive"]
                if "factoryOrder" in proofs:
                    result["factoryOrder"] = proofs["factoryOrder"]
                if "slotReuse" in proofs:
                    result["slotReuse"] = proofs["slotReuse"]
        elif args.command == "compile-local-feedback":
            from .local_feedback import write_bank
            result = write_bank(json.loads(args.bundle.read_bytes()), args.out, args.local_limit,
                                restore_register=args.return_register)
        elif args.command == "check-local-feedback":
            from .local_feedback import replay_bank
            result = replay_bank(args.archive, args.outcomes, design=args.design, statevector=args.statevector,
                                 causal=args.causal, require_retiming=args.require_retiming,
                                 timing_trials=args.timing_trials, timing_attempt_limit=args.timing_attempt_limit,
                                   policy_limit=args.verify_policy, verify_heat=args.verify_thermal,
                                   schedule_heat=args.schedule_cooling,
                                 policy_queries=json.loads(args.policy_queries.read_bytes()) if args.policy_queries else None)
        elif args.command == "next-local-feedback":
            from .local_feedback import next_command
            result = next_command(args.archive, args.module, args.issued, args.observed)
        elif args.command == "online-circuit":
            from tempfile import TemporaryDirectory

            from .online import save_study, target_bank
            bundle = json.loads(args.bundle.read_bytes())
            with TemporaryDirectory() as tmp:
                bank = target_bank(bundle, tmp, args.branch_limit)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                rows = save_study(args.out, bundle, bank, limit=args.branch_limit, flight_ns=args.flight_ns)
            result = {"certifiedPaths": len(rows), "moduleTargets": len(bank["pool"]), "study": str(args.out)}
            if "feedbackPlacement" in bank:
                result["worstShuttlesByModule"] = {m: proof["worstMoves"] for m, proof in bank["feedbackPlacement"].items()}
        elif args.command == "run-online":
            from zipfile import ZipFile, is_zipfile

            from .online import sample_online
            if is_zipfile(args.policy):
                with ZipFile(args.policy) as archive:
                    policy = json.loads(archive.read("policy.json"))
            else:
                policy = json.loads(args.policy.read_bytes())
            result = sample_online(policy, args.seed, attempt_limit=args.attempt_limit)
        elif args.command == "online-reliability":
            from .reliability import check_reliability

            result = check_reliability(args.archive, args.attempt_limit,
                links=json.loads(args.design.read_bytes())["links"] if args.design else None,
                trials=args.trials, seed=args.seed)
        elif args.command == "codesign-native-sequence":
            from .native_codesign import codesign

            if args.source.resolve() == args.out.resolve():
                raise ValueError("use a separate output for the hardware comparison")
            source = args.source.read_text(encoding="utf-8")
            options = dict(bell_bound_ns=args.bell_bound_ns, limit=args.block_limit, seed=args.seed,
                           repeat_unit=args.repeat_unit, shuttle_search=args.shuttle_search, all_windows=args.all_windows,
                           minimize_relay_pairs=args.minimize_relay_pairs, pre_herald=args.pre_herald)
            if args.factory_deadline_ns is not None:
                from .factory_deadline import compile_deadline

                if not args.machines or len(args.machines) != 1:
                    raise ValueError("factory sizing requires one template supplied with --machines")
                result = compile_deadline(source, args.machines[0], args.factory_deadline_ns, args.out,
                                          candidate_limit=args.wiring_limit, **options)
            elif args.factory_lane_budget is not None:
                from .factory_budget import compile_budget

                if not args.machines or len(args.machines) != 1:
                    raise ValueError("a factory lane budget requires one template supplied with --machines")
                result = compile_budget(source, args.machines[0], args.factory_lane_budget, args.out,
                                        candidate_limit=args.wiring_limit, **options)
            else:
                if args.wiring_limit is not None:
                    raise ValueError("--wiring-limit requires a factory lane budget or deadline")
                result = codesign(source, args.machines or args.archives, args.out, machines=bool(args.machines), **options)
        elif args.command == "check-selected-controller":
            from .admission import SELECTED_CONTROLLER, certify
            from .native_sequence import check_original_source

            packet = json.loads(args.witness.read_bytes())
            check_original_source(packet["source"], args.source)
            result = certify(packet, checker=SELECTED_CONTROLLER)
            if args.bundle_out is not None:
                from .admission import run_bytes
                from .controller_bundle import write_bundle

                protected = {p.resolve() for p in (args.witness, args.source) if p is not None}
                if args.bundle_out.resolve() in protected:
                    raise ValueError("use a separate output for the proof bundle")
                write_bundle(args.bundle_out, run_bytes(packet), result)
        elif args.command == "plan-local-blocks":
            from .admission import run_bytes
            from .controller_bundle import write_bundle
            from .local_block_budget import plan_local_blocks

            if args.proof_out and args.proof_out.resolve() in {p.resolve() for p in (args.source, args.machine)}:
                raise ValueError("use a proof destination separate from the source and machine")
            packet, result = plan_local_blocks(args.source.read_text(encoding="utf-8"),
                                               json.loads(args.machine.read_bytes()), args.block_limit)
            if args.proof_out:
                write_bundle(args.proof_out, run_bytes(packet), result)
        elif args.command == "select-channel-profile":
            from .channel_profile import compile_channel_profile, select_channel_profile

            if args.synthesize:
                result = compile_channel_profile(args.source, args.inputs, args.profile, args.out,
                                                 simulate=args.simulate, also=args.also,
                                                 lane_budget=args.lane_budget, candidate_limit=args.candidate_limit,
                                                 limit=64 if args.block_limit is None else args.block_limit)
            else:
                if args.lane_budget is not None or args.candidate_limit is not None:
                    raise ValueError("factory wiring search requires --synthesize")
                if args.block_limit is not None:
                    raise ValueError("--block-limit applies to compilation with --synthesize")
                result = select_channel_profile(args.source, args.inputs, args.profile, args.out,
                                                simulate=args.simulate, machines=args.machines, also=args.also)
        elif args.command == "prove-service-margin":
            from .service_margin import prove_service_margin

            result = prove_service_margin(args.source, args.archives, args.deadline_ns, args.out,
                                          simulate=args.simulate, machines=args.machines)
        elif args.command == "prove-compiled-controllers":
            from .native_codesign import prove_compiled_controllers

            if args.out.resolve() == args.source.resolve():
                raise ValueError("use a separate output for the portfolio proof")
            result = prove_compiled_controllers(args.source.read_text(encoding="utf-8"), args.archives, args.out)
        elif args.command == "check-native-codesign":
            from .native_codesign import check_codesign

            from zipfile import ZipFile
            with ZipFile(args.archive) as archive:
                budgeted = "factory-budget.json" in archive.namelist()
                deadline = ("witness.json" in archive.namelist() and
                            json.loads(archive.read("witness.json")).get("format") == "qccd.factory-deadline.v1")
            if args.factory_deadline_ns is not None and not deadline:
                raise ValueError("expected a factory deadline archive")
            if args.bell_bound_ns is not None and not deadline:
                raise ValueError("the service-bound replay option requires a factory deadline archive")
            if deadline:
                from .factory_deadline import check_deadline

                if args.factory_lane_budget is not None:
                    raise ValueError("expected an exact factory lane budget archive")
                result = check_deadline(args.archive, expected_deadline=args.factory_deadline_ns,
                                        expected_bell_bound=args.bell_bound_ns,
                                        templates=args.machines, source_file=args.source,
                                        selected_out=args.selected_out, portfolio_proof=args.portfolio_proof)
            elif budgeted:
                from .factory_budget import check_budget

                result = check_budget(args.archive, args.selected_out, templates=args.machines,
                                      expected_budget=args.factory_lane_budget, source_file=args.source,
                                      portfolio_proof=args.portfolio_proof)
            else:
                if args.factory_lane_budget is not None:
                    raise ValueError("expected a factory lane budget archive")
                result = check_codesign(args.archive, args.selected_out, machines=args.machines, source_file=args.source,
                                        portfolio_proof=args.portfolio_proof)
        elif args.command == "check-native-portfolio":
            from .library_codesign import check_portfolio
            result = check_portfolio(args.archive, source_file=args.source)
        elif args.command == "compile-native-portfolio":
            from .library_codesign import compile_portfolio
            if args.source.resolve() in {p.resolve() for p in (args.out, args.proof_out) if p}:
                raise ValueError("use separate circuit and output files")
            result = compile_portfolio(args.source.read_text(encoding="utf-8"), args.candidate or [], args.out,
                                       bell_bound_ns=args.bell_bound_ns, proof_out=args.proof_out,
                                       heat_proofs=args.heat_proofs, circuit_specific=args.circuit_specific)
        elif args.command == "build-native-library":
            from .gate_library import build_library

            inputs = {p.resolve() for p in [args.source, args.machine, *(args.alphabet or [])]}
            if any(p and p.resolve() in inputs for p in (args.out, args.proof_out, args.heat_proof_out)):
                raise ValueError("use separate output files for the native library and its proof")
            result = build_library(args.source.read_text(encoding="utf-8"), json.loads(args.machine.read_bytes()),
                                   args.out, args.block_limit, seed=args.seed, bell_bound_ns=args.bell_bound_ns,
                                   alphabet=None if args.alphabet is None else [p.read_text(encoding="utf-8") for p in args.alphabet],
                                   proof_out=args.proof_out, heat_proof_out=args.heat_proof_out)
        elif args.command == "compile-native-sequence":
            from .native_sequence import compile_sequence

            if args.source.resolve() == args.out.resolve() or args.machine and args.machine.resolve() == args.out.resolve():
                raise ValueError("use a separate output archive for the native sequence")
            if sum(map(bool, (args.banks, args.machine, args.library))) != 1:
                raise ValueError("supply one of --machine, --library or installed controller archives")
            if args.route and args.library is None:
                raise ValueError("--route requires an installed --library")
            if args.batch_order and not args.machine:
                raise ValueError("--batch-order requires --machine")
            if args.pre_herald and not args.machine:
                raise ValueError("--pre-herald requires --machine")
            if args.portfolio_proof is not None:
                if not args.machine:
                    raise ValueError("--portfolio-proof requires --machine")
                if args.portfolio_proof.resolve() in {p.resolve() for p in
                        (args.source, args.machine, args.out, args.pair_placement, args.relay_run) if p is not None}:
                    raise ValueError("use a separate file for the generated-controller comparison proof")
            if args.pair_placement and (not args.machine or args.out.resolve() == args.pair_placement.resolve()):
                raise ValueError("--pair-placement requires --machine and a separate output archive")
            if args.relay_run and (not args.machine or args.out.resolve() == args.relay_run.resolve()):
                raise ValueError("--relay-run requires --machine and a separate output archive")
            if args.minimize_relay_pairs and not args.machine:
                raise ValueError("--minimize-relay-pairs requires a machine to place the source circuit")
            if (args.repeat_unit or args.shuttle_search or args.all_windows) and not args.machine:
                raise ValueError("--repeat-unit, --all-windows and --shuttle-search require machine synthesis")
            source = args.source.read_text(encoding="utf-8")
            block_limit = 64 if args.block_limit is None and args.library is None else args.block_limit
            if args.machine:
                from .sequence_synthesis import synthesize_sequence
                machine = json.loads(args.machine.read_bytes())
                if args.pair_placement:
                    from .pair_placement import apply as apply_pair_placement

                    machine = apply_pair_placement(source, machine, json.loads(args.pair_placement.read_bytes()))
                result = synthesize_sequence(source, machine, args.out, block_limit,
                                             seed=args.seed, bell_bound_ns=args.bell_bound_ns, repeat_unit=args.repeat_unit,
                                             commute_independent=args.commute_independent, portfolio_proof=args.portfolio_proof,
                                             batch_order=args.batch_order,
                                             shuttle_search=args.shuttle_search or "all",
                                             relay_run=json.loads(args.relay_run.read_bytes()) if args.relay_run else None,
                                             minimize_relay_pairs=args.minimize_relay_pairs, all_windows=args.all_windows,
                                             pre_herald=args.pre_herald)
            else:
                result = compile_sequence(source, args.banks, args.out, block_limit,
                                          bell_bound_ns=args.bell_bound_ns, library=args.library, route_library=args.route,
                                          commute_independent=args.commute_independent)
        elif args.command == "plan-native-rounds":
            from .sequence_synthesis import plan_native_rounds
            if args.proof_out and any(args.proof_out.resolve() == p.resolve()
                                      for p in (args.source, args.machine, args.relay_run) if p is not None):
                raise ValueError("use a separate proof output from the circuit, machine and relay run")
            result = plan_native_rounds(args.source.read_text(encoding="utf-8"), json.loads(args.machine.read_bytes()),
                                        args.block_limit, order=args.batch_order, seed=args.seed,
                                        relay_run=json.loads(args.relay_run.read_bytes()) if args.relay_run else None,
                                        proof_out=args.proof_out)
        elif args.command == "plan-native-registers":
            from .sequence_synthesis import plan_native_registers
            if args.out and args.out.resolve() in (args.machine.resolve(), args.source.resolve()):
                raise ValueError("use a separate output file for the register plan")
            result = plan_native_registers(args.source.read_text(encoding="utf-8"), json.loads(args.machine.read_bytes()),
                                           args.block_limit, seed=args.seed)
            if args.out:
                from .admission import run_bytes
                from tempfile import TemporaryDirectory
                args.out.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=args.out.parent) as staging:
                    staged = Path(staging) / "registers.json"
                    staged.write_bytes(run_bytes(result))
                    staged.replace(args.out)
                result = {k: v for k, v in result.items() if k != "registerWitnesses"}
        elif args.command == "check-native-registers":
            from .sequence_synthesis import check_native_registers
            if args.group is not None and args.proof_out is None:
                raise ValueError("--group selects a proof to export with --proof-out")
            if args.proof_out and args.proof_out.resolve() in {p.resolve() for p in (args.plan, args.machine, args.source)}:
                raise ValueError("use a separate output file for the register proof")
            result = check_native_registers(json.loads(args.plan.read_bytes()), args.source.read_text(encoding="utf-8"),
                                            json.loads(args.machine.read_bytes()), proof_out=args.proof_out,
                                            group=0 if args.group is None else args.group)
        elif args.command == "reuse-native-registers":
            from .sequence_synthesis import reuse_native_registers
            if args.proof_out and args.proof_out.resolve() in {args.source.resolve(), args.plan.resolve()}:
                raise ValueError("use a separate output file for the register proof")
            result = reuse_native_registers(args.source.read_text(encoding="utf-8"), json.loads(args.plan.read_bytes()),
                                           group=args.group, proof_out=args.proof_out)
        elif args.command == "plan-native-cover":
            from .native_sequence import plan_archived_cover

            source = args.source.read_text(encoding="utf-8") if args.source else None
            inputs = [args.archive, args.source, *(args.alphabet or [])]
            if args.proof_out and args.proof_out.resolve() in {p.resolve() for p in inputs if p}:
                raise ValueError("use a separate file for the native cover proof")
            result = plan_archived_cover(args.archive, source, args.bell_bound_ns,
                                         capacity=args.capacity, route=args.route, clifford_t=args.clifford_t,
                                         commute_independent=args.commute_independent,
                                         proof_out=args.proof_out,
                                         alphabet=[p.read_text(encoding="utf-8") for p in args.alphabet]
                                         if args.alphabet is not None else None)
        elif args.command == "check-native-sequence":
            from .native_sequence import check_sequence

            if any(out.resolve() == p.resolve()
                   for out in (args.online_proof_out, args.source_order_proof_out, args.batch_windows_proof_out) if out
                   for p in (args.observations, args.relay_run) if p):
                raise ValueError("use a separate proof output from the observations and relay input")
            if args.observations and any(args.observations.resolve() == p.resolve()
                                         for p in (args.design, args.heat_proof_out) if p is not None):
                raise ValueError("use an output file separate from the hardware observations")
            if args.relay_run and args.design and args.design.resolve() == args.relay_run.resolve():
                raise ValueError("use a separate Design output file for the relay run")
            if args.relay_run and args.heat_proof_out and args.heat_proof_out.resolve() == args.relay_run.resolve():
                raise ValueError("use a separate thermal proof output file for the relay run")
            result = check_sequence(args.archive, args.outcomes, args.design, factory_seed=args.factory_seed,
                                    prefetch=args.prefetch, reference_prefetch=args.reference_prefetch,
                                    online_minimum_ns=args.online_prefetch, online_branch_limit=args.online_branch_limit,
                                    online_blocks=args.online_blocks,
                                    arbitration_splits=args.arbitration_splits,
                                    online_proof_out=args.online_proof_out,
                                    source_order_proof_out=args.source_order_proof_out,
                                    batch_windows_proof_out=args.batch_windows_proof_out,
                                    queries=json.loads(args.observations.read_bytes()) if args.observations else (),
                                    heat_cycle=args.heat_cycle, heat_tail=args.heat_tail, heat_proof_out=args.heat_proof_out,
                                    library_heat=args.library_heat,
                                    simulate_all=args.simulate_all, source_file=args.source, original_machine=args.machine,
                                    relay_run=json.loads(args.relay_run.read_bytes()) if args.relay_run else None)
        elif args.command == "check-readouts":
            from zipfile import ZipFile

            from ..cert.toolchain import find
            from .continuous import replay_sweep_cache

            with ZipFile(args.archive) as z:
                bundle = json.loads(z.read("source-run.json"))
                if not args.summary and "summary.json" not in z.namelist():
                    raise ValueError("this archive requires its separate --summary JSON file")
                summary = json.loads(args.summary.read_bytes() if args.summary else z.read("summary.json"))
            summary = replay_sweep_cache(bundle, summary, args.archive, find().fingerprint(), recheck=True)
            result = {"checkedBranches": len(summary["branches"]), "sourceSha256": summary["sourceSha256"]}
            if "coverageTheorem" in summary["semantics"]:
                result["coverageTheorem"] = summary["semantics"]["coverageTheorem"]
            if "sourceRouting" in summary["semantics"]:
                result["sourceRouting"] = summary["semantics"]["sourceRouting"]
            if "channelTheorem" in summary["semantics"]:
                result["channelTheorem"] = summary["semantics"]["channelTheorem"]
            if "layoutRoutes" in summary["semantics"]:
                routes = summary["semantics"]["layoutRoutes"]
                result["routingTheorem"] = routes["theorem"]
                result["roundTripsPerBranch"] = [case["roundTrips"] for case in routes["cases"]]
        elif args.command == "check-endpoints":
            from .admission import FACTORY_SHARING, NETWORK_SEMANTICS, certify, receipt_matches, verification_session
            from .continuous import certify_endpoints, certify_network, endpoint_receipt_matches, network_checker, read_native_record

            record = read_native_record(args.targets)
            bundle = json.loads(args.bundle.read_bytes())
            if args.design and "endpointClock" not in record:
                raise ValueError("a joint design needs an archived physical clock")
            if args.share_factory is not None and not 0 <= args.share_factory < len(bundle["machine"]["slots"]):
                raise ValueError("factory module is outside the submitted machine")
            if args.share_factory is not None and "endpointClock" not in record:
                raise ValueError("comparing factory lanes requires an archived physical clock")
            if bundle["machine"].get("routing") == "bridge" and "endpointClock" not in record:
                raise ValueError("checking a routed native circuit requires its shared physical clock")
            with verification_session():
                result = certify_endpoints(bundle, record["targets"], clock=record.get("endpointClock"))
                network_routing = result.get("networkRouting")
                if "endpointSemantics" in record and not endpoint_receipt_matches(record["endpointSemantics"], result):
                    raise ValueError("archived endpoint semantics differ from fresh Lean verification")
                network = None
                if "endpointClock" in record:
                    network = certify_network(bundle, record["targets"], record["endpointClock"])
                    checker = network_checker(bundle, NETWORK_SEMANTICS)
                    if "networkSemantics" in record and not receipt_matches(record["networkSemantics"], network, checker):
                        raise ValueError("archived shared-register proof differs from fresh Lean verification")
                    if args.share_factory is not None:
                        sharing = certify({"clock": record["endpointClock"], "machine": bundle["machine"],
                                           "owner": args.share_factory}, checker=FACTORY_SHARING)
            if args.statevector:
                from .boundary_replay import simulate_boundaries, simulate_network

                if "endpointClock" not in record:
                    raise ValueError("joint segment replay requires an archived physical clock")
                result = {"proof": result, "simulation": simulate_boundaries(bundle, result)}
                result["networkReplay"] = simulate_network(bundle, network)
            if network is not None:
                result["networkSemantics"] = network
            if args.share_factory is not None:
                result["factorySharing"] = sharing
            if args.design:
                from tempfile import TemporaryDirectory
                from .chain_swaps import with_swaps
                from .continuous import render_machine_design, render_timed_modules, replay_targets

                _, prepared = replay_targets(bundle, record["targets"])
                clock = record["endpointClock"]
                prepared, nodes, starts, swaps = with_swaps(bundle, record["targets"], prepared,
                                                            clock["nodes"], clock["starts"],
                                                            clock_model=clock.get("clockModel", "studio"))
                if swaps:
                    result["swaps"] = swaps
                with TemporaryDirectory() as frames:
                    scene_clock = render_timed_modules(bundle, record["targets"], prepared, frames, nodes, starts)
                    result["design"] = str(render_machine_design(bundle, frames, scene_clock, args.design,
                                                                 network_routing=network_routing))
        elif args.command == "native-circuit":
            from .admission import certify
            from .boundary_replay import simulate_boundaries, simulate_network
            from .circuit_replay import check_inputs
            from .continuous import (
                MAX_REFERENCE_DATA, certify_endpoints, certify_network, certify_output,
                compile_targets,
                endpoint_clock,
                read_native_record,
                render_machine_design,
                render_modules,
                study_native,
                sweep_readouts,
            )
            bundle = json.loads(args.bundle.read_bytes())
            check_inputs(bundle)
            logical = certify(bundle, circuit=True)
            targets = (read_native_record(args.targets)["targets"] if args.targets else
                       compile_targets(bundle, args.out / "modules"))
            has_devices = all("execution" in t and "design" in t for t in targets.values())
            if ("endpoints" in bundle["machine"] or "routing" in bundle) and not has_devices:
                raise ValueError("declared layouts and routed sources require native executions and effective devices")
            results, prepared = study_native(bundle, targets, flight_ns=args.flight_ns)
            exact = certify_output(bundle, targets, results, prepared)
            scene_clock = render_modules(bundle, targets, results, prepared, args.out)
            record = {"targets": targets, "receipts": {k: v["receipt"] for k, v in results.items()},
                      "exact": exact["receipt"] if exact else None}
            if has_devices:
                record["endpointClock"] = endpoint_clock(results["route-aware"])
                record["endpointSemantics"] = certify_endpoints(bundle, targets, clock=record["endpointClock"])
                record["networkSemantics"] = certify_network(bundle, targets, record["endpointClock"])
                small = len(bundle["machine"]["homes"]) <= MAX_REFERENCE_DATA
                record["endpointReplay"] = simulate_boundaries(bundle, record["endpointSemantics"]) if small else None
                record["networkReplay"] = simulate_network(bundle, record["networkSemantics"]) if small else None
            for name, doc in (("native-programs", record), ("native-schedules", results), ("native-branch", exact)):
                (args.out / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            result = {"logical": logical["theorem"], "exactNative": record["exact"], "policies": {
                k: {f: v[f] for f in ("dataReadyNs", "allReturnedNs", "simulation")} for k, v in results.items()}}
            if "endpointSemantics" in record:
                result["design"] = str(render_machine_design(bundle, args.out, scene_clock, args.out / "design.html",
                                       network_routing=record["endpointSemantics"].get("networkRouting")))
                result["endpointSemantics"] = record["endpointSemantics"]
                result["endpointReplay"] = record["endpointReplay"]
                result["networkSemantics"] = record["networkSemantics"]
                result["networkReplay"] = record["networkReplay"]
            if args.all_readouts:
                sweep = sweep_readouts(bundle, args.out / "readouts", limit=args.branch_limit,
                                       flight_ns=args.flight_ns, archive=args.out / "native-readouts.zip")
                (args.out / "native-readouts.json").write_text(json.dumps(sweep, indent=1) + "\n", encoding="utf-8")
                result["certifiedReadoutBranches"] = len(sweep["branches"])
                result["channelTheorem"] = sweep["semantics"]["channelTheorem"]
        elif args.command == "check-source-requests":
            from .admission import SOURCE_REQUESTS, certify

            result = certify(json.loads(args.input.read_bytes()), checker=SOURCE_REQUESTS)
        elif args.command == "check-selection-clocks":
            from .policy_selection import replay_selection_clocks

            result = replay_selection_clocks(args.archive, factory_budget=factory_timing_request(args))
        elif args.command == "compare-open-service":
            from .open_service import compare_open_service

            occupied = [args.first.resolve(), args.second.resolve()]
            if args.proof_out is not None:
                occupied.append(args.proof_out.resolve())
            if args.out.resolve() in occupied:
                raise ValueError("use a separate output path from the two design archives")
            report = compare_open_service(args.first, args.second, args.minimum_ns, args.job_minimum,
                                          probe_ns=args.probe_ns, statevector=args.statevector, proof_out=args.proof_out)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            result = dict(report=str(args.out), dataReady=report["receipt"]["dataReady"],
                          allReturned=report["receipt"]["allReturned"])
        elif args.command == "select-open-service":
            from .open_service import select_open_portfolio

            occupied = {p.resolve() for p in (*args.archives, args.selected_out, args.proof_out) if p is not None}
            if args.out.resolve() in occupied:
                raise ValueError("use a separate output path from the design archives and exports")
            report = select_open_portfolio(args.archives, args.minimum_ns, [tuple(j) for j in args.job_minimum],
                                           probe_ns=args.probe_ns, objective=args.objective,
                                           statevector=args.statevector, selected_out=args.selected_out,
                                           proof_out=args.proof_out)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            receipt = report["receipt"]
            result = dict(report=str(args.out), objective=args.objective, selected=report["selected"],
                          designs=[d["sha256"] for d in report["designs"]],
                          maxDelayNs={k: receipt[k]["maxDelayNs"] for k in ("dataReady", "allReturned")},
                          selectedBy={k: receipt[k]["selected"] for k in ("dataReady", "allReturned")})
        elif args.command == "select-design":
            from .design_selection import select_design

            occupied = [*args.archives, *(p for p in (args.selected_out, args.proof_out) if p)]
            factory_budget = factory_timing_request(args)
            if args.factory_template is not None:
                if args.factory_template.resolve() in {p.resolve() for p in (args.selected_out, args.proof_out) if p}:
                    raise ValueError("use separate output paths from the factory template")
                occupied.append(args.factory_template)
            if args.out.resolve() in {path.resolve() for path in occupied}:
                raise ValueError("use a separate file for the design selection report")
            if args.all_feedback is None:
                if args.proof_out is not None:
                    raise ValueError("--proof-out requires --all-feedback")
                report = select_design(args.archives, args.service_ns, args.job_ns, objective=args.objective,
                                       selected_out=args.selected_out, statevector=args.statevector, factory_budget=factory_budget)
            else:
                from .policy_selection import select_policies

                report = select_policies(args.archives, args.service_ns, args.job_ns, limit=args.all_feedback,
                                         objective=args.objective, selected_out=args.selected_out, statevector=args.statevector,
                                         proof_out=args.proof_out, factory_budget=factory_budget)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            result = dict(selected=report["designs"][report["selected"]]["archive"], objective=args.objective,
                          maxDelayNs=report["receipt"][args.objective]["maxDelayNs"], report=str(args.out))
            if "factoryBudget" in report:
                result["factoryWirings"] = report["factoryBudget"]["proof"]["candidates"]
        elif args.command in ("optimize-residents", "check-residents"):
            from .resident_itineraries import optimize_residents, recheck
            if args.command == "optimize-residents":
                if args.machine_out and args.out.resolve() == args.machine_out.resolve():
                    raise ValueError("use distinct destinations for the machine and its evidence")
                record = optimize_residents(args.qasm.read_text(encoding="utf-8"),
                                            json.loads(args.machine.read_bytes()), args.limit, requests_dir=args.requests_dir)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
                if args.machine_out:
                    if record["status"] != "routed":
                        raise ValueError("no common resident placement; the infeasibility proof was saved")
                    args.machine_out.parent.mkdir(parents=True, exist_ok=True)
                    args.machine_out.write_text(json.dumps(record["machine"], indent=2) + "\n", encoding="utf-8")
            else:
                if bool(args.run) != bool(args.targets):
                    raise ValueError("supply both the realized run and its native targets")
                record = recheck(json.loads(args.bundle.read_bytes()))
            result = dict(status=record["status"], modules=record["modules"])
            if args.command == "check-residents" and args.run:
                from .continuous import read_native_record
                from .resident_itineraries import check_execution

                result["execution"] = check_execution(record, json.loads(args.run.read_bytes()),
                                                      read_native_record(args.targets))
        elif args.command in ("assess-shuttles", "check-shuttles"):
            from .shuttles import assess
            if args.command == "assess-shuttles":
                record = assess(json.loads(args.machine.read_bytes()), args.module, args.initial,
                                [[int(ion), site] for ion, site in args.pin], args.max_events)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            else:
                saved = json.loads(args.bundle.read_bytes())
                record = assess(saved["machine"], saved["module"], saved["initial"], saved["pins"], saved["maxEvents"])
                if record != saved:
                    raise ValueError("saved shuttle assessment differs from the checked device, rules or route")
            result = record["receipt"]
        elif args.command == "assess-ports":
            from .admission import FACTORY_PORTS, certify, run_bytes
            from .circuit import usable_slots, validate_machine
            from .circuit_clock import port_witness
            from .endpoints import layouts

            machine = json.loads(args.machine.read_bytes())
            if "endpoints" not in machine or "homes" not in machine:
                raise ValueError("assess-ports requires endpoint floorplans and resident homes")
            validate_machine(machine, len(machine["homes"]))
            hardware = layouts(machine)
            allocation = dict(machine=machine, portAllocations=port_witness(hardware, usable_slots(machine, hardware)))
            result = certify(allocation, checker=FACTORY_PORTS)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(run_bytes(result))
        elif args.command in ("optimize-pairs", "check-pairs"):
            from .admission import run_bytes, verification_session
            from .pair_placement import optimize, verify, verify_native

            with verification_session():
                if args.command == "check-pairs":
                    record = json.loads(args.placement.read_bytes())
                    result = (verify_native(record, args.native) if args.native else
                              verify(record, run=json.loads(args.run.read_bytes()) if args.run else None))
                else:
                    paths = [p.resolve() for p in (args.out, args.machine_out) if p]
                    if len(set(paths)) != len(paths) or set(paths) & {args.qasm.resolve(), args.machine.resolve()}:
                        raise ValueError("use separate paths for the inputs, placement evidence and exported machine")
                    source = args.qasm.read_text(encoding="utf-8")
                    machine = json.loads(args.machine.read_bytes())
                    record = optimize(source, machine)
                    result = record["certificate"]
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                    args.out.write_bytes(run_bytes(record))
                    if args.machine_out:
                        if result["status"] != "optimal":
                            raise ValueError("infeasibility proof saved; no placed machine to export")
                        args.machine_out.parent.mkdir(parents=True, exist_ok=True)
                        args.machine_out.write_bytes(run_bytes(dict(machine, homes=result["dataHomes"])))
        elif args.command == "assess-relays":
            from .admission import run_bytes
            from .optical_cut import assess_relays

            source = args.qasm.read_text(encoding="utf-8")
            machine = json.loads(args.machine.read_bytes())
            record = assess_relays(source, machine, optimize_placement=args.optimize_placement)
            result = record["certificate"]
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(run_bytes(record))
        elif args.command in ("compile-circuit", "check-circuit"):
            from .admission import certify, run_bytes, verification_session
            from .circuit import check_performance, compile_circuit
            from .circuit_clock import PLAN_FORMATS, certify_dispatch, forecast, plan_circuit
            from .circuit_replay import check_clifford, check_inputs, simulate_process
            from .optical_cut import (
                FORMAT as CUT_FORMAT, DIRECT_FORMAT, PLACEMENT_FORMAT, RAIL_FORMAT, RAIL_SEAT_FORMAT,
                SEAT_FORMAT, OpticalPlacementError, apply_placement,
                verify_cut, verify_placement,
            )
            if args.command == "compile-circuit":
                machine = json.loads(args.machine.read_bytes())
                if args.factory_port_search is not None:
                    machine["factorySearchLimit"] = args.factory_port_search
                if args.endpoint_routing:
                    machine["endpointRouting"] = args.endpoint_routing
                if args.route_indirect or args.relay_policy or args.relay_placement:
                    machine["routing"] = "bridge"
                if args.minimize_relay_pairs:
                    machine = dict(machine, routing="bridge", relayPlacementObjective="bell-pairs")
                source = args.qasm.read_text(encoding="utf-8")
                if args.relay_placement:
                    machine = apply_placement(source, machine, json.loads(args.relay_placement.read_bytes()))
                if args.pair_placement:
                    from .pair_placement import apply as apply_pair_placement

                    if args.pair_placement.resolve() == args.out.resolve():
                        raise ValueError("use a separate output for the compiled circuit")
                    pair_record = json.loads(args.pair_placement.read_bytes())
                    machine = apply_pair_placement(source, machine, pair_record)
                options = dict(optimize_placement=args.optimize_placement or args.minimize_relay_pairs,
                               relay_policy=args.relay_policy)
                if args.resident_placement:
                    from .resident_itineraries import apply_residents

                    machine = apply_residents(source, machine, json.loads(args.resident_placement.read_bytes()), **options)
                try:
                    bundle = (plan_circuit(source, machine, **options) if args.plan_only else
                              compile_circuit(source, machine, seed=args.seed, attempt_limit=args.attempt_limit, **options))
                except OpticalPlacementError as exc:
                    proof = verify_cut(exc.witness)
                    if args.explain_infeasible is not None:
                        args.explain_infeasible.parent.mkdir(parents=True, exist_ok=True)
                        args.explain_infeasible.write_bytes(run_bytes(dict(exc.witness, certificate=proof)))
                    print(json.dumps(proof, indent=2))
                    raise
                if args.pair_placement and bundle.get("status") == "completed":
                    bundle["pairPlacement"] = pair_record
            else:
                bundle = json.loads(args.bundle.read_bytes())
            all_relay_homes = args.command == "check-circuit" and args.all_relay_homes
            if all_relay_homes and (bundle.get("status") not in ("completed", "planned") or
                                    bundle.get("machine", {}).get("routing") != "bridge"):
                raise ValueError("checking all relay homes requires a planned or completed bridge circuit")
            if bundle.get("format") in (CUT_FORMAT, DIRECT_FORMAT, RAIL_FORMAT, RAIL_SEAT_FORMAT, SEAT_FORMAT, PLACEMENT_FORMAT):
                if args.statevector or args.stabilizers:
                    raise ValueError("quantum simulation requires a compiled execution")
                proof = bundle.pop("certificate")
                result = (verify_placement if bundle["format"] == PLACEMENT_FORMAT else verify_cut)(bundle)
                if run_bytes(result) != run_bytes(proof):
                    kind = "placement" if bundle["format"] == PLACEMENT_FORMAT else "cut"
                    raise ValueError(f"saved optical {kind} differs from fresh Lean verification")
            elif bundle.get("format") in PLAN_FORMATS:
                if args.command == "check-circuit" and (args.statevector or args.stabilizers):
                    raise ValueError("quantum trajectory simulation requires a completed circuit run")
                result = certify_dispatch(bundle)
                schedule = forecast(result, bundle["format"])
                if args.command == "compile-circuit":
                    bundle["schedule"] = schedule
                elif run_bytes(bundle.get("schedule")) != run_bytes(schedule):
                    raise ValueError("saved forecast differs from the Lean scheduler")
                elif "certificate" in bundle and run_bytes(bundle["certificate"]) != run_bytes(result):
                    raise ValueError("saved plan certificate differs from the Lean scheduler")
                if all_relay_homes:
                    from .admission import RELAY_DEMAND
                    from .circuit_clock import relay_demand_input

                    result["relayDemand"] = certify(relay_demand_input(bundle), checker=RELAY_DEMAND)
            elif bundle["status"] == "timeout" and args.command == "compile-circuit":
                result = {"status": "timeout", "sourceGate": bundle["sourceGate"]}
                if "loweredGate" in bundle:
                    result.update(loweredGate=bundle["loweredGate"], relayStep=bundle["relayStep"])
            else:
                check_inputs(bundle)
                with verification_session():
                    result = certify(bundle, circuit=True)
                    if bundle["machine"].get("routing") == "bridge":
                        from .bridge import certify_relay_cost

                        all_relay_homes |= bundle["routing"].get("placement", {}).get("objective") == "bell-pairs"
                        result["relayConsumption"] = certify_relay_cost(bundle, all_homes=all_relay_homes)
                    if "policy" in bundle:
                        result["dispatch"] = certify_dispatch(bundle)
                    if "placement" in bundle:
                        from .placement import certify_placement
                        result["placement"] = certify_placement(bundle)
                    if "pairPlacement" in bundle:
                        from .pair_placement import verify as verify_pair_placement

                        result["bellConsumption"] = verify_pair_placement(bundle["pairPlacement"], run=bundle)
                if args.command == "check-circuit" and ("policy" in bundle or "comparison" in bundle):
                    check_performance(bundle)
                    result["performanceReplayed"] = True
                if args.command == "check-circuit" and args.statevector:
                    result.update(simulate_process(bundle))
                if args.command == "check-circuit" and (args.stabilizers or args.all_bell_signs):
                    result["symbolicReplay"] = check_clifford(bundle, all_bell_signs=args.all_bell_signs)
            if args.command == "compile-circuit":
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        elif args.command == "simulate":
            bundle = simulate(args.qasm.read_text(encoding="utf-8"), args.seed, args.attempt_limit)
            result = check(bundle)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        elif args.command in ("check", "certify"):
            bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
            result = check(bundle)
            if args.command == "certify":
                from .admission import certify
                result["lean_pair_admission"] = certify(bundle)
            elif args.local_out:
                from .local import compile_local
                flight = DEFAULT_FLIGHT_NS if args.flight_ns is None else args.flight_ns
                result["local_consumers"] = compile_local(bundle, args.local_out, flight_ns=flight)
                result["shared_clock"] = str(args.local_out / "shared-clock.json")
            elif args.flight_ns is not None:
                raise ValueError("--flight-ns requires --local-out")
        elif args.command == "check-handoff":
            from .admission import certify
            trace = json.loads(args.witness.read_text(encoding="utf-8"))
            check(trace["run"])
            lanes = trace["lanes"]
            programs = {}
            if args.endpoints:
                from ..cost import corrected_model
                from .local import architecture, local_sources, prepare_consumer
                endpoints = json.loads(args.endpoints.read_text(encoding="utf-8"))
                bundle = trace["run"]
                lanes = {}
                for module, source in local_sources(bundle).items():
                    ep = endpoints[module]
                    if ep["source"] != source:
                        raise ValueError(f"module {module} source disagrees with the recorded branch")
                    arch = architecture(bundle["modules"][module])
                    programs[module], _, lanes[module] = prepare_consumer(
                        module, arch, corrected_model(), ep["target"], bundle["consumer"]["pair"])
            if trace != witness(trace["run"], lanes, trace["flightNs"]):
                raise ValueError("handoff disagrees with the run or the replayed local targets")
            result = certify(trace, handoff=True)
            if args.endpoints:
                result["native_replay"] = native_branch(bundle, programs, result)
        elif args.command == "pipeline":
            result = pipeline(args.seconds, args.seed, raw_capacity=args.raw_capacity,
                              output_capacity=args.output_capacity,
                              consume_every_us=None if args.no_consumer else args.consume_every_us)
        else:
            result = study(args.trials, args.seed)
            if args.lean:
                from .factory import factory_certificate
                result["certificate"] = factory_certificate()
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, BadZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
