"""Goal 3's noise ladder on board/goal3/: the gap between the logical error rate a uniform noise model
predicts and the one the paper's full error model gives, factor by factor (goals/goal3/ladder.py,
`qccd.qec.noise_ladder`).

Three views of `goals/goal3/results/ladder/<code>.jsonl`, for every code side by side (one small panel
a code) or for one code at full size, with its cases and its table:

* the ladder: each family's case from the uniform model of a resource estimate to the full model, one
  factor switched on a step, the shuttling factors last and shaded, with uniform p = 1e-3 and 1e-4 as
  reference lines;
* leave one out: how much each factor multiplies the full model's rate, order-free;
* the shuttling speed (`results/ladder/speed/<code>.jsonl`): each case compiled again at each speed,
  under the full model and with free, cold transport, and its time per round.

The section is part of the Goal 3 page's script (`SCRIPT` in goal3.py inlines `JS` and calls
`ladder(c)` when a code is drawn), so it uses the page's own chart helpers and tooltip.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["data", "case_file", "sets_file", "has_sets", "write_files", "SECTION", "JS", "CSS"]

GOAL = Path(__file__).resolve().parents[2] / "goals" / "goal3"
RESULTS = GOAL / "results" / "ladder"


def _rows(f: Path) -> list[dict]:
    if not f.exists():
        return []
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            out.append(json.loads(ln))
    return out


def _rate(r: dict) -> list:
    """[per round, 95% low, 95% high, failing shots, shots, ms per round, coolings, mean n-bar a two-ion
    gate meets] (None where a step has no such number: the logical circuit's)."""
    ler = r.get("ler") or {}
    t = r.get("T_round_ms")
    nb = r.get("nbar_mean_at_ms")
    return [ler.get("per_round"), ler.get("per_round_lo"), ler.get("per_round_hi"), ler.get("errors"),
            ler.get("shots"), round(t, 4) if isinstance(t, (int, float)) else None,
            r.get("cools", r.get("n_cool")), round(nb, 6) if isinstance(nb, (int, float)) else None]


def data(code: str, fams: list[str]) -> dict | None:
    """The code's ladder for the page, or None when it has not been run."""
    from ..qec import noise_ladder as L
    every = _rows(RESULTS / f"{code}.jsonl")
    rows = [r for r in every if r.get("status") == "ok"]
    if not rows:
        return None
    # a step that could not be compiled (a recompiled counterfactual that breaks its family's rules): why
    failed = {(r["family"], r["point"], r["gate_set"], r["step"]): r.get("why", "") for r in every
              if r.get("status") == "compile_failed"}
    steps = L.steps() + L.leave_one_out() + L.recompiles()
    full = [s.key for s in steps if s.kind == "ladder"][-1]
    by: dict = {}
    for r in rows:                                     # the last row of a (case, step) wins
        by.setdefault(r["family"], {}).setdefault((r["point"], r["gate_set"]), {})[r["step"]] = r
    out_f: dict = {}
    for fam in fams:
        # one case a family: its fastest MS case whose whole ladder is sampled (every case is in case_file)
        cases = {k: v for k, v in (by.get(fam) or {}).items() if k[1] == "ms" and full in v}
        if not cases:
            continue
        (point, gs), mine = min(cases.items(), key=lambda kv: (next(iter(kv[1].values())).get("T_round_ms_final")
                                                               or float("inf"), kv[0][0]))
        any_row = next(iter(mine.values()))
        out_f[fam] = {"n": point, "gs": gs, "T": any_row.get("T_round_ms_final"),
                      "r": {k: _rate(r) for k, r in mine.items()},
                      "x": {k[3]: w.split(": ", 1)[-1] for k, w in failed.items() if k[:3] == (fam, point, gs)}}
    if not out_f:
        return None
    out = {"steps": [{"k": s.key, "lab": s.label, "tr": s.track, "ref": s.reference, "kind": s.kind,
                      "on": list(s.on)} for s in steps],
           "factors": [{"k": f.key, "lab": f.label, "about": f.about, "tr": f.transport} for f in L.FACTORS],
           "fams": out_f, "rounds": next(iter(rows))["rounds"],
           "decoder": (next(iter(rows)).get("ladder_budget") or {}).get("decoder", "")}
    sp = _speed(code, fams)
    if sp:
        out["speed"] = sp
    return out


def sampled(code: str) -> bool:
    """Whether any step of the code's ladder was sampled here (a code compiled only, for the campaign to sample, has none)."""
    return any(r.get("status") == "ok" for r in _rows(RESULTS / f"{code}.jsonl"))


def case_file(code: str) -> dict | None:
    """Every case of the code's ladder, both gate sets, for the page to fetch when a reader asks
    (board/goal3/ladder/<code>.json): `cases["<point>|<gate set>"] = {f, T, r: {step: rate}, x}`, and
    `sp["<point>|<gate set>"]`, the shuttling speed's rows where that case was compiled at every speed."""
    every = _rows(RESULTS / f"{code}.jsonl")
    if not any(r.get("status") == "ok" for r in every):
        return None
    cases: dict = {}
    for r in every:
        k = f"{r['point']}|{r.get('gate_set') or 'ms'}"
        c = cases.setdefault(k, {"f": r["family"], "T": r.get("T_round_ms_final"), "r": {}, "x": {}})
        if r.get("status") == "ok":
            c["r"][r["step"]] = _rate(r)
            c["x"].pop(r["step"], None)
        elif r.get("status") == "compile_failed":
            c["x"][r["step"]] = (r.get("why") or "").split(": ", 1)[-1][:200]
    sp: dict = {}
    srows = [r for r in _rows(RESULTS / "speed" / f"{code}.jsonl") if r.get("status") == "ok"]
    vs = sorted({float(r["speed_m_s"]) for r in srows})
    for r in srows:
        k = f"{r['point']}|{r.get('gate_set') or 'ms'}"
        e = sp.setdefault(k, {"full": [None] * len(vs), "free": [None] * len(vs)})
        e["full" if r["step"] == "full" else "free"][vs.index(float(r["speed_m_s"]))] = _rate(r)
    rounds = next((r["rounds"] for r in every if r.get("rounds")), None)
    return {"code": code, "rounds": rounds, "cases": cases,
            **({"speed": {"v": [int(v) if v.is_integer() else v for v in vs], "cases": sp}} if sp else {})}


def _sets(code: str) -> list[dict]:
    """Every set of factors of the code's cases (ladder.py sets): a line per (case, gate set).  None until
    every case of the code's ladder has its line: a code whose sets are still being run is not shown in part."""
    rows = _rows(RESULTS / "sets" / f"{code}.jsonl")
    have = {(r["point"], r.get("gate_set") or "ms") for r in rows}
    want = {(r["point"], r.get("gate_set") or "ms") for r in _rows(RESULTS / f"{code}.jsonl")}
    return rows if want <= have else []


def has_sets(code: str) -> bool:
    """Whether every set of factors has its own run for (some case of) this code."""
    return bool(_sets(code))


def sets_file(code: str) -> dict | None:
    """Every set of factors of the code's cases, for the page to fetch when a reader ticks a set that is not
    one of the ladder's (board/goal3/ladder/sets/<code>.json): `cases["<point>|<gate set>"] = {f, T, c, s}`,
    where `c` is the case's distinct circuits, each [the start of its SHA-256, failing shots, shots], and
    `s[i]` is the circuit of set i (bit j of i: `free[j]` on).  A rate is its circuit's own run: the page
    turns the two counts into a rate per round and Wilson's interval, as everywhere."""
    rows = _sets(code)
    if not rows:
        return None
    cases = {}
    for r in rows:
        if len(r["set"]) != 1 << len(r["free"]):
            raise ValueError(f"{code}/{r['point']} {r['gate_set']}: {len(r['set'])} sets, not every one")
        cases[f"{r['point']}|{r.get('gate_set') or 'ms'}"] = {
            "f": r["family"], "T": r.get("T_round_ms_final"),
            "c": [[c[0][:12], c[1], c[2]] for c in r["circuits"]], "s": r["set"]}
    r0 = rows[0]
    return {"code": code, "rounds": r0["rounds"], "free": r0["free"], "noise": r0.get("noise"),
            "errors": (r0.get("budget") or {}).get("max_errors"), "decoder": r0.get("decoder"), "cases": cases}


#: the ladder campaign's index (ladder_campaign.py build): (code, point, gate set, step) -> its case
CAMPAIGN_INDEX = RESULTS / "campaign" / "index.json"


def write_files(dst: Path, codes: list[str]) -> list[str]:
    """board/goal3/ladder/: every code's case file, its every-set file where every set was run, and the
    ladder campaign's index when there is one.
    Returns the paths written, relative to `dst`."""
    out = []
    d = Path(dst) / "ladder"
    for code in codes:
        cf = case_file(code)
        if cf is None:
            continue
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{code}.json").write_text(json.dumps(cf, separators=(",", ":")), encoding="utf-8")
        out.append(f"ladder/{code}.json")
    for code in codes:
        sf = sets_file(code)
        if sf is None:
            continue
        (d / "sets").mkdir(parents=True, exist_ok=True)
        (d / "sets" / f"{code}.json").write_text(json.dumps(sf, separators=(",", ":")), encoding="utf-8")
        out.append(f"ladder/sets/{code}.json")
    if CAMPAIGN_INDEX.exists():
        d.mkdir(parents=True, exist_ok=True)
        (d / "campaign.json").write_text(CAMPAIGN_INDEX.read_text(encoding="utf-8"), encoding="utf-8")
        out.append("ladder/campaign.json")
    return out


#: the noise panel's groups of check boxes, in the ladder's order: a factor's group, by its key
FACTOR_GROUPS = (("gate", "Gates and readout"), ("idle", "Idling"), ("time", "Shuttling: time"),
                 ("heat", "Shuttling: heat"))


def _group(f) -> str:
    if f.transport:
        return "heat" if f.key.endswith("_heat") else "time"
    return "idle" if f.key in ("idle_dephasing", "idle_leakage", "background_heat") else "gate"


def menu() -> dict:
    """The noise panel (goal3.py): every factor of the paper's error model as a check box, and the
    models that were sampled, each by the set of factors it has on.

    `factors` are the boxes, in the ladder's order, each in one of `groups`; `models` are the ladder's
    sets on the compiled program (`full`, then the ladder's steps and the full model without one
    factor), sampled for every code; any other set of ticked boxes has rates where every set was run
    (`sets_file`: `free` is its factors, bit by bit) and none elsewhere; `always` are the factors every
    set has on, whose boxes cannot be cleared;
    `uniform` and `recompile` are the models that are not a set of factors: the logical circuit's,
    and the cases compiled again."""
    from ..qec import noise_ladder as L
    lad = [s for s in L.steps() if s.kind == "ladder" and s.track == "program"]
    models = [{"k": "full", "lab": "The full model: every factor (qccd-noise@6, the graded model)",
               "on": list(lad[-1].on)}]
    by = {frozenset(lad[-1].on): models[0]}
    name = {f.key: f.label for f in L.FACTORS}
    for s in lad[:-1]:
        lab = s.label if s.key == "program" else f"The noise ladder up to {name[s.on[-1]].lower()}"
        by[frozenset(s.on)] = m = {"k": s.key, "lab": lab, "on": list(s.on)}
        models.append(m)
    for s in L.leave_one_out():
        # the full model without its last factor, or without all of shuttling, is also a step of the ladder:
        # one model, sampled under the ladder's key, named for what it leaves out
        if frozenset(s.on) in by:
            by[frozenset(s.on)]["lab"] = s.label
        else:
            by[frozenset(s.on)] = m = {"k": s.key, "lab": s.label, "on": list(s.on)}
            models.append(m)
    return {"groups": [list(g) for g in FACTOR_GROUPS], "always": list(L.ALWAYS_ON), "free": list(L.FREE),
            "factors": [{"k": f.key, "lab": f.label, "about": f.about, "g": _group(f)} for f in L.FACTORS],
            "models": models,
            "uniform": [[s.key, s.label] for s in L.steps() if s.track != "program"],
            "recompile": [[s.key, s.label] for s in L.recompiles()]}


def levels() -> list[dict]:
    """The noise experiments as a hierarchy, coarse to fine (the user, 2026-12-12: "Hierarchical analysis
    of what each part of noise model affect each architecture"): the joint-contribution page (goal3_tasks.py)
    lists the ladder campaign's cases level by level, and fills the levels in this order.

        1  the uniform baselines: the logical circuit under a resource estimate's model
        2  the model part by part: the compiled program with whole groups of factors on (`FACTOR_GROUPS`),
           one group more at each step, and the full model with free, cold transport
        3  factor by factor: every other cumulative step, and the full model less one factor
        4  compiled again: the counterfactuals a fixed program cannot show

    Each level is {n, title, about, steps}: `steps` are the ladder's step keys, each on one level.  A case
    of the campaign stands for every step that comes to its circuit, so its level is its lowest step's."""
    from ..qec import noise_ladder as L
    cum = [s for s in L.steps() if s.track == "program"]
    uniform = [s.key for s in L.steps() if s.track != "program"]
    by_key = {f.key: f for f in L.FACTORS}
    group = [_group(by_key[s.on[-1]]) for s in cum]
    # the first program step, then the last step of each group: the model with that whole part on
    parts = [cum[0].key] + [s.key for i, s in enumerate(cum)
                            if i and (i + 1 == len(cum) or group[i + 1] != group[i])] + ["-transport"]
    parts = list(dict.fromkeys(parts))
    fine = [s.key for s in cum if s.key not in parts] + [s.key for s in L.leave_one_out() if s.key not in parts]
    names = ", then ".join(lab.lower().replace(": ", "'s ") for _, lab in FACTOR_GROUPS)
    return [
        {"n": 1, "title": "Uniform baselines", "steps": uniform,
         "about": "Each code's logical circuit under the model a resource estimate takes: one probability on "
                  "every location, and each operation's own table probability. The reference every architecture "
                  "is compared with."},
        {"n": 2, "title": "The model, part by part", "steps": parts,
         "about": f"Each architecture point's compiled program with whole parts of the noise model on, one part "
                  f"more at each step: {names}. What each part costs each architecture. With all of shuttling's "
                  f"time on, the circuit is the full model's own, which Experiment 1 samples."},
        {"n": 3, "title": "Factor by factor", "steps": fine,
         "about": "Inside each part: every single factor added in turn, and the full model less one factor at a "
                  "time. Which factor of a part does the damage."},
        {"n": 4, "title": "Compiled again", "steps": [s.key for s in L.recompiles()],
         "about": "What a fixed program cannot show: each case compiled again on a machine whose transport leaves "
                  "no heat, and on one with no heat at all."},
    ]


def campaign_id() -> str | None:
    """The ladder campaign the page reads, when one was built (its index names it)."""
    if not CAMPAIGN_INDEX.exists():
        return None
    return json.loads(CAMPAIGN_INDEX.read_text(encoding="utf-8")).get("campaign")


def _speed(code: str, fams: list[str]) -> dict | None:
    rows = [r for r in _rows(RESULTS / "speed" / f"{code}.jsonl") if r.get("status") == "ok"]
    if not rows:
        return None
    vs = sorted({float(r["speed_m_s"]) for r in rows})
    by: dict = {}
    for r in rows:
        by.setdefault(r["family"], {}).setdefault(r["point"], {})[(float(r["speed_m_s"]), r["step"])] = r
    out = {}
    for fam in fams:
        if fam not in by:
            continue
        point, mine = max(by[fam].items(), key=lambda kv: len(kv[1]))
        out[fam] = {"n": point,
                    "full": [_rate(mine[(v, "full")]) if (v, "full") in mine else None for v in vs],
                    "free": [_rate(mine[(v, "-transport")]) if (v, "-transport") in mine else None for v in vs]}
    return {"v": [int(v) if v.is_integer() else v for v in vs], "fams": out} if out else None


CSS = """
.g3 .g3l-head{font:15px/1.55 var(--sans);color:var(--ink);margin:6px 0 8px}
.g3 .g3l-head b{font-weight:600}
.g3-panel .band{fill:#f3efe4}
.g3-panel text.band-l{fill:#7a6a3d;font-weight:600;font-size:11px}
.g3-panel .refl{stroke:#8f8e88;stroke-width:1.5;stroke-dasharray:5 4}
.g3-panel text.refl-l{fill:var(--ink2);font-size:11px}
.g3-panel .one{stroke:#8f8e88;stroke-width:1}
.g3-panel .dash{stroke-dasharray:6 4}
.g3 td.g3l-step{min-width:220px}
.g3 td.g3l-tr{background:#faf7ef}
.g3 tr.g3l-sec td{font-weight:600;color:var(--head);background:var(--paper);border-bottom:1px solid var(--line)}
.g3 .g3l-x{color:var(--ink2);font-size:12px}
.g3 .g3l-pickrow{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;align-items:center}
.g3 .g3l-pickrow[hidden]{display:none}
.g3 .g3l-pickrow .lab{font:700 10.5px/1 var(--sans);letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);min-width:38px}
.g3 .g3l-pickrow button{font:600 13px/1 var(--sans);padding:7px 11px;border:1px solid var(--line);border-radius:999px;
 background:var(--paper);color:var(--ink2);cursor:pointer}
.g3 .g3l-pickrow button.nodata{border-style:dashed}
.g3 .g3l-pickrow button[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.g3 .g3l-pickrow button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3-panels.g3l-multi{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
@media (max-width:760px){.g3-panels.g3l-multi{grid-template-columns:1fr}}
.g3 ol.g3l-steps{columns:3;column-gap:16px;margin:4px 0 8px;padding:0;list-style:none;font:12.5px/1.65 var(--sans);color:var(--ink)}
@media (max-width:760px){.g3 ol.g3l-steps{columns:2}}
.g3 ol.g3l-steps li{break-inside:avoid;padding:0 5px;border-radius:3px}
.g3 ol.g3l-steps li.tr{background:#f3efe4}
.g3 ol.g3l-steps li b{display:inline-block;min-width:22px;font-weight:600;color:var(--ink2)}
.g3-panel h3 button.g3l-open{float:right;font:600 12px/1.3 var(--sans);border:0;background:none;color:var(--accent);cursor:pointer;padding:0 2px}
.g3-panel h3 button.g3l-open:hover{text-decoration:underline}
.g3-panel.g3l-empty p{margin:26px 14px 30px;font:13px/1.5 var(--sans);color:var(--ink2)}
.g3 .g3l-none{color:var(--ink2)}
.g3 .g3l-pick{margin:4px 0 8px;font:13.5px/1.5 var(--sans)}
.g3 .g3l-pick select{font:inherit;max-width:100%}
.g3 #g3-lad-case-note{color:var(--ink2);margin-left:6px}
.g3 table.g3l-sum td.n{white-space:nowrap}
"""


SECTION = (
    '<section id="g3-ladbox" hidden>'
    '<h2 id="gap" data-n="2">What a uniform noise model misses</h2>'
    '<p class="g3-ref">__GAP_REF__</p>'
    '<p class="g3-lead">Resource estimates put one probability p on every operation. Here each family&rsquo;s '
    "fastest machine goes from that uniform model to the paper&rsquo;s full error model, one factor at a time. "
    "The shaded steps are what shuttling costs.</p>"
    '<h3 id="gap-size">The size of the gap, every code</h3>'
    '<div id="g3-lad-sum"></div>'
    '<div class="g3-panels" id="g3-lad-bars"></div>'
    '<h3 id="gap-origin">Where the gap comes from: time, not heat</h3>'
    '<div class="g3-panels" id="g3-lad-heat"></div>'
    '<div class="g3-panels" id="g3-lad-stacks"></div>'
    '<h3 id="gap-code">Every code, step by step</h3>'
    '<p class="g3-lead">Every code&rsquo;s ladder, side by side. Pick a code for its cases, its table '
    "and its charts at full size.</p>"
    '<div class="g3l-pickrow" id="g3-lad-codes" role="group" aria-label="Code"></div>'
    '<div class="g3l-pickrow" id="g3-lad-plots" role="group" aria-label="Plot"></div>'
    '<div id="g3-lad-all"><div id="g3-lad-all-key"></div><div class="g3-panels g3l-multi" id="g3-lad-multi"></div>'
    '<p class="g3r-why" id="g3-lad-all-note"></p></div>'
    '<p class="g3l-none" id="g3-lad-none" hidden></p>'
    '<div id="g3-lad-code">'
    '<p class="g3l-pick"><label>Case: <select id="g3-lad-case" data-hint="goal3:ladcase"></select></label> '
    '<span id="g3-lad-case-note"></span></p>'
    '<p class="g3l-head" id="g3-lad-head"></p>'
    '<div class="g3-panels" id="g3-lad"></div><div class="g3-key" id="g3-lad-key"></div>'
    '<details><summary>Every step as a table</summary><div id="g3-lad-table"></div></details>'
    '<div id="g3-lad-speedbox" hidden><div class="g3-panels" id="g3-lad-speed"></div>'
    '<div class="g3-key" id="g3-lad-speed-key"></div></div></div>'
    "<details><summary>How the ladder is built</summary>"
    "<p><b>The logical circuit (the first steps).</b> The code&rsquo;s own CNOT circuit, each operation scheduled "
    "as soon as its qubits are free. Under the uniform model every gate, readout, reset and idle qubit in a layer "
    "takes probability p: DEPOLARIZE1 or DEPOLARIZE2 after a gate, a flip on a readout or after a reset, and "
    "DEPOLARIZE1 on every idle qubit. The steps are the uniform model at p = 10<sup>&minus;3</sup> and "
    "10<sup>&minus;4</sup> (the dashed lines), at the Helios two-qubit gate&rsquo;s p = 6.74 &times; "
    "10<sup>&minus;4</sup>, and then each operation at its own probability from the paper&rsquo;s table, with no "
    "idle noise.</p>"
    "<p><b>The compiled program (every later step).</b> The program each case compiled to in the final run, on "
    "its machine. Its circuit at the last step is the campaign&rsquo;s circuit, byte for byte. The first program "
    "step charges only the native gates, preparation and readout, with transport that takes no time and leaves "
    "no heat. Each later step switches one factor on. The noise channels (gate leakage, crosstalk, idle "
    "dephasing and idle leakage) are switched in the noise text. Time and heat are switched on the priced "
    "machine: rails at 4 m/s, split and merge, in-chain swap, cooling, junction heat, and the background&rsquo;s "
    "29 quanta a second. A linear shuttle has no heat row of its own: in the paper&rsquo;s table its "
    "&kappa;<sub>lin</sub>d = &Gamma;<sub>bg</sub>d/v is background heating over the shuttle&rsquo;s time. So it "
    "comes with &ldquo;shuttle time&rdquo; once background heating is on.</p>"
    "<p><b>Why the heat steps change nothing.</b> The compiler cools before any two-ion gate whose ions exceed "
    "n&#772; = 1, the paper&rsquo;s policy (its Fig. 3). A split and a merge alone leave 2 quanta, so nearly every "
    "gate after a transport is cooled first, and the heat a gate meets is about 10<sup>&minus;3</sup> quanta. "
    "On the fixed program, heat therefore costs nothing at the gate. Its whole cost is the coolings, 3 ms each, "
    "shown as the &ldquo;cooling time&rdquo; step.</p>"
    "<p><b>Compiled again.</b> Two more cases are compiled again: one on a machine whose transport leaves no "
    "heat, one with no heat at all. The cooling pass then drops the coolings it no longer needs. Each is judged "
    "by the full model on its own machine. Cold transport need not help. With the background&rsquo;s heat still "
    "on, the compiler cools only when a gate&rsquo;s ions near n&#772; = 1. Such a gate pays up to 9.5 &times; "
    "10<sup>&minus;4</sup> more (Eq. 2), more than the cooled gate&rsquo;s own error. The frequent coolings that "
    "transport heat forces keep the gates cold. Helios cools after every move by its own rule (HS7, a pair "
    "cooled since it last moved), whatever the heat, so its programs compiled this way break that rule and are "
    "not sampled.</p>"
    "<p><b>Order.</b> A factor&rsquo;s step depends on what is already on. The leave-one-out chart is the view "
    "that does not depend on order: the full model&rsquo;s rate divided by its rate without one factor.</p>"
    "<p><b>What is held fixed.</b> The program is fixed, including the coolings it compiled with. The speed "
    "charts are the exception: there each case is compiled again at each speed, because the cooling pass reads "
    "the heat. Leakage is folded into depolarizing noise, as the graded model folds it (App. B). The "
    "table&rsquo;s leakage with repump, skipped gates and random readout would need a leakage simulator, and "
    "is not in this ladder.</p>"
    "<p><b>Sampling.</b> Each step is sampled with the release&rsquo;s decoder and seed, until 1000 shots fail "
    "or the shot budget runs out. A circuit still short of 1000 was sampled again in more batches with fresh seeds, "
    "once per distinct circuit, and the batches pooled: by up to 3 &times; 10<sup>9</sup> shots, so the uniform "
    "p = 10<sup>&minus;4</sup> estimate at d = 7 rests on 124 failing shots and every other step on at least 1000. "
    "A step with no failing shot is drawn hollow, at its 95% upper bound; a uniform rate with under 20 failing "
    "shots enters a gap by its upper bound, as a lower bound on the gap (&ge;).</p>"
    "</details></section>"
)


JS = r"""
  // ---- the noise ladder (qccd/site/goal3_ladder.py): uniform model -> the paper's full model
  var LAD_TR = '#f3efe4';
  function ladRate(r){ return r ? (r[3] > 0 ? r[0] : r[2]) : null; }          // no failing shot: the 95% upper bound
  function ladTxt(r){ if (!r) return 'not run'; return (r[3] > 0 ? '' : '< ') + sci(r[3] > 0 ? r[0] : r[2]); }
  function ladX(a, b){ var x = ladRate(a), y = ladRate(b); if (!(x > 0) || !(y > 0)) return '';
    var v = x / y; return v >= 1 ? '×' + (v >= 10 ? v.toFixed(0) : v.toFixed(2)) : '÷' + (1 / v >= 10 ? (1 / v).toFixed(0) : (1 / v).toFixed(2)); }
  // a log-y chart over categories or a log x; series: {name, col, vals: [rate rows or numbers], dash, raw}
  function ladChart(host, o){
    var W = o.W || 760, Hh = o.H || 330, L = o.L || (o.xrot ? 104 : 62), R = o.R || 120, T = 14, B = o.B || 44;
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, o.title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': o.title}); box.appendChild(svg);
    var val = function(v){ return o.raw ? v : ladRate(v); };
    var vals = []; o.series.forEach(function(s){ s.vals.forEach(function(v){ var u = val(v); if (u > 0) vals.push(u); }); });
    (o.refs || []).forEach(function(r){ vals.push(r.v); });
    if (!vals.length) { svg.appendChild(E('text', {x: W / 2, y: Hh / 2, 'text-anchor': 'middle'}, 'No run yet.')); return box; }
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals));
    var pad = Math.max(0.1, (hi - lo) * 0.08); lo -= pad; hi += pad;
    var n = o.xs.length, xlog = !!o.xlog, xlo = xlog ? Math.log10(o.xs[0]) : 0, xhi = xlog ? Math.log10(o.xs[n - 1]) : n - 1;
    function x(j){ var u = xlog ? Math.log10(o.xs[j]) : j; return L + (W - L - R) * (xhi > xlo ? (u - xlo) / (xhi - xlo) : 0.5); }
    function y(v){ return T + (Hh - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    if (o.band) {                                        // the shuttling steps
      var x0 = x(o.band[0]) - (x(1) - x(0)) / 2, x1 = Math.min(W - R, x(o.band[1]) + (x(1) - x(0)) / 2);
      svg.appendChild(E('rect', {x: x0, y: T, width: x1 - x0, height: Hh - T - B, 'class': 'band'}));
      svg.appendChild(E('text', {x: (x0 + x1) / 2, y: Hh - B - 6, 'text-anchor': 'middle', 'class': 'band-l'}, o.bandLabel));
    }
    var subs = hi - lo < 0.6 ? [1, 1.2, 1.5, 2, 3, 5, 7] : hi - lo < 2.2 ? [1, 2, 5] : [1];
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) subs.forEach(function(m){
      var v = m * Math.pow(10, d), lv = Math.log10(v); if (lv < lo || lv > hi) return;
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
      svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'},
        o.fmt ? o.fmt(v) : (m === 1 ? '' : m + '×') + '10' + sup(d)));
    });
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - B, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')',
      'text-anchor': 'middle'}, o.ylab));
    o.xs.forEach(function(v, j){
      if (o.xrot) svg.appendChild(E('text', {x: x(j), y: Hh - B + 12, 'text-anchor': 'end',
        transform: 'rotate(-38 ' + x(j) + ' ' + (Hh - B + 12) + ')'}, o.xlab[j]));
      else svg.appendChild(E('text', {x: x(j), y: Hh - B + 15, 'text-anchor': 'middle'}, String(o.xlab ? o.xlab[j] : v)));
    });
    if (o.xtitle) svg.appendChild(E('text', {x: L + (W - L - R) / 2, y: Hh - B + 33, 'text-anchor': 'middle'}, o.xtitle));
    (o.refs || []).forEach(function(r){
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(r.v), y2: y(r.v), 'class': 'refl'}));
      svg.appendChild(o.refRight ? E('text', {x: W - R + 6, y: y(r.v) + 3.5, 'class': 'refl-l'}, r.label)
                                 : E('text', {x: L + 6, y: y(r.v) - 4, 'class': 'refl-l'}, r.label));
    });
    var hair = E('line', {x1: 0, x2: 0, y1: T, y2: Hh - B, 'class': 'xh'}); svg.appendChild(hair);
    var ends = [], named = o.series.filter(function(s){ return s.name; }).length;
    o.series.forEach(function(s, si){
      var ps = [], dx = o.dots ? (si - (o.series.length - 1) / 2) * Math.min(7, (x(1) - x(0)) * 0.7 / o.series.length) : 0;
      s.vals.forEach(function(v, j){ var u = val(v); if (u > 0) ps.push([x(j) + dx, y(u), o.raw || v[3] > 0]); });
      if (ps.length > 1 && !o.dots) svg.appendChild(E('path', {d: 'M' + ps.map(function(p){ return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join('L'),
        'class': 'ln' + (s.dash ? ' dash' : ''), stroke: s.col}));
      ps.forEach(function(p){ svg.appendChild(p[2]
        ? E('circle', {cx: p[0], cy: p[1], r: 4.5, fill: s.col, 'class': 'mk'})
        : E('circle', {cx: p[0], cy: p[1], r: 4, fill: '#fff', stroke: s.col, 'stroke-width': 2})); });
      if (o.endLabels && s.name && ps.length) ends.push({x: ps[ps.length - 1][0] + 9, y: ps[ps.length - 1][1] + 4, t: s.name});
    });
    // the series' names at their ends, pushed apart so none overlaps another
    ends.sort(function(a, b){ return a.y - b.y; });
    for (var k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 13) ends[k].y = ends[k - 1].y + 13;
    var over = ends.length ? ends[ends.length - 1].y - (Hh - B + 4) : 0;
    if (over > 0) ends.forEach(function(e){ e.y -= over; });
    ends.forEach(function(e){ svg.appendChild(E('text', {x: e.x, y: e.y, 'class': 'fam'}, e.t)); });
    var hit = E('rect', {x: L, y: T, width: W - L - R, height: Hh - T - B, fill: 'transparent'}); svg.appendChild(hit);
    hit.addEventListener('pointermove', function(ev){
      var b = svg.getBoundingClientRect(), px = (ev.clientX - b.left) * W / b.width, j = 0;
      for (var k = 0; k < n; k++) if (Math.abs(x(k) - px) < Math.abs(x(j) - px)) j = k;
      hair.setAttribute('x1', x(j)); hair.setAttribute('x2', x(j)); hair.style.display = 'block';
      tip.textContent = ''; o.tip(j); tip.style.display = 'block'; move(ev);
    });
    hit.addEventListener('pointerleave', function(){ hair.style.display = 'none'; hide(); });
    return box;
  }

  // ---- the gap factor as bars: full model / uniform estimate, every code (grouped), and where it comes from (stacked)
  //: the groups a gap is split into: [label, colour, the ladder step it ends at]; each begins where the last ended,
  //: the first at uniform p = 1e-4, so the bar's whole length is the gap factor against that estimate
  var GAP_GROUPS = [
    ['Table probabilities vs uniform 10⁻⁴', '#8f8e88', 'circuit_helios'],
    ['Native gate set', '#257de0', 'program'],
    ['Gate leakage', '#f47230', '+gate_leakage'],
    ['Readout and reset crosstalk', '#00b894', '+crosstalk'],
    ['Idle dephasing and leakage', '#f2a600', '+idle_leakage'],
    ['Background heating', '#ee7fac', '+background_heat'],
    ['Shuttling time (rails, split / merge, swaps)', '#008a17', '+swap_time'],
    ['Cooling the shuttling heat forces', '#6a4ce2', '+swap_heat']];
  var GAP_INK = {'#8f8e88': '#fff', '#257de0': '#fff', '#008a17': '#fff', '#6a4ce2': '#fff'};
  function gapFmt(v){ if (!(v > 0)) return '–'; return v >= 100 ? '×' + Number(v.toPrecision(2)).toLocaleString('en-US')
    : v >= 1 ? '×' + (v >= 10 ? v.toFixed(0) : v.toFixed(1)) : '÷' + (1 / v >= 10 ? (1 / v).toFixed(0) : (1 / v).toFixed(1)); }
  function gapShort(v){ return v >= 1000 ? Number((v / 1000).toPrecision(2)) + 'k' : gapFmt(v).replace('×', ''); }
  function gapFirm(r){ return r && r[3] >= 20 ? r[0] : r ? r[2] : null; }   // under 20 failing shots: the 95% upper bound
  function gapLower(r){ return !!r && r[3] < 20; }
  function ladCodes(){ return D.codes.filter(function(c){ return c.ladder; }); }
  function ladFull(Lr){ var fk = Lr.steps.filter(function(s){ return s.kind === 'ladder' && !s.ref; }); return fk[fk.length - 1].k; }
  function gapRange(xs){                     // [{v, atl}] -> "×a to ×b", a lower bound marked ≥
    xs = xs.filter(function(x){ return x && x.v > 0 && isFinite(x.v); }); if (!xs.length) return '–';
    xs.sort(function(p, q){ return p.v - q.v; });
    var lo = xs[0], hi = xs[xs.length - 1], f = function(x){ return (x.atl ? '≥' : '') + gapFmt(x.v); };
    return gapFmt(lo.v) === gapFmt(hi.v) ? f(hi) : f(lo) + ' to ' + f(hi); }
  //: the gaps the overview draws for every code: [key, chart title, what each family's bar is]
  function gapOf(c, f, kind){
    var Lr = c.ladder, r = Lr.fams[f] && Lr.fams[f].r, full = ladFull(Lr); if (!r) return null;
    var a = ladRate(r[full]);
    if (kind === 'u4' || kind === 'u3') { var k = kind === 'u4' ? 'uniform_0.0001' : 'uniform_0.001', b = gapFirm(r[k]);
      return a > 0 && b > 0 ? {v: a / b, atl: gapLower(r[k]), tip: ['full model ' + ladTxt(r[full]) + ' a round',
        'uniform p = ' + k.slice(8) + ': ' + ladTxt(r[k]) + ' a round']} : null; }
    if (kind === 'sh') { var d = ladRate(r['-transport']);
      return a > 0 && d > 0 ? {v: a / d, tip: ['full model ' + ladTxt(r[full]) + ' a round',
        'the same program, transport free and cold: ' + ladTxt(r['-transport'])]} : null; }
    if (kind === 'v') { var S = Lr.speed, sf = S && S.fams[f]; if (!sf) return null;
      var n = S.v.length - 1, s0 = ladRate(sf.full[0]), s1 = ladRate(sf.full[n]);
      return s0 > 0 && s1 > 0 ? {v: s0 / s1, tip: ['at ' + S.v[0] + ' m/s: ' + ladTxt(sf.full[0]) + ' a round',
        'at ' + S.v[n] + ' m/s: ' + ladTxt(sf.full[n]) + ' a round', 'each speed compiled again']} : null; }
    var o = ladRate(r[kind]);                // a leave-one-out step
    return a > 0 && o > 0 ? {v: a / o, tip: ['full model ' + ladTxt(r[full]) + ' a round', 'without it: ' + ladTxt(r[kind])]} : null;
  }
  // 1. grouped bars: for every code with a ladder, one bar a family: one of the gaps above
  function gapBars(host, kind, title, ylab){
    var codes = ladCodes().filter(function(c){ return kind !== 'v' || c.ladder.speed; });
    var W = 760, Hh = 290, L = 62, R = 14, T = 26, B = 46, cells = [];
    codes.forEach(function(c, ci){ D.families.forEach(function(f){ var g = gapOf(c, f, kind);
      if (g && g.v > 0 && isFinite(g.v)) cells.push({ci: ci, c: c, f: f, g: g, v: g.v, n: c.ladder.fams[f].n}); }); });
    if (!cells.length) return;
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title}); box.appendChild(svg);
    var lv = cells.map(function(x){ return Math.log10(x.v); }).concat([0]);
    var lo = Math.min.apply(null, lv), hi = Math.max.apply(null, lv), pad = Math.max(0.15, (hi - lo) * 0.1);
    lo = Math.min(0, lo) - (lo < 0 ? pad : 0); hi += pad;
    function y(l){ return T + (Hh - T - B) * (1 - (l - lo) / (hi - lo)); }
    // ticks at 1 a decade, or 1, 2 and 5 (and their reciprocals below ×1) on a short range
    var mult = hi - lo > 3.5 ? [1] : [1, 2, 5], ticks = [];
    for (var e = Math.floor(lo) - 1; e <= Math.ceil(hi) + 1; e++) mult.forEach(function(m){
      [Math.log10(m) + e, -(Math.log10(m) + e)].forEach(function(l){ if (l >= lo && l <= hi && ticks.every(function(t){ return Math.abs(t - l) > 1e-9; })) ticks.push(l); }); });
    ticks.forEach(function(d){
      var v = Math.pow(10, d), lab = Math.abs(d) < 1e-9 ? '×1' : d > 0 ? '×' + Number(v.toPrecision(2)).toLocaleString('en-US') : '÷' + Number((1 / v).toPrecision(2));
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(d), y2: y(d), 'class': Math.abs(d) < 1e-9 ? 'one' : 'gr'}));
      svg.appendChild(E('text', {x: L - 6, y: y(d) + 3.5, 'text-anchor': 'end'}, lab));
    });
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')', 'text-anchor': 'middle'}, ylab));
    var gw = (W - L - R) / codes.length;
    codes.forEach(function(c, ci){
      var mine = cells.filter(function(x){ return x.ci === ci; }), n = Math.max(1, mine.length);
      var bw = Math.min(28, (gw - 24) / n - 3);
      svg.appendChild(E('text', {x: L + gw * (ci + 0.5), y: Hh - B + 18, 'text-anchor': 'middle', 'class': 'fam'}, c.short));
      mine.forEach(function(x, k){
        var cx = L + gw * ci + gw / 2 + (k - (n - 1) / 2) * (bw + 3), y0 = y(0), y1 = y(Math.log10(x.v));
        var g = E('g', {'class': 'pt'});
        g.appendChild(E('rect', {x: cx - bw / 2, y: Math.min(y0, y1), width: bw, height: Math.max(1, Math.abs(y1 - y0)), rx: 3,
          fill: D.series[x.f], opacity: x.g.atl ? 0.55 : 1}));
        g.appendChild(E('text', {x: cx, y: (y1 < y0 ? y1 - 4 : y1 + 11), 'text-anchor': 'middle', 'class': 'lab'},
          (x.g.atl ? '≥' : '') + gapShort(x.v)));
        g.appendChild(E('rect', {x: cx - bw / 2 - 2, y: T, width: bw + 4, height: Hh - T - B, 'class': 'hit'}));
        g.addEventListener('pointermove', function(ev){ tip.textContent = '';
          tip.appendChild(H('b', null, x.f + ', ' + x.n + ' (' + x.c.short + ')'));
          tip.appendChild(H('div', 'm', (x.g.atl ? 'at least ' : '') + gapFmt(x.v)));
          x.g.tip.forEach(function(t){ tip.appendChild(H('div', null, t)); });
          if (x.g.atl) tip.appendChild(H('div', 'm', 'the uniform rate has under 20 failing shots, so its 95% upper bound is used'));
          tip.style.display = 'block'; move(ev); });
        g.addEventListener('pointerleave', hide);
        svg.appendChild(g);
      });
    });
  }
  function famKey(host, note){
    var codes = ladCodes(), key = H('div', 'g3-key');
    D.families.filter(function(f){ return codes.some(function(c){ return c.ladder.fams[f]; }); }).forEach(function(f){
      var s = H('span'), sw = E('svg', {width: 12, height: 12}); sw.appendChild(E('rect', {x: 1, y: 1, width: 10, height: 10, rx: 2, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f)); key.appendChild(s); });
    if (note) key.appendChild(H('span', null, note));
    host.appendChild(key);
  }
  // 0. the summary: every gap of every code in one table, each a range over the families
  function gapSummary(host){
    var codes = ladCodes(); if (!codes.length) return;
    var cols = [['u4', 'against uniform p = 10⁻⁴'], ['u3', 'against uniform p = 10⁻³'], ['sh', 'all of shuttling (time and heat)'],
                ['v', 'shuttling at 1 m/s against 16 m/s'], ['-crosstalk', 'readout and reset crosstalk']];
    var tw = H('div', 'tw'), t = H('table', 'g3l-sum'), hd = H('tr');
    hd.appendChild(H('th', null, 'code'));
    cols.forEach(function(k){ hd.appendChild(H('th', null, k[1])); }); hd.appendChild(H('th', null, 'the largest single factor'));
    t.appendChild(hd);
    codes.forEach(function(c){
      var tr = H('tr'), fams = D.families.filter(function(f){ return c.ladder.fams[f]; });
      tr.appendChild(H('td', null, c.short));
      cols.forEach(function(k){
        var gs = fams.map(function(f){ var g = gapOf(c, f, k[0]); return g && {v: g.v, atl: g.atl, f: f}; }).filter(Boolean);
        var td = H('td', 'n', gs.length ? gapRange(gs) : 'not run');
        if (gs.length > 1) { var top = gs.reduce(function(p, q){ return q.v > p.v ? q : p; });
          td.appendChild(H('small', 'iv', 'largest: ' + top.f)); }
        tr.appendChild(td); });
      var best = null, fac = {}; c.ladder.factors.forEach(function(f){ fac[f.k] = f; });
      c.ladder.steps.filter(function(s){ return s.kind === 'loo' && s.k !== '-transport'; }).forEach(function(s){
        fams.forEach(function(f){ var g = gapOf(c, f, s.k); if (g && (!best || g.v > best.v)) best = {v: g.v, f: f, lab: fac[s.k.slice(1)].lab}; }); });
      var td = H('td', 'n', best ? best.lab.toLowerCase() + ' ' + gapFmt(best.v) : '–');
      if (best) td.appendChild(H('small', 'iv', best.f));
      tr.appendChild(td); t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', 'Each cell is the range over the families’ fastest machines: the full model’s logical error rate per round '
      + 'divided by the other one’s. The uniform columns divide by the uniform estimate; shuttling, by the same program with transport free and cold; '
      + 'the speed, the full model at 1 m/s by the full model at 16 m/s, each compiled again; a factor, by the full model without that factor. '
      + '≥: the uniform rate has under 20 failing shots, so its 95% upper bound is used.'));
  }
  // the heatmap's diverging scale on log10 of a multiplier: grey at ×1, red where a factor raises the rate, blue where it lowers it
  var HEAT_UP = ['#efefef', '#f6b3b0', '#ec4647', '#9b1c1d'], HEAT_DN = ['#efefef', '#b6d5f8', '#338ced', '#0f4a96'], HEAT_MAX = 1.5;
  function heatCol(v){
    var l = Math.log10(v), t = Math.min(1, Math.abs(l) / HEAT_MAX) * 3, st = l >= 0 ? HEAT_UP : HEAT_DN, i = Math.min(2, Math.floor(t)), u = t - i;
    var a = st[i], b = st[i + 1], ch = function(h, k){ return parseInt(h.slice(1 + 2 * k, 3 + 2 * k), 16); };
    return {fill: 'rgb(' + [0, 1, 2].map(function(k){ return Math.round(ch(a, k) + (ch(b, k) - ch(a, k)) * u); }).join(',') + ')', dark: t > 1.6}; }
  // 2. every factor's weight on every code: the full model over the full model without it, a cell a family
  function gapHeat(host){
    var codes = ladCodes(); if (!codes.length) return;
    var Lr0 = codes[0].ladder, fac = {}; Lr0.factors.forEach(function(f){ fac[f.k] = f; });
    var rows = Lr0.steps.filter(function(s){ return s.kind === 'loo'; });
    var cols = []; codes.forEach(function(c, ci){ D.families.forEach(function(f){ if (c.ladder.fams[f]) cols.push({c: c, ci: ci, f: f}); }); });
    var L = 200, T = 92, rh = 23, gap = 10, cw = Math.max(24, Math.min(40, (760 - L - 8 - gap * (codes.length - 1)) / cols.length));
    var cx = function(j){ return L + j * cw + cols[j].ci * gap; };
    var W = cx(cols.length - 1) + cw + 8, Hh = T + rows.length * rh + 8;
    var title = 'What each factor multiplies the full model’s rate by, on every code (the full model, divided by it without the factor)';
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title}); box.appendChild(svg);
    codes.forEach(function(c, ci){ var js = cols.map(function(x, j){ return x.ci === ci ? j : -1; }).filter(function(j){ return j >= 0; });
      var x0 = cx(js[0]), x1 = cx(js[js.length - 1]) + cw;
      svg.appendChild(E('text', {x: (x0 + x1) / 2, y: 14, 'text-anchor': 'middle', 'class': 'fam'}, c.short));
      svg.appendChild(E('line', {x1: x0 + 2, x2: x1 - 2, y1: 20, y2: 20, 'class': 'ax'})); });
    cols.forEach(function(x, j){ var xx = cx(j) + cw / 2 + 4;
      svg.appendChild(E('text', {x: xx, y: T - 6, 'text-anchor': 'start', transform: 'rotate(-55 ' + xx + ' ' + (T - 6) + ')'}, x.f)); });
    rows.forEach(function(s, i){
      var yy = T + i * rh, all = s.k === '-transport', f1 = fac[s.k.slice(1)];
      if (all) svg.appendChild(E('line', {x1: 8, x2: W - 8, y1: yy + 0.5, y2: yy + 0.5, stroke: '#191919', 'stroke-width': 1}));
      if (all || (f1 && f1.tr)) svg.appendChild(E('rect', {x: 6, y: yy + 1, width: L - 10, height: rh - 2, 'class': 'band'}));
      svg.appendChild(E('text', {x: L - 8, y: yy + rh / 2 + 4, 'text-anchor': 'end', style: all ? 'font-weight:600' : ''},
        all ? 'all of shuttling' : f1.lab));
      cols.forEach(function(x, j){
        var g = gapOf(x.c, x.f, s.k), gg = E('g', {'class': 'pt'});
        if (!g) { gg.appendChild(E('text', {x: cx(j) + cw / 2, y: yy + rh / 2 + 4, 'text-anchor': 'middle', 'class': 'lab'}, '–')); svg.appendChild(gg); return; }
        var col = heatCol(g.v), txt = g.v >= 10 ? g.v.toFixed(0) : g.v.toFixed(1);
        gg.appendChild(E('rect', {x: cx(j) + 1, y: yy + 1, width: cw - 2, height: rh - 2, rx: 3, fill: col.fill}));
        gg.appendChild(E('text', {x: cx(j) + cw / 2, y: yy + rh / 2 + 4, 'text-anchor': 'middle',
          style: 'font-size:11px;fill:' + (col.dark ? '#fff' : '#191919') + (g.v >= 1.5 ? ';font-weight:600' : '')}, txt));
        gg.addEventListener('pointermove', function(ev){ tip.textContent = '';
          tip.appendChild(H('b', null, (all ? 'All of shuttling' : f1.lab) + ': ' + x.f + ', ' + x.c.ladder.fams[x.f].n + ' (' + x.c.short + ')'));
          tip.appendChild(H('div', 'm', gapFmt(g.v) + (g.v < 1 ? ': without it the rate is higher' : '')));
          g.tip.forEach(function(t){ tip.appendChild(H('div', null, t)); });
          tip.style.display = 'block'; move(ev); });
        gg.addEventListener('pointerleave', hide);
        svg.appendChild(gg);
      });
    });
    var key = H('div', 'g3-key');
    [[0.6, '÷1.7'], [1, '×1'], [1.3, '×1.3'], [2, '×2'], [5, '×5'], [20, '×20 or more']].forEach(function(v){ var s = H('span'), sw = E('svg', {width: 14, height: 12});
      sw.appendChild(E('rect', {x: 1, y: 1, width: 12, height: 10, rx: 2, fill: heatCol(v[0]).fill})); s.appendChild(sw);
      s.appendChild(document.createTextNode(v[1])); key.appendChild(s); });
    key.appendChild(H('span', null, 'Red: the factor raises the rate; grey: no effect; blue: the rate is lower with it on. '
      + 'Each rate has about 1000 failing shots, so a ratio within about ×1.1 of 1 is sampling noise. '
      + 'The shaded rows are shuttling. The factors are taken off one at a time, so they do not multiply to the whole gap.'));
    host.appendChild(key);
  }
  // 3. the whole overview, drawn once whatever code is open
  var ladAllDone = false;
  function ladAll(){
    if (ladAllDone) return; ladAllDone = true;
    var codes = ladCodes(), sum = document.getElementById('g3-lad-sum'), bars = document.getElementById('g3-lad-bars'),
        heat = document.getElementById('g3-lad-heat'), stacks = document.getElementById('g3-lad-stacks');
    document.getElementById('g3-ladbox').hidden = !codes.length;
    if (!codes.length) return;
    var u4 = codes.map(function(c){ return c.short + ' ' + gapRange(D.families.map(function(f){ return gapOf(c, f, 'u4'); })); });
    var hd = H('p', 'g3l-head');
    hd.appendChild(H('b', null, 'Under the full model, the logical error rate per round on each family’s fastest machine is, against the uniform '
      + 'p = 10⁻⁴ estimate of resource-estimation papers: ' + u4.join('; ') + '.'));
    var mm = codes.map(function(c){ var v = D.families.map(function(f){ var g = gapOf(c, f, 'u4'); return g ? g.v : NaN; }).filter(isFinite);
      return [Math.min.apply(null, v), Math.max.apply(null, v)]; });
    if (mm.length > 1 && mm.every(function(m, i){ return !i || (m[0] > mm[i - 1][0] && m[1] > mm[i - 1][1]); }))
      hd.appendChild(document.createTextNode(' The uniform estimate falls with the code distance far faster than the full model’s rate, so the gap '
        + 'widens with every step in distance.'));
    hd.appendChild(document.createTextNode(' Every gap below is a range over the families, then a bar a family, then factor by factor.'));
    sum.appendChild(hd);
    gapSummary(sum);
    gapBars(bars, 'u4', 'Gap factor: the full model’s rate over the uniform p = 10⁻⁴ estimate', 'full model ÷ uniform estimate');
    gapBars(bars, 'u3', 'Gap factor: the full model’s rate over the uniform p = 10⁻³ estimate', 'full model ÷ uniform estimate');
    gapBars(bars, 'sh', 'What shuttling multiplies the rate by: the full model over the same program with free, cold transport', '× the logical error rate');
    gapBars(bars, 'v', 'What slow shuttling costs: the full model at 1 m/s over the full model at 16 m/s, each compiled again', '× the logical error rate');
    famKey(bars, 'Each family’s fastest machine, a bar a family. A paler bar is a lower bound: its uniform rate has under 20 failing shots.');
    gapHeat(heat);
    var all = [].concat.apply([], codes.map(gapRows)), span = gapSpan(all);
    codes.forEach(function(c, i){ gapStack(stacks, c, i === codes.length - 1, span); });
  }
  // 2. stacked bars for one code: the gap against uniform p = 1e-4, split into the factors that make it
  function gapRows(c){
    var Lr = c.ladder, fams = D.families.filter(function(f){ return Lr.fams[f]; });
    return fams.map(function(f){
      var r = Lr.fams[f].r, prev = gapFirm(r['uniform_0.0001']), segs = [];
      GAP_GROUPS.forEach(function(g){ var v = ladRate(r[g[2]]); segs.push(prev > 0 && v > 0 ? v / prev : null); if (v > 0) prev = v; });
      return {f: f, n: Lr.fams[f].n, segs: segs, atl: gapLower(r['uniform_0.0001'])};
    }).filter(function(x){ return x.segs.every(function(v){ return v > 0; }); });
  }
  function gapSpan(rows){                    // [most negative, most positive] summed log10 of a row's factors
    var neg = 0, pos = 0;
    rows.forEach(function(x){ var p = 0, n = 0; x.segs.forEach(function(v){ var l = Math.log10(v); if (l > 0) p += l; else n += l; });
      pos = Math.max(pos, p); neg = Math.min(neg, n); });
    return [Math.floor(neg * 2) / 2, Math.ceil(pos)];
  }
  function gapStack(host, c, withKey, span){
    var Lr = c.ladder, rows = gapRows(c);
    if (!rows.length) return;
    var title = 'Where the gap comes from: from uniform p = 10⁻⁴ to the full model, factor by factor (' + c.short + ')';
    var W = 760, L = 150, R = 70, T = 8, rh = 34, B = 30, Hh = T + rows.length * rh + B;
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title}); box.appendChild(svg);
    var sp = span || gapSpan(rows), lo = sp[0], hi = sp[1];
    function x(l){ return L + (W - L - R) * (l - lo) / (hi - lo); }
    for (var d = Math.ceil(lo); d <= hi; d++) {
      svg.appendChild(E('line', {x1: x(d), x2: x(d), y1: T, y2: Hh - B, 'class': d === 0 ? 'one' : 'gr'}));
      svg.appendChild(E('text', {x: x(d), y: Hh - B + 15, 'text-anchor': 'middle'}, d === 0 ? '×1' : d > 0 ? '×' + Math.pow(10, d).toLocaleString('en-US') : '÷' + Math.pow(10, -d)));
    }
    rows.forEach(function(row, i){
      var yy = T + i * rh + 6, h = rh - 12, p = 0, n = 0;
      svg.appendChild(E('text', {x: L - 8, y: yy + h / 2 + 4, 'text-anchor': 'end', 'class': 'fam'}, row.f));
      row.segs.forEach(function(v, k){
        var l = Math.log10(v), g = GAP_GROUPS[k], x0, x1;
        if (l >= 0) { x0 = x(p); x1 = x(p + l); p += l; } else { x1 = x(n); x0 = x(n + l); n += l; }
        if (x1 - x0 < 0.5) return;
        var gg = E('g', {'class': 'pt'});
        gg.appendChild(E('rect', {x: x0 + 1, y: yy, width: Math.max(0.5, x1 - x0 - 2), height: h, rx: 3, fill: g[1],
          opacity: (k === 0 && row.atl) ? 0.55 : 1}));
        if (x1 - x0 > 34) gg.appendChild(E('text', {x: (x0 + x1) / 2, y: yy + h / 2 + 4, 'text-anchor': 'middle',
          style: 'fill:' + (GAP_INK[g[1]] || '#191919') + ';font-weight:600'}, gapFmt(v)));
        gg.addEventListener('pointermove', function(ev){ tip.textContent = '';
          tip.appendChild(H('b', null, row.f + ': ' + g[0]));
          tip.appendChild(H('div', null, gapFmt(v) + (l < 0 ? ' (lowers the rate: within sampling noise unless large)' : '')));
          tip.style.display = 'block'; move(ev); });
        gg.addEventListener('pointerleave', hide);
        svg.appendChild(gg);
      });
      var tot = row.segs.reduce(function(a, b){ return a * b; }, 1);
      svg.appendChild(E('line', {x1: x(Math.log10(tot)), x2: x(Math.log10(tot)), y1: yy - 3, y2: yy + h + 3, stroke: '#191919', 'stroke-width': 2}));
      svg.appendChild(E('text', {x: x(p) + 6, y: yy + h / 2 + 4, 'class': 'fam'}, (row.atl ? '≥' : '') + gapFmt(tot)));
    });
    var key = H('div', 'g3-key');
    if (withKey) GAP_GROUPS.forEach(function(g){ var s = H('span'), sw = E('svg', {width: 12, height: 12});
      sw.appendChild(E('rect', {x: 1, y: 1, width: 10, height: 10, rx: 2, fill: g[1]})); s.appendChild(sw);
      s.appendChild(document.createTextNode(g[0])); key.appendChild(s); });
    if (withKey) { key.appendChild(H('span', null, 'Bar length on a log scale: the factors multiply. The black tick and the figure at the end: the whole gap. '
      + 'A factor that lowers the rate is drawn left of ×1.')); host.appendChild(key); }
    // the same numbers as a table (the relief for the paler hues)
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    hd.appendChild(H('th', null, 'family'));
    GAP_GROUPS.forEach(function(g){ hd.appendChild(H('th', null, g[0])); }); hd.appendChild(H('th', null, 'the whole gap'));
    t.appendChild(hd);
    rows.forEach(function(row){ var tr = H('tr'); tr.appendChild(H('td', null, row.f + ', ' + row.n));
      row.segs.forEach(function(v){ tr.appendChild(H('td', 'n', gapFmt(v))); });
      tr.appendChild(H('td', 'n', (row.atl ? '≥' : '') + gapFmt(row.segs.reduce(function(a, b){ return a * b; }, 1)))); t.appendChild(tr); });
    tw.appendChild(t);
    var dt = H('details'); dt.appendChild(H('summary', null, 'The gap’s factors as a table')); dt.appendChild(tw); host.appendChild(dt);
  }
  function ladRow(name, col, txt){ var row = H('div', 'row'), sw = H('i'); sw.style.background = col;
    row.appendChild(sw); row.appendChild(document.createTextNode(name)); row.appendChild(H('b', null, txt)); return row; }
  // the case the step-by-step charts take apart: '' (each family's fastest, MS) or "<point>|<gate set>" from
  // the code's case file (every case of the campaign, both gate sets)
  var LCASE = {};
  function ladCase(c){
    var key = LCASE[c.code], F = LADF[c.code];
    if (!key || !F || !F.cases[key] || !c.ladder) return null;
    var x = F.cases[key], k = key.split('|'), fam = {};
    fam[x.f] = {n: k[0] + (k[1] !== 'ms' ? ' (' + k[1].toUpperCase() + ')' : ''), gs: k[1], T: x.T, r: x.r, x: x.x};
    var sp = F.speed && F.speed.cases[key], spd = null;
    if (sp) { spd = {v: F.speed.v, fams: {}}; spd.fams[x.f] = {n: fam[x.f].n, full: sp.full, free: sp.free}; }
    return {steps: c.ladder.steps, factors: c.ladder.factors, fams: fam, rounds: F.rounds || c.ladder.rounds,
            decoder: c.ladder.decoder, speed: spd, one: true};
  }
  function ladPicker(c){
    var sel = document.getElementById('g3-lad-case'), note = document.getElementById('g3-lad-case-note'), F = LADF[c.code];
    sel.textContent = ''; note.textContent = '';
    var o0 = H('option', null, 'Each family’s fastest case (MS)'); o0.value = ''; sel.appendChild(o0);
    if (!F) { note.textContent = c.ladfile ? (F === false ? 'Every case’s ladder could not be read.' : 'Loading every case’s ladder…') : ''; sel.disabled = true; return; }
    sel.disabled = false;
    D.families.forEach(function(f){
      var ks = Object.keys(F.cases).filter(function(k){ return F.cases[k].f === f; });
      if (!ks.length) return;
      ks.sort(function(a, b){ return (F.cases[a].T || 0) - (F.cases[b].T || 0) || (a < b ? -1 : 1); });
      var og = document.createElement('optgroup'); og.label = f;
      ks.forEach(function(k){ var p = k.split('|'), x = F.cases[k];
        var o = H('option', null, f + ' · ' + p[0] + ' · ' + p[1].toUpperCase() + (x.T ? ' · ' + ms(x.T) + ' ms a round' : '')
          + (x.r['+swap_heat'] ? '' : ' (not sampled yet)'));
        o.value = k; og.appendChild(o); });
      sel.appendChild(og);
    });
    sel.value = LCASE[c.code] && F.cases[LCASE[c.code]] ? LCASE[c.code] : '';
    sel.onchange = function(){ LCASE[c.code] = sel.value; ladShow(); };
  }
  // ---- every code, step by step: one small panel a code ('all'), or one code at full size
  var LSEL = 'all', LPLOT = 'ladder';
  var LPLOTS = [['ladder', 'The ladder'], ['speed', 'The shuttling speed']];
  var LAD_REC = {cold_transport: 'transport heat (compiled again)', no_heat: 'all heat (compiled again)'};
  function ladFac(Lr){ var fac = {}; Lr.factors.forEach(function(f){ fac[f.k] = f; }); return fac; }
  function ladShort(s, fac){ if (s.k === 'uniform_helios') return 'Uniform, Helios 2Q p';
    if (s.k === 'circuit_helios') return 'Per-operation p (circuit)';
    if (s.k === 'program') return 'Native program'; return '+ ' + fac[s.on[s.on.length - 1]].lab.toLowerCase(); }
  function ladLooLab(s, fac){ return s.k === '-transport' ? 'all of shuttling' : LAD_REC[s.k] || fac[s.k.slice(1)].lab; }
  function ladLooTr(s, fac){ return s.k === '-transport' || !!LAD_REC[s.k] || fac[s.k.slice(1)].tr; }
  function ladWhyNot(c){ return c.ladrun ? 'Compiled for every case, not sampled yet: its decoder is too slow for one computer.'
    + (D.ladder_campaign ? ' The ladder campaign ' + D.ladder_campaign + ' samples it.' : '') : 'Not run.'; }
  function ladPickRow(host, label, items, on, hint, pick){       // items: [key, text, why it has no chart]
    host.textContent = ''; host.appendChild(H('span', 'lab', label));
    items.forEach(function(it){ var b = H('button', it[2] ? 'nodata' : null, it[1]); b.type = 'button';
      b.setAttribute('aria-pressed', it[0] === on ? 'true' : 'false'); b.setAttribute('data-hint', hint);
      if (it[2]) b.title = it[2];
      b.addEventListener('click', function(){ pick(it[0]); }); host.appendChild(b); });
  }
  // a code's every case (board/goal3/ladder/<code>.json), fetched once when the code is opened here
  function ladNeed(c){
    if (!c.ladfile || LADF[c.code] !== undefined) return;
    LADF[c.code] = null;
    ladJSON('ladder/' + c.code + '.json').then(function(j){ LADF[c.code] = j; }, function(){ LADF[c.code] = false; })
      .then(function(){ if (D.codes[cur].code === c.code) draw(cur); else if (LSEL === c.code) ladShow(); });
  }
  function ladShow(){
    var codes = document.getElementById('g3-lad-codes'), plots = document.getElementById('g3-lad-plots'),
        all = document.getElementById('g3-lad-all'), one = document.getElementById('g3-lad-code'),
        none = document.getElementById('g3-lad-none');
    ladPickRow(codes, 'Code', [['all', 'All codes']].concat(D.codes.map(function(c){
      return [c.code, c.short, c.ladder ? '' : ladWhyNot(c)]; })), LSEL, 'goal3:ladcode', function(k){ LSEL = k; ladShow(); });
    plots.hidden = LSEL !== 'all'; all.hidden = LSEL !== 'all';
    if (LSEL === 'all') {
      ladPickRow(plots, 'Plot', LPLOTS, LPLOT, 'goal3:ladplot', function(k){ LPLOT = k; ladShow(); });
      one.hidden = true; none.hidden = true; ladMulti(); return; }
    var c = D.codes.filter(function(x){ return x.code === LSEL; })[0];
    ladNeed(c); ladOne(c);
  }
  function ladder(c){ ladAll(); ladShow(); }
  function ladStepKey(host, items){                             // the panels' x axis, numbered: [{lab, tr}]
    var ol = H('ol', 'g3l-steps');
    items.forEach(function(it, j){ var li = H('li', it.tr ? 'tr' : null); li.appendChild(H('b', null, String(j + 1)));
      li.appendChild(document.createTextNode(it.lab)); ol.appendChild(li); });
    host.appendChild(ol);
  }
  function ladOpen(box, c){                                     // a panel's way to its code at full size
    var b = H('button', 'g3l-open', 'Full size →'); b.type = 'button'; b.setAttribute('data-hint', 'goal3:ladopen');
    b.addEventListener('click', function(){ LSEL = c.code; ladShow(); document.getElementById('gap-code').scrollIntoView(); });
    box.querySelector('h3').appendChild(b);
  }
  function ladMulti(){
    var keyEl = document.getElementById('g3-lad-all-key'), host = document.getElementById('g3-lad-multi'),
        note = document.getElementById('g3-lad-all-note');
    [keyEl, host, note].forEach(function(el){ el.textContent = ''; });
    var codes = ladCodes(); if (!codes.length) return;
    var Lr0 = codes[0].ladder, fac = ladFac(Lr0), SM = {W: 374, H: 270, L: 66, R: 10};
    if (LPLOT === 'speed') {
      var sc = codes.filter(function(c){ return c.ladder.speed; });
      famKey(keyEl, 'Solid: the full model. Dashed: the same compile with free, cold transport. Each speed is a new compile.');
      sc.forEach(function(c){
        var S = c.ladder.speed, sf = D.families.filter(function(f){ return S.fams[f]; });
        var box = ladChart(host, {title: c.short + ': logical error rate', W: SM.W, H: SM.H, L: SM.L, R: SM.R,
          ylab: 'logical error rate per round', xs: S.v, xlog: true, xlab: S.v.map(String), xtitle: 'shuttling speed along a rail, m/s',
          series: [].concat.apply([], sf.map(function(f){ return [{name: f, col: D.series[f], vals: S.fams[f].full},
                                                                 {name: '', col: D.series[f], vals: S.fams[f].free, dash: true}]; })),
          tip: function(j){ tip.appendChild(H('b', null, c.short + ' · ' + S.v[j] + ' m/s'));
            sf.forEach(function(f){ var a = S.fams[f].full[j], b = S.fams[f].free[j];
              tip.appendChild(ladRow(f + ', ' + S.fams[f].n, D.series[f], ladTxt(a) + (a && b ? '  shuttling ' + ladX(a, b) : ''))); });
            tip.appendChild(H('div', 'm', 'full model; “shuttling ×” is the full model over free, cold transport at this speed')); }});
        ladOpen(box, c);
        ladChart(host, {title: c.short + ': time per syndrome round', W: SM.W, H: SM.H, L: SM.L, R: SM.R, raw: true,
          ylab: 'ms per round', xs: S.v, xlog: true, xlab: S.v.map(String), xtitle: 'shuttling speed along a rail, m/s',
          fmt: function(v){ return String(+v.toPrecision(3)); },
          series: sf.map(function(f){ return {name: f, col: D.series[f], vals: S.fams[f].full.map(function(r){ return r && r[5]; })}; }),
          tip: function(j){ tip.appendChild(H('b', null, c.short + ' · ' + S.v[j] + ' m/s'));
            sf.forEach(function(f){ var r = S.fams[f].full[j];
              tip.appendChild(ladRow(f + ', ' + S.fams[f].n, D.series[f], r && r[5] ? ms(r[5]) + ' ms' : 'not run')); }); }});
      });
      var rest = D.codes.filter(function(c){ return sc.indexOf(c) < 0; }).map(function(c){ return c.short; });
      note.textContent = 'A row a code: its logical error rate and its time per round, at each speed. Each panel has its own scale. '
        + (rest.length ? 'Not compiled at other speeds: ' + rest.join(', ') + '.' : '');
      return;
    }
    var lad = Lr0.steps.filter(function(s){ return !s.ref && s.kind === 'ladder'; }), refs = Lr0.steps.filter(function(s){ return s.ref; });
    var trIdx = lad.map(function(s, j){ return s.tr === 'program' && s.on.length && fac[s.on[s.on.length - 1]].tr ? j : -1; })
                   .filter(function(j){ return j >= 0; });
    ladStepKey(keyEl, lad.map(function(s, j){ return {lab: ladShort(s, fac), tr: trIdx.indexOf(j) >= 0}; }));
    famKey(keyEl, 'Each family’s fastest machine. Dashed: the uniform estimates. Hollow: no failing shot, drawn at its 95% upper bound.');
    D.codes.forEach(function(c){
      var Lr = c.ladder;
      if (!Lr) { var e = H('div', 'g3-panel g3l-empty'); e.appendChild(H('h3', null, c.short)); e.appendChild(H('p', null, ladWhyNot(c)));
        host.appendChild(e); return; }
      var fams = D.families.filter(function(f){ return Lr.fams[f]; }), f0 = Lr.fams[fams[0]];
      var refLines = refs.map(function(s){ var r = f0.r[s.k];
        return r && ladRate(r) > 0 ? {v: ladRate(r), label: 'uniform p = ' + (s.k === 'uniform_0.001' ? '10⁻³' : '10⁻⁴')} : null; }).filter(Boolean);
      var box = ladChart(host, {title: c.short, W: SM.W, H: SM.H, L: SM.L, R: SM.R, B: 34, ylab: 'logical error rate per round',
        xs: lad.map(function(_, j){ return j; }), xlab: lad.map(function(_, j){ return j + 1; }), refs: refLines,
        band: trIdx.length ? [trIdx[0], trIdx[trIdx.length - 1]] : null, bandLabel: 'shuttling',
        series: fams.map(function(f){ return {name: f, col: D.series[f], vals: lad.map(function(s){ return Lr.fams[f].r[s.k]; })}; }),
        tip: function(j){ var s = lad[j], f1 = s.on.length ? fac[s.on[s.on.length - 1]] : null;
          tip.appendChild(H('b', null, c.short + ' · ' + (j + 1) + '. ' + s.lab));
          if (f1 && s.k !== 'program') tip.appendChild(H('div', 'm', f1.about));
          fams.forEach(function(f){ var r = Lr.fams[f].r, prev = j ? r[lad[j - 1].k] : null;
            tip.appendChild(ladRow(f + ', ' + Lr.fams[f].n, D.series[f], ladTxt(r[s.k]) + (prev ? '  ' + ladX(r[s.k], prev) : ''))); });
          tip.appendChild(H('div', 'm', 'logical error rate per round; × is the change from the step before')); }});
      ladOpen(box, c);
    });
    note.textContent = 'Every panel has the same steps, numbered as in the list above, and its own scale; the shaded steps are shuttling. '
      + 'A family is missing from a code where its ladder is not sampled yet. What each factor multiplies the rate by, for every code, '
      + 'is the heat map under “Where the gap comes from”.';
  }
  function ladOne(c){
    ladPicker(c);
    var Lr = ladCase(c) || c.ladder;
    var codeEl = document.getElementById('g3-lad-code'), none = document.getElementById('g3-lad-none');
    codeEl.hidden = !Lr; none.hidden = !!Lr;
    none.textContent = Lr ? '' : ladWhyNot(c) + (D.ladder_campaign ? ' Once sampled, its rates show in the Noise model panel of section 1 '
      + '(open this code there and clear a factor).' : '') + ' Sampled step by step: ' + ladCodes().map(function(x){ return x.short; }).join(', ') + '.';
    var host = document.getElementById('g3-lad'), key = document.getElementById('g3-lad-key'),
        tb = document.getElementById('g3-lad-table'), head = document.getElementById('g3-lad-head'),
        sbox = document.getElementById('g3-lad-speedbox'), shost = document.getElementById('g3-lad-speed'),
        skey = document.getElementById('g3-lad-speed-key');
    [host, key, tb, head, shost, skey].forEach(function(el){ el.textContent = ''; });
    sbox.hidden = true;
    if (!Lr) return;
    var fams = D.families.filter(function(f){ return Lr.fams[f]; });
    var refs = Lr.steps.filter(function(s){ return s.ref; }), lad = Lr.steps.filter(function(s){ return !s.ref && s.kind === 'ladder'; }),
        loo = Lr.steps.filter(function(s){ return s.kind === 'loo'; }),
        rec = Lr.steps.filter(function(s){ return s.kind === 'recompile'; });
    var fac = ladFac(Lr);
    function looLab(s){ return ladLooLab(s, fac); }
    function looTr(s){ return ladLooTr(s, fac); }
    var full = lad[lad.length - 1].k, free = '-transport';
    var trIdx = lad.map(function(s, j){ return s.tr === 'program' && s.on.length && fac[s.on[s.on.length - 1]].tr ? j : -1; })
                   .filter(function(j){ return j >= 0; });
    var short = function(s){ return ladShort(s, fac); };
    // the uniform references are the logical circuit's: the same for every family
    var f0 = Lr.fams[fams[0]], refLines = refs.map(function(s){ var r = f0.r[s.k];
      return r && ladRate(r) > 0 ? {v: ladRate(r), label: s.lab.replace('Uniform ', 'uniform ')} : null; }).filter(Boolean);
    // the headline: how far the full model is from the uniform estimates, and how much of it is shuttling
    function firm(r){ return r && r[3] >= 20 ? r[0] : r ? r[2] : null; }     // under 20 failing shots: the 95% upper bound
    var few = ['uniform_0.001', 'uniform_0.0001'].filter(function(k){ var r = f0.r[k]; return r && r[3] < 20; });
    var gaps = fams.map(function(f){ var r = Lr.fams[f].r; return [f, ladRate(r[full]), ladRate(r[free]), firm(r['uniform_0.001']), firm(r['uniform_0.0001'])]; })
                   .filter(function(g){ return g[1] > 0; });
    if (gaps.length) {
      var rng = function(a){ a = a.filter(function(v){ return v > 0 && isFinite(v); }); if (!a.length) return '';
        var mn = Math.min.apply(null, a), mx = Math.max.apply(null, a),
            fx = function(v){ return v >= 100 ? Number(v.toPrecision(2)).toLocaleString('en-US') : v >= 10 ? v.toFixed(0) : v.toFixed(1); };
        if (mx < 1) { var t = mn; mn = 1 / mx; mx = 1 / t; return (mn.toFixed(1) === mx.toFixed(1) ? fx(mn) : fx(mn) + '–' + fx(mx)) + '× below'; }
        return (mn.toFixed(1) === mx.toFixed(1) ? fx(mn) : fx(mn) + '–' + fx(mx)) + '×'; };
      var u3 = gaps.map(function(g){ return g[1] / g[3]; }), u4 = gaps.map(function(g){ return g[1] / g[4]; }),
          sh = gaps.map(function(g){ return g[2] > 0 ? g[1] / g[2] : NaN; });
      var atl = function(k){ return few.indexOf(k) >= 0 ? 'at least ' : ''; };
      head.appendChild(H('b', null, 'Under the full model, the logical error rate per round ' + (Lr.one ? 'of this case' : 'on each family’s fastest machine') + ' is '
        + atl('uniform_0.0001') + rng(u4) + ' the uniform p = 10⁻⁴ estimate, and ' + atl('uniform_0.001') + rng(u3) + ' the p = 10⁻³ one. '));
      if (few.length) head.appendChild(document.createTextNode('(The uniform p = ' + few.map(function(k){ return k.slice(8); }).join(' and ')
        + ' rate has fewer than 20 failing shots, so it enters by its 95% upper bound.) '));
      head.appendChild(document.createTextNode('Shuttling alone (the shaded steps) multiplies it by ' + rng(sh) +
        ' over the same program with free, cold transport.'));
      head.appendChild(document.createTextNode(' Transport heat almost never reaches a gate, because the compiler cools first; '
        + 'its cost is the coolings, 3 ms each, which every ion idles through.'));
    }
    // 1. the ladder
    ladChart(host, {title: 'Logical error rate per round, one factor switched on at a time', ylab: 'logical error rate per round',
      xs: lad.map(function(_, j){ return j; }), xlab: lad.map(short), xrot: true, B: 150, refs: refLines, endLabels: true,
      band: trIdx.length ? [trIdx[0], trIdx[trIdx.length - 1]] : null, bandLabel: 'shuttling',
      series: fams.map(function(f){ return {name: f, col: D.series[f], vals: lad.map(function(s){ return Lr.fams[f].r[s.k]; })}; }),
      tip: function(j){ var s = lad[j], f1 = s.on.length ? fac[s.on[s.on.length - 1]] : null;
        tip.appendChild(H('b', null, s.lab));
        if (f1 && s.k !== 'program') tip.appendChild(H('div', 'm', f1.about));
        fams.forEach(function(f){ var r = Lr.fams[f].r, prev = j ? r[lad[j - 1].k] : null;
          tip.appendChild(ladRow(f, D.series[f], ladTxt(r[s.k]) + (prev ? '  ' + ladX(r[s.k], prev) : ''))); });
        tip.appendChild(H('div', 'm', 'logical error rate per round; × is the change from the step before')); }});
    // 2. leave one out: what each factor multiplies the full model's rate by
    var rows = loo.concat(rec);
    ladChart(host, {title: 'What each factor multiplies the full model’s rate by (the full model, divided by it without the factor)',
      ylab: '× the logical error rate', raw: true, xs: rows.map(function(_, j){ return j; }), B: 150, R: 120,
      xlab: rows.map(looLab), xrot: true, dots: true,
      fmt: function(v){ return '×' + (+v.toPrecision(2)); },
      band: (function(){ var t = rows.map(function(s, j){ return looTr(s) ? j : -1; }).filter(function(j){ return j >= 0; });
        return t.length ? [t[0], t[t.length - 1]] : null; })(), bandLabel: 'shuttling',
      refs: [{v: 1, label: '×1: no effect'}], refRight: true,
      series: fams.map(function(f){ var r = Lr.fams[f].r;
        return {name: f, col: D.series[f], vals: rows.map(function(s){ var a = ladRate(r[full]), b = ladRate(r[s.k]); return a > 0 && b > 0 ? a / b : null; })}; }),
      tip: function(j){ var s = rows[j]; tip.appendChild(H('b', null, s.lab));
        fams.forEach(function(f){ var r = Lr.fams[f].r; tip.appendChild(ladRow(f, D.series[f], ladX(r[full], r[s.k]) + '  (' + ladTxt(r[s.k]) + ')')); });
        tip.appendChild(H('div', 'm', 'the full model’s rate over the rate without it; in brackets, the rate without it')); }});
    fams.forEach(function(f){
      var s = H('span'), sw = E('svg', {width: 12, height: 12}); sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f + ': ' + Lr.fams[f].n + (Lr.fams[f].T ? ', ' + ms(Lr.fams[f].T) + ' ms a round' : '')));
      key.appendChild(s);
    });
    var hol = H('span'), hs = E('svg', {width: 12, height: 12}); hs.appendChild(E('circle', {cx: 6, cy: 6, r: 4, fill: '#fff', stroke: GREY, 'stroke-width': 2}));
    hol.appendChild(hs); hol.appendChild(document.createTextNode('no failing shot: its 95% upper bound')); key.appendChild(hol);
    // 3. the table
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    hd.appendChild(H('th', null, 'step'));
    fams.forEach(function(f){ hd.appendChild(H('th', null, f + ', ' + Lr.fams[f].n)); });
    t.appendChild(hd);
    function sec(txt){ var tr = H('tr', 'g3l-sec'), td = H('td', null, txt); td.colSpan = fams.length + 1; tr.appendChild(td); t.appendChild(tr); }
    function line(s, prevKey, cmp){
      var tr = H('tr'), td = H('td', 'g3l-step', s.lab);
      if (s.on.length && fac[s.on[s.on.length - 1]] && fac[s.on[s.on.length - 1]].tr && s.kind === 'ladder') td.className += ' g3l-tr';
      tr.appendChild(td);
      fams.forEach(function(f){ var r = Lr.fams[f].r, v = r[s.k], cell = H('td', 'n'), why = (Lr.fams[f].x || {})[s.k];
        cell.appendChild(document.createTextNode(why ? 'not compiled' : ladTxt(v)));
        if (why) cell.appendChild(H('small', 'iv', 'breaks ' + why));
        if (v && v[3] > 0) cell.appendChild(H('small', 'iv', sci(v[1]) + ' to ' + sci(v[2]) + ' · ' + v[3] + '/' + Number(v[4]).toLocaleString()));
        var x = cmp ? cmp(r, s) : (prevKey ? ladX(v, r[prevKey]) : '');
        if (x) cell.appendChild(H('small', 'g3l-x', x));
        if (v && v[5] != null) cell.appendChild(H('small', 'iv', ms(v[5]) + ' ms a round' +
          (v[6] != null ? ' · ' + v[6] + ' coolings' : '') + (v[7] != null ? ' · gate n̄ ' + (+v[7].toPrecision(2)) : '')));
        tr.appendChild(cell); });
      t.appendChild(tr);
    }
    sec('Uniform references (the logical circuit)');
    refs.forEach(function(s){ line(s, null); });
    sec('The ladder: each step adds one factor (× against the step before)');
    lad.forEach(function(s, j){ line(s, j ? lad[j - 1].k : null); });
    sec('Leave one out: the full model without one factor (×: the full model against it)');
    loo.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); });
    if (rec.length) { sec('Compiled again: the cooling pass sees the change, so the coolings it no longer needs are gone (×: the full model against it)');
      rec.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); }); }
    tw.appendChild(t); tb.appendChild(tw);
    tb.appendChild(H('p', 'g3r-why', 'Every rate is per round over ' + Lr.rounds + ' rounds, decoded by ' + (Lr.decoder || 'the release’s decoder') +
      '; under each rate, its 95% interval and failing shots, the change, and the time per round of the program as that step prices it.'));
    // 4. the shuttling speed
    var S = Lr.speed; if (!S) return;
    sbox.hidden = false;
    var sf = fams.filter(function(f){ return S.fams[f]; });
    var vlab = S.v.map(String);
    ladChart(shost, {title: 'Logical error rate per round against the shuttling speed: full model (solid), free and cold transport (dashed)',
      ylab: 'logical error rate per round', xs: S.v, xlog: true, xlab: vlab, xtitle: 'shuttling speed along a rail, m/s', R: 90, endLabels: true,
      series: [].concat.apply([], sf.map(function(f){ return [{name: f, col: D.series[f], vals: S.fams[f].full},
                                                             {name: '', col: D.series[f], vals: S.fams[f].free, dash: true}]; })),
      tip: function(j){ tip.appendChild(H('b', null, S.v[j] + ' m/s'));
        sf.forEach(function(f){ var a = S.fams[f].full[j], b = S.fams[f].free[j];
          tip.appendChild(ladRow(f, D.series[f], ladTxt(a) + (a && b ? '  shuttling ' + ladX(a, b) : ''))); });
        tip.appendChild(H('div', 'm', 'full model; “shuttling ×” is the full model over free, cold transport at this speed')); }});
    ladChart(shost, {title: 'Time per syndrome round against the shuttling speed', ylab: 'ms per round', raw: true, H: 260,
      xs: S.v, xlog: true, xlab: vlab, xtitle: 'shuttling speed along a rail, m/s', R: 90, endLabels: true,
      fmt: function(v){ return String(+v.toPrecision(3)); },
      series: sf.map(function(f){ return {name: f, col: D.series[f], vals: S.fams[f].full.map(function(r){ return r && r[5]; })}; }),
      tip: function(j){ tip.appendChild(H('b', null, S.v[j] + ' m/s'));
        sf.forEach(function(f){ var r = S.fams[f].full[j]; tip.appendChild(ladRow(f, D.series[f], r && r[5] ? ms(r[5]) + ' ms' : 'not run')); }); }});
    sf.forEach(function(f){ var s = H('span'), sw = E('svg', {width: 12, height: 12}); sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f + ': ' + S.fams[f].n)); skey.appendChild(s); });
    skey.appendChild(H('span', null, 'Each speed is a new compile: the cooling pass reads the heat, so the program changes with the speed. '
      + 'In the paper’s table a shuttle’s heat is the background’s over its time (κ_lin = Γ_bg / v), so a faster shuttle is never '
      + 'hotter here; measured shuttles heat more at high speed (0.36 quanta at 35 m/s, Sterk et al.), which the table does not model.'));
  }
"""
