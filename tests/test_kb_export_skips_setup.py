"""pm kb export --format import leaves pm's own setup page out, and pm kb
import skips one that an older file carries (kb-export-skips-setup-page).

The setup page (pmtool/kb_setup.py) holds one project's and one machine's
facts in a block only pm rewrites; imported into another project it
arrived as an ordinary page with the first project's repository, test
command and home. Another project gets its own from ``pm kb setup``. The
Markdown export (to read) still has it."""

import json
import os

from pmtool import db, kb, kb_import, kb_setup
from tests.test_kb import KBTestCase


class ExportLeavesSetupOut(KBTestCase):
    def setUp(self):
        super().setUp()
        self.pm("kb", "add", "lock", "Merge lock", "--summary", "d")
        self.pm("kb", "setup")
        self.slug, _ = kb_setup.own_state(self.conn, "demo")
        self.assertEqual(self.slug, "setup")

    def slugs(self, doc):
        return [e["slug"] for e in doc["entries"]]

    def test_left_out_of_the_import_format_and_said(self):
        d = self.pj("kb", "export", "--format", "import")
        self.assertEqual(self.slugs(d["document"]), ["lock"])
        self.assertEqual(d["left_out"], ["setup"])
        rc, out, err = self.run_pm("-p", "demo", "kb", "export", "--format",
                                   "import")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.slugs(json.loads(out)), ["lock"])
        self.assertIn("left out pm's own setup page (setup)", err)
        self.assertNotIn(kb_setup.START, out)

    def test_named_on_the_command_line_it_is_still_left_out(self):
        path = os.path.join(self.tmp, "kb.json")
        out = self.pm("kb", "export", "setup", "lock", "--format", "import",
                      "--out", path)
        self.assertIn("wrote %s; left out pm's own setup page (setup)" % path,
                      out)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(self.slugs(json.load(f)), ["lock"])

    def test_markdown_export_keeps_it(self):
        self.assertIn(kb_setup.START, self.pm("kb", "export"))

    def test_nothing_said_without_a_setup_page(self):
        d = self.pj("kb", "export", "lock", "--format", "import")
        self.assertEqual(d["left_out"], [])
        rc, out, err = self.run_pm("-p", "demo", "kb", "export", "lock",
                                   "--format", "import")
        self.assertEqual((rc, err), (0, ""))

    def test_a_copy_of_the_block_under_another_slug_is_left_out(self):
        body = kb.get_entry(self.conn, "demo", "setup")["body"]
        self.pm("kb", "add", "copied", "A copy", "--kind", "page", "--body",
                body)
        left = []
        doc = kb_import.export(self.conn, "demo", left_out=left)
        self.assertEqual(self.slugs(doc), ["lock"])
        self.assertEqual(sorted(left), ["copied", "setup"])

    def test_import_elsewhere_brings_only_the_project_entries(self):
        path = os.path.join(self.tmp, "kb.json")
        self.pm("kb", "export", "--format", "import", "--out", path)
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["project"] = "other"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        db.upsert_project(self.conn, "other")
        self.ok("-p", "other", "kb", "import", path)
        self.assertEqual([e["slug"] for e in kb.list_entries(
            self.conn, "other")], ["lock"])


class ImportSkipsSetupPage(KBTestCase):
    """A file written before the export left it out still carries it."""

    def test_an_old_files_setup_page_is_skipped_with_a_note(self):
        self.pm("kb", "setup")
        e = kb.get_entry(self.conn, "demo", "setup")
        doc = {"format": kb_import.FORMAT, "version": kb_import.VERSION,
               "entries": [{"slug": "setup", "kind": "page",
                            "title": e["title"], "body": e["body"]},
                           {"slug": "lock", "title": "Merge lock"}]}
        path = os.path.join(self.tmp, "old.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        db.upsert_project(self.conn, "other")
        d = self.j("-p", "other", "kb", "import", path, "--dry-run")
        acts = {x["slug"]: x["action"] for x in d["entries"]}
        self.assertEqual(acts, {"setup": "skip", "lock": "add"})
        self.assertTrue(any("pm's own setup page from another project" in n
                            for n in d["notes"]), d["notes"])
        self.ok("-p", "other", "kb", "import", path)
        self.assertEqual([x["slug"] for x in kb.list_entries(
            self.conn, "other")], ["lock"])
