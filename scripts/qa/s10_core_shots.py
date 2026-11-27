#!/usr/bin/env python3
"""Screenshots for the Sprint 10 board-core QA report (temp DB only).

    python3 scripts/qa/s10_core_shots.py OUTDIR

Shoots, at 390/1024/1440 in light and dark where it matters: a drag held
over a lane (the insertion line), the Sprint combobox open with a typed
filter (36 sprints), the Inbox, the header (and the phone Filters
disclosure with the mark), the bulk confirm with the undo toast, and the
phone bottom-of-board cases. Prints one line per shot with what it shows.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import board_qa as qa  # noqa: E402


def say(name, info=""):
    print("%-44s %s" % (name, info), flush=True)


def drag_line(b, w, th):
    b.open("/", width=w, theme=th, clear=True, height=1100)
    b.set_order("manual")
    ids = b.lane_ids("backlog")
    name = "drag-line-%d-%s" % (w, th)
    b.drag(b.handle_sel(ids[-1]), lambda: b.card_point(ids[1], "top"),
           end="escape", before_end=lambda: b.shot(name))
    say(name, "held over Backlog between card 1 and 2, then Escape")


def combo(b, w, th):
    b.open("/", width=w, theme=th, clear=True)
    if w == 390:
        b.click("#filters-toggle")
        b.settle(0.3)
    b.js("document.getElementById('sprint-combo').focus();true")
    b.settle(0.3)
    b.type("pay")
    b.settle(0.4)
    name = "combo-header-%d-%s" % (w, th)
    b.shot(name)
    say(name, b.js("Array.from(document.querySelectorAll('#sprint-combo-list [role=option]')).map(n=>n.textContent).join(' | ')"))
    b.key("Escape")


def combo_detail(b, w, th):
    b.open("/", width=w, theme=th, clear=True)
    if w == 390:
        b.click('.lane-tab[data-status="blocked"]')
        b.settle(0.3)
    b.click(b.card_sel("refund-flow"))
    b.wait("document.getElementById('detail').open")
    b.js("var i=document.getElementById('detail-sprint-combo');i.scrollIntoView({block:'center'});i.focus();true")
    b.settle(0.3)
    b.type("sprint 1")
    b.settle(0.4)
    name = "combo-detail-%d-%s" % (w, th)
    b.shot(name)
    say(name, "outside: %r" % b.js("__qa.outside('.combo-pop')"))
    b.key("Escape")
    b.key("Escape")


def inbox(b, w, th):
    b.open("/inbox", width=w, theme=th, clear=True)
    b.wait("document.querySelector('.inbox-row')")
    name = "inbox-%d-%s" % (w, th)
    b.shot(name)
    say(name, "badge=%s sub=%s" % (b.text("#inbox-open .count"), b.text(".inbox-sub")))


def header(b, w, th):
    b.open("/", width=w, theme=th, clear=True, touch=(w == 390))
    name = "header-%d-%s" % (w, th)
    if w == 390:
        b.click("#filters-toggle")
        b.settle(0.3)
        name = "header-filters-%d-%s" % (w, th)
    b.js("window.scrollTo(0,0);true")
    b.shot(name)
    say(name, "rows=%s" % b.js("__qa.rows('header.top .bar')"))


def phone_bottom(b, th):
    b.open("/", width=390, theme=th, clear=True)
    tab = b.js("(document.querySelector('.lane-tab[aria-selected=true], .lane-tab[aria-current], .lane-tab.is-on')||{dataset:{}}).dataset.status")
    b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
    b.settle(0.4)
    name = "phone-bottom-default-390-%s" % th
    b.shot(name)
    say(name, "tab=%s" % tab)
    b.click('.lane-tab[data-status="review"]')
    b.settle(0.4)
    b.js("window.scrollTo(0, document.scrollingElement.scrollHeight);true")
    b.settle(0.4)
    name = "phone-bottom-review-390-%s" % th
    b.shot(name)
    say(name, "Review tab, scrolled to the bottom")


def phone_swimlanes(b, th):
    b.open("/", width=390, theme=th, clear=True)
    b.click('.lane-tab[data-status="backlog"]')
    b.settle(0.3)
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("V", "shift")
    b.wait("!document.getElementById('display-pop').hidden")
    b.js("var s=document.getElementById('display-group');s.value='priority';"
         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
    b.key("Escape")
    b.settle(0.6)
    name = "phone-swimlanes-backlog-390-%s" % th
    b.shot(name)
    say(name, "grouped by priority, Backlog tab")


def bulk(b, w):
    b.open("/", width=w, theme="dark", clear=True, height=1000 if w > 640 else None)
    b.focus_card("newsletter-signup")
    b.key("p")
    b.wait("!document.getElementById('quick-menu').hidden")
    b.key("3" if b.task("newsletter-signup")["priority"] == "P0" else "1")
    ids = b.js("Array.from(document.querySelectorAll('#board .card')).map(c=>c.dataset.id)")
    for i in ids[:13]:
        b.js("document.querySelector('.card[data-id=\"%s\"] .card-title').focus({preventScroll:true});true" % i)
        b.key("x")
    b.focus_card(ids[0].split("--", 1)[1])
    b.key("s")
    b.settle(0.3)
    b.key("5")
    b.settle(0.5)
    name = "bulk-confirm-toast-%d-dark" % w  # (light: test_board_s10)
    b.shot(name)
    say(name, b.text(".bulk-confirm-text"))
    b.key("Escape")
    b.key("Escape")


def main(argv):
    out = pathlib.Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    with qa.Board(shots=out, seed_fn=qa.seed_s10) as b:
        for th in ("light", "dark"):
            for w in (390, 1024, 1440):
                if w > 390:
                    drag_line(b, w, th)
                combo(b, w, th)
                combo_detail(b, w, th)
                inbox(b, w, th)
                header(b, w, th)
            phone_bottom(b, th)
            phone_swimlanes(b, th)
        for w in (1440, 1024, 390):
            bulk(b, w)
        print("errors:", json.dumps(b.js("window.__qaErrors || []")))


if __name__ == "__main__":
    main(sys.argv)
