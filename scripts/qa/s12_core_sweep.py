#!/usr/bin/env python3
"""Sprint 12 sweep of the board's core surfaces (qa-s12-board-core).

    python3 scripts/qa/s12_core_sweep.py OUTDIR [--widths 390,1024,1440]
                                         [--themes light,dark] [--only a,b]
                                         [--md FILE]

Every surface of ``board_qa.sweep --s11`` (Sprints 9-11) plus Sprint 12's:
Insights with charts (the ``metrics`` project), Insights with every table
open, Insights with no closed sprint (the blog), the pinned peek (I), the
Requests panel with more than 50 failed requests, the header at 768 px
with Filters open. Seeded by ``s12_core_seed.seed_s12``. For each surface x
width x theme: a screenshot and ``board_qa.Board.layout`` (page overflow,
header rows, overlay inside the window, clipped header text, window
errors, text contrast) plus the console: ``console.error`` calls,
uncaught exceptions and Chrome's own error log entries (a failed request,
a 403, a CSP refusal). Writes ``results.json`` to OUTDIR and, with
``--md``, the markdown table.

A temp DB, an in-process BoardServer on a free port, headless Chrome; the
real DB and the board on 8765 are never opened. Used by
tests/qa/test_board_s12.py (CoreSweep).
"""

import argparse
import contextlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "scripts" / "qa")):
    if p not in sys.path:
        sys.path.insert(0, p)

import board_qa as qa  # noqa: E402
import s12_core_seed as seed  # noqa: E402


def enable_console(b):
    """Have Chrome report its own error log (failed loads, 403s) as
    Log.entryAdded events, kept by board_qa's EventCDP."""
    with contextlib.suppress(Exception):
        b.cdp.call("Log.enable")


# The Insights page asks whether this pm has the reaction routes with a GET
# that answers 405 when they exist (404 on an older pm): by design
# (pmtool/static/insights-react.js probe(); insights-reactions 1422d61,
# insights-page-2 b4f89bf). Chrome logs it as a failed load; not an error.
CAPS_PROBE = re.compile(r"status of 40[45]\b.*/api/insights/[^/\s]+/0/react\b")


def console_errors(b, clear=True):
    """console.error calls, uncaught exceptions and Chrome's error log
    entries seen since the last call (strings)."""
    out = []
    b.js("1")  # pump the socket
    for m in list(b.cdp.events):
        meth, p = m.get("method"), m.get("params", {})
        if meth == "Runtime.consoleAPICalled" and p.get("type") in ("error", "assert"):
            out.append("console.%s: %s" % (p.get("type"), " ".join(
                str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]))
        elif meth == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            out.append("exception: %s %s" % (d.get("text", ""), (d.get("exception") or {}).get("description", "")[:300]))
        elif meth == "Log.entryAdded" and p.get("entry", {}).get("level") == "error":
            e = p["entry"]
            line = "log: %s %s" % (e.get("text", "")[:300], e.get("url", ""))
            if not CAPS_PROBE.search(line):
                out.append(line)
    if clear:
        b.cdp.events[:] = [m for m in b.cdp.events if m.get("method") not in (
            "Runtime.consoleAPICalled", "Runtime.exceptionThrown", "Log.entryAdded")]
    return out


# ---------------------------------------------------------------- Sprint 12 surfaces

# The Insights page was rebuilt in insights-page-2 (b4f89bf): the old
# panels, charts, tooltips and tables are gone; the analyst's insights come
# first and the findings (.ins-findings) underneath. The three surfaces keep
# their names and now look at the new page: the findings loaded, every
# "and N more" evidence list opened, and a project with nothing closed.

def _surface_insights(b):
    b.open("/insights", project=seed.METRICS)
    b.wait("document.querySelector('.ins-findings .fnd-body') && "
           "document.querySelector('.ins-findings .fnd-body').children.length > 0", timeout=10, quiet=True)
    b.settle(0.5)
    return None


def _surface_insights_tables(b):
    _surface_insights(b)
    b.js("document.querySelectorAll('.ins-findings .fnd-more').forEach(n=>n.click());true")
    b.settle(0.4)
    return None


def _surface_insights_empty(b):
    b.open("/insights", project=qa.OTHER_PROJECT)
    b.wait("!!document.querySelector('.ins-findings .fnd-body')", quiet=True)
    b.settle(0.5)
    return None


def _surface_pinned_peek(b):
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="review"]')
        b.settle(0.5)
    b.focus_card("shipping-rates-api")
    b.key("i")
    b.wait("(function(){var p=document.getElementById('card-peek');return p&&!p.hidden})()",
           timeout=2, quiet=True)
    b.settle(0.6)
    return "#card-peek"


def _surface_requests(b):
    b.open("/")
    if b.width < 641:
        b.click("#new-task-fab")
        b.wait("document.getElementById('ask') && document.getElementById('ask').open", quiet=True)
        return "#ask"
    b.click("#requests-toggle")
    b.wait("document.querySelector('.requests-older')", timeout=6, quiet=True)
    b.settle(0.3)
    return "#requests-panel, .requests-panel"


def _surface_filters_open(b):
    # the header's Filters disclosure (390: the phone's; 1024+: no Filters)
    b.open("/", project=qa.LONG_PROJECT)
    b.settle(0.4)
    if b.visible("#filters-toggle"):
        b.click("#filters-toggle")
        b.settle(0.4)
    return None


SURFACES_S12 = [
    ("insights", "Insights (5 closed sprints, findings)", _surface_insights),
    ("insights-tables", "Insights with every evidence list open", _surface_insights_tables),
    ("insights-empty", "Insights, no closed sprint (blog)", _surface_insights_empty),
    ("pinned-peek", "Pinned peek (I)", _surface_pinned_peek),
    ("requests", "Requests panel, 112 failed requests (phone: the Ask box)", _surface_requests),
    ("filters-open", "Header Filters open, long names", _surface_filters_open),
]

ALL_SURFACES = qa.SURFACES + qa.SURFACES_S11 + SURFACES_S12


def prepare(b):
    """What the Sprint 12 surfaces need on top of the seed: 112 failed
    requests (the Requests count past 50) and three-digit counts."""
    with contextlib.closing(b.conn()) as c:
        qa.add_counts(c, waiting=3, triage=4, requests=112)


def run(b, out, widths=qa.WIDTHS, themes=qa.THEMES, only=None, log=print):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    enable_console(b)
    results = []
    for w in widths:
        for th in themes:
            for name, title, fn in ALL_SURFACES:
                if only and name not in only:
                    continue
                b.viewport(w, th)
                rec = {"surface": name, "title": title, "width": w, "theme": th,
                       "issues": [], "shot": None}
                try:
                    b.open("/", clear=True)
                    console_errors(b)
                    overlay = fn(b)
                    rec["issues"] = b.layout(overlay=overlay)
                    rec["issues"] += ["console " + e for e in console_errors(b)]
                    rec["shot"] = str(b.shot("%s-%d-%s" % (name, w, th)))
                except Exception as e:  # keep sweeping
                    rec["issues"].append("error: %s" % e)
                    with contextlib.suppress(Exception):
                        rec["shot"] = str(b.shot("%s-%d-%s-error" % (name, w, th)))
                finally:
                    with contextlib.suppress(Exception):
                        b.key_up(" ")  # the peek surface holds Space
                results.append(rec)
                log("%-16s %4d %-5s %s" % (name, w, th, "ok" if not rec["issues"]
                                           else " | ".join(rec["issues"])))
                with contextlib.suppress(Exception):
                    qa._esc_all(b)
    (out / "results.json").write_text(json.dumps(results, indent=2))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--widths", default=",".join(map(str, qa.WIDTHS)))
    ap.add_argument("--themes", default=",".join(qa.THEMES))
    ap.add_argument("--only", default="")
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    if qa.chrome_path() is None:
        print("Chrome is not installed", file=sys.stderr)
        return 3
    with qa.Board(shots=a.out, seed_fn=seed.seed_s12) as b:
        prepare(b)
        res = run(b, a.out, [int(x) for x in a.widths.split(",")], a.themes.split(","),
                  [x for x in a.only.split(",") if x] or None)
    if a.md:
        pathlib.Path(a.md).write_text(qa.markdown(res))
    print("%d rows, %d with issues" % (len(res), sum(1 for r in res if r["issues"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
