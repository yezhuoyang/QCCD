"""The Distributed Computation pages compare a simulation run again with the recorded one: by value, so
that they build on every Python version, and exactly in everything that isn't a measured probability."""
from copy import deepcopy

import pytest

from qccd.distributed.same_replay import same_replay

RECORD = [dict(processFidelity=0.9999999999999991, branchProbability=0.003906250000000015, readouts=8,
               dataReadyNs=18650001, serviceTimesByBlock=[[[1, 750000], [2, 750000]]], flagged=False)]


def changed(**fields):
    other = deepcopy(RECORD)
    other[0].update(fields)
    return other


def test_the_last_digits_of_a_probability_may_differ():
    assert same_replay(RECORD, changed(processFidelity=0.9999999999999998, branchProbability=0.00390625))
    assert same_replay(2.0**-512, 2.0**-512 * (1 + 3e-13))


def test_a_replay_in_memory_matches_its_recorded_file():
    assert same_replay(RECORD, changed(serviceTimesByBlock=[[(1, 750000), (2, 750000)]]))


@pytest.mark.parametrize("fields", [
    dict(processFidelity=0.999999), dict(branchProbability=0.0078125), dict(readouts=7), dict(readouts=8.0),
    dict(dataReadyNs=18650002), dict(serviceTimesByBlock=[[[1, 750000]]]), dict(flagged=0), dict(extra=1),
])
def test_anything_else_that_differs_is_a_different_run(fields):
    assert not same_replay(RECORD, changed(**fields))


def test_a_small_probability_is_compared_by_its_own_size():
    assert not same_replay(2.0**-512, 2.0**-511)
    assert not same_replay(2.0**-512, 0.0)


def test_a_missing_run_or_field_is_noticed():
    shorter = deepcopy(RECORD)
    del shorter[0]["readouts"]
    assert not same_replay(RECORD, shorter)
    assert not same_replay(RECORD, [])
