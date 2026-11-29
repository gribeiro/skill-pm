#!/usr/bin/env python3
"""Screenshot every board surface at 1440 and 390 px, light and dark, in
one theme: the before and after shots of a design change (docs/design/
pass-2.md). It serves a seeded demo board from scripts/theme_audit.py's
served_board() (temp DB and PM_HOME, headless Chrome), adds what the
surfaces need (a roadmap mid-dialogue, a request waiting on the PM, a
second Triage item, an empty project) and writes

    OUT/<surface>-<1440|390>-<light|dark>.png

Usage:
    scripts/surface_shots.py OUT [SURFACE,SURFACE...] [--theme ID]

Surfaces: board, lanes, simple, sheet, squads, squad-board, roadmap, insights, triage,
inbox, kb, kb-entry, settings-project, settings-board, gallery, ask,
requests, cmdk, shortcuts, toast, empty, error, bulk (default: all).
Standard library only. Not part of scripts/check.sh.
"""
import base64
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import board_shots as bs  # noqa: E402
import theme_audit as ta  # noqa: E402
from pmtool import db  # noqa: E402

orig_seed = ta.seed_extras


def seed_more(conn, project=bs.DEMO_PROJECT):
    orig_seed(conn, project)
    from pmtool import requests_store, text_mask, triage
    from pmtool import roadmap as rm
    tasks = db.list_tasks(conn, project)
    triage.add_item(conn, project, "Board flickers on a slow poll", "Seen twice at 390 px.",
                    source="worker", from_task=tasks[2]["slug"])
    requests_store.add_request(conn, project, "Can the roadmap show which goals are blocked?",
                               writer=text_mask.USER)
    rm.set_vision(conn, project, "The board works offline and on phones.", by=rm.YOU)
    rm.say(conn, project, "Phones first, please.", by=rm.YOU)
    rm.say(conn, project, "Understood: phone work first, offline next.", by=rm.OWNER)
    a = rm.add_item(conn, project, "Phone layout polish", goal="Every view at 390 px.",
                    rationale="Phones first.", by=rm.OWNER)
    rm.add_item(conn, project, "Offline board", goal="Read without the server.", by=rm.OWNER)
    rm.add_item(conn, project, "Shared boards", goal="Two people, one board.", by=rm.OWNER)
    rm.approve(conn, project, [a["id"]], by=rm.YOU)
    db.upsert_project(conn, "empty", goal="", base="main")


ta.seed_extras = seed_more


def _empty(pg):
    pg.cdp.call("Page.navigate", url=pg.base + "/?project=empty")
    time.sleep(0.3)
    bs.wait_rendered(pg.cdp)
    time.sleep(0.3)


def _error(pg):
    ta._board(pg)
    pg.js("import('/api.js').then(m => (m.showNotice('Could not reach the server: connection refused. Retrying every 2 s.'), 1))")
    time.sleep(0.2)


def _requests(pg):
    ta._board(pg)
    pg.js("(() => { const b = document.getElementById('requests-toggle'); if (b) b.click(); return 1; })()")
    time.sleep(0.6)


def _gallery(pg):
    pg.open("/settings/board")
    pg.wait(ta.SETTINGS_READY, 10)
    pg.js("(() => { const g = document.querySelector('.tg-field'); if (g) g.scrollIntoView({block: 'start'}); return 1; })()")
    time.sleep(0.6)


def _lanes(pg):
    ta._board(pg)
    pg.js("(() => { document.getElementById('board').scrollIntoView({block: 'start'}); return 1; })()")
    time.sleep(0.4)


def _shortcuts(pg):
    ta._shortcuts(pg)
    time.sleep(0.6)


def _cmdk(pg):
    ta._cmdk(pg)
    time.sleep(0.5)


def _ask(pg):
    ta._ask(pg)
    time.sleep(0.5)


SCENES = {s[0]: s for s in ta.SCENES}
SCENES["lanes"] = ("lanes", _lanes, None, None)
SCENES["shortcuts"] = ("shortcuts", _shortcuts, None, None)
SCENES["cmdk"] = ("cmdk", _cmdk, None, None)
SCENES["ask"] = ("ask", _ask, None, None)
SCENES["roadmap"] = ("roadmap", ta._path("/roadmap", "document.body.innerText.includes('Phone layout polish')"), None, None)
SCENES["empty"] = ("empty", _empty, None, None)
SCENES["error"] = ("error", _error, None, None)
SCENES["requests"] = ("requests", _requests, None, None)
SCENES["gallery"] = ("gallery", _gallery, None, None)
SCENES["squad-board"] = ("squad-board", ta._path("/squad/web", "!document.getElementById('crumb').hidden"), None, None)
ORDER = ["board", "lanes", "simple", "sheet", "squads", "squad-board", "roadmap", "insights", "triage", "inbox", "kb", "kb-entry",
         "settings-project", "settings-board", "gallery", "ask", "requests", "cmdk", "shortcuts", "toast",
         "empty", "error", "bulk"]
VIEWS = (("1440", 1440, 900, 1, False), ("390", 390, 844, 2, True))


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    theme = "default"
    if "--theme" in args:
        i = args.index("--theme")
        theme = args[i + 1]
        del args[i:i + 2]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    out = pathlib.Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    names = args[1].split(",") if len(args) > 1 else ORDER
    bad = [n for n in names if n not in SCENES]
    if bad:
        print("surface_shots: no surface %s (surfaces: %s)" % (", ".join(bad), ", ".join(ORDER)), file=sys.stderr)
        return 2
    with ta.served_board(n_tasks=30, hello=False) as (cdp, base):
        pg = ta.Page(cdp, base)
        pg.open("/")
        for vname, w, h, sc, mob in VIEWS:
            cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=sc, mobile=mob)
            cdp.call("Emulation.setTouchEmulationEnabled", enabled=mob)
            for mode in ("light", "dark"):
                ta.set_theme(pg, theme, mode)
                for n in names:
                    name, setup, teardown, _ = SCENES[n]
                    try:
                        setup(pg)
                    except ta.SkipScene:
                        continue
                    except Exception as e:  # keep going; note it
                        print("FAIL", n, vname, mode, e, flush=True)
                        continue
                    data = cdp.call("Page.captureScreenshot", format="png", fromSurface=True)["data"]
                    dest = out / ("%s-%s-%s.png" % (n, vname, mode))
                    dest.write_bytes(base64.b64decode(data))
                    print(dest, flush=True)
                    if teardown:
                        try:
                            teardown(pg)
                        except Exception:
                            pass
                    pg.press("Escape", "Escape", 27)
    return 0


if __name__ == "__main__":
    sys.exit(main())
