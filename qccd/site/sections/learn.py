"""The pages that teach: physics, the machine, the language and its rules, compilation, evaluation."""

from __future__ import annotations

import shutil

from .. import architecture_compilation, certpage, machinepage, rulespage
from .. import evaluation as evalpage
from .. import layers as layerspage
from ..certpage import compilation_page
from ..languagepage import build_examples, language_page
from ..machinesvg import device_svg, poster
from ..physicspage import build_phys_runs, physics_page
from ..rulespage import rules_page
from ..shell import PAGE, STYLE


def physics(site) -> None:
    runs = build_phys_runs(site.out, site.put)
    site.put("physics/index.html", physics_page(site.physics, runs), 1, "physics")


def machine(site) -> None:
    """The machine as a text: the page every later Learn page's object is defined on."""
    shown = machinepage.build_examples(site.out, site.put)
    site.put("machine/index.html", machinepage.page(PAGE, STYLE, shown), 1, "machine")
    print(f"  machine      {len(shown)} machines read as texts, each with a programme played on it")


def layers(site) -> None:
    """Studio pages with the 3-D stage, and the page about them."""
    shown, tmp = [], site.out / ".layers_tmp"
    for rel, page, facts in layerspage.studio_pages(tmp):
        site.put(rel, page, 1, "layers", app=True)
        shown.append(facts)
    shutil.rmtree(tmp, ignore_errors=True)
    site.put("layers/index.html", layerspage.page(PAGE, STYLE, shown), 1, "layers")
    print(f"  layers       {len(shown)} machines built in layers, each with a programme played on it")


def language(site) -> None:
    """The Language page and the Rules page, which are made from one set of examples."""
    statements, rules = build_examples(site.out, site.put)
    site.put("language/index.html", language_page(statements), 1, "language")
    runs = architecture_compilation.build_pages(site.out, site.put, device_svg)
    site.put("rules/index.html", rules_page(rules, runs), 1, "rules")
    for rel, blob in rulespage.downloads():
        site.write(rel, blob)
    shown = sum(which in rule for rule in rules.values() for which in ("pass", "fail"))
    print(f"  language     {len(statements)} statements, rules {len(rules)} with {shown} example pages, "
          f"{len(runs)} architecture runs")


def compilation(site) -> None:
    compiled = certpage.build_pages(site.out, site.put, poster)
    site.put("compilation/index.html", compilation_page(compiled), 1, "compilation")
    print(f"  compilation  QCCDCert, {len(compiled)} studio examples")


def evaluation(site) -> None:
    site.put("evaluation/index.html", evalpage.page(PAGE, STYLE, device_svg=device_svg), 1, "evaluation")
    for rel, blob in evalpage.files():
        site.write(rel, blob)
    print("  evaluation   the metrics, the noise model and two Goal 1 entries, recomputed")
