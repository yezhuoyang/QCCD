"""Completion and first-exhaustion probabilities of an admitted online controller."""
from fractions import Fraction
import json
from math import prod
from zipfile import ZipFile

from .admission import ONLINE_RELIABILITY, certify
from .factory import EXCITATION
from .online import Exhausted, FactoryStop, execute, factory_sampler, read_study


def request_profiles(run, cap, links):
    homes = run["machine"]["homes"]
    edges = {f"pair/{i}": tuple(sorted(homes[q] for q in job["gate"]["wires"]))
             for i, job in enumerate(run["jobs"]) if job["prep"]}
    if links is None:
        good = 1 - Fraction(str(EXCITATION))
        links = [dict(a=a, b=b, attempts=cap, goodFractions=[[good.numerator, good.denominator]] * 2)
                 for a, b in sorted(set(edges.values()))]
    profiles = {}
    for link in links:
        edge = link["a"], link["b"]
        n = link["attempts"]
        if edge in profiles or type(n) is not int or not 0 < n <= cap:
            raise ValueError("duplicate link or invalid per-link attempt limit")
        pairs = link["goodFractions"]
        if len(pairs) != 2 or any(type(a) is not int or type(b) is not int or not 0 <= a <= b or b == 0
                                  for a, b in pairs):
            raise ValueError("expected two raw-pair fractions between zero and one")
        profiles[edge] = n, tuple(Fraction(a, b) for a, b in pairs)
    if set(profiles) != set(edges.values()):
        raise ValueError("link profiles must cover the requested optical edges")
    return links, {k: profiles[edge] for k, edge in edges.items()}


def sample_stop(policy, profiles, cap, seed):
    prepare, observe, _ = factory_sampler(seed, cap, profiles)
    durations = {key: prepare(key) for key in profiles}
    bits = {}

    def receive(key, time):
        bits[key] = observe(key, time)
        return bits[key]

    try:
        execute(policy, durations.__getitem__, receive)
        cut = None
    except FactoryStop as stop:
        cut = stop.time
    failed = [key for key, value in durations.items() if isinstance(value, Exhausted)]
    probe = dict(durations=[[k, v.duration_ns if isinstance(v, Exhausted) else v] for k, v in durations.items()],
                 failed=failed, bits=list(bits.items()))
    return cut, probe


def check_reliability(archive, cap, *, links=None, trials=0, seed=1):
    if type(cap) is not int or cap < 1 or type(trials) is not int or trials < 0:
        raise ValueError("expected a positive attempt limit and a nonnegative trial count")
    with ZipFile(archive) as z:
        run = json.loads(z.read("run.json"))
    policy, _, _ = read_study(archive, run)
    links, profiles = request_profiles(run, cap, links)
    probability = prod((1 - (1 - prod(fractions) / 2)**n for n, fractions in profiles.values()),
                       start=Fraction(1))
    sampling = {k: (n, tuple(map(float, fractions))) for k, (n, fractions) in profiles.items()}
    probes, cuts = [], []
    for i in range(trials):
        cut, probe = sample_stop(policy, sampling, cap, seed+i)
        probes.append(probe)
        cuts.append(cut)
    proof = certify(dict(run=run, policy=policy, attemptLimit=cap, links=links, probes=probes),
                    checker=ONLINE_RELIABILITY)
    def fraction(r):
        return [str(r.numerator), str(r.denominator)]
    if (proof["completion"] != fraction(probability) or proof["timeout"] != fraction(1-probability)
            or proof["cutNs"] != cuts or proof["requests"] != len(profiles)
            or proof["theorem"] != "QCCD.Distributed.OnlineReliability.optical_outcome_mass"):
        raise ValueError("online reliability certificate differs from the simulated controller")
    return dict(proof, trials=trials, seed=seed, completed=cuts.count(None), timeouts=trials-cuts.count(None))
