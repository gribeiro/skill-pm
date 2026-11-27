#!/usr/bin/env python3
"""Ad-hoc probes for Sprint 10 board QA (temp DB only).

    python3 scripts/qa/s10_probe_misc.py OUTDIR WHAT...

WHAT: detail-sprint, bulk-confirm, multi-drag, phone-bottom.
"""
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_qa as qa  # noqa: E402


def detail_sprint(b):
    b.open("/", width=1440, clear=True)
    b.click(b.card_sel("refund-flow"))
    b.wait("document.getElementById('detail').open")
    b.settle(0.5)
    print(b.js("(function(){var i=document.getElementById('detail-sprint-combo');if(!i)return 'no input';"
               "var w=document.getElementById('detail-sprint-wrap');"
               "return {shown:__qa.shown(i), wrapHidden:w&&w.hidden, rects:i.getClientRects().length,"
               "exp:i.getAttribute('aria-expanded'), act:document.activeElement.id}})()"))
    b.js("document.getElementById('detail-sprint-combo').focus();true")
    b.settle(0.3)
    print("after focus:", b.js("[document.activeElement.id, document.getElementById('detail-sprint-combo').getAttribute('aria-expanded')]"))
    b.click("#detail-sprint-combo")
    b.settle(0.3)
    print("after click:", b.js("[document.activeElement.id, document.getElementById('detail-sprint-combo').getAttribute('aria-expanded')]"))
    b.shot("detail-sprint")


def bulk_confirm(b):
    b.open("/", width=1440, clear=True, height=1600)
    ids = b.js("Array.from(document.querySelectorAll('#board .card')).map(c=>c.dataset.id)")
    print(len(ids), "cards")
    for i in ids[:13]:
        b.js("document.querySelector('.card[data-id=\"%s\"] .card-title').focus({preventScroll:true});true" % i)
        b.key("x")
    print("bar:", b.text("#bulk-bar .bulk-count"))
    b.focus_card(ids[0].split("--", 1)[1])
    b.key("s")
    b.settle(0.4)
    print("menus:", b.js("[document.getElementById('bulk-menu').hidden, document.getElementById('quick-menu').hidden]"))
    print("items:", b.js("Array.from(document.querySelectorAll('#bulk-menu [role^=menuitem], #quick-menu [role^=menuitem]'))"
                         ".filter(__qa.shown).map(n=>n.textContent.trim())"))
    b.shot("bulk-menu")


def multi_drag(b):
    b.open("/", width=1440, clear=True, height=1500)
    b.set_order("manual")
    two = ["checkout-coupon-field", "stock-alerts"]
    for s in two:
        b.focus_card(s)
        b.key("x")
    dst = b.lane_ids("in_progress")
    print("in progress before:", dst, b.db_order("in_progress"))
    b.js(LOG)
    b.drag(b.handle_sel(two[0]), lambda: b.card_point(dst[0], "top"))
    b.settle(1.5)
    for e in b.js("window.__ev"):
        print("  ", e)
    print("in progress after DOM:", b.lane_ids("in_progress"))
    print("in progress after DB :", b.db_order("in_progress"))
    print("toast:", b.text("#undo-text"))
    print("events:", [(r["kind"], r["data"][:120]) for r in b.sql(
        "SELECT kind, data FROM events ORDER BY id DESC LIMIT 4")])
    # single card, same target, for comparison
    b.key("Escape")
    one = b.lane_ids("backlog")[0]
    dst = b.lane_ids("in_progress")
    b.drag(b.handle_sel(one), lambda: b.card_point(dst[0], "top"))
    b.settle(1.0)
    print("single:", one, "->", b.lane_ids("in_progress"))


LOG = ("window.__ev=[];['dragstart','drop','dragend'].forEach(k=>window.addEventListener(k,e=>{"
       "var l=e.target&&e.target.closest&&e.target.closest('.lane');"
       "window.__ev.push(k+' y='+e.clientY+' lane='+(l&&l.dataset.status)+' dp='+e.defaultPrevented)},true));true")


def phone_bottom(b):
    for layout in ("lanes", "swimlanes"):
        b.open("/", width=390, clear=True)
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.3)
        if layout == "swimlanes":
            b.js("document.activeElement && document.activeElement.blur(); true")
            b.key("V", "shift")
            b.wait("!document.getElementById('display-pop').hidden")
            b.js("var s=document.getElementById('display-group');s.value='priority';"
                 "s.dispatchEvent(new Event('change',{bubbles:true}));true")
            b.key("Escape")
            b.settle(0.5)
        b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
        b.settle(0.5)
        print(layout, b.js("(function(){var se=document.scrollingElement;var cs=Array.from(document.querySelectorAll('#board .card'))"
                           ".filter(__qa.shown).map(n=>{var r=n.getBoundingClientRect();var l=n.closest('.lane');"
                           "return [n.dataset.id.split('--')[1], Math.round(r.left), Math.round(r.bottom), l&&l.dataset.status]});"
                           "var f=document.getElementById('new-task-fab').getBoundingClientRect();"
                           "return {sh:se.scrollHeight, ch:se.clientHeight, y:scrollY, fab:[f.top,f.bottom], cards:cs.slice(-6)}})()"))
        b.shot("phone-bottom-%s" % layout)


def drag_edges(b):
    for w in (1024, 1440):
        b.open("/", width=w, clear=True, height=1500)
        b.set_order("manual")
        ids = b.lane_ids("backlog")
        print(w, "backlog:", ids)
        b.js(LOG)
        seen = {}

        def look():
            seen["line"] = b.js("(function(){var l=document.querySelector('.rank-line');"
                                "return l?[l.hidden,l.style.top,l.style.width]:null})()")
            seen["at"] = b.js("(function(){var p=%s;var n=document.elementFromPoint(p[0],p[1]);"
                              "return n?n.tagName+'.'+n.className:null})()" % json.dumps(b.card_point(ids[0], "top")))
        b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[0], "top"), before_end=look)
        b.settle(0.8)
        print("  top: line", seen, "->", b.lane_ids("backlog"))
        for e in b.js("window.__ev"):
            print("    ", e)
        ids = b.lane_ids("backlog")
        lane = b.js("(function(){var r=document.querySelector('#board .lane[data-status=\"backlog\"]').getBoundingClientRect();"
                    "return [r.top,r.bottom]})()")
        x, y = b.card_point(ids[-1], "bottom")
        pt = (x, min(y + 30, lane[1] - 4))
        print("  lane", lane, "last card bottom", y + 6, "drop at", pt,
              b.js("(function(){var n=document.elementFromPoint(%f,%f);return n?n.tagName+'.'+n.className:null})()" % pt))
        b.js(LOG)
        b.drag(b.handle_sel(ids[1]), pt)
        b.settle(0.8)
        print("  bottom ->", b.lane_ids("backlog"))
        for e in b.js("window.__ev"):
            print("    ", e)


def main(argv):
    out = argv[1]
    with qa.Board(shots=out) as b:
        for w in argv[2:]:
            print("=====", w)
            {"detail-sprint": detail_sprint, "bulk-confirm": bulk_confirm,
             "multi-drag": multi_drag, "phone-bottom": phone_bottom,
             "drag-edges": drag_edges}[w](b)


if __name__ == "__main__":
    main(sys.argv)
