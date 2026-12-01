"""The setup page's repository for a project set up from the board alone
(kb-setup-root-from-board, pmtool/kb_setup.py).

The board has no repository, so such a project's page said "not known
yet" until ``pm project set`` ran inside it. Now the first ``pm kb brief``
run inside the repository (every worker reads one) records it, and
Settings > Project says which repository the page names, or that it is not
known yet and the command that records it
(``GET /api/projects/<name>/kb-setup``, static/settings-kb-setup.js)."""

import os

from pmtool import db, kb, kb_setup
from pmtool.plugins import state as state_mod
from tests import board_files
from tests.test_kb import as_user
from tests.test_kb_setup import SetupCase
from tests.test_server import ServerTestCase

UNKNOWN = ("- Repository: not known yet (run `pm project set` inside the "
           "repository).")


class RootFromABrief(SetupCase):
    def setUp(self):
        super().setUp()
        # Set up where pm can't see the repository (the board does this).
        self.ok("-p", "fresh", "project", "set", "--test-cmd", "make t")
        self.assertIn(UNKNOWN, self.page()["body"])
        self.root = kb_setup._tilde(os.path.realpath(self.repo))

    def test_the_first_brief_inside_the_repository_records_it(self):
        self.assertEqual(kb_setup.root_info(self.conn, "fresh")["state"],
                         "unknown")
        self.ok(*self.P, "kb", "brief")
        e = self.page()
        self.assertNotIn(UNKNOWN, e["body"])
        self.assertIn("- Repository: `%s`" % self.root, e["body"])
        self.assertTrue(e["body"].endswith(kb_setup.NOTES))
        info = kb_setup.root_info(self.conn, "fresh")
        self.assertEqual((info["state"], info["shown"], info["page"]),
                         ("known", self.root, "setup"))
        # Once known, a brief writes nothing more.
        n = len(self.setup_events())
        self.ok(*self.P, "kb", "brief")
        self.assertEqual(len(self.setup_events()), n)

    def test_a_brief_outside_the_repository_changes_nothing(self):
        n = len(self.setup_events())
        self.ok("-p", "fresh", "kb", "brief")
        other = self.make_repo("other")
        self.ok("-p", "fresh", "--repo", other, "kb", "brief")
        self.assertEqual(len(self.setup_events()), n)
        self.assertIn(UNKNOWN, self.page()["body"])

    def test_a_page_edited_inside_its_block_is_left_alone(self):
        e = self.page()
        with as_user():
            self.ok("-p", "fresh", "kb", "edit", "setup", "--body",
                    e["body"].replace("make t", "make u"))
        before = self.page()["body"]
        self.assertIsNone(kb_setup.record_root(self.conn, "fresh",
                                               self.repo))
        self.ok(*self.P, "kb", "brief")
        self.assertEqual(self.page()["body"], before)

    def test_root_info_states(self):
        with as_user():
            self.ok("-p", "fresh", "kb", "remove", "setup")
        self.assertEqual(kb_setup.root_info(self.conn, "fresh")["state"],
                         "removed")
        db.upsert_project(self.conn, "empty")
        self.assertEqual(kb_setup.root_info(self.conn, "empty"),
                         {"project": "empty", "page": None, "state": "none",
                          "root": None, "shown": None})
        state_mod.disable(self.conn, "kb", "empty")
        self.addCleanup(state_mod.undisable, self.conn, "kb", "empty")
        self.assertEqual(kb_setup.root_info(self.conn, "empty")["state"],
                         "off")


class KbSetupRoute(ServerTestCase):
    def test_settings_reads_the_state(self):
        self.get("/api/projects/nope/kb-setup", status=404)
        self.assertEqual(self.get("/api/projects/alpha/kb-setup")["state"],
                         "none")
        # A project set up from the board's Settings: not known yet.
        self.post("/api/projects/alpha", {"test_cmd": "make test"})
        d = self.get("/api/projects/alpha/kb-setup")
        self.assertEqual((d["page"], d["state"], d["root"]),
                         ("setup", "unknown", None))
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertIn(UNKNOWN, kb.get_entry(conn, "alpha", "setup")["body"])


class SettingsLine(SetupCase):
    def test_the_module_says_it_with_the_commands(self):
        feats = board_files.features()
        self.assertIn("settings-kb-setup", feats)
        js = board_files.served("settings-kb-setup.js")
        self.assertIn('"/api/projects/" + enc(name) + "/kb-setup"', js)
        self.assertIn('projectRow({ after: "conventions"', js)
        for words in ("Not known yet", '"pm project set"', '"pm kb setup"',
                      '"pm kb brief"', "Repository "):
            self.assertIn(words, js)
        self.assertLessEqual(len(js.splitlines()), 400)
