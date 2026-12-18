"""The cooling every compiler writes at the very start of a programme is taken out (every ion starts cooled:
the paper cools before a gate only above n-bar = 1, App. B, Fig. 3; the maintainer, 2026-12-17), unless it is
the programme's only cooling, which rule R7c wants (2026-12-18: the noise ladder's programmes compiled again on
a machine with no heat have no other)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "goals" / "goal3"))


def _prog(path: Path, cools_after: int) -> Path:
    ins = [{"type": "init", "id": 0, "ions": [0, 1]},
           {"type": "cool", "id": 1, "broadcast": True},
           {"type": "gate", "id": 2, "gate": "MS", "ions": [0, 1]}]
    ins += [{"type": "cool", "id": 3 + k, "broadcast": True} for k in range(cools_after)]
    path.write_text(json.dumps({"name": "t", "arch_spec": None, "instructions": ins, "metrics": {}, "meta": {},
                                "id_seq": 3 + cools_after}), encoding="utf-8")
    return path


def test_the_start_cool_goes_unless_it_is_the_only_one(tmp_path):
    import sweep
    from qccd.ir.tsir import TSIR
    many = _prog(tmp_path / "many.json", 2)
    assert sweep.drop_start_cool(many) == 1
    assert [i.type for i in TSIR.load(str(many)).instructions] == ["init", "gate", "cool", "cool"]
    alone = _prog(tmp_path / "alone.json", 0)
    before = alone.read_bytes()
    assert sweep.drop_start_cool(alone) == 0 and alone.read_bytes() == before
