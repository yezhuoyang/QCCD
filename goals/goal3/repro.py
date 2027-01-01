"""The study's reproduced experiments: their names, and the chain's noise model.

Two published experiments are run again beside the study (the user, 2026-12-25: "we should reproduce these
experiments ... show that we can get similar result first"; "everyone should see the reproduction result"):

* Quantinuum Helios's colour-code memories at distance 3, 5 and 7 (arXiv:2610.24077), on the study's Helios;
* IonQ's eight codes on a 40-ion stationary chain (arXiv:2606.06455), on the family `Chain`
  (`families.REPRODUCED`), each under two noise models: the chain's own, `CHAIN_NOISE`, and the study's
  graded model unchanged.

They are campaigns of their own, of kind `reproduction` (qccd/official/campaigns.py), and the study's page
draws them as one group after its eight codes (qccd/site/goal3.py, `repro`).  Every name here is the user's
(2026-12-25).  The chain's eight tasks are `CAMPAIGN` (goals/goal3/chain40: recorded rows of a hand-built
schedule, built by chain40/build.py); Helios's come later in a campaign beside it, `HELIOS_CAMPAIGN` (the
user, 2026-12-25).  `CHAIN_NOISE` is a model like the study's: its text in qccd/evalset/library, its line in
`qccd.qec.noise.MODELS`, and its description `CHAIN_NOISE_ABOUT`, which that text carries word for word.
"""

from __future__ import annotations

import re

#: the chain's campaign beside the board's, Helios's beside that, and their kind
CAMPAIGN = "goal3-repro@1"
HELIOS_CAMPAIGN = "goal3-repro-helios@1"
KIND = "reproduction"
#: the papers
SOURCES = {"Helios": "arXiv:2610.24077", "Chain": "arXiv:2606.06455"}

#: Helios's colour-code memories, by distance
HELIOS = {3: "helios_color3_repro", 5: "helios_color5_repro", 7: "helios_color7_repro"}

#: the family of the stationary chain: one trap, no transport
CHAIN_FAMILY = "Chain"
#: the chain's eight codes as the paper names them: (the name's prefix, the paper's family, n, k, d)
CHAIN_CODES = (("bb", "BB", 18, 4, 3), ("bb", "BB", 24, 4, 4), ("bb", "BB", 30, 4, 5),
               ("gb", "GB", 16, 2, 4), ("gb", "GB", 26, 2, 5),
               ("tor", "Tor", 18, 2, 3), ("tor", "Tor", 16, 2, 4), ("con", "Con", 16, 4, 4))


def chain_task(prefix: str, n: int) -> str:
    """A chain task's name: `chain_bb18_repro`, the code's family and its qubits."""
    return f"chain_{prefix}{n}_repro"


def _chain() -> dict:
    out: dict = {}
    for prefix, fam, n, k, d in CHAIN_CODES:
        name = chain_task(prefix, n)
        if name in out:                     # two codes of one family and size: the pattern cannot name both
            raise ValueError(f"two chain codes would both be {name}")
        out[name] = {"code": f"{fam}[[{n},{k},{d}]]", "n": n, "logical_qubits": k, "distance": d}
    return out


#: every chain task, with its code
CHAIN = _chain()

#: the chain's own noise model.  The user's decision (2026-12-25): the reproduction's run A1, the study's
#: clause forms with the chain's published values for its machine and one fitted number.
CHAIN_NOISE = "ionq-chain-noise@1"
#: the one fitted number, as the depolarizing probability of BB[[18,4,3]]'s two-ion gate
CHAIN_P2 = 0.00783
#: what the model's description must say, in plain words (the user, 2026-12-25)
CHAIN_NOISE_ABOUT = (
    "The 40-ion stationary chain of arXiv:2606.06455, priced by this study's channels with the chain's own "
    "published numbers. One number is fitted, not measured: the two-qubit gate's error, 7.83e-3 as a "
    "depolarizing probability, chosen so that BB[[18,4,3]] in the Z basis gives the paper's 1.10e-2 per cycle and "
    "logical qubit; the paper's own benchmarks put that gate between 4.2e-3 and 9.2e-3. Each code's gate is that "
    "number scaled by the mean of its optimized qubit map in the paper's Fig. 12 where the figure gives one (four "
    "codes); the two toric codes and the concatenated code use it unchanged. The model misses the X basis: "
    "its X-memory rates are 0.38 to 0.89 of the measured ones, since it has almost no difference between the two "
    "bases and the experiment has one of 1.3 to 2.1. Reset error, the gates' leakage and the heating of the gate "
    "error are off, because the paper reports no number for them; transport heating and the repump at a cooling "
    "are off, because this machine has no such operation. A shot with a leaked ion is rejected, as the experiment "
    "does; the model rejects fewer shots than the experiment did (14% against 44% for BB[[18,4,3]] over six "
    "cycles).")
#: the settings, as data: each a value in the study's parameter names (qccd/evalset/library/qccd-noise@9.eval),
#: where it comes from, and whether it is fitted.  `r_2q` is an average infidelity: 4/5 of the depolarizing
#: probability.  From the reproduction's RESULTS.json (`parameters.A1`, `paper_device`, `fitted.A1`).
CHAIN_NOISE_SETTINGS = {
    "r_2q": {"value": CHAIN_P2 / 1.25, "fitted": True,
             "source": "fitted: DEPOLARIZE2 7.83e-3, to BB[[18,4,3]] ZZ = 1.10e-2; the paper gives the gate only in "
                       "figures (4.2e-3 optimized-map mean, Fig. 12, to 9.2e-3 simultaneous benchmark, Fig. 7)"},
    "r_1q": {"value": 3.2e-4, "source": "the paper's one-qubit gate error"},
    "p_readout": {"value": 9e-3, "source": "the paper's readout error"},
    "r_crosstalk_near": {"value": 8.7e-4, "source": "the paper's benchmark of an ion that is not measured during a "
                                                    "mid-circuit measurement; every ion shares the one trap"},
    "r_crosstalk_far": {"value": 0.0, "source": "no ion is in another trap"},
    "leak_mcm": {"value": 1.7e-3, "source": "leakage of an ion that is not measured, per mid-circuit measurement "
                                            "round; a shot with a leaked ion is rejected, as the experiment does"},
    "t_g": {"value": 1.28, "source": "the paper's Ramsey T2*, seconds: Gaussian dephasing"},
    "p_reset": {"value": 0.0, "source": "off: the paper reports no reset error"},
    "leak_1q": {"value": 0.0, "source": "off: the paper reports no gate leakage"},
    "leak_2q": {"value": 0.0, "source": "off: the paper reports no gate leakage"},
    "leak_idle_per_s": {"value": 0.0, "source": "off: the paper reports no idle leakage"},
    "heating": {"value": False, "source": "off: the paper reports no dependence of the gate on heat"},
}
#: the mean of each code's optimized qubit map in the paper's Fig. 12 (read off the figure); a code's two-qubit
#: error is `r_2q` times its mean over BB[[18,4,3]]'s.  The toric and concatenated codes have no histogram: 1.
CHAIN_MAP_MEAN = {"chain_bb18_repro": 42.6, "chain_bb24_repro": 42.1, "chain_bb30_repro": 73.1,
                  "chain_gb16_repro": 39.9, "chain_gb26_repro": 42.3}


def chain_scale(task: str) -> float | None:
    """What a chain task's gate error is of BB[[18,4,3]]'s, the fitted one: its Fig. 12 mean over BB[[18,4,3]]'s
    (1 for BB[[18,4,3]] itself).  None where the figure has no histogram of the code: the fitted number is then
    used unchanged."""
    return CHAIN_MAP_MEAN[task] / CHAIN_MAP_MEAN["chain_bb18_repro"] if task in CHAIN_MAP_MEAN else None


def chain_r_2q(task: str) -> float:
    """A chain task's two-qubit gate error under `CHAIN_NOISE`, an average infidelity: 4/5 of its depolarizing
    probability, which is `CHAIN_P2` times the task's Fig. 12 mean over BB[[18,4,3]]'s."""
    base = CHAIN_MAP_MEAN["chain_bb18_repro"]
    return CHAIN_P2 * (CHAIN_MAP_MEAN.get(task, base) / base) / 1.25


def tasks() -> dict:
    """Every reproduced experiment: its task name, its machine family, its paper and its noise models
    (None: the study's graded model, `boards.NOISE`)."""
    out = {name: {"family": "Helios", "source": SOURCES["Helios"], "distance": d, "noise": (None,)}
           for d, name in HELIOS.items()}
    for name, c in CHAIN.items():
        out[name] = {"family": CHAIN_FAMILY, "source": SOURCES["Chain"], **c, "noise": (CHAIN_NOISE, None)}
    return out


#: what the official service takes as a name (qccd/official/campaigns.py, `_NAME`)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@+-]{0,63}")
assert all(_NAME.fullmatch(n) for n in (CAMPAIGN, HELIOS_CAMPAIGN, CHAIN_NOISE, *tasks()))
