"""The Insights page's "Suggested plugins" section (pmtool/static/
insights-plugins.js, insights-plugins-rows.js, insights-plugins-create.js,
css/547-insights-plugins.css; docs/spikes/plugin-suggestions.md, sections
5, 6, 9 and 10).

The source checks run always. The Chrome checks (PM_BROWSER_TESTS=1) serve
invented histories built with tests/test_plugin_suggest.py's History, one
project per state: open suggestions (one quoting markup), nothing found,
too little history, created (filed, then arrived) and declined. They
look at each state at 390, 1024 and 1440 px in light and dark, answer by
keyboard and by pointer, keep the focus and an open "and N more" across a
poll, and check that a device on the network gets no answer buttons."""
import json
import os
import time
import unittest

from tests import board_files

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
FILES = ("insights-plugins.js", "insights-plugins-rows.js", "insights-plugins-create.js")
SHOTS = "named_script:scripts/shots_check.py"
SWEEP = "repeated_task:nightly-sweep-#"
FLAKY = "problem_returns:kb:flaky-layout"
# A step five briefs repeat, written with markup: it must show as text.
STEP_LINE = ("Write the <b>release</b> note & <img src=x onerror=\"window.pwned=1\"> "
             "in plain words before you ask for review.")


class TestSourceRules(unittest.TestCase):
    def test_project_text_is_never_markup(self):
        for name in FILES:
            js = board_files.read(name)
            with self.subTest(name=name):
                for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser"):
                    self.assertNotIn(bad, js)

    def test_the_words(self):
        rows = board_files.read("insights-plugins-rows.js")
        page = board_files.read("insights-plugins.js")
        create = board_files.read("insights-plugins-create.js")
        self.assertIn('"Suggested plugins"', page)
        for words in ('"Create it"', '"Not now"', '"Never suggest this again"',
                      '"Files a task for the PM to build it; it arrives disabled"',
                      '"Hides it for 5 sprints or until it comes up more"',
                      '"Arrived, not enabled: "', '"Filed as "'):
            self.assertIn(words, rows)
        self.assertIn("The plugin arrives disabled. ", create)
        # Cancel, then the confirming button last (direction.md, Dialogs).
        self.assertIn("row.append(cancel, ok);", create)

    def test_writes_go_through_the_board_api(self):
        page = board_files.read("insights-plugins.js")
        self.assertIn('api("POST", "/api/plugin-suggestions/" + enc(state.project) + "/answer"', page)
        for name in FILES:
            self.assertNotIn("fetch(", board_files.read(name))

    def test_pressed_buttons_keep_the_focus(self):
        # aria-disabled, never .disabled: Chrome sends a disabled button's
        # focus to the page body (knowledge base:
        # disabled-focused-button-drops-focus-to-body).
        for name in FILES:
            self.assertNotRegex(board_files.read(name), r"\.disabled\s*=\s*true")

    def test_stylesheet_uses_tokens(self):
        css = board_files.read("css/547-insights-plugins.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertIn("min-height: 44px", css)


def seed(conn):
    from pmtool import db, plugin_suggest_answers as psa
    from tests.test_plugin_suggest import TAKEN, History, done_when_history, ts
    # Open suggestions, one of them a convention page whose step has markup.
    h = done_when_history(conn, "alpha")
    h.mentions("step", (5, 6, 7, 8, 8), STEP_LINE)
    # Created: one filed (in progress), one arrived; one turned down.
    done_when_history(conn, "beta")
    psa.answer(conn, "beta", SHOTS, "create", "you", now=ts(60), taken=TAKEN)
    with conn:
        conn.execute("UPDATE tasks SET status = 'in_progress' WHERE id = ?", (db.task_id("beta", "plugin-shots-check"),))
    out = psa.answer(conn, "beta", FLAKY, "create", "you", now=ts(60), taken=TAKEN)
    db.log_event(conn, "beta", "plugin_suggestion", None, {
        "action": "arrived", "id": FLAKY, "plugin": "flaky-layout", "version": "0.1.0",
        "digest": "0" * 12, "task": out["made"]["slug"]})
    psa.answer(conn, "beta", SWEEP, "never", "you", now=ts(60), taken=TAKEN)
    # Enough history, nothing repeats; and too little history.
    History(conn, "quiet", seed=11).sprints(6).filler(40, 6)
    History(conn, "tiny", seed=12).sprints(3).filler(12, 3)


OVERFLOW = ("document.documentElement.scrollWidth > document.documentElement.clientWidth || "
            "[...document.querySelectorAll('#ins-plugins *')].some(n => { const r = n.getBoundingClientRect();"
            " return r.width && (r.right > innerWidth + 0.5 || r.left < -0.5); })")
SMALL = ("[...document.querySelectorAll('#ins-plugins button, #psg-create button')].filter(n => n.offsetParent)"
         ".map(n => [n.textContent, n.getBoundingClientRect().height, n.getBoundingClientRect().width])"
         ".filter(x => x[1] < %d || x[2] < 24)")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInsightsPluginsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=6, prepare=seed)

    def look(self, project, width, scheme):
        b = self.b
        b.size(width, 844 if width == 390 else 900, touch=width == 390)
        b.cdp.call("Emulation.setEmulatedMedia",
                   features=[{"name": "prefers-color-scheme", "value": scheme},
                             {"name": "prefers-reduced-motion", "value": "reduce"}])
        b.open("/insights?project=" + project, rendered=False)
        b.wait("!!document.querySelector('#ins-plugins:not([hidden])') && "
               "!document.querySelector('#ins-plugins .psg-status:not([hidden])')", 20)

    def scroll_to_section(self):
        self.b.js("document.getElementById('ins-plugins').scrollIntoView({block: 'start'}),"
                  " scrollBy(0, -document.querySelector('header.top').offsetHeight - 8), 1")

    def text(self):
        return self.b.js("document.getElementById('ins-plugins').innerText")

    def test_1_each_state_at_three_widths_light_and_dark(self):
        b = self.b
        for project in ("alpha", "beta", "quiet", "tiny"):
            for width in (390, 1024, 1440):
                for scheme in ("light", "dark"):
                    with self.subTest(project=project, width=width, scheme=scheme):
                        self.look(project, width, scheme)
                        text = self.text()
                        if project == "alpha":
                            self.assertEqual(b.js("document.querySelectorAll('#ins-plugins .psg-list > li').length"), 4)
                            self.assertIn("Counted: used as a step in 5 briefs over 4 sprints", text)
                            self.assertRegex(text, r"Sprints: Sprint 8, Sprint 7, Sprint 6 and 1 more")
                            self.assertNotRegex(text, r"\bhours?\b")
                            self.assertEqual(b.js("document.querySelectorAll('#ins-plugins .psg-list > li:first-child button')"
                                                  ".length > 3"), True)
                        elif project == "beta":
                            self.assertIn("Filed as plugin-shots-check", text)
                            self.assertIn("In progress", text)
                            self.assertIn("Arrived, not enabled: read .pm/plugins/flaky-layout/ and run pm plugin "
                                          "enable flaky-layout in a terminal in the repository.", text)
                            # Turned down: gone from the list.
                            self.assertNotIn("nightly-sweep", text)
                        elif project == "quiet":
                            self.assertIn("Nothing repeats often enough to suggest a plugin.", text)
                            self.assertEqual(b.js("document.querySelectorAll('#ins-plugins .psg').length"), 0)
                        else:
                            self.assertIn("Too little history for plugin suggestions: 3 closed sprints and 12 done "
                                          "tasks; they start at 5 and 30.", text)
                            self.assertEqual(b.js("document.querySelectorAll('#ins-plugins .psg').length"), 0)
                        self.assertFalse(b.js(OVERFLOW))
                        self.assertEqual(b.js(SMALL % (44 if width == 390 else 24)), [])
                        self.scroll_to_section()
                        b.shot("psg-%s-%d-%s" % (project, width, scheme))

    def test_2_markup_in_project_text_is_shown_as_text(self):
        b = self.b
        self.look("alpha", 1440, "light")
        step = b.js("[...document.querySelectorAll('#ins-plugins .psg-sentence')].map(n => n.textContent)"
                    ".filter(t => t.includes('release'))[0]")
        self.assertIn('<img src=x onerror="window.pwned=1">', step)
        self.assertIn("<b>release</b>", step)
        self.assertEqual(b.js("document.querySelectorAll('#ins-plugins img, #ins-plugins b').length"), 0)
        self.assertIsNone(b.js("window.pwned === undefined ? null : window.pwned"))

    def focused(self):
        return self.b.js("(() => { const a = document.activeElement; const li = a.closest('.psg');"
                         " return [a.dataset.k || a.tagName, li ? li.dataset.id : null, a.textContent]; })()")

    def row_button(self, sid, k):
        return ("[...document.querySelectorAll('#ins-plugins .psg')].filter(n => n.dataset.id === %s)[0]"
                ".querySelector('[data-k=\"%s\"]')" % (json.dumps(sid), k))

    def test_3_answers_by_keyboard_put_the_focus_where_they_leave_it(self):
        b = self.b
        self.look("alpha", 1440, "light")
        # Tab from the section's Show answered button to the first answer.
        b.js("document.querySelector('#ins-plugins .psg-all').focus(), 1")
        stops = []
        for _ in range(30):
            b.key("Tab")
            f = self.focused()
            stops.append(f)
            if f[0] == "never" and f[1] == SWEEP:
                break
        self.assertEqual(self.focused()[:2], ["never", SWEEP], stops)
        self.assertTrue(b.js("getComputedStyle(document.activeElement).outlineStyle !== 'none'"))
        b.key("Enter")
        b.wait("document.activeElement.dataset.k === 'undo'", 10)
        self.assertIn("You turned down the suggestion about nightly-sweep for good.", self.text())
        b.shot("psg-after-never")
        b.key("Enter")
        b.wait("document.activeElement.dataset.k === 'create' && document.activeElement.closest('.psg').dataset.id === %s"
               % json.dumps(SWEEP), 10)
        # Create: one confirmation that says what it files.
        b.js(self.row_button(SHOTS, "create") + ".focus(), 1")
        b.key("Enter")
        b.wait("document.getElementById('psg-create') && document.getElementById('psg-create').open", 10)
        dlg = b.js("document.getElementById('psg-create').innerText")
        self.assertIn("plugin-shots-check", dlg)
        self.assertIn("The plugin arrives disabled.", dlg)
        self.assertIn("pm plugin enable shots-check", dlg)
        self.assertEqual(b.js("[...document.querySelectorAll('#psg-create .row button')].map(n => n.textContent)"),
                         ["Cancel", "File the task"])
        self.assertEqual(b.js("document.activeElement.textContent"), "File the task")
        b.shot("psg-create-dialog")
        b.key("Escape")
        b.wait("!document.getElementById('psg-create').open")
        self.assertEqual(self.focused()[:2], ["create", SHOTS])
        b.key("Enter")
        b.wait("document.getElementById('psg-create').open", 10)
        b.key("Enter")
        b.wait("document.activeElement.dataset.k === 'task:plugin-shots-check'", 10)
        self.assertIn("Filed as plugin-shots-check", self.text())
        b.wait("document.activeElement.closest('.psg').querySelector('.badge') &&"
               " document.activeElement.closest('.psg').querySelector('.badge').textContent === 'Backlog'", 10)
        b.shot("psg-after-create")

    def test_6_a_step_becomes_a_convention_after_one_confirmation(self):
        b = self.b
        self.look("alpha", 390, "dark")
        sid = b.js("[...document.querySelectorAll('#ins-plugins .psg')].map(n => n.dataset.id)"
                   ".filter(i => i.startsWith('brief_step:'))[0]")
        b.js(self.row_button(sid, "create") + ".scrollIntoView({block: 'center'}), 1")
        b.click(*b.center("#ins-plugins .psg[data-id=\"%s\"] [data-k=create]" % sid))
        b.wait("document.getElementById('psg-create').open", 10)
        self.assertEqual(b.js("document.getElementById('psg-create-h').textContent"), "Add this step as a convention?")
        page = b.js("document.querySelector('#psg-create .psg-page').textContent")
        self.assertIn('<img src=x onerror="window.pwned=1">', page)
        self.assertEqual(b.js("document.querySelectorAll('#psg-create img, #psg-create b').length"), 0)
        self.assertFalse(b.js(OVERFLOW.replace("#ins-plugins *", "#psg-create *")))
        self.assertEqual(b.js(SMALL.replace("#ins-plugins button, ", "") % 44), [])
        b.shot("psg-convention-dialog-390-dark")
        b.click(*b.center("#psg-create .row .primary"))
        b.wait("(document.activeElement.dataset.k || '').startsWith('kb:conv-')", 10)
        self.assertIn("Added as the convention conv-", self.text())
        self.assertIsNone(b.js("window.pwned === undefined ? null : window.pwned"))
        b.shot("psg-after-convention-390-dark")

    def test_4_a_poll_keeps_the_focus_and_an_open_list(self):
        b = self.b
        self.look("alpha", 1024, "dark")
        more = self.row_button(FLAKY, "more:sprints")
        b.js(more + ".focus(), 1")
        b.key("Enter")
        self.assertEqual(b.js(more + ".getAttribute('aria-expanded')"), "true")
        b.js("document.querySelector('#ins-plugins .psg[data-id=\"%s\"]').dataset.old = '1', 1" % FLAKY)
        # The evidence grows: a new attempt on the problem (another task's
        # write, seen by the next poll).
        from pmtool import db
        conn = db.connect(self.b.db_path)
        try:
            e = conn.execute("SELECT id FROM kb_entries WHERE project = 'alpha' AND slug = 'flaky-layout'").fetchone()[0]
            with conn:
                conn.execute("INSERT INTO kb_attempts (entry_id, seq, change, writer, author, host, task, created)"
                             " VALUES (?, 6, 'another change', 'agent', 'pm', 'claude-code', 'fix-c', ?)",
                             (e, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
            db.log_event(conn, "alpha", "comment", None, {"note": "poll"})
        finally:
            conn.close()
        b.wait("!document.querySelector('#ins-plugins .psg[data-id=\"%s\"]').dataset.old" % FLAKY, 20)
        self.assertIn("6 attempts", b.js("document.querySelector('#ins-plugins .psg[data-id=\"%s\"]').innerText" % FLAKY))
        self.assertEqual(self.focused()[:2], ["more:sprints", FLAKY])
        self.assertEqual(b.js(more + ".getAttribute('aria-expanded')"), "true")

    def test_5_show_answered_and_undo_by_pointer(self):
        b = self.b
        self.look("beta", 1440, "light")
        b.click(*b.center("#ins-plugins .psg-all"))
        b.wait("!!document.querySelector('#psg-answered:not([hidden]) .psg-old')", 10)
        self.assertIn("You chose Never suggest this again on",
                      b.js("document.getElementById('psg-answered').innerText"))
        self.scroll_to_section()
        b.shot("psg-answered-1440")
        b.js("document.querySelector('#psg-answered .psg-old [data-k=undo]').scrollIntoView({block: 'center'}), 1")
        b.click(*b.center("#psg-answered .psg-old [data-k=undo]"))
        b.wait("!!document.querySelector('#ins-plugins > .psg-list .psg[data-id=\"%s\"]')" % SWEEP, 10)
        self.assertEqual(b.js("document.querySelectorAll('#psg-answered .psg-old').length"), 0)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInsightsPluginsFromTheNetworkInChrome(unittest.TestCase):
    """A device on the network reads the suggestions but gets no answer
    buttons: the server refuses its answers (lan_rules.LOOPBACK_ONLY)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=6, prepare=seed)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "(() => { const f = window.fetch; window.fetch = function (u, o) {"
            " if (String(u) === '/api/lan') return Promise.resolve(new Response("
            "JSON.stringify({lan: null, passcode_set: true, this_device: {network: true}}),"
            " {status: 200, headers: {'Content-Type': 'application/json'}}));"
            " return f.apply(this, arguments); }; })()"))

    def test_no_answer_buttons(self):
        b = self.b
        for project, width in (("alpha", 390), ("beta", 1440)):
            with self.subTest(project=project):
                b.size(width, 844 if width == 390 else 900, touch=width == 390)
                b.open("/insights?project=" + project, rendered=False)
                b.wait("document.querySelectorAll('#ins-plugins .psg').length > 0", 20)
                b.wait("!document.querySelector('#ins-plugins .psg-acts')", 10)
                self.assertEqual(b.js("[...document.querySelectorAll('#ins-plugins .psg button')]"
                                      ".filter(n => !n.classList.contains('psg-more')).length"), 0)
                if project == "alpha":
                    self.assertFalse(b.js("document.querySelector('#ins-plugins .psg-away').hidden"))
                b.js("document.getElementById('ins-plugins').scrollIntoView({block: 'start'}), 1")
                b.shot("psg-network-%s-%d" % (project, width))


if __name__ == "__main__":
    unittest.main()
