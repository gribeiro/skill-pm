"""QA of Sprint 14 on the board (qa-s14-board), in headless Chrome.

- SimpleViewWidths: simple-view-mode at 390, 768, 1024, 1440 and 1920 px,
  light and dark: what cards and the page keep, nothing past the screen's
  edge, reload (no flash of the full board), and exit restoring the board
  exactly, with the example plugins enabled (the hello link and page, the
  QA plugin's card field, strip panel, main panel and header button).
- SimpleViewEntryPoints / SimpleViewA11y: the button (click, Enter, Space),
  M (not while typing), the command menu, Settings > Board, the shortcuts
  help; the button's accessible name, pressed state, key shortcut, size,
  focus ring; hidden parts out of the Tab order; focus on a control Simple
  view hides goes to the button.
- SimpleViewDisplay: every Display option set before entering (each card
  field, density, layout, each grouping, each order and direction) and
  changed during Simple view (the popover and the command menu); saved
  views and filters (priority, owner, label, search) before and during.
- SimpleViewPlugins: the plugins enabled and disabled, the /hello page.
- SimpleViewBugs: what this QA found (expectedFailure, each names its slug).
- RequestPlannerCard: request-planner-mode's request card (Requests panel,
  Ask box, Inbox's Open sprint) with the planned sprint and its tasks.
- PickerScroll / PhoneHeader / PickerGroupNames: re-tests of
  qa-bug-sprint-picker-list-wont-scroll (wheel, ArrowDown, touch, every
  picker), qa-bug-phone-header-overflows-with-plugin-link and
  qa-bug-no-milestone-group-name-uppercase.
- Leftovers: leftovers-board-fixes-s12 items (1)-(4) and the board items
  of leftovers-s14 (the board's Delete sprint, the Inbox's Open sprint).

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB and
PM_HOME, on its own port 8937 (scripts/qa/s14_board_lib.py: Sprint 13's
board seed plus the QA plugin qa-panels). The request assistant is
tests/fake_assistant.py; no model is called. Skips without Chrome. Never
touches the real DB or the live board on port 8765.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p test_board_s14.py

Screenshots go to <tmp>/pm-qa-s14-board/tests (kept after the run); the
committed ones are in docs/qa/sprint-14/shots/.
Report: docs/qa/sprint-14/board.md.
"""

import json
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as s12  # noqa: E402
import s13_board_lib as s13  # noqa: E402
import s14_board_lib as lib  # noqa: E402

bs = qa.bs
H = None
P = lib.P
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s14-board" / "tests"
GOAL_SPRINT = "Offline mode"
GOAL_TASKS = (("offline-cache", "Cache the board's data"), ("offline-queue", "Queue edits made offline"))

# Records, at the first card's insertion, whether Simple view was already on
# (no flash of the full board on a reload).
FIRST_CARD_JS = r"""
(function () {
  window.__qaFirstCard = null;
  new MutationObserver(function (m, o) {
    if (document.querySelector('#board .card')) {
      window.__qaFirstCard = {simple: document.documentElement.hasAttribute('data-simple')};
      o.disconnect();
    }
  }).observe(document, {subtree: true, childList: true});
})();
"""


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = lib.harness(SHOTS)
    H.__enter__()
    H.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=s12.WRITES_JS)
    H.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=FIRST_CARD_JS)
    H.goal_rid = lib.plan_goal(H, GOAL_SPRINT, GOAL_TASKS)


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


def page_errors(allow=()):
    return [e for e in H.errors() if "favicon" not in e[1] and not any(re.search(a, e[1]) for a in allow)]


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        H.close_dialogs()
        lib.clear_prefs(H)
        H.errors()

    def tearDown(self):
        H.close_dialogs()
        lib.clear_prefs(H)

    def assertNoErrors(self, allow=()):
        self.assertEqual(page_errors(allow), [], "page errors")


# ====================================================================== Simple view

# Header row items Simple view may leave (css/660-simple-view.css's keep
# list): the mark, the views, the pickers, Filters, Settings, the live dot,
# the Simple view twin; Needs you / Show closed only while on. Since
# simple-view-ask-button (Sprint 15, on main fc0f425) also the header's
# "Ask the PM" button from 641 px (static/simple-ask.js,
# css/690-simple-ask.css): an intended change, added by qa-s14-report.
BAR_KEEP = ("h1", "nav.views", "span.spacer", "label.filter", "label#squad-wrap", "label#sprint-wrap",
            "span.sr-only", "div.combo-pop", "button#filters-toggle", "a#settings-open", "span#live",
            "button#simple-head", "button#needs", "label#closed-wrap", "button#ask-head")
# (#needs and #closed-wrap stay only while they are on: an active filter
# stays in sight; css/660-simple-view.css.)
ROW_KEEP = ("label.sr-only", "input#filter-q", "span#filter-count", "button#filter-clear", "button#simple-toggle")
WRAP_KEEP = ("section#sprint-strip", "div.board-layout", "p#crumb", "div.empty")


def keep(items, allowed):
    return [i for i in items or [] if not any(i == a or i.startswith(a + ".") or i.startswith(a + "#")
                                              for a in allowed)]


def simple_problems(st, where):
    """What a Simple view board must not show."""
    probs = []
    if not st["on"]:
        probs.append("%s: data-simple not set" % where)
    vis = lib.shown_toggle(st)
    if not vis or any(b["pressed"] != "true" for b in vis):
        probs.append("%s: no pressed Simple view button in sight %r" % (where, st["buttons"]))
    extra = lib.extra_parts(st)
    if extra:
        probs.append("%s: card parts %r" % (where, extra))
    if st["rail"]:
        probs.append("%s: Activity rail shown" % where)
    for k, v in st["panels"].items():
        if v and k not in ("navLink",):
            probs.append("%s: plugin %s shown" % (where, k))
    bar = keep(st["bar"], BAR_KEEP)
    if bar:
        probs.append("%s: header items %r" % (where, bar))
    row = keep(st["row"], ROW_KEEP)
    if row:
        probs.append("%s: search row items %r" % (where, row))
    wrap = keep(st["wrap"], WRAP_KEEP)
    if wrap:
        probs.append("%s: main items %r" % (where, wrap))
    if [s for s in st["strip"] or [] if not s.startswith("div.sprint-head")]:
        probs.append("%s: strip items %r" % (where, st["strip"]))
    probs += ["%s: %s" % (where, o) for o in lib.overflow(st)]
    return probs


def full_sig():
    """The board as drawn and the Display options, for 'exactly as it was'."""
    lib.close_filters(H)
    st = lib.state(H)
    s = {k: st[k] for k in ("on", "cards", "parts", "titles", "bar", "row", "wrap", "layout", "strip", "headerKids",
                            "rail", "panels", "board")}
    # Whether the hello link fits the 768 px header row depends on when
    # qa-panels' hand-made header button lands (a test artefact):
    # PluginLinkFit compares it with hello alone.
    s["panels"] = {k: v for k, v in s["panels"].items() if k != "navLink"}
    s["display"] = lib.display(H)
    s["stored"] = lib.stored(H)["display"]
    s["controls"] = H.js("""({view: (document.querySelector('#views-btn .views-name') || {}).textContent,
      mod: !(document.querySelector('#views-btn .views-mod') || {hidden: true}).hidden,
      chips: [...document.querySelectorAll('#filter-row .chip[aria-pressed=true]')].map(c => c.dataset.value),
      q: document.getElementById('filter-q').value, label: document.getElementById('filter-label').value,
      sprint: document.getElementById('sprint').value,
      displayBtn: document.getElementById('display-btn').getAttribute('aria-label')})""")
    return s


def diff(a, b):
    return {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)}


def wait_saved():
    time.sleep(1.4)  # display.js writes 1 s after the last change


class PluginRenderHook(Base):
    """docs/plugins/design.md: board.onRender(fn) runs fn "after each
    board render". The plugins load after the board's first render, so a
    hook registered then waits for the next one; on a board that renders
    once (the fleet project) qa-panels' panel and header button came only
    with the next refetch, 15-35 s later (qa-s18-report, probe
    scripts/qa/s18_report_s14_probe.py). Whether a second render comes
    first is a race, so the test makes the order sure: the board is drawn
    with qa-panels off, then the plugin is turned on and loaded
    (plugins.js loadPlugins, as its 30 s poll does); its card chip (run at
    once on registration) says it has mounted, and a second later its
    render hook's parts must be there too. Opened without Harness.open,
    which renders by hand to keep the other tests off this bug."""

    PARTS = ("({panel: !!document.querySelector('.qa-main-panel'),"
             " button: !!document.getElementById('qa-head-btn')})")

    def tearDown(self):
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})
        super().tearDown()

    def test_on_render_hook_runs_for_the_board_already_drawn(self):
        """qa-bug-plugin-render-hook-waits-for-next-render (fixed on main
        a9908df; re-tested by qa-s18-followup): marker removed."""
        self.assertEqual(H.api("PUT", "/api/plugins/qa-panels", {"enabled": False})[0], 200)
        H.size("1440", "light")
        H.goto("/", project=s13.FLEET)
        H.wait("!!document.querySelector('#board .card')", what="cards")
        time.sleep(1.5)
        self.assertEqual(H.js(self.PARTS), {"panel": False, "button": False}, "qa-panels off, parts shown")
        self.assertEqual(H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})[0], 200)
        H.js("import('/plugins.js').then(m => m.loadPlugins()), 1")
        H.wait("[...document.querySelectorAll('#board .card *')].some(n => n.textContent.trim() === 'qa-field')",
               timeout=15, what="qa-panels' card chip (the plugin mounted)")
        time.sleep(1.0)
        self.assertEqual(H.js(self.PARTS), {"panel": True, "button": True})


class SimpleViewWidths(Base):
    """Every width and theme, the plugins enabled."""

    def test_bug_phone_filters_taller_than_screen(self):
        """qa-bug-phone-filters-taller-than-screen (fixed in 0876134, merged
        b1052dd; re-tested by qa-s18-report): at 390 px the Simple view
        button of the open Filters disclosure was below the screen (the
        sticky header was 1,124 px tall), so a click did not turn it on."""
        bad = {}
        for theme in qa.THEMES:
            lib.clear_prefs(H)
            H.open("390", theme)
            lib.toggle_by_click(H)
            lib.close_filters(H)
            probs = simple_problems(lib.state(H), "on")
            if probs:
                bad[theme] = probs
            if lib.state(H)["on"]:
                lib.toggle_by_key(H)
        self.assertEqual(bad, {})

    def test_every_width_and_theme(self):
        bad = {}
        shots = {("390", "light"), ("390", "dark"), ("768", "light"), ("1024", "dark"), ("1440", "light"),
                 ("1440", "dark"), ("1920", "dark")}
        for width in lib.WIDTHS:
            for theme in qa.THEMES:
                key = "%s %s" % (width, theme)
                probs = []
                lib.clear_prefs(H)
                H.open(width, theme)
                before = full_sig()
                if before["on"]:
                    probs.append("on before entering")
                lib.toggle_by_click(H)
                lib.close_filters(H)
                st = lib.state(H)
                probs += simple_problems(st, "on")
                if (width, theme) in shots:
                    H.js("window.scrollTo(0, 0)")
                    lib.shot_small(H, "s14-simple-%s-%s" % (width, theme))
                if lib.stored(H)["simple"] is not True:
                    probs.append("board.simple not stored: %r" % lib.stored(H))
                # The open Filters disclosure (390, 768) fits too.
                if H.visible("#filters-toggle"):
                    H.click("#filters-toggle")
                    time.sleep(0.3)
                    probs += ["filters open: %s" % o for o in lib.overflow(lib.state(H))]
                    if (width, theme) == ("390", "light"):
                        s12.shot_clip(H, "s14-simple-filters-open-390-light", "header.top", 0)
                    lib.close_filters(H)
                # Reload: still on, and on before the first card is drawn.
                H.open(width, theme)
                first = H.js("window.__qaFirstCard")
                probs += simple_problems(lib.state(H), "after reload")
                if not first or not first["simple"]:
                    probs.append("first card drawn before Simple view applied: %r" % first)
                # Exit: the board exactly as before.
                lib.toggle_by_click(H)
                after = full_sig()
                d = diff(before, after)
                if d:
                    probs.append("exit differs: %r" % d)
                probs += ["error %r" % (e,) for e in page_errors()]
                if probs:
                    bad[key] = probs
        self.assertEqual(bad, {})

    def test_all_sprints_cards_keep_the_sprint(self):
        # Under All sprints cards show their sprint tag: it stays.
        H.open("1440", "light")
        s13.set_sprint(H, "")
        time.sleep(0.5)
        before = lib.state(H)
        self.assertIn("meta>span.sprint-tag", before["parts"])
        lib.toggle_by_key(H)
        st = lib.state(H)
        self.assertIn("meta>span.sprint-tag", st["parts"])
        self.assertIn("meta>span.labels", st["parts"])
        self.assertEqual(lib.extra_parts(st), [])
        self.assertEqual(st["titles"], before["titles"])
        s12.shot_clip(H, "s14-simple-all-sprints-1440-light", "#board", 0)
        lib.toggle_by_key(H)
        self.assertNoErrors()

    def test_survives_polls_and_keeps_scroll_and_sheet(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        H.js("window.scrollTo(0, 400)")
        time.sleep(0.3)
        y = H.js("scrollY")
        # A poll brings a new task: it comes up simplified.
        qa.run_pm(H, P, "task", "add", "qa-s14-poll", "Added while Simple view is on", "--sprint", qa.SPRINT,
                  "--label", "ux", "--detail", "A note that Simple view hides.")
        H.wait("!!document.querySelector('article.card[data-id=\"demo--qa-s14-poll\"]')", timeout=20, what="new card")
        time.sleep(0.5)
        st = lib.state(H)
        self.assertEqual(simple_problems(st, "after a poll"), [])
        self.assertLessEqual(abs(H.js("scrollY") - y), 2)
        # An open sheet survives toggling.
        lib.open_first_task(H)
        open_id = H.js("document.getElementById('detail-id').textContent")
        H.js("import('/simple-view.js').then(m => m.toggleSimpleView())")
        time.sleep(0.4)
        self.assertTrue(H.js("document.getElementById('detail').open"))
        self.assertEqual(H.js("document.getElementById('detail-id').textContent"), open_id)
        H.close_dialogs()
        self.assertNoErrors()


    def test_move_menu_and_sheet_work(self):
        # Columns, ordering, moving a card and opening its sheet keep working.
        qa.run_pm(H, P, "task", "add", "qa-s14-mover", "Moved in Simple view", "--sprint", qa.SPRINT,
                  "--detail", "Moved with the Move menu while Simple view is on.")
        H.open("1440", "light")
        lib.toggle_by_key(H)
        card = 'article.card[data-id="demo--qa-s14-mover"]'
        H.wait("!!document.querySelector(%s)" % json.dumps(card), what="card")
        H.click(card + " .move")
        H.wait("!document.getElementById('move-menu').hidden", what="Move menu")
        H.click('#move-menu [data-status="review"]')
        H.wait("document.querySelector(%s).closest('.lane').dataset.status === 'review'" % json.dumps(card), timeout=10,
               what="card in Review")
        self.assertEqual(qa.run_pm(H, P, "task", "show", "qa-s14-mover")["status"], "review")
        self.assertEqual(simple_problems(lib.state(H), "after a move"), [])
        # The sheet itself is not changed by Simple view: the same parts show
        # with it on and off.
        sheet = """[...document.querySelectorAll('#detail [id^=detail-]')].filter(n => n.getClientRects().length > 0).map(n => n.id)"""
        seen = []
        for i in range(2):
            H.click(card + " .card-title")
            H.wait("document.getElementById('detail').open", what="sheet")
            time.sleep(0.5)
            seen.append(H.js(sheet))
            H.close_dialogs()
            if i == 0:
                lib.toggle_by_key(H)
        self.assertFalse(lib.state(H)["on"])
        self.assertEqual(seen[0], seen[1])
        self.assertIn("detail-status", seen[0])
        self.assertNoErrors()


class SimpleViewEntryPoints(Base):

    def test_button_click_enter_and_space(self):
        H.open("1440", "light")
        H.click("#simple-toggle")
        time.sleep(0.4)
        self.assertTrue(lib.state(H)["on"])
        self.assertEqual(H.js("document.activeElement.id"), "simple-toggle")
        s12.press_enter(H)
        time.sleep(0.4)
        self.assertFalse(lib.state(H)["on"], "Enter on the button turns it off")
        H.key(" ")
        time.sleep(0.4)
        self.assertTrue(lib.state(H)["on"], "Space on the button turns it on")
        H.key(" ")
        time.sleep(0.4)
        self.assertFalse(lib.state(H)["on"])
        self.assertNoErrors()

    def test_m_key_and_not_while_typing(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        st = lib.state(H)
        self.assertTrue(st["on"])
        time.sleep(0.2)
        self.assertIn("Simple view on", H.text("#announcer") or "")
        H.focus("#filter-q")
        H.key("m")
        time.sleep(0.3)
        self.assertTrue(lib.state(H)["on"], "m typed in the search box doesn't toggle")
        self.assertEqual(H.js("document.getElementById('filter-q').value"), "m")
        H.js("(() => { const q = document.getElementById('filter-q'); q.value = ''; q.dispatchEvent(new Event('input', {bubbles: true})); q.blur(); })()")
        time.sleep(0.3)
        lib.toggle_by_key(H)
        self.assertFalse(lib.state(H)["on"])
        time.sleep(0.2)
        self.assertIn("Simple view off", H.text("#announcer") or "")
        # Shift+M, Ctrl+M do nothing.
        H.key("M", "shift")
        time.sleep(0.3)
        self.assertFalse(lib.state(H)["on"])
        self.assertNoErrors()

    def test_command_menu_entry(self):
        H.open("1440", "dark")
        rows = lib.run_command(H, "simple")
        self.assertEqual(rows[0], "Toggle Simple view", rows)
        self.assertTrue(lib.state(H)["on"])
        # The entry's hint is M.
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        H.type("Toggle Simple")
        time.sleep(0.4)
        hint = H.js("(document.querySelector('#cmdk .cmdk-item .cmdk-hint') || {}).textContent")
        s12.shot_clip(H, "s14-simple-cmdk-1440-dark", "#cmdk .cmdk", 4)
        s12.press_enter(H)
        time.sleep(0.5)
        self.assertEqual(hint, "M")
        self.assertFalse(lib.state(H)["on"])
        self.assertNoErrors()

    def test_settings_board_switch(self):
        H.open("1440", "light", path="/settings/board")
        H.wait("!!document.getElementById('set-simple-view')", what="switch")
        self.assertFalse(H.js("document.getElementById('set-simple-view').checked"))
        H.click("#set-simple-view")
        time.sleep(0.5)
        self.assertTrue(lib.state(H)["on"])
        self.assertIs(lib.stored(H)["simple"], True)
        # On a settings page the header's twin shows (no search row there).
        self.assertTrue(H.visible("#simple-head"), lib.state(H)["buttons"])
        H.click("#nav-board")
        time.sleep(0.8)
        self.assertEqual(simple_problems(lib.state(H), "board after Settings"), [])
        lib.toggle_by_click(H)
        H.goto("/settings/board")
        H.wait("!!document.getElementById('set-simple-view')", what="switch")
        self.assertFalse(H.js("document.getElementById('set-simple-view').checked"))
        self.assertNoErrors()

    def test_shortcuts_help_lists_m(self):
        H.open("1440", "light")
        H.js("document.activeElement && document.activeElement.blur()")
        H.key("?")
        H.wait("document.getElementById('shortcuts').open", what="shortcuts help")
        text = H.js("document.getElementById('shortcuts').innerText")
        H.key("Escape")
        self.assertRegex(text, r"M\s*\n?\s*Simple view on or off")

    def test_per_project_and_all_projects(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        self.assertIs(lib.stored(H)["simple"], True)
        H.open("1440", "light", project=lib.s13.FLEET)
        self.assertFalse(lib.state(H)["on"], "another project keeps its own choice")
        H.open("1440", "light")
        self.assertTrue(lib.state(H)["on"])
        lib.toggle_by_key(H)
        self.assertNoErrors()


class SimpleViewA11y(Base):

    def test_toggle_names_and_state(self):
        bad = []
        for width in ("390", "1024", "1440"):
            H.open(width, "light")
            for on in (False, True):
                st = lib.state(H)
                vis = lib.shown_toggle(st)
                if not vis and width == "390" and not on:
                    H.click("#filters-toggle")
                    time.sleep(0.3)
                    vis = lib.shown_toggle(lib.state(H))
                for b in vis:
                    ax = lib.ax_name(H, "#" + b["id"])
                    want = {"role": "button", "name": "Simple view", "pressed": "true" if on else "false"}
                    got = {"role": ax["role"], "name": ax["name"], "pressed": str(ax["pressed"]).lower()}
                    if got != want or ax["keyshortcuts"] != "M":
                        bad.append((width, on, b["id"], ax))
                    need = 44 if width in ("390", "768") else 24
                    if b["rect"][2] < need or b["rect"][3] < need:
                        bad.append((width, on, b["id"], "size", b["rect"]))
                lib.close_filters(H)
                if not on:
                    lib.toggle_by_key(H)
            lib.toggle_by_key(H)
        self.assertEqual(bad, [])

    def test_focus_ring_and_contrast(self):
        bad = []
        for theme in qa.THEMES:
            H.open("1440", theme)
            for on in (False, True):
                H.focus("#simple-toggle")
                H.key("Tab", "shift")
                H.key("Tab")
                f = H.focused()
                if f["desc"].split(".")[0] != "button#simple-toggle" or not f["ring"]:
                    bad.append((theme, on, "focus", f))
                c = s12.contrast(H, ["#filter-row"])
                bad += [(theme, on, x) for x in c["fails"] if "simple" in x]
                if not on:
                    lib.toggle_by_key(H)
            lib.toggle_by_key(H)
        self.assertEqual(bad, [])

    def test_hidden_parts_out_of_tab_order_and_ax_tree(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        H.js("window.scrollTo(0,0); document.activeElement && document.activeElement.blur()")
        seen = []
        for _ in range(60):
            H.key("Tab")
            seen.append(H.js("""(() => { const a = document.activeElement; if (!a || a === document.body) return null;
              return {d: (a.id || a.className || a.tagName).toString().slice(0, 40), shown: a.getClientRects().length > 0,
                      card: !!a.closest('.card'), cls: a.closest('.card') ? (a.closest('.head, .meta') || a).className : ''}; })()"""))
        hidden = [s for s in seen if s and not s["shown"]]
        self.assertEqual(hidden, [], "Tab reached a hidden control")
        ids = {s["d"] for s in seen if s}
        for gone in ("display-btn", "activity-toggle", "cmdk-open", "needs", "requests-toggle", "views-btn"):
            self.assertNotIn(gone, ids)
        # The AX tree: no node of the rail, the burn-up or a card's chips.
        names = [((n.get("name") or {}).get("value") or "") for n in H.ax_nodes() if not n.get("ignored")]
        for word in ("Close activity", "Burn-up", "Display options"):
            self.assertNotIn(word, names)
        lib.toggle_by_key(H)
        self.assertNoErrors()

    def test_focus_on_a_hidden_control_moves_to_the_button(self):
        bad = []
        for sel in ("#display-btn", "#activity-toggle", "#theme-switch button", "#views-btn"):
            H.open("1440", "light")
            H.focus(sel)
            if not H.js("document.activeElement === document.querySelector(%s)" % json.dumps(sel)):
                continue  # not focusable here (the pinned rail hides Activity at 1440)
            H.key("m")
            time.sleep(0.4)
            st = lib.state(H)
            if not st["on"] or st["focus"] is None or not st["focus"].startswith("button#simple-toggle"):
                bad.append((sel, st["on"], st["focus"]))
            lib.toggle_by_key(H)
        # The same at 768 (the header's twin is the button).
        H.open("768", "light")
        H.focus("#activity-toggle")
        H.js("import('/simple-view.js').then(m => m.setSimpleView(true))")
        time.sleep(0.4)
        st = lib.state(H)
        if not (st["focus"] or "").startswith("button#simple-head"):
            bad.append(("768 activity", st["focus"]))
        lib.toggle_by_click(H)
        self.assertEqual(bad, [])
        self.assertNoErrors()


# ---------------------------------------------------------------------- Display options

FIELDS = ("slug", "priority", "owner", "sprint", "labels", "runs", "git", "waits", "comments", "time")
DEFAULT_FIELDS = {"slug": False, "priority": True, "owner": True, "sprint": True, "labels": True, "runs": True,
                  "git": True, "waits": True, "comments": True, "time": True}


def configs():
    out = []
    for f in FIELDS:
        out.append(("field " + f, {"fields": {f: not DEFAULT_FIELDS[f]}}))
    out.append(("compact", {"density": "compact"}))
    out.append(("list", {"layout": "list"}))
    for g in ("priority", "owner", "sprint", "squad", "label"):
        out.append(("group " + g, {"group": g}))
    out.append(("group priority + empty", {"group": "priority", "showEmpty": True}))
    for o, d in (("updated", "desc"), ("created", "asc"), ("title", "desc"), ("priority", "desc")):
        out.append(("order %s %s" % (o, d), {"order": o, "dir": d}))
    out.append(("list + group label + compact + slug", {"layout": "list", "group": "label", "density": "compact",
                                                         "fields": {"slug": True, "labels": False}}))
    return out


def change(part):
    H.js("import('/display.js').then(m => m.changeDisplay(%s))" % json.dumps(part))
    time.sleep(0.3)


def reset_display():
    H.js("import('/display.js').then(m => m.resetDisplay())")
    time.sleep(0.6)


class SimpleViewDisplay(Base):

    def test_each_option_set_before_entering(self):
        bad = {}
        for name, part in configs():
            H.open("1440", "light")
            change(part)
            wait_saved()
            want = lib.display(H)
            before = full_sig()
            lib.toggle_by_key(H)
            st = lib.state(H)
            probs = simple_problems(st, "on")
            # Simple view applies on top: a field the options hide stays
            # hidden; the cards and their order are the same.
            if st["titles"] != before["titles"]:
                probs.append("cards or order changed")
            if st["board"] != before["board"]:
                probs.append("#board attributes changed %r" % diff(st["board"], before["board"]))
            if lib.display(H) != want:
                probs.append("options changed while on")
            if name in ("group label", "list + group label + compact + slug", "list"):
                lib.shot_small(H, "s14-simple-%s-1440-light" % re.sub(r"[^a-z]+", "-", name).strip("-"))
            lib.toggle_by_key(H)
            after = full_sig()
            d = diff(before, after)
            if d:
                probs.append("exit differs %r" % d)
            if lib.stored(H)["display"] != want:
                probs.append("stored %r" % lib.stored(H)["display"])
            probs += ["error %r" % (e,) for e in page_errors()]
            if probs:
                bad[name] = probs
            reset_display()
        self.assertEqual(bad, {})

    def test_combined_options_at_390_and_1024(self):
        bad = {}
        # 390 dark is back since qa-bug-phone-filters-taller-than-screen was
        # fixed (0876134; re-tested by qa-s18-report).
        for width, theme in (("390", "dark"), ("1024", "light"), ("768", "dark"), ("1920", "light")):
            H.open(width, theme)
            change({"layout": "list", "group": "owner", "density": "compact", "fields": {"slug": True}})
            wait_saved()
            before = full_sig()
            lib.toggle_by_click(H)
            lib.close_filters(H)
            probs = simple_problems(lib.state(H), "on")
            if width == "390":
                lib.shot_small(H, "s14-simple-list-grouped-390-dark")
            lib.toggle_by_click(H)
            d = diff(before, full_sig())
            if d:
                probs.append("exit differs %r" % d)
            if probs:
                bad[width] = probs
            reset_display()
        self.assertEqual(bad, {})

    def popover_change(self, sel, value=None):
        """Open Display with Shift+V and change one control with a click (a
        select: its value and a change event, as a pick does)."""
        before = lib.display(H)
        for attempt in range(2):
            H.js("window.scrollTo(0, 0); document.activeElement && document.activeElement.blur()")
            H.key("V", "shift")
            H.wait("!document.getElementById('display-pop').hidden", what="Display popover")
            time.sleep(0.2)
            if value is None:
                H.click(sel)
            else:
                H.js("(() => { const s = document.querySelector(%s); s.value = %s; s.dispatchEvent(new Event('change', {bubbles: true})); })()"
                     % (json.dumps(sel), json.dumps(value)))
            time.sleep(0.4)
            H.js("document.getElementById('display-pop').dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
            time.sleep(0.2)
            if lib.display(H) != before:
                return attempt
            H.notes.append(("popover change retried", sel))
        return None

    def test_each_option_changed_during_simple_view(self):
        steps = [("field " + f, "#display-f-" + f, None) for f in FIELDS]
        steps += [("compact", 'input[name="display-density"][value="compact"]', None),
                  ("list", 'input[name="display-layout"][value="list"]', None),
                  ("group label", "#display-group", "label"),
                  ("order title", "#display-order", "title"),
                  ("dir desc", "#display-dir", "desc"),
                  ("show empty", "#display-empty", None)]
        bad = {}
        H.open("1440", "light")
        lib.toggle_by_key(H)
        for name, sel, value in steps:
            before = lib.display(H)
            self.popover_change(sel, value)
            st = lib.state(H)
            probs = simple_problems(st, name)
            now = lib.display(H)
            if now == before:
                probs.append("the change did nothing")
            if probs:
                bad[name] = probs
        want = lib.display(H)
        wait_saved()
        lib.toggle_by_key(H)
        self.assertFalse(lib.state(H)["on"])
        self.assertEqual(lib.display(H), want, "exit keeps the options changed during Simple view")
        self.assertEqual(lib.stored(H)["display"], want, "and they were saved")
        H.open("1440", "light")
        self.assertEqual(lib.display(H), want, "after a reload")
        self.assertEqual(bad, {})
        reset_display()
        self.assertNoErrors()

    def test_display_commands_during_simple_view(self):
        H.open("1024", "dark")
        lib.toggle_by_key(H)
        for cmd in ("Use compact cards", "Group rows by owner", "Order by title", "Show as a list"):
            rows = lib.run_command(H, cmd, click_first=True)
            self.assertEqual(rows[0], cmd, rows)
            self.assertEqual(simple_problems(lib.state(H), cmd), [])
        d = lib.display(H)
        self.assertEqual((d["density"], d["group"], d["order"], d["layout"]), ("compact", "owner", "title", "list"))
        lib.shot_small(H, "s14-simple-commands-1024-dark")
        lib.toggle_by_key(H)
        self.assertEqual(lib.display(H), d)
        reset_display()
        self.assertNoErrors()

    def test_saved_view_before_and_during(self):
        H.open("1440", "light")
        lib.run_command(H, "View: Recently done")
        time.sleep(0.5)
        before = full_sig()
        self.assertEqual(before["controls"]["view"], "Recently done")
        lib.toggle_by_key(H)
        self.assertEqual(simple_problems(lib.state(H), "view on"), [])
        self.assertEqual(lib.state(H)["titles"], before["titles"])
        lib.toggle_by_key(H)
        self.assertEqual(diff(before, full_sig()), {})
        # During: another view from the command menu.
        lib.toggle_by_key(H)
        lib.run_command(H, "View: Needs me")
        time.sleep(0.5)
        self.assertEqual(simple_problems(lib.state(H), "view during"), [])
        lib.toggle_by_key(H)
        self.assertEqual(full_sig()["controls"]["view"], "Needs me")
        lib.run_command(H, "View: All tasks")
        self.assertNoErrors()

    def test_filters_before_and_during(self):
        H.open("1440", "light")
        H.click('#filter-row .chip[data-value="P1"]')
        H.click('#filter-row .chip[data-value="worker"]')
        H.js("(() => { const s = document.getElementById('filter-label'); s.value = 'bug'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        time.sleep(0.4)
        before = full_sig()
        self.assertTrue(before["controls"]["chips"])
        lib.toggle_by_key(H)
        st = lib.state(H)
        self.assertEqual(simple_problems(st, "filters"), [])
        # Active filters stay applied and in sight, with a way to clear them.
        self.assertEqual(st["titles"], before["titles"])
        self.assertTrue(H.visible("#filter-count") and H.visible("#filter-clear"), st["row"])
        s12.shot_clip(H, "s14-simple-filters-1440-light", "header.top", 0)
        lib.toggle_by_key(H)
        self.assertEqual(diff(before, full_sig()), {})
        # During: search, then Clear filters in Simple view.
        lib.toggle_by_key(H)
        H.focus("#filter-q")
        H.type("Fix")
        time.sleep(0.5)
        st = lib.state(H)
        self.assertTrue(all("Fix" in t or "fix" in t.lower() for t in st["titles"]) or st["cards"] == 0, st["titles"])
        H.click("#filter-clear")
        time.sleep(0.4)
        st = lib.state(H)
        self.assertEqual(simple_problems(st, "cleared"), [])
        self.assertEqual(H.js("document.getElementById('filter-q').value"), "")
        lib.toggle_by_key(H)
        self.assertEqual(full_sig()["controls"]["chips"], [])
        self.assertNoErrors()


# ---------------------------------------------------------------------- plugins

class SimpleViewPlugins(Base):

    def test_plugin_page_and_link(self):
        bad = []
        for width in ("390", "1440"):
            H.open(width, "light", path="/hello")
            H.wait("document.documentElement.classList.contains('view-plugin')", what="/hello")
            # On a page without the search row there is no Simple view
            # button while it is off (by design: css/660-simple-view.css):
            # M turns it on, then the header's twin shows.
            lib.toggle_by_key(H)
            st = lib.state(H)
            if not st["on"]:
                bad.append((width, "M on /hello didn't turn it on"))
            if not H.visible(".plugin-page[data-plugin='hello']"):
                bad.append((width, "page hidden in Simple view"))
            if not lib.shown_toggle(st):
                bad.append((width, "no Simple view button on /hello", st["buttons"]))
            bad += [(width, o) for o in lib.overflow(st)]
            lib.shot_small(H, "s14-simple-hello-%s-light" % width, height=500)
            H.click("#nav-board")
            time.sleep(0.8)
            bad += [(width, p) for p in simple_problems(lib.state(H), "board after /hello")]
            lib.toggle_by_click(H)
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_plugins_disabled(self):
        try:
            for name in ("hello", "qa-panels"):
                st, body = H.api("PUT", "/api/plugins/" + name, {"enabled": False})
                self.assertEqual(st, 200, body)
            bad = []
            for width in ("390", "1440"):
                H.open(width, "dark")
                before = full_sig()
                if any(before["panels"].values()):
                    bad.append((width, "plugin parts with the plugins off", before["panels"]))
                lib.toggle_by_click(H)
                lib.close_filters(H)
                bad += [(width, p) for p in simple_problems(lib.state(H), "plugins off")]
                lib.toggle_by_click(H)
                d = diff(before, full_sig())
                if d:
                    bad.append((width, "exit differs", d))
            self.assertEqual(bad, [])
            self.assertNoErrors(allow=(r"/x/(hello|qa-panels)/",))
        finally:
            for name in ("hello", "qa-panels"):
                H.api("PUT", "/api/plugins/" + name, {"enabled": True})
            H.open("1440", "light")

    def test_plugin_parts_shown_off_and_hidden_on(self):
        H.open("1440", "light")
        st = lib.state(H)
        self.assertTrue(st["panels"]["chip"] and st["panels"]["strip"] and st["panels"]["main"] and st["panels"]["head"],
                        st["panels"])
        lib.toggle_by_key(H)
        st = lib.state(H)
        self.assertEqual({k: v for k, v in st["panels"].items() if k not in ("navLink", "navRow")},
                         {"chip": False, "strip": False, "main": False, "head": False})
        # The plugin's command still works from the command menu.
        rows = lib.run_command(H, "Go to Hello")
        self.assertIn("Go to Hello", rows)
        H.wait("location.pathname === '/hello'", what="/hello")
        H.click("#nav-board")
        time.sleep(0.6)
        lib.toggle_by_key(H)
        self.assertNoErrors()


# ---------------------------------------------------------------------- bugs found

class SimpleViewBugs(Base):

    # Found by this QA: in Simple view the command menu still listed "Show
    # requests to the PM" and "Show Activity", but running them did
    # nothing visible: the Requests panel opened inside header.top, which
    # css/660-simple-view.css hides, and the Activity rail is hidden.
    # qa-bug-simple-view-commands-open-hidden-panels: fixed by leftovers-s15
    # (4b57b33; pinned by 7210f2f in fixes-s14). PM decision: "Show
    # Activity" is not offered in Simple view (the rail is hidden there by
    # design), so this checks it is not listed rather than that it opens;
    # the Requests panel must render (updated by qa-s15-tidy).
    def test_requests_and_activity_commands_show_something(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        lib.run_command(H, "Show requests to the PM")
        req = H.js("(() => { const p = document.getElementById('requests-panel'); return !!p && !p.hidden && p.getClientRects().length > 0; })()")
        lib.shot_small(H, "s14-bug-requests-command-simple-1440-light", height=400)
        H.key("Escape")
        time.sleep(0.3)
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="command menu")
        H.type("Show Activity")
        time.sleep(0.4)
        rows = H.js("[...document.querySelectorAll('#cmdk .cmdk-item .cmdk-label')].map(n => n.textContent)")
        H.key("Escape")
        time.sleep(0.3)
        lib.toggle_by_key(H)
        self.assertTrue(req)
        self.assertNotIn("Show Activity", rows, rows)

    # Found by this QA: in Simple view Shift+V (Display) and V (Views) open
    # their popovers at the window's top-left corner (their buttons are
    # display: none, so place() measures a 0x0 box), and Escape puts focus
    # back on the hidden button: focus is lost to <body>.
    # qa-bug-simple-view-popovers-lose-focus. Fixed on main by leftovers-s15
    # (4b57b33, simple-view.js anchorFor(), css/680-simple-view-popovers.css):
    # an unexpected success on fc0f425, marker removed by qa-s14-report.
    def test_display_and_views_popovers_keep_focus(self):
        H.open("1440", "light")
        lib.toggle_by_key(H)
        out = []
        for key, mods, pop in (("V", ("shift",), "display-pop"), ("v", (), "views-pop")):
            H.js("document.activeElement && document.activeElement.blur()")
            H.key(key, *mods)
            H.wait("!document.getElementById(%s).hidden" % json.dumps(pop), what=pop)
            if pop == "display-pop":
                lib.shot_small(H, "s14-bug-display-popover-simple-1440-light", height=560)
            H.key("Escape")
            time.sleep(0.3)
            st = lib.state(H)
            out.append((pop, st["focus"], st["focusShown"]))
        lib.toggle_by_key(H)
        self.assertEqual([o for o in out if o[1] in (None, "body") or not o[2]], [])

    # Found by this QA as "a card whose owner is you keeps its 3 px owner
    # stripe (.card.you) in Simple view": qa-bug-simple-view-keeps-owner-
    # stripe. PM decision (closed by fixes-s14, 6e0b061, docs/design/
    # direction.md): it is the needs-you edge (board.js needsYou(): owner
    # you, in Review, or blocked on you), not an owner stripe, and Simple
    # view keeps it. So this now checks the edge stays in Simple view and
    # only needs-you cards have it (was test_no_owner_stripe, an expected
    # failure; updated by qa-s15-tidy).
    EDGE_JS = ("[...document.querySelectorAll('#board .card')].map(c => [c.classList.contains('you'),"
               " parseFloat(getComputedStyle(c).borderLeftWidth) > 2])")

    def test_needs_you_edge_stays_in_simple_view(self):
        H.open("1440", "light")
        before = H.js(self.EDGE_JS)
        lib.toggle_by_key(H)
        during = H.js(self.EDGE_JS)
        s12.shot_clip(H, "s14-needs-you-edge-simple-1440-light", "#board .lane[data-status=in_progress]", 4)
        lib.toggle_by_key(H)
        for name, rows in (("normal", before), ("simple", during)):
            with self.subTest(name):
                self.assertTrue(any(you for you, _ in rows), rows)
                self.assertEqual([r for r in rows if r[0] != r[1]], [], rows)


class CommandMenuEnter(Base):

    # Found by this QA (while changing Display options from the command
    # menu in Simple view; the same without it): after using "Use compact
    # cards", Ctrl+K and typing "Order by title" lists "Order by title"
    # first, but the highlight stays on the recently used row (now "Use
    # comfortable cards", which still matches), so Enter switches the cards
    # back to comfortable instead of ordering by title. cmdk.js refresh()
    # keeps "the row the user was on" across typing.
    # qa-bug-cmdk-enter-runs-recent-not-top-match: fixed in fixes-s14
    # (615d88c, merged d9ba4f0); qa-s15-tidy removed the marker.
    def test_enter_runs_the_top_match(self):
        H.open("1440", "light")
        lib.run_command(H, "Use compact cards", click_first=True)
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        H.type("Order by title")
        time.sleep(0.5)
        rows = H.js("[...document.querySelectorAll('#cmdk .cmdk-item')].map(n => [n.querySelector('.cmdk-label').textContent, n.getAttribute('aria-selected') === 'true'])")
        s12.shot_clip(H, "s14-bug-cmdk-highlight-1440-light", "#cmdk .cmdk", 4)
        s12.press_enter(H)
        time.sleep(0.6)
        d = lib.display(H)
        reset_display()
        print("rows:", rows[:5], "after Enter:", d["density"], d["order"], file=sys.stderr)
        self.assertEqual(rows[0], ["Order by title", True], rows[:5])
        self.assertEqual((d["density"], d["order"]), ("compact", "title"))


class PluginLinkFit(Base):

    def setUp(self):
        super().setUp()
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": False})  # hello alone

    def tearDown(self):
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})
        super().tearDown()

    NAV = "(() => { const a = document.querySelector('a.plugin-nav'); return !!a && a.getClientRects().length > 0; })()"

    def test_same_on_every_load_at_768(self):
        # With qa-panels on, whether Hello fits at 768 depended on when that
        # plugin's own header button (put in the row by hand) arrived: a
        # test artefact. With hello alone it is the same on every load.
        seen = []
        for _ in range(6):
            H.open("768", "light")
            time.sleep(0.5)
            seen.append(H.js(self.NAV))
        self.assertEqual(len(set(seen)), 1, seen)

    def test_link_back_after_simple_view(self):
        bad = []
        for width in ("768", "1024", "1440", "1920"):
            for theme in qa.THEMES:
                H.open(width, theme)
                time.sleep(0.4)
                before = H.js(self.NAV)
                lib.toggle_by_click(H)
                lib.close_filters(H)
                on = H.js(self.NAV)
                lib.toggle_by_click(H)
                lib.close_filters(H)
                time.sleep(0.5)
                after = H.js(self.NAV)
                if before != after:
                    bad.append((width, theme, before, on, after))
                    s12.shot_clip(H, "s14-hello-link-after-exit-%s-%s" % (width, theme), "header.top", 0)
        self.assertEqual(bad, [])


# ====================================================================== request-planner-mode

class RequestPlannerCard(Base):
    """The request card names the planned sprint and its tasks."""

    def plan_line(self):
        return H.js("""[...document.querySelectorAll('#requests-panel .goal-row')].map(r => ({text: r.innerText,
           btn: (r.querySelector('.goal-open') || {}).textContent || null}))""")

    def test_requests_panel_names_sprint_and_tasks(self):
        bad = []
        for width, theme in (("1440", "light"), ("1024", "dark")):
            H.open(width, theme)
            H.click("#requests-toggle")
            H.wait("!document.getElementById('requests-panel').hidden && document.querySelectorAll('#requests-panel .goal-row').length",
                   what="goal row")
            rows = self.plan_line()
            want = "%s: 2 tasks: %s" % (GOAL_SPRINT, ", ".join(t for _, t in GOAL_TASKS))
            if not any(want in r["text"] for r in rows):
                bad.append((width, "row text", rows))
            if not any(r["btn"] and GOAL_SPRINT in r["btn"] for r in rows):
                bad.append((width, "no Open sprint button", rows))
            probs = lib.overflow(lib.state(H))
            bad += [(width, p) for p in probs]
            s12.shot_clip(H, "s14-planner-requests-%s-%s" % (width, theme), "#requests-panel", 4)
            # Open sprint: the board shows the planned sprint and its tasks.
            H.click("#requests-panel .goal-open")
            H.wait("document.getElementById('sprint').value === %s" % json.dumps("s:" + GOAL_SPRINT), what="sprint picked")
            time.sleep(0.6)
            titles = lib.state(H)["titles"]
            if sorted(titles) != sorted(t for _, t in GOAL_TASKS):
                bad.append((width, "board after Open sprint", titles))
            if H.js("!document.getElementById('requests-panel').hidden"):
                bad.append((width, "panel still open"))
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_phone_ask_box_list(self):
        # A phone has no Requests button (css/200-ask.css): the Ask box
        # (Ask the PM) lists the requests with the same line.
        bad = []
        for theme in qa.THEMES:
            H.open("390", theme)
            H.click("#new-task-fab")
            H.wait("document.getElementById('ask').open", what="Ask box")
            H.wait("document.querySelectorAll('#ask .goal-row').length", timeout=15, what="goal row in the Ask box")
            row = H.js("document.querySelector('#ask .goal-row').innerText")
            want = "%s: 2 tasks: %s" % (GOAL_SPRINT, ", ".join(t for _, t in GOAL_TASKS))
            if want not in row:
                bad.append((theme, row))
            dlg = H.js("(() => { const r = document.getElementById('ask').getBoundingClientRect(); return [r.left, r.right, document.documentElement.scrollWidth]; })()")
            if dlg[0] < -1 or dlg[1] > 391 or dlg[2] > 391:
                bad.append((theme, "Ask box past the screen", dlg))
            H.js("document.querySelector('#ask .goal-row').scrollIntoView({block: 'center'})")
            s12.shot_clip(H, "s14-planner-ask-list-390-%s" % theme, "#ask .goal-row", 60)
            H.click("#ask .goal-open")
            try:
                H.wait("!document.getElementById('ask').open && document.getElementById('sprint').value === %s"
                       % json.dumps("s:" + GOAL_SPRINT), what="sprint picked")
            except qa.QAError:
                bad.append((theme, "Open sprint from the Ask box"))
            H.close_dialogs()
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_ask_box_shows_the_plan(self):
        H.open("1440", "light")
        H.click("#requests-toggle")
        H.wait("document.querySelectorAll('#requests-panel .goal-row').length", what="goal row")
        # The row's main button reopens the request in the Ask box.
        H.js("(() => { const r = document.querySelector('#requests-panel .goal-row'); const li = r.closest('li');"
             " (li.querySelector('button:not(.goal-open)') || li.querySelector('button')).click(); })()")
        H.wait("document.getElementById('ask').open", what="Ask box")
        H.wait("/Planned as/.test(document.getElementById('ask').innerText)", what="plan in the Ask box")
        text = H.js("document.getElementById('ask').innerText")
        s12.shot_clip(H, "s14-planner-ask-box-1440-light", "#ask", 0)
        self.assertIn("Planned as sprint " + GOAL_SPRINT, text)
        for _, t in GOAL_TASKS:
            self.assertIn(t, text)
        self.assertIn("Open sprint " + GOAL_SPRINT, text)
        self.assertIn("A new sprint, planned, with 2 tasks", text)
        H.close_dialogs()
        self.assertNoErrors()

    def test_inbox_open_sprint(self):
        # leftovers-planner-mode (2): the Inbox item has its own Open sprint.
        H.open("1440", "light", path="/inbox")
        find = ("[...document.querySelectorAll('.inbox-sprint')].find(b => (b.getAttribute('aria-label') || '').includes(%s))"
                % json.dumps(GOAL_SPRINT))
        try:
            H.wait("!!" + find, timeout=25, what="Open sprint in the Inbox")
        except qa.QAError:
            self.fail("no Open sprint for the goal: %r" % H.js("[...document.querySelectorAll('.inbox-sprint')].map(b => b.getAttribute('aria-label'))"))
        sel = s12.mark(H, find)
        self.assertEqual(H.text(sel), "Open sprint")
        row = s12.mark(H, "(%s).closest('li')" % find)
        H.js("document.querySelector(%s).scrollIntoView({block: 'center'})" % json.dumps(row))
        H.focus(sel)  # the row's actions show on hover or focus
        time.sleep(0.3)
        s12.shot_clip(H, "s14-planner-inbox-1440-light", row, 6)
        H.click(sel)
        H.wait("location.pathname === '/' && document.getElementById('sprint').value === %s" % json.dumps("s:" + GOAL_SPRINT),
               what="board on the sprint")
        time.sleep(0.5)
        self.assertEqual(sorted(lib.state(H)["titles"]), sorted(t for _, t in GOAL_TASKS))
        self.assertNoErrors()


# ====================================================================== re-tests

FLEET = s13.FLEET


class PickerScroll(Base):
    """qa-bug-sprint-picker-list-wont-scroll re-test: every picker, by
    ArrowDown, the wheel and a touch drag."""

    def open_picker(self, where, width):
        H.open(width, "light", project=FLEET)
        if where == "header":
            if width == "390":
                H.click("#filters-toggle")
                time.sleep(0.3)
            return "sprint-combo", s13.open_combo(H, "sprint-combo")
        if where == "sheet":
            s13.open_task(H, FLEET, "f-task-1")
            return "detail-sprint-combo", s13.open_combo(H, "detail-sprint-combo", tap=width != "390")
        H.js("document.querySelector('.lane-add').click()")
        H.wait("document.getElementById('create').open", what="New task")
        return "create-sprint-combo", s13.open_combo(H, "create-sprint-combo", tap=width != "390")

    def in_view(self, combo):
        return H.js("""((id) => { const i = document.getElementById(id), a = document.getElementById(i.getAttribute('aria-activedescendant'));
          if (!a) return null; const p = a.closest('.combo-pop'), r = a.getBoundingClientRect(), b = p.getBoundingClientRect();
          return r.top >= b.top - 1 && r.bottom <= b.bottom + 1; })(%s)""" % json.dumps(combo))

    def test_every_picker_every_way(self):
        bad = []
        pop = "document.querySelector('.combo-pop:popover-open')"
        for width in ("390", "1024", "1440"):
            for where in ("header", "sheet", "create"):
                key = "%s %s" % (width, where)
                combo, st = self.open_picker(where, width)
                if st["scroll"][1] <= st["scroll"][2]:
                    bad.append((key, "list doesn't overflow", st["scroll"]))
                s13.press(H, "Home")
                for i in range(16):
                    H.key("ArrowDown")
                    if not self.in_view(combo):
                        bad.append((key, "ArrowDown %d: highlight out of view" % (i + 1)))
                        break
                if H.js("%s.scrollTop" % pop) <= 0:
                    bad.append((key, "ArrowDown didn't scroll"))
                H.js("%s.scrollTop = 0" % pop)
                time.sleep(0.2)
                xy = H.js("(() => { const r = %s.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()" % pop)
                if width == "390":
                    # A touch drag upwards over the list.
                    H.cdp.call("Input.synthesizeScrollGesture", x=xy[0], y=xy[1], yDistance=-220, gestureSourceType="touch",
                               speed=800)
                    how = "touch"
                else:
                    H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=xy[0], y=xy[1])
                    H.cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=xy[0], y=xy[1], deltaX=0, deltaY=300)
                    how = "wheel"
                time.sleep(0.6)
                top = H.js("%s ? %s.scrollTop : -1" % (pop, pop))
                if top <= 0:
                    bad.append((key, "%s didn't scroll the list (%r)" % (how, top)))
                if (width, where) in (("1440", "header"), ("390", "sheet")):
                    s12.shot_clip(H, "s14-picker-scrolled-%s-%s" % (where, width), ".combo-pop:popover-open", 4)
                H.key("Escape")
                H.close_dialogs()
        self.assertEqual(bad, [])
        self.assertNoErrors()

    def test_bulk_sprint_menu_grouped_and_scrolls(self):
        # leftovers-board-fixes-s12 (4): the bulk bar's Sprint menu is
        # grouped by milestone; with 28 open sprints it must scroll too.
        H.open("1440", "light", project=FLEET)
        H.js("document.querySelector('article.card[data-id=\"fleet--f-task-0\"] .card-title').focus()")
        H.key("x")
        H.wait("!document.getElementById('bulk-bar').hidden", what="bulk bar")
        H.click('#bulk-bar .bulk-act[data-kind="sprint"]')
        H.wait("!document.getElementById('bulk-menu').hidden", what="bulk Sprint menu")
        groups = H.js("[...document.querySelectorAll('#bulk-menu .bulk-group')].map(g => g.getAttribute('aria-label'))")
        cli = qa.run_pm(H, FLEET, "sprint", "list")
        order, _ = s13.expected_groups(cli, [s["name"] for s in cli["sprints"] if s["status"] != "closed"])
        want = [("Milestone " + g) if g != "No milestone" else "No milestone" for g in order]
        s12.shot_clip(H, "s14-bulk-sprint-menu-1440-light", "#bulk-menu", 4)
        sc = H.js("(() => { const m = document.getElementById('bulk-menu'); return [m.scrollHeight, m.clientHeight]; })()")
        moved = None
        if sc[0] > sc[1]:
            for _ in range(20):
                H.key("ArrowDown")
            moved = H.js("""(() => { const m = document.getElementById('bulk-menu'), a = document.activeElement;
              const r = a.getBoundingClientRect(), b = m.getBoundingClientRect(); return [m.scrollTop, r.top >= b.top - 1 && r.bottom <= b.bottom + 1]; })()""")
        H.key("Escape")
        H.key("Escape")
        self.assertEqual(groups, want)
        if moved is not None:
            self.assertTrue(moved[0] > 0 and moved[1], moved)
        self.assertNoErrors()


class PhoneHeader(Base):
    """qa-bug-phone-header-overflows-with-plugin-link re-test: at 390 the
    plugin link is a row of the Filters panel, never in the header row."""

    def setUp(self):
        super().setUp()
        # The bug's own setup: the example plugin hello alone (qa-panels
        # pushes a button into the header row by hand, which no plugin API
        # offers and the header's width rules don't cover).
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": False})

    def tearDown(self):
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})
        super().tearDown()

    def test_header_fits_and_link_is_a_filters_row(self):
        bad = {}
        for proj in (P, FLEET, s13.DUPS):
            for theme in qa.THEMES:
                key = "%s %s" % (proj, theme)
                H.open("390", theme, project=proj)
                f = H.js("""(() => { const vw = visualViewport.width; const past = [...document.querySelectorAll('header.top .bar *')]
                    .filter(n => { const r = n.getBoundingClientRect(); return r.width > 0 && r.right > vw + 0.5 && !n.closest('[hidden]'); })
                    .map(n => (n.id || n.className.baseVal || n.className) + ' ' + Math.round(n.getBoundingClientRect().right));
                  const nav = document.querySelector('a.plugin-nav'), row = document.querySelector('a.plugin-nav-row');
                  return {past: past, page: document.documentElement.scrollWidth, screen: vw,
                          navShown: !!nav && nav.getClientRects().length > 0, rowShown: !!row && row.getClientRects().length > 0}; })()""")
                probs = []
                if f["page"] > f["screen"] + 1 or f["past"]:
                    probs.append(("overflow", f))
                    s12.shot_clip(H, "s14-phone-header-%s-%s" % (proj, theme), "header.top", 0)
                if f["navShown"] or f["rowShown"]:
                    probs.append(("link in the closed header", f))
                H.click("#filters-toggle")
                time.sleep(0.3)
                g = H.js("""(() => { const row = document.querySelector('a.plugin-nav-row'), r = row && row.getBoundingClientRect();
                  return {shown: !!row && row.getClientRects().length > 0, rect: r ? [r.left, r.right, r.height] : null,
                          name: row ? row.textContent.trim() : null, page: document.documentElement.scrollWidth}; })()""")
                if not g["shown"] or g["name"] != "Hello" or g["rect"][1] > 391 or g["rect"][2] < 44 or g["page"] > 391:
                    probs.append(("Filters row", g))
                if (proj, theme) == (FLEET, "light"):
                    s12.shot_clip(H, "s14-phone-filters-hello-row-390-light", "header.top", 0)
                    H.click("a.plugin-nav-row")
                    try:
                        H.wait("location.pathname === '/hello'", what="/hello")
                    except qa.QAError:
                        probs.append(("the row didn't open /hello", H.js("location.pathname")))
                lib.close_filters(H)
                if probs:
                    bad[key] = probs
        self.assertEqual(bad, {})
        self.assertNoErrors()

    def test_dialogs_fit_at_390(self):
        H.open("390", "light", project=FLEET)
        H.js("document.querySelector('.lane-add').click()")
        H.wait("document.getElementById('create').open", what="New task")
        w = H.js("(() => { const r = document.getElementById('create').getBoundingClientRect(); return [r.left, r.right, document.documentElement.scrollWidth]; })()")
        H.close_dialogs()
        self.assertGreaterEqual(w[0], -1)
        self.assertLessEqual(w[1], 391)
        self.assertLessEqual(w[2], 391)


class PickerGroupNames(Base):
    """qa-bug-no-milestone-group-name-uppercase re-test."""

    def test_no_milestone_and_status_groups(self):
        H.open("1440", "light", project=FLEET)
        s13.open_combo(H, "sprint-combo")
        names = [n for _, role, n in s13.ax_listbox(H, "sprint-combo-list") if role == "group"]
        H.key("Escape")
        self.assertEqual(names[-1], "No milestone", names)
        # A project with sprints and no milestones: the status groups.
        c = H.conn()
        try:
            from pmtool import db
            if db.get_project(c, "nomile") is None:
                db.upsert_project(c, "nomile", goal="")
                for s in ("N1", "N2", "N3"):
                    db.add_sprint(c, "nomile", s, goal="")
                db.add_task(c, "nomile", "n-1", "A task", sprint="N1")
                db.start_sprint(c, "nomile", "N1")
                c.commit()
        finally:
            c.close()
        H.open("1440", "light", project="nomile")
        s13.open_combo(H, "sprint-combo")
        ax = s13.ax_listbox(H, "sprint-combo-list")
        H.key("Escape")
        names = [n for _, role, n in ax if role == "group"]
        print("status groups:", names, file=sys.stderr)
        self.assertTrue(names, ax)
        self.assertEqual([n for n in names if n.isupper()], [], names)


class Leftovers(Base):
    """leftovers-board-fixes-s12 (1)-(3) and leftovers-s14's board items."""

    # The search row's lines as tests/test_leftovers_s13.py counts them:
    # shown children (offsetParent, wider than 2 px) by their middle.
    SEARCH_ROW = """(() => { const r = document.getElementById('filter-row');
      const kids = [...r.children].filter(n => n.offsetParent && n.getBoundingClientRect().width > 2);
      const lines = [];
      kids.forEach(n => { const b = n.getBoundingClientRect(), c = (b.top + b.bottom) / 2;
        let l = lines.find(x => Math.abs(x.c - c) < 14); if (!l) lines.push(l = {c: c, ids: []}); l.ids.push(n.id || n.className.split(' ')[0]); });
      lines.sort((a, b) => a.c - b.c);
      return {lines: lines.map(l => l.ids), right: Math.max(...kids.map(n => n.getBoundingClientRect().right)),
              overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
              mod: document.querySelector('.views-btn').classList.contains('is-mod')}; })()"""

    def test_search_row_one_line_from_840_with_a_label(self):
        # leftovers-board-fixes-s12 (1): a modified view, a label picked
        # (the longest), every chip pressed: one line from 840 px (900 on
        # touch), two below, never past the edge; and with Simple view on.
        bad = []
        for width, touch in ((840, False), (904, False), (1024, False), (1440, False), (900, True), (904, True),
                             (1024, True), (800, False), (641, False)):
            for theme in qa.THEMES:
                H.view_size(width, 900, theme, touch)
                H.goto("/")
                time.sleep(0.4)
                H.js("""(() => { for (const c of document.querySelectorAll('#filter-row .chip')) if (c.getAttribute('aria-pressed') !== 'true') c.click();
                  const s = document.getElementById('filter-label'); const longest = [...s.options].map(o => o.value).sort((a, b) => b.length - a.length)[0];
                  s.value = longest; s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
                time.sleep(0.6)
                r = H.js(self.SEARCH_ROW)
                want = 1 if width >= (900 if touch else 840) else 2
                if len(r["lines"]) != want or r["overflow"] > 0 or r["right"] > width + 1:
                    bad.append((width, touch, theme, r))
                if (width, touch, theme) == (904, False, "light"):
                    s12.shot_clip(H, "s14-search-row-904-every-filter-light", "#filter-row", 4)
                if width >= 1024 and theme == "dark":
                    lib.toggle_by_key(H)
                    r2 = H.js(self.SEARCH_ROW)
                    if len(r2["lines"]) != 1 or r2["overflow"] > 0:
                        bad.append((width, touch, theme, "simple", r2))
                    lib.toggle_by_key(H)
                H.click("#filter-clear")
                time.sleep(0.3)
        self.assertEqual(bad, [])

    def click_at(self, frac):
        r = H.js("(() => { const r = document.getElementById('sprint-combo').getBoundingClientRect(); return [r.left, r.top + r.height / 2, r.width]; })()")
        x, y = r[0] + r[2] * frac, r[1]
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):
            H.cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left" if t != "mouseMoved" else "none",
                       clickCount=1 if t != "mouseMoved" else 0)
        time.sleep(0.5)
        return H.js("""(() => { const i = document.getElementById('sprint-combo'); return [i.getAttribute('aria-expanded'),
          i.selectionStart, i.selectionEnd, i.value.length, document.activeElement === i]; })()""")

    def escape_then_click(self, first, second, project):
        H.open("1440", "light", project=project)
        st = self.click_at(first)
        self.assertEqual(st[0], "true")
        H.key("Escape")
        time.sleep(0.4)
        self.assertEqual(H.js("document.activeElement.id"), "sprint-combo")
        st = self.click_at(second)
        H.key("Escape")
        return st

    def test_combobox_escape_then_click_elsewhere_selects_text(self):
        # leftovers-board-fixes-s12 (2): after Escape, a click on the
        # focused box (the pointer moved since the first click) reopens it
        # with its text selected.
        bad = []
        for project in (P, FLEET):
            for first, second in ((0.5, 0.3), (0.3, 0.5), (0.2, 0.8)):
                st = self.escape_then_click(first, second, project)
                if st[0] != "true" or (st[1], st[2]) != (0, st[3]) or not st[4]:
                    bad.append((project, first, second, st))
        self.assertEqual(bad, [])

    # Found by this QA: the same, but the second click lands where the first
    # one did (the pointer not moved: a click, Esc, a click again): the box
    # reopens with a caret at the click point, not the text selected, so
    # typing appends to "Board polish (active)". Both projects, every point
    # tried. qa-bug-combobox-reclick-same-point-no-select: fixed in
    # fixes-s14 (eeb0151, merged d9ba4f0); qa-s15-tidy removed the marker.
    def test_combobox_escape_then_click_same_point_selects_text(self):
        bad = []
        for project in (P, FLEET):
            for frac in (0.3, 0.5):
                st = self.escape_then_click(frac, frac, project)
                if (st[1], st[2]) != (0, st[3]):
                    bad.append((project, frac, st))
        print("same point:", bad, file=sys.stderr)
        self.assertEqual(bad, [])

    def test_network_error_has_no_prefix(self):
        H.open("1440", "light")
        lib.open_first_task(H)
        H.js("""(() => { window.__qaRealFetch = window.__qaRealFetch || window.fetch;
          window.fetch = function (input, init) { const m = ((init && init.method) || 'GET').toUpperCase();
            if (m !== 'GET') return Promise.reject(new TypeError('Failed to fetch')); return window.__qaRealFetch.apply(this, arguments); }; })()""")
        cur = H.js("document.getElementById('detail-priority').value")
        new = "P2" if cur != "P2" else "P1"
        H.js("(() => { const s = document.getElementById('detail-priority'); s.value = %s; s.dispatchEvent(new Event('change', {bubbles: true})); })()" % json.dumps(new))
        H.wait("!document.getElementById('notice').hidden || (document.getElementById('detail-error').textContent || '').trim()",
               timeout=15, what="an error")
        time.sleep(0.4)
        msgs = H.js("[document.getElementById('notice-text').textContent, document.getElementById('detail-error').textContent]")
        H.js("window.fetch = window.__qaRealFetch")
        H.close_dialogs()
        text = " ".join(m for m in msgs if m)
        print("network error:", msgs, file=sys.stderr)
        self.assertIn("Couldn't reach the board server", text)
        self.assertNotIn("Couldn't update", text)
        H.errors()

    def test_delete_empty_planned_sprint_on_the_board(self):
        # leftovers-planner-mode (1): pm sprint delete, and its board line.
        qa.run_pm(H, P, "sprint", "add", "QA s14 empty")
        H.open("1440", "light")
        s13.set_sprint(H, "s:QA s14 empty")
        H.wait("!document.getElementById('sprint-delete').hidden", what="Delete sprint line")
        s12.shot_clip(H, "s14-sprint-delete-line-1440-light", "#sprint-strip", 4)
        H.click('#sprint-delete [data-act="ask"]')
        self.assertEqual(H.js("document.activeElement.dataset.act"), "yes")
        H.key("Escape")
        time.sleep(0.2)
        self.assertEqual(H.js("document.activeElement.dataset.act"), "ask")
        H.click('#sprint-delete [data-act="ask"]')
        H.click('#sprint-delete [data-act="yes"]')
        H.wait("![...document.getElementById('sprint').options].some(o => o.value === 's:QA s14 empty')", what="sprint gone")
        names = [s["name"] for s in qa.run_pm(H, P, "sprint", "list")["sprints"]]
        self.assertNotIn("QA s14 empty", names)
        # The goal's sprint holds tasks: no Delete line there.
        s13.set_sprint(H, "s:" + GOAL_SPRINT)
        time.sleep(0.5)
        self.assertTrue(H.js("document.getElementById('sprint-delete').hidden"))
        self.assertNoErrors()


if __name__ == "__main__":
    unittest.main()
