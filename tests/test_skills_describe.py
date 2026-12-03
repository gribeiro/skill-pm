"""New saved job opens a window that drafts the job from the user's words
(pmtool/static/skills-describe.js, skills-describe-view.js,
skills-describe-parts.js, css/553-skills-describe.css; the engine is
pmtool/skill_draft.py and its routes, tests/test_skill_draft.py).

The static checks always run. The Chrome checks (PM_BROWSER_TESTS=1) drive
a seeded board whose drafting assistant is tests/fake_skill_drafter.py,
copied as ``claude`` (never a real agent): describe, answer a round of
questions by keyboard, save and see the card; the running, failed,
cancelled and refused-save states; Fill in the form instead and Edit in
form; a draft and its picked answer survive closing the window and a
reload. PM_SKILLS_SHOTS=<folder> keeps a screenshot of every state.
"""
from contextlib import closing
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from pmtool import db, hosts, models, plugin_trust, skills
from pmtool import skill_draft as sd
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests.test_skill_draft import FAKE
from tests.test_skills_board import DISCLOSURE

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW = "#skills-describe"
TEXT = "#sd-text"
NEW = "#skills-new"


def read_static(name):
    return board_files.read(name)


class DescribeWiring(unittest.TestCase):
    def test_new_saved_job_opens_the_window_and_the_form_is_a_link_away(self):
        skills_js = read_static("skills.js")
        self.assertIn('import { closeDescribe, openDescribe } from "/skills-describe.js";', skills_js)
        self.assertIn('add.addEventListener("click", () => describe(add));', skills_js)
        self.assertIn('emptyAdd.addEventListener("click", () => describe(emptyAdd));', skills_js)
        self.assertIn('fillForm: back => edit("New", null, back || add)', skills_js)
        self.assertIn("editInForm: (job, back, after) => edit(\"New\", null, back || add, false, job, after)",
                      skills_js)
        parts = read_static("skills-describe-parts.js")
        for text in ('"Fill in the form instead"', '"Send"', '"Edit in form"', '"Save"', '"Discard"',
                     '"Try again"', '"Continue"', '"Discard draft"', '"What should the job do?"'):
            self.assertIn(text, parts)
        editor = read_static("skills-editor.js")
        self.assertIn("fill(job || prefill);", editor)

    def test_the_draft_api_calls(self):
        js = read_static("skills-describe.js")
        for call in ('api("GET", ctx.base + "/drafts")', 'api("POST", ctx.base + "/drafts", { description: text })',
                     'post("/answers", { round, answers: r.answers }', 'api("POST", path("/save"), {})',
                     'post("/cancel", {}', 'post("/retry", {}', 'post("", undefined, "Discarding…", "DELETE")',
                     'api("DELETE", ctx.base + "/drafts/" + enc(id))', 'api("GET", path())'):
            self.assertIn(call, js)
        self.assertIn('feature({ name: "skills-describe"', js)

    def test_agent_text_is_text_never_markup(self):
        for name in ("skills-describe.js", "skills-describe-view.js", "skills-describe-parts.js"):
            js = read_static(name)
            self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|\.html\(")
            self.assertLessEqual(len(js.splitlines()), 400, name)

    def test_served_with_its_stylesheet(self):
        self.assertIn("/css/553-skills-describe.css", board_files.page())
        self.assertIn("skills-describe.js", board_files.MODULES)
        css = read_static("css/553-skills-describe.css")
        self.assertIn("dialog#skills-describe", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertRegex(css, r"@media \(pointer: coarse\)[^}]*min-height: 44px")


def prepare(conn):
    db.upsert_project(conn, "empty")
    models.add_model(conn, "cheap", "openai", model_id="cheap", runner="codex")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SkillDescribeInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)
        root = Path(cls.b.tmp)
        bindir = root / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        fake.write_text("#!%s\n" % sys.executable + Path(FAKE).read_text().split("\n", 1)[1])
        fake.chmod(0o755)
        env = patch.dict(os.environ, {
            "PM_DB": str(cls.b.db_path), "PM_HOME": str(root / "pm"), "PM_CLAUDE_BIN": str(fake),
            "PM_HOSTS": "0", "PM_TEST_PID": str(os.getpid()), "PM_TEST_HELPER_MAX_S": "120",
            "TMPDIR": str(root), "PM_LAN_LOOPBACK_TEST": "1",
        })
        env.start()
        cls.addClassCleanup(env.stop)
        for name in plugin_trust.AGENT_ENVS + (hosts.DRAFT_ENV, sd.TOKEN_ENV, "FAKE_DRAFTER_MODE",
                                               "PM_REQUEST", "PM_WORKER_TASK"):
            os.environ.pop(name, None)
        cls.addClassCleanup(cls.reap)

    @classmethod
    def reap(cls):
        from tests.test_skill_draft import killpg
        from pmtool import squad_runtime
        for pid, proc in list(squad_runtime._CHILDREN.items()):
            if proc.poll() is None:
                killpg(pid)
            proc.wait(timeout=10)
            squad_runtime._CHILDREN.pop(pid, None)

    # ------------------------------------------------------------ helpers

    def enter(self, width, scheme, project="demo"):
        b = self.b
        b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme},
            {"name": "prefers-reduced-motion", "value": "reduce"}])
        b.open("/skills?project=" + project, rendered=False)
        b.wait("document.querySelector('#skills-new')?.getAttribute('aria-disabled') === 'false'"
               " && !document.querySelector('#skills-new').hidden", 20)

    def js(self, expr):
        return self.b.js(expr)

    def wait(self, expr, timeout=30):
        return self.b.wait(expr, timeout)

    def tap(self, selector):
        self.js("document.querySelector(%r).scrollIntoView({block:'center'})" % selector)
        x, y = self.b.center(selector)
        self.assertTrue(self.js("document.querySelector(%r).contains(document.elementFromPoint(%r,%r))"
                                % (selector, x, y)), selector)
        self.b.click(x, y)

    def press(self, selector, keyboard):
        """Activate a button by keyboard (focus, Enter) or by pointer."""
        if keyboard:
            self.js("document.querySelector(%r).focus()" % selector)
            self.assert_focus(selector)
            self.b.key("Enter")
        else:
            self.tap(selector)

    def key(self, key, vk, modifiers=0, text=""):
        for kind in ("keyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=kind, key=key, code=key, text=text if kind == "keyDown" else "",
                            windowsVirtualKeyCode=vk, modifiers=modifiers)

    def assert_focus(self, selector):
        self.assertTrue(self.js("document.activeElement?.matches(%r)" % selector),
                        "%s; focus is on %s" % (selector, self.js("document.activeElement?.outerHTML.slice(0, 120)")))

    def type(self, text):
        self.b.cdp.call("Input.insertText", text=text)

    def no_overflow(self, width):
        self.assertEqual(self.js("innerWidth"), width)
        self.assertTrue(self.js("document.documentElement.scrollWidth === document.documentElement.clientWidth"))
        self.assertTrue(self.js("""(() => {
          const d = document.querySelector('dialog[open]');
          if (!d) return true;
          const r = d.getBoundingClientRect();
          const inside = [...d.querySelectorAll('*')].every(n => {
            const q = n.getBoundingClientRect();
            return !q.width || (q.left >= r.left - 1 && q.right <= r.right + 1);
          });
          return r.left >= 0 && r.right <= innerWidth && d.scrollWidth <= d.clientWidth && inside;
        })()"""), "something overflows the window")

    def snap(self, name, width, scheme):
        folder = os.environ.get("PM_SKILLS_SHOTS")
        if folder:
            shot(self.b, Path(folder) / ("describe-%s-%s-%s.png" % (name, width, scheme)))

    def status(self):
        return self.js("document.querySelector('#sd-status')?.dataset.tone")

    def open_window(self, keyboard):
        self.press(NEW, keyboard)
        self.wait("document.querySelector(%r)?.open" % WINDOW)

    def describe(self, text, keyboard):
        self.wait("!!document.querySelector(%r)" % TEXT)
        self.assert_focus(TEXT)
        self.type(text)
        if keyboard:
            self.key("Enter", 13, modifiers=2 if sys.platform != "darwin" else 4, text="\r")
        else:
            self.tap("#sd-send")

    def drafts(self):
        return self.js("""fetch('/api/skills/demo/drafts').then(r => r.json())
                          .then(d => d.drafts.map(x => [x.id, x.status]))""")

    # ------------------------------------------------------------ the flows

    def test_every_state_across_viewports_and_themes(self):
        for width in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                if os.environ.get("ONLY") and os.environ["ONLY"] != "%d-%s" % (width, scheme):
                    continue
                with self.subTest(width=width, scheme=scheme):
                    self.flow(width, scheme, keyboard=width != 390)

    def flow(self, width, scheme, keyboard):
        self.enter(width, scheme)
        self.open_window(keyboard)
        # The text box first, not the form.
        self.wait("document.activeElement?.id === 'sd-text'")
        self.assertFalse(self.js("!!document.querySelector('.skills-dialog')"))
        self.assertEqual(self.js("document.querySelector('#sd-form').textContent"), "Fill in the form instead")
        self.assertEqual(self.js("document.querySelector('.sd-steps [aria-current=step]').textContent"), "1Describe")
        self.no_overflow(width)
        self.snap("1-describe", width, scheme)

        # A failed draft keeps the typed text and says why in one sentence.
        self.describe("Check the docs folder [crash]", keyboard)
        self.wait("document.querySelector('#sd-status')?.dataset.tone === 'failed'")
        self.assertEqual(self.js("document.querySelector('.sd-failure .ask-fail-msg').textContent"),
                         sd.FAILURES["crash"])
        self.assertEqual(self.js("document.querySelector('.sd-quote blockquote').textContent"),
                         "Check the docs folder [crash]")
        self.assert_focus("#sd-retry")
        self.no_overflow(width)
        self.snap("4-failed", width, scheme)
        with patch.dict(os.environ, FAKE_DRAFTER_MODE="direct"):
            self.press("#sd-retry", keyboard)
            self.wait("!!document.getElementById('sd-draft-title')")
        self.press("#sd-discard", keyboard)
        self.assert_focus("#sd-discard-yes")
        self.press("#sd-discard-yes", keyboard)
        self.wait("document.activeElement?.id === 'sd-text'")
        self.assertEqual(self.js("document.getElementById('sd-text').value"), "")

        # Writing: what the assistant is doing, with Cancel; it survives
        # closing the window and a reload.
        self.describe("Watch the build every hour [hang]", keyboard)
        self.wait("document.querySelector('#sd-status')?.dataset.tone === 'running'"
                  " && !!document.querySelector('.sd-working') && !!document.getElementById('sd-cancel')")
        self.no_overflow(width)
        self.snap("2-writing", width, scheme)
        self.b.key("Escape")
        self.wait("!document.querySelector(%r).open" % WINDOW)
        self.assert_focus(NEW)
        self.enter(width, scheme)
        self.open_window(keyboard)
        self.wait("document.querySelector('#sd-status')?.dataset.tone === 'running'")
        self.assertIn("Watch the build every hour", self.js("document.querySelector('.sd-quote').textContent"))
        self.press("#sd-cancel", keyboard)
        self.wait("!!document.getElementById('sd-retry')")
        self.assertEqual(self.js("document.querySelector('.ask-fail-msg').textContent"), "You stopped the assistant.")
        self.snap("4-cancelled", width, scheme)
        self.press("#sd-discard", keyboard)
        self.press("#sd-discard-yes", keyboard)
        self.wait("document.activeElement?.id === 'sd-text'")

        # Questions: a named radio group with a free-text answer; the pick
        # is kept when the window closes.
        self.describe("Every week, sum up the new triage items [ask]", keyboard)
        self.wait("!!document.querySelector('fieldset.ask-q input[type=radio]')")
        self.assert_focus("fieldset.ask-q input[type=radio]")
        self.assertEqual(self.js("document.querySelector('fieldset.ask-q legend').textContent"),
                         "WritesShould the job file triage items?")
        self.assertIn("(round 1 of 2)", self.js("document.querySelector('.sd-q-form .ask-round').textContent"))
        self.assertTrue(self.js("!!document.querySelector('fieldset.ask-q input.ask-other[aria-label]')"))
        self.no_overflow(width)
        self.snap("3-questions", width, scheme)
        if keyboard:
            self.key("2", 50, text="2")
            self.assert_focus("#sd-continue")
        else:
            self.tap("fieldset.ask-q label.ask-opt:nth-of-type(2)")
        self.assertTrue(self.js("document.querySelector('fieldset.ask-q input[value=\"Triage items\"]').checked"))
        self.b.key("Escape")
        self.wait("!document.querySelector(%r).open" % WINDOW)
        self.enter(width, scheme)
        self.open_window(keyboard)
        self.wait("!!document.querySelector('fieldset.ask-q')")
        self.assertTrue(self.js("document.querySelector('fieldset.ask-q input[value=\"Triage items\"]').checked"))
        self.press("#sd-continue", keyboard)

        # The draft: everything it may do, what was guessed, the run access.
        self.wait("!!document.getElementById('sd-draft-title')")
        self.assert_focus("#sd-draft-title")
        self.assertEqual(self.js("document.getElementById('sd-draft-title').textContent"), "Summarize new triage")
        chips = self.js("[...document.querySelectorAll('[data-field=commands] li')].map(n => n.textContent)")
        self.assertEqual(sorted(chips), ["pm skill done", "pm triage add", "pm triage list"])
        self.assertIn("The user chose: Triage items",
                      self.js("document.querySelector('.sd-guess-list').textContent"))
        self.assertEqual(self.js("document.getElementById('sd-access').textContent"), DISCLOSURE)
        self.assertEqual(self.js("document.getElementById('sd-save').getAttribute('aria-describedby')"), "sd-access")
        self.assertEqual(self.js("[...document.querySelectorAll('.sd-actions button')].map(b => b.textContent)"),
                         ["Describe another", "Discard", "Edit in form", "Save"])
        self.assertEqual(self.js("document.querySelector('.sd-steps [aria-current=step]').textContent"), "3Draft")
        self.no_overflow(width)
        self.js("document.querySelector('.sd-sheet').scrollIntoView({block: 'start'})")
        self.snap("5-draft", width, scheme)
        self.js("document.getElementById('sd-save').scrollIntoView({block: 'end'})")
        self.snap("5-draft-foot", width, scheme)

        # Save: the card is on the board, focused and announced.
        before = self.js("document.querySelectorAll('.skills-card').length")
        self.press("#sd-save", keyboard)
        self.wait("!document.querySelector(%r).open" % WINDOW)
        self.wait("document.querySelectorAll('.skills-card').length === %d" % (before + 1))
        self.assertTrue(self.js("document.activeElement?.matches('.skills-card h3')"))
        self.assertEqual(self.js("document.activeElement.textContent"), "Summarize new triage")
        self.wait("document.getElementById('announcer').textContent === "
                  "\"Saved Summarize new triage. It's on the Skill board now.\"", 5)
        self.no_overflow(width)
        self.snap("6-saved", width, scheme)
        slug = self.js("document.activeElement.closest('.skills-card').dataset.slug")
        with closing(db.connect(self.b.db_path)) as conn:
            job = skills.show(conn, "demo", slug)["job"]
            self.assertEqual(sorted(job["commands"]), ["skill done", "triage add", "triage list"])
            skills.delete(conn, "demo", slug, job["revision"])

    def test_fill_in_the_form_instead_opens_the_empty_form(self):
        for width in (390, 1440):
            with self.subTest(width=width):
                self.enter(width, "light")
                self.open_window(keyboard=width == 1440)
                self.wait("document.activeElement?.id === 'sd-text'")
                self.press("#sd-form", keyboard=width == 1440)
                self.wait("!!document.querySelector('.skills-dialog[open]')")
                self.assertFalse(self.js("document.querySelector(%r).open" % WINDOW))
                self.assert_focus("#skills-field-title")
                self.assertEqual(self.js("document.getElementById('skills-editor-title').textContent"),
                                 "New saved job")
                self.assertEqual(self.js("['title','slug','instructions'].map(k => "
                                         "document.getElementById('skills-field-' + k).value)"), ["", "", ""])
                self.b.key("Escape")
                self.wait("!document.querySelector('dialog[open]')")
                self.assert_focus(NEW)

    def test_the_empty_board_offers_new_saved_job(self):
        for width, scheme in ((390, "dark"), (1440, "light")):
            with self.subTest(width=width):
                with closing(db.connect(self.b.db_path)) as conn:
                    for job in skills.list_jobs(conn, "empty")["jobs"]:
                        skills.delete(conn, "empty", job["slug"], job["revision"])
                self.enter(width, scheme, project="empty")
                self.wait("!document.querySelector('.skills-empty').hidden"
                          " && !!document.querySelector('.skills-empty-add').getClientRects().length")
                self.no_overflow(width)
                self.snap("0-empty", width, scheme)
                self.press(".skills-empty-add", keyboard=width == 1440)
                self.wait("document.querySelector(%r)?.open && document.activeElement?.id === 'sd-text'" % WINDOW)
                self.b.key("Escape")
                self.wait("!document.querySelector(%r).open" % WINDOW)
                self.assert_focus(".skills-empty-add")

    def test_refused_save_then_edit_in_form(self):
        for width, scheme in ((1440, "light"), (390, "dark"), (1024, "dark"), (390, "light"),
                              (1024, "light"), (1440, "dark")):
            with self.subTest(width=width, scheme=scheme):
                self.refused(width, scheme)

    def refused(self, width, scheme):
        with closing(db.connect(self.b.db_path)) as conn:
            if not any(m["name"] == "cheap" for m in models.list_models(conn)):
                models.add_model(conn, "cheap", "openai", model_id="cheap", runner="codex")
        keyboard = width != 390
        self.enter(width, scheme)
        self.open_window(keyboard)
        self.describe("Sum up triage on the cheap model [noprice]", keyboard)
        self.wait("!!document.getElementById('sd-draft-title')")
        with closing(db.connect(self.b.db_path)) as conn:
            models.delete_model(conn, "cheap")
        self.press("#sd-save", keyboard)
        self.wait("!!document.querySelector('.sd-fact[data-field=model].sd-invalid')")
        self.assert_focus(".sd-fact[data-field=model]")
        message = self.js("document.querySelector('.sd-fact[data-field=model] .field-error').textContent")
        self.assertEqual(self.js("document.getElementById('sd-foot-error').hidden"), False)
        self.assertIn(message, self.js("document.getElementById('sd-foot-error').textContent"))
        self.assertTrue(self.js("document.querySelector(%r).open" % WINDOW))
        self.no_overflow(width)
        self.js("document.querySelector('.sd-fact[data-field=model]').scrollIntoView({block: 'center'})")
        self.snap("7-refused", width, scheme)
        # Edit in form: the form, filled with the draft; saved through its
        # own route, after which the draft is gone.
        self.press("#sd-edit", keyboard)
        self.wait("!!document.querySelector('.skills-dialog[open]')")
        self.assertEqual(self.js("document.getElementById('skills-field-title').value"), "Summarize new triage")
        self.assertTrue(self.js("document.getElementById('skills-field-slug').value.startsWith('summarize-triage')"))
        self.assertIn("summary", self.js("document.getElementById('skills-field-instructions').value"))
        self.js("const s = document.getElementById('skills-field-model'); s.value = '';"
                " s.dispatchEvent(new Event('change', {bubbles: true}))")
        slug = self.js("document.getElementById('skills-field-slug').value")
        self.tap(".skills-dialog button[type=submit]")
        self.wait("!document.querySelector('dialog[open]')")
        self.wait("!!document.querySelector(\".skills-card[data-slug='%s']\")" % slug)
        self.wait("(async () => (await (await fetch('/api/skills/demo/drafts')).json())"
                  ".drafts.every(d => d.status === 'saved'))()", 10)
        with closing(db.connect(self.b.db_path)) as conn:
            job = skills.show(conn, "demo", slug)["job"]
            skills.delete(conn, "demo", slug, job["revision"])


if __name__ == "__main__":
    unittest.main()
