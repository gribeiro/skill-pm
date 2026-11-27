"""Agent transcripts: the parser, masking, path safety, recording, the
compacted copy and ``pm run attach|transcript|archive-transcript``
(pmtool/transcripts.py, pmtool/transcript_mask.py, pmtool/runs_cli.py)."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from pmtool import cli, db, runs, transcript_mask, transcripts
from pmtool.transcript_mask import mask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "transcripts")


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.realpath(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.dir, "pm.db"),
            "PM_SECRETS": "file"})
        env.start()
        self.addCleanup(env.stop)
        transcripts._INDEX.clear()

    def fixture(self, name, dest=None):
        dest = os.path.join(self.dir, dest or name)
        shutil.copy(os.path.join(FIX, name), dest)
        return dest


class TestParser(Tmp):
    def test_session_shape(self):
        page = transcripts.read(self.fixture("session.jsonl"))
        self.assertTrue(page["ok"])
        got = [(it["kind"], it["role"]) for it in page["items"]]
        self.assertEqual(got, [
            ("text", "user"), ("system", "user"), ("text", "assistant"),
            ("tool_call", "assistant"), ("tool_result", "tool"),
            ("text", "thinking"), ("tool_call", "assistant"),
            ("error", "tool"), ("text", "assistant"),
            ("final", "assistant")])
        self.assertEqual([it["i"] for it in page["items"]], list(range(10)))
        # The empty thinking block, bookkeeping lines (attachment,
        # api-request, an unknown type with a sessionId) and the
        # SubagentHandback ack give no item; the line that isn't text is
        # counted.
        self.assertEqual(page["skipped"], 1)
        self.assertEqual(page["counts"],
                         {"messages": 3, "tool_calls": 2, "errors": 1,
                          "output": 0})
        bash = page["items"][3]
        # Paths under the line's cwd are shown relative to it.
        self.assertEqual(bash["tool"], {"name": "Bash", "summary":
                                        "cd /work/repo && scripts/check.sh"})
        self.assertEqual(bash["ref"], "toolu_1")
        read = page["items"][6]
        self.assertEqual(read["tool"]["summary"], "pmtool/parser.py")
        out = page["items"][4]
        self.assertEqual((out["ref"], out["tool"]["name"]), ("toolu_1", "Bash"))
        self.assertTrue(out["truncated"])
        self.assertGreater(out["size"], transcripts.RESULT_CAP)
        self.assertLess(len(out["text"]), transcripts.RESULT_CAP + 100)
        self.assertIn("characters cut", out["text"])
        self.assertTrue(out["text"].rstrip().endswith("OK"))
        self.assertEqual(page["items"][9]["text"],
                         "## parser: finished\n\nAll checks pass.")
        self.assertEqual(page["items"][0]["ts"], "2026-11-26T10:00:00Z")

    def test_masked_and_untouched_markup(self):
        items = transcripts.read(self.fixture("session.jsonl"))["items"]
        text = json.dumps(items)
        for secret in ("sk-ant-api03-FAKE", "ghp_FAKE", "abcdefghijklmnop123"):
            self.assertNotIn(secret, text)
        self.assertIn("[masked]", items[0]["text"])
        # Markup is data: kept as text (the board renders it with
        # textContent), not stripped or escaped here.
        self.assertIn("<script>alert(1)</script>", items[2]["text"])
        self.assertIn("<img src=x onerror=alert(1)>", items[7]["text"])

    def test_stream_json_shape(self):
        items = transcripts.read(self.fixture("stream.jsonl"))["items"]
        self.assertEqual([it["kind"] for it in items],
                         ["system", "text", "tool_call", "text",
                          "tool_result", "system", "final"])
        self.assertIn("model claude-x", items[0]["text"])
        self.assertTrue(items[3]["sub"])
        self.assertFalse(items[1]["sub"])
        self.assertEqual(items[4]["tool"]["name"], "Agent")
        self.assertEqual(items[6]["tool"]["summary"], "4 turns, $0.12")

    def test_failed_result_is_an_error(self):
        p = os.path.join(self.dir, "r.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps({"type": "result", "subtype":
                                "error_max_turns", "is_error": True}) + "\n")
        items = transcripts.read(p)["items"]
        self.assertEqual(items[0]["kind"], "error")

    def test_partial_last_line_waits(self):
        p = os.path.join(self.dir, "live.jsonl")
        line = json.dumps({"type": "assistant", "message": {
            "content": [{"type": "text", "text": "hello"}]}})
        with open(p, "w") as f:
            f.write(line + "\n" + line[:20])
        page = transcripts.read(p)
        self.assertEqual(len(page["items"]), 1)
        self.assertFalse(page["more"])
        with open(p, "a") as f:
            f.write(line[20:] + "\n")
        page2 = transcripts.read(p, after=page["next"])
        self.assertEqual([it["i"] for it in page2["items"]], [1])
        self.assertEqual(page2["total"], 2)
        # A finished run takes a complete last line with no newline.
        with open(p, "a") as f:
            f.write(line)
        self.assertEqual(len(transcripts.read(p, after=page2["next"])
                             ["items"]), 0)
        self.assertEqual(len(transcripts.read(p, after=page2["next"],
                                              final=True)["items"]), 1)

    def big(self, n):
        p = os.path.join(self.dir, "big.jsonl")
        with open(p, "w") as f:
            for k in range(n):
                f.write(json.dumps({"type": "assistant", "message": {
                    "content": [{"type": "text", "text": "line %d" % k}]}})
                    + "\n")
        return p

    def test_pages_and_tail(self):
        p = self.big(1234)
        seen, cursor = [], None
        while True:
            page = transcripts.read(p, after=cursor, limit=100)
            seen += [it["i"] for it in page["items"]]
            if not page["more"]:
                break
            cursor = page["next"]
        self.assertEqual(seen, list(range(1234)))
        tail = transcripts.read(p, tail=5)
        self.assertEqual([it["i"] for it in tail["items"]],
                         [1229, 1230, 1231, 1232, 1233])
        self.assertEqual(tail["items"][-1]["text"], "line 1233")
        self.assertFalse(tail["more"])
        with self.assertRaises(ValueError):
            transcripts.parse_cursor("../../etc")

    def test_file_replaced_resets_the_index(self):
        p = self.big(50)
        page = transcripts.read(p)
        os.unlink(p)
        self.big(3)
        again = transcripts.read(p, after=page["next"])
        self.assertEqual(again["total"], 3)


class TestMask(unittest.TestCase):
    POSITIVE = [
        ("export ANTHROPIC_API_KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
         "sk-ant-api03"),
        ("use sk-proj-ABCDEFGHIJKLMNOPQRSTUV now", "sk-proj-ABC"),
        ("ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_abc"),
        ("github_pat_11ABCDEFG0123456789_abcdefghijk", "github_pat_11"),
        ("AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7"),
        ("aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCY", "wJalr"),
        ("curl -H 'Authorization: Bearer abcdef123456789'", "abcdef123"),
        ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpw"),
        ('-H "x-api-key: abcdefghijklmnop"', "abcdefghijklmnop"),
        ("token Bearer eyJhbGciOiJIUzI1NiJ9.payload", "eyJhbGci"),
        ('{"api_key": "abc123secretvalue"}', "abc123secret"),
        ("DB_PASSWORD=hunter22", "hunter22"),
        ("GITHUB_TOKEN='xyz12345abc'", "xyz12345"),
        ("password: s3cr3tpass", "s3cr3t"),
        ("--api-key=zzzzyyyyxxxx", "zzzzyyyy"),
        ("xoxb-123456789012-abcdefghij", "xoxb-1234"),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIB\n-----END RSA PRIVATE "
         "KEY-----", "MIIEowIB"),
    ]
    NEGATIVE = [
        "max_tokens=500 tokens=12 input_tokens: 40",
        '{"max_tokens": 500, "cache_key": true}',
        "SECRET_KEY=$SECRET_KEY and API_KEY=${API_KEY}",
        "api_key = resolve_key(conn, name)",
        "the key is in the token bucket; password reset flow",
        "task-slug-sk-abc and risk-assessment-document",
        "sk-short",
        "Authorization header is missing",
        "password: ****",
    ]

    def test_positive(self):
        for text, secret in self.POSITIVE:
            with self.subTest(text=text):
                out = mask(text)
                self.assertNotIn(secret, out)
                self.assertIn("[masked]", out)

    def test_negative(self):
        for text in self.NEGATIVE:
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)

    def test_key_names_stay(self):
        self.assertEqual(mask("OPENAI_API_KEY=abcdefgh123"),
                         "OPENAI_API_KEY=[masked]")
        self.assertEqual(mask('{"token": "abcdefgh"}'),
                         '{"token": "[masked]"}')

    def test_given_keys(self):
        key = "plainlookingvalue123"
        self.assertEqual(mask("x %s y" % key, keys=(key,)), "x [masked] y")
        # A run of 8+ of its characters counts too.
        self.assertNotIn("lookingval", mask("lookingvalue", keys=(key,)))

    def test_long_text_masked_across_the_cut(self):
        secret = "sk-ant-api03-" + "Q" * 30
        text = "a" * (transcripts.RESULT_CAP * 3) + " " + secret + "b" * 10
        out, cut = transcripts._mask_cut(text, transcripts.RESULT_CAP, ())
        self.assertTrue(cut)
        self.assertNotIn("QQQQQQQQ", out)


class TestModelKeys(Tmp):
    def test_env_and_file_keys_are_masked(self):
        from pmtool import model_registry
        conn = db.connect()
        self.addCleanup(conn.close)
        model_registry.add(conn, "envm", provider="openai", model_id="gpt",
                           api_key_env="PM_TEST_FAKE_KEY")
        model_registry.add(conn, "filem", provider="openai", model_id="gpt")
        model_registry.set_key(conn, "filem", "storedsecretvalue987")
        transcript_mask._keys_cache.clear()
        with mock.patch.dict(os.environ,
                             {"PM_TEST_FAKE_KEY": "envsecretvalue123"}):
            keys = transcript_mask.model_keys(conn)
        self.assertIn("envsecretvalue123", keys)
        self.assertIn("storedsecretvalue987", keys)
        self.assertEqual(mask("a envsecretvalue123 b storedsecretvalue987",
                              keys), "a [masked] b [masked]")


class TestPaths(Tmp):
    def test_inside_roots(self):
        p = self.fixture("session.jsonl")
        self.assertEqual(transcripts.resolve(p), p)
        f, st = transcripts.open_checked(p)
        self.assertIsNotNone(f)
        f.close()

    def test_outside_and_traversal(self):
        outside = os.path.join(ROOT, "README.md")
        for path in (outside, self.dir + "/../../../../../../etc/passwd",
                     "/etc/passwd", "~/.ssh/id_rsa", ""):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    transcripts.resolve(path)
                self.assertEqual(transcripts.open_checked(path)[0], None)
        self.assertEqual(transcripts.open_checked(outside)[1], "outside")

    def test_symlink_out_of_a_root(self):
        link = os.path.join(self.dir, "link.jsonl")
        os.symlink(os.path.join(ROOT, "README.md"), link)
        self.assertEqual(transcripts.open_checked(link), (None, "outside"))
        page = transcripts.read(link)
        self.assertFalse(page["ok"])
        self.assertEqual(page["items"], [])

    def test_symlink_inside_a_root_is_followed(self):
        real = self.fixture("session.jsonl")
        link = os.path.join(self.dir, "a.output")
        os.symlink(real, link)
        self.assertEqual(transcripts.resolve(link), real)

    def test_not_a_regular_file(self):
        self.assertEqual(transcripts.open_checked(self.dir), (None, "not_file"))
        fifo = os.path.join(self.dir, "fifo")
        os.mkfifo(fifo)
        self.assertEqual(transcripts.open_checked(fifo), (None, "not_file"))
        self.assertEqual(transcripts.open_checked(
            os.path.join(self.dir, "nope.jsonl")), (None, "gone"))


class TestRuns(Tmp):
    def setUp(self):
        super().setUp()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "alpha")
        db.add_task(self.conn, "alpha", "api", "Build the API")

    def test_record_stores_the_resolved_path(self):
        real = self.fixture("session.jsonl")
        link = os.path.join(self.dir, "agent.output")
        os.symlink(real, link)
        runs.start_run(self.conn, "alpha", "api", model="opus")
        out = transcripts.record(self.conn, "alpha", "api", link)
        self.assertEqual((out["run"], out["transcript"]), (1, real))
        r = runs.list_runs(self.conn, "alpha", "api")[0]
        self.assertEqual((r["transcript"], r["archive"]), (real, None))
        with self.assertRaises(ValueError):
            transcripts.record(self.conn, "alpha", "api",
                               os.path.join(ROOT, "README.md"))

    def test_start_data_transcript_counts(self):
        # pm worker launch puts `transcript` in the run_start data.
        t = db.get_task(self.conn, "alpha", "api")
        db.log_event(self.conn, "alpha", runs.START, t["id"],
                     {"run": 1, "model": "m", "transcript": "/x.jsonl"})
        self.assertEqual(runs.list_runs(self.conn, "alpha", "api")[0]
                         ["transcript"], "/x.jsonl")

    def test_states_and_archive(self):
        src = self.fixture("session.jsonl", "live.jsonl")
        runs.start_run(self.conn, "alpha", "api", model="opus")
        transcripts.record(self.conn, "alpha", "api", src)
        live = transcripts.get(self.conn, "alpha", "api")
        self.assertEqual((live["state"], live["run"]["open"]), ("live", True))
        self.assertEqual(len(live["items"]), 10)
        out = runs.finish_run(self.conn, "alpha", "api", "ok")
        arch = out["archive"]
        self.assertEqual(arch["path"], os.path.join(
            self.dir, "transcripts", "alpha", "api-run1.jsonl"))
        self.assertEqual((arch["items"], arch["dropped"]), (10, 0))
        self.assertEqual(os.stat(arch["path"]).st_mode & 0o777, 0o600)
        os.unlink(src)  # the temp folder got cleaned
        done = transcripts.get(self.conn, "alpha", "api")
        self.assertEqual(done["state"], "archived")
        self.assertEqual([it["kind"] for it in done["items"]],
                         [it["kind"] for it in live["items"]])
        self.assertEqual(done["counts"], live["counts"])
        with open(arch["path"]) as f:
            self.assertNotIn("sk-ant-api03-FAKE", f.read())

    def test_missing_and_no_archive(self):
        src = self.fixture("session.jsonl", "gone.jsonl")
        runs.start_run(self.conn, "alpha", "api")
        transcripts.record(self.conn, "alpha", "api", src)
        out = runs.finish_run(self.conn, "alpha", "api", "ok", archive=False)
        self.assertNotIn("archive", out)
        os.unlink(src)
        got = transcripts.get(self.conn, "alpha", "api")
        self.assertEqual((got["state"], got["reason"]), ("missing", "gone"))
        self.assertIn("no longer exists", got["message"])
        runs.start_run(self.conn, "alpha", "api")
        none = transcripts.get(self.conn, "alpha", "api", run=2)
        self.assertEqual((none["state"], none["reason"]), ("missing", "none"))
        # With no run given: the latest run that has a transcript.
        self.assertEqual(transcripts.get(self.conn, "alpha", "api")
                         ["run"]["run"], 1)
        with self.assertRaises(KeyError):
            transcripts.get(self.conn, "alpha", "api", run=9)

    def test_archive_cap_drops_oldest(self):
        p = os.path.join(self.dir, "big.jsonl")
        with open(p, "w") as f:
            for k in range(400):
                f.write(json.dumps({"type": "assistant", "message": {
                    "content": [{"type": "text", "text": "%d " % k + "y" * 200}]
                }}) + "\n")
        items = transcripts.read_all(p)
        lines, drop = transcripts.compact(items, {"v": 1}, cap=20000)
        self.assertGreater(drop, 0)
        self.assertLessEqual(sum(len(x.encode()) for x in lines), 20000)
        head = json.loads(lines[0])
        self.assertEqual((head["type"], head["dropped"]), ("pm-transcript", drop))
        marker = json.loads(lines[1])["item"]
        self.assertIn("earlier items were dropped", marker["text"])
        last = json.loads(lines[-1])["item"]
        self.assertTrue(last["text"].startswith("399 "))

    def test_archive_never_fails_finish(self):
        runs.start_run(self.conn, "alpha", "api")
        transcripts.record(self.conn, "alpha", "api",
                           os.path.join(self.dir, "never.jsonl"))
        out = runs.finish_run(self.conn, "alpha", "api", "failed")
        self.assertIn("error", out["archive"])
        self.assertFalse(runs.summary(self.conn, "alpha", "api")["open"])

    def test_project_index(self):
        db.add_task(self.conn, "alpha", "ui", "Build the UI")
        runs.start_run(self.conn, "alpha", "api")
        transcripts.record(self.conn, "alpha", "api",
                           self.fixture("session.jsonl"))
        runs.start_run(self.conn, "alpha", "ui")
        self.assertEqual(transcripts.project_index(self.conn, "alpha"),
                         {"api": {"run": 1, "open": True}})


class TestCLI(Tmp):
    def pm(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["--repo", self.dir, "-p", "alpha"] + list(argv))
        return code, buf.getvalue()

    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.upsert_project(conn, "alpha")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()

    def test_start_attach_transcript_finish(self):
        src = self.fixture("session.jsonl", "w.jsonl")
        code, out = self.pm("run", "start", "api", "--model", "opus",
                            "--transcript", src)
        self.assertEqual(code, 0, out)
        self.assertIn("transcript: " + src, out)
        code, out = self.pm("run", "transcript", "api", "--tail", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("api run #1 (open)  live: " + src, out)
        self.assertIn("3 messages, 2 tool calls, 1 errors", out)
        self.assertIn("FINAL", out)
        self.assertEqual(len(out.strip().splitlines()), 4)
        code, out = self.pm("--json", "run", "transcript", "api")
        data = json.loads(out)
        self.assertEqual(len(data["items"]), 10)
        code, out = self.pm("run", "finish", "api", "--outcome", "ok")
        self.assertIn("transcript archived: ", out)
        code, out = self.pm("run", "attach", "api", "--transcript",
                            self.fixture("stream.jsonl"))
        self.assertEqual(code, 0, out)
        self.assertIn("transcript of run #1 on api", out)
        code, out = self.pm("run", "archive-transcript", "api")
        self.assertEqual(code, 0, out)
        self.assertIn("(7 items)", out)

    def test_finish_no_archive_and_errors(self):
        src = self.fixture("session.jsonl", "w2.jsonl")
        self.pm("run", "start", "api", "--transcript", src)
        code, out = self.pm("run", "finish", "api", "--outcome", "ok",
                            "--no-archive")
        self.assertNotIn("archived", out)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "transcripts")))
        code, _ = self.pm("run", "attach", "api", "--transcript",
                          os.path.join(ROOT, "README.md"))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
