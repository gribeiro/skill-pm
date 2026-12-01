"""QA of Sprint 10: Settings gaps, board prefs on the server, plain-text
transcripts, bug re-tests and the accessibility pass (qa-s10-board-pages).

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB (the
Sprint 9 harness in scripts/qa/board_pages_qa.py plus ``seed_s10``: QA
switch projects, plain-text and mixed worker logs). The prefs tests start a
SECOND Chrome with its own --user-data-dir against the same server. Skips
when Chrome is missing. Never touches the real DB or the live board on
port 8765; ``pm`` subprocesses get the temp PM_DB and no PM_AGENT.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_board_pages_s10.py'

Screenshots go to <tmp>/pm-qa-s10-pages/tests (kept after the run).
Tests marked expectedFailure are known open bugs; each names its slug.
"""

import json
import pathlib
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_pages_qa as qa  # noqa: E402

bs = qa.bs
H = None
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s10-pages" / "tests"
ALLOWED_STORAGE = {"/prefs.js", "/theme.js"}
# Settings > Board's own mode switch. The header's switch comes first in
# the page and, since 6e7227d (every view takes the Board's give-way
# steps), has given way at 1440 on /settings too (qa-s19-tidy).
SET_MODE = '.tg-mode [data-theme-choice="%s"]'


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = qa.Harness(out=SHOTS, extra_seed=qa.seed_s10)
    H.__enter__()
    qa.storage_spy(H)


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


def pump(h=None):
    """CDP events (network, console) are read only while a call waits for
    its reply: make one, so the lists are up to date."""
    (h or H).js("0")


def press_enter(h):
    """Enter as Chrome sends it from a keyboard (with its text, so a
    focused button gets its click); the harness's key() sends none."""
    base = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
            "nativeVirtualKeyCode": 13}
    h.cdp.call("Input.dispatchKeyEvent", type="keyDown", text="\r",
               unmodifiedText="\r", **base)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)
    time.sleep(0.15)


def wait_until(fn, timeout=10.0, what="condition"):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(0.2)
    raise AssertionError("timed out waiting for %s (last %r)" % (what, last))


def wait_text(h, sel, needle, timeout=10.0):
    return h.wait("(() => { const e = document.querySelector(%s); return !!e && "
                  "e.innerText.includes(%s); })()" % (json.dumps(sel), json.dumps(needle)),
                  timeout=timeout, what="%s to contain %r" % (sel, needle))


def global_pref(key):
    return qa.prefs_now(H).get("global", {}).get(key)


def project_pref(key, project=qa.PROJECT):
    return qa.prefs_now(H, project).get("overrides", {}).get(key)


def reset_prefs():
    """Back to the defaults (deletes the board prefs the tests set)."""
    for key in ("board.show-closed", "board.activity-rail", "board.burnup-open",
                "board.theme"):
        H.api("PUT", "/api/prefs", {"scope": "global", "key": key, "value": None})
    H.api("PUT", "/api/prefs", {"scope": "project", "project": qa.PROJECT,
                                "key": "board.display", "value": None})
    H.api("PUT", "/api/prefs", {"scope": "global", "key": "board.display", "value": None})


def checked(h, sel):
    return h.js("!!(document.querySelector(%s) || {}).checked" % json.dumps(sel))


def board_state(h):
    """What the board shows for the remembered choices."""
    return h.js(r"""(async () => {
      const d = (await import('/display.js')).getDisplay();
      const act = document.getElementById('activity').getBoundingClientRect();
      const bt = document.getElementById('burnup-toggle');
      return {theme: document.documentElement.getAttribute('data-theme') || 'system',
              density: document.getElementById('board').getAttribute('data-density') || '',
              displayDensity: d.density, group: d.group,
              showClosed: document.getElementById('closed-toggle').checked,
              closedListed: [...document.querySelectorAll('#sprint option, #sprint-picker [role=option]')]
                              .some(o => /Foundations/.test(o.textContent)),
              railHiddenClass: document.documentElement.classList.contains('activity-rail-hidden'),
              railOnScreen: act.width > 0 && act.left < innerWidth && act.right <= innerWidth + 1
                            && getComputedStyle(document.getElementById('activity')).visibility !== 'hidden',
              burnupOpen: bt ? bt.getAttribute('aria-expanded') : null,
              burnupBodyHidden: document.getElementById('burnup-body').hidden};
    })()""")


class Base(unittest.TestCase):
    path = "/"

    def setUp(self):
        H.close_dialogs()
        H.goto(self.path, "1440", "light")
        H.errors()

    def tearDown(self):
        H.close_dialogs()

    def assertNoErrors(self, h=None):
        errs = [e for e in (h or H).errors() if "favicon" not in e[1]]
        self.assertEqual(errs, [], "page errors")


# ---------------------------------------------------------------- settings-gaps

class TestSettingsQASwitch(Base):
    """settings-gaps: the QA switch calls the same code as pm project set --qa."""
    path = "/settings"

    def qa_box(self, project):
        H.goto("/settings", "1440", "light", project=project)
        H.wait("!!document.getElementById('set-qa') && !document.getElementById('set-qa').disabled",
               what="QA switch enabled")

    def toggle(self):
        before = checked(H, "#set-qa")
        H.click("#set-qa")
        H.wait("(() => { const s = document.querySelector('.settings-qa .settings-state');"
               " return s && /^Saved/.test(s.textContent); })()", what="QA Saved")
        self.assertNotEqual(checked(H, "#set-qa"), before)
        return H.text(".settings-qa .settings-state")

    def squad_shape(self, project):
        r = qa.squad_row(H, project)
        return None if r is None else {k: r[k] for k in ("name", "goal", "scope") if k in r}

    def test_on_off_creates_squad_like_cli(self):
        self.qa_box(qa.PROJECT)
        self.assertFalse(checked(H, "#set-qa"))
        self.assertIsNone(qa.squad_row(H, qa.PROJECT))
        self.assertIn("created when you turn QA on", H.text(".settings-qa-facts"))
        # On: the board creates the squad ...
        state = self.toggle()
        self.assertEqual(state, "Saved. Created squad qa.")
        H.shot("settings-qa-on-1440-light")
        ui = qa.project_show(H, qa.PROJECT)["qa"]
        # ... exactly as the CLI does for its twin project.
        cli_set = qa.run_pm(H, qa.CLI_TWIN, "project", "set", "--qa")
        self.assertTrue(cli_set["qa"]["created_squad"])
        cli = qa.project_show(H, qa.CLI_TWIN)["qa"]
        self.assertEqual(ui, cli)
        self.assertEqual(ui, {"enabled": True, "squad": "qa", "scope": qa.DEFAULT_QA_SCOPE,
                              "squad_exists": True})
        self.assertEqual(self.squad_shape(qa.PROJECT), self.squad_shape(qa.CLI_TWIN))
        self.assertIn("tests/qa/**", H.text(".settings-qa-facts"))
        # Off: the squad stays, like --no-qa.
        self.toggle()
        ui = qa.project_show(H, qa.PROJECT)["qa"]
        qa.run_pm(H, qa.CLI_TWIN, "project", "set", "--no-qa")
        self.assertEqual(ui, qa.project_show(H, qa.CLI_TWIN)["qa"])
        self.assertFalse(ui["enabled"])
        self.assertTrue(ui["squad_exists"])
        # On again: adopted, not created twice.
        self.assertEqual(self.toggle(), "Saved")
        self.assertTrue(qa.project_show(H, qa.PROJECT)["qa"]["enabled"])
        self.assertEqual(len([1 for r in [qa.squad_row(H, qa.PROJECT)] if r]), 1)
        # The switch reads the DB after a reload.
        self.qa_box(qa.PROJECT)
        self.assertTrue(checked(H, "#set-qa"))
        self.assertNoErrors()

    def test_on_adopts_existing_squad_like_cli(self):
        before = self.squad_shape(qa.ADOPT)
        self.qa_box(qa.ADOPT)
        self.assertIn("custom/qa/**", H.text(".settings-qa-facts"))
        self.assertEqual(self.toggle(), "Saved")
        H.shot("settings-qa-adopt-1440-light")
        self.assertEqual(self.squad_shape(qa.ADOPT), before)  # scope and goal kept
        cli_set = qa.run_pm(H, qa.ADOPT_CLI, "project", "set", "--qa")
        self.assertFalse(cli_set["qa"]["created_squad"])
        ui = qa.project_show(H, qa.ADOPT)["qa"]
        self.assertEqual(ui, qa.project_show(H, qa.ADOPT_CLI)["qa"])
        self.assertEqual(ui["scope"], qa.ADOPT_SCOPE)
        self.assertNoErrors()


class TestSettingsBoardOptions(Base):
    """settings-gaps: burn-up fold, Activity rail default and card density
    each take effect on the board."""
    path = "/settings/board"

    def tearDown(self):
        super().tearDown()
        reset_prefs()

    def test_controls_present(self):
        H.wait("!!document.getElementById('set-burnup')", what="burn-up option (plugin)")
        for sel in ("#set-show-closed", "#set-activity-rail", "#set-burnup",
                    '[data-density-choice="compact"]', '[data-density-choice="comfortable"]',
                    SET_MODE % "dark"):
            self.assertTrue(H.visible(sel), sel)
        H.shot("settings-board-1440-light")
        self.assertNoErrors()

    def test_density_takes_effect(self):
        H.click('[data-density-choice="compact"]')
        self.assertEqual(H.attr('[data-density-choice="compact"]', "aria-pressed"), "true")
        wait_until(lambda: (project_pref("board.display") or {}).get("density") == "compact",
                   what="board.display density saved")
        H.goto("/", "1440", "light")
        self.assertEqual(board_state(H)["density"], "compact")
        H.shot("board-compact-1440-light")
        # The Display popover shows the same choice (one setter, one state).
        H.click("#display-btn")
        H.wait("!document.getElementById('display-pop').hidden", what="display pop")
        self.assertTrue(H.js("document.querySelector('input[name=display-density][value=compact]').checked"))
        H.key("Escape")

    def test_activity_rail_takes_effect(self):
        H.goto("/", "1440", "light")
        self.assertTrue(board_state(H)["railOnScreen"], "rail shown by default at 1440")
        H.goto("/settings/board", "1440", "light")
        self.assertTrue(checked(H, "#set-activity-rail"))
        H.click("#set-activity-rail")
        wait_until(lambda: global_pref("board.activity-rail") is False, what="rail pref")
        H.goto("/", "1440", "light")
        st = board_state(H)
        self.assertTrue(st["railHiddenClass"])
        self.assertFalse(st["railOnScreen"], st)
        H.shot("board-rail-off-1440-light")
        # The header's Activity button still opens it as a drawer.
        H.click("#activity-toggle")
        H.wait("document.getElementById('activity-toggle').getAttribute('aria-expanded') === 'true'",
               what="drawer open")
        H.key("Escape")

    def test_burnup_fold_takes_effect(self):
        # Folded until opened (pass-2.md section 7): open it here first.
        H.goto("/", "1440", "light")
        H.wait("!document.getElementById('burnup').hidden", what="burn-up shown")
        self.assertEqual(board_state(H)["burnupOpen"], "false")
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        self.assertFalse(checked(H, "#set-burnup"))
        H.click("#set-burnup")
        wait_until(lambda: global_pref("board.burnup-open") is True, what="burn-up opened")
        H.goto("/", "1440", "light")
        H.wait("!document.getElementById('burnup').hidden", what="burn-up shown")
        self.assertEqual(board_state(H)["burnupOpen"], "true")
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        self.assertTrue(checked(H, "#set-burnup"))
        H.click("#set-burnup")
        wait_until(lambda: global_pref("board.burnup-open") is False, what="burn-up pref")
        H.goto("/", "1440", "light")
        H.wait("!document.getElementById('burnup').hidden", what="burn-up shown")
        st = board_state(H)
        self.assertEqual(st["burnupOpen"], "false")
        self.assertTrue(st["burnupBodyHidden"])
        # Folding on the board shows in Settings (the module's getter).
        H.click("#burnup-toggle")
        wait_until(lambda: global_pref("board.burnup-open") is True, what="unfold saved")
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        self.assertTrue(checked(H, "#set-burnup"))

    def test_show_closed_takes_effect(self):
        H.click("#set-show-closed")
        wait_until(lambda: global_pref("board.show-closed") is True, what="show-closed pref")
        H.goto("/", "1440", "light")
        st = board_state(H)
        self.assertTrue(st["showClosed"])
        # The header checkbox off -> Settings follows (its setter, not DOM).
        H.click("#closed-toggle")
        wait_until(lambda: global_pref("board.show-closed") is False, what="header toggle saved")
        H.goto("/settings/board", "1440", "light")
        self.assertFalse(checked(H, "#set-show-closed"))


# ---------------------------------------------------------------- prefs

class TestPrefsTwoBrowsers(unittest.TestCase):
    """board-prefs-server: two separate Chrome profiles on one server share
    the choices; only prefs.js and theme.js touch localStorage."""

    @classmethod
    def setUpClass(cls):
        H.close_dialogs()
        reset_prefs()
        cls.B = qa.Browser(H, "b")
        cls.B.__enter__()
        qa.storage_spy(cls.B)

    @classmethod
    def tearDownClass(cls):
        cls.B.__exit__(None, None, None)
        H.js("localStorage.removeItem('pm-theme')")
        reset_prefs()

    def storage_calls(self, h):
        rep = qa.storage_report(h)
        bad = [c for c in rep["calls"] if c["file"] not in ALLOWED_STORAGE]
        return rep, bad

    def test_1_choices_follow_to_other_browser(self):
        A, B = H, self.B
        B.goto("/", "1440", "light")
        self.assertEqual(board_state(B)["theme"], "system")
        A.goto("/settings/board", "1440", "light")
        A.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        A.click(SET_MODE % "dark")
        A.click('[data-density-choice="compact"]')
        A.click("#set-show-closed")
        A.click("#set-activity-rail")
        A.click("#set-burnup")
        # Display options: group by priority in the Display popover.
        A.goto("/", "1440", "light")
        A.click("#display-btn")
        A.wait("!document.getElementById('display-pop').hidden", what="display pop")
        A.js("(() => { const s = document.getElementById('display-group'); s.value = 'priority';"
             " s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        A.key("Escape")
        wait_until(lambda: (global_pref("board.theme"), global_pref("board.show-closed"),
                            global_pref("board.activity-rail"), global_pref("board.burnup-open"),
                            (project_pref("board.display") or {}).get("density"),
                            (project_pref("board.display") or {}).get("group"))
                   # The burn-up starts folded (pass-2.md section 7), so the
                   # click unfolds it.
                   == ("dark", True, False, True, "compact", "priority"),
                   timeout=15, what="all prefs saved")
        a = board_state(A)
        A.shot("prefs-browser-a-1440")
        # The other browser, reloaded.
        B.cdp.call("Page.reload", ignoreCache=True)
        B.wait_rendered()
        time.sleep(1.0)
        b = board_state(B)
        B.shot("prefs-browser-b-1440")
        for k in ("theme", "density", "group", "showClosed", "railHiddenClass", "burnupOpen"):
            self.assertEqual(b[k], a[k], k)
        self.assertEqual((b["theme"], b["density"], b["group"], b["showClosed"],
                          b["railHiddenClass"], b["burnupOpen"]),
                         ("dark", "compact", "priority", True, True, "true"))
        # Settings > Board in B shows the same switches.
        B.goto("/settings/board", "1440", "light")
        B.wait("!!document.getElementById('set-burnup')", what="burn-up switch B")
        self.assertEqual([checked(B, s) for s in ("#set-show-closed", "#set-activity-rail", "#set-burnup")],
                         [True, False, True])
        self.assertEqual(B.attr('[data-density-choice="compact"]', "aria-pressed"), "true")

        # And back: B turns options back, A sees them after a reload.
        B.click("#set-show-closed")
        B.click("#set-activity-rail")
        B.click('[data-density-choice="comfortable"]')
        wait_until(lambda: (global_pref("board.show-closed"), global_pref("board.activity-rail"),
                            (project_pref("board.display") or {}).get("density"))
                   == (False, True, "comfortable"), timeout=15, what="B's prefs saved")
        A.goto("/", "1440", "light")
        a2 = board_state(A)
        self.assertEqual((a2["showClosed"], a2["railHiddenClass"], a2["density"]),
                         (False, False, ""))
        errs = [e for e in A.errors() + B.errors() if "favicon" not in e[1]]
        self.assertEqual(errs, [])

    def test_2_theme_is_per_device_with_shared_default(self):
        # B followed A's Dark (no pick of its own). A pick in B is B's own;
        # A keeps its own pick; a brand-new browser starts with the latest.
        A, B = H, self.B
        B.goto("/settings/board", "1440", "light")
        B.click(SET_MODE % "light")
        wait_until(lambda: global_pref("board.theme") == "light", what="theme pref light")
        A.goto("/", "1440", "light")
        self.assertEqual(board_state(A)["theme"], "dark")  # A's own pick
        C = qa.Browser(H, "c")
        with C:
            C.goto("/", "1440", "dark")
            self.assertEqual(board_state(C)["theme"], "light")

    def test_3_only_prefs_and_theme_touch_localstorage(self):
        report = {}
        for name, h in (("a", H), ("b", self.B)):
            h.goto("/", "1440", "light")
            # Use the board: open a sheet, the command menu, Display.
            h.open_task("qa-comments")
            h.key("Escape")
            h.key("k", "ctrl")
            h.wait("document.getElementById('cmdk').open", what="cmdk")
            h.key("Escape")
            # The mode, where it always is: Settings > Board (the header's
            # switch gives way on a crowded row, nav-room.js "mode").
            h.goto("/settings/board", "1440", "light")
            h.wait("!!document.querySelector(%s)" % json.dumps(SET_MODE % "system"), what="mode switch")
            h.click(SET_MODE % "system")
            h.close_dialogs()
            rep, bad = self.storage_calls(h)
            report[name] = rep["keys"]
            self.assertTrue(rep["calls"], "the spy saw no localStorage calls")
            self.assertEqual(bad, [], "localStorage used outside prefs.js/theme.js")
            for page in ("/settings/board", "/triage", "/squads", "/settings/models"):
                h.goto(page, "1440", "light")
                rep, bad = self.storage_calls(h)
                self.assertEqual(bad, [], page)
        print("localStorage keys:", report, file=sys.stderr)
        # The display and views caches are prefs.js's readLocal/writeLocal
        # first-paint copies (display.js, views.js); the spy above shows
        # prefs.js writes them. The Sprint 9 keys are gone.
        caches = ("pm-local-board:display", "pm-local-board:views")
        for keys in report.values():
            self.assertFalse([k for k in keys if k.startswith("pm-local-board:") and
                              k not in caches],
                             "pre-prefs keys left: %s" % keys)
            self.assertLessEqual(set(keys), {"pm-prefs", "pm-theme"} | set(caches), keys)

    def test_4_old_local_values_migrated_once(self):
        # A browser that still has pre-prefs localStorage values (Sprint 9)
        # moves them into prefs on its first load and drops the old keys.
        reset_prefs()
        D = qa.Browser(H, "d")
        with D:
            D.goto("/", "1440", "light")
            D.js("localStorage.clear(); localStorage.setItem('pm-local-board:show-closed', '1');"
                 " localStorage.setItem('pm-local-board:burnup', 'closed');"
                 " localStorage.setItem('pm-local-board:activity-rail', 'hidden')")
            D.cdp.call("Page.reload", ignoreCache=True)
            D.wait_rendered()
            wait_until(lambda: (global_pref("board.show-closed"), global_pref("board.burnup-open"),
                                global_pref("board.activity-rail")) == (True, False, False),
                       timeout=15, what="migrated prefs")
            left = D.js("Object.keys(localStorage).filter(k => k.startsWith('pm-local-board:')"
                        " && k !== 'pm-local-board:display' && k !== 'pm-local-board:views')")
            self.assertEqual(left, [])
        reset_prefs()


# ---------------------------------------------------------------- transcripts

class TestTranscriptsPlainLogs(Base):
    """transcripts-plain-logs: plain and mixed logs render readably, also
    while the file grows."""

    def joined(self):
        return "\n".join(r["text"] for r in qa.tx_rows(H))

    def assertClean(self, text):
        self.assertNotIn("\x1b", text)
        self.assertNotIn("[32m", text)
        self.assertNotIn("[0m", text)
        self.assertNotIn(qa.SECRETS["openai"], text)

    def test_api_counts_no_skipped(self):
        for slug in ("qa-tx-plain", "qa-tx-plain-live", "qa-tx-mixed"):
            status, body = H.api("GET", "/api/transcript/%s/%s" % (qa.PROJECT, slug))
            self.assertEqual(status, 200, (slug, body))
            self.assertGreater(body["counts"].get("output", 0), 0, slug)
            self.assertNotIn(qa.SECRETS["openai"], json.dumps(body), slug)
            self.assertFalse(body.get("skipped"), (slug, body.get("skipped")))

    def test_cards_have_transcript_button(self):
        H.goto("/", "1440", "light")
        for slug in ("qa-tx-plain", "qa-tx-plain-live", "qa-tx-mixed"):
            H.wait("!!document.querySelector(%s)" % json.dumps(H.card_sel(slug) + " .tx-chip"),
                   what="Transcript button on " + slug)

    def test_plain_log_readable_with_exit(self):
        qa.open_transcript(H, "qa-tx-plain")
        rows = qa.tx_rows(H)
        H.shot("tx-plain-1440-light")
        text = self.joined()
        self.assertTrue(any(r["tag"] == "Output" for r in rows), rows)
        for needle in ("codex v0.9 starting", "Reading AGENTS.md", "Ran 6 tests", "OK",
                       "Progress: 100%"):
            self.assertIn(needle, text)
        self.assertNotIn("Progress: 10%", text)
        self.assertClean(text)
        self.assertTrue(rows[-1]["tag"].startswith("Exit"), rows[-1])
        self.assertIn("status 1", rows[-1]["text"])
        self.assertNoErrors()

    def test_plain_log_grows_while_open(self):
        qa.open_transcript(H, "qa-tx-plain-live")
        self.assertIn("Ran 6 tests", self.joined())
        qa.grow_plain(H.facts["tx10"]["plain_live"], n=3, start=200)
        H.wait("document.querySelector('#transcript').innerText.includes('plain line 202')",
               timeout=25, what="grown plain lines")
        time.sleep(4)  # the open block closes after the GAP
        text = self.joined()
        self.assertEqual(text.count("plain line 200"), 1, "a grown line shown twice")
        qa.grow_plain(H.facts["tx10"]["plain_live"], n=2, start=210)
        H.wait("document.querySelector('#transcript').innerText.includes('plain line 211')",
               timeout=25, what="second growth")
        H.shot("tx-plain-live-grown-1440-light")
        self.assertClean(self.joined())
        self.assertNoErrors()

    def test_mixed_log_readable_and_grows(self):
        qa.open_transcript(H, "qa-tx-mixed")
        rows = qa.tx_rows(H)
        text = self.joined()
        tags = {r["tag"] for r in rows}
        self.assertIn("Output", tags)
        self.assertTrue(tags - {"Output"}, "the JSON lines are parsed too: %s" % tags)
        for needle in ("Runner banner", "PATH has no node", "Reading the task and the board files.",
                       "retrying fetch"):
            self.assertIn(needle, text)
        self.assertClean(text)
        H.shot("tx-mixed-1440-light")
        qa.grow_mixed(H.facts["tx10"]["mixed"], start=300)
        H.wait("(() => { const t = document.querySelector('#transcript').innerText;"
               " return t.includes('plain line 300') && t.includes('JSON line 301'); })()",
               timeout=25, what="mixed growth")
        H.shot("tx-mixed-grown-1440-light")
        self.assertNoErrors()


# ---------------------------------------------------------------- re-tests

class TestRetestedBugs(Base):

    def tearDown(self):
        super().tearDown()
        reset_prefs()

    def test_settings_board_density_through_prefs_api(self):
        # qa-bug-settings-board-no-density: fixed by settings-gaps (f19fb8d)
        # and board-prefs-server (d02899f).
        H.goto("/settings/board", "1440", "light")
        H.cdp.call("Network.enable")
        H.cdp.requests.clear()
        H.click('[data-density-choice="compact"]')
        H.click("#set-show-closed")
        wait_until(lambda: pump() or [u for m, u in H.cdp.requests
                                      if m == "PUT" and "/api/prefs" in u],
                   what="PUT /api/prefs")
        H.cdp.call("Network.disable")
        wait_until(lambda: global_pref("board.show-closed") is True, what="show closed saved")
        wait_until(lambda: (project_pref("board.display") or {}).get("density") == "compact",
                   what="density saved")
        txt = H.text("#settings-board, [data-section=board], main")
        self.assertNotIn("Kept in this browser", txt)
        H.shot("retest-settings-board-1440-light")

    def test_squad_strip_sprint_name_390(self):
        # qa-bug-squad-strip-sprint-name-390: fixed in qa-fixes-s9-b (53ef29c).
        for theme in ("light", "dark"):
            H.goto("/squad/web", "390", theme)
            H.wait("!!document.getElementById('sprint-name') &&"
                   " document.getElementById('sprint-name').textContent.length > 0", what="strip")
            w, sw, text = H.js("(() => { const e = document.getElementById('sprint-name');"
                               " return [e.clientWidth, e.scrollWidth, e.textContent]; })()")
            H.shot("retest-squad-web-390-%s" % theme)
            self.assertGreaterEqual(w / float(sw), 0.5, (theme, w, sw, text))

    def test_no_404_opening_task_without_runs(self):
        # detail-sheet-logs-a-404-console-error-for-every: fixed in
        # qa-fixes-s9-b (53ef29c).
        for width in ("1440", "390"):
            H.goto("/", width, "light")
            H.cdp.call("Network.enable")
            H.cdp.requests.clear()
            H.cdp.responses.clear()
            H.errors()
            H.open_task("qa-no-runs")
            time.sleep(1.5)
            pump()
            self.assertTrue(H.cdp.requests, "the network log saw nothing")
            asked = [u for m, u in H.cdp.requests if "/api/transcript/" in u and "qa-no-runs" in u]
            bad = [r for r in H.cdp.responses if r[0] >= 400]
            errs = [e for e in H.errors() if "favicon" not in e[1]]
            H.cdp.call("Network.disable")
            H.close_dialogs()
            self.assertEqual(asked, [], width)
            self.assertEqual(bad, [], width)
            self.assertEqual(errs, [], width)

    def test_no_404_task_with_runs_but_no_transcript(self):
        # Edge of the same bug: qa-comments has a run, but no transcript.
        H.cdp.call("Network.enable")
        H.cdp.responses.clear()
        H.errors()
        H.open_task("qa-comments")
        time.sleep(1.5)
        pump()
        bad =[r for r in H.cdp.responses if r[0] >= 400]
        errs = [e for e in H.errors() if "favicon" not in e[1]]
        H.cdp.call("Network.disable")
        self.assertEqual(bad, [])
        self.assertEqual(errs, [])


class TestAutoRefreshIdle(Base):
    """Regression found in Sprint 10 QA: an idle board must be safe for
    stale.js to reload (board-auto-refresh)."""

    # Was expectedFailure for qa-bug-auto-refresh-idle-blocked-by-sprint-
    # combo; fixed in qa-fixes-s10-a (merged 973c47a), re-tested by
    # qa-s10-report.
    def test_idle_board_is_safe_to_reload(self):
        H.goto("/", "1440", "light")
        time.sleep(4.5)  # stale.js's idle time with no input
        self.assertEqual(H.js("window.pmBoardRefresh.safeReason()"), "")


# ---------------------------------------------------------------- matrix

class TestPageMatrixS10(unittest.TestCase):
    """The new and changed surfaces at 390/1024/1440 in light and dark."""

    def setUp(self):
        H.close_dialogs()

    def test_settings_board(self):
        for row in qa.probe_s10_matrix(H):
            with self.subTest(width=row["width"], theme=row["theme"]):
                self.assertEqual(qa.layout_problems(row["layout"], row["width"]), [])
                self.assertEqual([e for e in row["errors"] if "favicon" not in e[1]], [])

    def test_settings_project_qa_row(self):
        for width, *_ in qa.WIDTHS:
            for theme in qa.THEMES:
                with self.subTest(width=width, theme=theme):
                    H.goto("/settings", width, theme)
                    H.wait("!!document.getElementById('set-qa')", what="qa row")
                    H.js("document.getElementById('set-qa').scrollIntoView({block: 'center'})")
                    time.sleep(0.2)
                    H.shot("settings-qa-%s-%s" % (width, theme))
                    self.assertEqual(qa.layout_problems(H.layout(), width), [])

    def test_transcript_viewer_plain(self):
        for width, *_ in qa.WIDTHS:
            for theme in qa.THEMES:
                with self.subTest(width=width, theme=theme):
                    H.close_dialogs()
                    H.goto("/", width, theme)
                    qa.open_transcript(H, "qa-tx-plain")
                    H.shot("tx-plain-%s-%s" % (width, theme))
                    self.assertEqual(qa.layout_problems(H.layout(), width), [])
                    H.close_dialogs()


# ---------------------------------------------------------------- a11y

FOCUS_EXTRA = r"""(() => { const e = document.activeElement;
  return e ? (e.id || e.getAttribute('data-density-choice') || e.getAttribute('data-theme-choice') || '') : ''; })()"""


class TestAccessibilityS10(Base):

    def walk(self, path, n=45):
        H.goto(path, "1440", "light")
        H.js("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0)")
        H.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=1, y=1, button="left", clickCount=1)
        H.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=1, y=1, button="left", clickCount=1)
        seq = []
        for _ in range(n):
            H.key("Tab")
            f = H.focused()
            f["key"] = H.js(FOCUS_EXTRA)
            if f["desc"] == "body" and seq:
                # Past the last control focus leaves the page (to the
                # browser's own UI); the next Tab must come back to the top.
                # (The walk starts after a click at the top left, so it
                # begins after the skip link; the wrap lands on it.)
                H.key("Tab")
                first = H.focused()
                self.assertNotEqual(first["desc"], "body", "Tab does not come back to the page")
                self.assertLess(first.get("y", 0) if "y" in first else 0, 200)
                break
            seq.append(f)
        self.assertEqual([i for i, f in enumerate(seq) if f["desc"] == "body"], [], "focus lost")
        self.assertEqual([f["desc"] for f in seq if not f.get("name")], [], "unnamed")
        self.assertEqual([f["desc"] for f in seq if not f.get("ring")], [], "no focus ring")
        print("tab order %s (%d stops): %s" % (path, len(seq), [f["key"] or f["desc"] for f in seq]),
              file=sys.stderr)
        return [f["key"] for f in seq]

    def test_tab_reaches_settings_board_controls(self):
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        keys = self.walk("/settings/board")
        for k in ("dark", "compact", "set-show-closed", "set-activity-rail", "set-burnup"):
            self.assertIn(k, keys)
        order = [keys.index(k) for k in ("dark", "compact", "set-show-closed", "set-activity-rail", "set-burnup")]
        self.assertEqual(order, sorted(order), "Tab order follows the page: %s" % keys)

    def test_tab_reaches_qa_switch(self):
        keys = self.walk("/settings", n=60)
        self.assertIn("set-qa", keys)

    def test_keyboard_operates_board_options(self):
        H.goto("/settings/board", "1440", "light")
        H.focus("#set-show-closed")
        H.key(" ")
        self.assertTrue(checked(H, "#set-show-closed"))
        wait_until(lambda: global_pref("board.show-closed") is True, what="space saves")
        H.key(" ")
        wait_until(lambda: global_pref("board.show-closed") is False, what="space again")
        H.focus('[data-density-choice="compact"]')
        press_enter(H)
        self.assertEqual(H.attr('[data-density-choice="compact"]', "aria-pressed"), "true")
        H.focus('[data-density-choice="comfortable"]')
        H.key(" ")
        self.assertEqual(H.attr('[data-density-choice="comfortable"]', "aria-pressed"), "true")
        reset_prefs()

    def ax_named(self):
        out = []
        for n in H.ax_nodes():
            if n.get("ignored"):
                continue
            props = {p["name"]: (p.get("value") or {}).get("value") for p in n.get("properties", [])}
            out.append(((n.get("role") or {}).get("value"),
                        ((n.get("name") or {}).get("value") or "").strip(), props))
        return out

    def test_ax_settings_controls(self):
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-burnup')", what="burn-up switch")
        missing, roles = qa.ax_problems(H)
        self.assertEqual(missing, [])
        self.assertIn("main", roles)
        nodes = self.ax_named()
        boxes = {name for role, name, _ in nodes if role == "checkbox"}
        for want in ("Show closed sprints", "Show the Activity rail on wide screens",
                     "Show the burn-up graph"):
            self.assertTrue(any(want in b for b in boxes), (want, boxes))
        groups = {name for role, name, _ in nodes if role == "group"}
        # Since the theme gallery (theme-gallery.js) the System / Light /
        # Dark group is named "Mode" and "Theme" is the gallery's
        # radiogroup (updated by qa-s15-tidy).
        self.assertTrue({"Mode", "Card density"} <= groups, groups)
        radiogroups = {name for role, name, _ in nodes if role == "radiogroup"}
        self.assertIn("Theme", radiogroups)
        pressed = [(name, p.get("pressed")) for role, name, p in nodes
                   if role == "button" and name in ("Comfortable", "Compact")]
        self.assertEqual(len(pressed), 2, pressed)
        self.assertTrue(all(v in ("true", "false", True, False) for _, v in pressed), pressed)
        H.goto("/settings", "1440", "light")
        H.wait("!document.getElementById('set-qa').disabled", what="qa switch")
        missing, _ = qa.ax_problems(H)
        self.assertEqual(missing, [])
        boxes = {name for role, name, _ in self.ax_named() if role == "checkbox"}
        self.assertTrue(any("QA at sprint end" in b for b in boxes), boxes)

    def test_ax_transcript_viewer_plain(self):
        qa.open_transcript(H, "qa-tx-plain")
        missing, roles = qa.ax_problems(H)
        self.assertEqual(missing, [])
        self.assertIn("dialog", roles)

    def test_escape_closes_viewer_display_and_sheet(self):
        opener = H.card_sel("qa-tx-plain") + " .card-title"
        qa.open_transcript(H, "qa-tx-plain")
        H.key("Escape")
        H.wait("!document.getElementById('transcript').open", what="viewer closed")
        H.click("#display-btn")
        H.wait("!document.getElementById('display-pop').hidden", what="display pop")
        H.key("Escape")
        H.wait("document.getElementById('display-pop').hidden", what="display closed")
        self.assertTrue(H.js("document.activeElement && document.activeElement.id === 'display-btn'"),
                        H.focused())
        H.open_task("qa-no-runs")
        H.key("Escape")
        H.wait("!document.getElementById('detail').open", what="sheet closed")
        self.assertTrue(H.js("document.activeElement.matches(%s)" % json.dumps(
            H.card_sel("qa-no-runs") + " .card-title")), H.focused())
        del opener

    def test_contrast_both_themes(self):
        r = qa.contrast_check()
        print("contrast:", r["summary"], "light", r["light"], "dark", r["dark"], file=sys.stderr)
        self.assertEqual(r["rc"], 0, r["summary"])
        self.assertEqual(r["fails"], [])
        self.assertGreater(r["light"], 0)
        self.assertGreater(r["dark"], 0)


if __name__ == "__main__":
    unittest.main()
