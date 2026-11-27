"""Plain-text transcripts: output blocks, exit records, the CLI and the
viewer's output rows (pmtool/transcript_plain.py, pmtool/transcripts.py,
pmtool/runs_cli.py, static/transcript-items.js, static/transcript-board.js).

Checked in headless Chrome too: a plain log growing while the viewer is
open, at 390/1024/1440 px in both themes."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from pmtool import cli, db, runs, transcript_plain, transcripts
from tests import board_files
from tests.test_board_transcript import CORE, NODE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "transcripts")


def exit_rec(returncode=0, signal=None, received=(), ended="2026-11-26T10:04:12Z",
             error=None):
    return {"returncode": returncode, "signal": signal,
            "signals_received": list(received), "ended": ended, "error": error}


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.realpath(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.dir, "pm.db"), "PM_SECRETS": "file"})
        env.start()
        self.addCleanup(env.stop)
        transcripts._INDEX.clear()

    def fixture(self, name, dest=None):
        dest = os.path.join(self.dir, dest or name)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy(os.path.join(FIX, name), dest)
        old = time.time() - 60   # written a while ago: blocks are settled
        os.utime(dest, (old, old))
        return dest

    def write(self, name, text, age=60):
        p = os.path.join(self.dir, name)
        with open(p, "w" if isinstance(text, str) else "wb") as f:
            f.write(text)
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def items(self, path, **kw):
        page = transcripts.read(path, **kw)
        self.assertTrue(page["ok"], page)
        return page


class TestBlocks(Tmp):
    def test_plain_log_groups_lines_into_blocks(self):
        page = self.items(self.fixture("plain.log"))
        got = [(it["kind"], it["role"], it["text"]) for it in page["items"]]
        self.assertEqual(got, [
            ("output", "output", "Reading the brief from brief.md\n"
                                 "Model: local-coder (command runner)"),
            ("output", "output", "$ git status --short\n M pmtool/parser.py\n"
                                 "?? tests/test_parser.py"),
            ("output", "output", "$ scripts/check.sh\ncompile: ok\nunittest: "
                                 "Ran 12 tests in 0.4s\nOK\nDone: the parser "
                                 "handles empty input.")])
        self.assertEqual([it["i"] for it in page["items"]], [0, 1, 2])
        self.assertEqual(page["skipped"], 0)
        self.assertEqual(page["counts"], {"messages": 0, "tool_calls": 0,
                                          "errors": 0, "output": 3})
        self.assertFalse(page["more"])
        # The file was there at the first look: no time is known.
        self.assertIsNone(page["items"][0]["ts"])

    def test_mixed_file_keeps_order(self):
        page = self.items(self.fixture("mixed.log"))
        got = [(it["kind"], it["role"]) for it in page["items"]]
        self.assertEqual(got, [
            ("output", "output"), ("system", "system"),
            ("text", "assistant"), ("tool_call", "assistant"),
            ("output", "output"), ("tool_result", "tool"),
            ("output", "output"), ("final", "result"), ("output", "output")])
        texts = [it["text"] for it in page["items"]]
        self.assertEqual(texts[0], "Starting codex exec (banner, plain text)\n"
                                   "workdir: /work/repo")
        self.assertEqual(texts[4], "stderr: warning: deprecated flag --foo")
        # JSON of no known shape is output; bookkeeping (rate_limit_event)
        # gives nothing.
        self.assertEqual(texts[6], '{"type": "thread.started", "thread_id": '
                                   '"th_1"}\n[1, 2, 3]')
        self.assertEqual(texts[8], "runner: bye")
        self.assertEqual(page["items"][5]["tool"]["name"], "Bash")
        self.assertEqual(page["counts"], {"messages": 1, "tool_calls": 1,
                                          "errors": 0, "output": 4})

    def test_ansi_is_stripped(self):
        page = self.items(self.fixture("ansi.log"))
        self.assertEqual([it["text"] for it in page["items"]], [
            "✓ compile (0.2s)\nerror: test_parse failed\nDownloading 100%\n"
            "plain again"])
        self.assertEqual(transcript_plain.strip_ansi(
            "\x1b[38;5;196mred\x1b[0m \x1b]8;;http://x\x1b\\link\x1b]8;;\x1b\\"),
            "red link")

    def test_secrets_in_output_are_masked(self):
        page = self.items(self.fixture("secret.log"))
        text = json.dumps(page)
        for secret in ("sk-proj-FAKE", "FAKEtokenFAKE", "ghp_FAKE"):
            self.assertNotIn(secret, text)
        self.assertIn("OPENAI_API_KEY=[masked]", page["items"][0]["text"])
        self.assertIn("connected", page["items"][0]["text"])

    def test_size_cap_splits_and_a_long_line_is_cut(self):
        p = self.write("big.log", "".join("line %03d\n" % k for k in range(250)))
        page = self.items(p)
        self.assertEqual([len(it["text"].splitlines()) for it in page["items"]],
                         [100, 100, 50])
        self.assertTrue(page["items"][1]["text"].startswith("line 100\n"))
        p = self.write("long.log", "a" * 9000 + "TAIL\n")
        it = self.items(p)["items"][0]
        self.assertTrue(it["truncated"])
        self.assertEqual(it["size"], 9004)
        self.assertIn("characters cut", it["text"])
        self.assertTrue(it["text"].endswith("TAIL"))
        self.assertLess(len(it["text"]), transcripts.RESULT_CAP + 100)

    def test_bytes_that_are_not_text_are_skipped(self):
        p = self.write("bin.log", b"before\n\x00\x01\x02\x03binary\n"
                                  b"\xff\xfe\xfd\xfc\n after\n")
        page = self.items(p)
        self.assertEqual([it["text"] for it in page["items"]],
                         ["before", " after"])
        self.assertEqual(page["skipped"], 2)

    def test_pages_and_tail_never_split_a_block(self):
        p = self.fixture("mixed.log")
        got, cursor = [], None
        while True:
            page = self.items(p, after=cursor, limit=1)
            got += [(it["i"], it["text"]) for it in page["items"]]
            cursor = page["next"]
            if not page["more"]:
                break
        whole = [(it["i"], it["text"]) for it in self.items(p)["items"]]
        self.assertEqual(got, whole)
        tail = self.items(p, tail=2)["items"]
        self.assertEqual([it["i"] for it in tail], [7, 8])


class TestLiveTail(Tmp):
    def test_a_growing_plain_log(self):
        p = self.write("transcript.log", "", age=0)
        now = [time.time()]
        clock = mock.patch.object(transcripts.time, "time", lambda: now[0])
        clock.start()
        self.addCleanup(clock.stop)
        self.assertEqual(self.items(p)["items"], [])

        def grow(text):
            with open(p, "a") as f:
                f.write(text)
            os.utime(p, (now[0], now[0]))

        grow("one\ntwo\n")
        page = self.items(p)
        # Still being written: the block waits for a gap.
        self.assertEqual((page["items"], page["total"]), ([], 0))
        cursor = page["next"]
        now[0] += 1
        grow("three\n")
        self.assertEqual(self.items(p, after=cursor)["items"], [])
        now[0] += transcript_plain.GAP + 0.5   # no growth for a while
        page = self.items(p, after=cursor)
        self.assertEqual([(it["i"], it["text"]) for it in page["items"]],
                         [(0, "one\ntwo\nthree")])
        # pm saw these bytes grow in: the block has a time.
        self.assertIsNotNone(page["items"][0]["ts"])
        cursor = page["next"]
        grow("four\n")              # right after the gap: a new block
        now[0] += transcript_plain.GAP + 0.5
        page = self.items(p, after=cursor)
        self.assertEqual([(it["i"], it["text"]) for it in page["items"]],
                         [(1, "four")])
        # A block that keeps growing is shown after BLOCK_AGE seconds.
        cursor = page["next"]
        for k in range(int(transcripts.BLOCK_AGE) + 2):
            now[0] += 1
            grow("tick %d\n" % k)
            page = self.items(p, after=cursor)
            if page["items"]:
                break
            cursor = page["next"]
        self.assertTrue(page["items"][0]["text"].startswith("tick 0\n"))
        # Read again from the start (a new viewer): the same blocks.
        again = [it["text"] for it in self.items(p)["items"]]
        self.assertEqual(again[:3], ["one\ntwo\nthree", "four",
                                     page["items"][0]["text"]])

    def test_partial_last_line_waits_until_the_run_ended(self):
        p = self.write("transcript.log", "done\npartial")
        self.assertEqual([it["text"] for it in self.items(p)["items"]],
                         ["done"])
        transcripts._INDEX.clear()
        items = self.items(p, exit=("Exited with status 0", False, None))
        self.assertEqual([it["text"] for it in items["items"]],
                         ["done\npartial", "Exited with status 0"])


class TestExitRecords(Tmp):
    def test_texts(self):
        t = transcript_plain.exit_text
        start = "2026-11-26T10:00:00Z"
        self.assertEqual(t(exit_rec(), start),
                         ("Exited with status 0 after 4m 12s", False))
        self.assertEqual(t(exit_rec(returncode=2), None),
                         ("Exited with status 2", True))
        self.assertEqual(t(exit_rec(-15, "SIGTERM", ["SIGTERM"]), start),
                         ("Killed by SIGTERM after 4m 12s (received SIGTERM)",
                          True))
        self.assertEqual(t(exit_rec(127, error="can't start codex: No such "
                                    "file or directory"), None),
                         ("Can't start codex: No such file or directory "
                          "(status 127)", True))
        self.assertEqual(t({}, start), (None, False))
        self.assertEqual(t(None), (None, False))

    def test_where_each_runner_writes_it(self):
        # pm worker launch: exit.json next to transcript.log.
        d = os.path.join(self.dir, "workers", "alpha", "api", "run-1")
        os.makedirs(d)
        self.assertEqual(transcript_plain.exit_file_for(
            os.path.join(d, "transcript.log")), os.path.join(d, "exit.json"))
        # The request assistant and squad leads: <log stem>-<n>.exit.json,
        # the highest n is the session's latest run.
        log = os.path.join(self.dir, "7-sess.jsonl")
        self.assertIsNone(transcript_plain.exit_file_for(log))
        for n in (2, 3, 10):
            self.write("7-sess-%d.exit.json" % n, json.dumps(exit_rec()))
        self.write("7-sess-x.exit.json", "{}")
        self.write("17-sess-99.exit.json", "{}")
        self.assertEqual(transcript_plain.exit_file_for(log),
                         os.path.join(self.dir, "7-sess-10.exit.json"))
        self.assertIsNone(transcript_plain.exit_file_for(
            os.path.join(self.dir, "x.txt")))

    def test_a_record_older_than_the_log_is_ignored(self):
        log = self.write("lead-sess.jsonl", "resumed output\n", age=0)
        self.write("lead-sess-1.exit.json", json.dumps(
            exit_rec(ended="2026-01-01T00:00:00Z")))
        self.assertIsNone(transcripts.run_exit(log))
        ended = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.write("lead-sess-2.exit.json", json.dumps(exit_rec(ended=ended)))
        self.assertEqual(transcripts.run_exit(log)[:2],
                         ("Exited with status 0", False))

    def test_a_record_outside_the_roots_is_not_read(self):
        log = self.write("transcript.log", "x\n")
        self.write("exit.json", json.dumps(exit_rec()))
        self.assertIsNone(transcripts.run_exit(log, roots=["/nowhere"]))
        self.write("exit.json", "not json")
        self.assertIsNone(transcripts.run_exit(log))


class TestWorkerRun(Tmp):
    def setUp(self):
        super().setUp()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "alpha")
        db.add_task(self.conn, "alpha", "api", "Build the API")
        self.rdir = os.path.join(self.dir, "workers", "alpha", "api", "run-1")
        self.log = self.fixture("plain.log", "workers/alpha/api/run-1/"
                                             "transcript.log")
        # What pm worker launch logs (runs.start_run with extra data).
        runs.start_run(self.conn, "alpha", "api", model="local",
                       extra={"runner": "command", "transcript": self.log,
                              "format": "text"})

    def exit(self, **kw):
        ended = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(os.path.join(self.rdir, "exit.json"), "w") as f:
            json.dump(exit_rec(ended=ended, **kw), f)

    def test_no_exit_record_while_running(self):
        got = transcripts.get(self.conn, "alpha", "api")
        self.assertEqual([it["kind"] for it in got["items"]], ["output"] * 3)
        self.assertEqual(got["total"], 3)

    def test_exit_is_the_last_item_once(self):
        first = transcripts.get(self.conn, "alpha", "api")
        self.exit(returncode=-15, signal="SIGTERM")
        page = transcripts.get(self.conn, "alpha", "api", after=first["next"])
        self.assertEqual([(it["i"], it["kind"], it["error"]) for it in
                          page["items"]], [(3, "exit", True)])
        self.assertTrue(page["items"][0]["text"].startswith(
            "Killed by SIGTERM"))
        self.assertEqual((page["total"], page["more"]), (4, False))
        again = transcripts.get(self.conn, "alpha", "api", after=page["next"])
        self.assertEqual(again["items"], [])
        tail = transcripts.get(self.conn, "alpha", "api", tail=1)
        self.assertEqual([it["kind"] for it in tail["items"]], ["exit"])

    def test_the_saved_copy_keeps_it(self):
        self.exit()
        out = runs.finish_run(self.conn, "alpha", "api", "ok")
        self.assertEqual(out["archive"]["items"], 4)
        os.unlink(self.log)
        done = transcripts.get(self.conn, "alpha", "api")
        self.assertEqual(done["state"], "archived")
        last = done["items"][-1]
        self.assertEqual((last["kind"], last["error"]), ("exit", False))
        self.assertTrue(last["text"].startswith("Exited with status 0"))
        self.assertEqual([it["kind"] for it in done["items"]],
                         ["output"] * 3 + ["exit"])

    def test_cli_prints_output_blocks_and_the_exit(self):
        self.exit(returncode=1)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["--repo", self.dir, "-p", "alpha", "run",
                             "transcript", "api"])
        out = buf.getvalue()
        self.assertEqual(code, 0, out)
        self.assertIn("0 messages, 0 tool calls, 0 errors, 3 output blocks",
                      out)
        lines = out.splitlines()
        self.assertRegex(lines[2], r"^\s+0\s+OUTPUT$")
        self.assertEqual(lines[3].strip(), "Reading the brief from brief.md")
        self.assertTrue(lines[3].startswith(" " * 15))
        self.assertIn("$ scripts/check.sh", out)
        self.assertIn("EXIT (failed)  Exited with status 1", out)

    def test_cli_cuts_a_long_block(self):
        from pmtool import runs_cli
        it = {"i": 4, "ts": None, "kind": "output", "role": "output",
              "text": "\n".join("l%d" % k for k in range(40))}
        out = runs_cli.fmt_item(it).splitlines()
        self.assertEqual(len(out), 1 + runs_cli.OUTPUT_LINES + 1)
        self.assertIn("[... 28 more lines ...]", out[7])
        self.assertEqual(out[-1].strip(), "l39")


RUN = r"""
const T = await import("./items.mjs");
const fix = JSON.parse(process.argv[2]);
const m = T.model();
T.addItems(m, fix.items);
const out = {};
out.tools = m.entries.filter(function (e) { return T.passes(e, { only: "tools" }); }).length;
out.errors = m.entries.filter(function (e) { return T.passes(e, { only: "errors" }); }).map(function (e) { return e.item.kind; });
out.rows = m.entries.map(function (e) {
  var li = T.row(e, {});
  var r = { text: li.textContent, label: li.getAttribute("aria-label"), kind: li.dataset.kind,
            error: li.dataset.error || null, toggle: !!li.querySelector('[data-act="toggle"]'),
            peek: !!li.querySelector(".tx-peek") };
  if (r.toggle) {
    T.toggle(li, e, true);
    r.open = li.querySelector(".tx-body").textContent;
    r.peekHidden = r.peek ? li.querySelector(".tx-peek").hidden : null;
    r.button = li.querySelector('[data-act="toggle"]').textContent;
  }
  return r;
});
out.counts = [T.countsText({ messages: 0, tool_calls: 0, errors: 0, output: 3 }),
              T.countsText({ messages: 2, tool_calls: 1, errors: 0, output: 1 }),
              T.countsText({ messages: 0, tool_calls: 0, errors: 1, output: 2 }),
              T.countsText({ messages: 1, tool_calls: 2, errors: 0 })];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestOutputRowsInNode(unittest.TestCase):
    def run_items(self, items):
        with tempfile.TemporaryDirectory() as d:
            src = board_files.read("transcript-items.js").replace('"/core.js"', '"./core.mjs"')
            for name, text in (("core.mjs", CORE), ("items.mjs", src), ("run.mjs", RUN)):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            r = subprocess.run([NODE, os.path.join(d, "run.mjs"), json.dumps({"items": items})],
                               capture_output=True, text=True, timeout=30, cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)

    def test_output_and_exit_rows(self):
        base = {"ts": None, "size": 10, "truncated": False, "sub": False, "tool": None, "ref": None}
        long = "\n".join("<b>line %d</b>" % k for k in range(30))
        out = self.run_items([
            dict(base, i=0, kind="output", role="output", text="short <script>x</script>"),
            dict(base, i=1, kind="output", role="output", text=long),
            dict(base, i=2, kind="tool_call", role="assistant", text="ls", ref="t1",
                 tool={"name": "Bash", "summary": "ls"}),
            dict(base, i=3, kind="exit", role="runner", text="Killed by SIGTERM", error=True),
        ])
        short, big, call, ex = out["rows"]
        self.assertEqual((short["kind"], short["toggle"]), ("output", False))
        self.assertIn("Output", short["text"])
        self.assertIn("short <script>x</script>", short["text"])
        self.assertTrue(short["label"].startswith("Output: short"))
        self.assertTrue(big["toggle"] and big["peek"])
        peek = big["text"].split("Copy", 1)[1]   # the block, after the head
        self.assertIn("<b>line 7</b>", peek)
        self.assertNotIn("<b>line 8</b>", peek)
        self.assertIn("<b>line 29</b>", big["open"])
        self.assertEqual((big["peekHidden"], big["button"]), (True, "Show less"))
        self.assertEqual((ex["kind"], ex["error"]), ("exit", "1"))
        self.assertIn("Exit (failed)", ex["text"])
        self.assertEqual(ex["text"].count("Killed by SIGTERM"), 1)
        # Tools only leaves output out; Errors only has the failed exit.
        self.assertEqual(out["tools"], 1)
        self.assertEqual(out["errors"], ["exit"])
        self.assertEqual(out["counts"], [
            "3 output blocks", "2 messages · 1 tool call · 0 errors · 1 output block",
            "1 error · 2 output blocks", "1 message · 2 tool calls · 0 errors"])


class TestBoardWiring(unittest.TestCase):
    def test_card_button_makes_its_own_row(self):
        code = board_files.served("transcript-board.js")
        self.assertIn('runs = el("div", "runs");', code)
        self.assertIn("runs.dataset.txRow", code)
        self.assertIn("meta.before(runs)", code)
        # Still out of the Tab order (T is the keyboard way).
        self.assertIn("b.tabIndex = -1;", code)

    def test_css(self):
        own = board_files.read("css/440-transcript-output.css")
        self.assertNotRegex(own, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotIn("rgb(", own)
        self.assertIn('.tx-row[data-kind="output"]', own)
        self.assertIn('.tx-row[data-kind="exit"]', board_files.css())


if __name__ == "__main__":
    unittest.main()
