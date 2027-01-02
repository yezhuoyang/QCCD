"""Is a simulation that was run again the one on record?"""
import json
import math

TOLERANCE = 1e-10       # relative; the simulator's own checks allow a fidelity this far from 1


def same_replay(saved, fresh) -> bool:
    """Every count, time and name is equal; a probability or a fidelity may differ in its last digits.

    Those digits depend on the Python version: 3.14 adds complex numbers with a running correction and
    earlier versions do not, so one program can end at 0.9999999999999991 and at 0.9999999999999998."""
    return _same(_as_json(saved), _as_json(fresh))


def _as_json(value):
    """Tuples become lists, as they do in a recorded file."""
    return json.loads(json.dumps(value, allow_nan=False))


def _same(a, b) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, float):
        return math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=0)
    return a == b
