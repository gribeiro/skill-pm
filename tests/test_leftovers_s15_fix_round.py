"""Leftovers from the Sprint 15-17 fix round (leftovers-s15-fix-round):

- the Activity feed's sprint_update sentence says "On track", "At risk",
  "Off track", never the stored value ("on-track"): sprint-updates.js's
  sentence, and feed.js's fallback for it;
- pm's own error messages keep the names pm made readable (a migration
  temp file and the other entries of a folder that is "not empty (...)",
  a squad lead's session id), while a usage error, which echoes what the
  caller typed, is masked as before (pmtool.usage_mask.own);
- the cycle-time chart's "above the axis" labels never overlap, also at
  phone width (insights-over.js).
"""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr
from unittest import mock

from pmtool import cli, squad_runtime, usage_mask
from tests import board_files
from tests.test_home_guards import GuardCase

NODE = shutil.which("node")
MASK = usage_mask.MASK


def _write(tmp, files):
    for name, text in files.items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)


def _node(cleanup, files, run):
    tmp = tempfile.mkdtemp()
    cleanup(shutil.rmtree, tmp)
    _write(tmp, dict(files, **{"run.mjs": run}))
    res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                         text=True, timeout=30, cwd=tmp)
    if res.returncode:
        raise AssertionError(res.stderr)
    return json.loads(res.stdout)


def _rewrite(text):
    for mod in ("core", "keys", "cmdk", "runs"):
        text = text.replace('from "/%s.js"' % mod, 'from "./%s.mjs"' % mod)
    return text


FEED_RUN = r"""
globalThis.document = { getElementById() { return null; } };
globalThis.navigator = { platform: "" };
const feed = await import("./feed.mjs");
const evs = ["on-track", "at-risk", "off-track"].map((h, i) => ({ id: i + 1, kind: "sprint_update",
  project: "demo", data: { sprint: "Sprint 16", health: h, author: "pm", preview: "fine" } }));
const out = { fallback: evs.map(e => feed.describeEvent(e)) };
await import("./sprint-updates.mjs");
out.module = evs.map(e => feed.describeEvent(e));
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SprintUpdateSentence(unittest.TestCase):
    def test_health_reads_as_words(self):
        out = _node(self.addCleanup, {
            "state.mjs": board_files.read("state.js"),
            "core.mjs": 'export * from "./state.mjs";\n'
                        "export function api() { return new Promise(function () {}); }\n"
                        "export function errorText() { return ''; }\n",
            "keys.mjs": "export function announce() {}\n",
            "cmdk.mjs": "export function registerCommand() {}\n",
            "runs.mjs": "export function duration(s) { return s + 's'; }\n",
            "feed.mjs": _rewrite(board_files.read("feed.js")),
            "sprint-updates.mjs": _rewrite(board_files.read("sprint-updates.js")),
        }, FEED_RUN)
        self.assertEqual(out["module"], [
            "The PM posted an update on Sprint 16: On track (fine)",
            "The PM posted an update on Sprint 16: At risk (fine)",
            "The PM posted an update on Sprint 16: Off track (fine)"])
        # Without sprint-updates.js (feed.js's own case) the words too.
        self.assertEqual(out["fallback"], [
            "Sprint 16 update: On track (fine)",
            "Sprint 16 update: At risk (fine)",
            "Sprint 16 update: Off track (fine)"])
        for s in out["module"] + out["fallback"]:
            self.assertNotRegex(s, r"on-track|at-risk|off-track")


def _fail_text(msg, usage=None):
    err = io.StringIO()
    with redirect_stderr(err):
        cli._fail(msg, False, usage=usage)
    return err.getvalue()


class OwnNames(unittest.TestCase):
    def setUp(self):
        usage_mask.take_own()
        self.addCleanup(usage_mask.take_own)

    def test_own_value_stays_once(self):
        name = "migration.json.tmp-12345"
        msg = "the destination /x is not empty (%s, notes-q7xk2rt9vb.txt)" % name
        self.assertIn(MASK, usage_mask.elide(msg))
        usage_mask.own(name)
        out = _fail_text(msg)
        self.assertIn(name, out)
        # Only what pm noted: the other generated-looking name is masked.
        self.assertIn("(%s, %s)" % (name, MASK), out)
        # Taken by that error: the next one judges it again.
        self.assertNotIn(name, _fail_text(msg))

    def test_usage_error_is_masked_as_before(self):
        typed = "Q7xk2Rt9vB3mN8pL"
        usage_mask.own(typed)
        out = _fail_text("unrecognized arguments: --bogus %s" % typed,
                         usage="usage: pm ...")
        self.assertNotIn(typed, out)
        self.assertIn(MASK, out)
        self.assertEqual(usage_mask.take_own(), frozenset())

    def test_a_secret_pm_noted_is_still_masked(self):
        key = "sk-ant-api03-" + "Ab3dE6gH9jK2mN5pQ8sT1vW4yZ7" * 2
        usage_mask.own(key)
        self.assertNotIn(key, _fail_text("bad key %s" % key))

    def test_bounded(self):
        for i in range(usage_mask._OWN_MAX + 50):
            usage_mask.own("x%d" % i)
        kept = usage_mask.take_own()
        self.assertEqual(len(kept), usage_mask._OWN_MAX)
        self.assertIn("x%d" % (usage_mask._OWN_MAX + 49), kept)

    def test_squad_session_is_readable(self):
        session = str(uuid.uuid4())
        sq = {"name": "api", "status": "running", "lead_pid": 4242,
              "lead_session": session}
        ctx = mock.Mock(project="demo")
        with mock.patch.object(squad_runtime, "read_state", return_value={}), \
                mock.patch.object(squad_runtime, "lead_exit_file", return_value=None), \
                mock.patch.object(squad_runtime, "lead_check", return_value=True):
            with self.assertRaises(cli.PMError) as cm:
                squad_runtime._refuse_if_running(ctx, sq)
        out = _fail_text(str(cm.exception))
        self.assertIn("session %s)" % session, out)
        self.assertNotIn(MASK, out)


class NotEmptyNames(GuardCase):
    def test_entries_of_the_destination_are_readable(self):
        dest = os.path.join(self.tmp, "dest")
        os.makedirs(dest)
        # A temp file whose writer is alive (this test) is a real entry.
        names = ["migration.json.tmp-%d" % os.getpid(), "pm.db-wal",
                 "backup-2026-11-28T10-00-00.db"]
        for n in names:
            open(os.path.join(dest, n), "w").close()
        p = self.pm("home", "migrate", "--to", dest, rc=2)
        self.assertIn("is not empty (", p.stderr)
        for n in names:
            self.assertIn(n, p.stderr)
        self.assertNotIn(MASK, p.stderr)
        # What the caller types in a usage error is still judged.
        p = self.pm("home", "migrate", "--to", dest, "--bogus",
                    "Q7xk2Rt9vB3mN8pL", rc=2)
        self.assertNotIn("Q7xk2Rt9vB3mN8pL", p.stderr)
        self.assertIn(MASK, p.stderr)


OVER_RUN = r"""
import { overLayout } from "./over.mjs";
const it = (cx, v, text) => ({ cx, v, text });
const out = {};
// Wide bands: every label right of its arrow.
out.wide = overLayout([it(30, 9, "9d"), it(130, 5, "5d")], 300);
// Phone width, 10 bands of 30 px: two neighbours above the axis (the
// labels ran into each other and the second arrow), then one more.
out.phone = overLayout([it(105, 4, "3d 4h"), it(135, 5, "3d 4h"), it(255, 3, "12d")], 300);
// Every band above the axis: no room beside most arrows.
out.all = overLayout(Array.from({ length: 10 }, (_, i) => it(15 + 30 * i, i, "3d 4h")), 300);
// Two dots of one band above the axis: one arrow, the larger value.
out.same = overLayout([it(50, 2, "2d"), it(50, 7, "7d")], 300);
// The last band: no room at the right, so the label goes left.
out.end = overLayout([it(290, 3, "3d 4h")], 300);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class OverLabels(unittest.TestCase):
    CH = 6.5

    @classmethod
    def setUpClass(cls):
        cls.out = _node(cls.addClassCleanup, {"over.mjs": board_files.read("insights-over.js")}, OVER_RUN)

    def spans(self, layout):
        """Every drawn thing's [left, right]: arrows and labels."""
        out = []
        for o in layout:
            out.append((o["cx"] - 5, o["cx"] + 5))
            if o["anchor"]:
                w = len(o["text"]) * self.CH
                out.append((o["x"], o["x"] + w) if o["anchor"] == "start" else (o["x"] - w, o["x"]))
        return sorted(out)

    def assert_apart(self, layout, width):
        s = self.spans(layout)
        for (a0, a1), (b0, b1) in zip(s, s[1:]):
            self.assertLessEqual(a1, b0 + 1e-9, (s, layout))
        self.assertGreaterEqual(s[0][0], -5)
        self.assertLessEqual(max(r for _, r in s), width + 5)

    def test_wide_keeps_labels_right(self):
        self.assertEqual([(o["x"], o["anchor"]) for o in self.out["wide"]],
                         [(37, "start"), (137, "start")])

    def test_phone_neighbours_take_either_side(self):
        lay = self.out["phone"]
        self.assertEqual([(o["anchor"], o["x"]) for o in lay],
                         [("end", 98), ("start", 142), ("start", 262)])
        self.assert_apart(lay, 300)

    def test_every_band_above_never_overlaps(self):
        lay = self.out["all"]
        self.assertEqual(len(lay), 10)          # every arrow is drawn
        self.assert_apart(lay, 300)
        self.assertTrue(any(o["anchor"] is None for o in lay))   # no room: left out

    def test_one_arrow_per_band(self):
        self.assertEqual([(o["v"], o["text"]) for o in self.out["same"]], [(7, "7d")])

    def test_last_band_label_goes_left(self):
        (o,) = self.out["end"]
        self.assertEqual((o["anchor"], o["x"]), ("end", 283))

    def test_wiring(self):
        charts = board_files.read("insights-charts.js")
        self.assertIn('import { drawOver } from "/insights-over.js";', charts)
        self.assertNotIn('class: "over-val"', charts)
        over = board_files.read("insights-over.js")
        self.assertLessEqual(len(charts.splitlines()), 400)
        self.assertNotRegex(over, r"(?m)innerHTML|insertAdjacentHTML|^import")


if __name__ == "__main__":
    unittest.main()
