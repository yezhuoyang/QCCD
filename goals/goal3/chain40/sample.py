"""Sample and decode the chain's memory circuits again, and fit the paper's estimator.

    python sample.py                              every noise model and basis of this folder, 16,000 shots a circuit
    python sample.py --noise ionq-chain-noise@1 --basis Z --shots 4000

Reads `circuits/<noise model>/<basis>_n<cycles>.stim` beside this file (cycles 1 to 6) and `recorded.json`.
Each circuit is sampled with stim and decoded with BP-OSD (ldpc: product-sum, 50 iterations, OSD-CS order 10)
on its detector error model projected onto the detectors of the memory's own basis, equal signatures merged.
The six rates are then fitted with the paper's Eq. (1) (estimate.py), and the result is printed beside the
recorded one.  A fresh sample will not repeat the recorded counts (stim's sampler is not the same on every
computer); it should agree with them within the intervals.

The circuits hold no leakage: the experiment rejects a shot in which it detects leakage, so the accepted shots
are these circuits' and the share of rejected shots is a number of its own (`rejected` in recorded.json).

Needs Python 3.11 or later with stim, ldpc 2.4, numpy and scipy.  Nothing of the repository.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: the decoder of the recorded rows
BPOSD = {"bp_method": "product_sum", "max_iter": 50, "osd_method": "osd_cs", "osd_order": 10}


def projected(dem, keep):
    """The detector error model on the detectors `keep` only: (check matrix, observable matrix, priors, the
    kept detectors' indices).  Mechanisms that look the same on the kept detectors are merged."""
    import numpy as np
    from scipy.sparse import csc_matrix

    sig = {}
    for inst in dem.flattened():
        if inst.type != "error":
            continue
        p = inst.args_copy()[0]
        dets, obs = set(), set()
        for t in inst.targets_copy():
            if t.is_relative_detector_id():
                if keep[t.val]:
                    dets ^= {t.val}
            elif t.is_logical_observable_id():
                obs ^= {t.val}
        if not dets and not obs:
            continue
        key = (frozenset(dets), frozenset(obs))
        q = sig.get(key, 0.0)
        sig[key] = q * (1 - p) + p * (1 - q)
    idx = np.flatnonzero(keep)
    pos = {int(v): i for i, v in enumerate(idx)}
    rows, cols, lrows, lcols, priors = [], [], [], [], []
    for j, ((dets, obs), p) in enumerate(sig.items()):
        for d in dets:
            rows.append(pos[d])
            cols.append(j)
        for o in obs:
            lrows.append(o)
            lcols.append(j)
        priors.append(p)
    m = len(priors)
    H = csc_matrix((np.ones(len(rows), np.uint8), (rows, cols)), shape=(len(idx), m))
    L = csc_matrix((np.ones(len(lrows), np.uint8), (lrows, lcols)), shape=(dem.num_observables, m))
    return H, L, priors, idx


def run(path: Path, basis: str, shots: int, seed: int) -> dict:
    """Sample `shots` shots of the circuit at `path` and count the shots the decoder gets wrong."""
    import numpy as np
    import stim
    from ldpc import BpOsdDecoder

    circuit = stim.Circuit.from_file(str(path))
    dem = circuit.detector_error_model(decompose_errors=False)
    coords = dem.get_detector_coordinates()
    want = 0 if basis == "X" else 1                 # a detector's second coordinate: 0 an X check, 1 a Z check
    keep = np.array([coords[d][1] == want for d in range(dem.num_detectors)])
    H, L, priors, idx = projected(dem, keep)
    decoder = BpOsdDecoder(H, error_channel=priors, **BPOSD)
    sampler = circuit.compile_detector_sampler(seed=seed)
    Ld = L.toarray()
    errors = done = 0
    seen = {}
    while done < shots:
        k = min(20000, shots - done)
        det, obs = sampler.sample(k, separate_observables=True)
        det = det[:, idx]
        fired = det.any(axis=1)
        errors += int(obs[~fired].any(axis=1).sum())
        for s in np.flatnonzero(fired):
            row = det[s].astype(np.uint8)
            key = row.tobytes()
            pred = seen.get(key)
            if pred is None:
                pred = seen[key] = (Ld @ np.asarray(decoder.decode(row), dtype=np.uint8)) % 2
            errors += bool((pred != obs[s]).any())
        done += k
    return {"shots": done, "errors": errors}


def main(argv=None) -> int:
    import sys
    sys.path.insert(0, str(HERE))               # estimate.py lies beside this file, however Python was started
    from estimate import estimate

    recorded = json.loads((HERE / "recorded.json").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--noise", action="append", choices=sorted(recorded["rows"]), help="default: every noise model")
    ap.add_argument("--basis", action="append", choices=["X", "Z"], help="default: both")
    ap.add_argument("--shots", type=int, default=16000, help="shots a circuit (default 16000)")
    ap.add_argument("--seed", type=int, default=1, help="the first circuit's seed; each circuit takes the next")
    a = ap.parse_args(argv)
    k = recorded["logical_qubits"]
    seed = a.seed
    for noise in a.noise or sorted(recorded["rows"]):
        for basis in a.basis or ["X", "Z"]:
            was = recorded["rows"][noise][basis]
            cycles, shots, errors = [], [], []
            for n in recorded["cycles"]:
                t0 = time.time()
                r = run(HERE / "circuits" / noise / f"{basis}_n{n}.stim", basis, a.shots, seed)
                seed += 1
                cycles.append(n)
                shots.append(r["shots"])
                errors.append(r["errors"])
                print(f"{recorded['code']} {noise} {basis} memory, {n} cycles: {r['errors']} of {r['shots']} shots wrong "
                      f"({time.time() - t0:.0f} s)", flush=True)
            e = estimate(cycles, shots, errors, k)
            print(f"  p_L = {e['p_L']:.4g} per cycle and logical qubit (95% interval {e['lo']:.4g} to {e['hi']:.4g})")
            print(f"  recorded: {was['p_L']:.4g} ({was['lo']:.4g} to {was['hi']:.4g}), from {was['shots']} shots a circuit; "
                  f"the paper measured {was['measured']:.4g} +- {was['measured_err']:.4g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
