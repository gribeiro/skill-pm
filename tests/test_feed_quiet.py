"""Quiet event kinds (feed-quiet-prefs, feed-noise-2).

Preference writes, inbox read state, saved views and favourites are logged like
every write but are settings noise: feed-quiet.js registers them with
eventKind(k, { quiet: true }), so the Activity feed shows no row for them
(the server skips them for the feed's first page) and the poll refetches
nothing. Request kinds are registered { board: false }: they keep their
feed sentences, and only the Requests panel refreshes."""
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.request

from pmtool import db, prefs, server
from tests import board_files
from tests.test_board_incremental import logged_kinds
from tests.test_server import ServerTestCase

PKG = os.path.dirname(server.STATIC_DIR)
NODE = shutil.which("node")


def declared(flag):
    """Kinds some module registers with eventKind("kind", { ..., <flag> }):
    the flag anywhere among the options (a kind can be task-scoped and
    quiet: image_add)."""
    out = set()
    for name in board_files.MODULES:
        code = re.sub(r"(?m)^\s*//.*$", "", board_files.read(name))
        out.update(re.findall(r'eventKind\("([a-z_]+)",\s*\{[^{}]*?\b' + re.escape(flag) + r"\b", code))
    return out


def literal_kinds():
    """Every event kind pmtool logs: _log / log_event calls, and inbox.py's
    _write(conn, project, item_key, "<kind>", ...)."""
    out = set(logged_kinds())
    for path in glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as f:
            out.update(re.findall(r'\b_write\(\s*\w+,\s*\w+,\s*\w+,\s*"([a-z_]+)"', f.read()))
    return out


class TestClassification(unittest.TestCase):
    def test_settings_noise_is_declared_quiet(self):
        quiet = declared("quiet: true")
        kinds = literal_kinds()
        # The allowlist: preferences, inbox read state, saved views and
        # favourites (feed-noise-2), and the manual card order (task_rank,
        # once task-manual-order logs it).
        noise = {k for k in kinds if re.match(r"^(pref|inbox|view|favourite)_", k)}
        noise |= {"task_rank"} & kinds
        # The knowledge base's read log (kb-briefs): which entries a brief
        # gave an agent and which entries an agent opened. Logged for the
        # knowledge base's evaluation (docs/kb/design.md section 10), not
        # activity anyone acts on, and one per worker launch or `pm kb
        # show`, so a feed row each would bury real activity.
        noise |= {"kb_brief", "kb_read"} & kinds
        for k in ("kb_brief", "kb_read"):
            self.assertIn(k, noise)
        # The knowledge base's upkeep (kb-board-page): edits, links,
        # removals, restores and purges stay in the entry's own history.
        noise |= {"kb_edit", "kb_link", "kb_unlink", "kb_remove", "kb_restore", "kb_purge"}
        # Drafts of images added to or removed from an answer being written
        # (shots-store-api; docs/spikes/needs-you-images.md, section 5.1).
        noise |= {"image_add", "image_remove"}
        # Saved-job definition changes (skills-store-cli): the Skill board
        # shows the job itself; an edit is not activity on a task.
        noise |= {k for k in quiet if k.startswith("skill_")}
        for k in ("pref_set", "inbox_seen", "view_add", "view_update", "view_delete",
                  "favourite_add", "favourite_move", "favourite_remove"):
            self.assertIn(k, noise)
        self.assertEqual(noise - quiet, set())
        # Only those, and a manual-order move (manual-order.js applies its
        # rank itself): real activity keeps its feed row.
        self.assertLessEqual(quiet - noise, {"task_rank"})

    def test_request_kinds_stay_off_the_board(self):
        off = declared("board: false")
        requests = {k for k in literal_kinds() if k.startswith("request_")}
        self.assertEqual(requests, {"request_add", "request_update",
                                    "request_message", "request_delete"})
        self.assertEqual(requests - off, set())
        # They are no task kinds either: no task id to patch.
        self.assertEqual(requests & declared("task: true"), set())

    def test_feed_and_poll_use_the_flags(self):
        feed, poll = board_files.read("feed.js"), board_files.read("poll.js")
        self.assertIn('(skip ? "&skip=" + enc(skip) : "")', board_files.read("first-events.js"))
        self.assertIn("ui.firstEvents(p)", feed)
        self.assertIn("spec && spec.quiet", feed)
        self.assertIn("var board = boardEvents(events);", poll)
        self.assertIn("if (!board.length && !due) return !!data.more;", poll)
        self.assertIn("patchPlan(board)", poll)


class TestEventsSkip(ServerTestCase):
    def get(self, path):
        with urllib.request.urlopen("http://%s%s" % (self.host, path)) as r:
            return json.loads(r.read())

    def test_skip_leaves_kinds_out_before_the_limit(self):
        conn = db.connect()
        for i in range(5):
            prefs.set_pref(conn, "project", "board.display", {"density": str(i)}, project="alpha")
        conn.close()
        all_ = self.get("/api/events?project=alpha&limit=3")
        self.assertEqual({e["kind"] for e in all_["events"]}, {"pref_set"})
        some = self.get("/api/events?project=alpha&limit=3&skip=pref_set,pref_unset")
        self.assertEqual(len(some["events"]), 3)
        self.assertNotIn("pref_set", {e["kind"] for e in some["events"]})
        self.assertEqual(some["latest_id"], all_["latest_id"])
        # With since too (the poll doesn't use it, but it is the same filter).
        newer = self.get("/api/events?project=alpha&since=0&skip=pref_set")
        self.assertTrue(newer["events"])
        self.assertNotIn("pref_set", {e["kind"] for e in newer["events"]})
        # Still in the log.
        conn = db.connect()
        self.assertEqual(sum(e["kind"] == "pref_set" for e in db.list_events(conn, "alpha")), 5)
        conn.close()


RUN = r"""
globalThis.document = { getElementById() { return null; } };
const st = await import("./state.mjs");
st.eventKind("request_update", { sentence() { return ["x"]; } });  // requests.js
await import("./feed-quiet.mjs");
const { boardEvents } = await import("./poll.mjs");
const ev = (kind, slug) => ({ kind, project: "demo", task_id: slug ? "demo--" + slug : null });
const spec = st.eventKindSpec("request_update");
console.log(JSON.stringify({
  quiet: st.quietKinds(),
  merged: typeof spec.sentence === "function" && spec.board === false,
  kept: boardEvents([ev("pref_set"), ev("favourite_move", "a"), ev("request_add"),
                     ev("inbox_read", "a"), ev("task_add", "b"), ev("update", "a")]).map(e => e.kind),
  none: boardEvents([ev("pref_set"), ev("request_message")]).length,
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        files = {
            "state.mjs": board_files.read("state.js"),
            "poll.mjs": board_files.read("poll.js").replace('from "/api.js"', 'from "./api.mjs"')
                                                  .replace('from "/state.js"', 'from "./state.mjs"'),
            "feed-quiet.mjs": board_files.read("feed-quiet.js")
                                     .replace('from "/core.js"', 'from "./state.mjs"')
                                     .replace('from "/state.js"', 'from "./state.mjs"'),
            "api.mjs": "export function api() {}\nexport function setLive() {}\n",
            "run.mjs": RUN,
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_quiet_and_panel_kinds_refetch_nothing(self):
        self.assertEqual(self.out["kept"], ["task_add", "update"])
        self.assertEqual(self.out["none"], 0)

    def test_registrations_merge(self):
        self.assertTrue(self.out["merged"])
        self.assertIn("pref_set", self.out["quiet"])
        self.assertEqual(self.out["quiet"], sorted(self.out["quiet"]))


if __name__ == "__main__":
    unittest.main()
