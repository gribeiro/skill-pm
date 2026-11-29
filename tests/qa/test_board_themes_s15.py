"""QA of Sprint 15 on the board (qa-s15-themes): the 22 themes, the
gallery and try-before-you-pick, Mode vs Theme, the Simple view Ask the PM
button, and the Sprint 14 board bugs fixed in Sprint 15. Headless Chrome.

- ThemeFiles (no browser): scripts/contrast_check.py over every theme in
  both modes; the 22 themes listed; status colours tell apart (the
  product's groups, plus sprint health and danger, which its check leaves
  out); the Mode vs Theme wording in README.md, README_AGENTS.md and
  docs/design/themes.md (and docs/design/direction.md).
- EveryThemeInChrome: each of the 22 themes in Light (on an OS in dark),
  Dark (on an OS in light) and System (both OS schemes) at 390, 1024 and
  1440 px, on the board and on Settings > Board, switched in the page (no
  reload per theme: chrome-sweep-cost): no horizontal scroll, every colour
  token as the theme file says in that mode, fonts, corners and shadows
  applied as the file says, bundled fonts loaded, status colours apart as
  rendered; the page's computed text contrast (scripts/theme_audit.py's
  in-page audit) at 390, 1024 and 1440 in the pinned modes (theme_audit.py
  itself, run once by scripts/qa/s15_board_lib.py audit, covers System at
  1440 on every page); no flash on reload (the first paint with app.js held
  back, as tests/test_themes.py) for every theme in the three modes.
- Gallery: the cards (one per theme, the theme's real colours in each
  mode), fit at every width; try before you pick (hover, arrow keys),
  Escape, moving off, navigating away and reloading put the theme in use
  back; a pick (click, Enter, Space) is saved and survives a reload; it
  follows to another tab; the radiogroup's AX tree and keyboard.
- Wording: Settings group names, the command menu's Mode / Theme rows.
- SimpleViewAsk: simple-view-ask-button at 1024 / 1440 (header) and 390
  (floating button), light and dark, two themes.
- Sprint14Fixes: re-tests of the Sprint 14 board bugs fixed in Sprint 15.

Drives headless Chrome (one browser, --use-mock-keychain) over CDP against
a BoardServer on a temp PM_DB, PM_HOME and HOME on a free port
(scripts/qa/s15_board_lib.py). Skips without Chrome. Never touches the
real DB or the live board on port 8765.

Run from the repo root:
    python3 scripts/qa/s15_board_lib.py tests
    (or python3 -m unittest discover -s tests/qa -t . -p test_board_themes_s15.py)

Screenshots go to <tmp>/pm-qa-s15-themes/shots unless QA_SHOTS_DIR is set
(``s15_board_lib.py tests --shots DIR``); the committed ones are in
docs/qa/shots/sprint-15/themes/. Report: docs/qa/sprint-15/themes.md.
"""

import json
import pathlib
import re
import subprocess
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))
sys.path.insert(0, str(ROOT / "scripts"))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as s12  # noqa: E402
import s13_board_lib as s13  # noqa: E402
import s14_board_lib as s14  # noqa: E402
import s15_board_lib as lib  # noqa: E402

bs = qa.bs
H = None
P = lib.P
IDS = lib.theme_ids()
WELL_KNOWN = ("nord", "dracula", "solarized", "gruvbox", "catppuccin", "tokyo-night", "one-dark", "monokai",
              "rose-pine", "everforest")
MIN_DE = 15.0   # contrast_check.MIN_DELTA_E


def start():
    """The one browser and board, started by the first Chrome test (the
    file checks run without it)."""
    global H
    if H is None:
        if bs.find_chrome() is None:
            raise unittest.SkipTest(bs.chrome_missing_message())
        h = lib.Harness()
        h.__enter__()
        H = h
    return H


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.close()
        H = None


def page_errors():
    return [e for e in H.errors() if "favicon" not in e[1]]


class Base(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        start()

    def setUp(self):
        H.close_dialogs()
        H.errors()

    def tearDown(self):
        H.close_dialogs()
        try:
            H.os_scheme("light")
            H.reset_look()
        except Exception as e:  # noqa: BLE001
            H.notes.append(("reset_look", str(e)[:200]))

    def assertNoErrors(self):
        self.assertEqual(page_errors(), [], "page errors")


# ====================================================================== files

class ThemeFiles(unittest.TestCase):
    """No browser: the theme files, the contrast check, the docs."""

    def test_contrast_check_passes_every_theme_in_both_modes(self):
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "contrast_check.py")],
                              capture_output=True, text=True, timeout=120, cwd=str(ROOT))
        lines = proc.stdout.splitlines()
        fails = [ln for ln in lines if ln.startswith("FAIL")]
        per = dict(re.match(r"theme (\S+)\s+(\d+) checks, (\d+) failed", ln).group(1, 3)
                   for ln in lines if re.match(r"theme \S+\s+\d+ checks", ln))
        self.assertEqual(proc.returncode, 0, proc.stdout[-800:] + proc.stderr[-400:])
        self.assertEqual(fails, [])
        self.assertEqual(sorted(per), sorted(IDS))
        self.assertEqual({k for k, v in per.items() if v != "0"}, set())
        # Both modes are in the rows (the default theme's are all printed).
        for mode in ("light", "dark"):
            self.assertTrue(any(re.match(r"ok\s+default\s+%s " % mode, ln) for ln in lines), mode)
        # And per theme with --theme: every row in both modes.
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "contrast_check.py"), "--theme", "gruvbox"],
                              capture_output=True, text=True, timeout=120, cwd=str(ROOT))
        for mode in ("light", "dark"):
            self.assertGreater(len(re.findall(r"(?m)^ok\s+gruvbox\s+%s " % mode, proc.stdout)), 300, mode)

    def test_twenty_two_themes_each_listed_with_a_light_and_dark_version(self):
        from pmtool import themes
        rows = lib.listing()
        ids = [r["id"] for r in rows]
        self.assertEqual(len(rows), 22, ids)
        self.assertEqual(sorted(ids), sorted(IDS), "a theme file is left out of GET /api/themes (broken)")
        self.assertEqual(len({r["name"] for r in rows}), 22, "theme names are not unique")
        for tid in WELL_KNOWN:
            self.assertIn(tid, ids)
        for tid in themes.theme_ids():
            self.assertEqual(themes.problems(tid), [], tid)
            cols = lib.expected(tid)["colours"]
            self.assertNotEqual(cols["light"]["bg"], cols["dark"]["bg"], tid)
            for k in themes.REQUIRED:
                self.assertIn(k, lib.expected(tid)["own"], (tid, k))

    def test_well_known_palettes_credited_in_manifest_and_readme(self):
        agents = (ROOT / "README_AGENTS.md").read_text(encoding="utf-8")
        credits = agents.split("### Theme credits", 1)[1].split("\n### ", 1)[0]
        rows = {r["id"]: r for r in lib.listing()}
        for tid in WELL_KNOWN:
            r = rows[tid]
            self.assertTrue(r["credit"] and r["licence"] and r["author"], tid)
            self.assertIn("| %s |" % r["name"], credits, tid)
        originals = [t for t in IDS if t not in WELL_KNOWN and t not in ("default", "harbor")]
        self.assertEqual(len(originals), 10, originals)
        for tid in originals:
            self.assertEqual(rows[tid]["author"], "SkillPM", tid)
            self.assertIn("original", rows[tid]["licence"], tid)
            self.assertTrue(rows[tid]["description"], tid)

    def test_an_original_theme_meets_wcag_aaa_for_text(self):
        import contrast_check as cc
        aaa = []
        for tid in IDS:
            cols = lib.expected(tid)["colours"]
            low = min(cc.ratio(cols[m][fg], cols[m][bg]) for m in ("light", "dark")
                      for fg in ("fg", "muted") for bg in ("bg", "card", "lane"))
            if low >= 7.0:
                aaa.append((tid, round(low, 2)))
        print("AAA text themes:", aaa, file=sys.stderr)
        self.assertTrue([t for t, _ in aaa if t not in WELL_KNOWN], aaa)

    def test_lane_priority_and_danger_colours_tell_apart(self):
        bad = {}
        for tid in IDS:
            rows = [r for r in lib.static_status_pairs(tid, MIN_DE) if r[1] != "sprint health"]
            if rows:
                bad[tid] = rows
        self.assertEqual(bad, {})

    # Found by this QA: themes-well-known's done definition lists sprint
    # health among the status colours that must tell apart, but the
    # colour-difference check (contrast_check.DISTINCT) has no health group:
    # in Gruvbox "On track" (--accent on --accent-soft) and "At risk" (--p1
    # on --amber-soft) are the very same colours in both modes (Delta E 0),
    # and in Gloaming they are 12.6 (light) and 14.8 (dark), under the
    # 15 floor. qa-bug-sprint-health-colours-not-told-apart.
    def test_sprint_health_colours_tell_apart(self):
        bad = {}
        for tid in IDS:
            rows = [r for r in lib.static_status_pairs(tid, MIN_DE) if r[1] == "sprint health"]
            if rows:
                bad[tid] = rows
        print("sprint health under %g:" % MIN_DE, bad, file=sys.stderr)
        self.assertEqual(bad, {})

    def test_readmes_and_themes_doc_say_mode_and_theme(self):
        hits = lib.wording_hits(["README.md", "README_AGENTS.md", "docs/design/themes.md"])
        self.assertEqual(hits, [])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        # The README no longer says the mode is "in the header": the header's
        # switch gives way below 1280 px (qa-bug-docs-readme-pass2, fixed in
        # 0c23175; qa-s18-report updated this pin).
        self.assertIn("The **mode** (System / Light / Dark) is separate", readme)
        self.assertIn("It is in Settings > Board and the command menu", readme)
        self.assertIn('"Theme: next"', readme)
        self.assertIn("22 looks", readme)
        agents = (ROOT / "README_AGENTS.md").read_text(encoding="utf-8")
        self.assertIn('The UI says "Mode: Dark" and "Theme: Nord", never "dark theme"', agents)
        doc = (ROOT / "docs" / "design" / "themes.md").read_text(encoding="utf-8")
        self.assertIn('"Mode:\nSystem / Light / Dark" (group Mode', doc)
        self.assertIn("**theme** is\nalways the named theme, **mode** light or dark", doc)

    def test_leftovers_s15_docs_and_wording_items(self):
        # leftovers-s15-2 (3): one 'Anywhere' bullet in README_AGENTS.md's
        # keyboard shortcuts, none saying C opens the New task form.
        agents = (ROOT / "README_AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\*\*Anywhere", agents)), 1)
        self.assertIsNone(re.search(r"`C`[^.\n]{0,40}New task form", agents))
        # leftovers-s15-b-4 (2) and leftovers-s15-c-4 (1): singular 'needs'.
        req = (ROOT / "pmtool" / "static" / "requests.js").read_text(encoding="utf-8")
        self.assertIn('(n === 1 ? " needs you" : " need you")', req)
        squads = (ROOT / "pmtool" / "static" / "squads.js").read_text(encoding="utf-8")
        self.assertNotRegex(squads, r'n \+ " need you"')
        # leftovers-s15-b-4 (4): 660-simple-view.css's top comment lists the
        # Ask the PM button among what stays.
        css = (ROOT / "pmtool" / "static" / "css" / "660-simple-view.css").read_text(encoding="utf-8")
        self.assertIn("the Ask the PM button that stands in for", css.split("*/", 1)[0])

    # Found by this QA: docs/design/direction.md (the Header section and its
    # width table) still names the header's System / Light / Dark switch
    # after the theme, six times, against README_AGENTS.md's rule (the mode
    # is light or dark; the theme is the named look): it is the mode switch.
    # qa-bug-direction-md-calls-mode-switch-theme-swit.
    def test_direction_md_says_mode_switch(self):
        hits = lib.wording_hits(["docs/design/direction.md"])
        print("direction.md:", hits, file=sys.stderr)
        self.assertEqual(hits, [])


# ====================================================================== every theme

def modes_label(mode, os_scheme):
    return "%s (OS %s)" % (mode, os_scheme)


class EveryThemeInChrome(Base):

    def sweep(self, width, path):
        """Every theme x MODES on ``path`` at ``width``: overflow and the look."""
        H.open(width, "light", path=path)
        if path != "/":
            H.wait("document.querySelectorAll('.tg-card').length >= %d" % len(IDS), timeout=15, what="gallery")
        out = {"overflow": [], "look": [], "status": [], "kept": []}
        for tid in IDS:
            exp = lib.expected(tid)
            js = lib.measure_js(exp)
            for mode, os_scheme in lib.MODES:
                H.set_look(tid, mode, os_scheme)
                m = H.js(js)
                key = (width, path, tid, modes_label(mode, os_scheme))
                if m["name"] != tid:
                    out["kept"].append((key, m["name"]))
                if m["scrollW"] > m["vw"] + 1 or m["bodyW"] > m["vw"] + 1 or m["off"]:
                    out["overflow"].append((key, m["scrollW"], m["vw"], m["off"]))
                probs = lib.look_problems(exp, m, lib.effective(mode, os_scheme))
                if path == "/":
                    probs += ["nothing measured: %s" % k for k, v in m["applied"].items()
                              if v is None and k != "settingsRadius"]
                if probs:
                    out["look"].append((key, probs))
                pairs = lib.status_pairs(m, MIN_DE)
                if pairs:
                    out["status"].append((key, pairs))
        return out

    def check_sweep(self, out):
        for k in ("kept", "overflow", "look", "status"):
            with self.subTest(k):
                self.assertEqual(out[k][:8], [], "%s: %d problems" % (k, len(out[k])))

    def test_board_every_theme_and_mode_at_390(self):
        self.check_sweep(self.sweep("390", "/"))

    def test_board_every_theme_and_mode_at_1024(self):
        self.check_sweep(self.sweep("1024", "/"))

    def test_board_every_theme_and_mode_at_1440(self):
        self.check_sweep(self.sweep("1440", "/"))

    def test_settings_board_every_theme_and_mode_at_each_width(self):
        bad = {}
        for width in lib.WIDTHS:
            out = self.sweep(width, "/settings/board")
            # On Settings the board's cards and strip are not there: only
            # overflow, colours and body / heading fonts apply.
            out["look"] = [(k, [p for p in ps if not p.startswith(("card", "sprint strip", "cardShadow", "stripShadow"))])
                           for k, ps in out["look"]]
            out["look"] = [x for x in out["look"] if x[1]]
            for k, v in out.items():
                if v and k != "status":
                    bad.setdefault(k, []).extend(v)
        self.assertEqual({k: v[:6] for k, v in bad.items()}, {})

    def test_page_text_contrast_in_the_pinned_modes(self):
        import theme_audit
        found = []
        for width in ("390", "1024", "1440"):
            H.open(width, "light")
            for tid in IDS:
                for mode, os_scheme in (("light", "dark"), ("dark", "light")):
                    H.set_look(tid, mode, os_scheme)
                    res = H.js(theme_audit.AUDIT_JS % "null")
                    for f in res["findings"]:
                        if f["kind"] in theme_audit.WARN_KINDS:
                            continue
                        found.append((width, tid, mode, f["kind"], f["where"], f.get("text"), f["ratio"], f["need"],
                                      f.get("fg"), f.get("bg")))
        print("pinned-mode contrast findings:", len(found), found[:20], file=sys.stderr)
        self.assertEqual(found[:12], [])

    def test_no_flash_on_reload_every_theme_and_mode(self):
        H.open("1440", "light")
        bad = []
        url = H.base + "/?project=" + P
        for tid in IDS:
            exp = lib.expected(tid)
            for mode, os_scheme in (("system", "dark"), ("light", "dark"), ("dark", "light")):
                H.os_scheme(os_scheme)
                H.saved_pick(tid, mode)
                p = H.first_paint(url)
                eff = lib.effective(mode, os_scheme)
                want = {"name": None if tid == "default" else tid,
                        "scheme": "light dark" if mode == "system" else mode,
                        "body": lib.hex_rgb(exp["colours"][eff]["bg"]), "held": True}
                got = {k: p.get(k) for k in want}
                if got != want:
                    bad.append((tid, mode, os_scheme, got, want))
                time.sleep(0.3)
                after = H.js("document.documentElement.getAttribute('data-theme-name') || 'default'")
                if after != tid:
                    bad.append((tid, mode, os_scheme, "after the modules ran", after))
        self.assertEqual(bad, [])

    def test_shots_of_a_representative_set(self):
        # Contact-sheet style evidence for the report: four themes with
        # their own fonts and corners, in both modes, at phone and desktop.
        for width, tid, mode in (("1440", "greenbar", "dark"), ("1440", "foolscap", "light"),
                                 ("390", "sightline", "light"), ("390", "dracula", "dark"),
                                 ("1024", "fizz", "light"), ("1024", "gruvbox", "dark")):
            H.open(width, mode)
            H.set_look(tid, mode, mode)
            time.sleep(0.3)
            H.shot_top("s15-theme-%s-%s-%s" % (tid, width, mode), height=700, max_w=960)
        self.assertNoErrors()


# ====================================================================== gallery

def card(tid):
    return '.tg-card[data-theme-id="%s"]' % tid


GALLERY_JS = r"""(() => {
  const g = document.querySelector('.tg-grid'), vw = document.documentElement.clientWidth;
  const bg = (n, s) => { const x = n.querySelector(s); return x ? getComputedStyle(x).backgroundColor : null; };
  return {vw: vw, scrollW: document.documentElement.scrollWidth, grid: g ? Math.round(g.getBoundingClientRect().right) : null,
    cards: [...document.querySelectorAll('.tg-card')].map(c => ({id: c.dataset.themeId,
      name: c.querySelector('.tg-name').textContent, credit: c.querySelector('.tg-credit').textContent.trim(),
      desc: c.querySelector('.tg-desc').textContent.trim(),
      right: Math.round(c.getBoundingClientRect().right), wide: c.scrollWidth > c.clientWidth + 1,
      w: Math.round(c.getBoundingClientRect().width),
      checked: c.getAttribute('aria-checked'), tab: c.tabIndex, tag: c.querySelector('.tg-tag').textContent,
      trying: c.hasAttribute('data-trying'),
      mini: bg(c, '.tg-mini'), card: bg(c, '.tg-m-card'), lane: bg(c, '.tg-m-lane'), logo: bg(c, '.tg-m-logo'),
      p0: bg(c, '.tg-m-p0'), p1: bg(c, '.tg-m-p1'), p2: bg(c, '.tg-m-p2'), focus: bg(c, '.tg-m-focus'),
      you: bg(c, '.tg-m-you'), btn: bg(c, '.tg-m-btn'),
      radius: getComputedStyle(c.querySelector('.tg-mini')).borderTopRightRadius,
      font: getComputedStyle(c.querySelector('.tg-name')).fontFamily}))};
})()"""

STATE_JS = r"""(() => ({name: document.documentElement.getAttribute('data-theme-name') || 'default',
  own: localStorage.getItem('pm-theme-name'), status: (document.querySelector('.tg-status') || {}).textContent || '',
  focus: document.activeElement && document.activeElement.dataset ? (document.activeElement.dataset.themeId || document.activeElement.id || document.activeElement.tagName) : null,
  trying: [...document.querySelectorAll('.tg-card[data-trying]')].map(c => c.dataset.themeId),
  checked: [...document.querySelectorAll('.tg-card[aria-checked=true]')].map(c => c.dataset.themeId)}))()"""


class Gallery(Base):

    def open_gallery(self, width="1440", scheme="light"):
        H.open(width, scheme, path="/settings/board")
        H.wait("document.querySelectorAll('.tg-card').length >= %d" % len(IDS), timeout=15, what="gallery")
        time.sleep(0.3)

    def st(self):
        return H.js(STATE_JS)

    def hover(self, tid):
        x, y = H.center(card(tid))
        H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x - 10, y=y - 10)
        H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def mouse_off(self):
        H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=3, y=3)

    def test_cards_show_each_themes_real_colours_and_fit_every_width(self):
        bad, names = [], {r["id"]: r["name"] for r in lib.listing()}
        for width in ("390", "1024", "1440"):
            self.open_gallery(width)
            for mode, os_scheme in lib.MODES:
                H.set_look("default", mode, os_scheme)
                g = H.js(GALLERY_JS)
                eff = lib.effective(mode, os_scheme)
                if g["scrollW"] > g["vw"] + 1 or g["grid"] > g["vw"]:
                    bad.append((width, mode, os_scheme, "overflow", g["scrollW"], g["grid"], g["vw"]))
                self.assertEqual([c["id"] for c in g["cards"]], [r["id"] for r in lib.listing()])
                for c in g["cards"]:
                    exp = lib.expected(c["id"])
                    cols = exp["colours"][eff]
                    want = {"mini": cols["bg"], "card": cols["card"], "lane": cols["lane"], "logo": cols["accent"],
                            "p0": cols["p0"], "p1": cols["p1"], "p2": cols["p2"], "focus": cols["focus"],
                            "you": cols["you"], "btn": cols["accent"]}
                    got = {k: lib.rgb_hex(c[k]) for k in want}
                    if got != want:
                        bad.append((width, mode, os_scheme, c["id"], {k: (got[k], want[k]) for k in want if got[k] != want[k]}))
                    if c["right"] > g["vw"] or c["wide"] or c["w"] < 100:
                        bad.append((width, mode, c["id"], "card box", c["right"], c["wide"], c["w"]))
                    if c["name"] != names[c["id"]] or not c["credit"] or not c["desc"]:
                        bad.append((c["id"], c["name"], c["credit"], c["desc"][:20]))
                    r = exp["tokens"].get("radius-md", "6px")
                    if c["radius"] != (r if r.endswith("px") else "%spx" % r):
                        bad.append((width, c["id"], "mini radius", c["radius"], r))
            H.set_look("default", "system", "light")
            if width != "1024":
                H.shot_top("s15-gallery-%s-%s" % (width, "light"), height=900, max_w=960)
        self.open_gallery("1440", "dark")
        H.shot_top("s15-gallery-1440-dark", height=900, max_w=960)
        self.assertEqual(bad[:10], [])
        self.assertNoErrors()

    def test_hover_tries_a_theme_and_moving_off_puts_it_back(self):
        self.open_gallery()
        self.hover("nord")
        H.wait("document.documentElement.getAttribute('data-theme-name') === 'nord'", timeout=3, what="hover preview")
        st = self.st()
        H.shot_el("s15-gallery-trying-nord-1440-light", ".tg-field", max_w=960)
        self.assertEqual(st["trying"], ["nord"])
        self.assertEqual(st["checked"], ["default"])
        self.assertIn("Trying Nord", st["status"])
        self.assertIn(st["own"], (None, "default"))
        self.assertEqual(H.pref("board.theme-name"), "default")
        self.mouse_off()
        H.wait("!document.documentElement.hasAttribute('data-theme-name')", timeout=3, what="back to default")
        self.assertEqual(self.st()["trying"], [])
        self.assertEqual(H.pref("board.theme-name"), "default")

    # Found by this QA: while the mouse rests on a card the page shows
    # "Trying Nord. Click or Enter keeps it; Esc goes back to SkillPM.",
    # but Esc does nothing unless keyboard focus is inside the gallery
    # (theme-gallery.js handles Escape on the grid's keydown only); after a
    # click elsewhere on the page or with focus on the page, the theme
    # stays tried. qa-bug-gallery-esc-ignored-for-a-hover-preview.
    def test_escape_ends_a_hover_preview(self):
        self.open_gallery()
        H.js("document.activeElement && document.activeElement.blur()")
        self.hover("dracula")
        H.wait("document.documentElement.getAttribute('data-theme-name') === 'dracula'", timeout=3, what="hover preview")
        status = self.st()["status"]
        H.key("Escape")
        time.sleep(0.4)
        st = self.st()
        path = H.js("location.pathname")
        if st["name"] != "default":
            H.shot_el("s15-bug-gallery-esc-hover-1440-light", ".tg-field", max_w=960)
        self.mouse_off()
        print("hover + Esc:", status, st, path, file=sys.stderr)
        self.assertEqual((st["name"], path), ("default", "/settings/board"))

    def test_keyboard_only_arrows_try_enter_and_space_pick(self):
        self.open_gallery()
        order = [r["id"] for r in lib.listing()]
        # Tab from the control before the gallery lands on the checked card
        # (design-settings-gallery: the Mode group is the section's first
        # field now and the gallery its last, after the switches).
        H.js("(() => { const g = document.querySelector('.tg-grid');"
             " const all = [...document.querySelectorAll('#settings-board input, #settings-board button')]"
             ".filter(n => !n.disabled && n.offsetParent && (g.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_PRECEDING));"
             " all[all.length - 1].focus(); return 1; })()")
        H.key("Tab")
        st = self.st()
        self.assertEqual(st["focus"], "default")
        lib.press(H, "ArrowRight")
        time.sleep(0.6)
        st = self.st()
        self.assertEqual(st["focus"], order[1])
        self.assertEqual(st["name"], order[1], "focus on a card tries its theme")
        self.assertEqual(st["checked"], ["default"], "moving does not pick")
        H.key("Escape")
        time.sleep(0.3)
        st = self.st()
        self.assertEqual((st["name"], st["focus"], st["trying"]), ("default", order[1], []))
        # End, Home, ArrowDown by a row.
        lib.press(H, "End")
        time.sleep(0.2)
        self.assertEqual(self.st()["focus"], order[-1])
        lib.press(H, "Home")
        time.sleep(0.2)
        self.assertEqual(self.st()["focus"], order[0])
        cols = H.js("(() => { const c = [...document.querySelectorAll('.tg-card')]; const t = c[0].offsetTop; return c.filter(x => x.offsetTop === t).length; })()")
        H.key("ArrowDown")
        time.sleep(0.6)
        self.assertEqual(self.st()["focus"], order[cols])
        # Enter picks: checked, saved, announced; the tab stop follows.
        s12.press_enter(H)
        time.sleep(0.4)
        st = self.st()
        self.assertEqual((st["name"], st["checked"], st["own"]), (order[cols], [order[cols]], order[cols]))
        H.wait_pref("board.theme-name", order[cols])
        # Space picks another.
        lib.press(H, "ArrowRight")
        time.sleep(0.5)
        H.key(" ")
        time.sleep(0.4)
        st = self.st()
        self.assertEqual((st["name"], st["checked"]), (order[cols + 1], [order[cols + 1]]))
        H.wait_pref("board.theme-name", order[cols + 1])
        # Tab leaves the group in one step (roving tabindex).
        H.key("Tab")
        time.sleep(0.2)
        self.assertNotIn(self.st()["focus"], order)
        self.assertNoErrors()

    def test_radiogroup_ax_tree(self):
        self.open_gallery()
        names = [r["name"] for r in lib.listing()]
        ax = H.ax(".tg-grid")
        self.assertEqual((ax["self"]["role"], ax["self"]["name"]), ("radiogroup", "Theme"))
        self.assertEqual([r["name"] for r in ax["radios"]], names)
        self.assertEqual([r["name"] for r in ax["radios"] if r["checked"] == "true"], ["SkillPM"])
        self.assertEqual(len([r for r in ax["radios"] if r["checked"] == "false"]), 21)
        H.click(card("solarized"))
        time.sleep(0.4)
        ax = H.ax(".tg-grid")
        self.assertEqual([r["name"] for r in ax["radios"] if r["checked"] == "true"], ["Solarized"])
        self.assertEqual([r["name"] for r in ax["radios"] if r["focused"]], ["Solarized"])
        # The Mode group next to it: a group of three pressed buttons.
        mode = H.ax(".tg-mode .settings-theme")
        self.assertEqual((mode["self"]["role"], mode["self"]["name"]), ("group", "Mode"))
        self.assertEqual([(b["name"], b["pressed"]) for b in mode["buttons"]],
                         [("System", "true"), ("Light", "false"), ("Dark", "false")])
        H.click('.tg-mode [data-theme-choice="dark"]')
        time.sleep(0.3)
        mode = H.ax(".tg-mode .settings-theme")
        self.assertEqual([b["pressed"] for b in mode["buttons"]], ["false", "false", "true"])
        # The group names on the page.
        labels = H.js("[...document.querySelectorAll('#set-mode-label, #set-theme-name-label')].map(n => n.textContent)")
        self.assertEqual(sorted(labels), ["Mode", "Theme"])
        head = H.ax("#theme-switch")
        self.assertEqual((head["self"]["role"], head["self"]["name"]), ("group", "Mode"))

    def test_click_picks_and_survives_a_reload(self):
        self.open_gallery()
        H.click(card("everforest"))
        time.sleep(0.3)
        st = self.st()
        self.assertEqual((st["name"], st["checked"], st["own"]), ("everforest", ["everforest"], "everforest"))
        H.wait_pref("board.theme-name", "everforest")
        tag = H.js("document.querySelector(%s).querySelector('.tg-tag').textContent" % json.dumps(card("everforest")))
        self.assertEqual(tag, "In use")
        H.goto("/settings/board")
        H.wait("document.querySelectorAll('.tg-card').length >= %d" % len(IDS), timeout=15, what="gallery")
        st = self.st()
        self.assertEqual((st["name"], st["checked"]), ("everforest", ["everforest"]))
        H.goto("/")
        self.assertEqual(H.js("document.documentElement.getAttribute('data-theme-name')"), "everforest")

    def test_navigating_away_or_reloading_puts_the_saved_theme_back(self):
        out = {}
        for how in ("board link", "back", "reload", "command menu"):
            H.goto("/")
            self.open_gallery()
            H.focus(card("default"))
            lib.press(H, "ArrowRight")
            lib.press(H, "ArrowRight")
            tried = H.wait("document.documentElement.getAttribute('data-theme-name')", timeout=3, what="preview")
            if how == "board link":
                H.click("#nav-board")
            elif how == "back":
                H.js("history.back()")
            elif how == "reload":
                H.cdp.call("Page.reload")
                H.wait_rendered()
            else:
                H.key("k", "ctrl")
                H.wait("document.getElementById('cmdk').open", what="cmdk")
                # (No "Go to Board" off the board: qa-bug-cmdk-no-go-to-board-off-the-board.)
                H.type("Go to Squads")
                time.sleep(0.4)
                s12.press_enter(H)
            time.sleep(0.8)
            out[how] = (tried, H.js("document.documentElement.getAttribute('data-theme-name') || 'default'"),
                        H.js("location.pathname"))
        bad = {k: v for k, v in out.items() if v[1] != "default"}
        print("navigating away:", out, file=sys.stderr)
        self.assertEqual(bad, {})

    def test_the_choice_follows_to_another_tab(self):
        self.open_gallery()
        tab = lib.Tab(H, H.base + "/?project=" + P)
        try:
            # Its own OS scheme (a new target has no emulation: the host's).
            tab.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
            tab.wait("!!document.querySelector('#board .card')", 15)
            self.assertIsNone(tab.js("document.documentElement.getAttribute('data-theme-name')"))
            # A preview in tab 1 is not a choice: tab 2 stays.
            self.hover("monokai")
            H.wait("document.documentElement.getAttribute('data-theme-name') === 'monokai'", timeout=3, what="preview")
            time.sleep(0.6)
            self.assertIsNone(tab.js("document.documentElement.getAttribute('data-theme-name')"))
            H.click(card("monokai"))
            got = tab.wait("document.documentElement.getAttribute('data-theme-name') === 'monokai'", 6)
            self.assertTrue(got, "tab 2 did not follow the pick")
            bg = tab.js("getComputedStyle(document.body).backgroundColor")
            H.click('.tg-mode [data-theme-choice="dark"]')
            got = tab.wait("document.documentElement.getAttribute('data-theme') === 'dark'", 6)
            self.assertTrue(got, "tab 2 did not follow the mode")
            self.assertEqual(bg, lib.hex_rgb(lib.expected("monokai")["colours"]["light"]["bg"]))
            self.assertEqual(tab.js("getComputedStyle(document.body).backgroundColor"),
                             lib.hex_rgb(lib.expected("monokai")["colours"]["dark"]["bg"]))
        finally:
            tab.close()
            self.mouse_off()


# ====================================================================== wording

class CommandMenuWording(Base):

    def menu(self, text=None):
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        if text:
            H.type(text)
        time.sleep(0.5)
        return H.js("[...document.querySelectorAll('#cmdk .cmdk-group')].map(g => [(g.querySelector('.cmdk-head') || {}).textContent,"
                    " [...g.querySelectorAll('.cmdk-item')].map(i => [i.querySelector('.cmdk-label').textContent,"
                    " (i.querySelector('.cmdk-hint') || {}).textContent || ''])])")

    def rows(self, groups):
        return {label: (g, hint) for g, items in groups for label, hint in items}

    # Found by this QA: off the board (Settings, Inbox, ...) the command
    # menu has no "Go to Board" (cmdk.js onBoard is true on every view but
    # Squads); typing it, Enter runs the top match "Go to Inbox".
    # qa-bug-cmdk-no-go-to-board-off-the-board.
    def test_go_to_board_from_the_gallery(self):
        H.open("1440", "light", path="/settings/board")
        H.wait("document.querySelectorAll('.tg-card').length >= %d" % len(IDS), timeout=15, what="gallery")
        out = []
        for focus_card in (False, True):
            H.goto("/settings/board")
            H.wait("document.querySelectorAll('.tg-card').length >= %d" % len(IDS), timeout=15, what="gallery")
            if focus_card:
                H.focus(card("default"))
                lib.press(H, "ArrowRight")
                time.sleep(0.5)
            H.key("k", "ctrl")
            H.wait("document.getElementById('cmdk').open", what="cmdk")
            H.type("Go to Board")
            time.sleep(0.5)
            rows = H.js("[...document.querySelectorAll('#cmdk .cmdk-item')].slice(0, 4).map(n => [n.querySelector('.cmdk-label').textContent, n.getAttribute('aria-selected')])")
            q = H.js("document.getElementById('cmdk-q').value")
            if not focus_card:
                H.shot_el("s15-bug-cmdk-no-go-to-board-1440-light", "#cmdk .cmdk", max_w=960)
            s12.press_enter(H)
            time.sleep(0.8)
            out.append((focus_card, q, rows, H.js("location.pathname")))
        print("go to board:", out, file=sys.stderr)
        self.assertEqual([o[3] for o in out], ["/", "/"], out)

    def test_mode_and_theme_rows(self):
        H.open("1440", "light")
        rows = self.rows(self.menu())
        H.key("Escape")
        time.sleep(0.3)
        self.assertEqual(rows.get("Mode: Light", (None,))[0], "Mode")
        self.assertEqual(rows.get("Mode: Dark", (None,))[0], "Mode")
        self.assertNotIn("Mode: System", rows, "the mode in use is not offered")
        order = [r["name"] for r in lib.listing()]
        self.assertEqual(rows.get("Theme: next"), ("Theme", order[1]))
        self.assertEqual(rows.get("Theme: previous"), ("Theme", order[-1]))
        self.assertEqual(rows.get("Theme: show all themes"), ("Theme", "Settings"))
        self.assertEqual([k for k in rows if k.startswith("Theme: ") and k[7:] in order], [],
                         "no per-theme rows before typing (by design)")
        bad = [k for k in rows if re.match(r"(?i)theme: (light|dark|system)$", k) or re.match(r"(?i)mode: (?!system|light|dark)", k)]
        self.assertEqual(bad, [])
        for q, want in (("dark", "Mode: Dark"), ("nord", "Theme: Nord"), ("tokyo", "Theme: Tokyo Night")):
            rows = self.rows(self.menu(q))
            H.key("Escape")
            time.sleep(0.3)
            self.assertIn(want, rows, q)
            self.assertEqual([k for k in rows if re.match(r"(?i)theme: (light|dark|system)$", k)], [], q)
        # Theme: next applies and saves.
        self.menu("Theme: next")
        s12.press_enter(H)
        time.sleep(0.5)
        self.assertEqual(H.js("document.documentElement.getAttribute('data-theme-name')"), lib.listing()[1]["id"])
        H.wait_pref("board.theme-name", lib.listing()[1]["id"])
        # The default theme is a row too, now that another one is in use.
        rows = self.rows(self.menu("skillpm theme"))
        H.key("Escape")
        time.sleep(0.3)
        self.assertIn("Theme: SkillPM", rows)
        # Mode: Dark from the menu changes the mode, not the theme.
        self.menu("Mode: Dark")
        s12.press_enter(H)
        time.sleep(0.5)
        self.assertEqual(H.js("[document.documentElement.getAttribute('data-theme'), document.documentElement.getAttribute('data-theme-name')]"),
                         ["dark", lib.listing()[1]["id"]])
        H.shot_top("s15-cmdk-theme-rows-1440-dark", height=600, max_w=960)
        # Theme: show all themes: Settings > Board, focus on the theme in use.
        self.menu("show all themes")
        s12.press_enter(H)
        H.wait("document.activeElement && document.activeElement.classList.contains('tg-card')", timeout=8, what="gallery focus")
        self.assertEqual(H.js("document.activeElement.dataset.themeId"), lib.listing()[1]["id"])
        self.assertNoErrors()


# ====================================================================== Simple view Ask

ASK_JS = r"""(() => {
  const shown = n => !!n && n.getClientRects().length > 0 && getComputedStyle(n).visibility !== 'hidden';
  const b = document.getElementById('ask-head'), f = document.getElementById('new-task-fab');
  const bar = document.querySelector('header.top .bar'), vw = document.documentElement.clientWidth;
  const r = n => { const x = n.getBoundingClientRect(); return [Math.round(x.left), Math.round(x.top), Math.round(x.width), Math.round(x.height)]; };
  return {simple: document.documentElement.hasAttribute('data-simple'), head: shown(b), headRect: b && shown(b) ? r(b) : null,
          headInBar: !!b && b.parentNode === bar, headText: b ? b.textContent.trim() : null,
          fab: shown(f), fabRect: f && shown(f) ? r(f) : null, bar: bar ? r(bar) : null,
          display: b ? getComputedStyle(b).display : null, vw: vw, scrollW: document.documentElement.scrollWidth};
})()"""


class SimpleViewAsk(Base):

    def tearDown(self):
        H.close_dialogs()
        s14.put_pref(H, "board.simple", None)
        s14.put_pref(H, "board.simple", None, None)
        super().tearDown()

    def simple(self, on):
        s14.put_pref(H, "board.simple", True if on else None, None)
        s14.put_pref(H, "board.simple", None)

    def test_ask_button_in_the_header_at_1024_and_1440_and_floating_at_390(self):
        bad = []
        for tid in ("default", "greenbar"):
            for width in ("1440", "1024", "390"):
                for scheme in ("light", "dark"):
                    self.simple(True)
                    H.open(width, scheme)
                    H.set_look(tid, scheme, scheme)
                    H.wait("document.documentElement.hasAttribute('data-simple')", what="simple")
                    time.sleep(0.4)
                    a = H.js(ASK_JS)
                    key = (tid, width, scheme)
                    if a["scrollW"] > a["vw"] + 1:
                        bad.append((key, "overflow", a["scrollW"]))
                    if width == "390":
                        if a["head"] or not a["fab"]:
                            bad.append((key, "phone: header button %s, floating %s" % (a["head"], a["fab"])))
                        sel = "#new-task-fab"
                    else:
                        if not a["head"] or not a["headInBar"] or a["headText"] != "Ask the PM" or a["fab"]:
                            bad.append((key, a))
                        elif a["headRect"][3] < 24 or a["headRect"][1] + a["headRect"][3] > a["bar"][1] + a["bar"][3] + 1:
                            bad.append((key, "button outside the row or under 24 px", a["headRect"], a["bar"]))
                        sel = "#ask-head"
                    if (tid, scheme) in (("default", "light"), ("greenbar", "dark")):
                        H.shot_top("s15-simple-ask-%s-%s-%s" % (tid, width, scheme), height=320 if width != "390" else 844,
                                   max_w=960)
                    if not H.visible(sel):
                        continue
                    H.click(sel)
                    try:
                        H.wait("document.getElementById('ask') && document.getElementById('ask').open", timeout=4, what="Ask box")
                    except qa.QAError:
                        bad.append((key, "the Ask the PM box did not open"))
                        continue
                    H.key("Escape")
                    time.sleep(0.4)
                    foc = H.js("document.activeElement && document.activeElement.id")
                    if foc != sel[1:]:
                        bad.append((key, "focus after closing", foc))
        # Simple view off: no header button, the header as before.
        self.simple(False)
        H.open("1440", "light")
        a = H.js(ASK_JS)
        self.assertEqual((a["simple"], a["head"], a["display"]), (False, False, "none"))
        self.assertEqual(bad, [])

    def test_keyboard_name_and_shortcut(self):
        self.simple(True)
        H.open("1440", "light")
        H.wait("document.documentElement.hasAttribute('data-simple')", what="simple")
        ax = s14.ax_name(H, "#ask-head")
        self.assertEqual((ax["role"], ax["keyshortcuts"]), ("button", "c"))
        self.assertTrue(ax["name"].startswith("Ask the PM"), ax)
        # Tab reaches it; Enter opens; focus comes back.
        H.js("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0)")
        for _ in range(30):
            H.key("Tab")
            if H.js("document.activeElement.id") == "ask-head":
                break
        self.assertEqual(H.js("document.activeElement.id"), "ask-head")
        self.assertTrue(H.focused()["ring"], "no focus ring")
        s12.press_enter(H)
        H.wait("document.getElementById('ask').open", timeout=4, what="Ask box")
        H.key("Escape")
        time.sleep(0.4)
        self.assertEqual(H.js("document.activeElement.id"), "ask-head")


# ====================================================================== Sprint 14 bugs

class Sprint14Fixes(Base):
    """The Sprint 14 board bugs fixed in Sprint 15 (fixes-s14, d9ba4f0;
    leftovers-s15)."""

    def tearDown(self):
        H.close_dialogs()
        s14.put_pref(H, "board.simple", None)
        s14.put_pref(H, "board.simple", None, None)
        s14.put_pref(H, "board.display", None)
        s14.put_pref(H, "board.display", None, None)
        super().tearDown()

    def simple_on(self, width="1440", scheme="light"):
        H.open(width, scheme)
        s14.toggle_by_key(H)
        H.wait("document.documentElement.hasAttribute('data-simple')", what="simple")

    def test_simple_view_requests_command_shows_something_and_activity_is_not_offered(self):
        # qa-bug-simple-view-commands-open-hidden-panels. PM decision:
        # 'Show Activity' is not offered in Simple view, by design.
        self.simple_on()
        rows = s14.run_command(H, "Show requests to the PM")
        req = ask = None
        if "Show requests to the PM" in rows:
            req = self.requests_shown()
            ask = H.js("!!document.getElementById('ask') && document.getElementById('ask').open")
            H.shot_top("s15-s14fix-requests-command-simple-1440-light", height=500, max_w=960)
        H.close_dialogs()
        H.key("Escape")
        time.sleep(0.3)
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        H.type("activity")
        time.sleep(0.4)
        act_rows = H.js("[...document.querySelectorAll('#cmdk .cmdk-item .cmdk-label')].map(n => n.textContent)")
        H.key("Escape")
        offered = "Show requests to the PM" in rows
        self.assertTrue(not offered or req or ask, (rows[:6], req, ask))
        self.assertNotIn("Show Activity", act_rows)

    def requests_shown(self):
        return H.js("(() => { const p = document.getElementById('requests-panel'); return !!p && !p.hidden && p.getClientRects().length > 0; })()")

    # Found by this QA: run with a click on its row (not Enter), "Show
    # requests to the PM" opens nothing, Simple view on or off: the panel
    # is hidden again at once. qa-bug-cmdk-click-show-requests-does-nothing.
    def test_requests_command_by_click(self):
        out = {}
        for simple in (False, True):
            if simple:
                self.simple_on()
            else:
                H.open("1440", "light")
            H.key("k", "ctrl")
            H.wait("document.getElementById('cmdk').open", what="cmdk")
            H.type("Show requests to the PM")
            time.sleep(0.4)
            H.js("[...document.querySelectorAll('#cmdk .cmdk-item')].find(n => n.querySelector('.cmdk-label').textContent"
                 " === 'Show requests to the PM').setAttribute('data-qa-row', '1')")
            H.click('#cmdk .cmdk-item[data-qa-row="1"]')
            time.sleep(0.6)
            out[simple] = (self.requests_shown(), H.js("document.getElementById('requests-panel').hidden"))
            if not simple:
                H.shot_top("s15-bug-cmdk-click-requests-1440-light", height=420, max_w=960)
            H.close_dialogs()
            H.key("Escape")
            time.sleep(0.3)
        print("requests by click (simple off, on):", out, file=sys.stderr)
        self.assertEqual({k: v[0] for k, v in out.items()}, {False: True, True: True})

    def test_simple_view_popovers_keep_focus(self):
        # qa-bug-simple-view-popovers-lose-focus.
        self.simple_on()
        out = []
        for key, mods, pop in (("V", ("shift",), "display-pop"), ("v", (), "views-pop")):
            H.js("document.activeElement && document.activeElement.blur()")
            H.key(key, *mods)
            H.wait("!document.getElementById(%s).hidden" % json.dumps(pop), what=pop)
            r = H.js("(() => { const r = document.getElementById(%s).getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; })()" % json.dumps(pop))
            H.key("Escape")
            time.sleep(0.3)
            st = s14.state(H)
            out.append((pop, r, st["focus"], st["focusShown"]))
        bad = [o for o in out if o[2] in (None, "body") or not o[3] or (o[1][0] < 20 and o[1][1] < 20)]
        self.assertEqual(bad, [], out)

    def test_simple_view_owner_chip_hidden_and_needs_you_edge_kept(self):
        # qa-bug-simple-view-keeps-owner-stripe: PM decision, the purple
        # left edge on cards that need you stays in Simple view (it is not
        # an owner stripe); the owner chip is hidden.
        self.simple_on()
        st = s14.state(H)
        self.assertEqual(s14.extra_parts(st), [])
        edges = H.js("[...document.querySelectorAll('#board .card.you')].filter(c => c.getClientRects().length)"
                     ".map(c => [getComputedStyle(c).borderLeftWidth, getComputedStyle(c).borderLeftColor])")
        you = H.js("(() => { const d = document.createElement('div'); d.style.color = 'var(--you)'; document.body.append(d);"
                   " const c = getComputedStyle(d).color; d.remove(); return c; })()")
        self.assertTrue(edges)
        self.assertEqual({e[0] for e in edges}, {"3px"})
        self.assertEqual({e[1] for e in edges}, {you})

    def test_combobox_escape_then_click_same_point_selects_text(self):
        # qa-bug-combobox-reclick-same-point-no-select.
        bad = []
        for project in (P, s13.FLEET):
            for frac in (0.3, 0.5):
                H.open("1440", "light", project=project)
                st1 = self.click_at(frac)
                H.key("Escape")
                time.sleep(0.4)
                st = self.click_at(frac)
                H.key("Escape")
                if st1[0] != "true" or (st[1], st[2]) != (0, st[3]) or not st[4]:
                    bad.append((project, frac, st1, st))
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

    def test_cmdk_enter_runs_the_top_match(self):
        # qa-bug-cmdk-enter-runs-recent-not-top-match.
        H.open("1440", "light")
        s14.run_command(H, "Use compact cards", click_first=True)
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        H.type("Order by title")
        time.sleep(0.5)
        rows = H.js("[...document.querySelectorAll('#cmdk .cmdk-item')].map(n => [n.querySelector('.cmdk-label').textContent, n.getAttribute('aria-selected') === 'true'])")
        s12.press_enter(H)
        time.sleep(0.6)
        d = s14.display(H)
        self.assertEqual(rows[0], ["Order by title", True], rows[:5])
        self.assertEqual((d["density"], d["order"]), ("compact", "title"))


if __name__ == "__main__":
    unittest.main()
