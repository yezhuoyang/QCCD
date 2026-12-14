"""Run distributed Lean checkers inside the same QCCDCert build used for local compilation."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory

from ..cert.toolchain import find

CHECKER = Path(__file__).parent / "lean" / "PairAdmission.lean"
NATIVE_CLOCK = CHECKER.with_name("NativeClock.lean")
FACTORY_SHARING = CHECKER.with_name("LaneRefinement.lean")
BLOCK_PREFETCH = CHECKER.with_name("BlockPrefetch.lean")
PREFETCH_SOLVER = CHECKER.with_name("PrefetchSolver.lean")
HERALD_PREFETCH = CHECKER.with_name("HeraldPrefetch.lean")
PARALLEL_DISPATCH = CHECKER.with_name("ParallelDispatch.lean")
ARBITRATION_DISPATCH = CHECKER.with_name("ArbitrationDispatch.lean")
NATIVE_BRANCH = CHECKER.with_name("NativeBranch.lean")
NATIVE_COLUMNS = CHECKER.with_name("NativeColumns.lean")
FACTORY_PROJECTION = CHECKER.with_name("FactoryProjection.lean")
BLOCKS = CHECKER.with_name("BlockComposition.lean")
SHARED_CLOCK = CHECKER.with_name("SharedClock.lean")
PULSE_ORDER = CHECKER.with_name("PulseOrder.lean")
REGISTER_SLICE = CHECKER.with_name("RegisterSlice.lean")
PULSE_PRODUCT = CHECKER.with_name("PulseProduct.lean")
CONTINUOUS_BRANCH = CHECKER.with_name("ContinuousComposition.lean")
SYMBOLIC_ANGLE = CHECKER.with_name("SymbolicAngle.lean")
RAW_DECODER = CHECKER.with_name("RawExecution.lean")
RAW_EXECUTION = CHECKER.with_name("RawPulseSemantics.lean")
FACTORY_HANDOFF = CHECKER.with_name("FactoryHandoff.lean")
ROUTED_HANDOFF = CHECKER.with_name("RoutedHandoff.lean")
ENDPOINT_SEMANTICS = CHECKER.with_name("EndpointSemantics.lean")
NETWORK_SEMANTICS = CHECKER.with_name("NetworkSemantics.lean")
NETWORK_BATCH = CHECKER.with_name("NetworkBatch.lean")
BRIDGE = CHECKER.with_name("Bridge.lean")
BRIDGE_PATH = CHECKER.with_name("BridgePath.lean")
BRIDGE_CONNECTIVITY = CHECKER.with_name("BridgeConnectivity.lean")
BRIDGE_NATIVE = CHECKER.with_name("BridgeNative.lean")
HERALD_CHANNEL = CHECKER.with_name("HeraldChannel.lean")
HERALD_DESIGN = CHECKER.with_name("HeraldDesign.lean")
HERALD_BUDGET = CHECKER.with_name("HeraldBudget.lean")
OPTIMAL_HERALD = CHECKER.with_name("OptimalHeraldChannel.lean")
DEVICE_SCHEDULE = CHECKER.with_name("DeviceSchedule.lean")
DEVICE_RETIMING = CHECKER.with_name("DeviceRetiming.lean")
NETWORK_RETIMING = CHECKER.with_name("NetworkRetiming.lean")
SLOT_REUSE = CHECKER.with_name("SlotReuse.lean")
LAYOUT_NETWORK = CHECKER.with_name("LayoutNetwork.lean")
RETRY_CLOCK = CHECKER.with_name("RetryClock.lean")
OPTIMAL_CLOCK = CHECKER.with_name("OptimalClock.lean")
DURATION_COMPARISON = CHECKER.with_name("DurationComparison.lean")
OPEN_SERVICE = CHECKER.with_name("OpenService.lean")
NATIVE_OPEN_SERVICE = CHECKER.with_name("NativeOpenService.lean")
OPEN_PORTFOLIO = CHECKER.with_name("OpenPortfolio.lean")
POLICY_COMPARISON = CHECKER.with_name("PolicyComparison.lean")
CONTROLLER_COMMANDS = CHECKER.with_name("ControllerCommands.lean")
NATIVE_CONTROLLER_TRACE = CHECKER.with_name("NativeControllerTrace.lean")
CONTROLLER_CLOCK = CHECKER.with_name("ControllerClock.lean")
SOURCE_REQUESTS = CHECKER.with_name("SourceRequests.lean")
NATIVE_SEQUENCE = CHECKER.with_name("NativeSequence.lean")
ROUTED_SEQUENCE = CHECKER.with_name("RoutedSequence.lean")
NATIVE_CODESIGN = CHECKER.with_name("NativeCodesign.lean")
CODESIGN_SUBMISSION = CHECKER.with_name("CodesignSubmission.lean")
DIRECT_SUBMISSION = CHECKER.with_name("DirectSubmission.lean")
PLACED_SUBMISSION = CHECKER.with_name("PlacedSubmission.lean")
NATIVE_SEAT_CUT = CHECKER.with_name("NativeSeatCut.lean")
NATIVE_SEAT_SUBMISSION = CHECKER.with_name("NativeSeatSubmission.lean")
NATIVE_RAIL_CUT = CHECKER.with_name("NativeRailCut.lean")
NATIVE_RAIL_SUBMISSION = CHECKER.with_name("NativeRailSubmission.lean")
RAIL_SEAT_CUT = CHECKER.with_name("RailSeatCut.lean")
RAIL_SEAT_SUBMISSION = CHECKER.with_name("RailSeatSubmission.lean")
RESERVED_RELAY_PORTS = CHECKER.with_name("ReservedRelayPorts.lean")
DIRECT_PLACEMENT = CHECKER.with_name("DirectPlacement.lean")
PAIR_PLACEMENT = CHECKER.with_name("PairPlacement.lean")
RELAY_COST = CHECKER.with_name("RelayCost.lean")
RELAY_PLACEMENT_COST = CHECKER.with_name("RelayPlacementCost.lean")
NATIVE_RELAY_COST = CHECKER.with_name("NativeRelayCost.lean")
ORDERED_RELAY_COST = CHECKER.with_name("OrderedRelayCost.lean")
RELAY_DEMAND = CHECKER.with_name("RelayDemand.lean")
PLANNED_RELAY_NATIVE = CHECKER.with_name("PlannedRelayNative.lean")
PLANNED_RELAY_ROUNDS = CHECKER.with_name("PlannedRelayRounds.lean")
SYNTHESIZED_MACHINE = CHECKER.with_name("SynthesizedMachine.lean")
SOURCE_LOWERING = CHECKER.with_name("SourceLowering.lean")
LOCAL_BLOCK_BUDGET = CHECKER.with_name("LocalBlockBudget.lean")
NATIVE_BLOCK_BUDGET = CHECKER.with_name("NativeBlockBudget.lean")
NATIVE_WINDOWS = CHECKER.with_name("NativeWindows.lean")
BATCH_WINDOWS = CHECKER.with_name("BatchWindows.lean")
BELL_DEPTH = CHECKER.with_name("BellDepth.lean")
ROUND_RESOURCES = CHECKER.with_name("RoundResources.lean")
REGISTER_FAMILIES = CHECKER.with_name("RegisterFamilies.lean")
REGISTER_LIBRARIES = CHECKER.with_name("RegisterLibraries.lean")
NATIVE_COVER_SEARCH = CHECKER.with_name("NativeCoverSearch.lean")
NATIVE_COVER_INPUT = CHECKER.with_name("NativeCoverInput.lean")
JOIN_CAPACITY = CHECKER.with_name("JoinCapacity.lean")
LIBRARY_LANGUAGE = CHECKER.with_name("LibraryLanguage.lean")
LIBRARY_CONTROLLER = CHECKER.with_name("LibraryController.lean")
TRACE_COVER = CHECKER.with_name("TraceCover.lean")
GATE_PRICE_COVER = CHECKER.with_name("GatePriceCover.lean")
RELAY_LIBRARY = CHECKER.with_name("RelayLibrary.lean")
LIBRARY_CODESIGN = CHECKER.with_name("LibraryCodesign.lean")
LIBRARY_CODESIGN_HEAT = CHECKER.with_name("LibraryCodesignHeat.lean")
FRAGMENT_ROUTES = CHECKER.with_name("FragmentRoutes.lean")
CIRCUIT_PORTFOLIO = CHECKER.with_name("CircuitPortfolio.lean")
NATIVE_RELAY_ROUTES = CHECKER.with_name("NativeRelayRoutes.lean")
PRODUCT_PORTFOLIO = CHECKER.with_name("ProductPortfolio.lean")
ONLINE_CORE = CHECKER.with_name("OnlineCore.lean")
ONLINE = CHECKER.with_name("OnlineController.lean")
ONLINE_RELIABILITY = CHECKER.with_name("OnlineReliabilityCheck.lean")
ADAPTIVE = CHECKER.with_name("AdaptiveExecution.lean")
TIMEOUT = CHECKER.with_name("TimeoutExecution.lean")
PLACEMENT = CHECKER.with_name("Placement.lean")
CIRCUIT_CLOCK = CHECKER.with_name("CircuitClockCheck.lean")
PORT_DISPATCH = CHECKER.with_name("PortDispatch.lean")
FACTORY_BUDGET = CHECKER.with_name("FactoryBudget.lean")
FACTORY_PORTFOLIO = CHECKER.with_name("FactoryPortfolio.lean")
SELECTED_CONTROLLER = CHECKER.with_name("SelectedController.lean")
CONTROLLER_PORTFOLIO = CHECKER.with_name("ControllerPortfolio.lean")
FACTORY_DEADLINE = CHECKER.with_name("FactoryDeadline.lean")
SERVICE_MARGIN = CHECKER.with_name("ServiceMargin.lean")
CHANNEL_PROFILE = CHECKER.with_name("ChannelProfile.lean")
BLOCK_LIMITED_MACHINES = CHECKER.with_name("BlockLimitedMachines.lean")
NATIVE_BLOCK_MACHINES = CHECKER.with_name("NativeBlockMachines.lean")
CHANNEL_MACHINES = CHECKER.with_name("ChannelMachines.lean")
CHANNEL_WIRINGS = CHECKER.with_name("ChannelWirings.lean")
FACTORY_PORTS = CHECKER.with_name("FactoryPortCheck.lean")
INSTALLED_PORTS = CHECKER.with_name("InstalledPorts.lean")
ENDPOINT_ROUTE = CHECKER.with_name("EndpointRouteSearch.lean")
REGISTER_RETURN = CHECKER.with_name("RegisterReturnSearch.lean")
JOINT_SHUTTLES = CHECKER.with_name("JointShuttles.lean")
JOINT_ENDPOINT = CHECKER.with_name("JointEndpoint.lean")
JOINT_ITINERARY = CHECKER.with_name("JointItinerary.lean")
JOINT_REGISTER_RETURN = CHECKER.with_name("JointRegisterReturn.lean")
RESIDENT_ITINERARIES = CHECKER.with_name("ResidentItineraries.lean")
RESIDENT_FEEDBACK = CHECKER.with_name("ResidentFeedback.lean")
RESIDENT_ROUTE = CHECKER.with_name("ResidentRouting.lean")
RESIDENT_NETWORK = CHECKER.with_name("ResidentNetwork.lean")
FEEDBACK_PLACEMENT = CHECKER.with_name("FeedbackPlacement.lean")
LOCAL_FEEDBACK = CHECKER.with_name("LocalFeedback.lean")
NATIVE_LOCAL_FEEDBACK = CHECKER.with_name("NativeLocalFeedback.lean")
SCHEDULED_FEEDBACK = CHECKER.with_name("ScheduledFeedback.lean")
CAUSAL_FEEDBACK = CHECKER.with_name("CausalFeedback.lean")
FEEDBACK_DISPATCH = CHECKER.with_name("FeedbackDispatch.lean")
RETIMED_DISPATCH = CHECKER.with_name("RetimedDispatch.lean")
FEEDBACK_POLICY = CHECKER.with_name("FeedbackPolicy.lean")
RETIMED_CHANNEL = CHECKER.with_name("RetimedChannel.lean")
RETIMED_PLAYBACK = CHECKER.with_name("RetimedPlayback.lean")
THERMAL_BINDING = CHECKER.with_name("ThermalBinding.lean")
SEQUENCE_HEAT = CHECKER.with_name("SequenceHeat.lean")
OPTICAL_CUT = CHECKER.with_name("OpticalCutBinding.lean")
OPTICAL_PLACEMENT = CHECKER.with_name("OpticalPlacement.lean")
OPTICAL_SOURCE = CHECKER.with_name("OpticalSource.lean")
DEPENDENCIES = {FACTORY_PROJECTION: (NATIVE_COLUMNS,), NATIVE_BRANCH: (NATIVE_COLUMNS,), BLOCKS: (NATIVE_COLUMNS, CHECKER),
                SHARED_CLOCK: (NATIVE_CLOCK,), PULSE_ORDER: (NATIVE_COLUMNS, REGISTER_SLICE),
                PULSE_PRODUCT: (NATIVE_COLUMNS, REGISTER_SLICE, PULSE_ORDER),
                CONTINUOUS_BRANCH: (NATIVE_COLUMNS, REGISTER_SLICE, PULSE_ORDER, PULSE_PRODUCT)}
DEPENDENCIES[RAW_EXECUTION] = (*DEPENDENCIES[CONTINUOUS_BRANCH], CONTINUOUS_BRANCH, SYMBOLIC_ANGLE, RAW_DECODER)
DEPENDENCIES[ROUTED_HANDOFF] = (*DEPENDENCIES[RAW_EXECUTION], RAW_EXECUTION, FACTORY_PROJECTION, FACTORY_HANDOFF)
DEPENDENCIES[ENDPOINT_SEMANTICS] = (CHECKER, CHECKER.with_name("EndpointProjection.lean"),
                                    CHECKER.with_name("Interleaving.lean"), CHECKER.with_name("EndpointClock.lean"))
DEPENDENCIES[NETWORK_SEMANTICS] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS,
                                  REGISTER_SLICE, CHECKER.with_name("NetworkCoordinates.lean"),
                                  NATIVE_COLUMNS, FACTORY_PROJECTION, CHECKER.with_name("NetworkFactory.lean"),
                                  CHECKER.with_name("NetworkAtoms.lean"), CHECKER.with_name("NetworkReadout.lean"),
                                  CHECKER.with_name("NetworkProtocol.lean"), CHECKER.with_name("RemoteTransfer.lean"),
                                  CHECKER.with_name("RemoteChannel.lean"), CHECKER.with_name("NetworkCircuit.lean"))
DEPENDENCIES[NETWORK_BATCH] = (*DEPENDENCIES[NETWORK_SEMANTICS], NETWORK_SEMANTICS)
DEPENDENCIES[BRIDGE] = DEPENDENCIES[NETWORK_BATCH]
DEPENDENCIES[REGISTER_FAMILIES] = (*DEPENDENCIES[BRIDGE], BRIDGE)
DEPENDENCIES[REGISTER_LIBRARIES] = (*DEPENDENCIES[REGISTER_FAMILIES], REGISTER_FAMILIES)
DEPENDENCIES[SOURCE_REQUESTS] = (*DEPENDENCIES[BRIDGE], BRIDGE)
DEPENDENCIES[BRIDGE_PATH] = (*DEPENDENCIES[BRIDGE], BRIDGE)
DEPENDENCIES[BRIDGE_CONNECTIVITY] = (*DEPENDENCIES[BRIDGE_PATH], BRIDGE_PATH)
DEPENDENCIES[BRIDGE_NATIVE] = (*DEPENDENCIES[NETWORK_BATCH], NETWORK_BATCH, BRIDGE)
DEPENDENCIES[HERALD_CHANNEL] = (*DEPENDENCIES[BRIDGE_NATIVE], CHECKER.with_name("FactoryReject.lean"))
DEPENDENCIES[HERALD_DESIGN] = (*DEPENDENCIES[HERALD_CHANNEL], HERALD_CHANNEL, CHECKER.with_name("OpticalRetry.lean"))
DEPENDENCIES[HERALD_BUDGET] = (NATIVE_COLUMNS, FACTORY_PROJECTION)
DEPENDENCIES[OPTIMAL_HERALD] = (*DEPENDENCIES[HERALD_DESIGN], HERALD_DESIGN, HERALD_BUDGET)
DEPENDENCIES[DEVICE_SCHEDULE] = (CHECKER, CHECKER.with_name("EndpointProjection.lean"), CHECKER.with_name("EndpointClock.lean"))
DEPENDENCIES[DEVICE_RETIMING] = (*DEPENDENCIES[DEVICE_SCHEDULE], DEVICE_SCHEDULE)
DEPENDENCIES[NETWORK_RETIMING] = (*DEPENDENCIES[DEVICE_RETIMING], DEVICE_RETIMING,
                                  CHECKER.with_name("RetrySchedule.lean"), CHECKER.with_name("EarliestIssue.lean"),
                                  CHECKER.with_name("Interleaving.lean"), ENDPOINT_SEMANTICS,
                                  CHECKER.with_name("ClockPrecedence.lean"), CHECKER.with_name("ProtocolTiming.lean"))
DEPENDENCIES[LAYOUT_NETWORK] = (*DEPENDENCIES[ROUTED_HANDOFF], ROUTED_HANDOFF)
DEPENDENCIES[RETRY_CLOCK] = (NATIVE_CLOCK, CHECKER.with_name("RetrySchedule.lean"))
DEPENDENCIES[OPTIMAL_CLOCK] = (*DEPENDENCIES[RETRY_CLOCK], CHECKER.with_name("EarliestIssue.lean"))
DEPENDENCIES[BLOCK_PREFETCH] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], CHECKER.with_name("RetrySchedule.lean"),
                                CHECKER.with_name("SymbolicClock.lean"), CHECKER.with_name("ThermalSafety.lean"))
DEPENDENCIES[PREFETCH_SOLVER] = (*DEPENDENCIES[BLOCK_PREFETCH], BLOCK_PREFETCH)
DEPENDENCIES[FACTORY_SHARING] = (CHECKER.with_name("FactoryResources.lean"), CHECKER.with_name("RetrySchedule.lean"),
                                 CHECKER.with_name("EarliestIssue.lean"), NATIVE_CLOCK)
DEPENDENCIES[DURATION_COMPARISON] = (*DEPENDENCIES[RETRY_CLOCK], RETRY_CLOCK, CHECKER.with_name("SymbolicClock.lean"))
DEPENDENCIES[POLICY_COMPARISON] = (*DEPENDENCIES[DURATION_COMPARISON], DURATION_COMPARISON)
DEPENDENCIES[OPEN_SERVICE] = (*DEPENDENCIES[DURATION_COMPARISON], DURATION_COMPARISON)
DEPENDENCIES[NATIVE_CONTROLLER_TRACE] = (*DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING, CONTROLLER_COMMANDS)
DEPENDENCIES[CONTROLLER_CLOCK] = (*DEPENDENCIES[POLICY_COMPARISON], POLICY_COMPARISON, CONTROLLER_COMMANDS)
DEPENDENCIES[ONLINE] = (ONLINE_CORE,)
DEPENDENCIES[ONLINE_RELIABILITY] = (CHECKER, ONLINE_CORE, NATIVE_COLUMNS, FACTORY_PROJECTION,
                                    CHECKER.with_name("FactoryReject.lean"), CHECKER.with_name("OpticalRetry.lean"),
                                    CHECKER.with_name("OnlineReliability.lean"))
DEPENDENCIES[ADAPTIVE] = (*DEPENDENCIES[ROUTED_HANDOFF], ROUTED_HANDOFF, ONLINE_CORE)
DEPENDENCIES[TIMEOUT] = (*DEPENDENCIES[ADAPTIVE], ADAPTIVE)
DEPENDENCIES[SLOT_REUSE] = (*DEPENDENCIES[ADAPTIVE], ADAPTIVE)
DEPENDENCIES[PLACEMENT] = (CHECKER,)
DEPENDENCIES[CIRCUIT_CLOCK] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS,
                               CHECKER.with_name("RetrySchedule.lean"), CHECKER.with_name("EarliestIssue.lean"),
                               CHECKER.with_name("CircuitClock.lean"), CHECKER.with_name("CircuitClockSemantics.lean"),
                               CHECKER.with_name("CircuitClockBinding.lean"), CHECKER.with_name("FactoryPortCapacity.lean"),
                               CHECKER.with_name("FactoryPortAllocator.lean"), CHECKER.with_name("TransportCut.lean"),
                               FACTORY_PORTS)
DEPENDENCIES[FACTORY_PORTS] = (CHECKER, CHECKER.with_name("FactoryPortCapacity.lean"),
                               CHECKER.with_name("FactoryPortAllocator.lean"), CHECKER.with_name("TransportCut.lean"))
DEPENDENCIES[PORT_DISPATCH] = (*DEPENDENCIES[CIRCUIT_CLOCK], CIRCUIT_CLOCK)
DEPENDENCIES[INSTALLED_PORTS] = (*DEPENDENCIES[FACTORY_PORTS], FACTORY_PORTS)
DEPENDENCIES[ENDPOINT_ROUTE] = (CHECKER.with_name("PlacementSearch.lean"),)
DEPENDENCIES[REGISTER_RETURN] = (*DEPENDENCIES[ENDPOINT_ROUTE], ENDPOINT_ROUTE)
DEPENDENCIES[JOINT_SHUTTLES] = DEPENDENCIES[ENDPOINT_ROUTE]
DEPENDENCIES[JOINT_ENDPOINT] = (*DEPENDENCIES[ENDPOINT_ROUTE], ENDPOINT_ROUTE, JOINT_SHUTTLES)
DEPENDENCIES[JOINT_ITINERARY] = DEPENDENCIES[JOINT_ENDPOINT]
DEPENDENCIES[JOINT_REGISTER_RETURN] = (*DEPENDENCIES[JOINT_ITINERARY], JOINT_ITINERARY)
DEPENDENCIES[RESIDENT_ROUTE] = (*DEPENDENCIES[ENDPOINT_ROUTE], ENDPOINT_ROUTE)
DEPENDENCIES[RESIDENT_NETWORK] = (*DEPENDENCIES[RESIDENT_ROUTE], RESIDENT_ROUTE)
DEPENDENCIES[FEEDBACK_PLACEMENT] = DEPENDENCIES[RESIDENT_NETWORK]
DEPENDENCIES[RESIDENT_ITINERARIES] = (*DEPENDENCIES[JOINT_ITINERARY], JOINT_ITINERARY, RESIDENT_ROUTE, FEEDBACK_PLACEMENT)
DEPENDENCIES[LOCAL_FEEDBACK] = (CHECKER, CHECKER.with_name("EndpointProjection.lean"))
DEPENDENCIES[NATIVE_LOCAL_FEEDBACK] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS, LOCAL_FEEDBACK)
DEPENDENCIES[RESIDENT_FEEDBACK] = (*DEPENDENCIES[RESIDENT_ITINERARIES], RESIDENT_ITINERARIES,
                                   *DEPENDENCIES[NATIVE_LOCAL_FEEDBACK])
DEPENDENCIES[SCHEDULED_FEEDBACK] = (*DEPENDENCIES[NATIVE_LOCAL_FEEDBACK], NATIVE_LOCAL_FEEDBACK)
DEPENDENCIES[CAUSAL_FEEDBACK] = (*DEPENDENCIES[SCHEDULED_FEEDBACK], SCHEDULED_FEEDBACK)
DEPENDENCIES[FEEDBACK_DISPATCH] = (*DEPENDENCIES[CAUSAL_FEEDBACK], CAUSAL_FEEDBACK)
DEPENDENCIES[RETIMED_DISPATCH] = tuple(dict.fromkeys(
    (*DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING, *DEPENDENCIES[CAUSAL_FEEDBACK], CAUSAL_FEEDBACK)))
DEPENDENCIES[FEEDBACK_POLICY] = tuple(dict.fromkeys((
    *DEPENDENCIES[RETIMED_DISPATCH], RETIMED_DISPATCH, *DEPENDENCIES[NETWORK_BATCH], NETWORK_BATCH,
    *(CHECKER.with_name(name + ".lean") for name in (
        "SymbolicClock", "BranchAgreement", "ObservedService", "ObservedPolicy")))))
DEPENDENCIES[HERALD_PREFETCH] = tuple(dict.fromkeys((
    *DEPENDENCIES[FEEDBACK_POLICY], FEEDBACK_POLICY, *DEPENDENCIES[BLOCK_PREFETCH], BLOCK_PREFETCH,
    CHECKER.with_name("HeraldClock.lean"))))
DEPENDENCIES[RETIMED_CHANNEL] = tuple(dict.fromkeys((
    *DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING, *DEPENDENCIES[NETWORK_BATCH], NETWORK_BATCH, BRIDGE,
    CHECKER.with_name("SymbolicClock.lean"), CHECKER.with_name("RetimedInstrument.lean"))))
DEPENDENCIES[NATIVE_OPEN_SERVICE] = tuple(dict.fromkeys((
    *DEPENDENCIES[RETIMED_CHANNEL], RETIMED_CHANNEL, *DEPENDENCIES[SOURCE_REQUESTS], SOURCE_REQUESTS,
    *DEPENDENCIES[NATIVE_CONTROLLER_TRACE], NATIVE_CONTROLLER_TRACE, *DEPENDENCIES[CONTROLLER_CLOCK],
    CONTROLLER_CLOCK, *DEPENDENCIES[OPEN_SERVICE], OPEN_SERVICE)))
DEPENDENCIES[OPEN_PORTFOLIO] = (*DEPENDENCIES[NATIVE_OPEN_SERVICE], NATIVE_OPEN_SERVICE)
DEPENDENCIES[SYNTHESIZED_MACHINE] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS)
DEPENDENCIES[SOURCE_LOWERING] = DEPENDENCIES[SYNTHESIZED_MACHINE]
DEPENDENCIES[NATIVE_WINDOWS] = DEPENDENCIES[SOURCE_LOWERING]
DEPENDENCIES[BATCH_WINDOWS] = (*DEPENDENCIES[NETWORK_SEMANTICS], NATIVE_WINDOWS)
DEPENDENCIES[BELL_DEPTH] = (*DEPENDENCIES[BATCH_WINDOWS], BATCH_WINDOWS)
DEPENDENCIES[ROUND_RESOURCES] = tuple(dict.fromkeys((*DEPENDENCIES[BELL_DEPTH], BELL_DEPTH,
                                                    *DEPENDENCIES[BRIDGE], BRIDGE,
                                                    *DEPENDENCIES[FACTORY_PORTS], FACTORY_PORTS,
                                                    CHECKER.with_name("RoundPorts.lean"))))
DEPENDENCIES[NATIVE_COVER_SEARCH] = (*DEPENDENCIES[SOURCE_LOWERING], CHECKER.with_name("PlacementCover.lean"))
DEPENDENCIES[NATIVE_COVER_INPUT] = tuple(dict.fromkeys((
    *DEPENDENCIES[NATIVE_COVER_SEARCH], NATIVE_COVER_SEARCH, *DEPENDENCIES[NETWORK_RETIMING],
    NETWORK_RETIMING, *DEPENDENCIES[RETRY_CLOCK], CHECKER.with_name("SymbolicClock.lean"),
    CHECKER.with_name("SequenceBudget.lean"))))
DEPENDENCIES[JOIN_CAPACITY] = (*DEPENDENCIES[NATIVE_COVER_INPUT], NATIVE_COVER_INPUT)
DEPENDENCIES[LIBRARY_LANGUAGE] = (*DEPENDENCIES[JOIN_CAPACITY], JOIN_CAPACITY)
DEPENDENCIES[NATIVE_SEQUENCE] = tuple(dict.fromkeys((
    *DEPENDENCIES[FEEDBACK_POLICY], FEEDBACK_POLICY, *DEPENDENCIES[RETIMED_CHANNEL], RETIMED_CHANNEL,
    CHECKER.with_name("SequenceBudget.lean"), CHECKER.with_name("PlacementCover.lean"))))
DEPENDENCIES[ROUTED_SEQUENCE] = (*DEPENDENCIES[NATIVE_SEQUENCE], NATIVE_SEQUENCE)
DEPENDENCIES[PARALLEL_DISPATCH] = (*DEPENDENCIES[ROUTED_SEQUENCE], ROUTED_SEQUENCE,
                                  CHECKER.with_name("BlockDispatch.lean"))
DEPENDENCIES[ARBITRATION_DISPATCH] = (*DEPENDENCIES[PARALLEL_DISPATCH], PARALLEL_DISPATCH,
                                      CHECKER.with_name("Arbitration.lean"))
DEPENDENCIES[LIBRARY_CONTROLLER] = tuple(dict.fromkeys((
    *DEPENDENCIES[LIBRARY_LANGUAGE], LIBRARY_LANGUAGE, *DEPENDENCIES[NATIVE_SEQUENCE], NATIVE_SEQUENCE)))
DEPENDENCIES[TRACE_COVER] = (*DEPENDENCIES[LIBRARY_CONTROLLER], LIBRARY_CONTROLLER)
DEPENDENCIES[GATE_PRICE_COVER] = (*DEPENDENCIES[TRACE_COVER], TRACE_COVER,
                                  CHECKER.with_name("TraceCoverCorrectness.lean"))
DEPENDENCIES[RELAY_LIBRARY] = tuple(dict.fromkeys((
    *DEPENDENCIES[LIBRARY_CONTROLLER], LIBRARY_CONTROLLER, *DEPENDENCIES[BRIDGE_PATH], BRIDGE_PATH)))
DEPENDENCIES[LIBRARY_CODESIGN] = (*DEPENDENCIES[RELAY_LIBRARY], RELAY_LIBRARY)
DEPENDENCIES[NATIVE_CODESIGN] = tuple(dict.fromkeys((
    *DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING, CHECKER.with_name("SymbolicClock.lean"),
    CHECKER.with_name("SequenceBudget.lean"), *DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS)))
DEPENDENCIES[RETIMED_PLAYBACK] = (*DEPENDENCIES[RETIMED_CHANNEL], RETIMED_CHANNEL)
DEPENDENCIES[THERMAL_BINDING] = (*DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING,
                                 CHECKER.with_name("SymbolicClock.lean"), CHECKER.with_name("ThermalSafety.lean"))
DEPENDENCIES[SEQUENCE_HEAT] = (*DEPENDENCIES[THERMAL_BINDING], THERMAL_BINDING)
DEPENDENCIES[LIBRARY_CODESIGN_HEAT] = tuple(dict.fromkeys((
    *DEPENDENCIES[LIBRARY_CODESIGN], LIBRARY_CODESIGN, *DEPENDENCIES[SEQUENCE_HEAT], SEQUENCE_HEAT)))
DEPENDENCIES[FRAGMENT_ROUTES] = (*DEPENDENCIES[LIBRARY_CODESIGN], LIBRARY_CODESIGN)
DEPENDENCIES[CIRCUIT_PORTFOLIO] = tuple(dict.fromkeys((
    *DEPENDENCIES[FRAGMENT_ROUTES], FRAGMENT_ROUTES, *DEPENDENCIES[SEQUENCE_HEAT], SEQUENCE_HEAT)))
DEPENDENCIES[NATIVE_RELAY_ROUTES] = (*DEPENDENCIES[CIRCUIT_PORTFOLIO], CIRCUIT_PORTFOLIO)
DEPENDENCIES[PRODUCT_PORTFOLIO] = (*DEPENDENCIES[NATIVE_RELAY_ROUTES], NATIVE_RELAY_ROUTES,
                                   CHECKER.with_name("RelayProduct.lean"), CHECKER.with_name("RelayProductSearch.lean"))
DEPENDENCIES[OPTICAL_CUT] = (*DEPENDENCIES[BRIDGE_CONNECTIVITY], BRIDGE_CONNECTIVITY,
                            CHECKER.with_name("OpticalCut.lean"))
DEPENDENCIES[CODESIGN_SUBMISSION] = tuple(dict.fromkeys((
    *DEPENDENCIES[NATIVE_CODESIGN], NATIVE_CODESIGN, *DEPENDENCIES[OPTICAL_CUT], OPTICAL_CUT)))
DEPENDENCIES[DIRECT_PLACEMENT] = (*DEPENDENCIES[OPTICAL_CUT], OPTICAL_CUT)
DEPENDENCIES[LOCAL_BLOCK_BUDGET] = (*DEPENDENCIES[OPTICAL_CUT], OPTICAL_CUT, NATIVE_WINDOWS)
DEPENDENCIES[PAIR_PLACEMENT] = (*DEPENDENCIES[DIRECT_PLACEMENT], DIRECT_PLACEMENT)
DEPENDENCIES[RELAY_COST] = (*DEPENDENCIES[PAIR_PLACEMENT], PAIR_PLACEMENT)
DEPENDENCIES[RELAY_PLACEMENT_COST] = (*DEPENDENCIES[RELAY_COST], RELAY_COST)
DEPENDENCIES[NATIVE_RELAY_COST] = tuple(dict.fromkeys((
    *DEPENDENCIES[RELAY_PLACEMENT_COST], RELAY_PLACEMENT_COST,
    *DEPENDENCIES[NETWORK_RETIMING], NETWORK_RETIMING, *DEPENDENCIES[SYNTHESIZED_MACHINE], SYNTHESIZED_MACHINE)))
DEPENDENCIES[ORDERED_RELAY_COST] = (*DEPENDENCIES[NATIVE_RELAY_COST], NATIVE_RELAY_COST)
DEPENDENCIES[RELAY_DEMAND] = (*DEPENDENCIES[RELAY_PLACEMENT_COST], RELAY_PLACEMENT_COST)
DEPENDENCIES[PLANNED_RELAY_NATIVE] = (*DEPENDENCIES[NATIVE_RELAY_COST], NATIVE_RELAY_COST,
                                     RELAY_DEMAND, RESERVED_RELAY_PORTS)
DEPENDENCIES[PLANNED_RELAY_ROUNDS] = tuple(dict.fromkeys((
    *DEPENDENCIES[ROUND_RESOURCES], ROUND_RESOURCES, *DEPENDENCIES[RELAY_DEMAND], RELAY_DEMAND,
    *DEPENDENCIES[SYNTHESIZED_MACHINE], SYNTHESIZED_MACHINE)))
DEPENDENCIES[DIRECT_SUBMISSION] = (*DEPENDENCIES[CODESIGN_SUBMISSION], CODESIGN_SUBMISSION, DIRECT_PLACEMENT)
DEPENDENCIES[PLACED_SUBMISSION] = tuple(dict.fromkeys((
    *DEPENDENCIES[DIRECT_SUBMISSION], DIRECT_SUBMISSION,
    *DEPENDENCIES[SYNTHESIZED_MACHINE], SYNTHESIZED_MACHINE)))
DEPENDENCIES[NATIVE_SEAT_CUT] = (*DEPENDENCIES[DIRECT_PLACEMENT], DIRECT_PLACEMENT,
                                 CHECKER.with_name("FactoryPortCapacity.lean"))
DEPENDENCIES[RESERVED_RELAY_PORTS] = (CHECKER,)
DEPENDENCIES[NATIVE_SEAT_SUBMISSION] = tuple(dict.fromkeys((
    *DEPENDENCIES[PLACED_SUBMISSION], PLACED_SUBMISSION, *DEPENDENCIES[NATIVE_SEAT_CUT], NATIVE_SEAT_CUT)))
DEPENDENCIES[NATIVE_RAIL_CUT] = (*DEPENDENCIES[DIRECT_PLACEMENT], DIRECT_PLACEMENT, CHECKER.with_name("TransportCut.lean"))
DEPENDENCIES[NATIVE_RAIL_SUBMISSION] = tuple(dict.fromkeys((
    *DEPENDENCIES[NATIVE_SEAT_SUBMISSION], NATIVE_SEAT_SUBMISSION, *DEPENDENCIES[NATIVE_RAIL_CUT], NATIVE_RAIL_CUT)))
DEPENDENCIES[RAIL_SEAT_CUT] = tuple(dict.fromkeys((
    *DEPENDENCIES[NATIVE_RAIL_CUT], NATIVE_RAIL_CUT, *DEPENDENCIES[NATIVE_SEAT_CUT], NATIVE_SEAT_CUT)))
DEPENDENCIES[RAIL_SEAT_SUBMISSION] = tuple(dict.fromkeys((
    *DEPENDENCIES[NATIVE_RAIL_SUBMISSION], NATIVE_RAIL_SUBMISSION, *DEPENDENCIES[RAIL_SEAT_CUT], RAIL_SEAT_CUT)))
DEPENDENCIES[FACTORY_PORTFOLIO] = (*DEPENDENCIES[RAIL_SEAT_SUBMISSION], RAIL_SEAT_SUBMISSION, FACTORY_BUDGET)
DEPENDENCIES[SELECTED_CONTROLLER] = tuple(dict.fromkeys((
    *DEPENDENCIES[FACTORY_PORTFOLIO], FACTORY_PORTFOLIO, *DEPENDENCIES[ROUTED_SEQUENCE], ROUTED_SEQUENCE)))
DEPENDENCIES[CONTROLLER_PORTFOLIO] = (*DEPENDENCIES[SELECTED_CONTROLLER], SELECTED_CONTROLLER)
DEPENDENCIES[FACTORY_DEADLINE] = (*DEPENDENCIES[CONTROLLER_PORTFOLIO], CONTROLLER_PORTFOLIO)
DEPENDENCIES[SERVICE_MARGIN] = (*DEPENDENCIES[SELECTED_CONTROLLER], SELECTED_CONTROLLER,
                                CHECKER.with_name("ServiceLimit.lean"))
DEPENDENCIES[CHANNEL_PROFILE] = (*DEPENDENCIES[SERVICE_MARGIN], SERVICE_MARGIN)
DEPENDENCIES[CHANNEL_MACHINES] = (*DEPENDENCIES[CHANNEL_PROFILE], CHANNEL_PROFILE)
DEPENDENCIES[BLOCK_LIMITED_MACHINES] = tuple(dict.fromkeys((*DEPENDENCIES[CHANNEL_MACHINES], CHANNEL_MACHINES,
    *DEPENDENCIES[LOCAL_BLOCK_BUDGET], LOCAL_BLOCK_BUDGET)))
DEPENDENCIES[NATIVE_BLOCK_BUDGET] = tuple(dict.fromkeys((*DEPENDENCIES[LOCAL_BLOCK_BUDGET], LOCAL_BLOCK_BUDGET,
    *DEPENDENCIES[NATIVE_SEAT_CUT], NATIVE_SEAT_CUT)))
DEPENDENCIES[NATIVE_BLOCK_MACHINES] = tuple(dict.fromkeys((*DEPENDENCIES[BLOCK_LIMITED_MACHINES], BLOCK_LIMITED_MACHINES,
    *DEPENDENCIES[NATIVE_BLOCK_BUDGET], NATIVE_BLOCK_BUDGET)))
DEPENDENCIES[CHANNEL_WIRINGS] = (*DEPENDENCIES[CHANNEL_MACHINES], CHANNEL_MACHINES)
DEPENDENCIES[OPTICAL_PLACEMENT] = (*DEPENDENCIES[OPTICAL_CUT], OPTICAL_CUT,
                                  CHECKER.with_name("OpticalSynthesis.lean"),
                                  CHECKER.with_name("RegionalPlacement.lean"))
DEPENDENCIES[OPTICAL_SOURCE] = (*DEPENDENCIES[ENDPOINT_SEMANTICS], ENDPOINT_SEMANTICS,
                               CHECKER.with_name("OpticalCut.lean"))

# Archives issued before the decoder supported multiple data ions per module.
SINGLE_RESIDENT_HASH = {
    RAW_EXECUTION: "2ef8409531cce3c61ffc61ee0f4cd327cd37f5f689b7843b556c4a018883fb00",
    ROUTED_HANDOFF: "80350f3a2002901c037ae6dbae2f05a15476aab7d2ce236cf92a4a33d10626b3",
    ADAPTIVE: "1b8f7063c3f9fc015234f5c2f0d4eb46334987ededf895ea81d8eeccc2db4f5d",
    TIMEOUT: "9b936e06b3c3cf4e12a1b924bf4b46d2623b1f051f4ce7485efa2e01ce6e4146",
}

# Receipts issued before native readout, reset and source-circuit composition.
CHRONOLOGICAL_HASH = {
    NETWORK_SEMANTICS: "b18dcd01ab4263480d5d4dc843d30000883925b369f5702a4c552789fb019635",
    NETWORK_BATCH: "55c416a52cb95e6bcbcd4f6b883601056381edf059a0102f4bd2d7e0d4d7f27f",
}


PRE_PROTOCOL_TIMING_HASH = "2b41c7f0e37dd42784fe4af473a2577d680aab4197587d7f24dd92dbf7fec90c"
# The block checker previously exported only its complete-family report. The
# same block proof now also supplies typed instruments to the sequence compiler.
PRE_SEQUENCE_CHANNEL_HASH = {
    "f883977722937353c3d705d88147c0726a8c201bc5131afcceac5256ba00846c":
        "4afa52d281ad1902833afc1664f8e0b4bbc6fe1a2e6e38f4c0e110de1fd9f922",
    "6e9850ff5605ff1df21bf9540507f65eabf2064db2e0fda560ca08cb107214fc":
        "90a0e52ee7853326828dc111b3526356194c28783e70b0d6df5f5afd64fa95da",
}
# Same native instrument and nominal objective before bounded-service pricing.
RECORDED_SEQUENCE_HASH = {
    False: "732346ae6762d8ea4a6c3d35611d44096dac3609bb628cf74f95a786a503efa9",
    True: "5a585ad08ee9252147a29280248c0e2a905c37a2c25c3ef78ebac08ad19db1f9",
}
NOMINAL_SEQUENCE_HASH = {
    False: "62eda5653c1f3fdf739a00c69e86532b6cf39bc009db0cd98bbb0eb228b71c63",
    True: "b7b24f887d432b8fe83307e85d9b7038a3a28155b9fbadd84de0e20ad1d7530f",
}
# The identical network clock was previously elaborated inside checkCase.
PRIOR_CLOCK_ROWS = {
    "cb7380d2fc047a1b4765272da34230d7f96033d6f1d4f92b8383610234bee8c3": False,
    "46396cc5958b84d57270e771c7025b401d60da37901030e49ae4d9fa000a2ec8": True,
}


# Closed-block receipts retain their exact report after physical splicing was added.
CLOSED_SEQUENCE_HASH = {
    PARALLEL_DISPATCH: {
        "3ff5ce6c640d6af19aa54dec05564309e20160cb669d2f8709cfc7725085779e": {},
        "530b33704a109834870f3998cafe170cad2224a258e2b0599dab3744abb52812": {"factoryLanes": []},
        "84e1b000b45050c06e1b03515b4a463e8480073684956fca6693323b4b0e3c9e": {"reservedWorkPorts": []},
    },
    ARBITRATION_DISPATCH: {
        "d02cedafb583272e91382c440f3e6e70165901c7bb5a3c3d7c69bf684fce5fbc": {},
        "8423efb10d0edb1e7125074f081f76baa6f422f30a8dcee59b0b78c168ec5634": {"factoryLanes": []},
        "20fb8b542ba0dadffdb742f8cfee5f49ccb75a735f970ab15db62cc58162f41e": {"reservedWorkPorts": []},
    },
    CONTROLLER_PORTFOLIO: {
        "388d6302b5bb91a0b2ce553141880aca6701ba40c71f15ce8f1d2b3292f3f256": {},
        "8d7d1937b00f02573f744b000317ca5bed91dc2fc6f8e848278df87672bfaa30": {"factoryLanes": []},
        "ac070818721d2f15cb600171965507109a2238ff9768b218260df30b1fbef443": {"reservedWorkPorts": []},
        "10139cea0feb7cc32dc3cefc84e019abc8e69da74f0f0696d02292849d20a925": {},
        "b615510281d7de63cafff085134221a4c19321f4dd1b2b6d7efe38a5cc6b99eb": {"factoryLanes": []},
        "2ec0d8cd9e986eeae1665edec80fde79bbd35db6bf93ee9a600a3f1f16762a3e": {"reservedWorkPorts": []},
        "adb3ce645c5138647c1975822efa93c0b029739e9e5d09a5e478decdfeaa2754": {},
        "fe46768536c5667c6f712adf3778691316758b5813efc26ea96d48bc2f443d31": {"factoryLanes": []},
        "839b8a86b0156dd52a79081ba8f55de6c1173379d8447f57a63988c21447cbbb": {"reservedWorkPorts": []},
    },
    SELECTED_CONTROLLER: {
        "bb1e1af46c6ee9886f4abc3bbc118ff39e7ea2cb769cf8464ea646f4cacd2bf6": {},
        "099cc921dc899e4e2738959becf0c69081acdff2ea74b40902f7ccc9ec1be8a6": {"factoryLanes": []},
        "a143c4bf0ae33323b18337e1a56d8235835065e337492ae26edf6c4988d801c8": {"reservedWorkPorts": []},
        "96bbe9fb40feb2e9cc6f0688047cf84d19170531f79e9f1f8f1e9eed3eca8269": {},
        "cb96c955655e968691d8fbe2b40b1afdd71282b1c98a282f68f5605c0c025ac9": {"factoryLanes": []},
        "f7aff0e84e189b3315eda8310940e5af8c78bdd8c93b346908ab4f391cf1999c": {"reservedWorkPorts": []},
        "970e4cd2221437125086f5b686e38ab38ccb2adfedc889444d192f2e24a96132": {},
        "04d0be21c5c61c00f9ed43577559cb2abb633e93f58cf413f59f570e7a8cd896": {"factoryLanes": []},
        "d1f732c32cf54d360f21645237e754f313d0479ed1bbba78972f601cbd79ae06": {"reservedWorkPorts": []},
    },
    SEQUENCE_HEAT: {
        # Finite schedules checked before the optional whole-library heat invariant.
        "c85294084c6bde8570431741c0d5e8977d568195b0dd013969fd40418d9c7921": {},
        "f42df790e54e98e65293be84724a7fbb9166fdf8f880ef7e08f8fbc99d0ba221": {"factoryLanes": []},
        "d994a953dfc74864f236380063197ba1d16ace72e880c54c68c77b2432dcc73e": {"reservedWorkPorts": []},
        # Finite-sequence receipts recorded before the optional arbitrary-lap proof.
        "200d89987befd48dfa9e0c020a80d4fe10bf9a497815e17007830f0e2b956314": {},
        "934c7dc31c3f952b610995f05fee41ad637989b469280a04a8c05a0ef0752ac6": {"factoryLanes": []},
        "912441037b7b8abcbafd17de1dc82e176d0aca7f8f7ed0f4b7761e369a2e2e38": {"reservedWorkPorts": []},
        # Before the verified per-block, per-entry heat cache. The full report must still match.
        "77f928bd6aa01cd863d94e655984fcc8b0ae5c3fd0b7fd2c86ac0486a6e083cc": {},
        "c582e6bfa90ce4de8bc8c4ce7f12a3f42d965207b2c88beda0c09c9d1d450c12": {"factoryLanes": []},
        "be0e28832a7c2e452162b744ef771af443a6c82f448a076d2587c6c35561ed13": {"reservedWorkPorts": []},
        "5e92f7e9444f786a0b83a8f5708f6f2b90d87c82162ff7b1eb87f6661bc46f0f": {},
        "66e9d22be77dc5761c65ea1dcdb4a3d43bb877b27d034d066a460d33c2dcb5a3": {"factoryLanes": []},
        "58a3b19ad530f60848bc802ae8e109e22d452c987dff6b33d249733ca35b9402": {"reservedWorkPorts": []},
    },
    NATIVE_SEQUENCE: {
        "3e0490d56b75e8273f84a174b195396c51921a87739b7d7171e47eb02646246c": {},
        "d526cee68d34edb0b573a4d7b0e7ca41f1c56bef6b939fb12dcd9f700262b579": {"factoryLanes": []},
        "00a67487c41d83f2b83c1b4dff14744d86143dd5a0f230c266eec1522be78a21": {"reservedWorkPorts": []},
        "2d999b0d46f6781a39d760364ff46305f737fc73a787f49b8772251b92c32e11": {},
        "5d36b36ce1eec9c80a549167ea7e722e78bff2c0cf1690e82b8630996f0a0017": {"factoryLanes": []},
        "869e18d2e2c6a2b72e69aa4ae562c82b14a4503b26c4d2358870a0ad33cfca0e": {"reservedWorkPorts": []},
        "7be8686892b199a6d87b1679e1671bc6eb8f78d76fdd74d087c6779f4fbacb40": {},
        "46b41a4a417f6a5d8a322d2ffd615a1c3d4056b1604660bde0a74181bf4c3e1b": {'factoryLanes': []},
        "88c516ed7fc8a901d9caa97db077de3b5ef9533414f4bec3a280fc8afd9149f8": {'factoryLanes': [], 'reservedWorkPorts': []},
    },
    ROUTED_SEQUENCE: {
        "c0a6588f87870c2658f5a3e87fef88d584a9dd8ad9c8c7b7fc1820943659bdd9": {},
        "9f227bbacfdfd7e1ef09ade3e2154d42fab113a4d7facb6639022f9cb7bd16e3": {"factoryLanes": []},
        "7c351c45e86b945d396c1e2a05869fbdb8cac0eef6fbb2629ef7627027d01503": {"reservedWorkPorts": []},
        "360ee05001245123580a7e64727d52bc9086cbf9192f55d77dd5d55b0e7221ed": {},
        "25756572b45d3e122959ebb3981c49da9fb3c5b71db4d94effc5a2a420a9f6b0": {"factoryLanes": []},
        "23c21414f4baaa88f1f3b6d2fea559e60869b7ef01ee3ff62bc4f5be74ae7035": {"reservedWorkPorts": []},
        "2307018508427ec2f9319dc3f4254d1874a15954243f2f24331f0164f52fa674": {},
        "e101f8609bdc511051787d19e5322b8cf452f8a765e9f73e47f1e5a626d645a3": {"factoryLanes": []},
        "b7d5706c49f0256c769859dceb259357bfb155170047dab3acb800a89648fa64": {"reservedWorkPorts": []},
        "b4af57ec74b91aaab18422fc34f6da25d4f083b62a762b37b39bb01e3514d692": {},
        "3b3562bbeef655ec277e17c5c6c61594ea29fffc544385c05d05c355e41c1cd0": {'factoryLanes': []},
        "42428f7f6d8c796a02c56b1146d2af2742a76efe711fdc7304f239c657c79474": {'factoryLanes': [], 'reservedWorkPorts': []},
    },
}


def receipt_matches(saved, fresh, checker):
    historical = CLOSED_SEQUENCE_HASH.get(checker, {})
    old = saved.get("checker_sha256")
    if old in historical and fresh["checker_sha256"] == checker_hash(checker, historical[old]):
        return saved == dict(fresh, checker_sha256=old)
    if checker == NATIVE_SEQUENCE and fresh.get("theorem") == "QCCD.Distributed.NativeSequence.retimed_source_channel":
        for lanes, old in RECORDED_SEQUENCE_HASH.items():
            if (saved.get("checker_sha256") == old and "bellBoundNs" not in fresh and
                    fresh["checker_sha256"] == checker_hash(checker, {"factoryLanes": []} if lanes else {})):
                return saved == dict(fresh, checker_sha256=old)
        for lanes, old in NOMINAL_SEQUENCE_HASH.items():
            if (saved.get("checker_sha256") == old and
                    fresh["checker_sha256"] == checker_hash(checker, {"factoryLanes": []} if lanes else {})):
                return saved == dict(fresh, theorem="QCCD.Distributed.NativeSequence.source_channel",
                                     checker_sha256=old)
    # The first whole-itinerary release kept the same stage builder private.
    if checker == JOINT_ITINERARY and saved.get("checker_sha256") == "947c3a82e38c648086684eaa7a9736cae66120e63968e83e94233b78e9d5137c":
        return run_bytes(dict(saved, checker_sha256=checker_hash(checker))) == run_bytes(fresh)
    if checker in (JOINT_ENDPOINT, JOINT_ITINERARY):
        return run_bytes(saved) == run_bytes(fresh)
    if checker == NETWORK_RETIMING and saved.get("checker_sha256") in PRIOR_CLOCK_ROWS:
        lanes = PRIOR_CLOCK_ROWS[saved["checker_sha256"]]
        return dict(saved, checker_sha256=checker_hash(checker, {"factoryLanes": []} if lanes else {})) == fresh
    if checker == NETWORK_RETIMING and saved.get("checker_sha256") == PRE_PROTOCOL_TIMING_HASH:
        previous = {k: v for k, v in fresh.items() if k != "protocolTheorem"}
        previous["cases"] = [{k: v for k, v in case.items() if k != "prerequisites"} for case in fresh["cases"]]
        return saved == dict(previous, checker_sha256=PRE_PROTOCOL_TIMING_HASH)
    if checker in CHRONOLOGICAL_HASH and saved.get("checker_sha256") == CHRONOLOGICAL_HASH[checker]:
        def chronological(case):
            return {k: v for k, v in case.items() if k != "instrument"}
        previous = (chronological(fresh) if checker == NETWORK_SEMANTICS else
                    dict(fresh, cases=[chronological(case) for case in fresh["cases"]]))
        if checker == NETWORK_BATCH:
            previous.pop("channelTheorem", None)
        return saved == dict(previous, checker_sha256=CHRONOLOGICAL_HASH[checker])
    if checker in SINGLE_RESIDENT_HASH and saved.get("checker_sha256") == SINGLE_RESIDENT_HASH[checker]:
        return dict(saved, checker_sha256=checker_hash(checker)) == fresh
    return saved == fresh


def replay_receipt(witness, checker, saved=None):
    if saved is None:
        return certify(witness, checker=checker)
    if any(checker in hashes and saved.get("checker_sha256") == hashes[checker]
           for hashes in (SINGLE_RESIDENT_HASH, CHRONOLOGICAL_HASH)):
        fresh = certify(witness, checker=checker)
        if not receipt_matches(saved, fresh, checker):
            raise ValueError("legacy physical receipt differs from fresh Lean verification")
        return fresh
    return saved


def run_bytes(run: dict) -> bytes:
    return json.dumps(run, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def checker_sources(checker, lanes, *, persistent=False):
    """Resolve exactly the Lean sources used by this machine's register and lane conventions."""
    sources = (*DEPENDENCIES.get(checker, ()), checker)
    versioned = {CHECKER, CHECKER.with_name("EndpointClock.lean"), SHARED_CLOCK}
    if persistent or lanes or checker in (CIRCUIT_CLOCK, PORT_DISPATCH, FACTORY_PORTS, ROUND_RESOURCES, PLANNED_RELAY_ROUNDS):
        if versioned.intersection(sources):
            sources = (CHECKER.with_name("FactoryResources.lean"), *sources)
    else:
        sources = tuple(p.parent / "serial" / p.name if p in versioned else p for p in sources)
    if persistent:
        return sources
    return tuple(_compact_source(p) for p in sources)


def _compact_source(path):
    saved = path.parent / "compact" / path.name
    return saved if saved.is_file() else path


def module_bytes(checker, source):
    data = source.read_bytes()
    if checker in (NATIVE_OPEN_SERVICE, OPEN_PORTFOLIO) and source == NATIVE_CLOCK:
        # Both historical standalone checkers export a root main. Namespace only the CLI
        # entry point when the two libraries are linked into the same Lean environment.
        entry = b"\ndef main (args : List String)"
        if data.count(entry) != 1:
            raise ValueError("could not identify NativeClock's standalone entry point")
        data = data.replace(entry, b"\ndef QCCD.Distributed.NativeClock.runCLI (args : List String)")
    return data


def checker_hash(checker=CHECKER, witness=None) -> str:
    if isinstance(witness, bytes):
        payload = witness
    else:
        payload = b"" if witness is None else run_bytes(witness)
    sources = checker_sources(checker, b'"factoryLanes":' in payload, persistent=b'"reservedWorkPorts":' in payload)
    return hashlib.sha256(b"\0".join(module_bytes(checker, p).replace(b"\r\n", b"\n") for p in sources)).hexdigest()


_libraries = ContextVar("qccd_distributed_lean_libraries", default=None)


@contextmanager
def verification_session():
    """Share freshly built Lean imports across related checks in this transaction."""
    if _libraries.get() is not None:
        yield
        return
    with TemporaryDirectory() as root:
        token = _libraries.set(Path(root))
        try:
            yield
        finally:
            _libraries.reset(token)


def library_directory(tc, scratch, *, lanes=False, persistent=False):
    root = _libraries.get()
    if root is None:
        return Path(scratch)
    # A source edit or a toolchain switch requires a separate import directory.
    h = hashlib.sha256(run_bytes(tc.fingerprint()))
    for item in (str(tc.root), os.environ.get("LEAN_PATH", "")):
        h.update(item.encode()+b"\0")
    h.update(bytes([lanes]))
    if persistent:
        h.update(b"persistent-work-register\0")
    for path in sorted(CHECKER.parent.rglob("*.lean")):
        if path.parent.name != "compact":
            selected = path if persistent else _compact_source(path)
            h.update(path.name.encode()+b"\0"+selected.read_bytes()+b"\0")
    directory = root/h.hexdigest()
    directory.mkdir(exist_ok=True)
    return directory


def certify(run: dict, *, handoff: bool = False, circuit: bool = False, checker=CHECKER, toolchain=None) -> dict:
    tc = toolchain if toolchain is not None else find()
    payload = run_bytes(run)
    lanes = b'"factoryLanes":' in payload
    persistent = b'"reservedWorkPorts":' in payload
    *dependencies, main = checker_sources(checker, lanes, persistent=persistent)
    source_hash = checker_hash(checker, payload)
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / "run.json"
        path.write_bytes(payload)
        mode = ["circuit"] if circuit else ["handoff"] if handoff else []
        env = os.environ.copy()
        if dependencies:
            libraries = library_directory(tc, scratch, lanes=lanes or persistent or checker in (CIRCUIT_CLOCK, PORT_DISPATCH, FACTORY_PORTS, ROUND_RESOURCES, PLANNED_RELAY_ROUNDS),
                                          persistent=persistent)
            if checker in (NATIVE_OPEN_SERVICE, OPEN_PORTFOLIO):
                libraries = libraries / source_hash
                libraries.mkdir(exist_ok=True)
            env["LEAN_PATH"] = os.pathsep.join(filter(None, [str(libraries), env.get("LEAN_PATH")]))

        def lean(args):
            return subprocess.run(["lake", "env", "lean", *args], cwd=tc.root, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=tc.timeout, check=False)

        for dep in dependencies:
            obj = libraries / (dep.stem + ".olean")
            if obj.is_file():
                continue
            if checker in (NATIVE_OPEN_SERVICE, OPEN_PORTFOLIO) and dep == NATIVE_CLOCK:
                linked = Path(scratch) / dep.name
                linked.write_bytes(module_bytes(checker, dep))
                dep = linked
            stage = Path(scratch) / (dep.stem + ".building.olean")
            built = lean([f"--root={dep.resolve().parent}", "-o", str(stage), str(dep.resolve())])
            if built.returncode:
                raise ValueError(f"Lean library {dep.stem} failed: {built.stdout}{built.stderr}")
            stage.replace(obj)
        inputs = {FACTORY_PROJECTION: "QCCD_FACTORY_INPUT", BLOCKS: "QCCD_BLOCK_INPUT", SHARED_CLOCK: "QCCD_SHARED_INPUT",
                  PULSE_PRODUCT: "QCCD_PRODUCT_INPUT", CONTINUOUS_BRANCH: "QCCD_CONTINUOUS_INPUT",
                  RAW_EXECUTION: "QCCD_RAW_INPUT", ROUTED_HANDOFF: "QCCD_RAW_INPUT", RETRY_CLOCK: "QCCD_RETRY_INPUT",
                    OPTIMAL_CLOCK: "QCCD_OPTIMAL_INPUT", DURATION_COMPARISON: "QCCD_DURATION_COMPARISON",
                    OPEN_SERVICE: "QCCD_OPEN_SERVICE",
                    NATIVE_OPEN_SERVICE: "QCCD_NATIVE_OPEN_SERVICE",
                    OPEN_PORTFOLIO: "QCCD_OPEN_PORTFOLIO",
                    POLICY_COMPARISON: "QCCD_POLICY_COMPARISON",
                    NATIVE_CONTROLLER_TRACE: "QCCD_NATIVE_CONTROLLER_TRACE", CONTROLLER_CLOCK: "QCCD_CONTROLLER_CLOCK",
                    SYNTHESIZED_MACHINE: "QCCD_SYNTHESIZED_MACHINE", SOURCE_REQUESTS: "QCCD_SOURCE_REQUESTS",
                    SOURCE_LOWERING: "QCCD_SOURCE_LOWERING", NATIVE_WINDOWS: "QCCD_NATIVE_WINDOWS",
                    BATCH_WINDOWS: "QCCD_BATCH_WINDOWS", BELL_DEPTH: "QCCD_BELL_DEPTH",
                    ROUND_RESOURCES: "QCCD_ROUND_RESOURCES",
                    REGISTER_FAMILIES: "QCCD_REGISTER_FAMILIES",
                    REGISTER_LIBRARIES: "QCCD_REGISTER_LIBRARIES",
                    NATIVE_COVER_SEARCH: "QCCD_NATIVE_COVER", NATIVE_COVER_INPUT: "QCCD_NATIVE_COVER_INPUT",
                    JOIN_CAPACITY: "QCCD_JOIN_CAPACITY",
                    LIBRARY_LANGUAGE: "QCCD_LIBRARY_LANGUAGE", LIBRARY_CONTROLLER: "QCCD_LIBRARY_CONTROLLER",
                    TRACE_COVER: "QCCD_TRACE_COVER", GATE_PRICE_COVER: "QCCD_GATE_PRICE_COVER",
                    RELAY_LIBRARY: "QCCD_RELAY_LIBRARY", LIBRARY_CODESIGN: "QCCD_LIBRARY_CODESIGN",
                    LIBRARY_CODESIGN_HEAT: "QCCD_LIBRARY_CODESIGN_HEAT",
                    CIRCUIT_PORTFOLIO: "QCCD_CIRCUIT_PORTFOLIO",
                    NATIVE_RELAY_ROUTES: "QCCD_NATIVE_RELAY_ROUTES",
                    PRODUCT_PORTFOLIO: "QCCD_PRODUCT_PORTFOLIO",
                    NATIVE_SEQUENCE: "QCCD_NATIVE_SEQUENCE", ROUTED_SEQUENCE: "QCCD_ROUTED_SEQUENCE",
                    NATIVE_CODESIGN: "QCCD_NATIVE_CODESIGN", CODESIGN_SUBMISSION: "QCCD_CODESIGN_SUBMISSION",
                    LOCAL_BLOCK_BUDGET: "QCCD_LOCAL_BLOCK_BUDGET",
                    NATIVE_BLOCK_BUDGET: "QCCD_NATIVE_BLOCK_BUDGET", NATIVE_BLOCK_MACHINES: "QCCD_NATIVE_BLOCK_MACHINES",
                    DIRECT_PLACEMENT: "QCCD_DIRECT_PLACEMENT", DIRECT_SUBMISSION: "QCCD_DIRECT_SUBMISSION",
                    PLACED_SUBMISSION: "QCCD_PLACED_SUBMISSION",
                    NATIVE_SEAT_CUT: "QCCD_NATIVE_SEAT_CUT", NATIVE_SEAT_SUBMISSION: "QCCD_NATIVE_SEAT_SUBMISSION",
                    NATIVE_RAIL_CUT: "QCCD_NATIVE_RAIL_CUT", NATIVE_RAIL_SUBMISSION: "QCCD_NATIVE_RAIL_SUBMISSION",
                    RAIL_SEAT_CUT: "QCCD_RAIL_SEAT_CUT", RAIL_SEAT_SUBMISSION: "QCCD_RAIL_SEAT_SUBMISSION",
                    RESERVED_RELAY_PORTS: "QCCD_RESERVED_RELAY_PORTS", FACTORY_BUDGET: "QCCD_FACTORY_BUDGET",
                    FACTORY_PORTFOLIO: "QCCD_FACTORY_PORTFOLIO", FACTORY_SHARING: "QCCD_FACTORY_SHARING",
                    BLOCK_PREFETCH: "QCCD_BLOCK_PREFETCH",
                    PREFETCH_SOLVER: "QCCD_PREFETCH_SOLVER",
                    HERALD_PREFETCH: "QCCD_HERALD_PREFETCH",
                    PARALLEL_DISPATCH: "QCCD_PARALLEL_DISPATCH",
                    ARBITRATION_DISPATCH: "QCCD_ARBITRATION_DISPATCH",
                    SELECTED_CONTROLLER: "QCCD_SELECTED_CONTROLLER",
                    SERVICE_MARGIN: "QCCD_SERVICE_MARGIN", CHANNEL_PROFILE: "QCCD_CHANNEL_PROFILE",
                    CHANNEL_MACHINES: "QCCD_CHANNEL_MACHINES",
                    BLOCK_LIMITED_MACHINES: "QCCD_BLOCK_LIMITED_MACHINES",
                    CHANNEL_WIRINGS: "QCCD_CHANNEL_WIRINGS",
                    CONTROLLER_PORTFOLIO: "QCCD_CONTROLLER_PORTFOLIO", FACTORY_DEADLINE: "QCCD_FACTORY_DEADLINE",
                    PAIR_PLACEMENT: "QCCD_PAIR_PLACEMENT", RELAY_COST: "QCCD_RELAY_COST",
                    RELAY_PLACEMENT_COST: "QCCD_RELAY_PLACEMENT_COST",
                    NATIVE_RELAY_COST: "QCCD_NATIVE_RELAY_COST",
                    ORDERED_RELAY_COST: "QCCD_ORDERED_RELAY_COST",
                    RELAY_DEMAND: "QCCD_RELAY_DEMAND", PLANNED_RELAY_NATIVE: "QCCD_PLANNED_RELAY_NATIVE",
                    PLANNED_RELAY_ROUNDS: "QCCD_PLANNED_RELAY_ROUNDS",
                    ADAPTIVE: "QCCD_ADAPTIVE_INPUT",
                  TIMEOUT: "QCCD_TIMEOUT_INPUT", PLACEMENT: "QCCD_PLACEMENT_INPUT",
                  ENDPOINT_SEMANTICS: "QCCD_ENDPOINT_INPUT", NETWORK_SEMANTICS: "QCCD_NETWORK_INPUT",
                  NETWORK_BATCH: "QCCD_NETWORK_BATCH", LAYOUT_NETWORK: "QCCD_LAYOUT_INPUT",
                  BRIDGE: "QCCD_BRIDGE_INPUT", BRIDGE_PATH: "QCCD_BRIDGE_PATH", BRIDGE_NATIVE: "QCCD_BRIDGE_NATIVE",
                  BRIDGE_CONNECTIVITY: "QCCD_BRIDGE_SYNTHESIS", HERALD_CHANNEL: "QCCD_HERALD_CHANNEL",
                  HERALD_DESIGN: "QCCD_HERALD_DESIGN", HERALD_BUDGET: "QCCD_HERALD_BUDGET",
                  OPTIMAL_HERALD: "QCCD_OPTIMAL_HERALD", DEVICE_SCHEDULE: "QCCD_DEVICE_SCHEDULE",
                  SLOT_REUSE: "QCCD_SLOT_REUSE", DEVICE_RETIMING: "QCCD_DEVICE_RETIMING",
                  NETWORK_RETIMING: "QCCD_NETWORK_RETIMING", ONLINE_RELIABILITY: "QCCD_RELIABILITY_INPUT",
                  CIRCUIT_CLOCK: "QCCD_CIRCUIT_CLOCK", PORT_DISPATCH: "QCCD_PORT_DISPATCH", FACTORY_PORTS: "QCCD_FACTORY_PORTS",
                  INSTALLED_PORTS: "QCCD_INSTALLED_PORTS",
                  ENDPOINT_ROUTE: "QCCD_ENDPOINT_ROUTE", REGISTER_RETURN: "QCCD_REGISTER_RETURN",
                  JOINT_SHUTTLES: "QCCD_JOINT_SHUTTLES",
                  JOINT_ENDPOINT: "QCCD_JOINT_ENDPOINT", JOINT_ITINERARY: "QCCD_JOINT_ITINERARY",
                  JOINT_REGISTER_RETURN: "QCCD_JOINT_REGISTER_RETURN",
                  RESIDENT_ITINERARIES: "QCCD_RESIDENT_ITINERARIES", RESIDENT_FEEDBACK: "QCCD_RESIDENT_FEEDBACK",
                  RESIDENT_ROUTE: "QCCD_RESIDENT_ROUTE", RESIDENT_NETWORK: "QCCD_RESIDENT_NETWORK",
                  FEEDBACK_PLACEMENT: "QCCD_FEEDBACK_PLACEMENT", LOCAL_FEEDBACK: "QCCD_LOCAL_FEEDBACK",
                  NATIVE_LOCAL_FEEDBACK: "QCCD_NATIVE_LOCAL_FEEDBACK", SCHEDULED_FEEDBACK: "QCCD_SCHEDULED_FEEDBACK",
                  CAUSAL_FEEDBACK: "QCCD_CAUSAL_FEEDBACK", FEEDBACK_DISPATCH: "QCCD_FEEDBACK_DISPATCH",
                  RETIMED_DISPATCH: "QCCD_RETIMED_DISPATCH", FEEDBACK_POLICY: "QCCD_FEEDBACK_POLICY",
                  RETIMED_CHANNEL: "QCCD_RETIMED_CHANNEL", RETIMED_PLAYBACK: "QCCD_RETIMED_PLAYBACK",
                  THERMAL_BINDING: "QCCD_THERMAL_INPUT",
                  SEQUENCE_HEAT: "QCCD_SEQUENCE_HEAT",
                  OPTICAL_CUT: "QCCD_OPTICAL_CUT", OPTICAL_PLACEMENT: "QCCD_OPTICAL_SYNTHESIS",
                  OPTICAL_SOURCE: "QCCD_OPTICAL_SOURCE"}
        if checker in inputs:
            env[inputs[checker]] = str(path)
            result = lean([str(main.resolve())])
        else:
            result = lean(["--run", str(main.resolve()), *mode, str(path)])
    if result.returncode:
        obligation = "circuit schedule" if circuit else "physical handoff" if handoff else "pair admission"
        if checker != CHECKER:
            obligation = checker.stem
        detail = (result.stdout + result.stderr).strip() or f"process exited with code {result.returncode}"
        raise ValueError(f"Lean {obligation} failed: {detail}")
    evidence = json.loads(result.stdout)
    if source_hash != checker_hash(checker, payload):
        raise ValueError("Lean checker sources changed during verification")
    evidence["run_sha256"] = hashlib.sha256(payload).hexdigest()
    evidence["checker_sha256"] = source_hash
    evidence["qccdcert"] = tc.fingerprint()
    if circuit and run["machine"].get("routing") == "bridge":
        evidence["sourceRouting"] = certify(run, checker=BRIDGE_CONNECTIVITY)
        if run.get("routing", {}).get("policy") == "reserved-ports":
            evidence["reservedRelayPorts"] = certify(run, checker=RESERVED_RELAY_PORTS)
    return evidence
