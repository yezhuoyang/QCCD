"""What a test needs beyond the repository and standard Python, said in one place.

Mark a test with the need (`@pytest.mark.node`, or `pytestmark = pytest.mark.browser` for a whole
file).  Where the need is not met the test is skipped, with the need's name as the reason.

On a machine that is meant to have a need, its absence is a fault and not a reason to skip:

    python -m pytest --require node,browser,compiler

stops at once when one of them is missing.  GitHub requires all it installs, so a tool that stops
being found there cannot quietly switch its tests off.

Three needs are also recognised when a test runs into them: code that looks for the QCCDCert build,
for the third-party schedule or for Lean raises an error of its own, and that error is the same skip.
"""

from __future__ import annotations

import functools
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from chrome_path import CHROME  # noqa: E402


def _history() -> bool:
    if shutil.which("git") is None:
        return False
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT, capture_output=True, text=True)
    return shallow.returncode == 0 and shallow.stdout.strip() == "false"


def _node() -> bool:
    return shutil.which("node") is not None


def _browser() -> bool:
    return _node() and CHROME is not None


def _tool(name: str) -> bool:
    from qccd.toolchain import Toolchain
    return getattr(Toolchain.discover(), name) is not None


def _compiler() -> bool:
    """The compiler, and qiskit: the check of what it made reads the source circuit with it."""
    return _tool("qccdc") and importlib.util.find_spec("qiskit") is not None


def _cert() -> bool:
    from qccd.cert.toolchain import available
    return available()


def _lean() -> bool:
    from qccd.distributed.ir import proof
    try:
        return bool(proof._lean())
    except proof.LeanMissing:
        return False


def _pyodide() -> bool:
    from qccd.site import debugpage
    return debugpage.release().is_file()


def _deck() -> bool:
    from qccd.ir.import_deck import DEFAULT_HTML
    return (ROOT / DEFAULT_HTML).exists()


#: what `pip install -e ".[agent,official,site]"` brings that the tests import themselves
EXTRAS = ("numpy", "scipy", "stim", "pymatching", "ldpc", "sinter", "qiskit", "fastapi", "uvicorn", "pydantic", "mcp",
          "psycopg")


def _extras() -> bool:
    return all(importlib.util.find_spec(m) for m in EXTRAS)


#: the need -> (what the skip says, whether this machine has it)
NEEDS = {
    "history": ("every commit: `git fetch --unshallow`", _history),
    "extras": ("the optional packages: `pip install -e \".[agent,official,site]\"`", _extras),
    "node": ("Node.js", _node),
    "browser": ("Node.js and Chrome", _browser),
    "compiler": ("the compiler and qiskit: `qccd toolchain install` and `pip install qiskit`", _compiler),
    "checker": ("the Lean checker: `qccd toolchain install`", lambda: _tool("qcheck")),
    "lean": ("the Lean release that qccd/distributed/ir/lean/lean-toolchain names", _lean),
    "cert": ("a QCCDCert build, which is private until its paper is out", _cert),
    "pyodide": ("Python for the browser: `python -c \"from qccd.site import debugpage; debugpage.pyodide_files()\"`", _pyodide),
    "deck": ("the 24-ancilla schedule's page, which is third-party and not in the repository", _deck),
}
#: the error that says a need is missing, met while the test runs -> the need
RAISED = {("qccd.cert.toolchain", "ToolchainMissing"): "cert", ("qccd.ir.import_deck", "DeckMissing"): "deck",
          ("qccd.distributed.ir.proof", "LeanMissing"): "lean"}


@functools.cache
def has(need: str) -> bool:
    return bool(NEEDS[need][1]())


def pytest_addoption(parser):
    parser.addoption("--require", default="", metavar="NEED[,NEED]",
                     help="fail, instead of skipping, a test whose need is missing: " + ", ".join(NEEDS))


def pytest_configure(config):
    for need, (what, _) in NEEDS.items():
        config.addinivalue_line("markers", f"{need}: needs {what}")
    config.required = {n.strip() for n in config.getoption("--require").split(",") if n.strip()}
    unknown = config.required - set(NEEDS)
    if unknown:
        raise pytest.UsageError(f"--require: no such need {sorted(unknown)}; there are {list(NEEDS)}")
    absent = [f"{need} ({NEEDS[need][0]})" for need in sorted(config.required) if not has(need)]
    if absent:
        raise pytest.UsageError("--require: this machine lacks " + ", ".join(absent))


def _missing(item, need: str):
    message = f"needs {NEEDS[need][0]}"
    if need in item.config.required:
        pytest.fail(f"{message}, and --require says this machine has it", pytrace=False)
    pytest.skip(message)


def _run(item):
    try:
        return (yield)
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] in EXTRAS:
            _missing(item, "extras")
        raise
    except Exception as exc:
        for (module, name), need in RAISED.items():
            kind = getattr(sys.modules.get(module), name, None)
            if kind is not None and isinstance(exc, kind):
                _missing(item, need)
        raise


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    for need in NEEDS:
        if item.get_closest_marker(need) is not None and not has(need):
            _missing(item, need)
    return (yield from _run(item))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    return (yield from _run(item))


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    """A file that imports an optional package at its top is skipped whole where that is missing."""
    report = yield
    missing = re.search(r"No module named '(\w+)", str(report.longrepr)) if report.failed else None
    if missing and missing[1] in EXTRAS and "extras" not in collector.config.required:
        report.outcome = "skipped"
        report.longrepr = (str(collector.path), 0, f"Skipped: needs {NEEDS['extras'][0]}")
    return report


@pytest.fixture
def section_pages(tmp_path):
    """Build one section of the website (qccd/site/sections/) and see what it wrote, without the bar
    and the search index that every page gets: `section_pages(home.build)` is `{address: {page,
    depth, active, app, extra}}`, and with `whole=True` the `Site` itself.  `tasks=[]` leaves the
    boards' entries out."""
    from qccd.site.sections.site import Site

    def run(build, whole: bool = False, **content):
        site = Site(tmp_path)
        vars(site).update(content)
        site.put_pages = {}

        def put(rel, page, depth, active, app=False, extra=""):
            site.put_pages[rel] = {"page": page, "depth": depth, "active": active, "app": app, "extra": extra}
        site.put = put
        build(site)
        return site if whole else site.put_pages
    return run
