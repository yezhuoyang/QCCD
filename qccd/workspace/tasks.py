"""Task releases and the workspace lockfile.

A TASK RELEASE fixes everything a score depends on that the participant does not choose:
the circuit, the physics tables, the fixed architecture blocks, the checks an entry must
pass, the metrics and their units, the ranking metric, the numerical policy and the
evaluator identity.  It is an immutable directory

    releases/<task>@<release>/release.json     the manifest (digest-pinned files)
                              circuit.qasm     the circuit, byte for byte
                              physics.json     the fixed blocks' trusted values

and its identity is the digest of `release.json`'s canonical form.  Each release is one
LEADERBOARD ("board") of the website, known to people by its title ("BB [[144,12,12]]").

A workspace is general: it holds any number of designs and submits any of them to any board
(`find_board` by title or short name; a submission records the exact release and digest it
was graded against, so a result never silently changes meaning).  A workspace made before
that (lockfile v1) pinned one release; it still opens, and that release is its default.

What a participant MAY change is the design (geometry, zones, capacities, wiring,
control) and the hardware program.  The physics (`primitives`, `heating`, `species`,
`budget`) is the release's `physics.json`: an entry is scored with the release's numbers
wherever the release has one (`scored_device`).  Where it has none -- a junction of a degree
the release never prices -- the design's own number is used and listed as an addition, so
the leaderboard can tell such an entry apart (the user's decision of 2026-10-29).  The
budget is the release's, whole.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .jsonsafe import canonical_text, digest, normalize_numbers, strict_loads

__all__ = ["TaskRelease", "ReleaseError", "RELEASES_DIR", "find_release", "list_releases", "find_board",
           "list_boards", "DEFAULT_BOARD", "write_lock", "read_lock", "LOCK_NAME", "physics_mismatch",
           "FIXED_BLOCKS", "board_device", "scored_device"]

RELEASES_DIR = Path(__file__).resolve().parent / "releases"
LOCK_NAME = "qccd.lock.json"
FIXED_BLOCKS = ("primitives", "heating", "species", "budget")
#: the board a general workspace uses where it needs one without being told (its first device, the
#: physics and cost tables -- the same on every board); never shown to people
DEFAULT_BOARD = "ghz4@1"


class ReleaseError(ValueError):
    pass


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class TaskRelease:
    root: Path
    manifest: dict

    @property
    def id(self) -> str:
        return f"{self.manifest['task']}@{self.manifest['release']}"

    @property
    def digest(self) -> str:
        return digest(self.manifest)

    @property
    def circuit_path(self) -> Path:
        return self.root / self.manifest["circuit"]["file"]

    def circuit_text(self) -> str:
        return self.circuit_path.read_text(encoding="utf-8")

    def physics(self) -> dict:
        return json.loads((self.root / self.manifest["physics"]["file"]).read_text(encoding="utf-8"))

    def detectors(self) -> dict | None:
        """A memory board's detector spec (qccd.detectors), or None for a board without one."""
        q = self.manifest.get("qec")
        if not q:
            return None
        return json.loads((self.root / q["detectors"]["file"]).read_text(encoding="utf-8"))

    @property
    def required_checks(self) -> list:
        return list(self.manifest["required_checks"])

    @property
    def title(self) -> str:
        return str(self.manifest.get("title") or self.manifest["task"])

    @property
    def gate_sets(self) -> tuple:
        """The native gate sets this board takes a program in (`qccd.ir.gate_sets`): the ones its
        manifest names (`gate_sets`), or, where it names none, every set -- each set's entangling
        pulse is priced and noised as the machine's one two-qubit primitive, so the board's physics
        and noise model read either -- and the grade report and the leaderboard say which an
        entry used.  A release that pins a set says so, and a program in another is refused."""
        from ..ir.gate_sets import GATE_SETS
        named = self.manifest.get("gate_sets")
        return tuple(named) if named else GATE_SETS

    def board(self) -> dict:
        """What a person (or an agent speaking to one) is shown about this board: its title."""
        m = self.manifest
        out = {"title": self.title, "about": m.get("description"), "rank_by": m.get("rank_by"),
               "suggested_start": m.get("starter"), "id": self.id, "track": m.get("track")}
        if m.get("rules"):
            out["rules"] = m["rules"]
        if m.get("gate_sets"):
            out["gate_sets"] = list(m["gate_sets"])
        if m.get("qec"):
            out["memory_experiment"] = {k: m["qec"].get(k) for k in ("experiment", "noise", "ler")}
        return out

    def summary(self) -> dict:
        m = self.manifest
        return {"id": self.id, "digest": self.digest, "title": m.get("title"),
                "track": m.get("track"), "rank_by": m.get("rank_by"),
                "metrics": m.get("metrics"), "required_checks": m.get("required_checks"),
                "physics": {k: v for k, v in m["physics"].items() if k != "file"},
                "evaluator": m.get("evaluator"), "numerical_policy": m.get("numerical_policy"),
                "design_variables": m.get("design_variables"),
                "allowed_transformations": m.get("allowed_transformations"),
                "starter": m.get("starter"), "order": m.get("order"), "description": m.get("description"),
                "qec": ({k: m["qec"].get(k) for k in ("experiment", "noise", "ler")} if m.get("qec") else None),
                **({"rules": m["rules"]} if m.get("rules") else {}),
                **({"gate_sets": list(m["gate_sets"])} if m.get("gate_sets") else {})}

    def verify_files(self) -> None:
        """Every file the manifest pins must hash to its pinned digest."""
        refs = [self.manifest["circuit"], self.manifest["physics"]]
        if self.manifest.get("qec"):
            refs.append(self.manifest["qec"]["detectors"])
        for ref in refs:
            p = self.root / ref["file"]
            if not p.is_file():
                raise ReleaseError(f"{self.id}: {ref['file']} is missing")
            got = _sha256_file(p)
            if got != ref["digest"]:
                raise ReleaseError(f"{self.id}: {ref['file']} digest {got} != pinned {ref['digest']}")

    @classmethod
    def load(cls, root: Path) -> "TaskRelease":
        root = Path(root)
        man = strict_loads((root / "release.json").read_bytes())
        if man.get("kind") != "qccd.task_release" or man.get("version") != 1:
            raise ReleaseError(f"{root}: not a qccd.task_release v1")
        from ..ir.gate_sets import GATE_SETS
        gs = man.get("gate_sets")
        if gs is not None and (not isinstance(gs, list) or not gs or not set(gs) <= set(GATE_SETS)):
            raise ReleaseError(f"{root}: gate_sets must be a non-empty list of {', '.join(GATE_SETS)}")
        rel = cls(root=root, manifest=man)
        rel.verify_files()
        return rel


def list_releases(extra: Path | None = None) -> list:
    out = []
    for base in [RELEASES_DIR] + ([Path(extra)] if extra else []):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if (d / "release.json").is_file():
                    out.append(TaskRelease.load(d))
    return out


def find_release(ref: str, extra: Path | None = None) -> TaskRelease:
    """`<task>@<release>` -> the release, verified."""
    if "@" not in ref:
        raise ReleaseError(f"{ref!r}: name a release as <task>@<release>")
    for base in [RELEASES_DIR] + ([Path(extra)] if extra else []):
        d = base / ref
        if (d / "release.json").is_file():
            return TaskRelease.load(d)
    have = [r.id for r in list_releases(extra)]
    raise ReleaseError(f"no task release {ref!r} (have: {have})")


def _norm(s: str) -> str:
    return "".join(c for c in str(s).lower() if c.isalnum())


def list_boards(extra: Path | None = None) -> list:
    """Every board, the newest release of each task, in the website's order."""
    newest: dict = {}
    for r in list_releases(extra):
        t = r.manifest["task"]
        if t not in newest or int(r.manifest["release"]) > int(newest[t].manifest["release"]):
            newest[t] = r
    return sorted(newest.values(), key=lambda r: (int(r.manifest.get("order", 99)), r.title))


def find_board(ref: str | None, extra: Path | None = None) -> TaskRelease:
    """A board by what a person calls it: its title ("BB [[144,12,12]]", "surface code"), its
    short name ("bb144"), or an exact release id.  Unique or refused, with the boards there are."""
    boards = list_boards(extra)
    if not ref or not str(ref).strip():
        raise ReleaseError("name a board: " + "; ".join(b.title for b in boards))
    ref = str(ref).strip()
    if "@" in ref:
        return find_release(ref, extra)
    want = _norm(ref)
    for test in (lambda b: _norm(b.title) == want or _norm(b.manifest["task"]) == want,
                 lambda b: want in _norm(b.title) or want in _norm(b.manifest["task"])):
        hits = [b for b in boards if test(b)]
        if len(hits) > 1 and "memory" not in want:
            # "surface code" is the syndrome-round board people have always meant; its memory board
            # (ranked by the logical error rate) is named with the word "memory"
            plain = [b for b in hits if not b.manifest.get("qec")]
            hits = plain if len(plain) == 1 else hits
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise ReleaseError(f"{ref!r} could be: " + "; ".join(b.title for b in hits))
    raise ReleaseError(f"no board {ref!r}; the boards are: " + "; ".join(b.title for b in boards))


#: keys of a physics block that describe a number rather than being one: never an addition,
#: never an override, whatever they say
DESCRIPTIVE_KEYS = frozenset({"note", "notes", "source", "sources", "label", "about", "comment"})
_MISSING = object()


def _bare(x):
    """A physics value without its descriptive keys, numbers in one spelling: what is compared."""
    if isinstance(x, Mapping):
        return {k: _bare(v) for k, v in x.items() if k not in DESCRIPTIVE_KEYS}
    if isinstance(x, list):
        return [_bare(v) for v in x]
    return x


def _same(a, b) -> bool:
    return canonical_text(normalize_numbers(_bare(a))) == canonical_text(normalize_numbers(_bare(b)))


def _pricing(release: TaskRelease) -> str | None:
    """How the release prices a design: None (its physics blocks, merged as below) or `paper`
    (`qccd.arch.paper.PRICING`: the paper's table on the design's measured geometry)."""
    return ((release.manifest.get("physics") or {}).get("pricing")) or None


def _paper_scored(arch_doc: Mapping, release: TaskRelease) -> tuple[dict, dict]:
    """A design on a release priced by the paper's table: its geometry measured (each rail its real
    length, from its family's element sizes), the table's rows composed into its family's steps,
    nothing of the design's own physics used.  A number the design carries that differs from the
    priced machine's is listed in `ignored`, a declared rail length among them."""
    from ..arch import paper
    priced = paper.machine(arch_doc, physics_doc=release.physics())
    ignored: list = []

    def walk(d, r, path):
        if isinstance(d, Mapping):
            for k, v in d.items():
                if k in DESCRIPTIVE_KEYS:
                    continue
                walk(v, r.get(k, _MISSING) if isinstance(r, Mapping) else _MISSING, path + (str(k),))
        elif r is _MISSING or not _same(d, r):
            ignored.append(".".join(path))

    for b in FIXED_BLOCKS:
        if b in arch_doc:
            walk(arch_doc[b], priced.get(b, _MISSING), (b,))
    mine = {sg["id"]: sg.get("length") for sg in (arch_doc.get("geometry") or {}).get("segments") or ()}
    for sg in (priced.get("geometry") or {}).get("segments") or ():
        if mine.get(sg["id"]) is not None and not _same(mine[sg["id"]], sg["length"]):
            ignored.append(f"geometry.segments.{sg['id']}.length")
    return priced, {"added": [], "ignored": ignored, "pricing": "paper", "family": paper.family_of(arch_doc)}


def scored_device(arch_doc: Mapping, release: TaskRelease) -> tuple[dict, dict]:
    """The machine a design is scored as on `release`, and what of its own physics that kept.

    A release whose physics says `"pricing": "paper"` prices the design by the paper's table on
    its measured geometry instead (`_paper_scored`, `qccd.arch.paper`): what follows is the rule
    for every other release.

    Geometry, zones, control and wiring are the design's.  The fixed blocks are the release's,
    except where the release has no number at all and the design brings one -- a
    `junction_cross` curve for a degree the release never prices, say: then the design's is
    used, and listed in `added` (dotted paths).  A number the design changed where the release
    has one is not used, and is listed in `ignored`; one it merely kept from the template every
    design starts from is neither.  The `budget` is the release's, whole: what a design declares
    there is `ignored`.  Lists (a curve's points) are one number each.  A C2LR machine keeps its
    C2LR primitives and species pair wherever they differ from the release's, listed in `added`.

        doc, note = scored_device(design, release)   # note = {"added": [...], "ignored": [...]}
    """
    from ..arch.template import template_doc

    if _pricing(release) == "paper":
        return _paper_scored(arch_doc, release)
    ref = release.physics()
    tpl = template_doc()
    added: list = []
    ignored: list = []

    def merge(r, d, t, path):
        if d is _MISSING:
            return r
        if isinstance(r, Mapping) and isinstance(d, Mapping):
            out = dict(r)
            tt = t if isinstance(t, Mapping) else {}
            for k, v in d.items():
                if k in DESCRIPTIVE_KEYS:
                    continue
                m = merge(r.get(k, _MISSING), v, tt.get(k, _MISSING), path + (str(k),))
                if m is not _MISSING:
                    out[k] = m
            return out
        if r is _MISSING:
            if t is not _MISSING and _same(d, t):
                return _MISSING          # the template's number, which this release does without
            added.append(".".join(path))
            return d
        if not _same(d, r) and (t is _MISSING or not _same(d, t)):
            ignored.append(".".join(path))
        return r

    doc = dict(arch_doc)
    for b in FIXED_BLOCKS:
        if b not in ref:
            continue
        if b == "budget":
            mark = len(added)
            merge(ref[b], doc.get(b, _MISSING), tpl.get(b, _MISSING), (b,))
            ignored.extend(added[mark:])        # a budget figure the design adds is not used either
            del added[mark:]
            doc[b] = ref[b]
        else:
            doc[b] = merge(ref[b], doc.get(b, _MISSING), tpl.get(b, _MISSING), (b,))
    # A C2LR device keeps what makes it one, as a C2LR board's physics does (docs/c2lr.md, and
    # the bench's `with_physics`): its steps' primitives, the merge/split a gate in one leg
    # entails, and its species pair.  Where the release has other numbers there (a shuttle
    # board), the device's are used and listed in `added`.
    if str((arch_doc.get("control") or {}).get("model", "")) == "c2lr":
        from ..arch.c2lr import C2LR_PHYSICS, c2lr_primitives, c2lr_species
        pair = str((arch_doc.get("species") or {}).get("pair", ""))
        own = dict(arch_doc.get("primitives") or {})
        keep = {"primitives": c2lr_primitives(pair) if pair in C2LR_PHYSICS else
                {k: own[k] for k in ("swap_or_stay", "reorder_or_not", "merge", "split") if k in own},
                "species": c2lr_species(pair) if pair in C2LR_PHYSICS else {}}
        for b, values in keep.items():
            if b not in ref:
                continue
            for k, v in values.items():
                cur = (doc.get(b) or {}).get(k, _MISSING)
                if k in DESCRIPTIVE_KEYS or (cur is not _MISSING and _same(cur, v)):
                    continue
                doc[b] = {**dict(doc.get(b) or {}), k: v}
                p = f"{b}.{k}"
                added[:] = [x for x in added if x != p and not x.startswith(p + ".")] + [p]
                ignored[:] = [x for x in ignored if x != p and not x.startswith(p + ".")]
    return doc, {"added": added, "ignored": ignored}


def board_device(arch_doc: Mapping, release: TaskRelease) -> dict:
    """The machine a design is entered on `release` with: `scored_device`'s.

    A design that never set its own physics takes the board's, so a board with physics of its
    own (`qccd-physics@2`) can be entered by any design; one that adds a number the board does
    not have keeps it, flagged by the grader; one that changed a number the board has is entered
    with the board's.  For a design already carrying the board's physics, on a board whose
    physics is the template's, the design comes back unchanged.
    """
    return scored_device(arch_doc, release)[0]


def physics_mismatch(arch_doc: Mapping, release: TaskRelease) -> list:
    """The fixed blocks whose values differ from the release's trusted physics (on a release priced
    by the paper's table, from the machine that table makes of the design: its family's composed
    steps are the release's, not the design's own)."""
    ref = release.physics()
    if _pricing(release) == "paper":
        from ..arch import paper
        ref = paper.machine(arch_doc, physics_doc=ref)
    out = []
    for b in FIXED_BLOCKS:
        if canonical_text(normalize_numbers(arch_doc.get(b))) != canonical_text(normalize_numbers(ref.get(b))):
            out.append(b)
    return out


# ------------------------------------------------------------------ the lockfile

def write_lock(root: Path, release: TaskRelease | None, workspace_id: str, *,
               evaluator: Mapping, schemas: Mapping, mode: str = "task") -> Path:
    """Version 2 (a general workspace, no board) unless a release is named: then version 1, the
    old pinned form (kept for tools that still make one)."""
    if release is None:
        lock = {"kind": "qccd.lock", "version": 2, "workspace_id": workspace_id,
                "evaluator": dict(evaluator), "schemas": dict(schemas)}
        p = Path(root) / LOCK_NAME
        p.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return p
    lock = {
        "kind": "qccd.lock", "version": 1,
        "workspace_id": workspace_id,
        "mode": mode,                       # task | exploratory
        "task": {"id": release.id, "digest": release.digest,
                 "circuit_digest": release.manifest["circuit"]["digest"],
                 "physics_digest": release.manifest["physics"]["digest"]},
        "evaluator": dict(evaluator),
        "schemas": dict(schemas),
        "numerical_policy": release.manifest.get("numerical_policy"),
    }
    p = Path(root) / LOCK_NAME
    p.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return p


def read_lock(root: Path) -> dict:
    p = Path(root) / LOCK_NAME
    lock = strict_loads(p.read_bytes())
    if lock.get("kind") != "qccd.lock" or lock.get("version") not in (1, 2):
        raise ReleaseError(f"{p}: not a qccd.lock (v1 or v2)")
    return lock


def build_release(task: str, release: str, circuit_text: str, physics: Mapping, *,
                  title: str, description: str, out_dir: Path, metrics: list,
                  rank_by: str, starter: Mapping | None = None, stabilizers=None,
                  limits: Mapping | None = None, order: int | None = None,
                  qec: Mapping | None = None, rank_table: str = "qccdsim_jones",
                  tables: list | None = None, goal: str | None = None,
                  track: str = "codesign-artifact", rules: str | None = None,
                  gate_sets: list | None = None, pricing: str | None = None) -> Path:
    """Write a release directory (a maintainer tool; releases are immutable once published).
    `goal` names the leaderboard goal the release belongs to when it is not Goal 1's
    (`OfficialService.GOALS`).  `track` is the family of boards it is ranked beside (the C2LR
    boards' own, `c2lr`); `rules` the rule set (`qccd/ruleset/library`) its entries are judged
    by as well as by the replay's rules (the grader's rules stage); `gate_sets` the native gate
    sets it takes a program in (`qccd.ir.gate_sets`), left out for every set; `pricing` how a
    design is priced: left out, by the physics blocks (`scored_device`); `paper`, by the paper's
    table on the design's measured geometry (`qccd.arch.paper`)."""
    d = Path(out_dir) / f"{task}@{release}"
    d.mkdir(parents=True, exist_ok=False)
    (d / "circuit.qasm").write_bytes(circuit_text.encode("utf-8"))
    # every file is written with LF line ends, on Windows too: a release's files are pinned by
    # digest, and served and compared byte for byte
    (d / "physics.json").write_bytes(
        (json.dumps(normalize_numbers(dict(physics)), indent=1, sort_keys=True, ensure_ascii=False)
         + "\n").encode("utf-8"))
    man: dict[str, Any] = {
        "kind": "qccd.task_release", "version": 1,
        "task": task, "release": release, "title": title, "description": description,
        "track": str(track),
        "circuit": {"file": "circuit.qasm", "digest": _sha256_file(d / "circuit.qasm")},
        "physics": {"file": "physics.json", "digest": _sha256_file(d / "physics.json"),
                    "model": "corrected", "rank_table": rank_table,
                    "tables": list(tables or ["qccdsim_jones", "transport_excitation"]),
                    "fixed_blocks": list(FIXED_BLOCKS),
                    **({"pricing": str(pricing)} if pricing else {})},
        "design_variables": ["geometry", "zone_types", "control", "name", "description"],
        "allowed_transformations": ["insert:cool"],
        "required_checks": ["bundle", "device", "physics_lock", "program", "rules",
                            "certificate_binding", "lean_certificate", "semantics",
                            "correspondence", "metrics"],
        "metrics": metrics,
        "rank_by": rank_by,
        "numerical_policy": {"float_rel_tol": 1e-9, "float_abs_tol": 1e-12,
                             "time_unit": "ms", "compare": "rel_or_abs"},
        "limits": {"max_bundle_bytes": 64 * 1024 * 1024, "max_nodes": 2000,
                   "max_instructions": 500000, "lean_timeout_s": 1800,
                   "compile_timeout_s": 600},
        "evaluator": {"name": "qccd-reference-evaluator", "contract": "1"},
    }
    if limits:
        man["limits"].update(dict(limits))
    if order is not None:
        man["order"] = int(order)
    if goal:
        man["goal"] = str(goal)
    if rules:
        from ..ruleset import load as load_rules
        man["rules"] = load_rules(str(rules)).name       # refused here if no such set
    if gate_sets:
        from ..ir.gate_sets import resolve
        man["gate_sets"] = sorted({resolve(g) for g in gate_sets})      # refused here if no such set
    if starter:
        man["starter"] = dict(starter)
    if stabilizers:
        man["stabilizers"] = list(stabilizers)
    if qec:
        # a MEMORY board: the circuit is a QEC memory experiment, graded by its logical error rate
        # under a named noise model (qccd.qec); `qec` = {experiment, detectors (the spec), noise, ler}
        (d / "detectors.json").write_bytes(
            (json.dumps(qec["detectors"], indent=1, sort_keys=True) + "\n").encode("utf-8"))
        man["qec"] = {"experiment": qec["experiment"], "noise": qec["noise"], "ler": dict(qec["ler"]),
                      "detectors": {"file": "detectors.json", "digest": _sha256_file(d / "detectors.json")}}
        # Goal 1's leaderboard reads these: what a row's rate is divided by, and the ion count
        for key in ("logical_qubits", "n_ions"):
            if qec.get(key) is not None:
                man["qec"][key] = int(qec[key])
        man["required_checks"].append("ler")
    (d / "release.json").write_bytes(
        (json.dumps(man, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    return d
