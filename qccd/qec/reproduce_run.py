#!/usr/bin/env python3
"""Reproduce one leaderboard data point: sample the noisy circuit, decode, count.

    python run.py                 the published experiment, sampled on every core with sinter until
                                  the budget's logical errors (or its shots) are reached
    python run.py --serial        the same from the one seeded sampler, in one process: the
                                  published seed, and so the published counts
    python run.py --errors 400 --shots 50000000
                                  go on until 400 logical errors (a 95% interval within a tenth of
                                  the rate), or that many shots
    python run.py --shots 20000   a quick run with fewer shots (too few errors is "inconclusive")
    python run.py --seed S --shots N --result result.json
                                  one shard of a campaign (a kit's experiment.json names it): exactly
                                  N shots, decoded, written as a result to submit
    python run.py --seed S --shots N --result result.json --decoder bposd --osd-order 10
                                  the same shard decoded by another shipped decoder, with its settings
    python run.py --seed S --shots N --result result.json --decoder-module my_decoder.py:make
                  --decoder-name mine --decoder-version 0.1 --decoder-description "..." --decoder-url URL
                                  the same shard decoded by your own decoder (see DECODERS below)
    --workers W                   sinter's worker processes, or Clifft's threads (default: every core)

This script needs no part of the QCCD project.  It reads the two files beside it,

    circuit.stim       the noisy stim circuit: the hardware program of this point with the
                       board's noise model applied, and the experiment's detectors and observables
    experiment.json    the decoder and every one of its parameters, the seed, the shot budget,
                       the stopping rule, and the published result to compare with

and needs stim, numpy, sinter and the decoder's package (pymatching, or ldpc with scipy):
`pip install -r requirements.txt` installs the versions the published number was made with.

A NOISE MODEL THAT LEAKS (experiment.json has `leakage`; qccd-noise@8): a third file,

    circuit.clifft     the noisy circuit in Clifft's dialect: ions leak, skip their gates and noise,
                       disturb the partners of the gates they skip, read out at random and are
                       repumped; circuit.stim is then this circuit with every leak folded into
                       depolarization, the decoder's prior, and is never sampled

is what is sampled, by Clifft (`clifft.noncomp`, Python 3.12 or newer), on every core, always from a
seed: the shots do not depend on the number of threads, so every run is the seeded run.  The
detectors and observables are reported against the noiseless circuit's, as stim reports them, and the
draws are the project's (`qccd/qec/leakage.py`): numpy's default_rng(seed) gives each batch its seed.

WHAT IS RUN (the same procedure as the project's `qccd/qec/decode.py::estimate_ler`):

* The detector error model of the circuit is taken from stim: for PyMatching with
  `decompose_errors=True` (every error as graph edges), for BP-OSD with `decompose_errors=False`.
* A shot is a logical error when ANY observable is predicted wrong.
* PyMatching: minimum-weight perfect matching (`pymatching.Matching.from_detector_error_model`).
  BP-OSD: `ldpc.BpOsdDecoder` on the error model's check matrix with product-sum belief
  propagation and combination-sweep ordered-statistics decoding, the parameters as recorded;
  a syndrome seen before is not decoded again, and the all-zero syndrome is never decoded.
* The rate per round is 1 - (1 - LER)^(1/rounds); the interval is Wilson's 95% score interval.

TWO SAMPLERS, one circuit, one error model, one decoder:

* sinter (the default): `sinter.collect` samples and decodes on every core at once and stops when
  `max_errors` logical errors have been counted or `max_shots` shots drawn.  It draws from the
  operating system's entropy, so a second run is another sample of the same distribution: two
  runs are compared by their intervals, never by their counts.
* `--serial` (also what runs when sinter is not installed, or when `--seed` is given without
  `--result`): one sampler made from the circuit with the recorded seed; batches of `batch`
  shots are drawn from it until `max_errors` logical errors have been seen (checked after each
  whole batch) or `max_shots` shots have been drawn.  The same seed gives the same counts with
  the same stim version on the same kind of machine.

HOW MANY LOGICAL ERRORS.  An interval's width is set by the logical errors counted, not by the
shots: with F errors Wilson's 95% interval is about 1.96/sqrt(F) of the rate either way: a
third with 30, a seventh with 200, a tenth with 400.  Two rates are compared only when each rests on
at least COMPARE_ERRORS (400) errors; a run with fewer, short of its budget, is "inconclusive".

A SHARD (`--result`, a campaign's kit): the same error model and decoder, but exactly N shots,
with no stop on the error count, and the result is `qccd.goal3_result.v1`: the campaign and case,
the SHA-256 of the circuit.stim bytes it sampled, the seed, the shots, the errors, the gate set,
the decoder (name, version, exactly the settings it ran with), the sampler, the versions, the time,
the platform.  With sinter the seed is the shard's number on the server and the draw is the
operating system's; with `--serial` the seed is the sampler's and the draw can be made again.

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

try:                                     # the parallel sampler; without it the seeded one runs alone
    import sinter
except ImportError:                      # pragma: no cover -- an install without sinter
    sinter = None

HERE = Path(__file__).resolve().parent
Z95 = 1.959963984540054
#: the logical errors a rate must rest on before it is compared with another: Wilson's 95% interval
#: is then within a tenth of the rate either way (1.96 / sqrt(400) = 9.8%).  The project's own
#: number is qccd/qec/precision.py's COMPARE_ERRORS; a test keeps the two equal.
COMPARE_ERRORS = 400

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


def precision(errors: int, shots: int) -> float | None:
    """Half the width of Wilson's 95% interval as a fraction of the rate (0.1: within a tenth of
    it either way); None with no logical error, where the rate has only an upper bound."""
    if errors <= 0 or shots <= 0:
        return None
    lo, hi = wilson(errors, shots)
    return (hi - lo) / 2 / (errors / shots)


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
    for dist in ("stim", "sinter", "pymatching", "ldpc", "numpy", "scipy", "clifft", "scalerqec"):
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = None
    return out


def error_model(circuit, name: str):
    """The circuit's detector error model as the shipped decoder `name` takes it."""
    if circuit.num_observables == 0:
        raise SystemExit("the circuit declares no observable: there is no logical error to count")
    if name == "pymatching":
        return circuit.detector_error_model(decompose_errors=True)
    if name in ("bposd", "beam"):
        return circuit.detector_error_model(decompose_errors=False)
    raise SystemExit(f"experiment.json names a decoder this script does not know: {name!r}")


def decode_for(dem, name: str, par: dict):
    """`(decode_batch, BP iterations)` of the shipped decoder `name` on its error model."""
    need(name)
    if name == "pymatching":
        import pymatching

        return pymatching.Matching.from_detector_error_model(dem).decode_batch, None
    if name == "beam":
        return Beam(dem, par).decode_batch, None
    bp = BpOsd(dem, max_iter=par.get("bp_max_iter"), bp_method=par["bp_method"],
               osd_method=par["osd_method"], osd_order=int(par["osd_order"]))
    return bp.decode_batch, bp.max_iter


def decoder(circuit, name: str, par: dict):
    """`(error model, decode_batch, BP iterations)` for the decoder experiment.json names; the
    decode is None when no error reaches a detector or an observable (the rate is exactly 0)."""
    dem = error_model(circuit, name)
    if dem.num_errors == 0:
        return dem, None, None
    decode, max_iter = decode_for(dem, name, par)
    return dem, decode, max_iter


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


def custom_dem(circuit):
    """The error model a custom decoder is given: errors decomposed into graph-like pieces where
    stim can, as PyMatching takes it."""
    try:
        return circuit.detector_error_model(decompose_errors=True)
    except ValueError:
        return circuit.detector_error_model(decompose_errors=False)


def custom_decode(factory, circuit):
    """`(dem, decode_batch)` of a custom decoder on the circuit."""
    dem = custom_dem(circuit)
    return custom_from_dem(factory, dem)


def custom_from_dem(factory, dem):
    """`(dem, decode_batch)` of a custom decoder: the factory's callable, or a sinter-style decoder's
    compiled one with its bit packing undone."""
    import numpy as np

    styled = lambda o: hasattr(o, "compile_for_dem") or hasattr(o, "compile_decoder_for_dem")
    obj = factory if styled(factory) else factory(dem)
    if hasattr(obj, "compile_for_dem"):
        obj = obj.compile_for_dem(dem=dem)
    elif hasattr(obj, "compile_decoder_for_dem"):          # sinter's own name for it
        obj = obj.compile_decoder_for_dem(dem=dem)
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


# ------------------------------------------------------------------ the parallel sampler (sinter)

class _Packed(sinter.CompiledDecoder if sinter is not None else object):
    """A `decode_batch` behind sinter's interface: detection events and predictions bit-packed."""

    def __init__(self, decode, detectors: int):
        self.decode, self.nd = decode, detectors

    def decode_shots_bit_packed(self, *, bit_packed_detection_event_data):
        import numpy as np

        det = np.unpackbits(bit_packed_detection_event_data, axis=1, bitorder="little", count=self.nd).astype(bool)
        pred = np.asarray(self.decode(det)).astype(bool).reshape(det.shape[0], -1)
        return np.packbits(pred, axis=1, bitorder="little")


class KitDecoder(sinter.Decoder if sinter is not None else object):
    """This script's decoders as one sinter decoder.  sinter hands it to each worker process, which
    builds the decoder again from what names it: a shipped decoder with its settings, or a custom
    decoder's `FILE.py:FACTORY` (so BP-OSD keeps its syndrome cache, one per worker)."""

    def __init__(self, name: str, par: dict, module: str | None = None, requirement: str | None = None):
        self.name, self.par, self.module, self.requirement = name, dict(par or {}), module, requirement

    def compile_decoder_for_dem(self, *, dem):
        if self.module:
            factory, _source = custom_decoder(self.module, self.requirement)
            _dem, decode = custom_from_dem(factory, dem)
        else:
            decode, _iters = decode_for(dem, self.name, self.par)
        return _Packed(decode, dem.num_detectors)


def workers_default() -> int:
    return max(1, os.cpu_count() or 1)


def sample_sinter(circuit, dem, kit: KitDecoder, *, workers: int, max_shots: int, max_errors: int | None = None,
                  progress=None) -> tuple[int, int]:
    """(logical errors, shots) of `circuit` sampled and decoded by sinter on `workers` processes: exactly
    `max_shots` shots, or fewer once `max_errors` errors are counted (sinter stops a little past them)."""
    t0, seen, last = time.time(), [0, 0], [0.0]

    def tick(p):
        for s in p.new_stats:
            seen[0] += s.errors
            seen[1] += s.shots
        if progress and p.new_stats and time.time() - last[0] >= 2.0:
            last[0] = time.time()
            progress(seen[0], seen[1], time.time() - t0)

    # PyMatching is sinter's own decoder of that name; every other goes in as this script's
    builtin = kit.name == "pymatching" and not kit.module
    task = sinter.Task(circuit=circuit, detector_error_model=dem, decoder="pymatching" if builtin else "kit")
    stats = sinter.collect(num_workers=max(1, int(workers)), tasks=[task], max_shots=int(max_shots),
                           max_errors=int(max_errors) if max_errors else None, progress_callback=tick,
                           custom_decoders=None if builtin else {"kit": kit})
    errors, shots = sum(s.errors for s in stats), sum(s.shots for s in stats)
    if progress:
        progress(errors, shots, time.time() - t0)
    return int(errors), int(shots)


# ------------------------------------------------------------------ the leakage sampler (Clifft)

def _op(line: str) -> str:
    """A line's operation, as qccd/qec/leakage.py reads it."""
    s = line.lstrip()
    end = len(s)
    for ch in "([ ":
        k = s.find(ch)
        if k != -1:
            end = min(end, k)
    return s[:end]


def clifft_sampler(folder: Path, leak: dict, *, seed: int | None, threads: int):
    """`draw(k) -> (detectors, observables)`: k shots of `folder`'s circuit.clifft drawn by Clifft as
    experiment.json's `leakage` says, each against the noiseless circuit's parities (Clifft reports raw
    ones), so that they read as stim's detector sampler reports them.  Every batch takes its own seed
    from numpy.random.default_rng(seed), as the project's sampler does: the same seed and the same
    batches give the same shots, whatever `threads`."""
    import numpy as np

    try:
        from clifft import noncomp
    except ImportError:
        raise SystemExit("this case's noise model leaks, and run.py samples circuit.clifft with Clifft, which is not "
                         f"installed: pip install clifft=={leak.get('version') or ''} (Python 3.12 or newer)")
    have = installed("clifft")
    if leak.get("version") and have != leak["version"]:
        print(f"note: Clifft {have} is installed; the kit was made with {leak['version']} "
              "(requirements.txt), whose semantics the noise model's leakage is", file=sys.stderr)
    text = (folder / "circuit.clifft").read_text(encoding="utf-8").replace("\r\n", "\n")
    model = noncomp.Model(transitions={k: [list(r) for r in m] for k, m in leak["transitions"].items()},
                          classifier=noncomp.Classifier([list(r) for r in leak["classifier"]]))
    noisy = set(leak["noise_operations"])
    quiet = "\n".join(ln for ln in text.splitlines() if _op(ln) not in noisy)
    r = noncomp.compile(quiet, model, execution=leak["execution"]).sample(4, seed=0)
    det, obs = np.asarray(r.detectors, dtype=bool), np.asarray(r.observables, dtype=bool)
    if (det != det[:1]).any() or (obs != obs[:1]).any():
        raise SystemExit("the noiseless circuit's detectors or observables are not deterministic: not this kit's")
    ref_det, ref_obs = det[0], obs[0]
    prog = noncomp.compile(text, model, execution=leak["execution"])
    seeds = np.random.default_rng(seed)

    def draw(k: int):
        s = int(seeds.integers(2 ** 63)) if seed is not None else None
        out = prog.sample(int(k), seed=s, threads=max(1, int(threads)))
        return (np.asarray(out.detectors, dtype=bool) ^ ref_det,
                np.asarray(out.observables, dtype=bool) ^ ref_obs)

    return draw


#: what may draw a leaking circuit: Clifft (the default: what a published number was drawn with) or ScaLERQEC's
#: leakage sampler, which draws the same circuit.clifft many times faster (`--sampler scalerqec`)
LEAK_SAMPLERS = ("clifft", "scalerqec")


def scalerqec_sampler(folder: Path, leak: dict, circuit, *, seed: int | None, threads: int):
    """`draw(k) -> (detectors, observables)`: k shots of `folder`'s circuit.clifft drawn by ScaLERQEC's leakage
    sampler (Ye and Palsberg, Quantum 10, 2292 (2026); `scalerqec.leakage`) with experiment.json's repump
    matrices and readout of a leaked ion, as flips against the noiseless circuit, which is how stim's detector
    sampler reports them.  Every batch takes its own seed from numpy.random.default_rng(seed), as
    `clifft_sampler` does: the same seed and the same batches give the same shots, whatever `threads`."""
    import numpy as np

    try:
        from scalerqec import leakage
    except ImportError:
        raise SystemExit("--sampler scalerqec needs ScaLERQEC, which is not installed: pip install scalerqec "
                         "(without the option, run.py samples with Clifft)")
    cl = leak["classifier"]
    # ScaLERQEC reads an ion that has not leaked as it is, and a leaked one as 1 with a probability per level
    if [float(cl[1][0]), float(cl[1][1])] != [0.0, 1.0] or len(cl[1]) != 5:
        raise SystemExit("--sampler scalerqec: this kit's readout misreads an ion that has not leaked, or has other "
                         "levels than g, e, leak_g, leak_e, lost; ScaLERQEC's sampler does not model that: use Clifft")
    text = (folder / "circuit.clifft").read_text(encoding="utf-8").replace("\r\n", "\n")
    model = leakage.model(text, transitions={k: np.array(m, dtype=float) for k, m in leak["transitions"].items()},
                          leaked_one=tuple(float(x) for x in cl[1][2:5]))
    nd, no = circuit.num_detectors, circuit.num_observables
    seeds = np.random.default_rng(seed)

    def bits(a, n: int):
        a = np.ascontiguousarray(a)                       # bit-packed, the first detector in the lowest bit
        return np.unpackbits(a.view(np.uint8).reshape(len(a), -1), axis=1, bitorder="little")[:, :n].astype(bool)

    def draw(k: int):
        s = int(seeds.integers(2 ** 63)) if seed is not None else None
        det, obs = model.sample(int(k), seed=s, threads=max(1, int(threads)))
        return bits(det, nd), bits(obs, no)

    return draw


def leak_sampler(sampler: str | None, leak: dict | None) -> str | None:
    """The sampler of a leaking circuit that was asked for, checked: None (Clifft) unless `--sampler` names one."""
    if sampler is None:
        return None
    if sampler not in LEAK_SAMPLERS:
        raise SystemExit(f"--sampler is one of {', '.join(LEAK_SAMPLERS)}, not {sampler!r}")
    if not leak:
        raise SystemExit("--sampler is for a kit whose noise model leaks (experiment.json's `leakage`): this one "
                         "is sampled by stim and sinter")
    return sampler


def sampler_record(use_sinter: bool, workers: int, leak: dict | None = None, sampler: str | None = None) -> dict:
    """What drew the shots, for a result: sinter on so many processes, Clifft or ScaLERQEC on so many threads (a
    leaking circuit), or stim's one seeded sampler."""
    if leak and sampler == "scalerqec":
        return {"name": "scalerqec", "version": installed("scalerqec"), "workers": int(workers), "seeded": True}
    if leak:
        return {"name": "clifft", "version": installed("clifft"), "workers": int(workers), "seeded": True,
                "execution": leak.get("execution")}
    if use_sinter:
        return {"name": "sinter", "version": installed("sinter"), "workers": int(workers), "seeded": False}
    return {"name": "stim", "version": installed("stim"), "workers": 1, "seeded": True}


def shard(folder: Path = HERE, *, seed: int, shots: int, progress=None, choice: dict | None = None,
          serial: bool = False, workers: int | None = None, sampler: str | None = None) -> dict:
    """One shard of a campaign: exactly `shots` shots of `folder`'s circuit.stim, decoded as the
    published run decodes, and every logical error counted (no stop on the error count).  The
    result is `qccd.goal3_result.v1`.

    The shots are drawn by sinter on `workers` processes (default every core), where `seed` is the
    shard's number; with `serial` (or without sinter) they are drawn from one sampler seeded with
    `seed`, in experiment.json's batches.

    `choice` is another decoder: `{"name": shipped name, "settings": {...}}` for one this script
    ships, or `{"factory", "source", "name", "version", "config", "description", "url"}` for one's
    own (`custom_decoder`; with `"module"`, its `FILE.py:FACTORY`, sinter can build it in its
    workers, else the serial sampler runs).  None: the case's decoder with its recorded settings.

    `sampler` is what draws a leaking circuit (`LEAK_SAMPLERS`): None is Clifft; the result says which."""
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
    leak = spec.get("leakage") or None
    sampler = leak_sampler(sampler, leak)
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
    # a leaking circuit is Clifft's to sample, from the shard's seed, never sinter's
    use_sinter = sinter is not None and not serial and not (custom and not choice.get("module")) and not leak
    workers = workers or workers_default()
    if custom:
        if circuit.num_observables == 0:
            raise SystemExit("the circuit declares no observable: there is no logical error to count")
        dem, decode = custom_decode(choice["factory"], circuit)
        max_iter = None
    else:
        dem, decode, max_iter = decoder(circuit, name, par)
    errors = drawn = 0
    if decode is None:
        pass                                   # no error reaches a detector or an observable: no logical error
    elif use_sinter:
        kit = KitDecoder(name, par, choice.get("module") if custom else None,
                         (choice.get("source") or {}).get("requirement") if custom else None)
        errors, drawn = sample_sinter(circuit, dem, kit, workers=workers, max_shots=shots, progress=progress)
        if drawn != shots:
            raise SystemExit(f"sinter drew {drawn:,} shots, not the shard's {shots:,}: run again with --serial")
    else:
        if leak and sampler == "scalerqec":
            draw = scalerqec_sampler(folder, leak, circuit, seed=int(seed), threads=workers)
        elif leak:
            draw = clifft_sampler(folder, leak, seed=int(seed), threads=workers)
        else:
            stim_sampler = circuit.compile_detector_sampler(seed=int(seed))

            def draw(k: int):
                return stim_sampler.sample(k, separate_observables=True)
        while drawn < shots:
            k = min(batch, shots - drawn)
            det, obs = draw(k)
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
    drew = sampler_record(use_sinter and decode is not None, workers, leak, sampler)
    if leak:
        # the circuit that was sampled; circuit.stim was the decoder's prior
        used = (*used, drew["name"])
    return {"schema": "qccd.goal3_result.v1", "campaign": spec["campaign"], "case": spec["case"],
            "stim_sha256": hashlib.sha256(raw).hexdigest(),
            **({"clifft_sha256": hashlib.sha256((folder / "circuit.clifft").read_bytes()).hexdigest()}
               if leak else {}),
            "seed": int(seed), "shots": int(shots),
            "errors": int(errors), "gate_set": gs.get("name") or "ms", "decoder": declared, "sampler": drew,
            "versions": {"python": platform.python_version(), "stim": have.get("stim"), "numpy": have.get("numpy"),
                         **({"sinter": have.get("sinter")} if drew["name"] == "sinter" else {}),
                         **{k: have.get(k) for k in used}},
            "seconds": round(time.time() - t0, 3),
            "platform": f"{platform.system()}-{platform.release()}-{platform.machine()}"}


def run(folder: Path = HERE, *, shots: int | None = None, seed: int | None = None,
        progress=None, errors: int | None = None, serial: bool | None = None,
        workers: int | None = None, sampler: str | None = None) -> dict:
    """Sample and decode `folder`'s circuit as its experiment.json says; the counts and rates.

    `shots` replaces the budget's shots (fewer: a quick run; more: room to reach `errors`);
    `errors` replaces the logical errors the run stops at; `seed` replaces the recorded seed
    (another sample, from the seeded sampler).  `serial` picks the sampler: True the one seeded
    sampler, False sinter on `workers` processes, None sinter when it is installed and no seed
    is given.  `sampler` is what draws a leaking circuit (`LEAK_SAMPLERS`; None is Clifft, with which
    the published counts were drawn).
    """
    import numpy as np
    import stim

    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    circuit = stim.Circuit.from_file(str(folder / "circuit.stim"))
    leak = spec.get("leakage") or None
    sampler = leak_sampler(sampler, leak)
    dec, samp, pub = spec["decoder"], spec["sampling"], (spec.get("published") or {}).get("ler") or {}
    name, par = dec["name"], dec.get("parameters") or {}
    rounds = int(spec["experiment"]["rounds"])
    max_shots, max_errors, batch = int(samp["max_shots"]), int(samp["max_errors"]), int(samp["batch"])
    use_seed = samp["seed"] if seed is None else seed
    if serial is None:
        serial = sinter is None or seed is not None
    # a leaking circuit is Clifft's to sample, always from a seed, on every core
    use_sinter = not serial and sinter is not None and not leak
    # the published budget, drawn as published: only then can the counts be the published ones
    full = shots is None and seed is None and errors is None and sampler != "scalerqec"
    if pub.get("stopped") == "time_limit" and pub.get("shots"):
        # the published run was stopped by its wall clock, after this many shots: draw as many
        max_shots = int(pub["shots"])
    if shots is not None:
        max_shots = int(shots)
    if errors is not None:
        max_errors = int(errors)
    workers = workers or workers_default()

    t0 = time.time()
    dem, decode, max_iter = decoder(circuit, name, par)

    n_shots = n_errors = 0
    stopped = "max_shots"
    if decode is None:
        # no error mechanism reaches any detector or observable: the rate is exactly 0
        stopped = "exact"
    elif use_sinter:
        n_errors, n_shots = sample_sinter(circuit, dem, KitDecoder(name, par), workers=workers,
                                          max_shots=max_shots, max_errors=max_errors, progress=progress)
        if n_errors >= max_errors:
            stopped = "max_errors"
    else:
        if leak and sampler == "scalerqec":
            draw = scalerqec_sampler(folder, leak, circuit, seed=use_seed, threads=workers)
        elif leak:
            draw = clifft_sampler(folder, leak, seed=use_seed, threads=workers)
        else:
            stim_sampler = circuit.compile_detector_sampler(seed=use_seed)

            def draw(k: int):
                return stim_sampler.sample(k, separate_observables=True)
        while n_shots < max_shots:
            k = min(batch, max_shots - n_shots)
            det, obs = draw(k)
            pred = decode(det)
            n_errors += int(np.count_nonzero(np.any(pred != obs, axis=1)))
            n_shots += k
            if progress:
                progress(n_errors, n_shots, time.time() - t0)
            if n_errors >= max_errors:
                stopped = "max_errors"
                break

    ler = n_errors / n_shots if n_shots else 0.0
    lo, hi = (0.0, 0.0) if stopped == "exact" else wilson(n_errors, n_shots)
    drew = sampler_record(use_sinter and decode is not None, workers, leak, sampler)
    out = {"errors": n_errors, "shots": n_shots, "ler": ler, "lo": lo, "hi": hi,
           "per_round": per_round(ler, rounds), "per_round_lo": per_round(lo, rounds),
           "per_round_hi": per_round(hi, rounds), "rounds": rounds, "decoder": name,
           "bp_max_iter_used": max_iter, "seed": use_seed if drew["seeded"] else None, "stopped": stopped,
           "sampler": drew, "precision": precision(n_errors, n_shots),
           # fit to be compared with another rate: enough logical errors, or a rate that is exactly 0
           "comparable": stopped == "exact" or n_errors >= COMPARE_ERRORS, "compare_errors": COMPARE_ERRORS,
           "seconds": round(time.time() - t0, 3), "detectors": circuit.num_detectors,
           "observables": circuit.num_observables, "versions": versions(),
           "full_budget": full, "seeded_as_published": full and drew["seeded"]}
    out["verdict"] = verdict(out, pub)
    return out


def verdict(got: dict, pub: dict) -> str:
    """identical | consistent | inconclusive | different | nothing published.

    `identical`: the published seed drew the published counts.  `different`: the published rate is
    outside this run's 95% interval and the two intervals do not overlap.  Otherwise the two agree,
    which says little when this run counted few logical errors and its interval is wide: short of
    COMPARE_ERRORS errors, and short of the published budget, it is `inconclusive`."""
    if not pub or pub.get("shots") is None:
        return "nothing published"
    if got.get("seeded_as_published", got["full_budget"]) and got["errors"] == pub["errors"] \
            and got["shots"] == pub["shots"]:
        return "identical"
    inside = got["lo"] <= pub["ler"] <= got["hi"]
    overlap = got["lo"] <= pub["hi"] and pub["lo"] <= got["hi"]
    if not (inside or overlap):
        return "different"
    enough = got.get("comparable", True) or got["full_budget"] or got["shots"] >= pub["shots"]
    return "consistent" if enough else "inconclusive"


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
                    help="draw at most this many shots (fewer: a quick run; more: room to reach --errors); "
                         "default: the published budget")
    ap.add_argument("--errors", type=int, default=None,
                    help=f"stop at this many logical errors instead of the budget's ({COMPARE_ERRORS}: a 95%% "
                         "interval within a tenth of the rate)")
    ap.add_argument("--seed", type=int, default=None,
                    help="another seed: an independent sample of the same experiment, from the seeded sampler "
                         "(with --result: the shard's seed)")
    ap.add_argument("--serial", action="store_true",
                    help="draw from the one seeded sampler in this process instead of sinter: the same seed "
                         "gives the same counts")
    ap.add_argument("--workers", type=int, default=None,
                    help="sinter's worker processes (default: every core)")
    ap.add_argument("--json", default=None, metavar="FILE", help="also write the result as JSON to FILE")
    ap.add_argument("--result", default=None, metavar="FILE",
                    help="a campaign's shard: draw exactly --shots shots with --seed (both required) and write "
                         "the result to submit to FILE")
    ap.add_argument("--quiet", action="store_true", help="no progress lines")
    ap.add_argument("--sampler", choices=LEAK_SAMPLERS, default=None,
                    help="what draws circuit.clifft, for a kit whose noise model leaks: clifft (the default) or "
                         "scalerqec, ScaLERQEC's leakage sampler (pip install scalerqec), many times faster; the "
                         "result says which")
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
            # a file's path made whole: sinter's workers load the decoder again by it
            target, _, entry = a.decoder_module.rpartition(":")
            module = f"{Path(target).resolve()}:{entry}" if target.endswith(".py") else a.decoder_module
            factory, source = custom_decoder(module, a.decoder_requirement)
            choice = {"factory": factory, "source": source, "name": a.decoder_name, "version": a.decoder_version,
                      "config": config, "description": a.decoder_description, "url": a.decoder_url,
                      "module": module}

    def progress(errors, shots, secs):
        if not a.quiet:
            print(f"  ... {errors} errors in {shots:,} shots ({secs:.0f} s)", file=sys.stderr, flush=True)

    if a.workers is not None and a.workers < 1:
        ap.error("--workers is a positive number of processes")
    leaks = bool(json.loads((HERE / "experiment.json").read_text(encoding="utf-8")).get("leakage"))
    if sinter is None and not a.serial and not a.quiet and not leaks:
        print("sinter is not installed (pip install -r requirements.txt): sampling in one process, as --serial does",
              file=sys.stderr, flush=True)

    if a.result:
        if a.seed is None or a.shots is None:
            ap.error("--result needs the shard's --seed and --shots")
        if a.errors is not None:
            ap.error("a shard is exactly its --shots: --errors is for a run without --result")
        got = shard(HERE, seed=a.seed, shots=a.shots, progress=progress, choice=choice, serial=a.serial,
                    workers=a.workers, sampler=a.sampler)
        Path(a.result).write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
        s = got["sampler"]
        how = (f"sinter, {s['workers']} workers" if s["name"] == "sinter" else
               f"Clifft {s['version']}, {s['workers']} threads" if s["name"] == "clifft" else
               f"ScaLERQEC {s['version']}, {s['workers']} threads" if s["name"] == "scalerqec" else "the seeded sampler")
        print(f"{got['campaign']}  {got['case']} ({got['gate_set']}, {got['decoder']['name']}): {got['errors']} "
              f"logical errors in {got['shots']:,} shots (seed {got['seed']}, {how}, {got['seconds']:.1f} s)")
        pr = precision(got["errors"], got["shots"])
        print("precision " + (f"95% interval within {100 * pr:.0f}% of the rate" if pr is not None else
                              "no logical error yet: only an upper bound")
              + (f"; {COMPARE_ERRORS} logical errors pooled make a rate comparable (within 10%)"
                 if got["errors"] < COMPARE_ERRORS else ""))
        print(f"result    {a.result}  (circuit.stim sha256 {got['stim_sha256'][:16]}..."
              + (f", circuit.clifft sha256 {got['clifft_sha256'][:16]}..." if got.get("clifft_sha256") else "") + ")")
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
          + (f"  (this run: until {a.errors} logical errors)" if a.errors is not None else "")
          + (f"  (this run: seed {a.seed})" if a.seed is not None else ""))

    got = run(HERE, shots=a.shots, seed=a.seed, progress=progress, errors=a.errors,
              serial=True if a.serial else None, workers=a.workers, sampler=a.sampler)
    r = got["rounds"]
    s = got["sampler"]
    print("sampler   " + (f"sinter {s['version']} on {s['workers']} processes: a fresh sample each run, compared "
                          "by its interval (--serial draws the published seed)" if s["name"] == "sinter" else
                          f"Clifft {s['version']} ({s.get('execution')}) on {s['workers']} threads, seed {got['seed']}: "
                          "circuit.clifft, the leaks sampled; circuit.stim is the decoder's prior"
                          if s["name"] == "clifft" else
                          f"ScaLERQEC {s['version']} on {s['workers']} threads, seed {got['seed']}: circuit.clifft, "
                          "the leaks sampled (another sampler than the published run's Clifft: compared by its "
                          "interval); circuit.stim is the decoder's prior"
                          if s["name"] == "scalerqec" else
                          f"stim's seeded sampler, one process, seed {got['seed']}"))
    print(f"this run  {got['errors']} logical errors in {got['shots']:,} shots  (stopped: {got['stopped']}, "
          f"{got['seconds']:.1f} s)")
    print(f"          LER per shot   {got['ler']:.6g}   95% interval {got['lo']:.6g} to {got['hi']:.6g}")
    print(f"          LER per round  {got['per_round']:.6g}   95% interval {got['per_round_lo']:.6g} to "
          f"{got['per_round_hi']:.6g}   ({r} round{'s' if r != 1 else ''})")
    pr = got["precision"]
    if got["stopped"] != "exact":
        print("precision " + (f"within {100 * pr:.0f}% of the rate (95%)" if pr is not None else
                              "no logical error: only an upper bound")
              + ("" if got["comparable"] else
                 f"  -- {got['errors']} of the {COMPARE_ERRORS} logical errors a comparison needs: "
                 f"`python run.py --errors {COMPARE_ERRORS} --shots N` goes on to them"))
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
                      "(a fresh sample, or a seeded one on another machine or version; see the README).",
        "inconclusive": f"INCONCLUSIVE: this run agrees with the published rate, but on {got['errors']} logical "
                        f"errors its interval is too wide to say much. Run without --shots, or with "
                        f"--errors {COMPARE_ERRORS}.",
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
