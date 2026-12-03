"""Loopback source routes and real input in Settings and the saved-job editor."""

from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pmtool import db, lan_rules, server, skill_sources, skills, source_approve, text_mask
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests.test_server import ServerTestCase
from tests.test_skill_sources_store import (
    JOB, PUBLIC, connect, folder, guard_keychain, program,
)

from tests.test_source_protocol import INGEST, ITEM, MANIFEST, write_version

SOURCES = "/api/sources"
EDITOR = ".skills-dialog[open]"
SUBMIT = EDITOR + " button[type=submit]"
CONNECT = "#settings-sources .source-actions button.primary"
CHOICE = ".source-choice input"
PROFILE = skill_sources.PROFILE_UNAVAILABLE


class SkillSourceRoutes(ServerTestCase):
    def setUp(self):
        guard_keychain(self.addCleanup)
        super().setUp()

    def test_every_route_and_refusal_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            choice = folder(Path(tmp).resolve())
            response, raw = self.request("POST", SOURCES, choice)
            self.assertEqual(response.status, 201, raw)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            source = json.loads(raw)["source"]
            self.assertEqual(set(source), PUBLIC)
            self.assertEqual(source["content"], "notes")
            self.assertEqual(self.post(SOURCES, choice, status=409),
                             {"error": "A source already uses this name."})
            self.assertEqual(self.post(SOURCES, dict(choice, password="unused"), status=400)["field"],
                             "body")
            self.assertEqual(self.get(SOURCES), {"sources": [source]})
            item = SOURCES + "/" + source["name"]
            self.assertEqual(self.get(item), dict(source, secrets={}))
            self.assertIn("## Input", self.get(item + "/show")["protocol"])
            self.assertEqual(self.post(item + "/pause", {})["source"]["paused"], True)
            self.assertEqual(self.post(item + "/resume", {})["source"]["paused"], False)
            self.assertEqual(self.post(item + "/pause", {"extra": True}, status=400)["field"], "body")
            response, raw = self.request("DELETE", item)
            self.assertEqual(response.status, 200, raw)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            body = json.loads(raw)
            self.assertEqual(set(body), {"source", "stops_requested"})
            self.assertEqual(body["source"]["state"], "removed")
            self.assertEqual(body["stops_requested"], 0)
            self.assertEqual(self.get(SOURCES), {"sources": []})
            self.assertEqual(self.post(item + "/resume", {}, status=409),
                             {"error": skill_sources.REMOVED})
        response, raw = self.request("DELETE", SOURCES + "/missing")
        self.assertEqual((response.status, json.loads(raw)), (404, {"error": "Unknown source."}))

    def test_review_routes(self):
        with tempfile.TemporaryDirectory() as tmp, closing(db.connect(self.dbfile)) as conn:
            authoring = Path(tmp) / "draft"
            write_version(authoring)
            proposal = source_approve.propose(conn, "fixture", authoring, project="alpha")
        item = SOURCES + "/fixture"
        show = self.get(item + "/show?proposed=1")
        self.assertEqual(set(show), {"protocol", "checks", "listing", "digest", "code"})
        self.assertEqual(show["digest"], proposal["digest"])
        self.assertIsNone(self.get(item)["approval"])
        for data, field in (({"digest": "bad", "acks": []}, "digest"),
                            ({"digest": show["digest"], "acks": [True]}, "acks"),
                            ({"digest": show["digest"], "acks": [1, 1]}, "acks")):
            self.assertEqual(self.post(item + "/approve", data, status=400)["field"], field)
        request = {"digest": show["digest"], "acks": []}
        out = self.post(item + "/approve", request)
        self.assertEqual(out["source"]["state"], "ready")
        self.assertEqual(out["source"]["approval"]["approver"], "user")
        self.assertNotIn(ITEM["body"], json.dumps(out))
        self.assertEqual(self.get(item)["state"], "ready")
        events = "/api/events?project=alpha"
        find_approval = lambda result: any(ev["data"].get("action") == "approved"
                                           for ev in result["events"])
        self.assertTrue(find_approval(self.get(events)))
        with mock.patch.object(lan_rules, "on_network", return_value=True):
            self.assertFalse(find_approval(self.get(events)))

    def test_lan_origin_write_token_and_saved_job_role(self):
        choice = folder("/fixture")
        methods = [("GET", SOURCES, None), ("POST", SOURCES, choice),
                   ("GET", SOURCES + "/x", None), ("GET", SOURCES + "/x/show", None),
                   ("POST", SOURCES + "/x/pause", {}), ("POST", SOURCES + "/x/resume", {}),
                   ("POST", SOURCES + "/x/approve", {}), ("DELETE", SOURCES + "/x", None)]
        with mock.patch.object(lan_rules, "on_network", return_value=True):
            for method, path, body in methods:
                response, _ = self.request(method, path, body)
                self.assertEqual(response.status, 403)
        for method, path, body in methods:
            for header in ("X-PM-Skill-Run", "X-PM-Source-Run"):
                response, _ = self.request(method, path, body, {header: "1"})
                self.assertEqual(response.status, 403)
        response, _ = self.request("POST", SOURCES, choice, {server.TOKEN_HEADER: None})
        self.assertEqual(response.status, 403)
        response, _ = self.request("POST", SOURCES, choice, {"Origin": "https://invalid.test"})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.get(SOURCES), {"sources": []})

    def test_grant_views_hide_source_metadata_on_lan(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.post(SOURCES, folder(Path(tmp).resolve()), status=201)["source"]
        job = self.post("/api/skills/alpha", dict(JOB, source_ids=[source["id"]]),
                        status=201)["job"]
        self.assertEqual(job["source_ids"], [source["id"]])
        self.assertEqual(job["sources"][0]["name"], source["name"])
        route = "/api/skills/alpha/jobs/review"
        self.assertEqual(self.get(route)["job"], job)
        with mock.patch.object(lan_rules, "this_computer", return_value=False):
            one = self.get(route)["job"]
            jobs = self.get("/api/skills/alpha")["jobs"]
            listed = next(job for job in jobs if job["slug"] == "review")
            for row in (one, listed):
                self.assertTrue({"source_ids", "sources", "latest_run",
                                 "run_disabled_reason"}.isdisjoint(row))
        self.assertEqual(self.post(route + "/run", {"revision": 1}, status=409),
                         {"error": PROFILE})


def prepare(conn):
    skills.add(conn, "demo", dict(JOB, model="opus"), writer=text_mask.USER)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SkillSourcesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        guard_keychain(cls.addClassCleanup)
        notes = tempfile.TemporaryDirectory()
        cls.addClassCleanup(notes.cleanup)
        cls.notes = Path(notes.name).resolve()
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)

    def enter(self, url, width, theme):
        self.b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme},
            {"name": "prefers-reduced-motion", "value": "reduce"}])
        self.b.open(url + "?project=demo", rendered=False)

    def tap(self, selector):
        self.b.js("document.querySelector(%r).scrollIntoView({block:'center'})" % selector)
        x, y = self.b.center(selector)
        self.assertTrue(self.b.js("document.querySelector(%r).contains(document.elementFromPoint(%r,%r))" %
                                  (selector, x, y)), selector)
        self.b.click(x, y)

    def wait(self, expression):
        self.b.wait(expression, 15)

    def focus(self, selector):
        self.b.js("document.querySelector(%r).focus()" % selector)

    def assert_focus(self, selector):
        self.assertTrue(self.b.js("document.activeElement.matches(%r)" % selector), selector)

    def type(self, text):
        self.b.cdp.call("Input.insertText", text=text)

    def assert_fit(self, width):
        self.assertEqual(self.b.js("innerWidth"), width)
        self.assertTrue(self.b.js("""(() => {
          const d = document.querySelector("dialog[open]"), root = document.documentElement;
          if (root.scrollWidth !== root.clientWidth) return false;
          if (!d) return true;
          const r = d.getBoundingClientRect();
          return r.left >= 0 && r.right <= innerWidth && r.top >= 0 &&
                 r.bottom <= innerHeight && d.scrollWidth === d.clientWidth;
        })()"""))

    def save_shot(self, name):
        out = os.environ.get("PM_SOURCES_SHOTS")
        if out:
            shot(self.b, Path(out) / (name + ".png"))

    def edit(self):
        card = ".skills-card[data-slug='review']"
        trigger = card + " .skills-card-actions"
        self.wait("!!document.querySelector(%r)" % trigger)
        self.tap(trigger)
        self.b.key("Enter")
        self.wait("!!document.querySelector(%r)" % EDITOR)
        return trigger

    def test_add_choose_and_remove_at_all_widths_and_themes(self):
        b = self.b
        for width in (390, 1024, 1440):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    name = "fixture-notes-%s-%s" % (width, theme)
                    self.enter("/settings/sources", width, theme)
                    self.wait("!!document.querySelector(%r)" % (CONNECT + ":not([hidden])"))
                    self.assertIn("No sources yet.", b.js("document.querySelector('#settings-sources').textContent"))
                    self.assert_fit(width)
                    self.focus(CONNECT)
                    b.key("Enter")
                    self.assert_focus(".source-dialog input")
                    self.assert_fit(width)
                    self.type(name)
                    b.key("Tab")
                    self.assert_focus(".source-dialog label:nth-child(2) input")
                    self.type(str(self.notes))
                    self.save_shot("add-folder-%d-%s" % (width, theme))
                    b.key("Enter")
                    self.wait("document.querySelector('.source-row')?.textContent.includes('Ready')")
                    self.assert_focus(CONNECT)
                    self.tap(".source-row button")
                    self.wait("document.querySelector('.source-dialog pre')?.textContent.includes('## Input')")
                    self.assert_fit(width)
                    self.tap(".source-dialog button[type=submit]")
                    self.wait("!document.querySelector('.source-dialog[open]')")
                    self.assert_focus(".source-row button")
                    self.save_shot("settings-%d-%s" % (width, theme))
                    self.enter("/skills", width, theme)
                    trigger = self.edit()
                    self.wait("!!document.querySelector(%r)" % CHOICE)
                    self.assertFalse(b.js("document.querySelector(%r).checked" % CHOICE))
                    self.assert_fit(width)
                    self.tap(CHOICE)
                    self.wait("document.querySelector(%r).checked" % CHOICE)
                    self.assertEqual(b.js("document.querySelector('#skills-source-access').textContent"),
                                     "Selected source text will be sent to opus. This job can add Knowledge entries and Triage items.")
                    self.save_shot("grant-%d-%s" % (width, theme))
                    self.tap(SUBMIT)
                    self.wait("!document.querySelector(%r)" % EDITOR)
                    self.assert_focus(trigger)
                    self.wait("document.querySelector('.skills-card[data-slug=review]').textContent.includes(%r)" % PROFILE)
                    self.enter("/settings/sources", width, theme)
                    self.wait("!!document.querySelector('.source-row')")
                    remove = ".source-row button:last-child"
                    self.tap(remove)
                    self.assert_focus(".source-dialog button:first-of-type")
                    self.assertEqual(b.js("document.querySelector('#source-remove-question').textContent"),
                                     "Remove " + name + "? Jobs using it will stop and need their source selections updated.")
                    self.tap(".source-dialog button[type=submit]")
                    self.wait("!document.querySelector('.source-row')")
                    self.assert_focus(CONNECT)
                    self.enter("/skills", width, theme)
                    self.edit()
                    self.wait("!!document.querySelector('.source-choice button:not([hidden])')")
                    self.assertTrue(b.js("document.querySelector(%r).disabled" % CHOICE))
                    self.tap(".source-choice button")
                    self.tap(SUBMIT)
                    self.wait("!document.querySelector(%r)" % EDITOR)
                    with closing(db.connect(b.db_path)) as conn:
                        self.assertEqual(skills.show(conn, "demo", "review")["job"]["source_ids"], [])

    def test_protocol_review_approval_and_write_prompt(self):
        with closing(db.connect(self.b.db_path)) as conn:
            approved = program(conn, "approved-fixture", approved=True)
            waiting = program(conn, "waiting-fixture", code="import random")
        try:
            self.enter("/settings/sources", 390, "light")
            self.wait("document.querySelectorAll('.source-row').length === 2")
            self.assertIn("Approved by the PM on 3 Dec at ",
                          self.b.js("document.querySelector('.source-row').textContent"))
            self.tap(".source-row:last-child button:nth-child(2)")
            self.wait("document.querySelector('.source-dialog pre')?.textContent.includes('## Input')")
            headings = self.b.js("Array.from(document.querySelectorAll('.source-dialog h3'), h => h.textContent)")
            self.assertEqual(headings, ["Protocol", "Checks", "Listing", "Digest", "Code"])
            self.assertIn("This list helps you read the code. It cannot prove what the code does.",
                          self.b.js("document.querySelector('.source-dialog').textContent"))
            self.assertTrue(self.b.js("document.querySelector('.source-dialog button.primary').disabled"))
            self.assert_fit(390)
            self.save_shot("review-390-light")
            self.b.key("Escape")
            self.wait("!document.querySelector('.source-dialog[open]')")
            write = "#settings-sources .source-actions button:first-child"
            self.tap(write)
            self.wait("!!document.querySelector('#ask[open] textarea')")
            self.assertEqual(self.b.js("document.querySelector('#ask textarea').value"),
                             "Help me write a source for saved jobs. It should read: ")
            self.assertEqual(self.b.js("document.querySelector('#ask-compose-note').textContent"),
                             "Never type a password here. You will enter it in your terminal.")
            self.b.key("Escape")
            self.wait("!document.querySelector('#ask[open]')")
            self.assert_focus(write)
        finally:
            with closing(db.connect(self.b.db_path)) as conn:
                for source in (approved, waiting):
                    skill_sources.remove(conn, source["name"])

    def test_approve_checked_program_and_read_activity(self):
        name = "browser-proposal"
        code = INGEST + "\nif False:\n    open('scratch.txt', 'w')\n"
        with tempfile.TemporaryDirectory() as tmp, closing(db.connect(self.b.db_path)) as conn:
            draft = Path(tmp) / "draft"
            write_version(draft, code=code, manifest=dict(MANIFEST, name=name))
            proposal = source_approve.propose(conn, name, draft, project="demo")
        try:
            self.enter("/settings/sources", 390, "dark")
            approve = "button[aria-label='Approve for browser-proposal']"
            self.wait("!!document.querySelector(%r)" % approve)
            self.tap(approve)
            checkbox = ".source-dialog input[type=checkbox]"
            self.wait("!!document.querySelector(%r)" % checkbox)
            self.assert_fit(390)
            self.tap(checkbox)
            self.wait("document.querySelector(%r)?.checked" % checkbox)
            self.save_shot("approve-390-dark")
            self.b.key("Tab")
            self.b.key("Tab")
            self.assert_focus(".source-dialog button[type=submit]")
            self.b.key("Enter")
            self.wait("!document.querySelector('.source-dialog[open]')")
            self.wait("document.querySelector('.source-row')?.textContent.includes('Approved by you')")
            self.enter("/", 1440, "dark")
            version = proposal["digest"].removeprefix("sha256:")[:12]
            sentence = "You approved the source %s (version %s). Read its protocol." % (name, version)
            self.wait("document.querySelector('#activity')?.getBoundingClientRect().width > 0 && "
                      "document.querySelector('#activity').innerText.includes(%r)" % sentence)
            self.save_shot("approval-activity-1440-dark")
        finally:
            with closing(db.connect(self.b.db_path)) as conn:
                skill_sources.remove(conn, name)

    def test_external_removal_preserves_the_open_draft_and_focus(self):
        b = self.b
        with closing(db.connect(b.db_path)) as conn:
            source = connect(conn, folder(self.notes, "draft-fixture"))
        try:
            self.enter("/skills", 1024, "light")
            self.edit()
            self.wait("!!document.querySelector(%r)" % CHOICE)
            self.tap(CHOICE)
            self.focus("#skills-field-title")
            self.type(" draft")
            with closing(db.connect(b.db_path)) as conn:
                skill_sources.remove(conn, source["name"])
            self.wait("!!document.querySelector('.source-choice button:not([hidden])')")
            self.assert_focus("#skills-field-title")
            draft = b.js("document.querySelector('#skills-field-title').value")
            self.assertIn(" draft", draft)
            self.tap(SUBMIT)
            self.wait("document.querySelector('#skills-editor-error')?.textContent === 'This source was removed.'")
            self.assertEqual(b.js("document.querySelector('#skills-field-title').value"), draft)
            self.tap(".source-choice button")
            self.tap(EDITOR + " .skills-editor-actions button:first-child")
            self.wait("!document.querySelector(%r)" % EDITOR)
        finally:
            with closing(db.connect(b.db_path)) as conn:
                skill_sources.remove(conn, source["name"])
