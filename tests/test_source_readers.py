"""Folder and process tests with synthetic programs, no accounts or network."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import cli, source_checks, source_folder, source_process, source_run
from pmtool import source_protocol, source_records as wire
from tests.test_source_protocol import AT, INGEST, ITEM, MANIFEST, RECORD, SINCE, UNTIL, write_version

PM = Path(__file__).resolve().parents[1] / "bin" / "pm"


class _VersionFixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "version"
        self.version = write_version(self.folder)
        self.protocol = self.version.protocol


class SourceWireCase(_VersionFixture, unittest.TestCase):
    def test_wrong_items_and_sorting(self):
        for items, reason in (
                ([dict(ITEM, extra=1)], "bad_item 1 fields"),
                ([dict(ITEM, ignored=True)], "bad_item 1 ignored"),
                ([dict(ITEM, body="a" * wire.ITEM_BYTES)], "bad_item 1 size"),
                ([dict(ITEM, name="z"), ITEM], "items_out_of_order"),
                ([ITEM] * 201, "bad_shape")):
            with self.subTest(reason=reason), self.assertRaises(wire.SourceError) as error:
                source_run.check_output(self.protocol, "fetch", wire.encode({"items": items}))
            self.assertEqual(str(error.exception), reason)

    def test_wrong_records_and_json(self):
        for records, reason in (
                ([RECORD, RECORD], "bad_record 2 from"),
                ([dict(RECORD, at=AT[:-1])], "bad_record 1 at"),
                ([dict(RECORD, title="two\nlines")], "bad_record 1 title"),
                ([dict(RECORD, text="a\x7fb")], "bad_record 1 text"),
                ([dict(RECORD, text="é" * 2049)], "bad_record 1 text"),
                ([dict(RECORD, **{"from": str(n)}) for n in range(60)], "bad_shape")):
            with self.subTest(reason=reason), self.assertRaises(wire.SourceError) as error:
                source_run.check_output(self.protocol, "map", wire.encode({"records": records}))
            self.assertEqual(str(error.exception), reason)
        for raw in (b"\xff", b'{"records":[],"records":[]}', b'{"records":NaN}'):
            with self.subTest(raw=raw), self.assertRaisesRegex(wire.SourceError, "^not_json$"):
                source_run.check_output(self.protocol, "map", raw)

    def test_fixed_failures(self):
        for status, raw, reason in (
                (3, b'{"error":"undeclared"}', "undeclared_error"),
                (3, b'{"error":"read_failed","other":true}', "undeclared_error"),
                (3, b'{"error":"read_failed"}', "read_failed"),
                (1, b'{"error":"sensitive message"}', "exit_status")):
            with self.subTest(reason=reason), self.assertRaises(wire.SourceError) as error:
                source_run.check_output(self.protocol, "fetch", raw, status=status)
            self.assertEqual(str(error.exception), reason)
            if reason == "read_failed":
                self.assertEqual(error.exception.meaning, "The fixture could not be read.")

    def test_selection_and_packing(self):
        rows = [dict(RECORD, at=AT[:-1] + ".1Z"),
                dict(RECORD, **{"from": "b"}), dict(RECORD, **{"from": "a"}),
                dict(RECORD, at=UNTIL, **{"from": "future"})]
        packed = wire.pack(rows, SINCE, UNTIL, limit=2)
        self.assertEqual([row["from"] for row in packed["records"]], ["alpha", "a"])
        self.assertEqual(packed["omitted"], 1)
        self.assertTrue(packed["limited"])
        self.assertEqual(wire.pack(rows, SINCE, UNTIL, budget=100)["records"], [])


class SourceProcessCase(_VersionFixture, unittest.TestCase):
    def run_source(self, version=None, **kwargs):
        return source_run.run(version or self.version, SINCE, UNTIL, {},
                              pm_home=self.root, **kwargs)

    def test_fetch_once_map_twice_exact_request_argv_and_environment(self):
        capture = self.root / "trace"
        lead = """
import json, os, sys, stat
with open(%r, "a") as trace:
    request = json.load(sys.stdin)
    trace.write(json.dumps({"request": request, "argv": sys.argv,
                            "orig": getattr(sys, "orig_argv", []),
                            "env": dict(os.environ), "cwd": os.getcwd(),
                            "mode": stat.S_IMODE(os.stat(".").st_mode),
                            "safe_path": sys.path, "uid": os.getuid(), "hash": hash("pm")}) + "\\n")
    if sys.argv[1] == "fetch":
        print(json.dumps({"items": [ITEM]}))
    else:
        print(json.dumps({"records": [%r]}))
""" % (str(capture), RECORD)
        version = write_version(self.folder, code=lead)
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(self.folder), "TEST_NO_INHERIT": "1"}), \
                mock.patch.object(source_run.subprocess, "Popen", wraps=subprocess.Popen) as start:
            result = self.run_source(version)
        self.assertEqual(result["records"], [RECORD])
        self.assertEqual(result["omitted"], 0)
        traces = [json.loads(line) for line in capture.read_text().splitlines()]
        self.assertEqual([trace["argv"] for trace in traces],
                         [[str(self.folder / "ingest.py"), mode] for mode in ("fetch", "map", "map")])
        paths = set()
        for index, (trace, launched) in enumerate(zip(traces, start.call_args_list)):
            argv = launched.args[0]
            self.assertEqual(argv[:8], [
                sys.executable, "-s", "-B", "-c", source_run.BOOTSTRAP,
                str(source_run.LAUNCHER), *trace["argv"],
            ])
            self.assertEqual(len(argv), 11)
            self.assertEqual(argv[8], hashlib.sha256(version.files["ingest.py"]).hexdigest())
            self.assertEqual(launched.kwargs["pass_fds"], (int(argv[9]),))
            self.assertTrue(launched.kwargs["start_new_session"])
            self.assertFalse(launched.kwargs.get("shell", False))
            cwd = trace["cwd"]
            paths.add(cwd)
            self.assertEqual(trace["mode"], 0o700)
            self.assertEqual(Path(cwd).parent.resolve(), (self.root / "sources" / "runs").resolve())
            self.assertNotIn(cwd, trace["safe_path"])
            self.assertNotIn("", trace["safe_path"])
            self.assertNotIn(str(self.folder), trace["safe_path"])
            login = pwd.getpwuid(os.getuid()).pw_name
            expected_env = {"HOME": os.environ["HOME"], "USER": login, "LOGNAME": login,
                            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                            "TMPDIR": launched.kwargs["cwd"], "TZ": "UTC", "LC_ALL": "C.UTF-8",
                            "PYTHONHASHSEED": str(int(index == 2)), "PYTHONUTF8": "1", "PM_AGENT": "1",
                            "PM_SOURCE_RUN": "1"}
            self.assertEqual(launched.kwargs["env"], expected_env)
            self.assertEqual(trace["env"], expected_env)
            self.assertFalse(Path(cwd).exists())
            if trace["orig"]:
                self.assertEqual(trace["orig"][1:4], ["-s", "-B", "-c"])
        self.assertEqual(len(paths), 3)
        self.assertEqual(traces[0]["hash"], traces[1]["hash"])
        self.assertNotEqual(traces[1]["hash"], traces[2]["hash"])
        self.assertEqual(traces[0]["request"],
                         {"since": SINCE, "until": UNTIL, "max_items": 200, "secrets": {}})
        request = {"since": SINCE, "until": UNTIL, "max_records": 50, "items": [ITEM]}
        self.assertEqual([trace["request"] for trace in traces[1:]], [request, request])

    def test_stdout_and_stderr_caps(self):
        for code in ("sys.stdout.write('x' * %d)" % (wire.STDOUT_BYTES + 1),
                     "sys.stderr.write('x' * %d)" % (wire.STDERR_BYTES + 1)):
            version = write_version(self.folder, code="import sys\n" + code)
            with self.subTest(code=code), self.assertRaisesRegex(wire.SourceError, "^output_too_big$"):
                self.run_source(version)

    def test_nondeterministic_map_at_sample_check_and_run(self):
        trace = self.root / "toggle"
        code = INGEST.replace('item["body"]', 'item["body"] + str(toggle)')
        code = code.replace(
            "else:\n    records", """else:
    from pathlib import Path
    marker = Path(%r)
    toggle = marker.exists()
    if toggle:
        marker.unlink()
    else:
        marker.touch()
    records""" % str(trace))
        version = write_version(self.folder, code=code)
        for invoke in (lambda: source_checks.check_sample(version, pm_home=self.root),
                       lambda: self.run_source(version)):
            with self.assertRaisesRegex(wire.SourceError, "^not_deterministic$") as error:
                invoke()
            self.assertEqual(error.exception.locator, "alpha")

    def test_hash_order_in_map_is_detected_by_repeated_bytes(self):
        code = INGEST.replace("import sys", "import sys\nimport string")
        code = code.replace('item["body"]', 'item["body"] + "".join(set(string.ascii_letters))')
        version = write_version(self.folder, code=code)
        with self.assertRaisesRegex(wire.SourceError, "^not_deterministic$"):
            source_checks.check_sample(version, pm_home=self.root)

    def test_literal_output_bytes_must_match_even_if_json_is_equal(self):
        trace = self.root / "toggle"
        code = """
import json, sys
from pathlib import Path
marker = Path(%r)
print(json.dumps({"records": [%r]}, indent=2 if marker.exists() else None))
marker.touch()
""" % (str(trace), RECORD)
        version = write_version(self.folder, code=code)
        with self.assertRaisesRegex(wire.SourceError, "^not_deterministic$"):
            source_checks.check_sample(version, pm_home=self.root)

    def test_changed_ingest_after_read_is_not_executed(self):
        marker = self.root / "executed"
        (self.folder / "ingest.py").write_text("open(%r, 'w').close()" % str(marker))
        with self.assertRaisesRegex(wire.SourceError, "^exit_status$"):
            self.run_source()
        self.assertFalse(marker.exists())

    @unittest.skipUnless(hasattr(os, "fork"), "requires Unix process groups")
    def test_deadline_kills_descendant_that_ignores_term(self):
        capture = self.root / "child"
        code = """
import os, signal, time
signal.signal(signal.SIGCHLD, signal.SIG_IGN)
if os.fork() == 0:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open(%r, "w") as trace:
        trace.write(str(os.getpid()) + " " + str(os.getpgrp()))
    until = time.monotonic() + 5
    while time.monotonic() < until:
        time.sleep(0.05)
    os._exit(0)
deadline = time.monotonic() + 6
while time.monotonic() < deadline:
    time.sleep(0.05)
""" % str(capture)
        version = write_version(self.folder, code=code)
        start = time.monotonic()
        with self.assertRaisesRegex(wire.SourceError, "^timed_out$"):
            self.run_source(version, deadline=start + 0.6)
        elapsed = time.monotonic() - start
        self.assertGreaterEqual(elapsed, source_process.GRACE)
        self.assertLess(elapsed, 6)
        pid, group = [int(value) for value in capture.read_text().split()]
        self.assertNotEqual(group, os.getpgrp())
        until = time.monotonic() + 1
        while time.monotonic() < until:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.01)
        else:
            # On systems where PID 1 does not reap promptly, a killed
            # orphan can remain a zombie without a running process.
            proc = Path("/proc") / str(pid) / "stat"
            self.assertTrue(proc.exists() and proc.read_text().split(") ", 1)[1].startswith("Z "))
        self.assertEqual(list((self.root / "sources" / "runs").iterdir()), [])

    @unittest.skipUnless(hasattr(os, "fork"), "requires Unix process groups")
    def test_runner_cleans_up_when_pm_side_dies(self):
        capture = self.root / "child"
        code = """
import os, time
from pathlib import Path
Path(%r).write_text(str(os.getpid()))
deadline = time.monotonic() + 6
while time.monotonic() < deadline:
    time.sleep(0.05)
""" % str(capture)
        write_version(self.folder, code=code)
        launch = """
from pmtool import source_protocol, source_run
source_run.fetch(source_protocol.load_version(%r), %r, %r, {}, pm_home=%r)
""" % (str(self.folder), SINCE, UNTIL, str(self.root))
        with subprocess.Popen([sys.executable, "-c", launch], cwd=PM.parents[1],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as parent:
            try:
                until = time.monotonic() + 2
                while not capture.exists() and time.monotonic() < until:
                    time.sleep(0.01)
                self.assertTrue(capture.exists(), "source did not start")
                pid = int(capture.read_text())
                parent.kill()
                parent.wait(timeout=2)
                runs = self.root / "sources" / "runs"
                until = time.monotonic() + 4
                while list(runs.iterdir()) and time.monotonic() < until:
                    time.sleep(0.02)
                self.assertEqual(list(runs.iterdir()), [])
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            finally:
                if parent.poll() is None:
                    parent.kill()

    def test_source_run_gate_before_help_version_skill_or_io(self):
        for args in (["kb", "add", "canary"], ["--help"], ["--version"], ["--json"]):
            with mock.patch.dict(os.environ, {"PM_SOURCE_RUN": "", "PM_SKILL_RUN": "fixture"}):
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(cli, "_main", side_effect=AssertionError("dispatcher")), \
                        contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(args), 2)
            self.assertIn("A source program cannot run pm commands.", err.getvalue())
        code = """
import json, subprocess, sys
for args in (["--version"], ["kb", "add", "canary"]):
    p = subprocess.run([sys.executable, %r, *args], capture_output=True, text=True)
    assert p.returncode == 2, p.stdout
    assert p.stderr == "pm: error: A source program cannot run pm commands.\\n", p.stderr
print(json.dumps({"items": []}))
""" % str(PM)
        version = write_version(self.folder, code=code)
        self.assertEqual(source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.root)[1], [])


class FolderSourceCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "notes"
        self.folder.mkdir()
        self.config = source_folder.identity(self.folder)
        self.at = wire.instant(AT).timestamp()

    def write(self, name, raw, when=None):
        path = self.folder / name
        path.write_bytes(raw)
        at = self.at if when is None else when
        os.utime(path, (at, at))
        return path

    def test_folder_protocol_and_two_identical_reads(self):
        self.write("Stand-up.md", "e\u0301\r\n\tDone\r".encode())
        self.write("a.txt", b"text")
        self.write("ignored.json", b"private")
        self.write(".hidden.md", b"private")
        self.write("invalid.txt", b"\xff")
        self.write("controls.md", b"not\x7fplain")
        self.write("future.md", b"future", wire.instant(UNTIL).timestamp())
        (self.folder / "nested").mkdir()
        self.write("nested/read.md", b"private")
        original = os.open
        seen = []

        def read_only(path, flags, *args, **kwargs):
            self.assertEqual(flags & os.O_ACCMODE, os.O_RDONLY)
            self.assertFalse(flags & (os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            self.assertTrue(flags & os.O_NOFOLLOW)
            if path != "/":
                self.assertIsNotNone(kwargs.get("dir_fd"))
            seen.append(path)
            return original(path, flags, *args, **kwargs)

        with mock.patch.object(source_folder.os, "open", read_only):
            first = source_folder.run(self.config, SINCE, UNTIL)
            second = source_folder.run(self.config, SINCE, UNTIL)
        self.assertEqual(wire.encode(first), wire.encode(second))
        self.assertEqual(first, {"records": [
            {"from": "Stand-up.md", "title": "Stand-up", "at": AT, "text": "é\n\tDone\n"},
            {"from": "a.txt", "title": "a", "at": AT, "text": "text"}],
            "omitted": 2, "limited": True})
        self.assertNotIn("ignored.json", seen)
        self.assertNotIn(".hidden.md", seen)
        protocol = source_protocol.parse(source_folder.protocol_text(self.config), MANIFEST)
        self.assertIn(str(self.folder), source_folder.protocol_text(self.config))
        self.assertEqual(source_folder.map_items(protocol.sample_items, SINCE, UNTIL),
                         protocol.sample_records)

    def test_symlinks_hardlinks_fifo_and_changed_root(self):
        original = self.write("original.md", b"linked")
        (self.folder / "file.md").symlink_to(original)
        os.link(original, self.folder / "hardlink.md")
        os.mkfifo(self.folder / "pipe.txt")
        os.utime(self.folder / "pipe.txt", (self.at, self.at))
        result = source_folder.run(self.config, SINCE, UNTIL)
        self.assertEqual(result["records"], [])
        link = self.root / "alias"
        link.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaisesRegex(wire.SourceError, "^folder_missing$"):
            source_folder.identity(link)
        self.folder.rename(self.root / "moved")
        self.folder.mkdir()
        with self.assertRaisesRegex(wire.SourceError, "^folder_moved$"):
            source_folder.run(self.config, SINCE, UNTIL)

    def test_mount_crossing_refused_before_body_read(self):
        self.write("a.txt", b"data")
        depth = len(self.folder.parts)
        with mock.patch.object(source_folder, "_mount_id",
                               side_effect=[100] * depth + [999999]), \
                mock.patch.object(source_folder.os, "read", side_effect=AssertionError("read")):
            with self.assertRaisesRegex(wire.SourceError, "^folder_moved$"):
                source_folder.fetch(self.config, SINCE, UNTIL)

    def test_clips_text_at_a_utf8_boundary(self):
        self.write("big.txt", b"x" * 4095 + "é".encode() + b"tail")
        result = source_folder.run(self.config, SINCE, UNTIL)
        self.assertEqual(result["records"][0]["text"], "x" * 4095)
        self.assertTrue(result["limited"])
