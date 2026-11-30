#!/usr/bin/env python3
"""Reproduce one leaderboard data point: sample the noisy circuit, decode, count.

    python run.py                 the published experiment: same seed, same budget, same decoder
    python run.py --shots 20000   a quick run with fewer shots (compared by its 95% interval)
    python run.py --seed S --shots N --result result.json
                                  one shard of a campaign (a kit's experiment.json names it): exactly
                                  N shots drawn with seed S, decoded, written as a result to submit
    python run.py --seed S --shots N --result result.json --decoder bposd --osd-order 10
                                  the same shard decoded by another shipped decoder, with its settings
    python run.py --seed S --shots N --result result.json --decoder-module my_decoder.py:make
                  --decoder-name mine --decoder-version 0.1 --decoder-description "..." --decoder-url URL
                                  the same shard decoded by your own decoder (see DECODERS below)

This script needs no part of the QCCD project.  It reads the two files beside it,

    circuit.stim       the noisy stim circuit: the hardware program of this point with the
                       board's noise model applied, and the experiment's detectors and observables
    experiment.json    the decoder and every one of its parameters, the seed, the shot budget,
                       the stopping rule, and the published result to compare with

and needs stim, numpy and the decoder's package (pymatching, or ldpc with scipy):
`pip install -r requirements.txt` installs the versions the published number was made with.

WHAT IS RUN (the same procedure as the project's `qccd/qec/decode.py::estimate_ler`):

* The detector error model of the circuit is taken from stim: for PyMatching with
  `decompose_errors=True` (every error as graph edges), for BP-OSD with `decompose_errors=False`.
* One sampler is made from the circuit with the recorded seed.  Batches of `batch` shots are
  drawn from it until `max_errors` logical errors have been seen (checked after each whole
  batch) or `max_shots` shots have been drawn.
* A shot is a logical error when ANY observable is predicted wrong.
* PyMatching: minimum-weight perfect matching (`pymatching.Matching.from_detector_error_model`).
  BP-OSD: `ldpc.BpOsdDecoder` on the error model's check matrix with product-sum belief
  propagation and combination-sweep ordered-statistics decoding, the parameters as recorded;
  a syndrome seen before is not decoded again, and the all-zero syndrome is never decoded.
* The rate per round is 1 - (1 - LER)^(1/rounds); the interval is Wilson's 95% score interval.

A SHARD (`--result`, a campaign's kit): the same sampler, error model and decoder, but exactly N
shots in the batches experiment.json names, with no stop on the error count, and the result is
`qccd.goal3_result.v1`: the campaign and case, the SHA-256 of the circuit.stim bytes it sampled,
the seed, the shots, the errors, the gate set, the decoder (name, version, exactly the settings it
ran with), the versions, the time, the platform.

DECODERS.  Without `--decoder` a shard is decoded by the case's decoder with its recorded settings.
`--decoder pymatching|bposd|beam` picks one of the three the project ships, each with its settings
on the command line (bposd: --bp-max-iter, --osd-order, --bp-method, --osd-method; beam, IonQ's
beam search, built from its own repository and found through QCCD_BEAM_DECODER: --beam-width,
--beam-max-rounds, --beam-initial-iters, --beam-iters-per-round, --beam-num-results).
`--decoder-module FILE.py:FACTORY` (or `MODULE:FACTORY` with --decoder-requirement "pkg==ver") runs
your own: FACTORY(dem) gets the experiment's stim.DetectorErrorModel (errors decomposed into
graph-like pieces where stim can, as PyMatching takes it) and returns a callable mapping a numpy
bool array of detection events (shots, detectors) to the predicted observable flips (shots,
observables); a sinter-style decoder (an object with `compile_for_dem`, or one returned by FACTORY)
is adapted.  The result then carries `decoder.source`: the file's text (at most 1 MB) or the pip
requirement, so that anyone can run it again.

WHAT "REPRODUCED" MEANS.  stim documents a seeded sample as reproducible for one stim version
on one machine architecture.  With the same versions on the same kind of machine the counts come
out identical; on another machine or version they are another sample of the same distribution.
So the verdict is "identical" when errors and shots equal the published ones, and "consistent"
when the published rate lies inside the 95% interval of this run, or the two intervals overlap.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
Z95 = 1.959963984540054

#: the decoders this script ships, the package each needs, and how to install it
SHIPPED = ("pymatching", "bposd", "beam")
INSTALL = {"pymatching": "pip install pymatching", "bposd": "pip install ldpc scipy",
           "beam": "it is not on pip: build IonQ's BeamSearchDecoder "
                   "(https://github.com/ionq-publications/BeamSearchDecoder) and set QCCD_BEAM_DECODER to its checkout"}
#: BP-OSD's settings when a case's own decoder is not BP-OSD (the project's: qccd/qec/decode.py)
BPOSD_DEFAULTS = {"bp_method": "product_sum", "osd_method": "osd_cs", "osd_order": 7, "bp_max_iter": None}
#: the beam search's settings per width (arXiv:2512.07057, Table 1), as qccd/qec/decode.py has them
BEAM_PRESETS = {8: {"max_rounds": 10, "initial_iters": 30, "iters_per_round": 20, "num_results": 1},
                32: {"max_rounds": 10, "initial_iters": 40, "iters_per_round": 30, "num_results": 1},
                64: {"max_rounds": 20, "initial_iters": 40, "iters_per_round": 30, "num_results": 1}}
#: the most a custom decoder file may hold: the server keeps it with the result
MAX_SOURCE_BYTES = 1_000_000


def wilson(errors: int, shots: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion; (0, 1) with no shots."""
    if shots <= 0:
        return 0.0, 1.0
    p = errors / shots
    z2 = z * z
    denom = 1.0 + z2 / shots
    centre = (p + z2 / (2 * shots)) / denom
    half = z * math.sqrt(p * (1 - p) / shots + z2 / (4 * shots * shots)) / denom
    lo = 0.0 if errors == 0 else max(0.0, centre - half)
    hi = 1.0 if errors == shots else min(1.0, centre + half)
    return lo, hi


def per_round(ler: float, rounds: int) -> float:
    """1 - (1 - LER)^(1/rounds): the per-round rate that compounds to `ler`."""
    if rounds <= 1:
        return ler
    if ler >= 1.0:
        return 1.0
    return 1.0 - (1.0 - ler) ** (1.0 / rounds)


def check_matrices(dem):
    """(H, L, priors) of a detector error model: one column per error mechanism."""
    import numpy as np
    from scipy.sparse import csc_matrix

    rows, cols, lrows, lcols, priors = [], [], [], [], []
    j = 0
    for inst in dem.flattened():
        if inst.type != "error":
            continue
        p = inst.args_copy()[0]
        dets = set()
        obs = set()
        for t in inst.targets_copy():
            if t.is_relative_detector_id():
                dets ^= {t.val}
            elif t.is_logical_observable_id():
                obs ^= {t.val}
        for d in dets:
            rows.append(d)
            cols.append(j)
        for o in obs:
            lrows.append(o)
            lcols.append(j)
        priors.append(p)
        j += 1
    nd, no = dem.num_detectors, dem.num_observables
    H = csc_matrix((np.ones(len(rows), dtype=np.uint8), (rows, cols)), shape=(nd, j))
    L = csc_matrix((np.ones(len(lrows), dtype=np.uint8), (lrows, lcols)), shape=(no, j))
    return H, L, priors


class BpOsd:
    """ldpc's BP-OSD on the error model's check matrix, with a syndrome cache."""

    def __init__(self, dem, *, max_iter, bp_method: str, osd_method: str, osd_order: int):
        from ldpc import BpOsdDecoder

        self.H, self.L, priors = check_matrices(dem)
        nd, self.no = dem.num_detectors, dem.num_observables
        #: the recorded cap on belief propagation, or (none recorded) the detector count, at least 100
        self.max_iter = max_iter or max(nd, 100)
        self.dec = BpOsdDecoder(self.H, error_channel=priors, max_iter=self.max_iter,
                                bp_method=bp_method, osd_method=osd_method, osd_order=osd_order)
        self.cache: dict = {}

    def decode_batch(self, det):
        import numpy as np

        out = np.zeros((det.shape[0], self.no), dtype=np.uint8)
        for s in np.flatnonzero(det.any(axis=1)):
            row = det[s].astype(np.uint8)
            key = np.packbits(row).tobytes()
            pred = self.cache.get(key)
            if pred is None:
                e = self.dec.decode(row)
                pred = (self.L @ e) % 2
                self.cache[key] = pred
            out[s] = pred
        return out


class Beam(BpOsd):
    """IonQ's beam search on the error model's check matrix, as qccd/qec/decode.py runs it, with
    the same syndrome cache: a search that finds no solution returns its first BP pass's hard
    decision, scored by what it returns."""

    def __init__(self, dem, settings: dict):
        cls, self.commit = beam_library()
        self.H, self.L, priors = check_matrices(dem)
        self.no = dem.num_observables
        self.max_iter = None
        s = settings
        self.dec = cls(self.H, error_channel=list(priors), max_rounds=s["max_rounds"],
                       beam_width=s["beam_width"], num_results=s["num_results"],
                       initial_iters=s["initial_iters"], iters_per_round=s["iters_per_round"])
        self.cache = {}


def beam_library():
    """(IonQ's BeamSearchDecoder class, the commit of its checkout or None): on the import path,
    else in the checkout QCCD_BEAM_DECODER names."""
    try:
        mod = importlib.import_module("beam_search_decoder")
    except ImportError:
        root = os.environ.get("QCCD_BEAM_DECODER")
        pkg = Path(root) / "decoder" if root else None
        if pkg is None or not (pkg / "beam_search_decoder").is_dir():
            raise SystemExit("the beam decoder is not installed: " + INSTALL["beam"])
        sys.path.insert(0, str(pkg))
        try:
            mod = importlib.import_module("beam_search_decoder")
        except ImportError as exc:
            raise SystemExit(f"the beam decoder at QCCD_BEAM_DECODER={root!r} is not built for this Python "
                             f"(run `python setup.py build_ext --inplace` in its decoder directory): {exc}")
        finally:
            sys.path.remove(str(pkg))
    commit = None
    try:
        git = Path(mod.__file__).resolve().parents[2] / ".git"
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            commit = head or None
        else:
            ref = head.split(":", 1)[1].strip()
            if (git / ref).is_file():
                commit = (git / ref).read_text(encoding="utf-8").strip() or None
    except (OSError, IndexError):
        pass
    return mod.BeamSearchDecoder, commit


def beam_settings(given: dict) -> dict:
    """The beam search's settings: the width (default 8) and, for each one not given, the paper's
    value for the largest tabulated width not above it (qccd/qec/decode.py's beam_settings)."""
    width = int(given.get("beam_width") or 8)
    row = BEAM_PRESETS[max((w for w in BEAM_PRESETS if w <= width), default=8)]
    out = {"beam_width": width}
    for k in ("max_rounds", "initial_iters", "iters_per_round", "num_results"):
        v = given.get(k)
        out[k] = row[k] if v is None else int(v)
    for k, v in out.items():
        if v < 1:
            raise SystemExit(f"the beam decoder's {k} must be a positive integer, not {v}")
    return out


def installed(dist: str) -> str | None:
    from importlib import metadata

    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def need(name: str) -> None:
    """Stop with the install line when a shipped decoder's package is missing."""
    mods = {"pymatching": ("pymatching",), "bposd": ("ldpc", "scipy")}.get(name, ())
    for m in mods:
        try:
            importlib.import_module(m)
        except ImportError:
            raise SystemExit(f"the decoder {name} needs the package {m}, which is not installed: {INSTALL[name]}")


def versions() -> dict:
    from importlib import metadata

    out = {}
    for dist in ("stim", "pymatching", "ldpc", "numpy", "scipy"):
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = None
    return out


def decoder(circuit, name: str, par: dict):
    """`(error model, decode_batch, BP iterations)` for the decoder experiment.json names; the
    decode is None when no error reaches a detector or an observable (the rate is exactly 0)."""
    if circuit.num_observables == 0:
        raise SystemExit("the circuit declares no observable: there is no logical error to count")
    if name == "pymatching":
        dem = circuit.detector_error_model(decompose_errors=True)
    elif name in ("bposd", "beam"):
        dem = circuit.detector_error_model(decompose_errors=False)
    else:
        raise SystemExit(f"experiment.json names a decoder this script does not know: {name!r}")
    if dem.num_errors == 0:
        return dem, None, None
    need(name)
    if name == "pymatching":
        import pymatching

        return dem, pymatching.Matching.from_detector_error_model(dem).decode_batch, None
    if name == "beam":
        return dem, Beam(dem, par).decode_batch, None
    bp = BpOsd(dem, max_iter=par.get("bp_max_iter"), bp_method=par["bp_method"],
               osd_method=par["osd_method"], osd_order=int(par["osd_order"]))
    return dem, bp.decode_batch, bp.max_iter


def custom_decoder(spec: str, requirement: str | None = None):
    """(factory, decoder.source) of `FILE.py:FACTORY` or `MODULE:FACTORY`."""
    target, _, entry = spec.rpartition(":")
    if not target or not entry or not entry.isidentifier():
        raise SystemExit(f"--decoder-module takes FILE.py:FACTORY or MODULE:FACTORY, not {spec!r}")
    if target.endswith(".py"):
        path = Path(target)
        if not path.is_file():
            raise SystemExit(f"--decoder-module: no file {target}")
        data = path.read_bytes()
        if len(data) > MAX_SOURCE_BYTES:
            raise SystemExit(f"--decoder-module: {path.name} is {len(data):,} bytes; a decoder file is at most "
                             f"{MAX_SOURCE_BYTES:,} (publish a larger one as a package and give --decoder-requirement)")
        import importlib.util

        spec_ = importlib.util.spec_from_file_location(path.stem, str(path))
        mod = importlib.util.module_from_spec(spec_)
        sys.modules[path.stem] = mod
        spec_.loader.exec_module(mod)
        source = {"kind": "file", "filename": path.name, "entry": f"{path.stem}:{entry}",
                  "sha256": hashlib.sha256(data).hexdigest(), "text": data.decode("utf-8")}
    else:
        if not requirement:
            raise SystemExit("--decoder-module MODULE:FACTORY needs --decoder-requirement \"pkg==version\", the "
                             "published package others install to run it")
        try:
            mod = importlib.import_module(target)
        except ImportError as exc:
            raise SystemExit(f"--decoder-module: cannot import {target} ({exc}); pip install {requirement}")
        source = {"kind": "pip", "requirement": requirement, "entry": f"{target}:{entry}"}
    factory = getattr(mod, entry, None)
    if factory is None:
        raise SystemExit(f"--decoder-module: {target} has no {entry}")
    return factory, source


def custom_decode(factory, circuit):
    """`(dem, decode_batch)` of a custom decoder: the factory's callable, or a sinter-style decoder's
    compiled one with its bit packing undone."""
    import numpy as np

    try:
        dem = circuit.detector_error_model(decompose_errors=True)
    except ValueError:
        dem = circuit.detector_error_model(decompose_errors=False)
    obj = factory if hasattr(factory, "compile_for_dem") else factory(dem)
    if hasattr(obj, "compile_for_dem"):
        obj = obj.compile_for_dem(dem=dem)
    if hasattr(obj, "decode_shots_bit_packed"):
        compiled, no = obj, dem.num_observables

        def decode(det):
            packed = np.packbits(np.asarray(det, dtype=bool), axis=1, bitorder="little")
            out = compiled.decode_shots_bit_packed(bit_packed_detection_event_data=packed)
            return np.unpackbits(np.asarray(out, dtype=np.uint8), axis=1, bitorder="little", count=no).astype(bool)
        return dem, decode
    if not callable(obj):
        raise SystemExit("--decoder-module: the factory must return a callable (detection events -> observable "
                         "flips) or a sinter-style decoder")
    return dem, lambda det: np.asarray(obj(np.asarray(det, dtype=bool)), dtype=bool)


def shard(folder: Path = HERE, *, seed: int, shots: int, progress=None, choice: dict | None = None) -> dict:
    """One shard of a campaign: exactly `shots` shots of `folder`'s circuit.stim drawn with `seed`
    in experiment.json's batches, decoded as the published run decodes, and every logical error
    counted (no stop on the error count).  The result is `qccd.goal3_result.v1`.

    `choice` is another decoder: `{"name": shipped name, "settings": {...}}` for one this script
    ships, or `{"factory", "source", "name", "version", "config", "description", "url"}` for one's
    own (`custom_decoder`).  None: the case's decoder with its recorded settings."""
    import numpy as np
    import stim

    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    if not spec.get("campaign") or not spec.get("case"):
        raise SystemExit("this zip is not a campaign's kit: experiment.json names no campaign and case, so a "
                         "result would have nothing to be submitted to")
    if shots <= 0:
        raise SystemExit(f"--shots must be positive, not {shots}")
    raw = (folder / "circuit.stim").read_bytes()
    circuit = stim.Circuit(raw.decode("utf-8"))
    dec, samp = spec["decoder"], spec["sampling"]
    name, par = dec["name"], dec.get("parameters") or {}
    batch = int(samp["batch"])
    custom = choice is not None and "factory" in choice
    if choice is not None and not custom:
        name = choice["name"]
        given = {k: v for k, v in (choice.get("settings") or {}).items() if v is not None}
        if name == "bposd":
            par = {**(par if dec["name"] == "bposd" else BPOSD_DEFAULTS), **given}
        elif name == "beam":
            par = beam_settings(given)
        else:
            par = {}

    t0 = time.time()
    if custom:
        if circuit.num_observables == 0:
            raise SystemExit("the circuit declares no observable: there is no logical error to count")
        _dem, decode = custom_decode(choice["factory"], circuit)
        max_iter = None
    else:
        _dem, decode, max_iter = decoder(circuit, name, par)
    errors = drawn = 0
    if decode is not None:
        sampler = circuit.compile_detector_sampler(seed=int(seed))
        while drawn < shots:
            k = min(batch, shots - drawn)
            det, obs = sampler.sample(k, separate_observables=True)
            errors += int(np.count_nonzero(np.any(decode(det) != obs, axis=1)))
            drawn += k
            if progress:
                progress(errors, drawn, time.time() - t0)
    have = versions()
    if custom:
        declared = {"name": choice["name"], "version": choice["version"], "config": dict(choice.get("config") or {}),
                    "description": choice.get("description"), "url": choice.get("url"), "source": choice["source"]}
        declared = {k: v for k, v in declared.items() if v is not None}
        used = ()
    elif name == "pymatching":
        declared, used = {"name": name, "version": installed("pymatching"), "config": {}}, ("pymatching",)
    elif name == "bposd":
        declared = {"name": name, "version": installed("ldpc"), "config": {
            "bp_method": par["bp_method"], "osd_method": par["osd_method"], "osd_order": int(par["osd_order"]),
            "bp_max_iter": max_iter if max_iter is not None else par.get("bp_max_iter")}}
        used = ("ldpc", "scipy")
    else:
        # the beam search is no pip package: its version is its checkout's commit
        commit = decode.__self__.commit if decode is not None else beam_library()[1]
        declared = {"name": name, "version": commit or "unknown", "config": dict(par)}
        used = ()
    gs = spec.get("gate_set") or {}
    return {"schema": "qccd.goal3_result.v1", "campaign": spec["campaign"], "case": spec["case"],
            "stim_sha256": hashlib.sha256(raw).hexdigest(), "seed": int(seed), "shots": int(shots),
            "errors": int(errors), "gate_set": gs.get("name") or "ms", "decoder": declared,
            "versions": {"python": platform.python_version(), "stim": have.get("stim"), "numpy": have.get("numpy"),
                         **{k: have.get(k) for k in used}},
            "seconds": round(time.time() - t0, 3),
            "platform": f"{platform.system()}-{platform.release()}-{platform.machine()}"}


def run(folder: Path = HERE, *, shots: int | None = None, seed: int | None = None,
        progress=None) -> dict:
    """Sample and decode `folder`'s circuit as its experiment.json says; the counts and rates.

    `shots` caps the budget for a quick run; `seed` replaces the recorded seed (another sample).
    """
    import numpy as np
    import stim

    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    circuit = stim.Circuit.from_file(str(folder / "circuit.stim"))
    dec, samp, pub = spec["decoder"], spec["sampling"], (spec.get("published") or {}).get("ler") or {}
    name, par = dec["name"], dec.get("parameters") or {}
    rounds = int(spec["experiment"]["rounds"])
    max_shots, max_errors, batch = int(samp["max_shots"]), int(samp["max_errors"]), int(samp["batch"])
    use_seed = samp["seed"] if seed is None else seed
    full = shots is None and seed is None
    if pub.get("stopped") == "time_limit" and pub.get("shots"):
        # the published run was stopped by its wall clock, after this many shots: draw as many
        max_shots = int(pub["shots"])
    if shots is not None:
        max_shots = min(max_shots, int(shots))

    t0 = time.time()
    dem, decode, max_iter = decoder(circuit, name, par)

    n_shots = errors = 0
    stopped = "max_shots"
    if decode is None:
        # no error mechanism reaches any detector or observable: the rate is exactly 0
        stopped = "exact"
    else:
        sampler = circuit.compile_detector_sampler(seed=use_seed)
        while n_shots < max_shots:
            k = min(batch, max_shots - n_shots)
            det, obs = sampler.sample(k, separate_observables=True)
            pred = decode(det)
            errors += int(np.count_nonzero(np.any(pred != obs, axis=1)))
            n_shots += k
            if progress:
                progress(errors, n_shots, time.time() - t0)
            if errors >= max_errors:
                stopped = "max_errors"
                break

    ler = errors / n_shots if n_shots else 0.0
    lo, hi = (0.0, 0.0) if stopped == "exact" else wilson(errors, n_shots)
    out = {"errors": errors, "shots": n_shots, "ler": ler, "lo": lo, "hi": hi,
           "per_round": per_round(ler, rounds), "per_round_lo": per_round(lo, rounds),
           "per_round_hi": per_round(hi, rounds), "rounds": rounds, "decoder": name,
           "bp_max_iter_used": max_iter, "seed": use_seed, "stopped": stopped,
           "seconds": round(time.time() - t0, 3), "detectors": circuit.num_detectors,
           "observables": circuit.num_observables, "versions": versions(), "full_budget": full}
    out["verdict"] = verdict(out, pub)
    return out


def verdict(got: dict, pub: dict) -> str:
    """identical | consistent | different | nothing published."""
    if not pub or pub.get("shots") is None:
        return "nothing published"
    if got["full_budget"] and got["errors"] == pub["errors"] and got["shots"] == pub["shots"]:
        return "identical"
    inside = got["lo"] <= pub["ler"] <= got["hi"]
    overlap = got["lo"] <= pub["hi"] and pub["lo"] <= got["hi"]
    return "consistent" if (inside or overlap) else "different"


def _plain_console() -> None:
    """A title may carry a dash or an accent the terminal's code page lacks: print it anyway."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Reproduce this leaderboard point's logical error rate.")
    ap.add_argument("--shots", type=int, default=None,
                    help="draw at most this many shots (a quick run); default: the published budget")
    ap.add_argument("--seed", type=int, default=None,
                    help="another seed: an independent sample of the same experiment")
    ap.add_argument("--json", default=None, metavar="FILE", help="also write the result as JSON to FILE")
    ap.add_argument("--result", default=None, metavar="FILE",
                    help="a campaign's shard: draw exactly --shots shots with --seed (both required) and write "
                         "the result to submit to FILE")
    ap.add_argument("--quiet", action="store_true", help="no progress lines")
    g = ap.add_argument_group("another decoder (with --result only; without them, the case's own)")
    g.add_argument("--decoder", choices=SHIPPED, default=None, help="one of the decoders this script ships")
    g.add_argument("--bp-max-iter", type=int, default=None, help="bposd: belief propagation's iteration cap")
    g.add_argument("--osd-order", type=int, default=None, help="bposd: the OSD order")
    g.add_argument("--bp-method", choices=("product_sum", "minimum_sum"), default=None, help="bposd: the BP rule")
    g.add_argument("--osd-method", choices=("osd_cs", "osd_e", "osd0"), default=None, help="bposd: the OSD method")
    g.add_argument("--beam-width", type=int, default=None, help="beam: the beam's width (8, 32, 64 take the "
                   "paper's other settings)")
    g.add_argument("--beam-max-rounds", type=int, default=None)
    g.add_argument("--beam-initial-iters", type=int, default=None)
    g.add_argument("--beam-iters-per-round", type=int, default=None)
    g.add_argument("--beam-num-results", type=int, default=None)
    g.add_argument("--decoder-module", default=None, metavar="FILE.py:FACTORY",
                   help="your own decoder: FACTORY(dem) returns detection events -> observable flips, or a "
                        "sinter-style decoder; or MODULE:FACTORY with --decoder-requirement")
    g.add_argument("--decoder-name", default=None, help="your decoder's name, as the result declares it")
    g.add_argument("--decoder-version", default=None, help="your decoder's version")
    g.add_argument("--decoder-config", default=None, metavar="JSON", help="your decoder's settings, as JSON")
    g.add_argument("--decoder-description", default=None, help="what your decoder is, in a sentence or two")
    g.add_argument("--decoder-url", default=None, help="its code or paper")
    g.add_argument("--decoder-requirement", default=None, metavar="PKG==VER",
                   help="the published package a MODULE:FACTORY comes from")
    a = ap.parse_args(argv)
    _plain_console()
    settings = {"bposd": {"bp_max_iter": a.bp_max_iter, "osd_order": a.osd_order, "bp_method": a.bp_method,
                          "osd_method": a.osd_method},
                "beam": {"beam_width": a.beam_width, "max_rounds": a.beam_max_rounds,
                         "initial_iters": a.beam_initial_iters, "iters_per_round": a.beam_iters_per_round,
                         "num_results": a.beam_num_results}}
    own = [a.decoder_module, a.decoder_name, a.decoder_version, a.decoder_config, a.decoder_description,
           a.decoder_url, a.decoder_requirement]
    choice = None
    if a.decoder or a.decoder_module or any(v is not None for st in settings.values() for v in st.values()) \
            or any(v is not None for v in own):
        if not a.result:
            ap.error("another decoder is for a campaign's shard: give --result (and --seed, --shots)")
        for name, st in settings.items():
            if any(v is not None for v in st.values()) and a.decoder != name:
                ap.error(f"the {name} settings need --decoder {name}")
        if a.decoder and a.decoder_module:
            ap.error("--decoder and --decoder-module are two decoders: give one")
        if a.decoder:
            if any(v is not None for v in own):
                ap.error("--decoder-name/-version/-config/... declare your own decoder (--decoder-module)")
            choice = {"name": a.decoder, "settings": settings.get(a.decoder) or {}}
        else:
            if not a.decoder_module:
                ap.error("--decoder-name/-version/... declare a decoder given by --decoder-module")
            if not a.decoder_name or not a.decoder_version:
                ap.error("your own decoder needs --decoder-name and --decoder-version")
            if a.decoder_name in SHIPPED:
                ap.error(f"{a.decoder_name} is a decoder this script ships: give it with --decoder, or name yours "
                         "otherwise")
            try:
                config = json.loads(a.decoder_config) if a.decoder_config else {}
            except ValueError as exc:
                ap.error(f"--decoder-config is not JSON: {exc}")
            if not isinstance(config, dict):
                ap.error("--decoder-config is a JSON object")
            factory, source = custom_decoder(a.decoder_module, a.decoder_requirement)
            choice = {"factory": factory, "source": source, "name": a.decoder_name, "version": a.decoder_version,
                      "config": config, "description": a.decoder_description, "url": a.decoder_url}

    def progress(errors, shots, secs):
        if not a.quiet:
            print(f"  ... {errors} errors in {shots:,} shots ({secs:.0f} s)", file=sys.stderr, flush=True)

    if a.result:
        if a.seed is None or a.shots is None:
            ap.error("--result needs the shard's --seed and --shots")
        got = shard(HERE, seed=a.seed, shots=a.shots, progress=progress, choice=choice)
        Path(a.result).write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
        print(f"{got['campaign']}  {got['case']} ({got['gate_set']}, {got['decoder']['name']}): {got['errors']} "
              f"logical errors in {got['shots']:,} shots (seed {got['seed']}, {got['seconds']:.1f} s)")
        print(f"result    {a.result}  (circuit.stim sha256 {got['stim_sha256'][:16]}...)")
        return 0

    spec = json.loads((HERE / "experiment.json").read_text(encoding="utf-8"))
    pub = (spec.get("published") or {}).get("ler") or {}
    samp, dec = spec["sampling"], spec["decoder"]
    print(f"{spec['board']['title']}  --  {spec['entry']['title']}")
    gs = spec.get("gate_set")             # the hardware program's native gate set (a zip from before says none)
    if gs:
        print(f"gate set  {gs.get('label') or gs['name']}: the circuit.stim pulses' set; its entangling pulse is "
              "noised as the two-qubit gate")
    print(f"decoder   {dec['label']}")
    print(f"budget    up to {int(samp['max_shots']):,} shots or {int(samp['max_errors'])} logical errors, "
          f"batches of {int(samp['batch']):,}, seed {samp['seed']}"
          + (f"  (this run: at most {a.shots:,} shots)" if a.shots is not None else "")
          + (f"  (this run: seed {a.seed})" if a.seed is not None else ""))

    got = run(HERE, shots=a.shots, seed=a.seed, progress=progress)
    r = got["rounds"]
    print(f"this run  {got['errors']} logical errors in {got['shots']:,} shots  (stopped: {got['stopped']}, "
          f"{got['seconds']:.1f} s)")
    print(f"          LER per shot   {got['ler']:.6g}   95% interval {got['lo']:.6g} to {got['hi']:.6g}")
    print(f"          LER per round  {got['per_round']:.6g}   95% interval {got['per_round_lo']:.6g} to "
          f"{got['per_round_hi']:.6g}   ({r} round{'s' if r != 1 else ''})")
    if pub.get("shots") is not None:
        print(f"published {pub['errors']} logical errors in {int(pub['shots']):,} shots")
        print(f"          LER per shot   {pub['ler']:.6g}   95% interval {pub['lo']:.6g} to {pub['hi']:.6g}")
        print(f"          LER per round  {pub['per_round']:.6g}   95% interval {pub['per_round_lo']:.6g} to "
              f"{pub['per_round_hi']:.6g}")
    tools = (spec.get("published") or {}).get("tools") or {}
    mine = got["versions"]
    diff = [f"{k} {mine.get(k)} here, {v} published" for k, v in tools.items()
            if v and mine.get(k) and mine.get(k) != v and k in ("stim", dec.get("package"))]
    if diff:
        print("versions  " + "; ".join(diff) + "  (another version draws another sample)")
    words = {
        "identical": "REPRODUCED EXACTLY: the same errors in the same shots as published.",
        "consistent": "REPRODUCED within the 95% interval: the published rate is consistent with this run "
                      "(a seeded sample differs between machines and versions; see the README).",
        "different": "NOT REPRODUCED: the published rate is outside this run's 95% interval and the "
                     "intervals do not overlap.",
        "nothing published": "No published rate to compare with.",
    }
    print("verdict   " + words[got["verdict"]])
    if a.json:
        Path(a.json).write_text(json.dumps(got, indent=1), encoding="utf-8")
    return 1 if got["verdict"] == "different" else 0


if __name__ == "__main__":
    raise SystemExit(main())
