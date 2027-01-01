"""Goal 3's noise runs on board/goal3/: the gap between the logical error rate a uniform noise model
predicts and the one the paper's full error model gives, and what each factor of that model costs
(goals/goal3/ladder.py, `qccd.qec.noise_ladder`).

The views of `goals/goal3/results/ladder/<code>.jsonl`, for every code side by side (one small panel a
code) or for one code at full size, with its cases and its table:

* the gap: each family's case under the full model against the uniform model of a resource estimate
  (p = 1e-3 and 1e-4);
* one factor at a time: how much each factor multiplies the full model's rate, from the full model with
  that one factor switched off.  No order: the factors are never accumulated (the user, 2026-12-12);

The shuttling speed has a section of its own (`SPEED_SECTION`, `speed_data`): every case of every code
compiled again with its rails at 1, 2, 8 and 16 m/s besides the study's 4 m/s, sampled under the full model
by the noise campaign, each code's logical error rate and time per round against the speed.

The section is part of the Goal 3 page's script (`SCRIPT` in goal3.py inlines `JS` and calls
`ladder(c)` when a code is drawn), so it uses the page's own chart helpers and tooltip.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["data", "case_file", "write_files", "speed_axis", "speed_data", "SECTION", "SPEED_SECTION", "JS", "CSS"]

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


def shown() -> tuple[list, str]:
    """The runs the page shows, in its order, and the full model's key among them: the logical circuit's
    models, the full model, the full model less one factor, and the cases compiled again."""
    from ..qec import noise_ladder as L
    steps = L.steps()
    return steps + L.leave_one_out() + L.recompiles(), next(s.key for s in steps if s.kind == "full")


def data(code: str, fams: list[str]) -> dict | None:
    """The code's noise runs for the page, or None when they have not been made."""
    from ..qec import noise_ladder as L
    every = _rows(RESULTS / f"{code}.jsonl")
    rows = [r for r in every if r.get("status") == "ok"]
    # compiled only, nothing sampled on one computer (goal3-ladder@5 on): the page fills each rate from the
    # noise campaign's pooled results (`ladPool` in JS), so a run here has its time and its heat and no rate
    pooled = not rows
    rows = rows or [r for r in every if r.get("status") == "prepared"]
    if not rows:
        return None
    # (a step that could not be compiled is told by `_family_cases`)
    steps, full = shown()
    keys = {s.key for s in steps}
    out_f = _family_cases(rows, every, fams, keys, full)
    if not out_f:
        return None
    out = {"steps": [{"k": s.key, "lab": s.label, "tr": s.track, "ref": s.reference, "kind": s.kind} for s in steps],
           "full": full,
           "factors": [{"k": f.key, "lab": f.label, "about": f.about, "tr": f.transport} for f in L.FACTORS],
           "fams": out_f, "rounds": next(iter(rows))["rounds"],
           "decoder": (next(iter(rows)).get("ladder_budget") or {}).get("decoder", ""),
           **({"pooled": True} if pooled else {})}
    # the same case of a family as a revision compiled it again: its own runs (`rev`: the revision -> family -> case)
    rev = {}
    for rid in revisions():
        every2 = _rows(_revised(rid) / f"{code}.jsonl")
        got = _family_cases([r for r in every2 if r.get("status") in ("ok", "prepared")], every2, list(out_f), keys,
                            full, {f: x["n"] for f, x in out_f.items()})
        if got:
            rev[rid] = got
    if rev:
        out["rev"] = rev
    return out


def _family_cases(rows: list[dict], every: list[dict], fams: list[str], keys: set, full: str,
                  only: dict | None = None) -> dict:
    """family -> {n, gs, T, r, x}: one case a family, its fastest MS case whose whole ladder is in `rows` (every
    case is in case_file); with `only` (family -> point), that point's.  `every`: the rows with the steps that
    could not be compiled (a recompiled counterfactual that breaks its family's rules), for `x`: why."""
    failed = {(r["family"], r["point"], r["gate_set"], r["step"]): r.get("why", "") for r in every
              if r.get("status") == "compile_failed"}
    by: dict = {}
    for r in rows:                                     # the last row of a (case, step) wins
        by.setdefault(r["family"], {}).setdefault((r["point"], r["gate_set"]), {})[r["step"]] = r
    out_f: dict = {}
    for fam in fams:
        cases = {k: v for k, v in (by.get(fam) or {}).items() if k[1] == "ms" and full in v
                 and (only is None or only.get(fam) == k[0])}
        if not cases:
            continue
        (point, gs), mine = min(cases.items(), key=lambda kv: (next(iter(kv[1].values())).get("T_round_ms_final")
                                                               or float("inf"), kv[0][0]))
        any_row = next(iter(mine.values()))
        out_f[fam] = {"n": point, "gs": gs, "T": any_row.get("T_round_ms_final"),
                      "r": {k: _rate(r) for k, r in mine.items() if k in keys},
                      "x": {k[3]: w.split(": ", 1)[-1] for k, w in failed.items() if k[:3] == (fam, point, gs)}}
    return out_f


def _revised(rid: str) -> Path:
    """The folder of the noise runs of the cases a revision compiled again (a revision of the campaign the noise
    campaign takes apart): results/ladder/revised/<revision>/<code>.jsonl, the rows `ladder.py run --final
    results/revised/<revision> --rows results/ladder/revised/<revision>` wrote for the revised programs.  The index
    names the noise campaign that samples them (`revised`: the revision -> {campaign, codes}, `ladder_campaign.py
    build --revises`), and the page draws them in the place of the runs of the cases the revision compiles again,
    once it draws the revised cases (JS's ladRev)."""
    return RESULTS / "revised" / rid


def revisions() -> list[str]:
    """The revisions whose noise runs the index publishes (`revised`) and whose rows are here."""
    ix = _index() or {}
    return [r for r in (ix.get("revised") or {}) if _revised(r).is_dir()]


def sampled(code: str) -> bool:
    """Whether any step of the code's ladder was sampled here (a code compiled only, for the campaign to sample, has none)."""
    return any(r.get("status") == "ok" for r in _rows(RESULTS / f"{code}.jsonl"))


def case_file(code: str) -> dict | None:
    """Every case of the code's noise runs, both gate sets, for the page to fetch when a reader asks
    (board/goal3/ladder/<code>.json): `cases["<point>|<gate set>"] = {f, T, r: {run: rate}, x}` over the
    runs the page shows (`shown`; `full` is the full model's key).  The shuttling speed's runs are in the
    page itself (`speed_data`)."""
    steps, full = shown()
    keys = {s.key for s in steps}
    every = [r for r in _rows(RESULTS / f"{code}.jsonl") if r.get("step") in keys]
    # a code compiled only: its runs' times and heat, for the page to fill with the campaign's rates (`data`)
    pooled = not any(r.get("status") == "ok" for r in every)
    if pooled and not any(r.get("status") == "prepared" for r in every):
        return None

    def cases_of(rows: list[dict], want: tuple) -> dict:
        cases: dict = {}
        for r in rows:
            k = f"{r['point']}|{r.get('gate_set') or 'ms'}"
            c = cases.setdefault(k, {"f": r["family"], "T": r.get("T_round_ms_final"), "r": {}, "x": {}})
            if r.get("status") in want:
                c["r"][r["step"]] = _rate(r)
                c["x"].pop(r["step"], None)
            elif r.get("status") == "compile_failed":
                c["x"][r["step"]] = (r.get("why") or "").split(": ", 1)[-1][:200]
        return cases
    cases = cases_of(every, ("prepared",) if pooled else ("ok",))
    # the cases a revision compiled again: their own runs (`rev`: the revision -> case -> its runs)
    rev = {}
    for rid in revisions():
        got = cases_of([r for r in _rows(_revised(rid) / f"{code}.jsonl") if r.get("step") in keys], ("ok", "prepared"))
        got = {k: c for k, c in got.items() if k in cases}
        if got:
            rev[rid] = got
    rounds = next((r["rounds"] for r in every if r.get("rounds")), None)
    return {"code": code, "rounds": rounds, "full": full, "cases": cases, **({"pooled": True} if pooled else {}),
            **({"rev": rev} if rev else {})}


def sampling_note() -> str:
    """How the runs of "What a uniform noise model misses" were sampled: by everyone, or on one computer."""
    from ..qec.precision import COMPARE_ERRORS
    files = list(RESULTS.glob("*.jsonl"))
    if files and not any(sampled(f.stem) for f in files):
        return (f"Every run is a case of the noise campaign {campaign_id() or ''}, sampled by everyone with the "
                f"release&rsquo;s decoder until its pooled results hold {COMPARE_ERRORS} logical errors from two people. "
                f"A run with a factor off is drawn here once it holds {POOL_MIN} (a rate known to within 20%). Where a run "
                f"is the case&rsquo;s own circuit, its rate is the campaign {campaign_of() or ''}&rsquo;s. A uniform rate "
                "with under 20 failing shots enters a gap by its 95% upper bound, as a lower bound on the gap (&ge;).")
    return ("Each run is sampled with the release&rsquo;s decoder and seed, until 1000 shots fail "
            "or the shot budget runs out. A circuit still short of 1000 was sampled again in more batches with fresh seeds, "
            "once per distinct circuit, and the batches pooled: by up to 3 &times; 10<sup>9</sup> shots, so the uniform "
            "p = 10<sup>&minus;4</sup> estimate at d = 7 rests on 124 failing shots and every other run on at least 1000. "
            "A run with no failing shot is drawn hollow, at its 95% upper bound; a uniform rate with under 20 failing "
            "shots enters a gap by its upper bound, as a lower bound on the gap (&ge;).")


#: the logical errors a pooled run needs before "What a uniform noise model misses" draws it (JS's ladPool)
POOL_MIN = 100


#: the ladder campaign's index (ladder_campaign.py build): (code, point, gate set, step) -> its case
CAMPAIGN_INDEX = RESULTS / "campaign" / "index.json"


def write_files(dst: Path, codes: list[str]) -> list[str]:
    """board/goal3/ladder/: every code's case file, and the ladder campaign's index when there is one.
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
    if CAMPAIGN_INDEX.exists():
        d.mkdir(parents=True, exist_ok=True)
        (d / "campaign.json").write_text(CAMPAIGN_INDEX.read_text(encoding="utf-8"), encoding="utf-8")
        out.append("ladder/campaign.json")
    return out


#: the noise panel's groups of factors: a factor's group, by its key
FACTOR_GROUPS = (("gate", "Gates and readout"), ("idle", "Idling"), ("time", "Shuttling: time"),
                 ("heat", "Shuttling: heat"))
def _group(f) -> str:
    if f.transport:
        return "heat" if f.key.endswith("_heat") else "time"
    return "idle" if f.key in ("idle_dephasing", "idle_leakage", "background_heat") else "gate"


def graded_noise() -> str:
    """The model the board's campaign is graded under (the page's cost table names it)."""
    from . import goal3_costs
    return goal3_costs.NOISE_ID


#: the model and table of a noise campaign whose index names none: every one before 2026-12-17
#: (goal3-ladder@1 to @4) ran on qccd-noise@6, its leakage folded, on qccd-physics@6
LEGACY_LADDER = {"noise": "qccd-noise@6", "physics": "qccd-physics@6"}


def _index() -> dict | None:
    try:
        return json.loads(CAMPAIGN_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ladder_noise() -> str:
    """The model the noise runs and the speed runs are under: the one the ladder takes apart, as the noise
    campaign's index names it (an index that names none is from before 2026-12-17: `LEGACY_LADDER`).  With
    no noise campaign, the model a new one is built on."""
    idx = _index()
    if idx is None:
        from ..qec.noise_ladder import FULL_NOISE
        return FULL_NOISE
    return idx.get("noise") or LEGACY_LADDER["noise"]


def ladder_physics() -> str:
    """The physics table the noise runs are on, as `ladder_noise` finds their model."""
    idx = _index()
    if idx is None:
        from . import goal3_costs
        return goal3_costs.LADDER_PHYSICS_ID
    return idx.get("physics") or LEGACY_LADDER["physics"]


def leakage_note() -> str:
    """What the runs do with a leak: sampled (a model that leaks, qccd-noise@8 on) or folded (qccd-noise@6)."""
    from ..evalset import load
    if "LEAKAGE" in load(ladder_noise()).text():                   # a LEAKAGE channel: Clifft samples it
        return ("Leakage is sampled with Clifft, as the graded model samples it: a leaked ion skips its gates, its "
                "gate partner is disturbed instead, it reads out at random, and the cooling before its next gate "
                "repumps it. The decoder&rsquo;s prior folds each leak into depolarizing noise.")
    return ("Leakage is folded into depolarizing noise (" + ladder_noise() + ", App. B). The table&rsquo;s leakage "
            "with repump, skipped gates and random readout is sampled by the graded model, not in these runs.")


def menu() -> dict:
    """The noise panel (goal3.py): the full model, and one factor at a time against it, in no order (the
    user, 2026-12-12: "we only allow one feature at a time, instead of accumulating features. And then
    the most important one is full feature").

    `full` is the full model (the graded one, `graded_noise`): the panel's first choice and its default.
    `off` are the others, a choice a factor: the full model with exactly that factor switched off
    ({k, f, name, about, g, lab}: the run's key in every case's ladder, the factor, its name and its row of
    the paper's table, its group of `groups`, and the model's name).  `shuttling` is the one choice that
    is a group: the full model with every shuttling factor off at once, the paper's own question.  Every
    choice is a circuit of its own, sampled on its own, for every case, so none is without runs.

    Why a factor is switched off and not on: a factor alone, over gate and readout errors, cannot show
    what shuttling costs.  Time and heat are no error channels: time costs through idle dephasing, idle
    leakage and background heating, heat through the two-ion gate.  So the program with only its gate and
    readout errors and one shuttling factor is the program with only its gate and readout errors, byte
    for byte (`tests/test_noise_ladder.py`).

    `factors` are the model's factors, for the table of the error model; `uniform`, `recompile` and `speed`
    are the models that are not the hardware model on the fixed program: the logical circuit's, the cases
    compiled again without heat, and the cases compiled again at another shuttling speed."""
    from ..qec import noise_ladder as L
    by = {f.key: f for f in L.FACTORS}
    off = []
    for s in L.leave_one_out():
        if s.key == "-transport":
            continue
        f = by[s.key[1:]]
        off.append({"k": s.key, "f": f.key, "name": f.label, "about": f.about, "g": _group(f), "lab": s.label})
    return {"groups": [list(g) for g in FACTOR_GROUPS],
            "full": {"k": "full", "lab": f"The full model: every factor ({graded_noise()}, the graded model)"},
            "off": off,
            "shuttling": {"k": "-transport", "name": "All of shuttling",
                          "about": "every shuttling factor at once: transport takes no time and leaves no heat",
                          "lab": "Full model with free, cold transport: every shuttling factor off"},
            "factors": [{"k": f.key, "lab": f.label, "about": f.about, "g": _group(f)} for f in L.FACTORS],
            "uniform": [[s.key, s.label] for s in L.steps() if s.track != "program"],
            "recompile": [[s.key, s.label] for s in L.recompiles()],
            "speed": [[s.key, f"{s.speed_m_s:g} m/s"] for s in L.speeds()]}


def levels() -> list[dict]:
    """The noise experiments as a hierarchy, coarse to fine (the user, 2026-12-12: "Hierarchical analysis
    of what each part of noise model affect each architecture"): the joint-contribution page (goal3_tasks.py)
    lists the ladder campaign's cases level by level, and fills the levels in this order.

        1  the uniform baselines: the logical circuit under a resource estimate's model
        2  one factor at a time: the full model with one factor switched off, and with all of shuttling off
        3  compiled again: the counterfactuals a fixed program cannot show
        4  the shuttling speed: every case compiled again with its rails at another speed (the project lead,
           2026-12-13: the speed sweep "should also be part of joint contribution and progress bar")

    Each level is {n, title, about, steps}: `steps` are the ladder's step keys, each on one level.  A case
    of the campaign stands for every step that comes to its circuit, so its level is its lowest step's."""
    from ..qec import noise_ladder as L
    uniform = [s.key for s in L.steps() if s.track != "program"]
    one = [s.key for s in L.leave_one_out()]
    return [
        {"n": 1, "title": "Uniform baselines", "steps": uniform,
         "about": "Each code’s logical circuit under the model a resource estimate takes: one probability on "
                  "every location, and each operation’s own table probability. The reference every architecture "
                  "is compared with."},
        {"n": 2, "title": "One factor at a time", "steps": one,
         "about": "Each architecture point’s compiled program under the full model with one factor switched "
                  "off, a case a factor, and with all of shuttling off. Against the full model, which Experiment 1 "
                  "samples, each says what that factor costs that architecture, whatever the order."},
        {"n": 3, "title": "Compiled again", "steps": [s.key for s in L.recompiles()],
         "about": "What a fixed program cannot show: each case compiled again on a machine whose transport leaves "
                  "no heat, and on one with no heat at all. Both programs cool less, and cooling also brings leaked "
                  "ions back, so these are not the cost of heat alone."},
        {"n": 4, "title": "The shuttling speed", "steps": [s.key for s in L.speeds()],
         "about": "Each case compiled again with its rails run at " + ", ".join(f"{s.speed_m_s:g}" for s in L.speeds()[:-1])
                  + f" and {L.speeds()[-1].speed_m_s:g} m/s instead of the study’s {L.STUDY_SPEED:g} m/s, under the full model. The program changes "
                  "with the speed, because the cooling pass reads the heat. Experiment 1 is the study’s own speed."},
    ]


def campaign_id() -> str | None:
    """The ladder campaign the page reads, when one was built (its index names it)."""
    if not CAMPAIGN_INDEX.exists():
        return None
    return json.loads(CAMPAIGN_INDEX.read_text(encoding="utf-8")).get("campaign")


def campaign_of() -> str | None:
    """The campaign the ladder campaign takes apart (its index's `of`): the one whose cases its runs stand
    beside.  The board's own campaign, until the board moves to a new noise model before the ladder does."""
    if not CAMPAIGN_INDEX.exists():
        return None
    return json.loads(CAMPAIGN_INDEX.read_text(encoding="utf-8")).get("of")


def _num(v: float):
    return int(v) if float(v).is_integer() else v


def speed_axis() -> dict:
    """The speeds the sweep draws, slowest first (`v`, m/s), the study's own (`study`), and the ladder's step
    at each (`keys`; None at the study's speed, where the run is the case's own circuit, Experiment 1's)."""
    from ..qec import noise_ladder as L
    v = sorted({*L.SPEEDS, L.STUDY_SPEED})
    keys = {s.speed_m_s: s.key for s in L.speeds()}
    return {"v": [_num(x) for x in v], "study": _num(L.STUDY_SPEED), "keys": [keys.get(x) for x in v]}


def _rate_at(r: dict, rounds: int | None) -> list:
    """[per round, 95% low, 95% high, failing shots, shots] of a row, per round over `rounds`: the page's own
    rounds (the code's d, as every campaign counts them), where the ladder's row counts both memories' (2d)."""
    from ..qec.decode import per_round
    ler = r.get("ler") or {}
    if not rounds or not all(isinstance(ler.get(k), (int, float)) for k in ("ler", "lo", "hi")):
        return _rate(r)[:5]
    return [per_round(ler["ler"], rounds), per_round(ler["lo"], rounds), per_round(ler["hi"], rounds),
            ler.get("errors"), ler.get("shots")]


def speed_data(code: str, rounds: int | None = None) -> dict | None:
    """The shuttling speed's sweep of one code, for the page's speed section and its noise panel: every MS case
    compiled at each speed of `speed_axis`, `{"pts": {point: {f, T, r, x}}}`, or None before the code is
    compiled at the other speeds.

    `T[j]` is the time per round of the case's compile at speed j (at the study's speed, its own program's).
    `r[j]` is a rate sampled on one computer, when there is one: [per round over `rounds` (the page's, the
    code's d), 95% low, 95% high, failing shots, shots], from the ladder's own row, or from the first speed study's (results/ladder/speed/<code>.jsonl)
    when its circuit is the same byte for byte.  The page takes the noise campaign's pooled rate first and
    this only where nobody has sampled the case there.  `x[j]` is why a case did not compile at speed j."""
    ax = speed_axis()
    v = [float(x) for x in ax["v"]]
    full = shown()[1]
    at = {k: j for j, k in enumerate(ax["keys"]) if k}
    at[full] = v.index(float(ax["study"]))
    old = {r["stim_sha256"]: r for r in _rows(RESULTS / "speed" / f"{code}.jsonl")
           if r.get("status") == "ok" and r.get("stim_sha256") and r.get("ler")}

    def pts_of(rows: list[dict]) -> dict | None:
        last: dict = {}
        for r in rows:                                   # the last row of a (case, step) wins
            if (r.get("gate_set") or "ms") == "ms" and r.get("step") in at:
                last[(r["point"], r["step"])] = r
        if not any(step != full for _, step in last):
            return None
        pts: dict = {}
        for (point, step), r in last.items():
            j = at[step]
            e = pts.setdefault(point, {"f": r["family"], "T": [None] * len(v), "r": [None] * len(v)})
            if r.get("status") == "compile_failed":
                e.setdefault("x", {})[str(j)] = (r.get("why") or "").split(": ", 1)[-1][:200]
                continue
            t = r.get("T_round_ms")
            if isinstance(t, (int, float)):
                e["T"][j] = round(t, 4)
            got = r if r.get("status") == "ok" and r.get("ler") else old.get(r.get("stim_sha256"))
            if got:
                e["r"][j] = _rate_at(got, rounds)
        return {p: pts[p] for p in sorted(pts)}
    pts = pts_of(_rows(RESULTS / f"{code}.jsonl"))
    if pts is None:
        return None
    # the cases a revision compiled again, at each speed (`rev`: the revision -> point -> its sweep)
    rev = {}
    for rid in revisions():
        got = pts_of(_rows(_revised(rid) / f"{code}.jsonl")) or {}
        got = {p: e for p, e in got.items() if p in pts}
        if got:
            rev[rid] = got
    return {"pts": pts, **({"rev": rev} if rev else {})}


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
.g3-panel .ln.thin{stroke-width:1.1;opacity:.42}
.g3 .g3-spd-st{font:14px/1.55 var(--sans);color:var(--ink);margin:4px 0 10px}
.g3 .g3-spd-st b{font-weight:600}
.g3 table.g3-spd-t td.n small{display:block}
.g3 table.g3-spd-t td.n.no{color:var(--ink2)}
"""


SECTION = (
    '<section id="g3-ladbox" hidden>'
    '<h2 id="gap" data-n="3">What a uniform noise model misses</h2>'
    '<p class="g3-ref">__GAP_REF__</p>'
    '<p class="g3-lead">Resource estimates put one probability p on every operation. Here each family&rsquo;s '
    "fastest machine is sampled under that uniform model, under the paper&rsquo;s full error model, and under "
    "the full model with one factor switched off at a time. The shaded factors are what shuttling costs.</p>"
    '<h3 id="gap-size">The size of the gap, every code</h3>'
    '<p class="g3-spd-st" id="g3-lad-st" aria-live="polite"></p>'
    '<div id="g3-lad-sum"></div>'
    '<div class="g3-panels" id="g3-lad-bars"></div>'
    '<h3 id="gap-origin">Where the gap comes from, factor by factor</h3>'
    '<div class="g3-panels" id="g3-lad-heat"></div>'
    '<h3 id="gap-code">Every code, one factor at a time</h3>'
    '<p class="g3-lead">What each factor multiplies the full model&rsquo;s rate by, every code side by side. Pick '
    "a code for its cases, its table and its charts at full size.</p>"
    '<div class="g3l-pickrow" id="g3-lad-codes" role="group" aria-label="Code"></div>'
    '<div id="g3-lad-all"><div id="g3-lad-all-key"></div><div class="g3-panels g3l-multi" id="g3-lad-multi"></div>'
    '<p class="g3r-why" id="g3-lad-all-note"></p></div>'
    '<p class="g3l-none" id="g3-lad-none" hidden></p>'
    '<div id="g3-lad-code">'
    '<p class="g3l-pick"><label>Case: <select id="g3-lad-case" data-hint="goal3:ladcase"></select></label> '
    '<span id="g3-lad-case-note"></span></p>'
    '<p class="g3l-head" id="g3-lad-head"></p>'
    '<div class="g3-panels" id="g3-lad"></div><div class="g3-key" id="g3-lad-key"></div>'
    '<details><summary>Every run as a table</summary><div id="g3-lad-table"></div></details></div>'
    "<details><summary>How these runs are made</summary>"
    "<p><b>The logical circuit.</b> The code&rsquo;s own CNOT circuit, each operation scheduled "
    "as soon as its qubits are free. Under the uniform model every gate, readout, reset and idle qubit in a layer "
    "takes probability p: DEPOLARIZE1 or DEPOLARIZE2 after a gate, a flip on a readout or after a reset, and "
    "DEPOLARIZE1 on every idle qubit. The models are the uniform one at p = 10<sup>&minus;3</sup> and "
    "10<sup>&minus;4</sup>, the uniform one at the Helios two-qubit gate&rsquo;s p = 6.74 &times; "
    "10<sup>&minus;4</sup>, and each operation at its own probability from the paper&rsquo;s table, with no "
    "idle noise.</p>"
    "<p><b>The compiled program.</b> The program each case compiled to in the final run, on its machine. Under "
    "the full model its circuit is the campaign&rsquo;s circuit, byte for byte. Every other run switches exactly "
    "one factor off and leaves the rest on. The noise channels (gate leakage, crosstalk, idle dephasing and idle "
    "leakage) are switched in the noise text. Time and heat are switched on the priced machine: rails at 4 m/s, "
    "split and merge, in-chain swap, cooling, junction heat, and the background&rsquo;s 29 quanta a second. A "
    "linear shuttle has no heat row of its own: in the paper&rsquo;s table its &kappa;<sub>lin</sub>d = "
    "&Gamma;<sub>bg</sub>d/v is background heating over the shuttle&rsquo;s time, so it goes with &ldquo;shuttle "
    "time&rdquo;.</p>"
    "<p><b>Why one factor off, and not one factor on.</b> Time and heat are not error channels. Time costs "
    "through idle dephasing, idle leakage and background heating; heat costs at the two-ion gate. So a program "
    "charged only its gate and readout errors and one shuttling factor is the same circuit as without that "
    "factor, byte for byte: a shuttling factor alone shows nothing. Switched off the full model, each factor "
    "shows where it acts. The factors have no order, and none is added to another; taken off one at a time, "
    "they do not multiply to the whole gap.</p>"
    "<p><b>Why the heat factors change nothing.</b> The compiler cools before any two-ion gate whose ions exceed "
    "n&#772; = 1, the paper&rsquo;s policy (its Fig. 3). A split and a merge alone leave 2 quanta, so nearly every "
    "gate after a transport is cooled first, and the heat a gate meets is about 10<sup>&minus;3</sup> quanta. "
    "On the fixed program, heat therefore costs nothing at the gate. Its whole cost is the coolings, 3 ms each: "
    "the &ldquo;cooling time&rdquo; factor.</p>"
    "<p><b>Compiled again.</b> Two more cases are compiled again: one on a machine whose transport leaves no "
    "heat, one with no heat at all. The cooling pass then drops the coolings it no longer needs. Each is judged "
    "by the full model on its own machine. Cold transport need not help. With the background&rsquo;s heat still "
    "on, the compiler cools only when a gate&rsquo;s ions near n&#772; = 1. Such a gate pays up to 9.5 &times; "
    "10<sup>&minus;4</sup> more (Eq. 2), more than the cooled gate&rsquo;s own error. The frequent coolings that "
    "transport heat forces keep the gates cold.</p>"
    "<p><b>These two runs are not the cost of heat alone.</b> A cooling also brings a leaked ion back to its "
    "qubit. With no heat every program cools once in all, against 24 to 2,855 times under the full model, so a leaked "
    "ion stays leaked, and most cases then do worse than under the full model. The d = 5 surface code on c2lr7x7, "
    "for one, fails in 8.8 &times; 10<sup>&minus;4</sup> of its shots without heat and in 1.2 &times; "
    "10<sup>&minus;4</sup> under the full model. With every leak folded into depolarizing noise instead, nothing is "
    "left to bring back, and the two are about equal: 0.92 and 1.0 &times; 10<sup>&minus;4</sup>. Read "
    "&ldquo;no heat&rdquo; as &ldquo;no heat and almost no cooling&rdquo;; what heat costs a fixed program is "
    "above. Cold transport cools less too, so part of its rise is leakage as well.</p>"
    "<p><b>Helios in these two runs.</b> Helios&rsquo;s own rule HS7 asks for a cooling after every move, however "
    "cold the ions are, so under it no cooling could be dropped. In these two runs only, Helios is held to the heat "
    "budget every other architecture has (R7: n&#772; at most 1 as a two-qubit gate starts), with the pair still "
    "alone in its zone. Every other Helios result keeps HS7. These cases were added on 2026-12-24, in the campaign "
    "goal3-ladder-helios@1.</p>"
    "<p><b>What is held fixed.</b> The program is fixed, including the coolings it compiled with (the "
    '<a href="#speed">shuttling speed</a> compiles each case again at each speed, because the cooling pass reads '
    "the heat). __LEAKAGE__</p>"
    "<p><b>Sampling.</b> __SAMPLING__</p>"
    "</details></section>"
)


#: the study page's section on the shuttling speed, under its heading (goal3.py): every code's logical error
#: rate and time per round against the speed, every case compiled again at each speed (`speed_data`), its
#: rates pooled by the noise campaign
SPEED_SECTION = (
    '<div id="g3-speed">'
    '<p class="g3-lead">How fast must the ions move? Every architecture point of every code is compiled again with '
    "its rails run at 1, 2, 8 and 16 m/s, besides the study&rsquo;s 4 m/s, and sampled under the full model. A "
    "faster rail shortens the round, so every ion idles less. Each speed is a program of its own, because the "
    "cooling pass reads the heat.</p>"
    '<p class="g3-spd-st" id="g3-spd-st" aria-live="polite"></p>'
    '<div class="g3l-pickrow" id="g3-spd-codes" role="group" aria-label="Code"></div>'
    '<div class="g3l-pickrow" id="g3-spd-what" role="group" aria-label="Plot"></div>'
    '<div id="g3-spd-key"></div>'
    '<div class="g3-panels" id="g3-spd"></div>'
    '<p class="g3r-why" id="g3-spd-note"></p>'
    '<div id="g3-spd-sum"></div>'
    '<details id="g3-spd-tbox"><summary>Every case at every speed, as a table</summary><div id="g3-spd-table"></div></details>'
    "<details><summary>How the speed runs are made</summary>"
    "<p><b>The machine.</b> Each rail takes its own length over the speed: 187.5 &micro;m from a C2LR or Grid trap "
    "to its junction, 150 &micro;m between two WISE gate zones and 200 &micro;m to a junction zone, 250 to 450 "
    "&micro;m between Cyclone traps, 106 &micro;m a step round Helios&rsquo;s ring. Junction crossings, splits, "
    "merges and swaps keep their own sources&rsquo; times. In the paper&rsquo;s table a shuttle&rsquo;s heat is "
    "the background&rsquo;s over its time (&kappa;<sub>lin</sub>d = &Gamma;<sub>bg</sub>d/v), so a faster rail is "
    "never hotter here. Measured shuttles heat more at high speed (0.36 quanta at 35 m/s, Sterk et al. 2022), "
    "which the table does not model.</p>"
    "<p><b>The program.</b> Each case is compiled again at each speed, with the same compiler and rules as at "
    "4 m/s. The cooling pass reads the heat, so the coolings change with the speed. Each program is judged by "
    "the full model on its own machine. At 4 m/s the case is the study&rsquo;s own (Experiment 1). The speed "
    "cases are compiled to the MS gate set.</p>"
    "<p><b>Sampling.</b> Every speed case is a case of the noise campaign, sampled by everyone the way Experiment "
    "1&rsquo;s cases are, until its pooled results hold the precision standard&rsquo;s logical errors from two "
    "people. Before that, a hollow mark is preliminary. Where nobody has sampled a case in the campaign yet, its "
    "rate is the one a single computer sampled, when there is one.</p>"
    "</details></div>"
)


JS = r"""
  // ---- the noise runs (qccd/site/goal3_ladder.py): the uniform model, the paper's full model, and the full
  // model with one factor off at a time
  function ladRate(r){ return r ? (r[3] > 0 ? r[0] : r[2]) : null; }          // no failing shot: the 95% upper bound
  function ladTxt(r){ if (!r) return 'not run'; if (!(ladRate(r) > 0)) return 'not enough results yet'; return (r[3] > 0 ? '' : '< ') + sci(r[3] > 0 ? r[0] : r[2]); }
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
    if (o.vline) {                                       // one x marked: the study's own speed
      svg.appendChild(E('line', {x1: x(o.vline.j), x2: x(o.vline.j), y1: T, y2: Hh - B, 'class': 'refl'}));
      svg.appendChild(E('text', {x: x(o.vline.j) + 4, y: T + 10, 'class': 'refl-l'}, o.vline.label));
    }
    (o.refs || []).forEach(function(r){
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(r.v), y2: y(r.v), 'class': 'refl'}));
      svg.appendChild(o.refRight ? E('text', {x: W - R + 6, y: y(r.v) + 3.5, 'class': 'refl-l'}, r.label)
                                 : E('text', {x: L + 6, y: y(r.v) - 4, 'class': 'refl-l'}, r.label));
    });
    var hair = E('line', {x1: 0, x2: 0, y1: T, y2: Hh - B, 'class': 'xh'}); svg.appendChild(hair);
    var ends = [], named = o.series.filter(function(s){ return s.name; }).length;
    o.series.forEach(function(s, si){
      var ps = [], dx = o.dots ? (si - (o.series.length - 1) / 2) * Math.min(7, (x(1) - x(0)) * 0.7 / o.series.length) : 0;
      // a mark is solid unless the series says otherwise (s.solid), or its rate has no failing shot
      s.vals.forEach(function(v, j){ var u = val(v); if (u > 0) ps.push([x(j) + dx, y(u), s.solid ? !!s.solid[j] : o.raw || v[3] > 0]); });
      if (ps.length > 1 && !o.dots) svg.appendChild(E('path', {d: 'M' + ps.map(function(p){ return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join('L'),
        'class': 'ln' + (s.dash ? ' dash' : '') + (s.thin ? ' thin' : ''), stroke: s.col}));
      ps.forEach(function(p){ var rr = s.thin ? 0.55 : 1; svg.appendChild(p[2]
        ? E('circle', {cx: p[0], cy: p[1], r: 4.5 * rr, fill: s.col, 'class': 'mk', opacity: s.thin ? 0.55 : 1})
        : E('circle', {cx: p[0], cy: p[1], r: 4 * rr, fill: '#fff', stroke: s.col, 'stroke-width': s.thin ? 1.2 : 2, opacity: s.thin ? 0.55 : 1})); });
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

  // ---- the gap factor as bars: full model / uniform estimate, every code (grouped)
  function gapFmt(v){ if (!(v > 0)) return '–'; return v >= 100 ? '×' + Number(v.toPrecision(2)).toLocaleString('en-US')
    : v >= 1 ? '×' + (v >= 10 ? v.toFixed(0) : v.toFixed(1)) : '÷' + (1 / v >= 10 ? (1 / v).toFixed(0) : (1 / v).toFixed(1)); }
  function gapShort(v){ return v >= 1000 ? Number((v / 1000).toPrecision(2)) + 'k' : gapFmt(v).replace('×', ''); }
  function gapFirm(r){ return r && r[3] >= 20 ? r[0] : r ? r[2] : null; }   // under 20 failing shots: the 95% upper bound
  function gapLower(r){ return !!r && r[3] < 20; }
  // the noise campaign's rates in the runs of a code compiled only (c.ladder.pooled, goal3_ladder.data): a run's
  // case by the campaign's index; where the run is the case's own circuit, the base campaign's rate in its gate set.
  // A factor's run waits for POOL_MIN logical errors; the logical circuit's enter by their bound when they have few
  var POOL_MIN = __POOL_MIN__;
  function ladPoolRate(c, n, gs, k){
    var X = LADX && LADX.codes && LADX.codes[c.code], R = LADR && LADR.rates, log = nLogical(k); if (!X || !R) return null;
    // a revised case's runs are its revision's noise campaign's (ladRev), and their full run the revised case's
    var V = log ? null : ladRev(c.code, n, gs); if (V) R = V.R;
    var id = log ? (X.uniform || {})[k] : (((V ? V.ix : (X.points || {})[n]) || {})[gs] || {})[k], q = null;
    if (id === 'base') {
      var b = ladKase(c.code, n, gs), vs = b ? C.variants(b) : [];
      var v = vs.filter(function(x){ return (x.gate_set || 'ms') === gs && (x.reference || (x.decoder || {}).name === (vs[0].decoder || {}).name); })[0];
      if (v && v.st.shots) q = [v.st.pr, v.st.lo, v.st.hi, v.st.errors, v.st.shots];
    } else { var r = id && R[id] && R[id][log ? 'ms' : gs]; if (r && r[0]) q = [r[2], r[3], r[4], r[1], r[0]]; }
    return q && (log || q[3] >= POOL_MIN) ? q : null;
  }
  function ladPool(){
    if (!CAMP || !LADX || !LADR || !ladBase()) return;
    ladRevise();
    function put(c, n, gs, r){ Object.keys(r).forEach(function(k){ var q = ladPoolRate(c, n, gs, k);
      for (var i = 0; i < 5; i++) r[k][i] = q ? q[i] : null; }); }
    D.codes.forEach(function(c){
      if (!c.ladder || !c.ladder.pooled) return;
      c.ladder.rounds = c.rounds;                                // every campaign's rate is per round over the code's d
      Object.keys(c.ladder.fams).forEach(function(f){ var x = c.ladder.fams[f]; put(c, x.n, x.gs, x.r); });
      var F = LADF[c.code]; if (!F || !F.pooled) return;
      F.rounds = c.rounds;
      Object.keys(F.cases).forEach(function(key){ var p = key.split('|'); put(c, p[0], p[1], F.cases[key].r); });
    });
  }
  // the campaign's one-factor-off cases: how many are finished, for everyone
  function ladStatus(el){
    el.textContent = '';
    if (!D.codes.some(function(c){ return c.ladder && c.ladder.pooled; })) return;
    if (!LADX || !LADR) { el.textContent = 'Loading the noise campaign’s rates…'; return; }
    var ids = {}, k = {n: 0, fin: 0, some: 0}, R = LADR.rates || {};
    Object.keys(LADX.codes || {}).forEach(function(code){ var P = LADX.codes[code].points || {};
      Object.keys(P).forEach(function(n){ Object.keys(P[n]).forEach(function(g){ Object.keys(P[n][g]).forEach(function(s){
        if (s.charAt(0) === '-' && P[n][g][s] !== 'base') ids[P[n][g][s]] = 1; }); }); }); });
    Object.keys(ids).forEach(function(id){ var r = R[id] && R[id].ms; k.n++; if (r && r[0]) k.some++; if (r && r[6] === 'finished') k.fin++; });
    el.appendChild(H('b', null, k.fin + ' of ' + k.n + ' one-factor-off cases finished'));
    el.appendChild(document.createTextNode(' in the noise campaign ' + LADC + ' (' + D.ladder_noise + '), pooled from everyone’s results; '
      + k.some + ' have results so far. A factor is drawn once its case holds ' + POOL_MIN + ' logical errors. '));
    var a = H('a', null, 'Sample a case →'); a.href = 'tasks/?campaign=' + encodeURIComponent(LADC); a.setAttribute('data-hint', 'goal3:spdtask');
    el.appendChild(a);
    ladRevStatus(el, function(s){ return s.charAt(0) === '-'; }, 'one-factor-off cases');
  }
  // the noise campaigns of the revisions (the index's `revised`): how many of their cases among the runs `pick`
  // takes are finished, with the link to sample one
  function ladRevStatus(el, pick, what){
    Object.keys((LADX && LADX.revised) || {}).forEach(function(rid){
      var V = LADX.revised[rid], R = (LADV[V.campaign] || {}).rates, ids = {}, k = {n: 0, fin: 0, some: 0};
      if (!R) return;
      Object.keys(V.codes || {}).forEach(function(code){ var P = V.codes[code].points || {};
        Object.keys(P).forEach(function(n){ Object.keys(P[n]).forEach(function(g){ Object.keys(P[n][g]).forEach(function(s){
          if (pick(s) && P[n][g][s] !== 'base') ids[P[n][g][s]] = 1; }); }); }); });
      Object.keys(ids).forEach(function(id){ var r = R[id] && R[id].ms; k.n++; if (r && r[0]) k.some++; if (r && r[6] === 'finished') k.fin++; });
      if (!k.n) return;
      el.appendChild(document.createTextNode(' The cases compiled again (' + rid + ') have ' + what + ' of their own, in the noise campaign '
        + V.campaign + ': ' + k.fin + ' of ' + k.n + ' finished, ' + k.some + ' with results so far. '));
      var a = H('a', null, 'Sample one →'); a.href = 'tasks/?campaign=' + encodeURIComponent(V.campaign); a.setAttribute('data-hint', 'goal3:spdtask');
      el.appendChild(a);
    });
  }
  function ladCodes(){ return D.codes.filter(function(c){ return c.ladder && (!c.ladder.pooled
    || D.families.some(function(f){ var x = c.ladder.fams[f]; return x && ladRate(x.r[c.ladder.full]) > 0; })); }); }
  // whether any family has a rate with a factor off beside its full one
  function ladHas(Lr){ return Lr.steps.some(function(s){ return s.kind === 'loo' && Object.keys(Lr.fams).some(function(f){
    var r = Lr.fams[f].r; return ladRate(r[Lr.full]) > 0 && ladRate(r[s.k]) > 0; }); }); }
  function ladFull(Lr){ return Lr.full; }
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
    var o = ladRate(r[kind]);                // a leave-one-out step
    return a > 0 && o > 0 ? {v: a / o, tip: ['full model ' + ladTxt(r[full]) + ' a round', 'without it: ' + ladTxt(r[kind])]} : null;
  }
  // 1. grouped bars: for every code with a ladder, one bar a family: one of the gaps above
  function gapBars(host, kind, title, ylab){
    var codes = ladCodes();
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
                ['-crosstalk', 'measurement crosstalk']];
    var tw = H('div', 'tw'), t = H('table', 'g3l-sum'), hd = H('tr');
    hd.appendChild(H('th', null, 'code'));
    cols.forEach(function(k){ hd.appendChild(H('th', null, k[1])); }); hd.appendChild(H('th', null, 'the largest single factor'));
    t.appendChild(hd);
    codes.forEach(function(c){
      var tr = H('tr'), fams = D.families.filter(function(f){ return c.ladder.fams[f]; });
      tr.appendChild(H('td', null, c.short));
      cols.forEach(function(k){
        var gs = fams.map(function(f){ var g = gapOf(c, f, k[0]); return g && {v: g.v, atl: g.atl, f: f}; }).filter(Boolean);
        var td = H('td', 'n', gs.length ? gapRange(gs) : c.ladder.pooled ? 'not enough results yet' : 'not run');
        if (gs.length && gs.length < fams.length) td.appendChild(H('small', 'iv', gs.length + ' of ' + fams.length + ' families so far'));
        else if (gs.length > 1) { var top = gs.reduce(function(p, q){ return q.v > p.v ? q : p; });
          td.appendChild(H('small', 'iv', 'largest: ' + top.f)); }
        tr.appendChild(td); });
      // the largest is known only when every factor is: before that the first to be sampled would read as it
      var best = null, all = true, fac = {}; c.ladder.factors.forEach(function(f){ fac[f.k] = f; });
      c.ladder.steps.filter(function(s){ return s.kind === 'loo' && s.k !== '-transport'; }).forEach(function(s){
        fams.forEach(function(f){ var g = gapOf(c, f, s.k); if (!g) all = false; else if (!best || g.v > best.v) best = {v: g.v, f: f, lab: fac[s.k.slice(1)].lab}; }); });
      if (!all && c.ladder.pooled) best = null;
      var td = H('td', 'n', best ? best.lab.toLowerCase() + ' ' + gapFmt(best.v) : c.ladder.pooled ? 'not enough results yet' : '–');
      if (best) td.appendChild(H('small', 'iv', best.f));
      tr.appendChild(td); t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', 'Each cell is the range over the families’ fastest machines: the full model’s logical error rate per round '
      + 'divided by the other one’s. The uniform columns divide by the uniform estimate; shuttling, by the same program with transport free and cold; '
      + 'a factor, by the full model without that factor. The shuttling speed is the next section’s. '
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
    if (!codes.some(function(c){ return ladHas(c.ladder); })) { host.appendChild(H('p', 'g3l-none', 'No case with a factor off has '
      + 'enough results yet. The chart of every factor is drawn here as the noise campaign ' + LADC + ' fills in.')); return; }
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
      + (Lr0.pooled ? 'A rate may rest on as few as ' + POOL_MIN + ' failing shots until its case is finished, so a ratio within about ×1.2 of 1 may be sampling noise. '
        : 'Each rate has about 1000 failing shots, so a ratio within about ×1.1 of 1 is sampling noise. ')
      + 'The shaded rows are shuttling. The factors are taken off one at a time, so they do not multiply to the whole gap.'));
    host.appendChild(key);
  }
  // 3. the whole overview, drawn once whatever code is open
  var ladAllDone = false;
  function ladAll(){
    var live = D.codes.some(function(c){ return c.ladder && c.ladder.pooled; });    // the campaign's rates: drawn as they come
    if (ladAllDone && !live) return; ladAllDone = true;
    var codes = ladCodes(), sum = document.getElementById('g3-lad-sum'), bars = document.getElementById('g3-lad-bars'),
        heat = document.getElementById('g3-lad-heat');
    [sum, bars, heat].forEach(function(el){ el.textContent = ''; });
    ladStatus(document.getElementById('g3-lad-st'));
    document.getElementById('g3-ladbox').hidden = !codes.length && !live;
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
    famKey(bars, 'Each family’s fastest machine, a bar a family. A paler bar is a lower bound: its uniform rate has under 20 failing shots.');
    gapHeat(heat);
  }
  function ladRow(name, col, txt){ var row = H('div', 'row'), sw = H('i'); sw.style.background = col;
    row.appendChild(sw); row.appendChild(document.createTextNode(name)); row.appendChild(H('b', null, txt)); return row; }
  // the case the full-size charts take apart: '' (each family's fastest, MS) or "<point>|<gate set>" from
  // the code's case file (every case of the campaign, both gate sets)
  var LCASE = {};
  function ladCase(c){
    var key = LCASE[c.code], F = LADF[c.code];
    if (!key || !F || !F.cases[key] || !c.ladder) return null;
    var x = F.cases[key], k = key.split('|'), fam = {};
    fam[x.f] = {n: k[0] + (k[1] !== 'ms' ? ' (' + k[1].toUpperCase() + ')' : ''), gs: k[1], T: x.T, r: x.r, x: x.x};
    return {steps: c.ladder.steps, full: c.ladder.full, factors: c.ladder.factors, fams: fam, rounds: F.rounds || c.ladder.rounds,
            decoder: c.ladder.decoder, one: true};
  }
  function ladPicker(c){
    var sel = document.getElementById('g3-lad-case'), note = document.getElementById('g3-lad-case-note'), F = LADF[c.code];
    sel.textContent = ''; note.textContent = '';
    var o0 = H('option', null, 'Each family’s fastest case (MS)'); o0.value = ''; sel.appendChild(o0);
    if (!F) { note.textContent = c.ladcases ? (F === false ? 'Every case’s runs could not be read.' : 'Loading every case’s runs…') : ''; sel.disabled = true; return; }
    sel.disabled = false;
    D.families.forEach(function(f){
      var ks = Object.keys(F.cases).filter(function(k){ return F.cases[k].f === f; });
      if (!ks.length) return;
      ks.sort(function(a, b){ return (F.cases[a].T || 0) - (F.cases[b].T || 0) || (a < b ? -1 : 1); });
      var og = document.createElement('optgroup'); og.label = f;
      ks.forEach(function(k){ var p = k.split('|'), x = F.cases[k];
        var o = H('option', null, f + ' · ' + p[0] + ' · ' + p[1].toUpperCase() + (x.T ? ' · ' + ms(x.T) + ' ms a round' : '')
          + (ladRate(x.r[F.full]) > 0 ? '' : ' (not sampled yet)'));
        o.value = k; og.appendChild(o); });
      sel.appendChild(og);
    });
    sel.value = LCASE[c.code] && F.cases[LCASE[c.code]] ? LCASE[c.code] : '';
    sel.onchange = function(){ LCASE[c.code] = sel.value; ladShow(); };
  }
  // ---- every code, one factor at a time: one small panel a code ('all'), or one code at full size
  var LSEL = 'all';
  var LAD_REC = {cold_transport: 'transport heat and the coolings it forced (compiled again)', no_heat: 'all heat and almost all cooling (compiled again)'};
  function ladFac(Lr){ var fac = {}; Lr.factors.forEach(function(f){ fac[f.k] = f; }); return fac; }
  function ladLooLab(s, fac){ return s.k === '-transport' ? 'all of shuttling' : LAD_REC[s.k] || fac[s.k.slice(1)].lab; }
  function ladLooTr(s, fac){ return s.k === '-transport' || !!LAD_REC[s.k] || fac[s.k.slice(1)].tr; }
  function ladWhyNot(c){ return c.ladder && c.ladder.pooled ? 'Compiled for every case. A factor is drawn here once its case in the noise campaign '
    + LADC + ' holds ' + POOL_MIN + ' logical errors.' : c.ladrun ? 'Compiled for every case, not sampled yet: its decoder is too slow for one computer.'
    + (D.ladder_campaign ? ' The noise campaign ' + D.ladder_campaign + ' samples it.' : '') : 'Not run.'; }
  function ladPickRow(host, label, items, on, hint, pick){       // items: [key, text, why it has no chart]
    host.textContent = ''; host.appendChild(H('span', 'lab', label));
    items.forEach(function(it){ var b = H('button', it[2] ? 'nodata' : null, it[1]); b.type = 'button';
      b.setAttribute('aria-pressed', it[0] === on ? 'true' : 'false'); b.setAttribute('data-hint', hint);
      if (it[2]) b.title = it[2];
      b.addEventListener('click', function(){ pick(it[0]); }); host.appendChild(b); });
  }
  // a code's every case (board/goal3/ladder/<code>.json), fetched once when the code is opened here
  function ladNeed(c){
    if (!c.ladcases || LADF[c.code] !== undefined) return;
    LADF[c.code] = null;
    ladJSON('ladder/' + c.code + '.json').then(function(j){ LADF[c.code] = j; }, function(){ LADF[c.code] = false; })
      .then(function(){ if (D.codes[cur].code === c.code) draw(cur); else if (LSEL === c.code) ladShow(); });
  }
  function ladShow(){
    ladPool();
    var codes = document.getElementById('g3-lad-codes'),
        all = document.getElementById('g3-lad-all'), one = document.getElementById('g3-lad-code'),
        none = document.getElementById('g3-lad-none');
    ladPickRow(codes, 'Code', [['all', 'All codes']].concat(D.codes.map(function(c){
      return [c.code, c.short, c.ladder ? '' : ladWhyNot(c)]; })), LSEL, 'goal3:ladcode', function(k){ LSEL = k; ladShow(); });
    all.hidden = LSEL !== 'all';
    if (LSEL === 'all') { one.hidden = true; none.hidden = true; ladMulti(); return; }
    var c = D.codes.filter(function(x){ return x.code === LSEL; })[0];
    ladNeed(c); ladOne(c);
  }
  function ladder(c){ ladPool(); ladAll(); ladShow(); }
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
    // one factor at a time: the full model's rate over its rate with that factor off, a dot a family
    var rows = Lr0.steps.filter(function(s){ return s.kind === 'loo'; });
    var trIdx = rows.map(function(s, j){ return ladLooTr(s, fac) ? j : -1; }).filter(function(j){ return j >= 0; });
    ladStepKey(keyEl, rows.map(function(s, j){ return {lab: ladLooLab(s, fac), tr: trIdx.indexOf(j) >= 0}; }));
    famKey(keyEl, 'Each family’s fastest machine: the full model’s rate divided by its rate with that one factor off. On the line ×1, the factor changes nothing.');
    D.codes.forEach(function(c){
      var Lr = c.ladder;
      if (!Lr || !ladHas(Lr)) { var e = H('div', 'g3-panel g3l-empty'); e.appendChild(H('h3', null, c.short)); e.appendChild(H('p', null, ladWhyNot(c)));
        host.appendChild(e); return; }
      var fams = D.families.filter(function(f){ return Lr.fams[f]; }), full = ladFull(Lr);
      var box = ladChart(host, {title: c.short, W: SM.W, H: SM.H, L: SM.L, R: SM.R, B: 34, ylab: '× the logical error rate',
        raw: true, dots: true, fmt: function(v){ return '×' + (+v.toPrecision(2)); },
        xs: rows.map(function(_, j){ return j; }), xlab: rows.map(function(_, j){ return j + 1; }), refs: [{v: 1, label: ''}],
        band: trIdx.length ? [trIdx[0], trIdx[trIdx.length - 1]] : null, bandLabel: 'shuttling',
        series: fams.map(function(f){ var r = Lr.fams[f].r;
          return {name: f, col: D.series[f], vals: rows.map(function(s){ var a = ladRate(r[full]), b = ladRate(r[s.k]); return a > 0 && b > 0 ? a / b : null; })}; }),
        tip: function(j){ var s = rows[j];
          tip.appendChild(H('b', null, c.short + ' · ' + (j + 1) + '. ' + s.lab));
          fams.forEach(function(f){ var r = Lr.fams[f].r;
            tip.appendChild(ladRow(f + ', ' + Lr.fams[f].n, D.series[f], ladX(r[full], r[s.k]) + '  (' + ladTxt(r[s.k]) + ')')); });
          tip.appendChild(H('div', 'm', 'the full model’s rate over the rate without it; in brackets, the rate without it')); }});
      ladOpen(box, c);
    });
    note.textContent = 'Every panel has the same factors, numbered as in the list above, and its own scale; the shaded ones are shuttling. '
      + 'A family is missing from a code where its runs are not sampled yet. The same numbers for every code at once are the heat map '
      + 'under “Where the gap comes from”.';
  }
  function ladOne(c){
    ladPicker(c);
    var Lr = ladCase(c) || c.ladder;
    var codeEl = document.getElementById('g3-lad-code'), none = document.getElementById('g3-lad-none');
    codeEl.hidden = !Lr; none.hidden = !!Lr;
    none.textContent = Lr ? '' : ladWhyNot(c) + (D.ladder_campaign ? ' Once sampled, its rates show in the Noise model panel of section 1 '
      + '(open this code there and switch a factor off).' : '') + ' Sampled: ' + ladCodes().map(function(x){ return x.short; }).join(', ') + '.';
    var host = document.getElementById('g3-lad'), key = document.getElementById('g3-lad-key'),
        tb = document.getElementById('g3-lad-table'), head = document.getElementById('g3-lad-head');
    [host, key, tb, head].forEach(function(el){ el.textContent = ''; });
    if (!Lr) return;
    var fams = D.families.filter(function(f){ return Lr.fams[f]; });
    var refs = Lr.steps.filter(function(s){ return s.tr !== 'program'; }),
        loo = Lr.steps.filter(function(s){ return s.kind === 'loo'; }),
        rec = Lr.steps.filter(function(s){ return s.kind === 'recompile'; });
    var fac = ladFac(Lr);
    function looLab(s){ return ladLooLab(s, fac); }
    function looTr(s){ return ladLooTr(s, fac); }
    var full = ladFull(Lr), free = '-transport', fullStep = Lr.steps.filter(function(s){ return s.k === full; })[0];
    // the uniform references are the logical circuit's: the same for every family
    var f0 = Lr.fams[fams[0]];
    // the headline: how far the full model is from the uniform estimates, and how much of it is shuttling
    function firm(r){ return r && r[3] >= 20 ? r[0] : r ? r[2] : null; }     // under 20 failing shots: the 95% upper bound
    var few = ['uniform_0.001', 'uniform_0.0001'].filter(function(k){ var r = f0.r[k]; return r && r[4] > 0 && r[3] < 20; });
    var gaps = fams.map(function(f){ var r = Lr.fams[f].r; return [f, ladRate(r[full]), ladRate(r[free]), firm(r['uniform_0.001']), firm(r['uniform_0.0001'])]; })
                   .filter(function(g){ return g[1] > 0 && g[3] > 0 && g[4] > 0; });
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
      if (rng(sh)) head.appendChild(document.createTextNode('All of shuttling multiplies it by ' + rng(sh) +
        ' over the same program with free, cold transport.'));
      head.appendChild(document.createTextNode(' Transport heat almost never reaches a gate, because the compiler cools first; '
        + 'its cost is the coolings, 3 ms each, which every ion idles through.'));
    }
    // 1. one factor at a time: what each factor multiplies the full model's rate by
    var rows = loo.concat(rec);
    if (!ladHas(Lr)) host.appendChild(H('p', 'g3l-none', ladWhyNot(c)));
    else ladChart(host, {title: 'What each factor multiplies the full model’s rate by (the full model, divided by it without the factor)',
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
    hd.appendChild(H('th', null, 'noise model'));
    fams.forEach(function(f){ hd.appendChild(H('th', null, f + ', ' + Lr.fams[f].n)); });
    t.appendChild(hd);
    function sec(txt){ var tr = H('tr', 'g3l-sec'), td = H('td', null, txt); td.colSpan = fams.length + 1; tr.appendChild(td); t.appendChild(tr); }
    function line(s, prevKey, cmp){
      var tr = H('tr'), td = H('td', 'g3l-step', s.lab);
      if (s.kind === 'loo' && looTr(s)) td.className += ' g3l-tr';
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
    sec('Uniform models (the logical circuit: the same for every architecture)');
    refs.forEach(function(s){ line(s, null); });
    sec('The full model');
    line(fullStep, null);
    sec('One factor at a time: the full model without one factor (×: the full model against it)');
    loo.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); });
    if (rec.length) { sec('Compiled again: the coolings it no longer needs are gone, and with them the return of leaked ions (×: the full model against it)');
      rec.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); }); }
    tw.appendChild(t); tb.appendChild(tw);
    tb.appendChild(H('p', 'g3r-why', 'Every rate is per round over ' + Lr.rounds + ' rounds, decoded by ' + (Lr.decoder || 'the release’s decoder') +
      '; under each rate, its 95% interval and failing shots, the change, and the time per round of the program as that model prices it.'));
  }

  // ---- the shuttling speed (SPEED_SECTION): every case of every code compiled again at each speed of D.speed.v
  // and sampled under the full model.  At the study's own speed (D.speed.study) a case is Experiment 1's, and its
  // rate is that campaign's; at the others it is the noise campaign's case (its index, LADX, names it), pooled
  // from everyone (LADR).  Where nobody has sampled a case there yet, a rate one computer sampled stands in.
  var SPC = 'all', SPW = 'l', SPWANT = false;
  function spdJ(k){ return D.speed && k ? D.speed.keys.indexOf(k) : -1; }    // a speed step's place on the axis
  // every MS case of a code at every speed: {f, n, T: [ms a round], r: [[per round, lo, hi, failing shots, shots]],
  // st: [its state in the campaign], one: [true where the rate is one computer's], x: {j: why it did not compile}}
  function spdPts(c){
    var A = D.speed, S = c.speed; if (!A || !S) return [];
    var js = A.v.indexOf(A.study), cm = camp(), base = {};
    var X = cm && LADX && LADX.codes ? LADX.codes[c.code] : null, R = cm && LADR ? LADR.rates : null;
    // the study's speed: the cases of the campaign the noise campaign takes apart (ladBase: the board's own,
    // or the earlier one once the board is on another noise model; none while that one is being read)
    var LB = cm ? ladBase() : null;
    // a revised case: its own sweep once its revision's noise runs are read (ladRev), else the case it revises
    if (cm) ladRevise();
    if (cm) ((LB || {by: {}}).by[c.code] || []).forEach(function(k){ if (k._was && !ladRev(c.code, k.point)) k = k._was;
      var v = C.variants(k)[0]; if (v && (v.gate_set || 'ms') === 'ms') base[k.point] = {k: k, st: v.st}; });
    else (c.points || []).forEach(function(p){ base[p.n] = {p: p}; });
    return Object.keys(S.pts).map(function(n){
      var P = S.pts[n], q = {f: P.f, n: n, T: P.T.slice(), r: [], st: [], one: [], x: P.x || {}};
      A.v.forEach(function(_, j){
        var r = null, st = null, one = false, b = j === js ? base[n] : null;
        if (b && b.st) { if (b.st.shots) { r = [b.st.pr, b.st.lo, b.st.hi, b.st.errors, b.st.shots]; st = b.st.state; }
          if (q.T[j] == null) q.T[j] = b.k.T_round_ms; }
        else if (b && b.p) { if (b.p.sh) { r = [b.p.l, b.p.lo, b.p.hi, b.p.e, b.p.sh]; one = true; } if (q.T[j] == null) q.T[j] = b.p.t; }
        else if (X && j !== js) { var V = ladRev(c.code, n), RR = V ? V.R : R;
          var ix = ((V ? V.ix : (X.points || {})[n]) || {}).ms, id = ix ? ix[A.keys[j]] : null;
          var rr = id && RR && RR[id] && RR[id].ms; if (rr && rr[0]) { r = [rr[2], rr[3], rr[4], rr[1], rr[0]]; st = rr[6]; } }
        if (!r && P.r[j]) { r = P.r[j]; one = true; }
        q.r.push(r); q.st.push(st); q.one.push(one);
      });
      return q;
    });
  }
  function spdVal(p, j, w){ return w === 't' ? p.T[j] : ladRate(p.r[j]); }
  function spdFirm(r){ return !!r && r[3] >= STD; }
  function spdFams(ps){ var have = {}; ps.forEach(function(p){ have[p.f] = 1; });
    return D.families.filter(function(f){ return have[f]; }).concat(Object.keys(have).filter(function(f){ return D.families.indexOf(f) < 0; })); }
  // a family's best case at the study's speed: its lowest rate ('l') or its shortest round ('t')
  function spdBest(ps, f, w){
    var js = D.speed.v.indexOf(D.speed.study), best = null;
    ps.forEach(function(p){ var v = spdVal(p, js, w); if (p.f === f && v > 0 && (!best || v < best.v)) best = {p: p, v: v}; });
    return best ? best.p : null; }
  function spdCol(f){ return D.series[f] || GREY; }
  function spdTxt(p, j, w){
    if (p.x[String(j)]) return 'not compiled: breaks ' + p.x[String(j)];
    if (w === 't') return p.T[j] != null ? ms(p.T[j]) + ' ms a round' : 'not compiled yet';
    var r = p.r[j];
    if (!r) return p.T[j] != null ? 'not sampled yet' : 'not compiled yet';
    return ladTxt(r) + ' · ' + Number(r[3]).toLocaleString() + ' logical errors' + (p.one[j] ? ', one computer' : p.st[j] ? ', ' + WORD[p.st[j]].toLowerCase() : '');
  }
  function spdSeries(p, w, name, thin){
    return {name: name, col: spdCol(p.f), thin: thin, vals: w === 't' ? p.T : p.r, solid: w === 't' ? null : p.r.map(spdFirm)}; }
  function spdOpts(w, o){
    var A = D.speed, base = {raw: w === 't', xs: A.v, xlog: true, xlab: A.v.map(String), xtitle: 'shuttling speed along a rail, m/s',
      ylab: w === 't' ? 'ms per round' : 'logical error rate per round', vline: {j: A.v.indexOf(A.study), label: 'the study'},
      fmt: w === 't' ? function(v){ return String(+v.toPrecision(3)); } : null};
    for (var k in o) base[k] = o[k]; return base; }
  // the campaign's speed cases: how many are finished, for everyone
  function spdStatus(el){
    el.textContent = '';
    var A = D.speed, X = camp() && LADX && LADX.codes, R = camp() && LADR ? LADR.rates : null;
    if (!X) { el.textContent = camp() && LADC ? (LADX === false ? 'Loading the noise campaign’s rates…' : '')
      : 'The rates here are one computer’s, where it sampled a case; the noise campaign samples every case for everyone.'; return; }
    var ids = {}, keys = A.keys.filter(Boolean);
    Object.keys(X).forEach(function(code){ var pts = X[code].points || {};
      Object.keys(pts).forEach(function(n){ var ix = pts[n].ms || {}; keys.forEach(function(k){ if (ix[k] && ix[k] !== 'base') ids[ix[k]] = 1; }); }); });
    var all = Object.keys(ids);
    if (!all.length) { el.textContent = 'The noise campaign ' + LADC + ' has no speed cases yet: the rates at other speeds are one computer’s, where it sampled a case.'; return; }
    var k = {finished: 0, disputed: 0, some: 0};
    all.forEach(function(id){ var r = R && R[id] && R[id].ms; if (!r) return;
      if (r[0]) k.some++; if (r[6] === 'finished') k.finished++; else if (r[6] === 'disputed') k.disputed++; });
    el.appendChild(H('b', null, k.finished + ' of ' + all.length + ' speed cases finished'));
    el.appendChild(document.createTextNode(' in the noise campaign ' + LADC + ', pooled from everyone’s results; ' + k.some
      + ' have results so far' + (k.disputed ? ', ' + k.disputed + ' disputed' : '') + '. '));
    var a = H('a', null, 'Sample a speed case →'); a.href = 'tasks/?campaign=' + encodeURIComponent(LADC); a.setAttribute('data-hint', 'goal3:spdtask');
    el.appendChild(a);
    ladRevStatus(el, function(s){ return keys.indexOf(s) >= 0; }, 'speed cases');
  }
  function spdKey(host, fams, one){
    var key = H('div', 'g3-key');
    fams.forEach(function(f){ var s = H('span'), sw = E('svg', {width: 12, height: 12});
      sw.appendChild(E('rect', {x: 1, y: 1, width: 10, height: 10, rx: 2, fill: spdCol(f)})); s.appendChild(sw);
      s.appendChild(document.createTextNode(f)); key.appendChild(s); });
    var hol = H('span'), hs = E('svg', {width: 12, height: 12}); hs.appendChild(E('circle', {cx: 6, cy: 6, r: 4, fill: '#fff', stroke: GREY, 'stroke-width': 2}));
    hol.appendChild(hs); hol.appendChild(document.createTextNode('preliminary: under ' + STD + ' logical errors')); key.appendChild(hol);
    key.appendChild(H('span', null, one ? 'Bold: each family’s best case at ' + D.speed.study + ' m/s, named at its end; thin: every other case.'
      : 'One line a family: its best case at ' + D.speed.study + ' m/s, the study’s speed (the dashed line).'));
    host.appendChild(key);
  }
  // every code side by side: one panel a code, a line a family (its best case)
  function spdAll(host, w){
    var codes = D.codes.filter(function(c){ return c.speed; }), seen = {};
    codes.forEach(function(c){
      var ps = spdPts(c), best = spdFams(ps).map(function(f){ return [f, spdBest(ps, f, w)]; }).filter(function(x){ return x[1]; });
      best.forEach(function(x){ seen[x[0]] = 1; });
      var box = ladChart(host, spdOpts(w, {title: c.short, W: 374, H: 270, L: 66, R: 10,
        series: best.map(function(x){ return spdSeries(x[1], w, x[0]); }),
        tip: function(j){ tip.appendChild(H('b', null, c.short + ' · ' + D.speed.v[j] + ' m/s' + (D.speed.v[j] === D.speed.study ? ' (the study’s speed)' : '')));
          best.forEach(function(x){ tip.appendChild(ladRow(x[0] + ', ' + x[1].n, spdCol(x[0]), spdTxt(x[1], j, w))); }); }}));
      var b = H('button', 'g3l-open', 'Every case →'); b.type = 'button'; b.setAttribute('data-hint', 'goal3:spdopen');
      b.addEventListener('click', function(){ SPC = c.code; speed(); document.getElementById('speed').scrollIntoView(); });
      box.querySelector('h3').appendChild(b);
    });
    return D.families.filter(function(f){ return seen[f]; });
  }
  // what the slowest rail costs against the fastest, each code: the range over its families' best cases
  function spdSum(host){
    var A = D.speed, lo = 0, hi = A.v.length - 1, codes = D.codes.filter(function(c){ return c.speed; });
    var tw = H('div', 'tw'), t = H('table', 'g3l-sum'), hd = H('tr');
    ['code', 'time per round, ' + A.v[lo] + ' m/s over ' + A.v[hi] + ' m/s', 'logical error rate, ' + A.v[lo] + ' m/s over ' + A.v[hi] + ' m/s',
     'the lowest rate at ' + A.v[hi] + ' m/s'].forEach(function(x){ hd.appendChild(H('th', null, x)); });
    t.appendChild(hd);
    codes.forEach(function(c){
      var ps = spdPts(c), fams = spdFams(ps), tr = H('tr');
      tr.appendChild(H('td', null, c.short));
      ['t', 'l'].forEach(function(w){
        var xs = fams.map(function(f){ var p = spdBest(ps, f, w), a = p && spdVal(p, lo, w), b = p && spdVal(p, hi, w);
          return a > 0 && b > 0 ? {v: a / b, f: f} : null; }).filter(Boolean);
        var td = H('td', 'n', xs.length ? gapRange(xs) : 'not sampled yet');
        if (xs.length > 1) td.appendChild(H('small', 'iv', 'largest: ' + xs.reduce(function(p, q){ return q.v > p.v ? q : p; }).f));
        tr.appendChild(td); });
      var top = null; ps.forEach(function(p){ var v = spdVal(p, hi, 'l'); if (v > 0 && (!top || v < top.v)) top = {v: v, p: p}; });
      var td = H('td', 'n', top ? sci(top.v) : 'not sampled yet'); if (top) td.appendChild(H('small', 'iv', top.p.f + ', ' + top.p.n));
      tr.appendChild(td); t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', 'Each ratio is the range over the families’ best cases at ' + A.study + ' m/s: the value at '
      + A.v[lo] + ' m/s divided by the value at ' + A.v[hi] + ' m/s, each speed its own compile. Above ×1, the slow rail costs that much more.'));
  }
  // one code: both charts at full size, every case a line, and every case at every speed as a table
  function spdOne(host, c, keyEl, tb){
    var A = D.speed, ps = spdPts(c), fams = spdFams(ps);
    spdKey(keyEl, fams, true);
    ['l', 't'].forEach(function(w){
      var best = {}, ser = [];
      fams.forEach(function(f){ var b = spdBest(ps, f, w); if (b) best[f] = b; });
      ps.forEach(function(p){ if (best[p.f] !== p) ser.push(spdSeries(p, w, '', true)); });
      fams.forEach(function(f){ if (best[f]) ser.push(spdSeries(best[f], w, f + ' ' + best[f].n)); });
      ladChart(host, spdOpts(w, {title: (w === 't' ? 'Time per syndrome round' : 'Logical error rate per round') + ' against the shuttling speed: '
          + c.short + ', every case', W: 760, H: 360, R: 160, endLabels: true, series: ser,
        tip: function(j){ tip.appendChild(H('b', null, c.short + ' · ' + A.v[j] + ' m/s' + (A.v[j] === A.study ? ' (the study’s speed)' : '')));
          fams.forEach(function(f){
            var vs = ps.filter(function(p){ return p.f === f; }).map(function(p){ return spdVal(p, j, w); }).filter(function(v){ return v > 0; });
            tip.appendChild(ladRow(f + (best[f] ? ', ' + best[f].n : ''), spdCol(f), best[f] ? spdTxt(best[f], j, w) : '–'));
            if (vs.length > 1) { var mn = Math.min.apply(null, vs), mx = Math.max.apply(null, vs);
              tip.appendChild(H('div', 'm', vs.length + ' cases: ' + (w === 't' ? ms(mn) + ' to ' + ms(mx) + ' ms' : sci(mn) + ' to ' + sci(mx)))); } }); }}));
    });
    var tw = H('div', 'tw'), t = H('table', 'g3-spd-t'), hd = H('tr');
    hd.appendChild(H('th', null, 'case'));
    A.v.forEach(function(v){ hd.appendChild(H('th', null, v + ' m/s' + (v === A.study ? ' (the study)' : ''))); });
    t.appendChild(hd);
    fams.forEach(function(f){
      ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (spdVal(a, A.v.indexOf(A.study), 't') || 1e9) - (spdVal(b, A.v.indexOf(A.study), 't') || 1e9); })
        .forEach(function(p){
          var tr = H('tr'); tr.appendChild(H('td', null, f + ' · ' + p.n));
          A.v.forEach(function(_, j){ var r = p.r[j], td = H('td', 'n' + (r ? '' : ' no'), r ? ladTxt(r) : spdTxt(p, j, 'l'));
            if (r && r[3] > 0) td.appendChild(H('small', 'iv', sci(r[1]) + ' to ' + sci(r[2]) + ' · ' + r[3] + '/' + Number(r[4]).toLocaleString()
              + (p.one[j] ? ' · one computer' : p.st[j] ? ' · ' + WORD[p.st[j]].toLowerCase() : '')));
            if (p.T[j] != null) td.appendChild(H('small', 'iv', ms(p.T[j]) + ' ms a round'));
            tr.appendChild(td); });
          t.appendChild(tr); });
    });
    tw.appendChild(t); tb.appendChild(tw);
  }
  function speed(){
    var el = function(id){ return document.getElementById(id); }, st = el('g3-spd-st'); if (!st) return;
    var codesEl = el('g3-spd-codes'), what = el('g3-spd-what'), keyEl = el('g3-spd-key'), host = el('g3-spd'),
        note = el('g3-spd-note'), sum = el('g3-spd-sum'), tbox = el('g3-spd-tbox'), tb = el('g3-spd-table');
    [keyEl, host, note, sum, tb].forEach(function(x){ x.textContent = ''; });
    spdStatus(st);
    var have = D.codes.filter(function(c){ return c.speed; });
    if (!D.speed || !have.length) { note.textContent = 'No code has been compiled at the other speeds yet.';
      codesEl.hidden = what.hidden = tbox.hidden = true; return; }
    codesEl.hidden = false;
    ladPickRow(codesEl, 'Code', [['all', 'All codes']].concat(D.codes.map(function(c){
      return [c.code, c.short, c.speed ? '' : 'Not compiled at the other speeds yet.']; })), SPC, 'goal3:spdcode', function(k){ SPC = k; speed(); });
    var c = SPC === 'all' ? null : D.codes.filter(function(x){ return x.code === SPC; })[0];
    what.hidden = !!c; tbox.hidden = !c;
    host.className = 'g3-panels' + (c ? '' : ' g3l-multi');
    if (!c) {
      ladPickRow(what, 'Plot', [['l', 'Logical error rate'], ['t', 'Time per round']], SPW, 'goal3:spdplot', function(k){ SPW = k; speed(); });
      var fams = spdAll(host, SPW);
      spdKey(keyEl, fams, false);
      note.textContent = 'Every panel has its own scale. “Every case →” opens a code with every case it was compiled for, and every case at every speed as a table. '
        + (have.length < D.codes.length ? 'Not compiled at the other speeds yet: ' + D.codes.filter(function(x){ return !x.speed; }).map(function(x){ return x.short; }).join(', ') + '.' : '');
      spdSum(sum);
      return;
    }
    if (!c.speed) { note.textContent = c.short + ' has not been compiled at the other speeds yet.'; tbox.hidden = true; return; }
    spdOne(host, c, keyEl, tb);
    note.textContent = 'Each line is one case: one architecture point, compiled again at each speed. Hover a speed for every family’s best case and the range over its cases.';
  }
"""
