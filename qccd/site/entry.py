"""The page of a board's entry, drawn from what the repository keeps of it: its row in the board's
`manifest.json`, its machine and its programme.

Nothing of a page is stored, so none can fall behind the Studio, the rules or the noise model.  What
a row claims and what its programme does are checked against each other as the page is drawn: a
programme that breaks other rules, takes another time or gives another error budget than its row
records is refused, and the website is not built.  So is a ranked one that breaks the order inside an
ion chain, which the row cannot record (`_chain_faults`).
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Mapping

from ..arch import load
from ..compile.decode import insert_decodes
from ..cost import corrected_model
from ..ir.source_map import build as source_map
from ..ir.tsir import TSIR
from ..qec import extract, stim_view
from ..qec import reproduce as repro
from ..qec.experiments import MemoryExperiment
from ..repo_paths import REPO as ROOT
from ..verify import verify
from ..viz.notes import publishable, study_notes
from ..viz.render import render_html
from ..releases import find_release
from .qec_cycle import studio_payload

__all__ = ["draw", "drawing"]

#: where an entry's page (board/<task>/<page>) finds what its stim view names
LINKS = {"noise": "../noise/", "evaluation": "../../evaluation/"}


def draw(task: Mapping, row: Mapping) -> str:
    """The page of one entry, as a page that stands alone."""
    arch = load(str(ROOT / row["arch"]))
    table = row.get("table") or "qccdsim_jones"         # the clock the board times its programmes by
    model, numbers = corrected_model(table), row["numbers"]
    source = stim = zip_link = None
    if row.get("prefix"):
        programme = TSIR.load(str(_file(row, ".cooled.tsir.json")))
        cert = json.loads(_file(row, ".qcert.json").read_text(encoding="utf-8"))
        # the decoder's calls are shown where a window of outcomes is complete: they move no ion and take no time
        shown = insert_decodes(programme)
        source = source_map(shown, cert, ROOT / (row.get("qasm") or row["prefix"] + ".qasm"))
        zip_link = repro.link(task["id"], row["key"])
        stim = _stim(task, row, programme, cert) if row.get("ler") else None
    else:
        shown = TSIR(name="not compiled", arch_spec=Path(row["arch"]).name)
    chains: list[str] = []
    report = verify(shown, arch, model, check_metrics=False, on_cycle=lambda step: chains.extend(_chain_faults(step)))
    failed = report.rules.summary()["failed"]
    if chains and not row["rules_failed"]:
        raise ValueError(f"{row['key']}: it is ranked, and its programme {chains[0]} ({len(chains)} such faults); "
                         f"make its chain order explicit (qccd.compile.chain_order) and measure it again")
    _holds(row, "the rules it breaks", sorted(failed), sorted(row["rules_failed"]))
    if row.get("prefix"):
        if table == "qccdsim_jones":
            _holds(row, "its running time in ms", round(report.result.total_us / 1000.0, 3), numbers["T_jones"])
        lede = (f"{row['claim']}  |  {len(shown)} instructions against {len(source['ops'])} circuit statements; rules "
                f"{'all pass' if not failed else 'FAILED ' + ' '.join(failed)}")
    else:
        lede = f"REFUSED: {row['refusal']}  |  {row['claim']}"
    with tempfile.TemporaryDirectory() as tmp:
        return render_html(publishable(arch), shown, report.result, model, Path(tmp) / "page.html",
                           kicker=row.get("kicker") or "BB CODESIGN", headline=row["title"], lede=lede, source=source,
                           template_stems="*", notes=study_notes(row, row["marks"], numbers, "index.html"),
                           reproduce=zip_link, stim=stim, cycle=studio_payload()).read_text(encoding="utf-8")


def _chain_faults(step) -> list[str]:
    """What one replayed step does that no ion chain allows (R42, R34): two core rules the rule language
    holds and `verify`, whose verdict a row records, does not."""
    if step.chain is None:
        return []
    out = [f"takes {ion} out of the inside of its chain (R42, instruction {step.instr.id})" for ion in step.chain.from_inside]
    if len(set(step.chain.patterns)) > 1:
        out.append(f"reaches several chain positions with one laser step (R34, instruction {step.instr.id})")
    return out


def _file(row: Mapping, suffix: str) -> Path:
    return ROOT / (row["prefix"] + suffix)


def _holds(row: Mapping, what: str, now, recorded) -> None:
    if now != recorded:
        raise ValueError(f"{row['key']}: {what}: {now} now, {recorded} in its board's manifest.json; "
                         f"measure the entry again")


def _stim(task: Mapping, row: Mapping, programme: TSIR, cert: Mapping) -> dict:
    """The stim circuit the entry's logical error rate was sampled from, written from its programme again."""
    release = find_release(task.get("release") or f"{task['id']}@{task.get('version', 1)}")
    graded = release.manifest["qec"]
    circuit = extract(programme, str(ROOT / row["arch"]), MemoryExperiment.from_spec(release.detectors(), release.circuit_text()),
                      noise=graded["noise"], cert=cert)
    for line, errors in row["budget"].items():
        now = circuit.budget.get(line) if line != "total" else sum(circuit.budget.values())
        if now is None or not math.isclose(now, errors, rel_tol=1e-9, abs_tol=1e-12):
            _holds(row, f"the error budget's {line!r}", now, errors)
    return stim_view.view(circuit, programme, name=row["key"], noise=graded["noise"], estimate=row["ler"],
                          sampling=graded.get("ler"), links=LINKS)


@contextmanager
def drawing(tasks) -> Iterator[dict[tuple[str, str], Future]]:
    """Every entry's page, {(board, key): the page to come}, drawn side by side.  The longest programmes
    are begun first: a ring of 288 ions takes minutes, most entries seconds."""
    todo = [({k: t.get(k) for k in ("id", "version", "release")}, r)
            for t in tasks for r in t["all_rows"] if r.get("status") == "ok" and r.get("page")]
    todo.sort(key=lambda x: -(x[1].get("instructions") or 0) * (x[1].get("sites") or 1))
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        try:
            yield {(t["id"], r["key"]): pool.submit(draw, t, r) for t, r in todo}
        except BaseException:           # one page refused: the others not begun are not waited for
            pool.shutdown(wait=False, cancel_futures=True)
            raise
