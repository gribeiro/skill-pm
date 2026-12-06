"""Source receipts, Undo controls and privacy at HTTP entry points."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import unittest

from pmtool import db, kb, project_rename, skill_runtime, skills, text_mask, triage
from pmtool import skill_source_outputs as outputs
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import Browser, shot
from tests.test_lan import LanCase, SECRET_PROJECT
from tests.test_skill_source_run import ADDITIONS

PRIVATE = "Private fixture recap"


def seed(conn, project):
    job = skills.add(conn, project, {"slug": "source-recap", "title": "Source recap",
                                     "instructions": "Summarize.", "commands": ["skill done"]},
                     writer=text_mask.USER)["job"]
    stamp = db.now()
    snap = {"slug": job["slug"], "title": job["title"], "max_minutes": 10,
            "sources": [{"id": 1}], "runner": "claude"}
    with db.write_tx(conn):
        run = conn.execute(
            "INSERT INTO skill_runs (project,job_id,job_revision,snapshot_json,state,"
            "started,updated,ended) VALUES (?,?,1,?,'succeeded',?,?,?)",
            (project, job["id"], skills.encode(snap), stamp, stamp, stamp)).lastrowid
        row = skill_runtime._row(conn, run)
        skill_runtime._event(conn, project, row, "skill_run_end", "succeeded")
        refs = {"r1": {"id": 1, "name": "fixture-inbox", "content": "mail",
                       "digest": "sha256:" + "0" * 64, "record": "record:" + "1" * 64}}
        additions = {"knowledge": [dict(ADDITIONS["knowledge"][0], title=PRIVATE)],
                     "triage": [dict(ADDITIONS["triage"][0], title=PRIVATE)]}
        outputs.apply(conn, row, additions, refs)
        item = outputs.receipts(conn, run)[-1]["object_id"]
    return run, item


class SourceResultLanTest(LanCase):
    def test_source_results_counts_events_search_and_direct_reads_are_local(self):
        self.srv.no_plugins = False
        self.lst.no_plugins = False
        project = SECRET_PROJECT
        with closing(db.connect()) as conn:
            run, item = seed(conn, project)
            ordinary = triage.add_item(conn, project, "Ordinary item", "Kept on LAN.")["id"]
            kb.add_entry(conn, project, "ordinary", "Public fixture recap")
        cookie = self.cookie()
        paths = {
            f"/api/skills/{project}/runs/{run}": 404,
            f"/api/skills/{project}/runs?limit=1": 200,
            f"/api/triage/{project}/{item}": 404,
            f"/api/triage/{project}": 200,
            f"/api/x/kb/{project}/source-run-{run}?markdown=1&history=1": 404,
            f"/api/x/kb/{project}?q=fixture": 200,
            f"/api/events?project={project}&since=0": 200,
        }
        for path, status in paths.items():
            with self.subTest(path=path):
                response, raw = self.request("GET", path, cookie=cookie)
                self.assertEqual(response.status, status, raw)
                self.assertNotIn(PRIVATE.encode(), raw)
                self.assertNotIn(b"fixture-inbox", raw)
                if path.endswith("limit=1"):
                    self.assertEqual(json.loads(raw)["runs"], [])
                if path.endswith(f"/triage/{project}"):
                    board = json.loads(raw)
                    self.assertEqual(board["counts"]["new"], 1)
                    self.assertEqual([r["id"] for r in board["items"]], [ordinary])
                if path.endswith("since=0"):
                    self.assertFalse(any(e["data"].get("skill_run") == run
                                         for e in json.loads(raw)["events"]))
        endpoint = f"/api/skills/{project}/runs/{run}/undo"
        response, _ = self.request("POST", endpoint, {}, cookie=cookie, headers={
            "Origin": "http://" + self.host, "X-PM-Token": self.page_token(cookie)})
        self.assertEqual(response.status, 403)
        response, raw = self.request("POST", endpoint, {}, port=self.srv.server_port,
                                     headers={"X-PM-Token": self.srv.write_token})
        self.assertEqual(response.status, 200, raw)
        self.assertEqual(json.loads(raw), {"knowledge": 1, "triage": 1})
        with closing(db.connect()) as conn:
            triage.add_item(conn, project, "After undo", "Visible on LAN.")
        response, raw = self.request("GET", f"/api/events?project={project}&since=0", cookie=cookie)
        self.assertEqual(response.status, 200, raw)
        self.assertNotIn(b"skill_source_undo", raw)
        self.assertIn(b"After undo", raw)

    def test_undo_is_atomic_after_edits_and_idempotent_across_rename_and_concurrent_requests(self):
        project = SECRET_PROJECT
        with closing(db.connect()) as conn:
            run, item = seed(conn, project)
            slug = "source-run-%d" % run
            project_rename.rename(conn, project, "renamed", db_only=True)
            found = kb.get_entry(conn, "renamed", slug)["sources_used"]
            self.assertEqual(found["sources"][0]["name"], "fixture-inbox")

        def undo():
            with closing(db.connect()) as conn:
                return outputs.undo(conn, "renamed", run)

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(undo) for _ in range(2)]
            self.assertEqual([f.result(timeout=10) for f in pending],
                             [{"knowledge": 1, "triage": 1}] * 2)
        with closing(db.connect()) as conn:
            self.assertEqual(len([e for e in db.list_events(conn, "renamed")
                                  if e["kind"] == outputs.UNDO_KIND]), 1)
            db.upsert_project(conn, "another")
            project = "another"
            run, item = seed(conn, project)
            slug = "source-run-%d" % run
            kb.edit_entry(conn, project, slug, summary="Edited.")
            with self.assertRaisesRegex(skills.Conflict, "Nothing was undone"):
                outputs.undo(conn, project, run)
            self.assertEqual(kb.get_entry(conn, project, slug)["summary"], "Edited.")
            self.assertEqual(triage.get_item(conn, project, item)["title"], PRIVATE)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SourceResultUndoInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            cls.run_id, cls.item_id = seed(conn, "demo")

        cls.browser = Browser(cls, n_tasks=2, prepare=prepare)

    def test_source_credit_and_keyboard_undo(self):
        b = self.browser
        project = "demo"
        run = self.run_id
        b.size(390, 844, mobile=True, touch=True)
        b.open(f"/triage?project={project}#item={self.item_id}", rendered=False)
        b.wait("!!document.querySelector('.skill-source-credit')", 20)
        self.assertIn("Sources used", b.js("document.querySelector('.skill-source-credit').textContent"))
        self.assertEqual(b.js("document.documentElement.scrollWidth"), 390)
        b.open(f"/kb?project={project}#entry=source-run-{run}", rendered=False)
        b.wait("!!document.querySelector('.skill-source-credit')", 20)
        self.assertIn("fixture-inbox", b.js("document.querySelector('.skill-source-credit').textContent"))
        b.open(f"/skills?project={project}#run={run}", rendered=False)
        b.wait("!!document.querySelector('[data-focus=undo-additions]')", 20)
        for width, scheme in ((w, s) for w in (390, 1024, 1440) for s in ("light", "dark")):
            b.size(width, 844, mobile=width == 390, touch=width == 390)
            b.cdp.call("Emulation.setEmulatedMedia", features=[
                {"name": "prefers-color-scheme", "value": scheme},
                {"name": "prefers-reduced-motion", "value": "reduce"}])
            b.js("document.querySelector('[data-focus=undo-additions]').focus()")
            b.key("Enter")
            b.wait("!!document.querySelector('dialog[open]')", 20)
            self.assertEqual(b.js("document.activeElement.textContent"), "Cancel")
            self.assertEqual(b.js("document.documentElement.scrollWidth"), width)
            self.assertGreaterEqual(b.js("document.activeElement.getBoundingClientRect().height"),
                                    44 if width == 390 else 24)
            screenshots = os.environ.get("PM_SOURCE_RUN_SHOTS")
            if screenshots:
                shot(b, Path(screenshots) / f"source-run-undo-{width}-{scheme}.png")
            b.key("Escape")
            b.wait("!document.querySelector('dialog[open]')", 20)
            self.assertEqual(b.js("document.activeElement.textContent"), "Undo run additions")
        b.key("Enter")
        b.wait("!!document.querySelector('dialog[open]')", 20)
        b.key("Tab")
        b.key("Enter")
        b.wait("document.querySelector('.skill-run-detail').textContent.includes('Run additions undone.')", 20)
        with closing(db.connect(b.db_path)) as conn:
            self.assertEqual(outputs.undone(conn, run), {"knowledge": 1, "triage": 1})
