"""Sprint 13 board QA (qa-s13-board): the seed and helpers shared by
tests/qa/test_board_s13.py and the probes.

``seed_s13`` = Sprint 12's pages seed (``s12_pages_lib.seed_s12``: the demo
project with four milestones, the example plugin ``hello``) plus:

- ``fleet``: 6 milestones and 40 sprints for the grouped Sprint pickers.
  Milestones in order: "Alpha launch" (8 sprints: 3 closed, the active one,
  4 planned), "Shipped" (closed, at position 2, 4 closed sprints), "Beta" +
  a long name (6 planned, two with long names), "Empty milestone" (none),
  "Gamma" (5 planned), "Delta" (6: 2 closed, 4 planned); 11 sprints in no
  milestone (3 closed, 8 planned, one long name). Sprints are added in an
  interleaved order, so the milestone groups are not the position order.
- ``dups``: the milestone "Dup milestone" with sprints D1, D2 (closed) and
  D3 (active), each holding duplicates: a done duplicate, a duplicate
  reopened (moved back out of done) and a duplicate of a task still open.

Everything lives in the harness's temp dir; the real DB, PM_HOME and the
board on 8765 are never opened.
"""

import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as s12  # noqa: E402

FLEET = "fleet"
DUPS = "dups"
LONG_MS = "Beta: the milestone with a rather long name that runs past the box"
FLEET_MS = ("Alpha launch", "Shipped", LONG_MS, "Empty milestone", "Gamma", "Delta")
LONG_SPRINTS = ("Beta 3 - a sprint whose name is long enough to need an ellipsis in the list",
                "Beta 6 with a long name, too: pickers must not scroll sideways",
                "Loose 9 - a sprint in no milestone with a long, long name")


def fleet_plan():
    """[(sprint, milestone or None, status)] in position order (interleaved)."""
    groups = {
        "Alpha launch": ["Alpha %d" % i for i in range(1, 9)],
        "Shipped": ["Shipped %d" % i for i in range(1, 5)],
        LONG_MS: ["Beta 1", "Beta 2", LONG_SPRINTS[0], "Beta 4", "Beta 5", LONG_SPRINTS[1]],
        "Gamma": ["Gamma %d" % i for i in range(1, 6)],
        "Delta": ["Delta %d" % i for i in range(1, 7)],
        None: ["Loose %d" % i for i in range(1, 9)] + [LONG_SPRINTS[2], "Loose 10", "Loose 11"],
    }
    status = {}
    for n in ("Alpha 1", "Alpha 2", "Alpha 3", "Shipped 1", "Shipped 2", "Shipped 3", "Shipped 4",
              "Delta 1", "Delta 2", "Loose 1", "Loose 2", "Loose 3"):
        status[n] = "closed"
    status["Alpha 4"] = "active"
    # Round robin over the groups: positions mix the milestones.
    order, keys = [], list(groups)
    while any(groups[k] for k in keys):
        for k in keys:
            if groups[k]:
                order.append((groups[k].pop(0), k))
    # Closed sprints first in position (they were the earlier ones), then
    # the active one, then planned: as a real project grows.
    rank = {"closed": 0, "active": 1}
    order.sort(key=lambda x: rank.get(status.get(x[0], "planned"), 2))
    return [(name, ms, status.get(name, "planned")) for name, ms in order]


def seed_fleet(conn):
    from pmtool import db, milestones
    db.upsert_project(conn, FLEET, goal="Many sprints and milestones for the pickers")
    for m in FLEET_MS:
        milestones.add_milestone(conn, FLEET, m, goal="")
    plan = fleet_plan()
    for name, ms, _ in plan:
        db.add_sprint(conn, FLEET, name, goal="")
        if ms:
            milestones.set_sprint_milestone(conn, FLEET, name, ms)
    for name, ms, st in plan:
        if st == "closed":
            slug = closed_task(name)
            db.add_task(conn, FLEET, slug, "Done in " + name, sprint=name)
            db.update_task(conn, FLEET, slug, status="done")
            db.start_sprint(conn, FLEET, name)
            db.close_sprint(conn, FLEET, name, carry_to="")
    db.start_sprint(conn, FLEET, "Alpha 4")
    for i, st in enumerate(("backlog", "in_progress", "review", "done", "backlog")):
        db.add_task(conn, FLEET, "f-task-%d" % i, "Fleet task %d" % i, sprint="Alpha 4")
        if st != "backlog":
            db.update_task(conn, FLEET, "f-task-%d" % i, status=st)
    milestones.close_milestone(conn, FLEET, "Shipped")
    return plan


def closed_task(sprint):
    """The done task the seed puts in closed sprint ``sprint``."""
    return "f-done-" + "-".join(sprint.lower().split())


def seed_dups(conn):
    from pmtool import db, milestones, relations
    P = DUPS
    db.upsert_project(conn, P, goal="Duplicates in every counter")
    milestones.add_milestone(conn, P, "Dup milestone", goal="")
    for s in ("D1", "D2", "D3", "D4"):
        db.add_sprint(conn, P, s, goal="")
        milestones.set_sprint_milestone(conn, P, s, "Dup milestone")

    def add(slug, sprint, status="backlog", priority="P1"):
        db.add_task(conn, P, slug, "Task " + slug, sprint=sprint, priority=priority)
        if status != "backlog":
            db.update_task(conn, P, slug, status=status)

    def dup(slug, of):
        relations.relate(conn, P, slug, "duplicate", of)

    # D1: 2 done, a done duplicate, a reopened duplicate (carried to D2).
    db.start_sprint(conn, P, "D1")
    add("a1", "D1", "in_progress")
    add("a2", "D1")
    add("a3", "D1", "in_progress")
    add("a4", "D1")
    db.update_task(conn, P, "a1", status="done")
    dup("a2", "a1")
    db.update_task(conn, P, "a3", status="done")
    dup("a4", "a1")
    db.update_task(conn, P, "a4", status="backlog")  # reopened duplicate
    db.close_sprint(conn, P, "D1", carry_to="D2")
    # D2: 1 done, a done duplicate of an open task (carried), 1 open.
    db.start_sprint(conn, P, "D2")
    add("b1", "D2", "in_progress")
    db.update_task(conn, P, "b1", status="done")
    add("b2", "D2", "in_progress")
    add("b3", "D2")
    dup("b3", "b2")           # a duplicate of a task still open
    db.update_task(conn, P, "a4", status="done")  # the carried duplicate done again
    db.close_sprint(conn, P, "D2", carry_to="D3")
    # D3 (active): every kind at once.
    db.start_sprint(conn, P, "D3")
    add("c1", "D3", "in_progress")
    db.update_task(conn, P, "c1", status="done")
    add("c2", "D3")
    dup("c2", "c1")           # done duplicate
    add("c3", "D3")
    dup("c3", "c1")
    db.update_task(conn, P, "c3", status="in_progress")  # reopened duplicate
    add("c4", "D3", "review")
    add("c5", "D3")
    dup("c5", "c4")           # duplicate of an open task (done)
    add("c6", "D3")
    dup("c6", "c4")
    db.update_task(conn, P, "c6", status="backlog")      # reopened, of an open task
    add("c7", "D3", "in_progress")
    conn.commit()


def seed_s13(conn, tmp, repo):
    f = s12.seed_s12(conn, tmp, repo)
    f["fleet"] = seed_fleet(conn)
    seed_dups(conn)
    conn.commit()
    return f


def harness(out, **kw):
    """A pages Harness on ``seed_s13`` with the fake assistant."""
    return qa.Harness(out=out, extra_seed=seed_s13, fake_assistant=True, **kw)


# ---------------------------------------------------------------- pickers

# The open list as drawn: pinned rows, and each group with its heading, its
# accessible name and its rows; plus the list's scroll and the box.
TREE_JS = r"""((id) => { const i = document.getElementById(id); const pop = document.getElementById(i.getAttribute('aria-controls'));
  const row = o => ({id: o.id, label: (o.querySelector('.combo-label') || o).textContent.trim(),
    detail: (o.querySelector('.combo-detail') || {}).textContent || '',
    status: (o.querySelector('.combo-status') || {}).textContent || '', text: o.textContent.trim(),
    disabled: o.getAttribute('aria-disabled') === 'true', selected: o.getAttribute('aria-selected') === 'true'});
  const tree = [...pop.querySelectorAll('.combo-list > *')].map(n => n.classList.contains('combo-group') ?
    {group: n.querySelector('.combo-head').textContent.trim(),
     aria: n.getAttribute('aria-label') || (document.getElementById(n.getAttribute('aria-labelledby')) || {}).textContent || '',
     rows: [...n.querySelectorAll('[role=option]')].map(row)} : Object.assign({pinned: true}, row(n)));
  const p = pop.closest('.combo-pop') || pop, r = p.getBoundingClientRect(), b = i.getBoundingClientRect();
  const empty = p.querySelector('.combo-empty');
  return {tree: tree, open: i.getAttribute('aria-expanded') === 'true', active: i.getAttribute('aria-activedescendant'),
          value: i.value, pop: [r.left, r.top, r.right, r.bottom], vw: innerWidth, vh: innerHeight,
          scroll: [p.scrollTop, p.scrollHeight, p.clientHeight], hscroll: p.scrollWidth - p.clientWidth,
          empty: empty && !empty.hidden ? empty.textContent : null, box: [b.left, b.top, b.right, b.bottom]}; })"""


def picker(h, combo):
    return h.js(TREE_JS + "(%s)" % json.dumps(combo))


def flat(state):
    """The rows in order: (group or None, row)."""
    out = []
    for n in state["tree"]:
        if n.get("pinned"):
            out.append((None, n))
        else:
            out.extend((n["group"], r) for r in n["rows"])
    return out


def expected_groups(cli, listed):
    """From `pm sprint list --json` and the sprint names a picker lists:
    the headings in order and each sprint's heading."""
    ms_of = {s["name"]: s["milestone"] for s in cli["sprints"]}
    closed = {m["name"] for m in cli["milestones"] if m["status"] == "closed"}
    head = lambda m: (m + (" (closed)" if m in closed else "")) if m else "No milestone"  # noqa: E731
    used = {ms_of[n] for n in listed}
    order = [head(m["name"]) for m in cli["milestones"] if m["name"] in used]
    if None in used:
        order.append("No milestone")
    if not any(ms_of[n] for n in listed):
        return None, {}
    return order, {n: head(ms_of[n]) for n in listed}


def open_combo(h, combo, tap=True):
    """Open a Sprint combobox by a click (a tap on a phone) or, with
    ``tap=False``, by focusing it (as Tab does)."""
    h.js("document.getElementById(%s).scrollIntoView({block: 'center'})" % json.dumps(combo))
    expr = "document.getElementById(%s).getAttribute('aria-expanded') === 'true'" % json.dumps(combo)
    if not tap:
        h.js("document.getElementById(%s).focus()" % json.dumps(combo))
        h.wait(expr, what=combo + " open")
        time.sleep(0.3)
        return picker(h, combo)
    h.click("#" + combo)
    try:
        h.wait(expr, timeout=3, what=combo + " open")
    except qa.QAError:
        # A tap on a page wider than the phone's screen lands off target
        # (qa-bug-phone-header-overflows-with-plugin-link): focus opens it.
        h.notes.append(("tap did not open, focused instead", combo))
        if h.js("!!document.getElementById(%s).closest('dialog:not([open])')" % json.dumps(combo)):
            raise
        h.js("document.getElementById(%s).focus()" % json.dumps(combo))
        h.wait(expr, what=combo + " open")
    time.sleep(0.3)
    return picker(h, combo)


def open_task(h, project, slug):
    """Open a task's sheet in another project than the harness's demo
    (Harness.open_task builds demo's card ids)."""
    sel = 'article.card[data-id="%s--%s"] .card-title' % (project, slug)
    h.wait("!!document.querySelector(%s)" % json.dumps(sel), what="card " + slug)
    h.js("document.querySelector(%s).click()" % json.dumps(sel))
    h.wait("document.getElementById('detail').open && (document.getElementById('detail-id').textContent || '')"
           ".includes(%s)" % json.dumps(slug), what="detail " + slug)
    time.sleep(0.4)


def press(h, key):
    """A key the harness's KEYS table lacks (Home, End, PageDown...)."""
    vk = {"Home": 36, "End": 35, "PageDown": 34, "PageUp": 33}[key]
    base = {"key": key, "code": key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
    h.cdp.call("Input.dispatchKeyEvent", type="rawKeyDown", **base)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)
    time.sleep(0.12)


def set_sprint(h, value):
    """The board's hidden Sprint select (sprint-picker.js keeps it)."""
    h.js("(() => { const s = document.getElementById('sprint'); s.value = %s;"
         " s.dispatchEvent(new Event('change', {bubbles: true})); })()" % json.dumps(value))
    time.sleep(0.4)


# Text contrast inside ROOTS like s12_pages_lib.contrast, but the combobox
# headings (aria-hidden: the group's name is on the group) are checked too.
CONTRAST_ALL_JS = s12.CONTRAST_JS.replace("[aria-hidden=true], ", "")


def contrast_all(h, roots):
    return h.js(CONTRAST_ALL_JS + "(%s)" % json.dumps(list(roots)))


def ax_listbox(h, list_id):
    """The AX nodes under the listbox ``list_id``: [(role, name, ignored)]
    in tree order, from Accessibility.getFullAXTree."""
    nodes = h.ax_nodes()
    by = {n["nodeId"]: n for n in nodes}
    root = None
    for n in nodes:
        if (n.get("role") or {}).get("value") == "listbox" and n.get("backendDOMNodeId"):
            d = h.describe_backend(n["backendDOMNodeId"])
            if ("#" + list_id) in d:
                root = n
                break
    if root is None:
        return None
    out = []

    def walk(n, depth):
        for cid in n.get("childIds", []):
            c = by.get(cid)
            if not c:
                continue
            role = (c.get("role") or {}).get("value")
            name = ((c.get("name") or {}).get("value") or "").strip()
            if not c.get("ignored") and role not in ("StaticText", "InlineTextBox", "generic", "none"):
                out.append((depth, role, name))
            walk(c, depth + 1)
    walk(root, 0)
    return out


# ---------------------------------------------------------------- phone

# What is on screen in the header and the page body (the direct children of
# header.top and .wrap that show, and #board's lanes), for comparing a board
# reached after a page with a freshly loaded one.
SCREEN_JS = r"""(() => {
  const shown = n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(n).visibility !== 'hidden' && !n.closest('[hidden]'); };
  const sig = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (n.classList.length ? '.' + [...n.classList].filter(c => !/^(is-|has-|open|compact|filters-open)/.test(c)).sort().join('.') : '');
  const kids = sel => { const p = document.querySelector(sel); return p ? [...p.children].filter(shown).map(sig) : null; };
  const board = document.getElementById('board'), bar = document.getElementById('lane-bar');
  const lanes = board ? [...board.querySelectorAll(':scope > .lane')] : [];
  const br = board ? board.getBoundingClientRect() : null;
  const inView = lanes.filter(l => { const r = l.getBoundingClientRect(); return r.right > br.left + 4 && r.left < br.right - 4; }).map(l => l.dataset.status);
  return {path: location.pathname, cls: document.documentElement.className, title: document.title,
          header: kids('header.top'), wrap: kids('.wrap'), main: kids('.wrap > main') || kids('main'),
          bar: bar ? {hidden: bar.hidden, shown: shown(bar), tabs: [...bar.querySelectorAll('.lane-tab')].filter(shown).length,
                      current: (bar.querySelector('[aria-current=true]') || {dataset: {}}).dataset.status || null} : null,
          board: board ? {shown: shown(board), scrollLeft: Math.round(board.scrollLeft), scrollWidth: board.scrollWidth,
                          width: board.clientWidth, lane: board.dataset.phoneLane || null, inView: inView, lanes: lanes.length} : null,
          overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth};
})()"""


def screen(h):
    return h.js(SCREEN_JS)


def tap_lane(h, status):
    """Tap a lane tab; returns the screen after the scroll."""
    h.click('#lane-bar .lane-tab[data-status="%s"]' % status)
    time.sleep(1.1)  # the smooth scroll and scrollend
    return screen(h)


def main(argv):
    """python3 scripts/qa/s13_board_lib.py OUTDIR py:FILE [py:FILE...]:
    exec each FILE with ``h`` (the Harness on seed_s13), ``qa``, ``lib``
    (this module) and ``json``."""
    if len(argv) < 2:
        print(main.__doc__)
        return 2
    out = pathlib.Path(argv[0]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with harness(out) as h:
        h.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=s12.WRITES_JS)
        for what in argv[1:]:
            kind, _, rest = what.partition(":")
            if kind != "py":
                print("unknown:", what)
                continue
            code = pathlib.Path(rest).read_text()
            exec(compile(code, rest, "exec"), {"h": h, "qa": qa, "lib": sys.modules[__name__],
                                               "json": json, "time": time})
        print("errors:", h.errors())
        for n in h.notes:
            print("note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
