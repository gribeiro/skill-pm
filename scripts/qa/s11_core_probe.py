#!/usr/bin/env python3
"""Sprint 11 board-core probes: ``python3 scripts/qa/s11_core_probe.py
OUTDIR WHAT...`` with WHAT in ``peek``, ``closed``, ``header``, ``phone``.
Prints what the page shows and takes screenshots into OUTDIR. Temp DB
(board_qa.Board), headless Chrome; never the real DB or port 8765."""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_qa as qa  # noqa: E402


def peek(b):
    for w, th in ((1440, "light"), (1024, "dark"), (390, "light")):
        b.open("/", width=w, theme=th, clear=True)
        b.wait("document.querySelector('.card')")
        if w == 390:
            b.click('.lane-tab[data-status="backlog"]')
            b.settle(0.4)
        b.focus_card("checkout-coupon-field" if w == 390 else "shipping-rates-api")
        got = b.hold(" ", 0.6, during=lambda: (
            b.js("(function(){var p=document.getElementById('card-peek');"
                 "return p?{hidden:p.hidden, text:p.innerText.slice(0,300), side:p.dataset.side,"
                 "r:__qa.rect('#card-peek'), aria:p.getAttribute('aria-hidden')}:null})()"),
            b.shot("probe-peek-%d-%s" % (w, th)), b.active()))
        print(w, th, json.dumps(got[0], indent=1), got[2])
        print("after release: peek hidden", b.js("(function(){var p=document.getElementById('card-peek');return !p||p.hidden})()"),
              "detail open", b.js("document.getElementById('detail').open"))
        b.key("Escape")


def closed(b):
    for path in ("/squads",):
        for w in (1440, 390):
            b.open(path, width=w, theme="light", clear=True)
            if w == 390:
                b.click("#filters-toggle")
                b.settle(0.3)
            print(path, w, "sprint-wrap shown", b.visible("#sprint-wrap"),
                  "closed-wrap shown", b.visible("#closed-wrap"))
            b.shot("probe-squads-%d" % w)
    b.open("/", width=1440, clear=True)
    print("project options", b.js("Array.from(document.querySelectorAll('#project option')).map(o=>[o.value,o.textContent])"))


def header(b):
    c = b.conn()
    try:
        qa.add_counts(c, waiting=120, triage=110, requests=105)
    finally:
        c.close()
    for w, touch in ((1024, True), (1440, True), (1024, False), (1440, False)):
        b.open("/", width=w, theme="light", touch=touch, clear=True)
        b.settle(1.0)
        print(w, touch, b.js("__qa.rows('header.top .bar')"), b.js("__qa.overflow()")["page"],
              b.js("Array.from(document.querySelectorAll('header.top .count')).filter(__qa.shown).map(n=>[n.parentElement.id||n.parentElement.className,n.textContent])"),
              b.js("(function(){var bar=document.querySelector('header.top .bar');var r=bar.getBoundingClientRect();"
                   "return Array.from(bar.children).filter(__qa.shown).map(n=>[n.id||n.className.slice(0,20),Math.round(n.getBoundingClientRect().right)]).filter(x=>x[1]>r.right+1)})()"))
        b.shot("probe-header-%d-%s" % (w, "touch" if touch else "mouse"))


def squadsbtn(b):
    for how in ("direct", "nav"):
        b.open("/", width=1440, theme="light", clear=True)
        if how == "direct":
            b.open("/squads")
        else:
            b.click("#nav-squads")
        b.settle(8 if how == "direct" else 1.5)
        print(how, b.js("location.pathname"), b.js("['inbox-open','triage-open','requests-toggle','needs'].map(i=>{var n=document.getElementById(i);"
                        "return [i, n?n.hidden:null, n?getComputedStyle(n).display:null, n?__qa.shown(n):null]})"))
        b.shot("probe-squads-btn-%s" % how)


def allproj(b):
    b.open("/", width=1440, theme="light", clear=True)
    b.js("var s=document.getElementById('project');s.value='';"
         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
    b.settle(1.0)
    print("closed-wrap", b.visible("#closed-wrap"), b.js("document.getElementById('closed-toggle').checked"))
    print("done lane", b.js("Array.from(document.querySelectorAll('.lane[data-status=done] .card')).map(n=>n.dataset.id)"),
          b.text('.lane[data-status="done"] h2'))
    b.click("#closed-toggle")
    b.settle(1.5)
    print("after click checked", b.js("document.getElementById('closed-toggle').checked"))
    print("done lane", b.js("Array.from(document.querySelectorAll('.lane[data-status=done] .card')).map(n=>n.dataset.id)"),
          b.text('.lane[data-status="done"] h2'))
    print("done lane text", b.js("document.querySelector('.lane[data-status=done]').innerText.slice(-400)"))
    b.shot("probe-allproj-shown")


def combo(b):
    b.open("/", width=1440, theme="light", clear=True)
    b.js("document.getElementById('sprint-combo').focus();true")
    b.settle(0.3)
    print(b.js("Array.from(document.querySelectorAll('#sprint-combo-list [role=option]')).filter(__qa.shown).map(n=>n.textContent)"))
    b.key("Home")
    print("active", b.js("document.getElementById('sprint-combo').getAttribute('aria-activedescendant')"))
    b.key("Enter")
    b.settle(0.5)
    print("value", b.js("document.getElementById('sprint').value"))


def settings(b):
    b.open("/settings", width=1440, theme="light", clear=True)
    b.settle(1.0)
    print(b.js("Array.from(document.querySelectorAll('a,button')).filter(__qa.shown).map(n=>[n.tagName,n.textContent.trim(),n.getAttribute('href')])"))
    b.js("Array.from(document.querySelectorAll('a,button')).find(n=>n.textContent.trim()==='Models').click();true")
    b.settle(1.0)
    print(b.js("location.pathname"), b.js("Array.from(document.querySelectorAll('button')).filter(__qa.shown).map(n=>n.textContent.trim())"))
    b.shot("probe-settings")


def triage(b):
    for w in (1280, 1440):
        b.open("/", width=w, theme="light", clear=True)
        print(w, b.js("document.querySelector('.triage-open').outerHTML.slice(0,600)"))
        print(w, b.js("document.querySelector('#inbox-open').outerHTML.slice(0,600)"))
        b.shot("probe-triage-%d" % w)


def phone(b):
    for tab in ("review", "in_progress", "backlog"):
        b.open("/", width=390, theme="light", clear=True)
        b.js("document.activeElement && document.activeElement.blur(); true")
        b.key("V", "shift")
        b.wait("!document.getElementById('display-pop').hidden")
        b.js("var s=document.getElementById('display-group');s.value='priority';"
             "s.dispatchEvent(new Event('change',{bubbles:true}));true")
        b.key("Escape")
        b.wait("document.querySelectorAll('.swimlane').length >= 2")
        b.click('.lane-tab[data-status="%s"]' % tab)
        b.settle(0.5)
        print(tab, b.js("document.getElementById('board').dataset.phoneLane"),
              b.js("Array.from(document.querySelectorAll('.swimlane')).map(s=>{var r=s.getBoundingClientRect();"
                   "return [s.innerText.split('\\n')[0], Math.round(r.top+scrollY), Math.round(r.height)]})"))
        b.shot("probe-swim-%s-top" % tab)
        b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
        b.settle(0.4)
        b.shot("probe-swim-%s-bottom" % tab)


def main(argv):
    out = pathlib.Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    with qa.Board(shots=out, seed_fn=qa.seed_s11) as b:
        for what in argv[1:]:
            globals()[what](b)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
