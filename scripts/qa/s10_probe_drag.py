#!/usr/bin/env python3
"""Ad-hoc probe of real drag and drop on the board (Sprint 10 QA).

    python3 scripts/qa/s10_probe_drag.py [OUTDIR]

Seeds the QA board (temp DB), turns on Manual order and drags a card in
the Backlog lane by its grip with CDP mouse events + drag interception,
then tries a touch long-press drag at 390 px; prints the page's drag
events, the DOM order and the DB order. Temp DB only.
"""
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_qa as qa  # noqa: E402

LOG_JS = ("window.__ev=[];['dragstart','dragenter','dragover','drop','dragend','touchstart','touchmove',"
          "'touchend','contextmenu','pointercancel'].forEach(k=>"
          "window.addEventListener(k,e=>{var l=e.target&&e.target.closest&&e.target.closest('.lane');"
          "var p=window.__ev[window.__ev.length-1]||'';if(p.indexOf(k+' ')===0&&/over|move/.test(k))return;"
          "window.__ev.push(k+' y='+Math.round(e.clientY||(e.touches&&e.touches[0]&&e.touches[0].clientY)||0)+"
          "' lane='+(l&&l.dataset.status)+' dp='+e.defaultPrevented)},true));true")


def main(argv):
    out = argv[1] if len(argv) > 1 else None
    with qa.Board(shots=out) as b:
        b.open("/", width=1440, theme="light", clear=True, height=1500)
        b.wait("document.querySelector('.card')")
        b.set_order("manual")
        ids = b.lane_ids("backlog")
        print("backlog DOM:", ids)
        b.js(LOG_JS)
        res = b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[1], "top"))
        print("mouse drag started:", res["started"])
        for e in b.js("window.__ev"):
            print("  ", e)
        b.settle(1.0)
        print("backlog DOM:", b.lane_ids("backlog"))
        print("backlog DB :", b.db_order("backlog"))
        print("toast:", b.text("#undo-text"))
        b.shot("probe-after")

        # touch: long press on the grip, then move (phone, 390)
        b.open("/", width=390, theme="light", height=1400)
        b.set_order("manual")
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.4)
        ids = b.lane_ids("backlog")
        print("phone backlog:", ids)
        b.js(LOG_JS)
        h = b.js("(function(){var n=document.querySelector(%s);var r=n.getBoundingClientRect();"
                 "return [r.left+r.width/2,r.top+r.height/2,r.width,r.height]})()"
                 % json.dumps(b.handle_sel(ids[-1])))
        print("grip box on the phone:", h)
        t = b.card_point(ids[0], "top")
        cdp = b.cdp
        cdp.call("Input.setInterceptDrags", enabled=True)
        cdp.call("Input.dispatchTouchEvent", type="touchStart",
                 touchPoints=[{"x": h[0], "y": h[1]}])
        time.sleep(1.2)
        got = None
        for k in range(1, 11):
            y = h[1] + (t[1] - h[1]) * k / 10
            cdp.call("Input.dispatchTouchEvent", type="touchMove",
                     touchPoints=[{"x": h[0], "y": y}])
            got = got or cdp.wait_event("Input.dragIntercepted", 0.05)
        if got:
            cdp.call("Input.dispatchDragEvent", type="dragEnter", x=t[0], y=t[1], data=got["data"])
            cdp.call("Input.dispatchDragEvent", type="dragOver", x=t[0], y=t[1], data=got["data"])
            cdp.call("Input.dispatchDragEvent", type="drop", x=t[0], y=t[1], data=got["data"])
        cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        cdp.call("Input.setInterceptDrags", enabled=False)
        b.settle(1.0)
        print("touch drag intercepted:", bool(got))
        for e in b.js("window.__ev"):
            print("  ", e)
        print("phone backlog after:", b.lane_ids("backlog"))
        print("errors:", b.js("window.__qaErrors"))


if __name__ == "__main__":
    main(sys.argv)
