"""Pre-feedback resident placement for native controller programs and factory retry histories."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from ..cert.toolchain import find
from .admission import FEEDBACK_PLACEMENT, certify, run_bytes, verification_session
from .continuous import compile_targets, module_route_problem, native_route_groups, projections


def feedback_placement(cases):
    """Choose one starting configuration per module across every branch of this hardware plan."""
    programs, refs = {}, []
    tc = find()
    with TemporaryDirectory() as scratch:
        qasm = Path(scratch) / "endpoint.qasm"
        for branch in cases:
            row = {}
            for m, mod in projections(branch).items():
                owner = str(m)
                variants = programs.setdefault(owner, {})
                # Each scenario uses the same declared machine. The local source and its
                # register-to-port binding determine this module's route problem.
                key = (mod["source"], tuple(mod["residents"]), tuple(mod["ions"].items()))
                if key not in variants:
                    variants[key] = (len(variants), module_route_problem(mod, qasm, tc, vary=True))
                row[owner] = variants[key][0]
            refs.append(row)
    proofs, plans = {}, {}
    for owner, variants in programs.items():
        problems = [p for _, p in variants.values()]
        proofs[owner], plans[owner] = solve_local_placement(owner, problems, tc)
    return proofs, [{m: plans[m][i] for m, i in row.items()} for row in refs]


def solve_local_placement(owner, problems, tc):
    proof = certify(problems, checker=FEEDBACK_PLACEMENT, toolchain=tc)
    if proof["status"] == "unreachable":
        raise ValueError(f"module {owner} has no common initial placement for all feedback programs")
    if (proof["theorem"] != "QCCD.Distributed.FeedbackPlacement.minimax" or
            len(proof["branches"]) != len(problems) or
            any(p["moves"] != sum(map(len, p["groups"])) for p in proof["branches"]) or
            proof["worstMoves"] != max(p["moves"] for p in proof["branches"])):
        raise ValueError("invalid feedback placement certificate")
    plans = [dict(initial=proof["initial"], transports=[[[mv] for mv in g] for g in p["groups"]])
             for p in proof["branches"]]
    return proof, plans


def check_feedback_placement(bank, proofs, plans, *, linked):
    if run_bytes(bank.get("feedbackPlacement")) != run_bytes(proofs):
        raise ValueError("archived feedback placement differs from the common-start certificate")
    for row, refs in zip(plans, bank["bindings"], strict=True):
        if row.keys() != refs.keys():
            raise ValueError("feedback placement modules differ from the native bindings")
        for m, p in row.items():
            target = bank["pool"][refs[m]]
            groups = [[move for event in g for move in event] for g in p["transports"]]
            for field in (("execution", "controllerExecution") if linked else ("execution",)):
                execution = target[field]
                if execution["initial"] != p["initial"] or native_route_groups(execution) != groups:
                    raise ValueError(f"module {m} native feedback route differs from the minimax plan")


def _compile_feedback_cases(cases, folder, plans):
    cache, pool, bindings = {}, {}, []
    for i, (branch, plan) in enumerate(zip(cases, plans, strict=True)):
        targets = compile_targets(branch, Path(folder) / str(i), cache=cache, feedback_plans=plan)
        names = {m: hashlib.sha256(run_bytes(target)).hexdigest() for m, target in targets.items()}
        pool.update({names[m]: target for m, target in targets.items()})
        bindings.append(names)
    return {"pool": pool, "bindings": bindings}


def common_initials(bank):
    starts = {}
    for row in bank["bindings"]:
        for m, ref in row.items():
            for key in ("execution", "controllerExecution"):
                raw = bank["pool"][ref].get(key)
                if raw is not None and starts.setdefault(m, raw["initial"]) != raw["initial"]:
                    return False
    return True


@verification_session()
def compile_branch_programs(cases, folder, policy):
    if policy != "place-and-route":
        bank = _compile_feedback_cases(cases, folder, [None] * len(cases))
        if common_initials(bank):
            return bank
        if policy != "greedy-first":
            raise ValueError("fixed initial placement changes between feedback programs")
    proofs, plans = feedback_placement(cases)
    bank = _compile_feedback_cases(cases, folder, plans)
    bank["feedbackPlacement"] = proofs
    check_feedback_placement(bank, proofs, plans, linked=False)
    return bank


def verify_branch_placements(bank, cases, policy, *, linked):
    if "feedbackPlacement" in bank or policy == "place-and-route":
        check_feedback_placement(bank, *feedback_placement(cases), linked=linked)
    if not common_initials(bank):
        raise ValueError("native initial placement changes between feedback programs")
