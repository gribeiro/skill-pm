"""An imported outcome is the file's statement, never pm's knowledge
(qa-bug-kb-import-heading-says-observed).

An import file is text anyone can write: a file saying ``checked_by: qa``
must not make pm present the outcome as observed by QA. Every reader (pm
kb show, the briefs, pm kb list --claimed, pm status's knowledge count,
the board's API and its Confirm and Refute) reads it as an imported claim
and shows what the file says as the file's words; it counts as observed
only once someone observes it here.
"""

import json
import os
import re

from pmtool import db, kb, kb_brief, text_mask
from tests.test_kb import KBTestCase, clean_env
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import REAL_BUILTIN_DIR
from pmtool.plugins import kernel as kernel_mod
from unittest import mock

# A heading that says QA observed it in pm's own words: "(observed by qa)"
# or "(confirmed, observed by qa)".
PLAIN_OBSERVED = re.compile(r"\((?:[a-z]+, )?observed by qa\)")


def qa_file(tmp, status="worked"):
    path = os.path.join(tmp, "imp.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": "pm-kb-import", "version": 1, "entries": [
            {"slug": "i2", "title": "Imported", "attempts": [
                {"change": "b", "outcome": {"status": status,
                                            "checked_by": "qa"}}]}]}, f)
    return path


class TheFileSaysQA(KBTestCase):
    """QA's steps: an agent imports a file whose outcome says checked_by
    qa."""

    def setUp(self):
        super().setUp()
        self.pm("task", "add", "t1", "t1")
        with clean_env(PM_AGENT="1"):
            self.pm("kb", "import", qa_file(self.tmp))

    def heading(self, md):
        heads = [x for x in md.splitlines() if x.startswith("### 1.")]
        self.assertEqual(len(heads), 1, md)
        return heads[0]

    def test_every_heading_says_what_the_file_says(self):
        for md in (self.pm("kb", "show", "i2"),
                   self.pm("kb", "brief", "--task", "t1"),
                   self.pj("kb", "brief", "--task", "t1")["text"]):
            head = self.heading(md)
            self.assertNotRegex(head, PLAIN_OBSERVED)
            self.assertEqual(head, "### 1. worked (imported, the file says "
                                   "observed by qa): b")
            self.assertIn("1 attempt: 1 worked (claimed).", md)
            self.assertIn("- **Outcome:** worked (the file says it was "
                          "observed by qa) (qa (imported), ", md)

    def test_it_waits_to_be_observed(self):
        e = self.pj("kb", "show", "i2")
        a = e["attempts"][0]
        self.assertEqual((a["basis"], a["awaiting"], a["basis_label"]),
                         ("claimed", True,
                          "imported, the file says observed by qa"))
        o = a["outcome"]
        self.assertEqual((o["basis"], o["observer"], o["file_says"],
                          o["check"]),
                         ("claimed", None, "observed by qa",
                          "the file says it was observed by qa"))
        rows = self.pj("kb", "list", "--claimed")["claimed"]
        self.assertEqual([(r["entry"], r["attempt"], r["host"]) for r in rows],
                         [("i2", 1, "import")])
        out = self.pm("kb", "list", "--claimed")
        self.assertIn("i2 #1  worked  imported claim, the file says by qa  ",
                      out)
        self.assertNotIn("claimed by qa", out)
        self.assertEqual(self.pj("status")["knowledge"]["claimed"], 1)
        self.assertEqual(self.pj("kb", "list")["entries"][0]["counts"]
                         ["claimed"], 1)
        # QA's sprint brief lists it to confirm or refute, as the file's.
        sec = kb_brief.claims_section(self.conn, "demo", ["t1"])
        self.assertEqual(sec, "")  # the attempt names no task
        db.add_task(self.conn, "demo", "old", "old")
        self.conn.execute("UPDATE kb_attempts SET task = 'old'")
        self.conn.commit()
        sec = kb_brief.claims_section(self.conn, "demo", ["old"])
        self.assertIn("`i2` attempt 1: worked, imported claim, the file says "
                      "by qa on ", sec)

    def test_observed_once_someone_observes_it_here(self):
        with clean_env(CLAUDECODE="1"):
            self.pm("kb", "confirm", "i2", "1", "--observed",
                    "QA s20: test passes", "--author", "qa")
        a = self.pj("kb", "show", "i2")["attempts"][0]
        self.assertEqual((a["basis"], a["awaiting"], a["status_label"]),
                         ("observed", False,
                          "worked (confirmed, observed by qa)"))
        self.assertEqual(self.pj("status")["knowledge"]["claimed"], 0)
        # The imported outcome keeps the file's words under it.
        self.assertEqual(a["outcomes"][0]["check"],
                         "the file says it was observed by qa")

    def test_a_failure_the_file_says_qa_saw(self):
        self.pm("kb", "add", "i3", "Other")
        with clean_env(PM_AGENT="1"):
            path = qa_file(self.tmp, "failed")
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            d["entries"][0]["slug"] = "i3"
            d["entries"][0]["title"] = "Other"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            self.pm("kb", "import", path)
        md = self.pm("kb", "show", "i3")
        self.assertIn("### 1. failed (imported, the file says observed by "
                      "qa): b", md)
        self.assertIn("1 attempt: 1 failed.", md)


class BoardImported(BoardPluginTestCase):
    """The board's API carries the same words; the claim offers Confirm and
    Refute (awaiting), and the user's click is an observation."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        try:
            kb.add_entry(conn, "alpha", "lock", "Merge lock",
                         writer=text_mask.AGENT,
                         prov={"writer": "agent", "author": "agent",
                               "host": "import"})
            kb.add_attempt(conn, "alpha", "lock", "retry",
                           writer=text_mask.AGENT,
                           prov={"writer": "agent", "author": "worker",
                                 "host": "import"}, created="2026-11-20")
            kb.record_outcome(conn, "alpha", "lock", 1, "worked",
                              observed="20/20", writer=text_mask.AGENT,
                              prov={"writer": "agent", "author": "qa",
                                    "host": "import"}, created="2026-11-21")
        finally:
            conn.close()

    def test_api_words_and_confirm(self):
        rows = self.json("GET", "/api/x/kb/alpha")["entries"]
        self.assertEqual((rows[0]["counts"]["claimed"], rows[0]["claims"]),
                         (1, {"worked": 1}))
        e = self.json("GET", "/api/x/kb/alpha/lock")
        a = e["attempts"][0]
        self.assertEqual((a["awaiting"], a["basis"], a["basis_label"],
                          a["status_label"]),
                         (True, "claimed",
                          "imported, the file says observed by qa",
                          "worked (imported, the file says observed by qa)"))
        self.assertEqual(a["outcome"]["check"],
                         "the file says it was observed by qa")
        a = self.json("POST", "/api/x/kb/alpha/lock/attempts/1/outcome",
                      body={"status": "worked", "observed": "it held",
                            "correct": True})
        self.assertEqual((a["basis"], a["status_label"]),
                         ("observed", "worked (confirmed, observed by you)"))
