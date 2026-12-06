"""Skill board routes and real Chrome definition workflows."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pmtool import db, models, skills, text_mask
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests.test_server import ServerTestCase
from tests.test_skills_store import add_run

DISCLOSURE = ("pm checks the command list when the job uses pm, but the agent runs with your full "
              "file and network access and can ignore its folder rules or open the database directly.")
TITLE = "#skills-field-title"
EDITOR = ".skills-dialog"
SUBMIT = EDITOR + " button[type=submit]"
GRID = ".skills-grid"
NEW = "#skills-new"


class SkillBoardPageRoutes(ServerTestCase):
    def test_page_and_definitions_share_the_selected_project(self):
        response, html = self.request("GET", "/skills?project=alpha")
        self.assertEqual(response.status, 200)
        self.assertIn(b"/modules.js", html)
        self.assertIn(b"/css/550-skills.css", html)
        body = {"slug": "review", "title": "Review", "instructions": "Review notes."}
        job = self.post("/api/skills/alpha", body, status=201)["job"]
        self.assertEqual(self.get("/api/skills/alpha/jobs/review")["job"], job)
        self.assertEqual(self.get("/api/skills/beta/jobs/review", status=404),
                         {"error": "Unknown saved job."})
        response, data = self.request("PATCH", "/api/skills/alpha/jobs/review",
                                      body={"revision": 0, "changes": {"title": "Other"}})
        self.assertEqual((response.status, json.loads(data)), (409, {"error": skills.STALE}))
        response, data = self.request("DELETE", "/api/skills/alpha/jobs/review?revision=1")
        self.assertEqual(response.status, 200)
        self.assertTrue(json.loads(data)["job"]["deleted"])
        self.assertNotIn("review", [job["slug"] for job in self.get("/api/skills/alpha")["jobs"]])
        self.assertIn("review", [job["slug"] for job in self.get("/api/skills/alpha?deleted=1")["jobs"]])


def prepare(conn):
    db.upsert_project(conn, "empty")
    models.add_model(conn, "aa-priced", "openai", model_id="fixture", runner="codex",
                     options={"price": {"input": 1, "output": 2}})
    models.add_model(conn, "zz-unpriced", "openai", model_id="fixture", runner="codex")
    for slug, title, description, model, outcome in (
        ("sprint-summary", "Write the sprint’s status", "Post a short status update on the active sprint.",
         "opus", "succeeded"),
        ("triage-review", "Review new triage items", "Find actionable findings and link clear duplicates.",
         None, None),
        ("knowledge-review", "Tidy the knowledge base", "Clarify short summaries and flag entries that may overlap.",
         "sonnet", "failed"),
    ):
        job = skills.add(conn, "demo", dict(slug=slug, title=title, description=description,
                                           instructions="Review the selected project.", model=model),
                         writer=text_mask.USER)["job"]
        if outcome:
            add_run(conn, job, outcome)
    doomed = skills.add(conn, "demo", dict(slug="removed", title="Deleted fixture",
                                          instructions="Review the selected project."),
                        writer=text_mask.USER)["job"]
    skills.delete(conn, "demo", doomed["slug"], doomed["revision"])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SkillBoardDefinitionsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        presets = tempfile.TemporaryDirectory()
        cls.addClassCleanup(presets.cleanup)
        patcher = patch.object(skills, "PRESET_DIR", Path(presets.name))
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.b = Browser(cls, n_tasks=12, prepare=prepare)

    def enter(self, width, scheme):
        b = self.b
        b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme},
                                {"name": "prefers-reduced-motion", "value": "reduce"}])
        b.open("/skills?project=demo", rendered=False)
        b.wait("document.querySelectorAll('.skills-card').length >= 3", 15)
        self.assertTrue(b.js("document.title.endsWith('Skill board · SkillPM')"))

    def tap(self, selector):
        self.b.js("document.querySelector(%r).scrollIntoView({block:'center'})" % selector)
        x, y = self.b.center(selector)
        self.assertTrue(self.b.js("document.querySelector(%r).contains(document.elementFromPoint(%r,%r))" %
                                  (selector, x, y)), selector)
        self.b.click(x, y)

    def key(self, key, vk, modifiers=0):
        for event in ("rawKeyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=event, key=key, code="Space" if key == " " else key,
                            windowsVirtualKeyCode=vk, modifiers=modifiers)

    def focus(self, selector):
        self.b.js("document.querySelector(%r).focus()" % selector)

    def enter_on(self, selector):
        self.focus(selector)
        self.b.key("Enter")

    def text(self, selector, value):
        self.tap(selector)
        self.b.js("document.activeElement.select()")
        self.b.cdp.call("Input.insertText", text=value)

    def assert_focus(self, selector):
        self.assertTrue(self.b.js("document.activeElement.matches(%r)" % selector), selector)

    def confirm_width(self, width, dialog=False):
        self.assertEqual(self.b.js("innerWidth"), width)
        self.assertTrue(self.b.js("document.documentElement.scrollWidth === document.documentElement.clientWidth"))
        if dialog:
            self.assertTrue(self.b.js("""(() => {
              const d = document.querySelector('dialog[open]'), r = d.getBoundingClientRect();
              return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight
                     && d.scrollWidth === d.clientWidth && r.width <= 640;
            })()"""))

    def save_shot(self, name):
        folder = os.environ.get("PM_SKILLS_SHOTS")
        if folder:
            shot(self.b, Path(folder) / (name + ".png"))

    def open_card_action(self, slug, action, keyboard=False):
        b = self.b
        card = ".skills-card[data-slug='%s']" % slug
        trigger = card + " .skills-card-actions"
        if keyboard:
            self.focus(trigger)
            self.key("ArrowDown", 40)
            for _ in range(("Edit", "Copy", "History", "Delete").index(action)):
                self.key("ArrowDown", 40)
            self.assertEqual(b.js("document.activeElement.textContent"), action)
            b.key("Enter")
        else:
            self.tap(trigger)
            index = ("Edit", "Copy", "History", "Delete").index(action) + 1
            self.tap(card + " [role=menuitem]:nth-child(%d)" % index)
        return trigger

    def test_real_crud_across_viewports_and_themes(self):
        b = self.b
        for width, columns in ((390, 1), (1024, 2), (1440, 3)):
            for scheme in ("light", "dark"):
                with self.subTest(width=width, scheme=scheme):
                    self.enter(width, scheme)
                    self.confirm_width(width)
                    self.assertEqual(b.js("getComputedStyle(document.querySelector(%r))"
                                          ".gridTemplateColumns.split(' ').length" % GRID), columns)
                    self.assertTrue(b.js("matchMedia('(prefers-color-scheme: %s)').matches" % scheme))
                    self.assertTrue(b.js("document.querySelector('.skills-card time[datetime]:not([hidden])').dateTime.includes('T')"))
                    self.assertEqual(b.js("document.querySelector('#skills-board-access').textContent"), DISCLOSURE)
                    self.assertTrue(b.js("!!document.querySelector('#skills-board-access').getClientRects().length"))
                    self.assertFalse(b.js("!!document.querySelector('.skills-card .skills-access')"))
                    self.save_shot("cards-%s-%s" % (width, scheme))
                    # New saved job opens the words window; the form is
                    # its "Fill in the form instead" link
                    # (tests/test_skills_describe.py).
                    self.enter_on(NEW)
                    b.wait("document.activeElement?.id === 'sd-text'")
                    self.enter_on("#sd-form")
                    b.wait("!!document.querySelector('.skills-dialog[open]')")
                    self.assert_focus(TITLE)
                    self.confirm_width(width, dialog=True)
                    self.assertEqual(b.js("document.getElementById('skills-access').textContent"), DISCLOSURE)
                    self.assertEqual(b.js("document.querySelector(%r).getAttribute('aria-describedby')" % SUBMIT),
                                     "skills-access")
                    self.save_shot("editor-%s-%s" % (width, scheme))
                    slug = "new-%s-%s" % (width, scheme)
                    payload = "<img src=x onerror=alert(1)>"
                    b.cdp.call("Input.insertText", text=payload)
                    b.key("Tab")
                    self.assert_focus("#skills-field-slug")
                    b.cdp.call("Input.insertText", text=slug)
                    self.text("#skills-field-instructions", "Review the sprint.")
                    self.text("#skills-field-read_folders", "docs\n\n  reference ")
                    self.focus(".skills-command-grid input")
                    self.key(" ", 32)
                    self.assertTrue(b.js("document.activeElement.checked"))
                    if width == 1440:
                        self.focus("#skills-field-model")
                        b.key("a")
                        self.text("#skills-field-budget_cents", "0.29")
                    self.tap(SUBMIT)
                    card = ".skills-card[data-slug='%s']" % slug
                    b.wait("!!document.querySelector(%r)" % card)
                    self.assert_focus(NEW)
                    self.assertEqual(b.js("document.querySelector(%r).textContent" % (card + " h3")), payload)
                    self.assertFalse(b.js("!!document.querySelector(%r)" % (card + " img")))
                    trigger = self.open_card_action(slug, "Edit", keyboard=True)
                    self.text(TITLE, "Weekly project review")
                    self.enter_on(SUBMIT)
                    b.wait("document.querySelector(%r).textContent === 'Weekly project review'" % (card + " h3"))
                    self.assert_focus(trigger)
                    self.open_card_action(slug, "Copy")
                    self.assertEqual(b.js("document.querySelector('#skills-field-slug').value"), slug + "-copy")
                    self.assertEqual(b.js("document.getElementById('skills-access').textContent"), DISCLOSURE)
                    self.tap(SUBMIT)
                    clone = ".skills-card[data-slug='%s-copy']" % slug
                    b.wait("!!document.querySelector(%r)" % clone)
                    self.assert_focus(trigger)
                    self.open_card_action(slug, "Delete", keyboard=True)
                    self.assert_focus("#skills-editor-title")
                    self.assertEqual(b.js("document.querySelector('.skills-delete-question').textContent"),
                                     "Delete Weekly project review? You can still see its previous runs.")
                    self.tap(SUBMIT)
                    b.wait("!document.querySelector(%r)" % card)
                    self.assert_focus(clone + " h3")
                    self.open_card_action(slug + "-copy", "Delete")
                    self.tap(SUBMIT)
                    b.wait("!document.querySelector(%r)" % clone)
                    self.tap("#skills-history-button")
                    self.assertFalse(b.js("!!document.querySelector('#skills-board-access').getClientRects().length"))
                    select = ".skills-history select"
                    self.assertFalse(b.js("!!document.querySelector(%r)" % (select + " option[value='%s']" % slug)))
                    self.tap(".skills-history .skills-check")
                    self.assertTrue(b.js("!!document.querySelector(%r)" % (select + " option[value='%s']" % slug)))
                    with closing(db.connect(b.db_path)) as conn:
                        job = skills.show(conn, "demo", slug)["job"]
                        self.assertEqual(job["read_folders"], ["docs", "reference"])
                        self.assertEqual(job["commands"], ["kb add"])
                        self.assertEqual(job["budget_cents"], 29 if width == 1440 else None)
                        self.assertTrue(job["deleted"])

    def test_stale_editor_keeps_draft_and_handles_unpriced_model(self):
        b = self.b
        self.enter(1024, "light")
        slug = "sprint-summary"
        trigger = self.open_card_action(slug, "Edit", keyboard=True)
        spend = "#skills-field-budget_cents"
        model = "#skills-field-model"
        self.text(spend, "1.35")
        self.focus(model)
        b.key("z")
        self.assertEqual(b.js("document.querySelector(%r).value" % model), "zz-unpriced")
        self.assertEqual(b.js("document.querySelector('#skills-spend-status').textContent"), "Cost not known")
        self.assertFalse(b.js("document.querySelector(%r).readOnly" % spend))
        self.enter_on(SUBMIT)
        b.wait("document.querySelector('#skills-editor-error').textContent === %r" % skills.NO_PRICE)
        self.assert_focus(spend)
        b.js("document.activeElement.select()")
        self.key("Backspace", 8)
        self.assertTrue(b.js("document.querySelector(%r).readOnly" % spend))
        self.assert_focus(spend)
        self.text(TITLE, "Unsaved review")
        b.js("document.activeElement.setSelectionRange(2, 7)")
        card = ".skills-card[data-slug='%s'] h3" % slug
        with closing(db.connect(b.db_path)) as conn:
            job = skills.show(conn, "demo", slug)["job"]
            skills.edit(conn, "demo", slug, {"revision": job["revision"],
                        "changes": {"title": "External sprint review"}}, writer=text_mask.USER)
        b.wait("document.querySelector(%r).textContent === 'External sprint review'" % card, 15)
        self.assert_focus(TITLE)
        self.assertEqual(b.js("[document.activeElement.value, document.activeElement.selectionStart,"
                              "document.activeElement.selectionEnd]"), ["Unsaved review", 2, 7])
        self.enter_on(SUBMIT)
        stale = "#skills-editor-error"
        b.wait("document.querySelector(%r).textContent === %r" % (stale, skills.STALE))
        self.assertEqual(b.js("document.querySelector(%r).value" % TITLE), "Unsaved review")
        reload = ".skills-editor-footer > button:not([hidden])"
        self.assertEqual(b.js("document.querySelector(%r).textContent" % reload), "Reload saved job")
        self.tap(reload)
        b.wait("document.querySelector(%r).value === 'External sprint review'" % TITLE)
        self.assert_focus(TITLE)
        b.key("Escape")
        b.wait("!document.querySelector('dialog[open]')")
        self.assert_focus(trigger)

    def test_navigation_empty_and_all_projects(self):
        b = self.b
        b.size(390, 844, mobile=True, touch=True)
        b.open("/?project=empty", rendered=False)
        b.wait("document.getElementById('skills-open').search === '?project=empty'", 15)
        self.tap("#filters-toggle")
        b.wait("!!document.querySelector('#skills-open').getClientRects().length")
        self.assertTrue(b.js("document.getElementById('insights-open').nextElementSibling.id === 'skills-open'"))
        self.save_shot("filters-390")
        self.tap("#skills-open")
        try:
            b.wait("location.pathname === '/skills' && !document.querySelector('.skills-empty').hidden")
        except AssertionError as err:
            self.fail(f"{err}: " + str(b.js("[location.href, document.getElementById('skills-view').innerText]")))
        self.confirm_width(390)
        self.save_shot("empty-390")
        b.js("import('/poll.js').then(m => m.switchProject(''))")
        b.wait("document.querySelector('#skills-view .page-head-sub').textContent === "
               "'Choose a project to see its saved jobs.'")
        self.assertEqual(b.js("document.querySelector(%r).getAttribute('aria-disabled')" % NEW), "true")
        self.enter_on(NEW)
        self.assertFalse(b.js("!!document.querySelector('dialog[open]')"))

    def test_command_menu_and_header_fit(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo", rendered=False)
        b.wait("!!document.querySelector('#board .lane')", 15)
        self.key("k", 75, modifiers=2)
        b.wait("document.getElementById('cmdk').open")
        b.cdp.call("Input.insertText", text="Go to Skill board")
        b.wait("document.getElementById('cmdk-list').textContent.includes('Go to Skill board')")
        b.key("Enter")
        b.wait("location.pathname === '/skills' && !!document.querySelector('.skills-card')")
        for width in (641, 768, 1024, 1440):
            b.size(width, 900)
            for path in ("/", "/squads", "/skills"):
                with self.subTest(width=width, path=path):
                    b.open(path + "?project=demo", rendered=False)
                    b.wait("document.getElementById('nav-skills').search === '?project=demo'", 15)
                    self.confirm_width(width)
                    self.assertTrue(b.js("""(() => {
                      const row = document.querySelector('header.top .bar');
                      const nav = row.querySelector('nav.views').getBoundingClientRect();
                      return [...row.children].every(n => {
                        const r = n.getBoundingClientRect();
                        const {position} = getComputedStyle(n);
                        return !r.height || r.height < 12 || ['absolute', 'fixed'].includes(position)
                          || Math.abs((r.top + r.bottom - nav.top - nav.bottom) / 2) < 5;
                      });
                    })()"""))

    def test_deleted_builtin_can_copy_the_packaged_definition(self):
        b = self.b
        preset = skills.PRESET_DIR / "sort-triage.json"
        preset.write_text(json.dumps({"version": 1, "title": "Packaged job",
                                      "instructions": "Read the packaged notes."}), encoding="utf-8")
        try:
            with closing(db.connect(b.db_path)) as conn:
                slug = "builtin-sort-triage"
                job = skills.edit(conn, "demo", slug, {"revision": 0, "changes": {"title": "Custom name"}},
                                  writer=text_mask.USER)["job"]
                skills.delete(conn, "demo", slug, job["revision"])
            self.enter(1440, "light")
            self.tap("#skills-history-button")
            self.tap(".skills-history .skills-check")
            self.focus(".skills-history select")
            b.key("c")
            b.wait("document.querySelector('.skills-history select').value === 'builtin-sort-triage'")
            self.tap(".skills-history-filters button")
            self.assertEqual(b.js("document.querySelector('#skills-field-slug').value"), "sort-triage-copy")
            self.tap(SUBMIT)
            b.wait("!document.querySelector('dialog[open]')")
            self.assert_focus(".skills-history-filters button")
            with closing(db.connect(b.db_path)) as conn:
                copied = skills.show(conn, "demo", "sort-triage-copy")["job"]
                self.assertEqual(copied["title"], "Packaged job (copy)")
                self.assertIsNone(copied["builtin"])
                skills.delete(conn, "demo", copied["slug"], copied["revision"])
        finally:
            preset.unlink()
