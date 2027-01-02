"""`qccd` workspace commands.

    qccd init [FOLDER]                       make FOLDER a workspace: any name you like, created if
                                             missing (default: this folder); any number of designs,
                                             every board
    qccd studio [--no-open] [--keep-alive]   start (or reuse) the service; open Studio paired;
                                             --keep-alive stays and restarts a killed service
    qccd serve                               run the service in the foreground
    qccd status | stop                       the service, sessions, head revision
    qccd agent install|uninstall|status --client codex|claude|cursor [--scope project]
    qccd agent connect --client codex [--thread ID | --new] [--url ws://127.0.0.1:PORT]
    qccd agent connect --client cursor       a NEW Cursor chat the Studio's messages run in
    qccd mcp --client codex|claude|cursor|generic [--channel]     (launched by the agent client)
    qccd validate [--json]                   draft grade of the head revision
    qccd compile --board TITLE [--adopt] [--gate-set ms|rzz]
                                             the real compiler on a board's circuit; --gate-set: the
                                             native gate set it lowers to (ms: R, VZ, MS, the default;
                                             rzz: R, VZ, RZZ, Quantinuum's)
    qccd submit --local --board "BB [[144,12,12]]" [--design NAME] [--wait]
                                             compile for the board, adopt, freeze, grade
    qccd boards                              the leaderboards a design can be submitted to
    qccd publish --submission SUB [--visibility public]   review + approve at this terminal
    qccd publish --approval AP --server URL  upload an approved bundle
    qccd import design/studio.json           a file written outside Studio, as a change set
    qccd export [--design NAME | --run ID]   save a design's (or a run's) files into exports/<name>/
    qccd ler --experiment surface3 [--design NAME] [--shots N] [--gate-set ms|rzz]
                                             the logical error rate of a design (memory experiment,
                                             reference compiler, the machine's noise model)
    qccd leaderboard [--board T] [--official] [--track compiler]   local or published rankings
    qccd bench run --compiler DIR [--only X] [--jobs N]   grade a compiler on the suite, locally
    qccd bench run --compiler DIR --board B [--device F]  ...or on one board's circuit (the C2LR boards)
    qccd bench suite | reports | show REPORT | init-compiler DIR
    qccd bench publish DIR --server URL      upload a compiler (a person confirms at this terminal)
    qccd task list [--campaign C]           Goal 3's shared tasks: every case and its status
    qccd task next [--repeat K] [--campaign C] [--gate-set ms|rzz] [--decoder pymatching|bposd|beam]
                   [--decoder-config JSON] [--decoder-module f.py:make --decoder-name N --decoder-version V
                    --decoder-description D --decoder-url U] [--decoder-args "..."]
                                             claim the shard most needed, fetch the kit, run, submit
    qccd task run CODE/POINT [--repeat K] [the same options]   one shard of that case
    qccd task run --all [--gate-set ms|rzz] [the same options]  one shard of EVERY case: claimed at once,
                                             each sampled, all submitted together
    qccd task claim --all [--gate-set ms|rzz] | CODE/POINT ...  claim one shard of every case (or of those
                                             named) at once, for running by hand; the seeds are kept
    qccd task submit result.json [more files or folders] [--decoder-description D --decoder-url U]
                                             results run by hand (python run.py --seed S --shots N --result F),
                                             any number at once: a folder sends every result in it
    qccd trace [--session S] [--prompt P] [--full | --json | --open | --program | --check]
                                             what an agent did for a request, step by step; as a
                                             program (instructions with time, memory, effects)

Entry points: `python -m qccd.workspace <command>`, or the `qccd` console script from
`pyproject.toml`, which falls through to the existing `python -m qccd` commands for
everything not listed here (so `qccd studio` without `--live` semantics is unchanged
when run outside a workspace).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser
from pathlib import Path
from ..ir.gate_sets import label as gate_set_label

__all__ = ["main", "COMMANDS"]

#: what `--gate-set` says of itself wherever a command compiles (`qccd.ir.gate_sets`)
GATE_SET_HELP = ("the native gate set the compiler lowers to: ms (R, VZ and the entangling pulse MS; the "
                 "default) or rzz (R, VZ and RZZ: Quantinuum's native set).  rzz needs a compiler built from "
                 "this source or a toolchain release that has it (`qccdc_cli gate-sets`)")

COMMANDS = ("init", "studio", "web", "toolchain", "serve", "status", "stop", "agent", "mcp", "validate", "compile", "submit",
            "publish", "import", "export", "releases", "boards", "leaderboard", "trace", "ler", "bench", "login",
            "logout", "grade", "review", "task")


def _root(args) -> Path:
    from .runtime import find_workspace_root
    return find_workspace_root(Path(getattr(args, "root", None) or os.getcwd()))


def _svc(args):
    from .runtime import ensure_service
    return ensure_service(_root(args))


def _call(info, method, path, body=None, token="owner", timeout=120.0):
    from .runtime import ServiceError, service_request
    try:
        return service_request(info, method, path, body, token=token, timeout=timeout)
    except ServiceError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        if exc.detail.get("detail"):
            print(json.dumps(exc.detail["detail"], indent=1)[:4000], file=sys.stderr)
        raise SystemExit(2)


def _wait_job(info, job_id: str, timeout: float = 3600.0) -> dict:
    t0 = time.time()
    last = None
    while True:
        j = _call(info, "GET", f"/api/jobs/{job_id}")
        msg = (j.get("progress") or {}).get("message")
        if msg and msg != last:
            print(f"  {j['status']}: {msg}", file=sys.stderr)
            last = msg
        if j["status"] in ("succeeded", "failed", "cancelled", "timeout", "internal_error"):
            return j
        if time.time() - t0 > timeout:
            raise SystemExit(f"timed out waiting for {job_id}")
        time.sleep(1.0)


# ---------------------------------------------------------------------- commands

#: what a person may name freely and what they type as shown -- said the same way by `qccd init`,
#: by a command run outside a workspace, and by the website's setup panels (qccd/site)
NAMES_ARE_YOURS = ("this folder (rename or move it while `qccd stop`ped), every design (in the Studio's "
                   "design menu, or ask the agent), and the name shown if you publish")
AS_SHOWN = ("the commands; a board by its title, or any part of it that is unambiguous (\"BB\", "
            "\"surface code\"; `qccd boards` lists them)")


def _not_a_workspace(cmd: str) -> int:
    print(f"qccd {cmd}: this folder is not a QCCD workspace (there is no {_lock_name()} here or above).\n"
          "  Make one here:              qccd init\n"
          "  or a new folder, any name:  qccd init \"My QCCD designs\"   and then cd into it\n"
          f"  then run `qccd {cmd}` again inside it.", file=sys.stderr)
    return 2


def _lock_name() -> str:
    from .lock import LOCK_NAME
    return LOCK_NAME


def cmd_init(a) -> int:
    from .app import Workspace
    folder = Path(a.dir)
    ws = Workspace.init(folder, a.task, name=a.name, starter=not a.empty)
    h = ws.head()
    here = folder.resolve() == Path.cwd().resolve()
    print(f"workspace ready in {ws.root}")
    print(f"  design    {ws.design_title(ws.branch('main'))} (r{h.revision}), {len(ws.replayed().arch.device.nodes)} "
          "sites: rename it, or save more designs under any names, in the Studio")
    print("  boards    any design can go to any of: " + "; ".join(b["title"] for b in ws.boards()))
    print("  yours to name, anything you like:  " + NAMES_ARE_YOURS)
    print("  type as shown:                     " + AS_SHOWN)
    print("next:")
    if not here:
        print(f'  cd "{a.dir}"')
    print("  qccd agent install --client codex     (or --client claude, or --client cursor: the agent you have)")
    print("  qccd studio")
    ws.close()
    return 0


def cmd_serve(a) -> int:
    from .service import serve
    return serve(_root(a), port=a.port)


def cmd_studio(a) -> int:
    from .runtime import ensure_service
    info = ensure_service(_root(a), restart_stale=True)
    if info.get("restarted_stale"):
        print("the running service was started from older code (QCCD was updated since); restarted it")
    code = _call(info, "POST", "/api/pair-code", {})["code"]
    url = f"http://127.0.0.1:{info['port']}/studio#pair={code}"
    print(f"Studio: {url}")
    print("  (the pairing code works once, for five minutes; run `qccd studio` again for another tab)")
    if info.get("web_port"):
        print(f"Website with your agent: http://127.0.0.1:{info['web_port']}/web/  (every qccd.academy page, "
              "with this chat; `qccd web` opens it)")
    if not a.no_open:
        webbrowser.open(url)
    if not a.keep_alive:
        return 0
    import threading
    from .runtime import keep_alive

    def said(kind, d):
        if kind == "restarted":
            print(f"the service (pid {d['old_pid']}) was killed; restarted as pid {d['pid']} on port {d['port']}"
                  + ("" if d["same_port"] else " -- a NEW port: reopen Studio with `qccd studio`"), flush=True)
        elif kind == "stopped":
            print("the service was stopped; not restarting it", flush=True)
    print("keeping the service alive (Ctrl+C leaves it running and exits)", flush=True)
    try:
        keep_alive(_root(a), threading.Event(), on_event=said)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_web(a) -> int:
    """The website through the workspace: every qccd.academy page, with the chat and the
    page tools.  Pairs this browser (a one-time code, as `qccd studio` does) and opens it."""
    from .runtime import ensure_service
    info = ensure_service(_root(a), restart_stale=True)
    if info.get("restarted_stale"):
        print("the running service was started from older code (QCCD was updated since); restarted it")
    if not info.get("web_port"):
        print("this service runs without the website (QCCD_WEB=0 when it started); `qccd stop` and try again",
              file=sys.stderr)
        return 1
    path = (a.path or "").lstrip("/")
    if path.startswith("web/"):
        path = path[4:]
    code = _call(info, "POST", "/api/pair-code", {})["code"]
    url = f"http://127.0.0.1:{info['port']}/open-web#pair={code}&to=/web/{path}"
    print(f"Website with your agent, opening in your default browser: http://127.0.0.1:{info['web_port']}/web/{path}")
    print(f"To use another browser, open this link in it, or paste it into the chat there (it pairs that browser; "
          f"once, within five minutes):\n  {url}")
    if not a.no_open:
        webbrowser.open(url)
    return 0


def cmd_trace(a) -> int:
    """The agent traces of this workspace (trace.py), read from .qccd/traces without the service.
    No session: the list.  A session: its latest request (or --prompt), as a transcript."""
    from .trace import Traces, render_text
    root = _root(a)
    tr = Traces(root)
    if a.open:
        from .runtime import ensure_service
        info = ensure_service(root, restart_stale=True)
        code = _call(info, "POST", "/api/pair-code", {})["code"]
        q = "&".join(f"{k}={v}" for k, v in (("session", a.session), ("prompt", a.prompt)) if v)
        page = f"http://127.0.0.1:{info['port']}/trace" + (f"?{q}" if q else "")
        print(f"Traces: {page}")
        webbrowser.open(f"{page}#pair={code}")
        return 0
    idx = tr.index()
    if not a.session:
        if a.json:
            print(json.dumps(idx, indent=1))
            return 0
        if not idx:
            print("no traces yet: a request sent to an agent from Studio or a website page is traced")
            return 0
        for t in idx:
            print(f"{t['session']}  {len(t['prompts'])} request(s), {t['steps']} steps, last "
                  f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(t['last']))}")
            for p in t["prompts"][-8:]:
                print(f"    {p['prompt'] or '(outside a request)':<22} {p['steps']:>4} steps {p['tools']:>3} calls  "
                      f"{(p['text'] or '')[:70]}")
        print("\nqccd trace --session <id> [--prompt <id>]   for one request, step by step")
        return 0
    one = next((t for t in idx if t["session"] == a.session), None)
    if one is None:
        print(f"qccd trace: no trace for session {a.session!r}", file=sys.stderr)
        return 1
    pid = a.prompt or (one["prompts"][-1]["prompt"] if one["prompts"] else None)
    steps = [s for s in tr.steps(a.session) if (s.get("prompt") or None) == (pid or None)]
    if a.program or a.check:
        # the request as a program (atir.py): one instruction per line, with its time, memory and effects
        from .atir import check, compile_trace, listing
        prog = compile_trace(steps)
        findings = None
        if a.check:
            from .app import Workspace
            w = Workspace(root)
            try:
                findings = check(prog, w)
            finally:
                w.close()
        if a.json:
            print(json.dumps({**prog, **({"findings": findings} if findings is not None else {})}, indent=1,
                             ensure_ascii=False))
        else:
            print(listing(prog, width=200 if a.full else 120))
            if findings is not None:
                print("\ncheck: " + ("well-formed, and every commit is in the workspace's log and replays"
                                     if not findings else f"{len(findings)} finding(s)"))
                for f in findings:
                    print(f"  #{f['i']} {f['rule']}: {f['message']}")
        return 1 if findings else 0
    if a.json:
        print(json.dumps(steps, indent=1, ensure_ascii=False))
    else:
        print(f"session {a.session}, request {pid or '(outside a request)'}")
        print(render_text(steps, full=a.full))
    return 0


def cmd_toolchain(a) -> int:
    """The prebuilt compiler (toolchain.py): `install` fetches the one for this computer,
    checked against the SHA-256 pinned in the repository; `status` says what is in use;
    `build-checker` builds the proved checker from source; `check FILE` runs it."""
    from ..toolchain import ToolchainError, build_checker, install, run_checker, status
    if a.action == "build-checker":
        try:
            exe = build_checker()
        except ToolchainError as exc:
            print(f"qccd toolchain build-checker: {exc}", file=sys.stderr)
            return 1
        print(f"built the checker (checked: it accepted and rejected a test certificate): {exe}")
        print("the workspace uses it from now on; `qccd toolchain check <file>.qcheck.json` runs it")
        return 0
    if a.action == "check":
        if not a.file:
            print("usage: qccd toolchain check <file>.qcheck.json", file=sys.stderr)
            return 2
        try:
            return run_checker(a.file)
        except ToolchainError as exc:
            print(f"qccd toolchain check: {exc}", file=sys.stderr)
            return 2
    if a.action == "status":
        s = status()
        if a.json:
            print(json.dumps(s, indent=1))
            return 0
        print(f"platform  {s['platform']}  (prebuilt compiler {'available' if s['prebuilt_available'] else 'NOT available'})")
        print(f"version   {s['version']}  (Compiler/ocaml tree {s['source']['tree'][:12]} at {s['source']['commit'][:10]})")
        i = s["installed"]
        print("installed " + (f"{i['path']}" + ("" if i["matches_manifest"] else "  -- DOES NOT MATCH toolchain.json")
                              if i else "no"))
        u = s["in_use"]
        print("in use    " + (f"{u['path']}  ({u['from']})" if u else "none: run `qccd toolchain install`"))
        if u and u.get("withdrawn"):
            print("          WITHDRAWN -- " + u["withdrawn"])
        c = (s.get("qcheck") or {}).get("in_use")
        print("checker   " + (f"{c['path']}  ({c['from']})" if c else
                              "none: reference grades report the Lean stage `unsupported` "
                              "(`qccd toolchain install`, or `qccd toolchain build-checker`)"))
        return 0
    try:
        r = install(force=a.force)
    except ToolchainError as exc:
        print(f"qccd toolchain install: {exc}", file=sys.stderr)
        return 1
    if r["status"] == "already_installed":
        print(f"the compiler is already installed: {r['path']}")
    else:
        print(f"installed the compiler (checked: sha256 {r['sha256'][:16]}..., and it parsed a test circuit): {r['path']}")
    c = r.get("qcheck") or {}
    if c.get("status") == "already_installed":
        print(f"the checker is already installed: {c['path']}")
    elif c.get("status") == "installed":
        print(f"installed the checker (checked: sha256 {c['sha256'][:16]}..., and it accepted and rejected "
              f"a test certificate): {c['path']}")
    else:
        print(f"no prebuilt checker for this platform; {c.get('hint', '')}")
    return 0


def cmd_status(a) -> int:
    from .runtime import read_runtime
    from .lock import read_lock
    root = _root(a)
    lock = read_lock(root)
    info = read_runtime(lock["workspace_id"])
    out = {"workspace": lock["workspace_id"], "root": str(root), "service": None}
    if info:
        ctx = _call(info, "GET", "/api/context")
        sessions = _call(info, "GET", "/api/sessions")["sessions"]
        from .runtime import code_identity
        out["service"] = {"port": info["port"], "pid": info["pid"],
                          "stale": info.get("code") != code_identity()}
        out["revision"] = ctx["revision"]
        out["mode"] = ctx["mode"]
        out["sessions"] = [{k: s[k] for k in ("id", "client", "mode", "status", "label", "write_fence")} for s in sessions]
        out["views"] = [{k: v[k] for k in ("id", "connected", "follow_agent", "target_session")}
                        for v in _call(info, "GET", "/api/views")["views"]]
    print(json.dumps(out, indent=1) if a.json else _fmt_status(out))
    return 0


def _fmt_status(o) -> str:
    lines = [f"workspace {o['root']}"]
    if not o["service"]:
        lines.append("service   not running (`qccd studio` starts it)")
        return "\n".join(lines)
    phys = "the boards' physics" if o["mode"] == "task" else "physics changed: not eligible on a board"
    lines.append(f"service   127.0.0.1:{o['service']['port']} pid {o['service']['pid']}  design r{o['revision']} ({phys})")
    if o["service"].get("stale"):
        lines.append("          started from older code (QCCD was updated since): `qccd studio` restarts it")
    for s in o["sessions"]:
        lines.append(f"agent     {s['id']}  {s['client']}/{s['mode']}  {s['status']}"
                     + ("  STOPPED" if s["write_fence"] else "") + f"  {s['label'] or ''}")
    for v in o["views"]:
        lines.append(f"studio    {v['id']}  {'open' if v['connected'] else 'not connected'}  -> {v['target_session']}")
    return "\n".join(lines)


def cmd_stop(a) -> int:
    from .runtime import read_runtime
    from .lock import read_lock
    info = read_runtime(read_lock(_root(a))["workspace_id"])
    if not info:
        print("no service is running")
        return 0
    _call(info, "POST", "/api/shutdown", {})
    print("stopping")
    return 0


def cmd_validate(a) -> int:
    info = _svc(a)
    ctx = _call(info, "GET", "/api/context")
    out: dict = {"revision": ctx["revision"], "mode": ctx["mode"], "diagnostics": ctx["diagnostics"],
                 "final_program": ctx["design"]["final_program"]}
    if ctx["design"]["final_program"]:
        j = _call(info, "POST", "/api/jobs", {"kind": "evaluate", "params": {"profile": "draft", "board": a.board}})
        j = _wait_job(info, j["job_id"])
        out["draft"] = (j.get("result") or {})
        out["draft"].pop("traceback", None)
    else:
        out["draft"] = "no final program yet: `qccd compile --adopt` first"
    print(json.dumps(out, indent=1) if a.json else json.dumps(out, indent=1)[:6000])
    return 0


def cmd_compile(a) -> int:
    info = _svc(a)
    params = {"compiler": a.compiler, "board": a.board}
    if a.gate_set != "ms":
        params["gate_set"] = a.gate_set
    j = _call(info, "POST", "/api/jobs", {"kind": "compile", "params": params})
    j = _wait_job(info, j["job_id"])
    res = j.get("result") or {}
    print(f"{j['status']}: {res.get('summary')}")
    if j["status"] != "succeeded":
        print((res.get("log") or "")[-2000:], file=sys.stderr)
        return 1
    if a.adopt:
        ctx = _call(info, "GET", "/api/context")
        r = _call(info, "POST", "/api/change-sets", {"expected_revision": ctx["revision"], "request_id": f"adopt-{j['id']}",
                                                     "mode": "apply", "summary": f"adopt compiled program {j['id']}",
                                                     "operations": [res["adopt_with"]]})
        print(f"adopted as the final program at r{r['revision']}")
    return 0


def cmd_submit(a) -> int:
    if not a.local:
        print("only local submissions are made here (`--local`); publication is `qccd publish`", file=sys.stderr)
        return 2
    info = _svc(a)
    if a.board:
        # one step: compile the board's circuit onto the design, adopt it, freeze, grade
        body = {"profile": a.profile, "board": a.board, "design": a.design or "main"}
        if a.rules:
            body["rules"] = a.rules
        if a.gate_set != "ms":
            body["gate_set"] = a.gate_set
        t = _call(info, "POST", "/api/submissions", body)
        print(f"submitting {t['design']} to {t['board']} (compile, adopt, freeze, grade)"
              + (f" under the rules {a.rules}" if a.rules else ""))
        j = _wait_job(info, t["job_id"])
        res = j.get("result") or {}
        if j["status"] != "succeeded":
            print(f"{j['status']}: {res.get('summary') or j.get('error')}", file=sys.stderr)
            print((res.get("log") or "")[-1500:], file=sys.stderr)
            return 1
        s = {"submission_id": res["submission_id"], "job_id": res["grading_job"], "revision": res["revision"],
             "label": "Local result - not published"}
        print(f"submission {s['submission_id']} of r{s['revision']} ({s['label']})")
    else:
        s = _call(info, "POST", "/api/submissions", {"profile": a.profile, **({"rules": a.rules} if a.rules else {})})
        print(f"submission {s['submission_id']} of r{s['revision']} ({s['label']}); bundle {s['bundle_digest']}")
    if a.wait:
        j = _wait_job(info, s["job_id"])
        sub = _call(info, "GET", f"/api/submissions/{s['submission_id']}")
        rep = sub.get("report") or {}
        print(f"{sub['status']}  " + "  ".join(f"{st['id']}={st['status']}" for st in rep.get("stages", [])))
        if rep:
            print(f"  native gate set {gate_set_label(rep.get('gate_set'))}")
        c = rep.get("conformance") or {}
        if c and not c.get("board"):
            r, ph = c.get("rules") or {}, c.get("physics") or {}
            print(f"  not under the board's own rules: rules {r.get('set')}"
                  + (f", drops {', '.join(r['drops'])}" if r.get("drops") else "")
                  + (f", adds {', '.join(r['adds'])}" if r.get("adds") else "")
                  + (f", breaks the board's {', '.join(r['breaks'])}" if r.get("breaks") else "")
                  + (f"; physics of its own: {', '.join(ph['added'])}" if ph.get("added") else "")
                  + " -- listed with every entry, behind the board's own ranking")
        for k, v in (rep.get("metrics") or {}).items():
            print(f"  {k:24s} {v['value']} {v['unit']}")
        if a.json:
            print(json.dumps(rep, indent=1))
        return 0 if (rep.get("eligibility") or {}).get("eligible") else 1
    return 0


def cmd_leaderboard(a) -> int:
    info = _svc(a)
    if a.official:
        b = _call(info, "GET", "/api/official/leaderboard" + (f"?board={_q(a.board)}" if a.board else "")
                  + (("&" if a.board else "?") + "rules=all" if a.rules == "all" else ""))
        if not a.board:
            for t in b["boards"]:
                print(f"  {'Compiler' if t.get('track') == 'compiler' else 'Architecture':12s} {t.get('title') or t['id']}"
                      f"  (ranked by {t.get('rank_by')})")
            return 0
        print(f"{b['board']} on {b['server']}, ranked by {b['rank_by']} ({b['better']} is better)")
        b["yours"] = _call(info, "GET", f"/api/publications?board={_q(a.board)}&limit=10")["publications"]
        for i, r in enumerate(b["rows"], 1):
            own = "" if (r.get("conformance") or {}).get("board", True) else \
                f"  (own rules: {((r.get('conformance') or {}).get('rules') or {}).get('set')})"
            own = f"  {gate_set_label(r.get('gate_set'))}" + own
            print(f"  {i:3d}. {r.get('display_name') or r['id']:32s} {r.get('rank_value')!s:>12}  by {r.get('by') or '-'}{own}")
        more = ((b.get("counts") or {}).get("all") or 0) - ((b.get("counts") or {}).get("board") or 0)
        if more > 0 and a.rules != "all":
            print(f"  ({more} more under rules of their own: --rules all)")
        for p in b.get("yours") or []:
            o = p.get("official") or {}
            print(f"  yours: {p['design']} {p['state']}" + (f" -> {o.get('status')}" if o else "")
                  + (f", #{o['rank']} of {o['of']}" if o.get("rank") else ""))
        return 0
    if a.track == "compiler":
        for r in _call(info, "GET", "/api/bench")["reports"]:
            m = r["metrics"]
            print(f"  {r['id']}  {(r['compiler'] or {}).get('name', '?'):24s} speedup={m.get('speedup')} "
                  f"coverage={m.get('coverage')} wrong={m.get('wrong')}  ({r['label']})")
        return 0
    b = _call(info, "GET", "/api/leaderboard" + (f"?board={_q(a.board)}" if a.board else ""))
    print(f"{b['label']}: {b.get('board') or b['task']}, ranked by {b['rank_by']} ({b['better']} is better)")
    for r in b["rows"]:
        print(f"  {r.get('design') or r['branch']:24s} r{r['revision']:<4} {r['status']:10s} "
              f"{'stale' if r['stale'] else 'current':8s} {gate_set_label(r.get('gate_set')):16s} "
              f"{r['metrics'].get(b['rank_by'])}")
    return 0


def cmd_import(a) -> int:
    info = _svc(a)
    r = _call(info, "POST", "/api/import", {"path": a.path, "mode": "preview" if a.preview else "apply"})
    print(f"{r['status']} r{r['revision']}: {r['summary']}")
    return 0


def cmd_export(a) -> int:
    """Save a design's (or a run's) files into exports/<name>/ of the workspace."""
    info = _svc(a)
    body = {"what": "run" if a.run else "design", "design": a.design, "run_id": a.run, "name": a.name}
    r = _call(info, "POST", "/api/export", {k: v for k, v in body.items() if v})
    print(r["note"] + ":")
    for f in r["files"]:
        print(f"  {f['file']}  ({f['about']})")
    return 0


def cmd_grade(a) -> int:
    """Grade a submission bundle here, with the reference evaluator the official server runs: a
    leaderboard entry's bundle.zip (or a bundle folder), checked again on your own computer.  It
    prints each stage's verdict and the metrics; `--json` prints the whole report."""
    import tempfile
    from .bundle import extract_archive, read_bundle
    from .evaluator import grade
    from ..releases import RELEASES_DIR, TaskRelease
    src = Path(a.bundle)
    with tempfile.TemporaryDirectory() as td:
        if src.is_dir():
            bdir = src
        else:
            bdir = Path(td) / "bundle"
            extract_archive(src.read_bytes(), bdir)
        task = read_bundle(bdir).manifest["task"]
        rid = str(task.get("id", ""))
        if "/" in rid or "\\" in rid or ".." in rid or not (RELEASES_DIR / rid / "release.json").is_file():
            print(f"this bundle is for {rid!r}, which this installation does not have", file=sys.stderr)
            return 2
        rel = TaskRelease.load(RELEASES_DIR / rid)
        rep = grade(rel, bdir, "reference", workdir=Path(td) / "work")
    if a.json:
        print(json.dumps(rep, indent=1, sort_keys=True))
        return 0 if (rep.get("eligibility") or {}).get("eligible") else 1
    el = (rep.get("eligibility") or {})
    print(f"{rel.title} ({rel.id}): {'eligible' if el.get('eligible') else 'not eligible'}"
          + f", native gate set {gate_set_label(rep.get('gate_set'))}")
    for s in rep.get("stages", []):
        print(f"  {s['id']:22s} {s['status']}")
        if s["status"] != "passed":
            for d in s.get("diagnostics", [])[:3]:
                print(f"  {'':22s}   {d['message']}")
    for k, v in (rep.get("metrics") or {}).items():
        print(f"  {k:22s} {v.get('value')} {v.get('unit') or ''}".rstrip())
    for r in el.get("reasons") or []:
        print(f"  why: {r}")
    if "ler_per_round" in (rep.get("metrics") or {}):
        print("  (the logical error rate is a sample: stim repeats a seeded sample only on the same kind of\n"
              "   processor, so this one is an estimate; the official number is the server's, with its 95% interval)")
    return 0 if el.get("eligible") else 1


def cmd_releases(a) -> int:
    """The leaderboards (boards) a design can be submitted to, by title."""
    from ..releases import list_boards
    for r in list_boards():
        print(f"{r.title}\n    {(r.manifest.get('description') or '')[:110]}")
    return 0


def _q(v) -> str:
    import urllib.parse
    return urllib.parse.quote(str(v), safe="")


def cmd_login(a) -> int:
    """Sign this computer in to qccd.academy with your own account: the official leaderboard then
    credits what you submit to you.  The password is typed on the site, never here."""
    from .account import Accounts, OfficialHTTPError, SignIn, server_url
    server = (a.server or server_url()).rstrip("/")
    st = Accounts(server).status(verify=True)
    if st["signed_in"] and not a.again:
        print(f"Signed in to qccd.academy as {st['name']} ({st.get('label') or 'this computer'}). "
              "`qccd logout` signs this computer out; `qccd login --again` signs in anew.")
        return 0
    try:
        s = SignIn(server).start()
    except OfficialHTTPError as e:
        print(f"could not start signing in: {e}", file=sys.stderr)
        return 1
    print("Open this page, sign in to qccd.academy with your own account, and press Allow:")
    print(f"  {s.verify_url}")
    print(f"It shows the code {s.code} and \"{s.label}\". It works for 10 minutes.")
    if not a.no_open:
        try:
            webbrowser.open(s.verify_url)
        except Exception:
            pass
    try:
        while s.poll_once() == "waiting":
            time.sleep(2)
    except KeyboardInterrupt:
        print("\nnot signed in")
        return 130
    if s.state == "signed_in":
        print(f"Signed in as {s.name}. What you submit to the official leaderboard is credited to {s.name}.")
        return 0
    print(f"Not signed in: {s.state.replace('_', ' ')}" + (f" ({s.error})" if s.error else ""), file=sys.stderr)
    return 1


def cmd_task(a) -> int:
    """Goal 3 as shared tasks (docs/goal3-tasks.md): no workspace needed, only `qccd login`."""
    from . import goal3tasks as G
    srv = a.server or None
    try:
        if a.action == "list":
            st = G.campaign_status(a.campaign, srv)
            if a.json:
                print(json.dumps(st, indent=1))
            else:
                print("\n".join(G.status_lines(st)))
            return 0
        if a.action == "submit":
            if not a.target:
                print("qccd task submit: name the result file (result.json), or several, or a folder of them",
                      file=sys.stderr)
                return 2
            if len(a.target) == 1 and Path(a.target[0]).is_file():
                rec = G.submit_file(Path(a.target[0]), srv, description=a.decoder_description, url=a.decoder_url)
                print(G.record_line(rec))
                return 0 if rec["status"] == "accepted" else 1
            out = G.submit_files(a.target, srv, description=a.decoder_description, url=a.decoder_url,
                                 log=lambda m: print("  " + m))
            return _task_batch_report(G, out["records"], out)
        if a.action == "claim":
            if not a.all and not a.target:
                print("qccd task claim: --all (one shard of every case), or name the cases (<code>/<point> ...)",
                      file=sys.stderr)
                return 2
            out = G.claim_all(a.campaign, srv, a.gate_set, None if a.all else a.target)
            for c in out["claims"]:
                print(f"claimed  {c['case']:28s} {c['gate_set']:4s} seed {c['seed']}  {c['shots']} shots  "
                      f"kit {c['kit']['download']}")
            for k in out["skipped"]:
                print(f"skipped  {k['case']:28s} {k['code']}: {k['reason']}")
            print(f"{len(out['claims'])} claimed in {out['gate_set']} of {out['campaign']}, {len(out['skipped'])} "
                  f"skipped; yours for 24 hours. The seeds: {out['file']}\nIn each kit: python run.py --seed S "
                  "--shots N --result result.json; then qccd task submit <the result files or their folder>")
            return 0 if out["claims"] else 1
        dargs = G.decoder_flags(a.decoder, a.decoder_config, a.decoder_module, a.decoder_name, a.decoder_version,
                                a.decoder_args)
        if a.all:
            if a.action != "run" or a.target:
                print("qccd task: --all goes with run (or claim), and names no case", file=sys.stderr)
                return 2
            out = G.do_all(a.campaign, srv, gate_set=a.gate_set, decoder_args=dargs,
                           description=a.decoder_description, url=a.decoder_url, log=lambda m: print("  " + m))
            for f in out["failed"]:
                print(f"failed   {f['case']}  seed {f['seed']}: {f['reason'].splitlines()[0]}")
            if out["submitted"] is None:
                print("nothing was sampled, so nothing was submitted")
                return 1
            return _task_batch_report(G, out["submitted"]["records"], out["submitted"], bool(out["failed"]))
        case = None
        if a.action == "run":
            if len(a.target) != 1 or a.target[0].count("/") != 1:
                print("qccd task run: name the case as <code>/<point>, e.g. surface3/grid4x4 (or --all)",
                      file=sys.stderr)
                return 2
            case = a.target[0]
        bad = 0
        for i in range(max(1, a.repeat)):
            if a.repeat > 1:
                print(f"-- shard {i + 1} of {a.repeat}")
            out = G.do_one(a.campaign, case, srv, log=lambda m: print("  " + m), gate_set=a.gate_set,
                           decoder_args=dargs, description=a.decoder_description, url=a.decoder_url)
            print(G.record_line(out["record"]))
            bad += out["record"]["status"] != "accepted"
        return 1 if bad else 0
    except G.TaskError as e:
        print(f"qccd task {a.action}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nstopped (a claim you hold stays yours for 24 hours)", file=sys.stderr)
        return 130


def _task_batch_report(G, records: list, out: dict, failed: bool = False) -> int:
    """One line per result of a batch, then the counts; 0 only when every result was accepted."""
    for rec in records:
        where = f"  ({rec['file']})" if rec.get("file") else ""
        if rec["status"] in ("accepted", "rejected"):
            print(G.record_line(rec).splitlines()[0] + where
                  + ("" if rec["status"] == "accepted" else f"\n         why: {rec.get('reason')}"))
        else:
            print(f"{rec['status']:8s} {rec.get('case') or '?'}{where}\n         why: {rec.get('reason')}")
    print(f"{out['accepted']} accepted, {out['rejected']} rejected, {out['error']} not taken, {out['not_submitted']} "
          f"not submitted, of {out['results']}")
    return 0 if out["accepted"] == out["results"] and not failed else 1


def cmd_logout(a) -> int:
    from .account import Accounts, server_url
    out = Accounts((a.server or server_url()).rstrip("/")).sign_out()
    print("Signed out: this computer's key was revoked on the server." if out.get("revoked_on_server")
          else "Signed out on this computer." + ("" if out.get("revoked_on_server") is None else
                                                   " The server could not be reached to revoke its key; the site's "
                                                   "account page (qccd.academy/connect/) can."))
    return 0


def cmd_publish(a) -> int:
    info = _svc(a)
    if a.submission:
        rv = _call(info, "POST", "/api/publish/prepare", {"submission_id": a.submission, "visibility": a.visibility})
        print(f"board     {rv.get('board') or rv['task']['id']}  {rv['task']['digest']}")
        print(f"bundle    {rv['bundle_digest']}")
        for f in rv["files"]:
            print(f"  {f['path']:24s} {f['bytes']:>9} B  {f['digest']}")
        lr = rv["local_report"]
        print(f"local     eligible={lr['eligible']} metrics={lr['metrics']}")
        acct = _call(info, "GET", "/api/account?verify=1")
        print(f"credit    {acct['name'] if acct.get('signed_in') else '(not signed in: run `qccd login` first)'}")
        if not acct.get("signed_in") and not a.server:
            print("sign in first: `qccd login` (the leaderboard shows who submitted each design)", file=sys.stderr)
            return 2
        if not sys.stdin.isatty():
            print("approval needs a person at an interactive terminal (or the Studio's Submit button)", file=sys.stderr)
            return 2
        typed = input("Type the first 12 hex digits of the bundle digest to approve: ").strip()
        if typed != rv["bundle_digest"].split(":", 1)[1][:12]:
            print("not approved")
            return 1
        if acct.get("signed_in") and not a.server and a.visibility in ("public", "private"):
            # the person's own account: the same request the Studio's Submit makes, followed to the server
            p = _call(info, "POST", "/api/publications", {"submission_id": a.submission, "visibility": a.visibility,
                                                          "display_name": a.name})
            while p["state"] == "uploading":
                time.sleep(1.0)
                p = _call(info, "GET", f"/api/publications/{p['publication_id']}")
            if p["state"] != "uploaded":
                print(f"not submitted: {p.get('error') or p['state']}", file=sys.stderr)
                return 1
            o = p.get("official") or {}
            print(f"submitted to {p['board']} as {p['credit']}: the server is grading it ({o.get('status')}); "
                  f"`qccd leaderboard --official --board \"{p['board']}\"` shows the board")
            return 0
        ap = _call(info, "POST", "/api/publish/approve", {"submission_id": a.submission, "bundle_digest": rv["bundle_digest"],
                                                          "params": {"visibility": a.visibility},
                                                          "interactive_confirmation": True})
        print(f"approved: {ap['approval_id']} (bound to {ap['bundle_digest']} and {ap['params']})")
        if not a.server:
            print(f"upload with: qccd publish --approval {ap['approval_id']} --server <url>")
            return 0
        a.approval = ap["approval_id"]
    if a.approval:
        if not a.server:
            print("--server is required to upload", file=sys.stderr)
            return 2
        from .publish import upload_approved
        out = upload_approved(_root(a), a.approval, a.server)
        print(json.dumps(out, indent=1))
        return 0
    print("name --submission (review and approve) or --approval (upload)", file=sys.stderr)
    return 2


def cmd_ler(a) -> int:
    """The logical error rate of a design: a memory experiment compiled by the reference compiler."""
    info = _svc(a)
    params = {"experiment": a.experiment, "max_shots": a.shots}
    if a.design:
        params["branch"] = a.design
    if a.gate_set != "ms":
        params["gate_set"] = a.gate_set
    j = _call(info, "POST", "/api/jobs", {"kind": "ler", "params": params})
    j = _wait_job(info, j["job_id"])
    res = j.get("result") or {}
    print(res.get("summary") or j.get("error"))
    for c in res.get("dominant_channels") or []:
        print(f"  {c['channel']:12s} {c['sum_p']:.3e}  (summed error probability)")
    if a.json:
        print(json.dumps(res.get("ler_report"), indent=1))
    return 0 if j["status"] == "succeeded" and ((res.get("ler_report") or {}).get("check") or {}).get("ok") else 1


def cmd_bench(a) -> int:
    """The Compiler board, at the terminal: run a compiler over the suite, read reports, publish."""
    from ..bench import ContractError, find_suite, load_compiler, run_suite, starter
    from ..bench.harness import c2lr_compiler, reference_compiler
    if a.action == "init-compiler":
        d = starter(Path(a.target or "my-compiler"))
        print(f"a working compiler (the reference one, to replace) is in {d}\n  grade it: qccd bench run --compiler {d}")
        return 0
    suite = find_suite(a.suite)
    if a.action == "suite":
        s = suite.summary()
        print(f"{suite.title} ({suite.id}): {s['pairs']} public pairs, {s['hidden_pairs']} hidden on the server")
        print(f"  circuits: {', '.join(s['circuits'])}\n  machines:  {', '.join(s['devices'])}")
        base = suite.baseline()
        print(f"  the reference compiler: {sum(1 for v in base.values() if v.get('status') == 'valid')} of "
              f"{len(base)} pairs valid; ranked by {s['rank_by']}")
        return 0
    if a.action in ("reports", "show"):
        info = _svc(a)
        if a.action == "reports":
            for r in _call(info, "GET", "/api/bench")["reports"]:
                m = r["metrics"]
                print(f"  {r['id']}  {(r['compiler'] or {}).get('name', '?'):24s} speedup={m.get('speedup')} "
                      f"coverage={m.get('coverage')} wrong={m.get('wrong')}")
            return 0
        r = _call(info, "GET", f"/api/bench/{_q(a.target)}?part=pairs&limit=200")
        for x in r["pairs"]:
            print(f"  {x['id']:40s} {x['status']:9s} T={x.get('T_jones')} speedup={x.get('speedup')} {x.get('reason') or ''}"[:160])
        return 0
    if a.action == "run":
        try:
            spec = ({"reference": reference_compiler, "c2lr": c2lr_compiler}[a.compiler]()
                    if a.compiler in ("reference", "c2lr") else load_compiler(a.compiler))
        except ContractError as exc:
            print(f"qccd bench: {exc}", file=sys.stderr)
            return 2
        import tempfile
        progress = lambda i, n, pid, st: print(f"  [{i}/{n}] {pid}: {st}", file=sys.stderr, flush=True)  # noqa: E731
        with tempfile.TemporaryDirectory(prefix="qccd-bench-") as td:
            if a.board:
                # one board's circuit on its suggested device (or --device ...): the C2LR boards,
                # which no suite pair covers; graded pair by pair, compared with nothing
                from ..bench import board_pairs
                from ..releases import find_board
                devices = [json.loads(Path(f).read_text(encoding="utf-8")) for f in a.device or []]
                suite, pairs = board_pairs(find_board(a.board), devices)
                rep = run_suite(suite, spec, workdir=Path(td), split="none", extra_pairs=pairs, reference={},
                                jobs=a.jobs, progress=progress)
            else:
                rep = run_suite(suite, spec, workdir=Path(td), only=a.only.split(",") if a.only else None,
                                jobs=a.jobs, progress=progress)
        s = rep["summary"]
        print(f"{spec.name} on {suite.title}: {s['counts']['valid']}/{s['pairs']} valid, {s['wrong']} wrong, "
              f"speedup {s['speedup'] if s['speedup'] is None else round(s['speedup'], 3)} over "
              f"{s['compared']} pair(s), LER ratio {s['ler_ratio'] if s['ler_ratio'] is None else round(s['ler_ratio'], 3)}")
        for reason in rep["eligibility"]["reasons"]:
            print(f"  not rankable: {reason}")
        try:
            from .qecjobs import save_bench_report
            rid = save_bench_report(_root(a), rep)
            print(f"report {rid} (Local result - not published): qccd bench show {rid}")
        except FileNotFoundError:
            out = Path(a.out or "bench-report.json")
            out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
            print(f"report written to {out} (not a workspace, so not listed by qccd_get_bench)")
        return 0 if not s["wrong"] else 1
    if a.action == "publish":
        return _bench_publish(a, suite)
    print("actions: run, suite, reports, show, init-compiler, publish", file=sys.stderr)
    return 2


def _bench_publish(a, suite) -> int:
    from ..bench import load_compiler
    from ..bench.contract import pack
    from .publish import _check_server, credential_for
    import urllib.error
    import urllib.request
    if not a.server:
        print("--server is required (e.g. https://qccd.academy/official)", file=sys.stderr)
        return 2
    spec = load_compiler(a.target or ".")
    archive, binding = pack(spec, suite)
    print(f"compiler  {spec.name} ({spec.runtime}) {binding['compiler']['digest']}")
    print(f"suite     {suite.id}  {suite.digest}")
    print(f"archive   {len(archive)} bytes; the server builds and runs it on every pair, public and hidden")
    if not sys.stdin.isatty():
        print("publication needs a person at an interactive terminal", file=sys.stderr)
        return 2
    typed = input("Type the first 12 hex digits of the compiler digest to publish: ").strip()
    if typed != binding["compiler"]["digest"].split(":", 1)[1][:12]:
        print("not published")
        return 1
    server = _check_server(a.server)
    req = urllib.request.Request(f"{server}/v1/submissions", data=archive, method="POST")
    req.add_header("Authorization", f"Bearer {credential_for(server)}")
    req.add_header("Content-Type", "application/zip")
    req.add_header("X-QCCD-Task", suite.id)
    req.add_header("X-QCCD-Visibility", a.visibility)
    req.add_header("X-QCCD-Display-Name", a.name or spec.name)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            print(json.dumps(json.loads(r.read().decode("utf-8")), indent=1))
    except urllib.error.HTTPError as exc:
        print(f"the server refused the upload ({exc.code}): {exc.read().decode('utf-8', 'replace')[:500]}",
              file=sys.stderr)
        return 1
    return 0


def cmd_agent(a) -> int:
    from . import installers
    root = _root(a)
    if a.action == "install":
        for line in installers.install(root, a.client, scope=a.scope, channel=a.channel):
            print(line)
        return 0
    if a.action == "uninstall":
        for line in installers.uninstall(root, a.client, scope=a.scope):
            print(line)
        return 0
    if a.action == "status":
        print(json.dumps(installers.status(root, a.client), indent=1))
        return 0
    if a.action == "connect":
        if a.client == "cursor":
            r = _call(_svc(a), "POST", "/api/sessions/cursor/connect", {"label": a.label} if a.label else {}, timeout=90)
            print(r["note"])
            print(f"session   {r['session']['id']}")
            print(f"attach    {r['attach']}")
            return 0
        if a.client != "codex":
            print("Claude Code connects itself: start it in this project with the QCCD channel enabled:\n"
                  "  claude --dangerously-load-development-channels server:qccd\n"
                  "(research preview; needs a claude.ai login). Without the channel it runs in pull mode.")
            return 0
        info = _svc(a)
        body: dict = {"label": a.label} if a.label else {}
        if a.thread:
            body["thread_id"] = a.thread
        else:
            body["start_thread"] = True
        if a.url:
            body["url"] = a.url
        r = _call(info, "POST", "/api/sessions/codex/connect", body, timeout=90)
        print(r["note"])
        print(f"session   {r['session']['id']}  thread {r['thread_id']}")
        print(f"attach    {r['attach']}")
        return 0
    return 2


def cmd_review(a) -> int:
    """An agent review with the person's own account (qccd/review): who is signed in, signing an agent
    in or out, and reviewing a machine and its programme here -- the Debug page's Run agent review, at
    a terminal.  Signing in is per computer; list, show and run are this workspace's."""
    from ..review import agents, container
    if a.action == "status":
        ok, why = container.ready(fresh=True)
        built = ok and container.image_built()
        print("docker    " + (f"running; the reviewer image {container.image_tag()} is "
                              + ("built" if built else "built on the first sign-in or review (a few minutes, once)")
                              if ok else why))
        for s in agents.statuses():
            print(f"{s['id']:<9} {s['title']} ({s['cli']}): "
                  + (f"signed in, {s['account']}" if s["signed_in"] else f"not signed in: qccd review login {s['id']}"))
        return 0
    if a.action in ("login", "logout"):
        if a.target not in agents.REVIEWERS:
            print(f"name the agent: {' or '.join(agents.REVIEWERS)}", file=sys.stderr)
            return 2
        title = agents.REVIEWERS[a.target]["title"]
        if a.action == "logout":
            agents.sign_out(a.target)
            print(f"{title} is signed out for reviews (your own {agents.REVIEWERS[a.target]['cli']} is not touched)")
            return 0
        if a.token:
            if a.target != "claude":
                print("--token is Claude's: the token `claude setup-token` printed, on stdin", file=sys.stderr)
                return 2
            try:
                agents.save_claude_token(sys.stdin.readline())
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 2
            print("Claude is signed in for reviews (its token is kept in ~/.qccd/reviewers/claude, readable by you only).")
            return 0
        return _review_login(a.target)
    info = _svc(a)
    if a.action == "list":
        rows = _call(info, "GET", "/api/reviews?limit=30")["reviews"]
        for r in rows:
            fail = ", ".join((r.get("verdict") or {}).get("failing") or []) or "-"
            print(f"{r['review_id']}  {r['status']:<9} {r.get('reviewer_title') or r['reviewer']:<8} failing: {fail:<16} {r.get('title')}")
        if not rows:
            print("no reviews yet: the Debug page's Run agent review, or qccd review run --arch A --program P")
        return 0
    if a.action == "show":
        if not a.target:
            print("name the review: qccd review show <review id> (qccd review list)", file=sys.stderr)
            return 2
        _print_review(_call(info, "GET", f"/api/reviews/{a.target}"))
        return 0
    if not (a.arch and a.program):
        print("qccd review run --arch MACHINE.arch.json --program PROGRAMME.tsir.json [--agent claude|codex]", file=sys.stderr)
        return 2
    prog = Path(a.program)
    assertions = Path(a.assertions[1:]).read_text(encoding="utf-8") if (a.assertions or "").startswith("@") else a.assertions
    body = {"request": {"title": a.title or prog.name, "arch": Path(a.arch).read_text(encoding="utf-8"),
                        "program": prog.read_text(encoding="utf-8"), "model": {"name": a.clock}, "rules": a.rules,
                        "assertions": assertions or "", "source": {"kind": "file", "path": prog.name}},
            "reviewer": a.agent, "model": a.model}
    r = _call(info, "POST", "/api/reviews", body)
    rid = r["review_id"]
    print(f"review   {rid}, by {r.get('reviewer_title')}: http://127.0.0.1:{info['port']}/reviewview/{rid}")
    if not a.wait:
        return 0
    seen = 0
    while True:
        v = _call(info, "GET", f"/api/reviews/{rid}?brief=1")
        lines = v.get("progress") or []
        start = next((i for i, ln in enumerate(lines) if ln["t"] > seen), len(lines))
        for ln in lines[start:]:
            print(f"  {ln['text']}")
            seen = ln["t"]
        if v["status"] not in ("queued", "checking", "reviewing"):
            break
        time.sleep(2)
    full = _call(info, "GET", f"/api/reviews/{rid}")
    _print_review(full)
    return 0 if full["status"] == "done" else 1


def _review_login(rid: str) -> int:
    """Sign `rid` in for reviews at this terminal: its CLI's own sign-in, in Docker (agents.SigninSession)."""
    from ..review import agents
    spec = agents.REVIEWERS[rid]
    print(f"Signing {spec['title']} ({spec['cli']}) in for reviews, with {spec['plan']}: its own sign-in, in Docker. "
          f"Your own {spec['cli']} and its sign-in are not touched.", flush=True)
    s = agents.SigninSession(rid).start(say=lambda lines: print("  " + str(lines[-1]), flush=True))
    shown: set = set()
    try:
        while True:
            v = s.view()
            if v["url"] and "url" not in shown:
                shown.add("url")
                print(f"\n1. Open {v['url']}\n   and sign in with your {spec['title']} account.", flush=True)
            if v["code"] and "code" not in shown:
                shown.add("code")
                print(f"2. Enter this one-time code there: {v['code']}  (it expires in 15 minutes)", flush=True)
            if v["needs_code"] and "ask" not in shown:
                shown.add("ask")
                s.send(input("2. Approve, then paste the code that page shows: "))
            if v["state"] in ("signed_in", "failed", "cancelled"):
                break
            time.sleep(0.5)
    except (KeyboardInterrupt, EOFError):
        s.cancel()
        print("\ncancelled", file=sys.stderr)
        return 1
    v = s.view()
    if v["state"] == "signed_in":
        print(f"\n{spec['title']} is signed in for reviews (kept in ~/.qccd/reviewers/{rid}, readable by you only).")
        return 0
    print(f"\n{v.get('error') or 'the sign-in did not finish'}", file=sys.stderr)
    return 1


def _print_review(r: dict) -> None:
    print(f"{r['review_id']}  {r['status']}  {r.get('title')}  by {r.get('reviewer_title')}"
          + (f" ({r['model']})" if r.get("model") else ""))
    if r.get("verdict"):
        print(f"rule check  {r['verdict']['line']}")
    if r.get("error"):
        print(f"error       {r['error']}")
    if r.get("review_md"):
        print("\n" + r["review_md"].rstrip())
    for n in r.get("notes") or []:
        print(f"  step {n['step']}" + (f" {n['rule']}" if n.get("rule") else "") + f": {n['text']}")


def cmd_mcp(a) -> int:
    from .mcp_server import main as mcp_main
    argv = ["--client", a.client] + (["--channel"] if a.channel else []) + (["--root", a.root] if a.root else [])
    return mcp_main(argv)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="qccd", description="QCCD workspaces: local-first, agent-native co-design")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="make a folder a workspace (any name you like; default: this folder)")
    p.add_argument("dir", nargs="?", default=".",
                   help="the workspace folder: any name you like, created if missing (default: this folder)")
    p.add_argument("--task", default=None, help=argparse.SUPPRESS)       # the old pinned form; not needed
    p.add_argument("--name", default="design")
    p.add_argument("--empty", action="store_true", help="start from a blank canvas, not the release's starter")
    for name, fn in (("studio", None), ("web", None), ("serve", None), ("status", None), ("stop", None), ("validate", None),
                     ("compile", None), ("submit", None), ("publish", None), ("import", None), ("export", None),
                     ("leaderboard", None)):
        q = sub.add_parser(name)
        q.add_argument("--root", default=None)
        if name == "studio":
            q.add_argument("--no-open", action="store_true")
            q.add_argument("--keep-alive", action="store_true",
                           help="stay in the foreground and restart the service if something kills it")
        if name == "serve":
            q.add_argument("--port", type=int, default=None)
        if name == "web":
            q.add_argument("path", nargs="?", default="", help="a page of the site, e.g. rules/ or learn/")
            q.add_argument("--no-open", action="store_true")
        if name in ("status", "validate", "submit"):
            q.add_argument("--json", action="store_true")
        if name in ("validate", "submit", "compile", "leaderboard"):
            q.add_argument("--board", default=None, help="a leaderboard by its title, e.g. 'BB [[144,12,12]]'")
        if name == "leaderboard":
            q.add_argument("--official", action="store_true", help="the published ranking on qccd.academy")
            q.add_argument("--rules", default="board", choices=["board", "all"],
                           help="the entries that keep the board's own rules (default), or every entry")
            q.add_argument("--track", default="architecture", choices=["architecture", "compiler"])
        if name == "submit":
            q.add_argument("--design", default=None, help="the design's name (default: the main design)")
        if name == "compile":
            q.add_argument("--adopt", action="store_true")
            q.add_argument("--compiler", default="auto", choices=["auto", "compile", "rotate"])
            q.add_argument("--gate-set", default="ms", choices=["ms", "rzz"], help=GATE_SET_HELP)
        if name == "submit":
            q.add_argument("--local", action="store_true")
            q.add_argument("--gate-set", default="ms", choices=["ms", "rzz"],
                           help=GATE_SET_HELP + "; with --board, the set the board's circuit is compiled to")
            q.add_argument("--rules", default=None,
                           help="the rule set the design is entered under: a shipped one by name (e.g. jones), a "
                                ".rules file in the workspace, or the board's own (default)")
            q.add_argument("--profile", default="reference", choices=["draft", "reference"])
            q.add_argument("--wait", action="store_true")
        if name == "publish":
            q.add_argument("--submission")
            q.add_argument("--approval")
            q.add_argument("--server")
            q.add_argument("--visibility", default="public", choices=["public", "unlisted", "private"])
            q.add_argument("--name", default=None, help="the name shown on the leaderboard (default: the design's)")
        if name == "import":
            q.add_argument("path")
            q.add_argument("--preview", action="store_true")
        if name == "export":
            q.add_argument("--design", default=None, help="the design's name (default: the main design)")
            q.add_argument("--run", default=None, help="a run instead: its id, as the chat's run card links it")
            q.add_argument("--name", default=None, help="the folder's name under exports/ (default: the design's)")
    p = sub.add_parser("grade", help="grade a submission bundle (a leaderboard entry's bundle.zip) here, "
                                     "with the official reference evaluator")
    p.add_argument("bundle", help="the bundle .zip, or a bundle folder")
    p.add_argument("--json", action="store_true", help="print the whole report")
    p = sub.add_parser("toolchain", help="the prebuilt compiler and checker: install them, or see which are in use")
    p.add_argument("action", choices=["install", "status", "build-checker", "check"])
    p.add_argument("file", nargs="?", default=None, help="check: the .qcheck.json to check")
    p.add_argument("--force", action="store_true", help="download and check it again")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("agent")
    p.add_argument("action", choices=["install", "uninstall", "status", "connect"])
    p.add_argument("--client", required=True, choices=["codex", "claude", "cursor"])
    p.add_argument("--scope", default="project", choices=["project"])
    p.add_argument("--channel", action="store_true", help="(claude) configure the MCP server as a channel")
    p.add_argument("--thread")
    p.add_argument("--new", action="store_true")
    p.add_argument("--url")
    p.add_argument("--label")
    p.add_argument("--root", default=None)
    p = sub.add_parser("review", help="an agent review with your own Claude or ChatGPT account, in Docker: sign in, "
                                      "who is signed in, run one, read them")
    p.add_argument("action", choices=["status", "login", "logout", "run", "list", "show"])
    p.add_argument("target", nargs="?", default=None, help="login/logout: claude or codex; show: a review id")
    p.add_argument("--token", action="store_true", help="login claude: read a token `claude setup-token` printed from stdin")
    p.add_argument("--arch", default=None, help="run: the machine (.arch.json)")
    p.add_argument("--program", default=None, help="run: its programme (.tsir.json)")
    p.add_argument("--agent", default="claude", choices=["claude", "codex"], help="run: who reviews")
    p.add_argument("--model", default=None, help="run: a model the agent's CLI takes (default: your plan's own)")
    p.add_argument("--rules", default="standard", help="run: a rule set the website ships, or none")
    p.add_argument("--assert", dest="assertions", default=None, help="run: your own assertions, or @file")
    p.add_argument("--clock", default="corrected", choices=["corrected", "deck"], help="run: the programme's clock")
    p.add_argument("--title", default=None)
    p.add_argument("--wait", action="store_true", help="run: follow it, and print the report")
    p.add_argument("--root", default=None)
    p = sub.add_parser("mcp")
    p.add_argument("--client", default="generic", choices=["codex", "claude", "cursor", "generic"])
    p.add_argument("--channel", action="store_true")
    p.add_argument("--root", default=None)
    p = sub.add_parser("ler", help="the logical error rate of a design, on a QEC memory experiment")
    p.add_argument("--experiment", required=True, help="a memory board's title, or rep3|rep5|surface3|steane|...")
    p.add_argument("--design", default=None, help="the design's name (default: the current design)")
    p.add_argument("--shots", type=int, default=100000, help="the most shots to sample")
    p.add_argument("--gate-set", default="ms", choices=["ms", "rzz"], help=GATE_SET_HELP)
    p.add_argument("--json", action="store_true")
    p.add_argument("--root", default=None)
    p = sub.add_parser("bench", help="the Compiler board: run a compiler over the benchmark suite, locally")
    p.add_argument("action", choices=["run", "suite", "reports", "show", "init-compiler", "publish"])
    p.add_argument("target", nargs="?", default=None, help="a compiler directory, or a report id for show")
    p.add_argument("--compiler", default="reference",
                   help="a compiler directory (qccd-compiler.json), 'reference', or 'c2lr' (the baseline C2LR router)")
    p.add_argument("--suite", default=None)
    p.add_argument("--only", default=None, help="comma-separated pair ids, circuits or machines")
    p.add_argument("--board", default=None, help="grade on one board's circuit instead of the suite (a C2LR board)")
    p.add_argument("--device", action="append", default=None,
                   help="with --board: a machine file to compile onto (repeatable; default the board's suggested start)")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--out", default=None)
    p.add_argument("--server", default=None)
    p.add_argument("--name", default=None, help="the name shown on the board")
    p.add_argument("--visibility", default="public", choices=["public", "unlisted", "private"])
    p.add_argument("--root", default=None)
    for name, what in (("login", "sign this computer in to qccd.academy with your own account (for the official "
                                  "leaderboard, which credits what you submit to you)"),
                       ("logout", "sign this computer out of qccd.academy (its key is revoked)")):
        p = sub.add_parser(name, help=what)
        p.add_argument("--server", default=None, help=argparse.SUPPRESS)
        if name == "login":
            p.add_argument("--no-open", action="store_true", help="print the page to open instead of opening it")
            p.add_argument("--again", action="store_true", help="sign in anew even if signed in")
    p = sub.add_parser("task", help="Goal 3's shared tasks: list the cases, take the next one (claim, fetch the kit, "
                                    "run it, submit), run one case's shard, or submit a result run by hand")
    p.add_argument("action", choices=["list", "next", "run", "claim", "submit"])
    p.add_argument("target", nargs="*", default=[],
                   help="run: the case, <code>/<point>; claim: cases; submit: result files, or folders of them")
    p.add_argument("--all", action="store_true",
                   help="run/claim: one shard of every case of the campaign in the gate set, claimed at once")
    p.add_argument("--campaign", default=None, help="the campaign's id (default the leaderboard's newest with unfinished cases; a noise ladder, such as goal3-ladder@1, only when named)")
    p.add_argument("--repeat", type=int, default=1, help="next/run: how many shards, one after another")
    p.add_argument("--json", action="store_true", help="list: the whole status as JSON")
    p.add_argument("--gate-set", default=None, choices=["ms", "rzz"],
                   help="next/run: the circuit to sample, compiled to that native gate set (default ms)")
    p.add_argument("--decoder", default=None, choices=["pymatching", "bposd", "beam"],
                   help="next/run: a decoder run.py ships (default the case's own)")
    p.add_argument("--decoder-config", default=None, metavar="JSON", help="next/run: the decoder's settings")
    p.add_argument("--decoder-module", default=None, metavar="FILE.py:FACTORY",
                   help="next/run: a decoder of your own (a file or module, and its factory)")
    p.add_argument("--decoder-name", default=None, help="next/run: your decoder's name, as the result declares it")
    p.add_argument("--decoder-version", default=None, help="next/run: your decoder's version")
    p.add_argument("--decoder-description", default=None,
                   help="what your decoder is, in a sentence or two (written into the result before upload)")
    p.add_argument("--decoder-url", default=None, help="your decoder's code or paper (written into the result)")
    p.add_argument("--decoder-args", default=None, metavar="'...'",
                   help="next/run: further options passed to run.py as they are")
    p.add_argument("--server", default=None, help=argparse.SUPPRESS)
    sub.add_parser("releases")
    sub.add_parser("boards", help="the leaderboards a design can be submitted to")
    p = sub.add_parser("trace", help="what an agent did for a request: calls, results, page actions")
    p.add_argument("--session")
    p.add_argument("--prompt")
    p.add_argument("--full", action="store_true", help="everything, uncut (the full text the agent received too)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--open", action="store_true", help="open the trace viewer in the browser")
    p.add_argument("--program", action="store_true",
                   help="the request as a program: one instruction per line, with time, memory and effects")
    p.add_argument("--check", action="store_true",
                   help="the program, checked: well-formed, and every design commit it claims is in the log and replays")
    p.add_argument("--root", default=None)
    return ap


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "studio" and "--root" not in argv:
        # outside a workspace, `qccd studio -o page.html` (and its other page-writing options) keeps
        # its old meaning: write the static page.  Bare `qccd studio` is a person following the
        # setup steps from the wrong folder: say so, rather than quietly writing a file
        from .runtime import find_workspace_root
        try:
            find_workspace_root()
        except FileNotFoundError:
            if all(x in ("studio", "--no-open", "--keep-alive") for x in argv):
                return _not_a_workspace("studio")
            from ..__main__ import main as legacy
            return legacy(argv)
    if argv and argv[0] not in COMMANDS and argv[0] not in ("-h", "--help"):
        # everything else is the existing toolchain CLI
        from ..__main__ import main as legacy
        return legacy(argv)
    a = build_parser().parse_args(argv)
    fn = {"init": cmd_init, "serve": cmd_serve, "studio": cmd_studio, "web": cmd_web, "toolchain": cmd_toolchain,
          "status": cmd_status,
          "stop": cmd_stop,
          "validate": cmd_validate, "compile": cmd_compile, "submit": cmd_submit, "publish": cmd_publish,
          "import": cmd_import, "export": cmd_export, "releases": cmd_releases, "boards": cmd_releases, "agent": cmd_agent, "mcp": cmd_mcp,
          "leaderboard": cmd_leaderboard, "trace": cmd_trace, "ler": cmd_ler, "bench": cmd_bench,
          "login": cmd_login, "logout": cmd_logout, "grade": cmd_grade, "review": cmd_review,
          "task": cmd_task}[a.cmd]
    from .core import WorkspaceError
    from .lock import LOCK_NAME
    if a.cmd not in ("mcp", "serve"):
        # a piped Windows console is cp1252, and an agent's words carry "≈" or "→": print what
        # can be printed rather than dying mid-output (`qccd trace | more` did, 2026-09-24)
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
    try:
        return fn(a)
    except FileNotFoundError as exc:
        if LOCK_NAME in str(exc) and a.cmd != "init":
            return _not_a_workspace(a.cmd)
        raise
    except WorkspaceError as exc:
        # a refusal the workspace explains itself: one line and what to do, not a traceback
        print(f"qccd {a.cmd}: {exc}", file=sys.stderr)
        hint = _HINTS.get(exc.code)
        if hint:
            print(f"  {hint}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        if LOCK_NAME not in str(exc):
            raise                          # not ours: keep the traceback
        print(f"qccd {a.cmd}: {exc}", file=sys.stderr)
        return 1


#: what to do next, for the refusals a person meets at the terminal
_HINTS = {
    "exists": "Nothing was changed. If it is the workspace you made earlier, cd into it and carry on "
              "(qccd studio --keep-alive); otherwise choose another name.",
}


if __name__ == "__main__":
    sys.exit(main())
