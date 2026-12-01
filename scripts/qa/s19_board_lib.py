#!/usr/bin/env python3
"""Sprint 19 board QA (qa-s19-board): the seed, helpers and report table
shared by tests/qa/test_board_s19.py.

Builds on scripts/qa/s18_board_lib.py (its Harness: temp HOME, PM_HOME,
PM_DB, PM_SECRETS=file, PM_INSIGHTS_AUTO=0, a free port, the real-store
guard, a throwaway Chrome profile; seed_s18's worst-case header projects
LONG and SOLO, the web squad thread with a lead question, the plugins
hello and qa-panels). Adds:

- ``seed_s19``: squads to archive on ``demo`` (``docs`` with nothing open,
  ``old`` already archived with tasks and a thread, a long-named squad),
  in-progress work on ``web`` for the archive warning, and the ``plan``
  project for the Roadmap move: seven goals planned as sprints (Sprint 1
  closed, Sprint 2 active), a planned sprint with no goal, a dependency
  that warns, a long goal title, one approved and one proposed goal.
- ``make_needs``: one fresh Needs you item of every kind (review with and
  without a branch, blocked, yours, a structured ask, a squad escalation,
  the web lead's question, the assistant's question on a request).
- small real-input helpers (keys, digits, Enter with its text, a mouse
  drag), ``views_shown`` (which of board and Squads list is drawn),
  ``fast_timers`` (an init script that runs the board's timers 15 times
  faster: 15 quiet polls in about 2 s, kb board-shows-on-another-view).
- ``table``: the report's task x width x mode rows from a run's
  s19-results.json.

CLI:
    python3 scripts/qa/s19_board_lib.py tests [--shots DIR] [unittest args]
        tests/qa/test_board_s19.py with PM_BROWSER_TESTS=1 (QA_SHOTS_DIR=DIR).
    python3 scripts/qa/s19_board_lib.py table RESULTS.json
    python3 scripts/qa/s19_board_lib.py summary RESULTS.json
        one row per task x width x mode (the report's table).

Never touches the real DB, the live board on port 8765 or the Keychain.
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
for _p in (str(HERE), str(ROOT), str(ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import board_pages_qa as qa  # noqa: E402
import s14_board_lib as s14lib  # noqa: E402
import s18_board_lib as s18  # noqa: E402

bs = qa.bs
P = s18.P                 # demo
PLAN = "plan"
LONG, SOLO = s18.LONG, s18.SOLO
LONG_SQUAD_ARCH = "design-system-and-frontend-polish"
WIDTHS = ("390", "1024", "1440")
MODES = ("light", "dark")
QUESTION = s18.QUESTION
LAYOUT = {"questions": [{"header": "Layout", "question": "Cards or a list for the inbox?",
                         "options": [{"label": "Cards", "description": "Like the board: one card per item"},
                                     {"label": "List", "description": "Denser: one line per item"}]}]}
SHOTS = ROOT / "docs" / "qa" / "shots" / "s19"
# Goals of the plan project, in order; Sprint N runs goal N.
GOALS = ["Board polish", "Header and phone",
         "Squads page revamp with a goal title long enough to wrap on a phone and still keep its grip",
         "Knowledge base search", "Insights v2", "Real Codex runs", "Offline board"]


def shots_dir():
    return s18.s15.shots_dir("pm-qa-s19-board")


# ---------------------------------------------------------------- seed

def seed_s19(conn, tmp, repo):
    from pmtool import db, roadmap as rm, squad_archive as sa, squads, squad_messages as sm
    f = s18.seed_s18(conn, tmp, repo)
    S = db.active_sprint(conn, P)["name"]
    caller = sm.board_caller()
    # Squads to archive.
    squads.add_squad(conn, P, "docs", goal="Docs and guides", scope=["docs/**"])
    squads.add_squad(conn, P, LONG_SQUAD_ARCH, goal="A squad with a long name, archived and restored",
                     scope=["pmtool/static/css/**"])
    squads.add_squad(conn, P, "old", goal="Old reports", scope=["reports/**"])
    db.add_task(conn, P, "old-done", "Old report export", sprint=S, squad="old")
    db.update_task(conn, P, "old-done", status="in_progress")
    db.update_task(conn, P, "old-done", status="done")
    db.add_task(conn, P, "old-later", "Old report charts", sprint=S, squad="old")
    sm.say(conn, P, "old", "Reports are frozen until next quarter.", by=sm.PM)
    sm.say(conn, P, "old", "Understood: no more report work.", by=sm.LEAD)
    sa.archive(conn, P, "old", yes=True, caller=caller)
    # Open work on web: archiving it warns.
    db.add_task(conn, P, "web-open", "Header nav on the squad page", sprint=S, squad="web")
    db.update_task(conn, P, "web-open", status="in_progress")
    # The Roadmap move project.
    db.upsert_project(conn, PLAN, goal="SkillPM roadmap order")
    ids = []
    for n, title in enumerate(GOALS, 1):
        name = "Sprint %d" % n
        db.add_sprint(conn, PLAN, name, goal=title)
        it = rm.add_item(conn, PLAN, title, goal="The goal of " + title.lower() + ".")
        ids.append(it["id"])
        rm.approve(conn, PLAN, [it["id"]])
        for k in (1, 2):
            db.add_task(conn, PLAN, "s%d-t%d" % (n, k), "%s, part %d" % (title[:40], k), sprint=name)
        rm.mark_planned(conn, PLAN, it["id"], name, by=rm.PM)
    db.add_sprint(conn, PLAN, "Hardening", goal="No roadmap goal")
    db.add_task(conn, PLAN, "search-index", "Search index", sprint="Sprint 4")
    db.add_task(conn, PLAN, "codex-runner", "Codex runner", sprint="Sprint 6", depends_on=["search-index"])
    db.start_sprint(conn, PLAN, "Sprint 1")
    db.close_sprint(conn, PLAN, "Sprint 1")
    db.start_sprint(conn, PLAN, "Sprint 2")
    a = rm.add_item(conn, PLAN, "Shared boards", goal="Two people, one board.", by=rm.OWNER)
    rm.approve(conn, PLAN, [a["id"]])
    rm.add_item(conn, PLAN, "Faster first load", goal="Under a second.", by=rm.OWNER)
    conn.commit()
    f["s19"] = True
    return f


class Harness(s18.Harness):
    """s18_board_lib.Harness on ``seed_s19``."""

    def __init__(self, out=None, **kw):
        kw.setdefault("extra_seed", seed_s19)
        super().__init__(out=out or shots_dir(), **kw)


# ---------------------------------------------------------------- Needs you

def make_needs(conn, tag):
    """One item of every kind, slugs ending in ``tag``. Returns
    {kind: row selector}. The web lead's question is asked again when none
    waits; a new request with the assistant's question."""
    from pmtool import assistant, db, needs_ask as na, squad_messages as sm
    S = db.active_sprint(conn, P)["name"]
    out = {}

    def task(kind, slug, title, **kw):
        status = kw.pop("status", None)
        upd = kw.pop("upd", {})
        db.add_task(conn, P, slug, title, sprint=S, **kw)
        if status:
            if status in ("review",):
                db.update_task(conn, P, slug, status="in_progress")
            db.update_task(conn, P, slug, status=status, **upd)
        elif upd:
            db.update_task(conn, P, slug, **upd)
        out[kind] = slug
    task("review", "n-rev-" + tag, "Merge the nav " + tag, priority="P0", status="review",
         upd={"owner": "you", "branch": "pm/n-rev-" + tag})
    task("done?", "n-done-" + tag, "Is the footer done " + tag, priority="P2", status="review",
         upd={"owner": "you"})
    task("blocked", "n-blk-" + tag, "Accent colour " + tag, priority="P1", status="blocked",
         upd={"owner": "you", "notes": "Violet or green for the accent?"})
    task("yours", "n-mine-" + tag, "Renew the domain " + tag, priority="P2", owner="you")
    db.add_task(conn, P, "n-ask-" + tag, "Inbox layout " + tag, sprint=S, priority="P1")
    na.ask(conn, P, "n-ask-" + tag, LAYOUT)
    out["ask"] = "n-ask-" + tag
    task("escalation", "n-esc-" + tag, "web-xs-auth: login flow " + tag, priority="P1", owner="you",
         detail="From squad web: password or magic link?")
    if sm.view(conn, P, "web")["question"] is None:
        sm.ask(conn, P, "web", QUESTION)
    out["squad"] = "squad:web"
    rid = assistant.submit(conn, P, "Tidy the inbox " + tag, assistant=False)["request"]["id"]
    assistant._say(conn, P, rid, "assistant", {"kind": "questions", "round": 1,
                                               "questions": assistant.clean_questions(LAYOUT)["questions"]})
    conn.execute("UPDATE requests SET status = 'working' WHERE id = ?", (rid,))
    conn.commit()
    out["request"] = "request:%d" % rid
    return out


def row_sel(key):
    if ":" in key:
        return '.needs-row[data-key="%s"]' % key
    return '.needs-row[data-id="%s--%s"]' % (P, key)


NEEDS_STATE_JS = r"""(() => {
  const rows = [...document.querySelectorAll('#needs-list > li > .needs-row')];
  const c = document.getElementById('needs-count');
  return { rows: rows.length, count: c ? c.textContent.trim() : null, keys: rows.map(n => n.dataset.key || n.dataset.id),
           more: (document.getElementById('needs-more') || {getAttribute: () => null}).getAttribute('aria-expanded') };
})()"""


# ---------------------------------------------------------------- input

def press(h, key, code=None, vk=0, mods=0, text=None):
    """A real key press (CDP Input.dispatchKeyEvent); keyDown with text
    when ``text`` is given, as a typed key is. mods: 1 Alt, 2 Ctrl, 4 Meta,
    8 Shift."""
    params = dict(key=key, code=code or key, windowsVirtualKeyCode=vk, nativeVirtualKeyCode=vk, modifiers=mods)
    down = dict(params, type="keyDown" if text else "rawKeyDown")
    if text:
        down["text"] = text
        down["unmodifiedText"] = text
    h.cdp.call("Input.dispatchKeyEvent", **down)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **params)
    time.sleep(0.1)


def digit(h, n):
    press(h, str(n), code="Digit%d" % n, vk=48 + n, text=str(n))


def enter(h, mods=0):
    press(h, "Enter", vk=13, mods=mods, text="\r")


def escape(h):
    press(h, "Escape", vk=27)


def tab(h, shift=False):
    press(h, "Tab", vk=9, mods=8 if shift else 0)


def arrow(h, up, mods=0):
    press(h, "ArrowUp" if up else "ArrowDown", vk=38 if up else 40, mods=mods)


def typed(h, text):
    h.cdp.call("Input.insertText", text=text)
    time.sleep(0.1)


def focus(h, sel):
    h.js("(() => { const n = document.querySelector(%s); n.scrollIntoView({block: 'center'}); n.focus(); return 1; })()"
         % json.dumps(sel))
    time.sleep(0.1)


def mouse_drag(h, from_sel, to_y_js, steps=10):
    """Press on ``from_sel``'s centre, move in steps to the y that
    ``to_y_js`` evaluates to (after the press), release. Returns whether
    a drop line showed before the release."""
    x, y = h.center(from_sel)
    h.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    h.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
    ty = h.js(to_y_js)
    for i in range(1, steps + 1):
        h.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y + (ty - y) * i / steps, button="left",
                   buttons=1)
        time.sleep(0.02)
    line = h.js("(() => { const l = document.querySelector('.rm-drop-line'); return !!l && !l.hidden; })()")
    h.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=ty, button="left", clickCount=1)
    time.sleep(0.3)
    return line


def cmdk_run(h, text):
    """Ctrl+K, type ``text``, Enter (real keys)."""
    s18.blur(h)
    press(h, "k", code="KeyK", vk=75, mods=2)
    h.wait("document.getElementById('cmdk').open", what="command menu")
    typed(h, text)
    time.sleep(0.35)
    label = h.js("(document.querySelector('#cmdk .cmdk-item[aria-selected=true] .cmdk-label') || {}).textContent || null")
    enter(h)
    time.sleep(0.5)
    return label


# ---------------------------------------------------------------- views

VIEWS_SHOWN_JS = r"""(() => {
  const drawn = id => { const n = document.getElementById(id); if (!n || n.hidden || n.closest('[hidden]')) return false;
    const r = n.getBoundingClientRect(); const s = getComputedStyle(n);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  const wrapKids = [...document.querySelectorAll('main .wrap > *')].filter(n => n.getClientRects().length &&
    getComputedStyle(n).display !== 'none').map(n => n.id || String(n.className).split(' ')[0]);
  return { path: location.pathname, board: drawn('board'), squads: drawn('squads-view'), cards: document.querySelectorAll('#board .card').length,
           kids: wrapKids, needs: drawn('needs-strip'), strip: drawn('sprint-strip') };
})()"""


def views_shown(h):
    return h.js(VIEWS_SHOWN_JS)


FAST_TIMERS_JS = r"""(() => {
  const st = window.setTimeout.bind(window), si = window.setInterval.bind(window);
  window.setTimeout = (f, ms, ...a) => st(f, ms > 200 ? ms / 15 : ms, ...a);
  window.setInterval = (f, ms, ...a) => si(f, ms > 200 ? ms / 15 : ms, ...a);
})();"""


class fast_timers:
    """While inside: every page the harness opens runs its timers over
    200 ms 15 times faster (the board's 2 s poll in about 0.13 s)."""

    def __init__(self, h):
        self.h = h

    def __enter__(self):
        self.ident = self.h.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=FAST_TIMERS_JS)["identifier"]
        return self

    def __exit__(self, *exc):
        self.h.cdp.call("Page.removeScriptToEvaluateOnNewDocument", identifier=self.ident)


# ---------------------------------------------------------------- roadmap

def sprint_order(conn, project=PLAN, status=None):
    from pmtool import db
    return [s["name"] for s in db.list_sprints(conn, project) if status is None or s["status"] == status]


def goal_id(conn, title, project=PLAN):
    from pmtool import roadmap as rm
    return [i for i in rm.view(conn, project)["items"] if i["title"] == title][0]["id"]


def goal_sel(conn, title, inner=""):
    return ('.rm-item[data-id="%d"] %s' % (goal_id(conn, title), inner)).strip()


PLANNED_JS = ("[...document.querySelectorAll('.rm-group[data-group=planned] .rm-item .rm-title')]"
              ".map(n => n.textContent)")


# ---------------------------------------------------------------- header

BRAND_JS = r"""(() => {
  const a = document.querySelector('header.top h1 a'), n = document.querySelector('header.top .brand-name');
  const shown = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none' &&
    getComputedStyle(e).visibility !== 'hidden' && e.getBoundingClientRect().width > 2;
  const clipBy = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p); if (/(hidden|clip|auto|scroll)/.test(s.overflowX)) {
        const r = e.getBoundingClientRect(), q = p.getBoundingClientRect();
        if (r.left < q.left - 0.5 || r.right > q.right + 0.5 || r.top < q.top - 0.5 || r.bottom > q.bottom + 0.5)
          return p.tagName.toLowerCase() + (p.id ? '#' + p.id : ''); } } return null; };
  const r = n && n.getBoundingClientRect();
  return { title: document.title, text: n ? n.textContent : null, shown: shown(n), link: shown(a),
           overflow: n ? n.scrollWidth > n.clientWidth + 1 : null, clippedBy: n && shown(n) ? clipBy(n) : null,
           rect: r ? [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] : null,
           vw: innerWidth, body: document.body.innerText.indexOf('ServicePM') >= 0 };
})()"""


# ---------------------------------------------------------------- docs

def git_ancestor(a, b):
    """Whether commit ``a`` is an ancestor of ``b`` (git merge-base)."""
    r = subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", a, b], capture_output=True,
                       timeout=30)
    return r.returncode == 0


def last_commit(path):
    return subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%H", "--", path], capture_output=True,
                          text=True, timeout=30).stdout.strip()


def png_size(path):
    data = pathlib.Path(path).read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


# ---------------------------------------------------------------- report

def table(data):
    rows = ["| Task | Width | Mode | Result | Evidence |", "|---|---|---|---|---|"]
    seen = set()
    for r in data.get("rows", []):
        k = (r["task"], r["width"], r["mode"], r["check"])
        if k in seen:
            continue
        seen.add(k)
        ev = r.get("evidence") or ""
        ev = ev.replace("|", "\\|").replace("\n", " ")
        if r.get("shot") and (SHOTS / r["shot"]).is_file():
            ev = (ev + "; " if ev else "") + "[%s](../shots/s19/%s)" % (r["shot"], r["shot"])
        rows.append("| `%s` | %s | %s | %s | %s: %s |" % (r["task"], r["width"], r["mode"],
                                                          "pass" if r["ok"] else "**fail**", r["check"], ev))
    return "\n".join(rows)


def summary(data):
    """One row per task x width x mode: checks passed of run, the checks'
    names, a failing check's evidence in full, the screenshots."""
    groups = {}
    for r in data.get("rows", []):
        g = groups.setdefault((r["task"], r["width"], r["mode"]), {"checks": [], "fails": [], "shots": []})
        if r["check"] in [c for c, _ in g["checks"]]:
            continue
        g["checks"].append((r["check"], r["ok"]))
        if not r["ok"]:
            g["fails"].append("%s: %s" % (r["check"], r.get("evidence") or ""))
        if r.get("shot"):
            g["shots"].append(r["shot"])
    order = {"390": 0, "1024": 1, "1440": 2, "-": 3}
    rows = ["| Task | Width | Mode | Result | Evidence |", "|---|---|---|---|---|"]
    for (task, w, m), g in sorted(groups.items(), key=lambda kv: (kv[0][0], order.get(kv[0][1], 9), kv[0][2])):
        n, ok = len(g["checks"]), sum(1 for _, o in g["checks"] if o)
        names = sorted({re.sub(r" \((keys|mouse)\)$", "", c) for c, _ in g["checks"]})
        ev = "%d/%d: %s" % (ok, n, "; ".join(names) if len(names) <= 8 else "; ".join(names[:8]) + "; +%d more" % (
            len(names) - 8))
        if g["fails"]:
            ev += ". **Failing:** " + " / ".join(f.replace("|", "\\|") for f in g["fails"][:2])
        kept = [s for s in g["shots"] if (SHOTS / s).is_file()]   # only the committed ones
        if kept:
            ev += ". " + ", ".join("[%s](../shots/s19/%s)" % (s, s.replace(" ", "%20")) for s in kept[:2])
        rows.append("| `%s` | %s | %s | %s | %s |" % (task, w, m, "pass" if ok == n else "**fail**", ev.replace("\n", " ")))
    return "\n".join(rows)


def main(argv):
    if argv[:1] == ["table"] and len(argv) == 2:
        print(table(json.loads(pathlib.Path(argv[1]).read_text())))
        return 0
    if argv[:1] == ["summary"] and len(argv) == 2:
        print(summary(json.loads(pathlib.Path(argv[1]).read_text())))
        return 0
    if argv[:1] == ["evidence"] and len(argv) == 4:
        # evidence RESULTS.json OUT.md MAIN: the report's appendix.
        out = pathlib.Path(argv[2])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("# QA Sprint 19, board: every check of the run\n\nGenerated by `python3 scripts/qa/"
                       "s19_board_lib.py evidence s19-results.json OUT.md MAIN` from the run on main %s; the "
                       "summary and findings are in [board.md](board.md).\n\n%s\n"
                       % (argv[3], table(json.loads(pathlib.Path(argv[1]).read_text()))))
        return 0
    if argv[:1] == ["probe"] and len(argv) >= 2:
        # Exec each FILE with ``h`` (the Harness), ``lib`` and ``json``.
        with Harness() as h:
            for f in argv[1:]:
                code = pathlib.Path(f).read_text()
                exec(compile(code, f, "exec"), {"h": h, "lib": sys.modules[__name__], "json": json,
                                                "time": time, "qa": qa, "s18": s18})
        return 0
    if argv[:1] == ["tests"]:
        rest = argv[1:]
        env = dict(os.environ, PM_BROWSER_TESTS="1", QA_PROGRESS="1")
        for k in ("CLAUDECODE", "PM_AGENT"):
            env.pop(k, None)
        if rest[:1] == ["--shots"]:
            where = pathlib.Path(rest[1]).expanduser().resolve()
            s18.s15.refuse_real(where)
            env["QA_SHOTS_DIR"] = str(where)
            rest = rest[2:]
        cmd = [sys.executable, "-m", "unittest"] + (rest or ["-v", "tests.qa.test_board_s19"])
        print("$ PM_BROWSER_TESTS=1 " + " ".join(cmd), flush=True)
        return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
