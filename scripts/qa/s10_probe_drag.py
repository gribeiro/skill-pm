#!/usr/bin/env python3
"""Ad-hoc probe of real drag and drop on the board (Sprint 10 QA).

    python3 scripts/qa/s10_probe_drag.py [OUTDIR]

Seeds the QA board (temp DB), turns on Manual order and drags a card in
the Backlog lane by its grip with CDP mouse events + drag interception;
prints the DOM order and the DB order before and after. Temp DB only.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_qa as qa  # noqa: E402


def main(argv):
    out = argv[1] if len(argv) > 1 else None
    with qa.Board(shots=out) as b:
        b.open("/", width=1440, theme="light", clear=True)
        b.wait("document.querySelector('.card')")
        b.set_order("manual")
        print("order:", b.js("document.getElementById('display-order').value"))
        print("backlog DOM:", b.lane_ids("backlog"))
        print("backlog DB :", b.db_order("backlog"))
        ids = b.lane_ids("backlog")
        last = ids[-1]
        first = ids[0]
        b.js("window.__ev=[];['dragstart','dragenter','dragover','drop','dragend'].forEach(k=>"
             "window.addEventListener(k,e=>{var l=e.target&&e.target.closest&&e.target.closest('.lane');"
             "var rl=document.querySelector('.rank-line');"
             "window.__ev.push(k+' y='+e.clientY+' lane='+(l&&l.dataset.status)+' types='+"
             "(e.dataTransfer?Array.from(e.dataTransfer.types).join(','):'')+' line='+(rl&&!rl.hidden)+"
             "' dp='+e.defaultPrevented)},true));true")
        res = b.drag(b.handle_sel(last), lambda: b.card_point(first, "top"))
        print("drag:", res["started"], json.dumps(res["data"])[:300] if res["data"] else None)
        for e in b.js("window.__ev"):
            print("  ", e)
        print("first card rect", b.card_point(first, "top"))
        b.settle(1.0)
        print("backlog DOM:", b.lane_ids("backlog"))
        print("backlog DB :", b.db_order("backlog"))
        print("toast:", b.text("#undo-text"))
        b.shot("probe-after")
        # move to another lane
        tgt = b.lane_ids("in_progress")
        res = b.drag(b.handle_sel(first), lambda: b.card_point(tgt[0], "bottom"))
        b.settle(1.0)
        print("moved", first, "->", b.task(first)["status"], b.lane_ids("in_progress"))
        print("errors:", b.js("window.__qaErrors"))


if __name__ == "__main__":
    main(sys.argv)
