"""`qccd demo`: every machine with a program of its own, and one page that links them."""

from __future__ import annotations

from ..arch import load
from ..compile import CoolingPolicy, insert_cooling
from ..cost import corrected_model, deck_model
from ..cost.hardware import hardware_report
from ..verify import verify
from ..viz import render_html
from .common import ARCH_DIR, OUT, program_for


DEMO = [
    ("ring144_24v", "deck", "corrected", True,
     "the shipped 24-ancilla schedule under the corrected physics, with cooling"),
    ("ring144_24v", "deck", "deck", False,
     "the same schedule under the deck's own model -- reproduces 397184 / 8808"),
    ("cyclone_base", "rotate", "corrected", False,
     "base Cyclone: rigid rotation, no junction on the loop"),
    ("cyclone_base", "oddeven", "corrected", False,
     "the same realignment by odd-even sort, for contrast"),
    ("h2_racetrack", "rotate", "corrected", False,
     "Quantinuum H2: a linear trap with periodic boundary conditions"),
    ("ladder_2x72", "walk", "corrected", False,
     "the deck's rails-and-highways ladder (p.5): rungs are the computing region"),
    ("cyclone_dual_loop", "rotate", "corrected", False,
     "deck p.12: data loop still, ancilla loop rotating"),
    ("grid9x9", "walk", "corrected", False,
     "baseline grid QCCD: traps on the wires, X-junctions at the lattice points"),
    ("deck_unit_cell", "walk", "corrected", False,
     "the deck's own unit-cell array -- same geometry as grid9x9, broadcast wiring"),
    ("stationary_chain", "walk", "corrected", False,
     "one trap, no transport: the breakeven baseline"),
]


def cmd_demo(args) -> int:
    OUT.mkdir(exist_ok=True)
    # Filenames are content-derived, so renaming a device or a model orphans its page
    # next to the new one and the index would link one and not the other -- hence the
    # sweep. But it must only sweep WHAT THIS COMMAND OWNS: an unconditional glob also
    # deleted `out/studio.html`, so `qccd demo` silently threw away the design tool and
    # every later `studio` run looked like it was needed for some other reason.
    mine = {f"{d}__{k}__{m}.html" for d, k, m, _, _ in DEMO} | {"index.html"}
    for stale in OUT.glob("*.html"):
        if stale.name in mine or "__" in stale.name:
            stale.unlink()
    rows = []
    for device, kind, model_name, cool, blurb in DEMO:
        path = ARCH_DIR / f"{device}.arch.json"
        if not path.exists():
            print(f"  skip {device}: no {path.name}")
            continue
        arch = load(path)
        try:
            prog = program_for(arch, kind, "")
        except SystemExit as exc:
            print(f"  skip {device}/{kind}: {exc}")
            continue
        model = deck_model() if model_name == "deck" else corrected_model()
        note = ""
        if cool and model.models_heating:
            r = insert_cooling(prog, arch, model, policy=CoolingPolicy())
            prog, note = r.program, f"{r.n_cools} cools, {r.cooling_us / 1000:.0f} ms"
        # verify() rather than replay(): replay leaves Ledger.checked empty, so
        # summary()['passed'] came back [] and every page printed an empty Rules panel
        res = verify(prog, arch, model, check_metrics=False).result
        out = OUT / f"{device}__{kind}__{model_name}.html"
        # the shipped hand-written programmes (`program_for`): no circuit behind them
        render_html(arch, prog, res, model, out, source=None, max_frames=args.max_frames)
        rules = res.rules.summary()
        rows.append({
            "device": device, "program": prog.name, "model": model_name,
            "blurb": blurb, "file": out.name, "note": note,
            "nodes": arch.device.summary()["n_nodes"],
            "junctions": arch.device.summary()["n_junction_nodes"],
            "dacs": hardware_report(arch).dacs,
            "cost": res.total_cost, "steps": res.total_steps,
            "ms": res.total_us / 1000.0,
            "failed": rules["failed"],
        })
        print(f"  {device:20s} {kind:8s} {model_name:10s} -> {out.name}"
              + (f"   ({note})" if note else "")
              + (f"   RULES FAILED: {rules['failed']}" if rules["failed"] else ""))
    _write_index(rows)
    print()
    print(f"open {OUT / 'index.html'}")
    return 0


def _write_index(rows: list[dict]) -> None:
    cells = "".join(
        f"<a class='card' href='{r['file']}'><h3>{r['device']}</h3>"
        f"<p>{r['blurb']}</p>"
        f"<table>"
        f"<tr><td>program</td><td><code>{r['program']}</code></td></tr>"
        f"<tr><td>model</td><td>{r['model']}</td></tr>"
        f"<tr><td>nodes / junctions</td><td>{r['nodes']} / {r['junctions']}</td></tr>"
        f"<tr><td>DACs</td><td>{r['dacs']}</td></tr>"
        f"<tr><td>cost / steps</td><td>{r['cost']:,.0f} / {r['steps']:,}</td></tr>"
        f"<tr><td>runtime</td><td>{r['ms']:,.2f} ms</td></tr>"
        + (f"<tr><td>cooling</td><td>{r['note']}</td></tr>" if r["note"] else "")
        + (f"<tr><td>rules</td><td class='bad'>{' '.join(r['failed'])} failed</td></tr>"
           if r["failed"] else "<tr><td>rules</td><td class='ok'>all pass</td></tr>")
        + "</table></a>"
        for r in rows
    )
    (OUT / "index.html").write_text(
        f"""<!doctype html><html><head><meta charset="utf-8">
<title>QCCD design tool - demo</title><style>
body{{margin:0;background:#0f1420;color:#e6ecf7;
font:14px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:28px}}
h1{{margin:0 0 4px;font-size:24px}} .sub{{color:#8b9ab5;margin-bottom:22px;max-width:70ch}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}}
.card{{display:block;background:#161d2c;border:1px solid #2a3550;border-radius:10px;
padding:14px;text-decoration:none;color:inherit}}
.card:hover{{border-color:#5b7cfa}}
.card h3{{margin:0 0 4px;font-size:15px;color:#5b7cfa}}
.card p{{margin:0 0 10px;color:#8b9ab5;font-size:12.5px;min-height:34px}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
td{{padding:2px 0;border-bottom:1px solid #1e2739}}
td:last-child{{text-align:right;color:#8b9ab5;font-variant-numeric:tabular-nums}}
code{{background:#0b0f18;padding:1px 5px;border-radius:4px}}
.ok{{color:#3fb950!important}} .bad{{color:#ff6b6e!important}}
</style></head><body><main>
<h1>QCCD design tool</h1>
<div class="sub">One declarative machine description, one control IR, one verifier, one
renderer. Each card below is the same toolchain pointed at a different architecture &mdash;
nothing about the geometry is special-cased. Click one to step through its program with
per-ion heating, or run <code>python -m qccd machines</code> for the resource table.</div>
<div class="grid">{cells}</div></main></body></html>""",
        encoding="utf-8",
    )


def add(sub) -> None:
    """Declare this module's commands."""
    p_demo = sub.add_parser("demo", help="render every machine to out/index.html")
    p_demo.add_argument("--max-frames", type=int, default=20000)
    p_demo.set_defaults(run=cmd_demo)
