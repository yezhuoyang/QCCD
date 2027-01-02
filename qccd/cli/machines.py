"""Commands about a machine on its own: the list, one in detail, its listing, its reach."""

from __future__ import annotations

import json
from pathlib import Path

from ..arch import load
from ..author.machine_listing import architecture_listing
from ..cost import corrected_model, deck_model
from ..cost.hardware import hardware_report
from .common import ARCH_DIR, load_machine, model_of


def cmd_devices(args) -> int:
    print(f"{'device':22s} {'generator':11s} {'nodes':>6s} {'traps':>6s} {'junc':>5s} "
          f"{'corner':>6s} {'ions':>6s} {'DACs':>6s} {'electrodes':>10s}  wiring")
    print("-" * 104)
    for p in sorted(ARCH_DIR.glob("*.arch.json")):
        arch = load(p)
        s = arch.device.summary()
        hw = hardware_report(arch)
        print(f"{arch.name:22s} {s['generator']:11s} {s['n_nodes']:6d} {hw.n_traps:6d} "
              f"{s['n_junction_nodes']:5d} {s['n_corners']:6d} {hw.total_capacity:6d} "
              f"{hw.dacs:6d} {hw.electrodes:10d}  {hw.scheme}")
    print()
    print("DAC count is the headline: a broadcast scheme keeps it flat in array size,")
    print("a direct scheme pays one per electrode.  `show <machine>` for the breakdown.")
    return 0


def cmd_show(args) -> int:
    arch = load_machine(args.device)
    dev = arch.device
    s = dev.summary()
    hw = hardware_report(arch)
    print(f"{arch.name}")
    if arch.description:
        print(f"  {arch.description}")
    print()
    print(f"  generator        {s['generator']}{dict(s['params'])}")
    print(f"  nodes            {s['n_nodes']}  ({s['n_sites']} sites)")
    print(f"  segments         {s['n_segments']}")
    print(f"  loops            {s['n_loops']}  {list(dev.loops)}")
    print(f"  degree histogram {s['degree_histogram']}")
    print(f"  junctions (>=3)  {s['n_junction_nodes']}")
    print(f"  corners / bends  {s['n_corners']} / {s['n_bends']}")
    print(f"  ion capacity     {hw.total_capacity}")
    print()
    print("  hardware")
    for k in ("scheme", "electrodes", "switches", "dacs", "dacs_broadcast",
              "dacs_compensation"):
        print(f"    {k:20s} {getattr(hw, k)}")
    print(f"    {'dacs per trap':20s} {hw.dacs_per_trap:.4f}")
    for n in hw.notes:
        print(f"    - {n}")
    if hw.over_budget:
        print("    OVER BUDGET:", "; ".join(hw.over_budget))
    print()
    print("  primitive tables ", list(arch.primitives.tables()))
    print("  simd classes     ", list(arch.simd_classes))
    return 0


def cmd_arch(args) -> int:
    """Print the architecture as the Python program that rebuilds it."""
    arch = load_machine(args.device)
    model = model_of(args)
    listing = architecture_listing(
        arch, mode=args.mode, policy=None if args.no_policy
        else getattr(model, "policy", None), verify=args.verify,
        max_channel_lines=args.max_channels)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(listing.to_json(), indent=1, default=str),
                                   encoding="utf-8")
        print(f"wrote {args.json}")
        return 0
    if args.source:
        print(listing.source(), end="")
    else:
        print(listing.text(notes=not args.no_notes, numbers=args.numbers,
                           width=args.width))
    if args.verify:
        ok = listing.round_trip
        print(f"// round-trip {'verified' if ok else 'FAILED'}"
              + ("" if ok else ": " + "; ".join(listing.round_trip_diff[:4])))
        return 0 if ok else 1
    if args.at:
        rows = listing.lines_for(args.at)
        print(f"# {args.at} is declared or referenced at record(s) "
              + (", ".join(str(r) for r in rows) if rows else "(none)"))
    return 0


def cmd_reach(args) -> int:
    """What the machine can do, before anyone writes a programme for it."""
    from ..analysis import reach_report

    arch = load(ARCH_DIR / f"{args.device}.arch.json")
    model = deck_model() if args.model == "deck" else corrected_model()
    r = reach_report(arch, model, metric=args.metric)
    print(f"{arch.name}  [{r.model} model, distances in {r.metric}]")
    print(f"  {r.n_sites} traps   R7 gate budget {r.budget:g} quanta")
    if r.diameter_pair:
        print(f"  widest separation between gate-capable traps: {r.diameter:.3f} "
              f"({r.diameter_pair[0]} to {r.diameter_pair[1]})")
    worst = sorted(((v["cool"][0], k, v["cool"][1]) for k, v in r.nearest.items()),
                   reverse=True)[:6]
    print("  furthest from a cooler:")
    for d, site, via in worst:
        d_s = "unreachable" if d == float("inf") else f"{d:.3f}"
        print(f"    {site:<12} {d_s:>12}   nearest {via or '-'}")
    if r.stranded:
        print(f"  STRANDED ({len(r.stranded)}): {', '.join(r.stranded[:12])}"
              + (" ..." if len(r.stranded) > 12 else ""))
    for n in r.notes:
        print(f"  {n}")
    if args.json:
        import json as _json
        Path(args.json).write_text(_json.dumps(r.as_dict(), indent=1), encoding="utf-8")
        print(f"  wrote {args.json}")
    return 0


def add(sub) -> None:
    """Declare this module's commands."""
    p_devices = sub.add_parser("devices", help="list architectures with their resource cost")
    p_devices.set_defaults(run=cmd_devices)

    p_show = sub.add_parser("show", help="one machine in detail")
    p_show.add_argument("device")
    p_show.set_defaults(run=cmd_show)

    p_arch = sub.add_parser("arch", aliases=["source"],
                            help="the architecture as the program that rebuilds it")
    p_arch.add_argument("device")
    p_arch.add_argument("--mode", default="full",
                        choices=["auto", "full", "generator", "patch", "explicit"],
                        help="'full' is self-contained; 'auto' emits against a template")
    p_arch.add_argument("--source", action="store_true",
                        help="only the declarations, no annotations (Machine.read reads it back)")
    p_arch.add_argument("--no-notes", action="store_true")
    p_arch.add_argument("--numbers", action="store_true", help="number physical lines")
    p_arch.add_argument("--width", type=int, default=100,
                        help="column the derived annotations start at")
    p_arch.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_arch.add_argument("--table", default="qccdsim_jones")
    p_arch.add_argument("--no-policy", action="store_true",
                        help="do not resolve each curve to the point the model picks")
    p_arch.add_argument("--max-channels", type=int, default=24,
                        help="summarize a role with more distinct memberships than this")
    p_arch.add_argument("--verify", action="store_true",
                        help="exec the emitted Python and diff it against the original")
    p_arch.add_argument("--at", default=None, metavar="ID",
                        help="report which records declare or mention this object id")
    p_arch.add_argument("--json", default=None)
    p_arch.set_defaults(run=cmd_arch)

    p_reach = sub.add_parser("reach", help="what the machine can do, with no programme")
    p_reach.add_argument("device")
    p_reach.add_argument("--model", choices=["deck", "corrected"], default="corrected")
    p_reach.add_argument("--metric", choices=["quanta", "us", "cost"], default="quanta")
    p_reach.add_argument("--json", default=None)
    p_reach.set_defaults(run=cmd_reach)
