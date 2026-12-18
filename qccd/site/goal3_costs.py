"""Goal 3's cost terms, as one table: every term of the error model with its time and error, then each
architecture's own terms (the team's feedback F1, Ke, 2026-11-07).

Each row is the term as the feedback writes it, and beside it what the Goal 3 sweep charges.  The
"This study charges" figures are read from what the points on the page ran on -- qccd-physics@6 and the
parameters of NOISE_ID's text (the paper's error model, Table II and App. B, as of 2026-12-01), and each
family's steps as `qccd.arch.paper` composes them -- so the
table cannot say one thing while the points do another.  Where the feedback marks a value for the
noise-model team to verify, the sweep keeps the noise model's own (its slide 6, Q3).
"""

from __future__ import annotations

import html
import json
from pathlib import Path

__all__ = ["section"]

_ROOT = Path(__file__).resolve().parents[2]
PENDING = "to be verified by the noise-model team"
#: what the points this page shows ran on: the physics and the speed are the sweep's (goals/goal3/sweep.py
#: PHYSICS_ID, FINAL_SPEED; a test holds them equal), and the noise model is the LOADED CAMPAIGN's: since
#: goal3-paper@8 (2026-12-14) qccd-noise@7, on releases 4 -- qccd-noise@6 with the measurement crosstalk by
#: distance (sweep.py NOISE).  The campaigns up to goal3-paper@7 ran on qccd-noise@6, and so do the noise
#: runs and the speed runs until their campaign is made again (qccd.qec.noise_ladder.FULL_NOISE): the page
#: names that model beside them (goal3.py, ladApart).  The table below writes either model's row.
#: Since goal3-paper@9 (2026-12-15) the physics is qccd-physics@7: a measurement 120 us, a reset 10 us.
#: Since goal3-paper@10 (2026-12-16) the noise model is qccd-noise@8, on releases 6: qccd-noise@7 with its
#: leakage sampled by Clifft, not folded (a leaked ion skips its gates, disturbs its gate partner, reads out at
#: random and is repumped by the cooling before its next gate).
#: Since goal3-paper@11 (2026-12-17, Ke Sun's comparison of the draft with qccd-noise@8) the physics is
#: qccd-physics@8 and the noise model qccd-noise@9, on releases 7: no background heat over a split, merge, swap
#: or junction crossing, whose own heat is the whole; a junction crossing adds its 1 us to the rails'; a C2LR
#: stay costs what a swap does; a two-ion gate pays for the mean of its two ions' heat; a standalone reset
#: disturbs nobody; and no program cools before its first gate (every ion starts cooled).
PHYSICS_ID, NOISE_ID, SPEED_M_S = "qccd-physics@8", "qccd-noise@9", 4.0
#: the physics a new noise campaign is compiled on (the releases that pin its model,
#: qccd.qec.noise_ladder.FULL_NOISE, carry it; a test holds them equal).  The page names the loaded noise
#: campaign's own, from its index (goal3_ladder.ladder_physics)
LADDER_PHYSICS_ID = "qccd-physics@8"


def durations(physics_id: str) -> dict:
    """A physics document's id with its readout and reset times, for the page to name beside a model."""
    p = json.loads((_ROOT / f"qccd/workspace/physics/{physics_id}.json").read_text(encoding="utf-8"))["primitives"]
    return {"id": physics_id, "us_measure": p["measure"]["us"], "us_reset": p["reset"]["us"]}


def _e(s: str) -> str:
    return html.escape(str(s), quote=False)


def _g(x: float) -> str:
    """A number as the tables print it: 2.07e-5 as 2.07 × 10⁻⁵, 400.0 as 400."""
    import math
    if x == 0:
        return "0"
    if abs(x) >= 0.01:
        return f"{x:g}"
    e = math.floor(math.log10(abs(x)))
    m = f"{x / 10 ** e:.3g}"
    if m == "10":                     # 9.996e-5 rounds up to 10 x 10^-5: write 1 x 10^-4
        m, e = "1", e + 1
    sup = str(e).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))
    return f"{m} × 10{sup}"


def _arith(text: str) -> float:
    """A parameter's text, which is a number or arithmetic on numbers (`5.5e-4 - 1.1e-5`)."""
    import ast
    import operator
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        raise ValueError(f"not arithmetic: {text!r}")
    return ev(ast.parse(text.split("#")[0].strip(), mode="eval").body)


def _pitch_um() -> float:
    from ..arch import speed
    return speed.pitch_um()


def _numbers() -> dict:
    """What the sweep runs on, read where it is defined."""
    from ..arch import cyclone, paper, sizes, wise
    from ..evalset import load
    phys = json.loads((_ROOT / f"qccd/workspace/physics/{PHYSICS_ID}.json").read_text(encoding="utf-8"))
    p = phys["primitives"]
    curve = lambda k: p[k]["curve"][0]                       # noqa: E731
    ev = load(NOISE_ID)
    par = {k: _arith(ev.param_text[k]) for k in ("r_1q", "r_2q", "leak_1q", "leak_2q",
                                                 "p_reset", "p_readout", "t_lin", "t_g", "slope")}
    # a standalone reset's crosstalk: up to qccd-noise@8; qccd-noise@9 has none (the paper's Table I)
    if "p_reset_crosstalk" in ev.param_text:
        par["p_reset_crosstalk"] = _arith(ev.param_text["p_reset_crosstalk"])
    # the two-ion gate's heat: the hotter ion's (up to qccd-noise@8) or the mean of the two (qccd-noise@9)
    par["gate_heat_mean"] = "pair_nbar" in ev.text()
    # leakage: folded into depolarization (qccd-noise@6, @7), or sampled with its repump (qccd-noise@8)
    par.update({k: _arith(ev.param_text[k]) for k in ("leak_fold", "leak_transport_per_s", "leak_idle_per_s",
                                                      "repump_0", "repump_1") if k in ev.param_text})
    # measurement crosstalk: one chip-wide rate (qccd-noise@6), or two by distance (qccd-noise@7)
    par.update({k: _arith(ev.param_text[k]) for k in ("p_crosstalk", "r_crosstalk_near", "r_crosstalk_far")
                if k in ev.param_text})
    comp = phys.get("composition")
    par["net_of_background"] = bool((comp or {}).get("transport_heat_net_of_background"))
    par["junction_adds_time"] = bool(p["shuttle_speed"].get("junction_adds_time"))
    par["stay_as_swap"] = bool((comp or {}).get("c2lr_stay_as_swap"))
    c2 = paper.primitives(p, "C2LR", composition=comp)
    step, reorder = c2["swap_or_stay"], c2["reorder_or_not"]
    # a WISE pair trades zones by a merge half, a swap instruction and a split half: each half one
    # ion along the pair's path at the speed, through its junction zones (h none, x one, v two)
    v = float(p["shuttle_speed"]["speed_m_s"])
    j_us = float(p["junction_cross"]["curve_by_degree"]["3"][0]["us"])
    fixed = float(curve("merge")["us"]) + float(curve("ion_swap")["us"]) + float(curve("split")["us"])
    wsw = {k: fixed + 2 * (um / v + {"h": 0, "x": 1, "v": 2}[k] * j_us) for k, um in sizes.wise_paths_um().items()}
    return {
        "us_1q": float(p["1q_gate"]["us"]), "us_ms": float(p["ms_gate"]["us"]), "us_measure": float(p["measure"]["us"]),
        "us_reset": float(p["reset"]["us"]), "us_cool": float(p["cool"]["us"]),
        "budget": float(p["ms_gate"]["max_quanta"]),
        "anomalous_per_s": float(phys["heating"]["anomalous_rate_quanta_per_ms"]) * 1000.0,
        "rail_us": float(curve("shuttle_segment")["us"]), "rail_q": float(curve("shuttle_segment")["quanta"]),
        "split_us": float(curve("split")["us"]), "split_q": float(curve("split")["quanta"]),
        "merge_us": float(curve("merge")["us"]), "merge_q": float(curve("merge")["quanta"]),
        "junction_q": float(p["junction_cross"]["curve_by_degree"]["3"][0]["quanta"]),
        "swap_us": float(curve("ion_swap")["us"]), "swap_q": float(curve("ion_swap")["quanta"]),
        "junction_us": float(p["junction_cross"]["curve_by_degree"]["3"][0]["us"]),
        "c2lr_us": float(step["us"]), "c2lr_swap_q": float(step["quanta_swap"]), "c2lr_stay_q": float(step["quanta_stay"]),
        "reorder_us": float(reorder["us"]), "reorder_q": float(reorder["quanta_reverse"]),
        "wise_h": wsw["h"], "wise_x": wsw["x"], "wise_v": wsw["v"], "c2lr_travel_um": sizes.C2LR_SWAP_UM,
        "speed": float(p["shuttle_speed"]["speed_m_s"]),
        "t0": wise.SWAP_US, "shim": wise.SHIM_US, "wise_1q": wise.PULSE_1Q_US, "residual": wise.RESIDUAL_1Q,
        "cy_split": cyclone.SPLIT_US, "cy_move": cyclone.MOVE_US, "cy_merge": cyclone.MERGE_US,
        "pitch_um": _pitch_um(),
        **par,
    }


def _table(head: list[str], rows: list[list[str]], caption: str = "") -> str:
    th = "".join(f"<th>{_e(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    cap = f"<p>{caption}</p>" if caption else ""
    return f'{cap}<div class="tw"><table class="g3-costs"><tr>{th}</tr>{body}</table></div>'


def _crosstalk_row(n: dict) -> list[str]:
    """The measurement-crosstalk row of the model the page names: chip-wide (qccd-noise@6), or by
    distance (qccd-noise@7)."""
    if "r_crosstalk_near" in n:
        return ["measurement crosstalk", "—",
                f"r = {_g(n['r_crosstalk_near'])} on an ion in a measured ion&rsquo;s trap, {_g(n['r_crosstalk_far'])} "
                f"on every other → DEPOLARIZE1, p = {_g(1.5 * n['r_crosstalk_near'])} and "
                f"{_g(1.5 * n['r_crosstalk_far'])} (the same for MR)", "—",
                "by distance: after a measurement step every unmeasured ion is disturbed once, at the nearest-ion "
                "rate if a measured ion shares its trap and at the global rate otherwise, however many ions the "
                "step reads out; charged at the measurement and not again at its reset (the paper&rsquo;s rule of "
                "2026-12-14; Helios&rsquo; 4.8 × 10⁻⁵ average is (3 × near + 94 × far) / 97)"]
    return ["measurement crosstalk", "—", f"{_g(n['p_crosstalk'])} a spectator, DEPOLARIZE1 (the same for MR)", "—",
            "chip-wide: every ion outside the measured batch, once for each ion read out with it, charged at the "
            "measurement and not again at its reset (the paper, App. B)"]


def _leakage_rows(n: dict) -> list[list[str]]:
    """The leakage rows of the model the page names: folded into depolarization (qccd-noise@6, @7), or
    sampled, with the partner of a skipped gate, the leaked readout and the repump (qccd-noise@8)."""
    if "leak_fold" in n:
        return [
            ["one-qubit leakage", "—", f"{_g(n['leak_1q'])} an ion → DEPOLARIZE1, p = {_g(n['leak_fold'] * n['leak_1q'])}",
             "—", "as written"],
            ["two-qubit leakage", "—", f"{_g(n['leak_2q'])} a pair → DEPOLARIZE1, p = "
             f"{_g(n['leak_fold'] * n['leak_2q'] / 2)} on each", "—", "as written"],
        ]
    return [
        ["one-qubit leakage", "—", f"{_g(n['leak_1q'])} an ion, after a physical pulse", "—",
         "sampled: the ion leaves the qubit (Clifft&rsquo;s LEAKAGE); the decoder&rsquo;s prior folds it into "
         f"DEPOLARIZE1, p = {_g(0.75 * n['leak_1q'])}"],
        ["two-qubit leakage", "—", f"{_g(n['leak_2q'])} a pair, halved: {_g(n['leak_2q'] / 2)} on each ion", "—",
         f"sampled on each ion; folded in the decoder&rsquo;s prior as DEPOLARIZE1, p = {_g(0.75 * n['leak_2q'] / 2)}"],
        ["a gate with a leaked ion", "—", "—", "—",
         "the gate is skipped and its computational partner takes X, Y and Z each with 4 p₂Q / 15, p₂Q the "
         "gate&rsquo;s own DEPOLARIZE2 probability with its heat; a leak never spreads (a model assumption)"],
        ["readout of a leaked ion", "—", "—", "—", "0 or 1 at random, in any basis, with no herald; a reset "
         "restores the ion (a model assumption)"],
        ["repump", "inside the cooling", "—", "—",
         f"the cooling before an ion&rsquo;s next gate returns a leaked ion to |0⟩ with {_g(n['repump_0'])}, to |1⟩ "
         f"with {_g(n['repump_1'])}, and leaves it leaked with {_g(1 - n['repump_0'] - n['repump_1'])} (Helios-1&rsquo;s "
         "three repump cycles, Lavasani et al., arXiv:2610.24077); not an error, so never scaled"],
    ]


def _idle_leakage_row(n: dict) -> list[str]:
    if "leak_fold" in n:
        return ["idle leakage", "the idle window", "the transport-layer rate × 0.75", "—",
                "0.75 × 4.0 × 10⁻⁴ an ion per 55 ms (the paper's table: 3.0 × 10⁻⁴ t / 55 ms), over the same window"]
    return ["idle leakage", "the idle window", f"{_g(n['leak_idle_per_s'] * 55e-3)} an ion per 55 ms", "—",
            "sampled over the same window, split at a repump so that the repump can clear what leaked before it; "
            "folded in the decoder&rsquo;s prior as DEPOLARIZE1, 0.75 × the rate"]


def section() -> str:
    """The `<details>` block for board/goal3/: three tables and what they mean."""
    n = _numbers()
    pend = f"<i>{_e(PENDING)}</i>"
    p1, p2 = 1.5 * n["r_1q"], 1.25 * n["r_2q"]
    shared = [
        ["one-qubit gate", f"{_g(n['us_1q'])} µs, every family",
         f"r = {_g(n['r_1q'])} → DEPOLARIZE1, p = {_g(p1)}", "10⁻⁶ to 10⁻⁵ a gate", "as written"],
        ["two-qubit gate", f"{_g(n['us_ms'])} µs, every family, whatever the chain",
         f"r = 5.5 × 10⁻⁴ → DEPOLARIZE2, p = 6.875 × 10⁻⁴; {_g(n['r_2q'])} without cooling dephasing",
         "10⁻⁵ to 10⁻⁴ a gate",
         f"p = {_g(p2)}: the r without cooling dephasing, since cooling counts in the idle window"],
        ["two-qubit heating penalty", "—", f"+{_g(n['slope'])} per quantum of gate-mode n̄ above 0.05, inside "
         "DEPOLARIZE2", "—",
         "as written, n̄ the mean of the gate&rsquo;s two ions&rsquo; (the paper, Eq. 2: n_gate = (n_a + n_b) / 2)"
         if n["gate_heat_mean"] else "as written, n̄ the hotter ion&rsquo;s"],
        *_leakage_rows(n),
        ["preparation, reset", f"{_g(n['us_reset'])} µs", f"{_g(n['p_reset'])}: R, then X_ERROR", "—", "as written"],
        ["readout", f"{_g(n['us_measure'])} µs", f"{_g(n['p_readout'])}, symmetric (M or MR)", "below 10⁻⁴ a shot",
         "as written"],
        _crosstalk_row(n),
        ["standalone-reset crosstalk", "—", "—", "—",
         f"{_g(n['p_reset_crosstalk'])} from each ion reset without its own measurement before it, DEPOLARIZE1 on "
         "every ion outside the reset batch (the paper, App. B)" if "p_reset_crosstalk" in n else
         "none: a reset disturbs no other ion (the paper&rsquo;s table has crosstalk from measurement alone)"],
        ["idle dephasing", "the idle window", f"Z_ERROR, p = ½[1 − exp(−t/T_lin − (t/T_g)²)], "
         f"T_lin = {n['t_lin']:.0f} s, T_g = {n['t_g']:.2f} s", "below 10⁻⁶ an hour",
         "as written, once over each window, from an ion's last gate, measurement or reset to its next; a "
         "virtual frame change (VZ) does not end it (the paper, Sec. Error model)"],
        _idle_leakage_row(n),
    ]
    motion = [
        ["ground-state cooling", f"{_g(n['us_cool'] / 1000)} ms (Helios)", "the gate mode back to 0.05",
         "in the idle window; its 1.1 × 10⁻⁵ is inside the two-qubit r",
         f"{_g(n['us_cool'] / 1000)} ms, every family"],
        ["Doppler cooling", "—", "5.3 reference", "—", "not used"],
        ["background heating", "per second",
         (f"{_g(n['anomalous_per_s'])} a second, every ion, at rest or on a rail; none over a split, merge, swap or "
          "junction crossing, whose own heat is the whole (the paper, App. B)") if n["net_of_background"] else
         f"{_g(n['anomalous_per_s'])} a second, every ion, at rest or moving",
         "through the two-qubit heating penalty",
         "the paper's Γ_bg (Burton 2023 Fig. 3), whose κ_lin = Γ_bg / v prices a shuttle"],
        ["shuttle, one rail", "10 to 100 µs (Jaewon)", "—", "10⁻⁵ to 10⁻⁴ a shuttle; loss 10⁻⁶",
         f"{_g(SPEED_M_S)} m/s over each rail's real length, every family; its heat is κ_lin d = Γ_bg × its time "
         f"({_g(n['anomalous_per_s'] / SPEED_M_S)} quanta a metre), nothing of its own (the paper's table); a "
         "rotation by d slots is d rails; no error a shuttle. “Against the shuttling speed”, above, runs the speed "
         "law instead"],
        ["split", f"{_g(n['split_us'])} µs", f"6 (Helios: 2 or 4.16) {pend}", pend,
         f"{_g(n['split_q'])} a split, {_g(n['split_us'])} µs (the paper's table, per operation)"],
        ["merge", f"{_g(n['merge_us'])} µs", f"6 (Helios: grouped with the split) {pend}", pend,
         f"{_g(n['merge_q'])} a merge, {_g(n['merge_us'])} µs (the paper's table, per operation)"],
        ["in-chain swap", "—", "—", "—",
         f"<b>a <code>swap</code> instruction</b>: two neighbouring ions of a chain trade places, "
         f"{_g(n['swap_us'])} µs and {_g(n['swap_q'])} quanta on each, a physical swap with no gate error (the paper's "
         "table: Pino 2021 Table II, the axial heating bound). The only way a chain is reordered in place, "
         "written wherever an ion must reach its chain's end to leave (R42), on every family"],
        ["junction crossing", "100 µs, three rails (Jaewon: 50 to 200 µs)", "3 (Helios proxy: 0.014)",
         "10⁻³ to 10⁻² a junction, cool after; loss 10⁻⁵",
         f"{_g(n['junction_us'])} µs and {_g(n['junction_q'])} quanta on top of its rails"
         + (", its time added to theirs" if n["junction_adds_time"] else "")
         + " (the paper's table: Burton 2023 Table II, background-subtracted); no error a crossing"],
        ["when to cool", "—", "R7: one broadcast cool before a batch, if any pair is over the heat budget",
         "the same rule for all three families (Q2)",
         f"before a gate, only if either ion's n̄ exceeds 1 (the paper, Fig. 3): {_g(n['budget'])} above the "
         "cooled 0.05, counted from the last cool; never at the start, where every ion is cooled"],
    ]
    own = [
        ["junction step",
         f"swap-or-stay, one of 4 types a step (F3): 400 µs (Yb-Ba; Ba-Sr 312.5 µs). Two swaps 0.56 / "
         f"0.31, two stays 0.53 / 0.10. No fidelity measured; loss 10⁻⁵ a swap, 10⁻⁶ a stay"
         f"<br><b>This study:</b> from the paper's rows: {_g(n['c2lr_travel_um'])} µm at {_g(n['speed'])} m/s, "
         + (f"and one junction crossing, {_g(n['c2lr_us'])} µs and {_g(n['c2lr_swap_q'])} quanta whether the "
            "crystal changes leg or stays (the paper: &ldquo;both outcomes incur the same duration and "
            "heating&rdquo;); no error. "
            if n["stay_as_swap"] else
            f"{_g(n['c2lr_us'])} µs; {_g(n['c2lr_swap_q'])} on a crystal that changes leg (one junction crossing), "
            f"{_g(n['c2lr_stay_q'])} a stay; no error. ")
         + "Two crystals never cross: they trade legs by an enter, a "
         "<code>swap</code> instruction in the leg they share and an exit (R44)",
         f"the same time and cost as C2LR: 400 µs, the same heat and loss"
         f"<br><b>This study:</b> no exchange step: a merge half, a <code>swap</code> instruction and a split half "
         f"(80 + 200 + 80 µs), each half its path at {_g(n['speed'])} m/s and 1 µs a junction zone: h "
         f"{_g(n['wise_h'])} µs, x {_g(n['wise_x'])} µs, v {_g(n['wise_v'])} µs for a pair; heat of the merge, "
         "the swap, the split and the crossings",
         "a degree-2 corner, 10 µs; heat from the shared junction row"
         f"<br><b>This study:</b> a bend: its rails' real length at {_g(n['speed'])} m/s, no junction charge"],
        ["waveform overheads", "10 µs interpolation a step; 20 µs crystal rotation (Yb-Ba)"
         "<br><b>This study:</b> inside the 400 µs (deck T2 to T4)",
         f"switch word 21 µs; shims 128 × 3 µs = {_g(n['shim'])} µs before each layer; shim drift 25 mV/m a "
         f"reconfiguration<br><b>This study:</b> not charged: the paper's table has no shim, and every operation "
         "takes its table time; no drift error", "—"],
        ["reorder", "reorder-or-not: 93 µs, +19.5 / 7 mq (Helios: 0.007); loss 10⁻⁶"
         f"<br><b>This study:</b> an in-chain swap, {_g(n['reorder_us'])} µs and {_g(n['reorder_q'])} quanta on a "
         "reversed crystal (the paper's row); the router has no use for it", "—", "—"],
        ["ion swap", "done by swap-or-stay"
         f"<br><b>This study:</b> an enter, a <code>swap</code> instruction ({_g(n['merge_us'])} µs merge, "
         f"{_g(n['swap_us'])} µs and {_g(n['swap_q'])} quanta on each, {_g(n['split_us'])} µs split, as a gate in a "
         "leg merges and splits) and an exit: never two crystals crossing (R44)",
         f"zone to zone, one step (F4). Error ~5 × 10⁻³ (two-ion swap, Jaewon); loss ~10⁻⁶. Heat: split + merge = 12. "
         f"Time: t0 = {_g(n['t0'])} µs, split + merge = 160 µs, two-ion swap 42 to 120 µs (Jaewon). {pend}"
         f"<br><b>This study:</b> a merge half, a <code>swap</code> instruction and a split half, "
         f"{_g(n['wise_h'])} µs between neighbours; {_g(n['merge_q'])} on the ion that merges, {_g(n['swap_q'])} "
         f"on each from the swap, {_g(n['split_q'])} on the ion that splits; no error",
         "GateSwap = 3 CX: 3 × 70 µs and 3 × the two-qubit error"
         f"<br><b>This study:</b> no gate swap: the paper's table instead, a physical swap, one <code>swap</code> "
         f"instruction for each neighbour an ancilla passes on its way to its chain's end (R42), {_g(n['swap_us'])} µs "
         f"and {_g(n['swap_q'])} quanta on each ion, no gate error"],
        ["bulk transport", "—",
         "a reconfiguration, (2m + kn) × t0, at worst 22 ms, serial (F5)"
         "<br><b>This study:</b> the router's real steps; the census shows the worst case",
         f"a ring hop, split / move / merge {_g(n['cy_split'])} / {_g(n['cy_move'])} / {_g(n['cy_merge'])} µs; "
         "about 3 rotations a round (Q1)<br><b>This study:</b> the swaps that bring each ancilla to its chain's end "
         f"(R42), then split {_g(n['split_us'])} µs, the move "
         f"its rails' real length at {_g(n['speed'])} m/s, merge 80 µs"],
        ["broadcast", "a step reaches one chain position (F2): a leg's two crystals one position at a time",
         f"the same (F2); a layer's pulse leaves the zones it skips a residual {_g(n['residual'])} (deck T9)"
         "<br><b>This study:</b> not charged (the paper has no such channel)",
         "the same (F2), with each trap's laser switched by itself: one position in every trap a step plays in"],
    ]
    return (
        '<details id="g3-costs"><summary>What every family pays: the cost terms</summary>'
        "<p>Every term of the error model with its time and error, then each architecture&rsquo;s own, as the "
        "team&rsquo;s feedback lists them (F1). <b>This study charges</b> is what the points on this page were run "
        "with, read from the physics, the noise model and the prices the sweep uses. Where the feedback marks a "
        "value for the noise-model team to verify, the sweep keeps the noise model&rsquo;s own until it is. Ion "
        "loss is listed as Jaewon&rsquo;s report gives it; nothing here charges it.</p>"
        + _table(["term", "time", "error, and the Stim channel", "ion loss (Jaewon)", "This study charges"], shared,
                 f"<b>The error model, the same for every family</b> ({NOISE_ID})")
        + _table(["term", "time", "heating, gate mode (quanta)", "error and ion loss (Jaewon)", "This study charges"], motion,
                 f"<b>Cooling, motion and transport, the same for every family</b> ({PHYSICS_ID})")
        + _table(["term", "C2LR", "WISE", "Cyclone"], own, "<b>Each architecture&rsquo;s own</b>")
        + "</details>"
    )
