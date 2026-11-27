"""``GET /api/transcript/<project>/<slug>`` and ``GET /api/transcripts/
<project>``: read-only, only the recorded file, masked, paginated."""

import json
import os
import shutil
import urllib.parse

from pmtool import db, runs, transcripts
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "transcripts")


class TestTranscriptAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        transcripts._INDEX.clear()
        self.dir = os.path.realpath(self._tmp.name)
        self.src = os.path.join(self.dir, "agent.jsonl")
        shutil.copy(os.path.join(FIX, "session.jsonl"), self.src)
        conn = db.connect()
        runs.start_run(conn, "alpha", "api", model="opus")
        transcripts.record(conn, "alpha", "api", self.src)
        conn.close()

    def test_live_read(self):
        d = self.get("/api/transcript/alpha/api")
        self.assertEqual((d["state"], d["source"]), ("live", self.src))
        self.assertEqual(d["run"]["run"], 1)
        self.assertTrue(d["run"]["open"])
        self.assertEqual(d["run"]["model"], "opus")
        self.assertEqual(d["counts"], {"messages": 3, "tool_calls": 2,
                                       "errors": 1, "output": 0})
        self.assertEqual(len(d["items"]), 10)
        self.assertFalse(d["more"])
        self.assertEqual(d["bytes"], os.path.getsize(self.src))
        body = json.dumps(d)
        for secret in ("sk-ant-api03-FAKE", "ghp_FAKE", "abcdefghijklmnop123"):
            self.assertNotIn(secret, body)

    def test_pages_follow_a_growing_file(self):
        first = self.get("/api/transcript/alpha/api?limit=4")
        self.assertTrue(first["more"])
        got = [it["i"] for it in first["items"]]
        cursor = first["next"]
        while True:
            d = self.get("/api/transcript/alpha/api?limit=4&after="
                         + urllib.parse.quote(cursor))
            got += [it["i"] for it in d["items"]]
            cursor = d["next"]
            if not d["more"]:
                break
        self.assertEqual(got, list(range(10)))
        with open(self.src, "a") as f:
            f.write(json.dumps({"type": "assistant", "message": {
                "content": [{"type": "text", "text": "one more"}]}}) + "\n")
        d = self.get("/api/transcript/alpha/api?after="
                     + urllib.parse.quote(cursor))
        self.assertEqual([(it["i"], it["text"]) for it in d["items"]],
                         [(10, "one more")])
        tail = self.get("/api/transcript/alpha/api?tail=2")
        self.assertEqual([it["i"] for it in tail["items"]], [9, 10])

    def test_archived_after_finish_and_missing(self):
        conn = db.connect()
        runs.finish_run(conn, "alpha", "api", "ok")
        conn.close()
        os.unlink(self.src)
        d = self.get("/api/transcript/alpha/api")
        self.assertEqual(d["state"], "archived")
        self.assertFalse(d["run"]["open"])
        self.assertEqual(len(d["items"]), 10)
        os.unlink(d["source"])
        d = self.get("/api/transcript/alpha/api")
        self.assertEqual((d["state"], d["reason"]), ("missing", "gone"))
        self.assertEqual(d["items"], [])

    def test_never_opens_a_path_from_the_request(self):
        # Query values that look like paths change nothing: only the
        # recorded file is read.
        for q in ("?path=/etc/passwd", "?source=../../etc/passwd",
                  "?file=" + urllib.parse.quote(os.path.join(ROOT, "README.md"))):
            d = self.get("/api/transcript/alpha/api" + q)
            self.assertEqual(d["source"], self.src)
        self.error("GET", "/api/transcript/alpha/api?after=../../etc", 400)
        self.error("GET", "/api/transcript/alpha/..%2F..%2Fetc", 404)
        self.error("GET", "/api/transcript/alpha/api?run=0", 400)
        self.error("GET", "/api/transcript/alpha/api?run=7", 404)
        self.error("GET", "/api/transcript/nope/api", 404)
        self.error("GET", "/api/transcript/alpha/nope", 404)

    def test_recorded_symlink_out_of_the_roots_is_refused(self):
        os.unlink(self.src)
        os.symlink(os.path.join(ROOT, "README.md"), self.src)
        d = self.get("/api/transcript/alpha/api")
        self.assertEqual((d["state"], d["reason"]), ("missing", "outside"))
        self.assertNotIn("claude-pm", json.dumps(d["items"]))

    def test_a_recorded_path_outside_the_roots_is_refused(self):
        conn = db.connect()
        t = db.get_task(conn, "alpha", "ui")
        runs.start_run(conn, "alpha", "ui")
        # Written straight to the DB, past `pm run attach`'s own check.
        db.log_event(conn, "alpha", runs.TRANSCRIPT, t["id"], {
            "run": 1, "transcript": os.path.join(ROOT, "README.md")})
        conn.close()
        d = self.get("/api/transcript/alpha/ui")
        self.assertEqual((d["state"], d["reason"]), ("missing", "outside"))
        self.assertEqual(d["items"], [])

    def test_no_runs_is_404_and_no_writes(self):
        self.assertIn("no runs", self.error("GET", "/api/transcript/beta/docs",
                                            404))
        for method in ("POST", "PUT", "DELETE"):
            resp, _ = self.request(method, "/api/transcript/alpha/api",
                                     body={} if method != "DELETE" else None,
                                     headers={"Origin": "http://" + self.host})
            self.assertEqual(resp.status, 405)

    def test_index(self):
        d = self.get("/api/transcripts/alpha")
        self.assertEqual(d["tasks"], {"api": {"run": 1, "open": True}})
        self.assertEqual(self.get("/api/transcripts/beta")["tasks"], {})
        self.error("GET", "/api/transcripts/nope", 404)
