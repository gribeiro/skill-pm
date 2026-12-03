"""Source requests, project review queues and terminal-only secret setup."""

from contextlib import closing
import json
import os
import sys
import types
import unittest
from unittest import mock

from pmtool import assistant, cli, db, pm_gate, server, source_versions
from tests.test_cli import CLITestCase
from tests.test_lan import LanCase, SECRET_PROJECT
from tests.test_server import ServerTestCase
from tests.test_skill_sources_settings import BROWSER, Browser, prepare
from tests.test_skill_sources_store import guard_keychain, program

NAME = "team-mail"
SLUG = "source-" + NAME
KEY = "setup:source:team-mail:password"
COMMAND = "pm source secret team-mail password"
QUESTION = "Source team-mail needs its secret password. Run " + COMMAND + " in your terminal."
PREFILL = "Help me write a source for saved jobs. It should read: "
HINT = "Never type a password here. You will enter it in your terminal."


def proposal(conn, project, name=NAME, secrets=("password",)):
    """The source propose writer owns this metadata and the version files."""
    row = program(conn, name, secrets=secrets)
    with db.write_tx(conn):
        conn.execute("UPDATE skill_sources SET proposal_project = ?, proposer_task = ? WHERE id = ?",
                     (project, "source-" + name, row["id"]))
    return {"name": name, "digest": row["proposed_digest"], "proposer_task": "source-" + name}


class SourceWriterTasks(CLITestCase):
    def test_prompt_and_task_template(self):
        prompt = assistant.render_prompt("demo", 12)
        for text in (PREFILL.strip(), "exact folder", "Sign-in", "Lookback",
                     "app password", "Never request or copy a password",
                     "source-<name>", "--template source-writer --label from-user"):
            self.assertIn(text, prompt)
        self.assertIn("source-writer", {row["name"] for row in
                                        self.j("template", "list")["templates"]})
        template = self.j("template", "show", "source-writer")["body"]
        detail = template.replace("[[Lowercase source name used in source-<name>]]", NAME)
        detail = detail.replace("[[The exact folder, service, account or collection to read, and how it is reached]]",
                                "The Standup mailbox on the fixture server.")
        detail = detail.replace("[[The window, limits and what the user wants to read]]",
                                "The latest 7 days, at most 5 messages.")
        detail = detail.replace("[[The sign-in method and any needed secret names, or none]]",
                                "App password, key name password.")
        task = self.j("-p", "demo", "task", "add", SLUG, "Write team mail source",
                      "--label", "from-user", "--template", "source-writer", "--detail", detail)
        self.assertEqual(task["detail"], detail.rstrip())
        self.assertNotIn("[[", task["detail"])
        for text in ("`protocol.md` first", "Fetch reads", "Map has no access",
                     "pm source check-output", "pm source propose NAME --from FOLDER", "## Done when"):
            self.assertIn(text, task["detail"])

    def test_assistant_cannot_cross_the_source_writer_or_terminal_boundary(self):
        env = {"PM_AGENT": "1", "PM_REQUEST": "demo/12"}
        parser = cli.build_parser([], plugins=False)
        for argv in (("propose", NAME, "--from", "missing"), ("approve", NAME, "0123456789ab"),
                     ("secret", NAME, "password"), ("try", NAME)):
            args = parser.parse_args(["source", *argv])
            for force in (False, True):
                with self.subTest(command=argv[0], force=force):
                    with self.assertRaises(pm_gate.Refused) as caught:
                        pm_gate.check(None, args, force=force, environ=env)
                    self.assertEqual(str(caught.exception), pm_gate.SOURCE_ASSISTANT_TEXT)

    def test_status_lists_only_pending_proposals_in_the_project(self):
        with closing(db.connect()) as conn:
            db.upsert_project(conn, "demo")
            db.upsert_project(conn, "other")
            pending = proposal(conn, "demo")
            other = proposal(conn, "other", "other-source")
            revision = proposal(conn, "demo", "revision")
            with db.write_tx(conn):
                conn.execute("UPDATE skill_sources SET state = 'ready', approved_digest = 'old'"
                             " WHERE name = 'revision'")
        self.assertEqual(self.j("-p", "demo", "status")["source_proposals"], [revision, pending])
        self.assertEqual(self.j("-p", "other", "status")["source_proposals"], [other])
        self.assertIn("Source proposals (waiting on the PM): revision (",
                      self.ok("-p", "demo", "status"))
        with closing(db.connect()) as conn, db.write_tx(conn):
            conn.execute("UPDATE skill_sources SET approved_digest = proposed_digest"
                         " WHERE name = 'revision'")
            conn.execute("UPDATE skill_sources SET state = 'removed', removed = ? WHERE name = ?",
                         (db.now(), NAME))
        self.assertNotIn("source_proposals", self.j("-p", "demo", "status"))


class SourceSecretNeedsRoute(ServerTestCase):
    def setUp(self):
        super().setUp()
        guard_keychain(self.addCleanup)
        with closing(db.connect(self.dbfile)) as conn:
            proposal(conn, "alpha", secrets=("password", "token"))
            proposal(conn, "alpha", "without-secret", secrets=())
        self.presence = mock.Mock(return_value={"password": False, "token": True})
        patch = mock.patch.dict(sys.modules, {"pmtool.source_secrets": types.SimpleNamespace(
            status=self.presence)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_missing_secret_is_a_local_read_only_item_and_clears(self):
        path = "/api/needs?project=alpha&rows="
        before = self.get(path)
        (item,) = before["items"]
        self.assertEqual(before["count"], 1)
        self.assertEqual(item["key"], KEY)
        self.assertEqual(item["kind"], "setup")
        self.assertEqual(item["question"], QUESTION)
        self.assertEqual(item["command"], COMMAND)
        self.assertEqual(item["questions"], [])
        self.assertIs(item["read_only"], True)
        self.presence.assert_called_once_with(os.path.realpath(self.dbfile), NAME, ["password", "token"])
        answer = "/api/needs/alpha/answer"
        response = self.post(answer, {"key": KEY, "answers": []}, status=400)
        self.assertIn(COMMAND, response["error"])
        # Standing in for a successful terminal write. Only presence changes.
        self.presence.return_value["password"] = True
        after = self.get(path)
        self.assertEqual((after["items"], after["count"], after["answered"]), ([], 0, []))

    def test_approved_or_changed_bundle_needs_no_proposal_secret(self):
        with closing(db.connect(self.dbfile)) as conn:
            path = source_versions.directory(conn) / NAME / "proposed" / "ingest.py"
            path.write_text("# Edited after proposal\n")
        self.assertEqual(self.get("/api/needs?project=alpha")["items"], [])
        with closing(db.connect(self.dbfile)) as conn, db.write_tx(conn):
            conn.execute("UPDATE skill_sources SET approved_digest = proposed_digest WHERE name = ?",
                         (NAME,))
        self.assertEqual(self.get("/api/needs?project=alpha")["items"], [])
        self.presence.assert_not_called()


class SourceSecretNeedsOnLan(LanCase):
    def test_source_setup_is_invisible_and_cannot_be_answered_on_lan(self):
        guard_keychain(self.addCleanup)
        with closing(db.connect(self.dbfile)) as conn:
            proposal(conn, SECRET_PROJECT)
        cookie = self.cookie()
        presence = mock.Mock()
        with mock.patch.dict(sys.modules, {"pmtool.source_secrets": types.SimpleNamespace(status=presence)}):
            response, raw = self.request("GET", "/api/needs?project=" + SECRET_PROJECT, cookie=cookie)
            self.assertEqual(response.status, 200, raw)
            self.assertEqual(json.loads(raw)["items"], [])
            response, raw = self.request(
                "POST", "/api/needs/" + SECRET_PROJECT + "/answer", cookie=cookie,
                body={"key": KEY, "answers": []}, headers={
                    server.TOKEN_HEADER: self.page_token(cookie), "Origin": "http://" + self.host})
            self.assertEqual(response.status, 403, raw)
        presence.assert_not_called()


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SourceWriteFlowInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        guard_keychain(cls.addClassCleanup)
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)

    def press(self, selector):
        self.b.wait("!!document.querySelector(%r)?.getClientRects().length" % selector, 15)
        self.b.js("document.querySelector(%r).focus()" % selector)
        self.b.key("Enter")

    def dialog_open(self):
        self.b.wait("document.activeElement.id === 'ask-text'", 15)

    def test_source_drafts_from_settings_and_editor_at_three_widths(self):
        b = self.b
        settings = "#settings-sources .source-actions button:first-child:not([hidden])"
        editor = ".skills-dialog[open] .skills-commands button.quiet"
        for width in (390, 1024, 1440):
            b.size(width, 844 if width == 390 else 900, mobile=width == 390, touch=width == 390)
            for theme in ("light", "dark"):
                b.cdp.call("Emulation.setEmulatedMedia", features=[
                    {"name": "prefers-color-scheme", "value": theme},
                    {"name": "prefers-reduced-motion", "value": "reduce"}])
                for surface, route, trigger in (("settings", "/settings/sources", settings),
                                                ("editor", "/skills", editor)):
                    with self.subTest(width=width, theme=theme, surface=surface):
                        b.open(route + "?project=demo", rendered=False)
                        b.js("""sessionStorage.removeItem('pm-ask-source-draft');
                                sessionStorage.setItem('pm-ask-draft', 'An unrelated draft')""")
                        if surface == "editor":
                            self.press(".skills-card[data-slug='review'] .skills-card-actions")
                            b.key("Enter")
                        self.press(trigger)
                        self.dialog_open()
                        self.assertEqual(b.js("document.activeElement.value"), PREFILL)
                        self.assertEqual(b.js("document.querySelector('#ask-compose-note').textContent"), HINT)
                        self.assertIn("ask-compose-note", b.js(
                            "document.activeElement.getAttribute('aria-describedby')").split())
                        b.cdp.call("Input.insertText", text="the stand-up notes")
                        self.assertEqual(b.js("document.activeElement.value"), PREFILL + "the stand-up notes")
                        self.assertTrue(b.js("""(() => {
                          const d = document.querySelector('#ask');
                          const r = d.getBoundingClientRect(), root = document.documentElement;
                          return r.left >= 0 && r.right <= innerWidth && r.top >= 0 &&
                            r.bottom <= innerHeight && d.scrollWidth === d.clientWidth &&
                            root.scrollWidth === root.clientWidth;
                        })()"""))
                        b.shot("write-source-%s-%s-%s" % (surface, width, theme))
                        b.key("Escape")
                        b.wait("!document.querySelector('#ask[open]') && document.activeElement.matches(%r)"
                               % trigger, 15)
                        self.press(trigger)
                        self.dialog_open()
                        self.assertEqual(b.js("document.activeElement.value"), PREFILL + "the stand-up notes")
                        self.assertEqual(b.js("sessionStorage.getItem('pm-ask-draft')"), "An unrelated draft")

    def test_secret_row_refreshes_after_returning_from_terminal(self):
        b = self.b
        b.size(390, 844, mobile=True, touch=True)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": "light"},
            {"name": "prefers-reduced-motion", "value": "reduce"}])
        with closing(db.connect(b.db_path)) as conn:
            for task in db.list_tasks(conn, "demo"):
                if db.needs_you(task):
                    db.update_task(conn, "demo", task["slug"], status="done", owner="pm")
            proposal(conn, "demo")
        present = types.SimpleNamespace(status=mock.Mock(return_value={"password": False}))
        with mock.patch.dict(sys.modules, {"pmtool.source_secrets": present}):
            b.open("/?project=demo", rendered=False)
            row = ".needs-setup-row"
            b.wait("!!document.querySelector(%r)" % row, 15)
            self.assertIn(QUESTION, b.js("document.querySelector(%r).getAttribute('aria-label')" %
                                        (row + " .needs-row")))
            self.assertFalse(b.js("!!document.querySelector(%r)" % (row + " textarea")))
            self.assertEqual(b.js("document.querySelector(%r).textContent" % (row + " code")), COMMAND)
            b.shot("source-secret-390-light")
            present.status.return_value["password"] = True
            b.js("window.dispatchEvent(new Event('focus'))")
            b.wait("!document.querySelector(%r)" % row, 15)
            present.status.return_value["password"] = False
            with closing(db.connect(b.db_path)) as conn:
                db.log_event(conn, "", "skill_source_change", None, {})
            b.wait("!!document.querySelector(%r)" % row, 15)
