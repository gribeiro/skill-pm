"""QA of Sprint 18's design pass in a real browser (qa-s18-design): every
surface the pass touched, as a regression risk. Headless Chrome, real key
and pointer events (conv-chrome-real-key-events).

- Surfaces: Board, the empty board, the sprint band pinned while the lanes
  scroll, task sheet, shortcuts dialog, command menu, Inbox, Triage,
  Knowledge list and entry, Settings and the theme gallery, Roadmap, the
  Requests panel with its wait lines, Ask the PM, Squads, the Sprint 19
  squad thread and Insights (as it is), at 390, 1024 and 1440 px, light
  and dark, in six themes (default, Gruvbox, Gloaming, Greenbar, Foolscap,
  Sightline; switched in the page, no reload per look): no horizontal
  overflow, no ellipsis that cuts a word, no " · " in the page text, one
  page-head rule, no CSS capitals, no page errors; the band stays in sight
  under the header while the lanes scroll; the empty board's two buttons
  work; wait lines read as sentences.
- Keyboard: on every surface at 390, 1024 and 1440, real Tab presses reach
  every focusable, each stop shows a ring (:focus-visible), focus never
  lands on something hidden; Chrome's AX tree has a name for every control
  and no name spelled in capitals.
- NamesVsBefore: the header's and board's controls (by id) keep a name
  against main before the design pass (573d087, served from git archive).
- HeaderSweep: the header rule (docs/design/direction.md, Header;
  conv-header-and-search-row) on every view at 320-640, 641-1023,
  1023/1024, 1279/1280, 1439/1440, 1599/1600 and 1920, mouse and touch, on
  a project with long names and three-digit counts and one without Triage
  items or requests: one row, never wider than the window, every control
  named, Inbox / Triage / Requests words all or none, no step taken in the
  fold range, a view link hidden only with every step taken and in order,
  the view links in the same place on every view.
- DocsVsBoard (no browser): UI words the docs quote that the board no
  longer shows.

Open bugs are expectedFailure tests named after the bug's slug.

Drives one headless Chrome (throwaway profile, --use-mock-keychain) over
CDP against a BoardServer on a temp HOME, PM_HOME, PM_DB, PM_SECRETS=file
and a free port (scripts/qa/s18_board_lib.py); the old board for the names
diff runs in a subprocess on its own temp env. Chrome checks need
PM_BROWSER_TESTS=1. Never touches the real DB or the live board on 8765.

    PM_BROWSER_TESTS=1 python3 -m unittest tests.qa.test_board_s18

Screenshots and s18-results.json go to <tmp>/pm-qa-s18-design/shots unless
QA_SHOTS_DIR is set; the committed ones are in docs/qa/shots/s18/.
Report: docs/qa/sprint-18/design.md.
"""

import json
import os
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))
sys.path.insert(0, str(ROOT / "scripts"))

import board_pages_qa as qa  # noqa: E402
import s18_board_lib as lib  # noqa: E402

bs = qa.bs
BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
H = None
OUT = {"surfaces": [], "keyboard": [], "header": [], "names": {}, "errors": []}
SHOT_BUDGET = [16]   # failure screenshots, at most
SEEN = set()         # findings already shot


def start():
    global H
    if H is None:
        if bs.find_chrome() is None:
            raise unittest.SkipTest(bs.chrome_missing_message())
        h = lib.Harness()
        h.__enter__()
        H = h
    return H


def save():
    """Merge this run's results into <shots>/s18-results.json (a run of one
    class keeps the others' results)."""
    where = os.environ.get("QA_RESULTS_DIR")
    path = pathlib.Path(where) if where else (H.out if H is not None else lib.shots_dir())
    path.mkdir(parents=True, exist_ok=True)
    path = path / "s18-results.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {}
    for k, v in OUT.items():
        if v:
            if k == "findings" and isinstance(old.get(k), dict):
                old[k].update(v)
            else:
                old[k] = v
    path.write_text(json.dumps(old, indent=1))


def tearDownModule():
    global H
    if H is not None:
        try:
            save()
        finally:
            for note in H.notes:
                print("note:", note, file=sys.stderr)
            H.close()
            H = None


def fail_shot(name):
    if SHOT_BUDGET[0] <= 0:
        return None
    SHOT_BUDGET[0] -= 1
    try:
        return str(H.shot_small("fail-" + name).name)
    except Exception:  # noqa: BLE001
        return None


def progress(msg):
    if os.environ.get("QA_PROGRESS"):
        print("  [s18] " + msg, file=sys.stderr, flush=True)


# The rebuilt Insights page probes what this board's pm can do with a GET
# of the reaction route, which answers 405 when the route exists (and 404
# on an older pm): pmtool/static/insights-react.js probe(), by design since
# insights-reactions (1422d61) and insights-page-2 (b4f89bf). Chrome logs
# that 405 as a failed resource load; it is not a page error.
_CAPS_PROBE = re.compile(r"status of 40[45]\b.*/api/insights/[^/\s]+/0/react\b")


def page_errors():
    return [e for e in H.errors() if "favicon" not in e[1] and "net::ERR" not in e[1]
            and not _CAPS_PROBE.search(e[1])]


# Known open bugs: (slug, category, regex over the finding's text). A
# finding that matches is the bug's own expectedFailure test's, not the
# generic test's.
KNOWN = [
]

# Fixed bugs: the same (slug, category, regex) rows, kept so each bug's own
# test still looks for its finding. They are no longer excused from the
# generic tests. Re-tested by qa-s18-report on main b1052dd.
FIXED = [
    # nav-room.js tried the links in their order and a narrower later link
    # still fit after an earlier one gave way: Knowledge went and Insights
    # (last, meant to give way first) stayed, 87 px further left; at 641 px
    # the current page's own link went and Hello stayed.
    ("qa-bug-nav-later-link-stays-after-one-gives-way", "header",
     r"shows after a hidden link|the current page's link \S+ is hidden"),
    ("qa-bug-nav-later-link-stays-after-one-gives-way", "places", r" 1024 touch: nav-insights at"),
    # On a phone the sprint strip's head line (the compact band) cut the
    # sprint's name with a CSS ellipsis: "Board poli…" of "Board polish".
    ("qa-bug-phone-sprint-name-cut-mid-word", "midword", r"h2#sprint-name \(text-overflow\)"),
    # One-line CSS ellipses in prose: the sprint update line at 1440
    # ("waiting on r…"), Triage's task name at 390 in Sightline.
    ("qa-bug-ellipsis-cuts-words-in-update-and-triage", "midword",
     r"span\.su-text \(text-overflow\)|span\.triage-task-name \(text-overflow\)"),
    # After the board's refetch on /squads (about 15 s) the qa-panels
    # plugin's main panel (board.onRender) showed above the Squads list and
    # its head moved 20 px down (qa-s18-tidy; since 3f7c022). Its own test:
    # SurfaceDetails.test_bug_plugin_board_panel_shows_on_squads.
    ("qa-bug-plugin-board-panel-shows-on-squads", "head",
     r"^squads \d+ \S+ \S+: head .* 44 px under the header|"
     r"above the odd ones: \{'squads': \['section\.qa-main-panel \d+'\]\}$"),
]


def unknown(findings, cat):
    return [f for f in findings if not any(c == cat and re.search(rx, f) for _, c, rx in KNOWN)]


def of_bug(findings, slug):
    rules = [(c, rx) for s, c, rx in KNOWN + FIXED if s == slug]
    return [f for f in findings if any(re.search(rx, f) for _, rx in rules)]


class Base(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        start()


# ---------------------------------------------------------------- surfaces

MATRIX = {}


def run_matrix():
    """Every surface x width x theme x mode, once."""
    if MATRIX:
        return MATRIX
    find = {"overflow": [], "midword": [], "dots": [], "caps": [], "head": [], "errors": [], "open": [], "pin": []}
    heads = {}
    for wname in ("1440", "1024", "390"):
        for name, title, opener, scope, is_page in lib.SURFACES:
            H.close_dialogs()
            H.size_name(wname, "light")
            H.errors()
            try:
                opener(H)
            except Exception as e:  # noqa: BLE001 (keep sweeping; the failure is a finding)
                find["open"].append("%s %s: could not open: %s" % (name, wname, str(e)[:200]))
                fail_shot("%s-%s-open" % (name, wname))
                continue
            for e in page_errors():
                find["errors"].append("%s %s: %s %s" % (name, wname, e[0], e[1][:200]))
            for theme in lib.THEMES:
                for mode in lib.MODES:
                    H.set_look(theme, mode, mode)
                    p = lib.probe(H)
                    for _ in range(3):
                        if not is_page or (p["head"] and p["head"]["above"] == 24):
                            break
                        # A page can still be settling after a theme switch
                        # (seen on /squads in Sightline): measure again.
                        time.sleep(1.5)
                        p = lib.probe(H)
                    pr = lib.problems(p)
                    tag = "%s %s %s %s" % (name, wname, theme, mode)
                    row = {"surface": name, "title": title, "width": wname, "theme": theme, "mode": mode,
                           "problems": pr, "head": p["head"], "pin": p["pin"], "cuts": p["cuts"]}
                    for cat in ("overflow", "midword", "dots", "caps"):
                        find[cat] += ["%s: %s" % (tag, x) for x in pr[cat]]
                    if is_page:
                        heads[(name, wname, theme, mode)] = p["head"]
                    if name == "band-pinned" and wname != "390":
                        pin = p["pin"]
                        if not pin or not pin["visible"] or not pin["under"] or pin["near"] > 40:
                            find["pin"].append("%s: band not pinned under the header: %r" % (tag, pin))
                    if theme == "default" and mode == "light":
                        row["shot"] = "%s-%s-%s.png" % (name, wname, mode)
                        H.shot_small("%s-%s-%s" % (name, wname, mode))
                    new = {re.sub(r"\d+", "N", x) for c in ("overflow", "midword", "dots") for x in pr[c]} - SEEN
                    if new and theme == "default":
                        SEEN.update(new)
                        row["fail_shot"] = fail_shot("%s-%s-%s-%s" % (name, wname, theme, mode))
                    OUT["surfaces"].append(row)
            H.set_look("default", "system", "light")
            progress("surface %s %s done" % (name, wname))
            for e in page_errors():
                find["errors"].append("%s %s (looks): %s %s" % (name, wname, e[0], e[1][:200]))
    # Page heads: the default look's exact rule, and one rule per look.
    for (name, wname, theme, mode), hd in list(heads.items()):
        tag = "%s %s %s %s" % (name, wname, theme, mode)
        if hd and name == "kb-entry" and hd["sub"] is None:
            # An entry keeps the Knowledge base head without the list's
            # sentence (the entry's own title follows): compared without it.
            hd = heads[(name, wname, theme, mode)] = dict(hd, sub="13px")
        if not hd:
            find["head"].append("%s: no page head" % tag)
            continue
        if hd["n"] != 1:
            find["head"].append("%s: %d page heads" % (tag, hd["n"]))
        if theme == "default" and (hd["size"], hd["weight"], hd["sub"], hd["above"]) != ("20px", "600", "13px", 24):
            find["head"].append("%s: head %s/%s, sentence %s, %s px under the header (want 20px/600, 13px, 24)"
                                % (tag, hd["size"], hd["weight"], hd["sub"], hd["above"]))
    for wname in ("1440", "1024", "390"):
        for theme in lib.THEMES:
            for mode in lib.MODES:
                looks = {}
                for (name, w2, t2, m2), hd in heads.items():
                    if (w2, t2, m2) == (wname, theme, mode) and hd:
                        looks.setdefault((hd["size"], hd["weight"], hd["sub"], hd["above"], hd["family"]), []).append(name)
                if len(looks) > 1:
                    odd = [n for k, ns in looks.items() if len(ns) < max(map(len, looks.values())) for n in ns]
                    find["head"].append("%s %s %s: page heads differ: %r; above the odd ones: %r" % (
                        wname, theme, mode, {"/".join(map(str, k[:4])): v for k, v in looks.items()},
                        {n: heads[(n, wname, theme, mode)].get("between") for n in odd}))
    MATRIX.update(find)
    OUT["findings"] = find
    save()
    return MATRIX


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Surfaces(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run_matrix()

    def test_every_surface_opens_without_page_errors(self):
        self.assertEqual(MATRIX["open"], [])
        self.assertEqual(unknown(MATRIX["errors"], "errors"), [])

    def test_no_horizontal_overflow(self):
        self.assertEqual(unknown(MATRIX["overflow"], "overflow"), [])

    def test_no_midword_ellipsis(self):
        self.assertEqual(unknown(MATRIX["midword"], "midword"), [])

    def test_no_middle_dots_in_page_text(self):
        self.assertEqual(unknown(MATRIX["dots"], "dots"), [])

    def test_page_heads_share_one_rule(self):
        self.assertEqual(unknown(MATRIX["head"], "head"), [])

    def test_no_css_capitals(self):
        self.assertEqual(unknown(MATRIX["caps"], "caps"), [])

    def test_sprint_band_pinned_while_lanes_scroll(self):
        self.assertEqual(unknown(MATRIX["pin"], "pin"), [])

    def test_bug_phone_sprint_name_cut_mid_word(self):
        """qa-bug-phone-sprint-name-cut-mid-word (fixed)"""
        self.assertEqual(of_bug(MATRIX["midword"], "qa-bug-phone-sprint-name-cut-mid-word"), [])

    def test_bug_ellipsis_cuts_words_in_update_and_triage(self):
        """qa-bug-ellipsis-cuts-words-in-update-and-triage (fixed)"""
        self.assertEqual(of_bug(MATRIX["midword"], "qa-bug-ellipsis-cuts-words-in-update-and-triage"), [])

    def test_matrix_is_complete(self):
        rows = {(r["surface"], r["width"], r["theme"], r["mode"]) for r in OUT["surfaces"]}
        want = len(lib.SURFACES) * 3 * len(lib.THEMES) * len(lib.MODES)
        self.assertGreaterEqual(len(lib.THEMES), 6)
        self.assertIn("gruvbox", lib.THEMES)
        self.assertIn("gloaming", lib.THEMES)
        self.assertEqual(len(rows), want, "surfaces that did not open: %r" % MATRIX["open"])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SurfaceDetails(Base):
    """Done definitions of single surfaces, at the three widths."""

    def setUp(self):
        H.close_dialogs()

    def test_bug_plugin_board_panel_shows_on_squads(self):
        """qa-bug-plugin-board-panel-shows-on-squads: on /squads only the
        Squads list shows in main .wrap, also after the board's refetch
        (watched for 30 s; the panel came at about 15 s on cd18a64)."""
        H.size_name("1024")
        lib.SURFACE["squads"][2](H)
        shown_js = ("[...document.querySelectorAll('main .wrap > *')].filter(n => n.getClientRects().length)"
                    ".map(n => n.id || String(n.className).split(' ')[0])")
        seen = set()
        end = time.monotonic() + 30
        while time.monotonic() < end:
            seen.update(H.js(shown_js))
            if len(seen) > 1:
                break
            time.sleep(1)
        self.assertEqual(sorted(seen), ["squads-view"])

    def test_empty_board_invitation_and_its_two_buttons(self):
        for wname in ("1440", "390"):
            with self.subTest(width=wname):
                H.size_name(wname)
                lib._empty(H)
                got = H.js("""(() => { const s = document.querySelector('.board-invite');
                  return { text: s.innerText, buttons: [...s.querySelectorAll('button')].map(b => b.textContent.trim()) }; })()""")
                self.assertIn("No tasks yet", got["text"])
                self.assertEqual(sorted(got["buttons"]), ["Ask the PM", "New task"])
                H.click(".board-invite button.primary")
                H.wait("(() => { const d = document.getElementById('ask'); return !!d && d.open; })()", what="Ask the PM")
                H.close_dialogs()
                time.sleep(0.3)
                H.click(".board-invite button:not(.primary)")
                H.wait("!!document.querySelector('dialog[open]')", what="New task dialog")
                self.assertIn(H.js("document.querySelector('dialog[open]').id"), ("create", "new-task", "add"))
                H.close_dialogs()

    def test_wait_lines_read_as_sentences(self):
        for opener in (lib._requests, lib._ask):
            for wname in ("1440", "1024", "390"):
                with self.subTest(surface=opener.__name__, width=wname):
                    H.close_dialogs()
                    H.size_name(wname)
                    opener(H)
                    H.wait("!!document.querySelector('.req-wait')", what="wait lines")
                    lines = H.js("[...document.querySelectorAll('.req-wait')].filter(n => n.getClientRects().length)"
                                 ".map(n => n.innerText.replace(/\\s+/g, ' ').trim())")
                    self.assertTrue(lines, "no wait line shows")
                    for ln in lines:
                        self.assertNotIn(" · ", ln)
                        self.assertRegex(ln, r"^[A-Z]")
                    self.assertTrue(any("Waiting for the PM" in ln or "PM" in ln for ln in lines), lines)
                    meta = H.js("[...document.querySelectorAll('.req-meta')].filter(n => n.getClientRects().length)"
                                ".map(n => n.textContent)")
                    for m in meta:
                        self.assertRegex(m, r"^#\d+, ")
                    H.close_dialogs()
                    if opener is lib._requests:
                        H.js("(() => { const b = document.getElementById('requests-toggle');"
                             " const p = document.getElementById('requests-panel'); if (p && !p.hidden && b) b.click(); return 1; })()")

    def requests_command(self, wname):
        H.size_name(wname)
        got = lib.requests_by_command(H)
        if not got["drawn"] and not got["ask"]:
            fail_shot("requests-command-%s" % wname)
        H.close_dialogs()
        H.js("(() => { const p = document.getElementById('requests-panel'); if (p && !p.hidden)"
             " document.getElementById('requests-toggle').click(); return 1; })()")
        return got

    def test_requests_command_shows_the_panel_with_a_mouse(self):
        for wname in ("1440", "1024"):
            with self.subTest(width=wname):
                got = self.requests_command(wname)
                self.assertTrue(got["open"] and got["drawn"] and got["focusDrawn"], got)

    def test_requests_command_on_a_phone(self):
        """qa-bug-phone-show-requests-command-does-nothing (fixed).
        The command menu's "Show requests to the PM" at 390 px: the panel
        hangs from a header button a phone does not show; the command must
        show the requests somewhere (the Ask the PM box carries them on a
        phone) and never leave focus on something not drawn."""
        got = self.requests_command("390")
        self.assertTrue((got["open"] and got["drawn"]) or got["ask"], got)
        self.assertTrue(got["focusDrawn"], got)

    def test_thread_marks_and_question_at_three_widths(self):
        for wname in ("1440", "1024", "390"):
            with self.subTest(width=wname):
                H.size_name(wname)
                lib._thread(H)
                text = H.js("document.getElementById('sq-thread').innerText")
                for want in ("Messages with squad web", "Do the nav before the footer.", "Keep the old footer links?"):
                    self.assertIn(want, text)
                self.assertNotIn(" · ", text)
                H.close_dialogs()


# ---------------------------------------------------------------- keyboard

KEYS = {"missed": [], "noring": [], "hidden": [], "unnamed": [], "capital": []}


def run_keyboard():
    if OUT["keyboard"]:
        return KEYS
    for wname in ("1440", "1024", "390"):
        for name, title, opener, scope, is_page in lib.SURFACES:
            H.close_dialogs()
            H.size_name(wname, "light")
            try:
                opener(H)
            except Exception as e:  # noqa: BLE001
                KEYS["missed"].append("%s %s: could not open: %s" % (name, wname, str(e)[:160]))
                continue
            if name == "requests" and wname == "390":
                scope = "#ask"   # on a phone the requests are in the Ask the PM box
            names = lib.ax_names(H, scope)
            walk = lib.tab_walk(H, scope)
            tag = "%s %s" % (name, wname)
            KEYS["missed"] += ["%s: not reached by Tab: %s" % (tag, d) for d in walk["missed"]]
            KEYS["noring"] += ["%s: no visible focus: %s" % (tag, d) for d in walk["noring"]]
            KEYS["hidden"] += ["%s: focus on something hidden: %s" % (tag, d) for d in walk["hidden"]]
            KEYS["unnamed"] += ["%s: no accessible name: %s" % (tag, d) for d in names["unnamed"]]
            KEYS["capital"] += ["%s: name in capitals: %s" % (tag, d) for d in names["capital"]]
            OUT["keyboard"].append({"surface": name, "width": wname, "stops": walk["cands"], "steps": walk["steps"],
                                    "missed": walk["missed"], "noring": walk["noring"], "hidden": walk["hidden"],
                                    "strays": walk.get("strays", []),
                                    "unnamed": names["unnamed"], "capital": names["capital"],
                                    "named": len(names["named"])})
            progress("keys %s %s: %d stops, %d presses" % (name, wname, walk["cands"], walk["steps"]))
            H.errors()
    OUT["keys"] = KEYS
    save()
    return KEYS


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Keyboard(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run_keyboard()

    def test_tab_reaches_every_control(self):
        self.assertEqual(unknown(KEYS["missed"], "missed"), [])

    def test_every_focus_stop_shows_a_ring(self):
        self.assertEqual(unknown(KEYS["noring"], "noring"), [])

    def test_focus_never_lands_on_something_hidden(self):
        self.assertEqual(unknown(KEYS["hidden"], "hidden"), [])

    def test_every_control_has_an_accessible_name(self):
        self.assertEqual(unknown(KEYS["unnamed"], "unnamed"), [])

    def test_no_accessible_name_in_capitals(self):
        self.assertEqual(unknown(KEYS["capital"], "capital"), [])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NamesVsBefore(Base):
    """The header's, search row's and sprint strip's controls (by id) on
    main before the design pass (573d087) and now, same seed
    (board_shots.seed, 30 tasks), no plugins: a control that is still there
    keeps a name."""
    BEFORE = "573d087"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.mkdtemp(prefix="pm-qa-s18-names-")
        lib.s15.refuse_real(cls.tmp)
        cls.boards = [lib.OldBoard(cls.BEFORE, cls.tmp), lib.OldBoard(None, cls.tmp)]
        for b in cls.boards:
            b.start()

    @classmethod
    def tearDownClass(cls):
        for b in cls.boards:
            b.stop()

    def names(self, board, wname):
        H.size_name(wname)
        H.cdp.call("Page.navigate", url=board.url + "/?project=demo")
        H.wait_rendered()
        H.wait("!!document.querySelector('#board .card')", what="cards")
        time.sleep(0.6)
        # Which code answered: the header's Squads summary (#summary) left
        # index.html in the page-heads pass.
        self.marks.append(H.js("!!document.getElementById('summary')"))
        return H.js(lib.ID_NAMES_JS)

    def test_controls_keep_their_names(self):
        res = {}
        self.marks = []
        for wname in ("1440", "390"):
            old, new = (self.names(b, wname) for b in self.boards)
            gone = sorted(set(old) - set(new))
            lost = sorted(k for k in old if old[k] and k in new and not new[k])
            changed = sorted("%s: %r -> %r" % (k, old[k], new[k]) for k in old
                             if k in new and new[k] and old[k].lower() != new[k].lower())
            res[wname] = {"before": len(old), "now": len(new), "gone": gone, "lost": lost, "changed": changed,
                          "new": sorted(set(new) - set(old))}
        OUT["names"] = res
        save()
        self.assertEqual(self.marks, [True, False, True, False], "the old board is not the old code")
        for wname, r in res.items():
            with self.subTest(width=wname):
                self.assertEqual(unknown(["%s %s" % (wname, k) for k in r["lost"]], "lost"), [])
                self.assertGreater(r["now"], 10)


# ---------------------------------------------------------------- header

HDR = {"rules": [], "places": []}


def run_header():
    if OUT["header"]:
        return HDR
    for project in (lib.LONG, lib.SOLO):
        for touch in (False, True):
            lefts = {}
            for view, path, ready in lib.VIEWS:
                path = path.replace("{squad}", lib.SQUAD_OF[project])
                tp = time.monotonic()
                H.close_dialogs()
                first = lib.SWEEP_WIDTHS[-1]
                H.size_px(first, 900, touch=touch, scheme="light")
                t0 = time.monotonic()
                progress("header %s %s: before %.1f s" % (project[:6], view, t0 - tp))
                try:
                    H.nav(path, project, ready, quick=True)
                    time.sleep(0.6)   # a poll and the fit after it
                except Exception as e:  # noqa: BLE001
                    HDR["rules"].append("%s %s %s: did not open: %s" % (project[:6], view, "touch" if touch else "mouse",
                                                                       str(e)[:120]))
                    continue
                for w in reversed(lib.SWEEP_WIDTHS):
                    H.size_px(w, 800 if w <= 640 else 900, touch=touch)
                    lib.settle_frame(H)
                    st = H.js(lib.HEADER_JS)
                    tag = "%s %s %d %s" % ("long" if project == lib.LONG else project, view, w,
                                           "touch" if touch else "mouse")
                    bad = lib.header_rules(st, w, touch)
                    HDR["rules"] += ["%s: %s" % (tag, b) for b in bad]
                    if bad and SHOT_BUDGET[0] > 0 and not any(tag.split()[:2] == f.split()[:2]
                                                               for f in HDR["rules"][:-len(bad)]):
                        fail_shot("header-%s-%s-%d-%s" % (tag.split()[0], view, w, "touch" if touch else "mouse"))
                    OUT["header"].append({"project": project, "view": view, "width": w, "touch": touch,
                                          "state": st, "bad": bad})
                    if st and w >= 1024:
                        for ln in st["links"]:
                            if ln["shown"]:
                                lefts.setdefault((w, ln["id"]), {})[view] = ln["left"]
                progress("header %s %s %s: %.0f s" % (project[:6], view, "touch" if touch else "mouse",
                                                      time.monotonic() - t0))
            for (w, link), by_view in sorted(lefts.items()):
                # 3 px: the current page's link is semibold, so the links
                # after it sit up to 2 px apart from one view to the next.
                if max(by_view.values()) - min(by_view.values()) > 3:
                    HDR["places"].append("%s %d %s: %s at %r" % ("long" if project == lib.LONG else project, w,
                                                                  "touch" if touch else "mouse", link, by_view))
    OUT["hdr"] = HDR
    save()
    return HDR


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class HeaderSweep(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run_header()

    def test_header_rule_at_every_width_on_every_view(self):
        self.assertEqual(unknown(HDR["rules"], "header"), [])

    def test_view_links_in_the_same_place_on_every_view(self):
        self.assertEqual(unknown(HDR["places"], "places"), [])

    def test_bug_nav_later_link_stays_after_one_gives_way(self):
        """qa-bug-nav-later-link-stays-after-one-gives-way: the last view
        link gives way first and the current page's link never does."""
        slug = "qa-bug-nav-later-link-stays-after-one-gives-way"
        self.assertEqual(of_bug(HDR["rules"] + HDR["places"], slug), [])

    def test_sweep_covers_the_boundaries(self):
        for w in (320, 640, 641, 1023, 1024, 1279, 1280, 1439, 1440, 1599, 1600):
            self.assertIn(w, lib.SWEEP_WIDTHS)
        rows = {(r["project"], r["view"], r["width"], r["touch"]) for r in OUT["header"]}
        self.assertEqual(len(rows), 2 * 2 * len(lib.VIEWS) * len(lib.SWEEP_WIDTHS))


# ---------------------------------------------------------------- docs

# (doc file, a string it quotes, what the board shows now). Filled from the
# grep in docs/qa/sprint-18/design.md, "Docs vs board".
DOC_STRINGS = [
    ("README.md", 'appear at the top of the line, with "Open sprint"',
     'roadmap-rows.js: a planned goal\'s link reads "Open on the board"'),
    ("README.md", "The **mode** (System / Light / Dark, in the header)",
     "the header's mode switch gives way below 1280 px with a mouse and on a crowded row; it is always in "
     "Settings > Board and the command menu's Mode rows"),
    ("README.md", "docs/design/shots/after/desk-light.png",
     "the hero shot predates pass 2: SPRINT STATS / NEEDS YOU capitals, 'running · run 1 · <1m', the burn-up open, "
     "a Review badge in the Review lane"),
    # The roadmap shot's row (docs/design/shots/roadmap/roadmap-desk-light.png)
    # is gone: the README keeps that path because the image was retaken
    # after pass 2 (qa-bug-docs-readme-pass2's fix), so the path alone no
    # longer says the doc is stale.
    ("README_AGENTS.md", "`Shift+V` opens the display options and `Ctrl+B` (`⌘B`) switches",
     "the shortcuts dialog lists /, Esc (clear the search), Shift+V, V and Ctrl+B under 'On the board', not "
     "'Anywhere'"),
    ("README_AGENTS.md", "the System / Light / Dark buttons at the right of the header (labelled \"Mode\"",
     "the header's mode switch is hidden from 641 to 1279 px with a mouse and gives way on a crowded row"),
    ("README_AGENTS.md", "- **Board:** the mode (System / Light / Dark) first, card density",
     "Settings > Board also has the Simple view switch (between card density and Show closed sprints)"),
    ("CONTRIBUTING.md", "Anywhere 10, On a card 20, Move menu 30",
     "the shortcuts dialog's sections include 'On the board' (15) and 'With cards selected' (25)"),
]


class DocsVsBoard(unittest.TestCase):
    """UI words in the docs that the board no longer shows (the list in
    docs/qa/sprint-18/design.md, "Docs vs board"): one bug per doc file."""

    def hits(self, doc):
        out = []
        for f, old, now in DOC_STRINGS:
            if f != doc:
                continue
            text = (ROOT / f).read_text(encoding="utf-8")
            for n, line in enumerate(text.splitlines(), 1):
                if old in line:
                    out.append("%s:%d says %r; the board shows %s" % (f, n, old, now))
        return out

    def test_board_still_matches_what_the_list_says(self):
        """The board side of each disagreement, read from the static files."""
        static = ROOT / "pmtool" / "static"
        self.assertIn('open.textContent = "Open on the board";', (static / "roadmap-rows.js").read_text())
        self.assertIn('title="On the board"', (static / "shortcuts" / "010-filter.html").read_text())
        self.assertIn('label: "Simple view"', (static / "settings-board.js").read_text())
        self.assertIn('"mode"', (static / "nav-room.js").read_text())

    def test_readme_matches_the_board(self):
        """qa-bug-docs-readme-pass2 (fixed)"""
        self.assertEqual(self.hits("README.md"), [])

    def test_readme_agents_matches_the_board(self):
        """qa-bug-docs-readme-agents-pass2 (fixed)"""
        self.assertEqual(self.hits("README_AGENTS.md"), [])

    def test_contributing_matches_the_board(self):
        """qa-bug-docs-contributing-shortcut-sections (fixed)"""
        self.assertEqual(self.hits("CONTRIBUTING.md"), [])

    def test_strings_are_listed(self):
        for f, old, now in DOC_STRINGS:
            self.assertTrue((ROOT / f).is_file(), f)


if __name__ == "__main__":
    unittest.main()
