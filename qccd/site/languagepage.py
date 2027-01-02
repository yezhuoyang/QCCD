"""The Language page: every statement of a program, each with an example that plays; and the examples
of the Rules page, which are built with them."""

from __future__ import annotations

import html
from pathlib import Path

from ..ir.target_text import KEYWORD_OF
from . import learn
from .examples import GRAMMAR, IR_TABLE, RULES, VERBS, build_example, core_form, judge, machine, text_of
from .machinesvg import poster
from .shell import PAGE, STYLE


def _verdict(v: dict, focus: str | None, expect: str | None, tag: str | None) -> tuple[str, str, str]:
    """(card class, tag text, verdict html) for one example."""
    f = v.get("focus")
    parts = []
    if f:
        st = f["state"]
        cls = {"failed": "fail", "passed": "pass", "skipped": "skip", "partial": "partial"}.get(st, "any")
        parts.append(f'<b class="{ {"fail": "bad", "pass": "ok", "skip": "skip", "partial": "partial"}.get(cls, "ok") }">{focus} {st}</b>')
        if f["why"]:
            parts.append(f'<span class="m">{html.escape(f["why"])}</span>')
        for msg in f["messages"][:2]:
            parts.append(f'<span class="m">{html.escape(msg)}</span>')
        if len(f["messages"]) > 2:
            parts.append(f'<span class="m">&hellip; and {len(f["messages"]) - 2} more sentences like these</span>')
        others = [r for r in v["failed"] if r != focus]
        if others:
            parts.append(f'<span class="m">also fails {", ".join(others)}</span>')
    else:
        cls = "pass" if not v["failed"] else "fail"
        parts.append('<b class="ok">no rule fails</b>' if not v["failed"] else f'<b class="bad">fails {", ".join(v["failed"])}</b>')
        for msg in v["messages"][:3]:
            parts.append(f'<span class="m">{html.escape(msg["message"])}</span>')
    nums = f'cost {v["cost"]:g} &middot; steps {v["steps"]} &middot; {v["us"]:.0f} &micro;s &middot; peak n&#772; {v["peak_quanta"]:.2f}'
    if focus == "R16":
        nums += f' &middot; gate error {v["gate_error"]:.3g}'
    if focus == "R17" and v.get("anomalous"):
        nums += " &middot; anomalous n&#772; " + ", ".join(f"{k} {x}" for k, x in v["anomalous"].items())
    parts.append(f'<span class="nums">{nums}</span>')
    if expect == "any":
        cls = "any"
    tag_text = tag or {"pass": "passes", "fail": "fails", "skip": "skipped", "partial": "partial", "any": "compare"}[cls]
    return cls, tag_text, "".join(parts)


def _example_card(ex: dict, focus: str | None, root: str, device: str | None = None) -> str:
    cls, tag, verdict = _verdict(ex["verdict"], focus, ex.get("expect"), ex.get("tag"))
    dev = f'<p class="src">device: {html.escape(device)}</p>' if device else ""
    ir = ' class="ir"' if ex.get("ir") else ""
    return (f'<div class="ex {cls}"><span class="tag">{tag}</span>'
            f'<p class="why">{ex["why"]}</p>{dev}'
            f'<pre{ir}><code>{html.escape(ex["text"])}</code></pre>'
            f'<div class="verdict">{verdict}</div>'
            + learn.runbox(ex["page"], ex.get("poster", ""), "the example, on its page")
            + f'<a class="open" href="{ex["page"]}#step=1">open the page, with its Report pane</a></div>')


def language_page(built: dict) -> str:
    n_core = sum(1 for v in VERBS if v.get("kind", "core") == "core")
    n_short = sum(1 for v in VERBS if v.get("kind") == "shorthand")
    body = ["<h1>The hardware language</h1>",
            "<p class=\"sub\">A programme is a list of statements over one machine: the text the "
            "<a href=\"../machine/\">Machine</a> page defines, whose sites, rails, loops and movement classes are the "
            "only names a statement may use. Each core statement is one instruction "
            "and one machine cycle: it says what moves where, or which ions a gate, a measurement or a cooling "
            "touches. It says nothing about cost. The replay computes the cost, the duration and the heating of "
            "every cycle from the machine's own primitive curves, and the rules judge each cycle as a whole. "
            "The same text runs in the studio's Write pane and in your own workspace.</p>",
            learn.strip("language"),
            learn.summary([
                f"<b>What a programme is.</b> A list of statements, each one machine cycle, over one machine <var>M</var>. "
                f"There are {n_core} core statements and {n_short} shorthands, and you will meet every one with a "
                f"running example you can play.",
                "<b>What a statement does to the machine.</b> The state is the Machine page's Σ<sub><var>M</var></sub>: "
                "where every ion is (a map into <var>M</var>'s sites), how hot it is (n&#772;), and the clock. Every "
                "statement is a step of that state, and nothing else.",
                "<b>What a statement may name.</b> Only what <var>M</var> declares: a move goes along a rail of "
                "<var>M</var>, a rotation turns a closed loop of <var>M</var>, a gate happens at a site whose zone "
                "allows it. A statement that names what <var>M</var> lacks is ill-typed and refused before any rule runs.",
                "<b>What a statement does not say.</b> Cost, time and heat are never written in a programme. They are "
                "computed from the machine's own curves when the programme is replayed, so two programmes on two "
                "machines are priced by their machines, not by their authors.",
                "<b>What lies beneath.</b> Every statement becomes one record of the control IR, the JSON the compiler "
                "emits and the verifier replays: the text you write by hand and the compiler's output meet there.",
            ], lead="The <a href=\"../physics/\">Physics</a> page said what a trapped-ion machine can do: hold ions, "
                    "carry them, pulse them, cool them. The <a href=\"../machine/\">Machine</a> page made the machine a "
                    "text, <var>M</var>, with sites, rails, loops, zones and prices. This page is the language in which "
                    "<var>M</var> is told what to do, one cycle at a time."),
            learn.swap_box(1, "One statement is easy to underrate: the one that changes the order of the ions inside a trap. It moves ions, it is slow and it heats them, and two core rules lean on it."),
            learn.ask("Why does a hardware language need to exist at all? A quantum circuit already says what to compute.",
                      "Because a circuit says <i>what</i> and this machine needs <i>where and when</i>: which ion carries "
                      "which qubit, along which rails it travels, in which trap it meets its partner, when it is cooled. "
                      "A programme is that second description. The <a href=\"../compilation/\">compiler</a> writes it "
                      "for you; you can also write it by hand, and the rules judge both the same way."),
            "<h2 id=\"syntax\">Syntax</h2>",
            learn.section("the whole grammar fits on one screen. Read it once, then read the two sentences under it; "
                          "every example below is written in exactly this form."),
            f"<pre class=\"grammar\"><code>{html.escape(GRAMMAR)}</code></pre>",
            "<p class=\"sub\">A programme is written as <a href=\"../compilation/\">QCCDCert</a> writes its target "
            "code: one statement a line, ended by <code>;</code>, such as <code>transport d0:C1-&gt;C2[shuttle];</code>. "
            "QCCDCert&rsquo;s own statements (<code>init</code>, <code>transport</code>, <code>readout</code>, "
            "<code>pump</code>, <code>barrier</code>) mean what they mean there; the others are this site&rsquo;s "
            "extensions in the same syntax. A route names the sites it passes, as a QCCDCert path does; the bracket "
            "names the movement class where QCCDCert names the declared path. <code>//</code> starts a comment. "
            "The older call form <code>p.move(\"d0\", \"C1\", \"C2\")</code> is still read, and printed in this "
            "syntax.</p>",
            "<h2 id=\"semantics\">Semantics</h2>",
            learn.section("what a programme <i>means</i>: a machine state and the step each statement takes on it. "
                          "Hold on to the three-part state; everything on the Rules and Evaluation pages reads it."),
            "<p class=\"sub\">The state is the <a href=\"../machine/#def-state\">state space</a> of the machine, "
            "Σ<sub><var>M</var></sub>: a map from ions to the sites of <var>M</var>, a motional excitation n&#772; "
            "per ion, and a clock. <code>init</code> creates the map; every other statement is a "
            "transition of it. Transport statements move ions along <var>M</var>'s rails and through its junctions; "
            "each crossing is priced from <var>M</var>'s curves and adds to n&#772;. Gates leave positions alone and "
            "read n&#772; to evaluate their error. Cooling lowers n&#772;. Instructions execute in order, each "
            "atomically; the next starts when the previous ends. A statement must be "
            "<a href=\"../machine/#def-typed\">well-typed</a> on <var>M</var>, naming only sites, rails, loops and "
            "classes <var>M</var> has; one that is not is refused by the replay with the name it could not find. "
            "Every cycle of a well-typed programme is then judged by the <a href=\"../rules/\">rules</a>, which is "
            "where a legal-looking programme is refused.</p>",
            "<p class=\"sub\">The language has seven <b>core</b> statements, and every programme means a list of "
            "them. Four more are <b>shorthands</b>: each is defined as the core statements it stands for, is "
            "judged exactly as they are, and is there only to keep a programme short. Each shorthand below shows "
            "its example written out in core statements too, and the site is not built if the two are judged "
            "differently in any figure or verdict. One <b>annotation</b>, <code>claim</code>, records the "
            "totals an author claims.</p>",
            learn.bridge("That is the whole language in principle. The rest of the page is the statements one by one, "
                         "each with what it does to the state, what it costs, which rules watch it, and a small "
                         "programme you can play. Read the core statements in order: <code>init</code> places the "
                         "ions, the transport statements move them, <code>gate</code> uses them, <code>cool</code> "
                         "pays the heat back, <code>readout</code> and <code>pump</code> read and prepare.")]
    groups = (("core", "statements", "Core statements",
               "the seven statements every programme is made of. Each card is one statement: its signature, "
               "its effect on the state, its cost, the rules that judge it, the IR it becomes, and a programme "
               "that uses it, running on the right."),
              ("shorthand", "shorthands", "Shorthands",
               "four statements that stand for lists of core statements. Each card also shows its example "
               "written out in core statements, judged to the same numbers; a shorthand saves typing and "
               "changes nothing else."),
              ("annotation", "annotation", "The annotation",
               "one statement that does nothing to the machine: it records what the author claims the totals "
               "are, and the replay checks the claim (R9)."))
    body.append("<ul class=\"toc2\">" + "".join(
        f'<li><a href="#{v["verb"]}"><code>{KEYWORD_OF[v["verb"]]}</code>'
        f'{" (one move)" if v["verb"] == "move" else ""}</a></li>' for v in VERBS) + "</ul>")
    for kind, anchor, title, lead in groups:
        body.append(f'<h2 id="{anchor}">{title}</h2>' + learn.section(lead))
        for v in VERBS:
            if v.get("kind", "core") != kind:
                continue
            ex = built[v["verb"]]
            rules = ", ".join(f'<a href="../rules/#{r}">{r}</a>' for r in v["rules"]) or "&ndash;"
            means = f'<dt>stands for</dt><dd>{v["means"]}</dd>' if v.get("means") else ""
            core = ""
            if ex.get("core_text"):
                s = ex["core_same"]
                core = (f'<p class="coreq">The example on the right, written in core statements and judged the same: '
                        f'cost {s["cost"]:g}, {s["steps"]} step{"s" if s["steps"] != 1 else ""}, {s["us"]:.0f} &micro;s, '
                        f'peak n&#772; {s["peak_quanta"]:.2f}, {"no rule fails" if not s["failed"] else "fails " + ", ".join(s["failed"])}.</p>'
                        f'<pre class="grammar"><code>{html.escape(ex["core_text"])}</code></pre>')
            body.append(
                f'<section class="verb" id="{v["verb"]}"><h3><code>{html.escape(v["sig"])}</code></h3>'
                f'<div class="two"><div><p>{v["what"]}</p>'
                f'<dl class="sem">{means}<dt>state</dt><dd>{v["state"]}</dd><dt>cost</dt><dd>{v["cost"]}</dd>'
                f'<dt>rules</dt><dd>{rules}</dd><dt>IR</dt><dd><code>{v["ir"]}</code></dd></dl>{core}</div>'
                f'{_example_card(ex, None, "")}</div></section>')
    body.append(learn.bridge("Every card above named the IR its statement becomes. That is not a detail for implementers: "
                             "it is the reason a programme you write by hand and a programme the compiler writes are "
                             "judged by one verifier."))
    body.append("<h2 id=\"ir\">Beneath the text: the IR</h2>"
                + learn.section("one table: each statement and the instruction record it becomes. The compiler never "
                                "sees the text; it writes these records directly.")
                + "<p class=\"sub\">Every statement becomes one instruction of the control IR, the JSON the compiler "
                "emits and the verifier replays. The Write pane and the compiler meet there.</p>"
                "<div class=\"tw\"><table><thead><tr><th>statement</th><th>instruction type</th><th>carries</th></tr></thead><tbody>"
                + "".join(f"<tr><td><code>{a}</code></td><td><code>{b}</code></td><td>{c}</td></tr>" for a, b, c in IR_TABLE)
                + "</tbody></table></div>"
                "<p class=\"sub\">The IR reference is <a href=\"../docs/tsir/\">the control IR</a>; the machine language "
                "the programmes run on is the machine of the <a href=\"../machine/\">Machine</a> page, whose file format is "
                "<a href=\"../docs/adl/\">the architecture description</a>.</p>")
    body.append(learn.recap([
        "A programme is a list of statements, one machine cycle each, over one machine. The state it steps is "
        "three things: where every ion is, how hot it is, and the clock.",
        f"{n_core} core statements are the whole language; the {n_short} shorthands stand for lists of them and are "
        "judged exactly as those lists. <code>claim</code> only records what the author believes the totals are.",
        "A programme never states a cost. Time and heat are read from the machine's tables when it is replayed, "
        "which is why one programme can be priced on many machines and many programmes compared on one.",
        "Every statement is one record of the control IR, so hand-written and compiled programmes are judged by "
        "one verifier. The next page is that verifier's rules: what a cycle may and may not do.",
    ], "language", more="To write one yourself, open the <a href=\"../studio.html#design\">Design Studio</a>: its Write "
                        "pane takes exactly this text and plays it. The tutorial's Part B does it with you, one statement "
                        "at a time."))
    # the examples are short: a taller stage, so the ions can be seen moving
    css = (".verb .runbox iframe.live{height:420px}"
           " .coreq{font-size:13.5px;margin:14px 0 4px} .verb .two pre.grammar{white-space:pre-wrap;font-size:12.5px}"
           + learn.LAYOUT_CSS)
    return PAGE.format(title="Language - QCCD studio", style=STYLE, extra_css=css,
                       body=learn.apply("\n".join(body), "language/", 1))


def build_examples(out: Path, put) -> tuple[dict, dict]:
    """Render every example page under language/ex and rules/ex, judge it, and return what
    the two pages show."""
    lang: dict[str, dict] = {}
    for v in VERBS:
        m = machine(v["device"])
        rel = f"language/ex/{v['verb']}.html"
        r = build_example({"program": v["example"]}, m, "corrected", out / rel, kicker="THE LANGUAGE",
                          headline=f'{KEYWORD_OF[v["verb"]]}', lede=v["what"], check_metrics=v.get("check_metrics", False))
        put(rel, (out / rel).read_text(encoding="utf-8"), 2, "language", app=True)
        lang[v["verb"]] = {**r, "page": f"ex/{v['verb']}.html", "poster": poster(m, r.get("init"), fit=(640, 380))}
        if v.get("kind") == "shorthand":
            # the page says a shorthand is judged exactly as its core statements: hold it to that
            core = core_form(m, v["example"])
            same = judge(m, m.program("core", provenance="off").apply_calls(core).build(), "corrected", None, False)
            keys = ("failed", "cost", "steps", "us", "peak_quanta")
            def differ(a, b):
                return abs(a - b) > 1e-9 * max(1.0, abs(a)) if isinstance(a, float) else a != b
            if any(differ(same[k], r["verdict"][k]) for k in keys):
                raise RuntimeError(f"{KEYWORD_OF[v['verb']]}: the example and its core form are judged differently: "
                                   f"{ {k: r['verdict'][k] for k in keys} } vs { {k: same[k] for k in keys} }")
            lang[v["verb"]].update(core_text=text_of(core), core_same={k: same[k] for k in keys})
    rules: dict[str, dict] = {}
    for R in RULES:
        entry: dict = {"model": R.get("model", "corrected")}
        for which in ("pass", "fail"):
            if which not in R:
                continue
            ex = R[which]
            m = machine(ex.get("device") or R["device"])
            model = ex.get("model") or R.get("model", "corrected")
            rel = f"rules/ex/{R['id']}_{which}.html"
            r = build_example(ex, m, model, out / rel, kicker=f"RULE {R['id']}",
                              headline=f"{R['id']}: {'passes' if which == 'pass' else 'fails'}" if not ex.get("expect") else f"{R['id']}: {ex.get('tag') or ex['expect']}",
                              lede=R["checks"], focus=R["id"], check_metrics=R.get("check_metrics", False),
                              ruleset=R.get("ruleset", "standard"))
            put(rel, (out / rel).read_text(encoding="utf-8"), 2, "rules", app=True)
            entry[which] = {**r, "page": f"ex/{R['id']}_{which}.html", "model": model,
                            "device": (ex.get("device") or R["device"])["about"],
                            "poster": poster(m, r.get("init"))}
        rules[R["id"]] = entry
    return lang, rules
