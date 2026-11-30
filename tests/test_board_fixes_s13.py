"""Board and count bugs QA found in Sprint 13 (board-fixes-s13), one
section per sub-task; see changes/board-fixes-s13.md. Static checks always
run; the Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one
sets its window size first."""
import json
import time
import unittest

from tests import board_files, width_bands
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read


# ------------------------- the Sprint pickers' list scrolls (wheel, keys)

def prepare_fleet(conn):
    """40 sprints in 6 milestones (and none), 8 of them closed: a list of
    about 50 rows, far past the list's 320 px."""
    from pmtool import db, milestones as ms
    for m in range(6):
        ms.add_milestone(conn, "demo", "Stage %d" % (m + 1), writer="user")
    for i in range(40):
        name = "Fleet %02d" % (i + 1)
        db.add_sprint(conn, "demo", name)
        if i < 36:
            ms.set_sprint_milestone(conn, "demo", name, "Stage %d" % (i % 6 + 1))
    with conn:
        conn.execute("UPDATE sprints SET status = 'closed' WHERE project = 'demo' AND name IN (%s)"
                     % ",".join("'Fleet %02d'" % i for i in range(1, 9)))


# The highlighted row, the list's scroll, and whether the row is inside
# the list's visible box.
ACTIVE = r"""((id) => { const i = document.getElementById(id), a = document.getElementById(i.getAttribute('aria-activedescendant'));
  const p = document.querySelector('.combo-pop:popover-open');
  if (!a || !p) return {row: null, top: p ? p.scrollTop : -1};
  const r = a.getBoundingClientRect(), b = p.getBoundingClientRect();
  return {row: a.querySelector('.combo-label').textContent, top: p.scrollTop, h: Math.round(b.height),
          inView: r.top >= b.top - 1 && r.bottom <= b.bottom + 1,
          last: a === [...p.querySelectorAll('[role=option]')].pop(),
          first: a === p.querySelector('[role=option]')}; })"""

KEYCODES = {"ArrowDown": 40, "ArrowUp": 38, "PageDown": 34, "PageUp": 33, "Home": 36, "End": 35}


class TestPickerScrollStatic(unittest.TestCase):
    def test_wiring(self):
        js = read("combobox.js")
        # A scroll inside the list doesn't re-place (and reset) it.
        self.assertIn("if (open && !ownScroll(e, pop)) place();", js)
        self.assertIn("pop.scrollTop = top;\n    pop.style.top", js)
        self.assertIn("PageUp: -8, PageDown: 8", read("combo-scroll.js"))
        self.assertLessEqual(len(js.splitlines()), 400)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPickerScrollsInChrome(unittest.TestCase):
    """With 40 sprints the lower rows were out of reach: any scroll inside
    the list fired the window's scroll listener, which re-placed the list
    and reset its scroll to the top. The highlight now stays in view and
    the wheel and a touch drag scroll the list, in all three pickers."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=prepare_fleet)

    def press(self, k):
        vk = KEYCODES[k]
        for t in ("keyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=t, key=k, code=k, windowsVirtualKeyCode=vk)
        time.sleep(0.05)
        return self.b.js(ACTIVE + "(%s)" % json.dumps(self.combo))

    def load(self, w, h, touch):
        b = self.b
        b.size(w, h, touch=touch)
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint').options.length > 30")
        b.js("import('/closed.js').then(m => m.setShowClosed(true)), 1")
        b.wait("[...document.getElementById('sprint').options].some(o => o.value === 's:Fleet 01')")
        time.sleep(0.5)  # milestones load

    def open(self, where, phone):
        b = self.b
        b.js("document.querySelectorAll('dialog[open]').forEach(d => d.close()), 1")
        panel = phone and b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')") == "true"
        if panel != (phone and where == "header"):  # the Filters panel holds the header's picker
            b.js("document.getElementById('filters-toggle').click(), 1")
            time.sleep(0.3)
        if where == "header":
            self.combo = "sprint-combo"
        elif where == "sheet":
            self.combo = "detail-sprint-combo"
            b.js("document.querySelector('.card-title').click(), 1")
        else:
            self.combo = "create-sprint-combo"
            b.js("document.querySelector('.lane-add').click(), 1")
        c = json.dumps(self.combo)
        b.wait("!!document.getElementById(%s) && !!document.getElementById(%s).offsetParent" % (c, c))
        time.sleep(0.4)  # a dialog's opening transition
        b.js("document.getElementById(%s).scrollIntoView({block: 'center'}), 1" % c)
        time.sleep(0.2)
        b.click(*b.center("#" + self.combo))
        b.wait("document.getElementById(%s).getAttribute('aria-expanded') === 'true'" % c)
        time.sleep(0.2)

    def check(self, where, w, h, touch):
        b = self.b
        self.open(where, w < 641)
        probs = []
        st = self.press("Home")
        for i in range(30):
            st = self.press("ArrowDown")
            if not st["inView"]:
                probs.append(("down", i, st))
        if st["top"] <= 0:
            probs.append(("no scroll after 30 downs", st))
        st = self.press("End")
        if not (st["inView"] and st["last"]):
            probs.append(("End", st))
        for k in ("PageUp", "PageUp", "PageDown"):
            st = self.press(k)
            if not st["inView"]:
                probs.append((k, st))
        st = self.press("Home")
        if not (st["inView"] and st["first"] and st["top"] == 0):
            probs.append(("Home", st))
        # The wheel (a mouse) or a drag (touch) over the list.
        x, y = b.center(".combo-pop:popover-open")
        if touch:
            pts = [y + 100 - k * 20 for k in range(11)]
            b.cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": pts[0]}])
            for p in pts[1:]:
                b.cdp.call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x, "y": p}])
            b.cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        else:
            b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            b.cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=0, deltaY=300)
        time.sleep(0.5)
        moved = b.js("document.querySelector('.combo-pop:popover-open').scrollTop")
        if moved <= 0:
            probs.append(("wheel/drag did not scroll", moved))
        # Typing filters; the first match is highlighted and in view.
        b.cdp.call("Input.insertText", text="Fleet 3")
        time.sleep(0.3)
        st = b.js(ACTIVE + "(%s)" % json.dumps(self.combo))
        if not (st["inView"] and st["row"] == "Fleet 31"):  # the first in Stage 1
            probs.append(("typed", st))
        for i in range(12):
            st = self.press("ArrowDown")
            if not st["inView"]:
                probs.append(("typed down", i, st))
        b.shot("picker-scroll-%s-%d%s" % (where, w, "-touch" if touch else ""))
        b.key("Escape")
        b.key("Escape")
        return probs

    def test_every_picker(self):
        for w, h, touch in ((1440, 900, False), (390, 844, True)):
            self.load(w, h, touch)
            for where in ("header", "sheet", "create"):
                with self.subTest(width=w, picker=where):
                    self.assertEqual(self.check(where, w, h, touch), [])
        self.b.js("document.querySelectorAll('dialog[open]').forEach(d => d.close()), 1")
        self.b.js("import('/closed.js').then(m => m.setShowClosed(false)), 1")

    def test_bulk_sprint_menu(self):
        """The bulk bar's grouped Sprint… menu (a menu, focus on its items)
        with the same 40 sprints: the checked item it opens on, the arrows
        to the last item and the wheel or a drag all keep within reach."""
        b = self.b
        focus = ("(() => { const m = document.getElementById('bulk-menu'), a = document.activeElement;"
                 " const r = a.getBoundingClientRect(), k = m.getBoundingClientRect();"
                 " return {item: a.textContent.replace('✓', ''), inView: m.contains(a) && r.top >= k.top - 1 && r.bottom <= k.bottom + 1,"
                 " top: m.scrollTop, scrolls: m.scrollHeight > m.clientHeight + 1}; })()")
        for w, h, touch in ((1440, 900, False), (390, 844, True)):
            with self.subTest(width=w):
                self.load(w, h, touch)
                b.js("import('/bulk-edit.js').then(m => m.selectLane([...document.querySelectorAll('.lane')]"
                     ".find(l => l.querySelector('.card')))), 1")
                b.wait("!!document.querySelector('.bulk-bar:not([hidden])')")
                b.js("[...document.querySelectorAll('.bulk-bar button')].find(x => x.textContent === 'Sprint…').click(), 1")
                b.wait("!document.getElementById('bulk-menu').hidden")
                time.sleep(0.3)
                st = b.js(focus)
                self.assertTrue(st["scrolls"], st)
                self.assertTrue(st["inView"], ("opened on", st))
                for k in ("Home", "End"):
                    vk = KEYCODES[k]
                    for t in ("keyDown", "keyUp"):
                        b.cdp.call("Input.dispatchKeyEvent", type=t, key=k, code=k, windowsVirtualKeyCode=vk)
                    time.sleep(0.1)
                    self.assertTrue(b.js(focus)["inView"], (k, b.js(focus)))
                b.js("document.getElementById('bulk-menu').scrollTop = 0, 1")
                x, y = b.center("#bulk-menu")
                if touch:
                    b.cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y + 100}])
                    for k in range(1, 11):
                        b.cdp.call("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x, "y": y + 100 - k * 20}])
                    b.cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
                else:
                    b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
                    b.cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=0, deltaY=300)
                time.sleep(0.5)
                self.assertGreater(b.js("document.getElementById('bulk-menu').scrollTop"), 0)
                b.shot("bulk-sprint-menu-scroll-%d" % w)
                b.key("Escape")
                b.js("import('/bulk-edit.js').then(m => m.clearSelection && m.clearSelection()), 1")



# ------------- a plugin's header link: never in a phone's row (Filters row)

from tests.test_board_leftovers_4 import BIG_COUNTS  # noqa: E402
from tests.test_board_leftovers_6 import REFIT, TestHelloPageInChrome  # noqa: E402

# Header items past the screen's right edge, the page's width against the
# screen's, and whether a plugin link shows in the row.
PAST = r"""(() => { const vw = Math.min(visualViewport.width, document.documentElement.clientWidth);
  const past = [...document.querySelectorAll('header.top .bar > *, header.top .bar > * > *')]
    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.right > vw + 0.5 && !n.closest('[hidden]'); })
    .map(n => (n.id || n.className) + ' ' + Math.round(n.getBoundingClientRect().right));
  const a = document.querySelector('header.top a.plugin-nav[data-plugin=hello]');
  return {past: past, wide: document.documentElement.scrollWidth > vw + 1, link: !!(a && a.offsetParent)}; })()"""


def prepare_solo(conn):
    """A project with no Triage items (no Triage icon in the row, so Needs
    you keeps its word) and a task in review: QA's case."""
    from pmtool import db
    db.upsert_project(conn, "solo")
    db.add_sprint(conn, "solo", "One")
    db.start_sprint(conn, "solo", "One")
    db.add_task(conn, "solo", "t1", "A task", sprint="One")
    db.update_task(conn, "solo", "t1", status="review")


class TestPluginLinkPhoneStatic(unittest.TestCase):
    def test_wiring(self):
        pp = read("plugin-pages.js")
        self.assertIn('var row = el("a", "plugin-nav-row");', pp)
        # The fit moved to nav-room.js (header-and-shortcut-help-leftovers).
        room = read("nav-room.js")
        self.assertIn("if (matches(PHONE_QUERY)) {", room)
        self.assertIn("scrollWidth > screenWidth()", room)
        self.assertNotIn("scrollWidth > window.innerWidth", room)
        css = read("css/640-plugin-nav-phone.css")
        self.assertIn("header.top .views a.plugin-nav { display: none; }", css)
        self.assertIn(".plugin-nav-row", read("filters-order.js"))
        self.assertIn("/css/640-plugin-nav-phone.css", board_files.board_assets.stylesheets())
        # Below 390 px Needs you is its icon and count (the row overflowed
        # 320-389 px without any plugin link).
        narrow = read("css/641-phone-header-narrow.css")
        self.assertIn("@media (max-width: 389px)", narrow)
        self.assertIn("header.top .bar #needs { font-size: 0;", narrow)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPluginLinkPhoneInChrome(unittest.TestCase):
    """At 390 px, in a project without Triage items, the Hello link and the
    Needs you word together made the row 415 px wide (the phone's browser
    grows innerWidth with the row, so fit() saw no overflow). On a phone
    the link is never in the row now; it is a row of the Filters panel."""

    @classmethod
    def setUpClass(cls):
        TestHelloPageInChrome.setUpClass.__func__(cls)
        from pmtool import db
        conn = db.connect(cls.b.db_path)
        try:
            prepare_solo(conn)
        finally:
            conn.close()

    def load(self, w, path, project, touch, mobile=False, scheme="light"):
        b = self.b
        b.size(w, 844, touch=touch)
        if mobile:  # a phone's browser: the layout viewport can grow with the page
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844, deviceScaleFactor=3, mobile=True)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        b.open(path + ("&" if "?" in path else "?") + "project=" + project)
        b.wait("!!document.querySelector('header.top a.plugin-nav[data-plugin=hello]')", 10)
        time.sleep(0.6)  # Needs you and the counts arrive

    def resize(self, w, mobile=False):
        """The loaded page at another width of the same JavaScript band
        (tests/width_bands.py): the same metrics load() sets, then the
        resize's frames."""
        self.b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844,
                        deviceScaleFactor=3 if mobile else 1, mobile=mobile)
        width_bands.settle(self.b, w)

    WIDTHS = (320, 360, 390, 414, 480, 560, 600, 640)

    def test_never_in_a_phones_row(self):
        # Each page is loaded once per JavaScript band of these widths (all
        # of them are phone widths: once) and resized through the rest;
        # 18 loads instead of 144. As before, each width is measured with
        # the page's own counts first; then, on demo, with the widest
        # counts and a refit (the resize's own refit, then REFIT as before),
        # in a second pass so the first never sees them.
        b = self.b
        bad = {}
        bands = []
        for w, fresh in width_bands.steps(self.WIDTHS):
            if fresh:
                bands.append([])
            bands[-1].append(w)
        for project in ("solo", "demo"):
            for touch, mobile in ((False, False), (True, False), (True, True)):
                for path in ("/", "/hello", "/squads"):
                    for widths in bands:
                        for i, w in enumerate(widths):
                            if i == 0:
                                self.load(w, path, project, touch, mobile)
                            else:
                                self.resize(w, mobile)
                            g = b.js(PAST)
                            if g["past"] or g["wide"] or g["link"]:
                                bad[(project, touch, mobile, w, path)] = g
                            if (project, w, path, mobile) == ("solo", 390, "/", True):
                                b.shot("phone-header-solo-390")
                        if project != "demo":
                            continue
                        for w in widths:  # the widest counts too
                            self.resize(w, mobile)
                            b.js(BIG_COUNTS)
                            b.js(REFIT)
                            g = b.js(PAST)
                            if g["past"] or g["wide"] or g["link"]:
                                bad[(project, touch, mobile, w, path)] = g
        b.size(1440, 900)
        self.assertEqual(bad, {})

    def test_a_row_of_the_filters_panel(self):
        b = self.b
        for scheme in ("light", "dark"):
            self.load(390, "/", "solo", True, True, scheme)
            row = "document.querySelector('header.top .plugin-nav-row[data-plugin=hello]')"
            self.assertFalse(b.js("!!%s.offsetParent" % row))
            b.js("document.getElementById('filters-toggle').click(), 1")
            b.wait("!!%s.offsetParent" % row)
            time.sleep(0.3)
            got = b.js("(() => { const r = %s, s = document.getElementById('settings-open'), i = document.getElementById('insights-open');"
                       " const b = r.getBoundingClientRect();"
                       " return {text: r.textContent, h: b.height, w: Math.round(b.width), bar: Math.round(r.parentNode.getBoundingClientRect().width),"
                       " afterInsights: !!(i.compareDocumentPosition(r) & 4), beforeSettings: !!(r.compareDocumentPosition(s) & 4),"
                       " wide: document.documentElement.scrollWidth > innerWidth}; })()" % row)
            self.assertEqual(got["text"], "Hello")
            self.assertGreaterEqual(got["h"], 44)
            self.assertTrue(got["afterInsights"] and got["beforeSettings"], got)
            self.assertFalse(got["wide"])
            b.shot("phone-filters-hello-row-390-" + scheme)
            b.click(*b.center("header.top .plugin-nav-row[data-plugin=hello]"))
            b.wait("location.pathname === '/hello'")
            b.wait("!!document.querySelector('.plugin-page[data-plugin=\"hello\"]:not([hidden])')", 10)
            self.assertFalse(b.js(PAST)["link"])
            if b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')") != "true":
                b.js("document.getElementById('filters-toggle').click(), 1")
                time.sleep(0.3)
            self.assertEqual(b.js("%s.getAttribute('aria-current')" % row), "page")
            b.js("document.getElementById('filters-toggle').click(), 1")
        # Wider, the row is never shown.
        self.load(700, "/", "solo", True)
        b.js("document.getElementById('filters-toggle').click(), 1")
        time.sleep(0.3)
        self.assertFalse(b.js("!!document.querySelector('header.top .plugin-nav-row[data-plugin=hello]').offsetParent"))
        b.size(1440, 900)


# ---------------- group names: from the text, not the CSS-uppercased heading

class TestGroupNameStatic(unittest.TestCase):
    def test_aria_label_always(self):
        js = read("combobox.js")
        self.assertIn('holder.setAttribute("aria-label", r.groupLabel || g);', js)
        self.assertNotIn('holder.setAttribute("aria-labelledby"', js)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGroupNamesInChrome(unittest.TestCase):
    """The "No milestone" group (and the Active/Planned/Closed groups of a
    project without milestones) was named by its heading, which CSS
    upper-cases: Chrome's name was "NO MILESTONE"."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=prepare_fleet)

    def names(self):
        b = self.b
        b.click(*b.center("#sprint-combo"))
        b.wait("document.getElementById('sprint-combo').getAttribute('aria-expanded') === 'true'")
        time.sleep(0.2)
        nodes = b.cdp.call("Accessibility.getFullAXTree")["nodes"]
        b.key("Escape")
        role = lambda n: (n.get("role") or {}).get("value")
        parent = {n["nodeId"]: n.get("parentId") for n in nodes}
        box = [n["nodeId"] for n in nodes if role(n) == "listbox"
               and (n.get("name") or {}).get("value") == "Sprint"]

        def inside(i):
            while i is not None:
                if i in box:
                    return True
                i = parent.get(i)
            return False
        return [(n.get("name") or {}).get("value") for n in nodes
                if role(n) == "group" and not n.get("ignored") and inside(n["nodeId"])]

    def test_names(self):
        from pmtool import db, milestones as ms
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint').options.length > 30")
        time.sleep(0.5)
        got = self.names()
        self.assertEqual(got, ["Milestone Stage %d" % i for i in range(1, 7)] + ["No milestone"])
        conn = db.connect(b.db_path)
        try:
            for i in range(6):
                ms.remove_milestone(conn, "demo", "Stage %d" % (i + 1))
        finally:
            conn.close()
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint').options.length > 30")
        time.sleep(0.5)
        self.assertEqual(self.names(), ["Active", "Planned"])


if __name__ == "__main__":
    unittest.main()
