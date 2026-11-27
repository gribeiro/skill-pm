"""Activity feed noise (feed-noise-2).

One feed row per thing that happened: a relation (logged on both tasks)
is one row, saved views and favourites are quiet, a request shows its
meaningful steps and not the run bookkeeping, run_transcript and a squad
lead's pid/status bookkeeping repeat the row next to them, and the task
sheet's events leave quiet kinds out (the task route's ``skip``). The
per-event rule is eventKind(k, { feed(d, ev) }) (feed-rows.js), applied by
feed.js's inFeed()."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
import urllib.request

from pmtool import db
from tests import board_files
from tests.test_server import ServerTestCase

NODE = shutil.which("node")


class TestTaskEventsSkip(ServerTestCase):
    def get(self, path):
        with urllib.request.urlopen("http://%s%s" % (self.host, path)) as r:
            return json.loads(r.read())

    def test_skip_leaves_quiet_kinds_out_before_the_limit(self):
        conn = db.connect()
        db.log_event(conn, "alpha", "note", "alpha--api", {"text": "first"})
        with conn:
            for kind in ("inbox_read", "inbox_snooze", "favourite_add"):
                db._log(conn, "alpha", kind, "alpha--api", {"kind": "task"})
        conn.close()
        every = self.get("/api/tasks/alpha/api?events=3")
        self.assertEqual([e["kind"] for e in every["events"]],
                         ["favourite_add", "inbox_snooze", "inbox_read"])
        self.assertTrue(every["events_more"])
        some = self.get("/api/tasks/alpha/api?events=3"
                        "&skip=inbox_read,inbox_snooze,favourite_add")
        kinds = [e["kind"] for e in some["events"]]
        self.assertEqual(kinds[0], "note")
        self.assertFalse({"inbox_read", "inbox_snooze", "favourite_add"} & set(kinds))
        self.assertEqual(len(kinds), 2)  # note, task_add: nothing older
        self.assertFalse(some["events_more"])

    def test_the_sheet_and_the_poll_ask_for_it(self):
        self.assertIn('"?events=" + limit + (ui.quietSkip ? ui.quietSkip() : "")', board_files.read("detail.js"))
        self.assertIn('"?events=" + limit + (ui.quietSkip ? ui.quietSkip() : "")', board_files.read("poll.js"))
        self.assertIn("if (seen[ev.id] || !inFeed(ev)) return false;", board_files.read("feed.js"))
        js = board_files.read("feed-rows.js")
        self.assertTrue(js.startswith("// PM local board:"))
        self.assertIn('feature({ name: "feed-rows", order: 410 })', js)
        self.assertLessEqual(js.count("\n"), 400)


def ev(i, kind, data=None, slug=None, ts="2026-11-26T22:13:%02dZ"):
    return {"id": i, "ts": ts % (i % 60), "project": "demo", "kind": kind,
            "task_id": "demo--" + slug if slug else None, "data": data or {}}


def req_update(i, changes):
    return ev(i, "request_update", {"request": 1, "changes": changes})


def req_message(i, author, kind=None, text=""):
    preview = '{"kind": "%s", "x": 1}' % kind if kind else text
    return ev(i, "request_message", {"request": 1, "author": author, "message": i,
                                     "preview": preview})


# Request 1 as the real log has it: asked, a question round, a result
# that filed three tasks, the PM's reply and close, a later reply.
REQUEST = [
    ev(1, "request_add", {"request": 1, "preview": "Rename the project"}),
    req_update(2, {"pid": {"new": 1, "old": None}, "session_id": {"new": "s", "old": None},
                   "status": {"new": "working", "old": "new"}}),
    req_message(3, "assistant", "questions"),
    req_update(4, {"cost_usd": {"new": 0.3, "old": None}}),
    req_update(5, {"pid": {"new": None, "old": 1}}),
    req_message(6, "you", "answers"),
    req_update(7, {"pid": {"new": 2, "old": None}}),
    req_message(8, "assistant", "result"),
    req_update(9, {"status": {"new": "new", "old": "working"},
                   "task_slugs": {"new": ["a", "b", "c"], "old": []}}),
    req_update(10, {"cost_usd": {"new": 0.4, "old": 0.3}}),
    req_update(11, {"pid": {"new": None, "old": 2}}),
    req_message(12, "pm", text="Picked up."),
    req_update(13, {"reply": {"preview": "Picked up."}}),
    req_update(14, {"status": {"new": "planned", "old": "new"}}),
]
# A run that failed: the message, then status back to new with the pid.
FAILED = [
    req_update(20, {"status": {"new": "working", "old": "new"}, "pid": {"new": 3, "old": None}}),
    req_message(21, "assistant", "failed"),
    req_update(22, {"status": {"new": "new", "old": "working"}, "pid": {"new": None, "old": 3}}),
    req_update(23, {"status": {"new": "declined", "old": "new"}}),
]
RELATIONS = [  # relations.py logs each link on both tasks, in this order
    ev(30, "relation_add", {"kind": "related", "other": "alpha"}, "zeta"),
    ev(31, "relation_add", {"kind": "related", "other": "zeta"}, "alpha"),
    ev(32, "relation_add", {"kind": "duplicate", "other": "orig"}, "copy"),
    ev(33, "relation_add", {"kind": "duplicate", "other": "copy", "role": "original"}, "orig"),
    ev(34, "relation_remove", {"kind": "related", "other": "zeta"}, "alpha"),
    ev(35, "relation_remove", {"kind": "related", "other": "alpha"}, "zeta"),
]
SETTINGS = [
    ev(40, "view_add", {"name": "Mine"}),
    ev(41, "view_update", {"name": "Mine", "changes": {"name": {"old": "Mine", "new": "Me"}}}),
    ev(42, "view_delete", {"name": "Me"}),
    ev(43, "favourite_add", {"kind": "task"}, "alpha"),
    ev(44, "favourite_remove", {"kind": "view"}),
    ev(45, "inbox_read", {}, "alpha"),
    ev(46, "project", {"action": "update", "changes": {}}),
    ev(47, "project", {"action": "update", "changes": {"auto_push": {"old": 0, "new": 1}}}),
]
SQUAD = [
    ev(50, "squad", {"action": "create", "name": "qa", "fields": {"goal": "QA"}}),
    ev(51, "squad", {"action": "update", "name": "qa", "changes": {
        "lead_pid": {"new": 9, "old": None}, "lead_session": {"new": "s", "old": None},
        "status": {"new": "running", "old": "idle"}}}),
    ev(52, "squad_launch", {"squad": "qa", "pid": 9}),
    ev(53, "squad", {"action": "update", "name": "qa", "changes": {
        "status": {"new": "stopped", "old": "running"}}}),
    ev(54, "squad_exit", {"squad": "qa", "result": {"subtype": "success"}}),
    ev(55, "squad", {"action": "update", "name": "qa", "changes": {
        "max_workers": {"new": 4, "old": 3}}}),
]
ALWAYS = [  # never left out
    ev(60, "run_start", {"run": 1}, "alpha"),
    ev(61, "run_transcript", {"run": 1, "transcript": "/x.jsonl"}, "alpha"),
    ev(62, "run_finish", {"run": 1, "outcome": "failed"}, "alpha"),
    ev(63, "run_transcript", {"run": 1, "archive": "/y.jsonl"}, "alpha"),
    ev(64, "status", {"from": "review", "to": "done"}, "alpha"),
    ev(65, "merge", {"into": "main"}, "alpha"),
    ev(66, "comment_add", {"author": "you", "preview": "Looks good"}, "alpha"),
    ev(67, "sprint_close", {"sprint": "Sprint 1", "done": ["alpha"]}),
]

RUN = r"""
globalThis.document = { getElementById() { return null; } };
const st = await import("./state.mjs");
await import("./feed-quiet.mjs");
await import("./feed-rows.mjs");
await import("./requests.mjs");
await import("./transcript.mjs");
await import("./sprint.mjs");
const feed = await import("./feed.mjs");
const groups = JSON.parse(process.argv[2]);
const out = { quiet: st.quietKinds(), skip: st.quietSkip() };
for (const [name, list] of Object.entries(groups)) {
  out[name] = list.filter(feed.inFeed).map(e => feed.describeEvent(e));
  out[name + "_ids"] = list.filter(feed.inFeed).map(e => e.id);
}
console.log(JSON.stringify(out));
"""


def rewrite(text):
    for mod in ("core", "state", "keys", "cmdk", "header-icons", "feed-rows", "runs"):
        text = text.replace('from "/%s.js"' % mod, 'from "./%s.mjs"' % mod)
    return text


@unittest.skipUnless(NODE, "node is not installed")
class TestFeedRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        # transcript-board.js and sprint-updates.js own those kinds' sentences;
        # only the sentences matter here, so they're stubbed with the real text.
        files = {
            "state.mjs": board_files.read("state.js"),
            "core.mjs": 'export * from "./state.mjs";\n'
                        "export function api() { return new Promise(function () {}); }\n"
                        "export function showNotice() {}\n",
            "keys.mjs": "export function announce() {}\n",
            "cmdk.mjs": "export function registerCommand() {}\n",
            "header-icons.mjs": "export function headerIcon() { return null; }\n",
            "runs.mjs": "export function duration(s) { return s + 's'; }\n",
            "transcript.mjs": 'import { eventKind } from "./state.mjs";\n'
                              'eventKind("run_transcript", { task: true, sentence: function (d) {'
                              ' return ["Transcript of run " + d.run]; } });\n',
            "sprint.mjs": "",
            "feed-quiet.mjs": rewrite(board_files.read("feed-quiet.js")),
            "feed-rows.mjs": rewrite(board_files.read("feed-rows.js")),
            "requests.mjs": rewrite(board_files.read("requests.js")),
            "feed.mjs": rewrite(board_files.read("feed.js")),
            "run.mjs": RUN,
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        groups = {"request": REQUEST, "failed": FAILED, "relations": RELATIONS,
                  "settings": SETTINGS, "squad": SQUAD, "always": ALWAYS}
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(groups)],
                             capture_output=True, text=True, timeout=30, cwd=tmp)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_a_relation_is_one_row(self):
        # relations.js words them: "Linked alpha to zeta as related",
        # "Marked copy a duplicate of orig", "Unlinked alpha from zeta".
        self.assertEqual(self.out["relations_ids"], [31, 32, 34])

    def test_a_request_shows_its_steps_once(self):
        self.assertEqual(self.out["request"], [
            "You asked the PM: Rename the project",
            "The PM assistant asked you about request 1",
            "The PM assistant filed 3 tasks for request 1",
            "The PM replied to request 1",
            "Request 1 closed as planned"])
        self.assertNotIn("Assistant run updated", " ".join(self.out["request"]))
        self.assertEqual(self.out["failed"], [
            "The PM assistant failed on request 1",
            "Request 1 closed"])

    def test_views_and_favourites_are_quiet(self):
        self.assertEqual(self.out["settings"], ["Project settings changed: auto_push 0 → 1"])
        for k in ("view_add", "view_update", "view_delete", "favourite_add",
                  "favourite_remove", "inbox_read"):
            self.assertIn(k, self.out["quiet"])
        # The task sheet's "&skip=" names every quiet kind.
        self.assertEqual(self.out["skip"], "&skip=" + urllib.parse.quote(",".join(self.out["quiet"]), safe=""))

    def test_squad_lead_bookkeeping_is_left_out(self):
        self.assertEqual(self.out["squad"], [
            "Squad qa created",
            "Squad qa lead launched (pid 9)",
            "Squad qa lead exited: success",
            "Squad qa changed: max_workers 3 → 4"])

    def test_what_always_shows(self):
        rows = self.out["always"]
        self.assertEqual(len(rows), 6, rows)  # all but the two run_transcript
        self.assertFalse([r for r in rows if r.startswith("Transcript")])
        for text in ("finished: failed", "Moved ", "Merged ", "commented on", "Sprint 1 closed"):
            self.assertTrue([r for r in rows if text in r], text)


if __name__ == "__main__":
    unittest.main()
