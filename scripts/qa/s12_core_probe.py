#!/usr/bin/env python3
"""Ad-hoc probes for QA of Sprint 12's board core (qa-s12-board-core).

    python3 scripts/qa/s12_core_probe.py OUTDIR WHAT [WHAT ...]

WHAT: api (the Insights payload and pm stats --sprint all for the seed's
projects, as JSON), insights (the page at 390/1024/1440 x both themes:
marks' names, tables, layout problems, screenshots), searchrow (the
board's search row from 641 to 1023 px, mouse and touch, the shop with a
29-character label and the blog with none: how many lines, what is on the
second).

A temp DB seeded by s12_core_seed.seed_s12, an in-process BoardServer on
a free port and headless Chrome (board_qa.Board); the real DB and the
board on 8765 are never opened. Prints what it saw; screenshots go to
OUTDIR.
"""

import contextlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "scripts" / "qa")):
    if p not in sys.path:
        sys.path.insert(0, p)

import board_qa as qa  # noqa: E402
import s12_core_seed as seed  # noqa: E402

MARKS = """Array.from(document.querySelectorAll('.ins-panel')).map(p=>({chart:p.dataset.chart,
  finding:(p.querySelector('.ins-finding')||{}).textContent,
  marks:Array.from(p.querySelectorAll('.ins-mark')).map(m=>m.getAttribute('aria-label')),
  numbers:p.querySelector('.ins-numbers')?p.querySelector('.ins-numbers').innerText:null,
  svg:!!p.querySelector('svg.ins-svg'), over:p.querySelectorAll('.over').length}))"""


def probe_api(b, out):
    from pmtool import stats
    with contextlib.closing(b.conn()) as c:
        for proj in (seed.METRICS, seed.SOLO, qa.OTHER_PROJECT, qa.PROJECT):
            # pm stats --by's payload (GET /api/insights went with the old
            # Insights page, insights-page-2).
            from pmtool import insights
            st, d = 200, insights.insights(c, proj)
            s = stats.stats(c, proj, "*")
            print("==", proj, st, "sprints", [(x["name"], x["done"], x["tasks"]) for x in d["sprints"]])
            print("   totals", d["totals"]["done"], d["totals"]["tasks"], d["totals"]["runs"])
            print("   stats", [(g["name"], g["status"], g["done"], g["total"], g["ok_runs"], g["finished_runs"])
                              for g in s["sprints"]])
            (out / ("api-%s.json" % proj)).write_text(json.dumps(d, indent=1))


def probe_insights(b, out):
    for w in (390, 1024, 1440):
        for th in ("light", "dark"):
            b.open("/insights", width=w, theme=th, project=seed.METRICS, clear=True)
            b.open("/insights", project=seed.METRICS)
            b.wait("document.querySelector('.ins-panel')", quiet=True)
            b.settle(0.8)
            print(w, th, b.layout(header=w >= 1024))
            if w == 1440 and th == "light":
                print(json.dumps(b.js(MARKS), indent=1)[:6000])
            b.shot("insights-%d-%s" % (w, th))
    for proj in (seed.SOLO, qa.OTHER_PROJECT, qa.PROJECT):
        b.open("/insights", width=1440, theme="light", project=proj)
        b.wait("document.querySelector('.ins-panel') || /No closed/.test(document.body.innerText)", quiet=True)
        b.settle(0.6)
        print(proj, b.text(".ins-sub"), "|", b.text(".ins-status"))
        print(json.dumps(b.js(MARKS))[:1500])
        b.shot("insights-%s-1440-light" % proj)


ROW = """(function(){var row=document.getElementById('filter-row');
  var kids=Array.from(row.children).filter(n=>__qa.shown(n)&&n.getBoundingClientRect().width>2);
  var tops=[];kids.forEach(n=>{var t=Math.round(n.getBoundingClientRect().top);if(!tops.some(x=>Math.abs(x-t)<12))tops.push(t)});
  var lab=document.getElementById('filter-label');
  return {lines:tops.length, second:kids.filter(n=>Math.round(n.getBoundingClientRect().top)>Math.min.apply(null,tops)+11)
          .map(n=>n.id||n.className.split(' ')[0]), labelW:lab?Math.round(lab.getBoundingClientRect().width):null}})()"""


def probe_searchrow(b, out):
    """The board's search row from 641 to 1023 px: lines and what is past
    the first line, printed where it changes."""
    for proj in (qa.PROJECT, qa.OTHER_PROJECT):
        for touch in (False, True):
            last = None
            for w in list(range(641, 1024, 8)) + [1023]:
                b.open("/", width=w, theme="light", touch=touch, project=proj)
                r = b.js(ROW)
                key = (r["lines"], tuple(r["second"]))
                if key != last:  # print where it changes
                    print(proj, "touch" if touch else "mouse", w, r)
                    last = key
                if r["lines"] > 1 and w in (641, 841, 905, 961):
                    b.shot("searchrow-%s-%d-%s" % (proj, w, "touch" if touch else "mouse"))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    out = pathlib.Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    with qa.Board(shots=out, seed_fn=seed.seed_s12) as b:
        for what in argv[1:]:
            {"api": probe_api, "insights": probe_insights, "searchrow": probe_searchrow}[what](b, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
