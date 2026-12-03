"""Loopback source routes and real input in Settings and the saved-job editor."""

from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from pmtool import db, lan_rules, server, skill_sources, skills, text_mask
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests.test_server import ServerTestCase
from tests.test_skill_sources_store import (
    JOB, MAIL, PUBLIC, connect, copied_mail, fake_reader, folder, guard_keychain,
)

SOURCES = "/api/sources"
EDITOR = ".skills-dialog[open]"
SUBMIT = EDITOR + " button[type=submit]"
CONNECT = "#settings-sources > button"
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
            self.assertEqual(self.post(SOURCES, choice, status=409),
                             {"error": "A source already uses this name."})
        self.assertEqual(response.status, 201, raw)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        source = json.loads(raw)["source"]
        self.assertEqual(set(source), PUBLIC)
        self.assertEqual(source["content_kind"], "notes")
        response, raw = self.request("GET", SOURCES)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(json.loads(raw), {"sources": [source]})
        item = SOURCES + "/" + str(source["id"])
        checked = self.post(item + "/check", {})["source"]
        self.assertEqual(checked["state"], "unavailable")
        self.assertEqual(self.post(item + "/check", {"password": "never"}, status=400),
                         {"error": "Send an empty object.", "field": "body"})
        response, raw = self.request("DELETE", item)
        self.assertEqual(response.status, 200, raw)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        body = json.loads(raw)
        self.assertEqual(set(body), {"source", "stops_requested", "credential_removed"})
        self.assertEqual(body["source"]["state"], "disconnected")
        self.assertEqual(body["stops_requested"], 0)
        self.assertIsNone(body["credential_removed"])
        self.assertEqual(self.get(SOURCES), {"sources": []})
        self.assertEqual(self.post(item + "/check", {}, status=409),
                         {"error": skill_sources.DISCONNECTED})
        response, raw = self.request("DELETE", SOURCES + "/999")
        self.assertEqual((response.status, json.loads(raw)), (404, {"error": "Unknown source."}))
        self.assertEqual(self.post(SOURCES, dict(MAIL, config={}), status=400)["field"], "config")
        self.assertEqual(self.post(SOURCES, MAIL, status=409),
                         {"error": "Passwords are stored only for the real data folder."})

    def test_disconnect_copied_mail(self):
        with closing(db.connect(self.dbfile)) as conn:
            source = copied_mail(conn)
        response, raw = self.request("DELETE", SOURCES + "/" + str(source["id"]))
        self.assertEqual(response.status, 200, raw)
        body = json.loads(raw)
        self.assertEqual(body["source"]["state"], "disconnected")
        self.assertEqual(body["stops_requested"], 0)
        self.assertIsNone(body["credential_removed"])

    def test_lan_origin_write_token_and_saved_job_role(self):
        methods = [("GET", SOURCES, None), ("POST", SOURCES, MAIL),
                   ("POST", SOURCES + "/1/check", {}), ("DELETE", SOURCES + "/1", None)]
        with mock.patch.object(lan_rules, "on_network", return_value=True):
            for method, path, body in methods:
                response, _ = self.request(method, path, body)
                self.assertEqual(response.status, 403)
        for method, path, body in methods:
            response, _ = self.request(method, path, body, {"X-PM-Skill-Run": "1"})
            self.assertEqual(response.status, 403)
        response, _ = self.request("POST", SOURCES, MAIL, {server.TOKEN_HEADER: None})
        self.assertEqual(response.status, 403)
        response, _ = self.request("POST", SOURCES, MAIL, {"Origin": "https://invalid.test"})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.get(SOURCES), {"sources": []})

    def test_background_check_and_mcp_tombstone(self):
        body = {"kind": "mcp", "name": "Fixture MCP", "config": {
            "port": 43123, "server": "fixture", "version": "1", "kind": "calendar",
            "scope_id": "fixture-calendar"}}
        source = self.post(SOURCES, body, status=201)["source"]
        item = SOURCES + "/" + str(source["id"])
        checker = mock.Mock(return_value="ready")
        with fake_reader(check=checker):
            result = self.post(item + "/check", {})["source"]
        checker.assert_called_once_with("mcp", body["config"],
                                        source_id=source["id"], foreground=False)
        self.assertEqual(result["state"], "ready")
        for expected in ("calendar", None):
            response, raw = self.request("DELETE", item)
            self.assertEqual(response.status, 200, raw)
            self.assertEqual(json.loads(raw)["source"]["content_kind"], expected)

    def test_grant_views_hide_source_metadata_on_lan(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.post(SOURCES, folder(Path(tmp).resolve()), status=201)["source"]
        job = self.post("/api/skills/alpha", dict(JOB, source_ids=[source["id"]]),
                        status=201)["job"]
        self.assertEqual(job["source_ids"], [source["id"]])
        self.assertEqual(job["sources"], [source])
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

    def test_imap_connect_refusal(self):
        self.enter("/settings/sources", 390, "light")
        self.wait("!!document.querySelector(%r)" % (CONNECT + ":not([hidden])"))
        self.tap(CONNECT)
        self.type(MAIL["name"])
        self.b.key("Tab")
        for event in ("rawKeyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=event, key="ArrowDown",
                            code="ArrowDown", windowsVirtualKeyCode=40)
        for field in ("host", "account", "mailbox"):
            self.b.key("Tab")
            self.type(MAIL["config"][field])
        self.b.key("Enter")
        self.wait("document.querySelector('.source-dialog .field-error:not([hidden])')"
                  "?.textContent === 'Passwords are stored only for the real data folder.'")
        self.assert_focus(".source-dialog .field-error")
        self.save_shot("imap-refused-390-light")
        self.b.key("Escape")
        self.wait("!document.querySelector('.source-dialog[open]')")

    def test_connect_choose_and_disconnect_at_all_widths_and_themes(self):
        b = self.b
        for width in (390, 1024, 1440):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    name = "Fixture notes %s %s" % (width, theme)
                    self.enter("/settings/sources", width, theme)
                    self.wait("!!document.querySelector(%r)" % (CONNECT + ":not([hidden])"))
                    self.assertIn("No sources connected.", b.js("document.querySelector('#settings-sources').textContent"))
                    self.assert_fit(width)
                    self.focus(CONNECT)
                    b.key("Enter")
                    self.assert_focus(".source-dialog input")
                    self.assert_fit(width)
                    self.type(name)
                    b.key("Tab")
                    self.assert_focus(".source-dialog select")
                    b.key("Tab")
                    self.type(str(self.notes))
                    self.save_shot("connect-%d-%s" % (width, theme))
                    b.key("Enter")
                    self.wait("document.querySelector('.source-row')?.textContent.includes('Ready')")
                    self.assert_focus(CONNECT)
                    self.tap(".source-row button")
                    self.wait("document.querySelector('.source-row')?.textContent.includes('Ready')")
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
                    self.assertEqual(b.js("document.querySelector('#source-disconnect-question').textContent"),
                                     "Disconnect " + name + "? Jobs using it will stop and cannot run until their sources are updated. Past results remain.")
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

    def test_source_type_fields_and_setup_instructions(self):
        b = self.b
        self.enter("/settings/sources", 390, "light")
        self.wait("!!document.querySelector(%r)" % (CONNECT + ":not([hidden])"))
        self.tap(CONNECT)
        self.focus(".source-dialog select")
        for field, expected in (("IMAP server", ["IMAP server", "Account", "Mailbox"]),
                                ("Folder ID", ["Folder ID"]), ("Calendar ID", ["Calendar ID"]),
                                ("Port", ["Port", "Server name", "Server version", "Content type", "Scope ID"])):
            for event in ("rawKeyDown", "keyUp"):
                b.cdp.call("Input.dispatchKeyEvent", type=event, key="ArrowDown",
                           code="ArrowDown", windowsVirtualKeyCode=40)
            self.wait("document.querySelector('.source-fields label span')?.textContent === %r" % field)
            self.assertEqual(b.js("[...document.querySelectorAll('.source-fields label span')].map(x => x.textContent)"),
                             expected)
        self.assertIn("This connection is available in its host. Choose a compatible local reader to use it in SkillPM.",
                      b.js("document.querySelector('.source-dialog').textContent"))
        self.assert_fit(390)
        b.key("Escape")
        self.wait("!document.querySelector('.source-dialog[open]')")
        self.assert_focus(CONNECT)
        with closing(db.connect(b.db_path)) as conn:
            mail = copied_mail(conn)
            apple = connect(conn, {"kind": "apple_calendar", "name": "Fixture calendar",
                                   "config": {"container_id": "fixture"}})
        try:
            self.wait("document.querySelectorAll('.source-row').length === 2")
            text = b.js("document.querySelector('.source-list').textContent")
            self.assertIn("In your terminal, run pm source set-password %d, then check access." %
                          mail["id"], text)
            self.assertIn("In the terminal that starts the board, run pm source check %d and allow Automation if asked." %
                          apple["id"], text)
        finally:
            with closing(db.connect(b.db_path)) as conn:
                skill_sources.disconnect(conn, mail["id"])
                skill_sources.disconnect(conn, apple["id"])

    def test_external_disconnect_preserves_the_open_draft_and_focus(self):
        b = self.b
        with closing(db.connect(b.db_path)) as conn:
            source = connect(conn, folder(self.notes, "Draft fixture"))
        try:
            self.enter("/skills", 1024, "light")
            self.edit()
            self.wait("!!document.querySelector(%r)" % CHOICE)
            self.tap(CHOICE)
            self.focus("#skills-field-title")
            self.type(" draft")
            with closing(db.connect(b.db_path)) as conn:
                skill_sources.disconnect(conn, source["id"])
            self.wait("!!document.querySelector('.source-choice button:not([hidden])')")
            self.assert_focus("#skills-field-title")
            draft = b.js("document.querySelector('#skills-field-title').value")
            self.assertIn(" draft", draft)
            self.tap(SUBMIT)
            self.wait("document.querySelector('#skills-editor-error')?.textContent === 'This source was disconnected.'")
            self.assertEqual(b.js("document.querySelector('#skills-field-title').value"), draft)
            self.tap(".source-choice button")
            self.tap(EDITOR + " .skills-editor-actions button:first-child")
            self.wait("!document.querySelector(%r)" % EDITOR)
        finally:
            with closing(db.connect(b.db_path)) as conn:
                skill_sources.disconnect(conn, source["id"])
